# -*- coding: utf-8 -*-
"""Unix crontab 星期语义 → APScheduler：周一/周五/周六回归（S1）。

APScheduler 3.11.3 的 CronTrigger 星期字段 0=周一；Unix crontab 0/7=周日、1=周一。
直接 from_crontab("10 15 * * 1-5") 会得到周二–周六（周一漏跑、周六空跑）。
cron_utils.cron_trigger 负责转换；本文件锁定该语义。
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.cron_utils import convert_unix_dow_to_apscheduler, cron_trigger

TZ = ZoneInfo("Asia/Shanghai")

# 2026-12-14 为周一，2026-12-11 为周五，2026-12-12 为周六
MON_0900 = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
FRI_2359 = datetime(2026, 12, 11, 23, 59, tzinfo=TZ)
SAT_1000 = datetime(2026, 12, 12, 10, 0, tzinfo=TZ)


def _next(expr: str, now: datetime) -> datetime:
    nxt = cron_trigger(expr, TZ).get_next_fire_time(None, now)
    assert nxt is not None
    return nxt


@pytest.mark.parametrize("raw,expected", [
    ("*", "*"),
    ("1-5", "mon,tue,wed,thu,fri"),
    ("0-4", "mon,tue,wed,thu,sun"),      # Unix：周日至周四，不是周一至周五
    ("5-7", "fri,sat,sun"),
    ("0", "sun"),
    ("7", "sun"),
    ("1", "mon"),
    ("6", "sat"),
    ("mon-fri", "mon,tue,wed,thu,fri"),
    ("SAT,SUN", "sat,sun"),
    ("1,3,5", "mon,wed,fri"),
    ("mon-fri,sun", "mon,tue,wed,thu,fri,sun"),
])
def test_unix_dow_conversion(raw, expected):
    assert convert_unix_dow_to_apscheduler(raw) == expected


@pytest.mark.parametrize("bad", ["", "8", "L", "*/2", "?", "fri-mon", "1-2-3", "mon,,fri"])
def test_invalid_dow_raises(bad):
    with pytest.raises(ValueError):
        convert_unix_dow_to_apscheduler(bad)


def test_six_field_cron_raises():
    with pytest.raises(ValueError):
        cron_trigger("0 10 15 * * 1-5", TZ)


def test_leek_1510_monday_friday_saturday():
    assert _next("10 15 * * 1-5", MON_0900).isoformat() == "2026-12-14T15:10:00+08:00"
    assert _next("10 15 * * 1-5", FRI_2359).isoformat() == "2026-12-14T15:10:00+08:00"
    assert _next("10 15 * * 1-5", SAT_1000).isoformat() == "2026-12-14T15:10:00+08:00"


def test_national_team_2130_monday_friday_saturday():
    assert _next("30 21 * * 1-5", MON_0900).isoformat() == "2026-12-14T21:30:00+08:00"
    assert _next("30 21 * * 1-5", FRI_2359).isoformat() == "2026-12-14T21:30:00+08:00"
    assert _next("30 21 * * 1-5", SAT_1000).isoformat() == "2026-12-14T21:30:00+08:00"


def test_national_team_retry_2230_monday_friday_saturday():
    assert _next("30 22 * * 1-5", MON_0900).isoformat() == "2026-12-14T22:30:00+08:00"
    assert _next("30 22 * * 1-5", FRI_2359).isoformat() == "2026-12-14T22:30:00+08:00"
    assert _next("30 22 * * 1-5", SAT_1000).isoformat() == "2026-12-14T22:30:00+08:00"


def test_monday_to_friday_range_is_not_applied_to_unix_0_4():
    # 0-4 在 Unix 语义是周日至周四：周日当天会触发，周五不触发（下一次是周日）
    sunday = datetime(2026, 12, 13, 9, 0, tzinfo=TZ)
    assert _next("10 15 * * 0-4", sunday).isoformat() == "2026-12-13T15:10:00+08:00"
    friday = datetime(2026, 12, 18, 9, 0, tzinfo=TZ)
    assert _next("10 15 * * 0-4", friday).isoformat() == "2026-12-20T15:10:00+08:00"
