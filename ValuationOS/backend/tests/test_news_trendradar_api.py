# -*- coding: utf-8 -*-
"""TrendRadar → newsnow 热榜快照（离线）：11 平台/UA/partial/全失败/旧稿保护。"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import app.db as db
from app.services import news_store as store
from app.services import news_trendradar_api as tr

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 11, 15, 5, tzinfo=TZ)


class FakeResponse:
    def __init__(self, body: dict, status: int = 200):
        self._body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.status = status
        self.headers = {}

    def read(self, n: int = -1):
        return self._body[:n] if n is not None and n >= 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "tr.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path, news=news_dir)


def _json_payload(titles=("头条A", "头条B"), status="success") -> dict:
    return {
        "status": status,
        "updatedTime": 1765436700000,
        "items": [
            {"title": t, "url": f"https://example.com/{i}",
             "mobileUrl": f"https://m.example.com/{i}"}
            for i, t in enumerate(titles)
        ],
    }


def _ok(platform_id: str, name: str, titles=("热点1", "热点2")) -> dict:
    return {
        "id": platform_id, "name": name, "status": "ok",
        "items": [{"section": name, "title": t, "summary": None,
                   "url": f"https://example.com/{platform_id}/{i}",
                   "platform": name, "rank": i + 1, "published_time": None}
                  for i, t in enumerate(titles)],
        "updated_time": 1765436700000, "error": None,
    }


def _fetch_mixed(platform):
    if platform["id"] == "weibo":
        raise tr.TrendRadarError("network_error", "微博失败")
    return _ok(platform["id"], platform["name"])


def test_platforms_match_official_config_11():
    ids = [p["id"] for p in tr.PLATFORMS]
    assert ids == [
        "toutiao", "baidu", "wallstreetcn-hot", "thepaper",
        "bilibili-hot-search", "cls-hot", "ifeng", "tieba", "weibo",
        "douyin", "zhihu",
    ]
    assert len(ids) == 11


def test_fetch_platform_url_headers_and_items(env):
    seen: list[dict] = []

    def opener(req, timeout):
        seen.append({
            "url": req.full_url,
            "ua": req.get_header("User-agent"),
            "accept": req.get_header("Accept"),
        })
        return FakeResponse({
            "status": "success",
            "items": [
                {"title": "正常标题", "url": "https://example.com/a"},
                {"title": "重复标题", "url": "https://example.com/b"},
                {"title": "重复标题", "url": "https://example.com/c"},
                {"title": float("nan"), "url": "https://example.com/nan"},
                {"title": "坏链接", "url": "javascript:alert(1)"},
            ],
        })

    out = tr.fetch_platform(tr.PLATFORM_BY_ID["weibo"], opener=opener)
    assert out["status"] == "ok"
    assert out["id"] == "weibo" and out["name"] == "微博"
    assert seen[0]["url"] == "https://newsnow.busiyi.world/api/s?id=weibo&latest"
    assert "Mozilla/5.0" in seen[0]["ua"]
    assert seen[0]["accept"].startswith("application/json")
    titles = [it["title"] for it in out["items"]]
    assert titles == ["正常标题", "重复标题", "坏链接"]
    assert out["items"][2]["url"] is None      # 非 http/https 丢弃
    assert [it["rank"] for it in out["items"]] == [1, 2, 3]


def test_fetch_platform_accepts_cache_and_rejects_bad_status(env):
    def opener(req, timeout):
        return FakeResponse(_json_payload(status="cache"))

    out = tr.fetch_platform(tr.PLATFORM_BY_ID["zhihu"], opener=opener)
    assert out["status"] == "ok" and len(out["items"]) == 2

    def bad(req, timeout):
        return FakeResponse(_json_payload(status="error"))

    with pytest.raises(tr.TrendRadarError) as exc:
        tr.fetch_platform(tr.PLATFORM_BY_ID["zhihu"], opener=bad)
    assert exc.value.kind == "api_status"


def test_snapshot_partial_writes_partial_digest(env):
    out = tr.run_snapshot(fetch=_fetch_mixed, sleep=lambda s: None, now=NOW)
    assert out["status"] == "partial"
    assert out["date"] == "2026-12-11"
    assert out["failed_platforms"][0]["id"] == "weibo"
    d = store.digest_payload("trendradar", "2026-12-11")
    assert d is not None
    assert d["meta"]["upstream_status"] == "newsnow_snapshot"
    assert d["meta"]["parse_status"] == "partial"
    assert d["meta"]["is_adapter"] is False
    assert "热榜快照" in d["title"] and "非 TrendRadar 官方日报" in d["body_md"]
    assert "newsnow_snapshot" in d["body_md"]
    assert "缺口" in d["body_md"] and "微博" in d["body_md"]
    assert len(d["items"]) == 20              # 10 平台 × 2 条
    assert (env.news / "adapter" / "trendradar" / "2026-12-11.md").exists()
    # 历史 vault 不写入（只读）
    assert not (env.news / "vault" / "trendradar" / "2026-12-11.md").exists()
    state = store.load_state()["trendradar_snapshot"]
    assert state["status"] == "partial"
    assert state["ok_platforms"] == 10 and state["failed_platforms"] == 1
    assert state["error"] and "微博" in state["error"]


def test_snapshot_all_failed_writes_nothing_and_keeps_previous(env):
    store.upsert_digest(
        "trendradar", "2026-12-10", title="旧快照", body_md="# 旧快照\n",
        item_count=2, parse_status="ok", upstream_status="newsnow_snapshot",
        is_adapter=False, items=[{"title": "旧1"}, {"title": "旧2"}])

    def boom(platform):
        raise tr.TrendRadarError("network_error", "全断网")

    out = tr.run_snapshot(fetch=boom, sleep=lambda s: None, now=NOW)
    assert out["status"] == "failed"
    assert store.digest_payload("trendradar", "2026-12-11") is None
    old = store.digest_payload("trendradar", "2026-12-10")
    assert old["body_md"] == "# 旧快照\n" and len(old["items"]) == 2
    state = store.load_state()["trendradar_snapshot"]
    assert state["status"] == "failed" and state["error"]


def test_snapshot_never_overwrites_official_digest(env):
    store.upsert_digest(
        "trendradar", "2026-12-11", title="官方日报 12-11",
        body_md="# 官方日报\n", item_count=1, parse_status="ok",
        upstream_status="ok", is_adapter=False, items=[{"title": "官方条目"}])
    out = tr.run_snapshot(fetch=_fetch_mixed, sleep=lambda s: None, now=NOW)
    assert out["status"] == "protected"
    d = store.digest_payload("trendradar", "2026-12-11")
    assert d["body_md"] == "# 官方日报\n"
    assert d["meta"]["upstream_status"] == "ok"
    assert store.load_state()["trendradar_snapshot"]["status"] == "protected"


def test_snapshot_same_day_update_allowed(env):
    first = tr.run_snapshot(fetch=lambda p: _ok(p["id"], p["name"], ("旧热点",)),
                            sleep=lambda s: None, now=NOW)
    assert first["status"] == "ok"
    second = tr.run_snapshot(
        fetch=lambda p: _ok(p["id"], p["name"], ("新热点A", "新热点B")),
        sleep=lambda s: None, now=NOW)
    assert second["status"] == "ok"
    d = store.digest_payload("trendradar", "2026-12-11")
    assert "新热点A" in d["body_md"] and "旧热点" not in d["body_md"]
    assert len(d["items"]) == 22              # 11 平台 × 2 条
    assert store.load_state()["trendradar_snapshot"]["status"] == "ok"
