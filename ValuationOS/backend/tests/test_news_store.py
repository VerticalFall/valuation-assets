# -*- coding: utf-8 -*-
"""资讯存储/健康/速览/按日/覆盖/feed/台账离线测试（临时 SQLite，不联网）。"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import app.db as db
from app.services import news_store as store

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "news-test.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path)


def _digest(source, day, body="内容", item_count=0, items=None,
            parse_status="ok", upstream="ok", is_adapter=False):
    return store.upsert_digest(
        source, day, title=f"{source} {day}", body_md=body,
        item_count=item_count, parse_status=parse_status,
        upstream_status=upstream, is_adapter=is_adapter, items=items or [])


def _src_rows() -> dict[str, dict]:
    return {s["source_key"]: s for s in store._source_rows()}


def test_sources_core_two_plus_archive_and_no_reinsert(env):
    rows = _src_rows()
    assert set(rows) >= {"aihot", "trendradar", "daily_picks"}
    assert rows["daily_picks"]["kind"] == "editorial_picks_archive"
    assert rows["daily_picks"]["cadence"] == "frozen"
    assert rows["daily_picks"]["enabled"] == 0
    assert rows["trendradar"]["name"] == "世界新闻（TrendRadar）"
    assert rows["trendradar"]["kind"] == "hotlist_snapshot"
    assert "AI Hot 官方" in rows["aihot"]["attribution"]
    assert "newsnow" in rows["trendradar"]["attribution"]
    # 已删除源不会被 ensure_sources 重插
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO news_sources(source_key,name,kind,enabled) "
            "VALUES('xtweets','X-Tweets','daily_report',1)")
        conn.execute("DELETE FROM news_sources WHERE source_key='xtweets'")
    store.ensure_sources()
    assert "xtweets" not in _src_rows()


def test_upsert_idempotent_and_items_replaced(env):
    items = [{"title": "A", "summary": "a", "company_matches": []},
             {"title": "B", "summary": "b", "company_matches": []}]
    r1 = _digest("trendradar", "2026-12-08", body="正文1", item_count=2, items=items)
    assert r1["action"] == "inserted"
    r2 = _digest("trendradar", "2026-12-08", body="正文1", item_count=2, items=items)
    assert r2["action"] == "skipped"
    d = store.digest_payload("trendradar", "2026-12-08")
    assert len(d["items"]) == 2

    # hash 变化 → 更新且条目替换（不重复）
    r3 = _digest("trendradar", "2026-12-08", body="正文2", item_count=1,
                 items=[{"title": "C"}])
    assert r3["action"] == "updated"
    d = store.digest_payload("trendradar", "2026-12-08")
    assert len(d["items"]) == 1 and d["items"][0]["title"] == "C"
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) n FROM news_digests").fetchone()["n"] == 1


def test_same_hash_partial_reparsed_but_ok_skipped(env):
    r1 = _digest("trendradar", "2026-12-08", body="x", parse_status="partial")
    assert r1["action"] == "inserted"
    r2 = _digest("trendradar", "2026-12-08", body="x", parse_status="partial")
    assert r2["action"] == "updated"     # partial 允许重试
    r3 = _digest("trendradar", "2026-12-08", body="x", parse_status="ok")
    assert r3["action"] == "updated"
    r4 = _digest("trendradar", "2026-12-08", body="x", parse_status="ok")
    assert r4["action"] == "skipped"


def test_adapter_digest_protected_from_repo_overwrite(env):
    _digest("aihot", "2026-12-10", body="api", is_adapter=True,
            upstream="api_ok", item_count=1)
    r = _digest("aihot", "2026-12-10", body="repo")
    assert r["action"] == "protected"
    d = store.digest_payload("aihot", "2026-12-10")
    assert d["body_md"] == "api" and d["meta"]["is_adapter"] is True


def test_health_only_two_core_plus_archive(env):
    _digest("aihot", "2026-10-31", item_count=12)
    _digest("trendradar", "2026-12-08", item_count=53)
    _digest("daily_picks", "2026-12-08", item_count=5)
    # 模拟清理前遗留的已删源行：不得出现在 health
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO news_digests(source,date,title,body_md,body_hash,"
            "fetched_at,item_count,parse_status,upstream_status,is_adapter) "
            "VALUES('xtweets','2026-12-10','x','x','h','t',12,'ok','ok',0)")

    hp = store.health_payload(now=NOW)
    by_key = {s["source"]: s for s in hp["sources"]}
    assert set(by_key) == {"aihot", "trendradar"}
    assert "daily_picks" not in by_key and "xtweets" not in by_key
    assert "system_health" not in hp
    assert hp["available"] is True

    aihot = by_key["aihot"]
    assert aihot["status"] == "retired"
    assert aihot["latest_date"] == "2026-10-31"
    assert aihot["lag_days"] == 40
    assert hp["ai_hot"]["repo_latest"] == "2026-10-31"
    assert hp["ai_hot"]["adapter_date"] is None
    assert "停更" in hp["ai_hot"]["repo_note"]

    tr = by_key["trendradar"]
    assert tr["status"] == "lagging"
    assert tr["lag_days"] == 2
    assert "2026-12-09" in tr["gaps"]
    assert tr["name"] == "世界新闻（TrendRadar）"

    archive = {s["source"]: s for s in hp["archive"]}
    assert archive["daily_picks"]["archive"] is True
    assert archive["daily_picks"]["derived"] is True
    assert archive["daily_picks"]["latest_date"] == "2026-12-08"
    assert archive["daily_picks"]["digest_days"] == 1


def test_adapter_date_takes_priority_and_status_recovers(env):
    _digest("aihot", "2026-10-31", item_count=12)
    _digest("aihot", "2026-12-10", body="api-md", item_count=12,
            upstream="api_ok", is_adapter=True)
    store.update_state("aihot_adapter", {"status": "ok", "date": "2026-12-10"})
    hp = store.health_payload(now=NOW)
    aihot = [s for s in hp["sources"] if s["source"] == "aihot"][0]
    assert aihot["status"] == "fresh"
    assert aihot["latest_date"] == "2026-12-10"
    assert aihot["upstream_status"] == "ok"
    assert hp["ai_hot"]["adapter_date"] == "2026-12-10"
    assert hp["ai_hot"]["repo_latest"] == "2026-10-31"


def test_no_data_available_false(env):
    hp = store.health_payload(now=NOW)
    assert hp["available"] is False
    assert len(hp["sources"]) == 2
    assert all(s["status"] == "error" for s in hp["sources"])
    assert hp["archive"][0]["latest_date"] is None
    today = store.today_payload(limit=5)
    assert today["available"] is False and today["items"] == []
    days = store.days_payload(limit=30, now=NOW)
    assert days["available"] is False
    assert all(d["status"] == "missing" for d in days["items"])
    cov = store.coverage_payload(now=NOW)
    assert cov["available"] is False
    assert all(s["present_days"] == 0 for s in cov["sources"])
    feed = store.feed_payload()
    assert feed["available"] is False and feed["items"] == []


def test_today_core_only_round_robin(env):
    _digest("daily_picks", "2026-12-10", item_count=2,
            items=[{"title": "精选A"}, {"title": "精选B"}])
    _digest("aihot", "2026-12-10", item_count=2, is_adapter=True,
            upstream="api_ok",
            items=[{"title": "AI1", "summary": "a"}, {"title": "AI2", "summary": "b"}])
    _digest("trendradar", "2026-12-10", item_count=1,
            items=[{"title": "热搜", "summary": None}])
    body = store.today_payload(limit=5)
    assert body["available"] is True and body["date"] == "2026-12-10"
    titles = [i["title"] for i in body["items"]]
    assert titles == ["AI1", "热搜", "AI2"]
    assert all(i["source"] != "daily_picks" for i in body["items"])

    # 只有归档精选时，核心速览应为空
    with db.connect() as conn:
        conn.execute("DELETE FROM news_digests WHERE source IN ('aihot','trendradar')")
        conn.execute("DELETE FROM news_items WHERE source IN ('aihot','trendradar')")
    body2 = store.today_payload(limit=5)
    assert body2["available"] is False and body2["items"] == []


def test_days_default_core_and_explicit_range(env):
    _digest("trendradar", "2026-12-08", item_count=53)
    _digest("aihot", "2026-12-08", item_count=10)
    _digest("daily_picks", "2026-12-08", item_count=5)
    days = store.days_payload(
        from_date="2026-12-08", to_date="2026-12-10", now=NOW)
    assert days["from"] == "2026-12-08" and days["to"] == "2026-12-10"
    assert days["sources"] == ["aihot", "trendradar"]
    assert [d["date"] for d in days["items"]] == [
        "2026-12-10", "2026-12-09", "2026-12-08"]
    by_date = {d["date"]: d for d in days["items"]}
    assert by_date["2026-12-09"]["status"] == "missing"
    assert by_date["2026-12-09"]["gaps"] == ["aihot", "trendradar"]
    assert by_date["2026-12-08"]["status"] == "complete"
    assert by_date["2026-12-08"]["counts"] == {"aihot": 10, "trendradar": 53}
    assert by_date["2026-12-08"]["total"] == 63
    assert "daily_picks" not in by_date["2026-12-08"]["counts"]

    # 默认窗口 366 天，能覆盖最早数据（不依赖 30 天窗口）
    _digest("trendradar", "2026-07-03", item_count=1)
    full = store.days_payload(limit=366, now=NOW)
    assert len(full["items"]) == 366
    assert any(d["date"] == "2026-07-03" for d in full["items"])


def test_days_sources_filter_archive_and_validation(env):
    _digest("trendradar", "2026-12-10", item_count=3)
    _digest("daily_picks", "2026-12-10", item_count=2,
            items=[{"title": "p1"}, {"title": "p2"}])
    one = store.days_payload(from_date="2026-12-10", to_date="2026-12-10",
                             sources="trendradar", now=NOW)
    assert one["items"][0]["counts"] == {"trendradar": 3}
    # gaps 只针对请求的来源（aihot 未请求，不算缺口）
    assert one["items"][0]["gaps"] == []
    assert one["items"][0]["present"] == ["trendradar"]

    with pytest.raises(ValueError):
        store.days_payload(sources="daily_picks", now=NOW)
    arch = store.days_payload(from_date="2026-12-10", to_date="2026-12-10",
                              sources="daily_picks", archive=True, now=NOW)
    assert arch["archive_included"] is True
    assert arch["items"][0]["counts"] == {"daily_picks": 2}

    with pytest.raises(ValueError):
        store.days_payload(sources="xtweets", now=NOW)
    with pytest.raises(ValueError):
        store.days_payload(sources="nope", now=NOW)
    with pytest.raises(ValueError):
        store.days_payload(from_date="2026-12-11", to_date="2026-12-10", now=NOW)
    with pytest.raises(ValueError):
        store.days_payload(from_date="2025-01-01", to_date="2026-12-10", now=NOW)


def test_coverage_matches_db(env):
    _digest("aihot", "2026-12-08", item_count=4)
    _digest("aihot", "2026-12-10", item_count=6)
    _digest("trendradar", "2026-12-08", item_count=3)
    _digest("daily_picks", "2026-12-08", item_count=5)
    _digest("daily_picks", "2026-12-10", item_count=5)
    cov = store.coverage_payload(now=NOW)
    by_key = {s["source"]: s for s in cov["sources"]}
    aihot = by_key["aihot"]
    assert (aihot["first_date"], aihot["last_date"]) == ("2026-12-08", "2026-12-10")
    assert aihot["present_days"] == 2 and aihot["span_days"] == 3
    assert aihot["missing_days"] == ["2026-12-09"]
    assert aihot["coverage"] == round(2 / 3, 4)
    assert aihot["item_count"] == 10
    tr = by_key["trendradar"]
    assert tr["present_days"] == 1 and tr["missing_count"] == 0
    assert tr["coverage"] == 1.0
    archive = {s["source"]: s for s in cov["archive"]}
    picks = archive["daily_picks"]
    assert picks["archive"] is True and picks["derived"] is True
    assert picks["missing_days"] == ["2026-12-09"]
    assert picks["present_days"] == 2
    # 与 DB 直接核对
    with db.connect() as conn:
        db_days = {r["date"] for r in conn.execute(
            "SELECT date FROM news_digests WHERE source='aihot'")}
    assert db_days == {"2026-12-08", "2026-12-10"}
    present = {d for d in ["2026-12-08", "2026-12-09", "2026-12-10"]} - db_days
    assert set(aihot["missing_days"]) == present


def test_feed_archive_and_filters(env):
    items = [
        {"title": "英伟达资本开支", "summary": "AI 算力",
         "company_matches": [{"name": "英伟达", "code": "NVDA",
                              "report_ids": ["r1"], "has_report": True}]},
        {"title": "某公司发布新品", "summary": "与英伟达无关? 不，这里也有英伟达",
         "company_matches": []},
        {"title": "另一条", "summary": "无公司",
         "company_matches": []},
    ]
    _digest("trendradar", "2026-12-08", item_count=3, items=items)
    _digest("daily_picks", "2026-12-08", item_count=1,
            items=[{"title": "精选条目", "summary": "归档"}])
    out = store.feed_payload(q="英伟达")
    assert out["available"] is True
    assert out["total"] == 2
    assert all(i["source"] != "daily_picks" for i in out["items"])

    archived = store.feed_payload(q="归档", archive=True)
    assert archived["total"] == 1
    assert archived["items"][0]["source"] == "daily_picks"

    # 归档源未显式 archive：store 层兜底返回空
    blocked = store.feed_payload(source="daily_picks")
    assert blocked["available"] is False and blocked["items"] == []

    co = store.feed_payload(company_only=True)
    assert co["total"] == 1
    assert co["items"][0]["company_matches"][0]["code"] == "NVDA"

    by_source = store.feed_payload(source="trendradar", limit=1, offset=0)
    assert by_source["total"] == 3 and len(by_source["items"]) == 1
    assert by_source["counts"] == {"trendradar": 3}

    by_date = store.feed_payload(date="2026-12-09")
    assert by_date["available"] is False and by_date["total"] == 0


def test_digest_payload_unknown_and_archive_meta(env):
    assert store.digest_payload("trendradar", "2026-12-08") is None
    assert store.digest_payload("nope", "2026-12-08") is None
    assert store.digest_payload("trendradar", "not-a-date") is None
    _digest("daily_picks", "2026-12-08", item_count=1,
            items=[{"title": "精选"}])
    d = store.digest_payload("daily_picks", "2026-12-08")
    assert d["meta"]["archive"] is True and d["meta"]["derived"] is True
    assert len(d["items"]) == 1


def test_runs_ledger_and_backfill_isolation(env):
    manual_id = store.start_run("manual")
    store.finish_run(manual_id, "succeeded", "done", None, {"a": 1})
    manual = store.last_run()
    assert manual["id"] == manual_id
    usable = store.last_usable_finished_at()
    assert usable == manual["finished_at"]

    # 回补运行：单独记账，不进入常规判定
    backfill_id = store.start_run(store.BACKFILL_TRIGGER)
    store.finish_run(backfill_id, "succeeded", "done", None,
                     {"source": "aihot", "dates": 39})
    assert store.last_run()["id"] == manual_id
    assert [r["id"] for r in store.runs_today(manual["started_at"][:10])] == [manual_id]
    assert store.last_usable_finished_at() == usable
    assert all(r["trigger"] != "backfill" for r in store.list_runs(10))
    all_runs = store.list_runs(10, include_backfill=True)
    assert all_runs[0]["id"] == backfill_id
    assert all_runs[0]["trigger"] == "backfill"

    # 回补运行不阻止 23:30 重试判定（runs_today 为空 → 应重试）
    with db.connect() as conn:
        conn.execute("DELETE FROM news_sync_runs WHERE id=?", (manual_id,))
    assert store.runs_today(manual["started_at"][:10]) == []


def test_mark_interrupted_and_finish(env):
    run_id = store.start_run("manual")
    assert store.last_run()["status"] == "running"
    assert store.mark_interrupted("重启") == 1
    assert store.last_run()["status"] == "failed"
    assert store.last_usable_finished_at() is None
    store.finish_run(run_id, "succeeded", "done", None, {"a": 1})
    # finish 覆盖 running 已变 failed 的记录也允许（幂等收尾）
    assert store.last_run()["status"] == "succeeded"
    assert store.last_usable_finished_at() is not None
    assert store.list_runs(5)[0]["summary"] == {"a": 1}
