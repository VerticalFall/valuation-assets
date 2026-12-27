# -*- coding: utf-8 -*-
"""红利看门狗（APScheduler 漏触发兜底）纯函数测试。"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.config import Settings
from app.services.dividend_scheduler import watchdog_actions

TZ = ZoneInfo("Asia/Shanghai")


def _settings() -> Settings:
    return Settings(
        dividend_enabled=True,
        dividend_cron="30 19 * * 1-5",
        dividend_retry_cron="30 20 * * 1-5",
    )


def _now(hh: int, mm: int, day: int = 11) -> datetime:
    return datetime(2026, 12, day, hh, mm, tzinfo=TZ)


def test_main_missed_after_grace_triggers_catch_up():
    assert watchdog_actions(_now(19, 40), _settings(), runs=[], running=False) == ["catch_up"]


def test_before_grace_no_action():
    assert watchdog_actions(_now(19, 34), _settings(), runs=[], running=False) == []


def test_existing_failed_main_waits_for_retry_window():
    runs = [{"trigger": "auto", "status": "degraded"}]
    assert watchdog_actions(_now(19, 40), _settings(), runs=runs, running=False) == []
    assert watchdog_actions(_now(20, 40), _settings(), runs=runs, running=False) == ["retry"]


def test_retry_attempted_does_not_repeat():
    runs = [
        {"trigger": "auto", "status": "degraded"},
        {"trigger": "retry", "status": "degraded"},
    ]
    assert watchdog_actions(_now(20, 40), _settings(), runs=runs, running=False) == []


def test_retry_window_boundaries():
    runs = [{"trigger": "auto", "status": "degraded"}]
    assert watchdog_actions(_now(20, 34), _settings(), runs=runs, running=False) == []
    assert watchdog_actions(_now(20, 35), _settings(), runs=runs, running=False) == ["retry"]
    assert watchdog_actions(_now(21, 0), _settings(), runs=runs, running=False) == ["retry"]
    # 21:00 截止后不再兜底 retry（避免 too_late 日志噪声）
    assert watchdog_actions(_now(21, 1), _settings(), runs=runs, running=False) == []


def test_retry_deadline_noise_after_attempt():
    runs = [
        {"trigger": "auto", "status": "degraded"},
        {"trigger": "retry", "status": "degraded"},
    ]
    assert watchdog_actions(_now(21, 1), _settings(), runs=runs, running=False) == []


def test_final_after_grace_and_deadline():
    runs = [
        {"trigger": "auto", "status": "degraded"},
        {"trigger": "retry", "status": "degraded"},
    ]
    assert watchdog_actions(_now(22, 49), _settings(), runs=runs, running=False) == []
    assert watchdog_actions(_now(22, 50), _settings(), runs=runs, running=False) == ["final"]
    assert watchdog_actions(_now(23, 55), _settings(), runs=runs, running=False) == ["final"]
    # 23:55 截止后返回空
    assert watchdog_actions(_now(23, 56), _settings(), runs=runs, running=False) == []


def test_final_window_skips_expired_retry():
    # 20:30 重试未发生且已过 21:00：到终版窗口应直接兜底 final，而不是返回过期的 retry
    runs = [{"trigger": "auto", "status": "degraded"}]
    assert watchdog_actions(_now(22, 50), _settings(), runs=runs, running=False) == ["final"]


def test_existing_final_does_not_repeat():
    runs = [
        {"trigger": "auto", "status": "degraded"},
        {"trigger": "retry", "status": "degraded"},
        {"trigger": "final", "status": "degraded"},
    ]
    assert watchdog_actions(_now(22, 50), _settings(), runs=runs, running=False) == []


def test_succeeded_or_running_or_weekend_is_noop():
    assert watchdog_actions(
        _now(22, 50), _settings(),
        runs=[{"trigger": "auto", "status": "succeeded"}], running=False) == []
    assert watchdog_actions(_now(19, 40), _settings(), runs=[], running=True) == []
    assert watchdog_actions(_now(19, 40, day=12), _settings(), runs=[], running=False) == []
