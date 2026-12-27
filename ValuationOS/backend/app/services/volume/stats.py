# -*- coding: utf-8 -*-
"""两市量能统计（纯函数，无 I/O）：均线/分位/统计/z/量比/同比/事件/降采样。

口径（冻结）
- 序列输入为升序交易日行 {date, total_amount(元), sh_close}；
- MA20/60/250：尾部滚动均值（含当日），样本不足 → None（不伪造）；
- 分位：当日值在“前 N 个交易日（不含当日）”中的占比（≤ 当前值计数 / N，
  含等号）；样本不足 → None（不返回 0/100）；
- z：相对前 250 个交易日（不含当日）的均值/标准差（样本标准差）；
- 量比 = 当日 ÷ 前 20 日均值（不含当日），与韭菜市场热度口径一致；
- 同比 = 与“不晚于去年同日的最近一条”比较（去年同日非交易日时取最近前值）；
- 1/3/5 年统计窗口为最近 N 个交易日（含当日）：mean/median/std/P5/P95；
- 事件：前 250 日分位 ≥95% 为放量、≤5% 为缩量；同类事件日间隔 ≤5 个
  交易日合并为一段；段内成交额最大日为峰值锚点；价格位置 = 上证收盘在
  最近 250 日区间中的位置（≥90% 高位、≤10% 低位）。

本模块只做“历史位置标注”，不计算胜率/概率，不输出买卖信号。
"""
from __future__ import annotations

import bisect
import math
from datetime import date

WINDOW_DAYS = {"1y": 250, "3y": 750, "5y": 1250}
EVENT_LOOKBACK = 250
EVENT_HIGH_PCT = 95.0
EVENT_LOW_PCT = 5.0
EVENT_MERGE_GAP = 5        # 相邻同类事件日轮序差 ≤5 → 合并（含跨 4 个非事件日）
POSITION_WINDOW = 250
POSITION_HIGH = 90.0
POSITION_LOW = 10.0
MAX_SERIES_POINTS = 520


# ---------------------------------------------------------------------------
# 基础数学
# ---------------------------------------------------------------------------
def _clean(values: list[float | None]) -> list[float] | None:
    if any(v is None or (isinstance(v, float) and math.isnan(v)) for v in values):
        return None
    return [float(v) for v in values]


def mean(values: list[float]) -> float:
    return sum(values) / len(values)


def sample_std(values: list[float]) -> float | None:
    n = len(values)
    if n < 2:
        return None
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (n - 1))


def quantile(values: list[float], q: float) -> float | None:
    """线性插值分位数（与 pandas/numpy 默认 linear 一致）。"""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return s[lo] * (1 - frac) + s[hi] * frac


# ---------------------------------------------------------------------------
# 均线 / 量比 / z / 同比
# ---------------------------------------------------------------------------
def ma_series(values: list[float | None], window: int) -> list[float | None]:
    """全长滚动均值；窗口内任一值无效 → None（不插值、不补零）。"""
    n = len(values)
    out: list[float | None] = [None] * n
    if window <= 0:
        return out
    prefix: list[float] = [0.0]
    invalid: list[int] = [0]      # 前缀无效计数
    for v in values:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            prefix.append(prefix[-1])
            invalid.append(invalid[-1] + 1)
        else:
            prefix.append(prefix[-1] + float(v))
            invalid.append(invalid[-1])
    for i in range(window - 1, n):
        lo = i - window + 1
        bad = invalid[i + 1] - invalid[lo]
        if bad == 0:
            out[i] = (prefix[i + 1] - prefix[lo]) / window
    return out


def ratio20(values: list[float | None], i: int | None = None,
            window: int = 20) -> float | None:
    """量比（百分比）= 当日 ÷ 前 window 日均值（不含当日）。"""
    i = len(values) - 1 if i is None else i
    if i is None or i < window or i >= len(values):
        return None
    base = _clean(values[i - window:i])
    cur = values[i]
    if base is None or cur is None:
        return None
    avg = mean(base)
    if avg <= 0:
        return None
    return float(cur) / avg * 100.0


def zscore(values: list[float | None], i: int | None = None,
           window: int = 250) -> float | None:
    """z = (当日 - 前 window 日均值) / 前 window 日样本标准差（不含当日）。"""
    i = len(values) - 1 if i is None else i
    if i is None or i < window or i >= len(values):
        return None
    base = _clean(values[i - window:i])
    cur = values[i]
    if base is None or cur is None:
        return None
    std = sample_std(base)
    if std is None or std <= 0:
        return None
    return (float(cur) - mean(base)) / std


def pct_rank_prior(values: list[float | None], i: int | None = None,
                   window: int = 250) -> float | None:
    """分位（0-100）：当日值在前 window 日（不含当日）中 ≤ 当前值的占比。

    样本不足（i < window）或窗口含缺失 → None，不返回 0/100。
    """
    i = len(values) - 1 if i is None else i
    if i is None or i < window or i >= len(values):
        return None
    base = _clean(values[i - window:i])
    cur = values[i]
    if base is None or cur is None:
        return None
    return sum(1 for v in base if v <= float(cur)) / window * 100.0


def yoy_pct(dates: list[str], values: list[float | None],
            i: int | None = None) -> float | None:
    """同比（%）：与不晚于“去年同日”的最近一条有效数据比较。"""
    i = len(dates) - 1 if i is None else i
    if i is None or i < 1 or i >= len(dates):
        return None
    cur = values[i]
    if cur is None:
        return None
    try:
        cur_date = date.fromisoformat(dates[i])
        target = cur_date.replace(year=cur_date.year - 1)
    except ValueError:
        # 2/29 → 2/28
        try:
            cur_date = date.fromisoformat(dates[i])
            target = cur_date.replace(year=cur_date.year - 1, day=28)
        except Exception:
            return None
    except Exception:
        return None
    pos = bisect.bisect_right(dates, target.isoformat(), 0, i) - 1
    while pos >= 0:
        prev = values[pos]
        if prev is not None and float(prev) > 0:
            return (float(cur) / float(prev) - 1.0) * 100.0
        pos -= 1
    return None


# ---------------------------------------------------------------------------
# 1/3/5 年统计
# ---------------------------------------------------------------------------
def window_stats(values: list[float | None], window: int) -> dict:
    """最近 window 个交易日（含当日）的 mean/median/std/P5/P95（元）。

    样本不足 → 所有字段 None（不伪造短窗口统计）。
    """
    key_none = {"mean": None, "median": None, "std": None, "p5": None, "p95": None}
    if len(values) < window or window <= 0:
        return dict(key_none)
    win = _clean(values[-window:])
    if win is None:
        return dict(key_none)
    return {
        "mean": mean(win),
        "median": quantile(win, 0.5),
        "std": sample_std(win),
        "p5": quantile(win, 0.05),
        "p95": quantile(win, 0.95),
    }


def window_stats_all(values: list[float | None]) -> dict:
    return {k: window_stats(values, n) for k, n in WINDOW_DAYS.items()}


# ---------------------------------------------------------------------------
# 价格位置
# ---------------------------------------------------------------------------
def price_position(closes: list[float | None], i: int | None = None,
                   window: int = POSITION_WINDOW) -> float | None:
    """上证收盘在最近 window 日（含当日）区间中的位置（0-100）。"""
    i = len(closes) - 1 if i is None else i
    if i is None or i < window - 1 or i >= len(closes):
        return None
    win = _clean(closes[i - window + 1:i + 1])
    if win is None:
        return None
    lo, hi = min(win), max(win)
    if hi <= lo:
        return None
    cur = closes[i]
    return (float(cur) - lo) / (hi - lo) * 100.0


# ---------------------------------------------------------------------------
# 极端量能事件
# ---------------------------------------------------------------------------
def classify_label(kind: str, position: float | None) -> str:
    """四类标签（非概率/非建议）。"""
    if kind == "high":
        if position is not None and position >= POSITION_HIGH:
            return "高位放量（顶部参考）"
        return "放量（非高位）"
    if position is not None and position <= POSITION_LOW:
        return "低位缩量（底部参考）"
    return "缩量（非低位）"


def detect_events(rows: list[dict]) -> list[dict]:
    """识别放量/缩量事件段（升序输入；返回按 end 倒序，最新在前）。

    rows: [{date, total_amount, sh_close}]（升序）
    合并规则：同类事件日轮序差 ≤ EVENT_MERGE_GAP → 同一段；
    段的 days = 段的交易日跨度（start..end 含合并掉的中途非事件日）。
    """
    if not rows:
        return []
    values = [r.get("total_amount") for r in rows]
    closes = [r.get("sh_close") for r in rows]
    pcts = [pct_rank_prior(values, i, EVENT_LOOKBACK) for i in range(len(values))]

    segments: list[dict] = []
    current: dict | None = None
    for i, pct in enumerate(pcts):
        if pct is None:
            continue
        if pct >= EVENT_HIGH_PCT:
            kind = "high"
        elif pct <= EVENT_LOW_PCT:
            kind = "low"
        else:
            continue
        if current and current["kind"] == kind and i - current["_last_i"] <= EVENT_MERGE_GAP:
            current["_event_indices"].append(i)
            current["_last_i"] = i
        else:
            if current:
                segments.append(current)
            current = {"kind": kind, "_event_indices": [i], "_last_i": i}
    if current:
        segments.append(current)

    out: list[dict] = []
    for seg in segments:
        idxs = seg["_event_indices"]
        peak_i = max(idxs, key=lambda k: values[k] if values[k] is not None else -1)
        pos = price_position(closes, peak_i, POSITION_WINDOW)
        peak_val = values[peak_i]
        out.append({
            "start": rows[idxs[0]]["date"],
            "end": rows[idxs[-1]]["date"],
            "peak_date": rows[peak_i]["date"],
            "peak_amount": peak_val,
            "kind": seg["kind"],
            "label": classify_label(seg["kind"], pos),
            "position_pct": pos,
            "days": idxs[-1] - idxs[0] + 1,
            "sh_close": closes[peak_i],
            "_peak_index": peak_i,
        })
    out.sort(key=lambda e: e["end"], reverse=True)
    return out


# ---------------------------------------------------------------------------
# 降采样
# ---------------------------------------------------------------------------
def downsample_indices(n: int, keep: set[int] | list[int] | None = None,
                       max_points: int = MAX_SERIES_POINTS) -> list[int]:
    """返回升序索引，数量 ≤ max_points。

    优先保留：首尾、全局最大/最小、调用方指定的关键点（事件峰值）；
    余下按等距抽样填充。
    """
    if n <= 0:
        return []
    if n <= max_points:
        return list(range(n))
    selected: list[int] = []

    def _add(idx: int) -> None:
        if 0 <= idx < n and idx not in selected and len(selected) < max_points:
            selected.append(idx)

    _add(0)
    _add(n - 1)
    # 全局极值
    if keep:
        for idx in sorted(int(k) for k in keep):
            _add(idx)
    # 等距填充
    if n > 1:
        step = (n - 1) / (max_points - 1)
        for k in range(max_points):
            _add(int(round(k * step)))
    # 兜底：仍不足则顺序补齐（无序填充会破坏首尾优先级，仅极端兜底）
    if len(selected) < max_points:
        for idx in range(n):
            if len(selected) >= max_points:
                break
            _add(idx)
    return sorted(selected)


def downsample_keep(rows: list[dict], events: list[dict]) -> set[int]:
    """为某个序列切片准备保留点（全局最大/最小 + 切片内事件峰值）。"""
    n = len(rows)
    if n == 0:
        return set()
    vals = [r.get("total_amount") for r in rows]
    keep: set[int] = set()
    valid = [(i, v) for i, v in enumerate(vals) if v is not None]
    if valid:
        keep.add(max(valid, key=lambda p: p[1])[0])
        keep.add(min(valid, key=lambda p: p[1])[0])
    date_index = {r["date"]: i for i, r in enumerate(rows)}
    for ev in events:
        idx = date_index.get(ev.get("peak_date"))
        if idx is not None:
            keep.add(idx)
    return keep
