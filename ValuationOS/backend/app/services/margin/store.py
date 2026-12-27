# -*- coding: utf-8 -*-
"""两市融资余额存储与只读载荷（market_margin_daily）。

原则
- upsert 全程 COALESCE：新 NULL 不覆盖旧值；非正数/缺失不写 0；
- 官方（sse_official / szse_official）优先：金十值不得覆盖官方值；
- total_fin_balance 只在沪/深同日都有正数时由落库后统一重算；
- GET 只读本地 DB/state，不触网；缺口不插值、不补 0。
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ... import db
from ...config import DATA_DIR
from ..volume import stats as volume_stats

TZ = ZoneInfo("Asia/Shanghai")
MARGIN_DIR = DATA_DIR / "margin"

BACKFILL_START = "2021-01-01"
RANGES = ("1y", "3y", "5y")
WINDOW_DAYS = {"1y": 250, "3y": 750, "5y": 1250}
YI = 1e8

SOURCE_LABELS = {"sse_official": "上交所官方", "jin10": "金十"}
SZSE_SOURCE_LABELS = {"szse_official": "深交所官方", "jin10": "金十历史"}

LAG_NOTE = "交易所 T+1 披露（当日收盘后/次一交易日更新）"
DISCLAIMER = ("融资余额为交易所披露的杠杆资金存量（T+1），与成交额（流量）分开展示；"
              "不做同轴叠加，不构成买卖信号，不展示胜率/概率。")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------
# 官方优先：excluded 来源为官方 → 写入；金十来源仅在旧值缺失或旧来源非官方时写入。
_UPSERT_SQL = """
INSERT INTO market_margin_daily(
    date, sse_fin_balance, szse_fin_balance, total_fin_balance,
    sse_source, szse_source, fetched_at)
VALUES(?,?,?,NULL,?,?,?)
ON CONFLICT(date) DO UPDATE SET
    sse_fin_balance=COALESCE(
        CASE WHEN excluded.sse_source='sse_official'
                  OR market_margin_daily.sse_source IS NULL
                  OR market_margin_daily.sse_source!='sse_official'
             THEN excluded.sse_fin_balance END,
        sse_fin_balance),
    sse_source=COALESCE(
        CASE WHEN excluded.sse_source='sse_official'
                  OR market_margin_daily.sse_source IS NULL
             THEN excluded.sse_source END,
        sse_source),
    szse_fin_balance=COALESCE(
        CASE WHEN excluded.szse_source='szse_official'
                  OR market_margin_daily.szse_source IS NULL
                  OR market_margin_daily.szse_source!='szse_official'
             THEN excluded.szse_fin_balance END,
        szse_fin_balance),
    szse_source=COALESCE(
        CASE WHEN excluded.szse_source='szse_official'
                  OR market_margin_daily.szse_source IS NULL
             THEN excluded.szse_source END,
        szse_source),
    fetched_at=COALESCE(excluded.fetched_at, fetched_at)
"""

_TOTAL_SQL = """
UPDATE market_margin_daily
SET total_fin_balance = CASE
    WHEN sse_fin_balance IS NOT NULL AND sse_fin_balance > 0
     AND szse_fin_balance IS NOT NULL AND szse_fin_balance > 0
    THEN sse_fin_balance + szse_fin_balance
    ELSE NULL END
"""


def _valid_balance(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f <= 0:
        return None
    return f


def upsert_daily(rows: list[dict]) -> int:
    """幂等写入（单侧/双侧均可）；返回处理的非空行数。"""
    payload = []
    for r in rows or []:
        day = (r.get("date") or "").strip()
        if not day:
            continue
        sse = _valid_balance(r.get("sse_fin_balance"))
        szse = _valid_balance(r.get("szse_fin_balance"))
        if sse is None and szse is None:
            continue
        payload.append((
            day, sse, szse,
            r.get("sse_source") if sse is not None else None,
            r.get("szse_source") if szse is not None else None,
            r.get("fetched_at") or now_iso(),
        ))
    if not payload:
        return 0
    with db.connect() as conn:
        conn.executemany(_UPSERT_SQL, payload)
        conn.execute(_TOTAL_SQL)
    return len(payload)


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------
def read_daily(*, start: str | None = None, end: str | None = None) -> list[dict]:
    sql = "SELECT * FROM market_margin_daily"
    clauses, args = [], []
    if start:
        clauses.append("date >= ?")
        args.append(start)
    if end:
        clauses.append("date <= ?")
        args.append(end)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY date ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def read_paired(*, start: str | None = None, end: str | None = None) -> list[dict]:
    """仅返回双边同日有效（total 非空）的日期。"""
    rows = read_daily(start=start, end=end)
    return [r for r in rows if _valid_balance(r.get("total_fin_balance"))]


def count_rows() -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM market_margin_daily").fetchone()
    return int(row["c"]) if row else 0


def count_szse_rows() -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM market_margin_daily "
            "WHERE szse_fin_balance IS NOT NULL AND szse_fin_balance > 0").fetchone()
    return int(row["c"]) if row else 0


def count_paired() -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM market_margin_daily "
            "WHERE total_fin_balance IS NOT NULL AND total_fin_balance > 0").fetchone()
    return int(row["c"]) if row else 0


def max_fetched_at() -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(fetched_at) AS t FROM market_margin_daily").fetchone()
    return row["t"] if row else None


def missing_szse_days(start: str = BACKFILL_START) -> list[str]:
    """上交所已有日期集中，深市余额缺失的日期（升序）。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date FROM market_margin_daily "
            "WHERE date >= ? AND sse_fin_balance IS NOT NULL AND sse_fin_balance > 0 "
            "AND (szse_fin_balance IS NULL OR szse_fin_balance <= 0) "
            "ORDER BY date ASC",
            (start,),
        ).fetchall()
    return [r["date"] for r in rows]


# ---------------------------------------------------------------------------
# 期望数据日 / 缺口（T+1）
# ---------------------------------------------------------------------------
def _calendar_cached() -> tuple[list[str] | None, dict]:
    try:
        from ..leek import calendar as trade_cal

        return trade_cal.load_calendar_cached_only()
    except Exception:
        return None, {"ok": False, "stale": True, "source": "none",
                      "note": "交易日历模块不可用"}


def expected_data_day(now: datetime | None = None) -> dict:
    """融资 T+1：应有数据日 = 严格早于今天的最近交易日。

    - 交易日 15:10 拿不到当日融资余额（PM 实测 T+1），15:10 与晚间均以
      前一交易日为应有数据日；次一交易日再前移。
    - 日历缓存不可用时按工作日近似，并在 note 标注。
    """
    now = now or datetime.now(TZ)
    dates, _meta = _calendar_cached()
    if dates:
        try:
            from ..leek import calendar as trade_cal

            last = trade_cal.last_trading_day(now.date())
            if last == now.date():
                last = trade_cal.prev_trading_day(last)
            return {"date": last.isoformat(), "source": "calendar", "note": None}
        except Exception:
            pass
    ref = now.date() - timedelta(days=1)
    while ref.weekday() >= 5:
        ref -= timedelta(days=1)
    return {"date": ref.isoformat(), "source": "weekday",
            "note": "交易日历缓存不可用，按工作日近似（T+1，可能把节假日误计）"}


def missing_recent(recent_n: int = 60, now: datetime | None = None) -> list[str]:
    """最近 recent_n 个交易日（≤应有数据日）中未形成双边合计的日期。"""
    now = now or datetime.now(TZ)
    expected = expected_data_day(now)
    last = expected.get("date")
    if not last:
        return []
    paired = {r["date"] for r in read_paired()}
    dates, _meta = _calendar_cached()
    if dates:
        try:
            from ..leek import calendar as trade_cal

            window = trade_cal.recent_trading_days(recent_n, ref=last)
            if window:
                return [d for d in window if d not in paired]
        except Exception:
            pass
    # 回退：最近 SSE 日期窗口
    sse_dates = [r["date"] for r in read_daily(end=last)
                 if _valid_balance(r.get("sse_fin_balance"))]
    return [d for d in sse_dates[-recent_n:] if d not in paired]


def health(now: datetime | None = None) -> dict:
    rows = read_daily()
    sse_rows = [r for r in rows if _valid_balance(r.get("sse_fin_balance"))]
    szse_rows = [r for r in rows if _valid_balance(r.get("szse_fin_balance"))]
    paired = [r for r in rows if _valid_balance(r.get("total_fin_balance"))]
    sse_set = {r["date"] for r in sse_rows}
    szse_set = {r["date"] for r in szse_rows}
    missing_total = [d for d in sorted(sse_set) if d >= BACKFILL_START
                     and d not in szse_set]
    latest_pair = paired[-1] if paired else None
    source_sse = (latest_pair or {}).get("sse_source")
    if not source_sse and sse_rows:
        source_sse = sse_rows[-1].get("sse_source")
    source_szse = (latest_pair or {}).get("szse_source")
    if not source_szse and szse_rows:
        source_szse = szse_rows[-1].get("szse_source")
    return {
        "paired_days": len(paired),
        "row_count": len(rows),
        "last_date": latest_pair["date"] if latest_pair else None,
        "sse_last_date": sse_rows[-1]["date"] if sse_rows else None,
        "szse_last_date": szse_rows[-1]["date"] if szse_rows else None,
        "missing_recent": missing_recent(60, now),
        "backfill_remaining": len(missing_total),
        "missing_szse_total": len(missing_total),
        "source_sse": source_sse,
        "source_szse": source_szse,
        "updated_at": max_fetched_at(),
    }


# ---------------------------------------------------------------------------
# 运行信息（volume_refresh_runs 的 margin 阶段摘要；只读）
# ---------------------------------------------------------------------------
def latest_volume_margin_summary() -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT summary_json FROM volume_refresh_runs "
                "WHERE status!='running' ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        if not row or not row["summary_json"]:
            return None
        summary = json.loads(row["summary_json"])
        margin = summary.get("margin")
        return margin if isinstance(margin, dict) else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# state.json（运维排障；GET 读取其中的校验结论，不触网）
# ---------------------------------------------------------------------------
def ensure_dir() -> None:
    MARGIN_DIR.mkdir(parents=True, exist_ok=True)


def _atomic_write_json(path: Path, payload) -> None:
    ensure_dir()
    fd, tmp_name = tempfile.mkstemp(prefix=".margin-", suffix=".json",
                                    dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def write_state(payload: dict) -> None:
    try:
        _atomic_write_json(MARGIN_DIR / "state.json", payload)
    except Exception:
        pass


def read_state() -> dict | None:
    try:
        path = MARGIN_DIR / "state.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# overview 载荷
# ---------------------------------------------------------------------------
def _r(v, nd: int = 1):
    if v is None:
        return None
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _yi(v):
    if v is None:
        return None
    try:
        return round(float(v) / YI, 1)
    except (TypeError, ValueError):
        return None


def _year_before(iso: str, years: int) -> str | None:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return None
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:  # 2/29
        try:
            return d.replace(year=d.year - years, day=28).isoformat()
        except ValueError:
            return None


def _change_vs(dates: list[str], values: list[float], years: int) -> tuple[float | None, float | None]:
    """相对 N 年前同日（非交易日取不晚于该日的最近值）的绝对/百分比变化。"""
    if not dates or not values:
        return None, None
    target = _year_before(dates[-1], years)
    if not target:
        return None, None
    idx = None
    for i in range(len(dates) - 1, -1, -1):
        if dates[i] <= target:
            idx = i
            break
    if idx is None:
        return None, None
    base = values[idx]
    if base is None or base <= 0:
        return None, None
    diff = values[-1] - base
    return diff, diff / base * 100.0


def _validation_note(validation: dict | None, backfill_remaining: int,
                     missing_recent_days: list[str]) -> str:
    parts: list[str] = []
    if validation:
        checked = int(validation.get("checked") or 0)
        mismatches = validation.get("mismatches") or []
        if checked <= 0:
            parts.append("金十与交易所官方重叠日校验尚无重叠样本")
        elif not mismatches:
            parts.append(f"金十历史与交易所官方重叠 {checked} 日校验一致")
        else:
            parts.append(f"重叠 {checked} 日中 {len(mismatches)} 日存在差异，"
                         "已采用交易所官方值")
    else:
        parts.append("金十历史与官方重叠日校验尚未执行")
    if backfill_remaining > 0:
        parts.append(f"深市历史回补剩余 {backfill_remaining} 个交易日"
                     "（后台断点续跑，不插值）")
    else:
        parts.append("深市历史回补已完成")
    if missing_recent_days:
        parts.append(f"近 60 个交易日缺失 {len(missing_recent_days)} 天")
    else:
        parts.append("近 60 个交易日无缺失")
    return "；".join(parts)


def _base_payload(range_key: str) -> dict:
    return {
        "available": False,
        "range": range_key,
        "as_of": None,
        "updated_at": None,
        "stale": True,
        "stale_reason": "融资余额数据尚未初始化",
        "source": None,
        "lag_note": LAG_NOTE,
        "latest": {
            "total_yi": None, "sse_yi": None, "szse_yi": None,
            "chg_1y_pct": None, "chg_5y_pct": None,
            "chg_1y_yi": None, "chg_5y_yi": None,
            "pct_1y": None, "pct_3y": None, "pct_5y": None,
        },
        "series": {"dates": [], "total_yi": [], "sse_yi": [], "szse_yi": []},
        "quality": {
            "last_date": None, "sse_last_date": None, "szse_last_date": None,
            "missing_recent": [], "backfill_remaining": None,
            "source_sse": None, "source_szse": None,
            "validation_note": "尚无数据", "paired_days": 0,
        },
        "disclaimer": DISCLAIMER,
    }


def build_overview(range_key: str = "1y", *, now: datetime | None = None) -> dict:
    if range_key not in RANGES:
        raise ValueError("range 应为 1y | 3y | 5y")
    payload = _base_payload(range_key)
    rows = read_paired()
    try:
        h = health(now=now)
    except Exception:
        h = {"last_date": None, "sse_last_date": None, "szse_last_date": None,
             "missing_recent": [], "backfill_remaining": None,
             "source_sse": None, "source_szse": None, "paired_days": 0}
    payload["quality"].update({
        "last_date": h.get("last_date"),
        "sse_last_date": h.get("sse_last_date"),
        "szse_last_date": h.get("szse_last_date"),
        "missing_recent": h.get("missing_recent") or [],
        "backfill_remaining": h.get("backfill_remaining"),
        "source_sse": h.get("source_sse"),
        "source_szse": h.get("source_szse"),
        "paired_days": h.get("paired_days") or 0,
    })

    if not rows:
        margin_summary = latest_volume_margin_summary()
        if margin_summary and margin_summary.get("errors"):
            payload["stale_reason"] = (
                "尚无融资数据；最近一次融资刷新失败（保留旧值）："
                + str((margin_summary.get("errors") or [{}])[0].get("error"))[:200])
        payload["quality"]["validation_note"] = _validation_note(
            (read_state() or {}).get("last_validation"),
            h.get("backfill_remaining") or 0, h.get("missing_recent") or [])
        return payload

    values = [float(r["total_fin_balance"]) for r in rows]
    dates = [r["date"] for r in rows]
    latest = rows[-1]
    i_last = len(rows) - 1

    chg_1y_yi, chg_1y_pct = _change_vs(dates, values, 1)
    chg_5y_yi, chg_5y_pct = _change_vs(dates, values, 5)

    payload["available"] = True
    payload["as_of"] = latest["date"]
    payload["updated_at"] = max_fetched_at() or latest.get("fetched_at")
    sse_src = latest.get("sse_source")
    szse_src = latest.get("szse_source")
    payload["source"] = "；".join(p for p in (
        f"沪：{SOURCE_LABELS.get(sse_src, sse_src or '未知')}",
        f"深：{SZSE_SOURCE_LABELS.get(szse_src, szse_src or '未知')}") if p)
    payload["latest"] = {
        "total_yi": _yi(latest.get("total_fin_balance")),
        "sse_yi": _yi(latest.get("sse_fin_balance")),
        "szse_yi": _yi(latest.get("szse_fin_balance")),
        "chg_1y_pct": _r(chg_1y_pct),
        "chg_5y_pct": _r(chg_5y_pct),
        "chg_1y_yi": _yi(chg_1y_yi),
        "chg_5y_yi": _yi(chg_5y_yi),
        "pct_1y": _r(volume_stats.pct_rank_prior(values, i_last, 250)),
        "pct_3y": _r(volume_stats.pct_rank_prior(values, i_last, 750)),
        "pct_5y": _r(volume_stats.pct_rank_prior(values, i_last, 1250)),
    }

    # range：1y/3y 按日历截取；5y = 全部回补窗口（≥5 年，验收 paired 1,438 天）
    if range_key == "5y":
        sliced = rows
    else:
        years = 1 if range_key == "1y" else 3
        start_date = _year_before(latest["date"], years)
        sliced = [r for r in rows if start_date is None or r["date"] >= start_date]
    # 长区间降采样 ≤520 点（保留首尾与最新）；全量 paired_days 见 quality
    indices = volume_stats.downsample_indices(len(sliced), max_points=520)
    sliced = [sliced[i] for i in indices]
    payload["series"] = {
        "dates": [r["date"] for r in sliced],
        "total_yi": [_yi(r.get("total_fin_balance")) for r in sliced],
        "sse_yi": [_yi(r.get("sse_fin_balance")) for r in sliced],
        "szse_yi": [_yi(r.get("szse_fin_balance")) for r in sliced],
    }

    state = read_state() or {}
    payload["quality"]["validation_note"] = _validation_note(
        state.get("last_validation"), h.get("backfill_remaining") or 0,
        h.get("missing_recent") or [])

    # stale：T+1 应有数据日；最近一次融资刷新失败也显式提示
    expected = expected_data_day(now)
    exp = expected.get("date")
    reasons: list[str] = []
    behind = bool(exp and latest["date"] < exp)
    if behind:
        reasons.append(f"融资数据日 {latest['date']}，按 T+1 应更新至 {exp}")
    margin_summary = latest_volume_margin_summary()
    run_failed = bool(margin_summary and margin_summary.get("status") == "failed")
    if run_failed:
        errs = margin_summary.get("errors") or []
        err = errs[0].get("error") if errs and isinstance(errs[0], dict) else None
        reasons.append("最近一次融资刷新失败（保留旧数据）："
                       + str(err or "数据源不可用")[:200])
    elif margin_summary and margin_summary.get("errors"):
        errs = margin_summary.get("errors") or []
        err = errs[0].get("error") if errs and isinstance(errs[0], dict) else None
        payload["quality"]["validation_note"] += (
            "；最近一次融资刷新降级：" + str(err or "部分数据源不可用")[:120])
    if expected.get("note"):
        reasons.append(expected["note"])
    payload["stale"] = bool(behind or run_failed)
    payload["stale_reason"] = "；".join(reasons) or None
    return payload
