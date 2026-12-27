# -*- coding: utf-8 -*-
"""宏观晨间调度：06:40/08:30 cron 语义、重试判定、任务触发、US 假日与幂等注册。"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app import db as app_db
from app.services.macro import refresh as macro_refresh
from app.services.macro import scheduler as macro_scheduler
from app.services.macro import stats as macro_stats
from app.services.macro import store as macro_store

TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    monkeypatch.setattr(macro_store, "MACRO_DIR", tmp_path / "macro")
    return tmp_path


def _bdays(start: str, end: str) -> list[str]:
    return [d.date().isoformat() for d in pd.bdate_range(start, end)]


def _seed(days: list[str]) -> None:
    rows = []
    for i, d in enumerate(days):
        rows.extend([
            {"series": "us_yield_1y", "date": d, "value": 4.3 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "us_yield_5y", "date": d, "value": 4.4 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "us_yield_10y", "date": d, "value": 4.5 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "us_yield_30y", "date": d, "value": 5.0 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "sp500", "date": d, "value": 5000.0 + i,
             "source": "sina_index_us", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "nasdaq", "date": d, "value": 16000.0 + i,
             "source": "sina_index_us", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "xau_usd_oz", "date": d, "value": 3800.0 + i * 0.01,
             "source": "sina_foreign", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "brent_usd_bbl", "date": d, "value": 90.0,
             "source": "sina_foreign", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "copper_cents_lb", "date": d, "value": 560.0 + i * 0.01,
             "source": "sina_foreign", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "dxy", "date": d, "value": 104.0 + i * 0.0001,
             "source": "sina_forex_diniw", "fetched_at": "2026-12-08T06:00:00+08:00"},
            {"series": "vix", "date": d, "value": 20.0 + i * 0.001,
             "source": "cboe_vix_csv", "fetched_at": "2026-12-08T06:00:00+08:00"},
        ])
    macro_store.upsert_assets(rows)
    macro_store.upsert_rate_events([
        {"date": "2026-12-10", "direction": "hike", "change_bp": 25,
         "target_low": 4.0, "target_high": 4.25},
    ])


def _record(run_id: str, status: str, started: str,
            finished: str | None = None, trigger: str = "auto",
            errors: list | None = None, error: str | None = None) -> None:
    macro_store.record_run(run_id, trigger, started_at=started)
    macro_store.update_run(
        run_id, status=status, finished_at=finished or started, error=error,
        summary={"errors": errors or []})


# ---------------------------------------------------------------------------
# cron / 下次触发
# ---------------------------------------------------------------------------
def test_next_fire_times_tue_to_sat():
    friday_noon = datetime(2026, 12, 11, 12, 0, tzinfo=TZ)  # 周五
    times = macro_scheduler.next_run_times(friday_noon)
    assert times["next"] == "2026-12-12T06:40:00+08:00"   # 周六
    assert times["next_retry"] == "2026-12-12T08:30:00+08:00"
    saturday_noon = datetime(2026, 12, 12, 12, 0, tzinfo=TZ)
    nxt = macro_scheduler.next_run_times(saturday_noon)
    assert nxt["next"] == "2026-12-15T06:40:00+08:00"     # 跳过周日/周一
    monday_early = datetime(2026, 12, 14, 6, 0, tzinfo=TZ)
    assert macro_scheduler.next_run_times(monday_early)["next"] \
        == "2026-12-15T06:40:00+08:00"


def test_scheduler_registration_is_idempotent():
    s1 = macro_scheduler.start_scheduler()
    try:
        assert s1 is not None and s1.running
        jobs = {j.id for j in s1.get_jobs()}
        assert jobs == {"macro_morning", "macro_retry"}
        s2 = macro_scheduler.start_scheduler()
        assert s2 is s1
        assert len(s2.get_jobs()) == 2
        st = macro_scheduler.scheduler_status()
        assert st["running"] is True and st["next"] and st["next_retry"]
        assert st["morning_cron"] == "40 6 * * 2-6"
        assert st["retry_cron"] == "30 8 * * 2-6"
    finally:
        macro_scheduler.stop_scheduler()
    assert macro_scheduler.scheduler_status()["running"] is False
    # 重启（重新 start）仍是同一组两个任务，不累积重复。
    s3 = macro_scheduler.start_scheduler()
    try:
        assert len(s3.get_jobs()) == 2
    finally:
        macro_scheduler.stop_scheduler()


# ---------------------------------------------------------------------------
# 08:30 重试判定
# ---------------------------------------------------------------------------
def test_retry_decision_cases(env, monkeypatch):
    at = datetime(2026, 12, 8, 8, 30, tzinfo=TZ)  # 周二 08:30
    assert macro_scheduler.retry_decision(at) == {
        "run": True, "reason": "no_run_today"}

    days = _bdays("2026-11-02", "2026-12-07")
    _seed(days)
    _record("r1", "succeeded", "2026-12-08T06:40:00+08:00",
            "2026-12-08T06:41:00+08:00")
    d = macro_scheduler.retry_decision(at)
    assert d["run"] is False and d["reason"] == "fresh"

    # 当天最新一次失败 → 重试。
    _record("r2", "failed", "2026-12-08T07:10:00+08:00",
            "2026-12-08T07:10:05+08:00", error="ConnectionError: down")
    d = macro_scheduler.retry_decision(at)
    assert d["run"] is True and d["reason"] == "failed_today"

    # 成功但抓取报错（degraded）→ 重试。
    _record("r3", "degraded", "2026-12-08T07:20:00+08:00",
            "2026-12-08T07:21:00+08:00",
            errors=[{"source": "sina_foreign", "symbol": "XAU",
                     "error": "TimeoutError: down"}])
    d = macro_scheduler.retry_decision(at)
    assert d["run"] is True and d["reason"] == "errors_today"

    # 成功且无报错，但某序列落后基准 ≥2 交易日 → 重试。
    _record("r4", "succeeded", "2026-12-08T07:30:00+08:00",
            "2026-12-08T07:31:00+08:00")
    with app_db.connect() as conn:
        conn.execute("DELETE FROM macro_asset_daily "
                     "WHERE series='vix' AND date>='2026-12-03'")
    d = macro_scheduler.retry_decision(at)
    assert d["run"] is True and d["reason"] == "series_behind"
    assert any(b["series"] == "vix" for b in d["behind"])

    # 已重试成功 → 不再重复。
    _record("r5", "succeeded", "2026-12-08T08:30:00+08:00",
            "2026-12-08T08:31:00+08:00", trigger="retry")
    d = macro_scheduler.retry_decision(at)
    assert d["run"] is False and d["reason"] == "already_retried"

    monkeypatch.setattr(macro_refresh, "is_running", lambda: True)
    assert macro_scheduler.retry_decision(at)["reason"] == "running"


def test_morning_and_retry_jobs_call_run_now(env, monkeypatch):
    calls: list[str] = []

    def fake_run(trigger):
        calls.append(trigger)
        return {"status": "succeeded"}

    monkeypatch.setattr(macro_scheduler.refresh, "run_now", fake_run)
    monkeypatch.setattr(macro_scheduler.refresh, "is_running", lambda: False)
    macro_scheduler.run_morning()
    assert calls == ["auto"]
    monkeypatch.setattr(macro_scheduler, "retry_decision",
                        lambda now=None: {"run": True, "reason": "test"})
    macro_scheduler.run_retry()
    assert calls == ["auto", "retry"]
    monkeypatch.setattr(macro_scheduler, "retry_decision",
                        lambda now=None: {"run": False, "reason": "fresh"})
    macro_scheduler.run_retry()
    assert calls == ["auto", "retry"]


# ---------------------------------------------------------------------------
# US 假日：无新数据不算错、不误标 stale
# ---------------------------------------------------------------------------
def test_us_holiday_no_new_data_not_error(env, monkeypatch):
    days = _bdays("2026-11-02", "2026-12-04")
    _seed(days)
    tue_morning = datetime(2026, 12, 8, 9, 0, tzinfo=TZ)  # 周一 12-07 休市
    _record("rok", "succeeded", "2026-12-08T06:40:00+08:00",
            "2026-12-08T06:41:00+08:00")
    body = macro_stats.build_overview("1y", now=tue_morning)
    assert body["as_of"]["us"] == "2026-12-04"
    assert body["stale"] is False
    for item in body["commodities"].values():
        assert item["stale"] is False
    assert body["ratios"]["gold_oil"]["stale"] is False

    # 晨间刷新拿到与上次相同的最新日期（假日无新数据）→ succeeded，不算错误。
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "treasury_rows",
        lambda years, get_text=None: ([
            {"series": "us_yield_10y", "date": "2026-12-04", "value": 4.92,
             "source": "treasury_csv", "fetched_at": "t"}] * 4, []))
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_fed_events",
        lambda: ([{"date": "2026-12-10", "direction": "hike",
                   "change_bp": 25, "target_low": 4.0,
                   "target_high": 4.25}], None))
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_us_index",
        lambda symbol, drop_today=None: {"2026-12-04": 5000.0})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_foreign_futures",
        lambda symbol, drop_today=None: {"2026-12-04": 3800.0})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_dxy",
        lambda drop_today=None: {"2026-12-04": 104.0})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_vix",
        lambda drop_today=None: {"2026-12-04": 20.0})
    out = macro_refresh.run_now("auto")
    assert out["status"] == "succeeded"
    assert out["summary"]["errors"] == []
    body2 = macro_stats.build_overview("1y", now=tue_morning)
    assert body2["stale"] is False


def test_retry_skip_when_running(env, monkeypatch):
    monkeypatch.setattr(macro_refresh, "is_running", lambda: True)
    calls = []
    monkeypatch.setattr(macro_scheduler.refresh, "run_now",
                        lambda trigger: calls.append(trigger))
    macro_scheduler.run_morning()
    macro_scheduler.run_retry()
    assert calls == []
