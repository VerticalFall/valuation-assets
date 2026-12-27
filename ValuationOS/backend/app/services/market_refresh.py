# -*- coding: utf-8 -*-
"""市场温度刷新编排：分阶段收盘刷新 + 官方估值同日闸门。

入口（2026-12-11 排期）
1. **15:35 收盘点位快照**（market_scheduler）：腾讯/新浪沪深300 日线，严格校验
   日期=当日、本地时钟≥15:00；只写 ``market/close.json``（close/close_as_of/
   close_source），**绝不**用 T-1 PE/10Y 重算当日温度；
2. **18:40 官方估值尝试**：中证 CSIndex 000300 官方日线/PE + 东财中国 10Y；
   只有官方估值日与收盘快照日同日时才重算五因子温度，否则保留旧温度并标 pending；
3. 红利刷新完成后顺序执行（post-run hook，19:30/20:30 兜底；main.lifespan 注册）；
4. 手动入口：POST /api/market/refresh（202/409）；启动补跑在 market_scheduler。

原则：所有入口共用单运行锁；失败保留上一快照（GET 读旧快照并标 stale），绝不写 0；
10Y 国债失败沿用上一快照值并标 stale，其余因子照常更新；公式/权重不改。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import dividend_store
from . import market_quote
from . import market_store as store
from . import market_temp as temp_mod

log = logging.getLogger("valuationos.market")
TZ = ZoneInfo("Asia/Shanghai")

AUTO_DIVIDEND_CODES = ["000922", "H30269", "930955"]

_run_lock = threading.Lock()
_active: dict | None = None


class RunInProgress(RuntimeError):
    """已有市场温度刷新在进行中。"""


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def is_running() -> bool:
    return _active is not None


def current_run() -> dict | None:
    return dict(_active) if _active else None


def _set_active(trigger: str, run_id: str) -> None:
    global _active
    _active = {"id": run_id, "trigger": trigger, "status": "running",
               "started_at": now_iso()}


def _clear_active() -> None:
    global _active
    _active = None


def mark_interrupted() -> int:
    """服务启动时清理残留 running 记录（不删除历史）。"""
    try:
        return store.mark_interrupted("后端重启：市场温度刷新中断", now_iso())
    except Exception:
        log.warning("清理市场温度中断运行记录失败", exc_info=True)
        return 0


def _fetch_dividend_snapshots() -> dict:
    snaps = {}
    for code in AUTO_DIVIDEND_CODES:
        try:
            snaps[code] = dividend_store.latest_snapshot(code)
        except Exception:
            log.warning("读取红利快照失败：%s", code, exc_info=True)
            snaps[code] = None
    return snaps


def _fetch_national_team_summary() -> dict | None:
    """只读本地国家队摘要（用于四大风向标；失败返回 None，不触网）。"""
    try:
        from .national_team import payload as nt_payload

        return nt_payload.latest_summary()
    except Exception:
        log.warning("读取国家队摘要失败（风向标灰显）", exc_info=True)
        return None


def _refresh(run_id: str, trigger: str,
             rows_override: list[dict] | None = None) -> dict:
    started = now_iso()
    store.record_run({"id": run_id, "trigger": trigger, "status": "running",
                      "started_at": started})
    _set_active(trigger, run_id)
    try:
        prev = store.load_snapshot()

        if rows_override is not None:
            rows = list(rows_override)
        else:
            hs_df = temp_mod._retry(temp_mod.fetch_hs300_daily, label="沪深300 日线")
            rows = temp_mod.parse_hs300_daily(hs_df)
        if not rows:
            raise ValueError("沪深300 日线为空")
        if rows[-1].get("close") is None:
            raise ValueError("沪深300 最新收盘缺失")
        if prev and prev.get("as_of") and rows[-1]["date"] < prev["as_of"]:
            raise ValueError(
                f"上游数据日 {rows[-1]['date']} 早于现有快照 {prev['as_of']}，拒绝回退"
            )
        temp_mod._sleep()

        bond = None
        bond_error = None
        try:
            bond_df = temp_mod._retry(temp_mod.fetch_bond_yield, label="10Y 国债")
            bond = temp_mod.parse_bond_yield(bond_df)
            if bond is None:
                raise ValueError("10Y 中国国债收益率为空")
        except Exception as exc:  # noqa: BLE001 - 国债失败降级，不阻断五因子
            bond_error = f"{type(exc).__name__}: {exc}"
            log.warning("10Y 国债刷新失败（沿用上一快照）：%s", bond_error)
            prev_bond = (prev or {}).get("bond") or {}
            if prev_bond.get("value") is not None:
                bond = {
                    "value": prev_bond.get("value"),
                    "date": prev_bond.get("date"),
                    "stale": True,
                    "source": prev_bond.get("source") or temp_mod.BOND_SOURCE,
                    "note": f"本次未取得新值（{bond_error}），沿用上一快照",
                }
            else:
                bond = {"value": None, "date": None, "stale": True,
                        "source": temp_mod.BOND_SOURCE,
                        "note": f"未取得 10Y 国债收益率（{bond_error}）"}

        prev_bond_date = ((prev or {}).get("bond") or {}).get("date")
        if bond and not bond.get("stale") and prev_bond_date and bond.get("date"):
            if bond["date"] < prev_bond_date:
                prev_bond = (prev or {}).get("bond") or {}
                if prev_bond.get("value") is not None:
                    bond = {
                        "value": prev_bond.get("value"),
                        "date": prev_bond.get("date"),
                        "stale": False,
                        "source": prev_bond.get("source") or temp_mod.BOND_SOURCE,
                        "note": f"上游国债未更新（{bond['date']} < {prev_bond_date}），"
                                "沿用上一快照",
                    }

        snapshot = temp_mod.build_snapshot(
            rows,
            bond=bond,
            dividend_snapshots=_fetch_dividend_snapshots(),
            national_team=_fetch_national_team_summary(),
            updated_at=now_iso(),
        )
        store.save_snapshot(snapshot)

        status = "degraded" if bond_error else "succeeded"
        summary = {
            "as_of": snapshot.get("as_of"),
            "temp": snapshot.get("temp"),
            "factors": snapshot.get("factors"),
            "bond_yield": snapshot.get("bond_yield"),
            "bond_date": (snapshot.get("bond") or {}).get("date"),
            "bond_stale": (snapshot.get("bond") or {}).get("stale"),
            "series_points": len(snapshot.get("series") or []),
        }
        if bond_error:
            summary["bond_error"] = bond_error
        store.update_run(run_id, status=status, finished_at=now_iso(),
                         summary=summary, error=bond_error)
        return {"run_id": run_id, "status": status, "summary": summary,
                "error": bond_error}
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        log.exception("市场温度刷新失败：%s", run_id)
        try:
            store.update_run(run_id, status="failed", finished_at=now_iso(),
                             error=err)
        except Exception:
            pass
        return {"run_id": run_id, "status": "failed", "summary": None,
                "error": err}
    finally:
        _clear_active()


def run_now(trigger: str = "manual") -> dict:
    """同步运行（调度/红利 post-run hook/测试）；已有运行 → RunInProgress。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有市场温度刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        return _refresh(run_id, trigger)
    finally:
        _run_lock.release()


def start_run(trigger: str = "manual") -> str:
    """异步启动（POST /api/market/refresh）；已有运行 → RunInProgress。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有市场温度刷新在进行中")
    run_id = uuid.uuid4().hex

    def _worker() -> None:
        try:
            _refresh(run_id, trigger)
        finally:
            _run_lock.release()

    try:
        threading.Thread(target=_worker, name=f"market-refresh-{run_id[:8]}",
                         daemon=True).start()
        return run_id
    except Exception:
        _run_lock.release()
        raise


# ---------------------------------------------------------------------------
# 15:35 收盘点位快照（只写 close.json，不重算温度）
# ---------------------------------------------------------------------------
def run_close_snapshot_now(trigger: str = "auto",
                           now: datetime | None = None) -> dict:
    """拉取并校验当日沪深300收盘点位；只写 close.json，失败保留旧快照。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有市场温度刷新在进行中")
    run_id = uuid.uuid4().hex
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    try:
        prev = store.load_close_snapshot()
        if prev and prev.get("close_as_of") == today:
            store.record_run({"id": run_id, "trigger": trigger,
                              "status": "skipped", "started_at": now_iso(),
                              "finished_at": now_iso(),
                              "summary": {"reason": "already_current",
                                          "close_as_of": today}})
            return {"run_id": run_id, "status": "skipped",
                    "summary": {"reason": "already_current",
                                "close_as_of": today}, "error": None}
        started = now_iso()
        store.record_run({"id": run_id, "trigger": trigger, "status": "running",
                          "started_at": started})
        _set_active(trigger, run_id)
        try:
            snap = market_quote.fetch_close_snapshot(now)
            payload = {
                **snap,
                "validated_at": now_iso(),
                "validated_rules": {
                    "date_is_today": True,
                    "local_time_after_15_00": True,
                },
            }
            store.save_close_snapshot(payload)
            summary = {
                "close": payload.get("close"),
                "close_as_of": payload.get("close_as_of"),
                "close_source": payload.get("close_source"),
            }
            store.update_run(run_id, status="succeeded", finished_at=now_iso(),
                             summary=summary)
            return {"run_id": run_id, "status": "succeeded",
                    "summary": summary, "error": None}
        except Exception as exc:  # noqa: BLE001 - 保留旧点位，不写 T-1 冒充当日
            err = f"{type(exc).__name__}: {exc}"
            log.warning("收盘点位快照失败（保留旧快照）：%s", err)
            store.update_run(run_id, status="failed", finished_at=now_iso(),
                             error=err)
            return {"run_id": run_id, "status": "failed", "summary": None,
                    "error": err}
        finally:
            _clear_active()
    finally:
        _run_lock.release()


# ---------------------------------------------------------------------------
# 18:40 官方估值尝试（同日闸门：官方估值日 == 收盘快照日才重算温度）
# ---------------------------------------------------------------------------
def _record_short_run(run_id: str, trigger: str, status: str, *,
                      summary: dict | None = None, error: str | None = None) -> dict:
    ts = now_iso()
    store.record_run({"id": run_id, "trigger": trigger, "status": status,
                      "started_at": ts, "finished_at": ts,
                      "summary": summary, "error": error})
    return {"run_id": run_id, "status": status, "summary": summary,
            "error": error}


def _ensure_close_from_official(latest: dict | None, now: datetime) -> None:
    """官方日线成功后：若当日尚无收盘点位快照，用官方收盘补齐（同源同日）。"""
    if not latest or not latest.get("date") or latest.get("close") is None:
        return
    today = now.date().isoformat()
    if latest["date"] != today:
        return
    close = store.load_close_snapshot()
    if close and str(close.get("close_as_of") or "") >= today:
        return
    try:
        store.save_close_snapshot({
            "close": latest["close"],
            "close_as_of": latest["date"],
            "close_source": store.OFFICIAL_CLOSE_SOURCE,
            "fetched_at": now_iso(),
            "validated_at": now_iso(),
            "validated_rules": {"official_same_day_valuation": True},
        })
    except Exception:
        log.warning("用官方收盘补齐 close.json 失败（不影响温度快照）",
                    exc_info=True)


def run_official_attempt_now(trigger: str = "auto",
                             now: datetime | None = None) -> dict:
    """18:40 官方估值尝试：CSIndex 000300 官方日线/PE + 同日闸门。

    - 只有官方日线的日期与已验证收盘快照日一致（且为当日）才重算五因子；
    - 官方未发布 / 日期不一致 → 记录 pending，保留旧温度，绝不混用 T-1 PE；
    - 已有当日温度快照 → skipped（单运行锁 + 同日闸门，无新数据不覆盖）。
    """
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有市场温度刷新在进行中")
    run_id = uuid.uuid4().hex
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    try:
        prev = store.load_snapshot()
        valuation_as_of = (prev or {}).get("as_of")
        if valuation_as_of and str(valuation_as_of) >= today:
            return _record_short_run(
                run_id, trigger, "skipped",
                summary={"reason": "already_current",
                         "valuation_as_of": valuation_as_of})

        try:
            hs_df = temp_mod._retry(temp_mod.fetch_hs300_daily,
                                    label="沪深300 官方日线")
            rows = temp_mod.parse_hs300_daily(hs_df)
        except Exception as exc:  # noqa: BLE001 - 上游失败保留旧温度
            err = f"{type(exc).__name__}: {exc}"
            log.warning("官方估值尝试失败（保留旧温度）：%s", err)
            return _record_short_run(run_id, trigger, "failed", error=err)
        if not rows:
            return _record_short_run(run_id, trigger, "failed",
                                     error="沪深300 官方日线为空")
        latest = rows[-1]
        official_date = latest.get("date")
        close_snap = store.load_close_snapshot()
        close_date = (close_snap or {}).get("close_as_of")
        trading_today = store.is_trading_day_cached(now.date())

        reasons: list[str] = []
        if close_date and official_date != close_date:
            reasons.append(
                f"官方估值日 {official_date} 与收盘快照日 {close_date} 不一致")
        if trading_today and official_date != today:
            reasons.append(f"官方日线尚未更新至当日（最新 {official_date}）")
        if reasons:
            note = "；".join(reasons)
            log.info("官方估值尝试：pending（%s），保留旧温度 %s",
                     note, valuation_as_of)
            return _record_short_run(
                run_id, trigger, "pending",
                summary={"reason": "official_not_same_day",
                         "note": note, "official_date": official_date,
                         "close_as_of": close_date,
                         "valuation_as_of": valuation_as_of})

        # 官方估值日 == 收盘快照日（或快照缺失但官方为当日）→ 重算五因子
        _set_active(trigger, run_id)
        try:
            result = _refresh(run_id, trigger, rows_override=rows)
        finally:
            _clear_active()
        if result.get("status") in ("succeeded", "degraded"):
            _ensure_close_from_official(latest, now)
        return result
    finally:
        _run_lock.release()


def on_dividend_refresh_finished(result: dict | None) -> dict:
    """红利刷新完成后的顺序任务（由 main.lifespan 注册的 post-run hook）。

    红利刷新失败/降级也尝试更新市场温度（HS300/国债与红利数据源独立）；
    市场温度失败时只记录，不影响红利 run 的既有状态。
    """
    try:
        outcome = run_now("dividend")
        return {"status": outcome.get("status"),
                "as_of": (outcome.get("summary") or {}).get("as_of"),
                "temp": (outcome.get("summary") or {}).get("temp"),
                "error": outcome.get("error")}
    except RunInProgress:
        log.info("市场温度刷新已在进行中，红利刷新后跳过本次更新")
        return {"status": "skipped", "reason": "running"}
    except Exception as exc:  # noqa: BLE001 - hook 不得影响红利刷新结果
        log.exception("红利刷新后更新市场温度失败")
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def status(now: datetime | None = None) -> dict:
    out = store.status_payload(now)
    out["running"] = is_running()
    out["active_run"] = current_run()
    out["follows_dividend_refresh"] = True
    try:
        from . import market_scheduler

        out["scheduler"] = market_scheduler.status(now)
    except Exception:
        out["scheduler"] = None
    return out
