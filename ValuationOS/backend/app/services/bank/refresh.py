# -*- coding: utf-8 -*-
"""银行手动刷新编排：quotes → fundamentals → history（后台线程 + 运行锁）。

- quotes：A 股全市场快照（腾讯主源/东财备源）+ 港股全市场快照（新浪，A+H 备源）+ CFETS 汇率；
- fundamentals：逐只载入/抓取财报与分红（缓存 ``banks/cache`` 7 天，``force_fundamentals`` 覆盖）
  + 港股市值（百度）；与行情合并后写 ``bank_metrics``；
- history：逐只抓百度近五年市净率/市盈率(TTM) → ``bank_pb_daily`` → 回填近五年中位/分位；
- 单只失败不丢上次快照：已有行只改 ``stale=1/stale_reason``；从未成功则保持缺失（不写行）；
- 整体状态 ``succeeded / degraded / failed`` 写 ``bank_refresh_runs``（summary_json 记录 counts 与 failed 明细）；
- 运行中再次触发 → ``RunInProgress``（API 409）；手动 trigger="manual"，工作日 16:15 自动
  trigger="auto"（见 scheduler.py；为手动之外的唯一自动触发）；GET 不触网。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from . import fetch
from . import store
from . import universe

log = logging.getLogger("valuationos.bank")
TZ = ZoneInfo("Asia/Shanghai")

_run_lock = threading.Lock()
_active: dict | None = None


class RunInProgress(RuntimeError):
    """已有银行刷新在进行中。"""


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def mark_interrupted() -> int:
    """服务启动时把遗留 running 台账标 failed（重启中断）；不触网。"""
    return store.mark_interrupted()


def is_running() -> bool:
    return _active is not None


def current_run() -> dict | None:
    return dict(_active) if _active else None


def _set_active(trigger: str, run_id: str, markets: list[str]) -> None:
    global _active
    _active = {"id": run_id, "trigger": trigger, "markets": markets, "started_at": now_iso(),
               "status": "running"}


def _clear_active() -> None:
    global _active
    _active = None


def _norm_markets(markets) -> list[str]:
    if not markets:
        return ["CN", "HK"]
    out = [str(m).upper() for m in markets if str(m).upper() in ("CN", "HK")]
    return out or ["CN", "HK"]


def _round(v, nd: int = 6):
    return None if v is None else round(float(v), nd)


def _num(v):
    return fetch._num(v)


# ---------------------------------------------------------------------------
# 缓存载入（命中 → 复用；过期 → 抓取；抓取失败但有过期缓存 → 用旧缓存并标 flag）
# ---------------------------------------------------------------------------
def _load_cached(kind: str, market: str, code: str, force: bool,
                 fetch_fn) -> tuple[dict, dict]:
    obj, fresh = store.read_cache(kind, market, code)
    if obj is not None and fresh and not force:
        return obj["data"], {"cached": True, "stale_cache": False,
                             "cache_fetched_at": obj.get("fetched_at")}
    try:
        data = fetch_fn()
        store.write_cache(kind, market, code, data)
        return data, {"cached": False, "stale_cache": False,
                      "cache_fetched_at": store.now_iso()}
    except Exception as exc:  # noqa: BLE001
        if obj is not None:
            log.warning("银行 %s/%s %s 抓取失败，改用过期缓存：%s", market, code, kind, exc)
            return obj["data"], {"cached": True, "stale_cache": True,
                                 "cache_fetched_at": obj.get("fetched_at"),
                                 "error": str(exc)[:200]}
        raise


# ---------------------------------------------------------------------------
# 行合成（行情 + 财务 + 分红 → bank_metrics 行）
# ---------------------------------------------------------------------------
def _compose(item: dict, quote: dict, fin: dict, div: dict, *, fx: dict | None,
             mc: dict | None, fetched_at: str, fetch_date: str, quote_source: str,
             meta: dict) -> dict:
    market, code = item["market"], item["code"]
    flags: list[str] = []
    row = {c: None for c in store.METRIC_COLUMNS}
    price = _num(quote.get("price"))
    if price is None or price <= 0:
        raise fetch.FetchError("行情价格缺失或非正")
    row.update({
        "market": market, "code": code, "name": item["name"], "category": item["category"],
        "currency": item.get("currency") or ("CNY" if market == "CN" else "HKD"),
        "stale": 0, "stale_reason": None, "fetched_at": fetched_at,
        "price": price,
        "price_date": (quote.get("price_date") or fetch_date) if market == "HK" else fetch_date,
    })
    for k in ("bps", "eps", "eps_ttm", "eps_annual", "roe", "roe_basis", "roe_latest",
              "roe_latest_basis", "report_period", "disclosure_date",
              "annual_report_period", "annual_disclosure_date", "npl_ratio",
              "provision_coverage", "cet1", "nim", "capital_adequacy", "tier1"):
        row[k] = fin.get(k)

    div_dps = _num(div.get("dps"))
    row["dps"] = div_dps

    if market == "CN":
        row["pb"] = _num(quote.get("pb"))
        row["pb_kind"] = "vendor" if row["pb"] is not None else None
        row["pe"] = _num(quote.get("pe"))
        row["pe_kind"] = quote.get("pe_kind") or "ttm"
        row["market_cap"] = _num(quote.get("market_cap"))
        row["market_cap_cny"] = row["market_cap"]
        row["fin_currency"] = "CNY"
        row["fx_quote_to_fin"] = 1.0
    else:
        fin_ccy = fin.get("fin_currency") or "HKD"
        hkd_cny = (fx or {}).get("HKD/CNY")
        fx_q = hkd_cny if fin_ccy == "CNY" else 1.0
        if fx_q is None or fx_q <= 0:
            raise fetch.FetchError("缺少 HKD/CNY 汇率，无法换算港股 PB/PE")
        row["fin_currency"] = fin_ccy
        row["fx_quote_to_fin"] = fx_q
        bps, eps_ttm = row["bps"], row["eps_ttm"]
        pb = price * fx_q / bps if bps and bps > 0 else None
        pe = price * fx_q / eps_ttm if eps_ttm and eps_ttm > 0 else None
        row["pb"] = _round(pb, 4)
        row["pb_kind"] = "computed" if pb is not None else None
        row["pe"] = _round(pe, 4)
        row["pe_kind"] = "ttm"
        if pb is not None:
            flags.append("hk_pb_computed")
        if mc and mc.get("market_cap"):
            row["market_cap"] = mc["market_cap"]
            row["market_cap_cny"] = mc["market_cap"] * hkd_cny if hkd_cny else None
        else:
            flags.append("market_cap_missing")
        if fin.get("disclosure_date") is None:
            flags.append("disclosure_missing")
        flags.append("quality_unavailable_hk")

    fx_q = row["fx_quote_to_fin"] or 1.0
    eps_annual = row["eps_annual"]
    if div_dps is not None and eps_annual and eps_annual > 0:
        eps_quote = eps_annual / fx_q  # 财报币种 → 报价币种
        if eps_quote > 0:
            row["payout_ratio"] = _round(div_dps / eps_quote, 4)
    if div_dps is not None and price > 0:
        row["dividend_yield"] = _round(div_dps / price, 4)
    if div_dps is None:
        flags.append("dividend_missing")
    if row["payout_ratio"] is None:
        flags.append("payout_missing_default_30pct")
    if row["pe_kind"] == "ttm":
        flags.append("pe_is_ttm")
    elif row["pe_kind"] == "dynamic":
        flags.append("pe_is_dynamic")
    if market == "CN" and any(row[k] is None for k in
                              ("npl_ratio", "provision_coverage", "cet1", "nim")):
        flags.append("quality_partial")
    if div.get("has_special"):
        flags.append("dividend_includes_special")
    if div.get("fiscal_year") is None:
        flags.append("dividend_fy_missing")
    if (meta.get("fin") or {}).get("stale_cache") or (meta.get("div") or {}).get("stale_cache"):
        flags.append("stale_cache_used")

    sources = {
        "quote": {
            "source": quote_source, "price_date": row["price_date"],
            "price_date_basis": "snapshot_ts" if market == "HK" else "fetch_date",
            "pe_kind": row["pe_kind"],
        },
        "financial": fin.get("source"),
        "dividend": div.get("source"),
        "market_cap": ("baidu:stock_hk_valuation_baidu(总市值)" if market == "HK"
                       else f"{quote_source}:spot"),
        "fx": ({"HKD/CNY": fx.get("HKD/CNY")} if (market == "HK" and fx) else None),
        "cache": {"financial": meta.get("fin"), "dividend": meta.get("div")},
        "fetched_at": fetched_at,
    }
    row["sources_json"] = sources
    row["flags_json"] = flags
    return row


# ---------------------------------------------------------------------------
# 刷新主流程
# ---------------------------------------------------------------------------
def refresh_all(run_id: str, fetched_at: str | None = None, markets=None,
                force_fundamentals: bool = False, history: bool = True) -> dict:
    fetched_at = fetched_at or now_iso()
    fetch_date = fetched_at[:10]
    market_list = _norm_markets(markets)
    items = [x for x in universe.ALL if x["market"] in market_list]
    cn_items = [x for x in items if x["market"] == "CN"]
    hk_items = [x for x in items if x["market"] == "HK"]

    summary: dict = {
        "markets": market_list, "force_fundamentals": bool(force_fundamentals),
        "history_enabled": bool(history), "warnings": [], "failed": [],
        "quote_sources": {}, "fx": None, "cache": {"fin_cached": 0, "div_cached": 0},
    }

    # ---- Stage 1: quotes ---------------------------------------------------
    store.set_stage(run_id, "quotes")
    a_quotes: dict = {}
    a_source = None
    a_error = None
    if cn_items:
        try:
            snap = fetch.fetch_a_spot()
            a_quotes = snap.get("rows") or {}
            a_source = snap.get("source")
            summary["quote_sources"]["CN"] = (
                "tencent:stock_zh_a_spot_tx" if a_source == "tencent"
                else "eastmoney:stock_zh_a_spot_em")
        except Exception as exc:  # noqa: BLE001
            a_error = f"A 股行情失败：{exc}"
            summary["warnings"].append(a_error)

    hk_quotes: dict = {}
    hk_source = None
    hk_error = None
    fx: dict | None = None
    if hk_items:
        try:
            hk_quotes = fetch.fetch_hk_spot()
            hk_source = "sina:stock_hk_spot_sina"
            missing_hk = [x["code"] for x in hk_items
                          if not (hk_quotes.get(x["code"]) or {}).get("price")]
            if missing_hk:
                try:
                    ah = fetch.fetch_hk_ah_spot()
                    filled = 0
                    for c in missing_hk:
                        if c in ah:
                            hk_quotes[c] = {"code": c, "name": ah[c].get("name"),
                                            "price": ah[c]["price"], "price_date": fetch_date}
                            filled += 1
                    if filled:
                        hk_source += "+tencent_ah_tx"
                        summary["warnings"].append(
                            f"港股快照缺 {len(missing_hk)} 只，A+H 备源补齐 {filled} 只")
                except Exception as exc:  # noqa: BLE001
                    summary["warnings"].append(f"港股 A+H 备源失败：{exc}")
            summary["quote_sources"]["HK"] = hk_source
        except Exception as exc:  # noqa: BLE001
            hk_error = f"港股行情失败：{exc}"
            summary["warnings"].append(hk_error)
        try:
            fx = fetch.fetch_fx()
            summary["fx"] = {"HKD/CNY": fx.get("HKD/CNY"), "USD/CNY": fx.get("USD/CNY")}
        except Exception as exc:  # noqa: BLE001
            fx = None
            summary["warnings"].append(f"汇率（CFETS）失败：{exc}")

    # ---- Stage 2: fundamentals ---------------------------------------------
    store.set_stage(run_id, "fundamentals")
    per_market = {m: {"total": 0, "ok": 0, "stale": 0, "missing": 0} for m in ("CN", "HK")}
    mc_missing = 0
    cache_stale = 0
    for item in items:
        market, code = item["market"], item["code"]
        per_market[market]["total"] += 1
        prev = store.get_metrics(market, code)
        try:
            if market == "CN":
                quote = a_quotes.get(code)
                if not quote:
                    raise fetch.FetchError(a_error or "A 股行情快照缺少该标的")
                fin_fn = (lambda c=code: fetch.fetch_a_financial(c))
                div_fn = (lambda c=code: fetch.fetch_a_dividend(c))
            else:
                quote = hk_quotes.get(code)
                if not quote:
                    raise fetch.FetchError(hk_error or "港股行情快照缺少该标的")
                fin_fn = (lambda c=code: fetch.fetch_hk_financial(c))
                div_fn = (lambda c=code: fetch.fetch_hk_dividend(c))
            fin, fin_meta = _load_cached("fin", market, code, force_fundamentals, fin_fn)
            if fin_meta.get("cached"):
                summary["cache"]["fin_cached"] += 1
            div, div_meta = _load_cached("div", market, code, force_fundamentals, div_fn)
            if div_meta.get("cached"):
                summary["cache"]["div_cached"] += 1
            stale_cache_parts = []
            if fin_meta.get("stale_cache"):
                stale_cache_parts.append("财报")
            if div_meta.get("stale_cache"):
                stale_cache_parts.append("分红")
            mc = None
            if market == "HK":
                try:
                    mc = fetch.fetch_hk_market_cap(code)
                except Exception as exc:  # noqa: BLE001
                    mc_missing += 1
                    log.warning("银行 %s 港股市值失败：%s", code, exc)
                fetch._sleep(fetch.THROTTLE_SECONDS)
            row = _compose(
                item, quote, fin, div, fx=fx, mc=mc, fetched_at=fetched_at,
                fetch_date=fetch_date,
                quote_source=(summary["quote_sources"].get(market) or
                              ("tencent:stock_zh_a_spot_tx" if market == "CN" else "sina:stock_hk_spot_sina")),
                meta={"fin": fin_meta, "div": div_meta})
            if prev:
                row["pb_hist_median"] = prev.get("pb_hist_median")
                row["pb_pct_5y"] = prev.get("pb_pct_5y")
            store.upsert_metrics(row)
            per_market[market]["ok"] += 1
            if stale_cache_parts:
                cache_stale += 1
                store.mark_stale(
                    market, code,
                    f"{'/'.join(stale_cache_parts)}抓取失败，使用过期缓存（"
                    f"{fin_meta.get('cache_fetched_at') or div_meta.get('cache_fetched_at') or '—'}）；行情已更新")
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"
            log.warning("银行 %s/%s 刷新失败：%s", market, code, err)
            if prev:
                store.mark_stale(market, code, f"本次刷新失败（保留上次快照）：{err}")
                per_market[market]["stale"] += 1
                status = "stale"
            else:
                per_market[market]["missing"] += 1
                status = "missing"
            summary["failed"].append({
                "market": market, "code": code, "name": item["name"],
                "status": status, "stage": "fundamentals", "error": err[:300],
            })
        if market == "CN":
            fetch._sleep(fetch.THROTTLE_SECONDS)
    if mc_missing:
        summary["warnings"].append(f"港股市值缺失 {mc_missing} 只（market_cap=null，不写 0）")
    if cache_stale:
        summary["warnings"].append(f"财报/分红抓取失败改用过期缓存 {cache_stale} 只（已标 stale）")

    # ---- Stage 3: history ---------------------------------------------------
    h_ok, h_failed = 0, []
    hist_total = 0
    if history:
        store.set_stage(run_id, "history")
        hist_items = [x for x in items if store.get_metrics(x["market"], x["code"]) is not None]
        hist_total = len(hist_items)
        for item in hist_items:
            market, code = item["market"], item["code"]
            try:
                rows = fetch.fetch_valuation_history(market, code)
                store.upsert_pb_daily(market, code, rows, "baidu", fetched_at)
                store.update_history_stats(market, code)
                h_ok += 1
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"
                log.warning("银行 %s/%s 历史估值失败：%s", market, code, err)
                h_failed.append({"market": market, "code": code, "name": item["name"],
                                 "error": err[:200]})
                cur = store.get_metrics(market, code)
                flags = list((cur or {}).get("flags_json") or [])
                if "history_failed" not in flags:
                    flags.append("history_failed")
                    store.set_flags(market, code, flags)
            fetch._sleep(fetch.THROTTLE_SECONDS)
    summary["history"] = {"enabled": bool(history), "ok": h_ok,
                          "failed": len(h_failed), "total": hist_total,
                          "failed_items": h_failed[:20]}

    ok_total = sum(v["ok"] for v in per_market.values())
    stale_total = sum(v["stale"] for v in per_market.values())
    missing_total = sum(v["missing"] for v in per_market.values())
    summary["counts"] = {
        "total": len(items), "ok": ok_total, "stale": stale_total, "missing": missing_total,
        "cache_stale": cache_stale,
        "CN": per_market["CN"], "HK": per_market["HK"],
    }
    if ok_total == 0:
        status = "failed"
    elif stale_total or missing_total or cache_stale or h_failed:
        status = "degraded"
    else:
        status = "succeeded"
    summary["status"] = status
    return summary


# ---------------------------------------------------------------------------
# 运行台账（同步/异步）
# ---------------------------------------------------------------------------
def _error_text(summary: dict) -> str | None:
    parts = []
    if summary.get("warnings"):
        parts.extend(str(x) for x in summary["warnings"][:5])
    counts = summary.get("counts") or {}
    if counts.get("stale") or counts.get("missing"):
        parts.append(f"stale={counts.get('stale', 0)} missing={counts.get('missing', 0)}")
    hist = summary.get("history") or {}
    if hist.get("failed"):
        parts.append(f"history_failed={hist['failed']}")
    return "；".join(parts)[:2000] or None


def _execute(trigger: str, run_id: str, markets, force_fundamentals: bool,
             history: bool) -> dict:
    started = now_iso()
    store.start_record(trigger, run_id, started)
    _set_active(trigger, run_id, _norm_markets(markets))
    try:
        result = refresh_all(run_id, fetched_at=now_iso(), markets=markets,
                             force_fundamentals=force_fundamentals, history=history)
        status = result.get("status", "failed")
        error = _error_text(result)
        store.finish_record(run_id, status, stage="done" if status != "failed" else "error",
                            finished_at=now_iso(), error=error, summary=result)
        return {"run_id": run_id, "status": status, "summary": result, "error": error}
    except Exception as exc:  # noqa: BLE001
        log.exception("银行刷新异常：%s", run_id)
        err = f"{type(exc).__name__}: {exc}"
        try:
            store.finish_record(run_id, "failed", stage="error", finished_at=now_iso(),
                                error=err, summary=None)
        except Exception:  # noqa: BLE001
            pass
        return {"run_id": run_id, "status": "failed", "summary": None, "error": err}
    finally:
        _clear_active()


def run_now(trigger: str = "manual", markets=None, force_fundamentals: bool = False,
            history: bool = True) -> dict:
    """同步运行（测试/运维用）；已有运行 → RunInProgress。"""
    lock = _run_lock
    if not lock.acquire(blocking=False):
        raise RunInProgress("已有银行刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        return _execute(trigger, run_id, markets, force_fundamentals, history)
    finally:
        lock.release()


def start_run(trigger: str = "manual", markets=None, force_fundamentals: bool = False,
              history: bool = True) -> str:
    """异步启动（POST /api/banks/refresh）；已有运行 → RunInProgress。返回 run_id。"""
    lock = _run_lock
    if not lock.acquire(blocking=False):
        raise RunInProgress("已有银行刷新在进行中")
    run_id = uuid.uuid4().hex
    try:
        started = now_iso()
        store.start_record(trigger, run_id, started)
        _set_active(trigger, run_id, _norm_markets(markets))

        def _worker() -> None:
            try:
                result = refresh_all(run_id, fetched_at=now_iso(), markets=markets,
                                     force_fundamentals=force_fundamentals, history=history)
                status = result.get("status", "failed")
                error = _error_text(result)
                store.finish_record(run_id, status,
                                    stage="done" if status != "failed" else "error",
                                    finished_at=now_iso(), error=error, summary=result)
            except Exception as exc:  # noqa: BLE001
                log.exception("银行刷新异常：%s", run_id)
                try:
                    store.finish_record(run_id, "failed", stage="error",
                                        finished_at=now_iso(),
                                        error=f"{type(exc).__name__}: {exc}")
                except Exception:  # noqa: BLE001
                    pass
            finally:
                _clear_active()
                lock.release()

        threading.Thread(target=_worker, name=f"bank-refresh-{run_id[:8]}",
                         daemon=True).start()
        return run_id
    except Exception:
        lock.release()
        _clear_active()
        raise


# ---------------------------------------------------------------------------
# 只读状态（GET /api/banks/refresh/status；只读 SQLite）
# ---------------------------------------------------------------------------
def running_state() -> dict | None:
    if _active:
        return {**_active, "status": "running"}
    rec = store.running_run()
    return store.run_payload(rec) if rec else None


def refresh_status_core() -> dict:
    # 先取内存运行态再读台账：worker 的顺序是 finish_record → _clear_active，
    # 因此 running=False 时 latest_run 必然是最终状态（避免旧快照竞态）。
    running = is_running()
    active = running_state()
    last = store.latest_run()
    rows = store.list_metrics()
    stale_rows = [r for r in rows if r.get("stale")]
    return {
        "running": running,
        "active_run": active,
        "last_run": store.run_payload(last),
        "stale_count": len(stale_rows),
        "stale": [{"market": r["market"], "code": r["code"], "name": r.get("name"),
                   "stale_reason": r.get("stale_reason")} for r in stale_rows[:50]],
        "metrics_rows": len(rows),
    }
