# -*- coding: utf-8 -*-
"""宏观晨间调度：06:40 主跑 + 08:30 失败/落后重试（Asia/Shanghai，周二至周六）。

设计要点
- 周二至周六 06:40（美东前一交易日收盘后）抓取；08:30 仅在当天无成功 run、
  或最近成功 run 报错/序列落后美市基准 ≥2 个交易日时重试一次；
- 保留 15:05 韭菜 / 19:30 红利 post-run 钩子、启动补跑与手动刷新；
- 单运行锁由 refresh.run_now 保证（调度器只负责触发，不绕过锁）；
- 进程内 BackgroundScheduler 单例 + replace_existing，应用重启不会重复注册；
- 不依赖 A 股日历：CN 节假日照常运行；美股休市导致无新数据时不算错误。
"""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from ..cron_utils import cron_trigger, next_fire_times
from . import refresh, stats, store

log = logging.getLogger("valuationos.macro")
TZ = ZoneInfo("Asia/Shanghai")

MORNING_CRON = "40 6 * * 2-6"   # 周二至周六 06:40（Unix 星期：2=周二 … 6=周六）
RETRY_CRON = "30 8 * * 2-6"     # 周二至周六 08:30

_scheduler: BackgroundScheduler | None = None


def next_run_times(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    morning = next_fire_times(MORNING_CRON, TZ, now, 3)
    retry = next_fire_times(RETRY_CRON, TZ, now, 3)
    return {
        "next": morning[0] if morning else None,
        "next_retry": retry[0] if retry else None,
        "next_runs": morning,
        "retry_next_runs": retry,
    }


# ---------------------------------------------------------------------------
# 决策（纯函数 + DB 台账，假时钟可测）
# ---------------------------------------------------------------------------
def retry_decision(now: datetime | None = None) -> dict:
    """08:30 重试判定：失败、抓取报错或序列落后 ≥2 交易日才重试一次。"""
    now = now or datetime.now(TZ)
    if refresh.is_running():
        return {"run": False, "reason": "running"}
    today = now.date().isoformat()
    runs = store.runs_finished_on(today)
    if any(r.get("trigger") == "retry"
           and r.get("status") in store.SUCCESS_STATUSES for r in runs):
        return {"run": False, "reason": "already_retried"}
    if not runs:
        return {"run": True, "reason": "no_run_today"}
    last = runs[-1]
    if last.get("status") not in store.SUCCESS_STATUSES:
        return {"run": True, "reason": "failed_today",
                "run_id": last.get("id"), "status": last.get("status")}
    summary = last.get("summary") or {}
    errors = summary.get("errors") or []
    if errors:
        return {"run": True, "reason": "errors_today",
                "run_id": last.get("id"), "errors": errors[:3]}
    try:
        last_dates = store.last_dates()
        anchor = stats.us_anchor(last_dates)
        calendar = stats.us_calendar(store.series_map("sp500"),
                                     store.series_map("nasdaq"))
    except Exception:
        return {"run": False, "reason": "db_unavailable"}
    behind = []
    for series in store.series_whitelist():
        lag = stats.trading_lag(last_dates.get(series), anchor, calendar)
        if lag is not None and lag >= stats.STALE_LAG_TRADING_DAYS:
            behind.append({"series": series, "date": last_dates.get(series),
                           "lag_days": lag})
    if behind:
        return {"run": True, "reason": "series_behind", "anchor": anchor,
                "behind": behind[:6]}
    return {"run": False, "reason": "fresh", "run_id": last.get("id")}


# ---------------------------------------------------------------------------
# 调度任务
# ---------------------------------------------------------------------------
def run_morning() -> None:
    try:
        if refresh.is_running():
            log.info("宏观刷新已在进行中，跳过 06:40 晨间触发")
            return
        result = refresh.run_now("auto")
        log.info("宏观晨间刷新完成：%s", result.get("status"))
    except refresh.RunInProgress:
        log.info("宏观刷新已在进行中，跳过 06:40 晨间触发")
    except Exception:
        log.exception("宏观晨间刷新失败")


def run_retry() -> None:
    try:
        decision = retry_decision()
        if not decision.get("run"):
            log.info("宏观 08:30 重试跳过：%s", decision.get("reason"))
            return
        result = refresh.run_now("retry")
        log.info("宏观 08:30 重试完成（%s）：%s", decision.get("reason"),
                 result.get("status"))
    except refresh.RunInProgress:
        log.info("宏观刷新已在进行中，跳过 08:30 重试")
    except Exception:
        log.exception("宏观 08:30 重试失败")


# ---------------------------------------------------------------------------
# 调度器生命周期
# ---------------------------------------------------------------------------
def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    if _scheduler is not None:
        log.info("宏观晨间调度已在运行，跳过重复注册")
        return _scheduler
    sched = BackgroundScheduler(timezone=TZ)
    sched.add_job(
        run_morning, cron_trigger(MORNING_CRON, TZ), id="macro_morning",
        replace_existing=True, misfire_grace_time=1800, coalesce=True,
        max_instances=1,
    )
    sched.add_job(
        run_retry, cron_trigger(RETRY_CRON, TZ), id="macro_retry",
        replace_existing=True, misfire_grace_time=1800, coalesce=True,
        max_instances=1,
    )
    sched.start()
    _scheduler = sched
    log.info("宏观晨间调度启动：%s / %s %s", MORNING_CRON, RETRY_CRON, TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown(wait=False)
        finally:
            _scheduler = None


def scheduler_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    jobs: dict[str, str | None] = {}
    if _scheduler is not None:
        try:
            for job in _scheduler.get_jobs():
                jobs[job.id] = (job.next_run_time.isoformat()
                                if job.next_run_time else None)
        except Exception:
            jobs = {}
    times = next_run_times(now)
    return {
        "running": _scheduler is not None,
        "morning_cron": MORNING_CRON,
        "retry_cron": RETRY_CRON,
        "jobs": jobs,
        "next": jobs.get("macro_morning") or times["next"],
        "next_retry": jobs.get("macro_retry") or times["next_retry"],
        "next_runs": times["next_runs"],
        "retry_next_runs": times["retry_next_runs"],
    }
