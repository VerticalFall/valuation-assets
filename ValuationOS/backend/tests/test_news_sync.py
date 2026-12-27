# -*- coding: utf-8 -*-
"""资讯同步离线测试（全直连）：AI Hot 官方 mock + TrendRadar 快照 stub。

覆盖：双源成功/单源失败 degraded/双失败 failed、幂等、旧稿保护（历史/少条目）、
近期缺日补齐、运行锁、运行链路无仓库桥 URL。全部 mock，不联网。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import app.db as db
from app.services import news_aihot, news_store as store, news_sync as sync

FIXTURES = Path(__file__).parent / "fixtures" / "news"


def _payload(day: str = "2026-12-10", n: int = 3) -> dict:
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


def _ok_trendradar(day: str = "2026-12-10") -> dict:
    return {"status": "ok", "date": day, "items": 3, "action": "inserted",
            "partial": False, "failed_platforms": []}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "news-sync.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    monkeypatch.setattr(sync, "COMPANY_CACHE_FILE", tmp_path / "company_list.json")
    # 防止测试意外触网：缺日补齐默认失败（需要时由测试显式注入）
    monkeypatch.setattr(news_aihot, "fetch_date",
                        lambda day, **kw: (_ for _ in ()).throw(
                            AssertionError("不应调用按日 API")))
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path, news=news_dir)


def _counts() -> tuple[int, int, int]:
    with db.connect() as conn:
        digests = conn.execute("SELECT COUNT(*) n FROM news_digests").fetchone()["n"]
        items = conn.execute("SELECT COUNT(*) n FROM news_items").fetchone()["n"]
        runs = conn.execute("SELECT COUNT(*) n FROM news_sync_runs").fetchone()["n"]
    return digests, items, runs


def _seed(source: str, day: str, body: str, *, item_count: int,
          upstream: str, is_adapter: bool, items: list[dict] | None = None):
    store.upsert_digest(
        source, day, title=f"{source} {day}", body_md=body,
        item_count=item_count, parse_status="ok", upstream_status=upstream,
        is_adapter=is_adapter, items=items or [])


def test_direct_sync_success_writes_both_sources(env, monkeypatch):
    monkeypatch.setattr(news_aihot, "fetch_latest", lambda **kw: _payload(n=3))
    monkeypatch.setattr(sync, "run_trendradar", lambda matcher=None: _ok_trendradar())

    r = sync.run_now("manual")
    assert r["status"] == "succeeded", r
    digests, items, runs = _counts()
    assert digests == 1              # 快照由 stub 负责，本测试只验 AI Hot 落库
    assert items == 3 and runs == 1
    d = store.digest_payload("aihot", "2026-12-10")
    assert d and d["meta"]["is_adapter"] is True
    assert d["meta"]["upstream_status"] == "api_ok"
    assert len(d["items"]) == 3
    assert (env.news / "adapter" / "aihot" / "2026-12-10.md").exists()
    state = store.load_state()
    assert state["aihot_adapter"]["status"] == "ok"
    assert state["aihot_adapter"]["date"] == "2026-12-10"
    status = sync.status_payload()
    assert "repo" not in status
    assert "trendradar" in status

    # 幂等：第二次同数据 skipped，不重复条目
    r2 = sync.run_now("manual")
    assert r2["status"] == "succeeded"
    assert r2["summary"]["adapter"]["action"] == "skipped"
    assert _counts() == (1, 3, 2)


def test_aihot_failure_keeps_old_and_trendradar_ok_is_degraded(env, monkeypatch):
    _seed("aihot", "2026-12-10", "旧稿正文", item_count=1,
          upstream="api_ok", is_adapter=True,
          items=[{"title": "旧条目"}])

    def fail(**kw):
        raise news_aihot.AihotError("api_error", "offline-test")
    monkeypatch.setattr(news_aihot, "fetch_latest", fail)
    monkeypatch.setattr(sync, "run_trendradar", lambda matcher=None: _ok_trendradar())

    r = sync.run_now("manual")
    assert r["status"] == "degraded"
    assert "AI Hot" in (r["error"] or "")
    d = store.digest_payload("aihot", "2026-12-10")
    assert d["body_md"] == "旧稿正文" and len(d["items"]) == 1
    assert store.load_state()["aihot_adapter"]["status"] in ("failed", "api_error")


def test_trendradar_failure_keeps_old_and_is_degraded(env, monkeypatch):
    _seed("trendradar", "2026-12-09", "旧快照", item_count=2,
          upstream="newsnow_snapshot", is_adapter=False,
          items=[{"title": "旧1"}, {"title": "旧2"}])
    monkeypatch.setattr(news_aihot, "fetch_latest", lambda **kw: _payload(n=3))
    monkeypatch.setattr(sync, "run_trendradar", lambda matcher=None: {
        "status": "failed", "error": "newsnow 全失败", "date": None})

    r = sync.run_now("manual")
    assert r["status"] == "degraded"
    assert "TrendRadar" in (r["error"] or "")
    old = store.digest_payload("trendradar", "2026-12-09")
    assert old["body_md"] == "旧快照" and len(old["items"]) == 2
    assert store.digest_payload("aihot", "2026-12-10") is not None


def test_both_sources_fail_status_failed(env, monkeypatch):
    def fail(**kw):
        raise news_aihot.AihotError("api_error", "offline")
    monkeypatch.setattr(news_aihot, "fetch_latest", fail)
    monkeypatch.setattr(sync, "run_trendradar", lambda matcher=None: {
        "status": "failed", "error": "all down", "date": None})

    r = sync.run_now("manual")
    assert r["status"] == "failed"
    assert _counts() == (0, 0, 1)
    last = store.last_run()
    assert last["status"] == "failed" and last["error"]


def test_fewer_items_does_not_overwrite_old_adapter_digest(env):
    _seed("aihot", "2026-12-10", "更完整旧稿", item_count=20,
          upstream="api_ok", is_adapter=True,
          items=[{"title": f"旧{i}"} for i in range(20)])

    out = sync.run_adapter(fetch=lambda: _payload(n=3), fill_missing=False)
    assert out["status"] == "ok"
    assert out["action"] == "protected"
    assert out["guarded"] == "fewer_items"
    d = store.digest_payload("aihot", "2026-12-10")
    assert d["body_md"] == "更完整旧稿"
    assert len(d["items"]) == 20


def test_historical_non_adapter_digest_protected(env):
    _seed("aihot", "2026-12-10", "历史日报", item_count=1,
          upstream="ok", is_adapter=False, items=[{"title": "历史"}])

    out = sync.run_adapter(fetch=lambda: _payload(n=3), fill_missing=False)
    assert out["status"] == "ok" and out["action"] == "protected"
    assert out["guarded"] == "historical_digest"
    d = store.digest_payload("aihot", "2026-12-10")
    assert d["body_md"] == "历史日报"
    assert d["meta"]["is_adapter"] is False


def test_gap_fill_only_missing_days_and_keeps_old(env):
    _seed("aihot", "2026-12-07", "12-07 旧稿", item_count=2,
          upstream="ok", is_adapter=False,
          items=[{"title": "a"}, {"title": "b"}])
    requested: list[str] = []

    def fetch_day(day, **kw):
        requested.append(day)
        if day == "2026-12-08":
            return _payload(day, n=2)
        raise news_aihot.AihotError("api_error", "上游缺日")

    out = sync.run_adapter(fetch=lambda: _payload("2026-12-10", n=3),
                           fetch_day=fetch_day, fill_missing=True)
    assert out["status"] == "ok"
    assert requested == ["2026-12-08", "2026-12-09"]
    assert out["gap_fill"]["written"] == ["2026-12-08"]
    assert out["gap_fill"]["failed"][0]["date"] == "2026-12-09"
    d = store.digest_payload("aihot", "2026-12-07")
    assert d["body_md"] == "12-07 旧稿" and d["meta"]["is_adapter"] is False
    assert store.digest_payload("aihot", "2026-12-08")["meta"]["is_adapter"] is True
    assert store.digest_payload("aihot", "2026-12-10") is not None


def test_run_in_progress_lock(env):
    assert sync._LOCK.acquire(blocking=False)
    try:
        with pytest.raises(sync.RunInProgress):
            sync.run_now("manual")
    finally:
        sync._LOCK.release()


def test_runtime_chain_has_no_repo_bridge_urls():
    """运行链路（backend/app）不得再出现仓库桥/zip/rawdb 请求地址。"""
    root = Path(__file__).resolve().parents[1] / "app"
    forbidden = ("VerticalFall", "codeload", "gh-proxy", "obsidian-vault",
                 "raw.githubusercontent.com")
    offenders = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.relative_to(root)}: {token}")
    assert offenders == []
