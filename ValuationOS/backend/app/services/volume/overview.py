# -*- coding: utf-8 -*-
"""GET /api/volume/overview 载荷组装：只读本地 DB，不触网。

契约（供 V2）：
- available=false 时字段齐全、数值一律 None、series 为空数组，绝不写 0；
- 1/3/5 年统计一次性返回；range 只影响 series 长度（250/750/1250，降采样 ≤520）；
- extremes 为全历史（≥250 个交易日后才开始识别）事件段，最新在前；
- 不返回胜率/概率/买卖建议字段。
"""
from __future__ import annotations

from datetime import datetime

from . import stats
from . import store

YI = 1e8

CALIBER = ("沪市+深市股票成交额（上证综指 sh000001 amount + 深证成指 sz399001 "
           "amount）；含 B 股，不含北交所/基金/债券；单位亿元")
SOURCE_LABEL = "腾讯证券日线（index_zh_daily_tx）"
DISCLAIMER = ("量能温度只表示成交活跃度与历史位置，不代表涨跌方向，也不是顶部/底部"
              "确认或买卖信号。极端量能可能持续数周，且可能出现在趋势中继而非反转点；"
              "分位依赖窗口（1/3/5 年可能给出不同结论）。不展示胜率/概率。")

STAT_KEYS = ("1y", "3y", "5y")


def _r(v, nd: int = 1):
    if v is None:
        return None
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _yi(v, nd: int = 1):
    if v is None:
        return None
    return _r(float(v) / YI, nd)


def _none_stats() -> dict:
    return {"mean_yi": None, "median_yi": None, "std_yi": None,
            "p5_yi": None, "p95_yi": None}


def _none_latest() -> dict:
    return {
        "total_yi": None, "sh_yi": None, "sz_yi": None, "sh_close": None,
        "pct_1y": None, "pct_3y": None, "pct_5y": None, "z_250": None,
        "ma20_yi": None, "ma60_yi": None, "ma250_yi": None,
        "ratio20_pct": None, "yoy_pct": None,
    }


def _base_payload(range_key: str) -> dict:
    return {
        "available": False,
        "range": range_key,
        "as_of": None,
        "updated_at": None,
        "stale": True,
        "stale_reason": "量能数据尚未初始化",
        "caliber": CALIBER,
        "source": SOURCE_LABEL,
        "disclaimer": DISCLAIMER,
        "latest": _none_latest(),
        "stats": {k: _none_stats() for k in STAT_KEYS},
        "series": {"dates": [], "total_yi": [], "ma20_yi": [],
                   "ma60_yi": [], "ma250_yi": [], "sh_close": []},
        "extremes": [],
        "quality": {"last_date": None, "row_count": 0, "missing_recent": [],
                    "source": None, "validation_note": "尚无数据"},
        "related": {},
    }


def _stale_info(latest: dict, now: datetime | None) -> tuple[bool, str | None, dict]:
    expected = store.expected_data_day(now)
    exp = expected.get("date")
    reasons: list[str] = []
    behind = bool(exp and latest.get("date") and latest["date"] < exp)
    if behind:
        reasons.append(f"数据日 {latest['date']}，应更新至 {exp}")
    last_run = store.latest_finished_run()
    if last_run and last_run.get("status") == "failed":
        err = (last_run.get("error") or "数据源不可用")[:200]
        reasons.append(f"最近一次刷新失败（保留旧数据）：{err}")
    if expected.get("note"):
        reasons.append(expected["note"])
    return bool(reasons), ("；".join(reasons) or None), expected


def build_overview(range_key: str = "1y", *, now: datetime | None = None) -> dict:
    if range_key not in stats.WINDOW_DAYS:
        raise ValueError("range 应为 1y | 3y | 5y")
    rows = store.read_daily()
    payload = _base_payload(range_key)
    if not rows:
        last_run = store.latest_finished_run()
        if last_run and last_run.get("status") == "failed":
            payload["stale_reason"] = (
                "尚无数据；最近一次刷新失败（保留旧数据）："
                + (last_run.get("error") or "数据源不可用")[:200])
        return payload

    values = [r.get("total_amount") for r in rows]
    closes = [r.get("sh_close") for r in rows]
    dates = [r["date"] for r in rows]
    latest = rows[-1]
    n = len(rows)
    i_last = n - 1

    ma20_full = stats.ma_series(values, 20)
    ma60_full = stats.ma_series(values, 60)
    ma250_full = stats.ma_series(values, 250)

    payload["available"] = True
    payload["as_of"] = latest["date"]
    payload["updated_at"] = latest.get("fetched_at")
    payload["latest"] = {
        "total_yi": _yi(latest.get("total_amount")),
        "sh_yi": _yi(latest.get("sh_amount")),
        "sz_yi": _yi(latest.get("sz_amount")),
        "sh_close": _r(latest.get("sh_close"), 2),
        "pct_1y": _r(stats.pct_rank_prior(values, i_last, 250)),
        "pct_3y": _r(stats.pct_rank_prior(values, i_last, 750)),
        "pct_5y": _r(stats.pct_rank_prior(values, i_last, 1250)),
        "z_250": _r(stats.zscore(values, i_last, 250), 2),
        "ma20_yi": _yi(ma20_full[i_last]),
        "ma60_yi": _yi(ma60_full[i_last]),
        "ma250_yi": _yi(ma250_full[i_last]),
        "ratio20_pct": _r(stats.ratio20(values, i_last, 20)),
        "yoy_pct": _r(stats.yoy_pct(dates, values, i_last)),
    }

    for key in STAT_KEYS:
        ws = stats.window_stats(values, stats.WINDOW_DAYS[key])
        payload["stats"][key] = {
            "mean_yi": _yi(ws["mean"]),
            "median_yi": _yi(ws["median"]),
            "std_yi": _yi(ws["std"]),
            "p5_yi": _yi(ws["p5"]),
            "p95_yi": _yi(ws["p95"]),
        }

    events = stats.detect_events(rows)
    extremes = []
    for ev in events:
        extremes.append({
            "start": ev["start"],
            "end": ev["end"],
            "peak_date": ev["peak_date"],
            "peak_yi": _yi(ev["peak_amount"]),
            "kind": ev["kind"],
            "label": ev["label"],
            "position_pct": _r(ev.get("position_pct")),
            "days": ev["days"],
            "sh_close": _r(ev.get("sh_close"), 2),
        })
    payload["extremes"] = extremes

    # series：先在全序列上算 MA，再按 range 截取 + 降采样
    window = stats.WINDOW_DAYS[range_key]
    slice_n = min(n, window)
    start = n - slice_n
    sliced_rows = rows[start:]
    keep = stats.downsample_keep(sliced_rows, events)
    indices = stats.downsample_indices(slice_n, keep=keep)

    payload["series"] = {
        "dates": [sliced_rows[i]["date"] for i in indices],
        "total_yi": [_yi(sliced_rows[i].get("total_amount")) for i in indices],
        "ma20_yi": [_yi(ma20_full[start + i]) for i in indices],
        "ma60_yi": [_yi(ma60_full[start + i]) for i in indices],
        "ma250_yi": [_yi(ma250_full[start + i]) for i in indices],
        "sh_close": [_r(sliced_rows[i].get("sh_close"), 2) for i in indices],
    }

    # quality
    cal_dates, _cal_meta = store._calendar_cached()
    missing = store.missing_recent(60, now)
    if cal_dates:
        if missing:
            validation_note = f"近 60 个交易日缺失 {len(missing)} 天（本地交易日历校验）"
        else:
            validation_note = "近 60 个交易日无缺失（本地交易日历校验）"
    else:
        validation_note = "交易日历缓存不可用，未执行缺失校验；指标按库内有效序列计算"
    payload["quality"] = {
        "last_date": latest["date"],
        "row_count": n,
        "missing_recent": missing,
        "source": latest.get("source"),
        "validation_note": validation_note,
    }

    stale, reason, expected = _stale_info(latest, now)
    payload["stale"] = stale
    payload["stale_reason"] = reason
    payload["expected_date"] = expected.get("date")

    return payload
