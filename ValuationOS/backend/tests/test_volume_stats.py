# -*- coding: utf-8 -*-
"""两市量能统计纯函数：MA/分位/z/量比/同比/窗口统计/事件/位置/降采样（全离线）。

fixtures/tx_sh000001.csv / tx_sz399001.csv 为 2026-12-10 腾讯
index_zh_daily_tx 真实响应裁剪（2021-01-04 → 2026-12-09，1438 个交易日）。
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from app.services.volume import fetch, stats

FIXTURES = Path(__file__).parent / "fixtures" / "volume"


def _load_side(name: str) -> dict[str, dict]:
    df = pd.read_csv(FIXTURES / name, dtype={"date": str})
    return fetch.parse_tx_frame(df)


def _fixture_pairs() -> list[dict]:
    sh = _load_side("tx_sh000001.csv")
    sz = _load_side("tx_sz399001.csv")
    return fetch.build_pairs(sh, sz, source="tx",
                             fetched_at="2026-12-10T14:15:00+08:00")


def _bdays(n: int, start: date = date(2020, 1, 1)) -> list[str]:
    out, cur = [], start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _rows(vals: list[float], closes: list[float] | None = None) -> list[dict]:
    dates = _bdays(len(vals))
    return [{"date": d, "total_amount": v,
             "sh_close": (closes[i] if closes else 100.0 + i * 0.1)}
            for i, (d, v) in enumerate(zip(dates, vals))]


# ---------------------------------------------------------------------------
# 基础数学 / 均线 / 量比 / z / 同比
# ---------------------------------------------------------------------------
def test_ma_windows_and_insufficient():
    vals = [float(i) for i in range(1, 11)]   # 1..10
    ma3 = stats.ma_series(vals, 3)
    assert ma3[:2] == [None, None]
    assert ma3[2] == pytest.approx(2.0)
    assert ma3[-1] == pytest.approx(9.0)
    assert stats.ma_series(vals, 20) == [None] * 10
    # 含缺失 → 该窗口 None，不插值
    vals2 = [1.0, None, 3.0, 4.0]
    ma2 = stats.ma_series(vals2, 2)
    assert ma2[1] is None and ma2[2] is None
    assert ma2[3] == pytest.approx(3.5)


def test_ratio20_excludes_today_and_insufficient():
    vals = [100.0] * 20 + [120.0]
    assert stats.ratio20(vals, 20, 20) == pytest.approx(120.0)
    # 若把今日算入均值则约 119.05
    assert stats.ratio20(vals[:20], 19, 20) is None
    assert stats.ratio20([100.0] * 20, 19, 20) is None


def test_pct_rank_prior_contract():
    vals = [100.0] * 250 + [150.0]
    assert stats.pct_rank_prior(vals, 250, 250) == pytest.approx(100.0)
    vals_low = [100.0] * 250 + [50.0]
    assert stats.pct_rank_prior(vals_low, 250, 250) == pytest.approx(0.0)
    # 含等号：等于窗口所有值 → 100
    vals_eq = [100.0] * 250 + [100.0]
    assert stats.pct_rank_prior(vals_eq, 250, 250) == pytest.approx(100.0)
    # 样本不足 → None（不返回 0/100）
    short = [100.0] * 249 + [150.0]
    assert stats.pct_rank_prior(short, 249, 250) is None
    # 窗口含缺失 → None
    gap = [100.0] * 249 + [None, 150.0]
    assert stats.pct_rank_prior(gap, 250, 250) is None


def test_window_percentile_50_between():
    vals = [100.0] * 125 + [200.0] * 125 + [150.0]
    assert stats.pct_rank_prior(vals, 250, 250) == pytest.approx(50.0)


def test_zscore_prior_window():
    base = [100.0] * 249 + [120.0] + [110.0]
    z = stats.zscore(base, 250, 250)
    # 手工复算：前 250 日 = 249×100 + 120
    window = base[0:250]
    m = sum(window) / 250
    import statistics
    s = statistics.stdev(window)
    assert z == pytest.approx((110.0 - m) / s)
    assert stats.zscore([100.0] * 251, 250, 250) is None   # std=0 → None
    assert stats.zscore([100.0] * 200, 199, 250) is None   # 样本不足


def test_yoy_uses_last_on_or_before_anniversary():
    dates = ["2025-12-08", "2025-12-09", "2026-12-09"]
    vals = [18000.0, 19040.0, 14218.2]
    assert stats.yoy_pct(dates, vals, 2) == pytest.approx(
        (14218.2 / 19040.0 - 1) * 100, abs=0.01)
    # 去年同日缺失 → 取不晚于同比日的最近前值（12-08）
    dates2 = ["2025-12-08", "2026-12-09"]
    vals2 = [18000.0, 14218.2]
    assert stats.yoy_pct(dates2, vals2, 1) == pytest.approx(
        (14218.2 / 18000.0 - 1) * 100, abs=0.01)
    assert stats.yoy_pct(["2026-12-09"], [14218.2], 0) is None


def test_window_stats_linear_percentiles():
    vals = [float(i) for i in range(1, 251)]   # 1..250
    ws = stats.window_stats(vals, 250)
    assert ws["mean"] == pytest.approx(125.5)
    assert ws["median"] == pytest.approx(125.5)
    assert ws["p5"] == pytest.approx(13.45, abs=0.01)     # 1 + 0.05×249
    assert ws["p95"] == pytest.approx(237.55, abs=0.01)
    assert stats.window_stats(vals, 251) == {
        "mean": None, "median": None, "std": None, "p5": None, "p95": None}


def test_price_position():
    closes = [10.0] * 249 + [20.0]
    assert stats.price_position(closes, 249, 250) == pytest.approx(100.0)
    closes = [10.0] * 249 + [5.0]
    assert stats.price_position(closes, 249, 250) == pytest.approx(0.0)
    assert stats.price_position([10.0] * 100, 99, 250) is None


# ---------------------------------------------------------------------------
# 真实 fixture：锚点 / 最新读数标定
# ---------------------------------------------------------------------------
def test_anchors_from_real_tencent_fixture():
    rows = _fixture_pairs()
    assert len(rows) == 1438
    assert rows[0]["date"] == "2021-01-04"
    assert rows[-1]["date"] == "2026-12-09"
    total_yi = {r["date"]: r["total_amount"] / 1e8 for r in rows}
    anchors = {
        "2024-09-24": 9713.4,
        "2024-10-08": 34519.4,
        "2026-01-14": 39413.9,
        "2026-06-22": 37372.0,
        "2026-12-09": 14218.2,
    }
    for day, expected in anchors.items():
        assert total_yi[day] == pytest.approx(expected, rel=0.005), day
    # 校验 total = sh + sz，且无空值
    for r in rows:
        assert r["total_amount"] == pytest.approx(
            r["sh_amount"] + r["sz_amount"], abs=1.0)
        assert r["total_amount"] > 0


def test_latest_stats_match_pm_calibration():
    rows = _fixture_pairs()
    vals = [r["total_amount"] for r in rows]
    dates = [r["date"] for r in rows]
    i = len(vals) - 1
    assert stats.pct_rank_prior(vals, i, 250) == pytest.approx(2.4, abs=0.15)
    assert stats.pct_rank_prior(vals, i, 750) == pytest.approx(41.3, abs=0.3)
    assert stats.pct_rank_prior(vals, i, 1250) == pytest.approx(64.8, abs=0.3)
    assert stats.zscore(vals, i, 250) == pytest.approx(-1.49, abs=0.05)
    assert stats.ratio20(vals, i, 20) == pytest.approx(86.1, abs=0.2)
    assert stats.yoy_pct(dates, vals, i) == pytest.approx(-25.3, abs=0.3)
    ma20 = stats.ma_series(vals, 20)[i] / 1e8
    ma60 = stats.ma_series(vals, 60)[i] / 1e8
    ma250 = stats.ma_series(vals, 250)[i] / 1e8
    assert ma20 == pytest.approx(16391, abs=5)
    assert ma60 == pytest.approx(16746, abs=5)
    assert ma250 == pytest.approx(23206, abs=5)
    ws = stats.window_stats(vals, 250)
    assert ws["mean"] / 1e8 == pytest.approx(23206, abs=5)
    assert ws["median"] / 1e8 == pytest.approx(22011, abs=5)
    assert ws["std"] / 1e8 == pytest.approx(6052, abs=5)
    assert ws["p5"] / 1e8 == pytest.approx(14592, abs=5)
    assert ws["p95"] / 1e8 == pytest.approx(33767, abs=5)


def test_2026_high_events_match_pm_segments():
    rows = _fixture_pairs()
    events = stats.detect_events(rows)
    highs_2026 = [(e["start"], e["end"]) for e in events
                  if e["kind"] == "high" and e["start"] >= "2026-01-01"]
    assert highs_2026 == [
        ("2026-07-10", "2026-07-10"),
        ("2026-06-18", "2026-07-02"),
        ("2026-05-06", "2026-05-29"),
        ("2026-03-02", "2026-03-03"),
        ("2026-01-06", "2026-01-29"),
    ]
    by_start = {e["start"]: e for e in events}
    jan = by_start["2026-01-06"]
    assert jan["peak_date"] == "2026-01-14"
    assert jan["peak_amount"] / 1e8 == pytest.approx(39413.9, rel=0.005)
    assert jan["label"] == "高位放量（顶部参考）"
    assert jan["days"] == 18          # 段内交易日跨度（含合并间隔）
    assert jan["position_pct"] >= 90
    may = by_start["2026-05-06"]
    assert may["peak_date"] == "2026-05-11"
    assert may["peak_amount"] / 1e8 == pytest.approx(35388.6, rel=0.005)
    jun = by_start["2026-06-18"]
    assert jun["peak_date"] == "2026-06-22"
    assert jun["peak_amount"] / 1e8 == pytest.approx(37372.0, rel=0.005)
    # 事件只含历史位置标注，不含胜率/概率字段
    for ev in events:
        keys = {k.lower() for k in ev}
        assert not any("win" in k or "prob" in k or "胜率" in k for k in keys)


def test_2024_low_volume_segment():
    rows = _fixture_pairs()
    events = stats.detect_events(rows)
    low = [e for e in events if e["kind"] == "low"
           and e["start"] <= "2024-09-18" <= e["end"]]
    assert low, "应识别 2024-08~09 缩量段"
    seg = low[0]
    assert seg["peak_amount"] is not None
    assert seg["label"] in ("低位缩量（底部参考）", "缩量（非低位）")
    # 2024 最低成交额日 8/13 约 4,773 亿应落在段内
    assert seg["start"] <= "2024-08-13" <= seg["end"]


# ---------------------------------------------------------------------------
# 事件规则（合成序列）
# ---------------------------------------------------------------------------
def _varied_base(n: int = 250) -> list[float]:
    """非平坦基线（100..119 循环），避免“含等号”分位在平盘序列上把普通日误判为极值。"""
    return [100.0 + (i % 20) for i in range(n)]


def test_events_merge_gap_rule_and_peak():
    vals = _varied_base() + [
        300, 110, 108, 300,          # 250,253 → 合并（差 3）
        105, 106, 107, 300,          # 257 → 与 253 差 4，合并
        101, 102, 103, 104, 105, 106,
        300,                         # 264 → 与 257 差 7 > 5，新段
        1, 1, 105, 1,                # 265,266,268 低量 → 合并（差 2）
    ]
    rows = _rows(vals)
    events = stats.detect_events(rows)
    # 按 end 倒序：low, high(单日), high(长段)
    assert [e["kind"] for e in events] == ["low", "high", "high"]
    long_high = events[-1]
    assert long_high["start"] == rows[250]["date"]
    assert long_high["end"] == rows[257]["date"]
    assert long_high["days"] == 8
    assert long_high["peak_amount"] == 300.0
    single_high = events[1]
    assert single_high["start"] == rows[264]["date"]
    assert single_high["days"] == 1
    low = events[0]
    assert low["start"] == rows[265]["date"]
    assert low["end"] == rows[268]["date"]
    assert low["days"] == 4
    # 位置：收盘线性上升 → 高量段高位，低量段也是高位 → 缩量（非低位）
    assert long_high["label"] == "高位放量（顶部参考）"
    assert low["label"] == "缩量（非低位）"


def test_events_gap_of_6_does_not_merge():
    vals = _varied_base() + [300, 110, 108, 109, 111, 112, 300] + [105] * 5
    rows = _rows(vals)
    high = [e for e in stats.detect_events(rows) if e["kind"] == "high"]
    assert len(high) == 2


def test_classify_label_four_kinds():
    assert stats.classify_label("high", 95) == "高位放量（顶部参考）"
    assert stats.classify_label("high", 50) == "放量（非高位）"
    assert stats.classify_label("low", 5) == "低位缩量（底部参考）"
    assert stats.classify_label("low", 50) == "缩量（非低位）"


# ---------------------------------------------------------------------------
# 降采样
# ---------------------------------------------------------------------------
def test_downsample_keeps_ends_extremes_and_peaks():
    rows = _fixture_pairs()
    events = stats.detect_events(rows)
    keep = stats.downsample_keep(rows, events)
    idx = stats.downsample_indices(len(rows), keep=keep)
    assert len(idx) == 520
    assert idx == sorted(idx)
    assert idx[0] == 0 and idx[-1] == len(rows) - 1
    vals = [r["total_amount"] for r in rows]
    imax = max(range(len(vals)), key=lambda k: vals[k])
    imin = min(range(len(vals)), key=lambda k: vals[k])
    assert imax in idx and imin in idx
    # 事件峰值日保留
    peak_dates = {e["peak_date"] for e in events}
    kept_dates = {rows[k]["date"] for k in idx}
    assert peak_dates <= kept_dates


def test_downsample_short_series_unchanged():
    assert stats.downsample_indices(100) == list(range(100))
    assert stats.downsample_indices(0) == []
