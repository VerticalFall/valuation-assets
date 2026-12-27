# -*- coding: utf-8 -*-
"""宏观刷新编排：晨间调度 + 手动刷新 + 韭菜/红利 post-run hooks + 启动补跑。

挂接
1. 晨间（macro/scheduler.py）：周二至周六 06:40 主跑，08:30 失败/落后重试一次；
2. 15:05 韭菜 pipeline 成功结束后 → on_leek_run_finished（异步，失败隔离）；
3. 19:30 红利刷新 post-run hook → on_dividend_refresh_finished（同步兜底）；
4. 启动补跑：周二至周六 07:00 后当天无成功 run 即补；其余时间仅缺失数据/事件才补；
5. 手动：POST /api/macro/refresh。

原则
- 单运行锁（进程锁 + DB running 台账）；GET 只读 DB，不触网；
- 单源失败保留旧值并继续其他源；整体失败不影响既有数据；
- 商品当日未收盘行在 fetch 层丢弃；不写 0、不插值。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from . import fetch as fetch_mod
from . import store

log = logging.getLogger("valuationos.macro")
TZ = ZoneInfo("Asia/Shanghai")
# 周二至周六 07:00 后、当天无成功 run → 启动补跑（不再用“落后 >4 自然日”）。
CATCH_UP_TIME = dtime(7, 0)
CATCH_UP_WEEKDAYS = (1, 2, 3, 4, 5)  # Mon=0；1=周二 … 5=周六

_run_lock = threading.Lock()
_active: dict | None = None


class RunInProgress(RuntimeError):
    """已有宏观刷新在进行中。"""


def now_iso() -> str:
    return store.now_iso()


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
    try:
        return store.mark_interrupted("后端重启：宏观刷新中断")
    except Exception:
        log.warning("清理宏观刷新中断记录失败", exc_info=True)
        return 0


def _stage(run_id: str, stage: str) -> None:
    try:
        store.update_run(run_id, stage=stage)
    except Exception:
        pass


def _treasury_years() -> list[int]:
    """首次 2021–当前年；增量仅上一年+当前年；历史缺失时自动回补。"""
    current = datetime.now(TZ).year
    all_years = list(range(fetch_mod.TREASURY_YEARS_START, current + 1))
    try:
        rows = store.read_series("us_yield_10y")
    except Exception:
        return all_years
    if not rows:
        return all_years
    first = rows[0]["date"]
    window_start = (datetime.now(TZ).replace(
        year=current - 5).date().isoformat())
    if first > window_start:
        return all_years
    return [current - 1, current]


def _execute(run_id: str, trigger: str) -> dict:
    started = now_iso()
    try:
        store.record_run(run_id, trigger, stage="start", started_at=started)
    except Exception:
        log.warning("macro_refresh_runs 写入失败（开始记录）：%s", run_id,
                    exc_info=True)
    _set_active(run_id, trigger)
    errors: list[dict] = []
    written: dict[str, int] = {}
    years: list[int] = []
    try:
        today = datetime.now(TZ).date().isoformat()

        # 1) 美债（按年；单年失败不阻塞其他年份）
        _stage(run_id, "treasury")
        try:
            years = _treasury_years()
            rows, errs = fetch_mod.treasury_rows(years)
            errors.extend(errs)
            written["treasury"] = store.upsert_assets(rows)
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "treasury_csv",
                           "error": f"{type(exc).__name__}: {exc}"})
            written["treasury"] = 0

        # 2) 美联储事件（失败保留上次事件表）
        _stage(run_id, "fed")
        try:
            events, err = fetch_mod.fetch_fed_events()
            if err:
                errors.append({"source": "federalreserve_openmarket",
                               "error": err})
                written["fed"] = 0
            else:
                written["fed"] = store.upsert_rate_events(events)
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "federalreserve_openmarket",
                           "error": f"{type(exc).__name__}: {exc}"})
            written["fed"] = 0

        # 3) 美股（整段历史，各自失败隔离）
        _stage(run_id, "equities")
        eq_written = 0
        for symbol, series in fetch_mod.US_INDEX_SYMBOLS:
            try:
                values = fetch_mod.fetch_us_index(symbol, drop_today=today)
                if not values:
                    errors.append({"source": "sina_index_us", "symbol": symbol,
                                   "error": "返回空数据"})
                    continue
                eq_written += store.upsert_assets(
                    fetch_mod.series_rows(series, values,
                                          fetched_at=now_iso()))
            except Exception as exc:  # noqa: BLE001
                errors.append({"source": "sina_index_us", "symbol": symbol,
                               "error": f"{type(exc).__name__}: {exc}"})
        written["equities"] = eq_written

        # 4) 商品（XAU/OIL/HG，丢弃北京今天未收盘行）
        _stage(run_id, "commodities")
        cm_written = 0
        for symbol, series in fetch_mod.FOREIGN_SYMBOLS:
            try:
                values = fetch_mod.fetch_foreign_futures(symbol,
                                                         drop_today=today)
                if not values:
                    errors.append({"source": "sina_foreign", "symbol": symbol,
                                   "error": "返回空数据"})
                    continue
                cm_written += store.upsert_assets(
                    fetch_mod.series_rows(series, values,
                                          fetched_at=now_iso()))
            except Exception as exc:  # noqa: BLE001
                errors.append({"source": "sina_foreign", "symbol": symbol,
                               "error": f"{type(exc).__name__}: {exc}"})
        written["commodities"] = cm_written

        # 5) DXY / VIX
        _stage(run_id, "risk")
        risk_written = 0
        try:
            values = fetch_mod.fetch_dxy(drop_today=today)
            if values:
                risk_written += store.upsert_assets(
                    fetch_mod.series_rows("dxy", values,
                                          fetched_at=now_iso()))
            else:
                errors.append({"source": "sina_forex_diniw",
                               "error": "返回空数据"})
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "sina_forex_diniw",
                           "error": f"{type(exc).__name__}: {exc}"})
        try:
            values = fetch_mod.fetch_vix(drop_today=today)
            if values:
                risk_written += store.upsert_assets(
                    fetch_mod.series_rows("vix", values,
                                          fetched_at=now_iso()))
            else:
                errors.append({"source": "cboe_vix_csv",
                               "error": "返回空数据"})
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "cboe_vix_csv",
                           "error": f"{type(exc).__name__}: {exc}"})
        written["risk"] = risk_written

        # 6) 结果
        last_dates = store.last_dates()
        total_written = sum(written.values())
        if total_written == 0:
            # 所有数据源本次均未写入：整体失败；旧数据仍由 GET 读取并标 stale
            status = "failed"
            if not errors:
                errors.append({"source": "all", "error": "未获得任何宏观数据"})
        elif errors:
            status = "degraded"
        else:
            status = "succeeded"
        latest_us = max([d for d in last_dates.values() if d], default=None)
        summary = {
            "written": written,
            "total_written": total_written,
            "last_dates": last_dates,
            "us_last_date": latest_us,
            "event_count": store.count_events(),
            "events_verified_at": store.events_verified_at(),
            "treasury_years": years,
            "errors": errors[:12],
            "trigger": trigger,
        }
        finished = now_iso()
        try:
            summary["duration_s"] = round(
                (datetime.fromisoformat(finished)
                 - datetime.fromisoformat(started)).total_seconds(), 1)
        except Exception:
            summary["duration_s"] = None
        err_text = None
        if errors:
            first = errors[0]
            err_text = f"{first.get('source')}: {first.get('error')}"
        try:
            store.update_run(run_id, status=status, stage="done",
                             finished_at=finished, error=err_text,
                             summary=summary)
        except Exception:
            log.warning("macro_refresh_runs 写入失败（结束记录）：%s", run_id,
                        exc_info=True)
        store.write_state({"run_id": run_id, "trigger": trigger,
                           "status": status, "error": err_text,
                           "finished_at": finished, **summary})
        return {"run_id": run_id, "status": status, "summary": summary,
                "error": err_text}
    except Exception as exc:  # noqa: BLE001 - 不得抛出到 hook/请求线程
        err = f"{type(exc).__name__}: {exc}"
        log.exception("宏观刷新失败：%s", run_id)
        try:
            store.update_run(run_id, status="failed", stage="error",
                             finished_at=now_iso(), error=err)
        except Exception:
            pass
        store.write_state({"run_id": run_id, "trigger": trigger,
                           "status": "failed", "error": err,
                           "finished_at": now_iso()})
        return {"run_id": run_id, "status": "failed", "summary": None,
                "error": err}
    finally:
        _clear_active()


def run_now(trigger: str = "manual") -> dict:
    if trigger not in store.TRIGGERS:
        raise ValueError(f"trigger 取值应为 {store.TRIGGERS}")
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有宏观刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        return _execute(run_id, trigger)
    finally:
        _run_lock.release()


def start_run(trigger: str = "manual") -> str:
    if trigger not in store.TRIGGERS:
        raise ValueError(f"trigger 取值应为 {store.TRIGGERS}")
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有宏观刷新在进行中")
    run_id = uuid.uuid4().hex

    def _worker() -> None:
        try:
            _execute(run_id, trigger)
        finally:
            _run_lock.release()

    try:
        threading.Thread(target=_worker, name=f"macro-refresh-{run_id[:8]}",
                         daemon=True).start()
        return run_id
    except Exception:
        _run_lock.release()
        raise


# ---------------------------------------------------------------------------
# 挂接：韭菜 / 红利 / 启动补跑
# ---------------------------------------------------------------------------
def on_leek_run_finished(summary: dict | None) -> dict:
    try:
        summary = summary or {}
        status = summary.get("status")
        if summary.get("mode") == "backfill" or status not in ("succeeded",
                                                               "degraded"):
            return {"status": "skipped", "reason": f"leek_{status or 'unknown'}"}
        if is_running():
            return {"status": "skipped", "reason": "running"}
        run_id = start_run(trigger="leek")
        return {"status": "started", "run_id": run_id}
    except RunInProgress:
        return {"status": "skipped", "reason": "running"}
    except Exception as exc:  # noqa: BLE001 - hook 不得影响韭菜主流程
        log.warning("韭菜完成后触发宏观刷新失败：%s", exc, exc_info=True)
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def on_dividend_refresh_finished(result: dict | None) -> dict:
    try:
        if is_running():
            return {"status": "skipped", "reason": "running"}
        outcome = run_now(trigger="dividend")
        summary = outcome.get("summary") or {}
        return {"status": outcome.get("status"),
                "us_last_date": summary.get("us_last_date"),
                "written": summary.get("written"),
                "error": outcome.get("error")}
    except RunInProgress:
        log.info("宏观刷新已在进行中，红利刷新后跳过本次兜底")
        return {"status": "skipped", "reason": "running"}
    except Exception as exc:  # noqa: BLE001 - hook 不得影响红利刷新结果
        log.exception("红利刷新后宏观兜底失败")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def catch_up_decision(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    try:
        if store.count_assets() == 0:
            return {"run": True, "reason": "no_data"}
        last_dates = store.last_dates()
    except Exception:
        return {"run": False, "reason": "db_unavailable"}
    dates = [d for d in last_dates.values() if d]
    if not dates:
        return {"run": True, "reason": "no_data"}
    latest = max(dates)
    today = now.date().isoformat()
    # 周二至周六 07:00 后：当天没有成功 run 就补跑（含 06:40 失败/进程未运行）。
    in_morning_window = (now.weekday() in CATCH_UP_WEEKDAYS
                         and now.time() >= CATCH_UP_TIME)
    if in_morning_window:
        if store.successful_run_on(today):
            return {"run": False, "reason": "already_current", "last_date": latest}
        return {"run": True, "reason": "morning_missing", "last_date": latest}
    # 非晨间窗口：仅缺失数据/缺失事件时兜底；不因“落后若干自然日”反复补跑。
    if store.count_events() == 0:
        return {"run": True, "reason": "no_events"}
    return {"run": False, "reason": "already_current", "last_date": latest}


def catch_up() -> None:
    try:
        decision = catch_up_decision()
        if not decision.get("run"):
            log.info("宏观启动补跑跳过：%s", decision.get("reason"))
            return
        log.info("宏观启动补跑：%s", decision)
        run_now(trigger="catch_up")
    except RunInProgress:
        log.info("宏观刷新已在进行中，启动补跑跳过")
    except Exception:
        log.exception("宏观启动补跑失败")


def start_catch_up_thread() -> None:
    threading.Thread(target=catch_up, name="macro-catch-up", daemon=True).start()


# ---------------------------------------------------------------------------
# 只读状态
# ---------------------------------------------------------------------------
def status() -> dict:
    last = store.latest_finished_run()
    last_success = store.latest_success_run()
    runs = [store.run_payload(r) for r in store.list_runs(10)]
    try:
        last_dates = store.last_dates()
    except Exception:
        last_dates = {}
    try:
        event_count = store.count_events()
    except Exception:
        event_count = None
    try:
        from . import scheduler as scheduler_mod
        sched = scheduler_mod.scheduler_status()
    except Exception:
        log.warning("宏观调度状态读取失败", exc_info=True)
        sched = {"running": False, "next": None, "next_retry": None,
                 "morning_cron": "40 6 * * 2-6",
                 "retry_cron": "30 8 * * 2-6"}
    summary = (last or {}).get("summary") or {}
    return {
        "running": is_running(),
        "active_run": current_run(),
        "last_run": store.run_payload(last),
        "last_success": store.run_payload(last_success),
        "runs": runs,
        "next": sched.get("next"),
        "next_retry": sched.get("next_retry"),
        "next_runs": sched.get("next_runs"),
        "retry_next_runs": sched.get("retry_next_runs"),
        "scheduler": sched,
        "last_dates": last_dates,
        "errors": (summary.get("errors") or [])[:12],
        "event_count": event_count,
        "note": ("晨间 06:40（周二–周六，美东收盘后）自动刷新，08:30 失败/落后"
                 "重试一次；另随 15:05 韭菜成功后 / 19:30 红利刷新兜底 / "
                 "启动补跑 / 手动触发"),
    }
