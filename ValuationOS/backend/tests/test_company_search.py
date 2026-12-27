# -*- coding: utf-8 -*-
"""公司检索：模糊排序、市场过滤、旧缓存兼容。"""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.main import app
from app.services import company_search as cs

ITEMS = [
    {"code": "600519", "name": "贵州茅台", "market": "A股", "pinyin": "gzmt", "pinyin_full": "guizhoumaotai"},
    {"code": "600518", "name": "康美药业", "market": "A股", "pinyin": "kmyy", "pinyin_full": "kangmeiyaoye"},
    {"code": "600536", "name": "中国软件", "market": "A股", "pinyin": "zgrj", "pinyin_full": "zhongguoruanjian"},
    {"code": "00700", "name": "腾讯控股", "market": "港股", "pinyin": "txkg", "pinyin_full": "tengxunkonggu"},
    {"code": "AAPL", "name": "苹果", "market": "美股", "pinyin": "pg", "pinyin_full": "pingguo"},
]


def _patch(monkeypatch, items=ITEMS):
    monkeypatch.setattr(cs, "_read_cache", lambda: {"fetched_at": time.time(), "items": items})
    monkeypatch.setattr(cs, "_is_stale", lambda cache: False)


def test_rank_name_pinyin_and_code(monkeypatch):
    _patch(monkeypatch)
    assert cs.search("茅台")[0]["code"] == "600519"
    assert cs.search("gzmt")[0]["code"] == "600519"
    assert cs.search("600519")[0]["name"] == "贵州茅台"
    assert cs.search("AAPL")[0]["market"] == "美股"
    assert cs.search("pg")[0]["name"] == "苹果"


def test_market_filter_and_limit(monkeypatch):
    _patch(monkeypatch)
    hk = cs.search("腾讯", market="港股")
    assert hk and hk[0]["code"] == "00700"
    assert cs.search("腾讯", market="A股") == []
    assert len(cs.search("6", limit=2)) <= 2


def test_legacy_cache_without_market_or_pinyin(monkeypatch):
    legacy = [{"code": "600519", "name": "贵州茅台"}]
    _patch(monkeypatch, legacy)
    hit = cs.search("茅台")
    assert hit and hit[0]["market"] == "A股"


def test_search_endpoint_market_param(monkeypatch):
    _patch(monkeypatch)
    client = TestClient(app)
    resp = client.get("/api/companies/search", params={"q": "腾讯", "market": "港股"})
    assert resp.status_code == 200
    data = resp.json()["items"]
    assert data and data[0]["market"] == "港股"
