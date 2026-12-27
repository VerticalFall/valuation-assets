# -*- coding: utf-8 -*-
"""红利指标纯函数：PE 分位/趋势带/总回报/行业聚合/校验/搜索（fixture，不联网）。"""
from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd

from app.services import dividend_data as data


def _business_days(start: str, end: str) -> list[str]:
    d0 = date.fromisoformat(start)
    d1 = date.fromisoformat(end)
    out = []
    cur = d0
    while cur <= d1:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _series(start="2019-01-01", end="2026-12-09", base=5000.0, drift=0.0002):
    days = _business_days(start, end)
    rows = []
    for i, d in enumerate(days):
        close = base * math.exp(drift * i)
        # 创造一个温和周期，让 σ>0
        close *= 1 + 0.05 * math.sin(i / 40)
        pe = 8 + 2 * math.sin(i / 60)
        rows.append({"date": d, "close": round(close, 2), "pe_ttm": round(pe, 2),
                     "total_return": round(close * 1.2, 2)})
    return rows


def test_price_trend_band_reasonably_flat_series():
    rows = _series()
    out = data.price_trend_band(rows, "2026-12-09", 5)
    assert out["insufficient"] is False
    assert out["samples"] >= data.MIN_SAMPLES
    assert out["low"] < out["baseline"] < out["high"]
    # 当前值接近窗口末端基线 → |z| 不应异常大
    assert -3 < out["z"] < 3


def test_price_trend_band_insufficient_short_series():
    rows = _series(start="2025-01-01")[:200]
    out = data.price_trend_band(rows, "2026-12-09", 5)
    assert out["insufficient"] is True
    assert out["baseline"] is None and out["baseline"] is None


def test_pe_percentile_known_distribution():
    # 10 年窗口内 PE 从 1..1000 递增；当前值 750 → 严格小于比例 ≈ 75%
    days = _business_days("2017-01-01", "2026-12-09")
    rows = []
    n = len(days)
    for i, d in enumerate(days):
        rows.append({"date": d, "close": 100.0,
                     "pe_ttm": 1 + i * 999 / (n - 1)})
    last_pe = rows[-1]["pe_ttm"]
    pct10 = data.pe_percentile(rows, rows[-1]["date"], 10)
    assert pct10["insufficient"] is False
    assert 90 <= pct10["pct"] <= 100
    assert pct10["pct"] < 100 or last_pe == max(r["pe_ttm"] for r in rows)

    # 截短到 1 年 → 样本不足，不返回 0/100
    short = rows[-100:]
    out = data.pe_percentile(short, short[-1]["date"], 5)
    assert out["insufficient"] is True and out["pct"] is None


def test_total_return_exact_and_missing_base():
    rows = [
        {"date": "2021-12-09", "total_return": 100.0},
        {"date": "2022-12-09", "total_return": 110.0},
        {"date": "2025-12-09", "total_return": 120.0},
        {"date": "2026-12-09", "total_return": 150.0},
    ]
    out = data.total_return(rows, "2026-12-09", 1)
    assert out["pct"] == 25.0 and out["basis"] == "2025-12-09"
    out5 = data.total_return(rows, "2026-12-09", 5)
    assert out5["pct"] == 50.0 and out5["basis"] == "2021-12-09"
    # 数据不足 10 年基线 → None
    assert data.total_return(rows, "2026-12-09", 10)["pct"] is None


def test_aggregate_industries_coverage_and_key_groups():
    cics = {
        "000001": {"l1": "金融", "l2": "银行"},
        "000002": {"l1": "金融", "l2": "银行"},
        "000003": {"l1": "能源", "l2": "能源"},
        "000004": {"l1": "主要消费", "l2": "食品、饮料与烟草"},
        "000005": {"l1": "可选消费", "l2": "耐用消费品"},
        "000006": {"l1": "工业", "l2": "交通运输"},
    }
    rows = [
        {"code": "000001", "name": "A", "weight": 30.0},
        {"code": "000002", "name": "B", "weight": 20.0},
        {"code": "000003", "name": "C", "weight": 25.0},
        {"code": "000004", "name": "D", "weight": 10.0},
        {"code": "000005", "name": "E", "weight": 10.0},
        {"code": "000006", "name": "F", "weight": 4.0},
        {"code": "999999", "name": "未映射", "weight": 1.0},
    ]
    agg = data.aggregate_industries(rows, cics)
    assert agg["coverage"] == 0.99
    assert agg["unmapped_weight"] == 1.0
    key = data.key_industries(agg["level1"], agg["level2"])
    assert key["bank"] == 50.0
    assert key["energy"] == 25.0
    assert key["consumer"] == 20.0
    assert key["transport"] == 4.0
    top = data.top_constituents(rows, cics, n=3)
    assert [t["code"] for t in top] == ["000001", "000003", "000002"]
    assert top[0]["industry_l2"] == "银行"


def test_validate_weights_sample_sum_and_date():
    rows = [{"date": "2026-11-30", "code": str(i).zfill(6), "name": "x",
             "weight": 100.0 / 100} for i in range(100)]
    assert data.validate_weights(rows, 100) == []
    assert any("样本数" in e for e in data.validate_weights(rows[:99], 100))
    bad = [dict(r) for r in rows]
    bad[0]["weight"] = 10.0
    assert any("权重和" in e for e in data.validate_weights(bad, 100))
    mixed = [dict(r) for r in rows]
    mixed[0]["date"] = "2026-12-01"
    assert any("权重日" in e for e in data.validate_weights(mixed, 100))


def test_validate_industry_and_valuation():
    assert data.validate_industry({"coverage": 0.99}) == []
    assert data.validate_industry({"coverage": 0.90})
    assert data.validate_valuation(None)
    assert data.validate_valuation({"pe1": 9.1, "dy1": 4.4}) == []
    assert data.validate_valuation({"pe1": None, "dy1": 4.4})


def test_parse_value_takes_latest_even_unsorted():
    df = pd.DataFrame({
        "日期": ["2026-11-16", "2026-12-09", "2026-11-30"],
        "市盈率1": [9.45, 9.34, 9.40],
        "市盈率2": [10.99, 10.86, 10.90],
        "股息率1": [4.49, 4.46, 4.47],
        "股息率2": [4.23, 4.27, 4.25],
    })
    out = data.parse_value(df)
    assert out["date"] == "2026-12-09"
    assert out["pe1"] == 9.34 and out["dy1"] == 4.46


def test_parse_weights_zero_pads_and_dates():
    df = pd.DataFrame({
        "日期": ["2026-11-30", "2026-11-30"],
        "成分券代码": ["1", "600519"],
        "成分券名称": ["平安银行", "贵州茅台"],
        "权重": [1.5, 2.5],
    })
    rows = data.parse_weights(df)
    assert rows[0]["code"] == "000001"
    assert rows[1]["code"] == "600519"
    assert {r["date"] for r in rows} == {"2026-11-30"}


def test_parse_etf_scale_and_holdings():
    scale = pd.DataFrame({
        "基金代码": ["512890", "562060"],
        "基金简称": ["红利低波ETF", "标普红利ETF"],
        "统计日期": ["2026-12-09", "2026-12-09"],
        "基金份额": [2.3e10, 2.2e9],
    })
    out = data.parse_etf_scale(scale, "512890")
    assert out["shares"] == 2.3e10 and out["date"] == "2026-12-09"
    assert data.parse_etf_scale(scale, "515100") is None

    hold = pd.DataFrame({
        "证券代码": ["1", "600519"],
        "证券简称": ["平安银行", "贵州茅台"],
        "市值占比": [3.5, 2.5],
    })
    rows = data.parse_holdings_basket(hold)
    assert rows[0]["code"] == "000001" and rows[0]["weight"] == 3.5

    pcf = pd.DataFrame({"交易日期": ["2026-12-08", "2026-12-09"]})
    assert data.parse_pcf_date(pcf) == "2026-12-09"


def test_build_daily_rows_merges_total_return_by_date():
    prices = [{"date": "2026-12-08", "close": 100, "pe_ttm": 9.0},
              {"date": "2026-12-09", "close": 101, "pe_ttm": 9.1}]
    trs = [{"date": "2026-12-09", "close": 120, "pe_ttm": None}]
    rows = data.build_daily_rows(prices, trs)
    assert rows[0]["total_return"] is None
    assert rows[1]["total_return"] == 120


def test_build_snapshot_metrics_three_rulers():
    rows = _series()
    valuation = {"date": "2026-12-09", "pe1": 9.34, "pe2": 10.86,
                 "dy1": 4.46, "dy2": 4.27}
    out = data.build_snapshot_metrics(rows, valuation, "2026-11-30")
    assert out["asof"] == "2026-12-09"
    assert out["valuation_date"] == "2026-12-09"
    assert out["dy1"] == 4.46 and out["dy2"] == 4.27
    assert out["weight_asof"] == "2026-11-30"
    assert out["pe_pct_10y"] is not None
    assert out["price_band_low"] < out["price_baseline"] < out["price_band_high"]
    assert out["tr_1y"] is not None and out["tr_5y"] is not None
    notes = out["notes"]
    assert notes["pe_percentile"]["10y"]["insufficient"] is False


def test_search_aliases_code_pinyin():
    def codes(q):
        return [i["code"] for i in data.search_entities(q)]

    assert "H30269" in codes("低波50")
    assert "H30269" in codes("honglidibo")
    assert "000922" in codes("中证红利")
    assert "CSPSADRP" in codes("标普红利")
    assert "562060" in codes("标普红利")
    assert codes("512890") == ["512890"]
    assert "930955" in codes("红利低波100")
