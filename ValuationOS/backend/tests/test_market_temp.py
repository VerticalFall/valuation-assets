# -*- coding: utf-8 -*-
"""市场温度：五因子公式/边界/样本不足/股债利差/顶底标注/快照/API（全离线 fixture）。

fixture 为真实上游快照（2026-12-10 抓取）：
- hs300_daily.csv：中证 000300 日线 + 滚动PE + 成交金额（2005-01-01 起）；
- bond_yield_em.csv：东财 10Y 中国国债收益率（末日 2026-12-09 1.5368%）；
- div_000922_daily.csv：中证红利日线（含成交金额），用于红利温度。
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.services import market_refresh
from app.services import market_store as store
from app.services import market_temp as mt

FIXTURES = Path(__file__).parent / "fixtures" / "market"


def _load_hs300():
    df = pd.read_csv(FIXTURES / "hs300_daily.csv", dtype={"日期": str})
    return mt.parse_hs300_daily(df)


def _load_bond():
    df = pd.read_csv(FIXTURES / "bond_yield_em.csv", dtype={"日期": str})
    return mt.parse_bond_yield(df)


def _load_div():
    df = pd.read_csv(FIXTURES / "div_000922_daily.csv", dtype={"日期": str})
    return mt.parse_index_daily(df)


def _business_days(start: date, n: int) -> list[date]:
    out, cur = [], start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def _rows(closes: list[float], pe: float | None = 10.0,
          amount: float | None = 100.0) -> list[dict]:
    days = _business_days(date(2018, 1, 1), len(closes))
    return [{"date": d.isoformat(), "close": c, "pe_ttm": pe, "amount": amount}
            for d, c in zip(days, closes)]


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    return app_db


@pytest.fixture()
def tmp_market(tmp_path, monkeypatch):
    path = tmp_path / "market"
    monkeypatch.setattr(store, "MARKET_DIR", path)
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    # 离线隔离：默认不读本地国家队 payload（成功用例单独覆盖）
    monkeypatch.setattr(market_refresh, "_fetch_national_team_summary",
                        lambda: None)
    return path


@pytest.fixture()
def client(tmp_db):
    return TestClient(main_module.app)


# ---------------------------------------------------------------------------
# 五因子公式（真实 fixture 复算，对齐 PM 本地值）
# ---------------------------------------------------------------------------
def test_hs300_five_factors_and_temperature_match_pm():
    rows = _load_hs300()
    assert rows[-1] == {"date": "2026-12-09", "close": 3995.85,
                        "pe_ttm": 13.07, "amount": 3628.3}
    factors = mt.compute_factors(rows)
    assert factors["pos"] == pytest.approx(44.0, abs=0.1)
    assert factors["ma"] == pytest.approx(18.3, abs=0.1)
    assert factors["mom"] == pytest.approx(25.3, abs=0.1)
    assert factors["val"] == pytest.approx(47.9, abs=0.1)
    assert factors["heat"] == pytest.approx(35.3, abs=0.1)
    temp = mt.compute_temperature(factors)
    assert temp == pytest.approx(36.2, abs=0.5)
    assert mt.zone_for(temp)["key"] == "infant_bottom"
    assert mt.zone_for(temp)["label"] == "婴儿底/偏低"


def test_weights_and_contributions_sum_to_temperature():
    rows = _load_hs300()
    snap = mt.build_snapshot(
        rows, bond={"value": 1.5368, "date": "2026-12-09", "stale": False},
        updated_at="2026-12-10T01:00:00+08:00")
    assert snap["weights"] == {"pos": 30, "ma": 20, "mom": 15, "val": 25,
                               "heat": 10}
    total = sum(snap["contributions"].values())
    assert total == pytest.approx(snap["temp"], abs=0.1)
    assert snap["available"] is True
    assert snap["as_of"] == "2026-12-09"


def test_ma_and_mom_clamp_boundaries():
    flat = [100.0] * 300
    assert mt.factor_ma(flat, -1) == pytest.approx(50.0)
    spike = flat[:-1] + [1000.0]
    assert mt.factor_ma(spike, -1) == 100.0
    crash = flat[:-1] + [1.0]
    assert mt.factor_ma(crash, -1) == 0.0

    base = [100.0] * 61
    assert mt.factor_mom(base[:-1] + [200.0], -1) == 100.0
    assert mt.factor_mom(base[:-1] + [10.0], -1) == 0.0


def test_insufficient_samples_return_none_not_zero():
    rows = _rows([100.0 + i * 0.1 for i in range(120)], pe=10.0, amount=50.0)
    factors = mt.compute_factors(rows)
    assert factors["pos"] is None          # <750
    assert factors["ma"] is None           # <250
    assert factors["mom"] is not None      # 120 > 61
    assert factors["val"] is None          # <750 PE 样本
    assert factors["heat"] is None         # <750 → 无热度
    assert mt.compute_temperature(factors) is None


def test_heat_missing_amount_degrades_partial():
    rows = _load_div()
    for r in rows:
        r["amount"] = None
    factors = mt.compute_factors(rows)
    assert factors["heat"] is None
    assert factors["pos"] is not None and factors["val"] is not None
    assert mt.compute_temperature(factors) is None


def test_heat_high_when_recent_turnover_spikes():
    amounts = [100.0] * 795 + [300.0] * 5
    rows = _rows([100.0] * 800, pe=10.0)
    for r, a in zip(rows, amounts):
        r["amount"] = a
    factors = mt.compute_factors(rows)
    assert factors["heat"] is not None
    assert 80 <= factors["heat"] <= 100


def test_val_percentile_includes_equal_values():
    # 800 个交易日内 PE 从 1 递增到 8；最后一个值等于最大值 → 包含等号应为 100%
    pes = [1 + (i % 8) for i in range(800)]
    rows = _rows([100.0] * 800, amount=100.0)
    for r, p in zip(rows, pes):
        r["pe_ttm"] = float(p)
    factors = mt.compute_factors(rows)
    assert factors["val"] == pytest.approx(100.0, abs=0.01)


def test_zone_thresholds():
    assert mt.zone_for(24.9)["key"] == "diamond_bottom"
    assert mt.zone_for(25.0)["key"] == "infant_bottom"
    assert mt.zone_for(44.9)["key"] == "infant_bottom"
    assert mt.zone_for(45.0)["key"] == "neutral"
    assert mt.zone_for(64.9)["key"] == "neutral"
    assert mt.zone_for(65.0)["key"] == "warm"
    assert mt.zone_for(84.9)["key"] == "warm"
    assert mt.zone_for(85.0)["key"] == "earth_top"
    assert mt.zone_for(None) is None
    for z in ("diamond_bottom", "infant_bottom", "neutral", "warm", "earth_top"):
        assert z in {mt.zone_for(t)["key"] for t in (10, 30, 50, 70, 90)}


def test_dividend_temperature_matches_pm_with_real_fixture():
    rows = _load_div()
    factors = mt.compute_factors(rows)
    temp = mt.compute_temperature(factors)
    assert temp == pytest.approx(60.1, abs=0.5)
    assert factors["val"] == pytest.approx(83.5, abs=0.2)


def test_parse_amount_missing_is_none_not_zero():
    df = pd.DataFrame({"日期": ["2026-12-08", "2026-12-09"],
                       "收盘": [1.0, 2.0], "滚动市盈率": [9.0, 9.1]})
    rows = mt.parse_index_daily(df)
    assert rows[-1]["amount"] is None


def test_parse_bond_yield_latest_non_null():
    bond = _load_bond()
    assert bond["date"] == "2026-12-09"
    assert bond["value"] == pytest.approx(1.5368)


def test_equity_bond_spread_and_dividend_spreads():
    assert mt.equity_bond_spread(13.07, 1.5368) == pytest.approx(6.11, abs=0.01)
    assert mt.equity_bond_spread(9.10, 1.5368) == pytest.approx(9.45, abs=0.01)
    assert mt.equity_bond_spread(None, 1.5368) is None
    assert mt.equity_bond_spread(13.07, None) is None
    spreads, details = mt.dividend_spreads(
        {"000922": {"pe_ttm": 9.10, "asof": "2026-12-09", "stale": 0},
         "H30269": None}, 1.5368)
    assert spreads["000922"] == pytest.approx(9.45, abs=0.01)
    assert spreads["H30269"] is None
    assert details["000922"]["asof"] == "2026-12-09"


def test_vanes_two_local_two_unavailable():
    factors = {"pos": 44.0, "ma": 18.3, "mom": 25.3, "val": 47.9, "heat": 35.3}
    vanes = mt.build_vanes(
        13.07, factors, "2026-12-09",
        {"available": True, "cum_net": 6902.2, "share_date": "2026-12-09"})
    assert [v["key"] for v in vanes] == [
        "huijin_national_team", "market_pe", "net_change", "social_security"]
    assert vanes[0]["status"] == "ok"
    assert vanes[0]["value"] == pytest.approx(6902.2)
    assert vanes[0]["direction"] == "up"
    assert vanes[1]["status"] == "ok"
    assert vanes[1]["value"] == pytest.approx(13.07)
    assert vanes[1]["percentile"] == pytest.approx(47.9)
    assert vanes[1]["percentile_zone"]["key"] == "neutral"
    assert vanes[2]["status"] == "unavailable" and vanes[2]["value"] is None
    assert vanes[3]["status"] == "unavailable" and vanes[3]["value"] is None
    # 无本地国家队摘要时不伪造
    no_nt = mt.build_vanes(13.07, factors, "2026-12-09", None)
    assert no_nt[0]["status"] == "unavailable"
    assert no_nt[0]["value"] is None


def test_history_markers_static_and_stats():
    assert len(mt.HISTORY_MARKERS) >= 8
    kinds = {m["kind"] for m in mt.HISTORY_MARKERS}
    assert kinds <= {"top", "bottom", "view"}
    assert kinds == {"top", "bottom", "view"}
    stats = mt.marker_stats()
    assert stats["top_avg"] == pytest.approx(91.0, abs=0.1)
    assert stats["bottom_avg"] == pytest.approx(14.7, abs=0.1)
    labels = " ".join(m["label"] for m in mt.HISTORY_MARKERS)
    assert "摘熟苹果" in labels and "地球顶" in labels and "钻石底" in labels
    assert "非买卖信号" in mt.MARKER_NOTE


def test_build_snapshot_series_and_reference():
    rows = _load_hs300()
    bond = _load_bond()
    snap = mt.build_snapshot(
        rows, bond={"value": bond["value"], "date": bond["date"],
                    "stale": False},
        dividend_snapshots={"000922": {"pe_ttm": 9.10, "asof": "2026-12-09",
                                       "stale": 0}},
        updated_at="2026-12-10T01:00:00+08:00")
    assert len(snap["series"]) <= 260
    assert snap["series"][-1]["date"] == "2026-12-09"
    assert snap["prev_temp"] is not None
    assert snap["temp_20d_ago"] is not None
    assert len(snap["full_series"]["dates"]) <= 260
    assert snap["full_series"]["window_days"] == 1260
    assert len(snap["full_series"]["dates"]) == len(snap["full_series"]["close"])
    assert len(snap["full_series"]["dates"]) == len(snap["full_series"]["temp"])
    assert snap["reference"]["site_temp"] == 36.4
    assert snap["reference"]["site_date"] == "2026-12-09"
    assert snap["dividend_spreads"]["000922"] == pytest.approx(9.45, abs=0.01)
    assert snap["marker_source"].startswith("jzzglod.site")
    assert snap["disclaimer"]
    assert len(snap["vanes"]) == 4


def test_downsample_indices_keep_first_last_extremes():
    idx = mt.downsample_indices(1000, 50, priority=(3, 900))
    assert len(idx) == 50
    assert idx == sorted(idx)
    assert idx[0] == 0 and idx[-1] == 999
    assert 3 in idx and 900 in idx
    assert mt.downsample_indices(30, 50) == list(range(30))
    assert mt.downsample_indices(0, 50) == []


# ---------------------------------------------------------------------------
# 快照存储 / API 契约
# ---------------------------------------------------------------------------
def _save_real_snapshot(asof_override: str | None = None,
                        bond_stale: bool = False) -> dict:
    rows = _load_hs300()
    bond = _load_bond()
    snap = mt.build_snapshot(
        rows, bond={"value": bond["value"], "date": bond["date"],
                    "stale": bond_stale},
        updated_at="2026-12-10T01:00:00+08:00")
    if asof_override:
        snap["as_of"] = asof_override
    store.save_snapshot(snap)
    return snap


def test_market_api_missing_snapshot_no_fake_zeros(client, tmp_market):
    r = client.get("/api/market/temperature")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False
    assert body["temp"] is None
    assert body["close"] is None
    assert body["pe_ttm"] is None
    assert body["series"] == []
    assert body["bond_yield"] is None
    assert body["stale"] is True
    # 不写 0
    assert body["factors"]["pos"] is None
    assert body["equity_bond_spread"] is None
    assert len(body["vanes"]) == 4
    assert all(v["status"] == "unavailable" and v["value"] is None
               for v in body["vanes"])


def test_market_api_contract_and_full_series(client, tmp_market):
    _save_real_snapshot()
    r = client.get("/api/market/temperature")
    assert r.status_code == 200
    body = r.json()
    for key in ("available", "as_of", "updated_at", "benchmark", "close",
                "pe_ttm", "temp", "zone", "prev_temp", "temp_20d_ago",
                "factors", "weights", "contributions", "series", "bond_yield",
                "equity_bond_spread", "dividend_spreads", "history_markers",
                "notes", "source"):
        assert key in body, key
    assert body["available"] is True
    assert body["as_of"] == "2026-12-09"
    assert body["temp"] == pytest.approx(36.2, abs=0.5)
    assert body["factors"]["pos"] == pytest.approx(44.0, abs=0.1)
    assert body["weights"] == {"pos": 30, "ma": 20, "mom": 15, "val": 25,
                               "heat": 10}
    assert body["equity_bond_spread"] == pytest.approx(6.11, abs=0.01)
    assert 0 < len(body["series"]) <= 260
    assert "full_series" not in body
    assert "_validation_daily" not in body
    assert len(store.load_snapshot()["_validation_daily"]["temperatures"]) > 260
    assert len(body["vanes"]) == 4
    assert body["vanes"][1]["value"] == pytest.approx(13.07)
    assert body["vanes"][2]["status"] == "unavailable"

    full = client.get("/api/market/temperature?full=1").json()
    assert "full_series" in full
    fs = full["full_series"]
    assert 0 < len(fs["dates"]) <= 260
    assert len(fs["dates"]) == len(fs["close"]) == len(fs["pe_ttm"]) == len(fs["temp"])


def test_market_api_stale_by_age(client, tmp_market):
    old = (date.today() - timedelta(days=10)).isoformat()
    _save_real_snapshot(asof_override=old)
    body = client.get("/api/market/temperature").json()
    assert body["stale"] is True
    assert "未更新" in (body["stale_reason"] or "")


def test_market_refresh_post_202_409_and_status(client, tmp_market, monkeypatch):
    monkeypatch.setattr(market_refresh, "start_run", lambda trigger="manual": "rid-1")
    r = client.post("/api/market/refresh")
    assert r.status_code == 202
    assert r.json() == {"run_id": "rid-1", "status": "running"}

    def boom(trigger="manual"):
        raise market_refresh.RunInProgress("已有运行")

    monkeypatch.setattr(market_refresh, "start_run", boom)
    assert client.post("/api/market/refresh").status_code == 409

    store.record_run({"id": "rid-9", "trigger": "manual", "status": "succeeded",
                      "started_at": "2026-12-09T20:00:00+08:00",
                      "finished_at": "2026-12-09T20:00:30+08:00"})
    status = client.get("/api/market/refresh/status")
    assert status.status_code == 200
    body = status.json()
    assert body["running"] is False
    assert body["last_run"]["id"] == "rid-9"
    assert body["follows_dividend_refresh"] is True


# ---------------------------------------------------------------------------
# 刷新编排：成功 / 国债失败降级 / HS300 失败保留旧快照
# ---------------------------------------------------------------------------
def _hs300_frame() -> pd.DataFrame:
    return pd.read_csv(FIXTURES / "hs300_daily.csv", dtype={"日期": str})


def test_refresh_success_uses_fetchers(tmp_market, tmp_db, monkeypatch):
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())
    monkeypatch.setattr(mt, "fetch_bond_yield", lambda: pd.DataFrame({
        "日期": ["2026-12-08", "2026-12-09"],
        "中国国债收益率10年": [1.5461, 1.5368],
    }))
    monkeypatch.setattr(
        market_refresh, "_fetch_national_team_summary",
        lambda: {"available": True, "cum_net": 6902.2,
                 "share_date": "2026-12-09"})
    out = market_refresh.run_now("manual")
    assert out["status"] == "succeeded", out
    snap = store.load_snapshot()
    assert snap["as_of"] == "2026-12-09"
    assert snap["temp"] == pytest.approx(36.2, abs=0.5)
    assert snap["bond_yield"] == pytest.approx(1.5368)
    assert snap["vanes"][0]["value"] == pytest.approx(6902.2)
    assert snap["vanes"][0]["status"] == "ok"
    assert store.latest_run()["status"] == "succeeded"
    history = store.load_history()
    assert history and history[-1]["date"] == "2026-12-09"
    assert history[-1]["temp"] == pytest.approx(36.2, abs=0.5)


def test_refresh_bond_failure_keeps_previous_bond_stale(tmp_market, tmp_db,
                                                        monkeypatch):
    _save_real_snapshot()
    old = store.load_snapshot()
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())

    def bond_boom():
        raise RuntimeError("bond upstream down")

    monkeypatch.setattr(mt, "fetch_bond_yield", bond_boom)
    out = market_refresh.run_now("manual")
    assert out["status"] == "degraded", out
    snap = store.load_snapshot()
    assert snap["as_of"] == old["as_of"]
    assert snap["bond"]["value"] == pytest.approx(old["bond"]["value"])
    assert snap["bond"]["stale"] is True
    assert snap["bond_yield"] == pytest.approx(1.5368)
    assert snap["temp"] == pytest.approx(36.2, abs=0.5)


def test_refresh_hs300_failure_keeps_previous_snapshot(tmp_market, tmp_db,
                                                       monkeypatch):
    _save_real_snapshot()
    before = store.load_snapshot()

    def boom(**k):
        raise RuntimeError("hs300 upstream down")

    monkeypatch.setattr(mt, "fetch_hs300_daily", boom)
    out = market_refresh.run_now("manual")
    assert out["status"] == "failed"
    snap = store.load_snapshot()
    assert snap["as_of"] == before["as_of"]
    assert snap["temp"] == before["temp"]
    assert store.latest_run()["status"] == "failed"


def test_refresh_rejects_upstream_regression(tmp_market, tmp_db, monkeypatch):
    rows = _load_hs300()
    snap = mt.build_snapshot(rows, updated_at="2026-12-10T01:00:00+08:00")
    snap["as_of"] = "2099-01-01"
    store.save_snapshot(snap)
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())
    out = market_refresh.run_now("manual")
    assert out["status"] == "failed"
    assert "拒绝回退" in (store.latest_run().get("error") or "")
    assert store.load_snapshot()["as_of"] == "2099-01-01"


def test_dividend_post_run_hooks_are_isolated(tmp_db, monkeypatch):
    from app.services import dividend_refresh

    calls = []

    def hook(result):
        calls.append(result.get("status"))
        return {"status": "ok"}

    monkeypatch.setattr(dividend_refresh, "_POST_RUN_HOOKS", [hook])
    outcomes = dividend_refresh._run_post_hooks({"status": "succeeded"})
    assert calls == ["succeeded"]
    assert outcomes["hook"] == {"status": "ok"}

    def bad_hook(result):
        raise RuntimeError("hook down")

    monkeypatch.setattr(dividend_refresh, "_POST_RUN_HOOKS", [bad_hook])
    outcomes = dividend_refresh._run_post_hooks({"status": "degraded"})
    assert outcomes["bad_hook"]["status"] == "failed"
