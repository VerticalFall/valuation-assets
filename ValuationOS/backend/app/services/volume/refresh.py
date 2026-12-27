# -*- coding: utf-8 -*-
"""两市量能刷新编排：首次 5 年回补 / 日常最近 60 天 / 启动补跑 / 手动刷新。

挂接（不新增独立调度器/设置卡）
1. 15:05 韭菜早版 pipeline 成功结束后 → on_leek_run_finished（异步，失败不影响韭菜）；
   **收盘缺失补试（M3）**：结果 last_date < 应有数据日（如 15:05 缺上证成交额）时，
   当日 17:30 自动补试一次（进程内 Timer；重启后由启动补跑兜底）；
2. 19:30 红利刷新 post-run hook → on_dividend_refresh_finished（兜底，失败隔离）；
3. 启动补跑：main.lifespan 启动后台线程；最近应有数据日缺失才补；
4. 手动：POST /api/volume/refresh。

原则
- 同一时间只允许一个运行（进程锁 + DB running 记录）；
- 抓取/写入失败保留旧数据，绝不写 0；状态记 degraded/failed 并标注 stale；
- GET 只读本地 DB，不触网。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from . import fetch as fetch_mod
from . import store

log = logging.getLogger("valuationos.volume")
TZ = ZoneInfo("Asia/Shanghai")

TRIGGERS = ("auto", "manual", "catch_up")
CLOSE_RETRY_TIME = dtime(17, 30)   # 收盘缺失补试一次（不新增独立任务/设置卡）

_run_lock = threading.Lock()
_active: dict | None = None
_close_retry_day: str | None = None   # 当日已安排补试（YYYY-MM-DD，进程内去重）
_close_retry_at: datetime | None = None


def reset_close_retry_state() -> None:
    """测试辅助：清空进程内 17:30 补试状态。"""
    global _close_retry_day, _close_retry_at
    _close_retry_day = None
    _close_retry_at = None


class RunInProgress(RuntimeError):
    """已有量能刷新在进行中。"""


def now_iso() -> str:
    return store.now_iso()


# ---------------------------------------------------------------------------
# 运行状态（进程内 + DB 记录）
# ---------------------------------------------------------------------------
def is_running() -> bool:
    return _active is not None


def current_run() -> dict | None:
    return dict(_active) if _active else None


def _set_active(run_id: str, trigger: str) -> None:
    global _active
    _active = {"id": run_id, "trigger": trigger, "status": "running",
               "started_at": now_iso()}


def _clear_active() -> None:
    global _active
    _active = None


def mark_interrupted() -> int:
    """服务启动时清理残留 running 记录（不删除历史）。"""
    try:
        return store.mark_interrupted("后端重启：量能刷新中断")
    except Exception:
        log.warning("清理量能刷新中断记录失败", exc_info=True)
        return 0


# ---------------------------------------------------------------------------
# 运行
# ---------------------------------------------------------------------------
def _choose_mode(preferred: str) -> str:
    if preferred == "full":
        return "full"
    try:
        if store.count_daily() == 0:
            return "full"
    except Exception:
        pass
    return "recent"


def _join_errors(errors: list[dict]) -> str:
    parts = []
    for e in (errors or [])[:6]:
        parts.append(f"{e.get('source')}:{e.get('symbol')} {e.get('error')}")
    return "；".join(parts)


def _run_margin_stage(mode: str) -> dict:
    """融资余额阶段（失败隔离）：并入量能刷新，不新增独立调度器。

    测试通过 conftest 默认打桩，避免离线用例触网。
    """
    try:
        from ..margin import fetch as margin_fetch

        return margin_fetch.refresh_margin(mode=mode)
    except Exception as exc:  # noqa: BLE001 - 融资失败不得影响量能主流程
        log.exception("融资余额阶段失败（保留旧值）")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}",
                "errors": [{"source": "margin",
                            "error": f"{type(exc).__name__}: {exc}"}]}


def _execute(run_id: str, trigger: str, mode: str = "auto") -> dict:
    started = now_iso()
    try:
        store.record_run(run_id, trigger, stage="start", started_at=started)
    except Exception:
        log.warning("volume_refresh_runs 写入失败（开始记录）：%s", run_id, exc_info=True)
    _set_active(run_id, trigger)
    try:
        effective_mode = _choose_mode(mode)
        today = datetime.now(TZ).date()
        if effective_mode == "full":
            range_start = fetch_mod.BACKFILL_START
        else:
            range_start = (today - timedelta(
                days=fetch_mod.RECENT_LOOKBACK_DAYS)).isoformat()
        range_end = today.isoformat()

        try:
            store.update_run(run_id, stage="fetch")
        except Exception:
            pass
        fetched = fetch_mod.fetch_range(range_start, range_end)
        rows = fetched.get("rows") or []
        errors = fetched.get("errors") or []

        try:
            store.update_run(run_id, stage="store")
        except Exception:
            pass
        written = store.upsert_daily(rows)

        # 融资余额阶段（fetch margin → store margin；失败隔离，失败保留旧值）
        try:
            store.update_run(run_id, stage="margin")
        except Exception:
            pass
        margin = _run_margin_stage(effective_mode)

        latest = store.latest_daily()
        expected = store.expected_data_day()
        expected_date = expected.get("date")
        stale = bool(expected_date and latest and latest["date"] < expected_date)

        if not rows:
            status = "failed"
            err = _join_errors(errors) or "未获得任何双边完整成交额数据"
        elif errors or stale:
            status = "degraded"
            err = _join_errors(errors) or None
        else:
            status = "succeeded"
            err = None

        summary = {
            "mode": effective_mode,
            "range_start": range_start,
            "range_end": range_end,
            "source": fetched.get("source"),
            "sh_dates": fetched.get("sh_dates"),
            "sz_dates": fetched.get("sz_dates"),
            "paired": fetched.get("paired"),
            "written_rows": written,
            "last_date": latest["date"] if latest else None,
            "expected_date": expected_date,
            "stale": stale,
            "missing_recent": store.missing_recent(60),
            "errors": errors[:10],
            "em": fetched.get("em"),
            "margin": margin,
            "fetched_at": fetched.get("fetched_at"),
            "trigger": trigger,
        }
        finished = now_iso()
        try:
            summary["duration_s"] = round(
                (datetime.fromisoformat(finished)
                 - datetime.fromisoformat(started)).total_seconds(), 1)
        except Exception:
            summary["duration_s"] = None
        try:
            store.update_run(run_id, status=status, stage="done",
                             finished_at=finished, error=err, summary=summary)
        except Exception:
            log.warning("volume_refresh_runs 写入失败（结束记录）：%s", run_id,
                        exc_info=True)
        store.write_state({"run_id": run_id, "trigger": trigger,
                           "status": status, "error": err,
                           "finished_at": finished, **summary})
        outcome = {"run_id": run_id, "status": status, "summary": summary,
                   "error": err}
        try:
            maybe_schedule_close_retry(outcome)
        except Exception:
            log.warning("安排量能 17:30 补试失败（不影响本次刷新）", exc_info=True)
        return outcome
    except Exception as exc:  # noqa: BLE001 - 刷新失败不得抛出到 hook/请求线程
        err = f"{type(exc).__name__}: {exc}"
        log.exception("量能刷新失败：%s", run_id)
        try:
            store.update_run(run_id, status="failed", stage="error",
                             finished_at=now_iso(), error=err)
        except Exception:
            pass
        store.write_state({"run_id": run_id, "trigger": trigger,
                           "status": "failed", "error": err,
                           "finished_at": now_iso()})
        # 硬异常同样视为“收盘数据缺失”：15:05/补跑触发时安排 17:30 补试一次
        try:
            expected = store.expected_data_day().get("date")
            latest = store.latest_daily()
            maybe_schedule_close_retry({
                "status": "failed",
                "summary": {"trigger": trigger, "stale": True,
                            "expected_date": expected,
                            "last_date": latest["date"] if latest else None},
            })
        except Exception:
            log.warning("安排量能 17:30 补试失败（硬异常路径）", exc_info=True)
        return {"run_id": run_id, "status": "failed", "summary": None,
                "error": err}
    finally:
        _clear_active()


# ---------------------------------------------------------------------------
# 收盘缺失补试（M3）：15:05 后若 latest < 应有数据日 → 当日 17:30 补试一次
# ---------------------------------------------------------------------------
def _default_schedule(delay_s: float, fn) -> None:
    timer = threading.Timer(delay_s, fn)
    timer.daemon = True
    timer.start()


def maybe_schedule_close_retry(result: dict | None, *, now: datetime | None = None,
                               schedule=None) -> bool:
    """15:05/15:10 收盘数据缺失 → 17:30 补试一次（进程内去重）。

    - 仅 auto/catch_up 触发（手动刷新不自动排重试）；
    - 仅工作日、当前早于 17:30、当日尚未安排过；
    - 判定缺失：status=degraded/failed，或 summary.stale，或 last_date < expected_date；
    - 已成功且无缺失 → 不安排（质量达标即停）。重启丢失由启动补跑兜底。
    """
    global _close_retry_day, _close_retry_at
    now = now or datetime.now(TZ)
    if now.weekday() >= 5 or now.time() >= CLOSE_RETRY_TIME:
        return False
    result = result or {}
    summary = result.get("summary") or {}
    trigger = summary.get("trigger")
    if trigger not in ("auto", "catch_up"):
        return False
    status = result.get("status")
    expected = summary.get("expected_date")
    last = summary.get("last_date")
    missing = bool(expected and (not last or str(last) < str(expected)))
    if status == "succeeded" and not summary.get("stale") and not missing:
        return False
    day = now.date().isoformat()
    if _close_retry_day == day:
        return False
    _close_retry_day = day
    fire_at = datetime.combine(now.date(), CLOSE_RETRY_TIME, tzinfo=TZ)
    _close_retry_at = fire_at

    def _fire() -> None:
        global _close_retry_at
        try:
            decision = catch_up_decision()
            if not decision.get("run"):
                log.info("量能 17:30 补试跳过：%s", decision.get("reason"))
                return
            log.info("量能 17:30 补试：last=%s expected=%s",
                     decision.get("last_date"), decision.get("expected_date"))
            run_now(trigger="auto", mode="recent")
        except RunInProgress:
            log.info("量能刷新已在进行中，17:30 补试跳过")
        except Exception:
            log.exception("量能 17:30 补试失败")
        finally:
            _close_retry_at = None

    delay_s = max(0.0, (fire_at - now).total_seconds())
    (schedule or _default_schedule)(delay_s, _fire)
    log.info("量能收盘数据缺失，已安排 17:30 补试一次（last=%s expected=%s）",
             last, expected)
    return True


def run_now(trigger: str = "manual", mode: str = "auto") -> dict:
    """同步运行（hook/CLI/测试）；已有运行 → RunInProgress。"""
    if trigger not in TRIGGERS:
        raise ValueError(f"trigger 取值应为 {TRIGGERS}")
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有量能刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        return _execute(run_id, trigger, mode)
    finally:
        _run_lock.release()


def start_run(trigger: str = "manual", mode: str = "auto") -> str:
    """异步启动（POST /api/volume/refresh、韭菜后置）；已有运行 → RunInProgress。"""
    if trigger not in TRIGGERS:
        raise ValueError(f"trigger 取值应为 {TRIGGERS}")
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有量能刷新在进行中")
    run_id = uuid.uuid4().hex

    def _worker() -> None:
        try:
            _execute(run_id, trigger, mode)
        finally:
            _run_lock.release()

    try:
        threading.Thread(target=_worker, name=f"volume-refresh-{run_id[:8]}",
                         daemon=True).start()
        return run_id
    except Exception:
        _run_lock.release()
        raise


# ---------------------------------------------------------------------------
# 挂接：韭菜 / 红利 / 启动补跑
# ---------------------------------------------------------------------------
def on_leek_run_finished(summary: dict | None) -> dict:
    """15:05 韭菜早版成功后触发最近 60 天增量刷新（异步；失败不影响韭菜）。

    只对正常完成（succeeded/degraded）的韭菜运行触发；回补(backfill)模式不触发。
    若 15:05 收盘数据仍缺失，_execute 会安排当日 17:30 补试一次。
    """
    try:
        summary = summary or {}
        status = summary.get("status")
        if summary.get("mode") == "backfill" or status not in ("succeeded", "degraded"):
            return {"status": "skipped", "reason": f"leek_{status or 'unknown'}"}
        if is_running():
            return {"status": "skipped", "reason": "running"}
        run_id = start_run(trigger="auto", mode="recent")
        return {"status": "started", "run_id": run_id}
    except RunInProgress:
        return {"status": "skipped", "reason": "running"}
    except Exception as exc:  # noqa: BLE001 - hook 不得影响韭菜主流程
        log.warning("韭菜完成后触发量能刷新失败：%s", exc, exc_info=True)
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def on_dividend_refresh_finished(result: dict | None) -> dict:
    """19:30 红利刷新 post-run hook 兜底（同步；失败隔离，不影响红利 run）。"""
    try:
        if is_running():
            return {"status": "skipped", "reason": "running"}
        outcome = run_now(trigger="auto", mode="recent")
        summary = outcome.get("summary") or {}
        return {"status": outcome.get("status"),
                "last_date": summary.get("last_date"),
                "written_rows": summary.get("written_rows"),
                "error": outcome.get("error")}
    except RunInProgress:
        log.info("量能刷新已在进行中，红利刷新后跳过本次兜底")
        return {"status": "skipped", "reason": "running"}
    except Exception as exc:  # noqa: BLE001 - hook 不得影响红利刷新结果
        log.exception("红利刷新后量能兜底失败")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def catch_up_decision(now: datetime | None = None) -> dict:
    """启动补跑决策（只读）：空库 → 全量回补；最近应有数据日缺失 → 增量。"""
    now = now or datetime.now(TZ)
    try:
        total = store.count_daily()
    except Exception:
        return {"run": False, "reason": "db_unavailable", "mode": None}
    if total == 0:
        return {"run": True, "reason": "no_data", "mode": "full"}
    expected = store.expected_data_day(now)
    exp = expected.get("date")
    latest = store.latest_daily()
    if not exp or not latest:
        return {"run": False, "reason": "no_expected_or_latest", "mode": None}
    if latest["date"] >= exp:
        return {"run": False, "reason": "already_current", "mode": None}
    return {"run": True, "reason": "missing_recent", "mode": "recent",
            "expected_date": exp, "last_date": latest["date"]}


def catch_up() -> None:
    """启动补跑：空库回补 5 年；最近应有数据日缺失则抓最近 60 天。"""
    try:
        decision = catch_up_decision()
        if not decision.get("run"):
            log.info("量能启动补跑跳过：%s", decision.get("reason"))
            return
        log.info("量能启动补跑：%s（mode=%s，last=%s expected=%s）",
                 decision.get("reason"), decision.get("mode"),
                 decision.get("last_date"), decision.get("expected_date"))
        run_now(trigger="catch_up", mode=decision.get("mode") or "auto")
    except RunInProgress:
        log.info("量能刷新已在进行中，启动补跑跳过")
    except Exception:
        log.exception("量能启动补跑失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="volume-catch-up", daemon=True).start()


# ---------------------------------------------------------------------------
# 只读状态
# ---------------------------------------------------------------------------
def status() -> dict:
    last = store.latest_finished_run()
    runs = [store.run_payload(r) for r in store.list_runs(10)]
    latest = None
    try:
        latest = store.latest_daily()
    except Exception:
        pass
    return {
        "running": is_running(),
        "active_run": current_run(),
        "last_run": store.run_payload(last),
        "runs": runs,
        "next": None,
        "scheduler": None,
        "close_retry_at": (_close_retry_at.isoformat(timespec="seconds")
                           if _close_retry_at else None),
        "close_retry_time": CLOSE_RETRY_TIME.strftime("%H:%M"),
        "last_date": latest["date"] if latest else None,
        "row_count": store.count_daily() if latest else 0,
        "note": ("随 15:05 韭菜成功后 / 19:30 红利刷新兜底 / 启动补跑 / 手动触发；"
                 "15:05 后收盘缺失时当日 17:30 补试一次；不新增独立调度器或设置卡"),
    }
