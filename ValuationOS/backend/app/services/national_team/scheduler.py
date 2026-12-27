# -*- coding: utf-8 -*-
"""国家队调度：21:30 主跑 + 22:30 重试 + 16:00/18:30/20:00 就绪探测 + 启动补跑。

- 主跑 cron 默认 `30 21 * * 1-5`（Asia/Shanghai），max_instances=1、coalesce=True、
  misfire_grace_time=1800；官方份额通常 21:00 后披露，16:00 全量官方跑不可行；
- 主跑后若 share_stale / price_stale / 运行失败 → 22:30（`30 22 * * 1-5`）自动重试一次，
  每个交易日最多一次（以 national_team_runs 台账判定，重启不丢失）；
- **就绪探测**（`0 16,18,20 * * 1-5`）：只读本地最近一次官方运行份额日，判断当日是否
  已披露；不写终版、不覆盖上一日、不触网（见 readiness.py）；
- 启动补跑：已过 21:30 且当天无成功 run → catch_up；
- 与韭菜指数 15:05 调度共存，互不影响。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ...config import get_settings
from ..cron_utils import cron_hhmm, cron_trigger, next_fire_times
from ..leek import calendar as trade_cal
from . import payload, readiness, runner

log = logging.getLogger("valuationos.national_team")
TZ = ZoneInfo("Asia/Shanghai")

FIRST_RUN_TIME = dtime(21, 30)
RETRY_TIME = dtime(22, 30)
RETRY_DEADLINE = dtime(23, 0)     # 22:30 job 的迟到容忍上限
READINESS_CRON = "0 16,18,20 * * 1-5"   # 轻量就绪探测（不写终版）

_scheduler: BackgroundScheduler | None = None


def _first_run_time(settings=None) -> dtime:
    """主跑时点：优先从配置 cron 推导（设置页可编辑），非法时回退 21:30。"""
    hhmm = cron_hhmm((settings or get_settings()).national_team_cron)
    return dtime(*hhmm) if hhmm else FIRST_RUN_TIME


def _retry_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).national_team_retry_cron)
    return dtime(*hhmm) if hhmm else RETRY_TIME


def _retry_deadline(settings=None) -> dtime:
    """重试任务的迟到容忍：重试时点 +30 分钟（默认 22:30 → 23:00）。"""
    base = datetime.combine(datetime.now(TZ).date(), _retry_time(settings))
    end = (base + timedelta(minutes=30)).time()
    return end if end >= _retry_time(settings) else dtime(23, 59)


# --------------------------------------------------------------------------
# 纯计算辅助（可直接测试）
# --------------------------------------------------------------------------
def _next_fire(cron: str, now: datetime) -> datetime | None:
    try:
        trig = cron_trigger(cron, TZ)
        return trig.get_next_fire_time(None, now)
    except Exception:
        log.warning("cron 配置无效：%s", cron, exc_info=True)
        return None


def next_run_times(now: datetime | None = None, settings=None) -> dict:
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    main = _next_fire(s.national_team_cron, now)
    retry = _next_fire(s.national_team_retry_cron, now)
    probe = next_fire_times(READINESS_CRON, TZ, now, 1)
    return {
        "next_run": main.isoformat(timespec="seconds") if main else None,
        "retry_next_run": retry.isoformat(timespec="seconds") if retry else None,
        "readiness_next_run": probe[0] if probe else None,
    }


def _latest_primary(runs: list[dict]) -> dict | None:
    for r in reversed(runs):          # runs_today 升序
        if r.get("trigger") != "retry":
            return r
    return None


def _needs_retry(runs: list[dict]) -> tuple[bool, dict | None, str]:
    """今日是否还需要 22:30 重试：{已重试/无主跑/运行中/成功/待重试}。"""
    if any(r.get("trigger") == "retry" for r in runs):
        return False, None, "retry_attempted"
    if any(r.get("status") == "running" for r in runs):
        return False, None, "running"
    primary = _latest_primary(runs)
    if primary is None:
        return False, None, "no_primary_run"
    if primary.get("status") == "failed":
        return True, primary, "failed"
    if primary.get("status") == "degraded" and primary.get("stale") in (1, None):
        return True, primary, "stale"
    return False, None, "succeeded"


def retry_pending_state(now: datetime | None = None) -> dict:
    """状态卡用：22:30 重试是否待执行；retry_at 为下一次 retry cron 触发时间。"""
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.national_team_enabled:
        return {"pending": False, "retry_at": None, "reason": "disabled"}
    if now.weekday() >= 5:
        return {"pending": False, "retry_at": None, "reason": "weekend"}
    if now.time() >= _retry_time(s):
        return {"pending": False, "retry_at": None, "reason": "window_closed"}
    runs = runner.runs_today(now.date().isoformat())
    need, primary, reason = _needs_retry(runs)
    if not need:
        return {"pending": False, "retry_at": None, "reason": reason}
    nxt = _next_fire(s.national_team_retry_cron, now)
    return {
        "pending": True,
        "retry_at": nxt.isoformat(timespec="seconds") if nxt else None,
        "reason": reason,
        "primary_run_id": primary.get("id") if primary else None,
    }


def retry_decision(now: datetime | None = None) -> dict:
    """22:30 job 的实际执行决策（仅一次）。"""
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.national_team_enabled:
        return {"run": False, "reason": "disabled"}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend"}
    if now.time() > _retry_deadline(s):
        return {"run": False, "reason": "too_late"}
    runs = runner.runs_today(now.date().isoformat())
    need, primary, reason = _needs_retry(runs)
    if not need:
        return {"run": False, "reason": reason}
    return {"run": True, "reason": reason,
            "primary_run_id": primary.get("id") if primary else None}


def catch_up_decision(now: datetime | None = None) -> dict:
    """启动补跑：已过 21:30 且当天无成功 run（且无运行中任务）。"""
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.national_team_enabled:
        return {"run": False, "reason": "disabled", "date": now.date().isoformat()}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend", "date": now.date().isoformat()}
    try:
        trading = trade_cal.is_trading_day(now.date())
    except Exception:
        trading = True
    if not trading:
        return {"run": False, "reason": "non_trading_day", "date": now.date().isoformat()}
    if now.time() < _first_run_time(s):
        return {"run": False, "reason": "before_cutoff", "date": now.date().isoformat()}
    if runner.is_running():
        return {"run": False, "reason": "running", "date": now.date().isoformat()}
    runs = runner.runs_today(now.date().isoformat())
    if any(r.get("status") == "succeeded" for r in runs):
        return {"run": False, "reason": "already_succeeded", "date": now.date().isoformat()}
    return {"run": True, "reason": "no_successful_run", "date": now.date().isoformat()}


# --------------------------------------------------------------------------
# 调度任务
# --------------------------------------------------------------------------
def run_scheduled() -> None:
    """工作日 21:30 主跑（trigger=auto）。"""
    try:
        s = get_settings()
        if not s.national_team_enabled:
            return
        now = datetime.now(TZ)
        if now.weekday() >= 5:
            return
        try:
            trading = trade_cal.is_trading_day(now.date())
        except Exception:
            trading = True
        if not trading:
            log.info("非交易日 %s，跳国家队刷新", now.date())
            return
        result = runner.run_now("auto")
        log.info("国家队定时完成：%s（%s）", now.date(), result.get("status"))
    except runner.RunInProgress:
        log.info("国家队已有运行在进行中，跳过本次定时触发")
    except Exception:
        log.exception("国家队定时任务失败")


def run_readiness_probe() -> None:
    """16:00/18:30/20:00 就绪探测：只读本地官方份额状态，不写终版、不触网。"""
    try:
        s = get_settings()
        if not s.national_team_enabled:
            return
        now = datetime.now(TZ)
        if now.weekday() >= 5:
            return
        result = readiness.probe_and_record(now)
        log.info("国家队就绪探测：%s（target=%s，latest_share=%s）",
                 result.get("status"), result.get("target_date"),
                 result.get("latest_share_date"))
    except Exception:
        log.exception("国家队就绪探测失败")


def run_retry_scheduled() -> None:
    """22:30 重试（仅一次）：主跑失败或份额/价格 stale 时执行。"""
    try:
        decision = retry_decision()
        if not decision.get("run"):
            log.info("国家队 22:30 重试跳过：%s", decision.get("reason"))
            return
        result = runner.run_now("retry")
        log.info("国家队 22:30 重试完成：%s", result.get("status"))
    except runner.RunInProgress:
        log.info("国家队已有运行在进行中，跳过 22:30 重试")
    except Exception:
        log.exception("国家队 22:30 重试失败")


def catch_up() -> None:
    try:
        decision = catch_up_decision()
        if not decision.get("run"):
            log.info("国家队启动补跑跳过：%s", decision.get("reason"))
            return
        result = runner.run_now("catch_up")
        log.info("国家队启动补跑完成：%s（%s）", decision.get("date"), result.get("status"))
    except runner.RunInProgress:
        log.info("国家队已有运行在进行中，跳过启动补跑")
    except Exception:
        log.exception("国家队启动补跑失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="national-team-catch-up", daemon=True).start()


# --------------------------------------------------------------------------
# 调度器生命周期
# --------------------------------------------------------------------------
def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    try:
        stale = runner.mark_interrupted("后端重启：国家队运行中断")
        if stale:
            log.warning("发现 %s 条中断的国家队运行记录，已标记 failed", stale)
    except Exception:
        log.warning("清理国家队中断运行记录失败", exc_info=True)

    s = get_settings()
    if not s.national_team_enabled:
        log.info("国家队调度未启用（national_team_enabled=false）")
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    try:
        main_trigger = cron_trigger(s.national_team_cron, TZ)
    except Exception:
        log.exception("国家队 cron 无效（%s），回退 30 21 * * 1-5（周一至周五 21:30）",
                      s.national_team_cron)
        main_trigger = CronTrigger(day_of_week="mon-fri", hour=21, minute=30, timezone=TZ)
    try:
        retry_trigger = cron_trigger(s.national_team_retry_cron, TZ)
    except Exception:
        log.exception("国家队重试 cron 无效（%s），回退 30 22 * * 1-5（周一至周五 22:30）",
                      s.national_team_retry_cron)
        retry_trigger = CronTrigger(day_of_week="mon-fri", hour=22, minute=30, timezone=TZ)
    _scheduler.add_job(
        run_scheduled, main_trigger,
        id="national_team_daily", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    _scheduler.add_job(
        run_retry_scheduled, retry_trigger,
        id="national_team_retry", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    try:
        readiness_trigger = cron_trigger(READINESS_CRON, TZ)
    except Exception:
        log.exception("就绪探测 cron 构造失败（%s），回退 0 16,18,20 * * 1-5",
                      READINESS_CRON)
        readiness_trigger = CronTrigger(day_of_week="mon-fri",
                                        hour="16,18,20", minute=0, timezone=TZ)
    _scheduler.add_job(
        run_readiness_probe, readiness_trigger,
        id="national_team_readiness", replace_existing=True,
        misfire_grace_time=1800, coalesce=True, max_instances=1,
    )
    _scheduler.start()
    log.info("国家队调度启动：%s / %s / 就绪探测 %s %s",
             s.national_team_cron, s.national_team_retry_cron,
             READINESS_CRON, TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def apply_schedule() -> dict:
    """设置热应用：禁用→stop；启用→start/reschedule（运行中任务不受影响）。"""
    global _scheduler
    s = get_settings()
    if not s.national_team_enabled:
        stop_scheduler()
        return {"scheduler_running": False}
    if _scheduler is None:
        start_scheduler()
    else:
        main_trigger = cron_trigger(s.national_team_cron, TZ)       # 非法由调用方回滚
        retry_trigger = cron_trigger(s.national_team_retry_cron, TZ)
        _scheduler.reschedule_job("national_team_daily", trigger=main_trigger)
        _scheduler.reschedule_job("national_team_retry", trigger=retry_trigger)
        _scheduler.reschedule_job(
            "national_team_readiness", trigger=cron_trigger(READINESS_CRON, TZ))
    return {"scheduler_running": _scheduler is not None}


# --------------------------------------------------------------------------
# 只读状态
# --------------------------------------------------------------------------
def scheduler_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    times = next_run_times(now, s)
    jobs: dict[str, str | None] = {}
    if _scheduler:
        for j in _scheduler.get_jobs():
            jobs[j.id] = j.next_run_time.isoformat() if j.next_run_time else None

    last = runner.latest_run()
    active = runner.running_run() or runner.current_run()
    retry = retry_pending_state(now)
    try:
        latest = payload.latest_summary(rmse_max=float(s.national_team_rmse_max))
    except Exception:
        latest = None

    return {
        "enabled": s.national_team_enabled,
        "cron": s.national_team_cron,
        "retry_cron": s.national_team_retry_cron,
        "scheduler_running": _scheduler is not None,
        "running": runner.is_running(),
        "active_run": runner.run_payload(active) if active else None,
        "running_stage": active.get("stage") if active else None,
        "running_since": active.get("started_at") if active else None,
        "next_run": jobs.get("national_team_daily") or times["next_run"],
        "retry_next_run": jobs.get("national_team_retry") or times["retry_next_run"],
        "readiness_next_run": (jobs.get("national_team_readiness")
                               or times["readiness_next_run"]),
        "readiness": readiness.latest_state(),
        "last_run": runner.run_payload(last),
        "last_status": last.get("status") if last else None,
        "retry_pending": retry["pending"],
        "retry_at": retry["retry_at"],
        "retry_reason": retry.get("reason"),
        "latest": latest,
        "stale": latest.get("stale") if latest else None,
    }
