# -*- coding: utf-8 -*-
"""红利刷新编排：串行/限速拉取上游 → 校验 → 写快照；失败保留旧快照并标 stale。

- 核心指数：000922 / H30269 / 930955（中证自动源）+ CSPSADRP（仅手工 factsheet）；
- 核心 ETF：512890 / 563020 / 515100 / 562060；
- 运行记录写 ``dividend_refresh_runs``；同一时间只允许一个 run；
- GET 只读快照，绝不现拉上游；本模块只由手动/定时刷新调用。

统计口径与 stale 规则见 ``dividend_data`` / ``dividend_store`` 模块文档。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import dividend_data as data
from . import dividend_store as store

log = logging.getLogger("valuationos.dividend")
TZ = ZoneInfo("Asia/Shanghai")

AUTO_INDEXES = ["000922", "H30269", "930955"]
CORE_ETF_CODES = list(data.CORE_ETFS.keys())

_run_lock = threading.Lock()
_active: dict | None = None

# 刷新完成后的顺序任务（如市场温度；main.lifespan 注册，测试默认不注册 → 不触网）
_POST_RUN_HOOKS: list = []


class RunInProgress(RuntimeError):
    """已有红利刷新在进行中。"""


def register_post_run_hook(fn) -> None:
    if fn not in _POST_RUN_HOOKS:
        _POST_RUN_HOOKS.append(fn)


def _run_post_hooks(result: dict) -> dict:
    """依次执行 hook；hook 失败只记录，不影响红利刷新既有状态。"""
    outcomes: dict = {}
    for fn in list(_POST_RUN_HOOKS):
        name = getattr(fn, "__name__", "hook")
        try:
            outcomes[name] = fn(result)
        except Exception as exc:  # noqa: BLE001 - hook 不得反噬主流程
            log.warning("红利刷新后置任务 %s 失败：%s", name, exc, exc_info=True)
            outcomes[name] = {"status": "failed",
                              "error": f"{type(exc).__name__}: {exc}"}
    return outcomes


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def is_running() -> bool:
    return _active is not None


def current_run() -> dict | None:
    return dict(_active) if _active else None


def _set_active(trigger: str, run_id: str) -> None:
    global _active
    _active = {"id": run_id, "trigger": trigger, "started_at": now_iso()}


def _clear_active() -> None:
    global _active
    _active = None


# ---------------------------------------------------------------------------
# 元数据
# ---------------------------------------------------------------------------
def _upsert_all_meta(dynamic_by_code: dict[str, dict], fetched_at: str) -> None:
    for code, static in data.CORE_INDICES.items():
        meta = {k: v for k, v in static.items() if k not in ("tr_code", "aliases")}
        dyn = dynamic_by_code.get(code) or {}
        for field in ("name", "base_date", "launch_date", "sample_size"):
            if dyn.get(field) not in (None, ""):
                meta[field] = dyn[field]
        meta["code"] = code
        meta["updated_at"] = fetched_at
        store.upsert_index_meta(meta)


def _dynamic_meta_map(df) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if df is None or len(df) == 0:
        return out
    for _, row in df.iterrows():
        code = str(row.get("指数代码", "")).strip()
        if not code:
            continue
        out[code] = {
            "name": str(row.get("指数简称", "")).strip() or None,
            "base_date": data._iso(row.get("基日")),
            "launch_date": data._iso(row.get("发布时间")),
            "sample_size": int(row["样本数量"]) if data._num(row.get("样本数量")) else None,
        }
    return out


# ---------------------------------------------------------------------------
# 单个指数
# ---------------------------------------------------------------------------
def _refresh_csi_index(code: str, run_id: str, fetched_at: str,
                       cics_map: dict) -> dict:
    static = data.CORE_INDICES[code]
    name_tag = f"index_{code}"

    price_df = data._retry(lambda: data.fetch_index_daily(code), label=f"{code} 日线")
    data.save_raw(run_id, f"{name_tag}_hist", price_df)
    data._sleep()
    tr_df = data._retry(lambda: data.fetch_index_daily(static["tr_code"]),
                        label=f"{code} 全收益")
    data.save_raw(run_id, f"{name_tag}_total_return", tr_df)
    data._sleep()
    value_df = data._retry(lambda: data.fetch_index_value(code), label=f"{code} 估值")
    data.save_raw(run_id, f"{name_tag}_value", value_df)
    data._sleep()
    weight_df = data._retry(lambda: data.fetch_index_weights(code), label=f"{code} 权重")
    data.save_raw(run_id, f"{name_tag}_weights", weight_df)
    data._sleep()

    price_rows = data.parse_daily(price_df)
    tr_rows = data.parse_daily(tr_df)
    valuation = data.parse_value(value_df)
    weight_rows = data.parse_weights(weight_df)

    if not price_rows:
        raise ValueError("日线为空")
    if not tr_rows:
        raise ValueError("全收益指数为空")
    if not weight_rows:
        raise ValueError("成分权重为空")
    errs = data.validate_weights(weight_rows, static["sample_size"])
    if errs:
        raise ValueError("权重校验失败：" + "；".join(errs))
    verrs = data.validate_valuation(valuation)
    if verrs:
        raise ValueError("；".join(verrs))

    weight_asof = weight_rows[0]["date"]
    daily_rows = data.build_daily_rows(price_rows, tr_rows)

    # 行业映射（官方 CICS）；附加到权重行后入库
    for r in weight_rows:
        info = cics_map.get(r["code"]) or {}
        r["industry_l1"] = info.get("l1") or "未映射"
        r["industry_l2"] = info.get("l2") or "未映射"
    agg = data.aggregate_industries(weight_rows, cics_map)
    ierrs = data.validate_industry(agg)
    if ierrs:
        raise ValueError("行业校验失败：" + "；".join(ierrs))

    # 上游数据不得回退（保留较新快照）
    prev = store.latest_snapshot(code)
    metrics = data.build_snapshot_metrics(daily_rows, valuation, weight_asof)
    if prev and prev.get("asof") and metrics["asof"] < prev["asof"]:
        raise ValueError(
            f"上游数据日 {metrics['asof']} 早于现有快照 {prev['asof']}，拒绝回退"
        )

    store.write_daily(code, daily_rows, data.SOURCE_CSI, fetched_at)
    store.write_weights(code, weight_asof, weight_rows, data.SOURCE_CSI, fetched_at)
    store.write_industry(code, weight_asof, agg, data.SOURCE_CICS, 1)
    store.write_industry(code, weight_asof, agg, data.SOURCE_CICS, 2)
    store.write_snapshot({
        "code": code,
        **metrics,
        "source": (f"{data.SOURCE_CSI}（日线/滚动PE/全收益）+ "
                   f"index_value（估值/股息率）+ 官方CICS（行业）"),
        "fetched_at": fetched_at,
        "manual": 0,
        "stale": 0,
        "stale_reason": None,
    })
    return {
        "status": "succeeded",
        "asof": metrics["asof"],
        "weight_asof": weight_asof,
        "valuation_date": valuation.get("date") if valuation else None,
        "pe_ttm": metrics["pe_ttm"],
        "pe_pct_5y": metrics["pe_pct_5y"],
        "pe_pct_10y": metrics["pe_pct_10y"],
        "dy1": metrics["dy1"],
        "coverage": agg["coverage"],
        "samples": len(weight_rows),
    }


# ---------------------------------------------------------------------------
# ETF
# ---------------------------------------------------------------------------
def _load_scale_table(run_id: str) -> dict:
    """上交所 ETF 份额（最近交易日）；失败返回 {items:{}, date:None, error}。"""
    result = {"items": {}, "date": None, "error": None}
    try:
        try:
            from .leek import calendar as trade_cal

            target = trade_cal.last_trading_day(datetime.now(TZ).date())
            target_compact = target.strftime("%Y%m%d")
        except Exception:
            target_compact = datetime.now(TZ).strftime("%Y%m%d")
        df = data._retry(lambda: data.fetch_etf_scale(target_compact), label="ETF 份额")
        data.save_raw(run_id, "etf_scale_sse", df)
        for _, row in df.iterrows():
            code = str(row.get("基金代码", "")).strip().zfill(6)
            result["items"][code] = {
                "shares": data._num(row.get("基金份额")),
                "date": data._iso(row.get("统计日期")),
                "name": str(row.get("基金简称", "")).strip() or None,
            }
        dates = [v["date"] for v in result["items"].values() if v["date"]]
        result["date"] = max(dates) if dates else None
    except Exception as exc:
        result["error"] = f"ETF 份额表获取失败：{exc}"
        log.warning(result["error"])
    return result


def _refresh_etf(code: str, run_id: str, fetched_at: str,
                 scale: dict, cics_map: dict) -> dict:
    static = data.CORE_ETFS[code]
    hist_df = data._retry(lambda: data.fetch_etf_history(f"sh{code}"),
                          label=f"{code} 行情")
    data.save_raw(run_id, f"etf_{code}_hist", hist_df)
    data._sleep()
    last = data.parse_etf_history_last(hist_df)
    if not last:
        raise ValueError("Sina 行情为空")

    scale_row = (scale.get("items") or {}).get(code)
    shares = scale_row.get("shares") if scale_row else None
    shares_date = scale_row.get("date") if scale_row else None
    name = (scale_row or {}).get("name") or static["name"]
    prev = store.etf_row(code)

    # 字段不完整：保留上一快照并标 stale；从未有过则写 NULL（不写 0）
    if shares is None:
        if prev:
            store.mark_etf_stale(code, "本次刷新未取得上交所份额，保留上一快照")
            return {"status": "stale", "price_date": last["date"],
                    "error": "份额缺失，保留上一快照"}
        store.upsert_etf({
            **static, "code": code, "name": name, "index_code": static["index_code"],
            "exchange": static["exchange"], "price": last["close"],
            "price_date": last["date"], "shares": None, "shares_date": None,
            "aum_est": None, "pcf_date": prev.get("pcf_date") if prev else None,
            "source": f"{data.SOURCE_SINA}（价格）；份额缺失",
            "fetched_at": fetched_at, "stale": 1,
            "stale_reason": "未取得上交所份额，规模无法估算（不是 0）",
        })
        return {"status": "stale", "price_date": last["date"],
                "error": "份额缺失"}

    aum_est = round(shares * last["close"], 2) if shares is not None else None
    pcf_date = None
    basket_rows: list[dict] = []
    basket_error = None
    if static.get("basket"):
        try:
            pcf_df = data._retry(lambda: data.fetch_etf_pcf(code), label=f"{code} PCF")
            data.save_raw(run_id, f"etf_{code}_pcf", pcf_df)
            pcf_date = data.parse_pcf_date(pcf_df)
            data._sleep()
            hold_df = data._retry(lambda: data.fetch_etf_holdings(code),
                                  label=f"{code} 篮子")
            data.save_raw(run_id, f"etf_{code}_holdings", hold_df)
            basket_rows = data.parse_holdings_basket(hold_df)
            if not basket_rows:
                basket_error = "PCF 篮子为空"
        except Exception as exc:
            basket_error = f"PCF 篮子失败：{exc}"
            log.warning("%s %s", code, basket_error)

    if basket_rows:
        total = sum(r["weight"] for r in basket_rows)
        if total <= 0:
            basket_error = "PCF 篮子权重合计为 0"
            basket_rows = []
        else:
            for r in basket_rows:
                info = cics_map.get(r["code"]) or {}
                r["industry_l1"] = info.get("l1") or "未映射"
                r["industry_l2"] = info.get("l2") or "未映射"
            store.write_basket(code, pcf_date or last["date"], basket_rows,
                               "交易所 PCF 篮子（腾讯行情估算市值占比）", fetched_at)

    store.upsert_etf({
        **{k: static[k] for k in ("fee_manage", "fee_custody", "fee_note")},
        "code": code,
        "name": name,
        "index_code": static["index_code"],
        "exchange": static["exchange"],
        "price": last["close"],
        "price_date": last["date"],
        "shares": shares,
        "shares_date": shares_date,
        "aum_est": aum_est,
        "pcf_date": pcf_date or (prev.get("pcf_date") if prev else None),
        "source": (f"{data.SOURCE_SINA}（价格）+ {data.SOURCE_SSE}（份额）"
                   + (" + PCF 篮子" if basket_rows else "")),
        "fetched_at": fetched_at,
        "stale": 0,
        "stale_reason": None,
    })
    out = {
        "status": "succeeded",
        "price_date": last["date"],
        "shares_date": shares_date,
        "shares": shares,
        "aum_est": aum_est,
        "pcf_date": pcf_date,
        "basket_count": len(basket_rows),
    }
    if basket_error:
        out["warning"] = basket_error
    return out


# ---------------------------------------------------------------------------
# 标普：手工 factsheet + 562060 篮子行业
# ---------------------------------------------------------------------------
def _refresh_sp_manual(fetched_at: str, cics_map: dict) -> dict:
    manual = data.SP_MANUAL
    basket = store.latest_basket("562060")
    weight_asof = basket["asof"] if basket else None
    store.write_snapshot({
        "code": "CSPSADRP",
        "asof": manual["asof"],
        "close": None,
        "pe_ttm": manual["pe_ttm"],
        "pe_pct_5y": None,
        "pe_pct_10y": None,
        "price_baseline": None,
        "price_band_low": None,
        "price_band_high": None,
        "price_z": None,
        "dy1": manual["dy"],
        "dy2": None,
        "pe1": None,
        "pe2": None,
        "valuation_date": manual["asof"],
        "tr_1y": None,
        "tr_3y": None,
        "tr_5y": None,
        "weight_asof": weight_asof,
        "source": manual["source"],
        "fetched_at": fetched_at,
        "manual": 1,
        "stale": 1,
        "stale_reason": manual["note"],
        "notes_json": {
            "manual": True,
            "factsheet_url": manual["url"],
            "note": manual["note"],
            "pe_percentile": {"insufficient": True, "reason": "无自动历史序列"},
        },
    })
    if basket:
        rows = basket["rows"]
        l1: dict[str, float] = {}
        l2: dict[str, float] = {}
        total = 0.0
        unmapped = 0.0
        for r in rows:
            w = float(r.get("weight") or 0)
            if w <= 0:
                continue
            total += w
            i1 = r.get("industry_l1") or "未映射"
            i2 = r.get("industry_l2") or "未映射"
            if i1 == "未映射" or i2 == "未映射":
                unmapped += w
                continue
            l1[i1] = l1.get(i1, 0.0) + w
            l2[i2] = l2.get(i2, 0.0) + w
        agg = {
            "level1": [{"industry": k, "weight": round(v, 2)}
                       for k, v in sorted(l1.items(), key=lambda x: -x[1])],
            "level2": [{"industry": k, "weight": round(v, 2)}
                       for k, v in sorted(l2.items(), key=lambda x: -x[1])],
            "coverage": round((total - unmapped) / total, 4) if total else 0.0,
        }
        source = f"ETF PCF 篮子（562060，{basket['asof']}）"
        store.write_industry("CSPSADRP", basket["asof"], agg, source, 1)
        store.write_industry("CSPSADRP", basket["asof"], agg, source, 2)
        return {"status": "manual", "asof": manual["asof"],
                "industry_asof": basket["asof"], "coverage": agg["coverage"]}
    return {"status": "manual", "asof": manual["asof"], "industry_asof": None,
            "coverage": None}


# ---------------------------------------------------------------------------
# 运行编排
# ---------------------------------------------------------------------------
def refresh_all(run_id: str, fetched_at: str | None = None) -> dict:
    fetched_at = fetched_at or now_iso()
    summary: dict = {"indices": {}, "etfs": {}, "errors": [], "warnings": []}

    store.set_stage(run_id, "meta")
    dynamic: dict = {}
    try:
        all_df = data._retry(data.fetch_index_all, label="指数元数据")
        data.save_raw(run_id, "index_all", all_df)
        dynamic = _dynamic_meta_map(all_df)
    except Exception as exc:
        summary["warnings"].append(f"指数元数据获取失败（沿用静态元数据）：{exc}")
    _upsert_all_meta(dynamic, fetched_at)

    store.set_stage(run_id, "cics")
    cics_map: dict = {}
    try:
        cics_map, cics_meta = data.load_cics_map()
        summary["cics"] = cics_meta
    except Exception as exc:
        summary["errors"].append(f"CICS 行业分类不可用：{exc}")
        for code in AUTO_INDEXES:
            store.mark_index_stale(code, f"刷新失败：CICS 行业分类不可用，刷新中止")
            summary["indices"][code] = {"status": "failed", "error": str(exc)}

    store.set_stage(run_id, "indices")
    if cics_map:
        for code in AUTO_INDEXES:
            try:
                summary["indices"][code] = _refresh_csi_index(
                    code, run_id, fetched_at, cics_map)
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                log.warning("红利指数 %s 刷新失败：%s", code, err)
                store.mark_index_stale(code, f"刷新失败：{err}")
                summary["indices"][code] = {"status": "failed", "error": err}
                summary["errors"].append(f"{code}：{err}")
            data._sleep(0.5)

    store.set_stage(run_id, "etfs")
    scale = _load_scale_table(run_id)
    if scale.get("error"):
        summary["warnings"].append(scale["error"])
    for code in CORE_ETF_CODES:
        try:
            summary["etfs"][code] = _refresh_etf(code, run_id, fetched_at, scale, cics_map)
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            log.warning("红利 ETF %s 刷新失败：%s", code, err)
            store.mark_etf_stale(code, f"刷新失败：{err}")
            summary["etfs"][code] = {"status": "failed", "error": err}
            summary["errors"].append(f"{code}：{err}")
        data._sleep(0.5)

    store.set_stage(run_id, "sp_manual")
    try:
        summary["indices"]["CSPSADRP"] = _refresh_sp_manual(fetched_at, cics_map)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        summary["errors"].append(f"CSPSADRP：{err}")
        summary["indices"]["CSPSADRP"] = {"status": "failed", "error": err}

    ok_indices = sum(1 for c in AUTO_INDEXES
                     if summary["indices"].get(c, {}).get("status") == "succeeded")
    ok_etfs = sum(1 for c in CORE_ETF_CODES
                  if summary["etfs"].get(c, {}).get("status") == "succeeded")
    summary["counts"] = {"indices_ok": ok_indices, "indices_total": len(AUTO_INDEXES),
                         "etfs_ok": ok_etfs, "etfs_total": len(CORE_ETF_CODES)}
    summary["stale"] = bool(ok_indices < len(AUTO_INDEXES)
                            or ok_etfs < len(CORE_ETF_CODES)
                            or summary["errors"])
    if ok_indices + ok_etfs == 0:
        return {**summary, "status": "failed", "stage": "error"}
    if summary["errors"] or ok_indices < len(AUTO_INDEXES) or ok_etfs < len(CORE_ETF_CODES):
        return {**summary, "status": "degraded", "stage": "done"}
    return {**summary, "status": "succeeded", "stage": "done"}


def _execute(trigger: str, run_id: str) -> dict:
    started = now_iso()
    store.start_record(trigger, run_id, started)
    _set_active(trigger, run_id)
    try:
        result = refresh_all(run_id, fetched_at=now_iso())
        market = _run_post_hooks(result)
        if market:
            result["market"] = market
        status = result.get("status", "failed")
        stage = result.get("stage", "done")
        errors = "；".join(result.get("errors") or [])[:2000] or None
        store.finish_record(run_id, status, stage=stage, finished_at=now_iso(),
                            error=errors, summary=result)
        return {"run_id": run_id, "status": status, "summary": result,
                "error": errors}
    except Exception as exc:
        log.exception("红利刷新异常：%s", run_id)
        err = f"{type(exc).__name__}: {exc}"
        try:
            store.finish_record(run_id, "failed", stage="error",
                                finished_at=now_iso(), error=err, summary=None)
        except Exception:
            pass
        return {"run_id": run_id, "status": "failed", "summary": None, "error": err}
    finally:
        _clear_active()


def run_now(trigger: str = "manual") -> dict:
    """同步运行（调度/测试用）；已有运行 → RunInProgress。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有红利刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        return _execute(trigger, run_id)
    finally:
        _run_lock.release()


def start_run(trigger: str = "manual") -> str:
    """异步启动（POST /refresh 用）；已有运行 → RunInProgress。返回 run_id。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有红利刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        started = now_iso()
        store.start_record(trigger, run_id, started)
        _set_active(trigger, run_id)

        def _worker() -> None:
            try:
                result = refresh_all(run_id, fetched_at=now_iso())
                market = _run_post_hooks(result)
                if market:
                    result["market"] = market
                status = result.get("status", "failed")
                errors = "；".join(result.get("errors") or [])[:2000] or None
                store.finish_record(run_id, status, stage=result.get("stage", "done"),
                                    finished_at=now_iso(), error=errors,
                                    summary=result)
            except Exception as exc:
                log.exception("红利刷新异常：%s", run_id)
                try:
                    store.finish_record(run_id, "failed", stage="error",
                                        finished_at=now_iso(),
                                        error=f"{type(exc).__name__}: {exc}")
                except Exception:
                    pass
            finally:
                _clear_active()
                _run_lock.release()

        threading.Thread(target=_worker, name=f"dividend-refresh-{run_id[:8]}",
                         daemon=True).start()
        return run_id
    except Exception:
        _run_lock.release()
        _clear_active()
        raise


# ---------------------------------------------------------------------------
# 只读状态
# ---------------------------------------------------------------------------
def stale_summary() -> dict:
    indices = []
    etfs = []
    latest_asof = None
    for code in AUTO_INDEXES:
        snap = store.latest_snapshot(code)
        fresh = store.freshness(snap.get("asof") if snap else None,
                                snap.get("stale") if snap else None,
                                snap.get("stale_reason") if snap else None)
        if snap and snap.get("asof"):
            if latest_asof is None or snap["asof"] > latest_asof:
                latest_asof = snap["asof"]
        if fresh["stale"] or snap is None:
            indices.append({"code": code,
                            "reason": fresh["stale_reason"] or "尚无快照"})
    for code in CORE_ETF_CODES:
        row = store.etf_row(code)
        fresh = store.freshness(row.get("price_date") if row else None,
                                row.get("stale") if row else None,
                                row.get("stale_reason") if row else None)
        if fresh["stale"] or row is None:
            etfs.append({"code": code,
                         "reason": fresh["stale_reason"] or "尚无快照"})
    return {"stale": bool(indices or etfs), "stale_indices": indices,
            "stale_etfs": etfs, "latest_asof": latest_asof}


def refresh_status_core() -> dict:
    last = store.latest_run()
    running = running_state()
    stale = stale_summary()
    return {
        "running": is_running(),
        "active_run": running,
        "last_run": store.run_payload(last),
        **stale,
    }


def running_state() -> dict | None:
    if _active:
        return {**_active, "status": "running"}
    rec = store.running_run()
    return store.run_payload(rec) if rec else None


if __name__ == "__main__":
    # 运维/验收入口：python -m app.services.dividend_refresh
    import json as _json
    import logging as _logging

    from .. import db as _db
    from . import market_refresh as _market_refresh

    _logging.basicConfig(level=logging.INFO)
    _db.init_db()
    # 运维 CLI 与生产路径一致：红利刷新后顺序更新市场温度（失败不影响本 run）
    register_post_run_hook(_market_refresh.on_dividend_refresh_finished)
    _result = run_now("manual")
    print(_json.dumps(_result, ensure_ascii=False, default=str))
