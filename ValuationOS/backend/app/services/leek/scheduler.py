# -*- coding: utf-8 -*-
"""韭菜指数定时调度：APScheduler BackgroundScheduler（Asia/Shanghai，交易日 15:10）+ 启动补跑。"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ...config import get_settings
from . import calendar as trade_cal
from . import pipeline

log = logging.getLogger("valuationos.leek")
TZ = ZoneInfo("Asia/Shanghai")

_scheduler: BackgroundScheduler | None = None


def _already_done(day_iso: str) -> bool:
    from ... import db

    with db.connect() as conn:
        row = conn.execute(
            "SELECT status FROM leek_days WHERE date=? AND status IN ('succeeded','degraded')",
            (day_iso,),
        ).fetchone()
    return row is not None


def run_scheduled() -> None:
    """交易日 15:10 全天版；失败只记日志，不阻塞次日调度。"""
    try:
        s = get_settings()
        if not s.leek_enabled:
            return
        today = datetime.now(TZ).date()
        if not trade_cal.is_trading_day(today):
            log.info("非交易日 %s，跳过韭菜指数", today)
            return
        summary = pipeline.run_leek(today.isoformat(), replay=False)
        log.info("韭菜指数定时完成：%s（%s）", today, summary["status"])
    except Exception:
        log.exception("韭菜指数定时任务失败")


def catch_up() -> None:
    """启动补跑：最近交易日已过 15:10 且库内无成功记录 → 补跑一次（live 失败退回回放缓存）。"""
    try:
        s = get_settings()
        if not (s.leek_enabled and s.leek_catch_up):
            return
        now = datetime.now(TZ)
        last = trade_cal.last_trading_day(now.date())
        cutoff = datetime.combine(last, dtime(15, 10), tzinfo=TZ)
        if now < cutoff:
            return
        if _already_done(last.isoformat()):
            return
        log.info("补跑最近交易日 %s", last)
        try:
            pipeline.run_leek(last.isoformat(), replay=False)
        except Exception:
            log.warning("live 补跑失败，尝试回放缓存", exc_info=True)
            try:
                pipeline.run_leek(last.isoformat(), replay=True)
            except Exception:
                log.exception("回放补跑也失败")
    except Exception:
        log.exception("启动补跑检查失败")


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    s = get_settings()
    if not s.leek_enabled:
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    try:
        trigger = CronTrigger.from_crontab(s.leek_cron, timezone=TZ)
    except Exception:
        log.exception("cron 配置无效（%s），回退默认 10 15 * * 1-5", s.leek_cron)
        trigger = CronTrigger(day_of_week="mon-fri", hour=15, minute=10, timezone=TZ)
    _scheduler.add_job(
        run_scheduled, trigger,
        id="leek_full_day", replace_existing=True,
        misfire_grace_time=3600, coalesce=True, max_instances=1,
    )
    _scheduler.start()
    log.info("韭菜指数调度启动：%s %s", s.leek_cron, TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="leek-catch-up", daemon=True).start()


def scheduler_status() -> dict:
    if not _scheduler:
        return {"running": False}
    jobs = []
    for j in _scheduler.get_jobs():
        jobs.append({
            "id": j.id,
            "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
        })
    return {"running": True, "jobs": jobs}
