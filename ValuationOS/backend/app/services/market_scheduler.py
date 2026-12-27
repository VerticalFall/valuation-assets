# -*- coding: utf-8 -*-
"""市场温度分阶段收盘刷新调度（M1，2026-12-11）。

- **15:35 收盘点位快照**（周一至周五）：只写 close.json（close/close_as_of/
  close_source），校验日期=当日、本地时钟≥15:00；不重算温度；
- **18:40 官方估值尝试**：中证官方日线/PE + 中国 10Y；官方估值日与收盘快照日
  同日才重算五因子，否则保留旧温度并标 pending（同日闸门在 market_refresh）；
- **启动补跑（17:30 后）**：close 快照缺失 → 先补 close；已过 18:40 且官方估值
  落后 → 再补一次官方尝试；
- 单运行锁在 market_refresh（_run_lock）；本模块只做时间触发与交易日守卫，
  不新增设置卡；失败保留旧快照，绝不触发 live 同步/刷新以外的研究动作。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import market_refresh
from . import market_store as store
from .cron_utils import cron_trigger, next_fire_times

log = logging.getLogger("valuationos.market.scheduler")
TZ = ZoneInfo("Asia/Shanghai")

CLOSE_CRON = "35 15 * * 1-5"     # 15:35 收盘点位快照
OFFICIAL_CRON = "40 18 * * 1-5"  # 18:40 官方估值尝试
CATCH_UP_AFTER = dtime(17, 30)   # 启动补跑窗口（17:30 后）
OFFICIAL_READY = dtime(18, 40)

_scheduler: BackgroundScheduler | None = None


def _is_trading_day(now: datetime) -> bool:
    return store.is_trading_day_cached(now.date())


def run_close_scheduled() -> None:
    """15:35 收盘点位快照（trigger=auto_close）。"""
    try:
        now = datetime.now(TZ)
        if now.weekday() >= 5 or not _is_trading_day(now):
            log.info("非交易日 %s，跳过收盘点位快照", now.date())
            return
        result = market_refresh.run_close_snapshot_now(trigger="auto")
        log.info("收盘点位快照：%s（%s）", now.date(), result.get("status"))
    except market_refresh.RunInProgress:
        log.info("市场温度刷新已在进行中，跳过 15:35 收盘点位快照")
    except Exception:
        log.exception("收盘点位快照失败（保留旧快照）")


def run_official_scheduled() -> None:
    """18:40 官方估值尝试（trigger=auto）。"""
    try:
        now = datetime.now(TZ)
        if now.weekday() >= 5 or not _is_trading_day(now):
            log.info("非交易日 %s，跳过官方估值尝试", now.date())
            return
        result = market_refresh.run_official_attempt_now(trigger="auto")
        log.info("官方估值尝试：%s（%s）", now.date(), result.get("status"))
    except market_refresh.RunInProgress:
        log.info("市场温度刷新已在进行中，跳过 18:40 官方估值尝试")
    except Exception:
        log.exception("官方估值尝试失败（保留旧温度）")


# ---------------------------------------------------------------------------
# 启动补跑（17:30 后；只补缺失，不重复成功）
# ---------------------------------------------------------------------------
def catch_up_decision(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    if now.weekday() >= 5 or not _is_trading_day(now):
        return {"run": False, "reason": "non_trading_day", "actions": [],
                "date": today}
    if now.time() < CATCH_UP_AFTER:
        return {"run": False, "reason": "before_window", "actions": [],
                "date": today}
    close = store.load_close_snapshot()
    snap = store.load_snapshot()
    need_close = (close or {}).get("close_as_of") != today
    valuation_as_of = (snap or {}).get("as_of")
    need_official = not valuation_as_of or str(valuation_as_of) < today
    actions: list[str] = []
    if need_close:
        actions.append("close")
    if need_official and now.time() >= OFFICIAL_READY:
        actions.append("official")
    if not actions:
        return {"run": False, "reason": "already_current", "actions": [],
                "date": today, "close_as_of": (close or {}).get("close_as_of"),
                "valuation_as_of": valuation_as_of}
    return {"run": True, "reason": "missing_close_or_valuation",
            "actions": actions, "date": today,
            "close_as_of": (close or {}).get("close_as_of"),
            "valuation_as_of": valuation_as_of}


def catch_up(now: datetime | None = None) -> None:
    try:
        decision = catch_up_decision(now)
        if not decision.get("run"):
            log.info("市场温度启动补跑跳过：%s", decision.get("reason"))
            return
        for action in decision.get("actions") or []:
            try:
                if action == "close":
                    result = market_refresh.run_close_snapshot_now(
                        trigger="catch_up", now=now)
                else:
                    result = market_refresh.run_official_attempt_now(
                        trigger="catch_up", now=now)
                log.info("市场温度启动补跑 %s：%s", action, result.get("status"))
            except market_refresh.RunInProgress:
                log.info("市场温度刷新已在进行中，补跑 %s 跳过", action)
                return
    except Exception:
        log.exception("市场温度启动补跑失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="market-catch-up", daemon=True).start()


# ---------------------------------------------------------------------------
# 调度器生命周期（固定排期，不新增设置卡）
# ---------------------------------------------------------------------------
def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    _scheduler = BackgroundScheduler(timezone=TZ)
    try:
        close_trigger = cron_trigger(CLOSE_CRON, TZ)
    except Exception:
        log.exception("收盘点位 cron 无效，回退 35 15 * * 1-5")
        close_trigger = CronTrigger(day_of_week="mon-fri", hour=15, minute=35,
                                    timezone=TZ)
    try:
        official_trigger = cron_trigger(OFFICIAL_CRON, TZ)
    except Exception:
        log.exception("官方估值 cron 无效，回退 40 18 * * 1-5")
        official_trigger = CronTrigger(day_of_week="mon-fri", hour=18, minute=40,
                                       timezone=TZ)
    _scheduler.add_job(
        run_close_scheduled, close_trigger, id="market_close_snapshot",
        replace_existing=True, misfire_grace_time=1800, coalesce=True,
        max_instances=1,
    )
    _scheduler.add_job(
        run_official_scheduled, official_trigger, id="market_official_attempt",
        replace_existing=True, misfire_grace_time=1800, coalesce=True,
        max_instances=1,
    )
    _scheduler.start()
    log.info("市场温度调度启动：15:35 收盘点位 / 18:40 官方估值尝试 %s", TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def status(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    jobs: dict[str, str | None] = {}
    if _scheduler:
        try:
            for j in _scheduler.get_jobs():
                jobs[j.id] = (j.next_run_time.isoformat()
                              if j.next_run_time else None)
        except Exception:
            jobs = {}
    return {
        "scheduler_running": _scheduler is not None,
        "close_cron": CLOSE_CRON,
        "official_cron": OFFICIAL_CRON,
        "close_next_run": (jobs.get("market_close_snapshot")
                           or (next_fire_times(CLOSE_CRON, TZ, now, 1) or [None])[0]),
        "official_next_run": (jobs.get("market_official_attempt")
                              or (next_fire_times(OFFICIAL_CRON, TZ, now, 1) or [None])[0]),
        "catch_up_after": CATCH_UP_AFTER.strftime("%H:%M"),
    }
