# -*- coding: utf-8 -*-
"""资讯同步与每日总结调度（2026-12-23 起 v4）。

同步排期（Asia/Shanghai，每日含周末）：
- 08:05 晨间采集（AI Hot 官方最新；TrendRadar newsnow 快照可用则一并拉取）
- 08:30 晨间同步重试（按双源当日数据就绪判定；当日该窗口尚无就绪/已重试则跳过）
- 15:05 合并主跑（AI Hot 最新 + TrendRadar newsnow 快照；仅刷新下午资讯）
- 15:35 合并重试（仅刷新下午资讯，不驱动每日总结）
- 可选晚间二次主跑：``news_evening_cron`` 为空即关闭（默认关闭，不再 22:30/23:30）
- 每日总结：09:00 生成 + 09:30 重试（在 08:05/08:30 早间采集之后）
- 总结看门狗：启动时 + 09:00–21:00 每 10 分钟巡检补跑（当日已有 llm+ok 跳过；
  21:00 后不再自动补，仍无有效输入则记 state=missed，不写伪“今日稿”；可关闭）
- 时间线看门狗（随 ``news_summary_enabled``）：当日常总结 llm+ok/degraded 后，
  09:00–21:00 每 10 分钟 + 启动补跑巡检；按只读单日计划把「未建/failed 且有
  候选」的主体列表交后台线程调 ``news_timeline.run_timeline(day, day, 实体,
  apply=True, rebuild=False, retries=1)``；已完成（该日有候选主体均有 ok 单日
  窗口，下午刷新改哈希不重建，Q2）跳过；失败下一轮只重试失败主体；21:00 截止

约定：
- 主跑始终尝试；重试以 ``news_sync_runs`` 台账按“窗口起始时间”判定，进程重启不丢，
  不重复/不并发（news_sync 进程锁 + APScheduler max_instances=1/coalesce）；
- 启动补跑：从未成功或最近一次可用同步 >24h → catch_up（保留 recent_sync 语义），
  同步结束后尽快做一次总结看门狗巡检（sync 运行中则下次巡检处理）；
- 设置页热应用 ``apply_schedule()`` 无需重启即可启用/停用/重排/增删可选 job。
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import get_settings
from . import news_brief
from . import news_store as store
from . import news_sync
from . import news_timeline
from .cron_utils import cron_hhmm, cron_trigger, next_fire_times

log = logging.getLogger("valuationos.news")
TZ = ZoneInfo("Asia/Shanghai")

FIRST_RUN_TIME = dtime(8, 5)
RETRY_TIME = dtime(8, 30)
AFTERNOON_TIME = dtime(15, 5)
AFTERNOON_RETRY_TIME = dtime(15, 35)
SUMMARY_TIME = dtime(9, 0)
SUMMARY_RETRY_TIME = dtime(9, 30)
SUMMARY_WATCHDOG_START = dtime(9, 0)
SUMMARY_WATCHDOG_END = dtime(21, 0)
SUMMARY_WATCHDOG_MINUTES = 10
# 时间线看门狗（每日总结完成后自动增量）：09:00–21:00 每 10 分钟 + 启动补跑
TIMELINE_WATCHDOG_START = news_timeline.WATCHDOG_START
TIMELINE_WATCHDOG_END = news_timeline.WATCHDOG_END
TIMELINE_WATCHDOG_MINUTES = 10
RETRY_WINDOW = timedelta(minutes=30)
# 当日 08:00（AI Hot 日报发布）后：启动巡检若发现今日双源当日数据未就绪，先补采
TODAY_DATA_READY_TIME = dtime(8, 0)
SOURCE_LABELS = {"aihot": "AI Hot", "trendradar": "TrendRadar"}

WINDOWS = ("morning", "afternoon")

_scheduler: BackgroundScheduler | None = None
_WATCHDOG_LOCK = threading.Lock()
_TIMELINE_LOCK = threading.Lock()


def _main_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_cron)
    return dtime(*hhmm) if hhmm else FIRST_RUN_TIME


def _retry_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_retry_cron)
    return dtime(*hhmm) if hhmm else RETRY_TIME


def _afternoon_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_afternoon_cron)
    return dtime(*hhmm) if hhmm else AFTERNOON_TIME


def _afternoon_retry_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_afternoon_retry_cron)
    return dtime(*hhmm) if hhmm else AFTERNOON_RETRY_TIME


def _summary_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_summary_cron)
    return dtime(*hhmm) if hhmm else SUMMARY_TIME


def _summary_retry_time(settings=None) -> dtime:
    hhmm = cron_hhmm((settings or get_settings()).news_summary_retry_cron)
    return dtime(*hhmm) if hhmm else SUMMARY_RETRY_TIME


def _slot_times(window: str, settings=None) -> tuple[dtime, dtime]:
    s = settings or get_settings()
    if window == "afternoon":
        return _afternoon_time(s), _afternoon_retry_time(s)
    return _main_time(s), _retry_time(s)


def _next(expr: str, now: datetime, count: int = 1) -> list[str]:
    if not str(expr or "").strip():
        return []
    return next_fire_times(expr, TZ, now, count)


def next_run_times(now: datetime | None = None, settings=None) -> dict:
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    morning = _next(s.news_cron, now)
    morning_retry = _next(s.news_retry_cron, now)
    afternoon = _next(s.news_afternoon_cron, now)
    afternoon_retry = _next(s.news_afternoon_retry_cron, now)
    evening = _next(s.news_evening_cron, now)
    summary = _next(s.news_summary_cron, now) if s.news_summary_enabled else []
    summary_retry = _next(s.news_summary_retry_cron, now) \
        if s.news_summary_enabled else []
    return {
        "next_run": morning[0] if morning else None,
        "retry_next_run": morning_retry[0] if morning_retry else None,
        "afternoon_next_run": afternoon[0] if afternoon else None,
        "afternoon_retry_next_run": afternoon_retry[0] if afternoon_retry else None,
        "evening_next_run": evening[0] if evening else None,
        "summary_next_run": summary[0] if summary else None,
        "summary_retry_next_run": summary_retry[0] if summary_retry else None,
        "timeline_watchdog_next_run": timeline_watchdog_next_run(now, s),
    }


SUMMARY_WATCHDOG_CRON = (
    f"*/{SUMMARY_WATCHDOG_MINUTES} "
    f"{SUMMARY_WATCHDOG_START.hour}-{SUMMARY_WATCHDOG_END.hour} * * *"
)

TIMELINE_WATCHDOG_CRON = (
    f"*/{TIMELINE_WATCHDOG_MINUTES} "
    f"{TIMELINE_WATCHDOG_START.hour}-{TIMELINE_WATCHDOG_END.hour} * * *"
)


def summary_watchdog_next_run(now: datetime | None = None,
                              settings=None) -> str | None:
    """看门狗下一次巡检时间（只读；停用/总结停用/关闭看门狗时 None）。"""
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    if not s.news_enabled or not s.news_summary_enabled:
        return None
    if not getattr(s, "news_summary_watchdog_enabled", True):
        return None
    times = _next(SUMMARY_WATCHDOG_CRON, now, 1)
    return times[0] if times else None


def timeline_watchdog_next_run(now: datetime | None = None,
                               settings=None) -> str | None:
    """时间线看门狗下一次巡检时间（只读；停用/总结停用时 None）。"""
    now = now or datetime.now(TZ)
    s = settings or get_settings()
    if not s.news_enabled or not s.news_summary_enabled:
        return None
    times = _next(TIMELINE_WATCHDOG_CRON, now, 1)
    return times[0] if times else None


# ---------------------------------------------------------------------------
# 决策（纯函数，假时钟可测）
# ---------------------------------------------------------------------------
def _coerce_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def _retry_deadline(now: datetime, settings=None, window: str = "morning") -> datetime:
    """重试 job 的迟到容忍截止：重试时点 +30 分钟（跨零点按前一天推断）。"""
    _main_t, retry_t = _slot_times(window, settings)
    day = now.date()
    if now.time() < retry_t:
        day = day - timedelta(days=1)
    return datetime.combine(day, retry_t, tzinfo=TZ) + RETRY_WINDOW


def _require_same_day(settings=None) -> bool:
    """双源同日硬规则开关（config.news_summary_require_same_day，默认 True）。"""
    s = settings or get_settings()
    return bool(getattr(s, "news_summary_require_same_day", True))


def _auto_inputs_gate(inputs: dict, today: str,
                      require_same_day: bool) -> dict | None:
    """自动总结/重试的输入闸门：None=可生成；否则返回不生成的 decision。

    - 双源同日硬规则（默认）：readiness 必须为 ready（partial/none 均等待）；
    - 回退开关关闭：沿用旧口径（partial 允许生成降级稿，none 等待）；
    - 载荷未带 readiness（旧版/测试桩）：按 ``date == today`` 兼容旧语义。
    """
    if not inputs.get("available"):
        return {"run": False, "reason": "no_inputs"}
    readiness = inputs.get("readiness")
    data_dates = inputs.get("data_dates")
    missing = inputs.get("missing_sources")
    if readiness is None:
        if inputs.get("date") != today:
            return {"run": False, "reason": "stale_inputs",
                    "data_date": inputs.get("date")}
        return None
    if readiness == "none" or (require_same_day and readiness != "ready"):
        decision = {"run": False, "reason": "waiting_inputs",
                    "readiness": readiness, "data_dates": data_dates}
        if missing is not None:
            decision["missing_sources"] = missing
        if inputs.get("missing_detail"):
            decision["missing_detail"] = inputs.get("missing_detail")
        return decision
    return None


def _inputs_missing_sources(inputs: dict, today: str) -> list[str]:
    missing = inputs.get("missing_sources")
    if missing is not None:
        return list(missing)
    data_dates = inputs.get("data_dates") or {}
    return [key for key in ("aihot", "trendradar")
            if data_dates.get(key) != today]


def _missing_state_text(decision: dict) -> str:
    """缺失源 + 最新数据日文案（供 waiting/missed 状态说明）。"""
    detail = decision.get("missing_detail")
    if detail:
        return str(detail)
    dd = decision.get("data_dates") or {}
    missing = decision.get("missing_sources") or []
    return "；".join(
        f"缺 {SOURCE_LABELS.get(key, key)} 当日数据（最新数据日 "
        f"{dd.get(key) or '缺失'}）" for key in missing)


def _degraded_upgrade_attempted(today: str, row: dict) -> bool:
    """llm+degraded 在数据就绪后只允许升级一次：凭 news_summary_runs 台账防抖。"""
    try:
        last = news_brief.last_summary_run(today)
    except Exception:  # noqa: BLE001 - 台账读取失败时保守不重复升级
        return True
    if not last:
        return False
    if last.get("status") == "running":
        return True
    started = _coerce_dt(last.get("started_at"))
    generated = _coerce_dt(row.get("generated_at"))
    if started is None or generated is None:
        return False
    if started <= generated:
        return False
    if last.get("readiness") == "ready":
        return True
    dd = last.get("data_dates") or {}
    return isinstance(dd, dict) and dd.get("aihot") == today \
        and dd.get("trendradar") == today


def _morning_data_ready(day: str) -> dict:
    """早间数据就绪：复用 news_brief 就绪判定（ready=双源当日 / partial=单源 / none）。"""
    try:
        result = news_brief.data_readiness(day)
        status = result.get("status") or (
            "ready" if result.get("ready") else "none")
        return {
            "date": result.get("date") or day,
            "aihot": bool(result.get("aihot")),
            "trendradar": bool(result.get("trendradar")),
            "ready": bool(result.get("ready")),
            "status": status,
        }
    except Exception:  # noqa: BLE001 - DB 异常时按就绪处理，避免额外重试
        log.warning("读取资讯数据就绪失败，按就绪处理", exc_info=True)
        return {"date": day, "aihot": True, "trendradar": True,
                "ready": True, "status": "ready", "error": True}


def retry_decision(now: datetime | None = None,
                   window: str = "morning") -> dict:
    """按窗口判断是否还需重试：当日该窗口已有成功/已重试/运行中均跳过。

    晨间窗口按“双源当日数据就绪”而非单次 succeeded 判定：即使上一次运行
    succeeded，若 AI Hot / TrendRadar 当日 digest 仍缺失也会触发 08:30 重试一次。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.news_enabled:
        return {"run": False, "reason": "disabled"}
    if window not in WINDOWS:
        return {"run": False, "reason": "no_retry"}
    if news_sync.is_running():
        return {"run": False, "reason": "running"}
    deadline = _retry_deadline(now, s, window)
    if now > deadline:
        return {"run": False, "reason": "too_late"}
    slot_day = (deadline - RETRY_WINDOW).date()
    main_t, _retry_t = _slot_times(window, s)
    window_start = datetime.combine(slot_day, main_t, tzinfo=TZ)
    runs = store.runs_today(slot_day.isoformat())
    window_runs = []
    for r in runs:
        started = _coerce_dt(r.get("started_at"))
        if started is None or started >= window_start:
            window_runs.append(r)
    if any(r.get("status") == "running" for r in window_runs):
        return {"run": False, "reason": "running"}
    if any(r.get("trigger") == "retry" for r in window_runs):
        return {"run": False, "reason": "retry_attempted"}
    if any(r.get("status") == "succeeded" for r in window_runs):
        if window == "morning":
            readiness = _morning_data_ready(slot_day.isoformat())
            if not readiness.get("ready"):
                return {"run": True, "reason": "data_not_ready",
                        "readiness": readiness}
            return {"run": False, "reason": "succeeded",
                    "readiness": readiness}
        return {"run": False, "reason": "succeeded"}
    return {"run": True, "reason": "missing_or_failed"}


def summary_retry_decision(now: datetime | None = None) -> dict:
    """09:30 总结重试（截止 09:30 + 30 分钟）。

    - 当日已有 llm+ok → 跳过（succeeded）；
    - 双源同日硬规则（默认）：仅 readiness=ready 时重试（partial/none → waiting_inputs）；
    - llm+degraded → 不跳过，输入就绪（ready）时允许重试升级（数据补齐后可变 ok）；
    - fallback / 无记录 → 输入就绪时重试；
    - 回退开关关闭时沿用旧口径（partial 允许重试）；
    - 窗口截止按新时间（09:30 + RETRY_WINDOW）。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.news_summary_enabled:
        return {"run": False, "reason": "disabled"}
    if news_brief.is_running():
        return {"run": False, "reason": "running"}
    if news_sync.is_running():
        return {"run": False, "reason": "sync_running"}
    deadline = datetime.combine(
        now.date(), _summary_retry_time(s), tzinfo=TZ) + RETRY_WINDOW
    if now > deadline:
        return {"run": False, "reason": "too_late"}
    today = now.date().isoformat()
    last = news_brief.latest_summary()
    if last:
        generated = str(last.get("generated_at") or "")
        if (generated[:10] == today
                and last.get("mode") == "llm"
                and last.get("status") == "ok"):
            return {"run": False, "reason": "succeeded"}
    decision = news_brief.inputs_available(now=now)
    gate = _auto_inputs_gate(decision, today, _require_same_day(s))
    if gate is not None:
        return gate
    readiness = decision.get("readiness")
    if readiness is not None:
        return {"run": True, "reason": "missing_or_fallback",
                "readiness": readiness}
    return {"run": True, "reason": "missing_or_fallback"}


def summary_watchdog_decision(now: datetime | None = None) -> dict:
    """总结看门狗判定（纯函数，假时钟可测；09:00–21:00 窗口）。

    双源同日硬规则（``news_summary_require_same_day``，默认开）：
    - 当日已有 llm+ok → succeeded（跳过，不重复触发/不计费）；
    - 当日为 llm+degraded：数据仍不就绪 → 接受（succeeded）；readiness 变为 ready
      后允许升级一次（reason=upgrade_degraded，防抖凭 news_summary_runs 台账）；
    - 09:00 前 → 不生成；若当日双源同日数据未就绪则返回 waiting_inputs 并写
      state=waiting_inputs（mark_waiting，不写总结/不记 missed）；否则 before_window；
    - 21:00 及之后 → 仍无有效总结记 state=missed（不写今日稿；degraded 视为有效）；
      决策附带缺失源（missing_sources）与最新数据日（data_dates）；
    - 窗口内：sync 运行中跳过；自动生成要求 readiness=ready（partial/none 均
      waiting_inputs 并写 state，不用跨日数据自动出 degraded 稿）；模型预检失败
      时当日若无降级稿则允许补跑一次写入明确错误，已有降级稿则跳过；
      否则 run=True 走 catch_up。
    回退开关关闭时恢复旧口径：ready/partial 均可自动生成（partial → degraded），
    degraded 视为完成、不升级。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not getattr(s, "news_enabled", True) or not s.news_summary_enabled:
        return {"run": False, "reason": "disabled"}
    if not getattr(s, "news_summary_watchdog_enabled", True):
        return {"run": False, "reason": "watchdog_disabled"}
    today = now.date().isoformat()
    require_same_day = _require_same_day(s)
    row = news_brief.get_summary(today)
    row_mode = row.get("mode") if row else None
    row_status = row.get("status") if row else None
    is_llm_ok = row_mode == "llm" and row_status == "ok"
    is_degraded = row_mode == "llm" and row_status == "degraded"
    if is_llm_ok:
        return {"run": False, "reason": "succeeded"}
    if news_brief.is_running():
        return {"run": False, "reason": "running"}
    if now.time() < SUMMARY_WATCHDOG_START:
        if require_same_day and not is_degraded:
            inputs = news_brief.inputs_available(now=now)
            gate = _auto_inputs_gate(inputs, today, True)
            if gate is not None and gate.get("reason") != "stale_inputs":
                return {"run": False, "reason": "waiting_inputs",
                        "mark_waiting": True,
                        "readiness": gate.get("readiness",
                                              inputs.get("readiness")),
                        "data_dates": gate.get("data_dates")
                        or inputs.get("data_dates"),
                        "missing_sources": gate.get(
                            "missing_sources",
                            _inputs_missing_sources(inputs, today)),
                        "missing_detail": gate.get(
                            "missing_detail", inputs.get("missing_detail"))}
        return {"run": False, "reason": "before_window"}
    if now.time() >= SUMMARY_WATCHDOG_END:
        if is_degraded:
            return {"run": False, "reason": "succeeded"}
        inputs = news_brief.inputs_available(now=now)
        readiness = inputs.get("readiness")
        if readiness is not None:
            has_today = bool(inputs.get("available")) and (
                readiness == "ready"
                or (not require_same_day and readiness == "partial"))
        else:
            has_today = bool(inputs.get("available")) \
                and inputs.get("date") == today
        return {"run": False, "reason": "missed", "mark_missed": True,
                "missed_reason": "no_summary" if has_today else "no_inputs",
                "inputs": inputs, "readiness": readiness,
                "data_dates": inputs.get("data_dates"),
                "missing_sources": _inputs_missing_sources(inputs, today),
                "missing_detail": inputs.get("missing_detail")}
    if news_sync.is_running():
        return {"run": False, "reason": "sync_running"}
    inputs = news_brief.inputs_available(now=now)
    if not inputs.get("available"):
        return {"run": False, "reason": "no_inputs"}
    readiness = inputs.get("readiness")
    data_dates = inputs.get("data_dates")
    missing = _inputs_missing_sources(inputs, today)
    if is_degraded:
        if require_same_day and readiness == "ready":
            if _degraded_upgrade_attempted(today, row):
                return {"run": False, "reason": "succeeded",
                        "upgrade_attempted": True}
            check = news_brief.model_preflight()
            if not check.get("ok"):
                code = str(check.get("code") or "auth_unavailable")
                return {"run": False, "reason": code, "preflight": check}
            return {"run": True, "reason": "upgrade_degraded",
                    "readiness": readiness, "preflight": check}
        return {"run": False, "reason": "succeeded"}
    if readiness is not None:
        ready_for_auto = (readiness == "ready") if require_same_day \
            else (readiness in ("ready", "partial"))
        if not ready_for_auto:
            return {"run": False, "reason": "waiting_inputs",
                    "mark_waiting": True, "readiness": readiness,
                    "data_dates": data_dates, "missing_sources": missing,
                    "missing_detail": inputs.get("missing_detail")}
    elif inputs.get("date") != today:
        return {"run": False, "reason": "stale_inputs",
                "data_date": inputs.get("date")}
    check = news_brief.model_preflight()
    if not check.get("ok"):
        code = str(check.get("code") or "auth_unavailable")
        if row is not None:
            return {"run": False, "reason": code, "preflight": check}
        return {"run": True, "reason": "preflight_failed", "preflight": check}
    return {"run": True, "reason": "missing_or_fallback", "preflight": check}


def timeline_watchdog_decision(now: datetime | None = None) -> dict:
    """时间线看门狗判定（纯函数，假时钟可测；09:00–21:00 窗口）。

    - 资讯 / 每日总结开关关闭 → disabled；09:00 前 → before_window；21:00 起 →
      after_window（21:00 整起不再自动运行，与总结看门狗同口径）；
    - 同步 / 总结 / 时间线运行中 → 跳过（下次巡检处理）；
    - 当日常总结不是 llm+ok/degraded（waiting/missed/缺失）→ summary_not_ready；
    - 只读单日计划 ``plan_day``：当日有候选的主体都已建好 ``(entity, day, day)``
      且 status=ok → done；否则 run=True 且只携带待建/失败主体列表（已 ok 主体
      不重建；下午刷新改候选哈希也仍算 done，Q2）。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not getattr(s, "news_enabled", True) or not s.news_summary_enabled:
        return {"run": False, "reason": "disabled"}
    today = now.date().isoformat()
    if now.time() < TIMELINE_WATCHDOG_START:
        return {"run": False, "reason": "before_window", "day": today}
    if now.time() >= TIMELINE_WATCHDOG_END:
        return {"run": False, "reason": "after_window", "day": today}
    if news_sync.is_running():
        return {"run": False, "reason": "sync_running", "day": today}
    if news_brief.is_running():
        return {"run": False, "reason": "summary_running", "day": today}
    if news_timeline.is_running():
        return {"run": False, "reason": "timeline_running", "day": today}
    row = news_brief.get_summary(today)
    if not (row and row.get("mode") == "llm"
            and row.get("status") in ("ok", "degraded")):
        return {"run": False, "reason": "summary_not_ready", "day": today,
                "summary_mode": row.get("mode") if row else None,
                "summary_status": row.get("status") if row else None}
    plan = news_timeline.plan_day(today)
    pending = list(plan.get("entities_pending") or [])
    if not pending:
        return {"run": False, "reason": "done", "day": today,
                "planned_calls": 0,
                "events_today": int(plan.get("events_today") or 0)}
    return {"run": True, "reason": "pending", "day": today,
            "entities": pending,
            "entities_failed": list(plan.get("entities_failed") or []),
            "planned_calls": int(plan.get("planned_calls") or len(pending)),
            "events_today": int(plan.get("events_today") or 0)}


def catch_up_decision(now: datetime | None = None) -> dict:
    """启动补采判定：当日 08:00 后若今日双源当日数据未就绪 → 先补采。

    之后保留旧语义：从未成功或最近一次可用同步 >24h → catch_up；24h 内 → 跳过。
    """
    now = now or datetime.now(TZ)
    s = get_settings()
    if not s.news_enabled:
        return {"run": False, "reason": "disabled"}
    if news_sync.is_running():
        return {"run": False, "reason": "running"}
    # 当日 08:00 后（AI Hot 日报已发布）：今日双源当日数据未就绪 → 先补采一次
    if now.time() >= TODAY_DATA_READY_TIME:
        readiness = _morning_data_ready(now.date().isoformat())
        if not readiness.get("ready"):
            return {"run": True, "reason": "today_data_not_ready",
                    "readiness": readiness}
    last = store.last_usable_finished_at()
    if not last:
        return {"run": True, "reason": "never_synced"}
    try:
        last_dt = datetime.fromisoformat(last)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=TZ)
        if (now - last_dt) < timedelta(hours=24):
            return {"run": False, "reason": "recent_sync", "last_success_at": last}
    except ValueError:
        return {"run": True, "reason": "bad_last_success"}
    return {"run": True, "reason": "stale_over_24h", "last_success_at": last}


# ---------------------------------------------------------------------------
# 调度任务
# ---------------------------------------------------------------------------
def _run_sync(trigger: str, label: str) -> None:
    try:
        s = get_settings()
        if not s.news_enabled:
            return
        result = news_sync.run_now(trigger)
        log.info("资讯%s完成：%s（%s）", label,
                 datetime.now(TZ).date(), result.get("status"))
    except news_sync.RunInProgress:
        log.info("资讯同步已有运行在进行中，跳过%s", label)
    except Exception:
        log.exception("资讯%s失败", label)


def run_scheduled() -> None:
    _run_sync("auto", "晨间定时同步")


def run_afternoon_scheduled() -> None:
    _run_sync("auto", "下午合并定时同步")


def run_evening_scheduled() -> None:
    _run_sync("auto", "可选晚间二次同步")


def run_retry_scheduled(window: str = "morning") -> None:
    label = "下午" if window == "afternoon" else "晨间"
    try:
        decision = retry_decision(window=window)
        if not decision.get("run"):
            log.info("资讯%s重试跳过：%s", label, decision.get("reason"))
            return
        result = news_sync.run_now("retry")
        log.info("资讯%s重试完成：%s", label, result.get("status"))
    except news_sync.RunInProgress:
        log.info("资讯同步已有运行在进行中，跳过%s重试", label)
    except Exception:
        log.exception("资讯%s重试失败", label)


def run_afternoon_retry_scheduled() -> None:
    run_retry_scheduled("afternoon")


def _run_summary(trigger: str, label: str,
                 now: datetime | None = None) -> dict:
    try:
        s = get_settings()
        if not s.news_summary_enabled:
            return {"status": "disabled"}
        if trigger in ("auto", "retry", "catch_up") and news_sync.is_running():
            log.info("资讯同步运行中，跳过每日情报总结%s（等待重试窗口/看门狗）", label)
            try:
                news_brief.record_skipped_run(
                    trigger, reason="sync_running",
                    error="资讯同步运行中，跳过每日情报总结",
                    now=now)
            except Exception:  # noqa: BLE001 - 台账失败不影响调度
                log.warning("记录总结跳过台账失败", exc_info=True)
            return {"status": "sync_running"}
        result = news_brief.generate(trigger=trigger, now=now)
        log.info("每日情报总结%s：%s（%s）", label,
                 result.get("status"), result.get("date"))
        return result
    except Exception:
        log.exception("每日情报总结%s失败", label)
        return {"status": "error"}


def run_summary_scheduled() -> dict:
    return _run_summary("auto", "09:00 生成")


def run_summary_retry_scheduled(now: datetime | None = None) -> None:
    try:
        decision = summary_retry_decision(now)
        if not decision.get("run"):
            log.info("情报总结 09:30 重试跳过：%s", decision.get("reason"))
            return
        _run_summary("retry", "09:30 重试", now=now)
    except Exception:
        log.exception("情报总结重试失败")


def run_summary_watchdog_scheduled(now: datetime | None = None) -> dict:
    """总结看门狗：启动时 + 09:00–21:00 每 10 分钟巡检；单并发锁防重复触发。"""
    if not _WATCHDOG_LOCK.acquire(blocking=False):
        return {"run": False, "reason": "watchdog_running"}
    try:
        decision = summary_watchdog_decision(now)
        if decision.get("run"):
            label = ("看门狗升级" if decision.get("reason") == "upgrade_degraded"
                     else "看门狗补跑")
            result = _run_summary("catch_up", label, now=now)
            return {"run": True, "reason": decision.get("reason"),
                    "result": result}
        if decision.get("mark_missed"):
            now = now or datetime.now(TZ)
            missed_reason = decision.get("missed_reason") or "no_inputs"
            text = ("21:00 截止仍无有效的当日情报输入，未生成今日总结"
                    if missed_reason == "no_inputs"
                    else "21:00 截止仍无有效的当日总结（模型未成功），不生成伪今日稿")
            detail = _missing_state_text(decision)
            if detail:
                text = f"{text}：{detail}"
            out = news_brief.mark_missed(now=now, reason=text)
            log.warning("情报总结看门狗：%s（%s）", text, missed_reason)
            return {"run": False, "reason": "missed",
                    "missed_reason": missed_reason, **out}
        if decision.get("mark_waiting"):
            now = now or datetime.now(TZ)
            detail = _missing_state_text(decision)
            text = ("双源当日数据未就绪，未生成今日总结，等待当日数据就绪后自动生成"
                    + (f"：{detail}" if detail else ""))
            out = news_brief.mark_waiting(
                now=now, reason=text,
                data_dates=decision.get("data_dates"),
                readiness=decision.get("readiness"),
                missing_sources=decision.get("missing_sources"))
            log.info("情报总结看门狗等待输入：%s", text)
            return {"run": False, "reason": "waiting_inputs",
                    "marked_waiting": out}
        reason = decision.get("reason")
        if reason not in ("succeeded", "before_window", None):
            log.info("情报总结看门狗跳过：%s", reason)
        return {"run": False, "reason": reason, "decision": decision}
    except Exception:
        log.exception("情报总结看门狗巡检失败")
        return {"run": False, "reason": "error"}
    finally:
        _WATCHDOG_LOCK.release()


def _timeline_progress_log(ev: dict) -> None:
    """看门狗后台构建进度 → 日志（不抛异常、不阻塞构建）。"""
    try:
        if ev.get("stage") == "batch":
            log.info("时间线看门狗批次：%s %s→%s 候选=%s 状态=%s 事件=%s",
                     ev.get("entity"), ev.get("from"), ev.get("to"),
                     ev.get("candidates"), ev.get("status"),
                     ev.get("events", 0))
    except Exception:  # noqa: BLE001 - 进度日志失败不影响构建
        pass


def _run_timeline_build(day: str, entities: list[str]) -> dict:
    """同步执行一次看门狗时间线构建（后台线程入口；测试可注 run_llm）。"""
    try:
        result = news_timeline.run_timeline(
            day, day, list(entities), apply=True, rebuild=False,
            retries=1, max_consecutive_failures=3,
            progress=_timeline_progress_log)
    except Exception:  # noqa: BLE001
        log.exception("时间线看门狗构建异常：%s", day)
        return {"status": "error"}
    status = result.get("status")
    counts = result.get("counts") or {}
    if status in ("succeeded", "partial"):
        log.info(
            "时间线看门狗构建完成：%s status=%s processed=%s failed=%s events=%s",
            day, status, counts.get("processed_batches"),
            counts.get("failed_batches"), counts.get("events"))
    else:
        errors = [f.get("error") for f in (result.get("failed") or [])
                  if isinstance(f, dict) and f.get("error")]
        detail = result.get("error") or (errors[0] if errors else None)
        log.warning("时间线看门狗构建未成功：%s status=%s failed=%s error=%s",
                    day, status, counts.get("failed_batches"), detail)
    return result


def _timeline_worker(day: str, entities: list[str]) -> None:
    try:
        _run_timeline_build(day, entities)
    finally:
        try:
            _TIMELINE_LOCK.release()
        except RuntimeError:
            pass


def run_timeline_watchdog_scheduled(now: datetime | None = None) -> dict:
    """时间线看门狗：启动时 + 09:00–21:00 每 10 分钟巡检。

    单飞锁 ``_TIMELINE_LOCK`` 防重复触发；有待建/失败主体时起后台 daemon 线程
    （name=news-timeline）调 ``news_timeline.run_timeline(day, day, 待建主体,
    apply=True, rebuild=False, retries=1, max_consecutive_failures=3)``，不阻塞
    scheduler；构建结束后释放锁，下一轮只重试仍待建（未建/failed）主体。
    """
    if not _TIMELINE_LOCK.acquire(blocking=False):
        return {"run": False, "reason": "timeline_running"}
    started = False
    try:
        decision = timeline_watchdog_decision(now)
        if not decision.get("run"):
            reason = decision.get("reason")
            if reason not in ("done", "before_window", "after_window", None):
                log.info("时间线看门狗跳过：%s", reason)
            return {"run": False, **decision}
        day = decision["day"]
        entities = list(decision.get("entities") or [])
        thread = threading.Thread(
            target=_timeline_worker, args=(day, entities),
            name="news-timeline", daemon=True)
        thread.start()
        started = True
        log.info("时间线看门狗触发：%s 待建主体=%s（planned_calls=%s，后台构建）",
                 day, entities, decision.get("planned_calls"))
        return {"run": True, "reason": "pending", "started": True,
                "day": day, "entities": entities,
                "planned_calls": decision.get("planned_calls")}
    except Exception:
        log.exception("时间线看门狗巡检失败")
        return {"run": False, "reason": "error"}
    finally:
        if not started:
            try:
                _TIMELINE_LOCK.release()
            except RuntimeError:
                pass


def catch_up(now: datetime | None = None) -> None:
    """启动补跑：先按 catch_up_decision 补采（如需），再做一次总结看门狗巡检，
    最后做一次时间线看门狗巡检（窗口内且今日总结 ok 且时间线未建 → 立即补建）。"""
    try:
        decision = (catch_up_decision(now) if now is not None
                    else catch_up_decision())
        if not decision.get("run"):
            log.info("资讯启动补跑跳过：%s", decision.get("reason"))
        else:
            result = news_sync.run_now("catch_up")
            log.info("资讯启动补跑完成：%s（%s）",
                     decision.get("reason"), result.get("status"))
    except news_sync.RunInProgress:
        log.info("资讯同步已有运行在进行中，跳过启动补跑")
    except Exception:
        log.exception("资讯启动补跑失败")
    # 启动后尽快做一次总结看门狗巡检（同步正在运行/未到窗口时自动跳过）
    try:
        if now is not None:
            run_summary_watchdog_scheduled(now)
        else:
            run_summary_watchdog_scheduled()
    except Exception:
        log.exception("启动总结看门狗巡检失败")
    # 启动后尽快做一次时间线看门狗巡检（窗口外/总结未就绪/已完成时自动跳过）
    try:
        if now is not None:
            run_timeline_watchdog_scheduled(now)
        else:
            run_timeline_watchdog_scheduled()
    except Exception:
        log.exception("启动时间线看门狗巡检失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="news-catch-up", daemon=True).start()


# ---------------------------------------------------------------------------
# 调度器生命周期 + 热应用
# ---------------------------------------------------------------------------
def _make_trigger(expr: str, fallback: tuple[int, int], label: str) -> CronTrigger:
    try:
        return cron_trigger(expr, TZ)
    except Exception:
        log.exception("资讯 %s cron 无效（%s），回退 %02d:%02d（每日）",
                      label, expr, fallback[0], fallback[1])
        return CronTrigger(hour=fallback[0], minute=fallback[1], timezone=TZ)


def _job_specs(s) -> list[dict]:
    """当前设置下应有的 job 列表（id/函数/trigger）。"""
    specs = [
        {
            "id": "news_daily", "func": run_scheduled,
            "trigger": _make_trigger(s.news_cron, (FIRST_RUN_TIME.hour,
                                                  FIRST_RUN_TIME.minute), "晨间主跑"),
        },
        {
            "id": "news_retry", "func": run_retry_scheduled,
            "trigger": _make_trigger(s.news_retry_cron, (RETRY_TIME.hour,
                                                        RETRY_TIME.minute), "晨间重试"),
        },
        {
            "id": "news_afternoon", "func": run_afternoon_scheduled,
            "trigger": _make_trigger(
                s.news_afternoon_cron,
                (AFTERNOON_TIME.hour, AFTERNOON_TIME.minute), "下午合并主跑"),
        },
        {
            "id": "news_afternoon_retry", "func": run_afternoon_retry_scheduled,
            "trigger": _make_trigger(
                s.news_afternoon_retry_cron,
                (AFTERNOON_RETRY_TIME.hour, AFTERNOON_RETRY_TIME.minute),
                "下午合并重试"),
        },
    ]
    evening = str(s.news_evening_cron or "").strip()
    if evening:
        try:
            specs.append({
                "id": "news_evening", "func": run_evening_scheduled,
                "trigger": cron_trigger(evening, TZ),
            })
        except Exception:
            log.warning("可选晚间主跑 cron 无效（%s），本次不启用", evening)
    if s.news_summary_enabled:
        specs.append({
            "id": "news_summary", "func": run_summary_scheduled,
            "trigger": _make_trigger(s.news_summary_cron,
                                     (SUMMARY_TIME.hour, SUMMARY_TIME.minute),
                                     "每日总结"),
        })
        specs.append({
            "id": "news_summary_retry", "func": run_summary_retry_scheduled,
            "trigger": _make_trigger(
                s.news_summary_retry_cron,
                (SUMMARY_RETRY_TIME.hour, SUMMARY_RETRY_TIME.minute),
                "每日总结重试"),
        })
        if getattr(s, "news_summary_watchdog_enabled", True):
            specs.append({
                "id": "news_summary_watchdog",
                "func": run_summary_watchdog_scheduled,
                "trigger": CronTrigger(
                    minute=f"*/{SUMMARY_WATCHDOG_MINUTES}",
                    hour=f"{SUMMARY_WATCHDOG_START.hour}-{SUMMARY_WATCHDOG_END.hour}",
                    timezone=TZ),
            })
        # 时间线看门狗跟随 daily summary 开关（不绑定总结看门狗开关）
        specs.append({
            "id": "news_timeline_watchdog",
            "func": run_timeline_watchdog_scheduled,
            "trigger": CronTrigger(
                minute=f"*/{TIMELINE_WATCHDOG_MINUTES}",
                hour=f"{TIMELINE_WATCHDOG_START.hour}-{TIMELINE_WATCHDOG_END.hour}",
                timezone=TZ),
        })
    return specs


_JOB_KWARGS = {
    "misfire_grace_time": 1800,
    "coalesce": True,
    "max_instances": 1,
    "replace_existing": True,
}


def _add_jobs(scheduler: BackgroundScheduler, specs: list[dict]) -> None:
    for spec in specs:
        scheduler.add_job(spec["func"], spec["trigger"], id=spec["id"],
                          **_JOB_KWARGS)


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    try:
        stale = store.mark_interrupted("后端重启：资讯同步中断")
        if stale:
            log.warning("发现 %s 条中断的资讯同步记录，已标记 failed", stale)
        store.ensure_sources()
    except Exception:
        log.warning("清理资讯中断运行记录失败", exc_info=True)
    try:
        stale_summary = news_brief.mark_interrupted_summary_runs()
        if stale_summary:
            log.warning("发现 %s 条中断的总结运行台账记录，已标记 failed",
                        stale_summary)
    except Exception:
        log.warning("清理总结中断运行记录失败", exc_info=True)

    s = get_settings()
    if not s.news_enabled:
        log.info("资讯调度未启用（news_enabled=false）")
        return None
    _scheduler = BackgroundScheduler(timezone=TZ)
    _add_jobs(_scheduler, _job_specs(s))
    _scheduler.start()
    log.info(
        "资讯调度启动：晨间 %s/%s；下午 %s/%s；晚间 %s；总结 %s/%s%s%s %s",
        s.news_cron, s.news_retry_cron, s.news_afternoon_cron,
        s.news_afternoon_retry_cron, s.news_evening_cron or "关闭",
        s.news_summary_cron if s.news_summary_enabled else "关闭",
        s.news_summary_retry_cron if s.news_summary_enabled else "关闭",
        ("（看门狗 09:00-21:00 每 10 分钟）"
         if s.news_summary_enabled
         and getattr(s, "news_summary_watchdog_enabled", True) else ""),
        ("（时间线看门狗 09:00-21:00 每 10 分钟）"
         if s.news_summary_enabled else ""), TZ)
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def apply_schedule() -> dict:
    """设置热应用：禁用→stop；启用→重建/增删/重排 job（运行中任务不受影响）。"""
    global _scheduler
    s = get_settings()
    if not s.news_enabled:
        stop_scheduler()
        return {"scheduler_running": False, "next_run": None,
                "retry_next_run": None}
    if _scheduler is None:
        start_scheduler()
    else:
        specs = {spec["id"]: spec for spec in _job_specs(s)}
        for job in list(_scheduler.get_jobs()):
            if job.id not in specs:
                try:
                    _scheduler.remove_job(job.id)
                except Exception:
                    log.warning("移除资讯 job %s 失败", job.id, exc_info=True)
        for job_id, spec in specs.items():
            try:
                if _scheduler.get_job(job_id) is not None:
                    _scheduler.reschedule_job(job_id, trigger=spec["trigger"])
                else:
                    _scheduler.add_job(spec["func"], spec["trigger"],
                                       id=job_id, **_JOB_KWARGS)
            except Exception:
                log.warning("应用资讯 job %s 失败", job_id, exc_info=True)
    times = next_run_times(settings=s) if s.news_enabled else {
        "next_run": None, "retry_next_run": None}
    return {"scheduler_running": _scheduler is not None, **times}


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
    watchdog_next = summary_watchdog_next_run(now, s)
    timeline_next = timeline_watchdog_next_run(now, s)
    morning_preview = _next(s.news_cron, now, 3) if s.news_enabled else []
    afternoon_preview = _next(s.news_afternoon_cron, now, 3) if s.news_enabled else []
    summary_preview = _next(s.news_summary_cron, now, 3) \
        if s.news_enabled and s.news_summary_enabled else []
    enabled = s.news_enabled

    def _pick(job_id: str, fallback: str | None) -> str | None:
        if not enabled:
            return None
        return jobs.get(job_id) or fallback

    return {
        "enabled": enabled,
        "cron": s.news_cron,
        "retry_cron": s.news_retry_cron,
        "afternoon_cron": s.news_afternoon_cron,
        "afternoon_retry_cron": s.news_afternoon_retry_cron,
        "evening_cron": s.news_evening_cron,
        "summary_enabled": s.news_summary_enabled,
        "summary_cron": s.news_summary_cron,
        "summary_retry_cron": s.news_summary_retry_cron,
        "summary_watchdog_enabled": bool(
            getattr(s, "news_summary_watchdog_enabled", True)),
        "scheduler_running": _scheduler is not None,
        "running": news_sync.is_running(),
        "summary_running": news_brief.is_running(),
        "timeline_running": news_timeline.is_running(),
        "active": news_sync.active_run(),
        "next_run": _pick("news_daily", times["next_run"]),
        "retry_next_run": _pick("news_retry", times["retry_next_run"]),
        "afternoon_next_run": _pick("news_afternoon", times["afternoon_next_run"]),
        "afternoon_retry_next_run": _pick(
            "news_afternoon_retry", times["afternoon_retry_next_run"]),
        "evening_next_run": _pick("news_evening", times["evening_next_run"]),
        "summary_next_run": _pick("news_summary", times["summary_next_run"]),
        "summary_retry_next_run": _pick(
            "news_summary_retry", times["summary_retry_next_run"]),
        "summary_watchdog_next_run": _pick(
            "news_summary_watchdog", watchdog_next),
        "timeline_watchdog_next_run": _pick(
            "news_timeline_watchdog", timeline_next),
        "next_runs": morning_preview,
        "afternoon_next_runs": afternoon_preview,
        "summary_next_runs": summary_preview,
        "last_run": store.last_run(),
        "last_success_at": store.last_usable_finished_at(),
    }
