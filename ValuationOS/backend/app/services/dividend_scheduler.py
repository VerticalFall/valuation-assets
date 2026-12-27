# -*- coding: utf-8 -*-
"""红利数据刷新调度：工作日 19:30 主跑 + 20:30 重试 + 22:45 终版 + 启动补跑。

- 主跑 cron 默认 ``30 19 * * 1-5``（Asia/Shanghai）；重试 ``30 20 * * 1-5``；
- **22:45 终版**（紧跟国家队 22:30 份额）：若当日尚无 succeeded run（19:30/20:30
  降级或失败，常见于 ETF 份额晚披露），再跑一次终版；已有成功 run 则去重跳过；
- max_instances=1、coalesce=True、misfire_grace_time=1800；运行器自带单运行锁，
  失败保留旧快照并标 stale（绝不写 0）；
- 主跑失败/降级或今日无成功 run → 20:30 重试一次（以 dividend_refresh_runs 台账
  判定，进程重启不丢失；当日已重试过则不再重试）；
- 启动补跑：已过主跑时点且当天无成功 run → catch_up；
- 与设置页热应用配合：apply_schedule() 可在不重启后端的情况下启用/停用/重排。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import get_settings
from . import dividend_refresh as refresh
from . import dividend_store as store
from .cron_utils import cron_hhmm, cron_trigger, next_fire_times
from .leek import calendar as trade_cal

log = logging.getLogger("valuationos.dividend")
TZ = ZoneInfo("Asia/Shanghai")

FIRST_RUN_TIME = dtime(19, 30)
RETRY_TIME = dtime(20, 30)
RETRY_WINDOW = timedelta(minutes=30)   # 20:30 job 的迟到容忍（相对重试时点 +30 分钟）
FINAL_TIME = dtime(22, 45)             # 终版：紧跟国家队 22:30 份额披露
FINAL_DEADLINE = dtime(23, 55)         # 终版 job 的迟到容忍上限

_scheduler: BackgroundScheduler | None = None

# 看门狗：APScheduler 线程若未触发（已实测 19:30 主跑漏触发一次），
# 由独立线程在主跑/重试/终版时点 +5 分钟后兜底执行对应决策。
_watchdog_stop = threading.Event()
_watchdog_thread: threading.Thread | None = None
_WATCHDOG_GRACE = timedelta(minutes=5)


def _main_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).dividend_cron)
    return dtime(*hhmm) if hhmm else FIRST_RUN_TIME


def _retry_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).dividend_retry_cron)
    return dtime(*hhmm) if hhmm else RETRY_TIME


def _retry_deadline(settings=None) -> dtime:
    base = datetime.combine(datetime.now(TZ).date(), _retry_time(settings))
    end = (base + RETRY_WINDOW).time()
    return end if end >= _retry_time(settings) else dtime(23, 59)


def next_run_times(now: datetime | None = None, settings=None) -> dict:
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    main = next_fire_times(s.dividend_cron, TZ, now, 1)
    retry = next_fire_times(s.dividend_retry_cron, TZ, now, 1)
    final = next_fire_times("45 22 * * 1-5", TZ, now, 1)
    return {
        "next_run": main[0] if main else None,
        "retry_next_run": retry[0] if retry else None,
        "final_next_run": final[0] if final else None,
    }


# ---------------------------------------------------------------------------
# 决策（纯函数，假时钟可测）
# ---------------------------------------------------------------------------
def _succeeded_today(runs: list[dict]) -> bool:
    return any(r.get("status") == "succeeded" for r in runs)


def retry_decision(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.dividend_enabled:
        return {"run": False, "reason": "disabled"}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend"}
    if now.time() > _retry_deadline(s):
        return {"run": False, "reason": "too_late"}
    runs = store.runs_today(now.date().isoformat())
    if any(r.get("trigger") == "retry" for r in runs):
        return {"run": False, "reason": "retry_attempted"}
    if any(r.get("status") == "running" for r in runs):
        return {"run": False, "reason": "running"}
    if _succeeded_today(runs):
        return {"run": False, "reason": "succeeded"}
    return {"run": True, "reason": "missing_or_failed"}


def final_decision(now: datetime | None = None) -> dict:
    """22:45 终版决策：当日尚无 succeeded run 才跑（去重；失败保留旧值）。

    适合 19:30/20:30 因 ETF 份额未披露而降级的场景；若主跑/重试已成功，
    数据已完整，终版跳过。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    day = now.date().isoformat()
    if not s.dividend_enabled:
        return {"run": False, "reason": "disabled", "date": day}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend", "date": day}
    if now.time() > FINAL_DEADLINE:
        return {"run": False, "reason": "too_late", "date": day}
    try:
        trading = trade_cal.is_trading_day(now.date())
    except Exception:
        trading = True
    if not trading:
        return {"run": False, "reason": "non_trading_day", "date": day}
    runs = store.runs_today(day)
    if any(r.get("trigger") == "final" for r in runs):
        return {"run": False, "reason": "final_attempted", "date": day}
    if any(r.get("status") == "running" for r in runs) or refresh.is_running():
        return {"run": False, "reason": "running", "date": day}
    if _succeeded_today(runs):
        return {"run": False, "reason": "succeeded", "date": day}
    return {"run": True, "reason": "not_succeeded", "date": day}


def catch_up_decision(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    day = now.date().isoformat()
    if not s.dividend_enabled:
        return {"run": False, "reason": "disabled", "date": day}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend", "date": day}
    try:
        trading = trade_cal.is_trading_day(now.date())
    except Exception:
        trading = True
    if not trading:
        return {"run": False, "reason": "non_trading_day", "date": day}
    cutoff = datetime.combine(now.date(), _main_time(s), tzinfo=TZ)
    if now < cutoff:
        return {"run": False, "reason": "before_cutoff", "date": day}
    if refresh.is_running():
        return {"run": False, "reason": "running", "date": day}
    runs = store.runs_today(day)
    if _succeeded_today(runs):
        return {"run": False, "reason": "already_succeeded", "date": day}
    return {"run": True, "reason": "missing_or_failed", "date": day}


# ---------------------------------------------------------------------------
# 调度任务
# ---------------------------------------------------------------------------
def run_scheduled() -> None:
    try:
        s = get_settings()
        if not s.dividend_enabled:
            return
        now = datetime.now(TZ)
        if now.weekday() >= 5:
            return
        try:
            trading = trade_cal.is_trading_day(now.date())
        except Exception:
            trading = True
        if not trading:
            log.info("非交易日 %s，跳红利刷新", now.date())
            return
        result = refresh.run_now("auto")
        log.info("红利定时刷新完成：%s（%s）", now.date(), result.get("status"))
    except refresh.RunInProgress:
        log.info("红利刷新已有运行在进行中，跳过本次定时触发")
    except Exception:
        log.exception("红利定时刷新失败")


def run_retry_scheduled() -> None:
    try:
        decision = retry_decision()
        if not decision.get("run"):
            log.info("红利 20:30 重试跳过：%s", decision.get("reason"))
            return
        result = refresh.run_now("retry")
        log.info("红利 20:30 重试完成：%s", result.get("status"))
    except refresh.RunInProgress:
        log.info("红利刷新已有运行在进行中，跳过重试")
    except Exception:
        log.exception("红利重试失败")


def run_final_scheduled() -> None:
    """22:45 终版（trigger=final）：当日尚无成功 run 时补一次完整刷新。"""
    try:
        decision = final_decision()
        if not decision.get("run"):
            log.info("红利 22:45 终版跳过：%s", decision.get("reason"))
            return
        result = refresh.run_now("final")
        log.info("红利 22:45 终版完成：%s（%s）",
                 decision.get("date"), result.get("status"))
    except refresh.RunInProgress:
        log.info("红利刷新已有运行在进行中，跳过 22:45 终版")
    except Exception:
        log.exception("红利 22:45 终版失败")


def catch_up() -> None:
    try:
        decision = catch_up_decision()
        if not decision.get("run"):
            log.info("红利启动补跑跳过：%s（%s）",
                     decision.get("date"), decision.get("reason"))
            return
        result = refresh.run_now("catch_up")
        log.info("红利启动补跑完成：%s（%s）",
                 decision.get("date"), result.get("status"))
    except refresh.RunInProgress:
        log.info("红利刷新已有运行在进行中，跳过启动补跑")
    except Exception:
        log.exception("红利启动补跑失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="dividend-catch-up", daemon=True).start()


def watchdog_actions(now: datetime | None = None, settings=None,
                     runs: list[dict] | None = None,
                     running: bool | None = None) -> list[str]:
    """漏洞兜底决策（纯函数，假时钟可测）：返回最多一个动作。

    - 主跑时点 +5 分钟仍无任何当日 run → catch_up（只补一次）；
    - 重试时点 +5 分钟 .. 重试截止（默认 21:00）内无 retry 且未成功 → retry；
    - 终版时点 +5 分钟 .. FINAL_DEADLINE（默认 23:55）内无 final 且未成功 → final。
    截止后不再返回对应动作（避免每 30s 兜底但决策内部 too_late 的日志噪声）。
    APScheduler 正常触发时，对应 run 已存在/正在运行，本函数返回空。
    """
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    if not s.dividend_enabled or now.weekday() >= 5:
        return []
    if running is None:
        running = refresh.is_running()
    if running:
        return []
    if runs is None:
        runs = store.runs_today(now.date().isoformat())
    if any(r.get("status") == "running" for r in runs):
        return []
    if _succeeded_today(runs):
        return []
    main_due = datetime.combine(now.date(), _main_time(s), tzinfo=TZ) + _WATCHDOG_GRACE
    retry_due = datetime.combine(now.date(), _retry_time(s), tzinfo=TZ) + _WATCHDOG_GRACE
    retry_deadline = datetime.combine(now.date(), _retry_deadline(s), tzinfo=TZ)
    final_due = datetime.combine(now.date(), FINAL_TIME, tzinfo=TZ) + _WATCHDOG_GRACE
    final_deadline = datetime.combine(now.date(), FINAL_DEADLINE, tzinfo=TZ)
    if now >= main_due and not runs:
        return ["catch_up"]
    if (retry_due <= now <= retry_deadline
            and not any(r.get("trigger") == "retry" for r in runs)):
        return ["retry"]
    if (final_due <= now <= final_deadline
            and not any(r.get("trigger") == "final" for r in runs)):
        return ["final"]
    return []


def _watchdog_loop() -> None:
    while not _watchdog_stop.wait(30):
        try:
            if _scheduler is None:
                continue
            actions = watchdog_actions()
            for action in actions:
                if action == "catch_up":
                    log.warning("红利看门狗：主跑未触发/缺失，兜底补跑")
                    catch_up()
                elif action == "retry":
                    log.warning("红利看门狗：20:30 重试未触发，兜底重试")
                    run_retry_scheduled()
                elif action == "final":
                    log.warning("红利看门狗：22:45 终版未触发，兜底终版")
                    run_final_scheduled()
        except Exception:
            log.exception("红利看门狗检查失败")


def _start_watchdog() -> None:
    global _watchdog_thread
    if _watchdog_thread is not None and _watchdog_thread.is_alive():
        return
    _watchdog_stop.clear()
    _watchdog_thread = threading.Thread(
        target=_watchdog_loop, name="dividend-watchdog", daemon=True)
    _watchdog_thread.start()


def _stop_watchdog() -> None:
    global _watchdog_thread
    _watchdog_stop.set()
    if _watchdog_thread is not None:
        try:
            _watchdog_thread.join(timeout=2)
        except Exception:
            pass
        _watchdog_thread = None


# ---------------------------------------------------------------------------
# 调度器生命周期 + 热应用
# ---------------------------------------------------------------------------
def _triggers(s):
    try:
        main_trigger = cron_trigger(s.dividend_cron, TZ)
    except Exception:
        log.exception("红利 cron 无效（%s），回退 30 19 * * 1-5（周一至周五 19:30）",
                      s.dividend_cron)
        main_trigger = CronTrigger(day_of_week="mon-fri", hour=19, minute=30,
                                   timezone=TZ)
    try:
        retry_trigger = cron_trigger(s.dividend_retry_cron, TZ)
    except Exception:
        log.exception("红利重试 cron 无效（%s），回退 30 20 * * 1-5（周一至周五 20:30）",
                      s.dividend_retry_cron)
        retry_trigger = CronTrigger(day_of_week="mon-fri", hour=20, minute=30,
                                    timezone=TZ)
    return main_trigger, retry_trigger


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    try:
        stale = store.mark_interrupted("后端重启：红利刷新中断", refresh.now_iso())
        if stale:
            log.warning("发现 %s 条中断的红利刷新记录，已标记 failed", stale)
    except Exception:
        log.warning("清理红利中断运行记录失败", exc_info=True)

    s = get_settings()
    if not s.dividend_enabled:
        log.info("红利调度未启用（dividend_enabled=false）")
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    main_trigger, retry_trigger = _triggers(s)
    _scheduler.add_job(
        run_scheduled, main_trigger, id="dividend_daily", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    _scheduler.add_job(
        run_retry_scheduled, retry_trigger, id="dividend_retry", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    try:
        final_trigger = cron_trigger("45 22 * * 1-5", TZ)
    except Exception:
        log.exception("红利终版 cron 构造失败，回退 45 22 * * 1-5")
        final_trigger = CronTrigger(day_of_week="mon-fri", hour=22, minute=45,
                                    timezone=TZ)
    _scheduler.add_job(
        run_final_scheduled, final_trigger, id="dividend_final", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    _scheduler.start()
    log.info("红利调度启动：%s / %s / 终版 22:45 %s",
             s.dividend_cron, s.dividend_retry_cron, TZ)
    _start_watchdog()
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    _stop_watchdog()
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def apply_schedule() -> dict:
    """设置热应用：禁用→stop；启用→start/reschedule（运行中任务不受影响）。"""
    global _scheduler
    s = get_settings()
    if not s.dividend_enabled:
        stop_scheduler()
        return {"scheduler_running": False, "next_run": None,
                "retry_next_run": None, "final_next_run": None}
    if _scheduler is None:
        start_scheduler()
    else:
        main_trigger, retry_trigger = _triggers(s)
        _scheduler.reschedule_job("dividend_daily", trigger=main_trigger)
        _scheduler.reschedule_job("dividend_retry", trigger=retry_trigger)
        # 终版时点为固定 22:45；仅确保 job 存在/时间正确
        _scheduler.reschedule_job(
            "dividend_final", trigger=cron_trigger("45 22 * * 1-5", TZ))
    times = next_run_times(settings=s) if s.dividend_enabled else {
        "next_run": None, "retry_next_run": None, "final_next_run": None}
    return {"scheduler_running": _scheduler is not None, **times}


# ---------------------------------------------------------------------------
# 只读状态
# ---------------------------------------------------------------------------
def scheduler_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    jobs: dict[str, str | None] = {}
    if _scheduler:
        try:
            for j in _scheduler.get_jobs():
                jobs[j.id] = j.next_run_time.isoformat() if j.next_run_time else None
        except Exception:
            jobs = {}
    times = next_run_times(now, s)
    main_preview = next_fire_times(s.dividend_cron, TZ, now, 3) \
        if s.dividend_enabled else []
    retry_preview = next_fire_times(s.dividend_retry_cron, TZ, now, 3) \
        if s.dividend_enabled else []
    core = refresh.refresh_status_core()
    return {
        "enabled": s.dividend_enabled,
        "cron": s.dividend_cron,
        "retry_cron": s.dividend_retry_cron,
        "final_cron": "45 22 * * 1-5",
        "scheduler_running": _scheduler is not None,
        "watchdog_alive": bool(
            _watchdog_thread is not None and _watchdog_thread.is_alive()),
        "next_run": (jobs.get("dividend_daily") or times["next_run"])
        if s.dividend_enabled else None,
        "retry_next_run": (jobs.get("dividend_retry") or times["retry_next_run"])
        if s.dividend_enabled else None,
        "final_next_run": (jobs.get("dividend_final") or times["final_next_run"])
        if s.dividend_enabled else None,
        "next_runs": main_preview,
        "retry_next_runs": retry_preview,
        **core,
    }
