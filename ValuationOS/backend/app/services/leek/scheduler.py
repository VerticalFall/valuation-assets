# -*- coding: utf-8 -*-
"""韭菜指数定时调度（2026-12-11 早版 + 多档重试 + 单运行锁）。

排期（Asia/Shanghai，仅交易日）
- 15:05 早版主跑（cron 默认 ``5 15 * * 1-5``，设置页可改；原版 SKILL 约定 15:10
  后发布，但官方/腾讯日线在 15:00 收盘后逐步可用，早版先出一稿并标注）；
- 15:35 / 16:35 / 17:35 三档自动重试，窗口至 18:30；质量达标（succeeded）即停，
  每个交易日最多三次（``leek_runs`` 中 trigger=retry 计数，进程重启不丢失）；
- APScheduler 在启动时重新注册各档 cron；服务在窗口内重启后，定时档与启动补跑
  都会继续按 DB 记录补足剩余档位；
- 应用级单运行锁 ``_run_gate``：定时/重试/手动请求共用。重复请求由 API 返回 409，
  调度器内部返回 skip；锁 + DB running 记录双保险；
- 启动补跑：已过 15:05 且最近交易日没有成功记录 → catch_up（degraded 不算完成，
  会在数据稳定后再补一次）。

所有真实运行写入 ``leek_runs`` 台账；调度状态 API 区分“最近自动运行 / 最近手动 /
最新报告”。本模块只负责调度与锁，不改 fetch/score/narrative。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ... import db
from ...config import get_settings
from ..cron_utils import cron_hhmm, cron_trigger
from . import calendar as trade_cal
from . import pipeline, runlog

log = logging.getLogger("valuationos.leek")
TZ = ZoneInfo("Asia/Shanghai")

FIRST_RUN_TIME = dtime(15, 5)   # 交易日 15:05 早版主跑（cron 默认 5 15 * * 1-5）
RETRY_TIMES = (dtime(15, 35), dtime(16, 35), dtime(17, 35))  # 三档自动重试
RETRY_WINDOW_END = dtime(18, 30)                             # 重试窗口截止
RETRY_DELAY_S = 30 * 60                                      # 兼容旧状态字段：主跑→首档 30 分钟

_scheduler: BackgroundScheduler | None = None
_retry_timers: dict[str, datetime] = {}   # day(ISO) -> 计划触发时间（仅本进程内显示用）

# 应用级单运行锁：调度主跑/重试/补跑与 API 手动请求共用（同进程单实例）
_run_gate = threading.Lock()


class RunInProgress(RuntimeError):
    """已有韭菜运行在进行中（API 层映射为 409）。"""


def reset_retry_state() -> None:
    """测试辅助：清空进程内重试定时器状态（DB 中的 retry 记录不受影响）。"""
    _retry_timers.clear()


def run_gate_locked() -> bool:
    return _run_gate.locked()


def acquire_run_gate() -> bool:
    """尝试获取应用级单运行锁；成功返回 True（调用方必须在 finally 释放）。"""
    return _run_gate.acquire(blocking=False)


def release_run_gate() -> None:
    try:
        _run_gate.release()
    except RuntimeError:
        pass


def run_gate_acquire_or_raise() -> None:
    if not acquire_run_gate():
        raise RunInProgress("已有韭菜运行在进行中（应用级单运行锁）")


def _default_schedule(delay_s: float, fn) -> None:
    timer = threading.Timer(delay_s, fn)
    timer.daemon = True
    timer.start()


def _run_pipeline_locked(day: str, **kwargs) -> dict | None:
    """在应用级单运行锁内执行 run_leek；锁被占用时返回 None（skip）。"""
    if not acquire_run_gate():
        log.info("已有韭菜运行在进行中，跳过本次触发：%s", day)
        return None
    try:
        return pipeline.run_leek(day, **kwargs)
    finally:
        release_run_gate()


# --------------------------------------------------------------------------
# 台账查询（DB 推导，进程重启后仍然有效）
# --------------------------------------------------------------------------
def _retry_runs(day_iso: str) -> list[dict]:
    return [r for r in runlog.runs_for_date(day_iso)
            if r.get("trigger") == "retry"]


def _retry_attempted(day_iso: str) -> bool:
    """该交易日是否已尝试过任意一档 retry（兼容旧状态语义）。"""
    return bool(_retry_runs(day_iso))


def _already_done(day_iso: str) -> bool:
    """该交易日是否已有成功产出：leek_days=succeeded 或 leek_runs 有 succeeded 记录。

    degraded / failed / running 都不算完成（允许启动补跑在数据稳定后再跑一次）。
    """
    with db.connect() as conn:
        row = conn.execute(
            "SELECT status FROM leek_days WHERE date=?", (day_iso,)
        ).fetchone()
        if row is not None and row["status"] == "succeeded":
            return True
        row = conn.execute(
            "SELECT 1 FROM leek_runs WHERE date=? AND status='succeeded' LIMIT 1",
            (day_iso,),
        ).fetchone()
    return row is not None


def _is_trading_day(d) -> bool:
    try:
        return trade_cal.is_trading_day(d)
    except Exception:
        return d.weekday() < 5


def _due_slots(now: datetime) -> int:
    """当前时点已到点的重试档位数（0–3）。"""
    current = now.time()
    return sum(1 for t in RETRY_TIMES if t <= current)


def _next_retry_time(now: datetime) -> datetime | None:
    """下一个尚未到点的重试档位（今日）；无则 None。"""
    for t in RETRY_TIMES:
        if t > now.time():
            return datetime.combine(now.date(), t, tzinfo=TZ)
    return None


# --------------------------------------------------------------------------
# 重试：15:35/16:35/17:35 三档（质量达标即停，窗口至 18:30）
# --------------------------------------------------------------------------
def retry_decision(now: datetime | None = None) -> dict:
    """重试档位执行决策（只读，可直接测试）。

    - 非交易日/周末/窗口关闭 → 不跑；
    - 已有成功产出 → 不跑（质量达标即停）；
    - 运行中（进程锁或 DB running）→ skip；
    - 已到点档位数 > 已尝试 retry 数 → 跑下一档（每个交易日 ≤ 3 次，重启不丢）。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    day = now.date().isoformat()
    if not s.leek_enabled:
        return {"run": False, "reason": "disabled", "date": day}
    if now.weekday() >= 5:
        return {"run": False, "reason": "weekend", "date": day}
    if not _is_trading_day(now.date()):
        return {"run": False, "reason": "non_trading_day", "date": day}
    if now.time() > RETRY_WINDOW_END:
        return {"run": False, "reason": "window_closed", "date": day}
    if run_gate_locked():
        return {"run": False, "reason": "running", "date": day}
    try:
        if runlog.running_run() is not None:
            return {"run": False, "reason": "running", "date": day}
        if _already_done(day):
            return {"run": False, "reason": "succeeded", "date": day}
        attempts = len(_retry_runs(day))
    except Exception:
        log.warning("重试决策读库失败，跳过：%s", day, exc_info=True)
        return {"run": False, "reason": "db_unavailable", "date": day}
    due = _due_slots(now)
    if due == 0:
        return {"run": False, "reason": "before_first_retry", "date": day}
    if attempts >= due:
        return {"run": False, "reason": "retry_slots_exhausted", "date": day,
                "attempts": attempts, "due": due}
    return {"run": True, "reason": "degraded_or_missing", "date": day,
            "slot": attempts + 1, "attempts": attempts, "due": due}


def run_retry(day_iso: str | None = None) -> None:
    """执行一档自动重试（trigger=retry；force 重新采集，质量达标即停）。"""
    try:
        decision = retry_decision()
        if not decision.get("run"):
            log.info("自动重试跳过（%s）：%s", decision.get("date"), decision.get("reason"))
            return
        if day_iso and decision.get("date") != day_iso:
            log.info("自动重试目标日不符（期望 %s，实际 %s），跳过", day_iso,
                     decision.get("date"))
            return
        day = decision["date"]
        log.info("执行第 %s 档自动重试：%s", decision.get("slot"), day)
        summary = _run_pipeline_locked(day, replay=False, force=True, trigger="retry")
        if summary is not None:
            log.info("自动重试完成：%s（%s）", day, summary.get("status"))
    except Exception:
        log.exception("自动重试失败：%s", day_iso)


def run_retry_scheduled() -> None:
    """APScheduler 重试档位入口（15:35/16:35/17:35 三个 job 共用）。"""
    run_retry()


def maybe_schedule_retry(summary: dict, *, now: datetime | None = None, schedule=None) -> bool:
    """主跑 degraded/关键数据缺失 → 在“下一个重试档位”再触发一次（进程内冗余）。

    - 仅 live 模式、当日、交易日、18:30 前；
    - 已有成功产出 / 已尝试完到点档位 → 不安排；
    - APScheduler 各档 cron 已是主路径；本函数仅在当前进程内额外挂一个 Timer，
      重启丢失也不影响（启动后各档 cron 与补跑按 DB 计数恢复）；
    - 内存中的 _retry_timers 仅用于展示 retry_at 与防止同进程重复排程。
    """
    quality = summary.get("quality") or {}
    status = summary.get("status")
    needs_retry = (quality.get("critical_ok", True) is False) or status == "degraded"
    if not needs_retry:
        return False
    if summary.get("mode") != "live":
        return False
    now = now or datetime.now(TZ)
    if now.weekday() >= 5 or now.time() >= RETRY_WINDOW_END:
        return False
    day = summary.get("date")
    if not day or day != now.date().isoformat():
        return False
    if day in _retry_timers:
        return False
    try:
        if _already_done(day):
            return False
        attempts = len(_retry_runs(day))
    except Exception:
        log.warning("重试检查读库失败，跳过排程：%s", day, exc_info=True)
        return False

    fire_at = _next_retry_time(now)
    if fire_at is None:
        return False
    # 下一档到点时允许的累计重试次数 = 到点档位数；已尝试 >= 允许值则不再安排
    allowed = sum(1 for t in RETRY_TIMES if t <= fire_at.time())
    if attempts >= allowed:
        return False

    _retry_timers[day] = fire_at

    def _fire() -> None:
        _retry_timers.pop(day, None)
        run_retry_scheduled()

    delay_s = max(0.0, (fire_at - now).total_seconds())
    (schedule or _default_schedule)(delay_s, _fire)
    log.info("关键数据缺失/降级，已安排下一档重试：%s → %s",
             day, fire_at.isoformat(timespec="seconds"))
    return True


def _derive_retry_state(now: datetime | None = None) -> dict:
    """retry_pending/retry_at：优先进程内定时器；否则按 DB 推导（重启后仍可见）。"""
    now = now or datetime.now(TZ)
    try:
        day = trade_cal.last_trading_day(now.date()).isoformat()
    except Exception:
        day = now.date().isoformat()
    fire_at = _retry_timers.get(day)
    if fire_at is not None:
        return {"pending": True, "retry_at": fire_at.isoformat(timespec="seconds"),
                "date": day, "source": "timer"}
    if now.weekday() >= 5 or now.time() >= RETRY_WINDOW_END:
        return {"pending": False, "retry_at": None, "date": day, "source": "closed"}
    try:
        runs = runlog.runs_for_date(day)
    except Exception:
        return {"pending": False, "retry_at": None, "date": day, "source": None}
    if any(r.get("status") == "succeeded" for r in runs):
        return {"pending": False, "retry_at": None, "date": day, "source": "succeeded"}
    attempts = sum(1 for r in runs if r.get("trigger") == "retry")
    due = _due_slots(now)
    next_at = _next_retry_time(now)
    if attempts < due:
        # 已到点但还没尝试（如本进程重启前错过档位）→ 视为待执行
        at = (next_at or now + timedelta(minutes=1))
        return {"pending": True, "retry_at": at.isoformat(timespec="seconds"),
                "date": day, "source": "db_overdue"}
    if next_at is not None and attempts < len(RETRY_TIMES):
        return {"pending": True, "retry_at": next_at.isoformat(timespec="seconds"),
                "date": day, "source": "db"}
    return {"pending": False, "retry_at": None, "date": day,
            "source": "retry_slots_exhausted"}


# --------------------------------------------------------------------------
# 定时 / 启动补跑
# --------------------------------------------------------------------------
def run_scheduled() -> None:
    """交易日 15:05 早版主跑（trigger=auto）；失败只记日志，不阻塞后续档位。"""
    try:
        s = get_settings()
        if not s.leek_enabled:
            return
        today = datetime.now(TZ).date()
        if not _is_trading_day(today):
            log.info("非交易日 %s，跳过韭菜指数", today)
            return
        summary = _run_pipeline_locked(
            today.isoformat(), replay=False, trigger="auto")
        if summary is None:
            return
        log.info("韭菜指数定时完成（早版）：%s（%s）", today, summary["status"])
        maybe_schedule_retry(summary)
    except Exception:
        log.exception("韭菜指数定时任务失败")


def _first_run_time(settings=None) -> dtime:
    """主跑时点：优先从配置 cron 推导（设置页可编辑），非法时回退 15:05。"""
    hhmm = cron_hhmm((settings or get_settings()).leek_cron)
    return dtime(*hhmm) if hhmm else FIRST_RUN_TIME


def catch_up_decision(now: datetime | None = None) -> dict:
    """启动补跑决策（只读，可直接测试）：{run, reason, date}。

    - 已过最近交易日主跑时点（15:05）且该日没有成功产出 → 补跑（catch_up）；
    - degraded 不算完成：数据稳定后再启动时会再次补跑；
    - 最近交易日已成功（任意成功报告/run）→ 不重复生成。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not (s.leek_enabled and s.leek_catch_up):
        return {"run": False, "reason": "disabled", "date": None}
    try:
        last = trade_cal.last_trading_day(now.date())
    except Exception:
        log.warning("启动补跑：无法确定最近交易日", exc_info=True)
        return {"run": False, "reason": "calendar_unavailable", "date": None}
    day = last.isoformat()
    cutoff = datetime.combine(last, _first_run_time(s), tzinfo=TZ)
    if now < cutoff:
        return {"run": False, "reason": "before_cutoff", "date": day}
    try:
        if _already_done(day):
            return {"run": False, "reason": "already_succeeded", "date": day}
    except Exception:
        log.warning("启动补跑：读库失败", exc_info=True)
        return {"run": False, "reason": "db_unavailable", "date": day}
    return {"run": True, "reason": "missing_or_degraded", "date": day}


def catch_up() -> None:
    """启动补跑：最近交易日已过 15:05、无成功产出 → 补跑一次（trigger=catch_up）。"""
    try:
        decision = catch_up_decision()
        if not decision.get("run"):
            log.info("启动补跑跳过：%s（%s）", decision.get("date"), decision.get("reason"))
            return
        day = decision["date"]
        log.info("补跑最近交易日 %s（%s）", day, decision.get("reason"))
        try:
            summary = _run_pipeline_locked(day, replay=False, trigger="catch_up")
            if summary is not None:
                maybe_schedule_retry(summary)
        except Exception:
            log.warning("live 补跑失败，尝试回放缓存", exc_info=True)
            try:
                _run_pipeline_locked(day, replay=True, trigger="catch_up")
            except Exception:
                log.exception("回放补跑也失败")
    except Exception:
        log.exception("启动补跑检查失败")


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    # 进程重启时清理上一进程遗留的 running 记录，状态卡不得假装仍在运行
    try:
        stale = runlog.mark_interrupted()
        if stale:
            log.warning("发现 %s 条中断的韭菜运行记录，已标记 failed", stale)
    except Exception:
        log.warning("清理中断运行记录失败", exc_info=True)

    s = get_settings()
    if not s.leek_enabled:
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    try:
        trigger = cron_trigger(s.leek_cron, TZ)
    except Exception:
        log.exception("cron 配置无效（%s），回退默认 5 15 * * 1-5（周一至周五 15:05）",
                      s.leek_cron)
        trigger = CronTrigger(day_of_week="mon-fri", hour=15, minute=5, timezone=TZ)
    _scheduler.add_job(
        run_scheduled, trigger,
        id="leek_full_day", replace_existing=True,
        misfire_grace_time=3600, coalesce=True, max_instances=1,
    )
    for i, t in enumerate(RETRY_TIMES, start=1):
        try:
            retry_trigger = cron_trigger(f"{t.minute} {t.hour} * * 1-5", TZ)
        except Exception:
            log.exception("重试档位 cron 构造失败：%s", t)
            continue
        _scheduler.add_job(
            run_retry_scheduled, retry_trigger,
            id=f"leek_retry_{i}", replace_existing=True,
            misfire_grace_time=3600, coalesce=True, max_instances=1,
        )
    _scheduler.start()
    log.info("韭菜指数调度启动：主跑 %s，重试 %s，窗口至 %s %s",
             s.leek_cron,
             "/".join(t.strftime("%H:%M") for t in RETRY_TIMES),
             RETRY_WINDOW_END.strftime("%H:%M"), TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def apply_schedule() -> dict:
    """设置热应用：禁用→stop；启用→start/reschedule（运行中任务不受影响）。

    只重排主跑 job；三档重试为固定排期（代码常量），不随主跑时间设置改变。
    """
    global _scheduler
    s = get_settings()
    if not s.leek_enabled:
        stop_scheduler()
        return {"scheduler_running": False}
    if _scheduler is None:
        start_scheduler()
    else:
        trigger = cron_trigger(s.leek_cron, TZ)   # 非法 cron 由调用方回滚
        _scheduler.reschedule_job("leek_full_day", trigger=trigger)
    return {"scheduler_running": _scheduler is not None}


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="leek-catch-up", daemon=True).start()


# --------------------------------------------------------------------------
# 只读状态
# --------------------------------------------------------------------------
def scheduler_status(now: datetime | None = None) -> dict:
    """调度与运行状态（只读）。字段语义：

    - running：当前是否有韭菜运行进行中（leek_runs.status='running'；新语义）；
    - run_locked：应用级单运行锁是否被占用；
    - scheduler_running：APScheduler 调度器是否在本进程运行（旧 running 语义，供兼容）；
    - next_run / jobs / cron / enabled / catch_up：调度配置与下一触发时间；
    - retry_tiers：固定三档重试时点（15:35/16:35/17:35）；retry_window_end：18:30；
    - last_run / last_status / last_created_at：最新报告（leek_days）的日期与状态；
    - last_auto_run / last_manual_run / last_report / active_run：见旧字段说明；
    - retry_pending / retry_at / retry_date：下一档重试是否待执行（优先 DB 推导，
      进程重启后不会静默丢失）。
    """
    now = now or datetime.now(TZ)
    jobs = []
    if _scheduler:
        for j in _scheduler.get_jobs():
            jobs.append({
                "id": j.id,
                "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
            })
    last_report = runlog.latest_report()
    last_auto = runlog.latest_finished_run(("auto", "retry"))
    last_manual = runlog.latest_finished_run(("manual",))
    active = runlog.running_run()
    retry = _derive_retry_state(now)
    s = get_settings()
    return {
        "running": active is not None,
        "run_locked": run_gate_locked(),
        "scheduler_running": _scheduler is not None,
        "jobs": jobs,
        "next_run": jobs[0]["next_run"] if jobs else None,
        "last_run": last_report["date"] if last_report else None,
        "last_status": last_report["status"] if last_report else None,
        "last_created_at": last_report["created_at"] if last_report else None,
        "last_report": ({
            "date": last_report["date"],
            "status": last_report["status"],
            "quality_present": last_report["quality_present"],
            "critical_ok": last_report["critical_ok"],
            "quality": last_report.get("quality"),
            "created_at": last_report["created_at"],
        } if last_report else None),
        "last_auto_run": runlog.run_payload(last_auto),
        "last_manual_run": runlog.run_payload(last_manual),
        "active_run": runlog.run_payload(active),
        "running_stage": active.get("stage") if active else None,
        "running_since": active.get("started_at") if active else None,
        "retry_pending": retry["pending"],
        "retry_at": retry["retry_at"],
        "retry_date": retry.get("date"),
        "retry_tiers": [t.strftime("%H:%M") for t in RETRY_TIMES],
        "retry_window_end": RETRY_WINDOW_END.strftime("%H:%M"),
        "catch_up": s.leek_catch_up,
        "cron": s.leek_cron,
        "enabled": s.leek_enabled,
    }
