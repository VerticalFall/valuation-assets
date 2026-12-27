# -*- coding: utf-8 -*-
"""银行数据自动刷新调度：工作日 16:15 行情刷新 + 启动补跑（P2 · 条目 7）。

- 时点固定 16:15（Asia/Shanghai，工作日；与 15:05/15:35/15:10 等既有任务错开）；
  开关 ``bank_refresh_enabled``（默认 True，可经 /api/settings 关闭并热应用）；
- 交易日判断复用 ``leek.calendar.is_trading_day``（工作日 + 节假日跳过；日历不可用
  时保守按工作日处理）；
- 幂等：当日 ``bank_refresh_runs`` 已有任何成功刷新（trigger 不限 manual/auto/catch_up）
  则跳过（already_done）—— 例如 18:47 手动成功后再重启/补跑不会重复触发；
- 运行锁：``refresh.is_running()`` 或有 running 台账 → skip（running）；
- ``run_scheduled()`` 调 ``refresh.start_run(trigger="auto")``（后台线程，不阻塞调度）；
  启动补跑 ``catch_up()`` 同上，trigger="catch_up"；
- 纯决策函数 ``auto_refresh_decision(now=...)`` 可用假时钟单测；
- GET 状态（``scheduler_status``）只读 SQLite + 纯 cron 预览，不触网。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ...config import get_settings
from ..cron_utils import next_fire_times
from ..leek import calendar as trade_cal
from . import refresh
from . import store

log = logging.getLogger("valuationos.bank")
TZ = ZoneInfo("Asia/Shanghai")

SCHEDULE_TIME = dtime(16, 15)
SCHEDULE_CRON = "15 16 * * 1-5"
SCHEDULE_TIME_TEXT = "16:15"
JOB_ID = "bank_refresh_daily"

_scheduler: BackgroundScheduler | None = None


# ---------------------------------------------------------------------------
# 决策（纯函数，假时钟可测）
# ---------------------------------------------------------------------------
def todays_succeeded(now: datetime | None = None) -> dict | None:
    """当日已成功的刷新记录（trigger 不限）；无则 None。"""
    now = now or datetime.now(TZ)
    for r in store.runs_today(now.date().isoformat()):
        if r.get("status") == "succeeded":
            return r
    return None


def auto_refresh_decision(now: datetime | None = None, settings=None, *,
                          running: bool | None = None,
                          runs: list[dict] | None = None,
                          trading_day: bool | None = None) -> dict:
    """16:15 自动刷新/启动补跑的统一决策。

    顺序：配置关闭(disabled) → 非交易日/周末(non_trading_day) → 16:15 前(before_time)
    → 运行中(running) → 今日已有成功刷新(already_done) → run=True(reason="scheduled")。
    """
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    day = now.date().isoformat()
    if not s.bank_refresh_enabled:
        return {"run": False, "reason": "disabled", "date": day}
    if now.weekday() >= 5:
        return {"run": False, "reason": "non_trading_day", "date": day}
    if trading_day is None:
        try:
            trading_day = bool(trade_cal.is_trading_day(now.date()))
        except Exception:  # noqa: BLE001 - 日历不可用时保守按工作日处理
            trading_day = True
    if not trading_day:
        return {"run": False, "reason": "non_trading_day", "date": day}
    if now.time() < SCHEDULE_TIME:
        return {"run": False, "reason": "before_time", "date": day}
    if running is None:
        running = refresh.is_running()
    if running:
        return {"run": False, "reason": "running", "date": day}
    if runs is None:
        runs = store.runs_today(day)
    if any(r.get("status") == "running" for r in runs):
        return {"run": False, "reason": "running", "date": day}
    if any(r.get("status") == "succeeded" for r in runs):
        return {"run": False, "reason": "already_done", "date": day}
    return {"run": True, "reason": "scheduled", "date": day}


# ---------------------------------------------------------------------------
# 调度任务
# ---------------------------------------------------------------------------
def run_scheduled(now: datetime | None = None) -> dict:
    """16:15 定时触发：按决策调 refresh.start_run(trigger="auto")（非阻塞）。"""
    try:
        decision = auto_refresh_decision(now) if now is not None else auto_refresh_decision()
        if not decision.get("run"):
            log.info("银行定时刷新跳过：%s（%s）", decision.get("reason"), decision.get("date"))
            return {"started": False, **decision}
        run_id = refresh.start_run(trigger="auto")
        log.info("银行定时刷新已启动：%s（trigger=auto）", run_id)
        return {"started": True, "run_id": run_id, **decision}
    except refresh.RunInProgress:
        log.info("银行刷新已有运行在进行中，跳过本次定时触发")
        return {"started": False, "reason": "running"}
    except Exception:  # noqa: BLE001 - 调度线程吞掉异常只记日志
        log.exception("银行定时刷新失败")
        return {"started": False, "reason": "error"}


def catch_up(now: datetime | None = None) -> dict:
    """启动补跑：已过 16:15 且今日尚无成功刷新 → 后台触发一次（trigger="catch_up"）。"""
    try:
        decision = auto_refresh_decision(now) if now is not None else auto_refresh_decision()
        if not decision.get("run"):
            log.info("银行启动补跑跳过：%s（%s）", decision.get("reason"), decision.get("date"))
            return {"started": False, **decision}
        run_id = refresh.start_run(trigger="catch_up")
        log.info("银行启动补跑已启动：%s（trigger=catch_up）", run_id)
        return {"started": True, "run_id": run_id, **decision}
    except refresh.RunInProgress:
        log.info("银行刷新已有运行在进行中，跳过启动补跑")
        return {"started": False, "reason": "running"}
    except Exception:  # noqa: BLE001
        log.exception("银行启动补跑失败")
        return {"started": False, "reason": "error"}


def start_catch_up_thread() -> threading.Thread:
    t = threading.Thread(target=catch_up, name="bank-catch-up", daemon=True)
    t.start()
    return t


# ---------------------------------------------------------------------------
# 调度器生命周期 + 热应用
# ---------------------------------------------------------------------------
def next_run_times(now: datetime | None = None, settings=None) -> dict:
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    times = next_fire_times(SCHEDULE_CRON, TZ, now, 1) if s.bank_refresh_enabled else []
    return {"next_run": times[0] if times else None}


def start_scheduler() -> BackgroundScheduler | None:
    """启动 16:15 调度（幂等；关闭时返回 None）。"""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    s = get_settings()
    if not s.bank_refresh_enabled:
        log.info("银行调度未启用（bank_refresh_enabled=false）")
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    _scheduler.add_job(
        run_scheduled,
        CronTrigger(day_of_week="mon-fri", hour=SCHEDULE_TIME.hour,
                    minute=SCHEDULE_TIME.minute, timezone=TZ),
        id=JOB_ID, replace_existing=True, misfire_grace_time=1800,
        coalesce=True, max_instances=1,
    )
    _scheduler.start()
    log.info("银行调度启动：工作日 %s %s", SCHEDULE_TIME_TEXT, TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        try:
            _scheduler.shutdown(wait=False)
        finally:
            _scheduler = None


def apply_schedule() -> dict:
    """设置热应用：禁用→stop；启用→start（运行中任务不受影响）。"""
    global _scheduler
    s = get_settings()
    if not s.bank_refresh_enabled:
        stop_scheduler()
        return {"scheduler_running": False, "next_run": None}
    if _scheduler is None:
        start_scheduler()
    times = next_run_times(settings=s)
    return {"scheduler_running": _scheduler is not None, "next_run": times["next_run"]}


# ---------------------------------------------------------------------------
# 只读状态（GET /api/banks/refresh/status.schedule、GET /api/banks/schedule）
# ---------------------------------------------------------------------------
def scheduler_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    enabled = bool(s.bank_refresh_enabled)
    jobs: dict[str, str | None] = {}
    if _scheduler:
        try:
            for j in _scheduler.get_jobs():
                jobs[j.id] = j.next_run_time.isoformat() if j.next_run_time else None
        except Exception:  # noqa: BLE001
            jobs = {}
    preview = next_fire_times(SCHEDULE_CRON, TZ, now, 3) if enabled else []
    day = now.date().isoformat()
    ok_today = todays_succeeded(now)
    return {
        "enabled": enabled,
        "time": SCHEDULE_TIME_TEXT,
        "cron": SCHEDULE_CRON,
        "scheduler_running": _scheduler is not None,
        "next_run": ((jobs.get(JOB_ID) or (preview[0] if preview else None))
                     if enabled else None),
        "next_runs": preview,
        "today_done": bool(ok_today),
        "today_succeeded": ({
            "id": ok_today.get("id"), "trigger": ok_today.get("trigger"),
            "status": ok_today.get("status"), "finished_at": ok_today.get("finished_at"),
        } if ok_today else None),
        "last_run": store.run_payload(store.latest_run()),
        "note": ("工作日 16:15 自动刷新（默认开、可关）；当日已有成功刷新"
                 "（手动/自动/补跑）则去重跳过；启动补跑"),
    }
