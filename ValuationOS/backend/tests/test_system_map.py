# -*- coding: utf-8 -*-
"""系统地图后端：清单一致性、诚实统计、索引、reveal 白名单、文档白名单、无泄密。

全部使用 tmp_path 隔离（不依赖线上 06 真实数据），且绝不真正启动 Explorer：
测试 fixture 默认把 services.system_map.open_path 替换为记录器。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import db
from app import main as main_module
from app.config import Settings
from app.services import system_map as sm

SECRET_CANARY = "sk-LEAK-CANARY-123456"


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    out = vault / "research"

    research_dir = out / "个股研究" / "A股" / "600000.SH-2026-01-01"
    _write(research_dir / "研究.md", "hello 研究")

    leek_main = out / "韭菜指数" / "2026-12-10-全天"
    _write(leek_main / "report.html", "<html>leek</html>")
    (leek_main / "report.png").parent.mkdir(parents=True, exist_ok=True)
    (leek_main / "report.png").write_bytes(b"png-bytes")
    _write(leek_main / "_data" / "meta.json", "{}")
    backup_dir = out / "韭菜指数" / "2026-12-10-全天_backup-20261210-152205"
    _write(backup_dir / "report.html", "<html>old</html>")
    _write(leek_main / "report.bak-20261210", "bak")

    nt_dir = out / "国家队持仓" / "2026-12-09"
    nt_html = _write(nt_dir / "国家队ETF持仓看板_2026-12-09_abc.html", "<html>nt</html>")

    tato = vault / "library"
    _write(tato / "估值skills（持续更新）" / "巴菲特skills-改良版" / "skills"
           / "buffett" / "SKILL.md", "# SKILL 测试")
    _write(tato / "韭菜指数-v4（可直接跑）" / "SKILL.md", "# 韭菜 SKILL")
    _write(tato / "韭菜指数-v4（可直接跑）" / "references" / "scoring-v4.md", "# scoring")
    _write(tato / "红利专区" / "00-红利研究框架.md", "# 红利")
    _write(tato / "00-总架构.md", "# 架构")

    data_dir = tmp_path / "backend-data"
    data_dir.mkdir()
    (data_dir / "secrets.json").write_text(
        json.dumps({"local": SECRET_CANARY}), encoding="utf-8")

    # DB 隔离：临时库 + 建表（不改真实 data/valuationos.db）
    db_dir = tmp_path / "db"
    monkeypatch.setattr(db, "DATA_DIR", db_dir)
    monkeypatch.setattr(db, "DB_PATH", db_dir / "test.db")
    db.init_db()

    settings = Settings(vault_root=str(vault))
    monkeypatch.setattr(config, "_settings", settings)
    monkeypatch.setattr(sm, "DATA_DIR", data_dir)

    opened: list[Path] = []

    def _stub_open(path, **kwargs):
        opened.append(Path(path))
        return True

    monkeypatch.setattr(sm, "open_path", _stub_open)

    client = TestClient(main_module.app)
    return SimpleNamespace(
        client=client, vault=vault, out=out, tato=tato, data_dir=data_dir,
        db_dir=db_dir, research_dir=research_dir, leek_main=leek_main,
        nt_html=nt_html, opened=opened, monkeypatch=monkeypatch,
    )


def _payload(env) -> dict:
    r = env.client.get("/api/system-map")
    assert r.status_code == 200, r.text
    return r.json()


def _reveal(env, key, extra_headers=None, content=None, content_type="application/json"):
    headers = {"X-VOS-Action": "reveal"}
    if extra_headers:
        headers.update(extra_headers)
    if content is not None:
        if content_type:
            headers["Content-Type"] = content_type
        return env.client.post("/api/system-map/reveal", content=content, headers=headers)
    return env.client.post("/api/system-map/reveal", json={"key": key}, headers=headers)


# ---------------------------------------------------------------------------
# 清单一致性（“后续更新默认补地图”的强制机制）
# ---------------------------------------------------------------------------
def test_modules_registry_matches_api_shape(env):
    r = env.client.get("/api/modules")
    assert r.status_code == 200
    items = r.json()["items"]
    # 旧字段（id/name/seal/path/desc）与 MODULES 完全一致；group/order 为新增附加字段
    assert len(items) == 12
    old_keys = ("id", "name", "seal", "path", "desc")
    assert [{k: m[k] for k in old_keys} for m in items] == sm.MODULES
    assert any(m["path"] == "/tracking" for m in items)
    for item in items:
        assert set(item) == {"id", "name", "seal", "path", "desc", "group", "order"}
        assert item["group"] in sm.SIDEBAR_GROUPS
        assert isinstance(item["order"], (int, float)) and not isinstance(item["order"], bool)


def test_modules_group_order_sidebar_ia(env):
    """侧栏四块 IA：门户 / 投研(研究·市场) / 知识库 / 设置；12 项各有唯一归属与顺序。"""
    items = env.client.get("/api/modules").json()["items"]
    by_id = {m["id"]: m for m in items}
    assert {m["id"]: m["group"] for m in items} == {
        "home": "portal",
        "research": "invest-research",
        "reports": "invest-research",
        "tracking": "invest-research",
        "leek": "invest-market",
        "volume": "invest-market",
        "macro": "invest-market",
        "national_team": "invest-market",
        "dividend": "invest-market",
        "banks": "invest-market",
        "intel": "knowledge",
        "settings": "settings",
    }
    order = {m["id"]: m["order"] for m in items}

    def asc(ids):
        return [order[i] for i in ids] == sorted(order[i] for i in ids)

    # 研究：个股估值 → 研报库 → 跟踪复盘；市场：韭菜 → 量能 → 海外与商品 → 国家队 → 红利 → 银行估值
    assert asc(["research", "reports", "tracking"])
    assert asc(["leek", "volume", "macro", "national_team", "dividend", "banks"])
    # 银行估值：投研 → 市场，order 95（红利 90 之后），印章「银」，路由 /banks
    bank = by_id["banks"]
    assert bank["name"] == "银行估值" and bank["seal"] == "银" and bank["path"] == "/banks"
    assert bank["group"] == "invest-market" and bank["order"] == 95
    assert order["dividend"] < bank["order"] < order["settings"]
    # 全部 order 互不相同 → 全站顺序稳定
    assert len({m["order"] for m in items}) == len(items)
    # 门户单入口、知识库仅情报台、设置底部固定
    assert [m["path"] for m in items if m["group"] == "portal"] == ["/"]
    assert [m["path"] for m in items if m["group"] == "knowledge"] == ["/intel"]
    assert [m["path"] for m in items if m["group"] == "settings"] == ["/settings"]


def test_module_missing_group_falls_back_to_other(monkeypatch):
    """新增模块未声明分组：/api/modules 与系统地图均归 other（前端进“投研→其他”），不能丢。"""
    extra = {"id": "future", "name": "新模块", "seal": "新", "path": "/future",
             "desc": "未声明分组的未来模块"}
    monkeypatch.setattr(sm, "MODULES", [*sm.MODULES, extra])
    items = sm.module_items()
    new = next(m for m in items if m["id"] == "future")
    assert new["group"] == "other"
    assert new["order"] == sm.DEFAULT_MODULE_ORDER
    assert {k: new[k] for k in ("id", "name", "seal", "path", "desc")} == extra
    mapped = {m["id"]: m for m in sm._modules()}
    assert mapped["future"]["group"] == "other"
    assert mapped["future"]["order"] == sm.DEFAULT_MODULE_ORDER
    # 未声明分组的模块同样有系统地图条目字段（旧字段保留）
    assert mapped["future"]["path"] == "/future"
    assert isinstance(mapped["future"]["sources"], list)


def test_module_invalid_group_or_order_falls_back(monkeypatch):
    """非法 group/order 不导致缺失：统一回落 other / 9999。"""
    monkeypatch.setitem(sm.MODULE_META, "future", {"group": "fifth-block", "order": "x"})
    monkeypatch.setattr(sm, "MODULES", [*sm.MODULES, {
        "id": "future", "name": "新模块", "seal": "新", "path": "/future", "desc": "x"}])
    new = next(m for m in sm.module_items() if m["id"] == "future")
    assert new["group"] == "other"
    assert new["order"] == sm.DEFAULT_MODULE_ORDER


def test_system_map_covers_modules(env):
    """每个 /api/modules 模块都必须在系统地图中有条目；缺条目即失败。"""
    mods = env.client.get("/api/modules").json()["items"]
    payload = _payload(env)
    by_id = {m["id"]: m for m in payload["modules"]}
    # 缺条目（或多余条目）都会让集合不一致
    assert set(by_id) == {m["id"] for m in mods}
    for module in mods:
        entry = by_id[module["id"]]
        assert entry["name"] == module["name"]
        assert entry["path"] == module["path"]
        assert entry["desc"] == module["desc"]
        assert isinstance(entry["sources"], list)
        for source in entry["sources"]:
            assert source["name"]
            assert source["type"] in ("official", "third_party", "local")
        assert isinstance(entry["storage"], list)
        assert set(entry["refresh"]) == {"auto", "manual_api", "catch_up"}
        assert isinstance(entry["refresh"]["catch_up"], bool)
        assert isinstance(entry["endpoints"], list)


# ---------------------------------------------------------------------------
# payload 结构与 JSON 可序列化
# ---------------------------------------------------------------------------
def test_payload_fields_and_json_serializable(env):
    body = _payload(env)
    assert body["version"]
    assert body["generated_at"]
    assert body["notice"]

    roots = {r["key"]: r for r in body["roots"]}
    assert list(roots) == ["vault_root", "out_root", "tato_root", "data_dir"]
    assert roots["data_dir"]["open"] is False
    assert roots["data_dir"]["contains_credentials"] is True
    for root in body["roots"]:
        assert set(root) >= {"key", "name", "path", "exists", "open", "note"}

    stats = body["stats"]
    subdirs = {s["key"]: s for s in stats["subdirs"]}
    assert set(subdirs) == {"research", "leek", "national_team"}
    for sub in stats["subdirs"]:
        assert set(sub) >= {"key", "name", "path", "exists", "file_count", "bytes",
                            "backup_count", "truncated", "error"}
    db_stats = stats["db"]
    assert set(db_stats) >= {"available", "path", "tables", "error"}
    assert "reports" in db_stats["tables"] and "leek_days" in db_stats["tables"]
    assert set(db_stats["tables"]["reports"]) == {"count", "error"}

    indexes = body["indexes"]
    assert set(indexes) == {"leek", "national_team", "reports", "docs"}
    assert set(indexes["leek"]) >= {"date", "status", "html_url", "png_url", "online", "note"}
    assert set(indexes["national_team"]) >= {"available", "html_url", "note"}
    assert set(indexes["reports"]) >= {"latest"}
    assert isinstance(indexes["docs"], list) and indexes["docs"]

    # 必须可 JSON 序列化（响应中不得残留 Path 之类对象）
    json.dumps(body, ensure_ascii=False)


def test_missing_dirs_degrade_honestly(tmp_path, env):
    empty = tmp_path / "empty-vault"
    empty.mkdir()
    env.monkeypatch.setattr(config, "_settings", Settings(vault_root=str(empty)))

    body = _payload(env)
    for sub in body["stats"]["subdirs"]:
        assert sub["exists"] is False
        assert sub["file_count"] is None
        assert sub["bytes"] is None
        assert sub["backup_count"] is None

    leek = body["indexes"]["leek"]
    assert leek["date"] is None and leek["online"] is False
    assert leek["html_url"] is None and leek["png_url"] is None
    assert leek["note"] == "尚未生成"

    nt = body["indexes"]["national_team"]
    assert nt["available"] is False and nt["html_url"] is None
    assert nt["note"] == "尚未生成"

    assert body["indexes"]["reports"]["latest"] == []
    for doc in body["indexes"]["docs"]:
        assert doc["exists"] is False
        assert doc["url"] is None


# ---------------------------------------------------------------------------
# 统计：备份排除 / 缺失降级 / 截断
# ---------------------------------------------------------------------------
def test_backup_exclusion_and_backup_count(env):
    body = _payload(env)
    subdirs = {s["key"]: s for s in body["stats"]["subdirs"]}

    leek = subdirs["leek"]
    assert leek["exists"] is True
    # 主计数 = report.html + report.png + _data/meta.json（备份目录与 .bak-* 不算）
    assert leek["file_count"] == 3
    assert leek["backup_count"] == 2  # 1 个 *_backup-* 目录 + 1 个 *.bak-* 文件
    expected_bytes = (
        (env.leek_main / "report.html").stat().st_size
        + (env.leek_main / "report.png").stat().st_size
        + (env.leek_main / "_data" / "meta.json").stat().st_size
    )
    assert leek["bytes"] == expected_bytes
    assert leek["truncated"] is False
    assert leek["error"] is None

    assert subdirs["research"]["file_count"] == 1
    assert subdirs["research"]["backup_count"] == 0
    assert subdirs["national_team"]["file_count"] == 1


def test_scan_truncation(env):
    many = env.out / "个股研究" / "A股" / "600001.SH-2026-01-02"
    many.mkdir(parents=True)
    for i in range(6):
        (many / f"f{i}.md").write_text("x", encoding="utf-8")
    env.monkeypatch.setattr(sm, "MAX_SCAN_ENTRIES", 3)

    body = _payload(env)
    subdirs = {s["key"]: s for s in body["stats"]["subdirs"]}
    assert subdirs["research"]["truncated"] is True
    assert subdirs["research"]["file_count"] <= 3


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------
def _insert_leek_day(date: str, dir_path: Path, status: str = "degraded"):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO leek_days(date,status,dir_path,created_at) VALUES(?,?,?,?)",
            (date, status, str(dir_path), "2026-12-10T16:00:00"),
        )


def test_leek_index_uses_ledger_and_urls(env):
    _insert_leek_day("2026-12-10", env.leek_main)
    leek = _payload(env)["indexes"]["leek"]
    assert leek["date"] == "2026-12-10"
    assert leek["status"] == "degraded"
    assert leek["in_ledger"] is True
    assert leek["online"] is True
    assert leek["html_url"] == "/api/leek/days/2026-12-10/html"
    assert leek["png_url"] == "/api/leek/days/2026-12-10/png"
    assert leek["note"] is None


def test_leek_index_archive_only_is_not_online(env):
    _insert_leek_day("2026-12-10", env.leek_main)
    archive_only = env.out / "韭菜指数" / "2026-12-11-全天"
    _write(archive_only / "report.html", "<html>archived</html>")

    leek = _payload(env)["indexes"]["leek"]
    assert leek["date"] == "2026-12-11"
    assert leek["status"] == "archived"
    assert leek["in_ledger"] is False
    assert leek["online"] is False
    assert leek["html_url"] is None and leek["png_url"] is None
    assert "仅归档，未入台账" in leek["note"]


def test_national_team_index_from_db(env):
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO national_team_runs(id,trigger,status,share_date,started_at,html_path) "
            "VALUES(?,?,?,?,?,?)",
            ("run-1", "auto", "succeeded", "2026-12-09",
             "2026-12-09T23:49:04+08:00", str(env.nt_html)),
        )
    nt = _payload(env)["indexes"]["national_team"]
    assert nt["available"] is True
    assert nt["html_url"] == "/api/national-team/latest/html"
    assert nt["run_id"] == "run-1"
    assert nt["share_date"] == "2026-12-09"
    assert nt["archive_path"] == str(env.nt_html)
    assert nt["note"] is None


def test_national_team_archive_only_has_no_link(env):
    nt = _payload(env)["indexes"]["national_team"]
    assert nt["available"] is False
    assert nt["html_url"] is None
    assert nt["archive_path"] == str(env.out / "国家队持仓" / "2026-12-09")
    assert "未入台账" in nt["note"]


def test_reports_index_latest_five_desc(env):
    with db.connect() as conn:
        for i in range(1, 8):
            conn.execute(
                "INSERT INTO reports(id,code,market,name,report_date,title,source,version,is_latest) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (f"r{i}", "600000.SH", "A股", f"公司{i}", f"2026-12-0{i}",
                 "标题", "workshop", 1, 1),
            )
        # 非最新版且日期更晚 → 不应出现在索引
        conn.execute(
            "INSERT INTO reports(id,code,market,name,report_date,title,source,version,is_latest) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("old", "600000.SH", "A股", "旧版", "2026-12-31", "标题", "workshop", 1, 0),
        )

    reports = _payload(env)["indexes"]["reports"]
    assert reports["total"] == 8
    latest = reports["latest"]
    assert len(latest) == 5
    assert [r["report_date"] for r in latest] == [
        "2026-12-07", "2026-12-06", "2026-12-05", "2026-12-04", "2026-12-03",
    ]
    for item in latest:
        assert item["detail_url"] == f"/reports/{item['id']}"
        assert set(item) == {"id", "name", "code", "report_date", "source", "detail_url"}


def test_db_stats_counts(env):
    _insert_leek_day("2026-12-10", env.leek_main)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO reports(id,code,market,name,report_date,title,source,version,is_latest) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("r1", "600000.SH", "A股", "公司", "2026-12-01", "标题", "workshop", 1, 1),
        )
    db_stats = _payload(env)["stats"]["db"]
    assert db_stats["available"] is True
    assert db_stats["tables"]["reports"]["count"] == 1
    assert db_stats["tables"]["leek_days"]["count"] == 1
    assert db_stats["tables"]["national_team_runs"]["count"] == 0


# ---------------------------------------------------------------------------
# reveal：白名单 / 穿越 / 缺头 / 不可打开项（opener 全部打桩，绝不弹窗）
# ---------------------------------------------------------------------------
def test_reveal_requires_json_and_custom_header(env):
    r = env.client.post("/api/system-map/reveal", json={"key": "out_root"})
    assert r.status_code == 400  # 缺 X-VOS-Action
    assert env.opened == []

    r = _reveal(env, "out_root", extra_headers={"X-VOS-Action": "nope"})
    assert r.status_code == 400

    r = env.client.post(
        "/api/system-map/reveal", content='{"key":"out_root"}',
        headers={"X-VOS-Action": "reveal"})
    assert r.status_code == 400  # 缺 JSON Content-Type

    r = env.client.post(
        "/api/system-map/reveal", content='{"key":"out_root"}',
        headers={"X-VOS-Action": "reveal", "Content-Type": "text/plain"})
    assert r.status_code == 400

    r = env.client.post(
        "/api/system-map/reveal", content="not-json",
        headers={"X-VOS-Action": "reveal", "Content-Type": "application/json"})
    assert r.status_code == 400

    r = _reveal(env, key=None, content='{"nope":1}')
    assert r.status_code == 400

    assert env.opened == []


def test_reveal_rejects_unknown_traversal_and_absolute(env):
    for key in ("unknown_key", "../", "..\\..\\Windows", "C:\\Windows",
                "out_leek/../../..", "data_dir"):
        r = _reveal(env, key)
        assert r.status_code in (400, 403), (key, r.status_code, r.text)
    # data_dir 明确为 403（已知但不可打开）
    r = _reveal(env, "data_dir")
    assert r.status_code == 403
    assert "凭据" in r.json()["detail"]
    assert env.opened == []


def test_reveal_missing_path_404(env):
    import shutil
    shutil.rmtree(env.out / "国家队持仓")
    r = _reveal(env, "out_national_team")
    assert r.status_code == 404
    assert env.opened == []


def test_reveal_success_and_open_failure(env):
    r = _reveal(env, "out_root")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["key"] == "out_root"
    assert body["path"] == str(env.out)
    assert env.opened == [env.out]

    env.monkeypatch.setattr(sm, "open_path", lambda path, **kw: False)
    r = _reveal(env, "out_root")
    assert r.status_code == 500


# ---------------------------------------------------------------------------
# 不泄密：secrets.json 内容绝不出现在任何响应中
# ---------------------------------------------------------------------------
def test_response_never_contains_secrets(env):
    raw = env.client.get("/api/system-map")
    assert raw.status_code == 200
    text = raw.text
    body = raw.json()
    # 密钥内容绝不出现在响应文本或 JSON 序列化结果中
    assert SECRET_CANARY not in text
    assert SECRET_CANARY not in json.dumps(body, ensure_ascii=False)

    # data_dir 的 roots 条目只说明“含凭据”，不提供打开/下载
    data_root = next(r for r in body["roots"] if r["key"] == "data_dir")
    assert data_root["open"] is False and data_root["contains_credentials"] is True

    # 不提供任意文件下载面：data_dir / secrets 都不是合法 doc key
    assert env.client.get("/api/system-map/doc/data_dir").status_code == 404
    assert env.client.get("/api/system-map/doc/secrets").status_code == 404


# ---------------------------------------------------------------------------
# 文档白名单与越界
# ---------------------------------------------------------------------------
def test_doc_get_whitelist(env):
    r = env.client.get("/api/system-map/doc/buffett_skill")
    assert r.status_code == 200, r.text
    assert "# SKILL 测试" in r.text
    assert r.headers["content-type"].startswith("text/markdown")

    for key in ("leek_scoring", "leek_skill", "dividend_framework", "tato_architecture"):
        assert env.client.get(f"/api/system-map/doc/{key}").status_code == 200

    # 未知 key / 目录穿越 / 非文档 key 一律 404
    assert env.client.get("/api/system-map/doc/unknown").status_code == 404
    assert env.client.get("/api/system-map/doc/%2E%2E").status_code == 404
    assert env.client.get("/api/system-map/doc/data_dir").status_code == 404


def test_doc_oversize_and_missing(env):
    skill = (env.tato / "估值skills（持续更新）" / "巴菲特skills-改良版"
             / "skills" / "buffett" / "SKILL.md")
    skill.write_bytes(b"x" * (sm.DOC_MAX_BYTES + 1))
    assert env.client.get("/api/system-map/doc/buffett_skill").status_code == 403

    skill.unlink()
    assert env.client.get("/api/system-map/doc/buffett_skill").status_code == 404


def test_doc_validation_rejects_outside_vault_and_bad_type(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    (vault / "x").mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    inside_json = vault / "x" / "bad.json"
    inside_json.write_text("{}", encoding="utf-8")
    big = vault / "x" / "big.md"
    big.write_bytes(b"x" * (sm.DOC_MAX_BYTES + 1))
    monkeypatch.setattr(sm, "DOC_SPECS", (
        ("outside", "外部", lambda s: outside),
        ("badtype", "错类型", lambda s: inside_json),
        ("big", "超大", lambda s: big),
        ("missing", "缺失", lambda s: vault / "nope.md"),
    ))
    settings = Settings(vault_root=str(vault))

    with pytest.raises(PermissionError):
        sm.resolve_doc("outside", settings)
    with pytest.raises(PermissionError):
        sm.resolve_doc("badtype", settings)
    with pytest.raises(PermissionError):
        sm.resolve_doc("big", settings)
    with pytest.raises(FileNotFoundError):
        sm.resolve_doc("missing", settings)
    with pytest.raises(KeyError):
        sm.resolve_doc("nope", settings)


# ---------------------------------------------------------------------------
# GET 只读：任何读取不改动文件
# ---------------------------------------------------------------------------
def _snapshot(root: Path) -> dict:
    snap = {}
    for p in root.rglob("*"):
        if p.is_file():
            st = p.stat()
            snap[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns)
    return snap


def test_gets_are_read_only(env):
    before = _snapshot(env.vault)
    assert env.client.get("/api/system-map").status_code == 200
    assert env.client.get("/api/system-map/doc/buffett_skill").status_code == 200
    assert env.client.get("/api/modules").status_code == 200
    after = _snapshot(env.vault)
    assert after == before
