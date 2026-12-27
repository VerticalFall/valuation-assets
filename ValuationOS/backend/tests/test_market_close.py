# -*- coding: utf-8 -*-
"""市场收盘分阶段刷新（M1/M2）：15:35 点位快照、18:40 官方同日闸门、API 日期拆分。

全部使用假时钟 + mock 抓取 + 临时 market 目录；不触网，不启动真实调度。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app import db as app_db
from app.services import market_quote
from app.services import market_refresh
from app.services import market_scheduler
from app.services import market_store as store
from app.services import market_temp as mt

TZ = ZoneInfo("Asia/Shanghai")
FIXTURES = Path(__file__).parent / "fixtures" / "market"
TRADING_DATES = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09",
                 "2026-12-10", "2026-12-11"]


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
    monkeypatch.setattr(market_refresh, "_fetch_national_team_summary",
                        lambda: None)
    # 交易日历走假缓存（不触网、不读真实缓存）
    monkeypatch.setattr(store, "_cached_calendar", lambda: list(TRADING_DATES))
    return path


def _load_rows() -> list[dict]:
    df = pd.read_csv(FIXTURES / "hs300_daily.csv", dtype={"日期": str})
    return mt.parse_hs300_daily(df)


def _snapshot(as_of: str = "2026-12-10") -> dict:
    snap = mt.build_snapshot(_load_rows(), bond={"value": 1.5368,
                                                "date": "2026-12-09",
                                                "stale": False},
                             updated_at="2026-12-10T01:00:00+08:00")
    snap["as_of"] = as_of
    store.save_snapshot(snap)
    return snap


def _today_quote_frame(close: float = 3989.75, day: str = "2026-12-11") -> pd.DataFrame:
    return pd.DataFrame({"date": ["2026-12-10", day],
                         "open": [4000.0, 3980.0],
                         "close": [4016.95, close],
                         "high": [4020.0, 4000.0],
                         "low": [3990.0, 3970.0]})


# ---------------------------------------------------------------------------
# 15:35 收盘点位快照
# ---------------------------------------------------------------------------
def test_close_snapshot_writes_today_point(tmp_market, monkeypatch):
    now = datetime(2026, 12, 11, 15, 35, tzinfo=TZ)
    monkeypatch.setattr(market_quote, "fetch_tx_daily",
                        lambda symbol="sh000300": _today_quote_frame())
    out = market_refresh.run_close_snapshot_now(now=now)
    assert out["status"] == "succeeded"
    close = store.load_close_snapshot()
    assert close["close"] == pytest.approx(3989.75)
    assert close["close_as_of"] == "2026-12-11"
    assert "腾讯" in close["close_source"]
    assert close["validated_rules"]["local_time_after_15_00"] is True
    # 不触发温度重算：没有 snapshot.json
    assert store.load_snapshot() is None


def test_close_snapshot_rejects_t_minus_one_and_before_1500(tmp_market, monkeypatch):
    # 数据日 T-1 → 拒绝（不得用旧点位冒充当日）
    monkeypatch.setattr(market_quote, "fetch_tx_daily",
                        lambda symbol="sh000300": _today_quote_frame(day="2026-12-10"))
    monkeypatch.setattr(market_quote, "fetch_sina_daily",
                        lambda symbol="sh000300": _today_quote_frame(day="2026-12-10"))
    now = datetime(2026, 12, 11, 15, 35, tzinfo=TZ)
    out = market_refresh.run_close_snapshot_now(now=now)
    assert out["status"] == "failed"
    assert "不是当日" in out["error"]
    assert store.load_close_snapshot() is None

    # 本地时钟 < 15:00 → 拒绝
    monkeypatch.setattr(market_quote, "fetch_tx_daily",
                        lambda symbol="sh000300": _today_quote_frame())
    monkeypatch.setattr(market_quote, "fetch_sina_daily",
                        lambda symbol="sh000300": _today_quote_frame())
    out2 = market_refresh.run_close_snapshot_now(
        now=datetime(2026, 12, 11, 14, 50, tzinfo=TZ))
    assert out2["status"] == "failed"
    assert "早于 15:00" in out2["error"]
    assert store.load_close_snapshot() is None


def test_close_snapshot_same_day_dedup_and_no_regression(tmp_market, monkeypatch):
    store.save_close_snapshot({"close": 3989.75, "close_as_of": "2026-12-11",
                               "close_source": "stub"})
    called = []
    monkeypatch.setattr(market_quote, "fetch_tx_daily",
                        lambda symbol="sh000300": called.append(1) or _today_quote_frame())
    out = market_refresh.run_close_snapshot_now(
        now=datetime(2026, 12, 11, 15, 40, tzinfo=TZ))
    assert out["status"] == "skipped"
    assert called == []   # 同日闸门：不重复抓取

    # 旧日期不得覆盖新点位
    with pytest.raises(ValueError):
        store.save_close_snapshot({"close": 1.0, "close_as_of": "2026-12-10",
                                   "close_source": "stub"})


# ---------------------------------------------------------------------------
# API 日期拆分：close_as_of / valuation_as_of / pending_today / stale 边界
# ---------------------------------------------------------------------------
def test_public_payload_separates_close_and_valuation_dates(tmp_market):
    _snapshot("2026-12-10")
    store.save_close_snapshot({"close": 3989.75, "close_as_of": "2026-12-11",
                               "close_source": "腾讯日线（测试）"})
    body = store.public_payload(now=datetime(2026, 12, 11, 16, 0, tzinfo=TZ))
    assert body["close"] == pytest.approx(3989.75)
    assert body["close_as_of"] == "2026-12-11"
    assert body["valuation_as_of"] == "2026-12-10"
    assert body["as_of"] == "2026-12-10"
    assert body["pending_today"] is True
    assert "待官方估值" in body["pending_reason"]
    assert body["expected_valuation_as_of"] == "2026-12-10"
    # 20:30 前 T-1 估值不算 stale（点位已是当日）
    assert body["stale"] is False
    assert body["bond_yield_as_of"] == "2026-12-09"

    # 20:30 后官方估值仍未更新 → stale（按交易日边界）
    late = store.public_payload(now=datetime(2026, 12, 11, 20, 45, tzinfo=TZ))
    assert late["pending_today"] is True
    assert late["stale"] is True
    assert "20:30" in (late["stale_reason"] or "")
    assert late["temp"] == body["temp"]   # 旧温度保留，绝不混用 T-1 PE 重算


def test_public_payload_before_close_not_pending(tmp_market):
    _snapshot("2026-12-10")
    body = store.public_payload(now=datetime(2026, 12, 11, 10, 0, tzinfo=TZ))
    assert body["pending_today"] is False
    assert body["expected_valuation_as_of"] == "2026-12-10"
    assert body["stale"] is False


# ---------------------------------------------------------------------------
# 18:40 官方估值尝试：同日闸门
# ---------------------------------------------------------------------------
def _hs300_frame() -> pd.DataFrame:
    return pd.read_csv(FIXTURES / "hs300_daily.csv", dtype={"日期": str})


def _bond_frame(day: str = "2026-12-09") -> pd.DataFrame:
    return pd.DataFrame({"日期": ["2026-12-08", day],
                         "中国国债收益率10年": [1.5461, 1.5368]})


def test_official_attempt_same_day_recomputes(tmp_market, tmp_db, monkeypatch):
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())
    monkeypatch.setattr(mt, "fetch_bond_yield", lambda: _bond_frame())
    store.save_close_snapshot({"close": 3995.85, "close_as_of": "2026-12-09",
                               "close_source": "腾讯日线（测试）"})
    now = datetime(2026, 12, 9, 18, 40, tzinfo=TZ)
    out = market_refresh.run_official_attempt_now(now=now)
    assert out["status"] == "succeeded", out
    snap = store.load_snapshot()
    assert snap["as_of"] == "2026-12-09"
    assert snap["temp"] == pytest.approx(36.2, abs=0.5)
    # close.json 保留 15:35 已验证点位（同日，不被官方覆盖）
    assert store.load_close_snapshot()["close_as_of"] == "2026-12-09"


def test_official_attempt_mixed_dates_keeps_old_temperature(tmp_market, tmp_db,
                                                            monkeypatch):
    _snapshot("2026-12-09")
    before = store.load_snapshot()
    store.save_close_snapshot({"close": 3989.75, "close_as_of": "2026-12-11",
                               "close_source": "腾讯日线（测试）"})
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())
    monkeypatch.setattr(mt, "fetch_bond_yield", lambda: _bond_frame())
    out = market_refresh.run_official_attempt_now(
        now=datetime(2026, 12, 11, 18, 40, tzinfo=TZ))
    assert out["status"] == "pending", out
    assert "不一致" in (out["summary"]["note"] if out.get("summary") else "")
    after = store.load_snapshot()
    assert after["as_of"] == before["as_of"] == "2026-12-09"
    assert after["temp"] == before["temp"]
    assert store.load_close_snapshot()["close_as_of"] == "2026-12-11"


def test_official_attempt_skips_when_already_current(tmp_market, tmp_db,
                                                     monkeypatch):
    _snapshot("2026-12-11")

    def boom(**k):
        raise AssertionError("已是最新估值日，不应再抓官方日线")

    monkeypatch.setattr(mt, "fetch_hs300_daily", boom)
    out = market_refresh.run_official_attempt_now(
        now=datetime(2026, 12, 11, 18, 40, tzinfo=TZ))
    assert out["status"] == "skipped"


def test_official_attempt_bond_failure_is_degraded_not_fatal(tmp_market, tmp_db,
                                                             monkeypatch):
    monkeypatch.setattr(mt, "fetch_hs300_daily", lambda **k: _hs300_frame())
    monkeypatch.setattr(mt, "fetch_bond_yield",
                        lambda: (_ for _ in ()).throw(RuntimeError("bond down")))
    out = market_refresh.run_official_attempt_now(
        now=datetime(2026, 12, 9, 18, 40, tzinfo=TZ))
    assert out["status"] == "degraded"
    snap = store.load_snapshot()
    assert snap["as_of"] == "2026-12-09"
    # 首次运行无旧国债值 → 明确缺失（None），不写 0
    assert snap["bond_yield"] is None


# ---------------------------------------------------------------------------
# 启动补跑（17:30 后）与调度状态
# ---------------------------------------------------------------------------
def test_catch_up_decision_after_1730(tmp_market):
    # 17:40：close 缺失 → 只补 close（官方尝试要等 18:40）
    d = market_scheduler.catch_up_decision(
        now=datetime(2026, 12, 11, 17, 40, tzinfo=TZ))
    assert d["run"] is True and d["actions"] == ["close"]

    # 19:00：close 缺失且估值落后 → close + official
    d2 = market_scheduler.catch_up_decision(
        now=datetime(2026, 12, 11, 19, 0, tzinfo=TZ))
    assert d2["actions"] == ["close", "official"]

    # close 已是当日、估值落后 → 只补 official
    store.save_close_snapshot({"close": 3989.75, "close_as_of": "2026-12-11",
                               "close_source": "stub"})
    d3 = market_scheduler.catch_up_decision(
        now=datetime(2026, 12, 11, 19, 0, tzinfo=TZ))
    assert d3["actions"] == ["official"]

    # 17:30 前不补
    assert market_scheduler.catch_up_decision(
        now=datetime(2026, 12, 11, 17, 0, tzinfo=TZ))["reason"] == "before_window"

    # 周末不补
    assert market_scheduler.catch_up_decision(
        now=datetime(2026, 12, 12, 19, 0, tzinfo=TZ))["reason"] == "non_trading_day"


def test_catch_up_runs_actions_sequentially(tmp_market, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(market_refresh, "run_close_snapshot_now",
                        lambda trigger="auto", now=None: calls.append("close") or {"status": "ok"})
    monkeypatch.setattr(market_refresh, "run_official_attempt_now",
                        lambda trigger="auto", now=None: calls.append("official") or {"status": "ok"})
    market_scheduler.catch_up(now=datetime(2026, 12, 11, 20, 0, tzinfo=TZ))
    assert calls == ["close", "official"]


def test_market_status_exposes_schedule_and_pending(tmp_market, tmp_db):
    _snapshot("2026-12-10")
    status = market_refresh.status(now=datetime(2026, 12, 11, 16, 0, tzinfo=TZ))
    assert status["pending_today"] is True
    assert status["valuation_as_of"] == "2026-12-10"
    assert status["schedule"]["close_snapshot"] == "15:35"
    assert status["schedule"]["official_attempt"] == "18:40"
    assert status["follows_dividend_refresh"] is True
