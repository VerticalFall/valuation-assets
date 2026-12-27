# -*- coding: utf-8 -*-
"""GET /api/macro/overview 载荷组装（只读本地 DB，不触网）。

契约要点
- available=false 时字段齐全、数值一律 None、series 为空数组，绝不写 0；
- range=1y|3y|5y 只影响各 series 长度（≤520 点，保留 FOMC 事件日与最新日）；
- 美债/美股/商品各自独立面板与独立日期轴，不做双轴、不混单位；
- 美联储只展示已发生事件（方向/bp/目标区间），不接 FedWatch/概率/预测；
- 金油比 = 伦敦金（美元/盎司）÷ 布伦特（美元/桶），P0；铜金比 P1 不做。
"""
from __future__ import annotations

import math
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

from . import store
from .fetch import SOURCE_LABELS

TZ = ZoneInfo("Asia/Shanghai")
RANGE_YEARS = {"1y": 1, "3y": 3, "5y": 5}
MAX_SERIES_POINTS = 520
# stale：序列落后美市基准 ≥2 个交易日 → stale；恰好落后 1 日 → 黄色提示（可能休市）。
STALE_LAG_TRADING_DAYS = 2
# 08:00（Asia/Shanghai）后、周二至周六仍无当天成功 run → 页面级“今晨尚未刷新”。
MORNING_STALE_TIME = dtime(8, 0)
MORNING_EXPECT_WEEKDAYS = (1, 2, 3, 4, 5)  # Mon=0；1=周二 … 5=周六
US_ANCHOR_SERIES = ("sp500", "nasdaq")

# 抓取报错 → 受影响 series（用于“抓取报错 → 该序列 stale”）。
_ERROR_SERIES = {
    "treasury_csv": ("us_yield_1y", "us_yield_5y", "us_yield_10y", "us_yield_30y"),
    "sina_index_us": ("sp500", "nasdaq"),
    "sina_foreign": ("xau_usd_oz", "brent_usd_bbl", "copper_cents_lb"),
    "sina_forex_diniw": ("dxy",),
    "cboe_vix_csv": ("vix",),
}
_SYMBOL_SERIES = {".INX": "sp500", ".IXIC": "nasdaq",
                  "XAU": "xau_usd_oz", "OIL": "brent_usd_bbl",
                  "HG": "copper_cents_lb"}

GOLD_OIL_FORMULA = "伦敦金（XAU，美元/盎司）÷ 布伦特（OIL，美元/桶）"

COMMODITIES = {
    "xau": {"series": "xau_usd_oz", "label": "伦敦金（XAU 现货）",
            "unit": "美元/盎司", "source": SOURCE_LABELS["sina_foreign"]},
    "brent": {"series": "brent_usd_bbl", "label": "布伦特原油（连续合约）",
              "unit": "美元/桶", "source": SOURCE_LABELS["sina_foreign"]},
    "copper": {"series": "copper_cents_lb", "label": "COMEX 铜（HG）",
               "unit": "美分/磅", "source": SOURCE_LABELS["sina_foreign"]},
    "dxy": {"series": "dxy", "label": "美元指数（DXY）",
            "unit": "点", "source": SOURCE_LABELS["sina_forex_diniw"]},
    "vix": {"series": "vix", "label": "VIX 波动率指数",
            "unit": "点", "source": SOURCE_LABELS["cboe_vix_csv"]},
}

UY = (("us_1y", "us_yield_1y"), ("us_5y", "us_yield_5y"),
      ("us_10y", "us_yield_10y"), ("us_30y", "us_yield_30y"))

DISCLAIMER = ("仅作宏观与外围市场观察，不构成投资建议；"
              "不预测利率、指数或商品走势，不展示胜率/概率。")

NOTES = [
    "美债收益率为美国财政部官方口径（%）；「美债10Y」与市场温度里的中国 10Y 不是同一资产。",
    "美股/商品使用上一完整交易日收盘；北京时间当日的未收盘行已丢弃。",
    "商品口径：伦敦金为现货（美元/盎司）、布伦特为连续合约（美元/桶）、"
    "COMEX 铜为美分/磅；现货与期货不可混用。",
    "金油比 = 伦敦金 ÷ 布伦特，为派生比值，仅作相对变化参考。",
    "只做观察/参考，不预测利率、指数或商品走势，不展示胜率/概率。",
]

SOURCES = {
    "us_yields": SOURCE_LABELS["treasury_csv"],
    "fed": SOURCE_LABELS["federalreserve_openmarket"],
    "equities": SOURCE_LABELS["sina_index_us"],
    "commodities": {
        "realtime_hist": SOURCE_LABELS["sina_foreign"],
        "dxy": SOURCE_LABELS["sina_forex_diniw"],
        "vix": SOURCE_LABELS["cboe_vix_csv"],
    },
}


def _r(v, nd: int = 2):
    if v is None:
        return None
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _today(now: datetime | None = None) -> date:
    return (now or datetime.now(TZ)).date()


def _date_only(v: str | None) -> str | None:
    return v[:10] if v else None


def _year_before(iso: str, years: int) -> str | None:
    try:
        d = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:
        try:
            return d.replace(year=d.year - years, day=28).isoformat()
        except ValueError:
            return None


def us_anchor(last_dates: dict[str, str | None] | None = None) -> str | None:
    """美市基准 = max(sp500 末日, nasdaq 末日)；两者皆缺返回 None。"""
    last_dates = last_dates or {}
    dates = [last_dates.get(key) for key in US_ANCHOR_SERIES]
    dates = [d for d in dates if d]
    return max(dates) if dates else None


def us_calendar(sp_map: dict[str, float] | None,
                nd_map: dict[str, float] | None) -> list[str]:
    """美市交易日历近似 = 标普/纳指日线日期并集（用于“落后几个交易日”）。"""
    return sorted(set(sp_map or {}) | set(nd_map or {}))


def _weekday_lag(series_last: str, anchor: str) -> int:
    try:
        start = date.fromisoformat(series_last[:10])
        end = date.fromisoformat(anchor[:10])
    except (TypeError, ValueError):
        return 0
    if start >= end:
        return 0
    days = 0
    cursor = start
    while cursor < end:
        cursor = date.fromordinal(cursor.toordinal() + 1)
        if cursor.weekday() < 5:  # 无交易日历时按工作日近似（仅兜底）
            days += 1
    return days


def trading_lag(series_last: str | None, anchor: str | None,
                calendar: list[str] | None = None) -> int | None:
    """序列末日落后美市基准的交易日数：0=同步，1=落后 1 日，None=无序列/基准。"""
    if not series_last or not anchor:
        return None
    if series_last[:10] >= anchor[:10]:
        return 0
    days = [d for d in (calendar or []) if series_last[:10] < d <= anchor[:10]]
    if days:
        return len(days)
    return _weekday_lag(series_last, anchor)


def _series_stale(series_last: str | None, anchor: str | None,
                  calendar: list[str], fetch_error: str | None,
                  now: datetime | None = None) -> dict:
    """单序列 stale 判定 → {stale, stale_reason, lag_days, lag_note}。"""
    if fetch_error:
        return {"stale": True,
                "stale_reason": f"最近一次刷新抓取报错（保留旧值）：{fetch_error[:180]}",
                "lag_days": trading_lag(series_last, anchor, calendar),
                "lag_note": None}
    if not series_last:
        return {"stale": True, "stale_reason": "尚无数据",
                "lag_days": None, "lag_note": None}
    lag = trading_lag(series_last, anchor, calendar)
    if lag is None:
        return {"stale": False, "stale_reason": None,
                "lag_days": None, "lag_note": None}
    if lag >= STALE_LAG_TRADING_DAYS:
        return {"stale": True,
                "stale_reason": (f"数据日 {series_last} 落后美市基准 {anchor} "
                                 f"{lag} 个交易日"),
                "lag_days": lag, "lag_note": None}
    if lag == 1:
        return {"stale": False, "stale_reason": None, "lag_days": 1,
                "lag_note": "数据日落后 1 日（可能休市）"}
    return {"stale": False, "stale_reason": None,
            "lag_days": 0, "lag_note": None}


def _morning_expected(now: datetime) -> bool:
    return (now.weekday() in MORNING_EXPECT_WEEKDAYS
            and now.time() >= MORNING_STALE_TIME)


def _fetch_errors_by_series(last_run: dict | None) -> dict[str, str]:
    """最近一次刷新的抓取报错 → {series: 错误摘要}；整次失败则覆盖全部。"""
    if not last_run:
        return {}
    summary = last_run.get("summary") or {}
    errors = summary.get("errors") or []
    if last_run.get("status") == "failed" and not errors:
        text = (last_run.get("error") or "数据源不可用")[:180]
        return {series: text for group in _ERROR_SERIES.values() for series in group}
    out: dict[str, str] = {}
    for err in errors:
        if not isinstance(err, dict):
            continue
        source = err.get("source")
        text = f"{source}: {err.get('error') or '未知错误'}"
        symbol = err.get("symbol")
        if symbol and symbol in _SYMBOL_SERIES:
            out[_SYMBOL_SERIES[symbol]] = text
            continue
        for series in _ERROR_SERIES.get(source, ()):
            out.setdefault(series, text)
    return out


def _is_num(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _downsample(dates: list[str], values: list | None = None,
                keep_dates: set[str] | None = None,
                max_points: int = MAX_SERIES_POINTS) -> list[int]:
    """降采样 ≤ max_points：保首末、全局极值、事件日与桶内极值（VIX 尖峰不丢）。"""
    n = len(dates)
    if n <= max_points:
        return list(range(n))
    core: set[int] = {0, n - 1}
    protected = set(core)
    # 全局最高/最低优先（5Y 窗口极值不允许被均匀抽样抽掉）。
    if values is not None:
        valid = [(i, float(v)) for i, v in enumerate(values[:n]) if _is_num(v)]
        if valid:
            core.add(min(valid, key=lambda p: p[1])[0])
            core.add(max(valid, key=lambda p: p[1])[0])
            protected = set(core)
    index_of = {d: i for i, d in enumerate(dates)}
    for d in sorted(keep_dates or []):
        idx = index_of.get(d)
        if idx is not None:
            core.add(idx)
    if len(core) > max_points:
        # 极端防御：core 超限时保留首末与全局极值，事件日按日期顺序截断。
        extras = sorted(core - protected)
        core = protected | set(extras[: max(0, max_points - len(protected))])
    selected: set[int] = set(core)

    def _fill_bucket_extremes(limit: int) -> None:
        if values is None or limit <= 0:
            return
        buckets = max(1, limit // 2)
        for b in range(buckets):
            lo = int(round(b * (n - 1) / buckets))
            hi = int(round((b + 1) * (n - 1) / buckets))
            segment = [(i, float(values[i])) for i in range(lo, hi + 1)
                       if i < n and _is_num(values[i])]
            if not segment:
                continue
            for idx in (min(segment, key=lambda p: p[1])[0],
                        max(segment, key=lambda p: p[1])[0]):
                if len(selected) >= max_points:
                    return
                selected.add(idx)

    _fill_bucket_extremes(max_points - len(selected))
    if len(selected) < max_points:
        step = (n - 1) / max(max_points - 1, 1)
        for k in range(max_points):
            if len(selected) >= max_points:
                break
            selected.add(int(round(k * step)))
    if len(selected) < max_points:
        for idx in range(n):
            if len(selected) >= max_points:
                break
            selected.add(idx)
    # 保底：首末与全局极值已经在集合中；仅当 keep_dates 超出上限时截断尾部。
    return sorted(selected)


def _slice_pairs(dates: list[str], values: list, start: str | None):
    if start is None:
        return dates, values
    pairs = [(d, v) for d, v in zip(dates, values) if d >= start]
    if not pairs:
        return [], []
    return [p[0] for p in pairs], [p[1] for p in pairs]


def _empty_commodity(key: str) -> dict:
    meta = COMMODITIES[key]
    return {"label": meta["label"], "unit": meta["unit"], "dates": [],
            "values": [], "latest": None, "as_of": None, "available_from": None,
            "source": meta["source"], "stale": True, "stale_reason": "尚无数据",
            "lag_days": None, "lag_note": None}


def _base_payload(range_key: str) -> dict:
    return {
        "available": False,
        "range": range_key,
        "updated_at": None,
        "stale": True,
        "stale_reason": "宏观数据尚未初始化",
        "as_of": {"us": None, "events_verified": None},
        "sources": SOURCES,
        "us_yields": {
            "dates": [], "us_1y": [], "us_5y": [], "us_10y": [], "us_30y": [],
            "latest": {"date": None, "us_1y": None, "us_5y": None,
                       "us_10y": None, "us_30y": None},
            "unit": "%",
            "stale": True,
        },
        "fed": {
            "current": {"low": None, "high": None, "asof": None},
            "events": [], "band": [],
            "source": SOURCE_LABELS["federalreserve_openmarket"],
            "verified_at": None,
        },
        "equities": {
            "dates": [], "sp500": [], "nasdaq": [],
            "latest": {"date": None, "sp500": None, "nasdaq": None},
            "base_note": "窗口内各自首个有效收盘 = 100",
            "base_dates": {"sp500": None, "nasdaq": None},
            "stale": True,
        },
        "commodities": {k: _empty_commodity(k) for k in COMMODITIES},
        "ratios": {"gold_oil": {
            "value": None, "dates": [], "values": [],
            "formula": GOLD_OIL_FORMULA, "as_of": None,
            "available_from": None, "stale": True,
            "stale_reason": "尚无数据", "lag_days": None, "lag_note": None,
        }},
        "refresh": {
            "morning_missing": None,
            "last_success": None,
            "last_run": None,
        },
        "notes": NOTES,
        "disclaimer": DISCLAIMER,
    }


def _build_fed(events: list[dict], *, window_start: str | None,
               today: str, verified_at: str | None) -> dict:
    current = None
    if events:
        last = events[-1]
        current = {"low": _r(last.get("target_low")),
                   "high": _r(last.get("target_high")),
                   "asof": last.get("date")}
    in_window = [e for e in events if e["date"] <= today
                 and (window_start is None or e["date"] >= window_start)]
    band: list[dict] = []
    if window_start:
        prior = [e for e in events if e["date"] <= window_start]
        if prior:
            band.append({"date": prior[-1]["date"],
                         "low": _r(prior[-1].get("target_low")),
                         "high": _r(prior[-1].get("target_high"))})
    for e in in_window:
        band.append({"date": e["date"], "low": _r(e.get("target_low")),
                     "high": _r(e.get("target_high"))})
    return {
        "current": current or {"low": None, "high": None, "asof": None},
        "events": [{
            "date": e["date"],
            "direction": e.get("direction"),
            "change_bp": e.get("change_bp"),
            "target_low": _r(e.get("target_low")),
            "target_high": _r(e.get("target_high")),
        } for e in in_window],
        "band": band,
        "source": SOURCE_LABELS["federalreserve_openmarket"],
        "verified_at": verified_at,
    }


def _run_brief(run: dict | None) -> dict | None:
    if not run:
        return None
    return {"id": run.get("id"), "trigger": run.get("trigger"),
            "status": run.get("status"), "started_at": run.get("started_at"),
            "finished_at": run.get("finished_at"), "error": run.get("error")}


def build_overview(range_key: str = "1y", *, now: datetime | None = None) -> dict:
    if range_key not in RANGE_YEARS:
        raise ValueError("range 应为 1y | 3y | 5y")
    payload = _base_payload(range_key)
    now_dt = now or datetime.now(TZ)
    today = now_dt.date().isoformat()

    events = store.read_events()
    verified_at = store.events_verified_at()
    last_dates = store.last_dates()
    sp_map = store.series_map("sp500")
    nd_map = store.series_map("nasdaq")
    calendar = us_calendar(sp_map, nd_map)
    # 美市基准只取标普/纳指（不把 DXY/VIX 的特有日期当作基准）。
    anchor = us_anchor(last_dates)
    if anchor is None:
        available_dates = [d for d in last_dates.values() if d]
        anchor = max(available_dates) if available_dates else None
    window_start = _year_before(anchor, RANGE_YEARS[range_key]) if anchor else None
    event_dates = {e["date"] for e in events}

    last_run = store.latest_finished_run()
    last_success = store.latest_success_run()
    errors_by_series = _fetch_errors_by_series(last_run)

    payload["as_of"] = {"us": anchor,
                        "events_verified": _date_only(verified_at)}
    payload["fed"] = _build_fed(events, window_start=window_start, today=today,
                                verified_at=_date_only(verified_at))
    payload["refresh"] = {
        "morning_missing": None,
        "last_success": _run_brief(last_success),
        "last_run": _run_brief(last_run),
    }

    stale_reasons: list[str] = []
    if store.count_assets() == 0:
        # 仍返回美联储已发生事件（若有）
        payload["stale_reason"] = "尚无海外/商品行情数据"
        return payload

    payload["available"] = True

    # ---- 页面级：周二至周六 08:00 后当天无成功 run → 今晨尚未刷新 ----
    if _morning_expected(now_dt) and not store.successful_run_on(today):
        msg = "今晨尚未刷新（今日无成功刷新"
        if last_success and last_success.get("finished_at"):
            msg += (f"；最近成功 {last_success.get('trigger') or '—'} "
                    f"{_date_only(last_success.get('finished_at'))}")
        else:
            msg += "；尚无成功记录"
        msg += "）"
        payload["refresh"]["morning_missing"] = True
        stale_reasons.append(msg)

    # ---- 美债 1/5/10/30 ----
    yield_maps = {key: store.series_map(series) for key, series in UY}
    union = sorted(set().union(*[set(m) for m in yield_maps.values()]))
    sliced_dates, _ = _slice_pairs(union, union, window_start)
    downsample_values = [yield_maps["us_10y"].get(d) for d in sliced_dates]
    indices = _downsample(sliced_dates, downsample_values,
                          keep_dates=event_dates)
    us_yields = {
        "dates": [sliced_dates[i] for i in indices],
        "latest": {"date": None, "us_1y": None, "us_5y": None,
                   "us_10y": None, "us_30y": None},
        "unit": "%",
    }
    for key, _series in UY:
        map_ = yield_maps[key]
        us_yields[key] = [_r(map_.get(d), 4) for d in us_yields["dates"]]
    latest_date = None
    for d in reversed(union):
        if all(d in yield_maps[key] for key, _ in UY):
            latest_date = d
            break
    if latest_date is None and union:
        latest_date = union[-1]
    if latest_date:
        us_yields["latest"] = {"date": latest_date, **{
            key: _r(yield_maps[key].get(latest_date), 4) for key, _ in UY}}
    yield_last = latest_date or max(
        (d for d in (last_dates.get(s) for s in _ERROR_SERIES["treasury_csv"]) if d),
        default=None)
    y_err = next((errors_by_series.get(s)
                  for s in _ERROR_SERIES["treasury_csv"]
                  if errors_by_series.get(s)), None)
    y_state = _series_stale(yield_last, anchor, calendar, y_err, now_dt)
    us_yields.update({"stale": y_state["stale"],
                      "stale_reason": y_state["stale_reason"],
                      "lag_days": y_state["lag_days"],
                      "lag_note": y_state["lag_note"]})
    if y_state["stale"] and y_state["stale_reason"]:
        stale_reasons.append("美债：" + y_state["stale_reason"])
    payload["us_yields"] = us_yields

    # ---- 美股（归一化基准由前端按窗口首值计算；API 同时给原始点位）----
    eq_union = sorted(set(sp_map) | set(nd_map))
    eq_dates, _ = _slice_pairs(eq_union, eq_union, window_start)
    eq_values = [sp_map.get(d) for d in eq_dates]
    eq_idx = _downsample(eq_dates, eq_values)
    eq_dates_out = [eq_dates[i] for i in eq_idx]
    sp_base = next((d for d in eq_dates if sp_map.get(d)), None)
    nd_base = next((d for d in eq_dates if nd_map.get(d)), None)
    if sp_base and nd_base and sp_base == nd_base:
        base_note = f"窗口内各自首个有效收盘 = 100（基准日 {sp_base}）"
    else:
        base_note = (f"窗口内各自首个有效收盘 = 100"
                     f"（标普基准日 {sp_base}；纳指基准日 {nd_base}）")
    eq_latest_date = None
    for d in reversed(eq_union):
        if sp_map.get(d) is not None and nd_map.get(d) is not None:
            eq_latest_date = d
            break
    if eq_latest_date is None and eq_union:
        eq_latest_date = eq_union[-1]
    equities = {
        "dates": eq_dates_out,
        "sp500": [_r(sp_map.get(d)) for d in eq_dates_out],
        "nasdaq": [_r(nd_map.get(d)) for d in eq_dates_out],
        "latest": {
            "date": eq_latest_date,
            "sp500": _r(sp_map.get(eq_latest_date)) if eq_latest_date else None,
            "nasdaq": _r(nd_map.get(eq_latest_date)) if eq_latest_date else None,
        },
        "base_note": base_note,
        "base_dates": {"sp500": sp_base, "nasdaq": nd_base},
    }
    eq_err = errors_by_series.get("sp500") or errors_by_series.get("nasdaq")
    eq_state = _series_stale(eq_latest_date, anchor, calendar, eq_err, now_dt)
    equities.update({"stale": eq_state["stale"],
                     "stale_reason": eq_state["stale_reason"],
                     "lag_days": eq_state["lag_days"],
                     "lag_note": eq_state["lag_note"]})
    if eq_state["stale"] and eq_state["stale_reason"]:
        stale_reasons.append("美股：" + eq_state["stale_reason"])
    payload["equities"] = equities

    # ---- 商品（各自独立日期轴与 y 轴；窗口内按桶保极值降采样）----
    commodity_maps: dict[str, dict[str, float]] = {}
    for key, meta in COMMODITIES.items():
        map_ = store.series_map(meta["series"])
        commodity_maps[key] = map_
        dates = sorted(map_)
        sliced, _ = _slice_pairs(dates, dates, window_start)
        values = [map_.get(d) for d in sliced]
        idx = _downsample(sliced, values)
        out_dates = [sliced[i] for i in idx]
        latest_date = dates[-1] if dates else None
        state = _series_stale(latest_date, anchor, calendar,
                              errors_by_series.get(meta["series"]), now_dt)
        if state["stale"] and state["stale_reason"]:
            stale_reasons.append(f"{meta['label']}：{state['stale_reason']}")
        payload["commodities"][key] = {
            "label": meta["label"],
            "unit": meta["unit"],
            "dates": out_dates,
            "values": [_r(map_.get(d)) for d in out_dates],
            "latest": _r(map_.get(latest_date)) if latest_date else None,
            "as_of": latest_date,
            "available_from": dates[0] if dates else None,
            "source": meta["source"],
            "stale": state["stale"],
            "stale_reason": state["stale_reason"],
            "lag_days": state["lag_days"],
            "lag_note": state["lag_note"],
        }

    # ---- 金油比（派生；仅同日双值相除，不插值）----
    xau_map = commodity_maps.get("xau") or {}
    brent_map = commodity_maps.get("brent") or {}
    ratio_dates_all = sorted(set(xau_map) & set(brent_map))
    ratios = [(d, xau_map[d] / brent_map[d]) for d in ratio_dates_all
              if brent_map[d] > 0]
    ratio_dates = [p[0] for p in ratios]
    ratio_values = [p[1] for p in ratios]
    sliced_r_dates, sliced_r_values = _slice_pairs(ratio_dates, ratio_values,
                                                   window_start)
    r_idx = _downsample(sliced_r_dates, sliced_r_values)
    xau_out = payload["commodities"]["xau"]
    brent_out = payload["commodities"]["brent"]
    leg_reasons: list[str] = []
    if xau_out["stale"]:
        leg_reasons.append("黄金腿 stale：" + (xau_out["stale_reason"] or "原因待查"))
    if brent_out["stale"]:
        leg_reasons.append("布伦特腿 stale：" + (brent_out["stale_reason"] or "原因待查"))
    mismatch = xau_out["as_of"] != brent_out["as_of"]
    if mismatch:
        leg_reasons.append(
            f"两腿末日不一致（XAU {xau_out['as_of'] or '—'} / "
            f"布伦特 {brent_out['as_of'] or '—'}）")
    ratio_stale = bool(xau_out["stale"] or brent_out["stale"] or mismatch)
    ratio_lag = [v for v in (xau_out["lag_days"], brent_out["lag_days"])
                 if isinstance(v, int)]
    ratio_lag_note = None
    if not ratio_stale and (xau_out["lag_note"] or brent_out["lag_note"]):
        ratio_lag_note = xau_out["lag_note"] or brent_out["lag_note"]
    payload["ratios"]["gold_oil"] = {
        "value": _r(ratio_values[-1]) if ratio_values else None,
        "dates": [sliced_r_dates[i] for i in r_idx],
        "values": [_r(sliced_r_values[i]) for i in r_idx],
        "formula": GOLD_OIL_FORMULA,
        "as_of": ratio_dates[-1] if ratio_dates else None,
        "available_from": ratio_dates[0] if ratio_dates else None,
        "stale": ratio_stale,
        "stale_reason": "；".join(leg_reasons) or None,
        "lag_days": max(ratio_lag) if ratio_lag else None,
        "lag_note": ratio_lag_note,
    }
    if ratio_stale:
        stale_reasons.append("金油比：" + ("；".join(leg_reasons) or "两腿数据待核"))

    # ---- 顶层 updated_at / stale ----
    payload["updated_at"] = store.max_fetched_at() or verified_at
    if last_run and last_run.get("status") == "failed":
        err = (last_run.get("error") or "数据源不可用")[:200]
        stale_reasons.append(f"最近一次宏观刷新失败（保留旧数据）：{err}")
    payload["stale"] = bool(stale_reasons)
    payload["stale_reason"] = "；".join(dict.fromkeys(stale_reasons)) or None
    return payload
