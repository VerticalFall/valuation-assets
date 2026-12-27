# -*- coding: utf-8 -*-
"""量能收盘缺失补试（M3）：15:05 后发现缺失 → 当日 17:30 补试一次。

全部假时钟 + 可注入 schedule；不触网、不启动线程。
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.volume import refresh as vol

TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture(autouse=True)
def _reset_state():
    vol.reset_close_retry_state()
    yield
    vol.reset_close_retry_state()


def _degraded(trigger: str = "auto", *, stale: bool = True,
              last: str | None = "2026-12-10",
              expected: str = "2026-12-11") -> dict:
    return {"status": "degraded",
            "summary": {"trigger": trigger, "stale": stale,
                        "last_date": last, "expected_date": expected}}


def test_missing_after_1505_schedules_1730_once(monkeypatch):
    calls: list[float] = []
    now = datetime(2026, 12, 11, 15, 12, tzinfo=TZ)
    ok = vol.maybe_schedule_close_retry(
        _degraded(), now=now, schedule=lambda delay, fn: calls.append(delay))
    assert ok is True
    assert calls == [(17 * 60 + 30 - (15 * 60 + 12)) * 60]  # 15:12 → 17:30
    assert vol._close_retry_at.isoformat().startswith("2026-12-11T17:30")

    # 同一天重复安排 → 去重
    calls.clear()
    assert vol.maybe_schedule_close_retry(
        _degraded(), now=now, schedule=lambda delay, fn: calls.append(delay)) is False
    assert calls == []


def test_no_schedule_when_current_or_manual_or_late(monkeypatch):
    now = datetime(2026, 12, 11, 15, 12, tzinfo=TZ)
    schedule = lambda delay, fn: None  # noqa: E731

    ok = {"status": "succeeded",
          "summary": {"trigger": "auto", "stale": False,
                      "last_date": "2026-12-11", "expected_date": "2026-12-11"}}
    assert vol.maybe_schedule_close_retry(ok, now=now, schedule=schedule) is False

    # 手动刷新不自动排重试
    assert vol.maybe_schedule_close_retry(
        _degraded(trigger="manual"), now=now, schedule=schedule) is False

    # 17:30 后不再安排
    assert vol.maybe_schedule_close_retry(
        _degraded(), now=datetime(2026, 12, 11, 17, 31, tzinfo=TZ),
        schedule=schedule) is False


def test_timer_fire_rechecks_and_runs_once(monkeypatch):
    captured = {}
    now = datetime(2026, 12, 11, 15, 12, tzinfo=TZ)

    def fake_schedule(delay, fn):
        captured["delay"] = delay
        captured["fn"] = fn

    assert vol.maybe_schedule_close_retry(_degraded(), now=now,
                                          schedule=fake_schedule) is True
    runs: list[dict] = []
    monkeypatch.setattr(vol, "catch_up_decision",
                        lambda now=None: {"run": True, "reason": "missing_recent",
                                          "last_date": "2026-12-10",
                                          "expected_date": "2026-12-11"})
    monkeypatch.setattr(vol, "run_now",
                        lambda trigger="manual", mode="auto": runs.append(
                            {"trigger": trigger, "mode": mode}) or {"status": "ok"})
    captured["fn"]()
    assert runs == [{"trigger": "auto", "mode": "recent"}]
    assert vol._close_retry_at is None

    # 若 17:30 前已被其它运行补齐 → 补试回调跳过
    vol.reset_close_retry_state()
    assert vol.maybe_schedule_close_retry(_degraded(), now=now,
                                          schedule=fake_schedule) is True
    monkeypatch.setattr(vol, "catch_up_decision",
                        lambda now=None: {"run": False, "reason": "already_current"})
    runs.clear()
    captured["fn"]()
    assert runs == []


def test_hard_exception_also_schedules_retry(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(vol, "maybe_schedule_close_retry",
                        lambda result, **k: calls.append(result) or True)
    monkeypatch.setattr(vol.store, "count_daily", lambda: 1)
    monkeypatch.setattr(vol.store, "record_run", lambda *a, **k: None)
    monkeypatch.setattr(vol.store, "update_run", lambda *a, **k: None)
    monkeypatch.setattr(vol.store, "write_state", lambda *a, **k: None)
    monkeypatch.setattr(vol.store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-11"})
    monkeypatch.setattr(vol.store, "latest_daily",
                        lambda: {"date": "2026-12-10"})

    def boom(*a, **k):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(vol.fetch_mod, "fetch_range", boom)
    out = vol._execute("rid-hard-fail", "auto", "recent")
    assert out["status"] == "failed"
    assert len(calls) == 1
    assert calls[0]["summary"]["trigger"] == "auto"
    assert calls[0]["summary"]["expected_date"] == "2026-12-11"


def test_status_exposes_close_retry(monkeypatch):
    # 只读状态用桩，避免读真实 DB
    monkeypatch.setattr(vol.store, "latest_finished_run", lambda: None)
    monkeypatch.setattr(vol.store, "list_runs", lambda n=10: [])
    monkeypatch.setattr(vol.store, "latest_daily", lambda: None)
    monkeypatch.setattr(vol.store, "count_daily", lambda: 0)
    vol.reset_close_retry_state()
    vol._close_retry_at = datetime(2026, 12, 11, 17, 30, tzinfo=TZ)
    try:
        out = vol.status()
    finally:
        vol._close_retry_at = None
    assert out["close_retry_time"] == "17:30"
    assert out["close_retry_at"].startswith("2026-12-11T17:30")
    assert "17:30" in out["note"]
