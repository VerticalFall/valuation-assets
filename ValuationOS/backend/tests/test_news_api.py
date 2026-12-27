# -*- coding: utf-8 -*-
"""资讯 API 契约测试（临时 SQLite / 临时配置，不联网）。

覆盖：健康只剩两核心源 + 归档另列；按日全量/来源过滤/已删源拒绝；
覆盖率与 DB 一致；feed/digest 归档显式读取；同步 202/409 行为不变。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.config as config
import app.db as db
from app import main as main_module
from app.routers import system as system_module
from app.services import news_brief
from app.services import news_store as store
from app.services import news_sync

TZ = ZoneInfo("Asia/Shanghai")
TODAY = datetime.now(TZ).date()
D0 = TODAY.isoformat()
D2 = (TODAY - timedelta(days=2)).isoformat()
D1 = (TODAY - timedelta(days=1)).isoformat()


def _seeded():
    store.ensure_sources()
    # 今日：归档精选 2 + AI-HOT 适配器 2
    store.upsert_digest(
        "daily_picks", D0, title="每日精选 · 今天", body_md="# 每日精选\n",
        item_count=2, upstream_status="ok",
        items=[{"title": "精选A", "summary": "a"},
               {"title": "精选B", "summary": "b"}])
    store.upsert_digest(
        "aihot", D0, title="AI HOT 日报 · 今天",
        body_md=f"# AI HOT 日报 · {D0}\n\n> lead\n",
        item_count=2, upstream_status="api_ok", is_adapter=True,
        items=[{"title": "AI-A 英伟达", "summary": "算力",
                "company_matches": [{"name": "英伟达", "code": "NVDA",
                                     "report_ids": ["r1"], "has_report": True}]},
               {"title": "AI-B", "summary": "模型"}])
    # 遗留的已删源行（模拟清理前 DB；API 必须拒绝）
    store.upsert_digest(
        "xtweets", D0, title="X 博主动态 · 今天",
        body_md="# X 博主动态\n\n> 2 位博主 · 12 条推文\n\n正文",
        item_count=12, upstream_status="ok")
    store.upsert_digest(
        "followbuilders", D0, title="AI Builders 动态 · 今天",
        body_md="# AI Builders\n\n> 11 位 builder · 27 条推文 · 1 期播客\n\n正文",
        item_count=28, upstream_status="ok")
    # 两天前：TrendRadar，两条条目（一条命中研报表公司）
    store.upsert_digest(
        "trendradar", D2, title="TrendRadar 每日热点", body_md="# TR\n",
        item_count=2, upstream_status="ok",
        items=[{"title": "华尔街投行唱多中国AI股", "summary": "英伟达被点名",
                "platform": "财联社热门", "rank": 3, "published_time": "10:08",
                "company_matches": [{"name": "英伟达", "code": "NVDA",
                                     "report_ids": ["r1"], "has_report": True}]},
               {"title": "一条无关热点", "summary": "无",
                "platform": "微博", "rank": 5, "published_time": "10:08"}])
    # 仓库旧 AI-HOT（仅用于 ai_hot.repo_latest）
    store.upsert_digest(
        "aihot", "2026-10-31", title="AI HOT 日报 · 2026-10-31",
        body_md="# old\n", item_count=12, upstream_status="ok",
        is_adapter=False, items=[])
    store.update_state("aihot_adapter", {"status": "ok", "date": D0,
                                         "checked_at": store.now_iso()})


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "news-api.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    calls: list[str] = []
    monkeypatch.setattr(system_module, "_apply_scheduler",
                        lambda task: calls.append(task))
    db.init_db()
    _seeded()
    client = TestClient(main_module.app)
    return SimpleNamespace(tmp=tmp_path, client=client, calls=calls)


def test_health_contract_two_core_plus_archive(env):
    r = env.client.get("/api/news/health")
    assert r.status_code == 200
    body = r.json()
    for key in ("available", "sources", "archive", "last_sync", "next_sync",
                "sync_running", "ai_hot", "notes"):
        assert key in body
    assert "system_health" not in body
    assert body["available"] is True
    assert body["sync_running"] is False
    assert body["next_sync"] is not None
    src = {s["source"]: s for s in body["sources"]}
    assert set(src) == {"aihot", "trendradar"}
    assert "xtweets" not in src and "followbuilders" not in src
    assert "daily_picks" not in src
    assert src["trendradar"]["status"] == "lagging"
    assert src["trendradar"]["latest_date"] == D2
    assert D1 in src["trendradar"]["gaps"]
    assert src["aihot"]["status"] == "fresh"
    assert src["aihot"]["upstream_status"] == "ok"
    assert "AI Hot 官方" in src["aihot"]["attribution"]
    assert "newsnow" in src["trendradar"]["attribution"]
    assert body["ai_hot"]["adapter_date"] == D0
    assert body["ai_hot"]["repo_latest"] == "2026-10-31"
    assert "停更" in body["ai_hot"]["repo_note"]
    assert "trend_radar" in body
    assert body["summary_next_run"] is not None
    raw = r.text
    assert "VerticalFall" not in raw and "codeload" not in raw
    archive = {s["source"]: s for s in body["archive"]}
    assert archive["daily_picks"]["archive"] is True
    assert archive["daily_picks"]["latest_date"] == D0
    # 不出现“2/4 在线”等上游失真信息
    assert all("2/4" not in n for n in body["notes"])


def test_coverage_contract_and_db_consistency(env):
    r = env.client.get("/api/news/coverage")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    src = {s["source"]: s for s in body["sources"]}
    assert set(src) == {"aihot", "trendradar"}
    archive = {s["source"]: s for s in body["archive"]}
    assert archive["daily_picks"]["archive"] is True
    with db.connect() as conn:
        for key, entry in list(src.items()) + list(archive.items()):
            rows = [r2["date"] for r2 in conn.execute(
                "SELECT date FROM news_digests WHERE source=?", (key,))]
            assert entry["present_days"] == len(rows)
            assert entry["first_date"] == (min(rows) if rows else None)
            assert entry["last_date"] == (max(rows) if rows else None)


def test_today_excludes_archive(env):
    r = env.client.get("/api/news/today", params={"limit": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True and body["date"] == D0
    sources = {i["source"] for i in body["items"]}
    assert sources == {"aihot"}
    titles = [i["title"] for i in body["items"]]
    assert titles == ["AI-A 英伟达", "AI-B"]
    for item in body["items"]:
        for field in ("source", "source_name", "date", "title", "summary",
                      "url", "company_matches", "digest_only",
                      "upstream_status"):
            assert field in item
    ai = body["items"][0]
    assert ai["is_adapter"] is True
    assert ai["upstream_status"] == "api_ok"


def test_days_full_range_sources_and_rejections(env):
    # 默认 366 天全量（不依赖 30 天窗口），7-03 可覆盖到
    r = env.client.get("/api/news/days")
    assert r.status_code == 200
    body = r.json()
    assert body["sources"] == ["aihot", "trendradar"]
    assert "AI Hot 官方" in body["sources_meta"]["aihot"]["attribution"]
    assert len(body["items"]) == 366
    assert body["from"] and body["to"] == D0
    by_date = {d["date"]: d for d in body["items"]}
    assert by_date[D1]["status"] == "missing"
    assert by_date[D1]["total"] == 0
    assert by_date[D2]["counts"]["trendradar"] == 2
    assert by_date[D2]["gaps"] == ["aihot"]
    assert by_date[D2]["upstream"]["trendradar"]["upstream_status"] == "ok"
    assert by_date[D0]["counts"]["aihot"] == 2
    assert by_date[D0]["gaps"] == ["trendradar"]
    assert "daily_picks" not in by_date[D0]["counts"]

    # 显式区间 + 来源过滤
    r = env.client.get("/api/news/days", params={
        "from": D2, "to": D0, "sources": "trendradar"})
    body = r.json()
    assert [d["date"] for d in body["items"]] == [D0, D1, D2]
    assert body["items"][-1]["counts"] == {"trendradar": 2}
    assert body["items"][-1]["gaps"] == []

    # 归档需显式 archive=1
    assert env.client.get("/api/news/days", params={
        "sources": "daily_picks"}).status_code == 400
    r = env.client.get("/api/news/days", params={
        "from": D0, "to": D0, "sources": "daily_picks", "archive": 1})
    assert r.status_code == 200
    assert r.json()["items"][0]["counts"] == {"daily_picks": 2}

    # 已删源 / 未知源 / 非法日期 / 超范围 → 400
    assert env.client.get("/api/news/days", params={
        "sources": "xtweets"}).status_code == 400
    assert env.client.get("/api/news/days", params={
        "sources": "followbuilders"}).status_code == 400
    assert env.client.get("/api/news/days", params={
        "sources": "nope"}).status_code == 400
    assert env.client.get("/api/news/days", params={
        "from": "bad"}).status_code == 400
    assert env.client.get("/api/news/days", params={
        "from": D0, "to": D2}).status_code == 400
    long_from = (TODAY - timedelta(days=400)).isoformat()
    assert env.client.get("/api/news/days", params={
        "from": long_from, "to": D0}).status_code == 400

    # limit 旧调用仍可用（7 天窗口）
    r = env.client.get("/api/news/days", params={"limit": 7})
    assert r.status_code == 200 and len(r.json()["items"]) == 7


def test_feed_search_company_only_pagination_and_rejections(env):
    r = env.client.get("/api/news/feed", params={"q": "英伟达"})
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    assert body["total"] == 2
    assert body["counts"] == {"trendradar": 1, "aihot": 1}
    assert "newsnow" in body["sources_meta"]["trendradar"]["attribution"]

    r = env.client.get("/api/news/feed", params={"company_only": 1})
    body = r.json()
    assert body["total"] == 2
    assert all(i["company_matches"] for i in body["items"])
    assert body["items"][0]["company_matches"][0]["code"] == "NVDA"

    r = env.client.get("/api/news/feed",
                       params={"date": D2, "limit": 1, "offset": 1})
    body = r.json()
    assert body["total"] == 2 and len(body["items"]) == 1
    assert body["items"][0]["title"] == "一条无关热点"
    assert body["items"][0]["rank"] == 5

    r = env.client.get("/api/news/feed", params={"date": D1})
    body = r.json()
    assert body["available"] is False and body["items"] == []

    # 默认排除归档；archive=1 显式包含
    total_default = env.client.get("/api/news/feed").json()["total"]
    total_archive = env.client.get(
        "/api/news/feed", params={"archive": 1}).json()["total"]
    assert total_archive == total_default + 2

    # 已删源一律 400；归档源需 archive=1
    assert env.client.get("/api/news/feed",
                          params={"source": "xtweets"}).status_code == 400
    assert env.client.get("/api/news/feed",
                          params={"source": "followbuilders"}).status_code == 400
    assert env.client.get("/api/news/feed",
                          params={"source": "daily_picks"}).status_code == 400
    r = env.client.get("/api/news/feed",
                       params={"source": "daily_picks", "archive": 1})
    assert r.status_code == 200 and r.json()["total"] == 2
    assert env.client.get("/api/news/feed",
                          params={"date": "bad"}).status_code == 400


def test_digest_contract_archive_and_deleted(env):
    r = env.client.get(f"/api/news/digest/trendradar/{D2}")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "trendradar" and body["date"] == D2
    assert body["body_md"].startswith("# TR")
    assert len(body["items"]) == 2
    meta = body["meta"]
    for key in ("attribution", "license_note", "upstream_status",
                "parse_status", "is_adapter", "archive",
                "source_name", "source_kind"):
        assert key in meta
    assert meta["is_adapter"] is False and meta["archive"] is False

    assert env.client.get(f"/api/news/digest/trendradar/{D0}").status_code == 404
    assert env.client.get(f"/api/news/digest/nope/{D2}").status_code == 404
    assert env.client.get("/api/news/digest/trendradar/bad-date").status_code == 400
    # 已删源：即使 DB 仍有遗留行也必须 404
    assert env.client.get(f"/api/news/digest/xtweets/{D0}").status_code == 404
    assert env.client.get(
        f"/api/news/digest/followbuilders/{D0}").status_code == 404
    # 归档精选：显式可读
    r = env.client.get(f"/api/news/digest/daily_picks/{D0}")
    assert r.status_code == 200
    assert r.json()["meta"]["archive"] is True


def _insert_summary(day: str = D0, mode: str = "llm"):
    meta = {"data_dates": {"aihot": day, "trendradar": day},
            "gaps": [], "mode": mode, "status": "ok"}
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO news_summaries"
            "(date,status,mode,model,trigger,generated_at,updated_at,error,"
            "body_md,meta_json,input_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (day, "ok" if mode == "llm" else "fallback", mode,
             "fast-model" if mode == "llm" else None, "auto",
             f"{day}T15:41:00+08:00", f"{day}T15:41:00+08:00", None,
             "## 三条要点\n- 测试\n\n## 数据口径（自动）\n",
             json.dumps(meta, ensure_ascii=False),
             json.dumps({"aihot_items": 2}, ensure_ascii=False)))


def test_summary_latest_date_and_status_contract(env):
    r = env.client.get("/api/news/summary/latest")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False and body["date"] is None
    assert body["next_run"] is not None and body["enabled"] is True

    _insert_summary(D0)
    r = env.client.get("/api/news/summary/latest")
    body = r.json()
    assert body["available"] is True and body["date"] == D0
    assert body["mode"] == "llm" and body["model"] == "fast-model"
    assert body["meta"]["data_dates"]["aihot"] == D0
    assert "## 数据口径（自动）" in body["body_md"]

    r = env.client.get(f"/api/news/summary/{D0}")
    assert r.status_code == 200 and r.json()["date"] == D0
    assert env.client.get(f"/api/news/summary/{D2}").status_code == 404
    assert env.client.get("/api/news/summary/bad-date").status_code == 400

    r = env.client.get("/api/news/summary/status")
    assert r.status_code == 200
    st = r.json()
    assert st["available"] is True and st["last"]["date"] == D0
    assert st["next_run"] is not None and st["retry_next_run"] is not None
    for key in ("enabled", "running", "sync_running", "state", "preflight"):
        assert key in st
    assert "secret" not in json.dumps(st.get("preflight") or {}).lower()
    assert st["preflight"]["code"] in (
        "ok", "not_configured", "auth_unavailable", "missing_model", "cli_not_found")


def test_summary_manual_run_202_409(env, monkeypatch):
    monkeypatch.setattr(news_brief, "is_running", lambda: True)
    assert env.client.post("/api/news/summary/run").status_code == 409

    monkeypatch.setattr(news_brief, "is_running", lambda: False)
    started: list[dict] = []
    monkeypatch.setattr(news_brief, "start_background_generate",
                        lambda trigger="manual", day=None, force=False:
                        started.append({"trigger": trigger, "day": day,
                                        "force": force}))
    r = env.client.post("/api/news/summary/run", params={"date": D0, "force": 1})
    assert r.status_code == 202
    assert r.json()["status"] == "started"
    assert started == [{"trigger": "manual", "day": D0, "force": True}]
    assert env.client.post(
        "/api/news/summary/run", params={"date": "bad"}).status_code == 400


def test_sync_post_409_and_202(env, monkeypatch):
    monkeypatch.setattr(news_sync, "is_running", lambda: True)
    assert env.client.post("/api/news/sync").status_code == 409

    monkeypatch.setattr(news_sync, "is_running", lambda: False)
    started: list[str] = []
    monkeypatch.setattr(news_sync, "start_background_sync",
                        lambda trigger="manual": started.append(trigger))
    r = env.client.post("/api/news/sync")
    assert r.status_code == 202
    assert r.json()["status"] == "started"
    assert started == ["manual"]


def test_sync_status_excludes_backfill_and_system_health(env):
    backfill_id = store.start_run("backfill")
    store.finish_run(backfill_id, "succeeded", "done", None,
                     {"source": "aihot", "dates": 39})
    run_id = store.start_run("manual")
    store.finish_run(run_id, "succeeded", "done", None,
                     {"duration_s": 1.2, "parse": {"parsed": 5}})
    r = env.client.get("/api/news/sync/status")
    assert r.status_code == 200
    body = r.json()
    assert body["running"] is False
    assert "system_health" not in body
    assert body["last_run"]["id"] == run_id
    assert body["last_run"]["status"] == "succeeded"
    assert body["last_run"]["summary"]["parse"]["parsed"] == 5
    assert all(x["trigger"] != "backfill" for x in body["runs"])
    assert body["last_success_at"]
    assert body["next_run"] is not None
    assert body["enabled"] is True


def test_settings_schedules_news_and_hot_apply(env):
    body = env.client.get("/api/settings").json()
    news = body["schedules"]["news"]
    assert news["enabled"] is True
    assert news["time"] == "08:05"
    assert news["retry_time"] == "08:30"
    assert news["afternoon_time"] == "15:05"
    assert news["afternoon_retry_time"] == "15:35"
    assert news["evening_time"] == ""
    assert news["summary_enabled"] is True
    assert news["summary_time"] == "09:00"
    assert news["summary_retry_time"] == "09:30"
    assert news["summary_watchdog_enabled"] is True
    assert news["cron"] == "5 8 * * *"
    assert news["retry_cron"] == "30 8 * * *"
    assert news["afternoon_cron"] == "5 15 * * *"
    assert news["afternoon_retry_cron"] == "35 15 * * *"
    assert news["evening_cron"] == ""
    assert news["summary_cron"] == "0 9 * * *"
    assert news["summary_retry_cron"] == "30 9 * * *"
    assert news["env_overridden"] is False
    assert news["editable"] is True
    assert len(news["next_runs"]) == 3
    assert len(news["retry_next_runs"]) == 3
    assert len(news["afternoon_next_runs"]) == 3
    assert len(news["summary_next_runs"]) == 3
    # 旧字段兼容（news_cron/news_retry_cron 语义为晨间采集/同步重试）
    assert body["news_enabled"] is True
    assert body["news_cron"] == "5 8 * * *"
    assert body["news_retry_cron"] == "30 8 * * *"

    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"enabled": False, "time": "07:30", "retry_time": "08:10",
                 "afternoon_time": "15:10", "afternoon_retry_time": "15:40",
                 "evening_time": "22:00",
                 "summary_enabled": False,
                 "summary_time": "16:00", "summary_retry_time": "16:30"}}})
    assert r.status_code == 200, r.text
    saved = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved["news_enabled"] is False
    assert saved["news_cron"] == "30 7 * * *"         # 每日（* * *），不是 1-5
    assert saved["news_retry_cron"] == "10 8 * * *"
    assert saved["news_afternoon_cron"] == "10 15 * * *"
    assert saved["news_afternoon_retry_cron"] == "40 15 * * *"
    assert saved["news_evening_cron"] == "0 22 * * *"
    assert saved["news_summary_enabled"] is False
    assert saved["news_summary_cron"] == "0 16 * * *"
    assert saved["news_summary_retry_cron"] == "30 16 * * *"
    assert env.calls == ["news"]
    got = r.json()["schedules"]["news"]
    assert got["enabled"] is False
    assert got["time"] == "07:30"
    assert got["evening_time"] == "22:00"
    assert got["summary_enabled"] is False
    assert got["next_run"] is None      # 禁用后不再预览
    assert got["summary_next_run"] is None


def test_settings_news_summary_before_afternoon_is_allowed(env):
    """总结 09:00/09:30 与下午同步 15:05/15:35 解耦：可保存早于下午的总结时间。"""
    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"summary_time": "09:00", "summary_retry_time": "09:30"}}})
    assert r.status_code == 200, r.text
    saved = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved["news_summary_cron"] == "0 9 * * *"
    assert saved["news_summary_retry_cron"] == "30 9 * * *"
    assert saved["news_afternoon_retry_cron"] == "35 15 * * *"
    news = r.json()["schedules"]["news"]
    assert news["summary_time"] == "09:00"
    assert news["summary_retry_time"] == "09:30"


def test_settings_news_env_override_readonly(env, monkeypatch):
    monkeypatch.setenv("NEWS_CRON", "10 8 * * *")
    monkeypatch.setenv("NEWS_AFTERNOON_RETRY_CRON", "45 15 * * *")
    config.load_settings()
    news = env.client.get("/api/settings").json()["schedules"]["news"]
    assert news["env_overridden"] is True
    assert "NEWS_CRON" in news["env_overrides"]
    assert "time" not in news["editable_fields"]
    assert "afternoon_retry_time" not in news["editable_fields"]

    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"time": "07:00"}}})
    assert r.status_code == 400
    assert "schedules.news.time" in r.json()["detail"]["errors"]
    r2 = env.client.put("/api/settings", json={
        "news_cron": "0 7 * * *"})
    assert r2.status_code == 400
    assert "news_cron" in r2.json()["detail"]["errors"]


def test_settings_news_hot_apply_failure_rolls_back(env, monkeypatch):
    assert env.client.put("/api/settings", json={
        "schedules": {"news": {"time": "22:30", "retry_time": "23:30"}}}
    ).status_code == 200
    before = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))

    def boom(task):
        raise RuntimeError("scheduler-boom")

    monkeypatch.setattr(system_module, "_apply_scheduler", boom)
    r = env.client.put("/api/settings", json={
        "schedules": {"news": {"time": "21:00", "retry_time": "22:00"}}})
    assert r.status_code == 500
    assert "回滚" in r.json()["detail"]["message"]
    after = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert after["news_cron"] == before["news_cron"] == "30 22 * * *"
    # 回滚后内存设置同步恢复
    assert config.get_settings().news_cron == "30 22 * * *"


def test_settings_news_validation_atomic(env):
    assert env.client.put("/api/settings", json={"news_enabled": True}).status_code == 200
    env.calls.clear()
    before = config.CONFIG_FILE.read_bytes()
    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"time": "25:00"}}})
    assert r.status_code == 400
    assert "schedules.news.time" in r.json()["detail"]["errors"]
    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"time": "23:00", "retry_time": "22:00"}}})
    assert r.status_code == 400
    assert "schedules.news.retry_time" in r.json()["detail"]["errors"]
    r = env.client.put("/api/settings", json={"schedules": {
        "news": {"enabled": "yes"}}})
    assert r.status_code == 400
    assert config.CONFIG_FILE.read_bytes() == before
    assert env.calls == []


# ---------------------------------------------------------------------------
# PM5/6：总结台账 / 历史列表 / 扩充状态
# ---------------------------------------------------------------------------
def test_summary_history_and_runs_endpoints(env, monkeypatch):
    secret = "sk-api-secret-1234"
    monkeypatch.setattr(news_brief.ai_providers, "SECRETS_FILE",
                        env.tmp / "secrets.json")
    news_brief.ai_providers.set_secret("p1", secret)
    _insert_summary("2026-12-11", mode="llm")
    _insert_summary("2026-12-13", mode="fallback")

    r = env.client.get("/api/news/summary/history", params={"limit": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True and body["count"] == 2
    assert [i["date"] for i in body["items"]] == ["2026-12-13", "2026-12-11"]
    first = body["items"][0]
    for key in ("date", "status", "mode", "trigger", "generated_at",
                "error", "prompt_version"):
        assert key in first
    assert first["mode"] == "fallback" and first["status"] == "fallback"
    assert "body_md" not in first
    assert body["items"][1]["mode"] == "llm"
    assert body["total"] == 2
    assert "双源同日" in body["note"] and "批量补生成" in body["note"]
    assert env.client.get("/api/news/summary/history",
                          params={"limit": 0}).status_code == 422
    assert env.client.get("/api/news/summary/history",
                          params={"limit": 501}).status_code == 422
    # v3 放宽上限：limit=400 可一次覆盖约 172 天历史总结
    assert env.client.get("/api/news/summary/history",
                          params={"limit": 400}).status_code == 200

    # 历史路由不抢占 /summary/{date}：逐日读取与 404/400 正常
    assert env.client.get("/api/news/summary/2026-12-11").status_code == 200
    assert env.client.get("/api/news/summary/2026-12-14").status_code == 404
    assert env.client.get("/api/news/summary/bad-date").status_code == 400

    # 台账：只读查询 + 字段 + 排序 + 密钥/路径脱敏；空表返回空
    r = env.client.get("/api/news/summary/runs")
    assert r.status_code == 200 and r.json() == {"runs": [], "count": 0}
    r1 = news_brief._start_summary_run("auto", D0)
    news_brief._finish_summary_run(
        r1, status="ok", date=D0, mode="llm", reason=None,
        data_dates={"aihot": D0, "trendradar": D0}, readiness="ready",
        model="fast-model", preflight={"ok": True, "code": "ok"})
    r2 = news_brief._start_summary_run("manual", D0)
    news_brief._finish_summary_run(
        r2, status="failed", date=D0, mode="fallback",
        reason="preflight_failed", error_code="auth_unavailable",
        error="auth_unavailable: not logged in sk-api-secret-1234 "
              "C:\\Users\\Administrator\\token.json",
        data_dates={"aihot": D0, "trendradar": None}, readiness="partial")
    r = env.client.get("/api/news/summary/runs", params={"limit": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2
    assert [x["trigger"] for x in body["runs"]] == ["manual", "auto"]
    run = body["runs"][0]
    for key in ("id", "date", "trigger", "status", "mode", "reason",
                "error_code", "error", "data_dates", "readiness",
                "started_at", "finished_at", "duration_ms", "model",
                "prompt_version", "preflight"):
        assert key in run
    assert run["status"] == "failed" and run["reason"] == "preflight_failed"
    assert run["error_code"] == "auth_unavailable"
    assert "sk-api-secret-1234" not in r.text
    assert "C:\\Users" not in r.text
    assert body["runs"][1]["status"] == "ok" and body["runs"][1]["mode"] == "llm"
    assert env.client.get("/api/news/summary/runs",
                          params={"limit": 0}).status_code == 422
    assert env.client.get("/api/news/summary/runs",
                          params={"limit": 101}).status_code == 422
    # 只读：历史接口不触发生成/不改 summary
    assert env.client.get("/api/news/summary/history").json()["count"] == 2


def test_summary_status_extended_contract(env):
    # 无今日总结：结构齐全、只读
    with db.connect() as conn:
        before_summaries = conn.execute(
            "SELECT COUNT(*) AS n FROM news_summaries").fetchone()["n"]
    r = env.client.get("/api/news/summary/status")
    assert r.status_code == 200
    st = r.json()
    for key in ("enabled", "running", "sync_running", "available", "last",
                "state", "preflight", "readiness", "today", "last_attempt",
                "last_runs", "next_run", "retry_next_run", "watchdog_enabled",
                "watchdog_next_run"):
        assert key in st
    today = st["today"]
    assert today["date"] == D0
    assert today["has_summary"] is False and today["has_valid"] is False
    assert today["has_llm_ok"] is False
    assert today["waiting_code"] in (
        "before_window", "syncing", "waiting_inputs", "auth_unavailable",
        "not_configured", "missing_model", "cli_not_found", "failed",
        "retry_pending", "missed", "disabled")
    assert today["waiting_label"] and today["waiting_detail"]
    assert today["next_retry_at"] == st["retry_next_run"]
    assert today["next_watchdog_at"] == st["watchdog_next_run"]
    assert st["watchdog_enabled"] is True
    assert st["watchdog_next_run"] is not None
    assert st["next_run"] is not None and st["retry_next_run"] is not None
    assert st["readiness"]["data_dates"].keys() == {"aihot", "trendradar"}
    assert st["last_attempt"] is None and st["last_runs"] == []
    assert "secret" not in json.dumps(st).lower()

    # 今日已有 llm+ok → done/has_valid；上次尝试来自台账
    _insert_summary(D0)
    run_id = news_brief._start_summary_run("auto", D0)
    news_brief._finish_summary_run(
        run_id, status="ok", date=D0, mode="llm",
        data_dates={"aihot": D0, "trendradar": D0}, readiness="ready",
        model="fast-model", preflight={"ok": True, "code": "ok"})
    st = env.client.get("/api/news/summary/status").json()
    today = st["today"]
    assert today["has_summary"] is True and today["has_valid"] is True
    assert today["has_llm_ok"] is True
    assert today["waiting_code"] == "done"
    assert today["mode"] == "llm" and today["status"] == "ok"
    assert today["last_attempt"]["status"] == "ok"
    assert st["last_attempt"]["id"] == run_id
    assert st["last_runs"][0]["id"] == run_id
    # status 只读：不写 summary / 台账
    with db.connect() as conn:
        after_summaries = conn.execute(
            "SELECT COUNT(*) AS n FROM news_summaries").fetchone()["n"]
        runs_n = conn.execute(
            "SELECT COUNT(*) AS n FROM news_summary_runs").fetchone()["n"]
    assert after_summaries == before_summaries + 1 and runs_n == 1
    # 预检/状态响应无密钥
    assert "secret" not in json.dumps(st).lower()


def test_health_exposes_watchdog_schedule(env):
    body = env.client.get("/api/news/health").json()
    assert "summary_watchdog_next_run" in body
    assert "summary_watchdog_enabled" in body
    assert body["summary_watchdog_enabled"] is True
    assert body["summary_watchdog_next_run"] is not None


def test_health_exposes_timeline_watchdog_fields(env):
    body = env.client.get("/api/news/health").json()
    assert "timeline_watchdog_next_run" in body
    assert "timeline_running" in body
    assert body["timeline_running"] is False
    assert body["timeline_watchdog_next_run"] is not None


def _timeline_snapshot():
    with db.connect() as conn:
        return {
            "events": int(conn.execute(
                "SELECT COUNT(*) AS n FROM news_timeline_events").fetchone()["n"]),
            "windows": [tuple(r) for r in conn.execute(
                "SELECT entity, window_from, window_to, status, processed_at "
                "FROM news_timeline_windows ORDER BY entity, window_from, window_to"
            ).fetchall()],
            "items": int(conn.execute(
                "SELECT COUNT(*) AS n FROM news_items").fetchone()["n"]),
        }


def test_timeline_status_contract_read_only_and_invalid_day(env):
    c = env.client
    before = _timeline_snapshot()
    r = c.get("/api/news/timeline/status")
    assert r.status_code == 200
    body = r.json()
    for key in ("available", "day", "state", "enabled", "running",
                "prompt_version", "planned_calls", "entities_pending",
                "entities_failed", "entities_done", "candidates_today",
                "events_today", "windows_ok", "windows_failed",
                "last_built_at", "last_error", "next_watchdog_run",
                "summary", "entities"):
        assert key in body, key
    assert body["available"] is True and body["day"] == D0
    assert body["state"] in ("done", "pending", "running", "waiting_summary",
                             "failed", "disabled", "before_window",
                             "after_window", "no_candidates")
    assert isinstance(body["planned_calls"], int) and body["planned_calls"] >= 0
    assert isinstance(body["entities_pending"], list)
    assert isinstance(body["events_today"], int)
    assert _timeline_snapshot() == before       # GET 只读：不写库/不新增窗口事件
    # 未知/非法 day → 422（不是 500）
    assert c.get("/api/news/timeline/status",
                 params={"day": "2026/12/24"}).status_code == 422
    assert c.get("/api/news/timeline/status",
                 params={"day": "nope"}).status_code == 422
    # 指定有效日期（昨日）可查
    r2 = c.get("/api/news/timeline/status", params={"day": D1})
    assert r2.status_code == 200 and r2.json()["day"] == D1
    # 路由不遮蔽既有时间线接口
    assert c.get("/api/news/timeline/entities").status_code == 200
    assert c.get("/api/news/timeline/events").status_code == 200
    assert _timeline_snapshot() == before


def test_summary_manual_run_historical_requires_force(env, monkeypatch):
    """双源同日硬规则：手动指定历史日期须显式 force=1（400 提示）；今天不要求。"""
    monkeypatch.setattr(news_brief, "is_running", lambda: False)
    started: list[dict] = []
    monkeypatch.setattr(news_brief, "start_background_generate",
                        lambda trigger="manual", day=None, force=False:
                        started.append({"trigger": trigger, "day": day,
                                        "force": force}))
    # 历史日期无 force → 400 且不启动
    r = env.client.post("/api/news/summary/run", params={"date": D1})
    assert r.status_code == 400
    assert "force" in r.json()["detail"]
    assert started == []
    # 历史日期显式 force=1 → 202，响应含提示 notice
    r2 = env.client.post("/api/news/summary/run",
                         params={"date": D1, "force": 1})
    assert r2.status_code == 202
    body = r2.json()
    assert body["status"] == "started" and body["date"] == D1
    assert "notice" in body and "历史日期" in body["notice"]
    assert started[-1] == {"trigger": "manual", "day": D1, "force": True}
    # 今天（不指定日期或指定今天）不要求 force，保持既有“立即生成”行为
    r3 = env.client.post("/api/news/summary/run", params={"force": 1})
    assert r3.status_code == 202 and "notice" not in r3.json()
    r4 = env.client.post("/api/news/summary/run", params={"date": D0})
    assert r4.status_code == 202 and "notice" not in r4.json()
    assert started[-1] == {"trigger": "manual", "day": D0, "force": False}
    # 状态接口暴露硬规则开关与今日缺失源
    st = env.client.get("/api/news/summary/status").json()
    assert st["require_same_day"] is True
    assert "missing_sources" in st["today"]
