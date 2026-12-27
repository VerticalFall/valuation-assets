# -*- coding: utf-8 -*-
"""市场位置温度（沪深300 五因子）与红利温度（同一把尺子）。

本地冻结口径（PM 定调，docs/product-loop/20261210-004640/01-pm-review.md）：

- ``pos = (close - min750) / (max750 - min750) * 100``，权重 30%；
- ``ma = clamp(50 + 2.5 * (close/MA250 - 1) * 100, 0, 100)``，权重 20%；
- ``mom = clamp(50 + 2 * 60日涨跌幅%, 0, 100)``，权重 15%；
- ``val = 10 年窗口内 PE(TTM) <= 当前值的占比``，权重 25%；
- ``heat = 5 日平滑(amount / 20 日均 amount) 在近 750 日原始比值中的分位``，
  权重 10%；
- ``temp = 0.3pos + 0.2ma + 0.15mom + 0.25val + 0.1heat``。

区间：0–25 钻石底/低估值；25–45 婴儿底/偏低；45–65 中性；65–85 偏高/偏热；
85–100 地球顶/高估值。文案仅为“位置标注/研究参考”，不构成买卖建议。

本模块只含纯函数、akshare 薄包装与快照组装；GET 不走这里，只由刷新调用。
"""
from __future__ import annotations

import logging
import math
import time
from bisect import bisect_left
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger("valuationos.market")
TZ = ZoneInfo("Asia/Shanghai")

# ---------------------------------------------------------------------------
# 常量（PM 冻结口径）
# ---------------------------------------------------------------------------
BENCHMARK_CODE = "000300"
BENCHMARK_NAME = "沪深300"
BENCHMARK_PUBLISHER = "中证指数有限公司"
HS300_FETCH_START = "20050101"

WEIGHTS = {"pos": 0.30, "ma": 0.20, "mom": 0.15, "val": 0.25, "heat": 0.10}
WEIGHTS_PCT = {"pos": 30, "ma": 20, "mom": 15, "val": 25, "heat": 10}

POS_WINDOW = 750
MA_WINDOW = 250
MOM_LAG = 60
HEAT_MA_WINDOW = 20
HEAT_SMOOTH_WINDOW = 5
HEAT_RANK_WINDOW = 750
VAL_YEARS = 10
MIN_VAL_SAMPLES = 750

SERIES_COMPUTE_DAYS = 1260     # 约 5 年，用于火花线/长图（≤260 点降采样）
SERIES_POINTS = 260
STALE_DAYS = 5                 # 数据日距今天超过该天数 → stale（红利任务同口径）

BOND_SOURCE = "akshare bond_zh_us_yield_em（中国国债收益率10年）"
HS300_SOURCE = "中证指数 index_hist_csindex(000300)（日线/滚动PE/成交金额）"

# 网站参考值：只作参考并标日期，绝不冒充本地实时
SITE_REFERENCE = {
    "site_temp": 36.4,
    "site_date": "2026-12-09",
    "url": "https://jzzglod.site/api/market/position",
    "note": "外部网站参考值（标注日期），非本站实时复算；本站以本地五因子为准",
}

# 历史顶底（来源：网站 api/market/top-bottom，抓取于 2026-12-09）
# close/temp 为该来源的历史回测值（HS300 收盘），仅作历史参考，非买卖信号。
HISTORY_MARKERS: list[dict] = [
    {"date": "2007-10-16", "close": 5877.0, "temp": 95.3, "kind": "top",
     "label": "2007 摘熟苹果（上证 6124）"},
    {"date": "2008-11-04", "close": 1628.0, "temp": 8.4, "kind": "bottom",
     "label": "2008 金融危机底"},
    {"date": "2012-01-06", "close": None, "temp": None, "kind": "view",
     "label": "2012 钻石底（大霄观点，上证 2132）"},
    {"date": "2015-06-08", "close": 5354.0, "temp": 90.1, "kind": "top",
     "label": "2015 地球顶（上证 5178）"},
    {"date": "2016-01-28", "close": 2854.0, "temp": 16.8, "kind": "bottom",
     "label": "2016 熔断底"},
    {"date": "2019-01-03", "close": 2965.0, "temp": 18.2, "kind": "bottom",
     "label": "2019 钻石底"},
    {"date": "2021-02-10", "close": 5808.0, "temp": 87.7, "kind": "top",
     "label": "2021 核心资产顶"},
    {"date": "2022-10-31", "close": 3509.0, "temp": 13.2, "kind": "bottom",
     "label": "2022 市场底"},
    {"date": "2024-02-02", "close": 3180.0, "temp": 16.7, "kind": "bottom",
     "label": "2024 流动性底"},
]
MARKER_SOURCE = "jzzglod.site/api/market/top-bottom（抓取于 2026-12-09）"
MARKER_NOTE = "历史参考，非买卖信号；顶部/底部是区域不是点；上证点位仅出现在文字标签"
MARKER_DISCLAIMER = "历史数据标注，不构成投资建议"

ZONE_ROWS = (
    (0.0, 25.0, "diamond_bottom", "钻石底/低估值", "0-25", "cold"),
    (25.0, 45.0, "infant_bottom", "婴儿底/偏低", "25-45", "cool"),
    (45.0, 65.0, "neutral", "中性", "45-65", "mid"),
    (65.0, 85.0, "warm", "偏高/偏热", "65-85", "warm"),
    (85.0, 100.0, "earth_top", "地球顶/高估值", "85-100", "hot"),
)


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _sleep(seconds: float = 0.4) -> None:
    try:
        time.sleep(seconds)
    except Exception:
        pass


def _retry(fn, *, attempts: int = 2, delay: float = 1.5, label: str = "upstream"):
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - 上游异常统一重试
            last = exc
            log.warning("%s 请求失败（第 %s 次）：%s", label, i + 1, exc)
            if i + 1 < attempts:
                time.sleep(delay)
    raise last  # type: ignore[misc]


# ---------------------------------------------------------------------------
# akshare 薄包装（测试可 monkeypatch；GET 不触网）
# ---------------------------------------------------------------------------
def fetch_hs300_daily(start: str = HS300_FETCH_START, end: str | None = None):
    import akshare as ak

    end = end or datetime.now(TZ).strftime("%Y%m%d")
    return ak.index_hist_csindex(symbol=BENCHMARK_CODE, start_date=start,
                                 end_date=end)


def fetch_bond_yield():
    import akshare as ak

    return ak.bond_zh_us_yield_em()


# ---------------------------------------------------------------------------
# 解析（列名按 2026-12-10 实测）
# ---------------------------------------------------------------------------
def _iso(v) -> str | None:
    if v is None:
        return None
    try:
        if isinstance(v, datetime):
            return v.date().isoformat()
        if isinstance(v, date):
            return v.isoformat()
        s = str(v).strip()
        if not s or s.lower() in ("nan", "nat", "none"):
            return None
        return s[:10]
    except Exception:
        return None


def _num(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _find_column(columns, keywords: tuple[str, ...]) -> str | None:
    for col in columns:
        name = str(col)
        if all(k in name for k in keywords):
            return col
    return None


def parse_index_daily(df) -> list[dict]:
    """index_hist_csindex → [{date, close, pe_ttm, amount}]（升序）。

    成交金额列缺失时 amount=None（明确降级，不伪造）。
    """
    if df is None or len(df) == 0:
        return []
    columns = list(df.columns)
    amount_col = _find_column(columns, ("成交金额",))
    if amount_col is None:
        amount_col = _find_column(columns, ("成交额",))
    out = []
    for _, row in df.iterrows():
        d = _iso(row.get("日期"))
        close = _num(row.get("收盘"))
        if not d or close is None:
            continue
        out.append({
            "date": d,
            "close": close,
            "pe_ttm": _num(row.get("滚动市盈率")),
            "amount": _num(row.get(amount_col)) if amount_col is not None else None,
        })
    out.sort(key=lambda r: r["date"])
    return out


def parse_hs300_daily(df) -> list[dict]:
    return parse_index_daily(df)


def parse_bond_yield(df) -> dict | None:
    """bond_zh_us_yield_em → 最新非空 10Y 中国国债 {date, value}。"""
    if df is None or len(df) == 0:
        return None
    latest: dict | None = None
    for _, row in df.iterrows():
        d = _iso(row.get("日期"))
        v = _num(row.get("中国国债收益率10年"))
        if not d or v is None:
            continue
        if latest is None or d > latest["date"]:
            latest = {"date": d, "value": round(v, 4)}
    return latest


# ---------------------------------------------------------------------------
# 纯函数：五因子
# ---------------------------------------------------------------------------
def prepare_context(rows: list[dict]) -> dict:
    """把日线行预计算为因子上下文（dates/closes/pes/amounts/ratios/smooth）。"""
    rows = sorted(rows, key=lambda r: r["date"])
    dates = [date.fromisoformat(r["date"]) for r in rows]
    closes = [_num(r.get("close")) for r in rows]
    pes = [_num(r.get("pe_ttm")) for r in rows]
    amounts = [_num(r.get("amount")) for r in rows]
    ratios, smooth = heat_series(amounts)
    return {
        "rows": rows, "dates": dates, "closes": closes, "pes": pes,
        "amounts": amounts, "ratios": ratios, "smooth": smooth,
    }


def heat_series(amounts: list[float | None]) -> tuple[list, list]:
    """成交热度中间序列。

    ratio[i] = amount[i] / 20 日均额（含当日）；null 传播。
    smooth[i] = 最近 5 个 ratio 的均值（含当日）。
    """
    n = len(amounts)
    ratios: list[float | None] = [None] * n
    for i in range(HEAT_MA_WINDOW - 1, n):
        win = amounts[i - HEAT_MA_WINDOW + 1:i + 1]
        if amounts[i] is None or any(x is None for x in win):
            continue
        mean = sum(win) / HEAT_MA_WINDOW
        if mean > 0:
            ratios[i] = amounts[i] / mean
    smooth: list[float | None] = [None] * n
    for i in range(HEAT_MA_WINDOW + HEAT_SMOOTH_WINDOW - 2, n):
        win = ratios[i - HEAT_SMOOTH_WINDOW + 1:i + 1]
        if any(x is None for x in win):
            continue
        smooth[i] = sum(win) / HEAT_SMOOTH_WINDOW
    return ratios, smooth


def factor_pos(closes: list[float | None], idx: int,
               window: int = POS_WINDOW) -> float | None:
    if idx < 0:
        idx += len(closes)
    if idx < window - 1:
        return None
    win = closes[idx - window + 1:idx + 1]
    if any(v is None for v in win):
        return None
    lo, hi = min(win), max(win)
    if hi <= lo:
        return None
    return (closes[idx] - lo) / (hi - lo) * 100


def _clamp(v: float) -> float:
    return max(0.0, min(100.0, v))


def factor_ma(closes: list[float | None], idx: int,
              window: int = MA_WINDOW) -> float | None:
    if idx < 0:
        idx += len(closes)
    if idx < window - 1:
        return None
    win = closes[idx - window + 1:idx + 1]
    if any(v is None for v in win):
        return None
    ma = sum(win) / window
    if ma <= 0:
        return None
    return _clamp(50 + 2.5 * (closes[idx] / ma - 1) * 100)


def factor_mom(closes: list[float | None], idx: int,
               lag: int = MOM_LAG) -> float | None:
    if idx < 0:
        idx += len(closes)
    if idx < lag:
        return None
    base = closes[idx - lag]
    if base is None or base <= 0 or closes[idx] is None:
        return None
    return _clamp(50 + 2 * (closes[idx] / base - 1) * 100)


def factor_val(ctx: dict, idx: int, years: int = VAL_YEARS) -> float | None:
    """10 年窗口 PE(TTM) 中 <= 当前值的占比（%）。样本不足 → None。"""
    if idx < 0:
        idx += len(ctx["dates"])
    cur = ctx["pes"][idx]
    if cur is None:
        return None
    cutoff = ctx["dates"][idx] - timedelta(days=int(365.25 * years))
    lo = bisect_left(ctx["dates"], cutoff)
    vals = [p for p in ctx["pes"][lo:idx + 1] if p is not None]
    if len(vals) < MIN_VAL_SAMPLES:
        return None
    return sum(1 for v in vals if v <= cur) / len(vals) * 100


def factor_heat(ctx: dict, idx: int, window: int = HEAT_RANK_WINDOW) -> float | None:
    """5 日平滑比值在近 750 日原始比值分布中的分位（%）。"""
    if idx < 0:
        idx += len(ctx["ratios"])
    cur = ctx["smooth"][idx]
    if cur is None:
        return None
    start = max(0, idx - window + 1)
    raw = [r for r in ctx["ratios"][start:idx + 1] if r is not None]
    if len(raw) < window:
        return None
    return sum(1 for r in raw if r < cur) / len(raw) * 100


def compute_factors(rows_or_ctx, idx: int | None = None,
                    *, ctx: dict | None = None) -> dict:
    """计算五因子；任一因子样本不足 → None（不写 0）。"""
    if ctx is None:
        if isinstance(rows_or_ctx, dict) and "ratios" in rows_or_ctx:
            ctx = rows_or_ctx
        else:
            ctx = prepare_context(rows_or_ctx)
    n = len(ctx["dates"])
    if idx is None:
        idx = n - 1
    if idx < 0:
        idx += n
    if not (0 <= idx < n):
        return {k: None for k in WEIGHTS}
    return {
        "pos": factor_pos(ctx["closes"], idx),
        "ma": factor_ma(ctx["closes"], idx),
        "mom": factor_mom(ctx["closes"], idx),
        "val": factor_val(ctx, idx),
        "heat": factor_heat(ctx, idx),
    }


def compute_temperature(factors: dict) -> float | None:
    """五因子加权；任一缺失 → None（不造假）。"""
    total = 0.0
    for key, weight in WEIGHTS.items():
        v = factors.get(key)
        if v is None:
            return None
        total += v * weight
    return total


def contributions_of(factors: dict) -> dict:
    out = {}
    for key, weight in WEIGHTS.items():
        v = factors.get(key)
        out[key] = round(v * weight, 2) if v is not None else None
    return out


def zone_for(temp: float | None) -> dict | None:
    if temp is None:
        return None
    t = max(0.0, min(100.0, float(temp)))
    row = ZONE_ROWS[-1]
    for r in ZONE_ROWS:
        if t < r[1]:
            row = r
            break
    _, max_v, key, label, rng, state = row
    return {"key": key, "label": label, "range": rng, "state": state,
            "state_token": f"--color-state-{state}",
            "advice": "位置标注/研究参考，不构成买卖建议"}


def equity_bond_spread(pe_ttm: float | None, bond_yield: float | None) -> float | None:
    """股债利差 = 盈利收益率(1/PE*100) - 10Y 国债收益率（百分点）。"""
    if pe_ttm is None or pe_ttm <= 0 or bond_yield is None:
        return None
    return round(1 / pe_ttm * 100 - bond_yield, 2)


def earnings_yield(pe_ttm: float | None) -> float | None:
    if pe_ttm is None or pe_ttm <= 0:
        return None
    return round(1 / pe_ttm * 100, 2)


# ---------------------------------------------------------------------------
# 序列 / 降采样
# ---------------------------------------------------------------------------
def downsample_indices(n: int, points: int,
                       priority: tuple[int, ...] = ()) -> list[int]:
    """把 n 个下标降采样到 ≤points，保留首尾与 priority（如极值）。"""
    if n <= 0:
        return []
    points = max(2, min(int(points), n))
    required = {0, n - 1}
    for p in priority:
        try:
            p = int(p)
        except (TypeError, ValueError):
            continue
        if 0 <= p < n:
            required.add(p)
    if len(required) > points:
        required = {0, n - 1}
    keep = set(required)
    remaining = points - len(keep)
    if remaining > 0:
        candidates = sorted({
            round(k * (n - 1) / (remaining + 1))
            for k in range(1, remaining + 1)
        })
        for c in candidates:
            if len(keep) >= points:
                break
            if c not in keep:
                keep.add(c)
    fill = 0
    while len(keep) < points and fill < n:
        if fill not in keep:
            keep.add(fill)
        fill += 1
    return sorted(keep)


def temperature_series(ctx: dict, days: int = SERIES_COMPUTE_DAYS) -> list[dict]:
    """计算最近 days 个交易日的温度序列（升序）。"""
    rows = ctx["rows"]
    n = len(rows)
    start = max(0, n - int(days))
    out = []
    for idx in range(start, n):
        factors = compute_factors(None, idx, ctx=ctx)
        temp = compute_temperature(factors)
        if temp is None:
            continue
        out.append({
            "date": rows[idx]["date"],
            "close": ctx["closes"][idx],
            "pe_ttm": ctx["pes"][idx],
            "temp": round(temp, 2),
        })
    return out


def marker_stats() -> dict:
    tops = [m["temp"] for m in HISTORY_MARKERS if m["kind"] == "top"
            and m["temp"] is not None]
    bottoms = [m["temp"] for m in HISTORY_MARKERS if m["kind"] == "bottom"
               and m["temp"] is not None]
    return {
        "top_avg": round(sum(tops) / len(tops), 1) if tops else None,
        "bottom_avg": round(sum(bottoms) / len(bottoms), 1) if bottoms else None,
        "tops": len(tops), "bottoms": len(bottoms),
    }


def build_vanes(pe_ttm: float | None, factors: dict | None,
                asof: str | None,
                national_team: dict | None = None) -> list[dict]:
    """四大风向标（本地 2/4）：汇金/国家队、整体 PE；增减持/社保灰显未接入。

    不引用外部网站的定性值；国家队仅用本地 ETF 份额推算摘要。
    """
    val = (factors or {}).get("val")
    pe_zone = zone_for(val)
    nt = national_team or {}
    cum_net = _num(nt.get("cum_net"))
    nt_ok = bool(nt.get("available")) and cum_net is not None
    vanes = [
        {
            "key": "huijin_national_team",
            "label": "汇金/国家队",
            "status": "ok" if nt_ok else "unavailable",
            "value": cum_net,
            "unit": "亿元",
            "direction": ("up" if cum_net > 0 else "down")
                         if nt_ok else None,
            "text": (f"沪市 11 只累计净申购 {cum_net:+.1f} 亿元 · "
                     "资金流入/增持（ETF 份额推算）") if nt_ok else "未取得本地摘要",
            "asof": nt.get("share_date") if nt_ok else None,
            "source": "/api/national-team/latest（沪市 11 只 / 2026-07-01 起）"
                      if nt_ok else None,
            "note": "ETF 份额推算，非官方持仓；研究参考",
        },
        {
            "key": "market_pe",
            "label": "整体 PE",
            "status": "ok" if pe_ttm is not None else "unavailable",
            "value": pe_ttm,
            "unit": "倍",
            "percentile": round(val, 1) if val is not None else None,
            "percentile_zone": pe_zone,
            "state": pe_zone.get("state") if pe_zone else None,
            "text": (f"沪深300 PE(TTM) {pe_ttm:.2f} · 10 年分位 {val:.1f}% · "
                     f"{pe_zone.get('label')}") if pe_ttm is not None and val is not None
                    else "PE 或分位不可得",
            "asof": asof,
            "source": "市场温度快照（本地复算）",
            "note": "分位为 10 年窗口 ≤ 当前值的占比；研究参考",
        },
        {
            "key": "net_change",
            "label": "增减持",
            "status": "unavailable",
            "value": None,
            "unit": None,
            "direction": None,
            "text": "未接入（无本地数据源）",
            "asof": None,
            "source": None,
            "note": "灰显：未验证/未接入，不引用外部定性值",
        },
        {
            "key": "social_security",
            "label": "社保",
            "status": "unavailable",
            "value": None,
            "unit": None,
            "direction": None,
            "text": "未接入（无本地数据源）",
            "asof": None,
            "source": None,
            "note": "灰显：未验证/未接入，不引用外部定性值",
        },
    ]
    return vanes


# ---------------------------------------------------------------------------
# 快照组装（刷新时调用）
# ---------------------------------------------------------------------------
def _bond_public(bond: dict | None) -> dict:
    if not bond:
        return {"value": None, "date": None, "stale": True,
                "source": BOND_SOURCE, "note": "10Y 国债收益率缺失"}
    return {
        "value": bond.get("value"),
        "date": bond.get("date"),
        "stale": bool(bond.get("stale")),
        "source": bond.get("source") or BOND_SOURCE,
        **({"note": bond["note"]} if bond.get("note") else {}),
    }


def dividend_spreads(dividend_snapshots: dict | None,
                     bond_yield: float | None) -> tuple[dict, dict]:
    """{code: pp} 与明细（用各红利指数最新 PE(TTM)，不写 0）。"""
    spreads: dict[str, float | None] = {}
    details: dict[str, dict] = {}
    for code, snap in (dividend_snapshots or {}).items():
        if not snap:
            spreads[code] = None
            details[code] = {"pe_ttm": None, "asof": None, "stale": None}
            continue
        pe = _num(snap.get("pe_ttm"))
        value = equity_bond_spread(pe, bond_yield)
        spreads[code] = value
        details[code] = {
            "pe_ttm": pe,
            "asof": snap.get("asof"),
            "stale": bool(snap.get("stale")) or pe is None,
        }
    return spreads, details


def build_snapshot(rows: list[dict], *, bond: dict | None = None,
                   dividend_snapshots: dict | None = None,
                   national_team: dict | None = None,
                   updated_at: str | None = None,
                   series_days: int = SERIES_COMPUTE_DAYS,
                   series_points: int = SERIES_POINTS) -> dict:
    """HS300 日线 → 市场温度快照（不触网；由 market_refresh 调用）。"""
    if not rows:
        raise ValueError("HS300 日线为空，无法计算市场温度")
    ctx = prepare_context(rows)
    n = len(ctx["rows"])
    idx = n - 1
    asof = ctx["rows"][idx]["date"]
    close = ctx["closes"][idx]
    pe = ctx["pes"][idx]

    factors_raw = compute_factors(None, idx, ctx=ctx)
    temp_raw = compute_temperature(factors_raw)
    contributions = contributions_of(factors_raw)
    if temp_raw is not None:
        temp = round(temp_raw, 1)
    else:
        temp = None

    full = temperature_series(ctx, days=series_days)
    prev_temp = round(full[-2]["temp"], 1) if len(full) >= 2 else None
    temp_20d_ago = round(full[-21]["temp"], 1) if len(full) >= 21 else None

    spark_idx = downsample_indices(len(full), series_points)
    series = [{"date": full[i]["date"], "temp": full[i]["temp"]} for i in spark_idx]

    close_positions = [i for i, x in enumerate(full) if x.get("close") is not None]
    priority = ()
    if close_positions:
        closes = [full[i]["close"] for i in close_positions]
        priority = (
            close_positions[closes.index(min(closes))],
            close_positions[closes.index(max(closes))],
        )
    long_idx = downsample_indices(len(full), series_points, priority=priority)
    full_series = {
        "dates": [full[i]["date"] for i in long_idx],
        "close": [full[i]["close"] for i in long_idx],
        "pe_ttm": [full[i]["pe_ttm"] for i in long_idx],
        "temp": [full[i]["temp"] for i in long_idx],
        "window_days": len(full),
    }

    bond_pub = _bond_public(bond)
    spreads, spread_details = dividend_spreads(dividend_snapshots,
                                               bond_pub.get("value"))
    notes = [
        "五因子：pos 750 日价格位置 30% / ma MA250 偏离 20% / "
        "mom 60 日涨跌幅 15% / val 10 年 PE(TTM) 分位 25% / "
        "heat 5 日平滑成交额热度 750 日分位 10%",
        "val 为 10 年窗口内 PE(TTM) 小于等于当前值的占比；"
        "heat 为 5 日平滑(成交额/20 日均额)在近 750 日原始比值中的分位",
        "价格为中证指数 index_hist_csindex(000300) 本地复算；"
        "网站参考值仅标注日期，不冒充本站实时",
        "四大风向标：汇金/国家队与整体 PE 为本地数据；增减持/社保未接入（灰显），"
        "不引用外部定性值",
        "位置标注/研究参考，不构成买卖建议",
    ]
    if bond_pub.get("stale"):
        notes.append(
            f"10Y 国债收益率沿用上一快照（{bond_pub.get('date') or '无日期'}），"
            "本次未取得新值，已标 stale"
        )
    if not any(v is not None for v in spreads.values()):
        notes.append("红利指数估值快照缺失，股债利差（红利）暂不可得，未写 0")

    return {
        "available": temp is not None,
        "as_of": asof,
        "updated_at": updated_at or now_iso(),
        "benchmark": {"code": BENCHMARK_CODE, "name": BENCHMARK_NAME,
                      "publisher": BENCHMARK_PUBLISHER},
        "close": close,
        "pe_ttm": pe,
        "temp": temp,
        "zone": zone_for(temp),
        "prev_temp": prev_temp,
        "temp_20d_ago": temp_20d_ago,
        "factors": {k: (round(v, 1) if v is not None else None)
                    for k, v in factors_raw.items()},
        "weights": dict(WEIGHTS_PCT),
        "contributions": contributions,
        "series": series,
        "full_series": full_series,
        # 图表抽样会特意保留高低点，绝不能拿它做分档统计。保留原始收盘路径，
        # 无法算温度的日期也留在路径里，避免少算回撤或缩短观测窗口。
        "_validation_daily": {
            "closes": dict(zip((r["date"] for r in ctx["rows"][-series_days:]),
                               ctx["closes"][-series_days:])),
            "temperatures": {r["date"]: r["temp"] for r in full},
        },
        "bond_yield": bond_pub.get("value"),
        "bond": bond_pub,
        "earnings_yield": earnings_yield(pe),
        "equity_bond_spread": equity_bond_spread(pe, bond_pub.get("value")),
        "dividend_spreads": spreads,
        "dividend_spread_details": spread_details,
        "history_markers": [dict(m) for m in HISTORY_MARKERS],
        "marker_stats": marker_stats(),
        "marker_source": MARKER_SOURCE,
        "marker_note": MARKER_NOTE,
        "reference": dict(SITE_REFERENCE),
        "notes": notes,
        "source": f"{HS300_SOURCE} + {BOND_SOURCE}；本地五因子复算",
        "stale": False,
        "stale_reason": None,
        "vanes": build_vanes(pe, factors_raw, asof, national_team),
        "disclaimer": MARKER_DISCLAIMER,
    }
