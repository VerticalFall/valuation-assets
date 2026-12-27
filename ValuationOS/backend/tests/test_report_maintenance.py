# -*- coding: utf-8 -*-
"""旧报告维护：标记无效（仅元数据）与重新研究（新目录、需确认）。

全部使用临时 SQLite + tmp_path 报告目录；不触网、不启动真实模型/进程、不改真实库。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date as real_date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db
from app.routers import reports as reports_router
from app.services import reports_index as ri
from app.services import research_jobs as jobs


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "maint.db")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    db.init_db()
    return tmp_path / "maint.db"


@pytest.fixture()
def client(tmp_db):
    app = FastAPI()
    app.include_router(reports_router.router, prefix="/api")
    return TestClient(app)


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    history = tmp_path / "history"
    out = tmp_path / "out"
    monkeypatch.setattr(ri, "get_settings", lambda: SimpleNamespace(
        buffett_history_dir=history, out_root=out))
    return history, out


def _write_report(d: Path, title: str, body: str, mtime: float | None = None) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / "报告.md"
    p.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


_BLOCKED_BODY = (
    "价格日：2026-03-16 收盘 10.00 元\n"
    "币种：人民币\n"
    "**评级：** 观察\n"
    "质量评分：80 / 100（生意 20/25、护城河 20/25、财务 20/25、治理 20/25）\n"
    "置信度：中高\n"
    "基准价值 12.00 元\n"
)
_LEGACY_BODY = (
    "价格日：2026-12-09 收盘 10.00 元\n"
    "币种：人民币\n"
    "**评级：** 增持\n"
    "质量评分：80 / 100（生意 20/25、护城河 20/25、财务 20/25、治理 20/25）\n"
    "置信度：中高\n"
    "基准价值 12.00 元\n"
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- 标记无效

def test_mark_invalid_metadata_only_pending_and_rating(vault, tmp_db, client):
    _history, out = vault
    ws = out / "个股研究" / "A股"
    d1 = ws / "300750-2026-12-09"
    d2 = ws / "300750-2026-12-09-2"
    d3 = ws / "600519-2026-12-09"
    f1 = _write_report(d1, "宁德时代（300750.SZ）", _BLOCKED_BODY, mtime=1_700_000_000)
    _write_report(d2, "宁德时代（300750.SZ）", _LEGACY_BODY, mtime=1_700_000_100)
    f3 = _write_report(d3, "贵州茅台（600519.SH）", _BLOCKED_BODY, mtime=1_700_000_200)
    ri.scan_all()

    rid1, rid2, rid3 = ri._report_id(d1), ri._report_id(d2), ri._report_id(d3)
    before_sha, before_mtime = _sha(f1), f1.stat().st_mtime
    d1_listing = sorted(p.name for p in d1.iterdir())

    # 初始语义：all_versions pending = v1(blocked) + 600519(blocked)；首页(最新版) pending = 600519
    pending_all = client.get("/api/reports?audit_status=pending&all_versions=1").json()
    assert pending_all["total"] == 2
    assert client.get("/api/reports?limit=0&audit_status=pending").json()["total"] == 1
    before = client.get("/api/reports?all_versions=1").json()
    assert before["counts_by_rating"] == {"观察": 2, "增持": 1}
    assert before["counts_by_audit"] == {
        "pending": 2, "legacy": 1, "review": 1, "blocked": 2, "passed": 0, "checked": 0, "independent": 0,
    }
    assert before["invalid_count"] == 0
    assert {it["id"]: it["invalid"] for it in before["items"]} == {
        rid1: False, rid2: False, rid3: False,
    }

    # 标记 v1 无效：只写元数据
    r = client.post(f"/api/reports/{rid1}/invalid", json={"reason": "  旧稿价格过期且口径不明  "})
    assert r.status_code == 200
    body = r.json()
    assert body["invalid"] is True
    assert body["invalid_reason"] == "旧稿价格过期且口径不明"
    assert body["invalid_at"]

    detail = client.get(f"/api/reports/{rid1}").json()
    assert detail["invalid"] is True
    assert detail["invalid_reason"] == "旧稿价格过期且口径不明"
    assert detail["invalid_at"] == body["invalid_at"]
    assert detail["display_rating"] is None
    # 自动核验结果本身不被改写
    assert detail["audit"]["status"] == "blocked"
    assert detail["rating"] == "观察"

    # 原文件字节与 mtime 不变；目录文件清单不变
    assert _sha(f1) == before_sha
    assert f1.stat().st_mtime == before_mtime
    assert sorted(p.name for p in d1.iterdir()) == d1_listing

    # pending 减少（v1 移出），真实 blocked 的 600519 不被误标无效
    pending_all = client.get("/api/reports?audit_status=pending&all_versions=1").json()
    assert pending_all["total"] == 1
    assert [it["id"] for it in pending_all["items"]] == [rid3]
    home_pending = client.get("/api/reports?limit=0&audit_status=pending").json()
    assert home_pending["total"] == 1 and home_pending["items"] == []
    blocked = client.get("/api/reports?audit_status=blocked&all_versions=1").json()
    assert [it["id"] for it in blocked["items"]] == [rid3]
    assert blocked["items"][0]["invalid"] is False

    after = client.get("/api/reports?all_versions=1").json()
    assert after["counts_by_rating"] == {"观察": 1, "增持": 1}
    assert after["counts_by_audit"] == {
        "pending": 1, "legacy": 1, "review": 1, "blocked": 1, "passed": 0, "checked": 0, "independent": 0,
    }
    assert after["invalid_count"] == 1
    by_id = {it["id"]: it for it in after["items"]}
    assert by_id[rid1]["invalid"] is True and by_id[rid1]["display_rating"] is None
    # 未标无效的旧稿评级/待办语义不变
    assert by_id[rid2]["invalid"] is False and by_id[rid2]["display_rating"] == "增持"
    assert by_id[rid3]["invalid"] is False and by_id[rid3]["display_rating"] is None

    invalid_only = client.get("/api/reports?audit_status=invalid&all_versions=1").json()
    assert invalid_only["total"] == 1 and invalid_only["items"][0]["id"] == rid1

    # 幂等：重复标记仍只有一行
    r2 = client.post(f"/api/reports/{rid1}/invalid", json={"reason": "第二次标记"})
    assert r2.status_code == 200
    assert client.get("/api/reports?all_versions=1").json()["invalid_count"] == 1
    assert client.get(f"/api/reports/{rid1}").json()["invalid_reason"] == "第二次标记"

    # 重扫后无效标记保留，pending/rating 口径不回退
    ri.scan_all()
    rescan = client.get("/api/reports?all_versions=1").json()
    assert rescan["invalid_count"] == 1
    assert {it["id"]: it["invalid"] for it in rescan["items"]}[rid1] is True
    assert rescan["counts_by_rating"] == {"观察": 1, "增持": 1}
    assert client.get("/api/reports?audit_status=pending&all_versions=1").json()["total"] == 1
    assert _sha(f1) == before_sha and f1.stat().st_mtime == before_mtime

    # 把最新版 600519 标无效后首页待办清零；d2 旧稿仍不受影响
    assert client.post(f"/api/reports/{rid3}/invalid", json={"reason": "重复申报"}).status_code == 200
    assert client.get("/api/reports?limit=0&audit_status=pending").json()["total"] == 0
    latest = client.get("/api/reports").json()
    latest_by_id = {it["id"]: it for it in latest["items"]}
    assert latest_by_id[rid3]["invalid"] is True and latest_by_id[rid3]["display_rating"] is None
    assert latest_by_id[rid2]["display_rating"] == "增持"

    # 撤销：d2 标记后评级隐藏/评级分面排除，clear 后恢复
    before_clear = client.get("/api/reports?all_versions=1").json()["counts_by_rating"]
    assert before_clear == {"增持": 1}  # 观察 两条都无效
    assert client.post(f"/api/reports/{rid2}/invalid", json={"reason": "待重做"}).status_code == 200
    hidden = client.get(f"/api/reports/{rid2}").json()
    assert hidden["invalid"] is True and hidden["display_rating"] is None
    assert client.get("/api/reports?all_versions=1").json()["counts_by_rating"] == {}
    cleared = client.post(f"/api/reports/{rid2}/invalid/clear")
    assert cleared.status_code == 200 and cleared.json() == {
        "report_id": rid2, "invalid": False, "cleared": True,
    }
    restored = client.get(f"/api/reports/{rid2}").json()
    assert restored["invalid"] is False and restored["display_rating"] == "增持"
    assert client.get("/api/reports?all_versions=1").json()["counts_by_rating"] == {"增持": 1}
    # 再次撤销幂等
    again = client.post(f"/api/reports/{rid2}/invalid/clear")
    assert again.status_code == 200 and again.json()["cleared"] is False


def test_mark_invalid_validation_and_404(vault, tmp_db, client):
    _history, out = vault
    d = out / "个股研究" / "A股" / "600000-2026-12-09"
    _write_report(d, "甲公司（600000.SH）", _LEGACY_BODY)
    ri.scan_all()
    rid = ri._report_id(d)
    url = f"/api/reports/{rid}/invalid"
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"reason": ""}).status_code == 422
    assert client.post(url, json={"reason": "   "}).status_code == 422
    assert client.post(url, json={"reason": "x" * (ri.MAX_INVALID_REASON + 1)}).status_code == 422
    assert client.post("/api/reports/does-not-exist/invalid", json={"reason": "x"}).status_code == 404
    assert client.post("/api/reports/does-not-exist/invalid/clear").status_code == 404
    # 校验失败不得写入标记
    assert client.get(f"/api/reports/{rid}").json()["invalid"] is False


# ---------------------------------------------------------------- 重新研究

class _FakeDate:
    @staticmethod
    def today():
        return real_date(2026, 12, 9)


def _install_fake_create_job_env(tmp_path, monkeypatch, out: Path) -> list[tuple]:
    launched: list[tuple] = []

    class FakeThread:
        def __init__(self, target=None, args=(), **_kwargs):
            self.target, self.args = target, args

        def start(self):
            launched.append(self.args)

    monkeypatch.setattr(jobs, "threading", SimpleNamespace(Thread=FakeThread))
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs, "date", _FakeDate)
    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(
        out_root=out, buffett_skill_dir=tmp_path / "skill",
        research_timeout_min=120, max_concurrent_research=1,
        default_research_mode="quick",
    ))
    monkeypatch.setattr(jobs.ai_providers, "resolve_models", lambda *_a, **_k: {
        "provider": {"id": "local"}, "research_model": "test-model"})
    return launched


def test_rerun_requires_confirm(vault, tmp_db, client, monkeypatch):
    _history, out = vault
    d = out / "个股研究" / "A股" / "300750-2026-12-09"
    _write_report(d, "宁德时代（300750.SZ）", _LEGACY_BODY)
    ri.scan_all()
    rid = ri._report_id(d)
    calls: list[dict] = []
    monkeypatch.setattr(jobs, "create_job", lambda payload: calls.append(payload) or {"id": "x"})
    url = f"/api/reports/{rid}/rerun"
    for kwargs in ({}, {"json": {}}, {"json": {"confirm": False}},
                   {"json": {"confirm": "true"}}, {"json": {"confirm": 1}}):
        resp = client.post(url, **kwargs)
        assert resp.status_code == 400, (kwargs, resp.status_code, resp.text)
        assert "confirm" in resp.json()["detail"]
    assert calls == []
    # 确认后才执行；不存在的报告 404
    resp = client.post(url, json={"confirm": True})
    assert resp.status_code == 200 and resp.json()["rerun_of"] == rid
    assert len(calls) == 1
    assert client.post("/api/reports/nope/rerun", json={"confirm": True}).status_code == 404


def test_rerun_uses_original_job_params_and_claims_next_dir(tmp_path, monkeypatch, vault, tmp_db, client):
    _history, out = vault
    ws = out / "个股研究" / "A股"
    d1 = ws / "300750-2026-12-09"
    d2 = ws / "300750-2026-12-09-2"
    f1 = _write_report(d1, "宁德时代（300750.SZ）", _BLOCKED_BODY, mtime=1_700_000_000)
    f2 = _write_report(d2, "宁德时代（300750.SZ）", _LEGACY_BODY, mtime=1_700_000_100)
    ri.scan_all()
    rid1 = ri._report_id(d1)
    # 标记无效后再重跑：输入仍来自原任务参数，不使用评级
    assert client.post(f"/api/reports/{rid1}/invalid", json={"reason": "旧稿过期"}).status_code == 200

    original_params = {
        "company": "宁德时代", "code": "300750", "market": "A股",
        "focus": "关注储能与海外毛利", "deliverables": ["文字报告"], "mode": "quick",
        "report_date": "2026-12-09", "out_dir": str(d1),
    }
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO jobs(id,type,status,title,params,output_dir,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            ("oldjob", "research", "succeeded", "宁德时代（300750）研究",
             json.dumps(original_params, ensure_ascii=False), str(d1), "2026-12-09T10:00:00"),
        )

    launched = _install_fake_create_job_env(tmp_path, monkeypatch, out)
    before_sha1, before_mtime1 = _sha(f1), f1.stat().st_mtime
    before_sha2, before_mtime2 = _sha(f2), f2.stat().st_mtime

    resp = client.post(f"/api/reports/{rid1}/rerun", json={"confirm": True})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["rerun_of"] == rid1
    new_dir = Path(data["output_dir"])
    assert new_dir.name == "300750-2026-12-09-3"
    assert new_dir.parent == ws and new_dir.exists()
    assert data["status"] == "queued"
    assert data["id"]

    # 仅排队，不启动真实模型/进程
    assert len(launched) == 1
    assert launched[0][0] == data["id"] and launched[0][2] == new_dir
    params = launched[0][3]
    assert params["company"] == "宁德时代"
    assert params["code"] == "300750"
    assert params["market"] == "A股"
    assert params["focus"] == "关注储能与海外毛利"
    assert params["deliverables"] == ["文字报告"]
    assert params["mode"] == "quick"
    assert "rating" not in params and "display_rating" not in params
    # 新目录为新任务独占，旧目录与文件完全不变
    assert f1.exists() and f2.exists()
    assert _sha(f1) == before_sha1 and f1.stat().st_mtime == before_mtime1
    assert _sha(f2) == before_sha2 and f2.stat().st_mtime == before_mtime2
    assert sorted(p.name for p in d1.iterdir()) == ["报告.md"]
    assert sorted(p.name for p in d2.iterdir()) == ["报告.md"]
    with db.connect() as conn:
        row = conn.execute("SELECT status,output_dir,params FROM jobs WHERE id=?",
                           (data["id"],)).fetchone()
    assert row["status"] == "queued" and row["output_dir"] == str(new_dir)
    assert json.loads(row["params"])["focus"] == "关注储能与海外毛利"


def test_rerun_fallback_payload_from_report_without_job(vault, tmp_db, client, monkeypatch):
    _history, out = vault
    d = out / "个股研究" / "A股" / "600519-2026-12-09"
    _write_report(d, "贵州茅台（600519.SH）", _LEGACY_BODY)
    ri.scan_all()
    rid = ri._report_id(d)
    assert client.post(f"/api/reports/{rid}/invalid", json={"reason": "旧稿过期"}).status_code == 200

    captured: list[dict] = []
    monkeypatch.setattr(jobs, "create_job", lambda payload: captured.append(payload) or {
        "id": "job-new", "status": "queued"})
    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(default_research_mode="quick"))
    resp = client.post(f"/api/reports/{rid}/rerun", json={"confirm": True})
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "job-new" and body["rerun_of"] == rid
    payload = captured[0]
    assert payload["company"] == "贵州茅台"
    assert payload["code"] == "600519.SH"
    assert payload["market"] == "A股"
    assert payload["mode"] == "quick"
    assert payload["deliverables"] == jobs.QUICK_DELIVERABLES
    assert payload["focus"] == "无特别要求，按标准完整研究执行"
    assert not ({"rating", "display_rating", "audit"} & set(payload))
