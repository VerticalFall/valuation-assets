# -*- coding: utf-8 -*-
"""A股交易日历：akshare 新浪交易日历 + 本地缓存（backend/data/cache/trade_calendar.json）。"""
from __future__ import annotations

import bisect
import json
from datetime import date, datetime
from pathlib import Path

from ...config import DATA_DIR

CACHE_FILE = DATA_DIR / "cache" / "trade_calendar.json"

_sorted_dates: list[str] | None = None
_date_set: set[str] | None = None


def _load_cache() -> dict | None:
    if not CACHE_FILE.exists():
        return None
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_calendar(force_refresh: bool = False) -> list[str]:
    """返回升序 ISO 日期列表；缓存 30 天自动刷新，刷新失败用旧缓存。"""
    global _sorted_dates, _date_set
    if _sorted_dates is not None and not force_refresh:
        return _sorted_dates

    cached = _load_cache()
    fresh = False
    if cached and not force_refresh:
        try:
            updated = datetime.fromisoformat(cached["updated"])
            fresh = (datetime.now() - updated).days < 30
        except Exception:
            fresh = False

    if not fresh:
        try:
            import akshare as ak

            df = ak.tool_trade_date_hist_sina()
            dates = sorted(str(d) for d in df["trade_date"].astype(str))
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            CACHE_FILE.write_text(
                json.dumps({"updated": datetime.now().isoformat(timespec="seconds"), "dates": dates},
                           ensure_ascii=False),
                encoding="utf-8",
            )
            cached = {"dates": dates}
        except Exception:
            if not cached or not cached.get("dates"):
                raise RuntimeError("交易日历获取失败且无本地缓存，请检查网络或 akshare") from None

    dates = sorted(cached["dates"])
    _sorted_dates = dates
    _date_set = set(dates)
    return dates


def is_trading_day(d: date | str) -> bool:
    load_calendar()
    iso = d.isoformat() if isinstance(d, date) else str(d)
    return iso in (_date_set or set())


def last_trading_day(ref: date | str | None = None) -> date:
    """≤ ref 的最近交易日。ref 缺省为今天。"""
    load_calendar()
    iso = ref.isoformat() if isinstance(ref, date) else (ref or date.today().isoformat())
    dates = _sorted_dates or []
    idx = bisect.bisect_right(dates, iso) - 1
    if idx < 0:
        raise ValueError(f"{iso} 早于交易日历起点")
    return date.fromisoformat(dates[idx])


def prev_trading_day(d: date | str) -> date:
    """严格早于 d 的最近交易日。"""
    load_calendar()
    iso = d.isoformat() if isinstance(d, date) else str(d)
    dates = _sorted_dates or []
    idx = bisect.bisect_left(dates, iso) - 1
    if idx < 0:
        raise ValueError(f"{iso} 之前无交易日")
    return date.fromisoformat(dates[idx])


def recent_trading_days(n: int, ref: date | str | None = None) -> list[str]:
    """≤ ref 的最近 n 个交易日（升序，含 ref 当天若为交易日）。"""
    load_calendar()
    iso = ref.isoformat() if isinstance(ref, date) else (ref or date.today().isoformat())
    dates = _sorted_dates or []
    idx = bisect.bisect_right(dates, iso)
    return dates[max(0, idx - n): idx]
