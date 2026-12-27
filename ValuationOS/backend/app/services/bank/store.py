# -*- coding: utf-8 -*-
"""银行数据存储与只读组装（不触网）。

- 写：``bank_metrics`` / ``bank_pb_daily`` / ``bank_refresh_runs`` UPSERT；缓存文件 ``banks/cache/*.json``；
- 读：``overview_payload`` / ``detail_payload`` / ``history_stats`` / runs（GET 只读 SQLite）；
- 规则：缺失字段 NULL（不写 0）；刷新失败保留上次快照并只改 ``stale=1/stale_reason``；
  ``pb_hist_median/pb_pct_5y`` 在未重算时 COALESCE 保留旧值。
"""
from __future__ import annotations

import json
import os
import statistics
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ... import db
from ...config import DATA_DIR, get_settings
from . import universe

TZ = ZoneInfo("Asia/Shanghai")
BANKS_DIR = DATA_DIR / "banks"          # 测试可 monkeypatch 到 tmp_path
CACHE_TTL_SECONDS = 7 * 86400           # 财报/分红缓存 7 天
HISTORY_MIN_POINTS = 30                 # 5 年分位最少样本数
HISTORY_WINDOW_DAYS = 1826              # ≈5 年
SORT_FIELDS = (
    "code", "name", "category", "price", "market_cap", "pb", "pe", "dividend_yield",
    "roe", "roe_latest", "payout_ratio", "bps", "report_period", "pb_pct_5y",
    "pb_hist_median",
)

METRIC_COLUMNS = (
    "market", "code", "name", "category", "currency", "price", "price_date",
    "market_cap", "market_cap_cny", "pb", "pb_kind", "pe", "pe_kind",
    "roe", "roe_basis", "roe_latest", "roe_latest_basis",
    "bps", "eps", "eps_ttm", "eps_annual", "dps", "payout_ratio", "dividend_yield",
    "report_period", "disclosure_date", "annual_report_period", "annual_disclosure_date",
    "npl_ratio", "provision_coverage", "cet1", "nim", "capital_adequacy", "tier1",
    "fin_currency", "fx_quote_to_fin", "pb_hist_median", "pb_pct_5y",
    "stale", "stale_reason", "sources_json", "flags_json", "fetched_at",
)
_JSON_COLS = ("sources_json", "flags_json")
_PRESERVE_ON_NULL = ("pb_hist_median", "pb_pct_5y")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def today_iso() -> str:
    return datetime.now(TZ).date().isoformat()


# ---------------------------------------------------------------------------
# 缓存文件（backend/data/banks/cache/{kind}_{market}_{code}.json）
# ---------------------------------------------------------------------------
def _cache_path(kind: str, market: str, code: str) -> Path:
    return Path(BANKS_DIR) / "cache" / f"{kind}_{market}_{code}.json"


def read_cache(kind: str, market: str, code: str,
               ttl: int | None = CACHE_TTL_SECONDS) -> tuple[dict | None, bool]:
    """返回 (缓存对象{data, fetched_at, fetched_ts} | None, 是否新鲜)。"""
    path = _cache_path(kind, market, code)
    if not path.exists():
        return None, False
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 损坏缓存视为不存在
        return None, False
    if not isinstance(obj, dict) or "data" not in obj:
        return None, False
    ts = obj.get("fetched_ts")
    fresh = (ttl is None or (isinstance(ts, (int, float)) and (time.time() - ts) < ttl))
    return obj, bool(fresh)


def write_cache(kind: str, market: str, code: str, data: dict) -> None:
    path = _cache_path(kind, market, code)
    path.parent.mkdir(parents=True, exist_ok=True)
    obj = {"fetched_at": now_iso(), "fetched_ts": time.time(),
           "market": market, "code": code, "data": data}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# bank_metrics 写
# ---------------------------------------------------------------------------
def upsert_metrics(row: dict) -> None:
    values = []
    for col in METRIC_COLUMNS:
        v = row.get(col)
        if col in _JSON_COLS and v is not None and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False)
        values.append(v)
    updates = []
    for col in METRIC_COLUMNS:
        if col in ("market", "code"):
            continue
        if col in _PRESERVE_ON_NULL:
            updates.append(f"{col}=COALESCE(excluded.{col}, bank_metrics.{col})")
        else:
            updates.append(f"{col}=excluded.{col}")
    with db.connect() as conn:
        conn.execute(
            f"INSERT INTO bank_metrics({','.join(METRIC_COLUMNS)}) "
            f"VALUES({','.join('?' for _ in METRIC_COLUMNS)}) "
            "ON CONFLICT(market, code) DO UPDATE SET " + ",".join(updates),
            values,
        )


def mark_stale(market: str, code: str, reason: str) -> None:
    """只标记 stale，不改数据行（保留上次成功快照）。"""
    with db.connect() as conn:
        conn.execute(
            "UPDATE bank_metrics SET stale=1, stale_reason=? WHERE market=? AND code=?",
            (str(reason)[:500], market, code),
        )


def set_flags(market: str, code: str, flags: list) -> None:
    """只更新 flags_json（如追加 history_failed），不动数据行。"""
    with db.connect() as conn:
        conn.execute(
            "UPDATE bank_metrics SET flags_json=? WHERE market=? AND code=?",
            (json.dumps(list(flags), ensure_ascii=False), market, code),
        )


def get_metrics(market: str, code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM bank_metrics WHERE market=? AND code=?", (market, code)
        ).fetchone()
    return _decode_metric(row) if row else None


def list_metrics() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM bank_metrics ORDER BY market, code").fetchall()
    return [_decode_metric(r) for r in rows]


def _decode_metric(row) -> dict:
    out = dict(row)
    for col in _JSON_COLS:
        raw = out.get(col)
        if isinstance(raw, str) and raw:
            try:
                out[col] = json.loads(raw)
            except Exception:  # noqa: BLE001
                out[col] = None
        elif raw in ("", None):
            out[col] = None
    return out


# ---------------------------------------------------------------------------
# bank_pb_daily 写 + 分位统计
# ---------------------------------------------------------------------------
def upsert_pb_daily(market: str, code: str, rows: list[dict], source: str,
                    fetched_at: str) -> int:
    if not rows:
        return 0
    payload = [(market, code, r["date"], r.get("pb"), r.get("pe"),
                r.get("dividend_yield"), source, fetched_at)
               for r in rows if r.get("date")]
    with db.connect() as conn:
        conn.executemany(
            "INSERT INTO bank_pb_daily(market,code,date,pb,pe,dividend_yield,source,fetched_at) "
            "VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(market,code,date) DO UPDATE SET "
            "pb=COALESCE(excluded.pb, bank_pb_daily.pb), "
            "pe=COALESCE(excluded.pe, bank_pb_daily.pe), "
            "source=excluded.source, fetched_at=excluded.fetched_at",
            payload,
        )
    return len(payload)


def history_stats(market: str, code: str) -> dict:
    """近 5 年 PB 中位数与分位（以序列末值为当前值，与序列同源）。样本不足 → None。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date, pb FROM bank_pb_daily WHERE market=? AND code=? AND pb IS NOT NULL "
            "ORDER BY date", (market, code)).fetchall()
    pts = [(r["date"], float(r["pb"])) for r in rows if r["pb"] is not None]
    if not pts:
        return {"pb_hist_median": None, "pb_pct_5y": None, "pb_hist_last": None,
                "pb_hist_last_date": None, "pb_hist_n": 0}
    last_date = pts[-1][0]
    try:
        cutoff = (date.fromisoformat(last_date) - timedelta(days=HISTORY_WINDOW_DAYS)).isoformat()
    except ValueError:
        cutoff = "0000-00-00"
    window = [v for d, v in pts if d >= cutoff]
    if len(window) < HISTORY_MIN_POINTS:
        return {"pb_hist_median": None, "pb_pct_5y": None, "pb_hist_last": window[-1],
                "pb_hist_last_date": last_date, "pb_hist_n": len(window)}
    last = window[-1]
    pct = sum(1 for v in window if v <= last) / len(window)
    return {"pb_hist_median": round(statistics.median(window), 4),
            "pb_pct_5y": round(pct, 4), "pb_hist_last": last,
            "pb_hist_last_date": last_date, "pb_hist_n": len(window)}


def update_history_stats(market: str, code: str) -> dict:
    stats = history_stats(market, code)
    if stats["pb_hist_median"] is not None:
        with db.connect() as conn:
            conn.execute(
                "UPDATE bank_metrics SET pb_hist_median=?, pb_pct_5y=? "
                "WHERE market=? AND code=?",
                (stats["pb_hist_median"], stats["pb_pct_5y"], market, code),
            )
    return stats


# ---------------------------------------------------------------------------
# bank_refresh_runs
# ---------------------------------------------------------------------------
def start_record(trigger: str, run_id: str, started_at: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO bank_refresh_runs(id, trigger, status, stage, started_at) "
            "VALUES(?,?,?,?,?)", (run_id, trigger, "running", "start", started_at))


def set_stage(run_id: str, stage: str) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE bank_refresh_runs SET stage=? WHERE id=?", (stage, run_id))


def finish_record(run_id: str, status: str, stage: str = "done",
                  finished_at: str | None = None, error: str | None = None,
                  summary: dict | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE bank_refresh_runs SET status=?, stage=?, finished_at=?, error=?, "
            "summary_json=? WHERE id=?",
            (status, stage, finished_at or now_iso(), error,
             json.dumps(summary, ensure_ascii=False, default=str) if summary is not None else None,
             run_id))


def mark_interrupted() -> int:
    """启动时把遗留 running 记录标 failed（服务重启中断）。"""
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE bank_refresh_runs SET status='failed', stage='error', finished_at=?, "
            "error='服务重启中断' WHERE status='running'", (now_iso(),))
        return cur.rowcount or 0


def runs_today(day: str) -> list[dict]:
    """started_at 或 finished_at 落在指定日期（YYYY-MM-DD 前缀）的刷新记录（trigger 不限）。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM bank_refresh_runs WHERE started_at LIKE ? OR finished_at LIKE ? "
            "ORDER BY started_at DESC, rowid DESC", (f"{day}%", f"{day}%")).fetchall()
    return [dict(r) for r in rows]


def _row_dict(row) -> dict:
    return dict(row) if row is not None else None


def run_payload(row) -> dict | None:
    if row is None:
        return None
    out = dict(row)
    raw = out.get("summary_json")
    if isinstance(raw, str) and raw:
        try:
            out["summary"] = json.loads(raw)
        except Exception:  # noqa: BLE001
            out["summary"] = None
    else:
        out["summary"] = None
    out.pop("summary_json", None)
    return out


def latest_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM bank_refresh_runs ORDER BY started_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
    return _row_dict(row)


def running_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM bank_refresh_runs WHERE status='running' "
            "ORDER BY started_at DESC, rowid DESC LIMIT 1").fetchone()
    return _row_dict(row)


def list_runs(limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM bank_refresh_runs ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (int(limit),)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# bank_watchlist（关注/自选）读写（PUT/DELETE 允许写；GET 只读）
# ---------------------------------------------------------------------------
def list_watchlist() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT market, code, created_at FROM bank_watchlist "
            "ORDER BY created_at, market, code").fetchall()
    return [dict(r) for r in rows]


def watchlist_keys() -> set[tuple[str, str]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT market, code FROM bank_watchlist").fetchall()
    return {(r["market"], r["code"]) for r in rows}


def is_watched(market: str, code: str) -> bool:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM bank_watchlist WHERE market=? AND code=?",
            (market, code)).fetchone()
    return row is not None


def add_watch(market: str, code: str) -> bool:
    """幂等加入关注；返回是否为新加入。"""
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO bank_watchlist(market, code, created_at) VALUES(?,?,?)",
            (market, code, now_iso()))
        return bool(cur.rowcount)


def remove_watch(market: str, code: str) -> bool:
    """幂等移除关注；返回是否原本存在。"""
    with db.connect() as conn:
        cur = conn.execute(
            "DELETE FROM bank_watchlist WHERE market=? AND code=?", (market, code))
        return bool(cur.rowcount)


def watchlist_count() -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM bank_watchlist").fetchone()
    return int(row["n"]) if row else 0


# ---------------------------------------------------------------------------
# 提示徽标（服务端派生、只读；仅数据新鲜且样本充足时给价格结论，只作研究提示）
# ---------------------------------------------------------------------------
DEFAULT_ALERT_PB_PCT = 0.20


def alert_threshold() -> float:
    """PB 低分位阈值（0–1 小数，来自配置 bank_alert_pb_pct，默认 0.20）。"""
    try:
        v = float(get_settings().bank_alert_pb_pct)
    except Exception:  # noqa: BLE001 - 配置不可用/非法 → 默认
        return DEFAULT_ALERT_PB_PCT
    return v if 0.0 <= v <= 1.0 else DEFAULT_ALERT_PB_PCT


def derive_alerts(row: dict, threshold: float | None = None) -> tuple[list[dict], list[str]]:
    """派生 (alerts, alert_notes)。

    - pb_low_percentile：pb_pct_5y 非空且 <= 阈值 且 非 stale（新鲜 + 样本充足才提示）；
    - stale：有快照但 stale=1 → 数据过期/需刷新（不出价格结论）；
    - missing_data：尚无快照 / PB、ROE 缺失；
    - 样本不足（pb_pct_5y 为空）→ 不出价格结论提示，notes 记「近5年PB样本不足」。
    """
    th = alert_threshold() if threshold is None else float(threshold)
    alerts: list[dict] = []
    notes: list[str] = []
    if not row.get("has_data"):
        alerts.append({"code": "missing_data", "label": "尚无快照，请先刷新"})
        return alerts, notes
    if row.get("stale"):
        alerts.append({"code": "stale", "label": "数据已过期，需刷新",
                       "reason": row.get("stale_reason")})
    else:
        pct = row.get("pb_pct_5y")
        if pct is not None and float(pct) <= th:
            alerts.append({
                "code": "pb_low_percentile",
                "label": "PB 处于近5年低位",
                "value": round(float(pct), 4),
                "threshold": th,
                "note": "仅作研究提示，不构成买卖建议",
            })
    missing = [k for k in ("pb", "roe") if row.get(k) is None]
    if missing:
        alerts.append({"code": "missing_data", "label": "PB/ROE 数据缺失",
                       "fields": missing})
    if row.get("pb_pct_5y") is None:
        notes.append("近5年PB样本不足")
    return alerts, notes


def _decorate_row(row: dict, watched: bool, threshold: float) -> dict:
    row["watched"] = bool(watched)
    alerts, notes = derive_alerts(row, threshold)
    row["alerts"] = alerts
    row["alert_notes"] = notes
    return row


# ---------------------------------------------------------------------------
# 只读组装（GET /api/banks/*）
# ---------------------------------------------------------------------------
_METRIC_PUBLIC_NULL_KEYS = (
    "price", "price_date", "market_cap", "market_cap_cny", "pb", "pb_kind", "pe", "pe_kind",
    "roe", "roe_basis", "roe_latest", "roe_latest_basis", "bps", "eps", "eps_ttm",
    "eps_annual", "dps", "payout_ratio", "dividend_yield",
    "report_period", "disclosure_date", "annual_report_period", "annual_disclosure_date",
    "npl_ratio", "provision_coverage", "cet1", "nim", "capital_adequacy", "tier1",
    "fin_currency", "fx_quote_to_fin", "pb_hist_median", "pb_pct_5y", "fetched_at",
)


def _public_row(item: dict, m: dict | None) -> dict:
    row = universe.to_row(item)
    for k in _METRIC_PUBLIC_NULL_KEYS:
        row[k] = m.get(k) if m else None
    if m is None:
        row["has_data"] = False
        row["stale"] = True
        row["stale_reason"] = "尚无快照，请先刷新"
    else:
        row["has_data"] = True
        row["stale"] = bool(m.get("stale"))
        row["stale_reason"] = m.get("stale_reason")
    return row


def _median(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return round(statistics.median(vals), 6) if vals else None


def overview_payload(market: str = "ALL", category: str | None = None,
                     q: str = "", sort: str = "pb", order: str = "asc",
                     watchlist_only: bool = False) -> dict:
    """总览：universe 合并 DB 快照（无数据的标的也列出，字段为 null，诚实空态）。

    watchlist_only=True → 只返回已关注标的（watchlist=1 / watched=1）；
    每行带 ``watched`` / ``alerts`` / ``alert_notes``；payload 带 ``watched_count``。
    """
    market = (market or "ALL").upper()
    scope = [x for x in universe.visible_items() if market in ("ALL", x["market"])]
    db_rows = {(r["market"], r["code"]): r for r in list_metrics()}
    watched_set = watchlist_keys()

    items = scope
    if category:
        items = [x for x in items if x["category"] == category]
    qn = (q or "").strip().lower()
    if qn:
        items = [x for x in items
                 if qn in x["name"].lower() or qn in x["code"].lower()
                 or (x.get("a_code") and qn in x["a_code"].lower())]
    if watchlist_only:
        items = [x for x in items if (x["market"], x["code"]) in watched_set]

    rows = [_public_row(x, db_rows.get((x["market"], x["code"]))) for x in items]

    reverse = (order or "asc").lower() == "desc"

    def sort_key(r: dict):
        v = r.get(sort)
        if v is None or v == "":
            return (1, 0, "")
        if isinstance(v, (int, float)):
            return (0, float(v), "")
        return (0, 0, str(v))

    rows.sort(key=sort_key, reverse=reverse)
    # None/空值始终排在末尾（不受 desc 影响）
    rows.sort(key=lambda r: 1 if (r.get(sort) is None or r.get(sort) == "") else 0)

    threshold = alert_threshold()
    for r in rows:
        _decorate_row(r, (r["market"], r["code"]) in watched_set, threshold)

    with_data = [r for r in rows if r["has_data"]]
    as_of_candidates = [r["price_date"] for r in with_data if r.get("price_date")]
    as_of = max(as_of_candidates) if as_of_candidates else None
    run = latest_run()
    return {
        "market": market,
        "as_of": as_of,
        "generated_at": now_iso(),
        "rows": rows,
        "counts": {
            "rows": len(rows),
            "with_data": len(with_data),
            "stale": sum(1 for r in with_data if r["stale"]),
            "missing": sum(1 for r in rows if not r["has_data"]),
        },
        "watched_count": len(watched_set),
        "alerts_count": sum(1 for r in rows if r["alerts"]),
        "market_counts": universe.market_counts(),
        "category_counts": universe.category_counts(None if market == "ALL" else market),
        "summary": {
            "pb_median": _median([r["pb"] for r in with_data]),
            "dividend_yield_median": _median([r["dividend_yield"] for r in with_data]),
            "roe_median": _median([r["roe"] for r in with_data]),
        },
        "last_run": run_payload(run),
        "bank_us_enabled": universe.us_enabled(),
        "alert_pb_pct": threshold,
        "data_sources": [
            "A股行情：腾讯快照 stock_zh_a_spot_tx（备：东财 stock_zh_a_spot_em）",
            "港股行情：新浪 stock_hk_spot_sina（A+H 备：腾讯 stock_zh_ah_spot_tx）",
            "财务指标：东财 stock_financial_analysis_indicator_em / stock_financial_hk_analysis_indicator_em",
            "分红：巨潮 stock_dividend_cninfo（A）/ 东财 stock_hk_dividend_payout_em（H）",
            "历史 PB/PE 与港股市值：百度股市通 valuation_baidu",
            "汇率：CFETS fx_spot_quote（HKD/CNY）",
        ],
        "quality_note": ("银行专项质量指标（不良率/拨备覆盖率/核心一级资本充足率/净息差）仅 A 股可得；"
                         "港股未获取（null）；PE 口径见 pe_kind；缺失为 null 不写 0。"),
    }


def detail_payload(market: str, code: str) -> dict | None:
    """单只银行：行 + 来源/口径 flags + 历史分位 + watched/alerts。未知标的返回 None。"""
    item = universe.get(market, code)
    if item is None:
        return None
    m = get_metrics(item["market"], item["code"])
    row = _public_row(item, m)
    row["sources"] = (m or {}).get("sources_json")
    row["flags"] = (m or {}).get("flags_json") or []
    row["history"] = history_stats(item["market"], item["code"])
    _decorate_row(row, is_watched(item["market"], item["code"]), alert_threshold())
    return row
