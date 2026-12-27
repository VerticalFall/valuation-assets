# -*- coding: utf-8 -*-
"""银行关注/自选 + 概览/详情提示徽标（P2 · 条目 7；全部离线、临时 DB）。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import db
from app import main as main_module
from app.config import Settings
from app.services.bank import store as bank_store


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_dir = tmp_path / "db"
    monkeypatch.setattr(db, "DATA_DIR", db_dir)
    monkeypatch.setattr(db, "DB_PATH", db_dir / "test.db")
    db.init_db()
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    client = TestClient(main_module.app)
    return SimpleNamespace(client=client, tmp=tmp_path, monkeypatch=monkeypatch)


def _seed(**over):
    row = {c: None for c in bank_store.METRIC_COLUMNS}
    row.update({
        "market": "CN", "code": "600036", "name": "招商银行", "category": "股份行",
        "currency": "CNY", "price": 44.09, "price_date": "2026-12-25",
        "market_cap": 1111943000000.0, "market_cap_cny": 1111943000000.0,
        "pb": 0.94, "pb_kind": "vendor", "pe": 7.27, "pe_kind": "ttm",
        "roe": 0.1344, "bps": 46.87, "eps": 4.57, "eps_annual": 5.70,
        "dps": 2.016, "payout_ratio": 0.3537, "dividend_yield": 0.0457,
        "report_period": "2026-09-30", "fin_currency": "CNY", "fx_quote_to_fin": 1.0,
        "pb_hist_median": 0.92, "pb_pct_5y": 0.35,
        "stale": 0, "stale_reason": None, "fetched_at": "2026-12-25T19:00:00+08:00",
    })
    row.update(over)
    bank_store.upsert_metrics(row)
    return row


def _by_code(body):
    return {(r["market"], r["code"]): r for r in body["rows"]}


def _alert_codes(row):
    return [a["code"] for a in row["alerts"]]


# ---------------------------------------------------------------------------
# 关注/自选：PUT/DELETE 幂等 + 校验
# ---------------------------------------------------------------------------
def test_watchlist_put_delete_idempotent(env):
    r = env.client.put("/api/banks/watchlist/CN/600036")
    assert r.status_code == 200, r.text
    assert r.json() == {"watched": True, "market": "CN", "code": "600036",
                        "watched_count": 1}
    # 幂等：重复 PUT 不重复插入
    r2 = env.client.put("/api/banks/watchlist/CN/600036")
    assert r2.status_code == 200 and r2.json()["watched"] is True
    assert r2.json()["watched_count"] == 1
    wl = bank_store.list_watchlist()
    assert len(wl) == 1 and wl[0]["market"] == "CN" and wl[0]["code"] == "600036"
    assert wl[0]["created_at"]
    # 详情/概览反映 watched
    assert env.client.get("/api/banks/CN/600036").json()["watched"] is True
    ov = env.client.get("/api/banks/overview").json()
    assert ov["watched_count"] == 1
    assert _by_code(ov)[("CN", "600036")]["watched"] is True
    assert _by_code(ov)[("CN", "600000")]["watched"] is False
    # 代码规范化（港股 5 → 00005）；小写市场名
    r_hk = env.client.put("/api/banks/watchlist/hk/5")
    assert r_hk.status_code == 200
    assert r_hk.json() == {"watched": True, "market": "HK", "code": "00005",
                           "watched_count": 2}
    # DELETE 幂等
    d = env.client.delete("/api/banks/watchlist/CN/600036")
    assert d.status_code == 200
    assert d.json() == {"watched": False, "removed": True, "market": "CN",
                        "code": "600036", "watched_count": 1}
    d2 = env.client.delete("/api/banks/watchlist/CN/600036")
    assert d2.status_code == 200
    assert d2.json()["removed"] is False and d2.json()["watched"] is False
    assert d2.json()["watched_count"] == 1
    assert env.client.get("/api/banks/CN/600036").json()["watched"] is False


def test_watchlist_validation_404_422(env):
    assert env.client.put("/api/banks/watchlist/XX/600036").status_code == 422
    assert env.client.put("/api/banks/watchlist/JP/7203").status_code == 422
    assert env.client.put("/api/banks/watchlist/CN/999999").status_code == 404
    assert env.client.put("/api/banks/watchlist/HK/99999").status_code == 404
    assert env.client.put("/api/banks/watchlist/US/JPM").status_code == 422  # 美股默认关
    assert env.client.delete("/api/banks/watchlist/XX/600036").status_code == 422
    assert env.client.delete("/api/banks/watchlist/US/JPM").status_code == 422
    assert env.client.delete("/api/banks/watchlist/CN/999999").status_code == 404
    assert bank_store.list_watchlist() == []


def test_overview_watchlist_filter_and_count(env):
    _seed(code="600036")
    _seed(code="002142", name="宁波银行", category="城商行")
    _seed(code="601169", name="北京银行", category="城商行")
    env.client.put("/api/banks/watchlist/CN/600036")
    env.client.put("/api/banks/watchlist/CN/002142")

    ov = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    assert ov["watched_count"] == 2
    rows = _by_code(ov)
    assert rows[("CN", "600036")]["watched"] is True
    assert rows[("CN", "002142")]["watched"] is True
    assert rows[("CN", "601169")]["watched"] is False

    w1 = env.client.get("/api/banks/overview",
                        params={"market": "CN", "watchlist": "1"}).json()
    assert {r["code"] for r in w1["rows"]} == {"600036", "002142"}
    assert w1["counts"]["rows"] == 2 and w1["watched_count"] == 2
    # watched=1 等价
    w2 = env.client.get("/api/banks/overview", params={"watched": "1"}).json()
    assert {r["code"] for r in w2["rows"]} == {"600036", "002142"}
    assert all(r["market"] == "CN" for r in w2["rows"])
    # 与 market 组合：HK 无关注 → 空（合法 200）
    w3 = env.client.get("/api/banks/overview",
                        params={"market": "HK", "watchlist": "1"}).json()
    assert w3["rows"] == [] and w3["counts"]["rows"] == 0
    assert w3["watched_count"] == 2
    # 与 category/q 组合
    w4 = env.client.get("/api/banks/overview",
                        params={"market": "CN", "category": "城商行", "watchlist": "1"}).json()
    assert [r["code"] for r in w4["rows"]] == ["002142"]
    # 清空后 → 空
    env.client.delete("/api/banks/watchlist/CN/600036")
    env.client.delete("/api/banks/watchlist/CN/002142")
    w5 = env.client.get("/api/banks/overview", params={"watchlist": "1"}).json()
    assert w5["rows"] == [] and w5["watched_count"] == 0


def test_get_never_auto_adds_watchlist(env):
    _seed()
    env.client.get("/api/banks/overview")
    env.client.get("/api/banks/CN/600036")
    assert bank_store.list_watchlist() == []
    assert env.client.get("/api/banks/overview").json()["watched_count"] == 0


# ---------------------------------------------------------------------------
# 提示徽标：阈值命中/不命中 / stale 不出价格提示 / 样本不足 notes
# ---------------------------------------------------------------------------
def test_alerts_pb_low_stale_and_sample_insufficient(env):
    _seed(code="600036", pb_pct_5y=0.12)                     # 命中（≤ 0.20）
    _seed(code="002142", name="宁波银行", category="城商行", pb_pct_5y=0.35)  # 不命中
    _seed(code="601169", name="北京银行", category="城商行", pb_pct_5y=0.05,
          stale=1, stale_reason="本次刷新失败（保留上次快照）")   # stale → 不出价格提示
    _seed(code="601398", name="工商银行", category="国有大行", pb_pct_5y=None)  # 样本不足
    _seed(code="600015", name="华夏银行", category="股份行", pb=None, pb_pct_5y=None)

    body = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    rows = _by_code(body)

    c = rows[("CN", "600036")]
    assert _alert_codes(c) == ["pb_low_percentile"]
    a0 = c["alerts"][0]
    assert a0["label"] == "PB 处于近5年低位"
    assert a0["value"] == 0.12 and a0["threshold"] == 0.2
    assert "研究提示" in a0["note"]
    assert c["alert_notes"] == []

    n = rows[("CN", "002142")]
    assert n["alerts"] == [] and n["alert_notes"] == []

    b = rows[("CN", "601169")]
    assert _alert_codes(b) == ["stale"]
    assert b["alerts"][0]["reason"].startswith("本次刷新失败")
    assert "pb_low_percentile" not in _alert_codes(b)   # stale 时不出价格结论
    assert b["alert_notes"] == []

    icbc = rows[("CN", "601398")]
    assert icbc["alerts"] == []
    assert icbc["alert_notes"] == ["近5年PB样本不足"]

    huaxia = rows[("CN", "600015")]
    assert _alert_codes(huaxia) == ["missing_data"]
    assert huaxia["alerts"][0]["fields"] == ["pb"]
    assert huaxia["alert_notes"] == ["近5年PB样本不足"]

    # 无快照标的 → missing_data；不出价格结论
    empty = rows[("CN", "600000")]
    assert empty["has_data"] is False
    assert _alert_codes(empty) == ["missing_data"]
    assert empty["alert_notes"] == []

    # payload 汇总：42 行中 002142 / 601398 无 alerts，其余 40 行有
    assert body["alert_pb_pct"] == 0.2
    assert body["alerts_count"] == sum(1 for r in body["rows"] if r["alerts"])
    assert body["alerts_count"] == 40


def test_alerts_threshold_configurable_and_boundary(env):
    _seed(code="600036", pb_pct_5y=0.12)
    _seed(code="002142", name="宁波银行", category="城商行", pb_pct_5y=0.20)  # 边界 == 阈值
    body = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    rows = _by_code(body)
    assert _alert_codes(rows[("CN", "600036")]) == ["pb_low_percentile"]
    assert _alert_codes(rows[("CN", "002142")]) == ["pb_low_percentile"]  # ≤ 阈值即命中

    # 阈值调到 0.10 → 0.12 / 0.20 均不命中
    env.monkeypatch.setattr(bank_store, "get_settings",
                            lambda: Settings(bank_alert_pb_pct=0.10))
    body2 = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    rows2 = _by_code(body2)
    assert rows2[("CN", "600036")]["alerts"] == []
    assert rows2[("CN", "002142")]["alerts"] == []
    assert body2["alert_pb_pct"] == 0.1

    # 阈值调到 0.15 → 仅 0.12 命中，value/threshold 随配置变化
    env.monkeypatch.setattr(bank_store, "get_settings",
                            lambda: Settings(bank_alert_pb_pct=0.15))
    body3 = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    rows3 = _by_code(body3)
    assert _alert_codes(rows3[("CN", "600036")]) == ["pb_low_percentile"]
    assert rows3[("CN", "600036")]["alerts"][0]["threshold"] == 0.15
    assert rows3[("CN", "002142")]["alerts"] == []


def test_detail_alerts_and_watched(env):
    _seed(code="600036", pb_pct_5y=0.12)
    _seed(code="601169", name="北京银行", category="城商行", pb_pct_5y=0.05,
          stale=1, stale_reason="过期")
    _seed(code="601398", name="工商银行", category="国有大行", pb_pct_5y=None)
    env.client.put("/api/banks/watchlist/CN/600036")

    d = env.client.get("/api/banks/CN/600036").json()
    assert d["watched"] is True
    assert _alert_codes(d) == ["pb_low_percentile"]
    assert d["alerts"][0]["value"] == 0.12 and d["alerts"][0]["threshold"] == 0.2
    assert d["alert_notes"] == []

    d2 = env.client.get("/api/banks/CN/601169").json()
    assert d2["watched"] is False
    assert _alert_codes(d2) == ["stale"]
    assert "pb_low_percentile" not in _alert_codes(d2)

    # 未刷新过（无快照）→ missing_data
    d3 = env.client.get("/api/banks/CN/002839").json()
    assert d3["watched"] is False and _alert_codes(d3) == ["missing_data"]

    # 样本不足 → 无价格提示 + notes
    d4 = env.client.get("/api/banks/CN/601398").json()
    assert d4["alerts"] == [] and d4["alert_notes"] == ["近5年PB样本不足"]


def test_get_is_read_only_for_metrics_and_watchlist(env):
    _seed(code="600036", pb_pct_5y=0.12)
    env.client.put("/api/banks/watchlist/CN/600036")
    before_metrics = bank_store.get_metrics("CN", "600036")
    before_wl = list(bank_store.list_watchlist())
    for url in ("/api/banks/overview", "/api/banks/overview?watchlist=1",
                "/api/banks/CN/600036", "/api/banks/CN/601169",
                "/api/banks/schedule", "/api/banks/refresh/status"):
        r = env.client.get(url)
        assert r.status_code == 200, (url, r.text)
    assert bank_store.get_metrics("CN", "600036") == before_metrics
    assert bank_store.list_watchlist() == before_wl
    assert bank_store.list_runs() == []
    # 测试后清空（保持数据干净）
    env.client.delete("/api/banks/watchlist/CN/600036")
    assert bank_store.list_watchlist() == []
