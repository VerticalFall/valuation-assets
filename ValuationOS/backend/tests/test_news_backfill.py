# -*- coding: utf-8 -*-
"""资讯回补脚本离线测试：幂等 / 官方覆盖 rawdb / AI-HOT 最新状态不被污染 /
回补台账与常规 runs_today / last_usable 分离。

全部 mock 网络（fetch 注入），不联网。
"""
from __future__ import annotations

import importlib.util
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.db as db
from app.services import news_store as store
from app.services import news_sync

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BACKFILL = _load("news_backfill_script", ROOT / "scripts" / "news_backfill.py")


def _matcher():
    return SimpleNamespace(match=lambda text: [])


def _payload(day: str, n: int = 2) -> dict:
    return {
        "schemaVersion": 1,
        "report": {
            "date": day,
            "generatedAt": f"{day}T00:00:00Z",
            "attribution": {"name": "AIHOT",
                            "url": f"https://aihot.news/daily/{day}"},
            "sections": [{"label": "行业动态", "items": [
                {"id": f"{day}-{i}", "title": f"{day} 条目{i}",
                 "summary": "摘要", "source": {"name": "来源"},
                 "links": {"original": f"https://example.com/{day}/{i}"}}
                for i in range(n)
            ]}],
        },
    }


def _rawdb(titles: list[str]) -> bytes:
    fd, name = tempfile.mkstemp(suffix=".db")
    import os
    os.close(fd)
    try:
        conn = sqlite3.connect(name)
        conn.executescript(
            "CREATE TABLE platforms(id TEXT PRIMARY KEY, name TEXT);"
            "CREATE TABLE news_items(id INTEGER PRIMARY KEY, title TEXT, "
            "platform_id TEXT, rank INTEGER, url TEXT, last_crawl_time TEXT);"
            "CREATE TABLE crawl_records(id INTEGER PRIMARY KEY, crawl_time TEXT, "
            "total_items INTEGER);")
        conn.execute("INSERT INTO platforms VALUES('weibo','微博')")
        for i, title in enumerate(titles, 1):
            conn.execute(
                "INSERT INTO news_items(title,platform_id,rank,url,last_crawl_time) "
                "VALUES(?,?,?,?,?)",
                (title, "weibo", i, f"https://example.com/t{i}", "10:07"))
        conn.execute(
            "INSERT INTO crawl_records(crawl_time,total_items) VALUES('10:07',?)",
            (len(titles),))
        conn.commit()
        conn.close()
        return Path(name).read_bytes()
    finally:
        try:
            Path(name).unlink()
        except OSError:
            pass


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "news-backfill.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    monkeypatch.setattr(news_sync, "COMPANY_CACHE_FILE",
                        tmp_path / "company_list.json")
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path)


def _counts() -> tuple[int, int]:
    with db.connect() as conn:
        digests = conn.execute(
            "SELECT COUNT(*) n FROM news_digests").fetchone()["n"]
        items = conn.execute("SELECT COUNT(*) n FROM news_items").fetchone()["n"]
    return int(digests), int(items)


def test_parse_range_validation():
    assert BACKFILL.parse_range("2026-11-01", "2026-11-03") == [
        "2026-11-01", "2026-11-02", "2026-11-03"]
    with pytest.raises(ValueError):
        BACKFILL.parse_range("2026-11-03", "2026-11-01")
    with pytest.raises(ValueError):
        BACKFILL.parse_range("2026/11/01", "2026-11-03")
    with pytest.raises(ValueError):
        BACKFILL.parse_range("2024-01-01", "2026-12-10")


def test_aihot_apply_idempotent_and_ledger_isolation(env):
    days = ["2026-11-01", "2026-11-02"]
    out = BACKFILL.backfill_run(
        "aihot", days, apply=True, delay=0.3,
        fetch_aihot=lambda d: _payload(d, n=2), matcher=_matcher())
    assert out["status"] == "succeeded"
    assert out["summary"]["counts"]["inserted"] == 2
    assert out["summary"]["counts"]["failed"] == 0

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date,is_adapter,upstream_status,item_count FROM news_digests "
            "WHERE source='aihot' ORDER BY date").fetchall()
    assert [r["date"] for r in rows] == days
    assert all(r["is_adapter"] == 1 for r in rows)
    assert all(r["upstream_status"] == "api_backfill" for r in rows)
    assert sum(r["item_count"] for r in rows) == 4
    assert _counts() == (2, 4)
    for day in days:
        assert (env.tmp / "news" / "adapter" / "aihot" / f"{day}.md").exists()
    # 不写 aihot_adapter 最新状态
    assert store.load_state().get("aihot_adapter") is None

    # 台账分离：回补单独记账，不进常规判定
    with db.connect() as conn:
        runs = conn.execute(
            "SELECT trigger,status FROM news_sync_runs").fetchall()
    assert [(r["trigger"], r["status"]) for r in runs] == [("backfill", "succeeded")]
    assert store.list_runs() == []
    assert store.list_runs(include_backfill=True)[0]["trigger"] == "backfill"
    assert store.runs_today(store.now_iso()[:10]) == []
    assert store.last_usable_finished_at() is None
    assert store.last_run() is None

    # 幂等：重复执行 skipped，不重复写入
    out2 = BACKFILL.backfill_run(
        "aihot", days, apply=True, delay=0.3,
        fetch_aihot=lambda d: _payload(d, n=2), matcher=_matcher())
    assert out2["status"] == "succeeded"
    assert out2["summary"]["counts"]["skipped"] == 2
    assert _counts() == (2, 4)


def test_aihot_backfill_does_not_rewrite_existing_ok_digest(env):
    store.upsert_digest(
        "aihot", "2026-11-01", title="既有旧稿", body_md="# 旧稿\n",
        item_count=5, parse_status="ok", upstream_status="ok",
        is_adapter=False, items=[{"title": f"旧{i}"} for i in range(5)])

    def fetch(day):
        raise AssertionError("既有 ok digest 不应再请求按日 API")

    out = BACKFILL.backfill_run(
        "aihot", ["2026-11-01"], apply=True, delay=0.3,
        fetch_aihot=fetch, matcher=_matcher())
    assert out["status"] == "succeeded"
    assert out["summary"]["counts"]["skipped"] == 1
    d = store.digest_payload("aihot", "2026-11-01")
    assert d["body_md"] == "# 旧稿\n" and len(d["items"]) == 5
    assert d["meta"]["is_adapter"] is False


def test_aihot_backfill_does_not_pollute_latest_adapter_state(env):
    store.upsert_digest(
        "aihot", "2026-12-10", title="今日", body_md="# 今日\n",
        item_count=1, parse_status="ok", upstream_status="api_ok",
        is_adapter=True, items=[{"title": "最新条目"}])
    store.update_state("aihot_adapter", {
        "status": "ok", "date": "2026-12-10", "checked_at": store.now_iso(),
    })
    out = BACKFILL.backfill_run(
        "aihot", ["2026-11-30", "2026-12-01"], apply=True, delay=0.3,
        fetch_aihot=lambda d: _payload(d, n=1), matcher=_matcher())
    assert out["status"] == "succeeded"
    state = store.load_state()
    assert state["aihot_adapter"]["date"] == "2026-12-10"
    hp = store.health_payload()
    aihot = [s for s in hp["sources"] if s["source"] == "aihot"][0]
    assert aihot["latest_date"] == "2026-12-10"
    assert hp["ai_hot"]["adapter_date"] == "2026-12-10"


def test_aihot_date_mismatch_recorded_as_failed(env):
    def fetch(day):
        return _payload("2026-11-05", n=1)

    out = BACKFILL.backfill_run(
        "aihot", ["2026-11-01"], apply=True, delay=0.3,
        fetch_aihot=fetch, matcher=_matcher())
    assert out["status"] == "failed"
    assert out["summary"]["results"][0]["action"] == "failed"
    assert "不一致" in out["summary"]["results"][0]["error"]
    assert _counts() == (0, 0)


def test_trendradar_rawdb_official_present_and_overwrite(env):
    store.upsert_digest(
        "trendradar", "2026-12-08", title="官方日报", body_md="# 官方\n",
        item_count=1, parse_status="ok", upstream_status="ok",
        items=[{"title": "官方条目"}])

    def fetch_raw(day):
        if day == "2026-12-08":
            raise AssertionError("官方已存在时不应访问 rawdb")
        return _rawdb(["补录热榜一", "补录热榜二"])

    out = BACKFILL.backfill_run(
        "trendradar", ["2026-12-08", "2026-12-09"], apply=True, delay=0.3,
        fetch_raw=fetch_raw, matcher=_matcher())
    assert out["status"] == "succeeded"
    counts = out["summary"]["counts"]
    assert counts["official_present"] == 1 and counts["inserted"] == 1

    d = store.digest_payload("trendradar", "2026-12-09")
    assert d["meta"]["upstream_status"] == "rawdb_backfill"
    assert "原始热榜补录（rawdb_backfill）" in d["body_md"]
    assert len(d["items"]) == 2
    assert d["items"][0]["platform"] == "微博"
    assert d["items"][0]["rank"] == 1
    assert (env.tmp / "news" / "vault" / "trendradar" / "2026-12-09.md").exists()
    # 官方日报原样保留
    assert store.digest_payload("trendradar", "2026-12-08")["meta"][
        "upstream_status"] == "ok"

    # 官方 md 后到 → 覆盖 rawdb（常规同步同路径写入）
    action = store.upsert_digest(
        "trendradar", "2026-12-09", title="官方日报 12-09",
        body_md="# 官方 12-09\n\n## 🔥 热点话题\n\n1. [官](https://a.com)  `微博 · #1 · 10:08`\n",
        item_count=1, parse_status="ok", upstream_status="ok",
        items=[{"title": "官"}])
    assert action["action"] == "updated"
    after = store.digest_payload("trendradar", "2026-12-09")
    assert after["meta"]["upstream_status"] == "ok"
    assert "rawdb_backfill" not in after["body_md"]


def test_trendradar_missing_and_schema_degraded(env):
    def fetch_raw(day):
        if day == "2026-12-10":
            raise BACKFILL.UpstreamMissing("HTTP 404")
        return b"not a sqlite file"

    out = BACKFILL.backfill_run(
        "trendradar", ["2026-12-09", "2026-12-10"], apply=True, delay=0.3,
        fetch_raw=fetch_raw, matcher=_matcher())
    assert out["status"] == "degraded"
    counts = out["summary"]["counts"]
    assert counts["skipped_schema"] == 1 and counts["missing_upstream"] == 1
    actions = {r["date"]: r["action"] for r in out["summary"]["results"]}
    assert actions == {"2026-12-09": "skipped_schema",
                       "2026-12-10": "missing_upstream"}
    assert _counts() == (0, 0)
    run = store.list_runs(include_backfill=True)[0]
    assert run["status"] == "degraded"


def test_dry_run_writes_nothing(env):
    out = BACKFILL.backfill_run(
        "aihot", ["2026-11-01"], apply=False, delay=0.3,
        fetch_aihot=lambda d: _payload(d, n=1))
    assert out["status"] == "dry-run"
    assert out["run_id"] is None
    assert out["summary"]["counts"]["would_apply"] == 1
    assert _counts() == (0, 0)
    assert not (env.tmp / "news").exists()
    with db.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) n FROM news_sync_runs").fetchone()["n"] == 0
