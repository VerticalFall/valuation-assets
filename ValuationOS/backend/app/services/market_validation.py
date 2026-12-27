"""市场温度历史检验。实录与当次日线回算只共享后续收盘路径，不互相填补信号。"""
from __future__ import annotations

import math
from datetime import datetime
from statistics import median

from . import market_store as store
from .market_temp import ZONE_ROWS, zone_for


def _number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _recorded(history: list[dict], now: datetime) -> dict[str, float]:
    signals = {}
    for row in history:
        signal = store.recorded_signal(row, now)
        if signal:
            signals[row["date"]] = signal["recorded_temp"]
    return signals


def _summarize(signals: dict, dates: list[str], closes: dict, horizon: int) -> dict:
    groups = {z[2]: [] for z in ZONE_ROWS}
    positions = {d: i for i, d in enumerate(dates)}
    counts = {"eligible": 0, "pending": 0, "missing": 0, "completed": 0}
    for day, value in signals.items():
        if not _number(value) or not 0 <= value <= 100:
            continue
        counts["eligible"] += 1
        if day not in positions:
            counts["missing"] += 1
            continue
        # 收盘后才知道温度。用下一交易日收盘作基准，之后完整观察 N 个交易日。
        start = positions[day] + 1
        end = start + horizon
        if end >= len(dates):
            counts["pending"] += 1
            continue
        path = [closes.get(d) for d in dates[start:end + 1]]
        if any(not _number(p) or p <= 0 for p in path):
            counts["missing"] += 1
            continue
        peak, drawdown = path[0], 0.0
        for price in path:
            peak = max(peak, price)
            drawdown = min(drawdown, price / peak - 1)
        groups[zone_for(value)["key"]].append((path[-1] / path[0] - 1, drawdown))
        counts["completed"] += 1

    rows = []
    for _, _, key, _, interval, _ in ZONE_ROWS:
        samples = groups[key]
        moves = [s[0] for s in samples]
        rows.append({
            "range": interval, "count": len(samples),
            "median_pct": round(median(moves) * 100, 2) if samples else None,
            "positive_pct": round(sum(r > 0 for r in moves) / len(samples) * 100, 1) if samples else None,
            "worst_drawdown_pct": round(min(s[1] for s in samples) * 100, 2) if samples else None,
        })
    return {**counts, "rows": rows}


def validation_payload(horizon: int, now: datetime | None = None) -> dict:
    now = now or datetime.now(store.TZ)
    snapshot = store.load_snapshot() or {}
    daily = snapshot.get("_validation_daily") or {}
    daily = daily if isinstance(daily, dict) else {}
    closes = daily.get("closes") or {}
    temps = daily.get("temperatures") or {}
    closes = closes if isinstance(closes, dict) else {}
    temps = temps if isinstance(temps, dict) else {}
    history = store.load_history()
    sessions = store._cached_calendar() or []
    cutoff = min(now.date().isoformat(), str(snapshot.get("as_of") or ""))
    dates = sorted({d for d in sessions if d <= cutoff and
                    (d < now.date().isoformat() or now.time() >= store.CLOSE_READY_TIME)})
    reason = None
    if not dates:
        reason = "缺少可核对的交易日历或估值日期，暂不统计。"
    elif not closes:
        reason = "旧快照只有图表抽样。下次市场温度刷新后将使用完整日线。"
    else:
        first = min(closes)
        dates = [d for d in dates if d >= first]
        if not dates or dates[-1] < cutoff:
            reason = "交易日历未覆盖完整日线区间，暂不统计。"
    if reason:
        dates = []
    live = _recorded(history, now)
    replay = {day: val for day, val in temps.items() if day <= cutoff}
    return {
        "horizon": horizon, "reason": reason,
        "start": dates[0] if dates else None, "end": dates[-1] if dates else None,
        "excluded_records": len(history) - len(live),
        "recorded": _summarize(live, dates, closes, horizon),
        "replayed": _summarize(replay, dates, closes, horizon),
    }
