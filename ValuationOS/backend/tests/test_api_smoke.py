# -*- coding: utf-8 -*-
"""只读 API 冒烟：不触发 lifespan（无调度器/子进程），依赖本地已有 DB 与缓存。

测试不改写真实 backend/data：把真实库（含 WAL/SHM）复制到临时目录后再 init_db。
"""
import atexit
import shutil
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app import db
from app.main import app

_src = Path(db.DB_PATH)
if _src.exists():
    _tmp_dir = Path(tempfile.mkdtemp(prefix="vos-smoke-"))
    _copy = _tmp_dir / "smoke.db"
    for _suffix in ("", "-wal", "-shm"):
        _p = Path(str(_src) + _suffix)
        if _p.exists():
            shutil.copy2(_p, str(_copy) + _suffix)
    db.DB_PATH = _copy
    atexit.register(shutil.rmtree, _tmp_dir, ignore_errors=True)

db.init_db()
client = TestClient(app)


def test_health_and_modules():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    r = client.get("/api/modules")
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 6


def test_settings_roundtrip_get(tmp_path, monkeypatch):
    # 隔离配置：避免读取/迁移真实 backend/data/config.json
    import app.config as config

    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert "vault_root" in body and "derived" in body


def test_reports_index_and_detail():
    r = client.get("/api/reports")
    assert r.status_code == 200
    items = r.json()["items"]
    if not items:
        return
    rid = items[-1]["id"]
    d = client.get(f"/api/reports/{rid}")
    assert d.status_code == 200
    assert "artifacts" in d.json()


def test_leek_days_and_detail():
    r = client.get("/api/leek/days")
    assert r.status_code == 200
    items = r.json()["items"]
    # 列表还会展示磁盘归档。详情接口只读台账，不能将最早一项视为已入账。
    for item in items:
        if not item["in_ledger"]:
            assert item["status"] == "archived"
            assert item["scores"] == []
    ledger = [item for item in items if item["in_ledger"]]
    if ledger:
        day = ledger[-1]["date"]
        d = client.get(f"/api/leek/days/{day}")
        assert d.status_code == 200
        assert d.json()["date"] == day
        assert d.json()["score_summary"] == ledger[-1]["score_summary"]


def test_leek_archive_is_listed_without_ledger_detail(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.routers import leek

    day = "2026-12-04"
    (tmp_path / "韭菜指数" / f"{day}-全天").mkdir(parents=True)
    monkeypatch.setattr(leek, "get_settings", lambda: SimpleNamespace(out_root=tmp_path))
    monkeypatch.setattr(leek, "_records", lambda *args, **kwargs: [])
    item, = client.get("/api/leek/days").json()["items"]
    assert item["date"] == day
    assert item["status"] == "archived" and item["in_ledger"] is False
    assert client.get(f"/api/leek/days/{day}").status_code == 404


def test_dividend_workbooks_and_grid():
    r = client.get("/api/dividend/workbooks")
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 2
    g = client.get("/api/dividend/workbooks/红利可持续性评分表.xlsx/xlsx")
    assert g.status_code == 200
    body = g.json()
    assert "grid" in body and body["grid"]


def test_company_search_endpoint_responds():
    r = client.get("/api/companies/search", params={"q": "茅台"})
    assert r.status_code == 200
    assert "items" in r.json()
