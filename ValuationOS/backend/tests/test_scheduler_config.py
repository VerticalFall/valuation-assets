# -*- coding: utf-8 -*-
"""定时调度配置：交易日 15:05 早版 + 15:35/16:35/17:35 三档重试（Unix cron 语义）。"""
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from app.config import CONFIG_VERSION, Settings
from app.services.cron_utils import cron_trigger
from app.services.leek import scheduler as sched

TZ = ZoneInfo("Asia/Shanghai")


def _next(expr: str, now: datetime) -> datetime:
    trigger = cron_trigger(expr, TZ)
    nxt = trigger.get_next_fire_time(None, now)
    assert nxt is not None
    return nxt


def test_default_cron_is_1505():
    settings = Settings()
    assert settings.leek_cron == "5 15 * * 1-5"
    assert settings.config_version == CONFIG_VERSION == 4
    now = datetime(2026, 12, 8, 16, 0, tzinfo=TZ)  # 周二收盘后
    nxt = _next(settings.leek_cron, now)
    assert (nxt.hour, nxt.minute) == (15, 5)
    assert nxt.weekday() < 5
    assert nxt.isoformat() == "2026-12-09T15:05:00+08:00"  # 周三


def test_monday_is_scheduled_not_skipped():
    # 周一 09:00 → 当天 15:10（APScheduler 旧 from_crontab("1-5") 会跳到周二）
    nxt = _next("10 15 * * 1-5", datetime(2026, 12, 14, 9, 0, tzinfo=TZ))
    assert nxt.isoformat() == "2026-12-14T15:10:00+08:00"
    assert nxt.weekday() == 0


def test_friday_after_close_and_saturday_go_to_monday():
    # 周五 23:59 → 下周一（旧语义会在周六 15:10 空跑）
    nxt = _next("10 15 * * 1-5", datetime(2026, 12, 11, 23, 59, tzinfo=TZ))
    assert nxt.isoformat() == "2026-12-14T15:10:00+08:00"
    # 周六 10:00 → 下周一（周末不触发）
    nxt = _next("10 15 * * 1-5", datetime(2026, 12, 12, 10, 0, tzinfo=TZ))
    assert nxt.isoformat() == "2026-12-14T15:10:00+08:00"


def test_retry_tiers_and_window():
    assert sched.FIRST_RUN_TIME == dtime(15, 5)
    assert sched.RETRY_TIMES == (dtime(15, 35), dtime(16, 35), dtime(17, 35))
    assert sched.RETRY_WINDOW_END == dtime(18, 30)
    assert sched.RETRY_DELAY_S == 30 * 60   # 主跑 → 首档
    # 每档都是工作日 cron（周一 09:00 → 当日 15:35）
    nxt = _next("35 15 * * 1-5", datetime(2026, 12, 14, 9, 0, tzinfo=TZ))
    assert nxt.isoformat() == "2026-12-14T15:35:00+08:00"
    assert nxt.weekday() == 0
