# -*- coding: utf-8 -*-
"""银行 fetch 薄包装解析测试（全部离线：fake akshare，不触网）。"""
from __future__ import annotations

import math
import time
from datetime import date
from types import SimpleNamespace

import pytest

from app.services.bank import fetch


class FakeDF:
    def __init__(self, records):
        self._records = list(records)

    def __len__(self):
        return len(self._records)

    def to_dict(self, orient="records"):
        assert orient == "records"
        return [dict(r) for r in self._records]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(fetch, "_sleep", lambda *_: None)


def _fake_ak(**funcs):
    return SimpleNamespace(**funcs)


# ---------------------------------------------------------------------------
# A 股行情
# ---------------------------------------------------------------------------
def test_fetch_a_spot_prefers_tencent(monkeypatch):
    df = FakeDF([
        {"code": "sh600036", "name": "招商银行", "zxj": "44.09", "pn": "0.94",
         "pe_ttm": "7.27", "zsz": "11119.43"},
        {"code": "sz002142", "name": "宁波银行", "zxj": "35.69", "pn": "0.96",
         "pe_ttm": "7.36", "zsz": "2356.82"},
        {"code": "sh601169", "name": "北京银行", "zxj": "6.14", "pn": "nan",
         "pe_ttm": "-", "zsz": "1298.18"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(stock_zh_a_spot_tx=lambda: df))
    snap = fetch.fetch_a_spot()
    assert snap["source"] == "tencent"
    rows = snap["rows"]
    assert set(rows) == {"600036", "002142", "601169"}
    c = rows["600036"]
    assert c["name"] == "招商银行"
    assert c["price"] == 44.09 and c["pb"] == 0.94 and c["pe"] == 7.27
    assert c["pe_kind"] == "ttm" and c["pb_kind"] == "vendor"
    assert c["market_cap"] == pytest.approx(11119.43e8)
    # NaN/'-' → None（不写 0）
    assert rows["601169"]["pb"] is None and rows["601169"]["pe"] is None


def test_fetch_a_spot_falls_back_to_eastmoney(monkeypatch):
    def _boom():
        raise RuntimeError("Push2RateLimitError")

    em = FakeDF([{"代码": "600036", "名称": "招商银行", "最新价": 44.09,
                  "市净率": 0.94, "市盈率-动态": 6.9, "总市值": 1111943000000.0}])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_zh_a_spot_tx=_boom, stock_zh_a_spot_em=lambda: em))
    snap = fetch.fetch_a_spot()
    assert snap["source"] == "eastmoney"
    c = snap["rows"]["600036"]
    assert c["pe_kind"] == "dynamic" and c["pe"] == 6.9
    assert c["pb"] == 0.94 and c["market_cap"] == pytest.approx(1111943000000.0)


def test_fetch_a_spot_both_fail_raises():
    def _boom():
        raise RuntimeError("down")

    old = fetch._ak
    fetch._ak = lambda: _fake_ak(stock_zh_a_spot_tx=_boom, stock_zh_a_spot_em=_boom)
    try:
        with pytest.raises(fetch.FetchError) as ei:
            fetch.fetch_a_spot()
        assert "A 股行情快照失败" in str(ei.value)
    finally:
        fetch._ak = old


# ---------------------------------------------------------------------------
# A 股财务指标
# ---------------------------------------------------------------------------
def _a_fin_frame():
    return FakeDF([
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2026-09-30 00:00:00",
         "REPORT_TYPE": "三季报", "REPORT_DATE_NAME": "2026三季报",
         "NOTICE_DATE": "2026-10-31 00:00:00", "CURRENCY": "CNY",
         "EPSJB": "4.57", "BPS": "46.87", "ROEJQ": "10.1175",
         "NONPERLOAN": "0.94", "BLDKBBL": "389.39", "HXYJBCZL": "14.39",
         "NET_INTEREST_MARGIN": "1.82", "NEWCAPITALADER": "18.65",
         "FIRST_ADEQUACY_RATIO": "16.89"},
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2026-06-30 00:00:00",
         "REPORT_TYPE": "中报", "REPORT_DATE_NAME": "2026中报",
         "NOTICE_DATE": "2026-08-29 00:00:00", "CURRENCY": "CNY",
         "EPSJB": "2.98", "BPS": "45.40", "ROEJQ": "6.71",
         "NONPERLOAN": "0.94", "BLDKBBL": "385.10", "HXYJBCZL": "14.07",
         "NET_INTEREST_MARGIN": "1.83"},
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2025-12-31 00:00:00",
         "REPORT_TYPE": "年报", "REPORT_DATE_NAME": "2025年报",
         "NOTICE_DATE": "2026-03-28 00:00:00", "CURRENCY": "CNY",
         "EPSJB": "5.70", "BPS": "43.43", "ROEJQ": "13.44",
         "NONPERLOAN": "0.94", "BLDKBBL": "391.79", "HXYJBCZL": "14.16",
         "NET_INTEREST_MARGIN": "1.87", "NEWCAPITALADER": "18.24"},
    ])


def test_fetch_a_financial_parse(monkeypatch):
    calls = {}

    def _ind(symbol=None, indicator=None):
        calls["symbol"] = symbol
        calls["indicator"] = indicator
        return _a_fin_frame()

    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_financial_analysis_indicator_em=_ind))
    fin = fetch.fetch_a_financial("600036")
    assert calls == {"symbol": "600036.SH", "indicator": "按报告期"}
    assert fin["report_period"] == "2026-09-30"
    assert fin["disclosure_date"] == "2026-10-31"
    assert fin["annual_report_period"] == "2025-12-31"
    assert fin["annual_disclosure_date"] == "2026-03-28"
    assert fin["bps"] == 46.87 and fin["eps"] == 4.57 and fin["eps_annual"] == 5.70
    assert fin["eps_ttm"] is None
    # ROE：年报加权（小数）；最新报告期为期间累计
    assert fin["roe"] == pytest.approx(0.1344)
    assert "2025年报" in fin["roe_basis"] and "需可持续化" in fin["roe_basis"]
    assert fin["roe_latest"] == pytest.approx(0.101175)
    assert "期间累计" in fin["roe_latest_basis"]
    assert fin["npl_ratio"] == 0.94 and fin["provision_coverage"] == 389.39
    assert fin["cet1"] == 14.39 and fin["nim"] == 1.82
    assert fin["capital_adequacy"] == 18.65 and fin["tier1"] == 16.89
    assert fin["fin_currency"] == "CNY"
    assert fin["source"]["interface"] == "stock_financial_analysis_indicator_em"


def test_fetch_a_financial_sz_symbol_and_missing_quality(monkeypatch):
    calls = {}

    def _ind(symbol=None, indicator=None):
        calls["symbol"] = symbol
        return FakeDF([
            {"SECURITY_NAME_ABBR": "北京银行", "REPORT_DATE": "2026-09-30 00:00:00",
             "REPORT_TYPE": "三季报", "REPORT_DATE_NAME": "2026三季报",
             "NOTICE_DATE": "2026-10-31 00:00:00", "EPSJB": "1.0", "BPS": "13.77",
             "ROEJQ": "7.47", "NONPERLOAN": "1.29", "BLDKBBL": "200.59",
             "HXYJBCZL": "15.05", "NET_INTEREST_MARGIN": "nan"},
            {"SECURITY_NAME_ABBR": "北京银行", "REPORT_DATE": "2025-12-31 00:00:00",
             "REPORT_TYPE": "年报", "REPORT_DATE_NAME": "2025年报",
             "NOTICE_DATE": "2026-04-28 00:00:00", "EPSJB": "0.78", "BPS": "12.97",
             "ROEJQ": "6.11", "NONPERLOAN": "1.29", "BLDKBBL": "200.21",
             "HXYJBCZL": "12.88", "NET_INTEREST_MARGIN": "1.27"},
        ])

    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_financial_analysis_indicator_em=_ind))
    fin = fetch.fetch_a_financial("002142")   # 深市代码 → .SZ
    assert calls["symbol"] == "002142.SZ"
    assert fin["roe"] == pytest.approx(0.0611)
    assert fin["nim"] is None                  # 缺失 → None，不写 0
    assert fin["capital_adequacy"] is None
    assert fin["tier1"] is None


# ---------------------------------------------------------------------------
# A 股分红（巨潮，按报告时间财年）
# ---------------------------------------------------------------------------
def test_fetch_a_dividend_fiscal_year_sum(monkeypatch):
    df = FakeDF([
        {"报告时间": "2024年报", "分红类型": "年度分红", "派息比例": "20.00",
         "实施方案分红说明": "10派20元(含税)"},
        {"报告时间": "2025半年报", "分红类型": "中期分红", "派息比例": "10.13",
         "实施方案分红说明": "10派10.13元(含税)"},
        {"报告时间": "2025年报", "分红类型": "年度分红", "派息比例": "10.03",
         "实施方案分红说明": "10派10.03元(含税)"},
        {"报告时间": "2005年报", "分红类型": "股改分红", "派息比例": "1.00"},
        {"报告时间": "2004年报", "分红类型": "年度分红", "派息比例": "nan"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_dividend_cninfo=lambda symbol=None: df))
    div = fetch.fetch_a_dividend("600036")
    assert div["fiscal_year"] == 2025
    assert div["dps"] == pytest.approx(2.016)
    assert {c["type"] for c in div["components"]} == {"中期分红", "年度分红"}


def test_fetch_a_dividend_no_annual(monkeypatch):
    df = FakeDF([{"报告时间": "2025半年报", "分红类型": "中期分红", "派息比例": "5.0"}])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_dividend_cninfo=lambda symbol=None: df))
    div = fetch.fetch_a_dividend("600036")
    assert div["fiscal_year"] is None and div["dps"] is None


# ---------------------------------------------------------------------------
# 港股快照 / 财务 / 分红 / 汇率 / 历史
# ---------------------------------------------------------------------------
def test_fetch_hk_spot_parses_date(monkeypatch):
    df = FakeDF([
        {"代码": "00005", "中文名称": "汇丰控股", "最新价": 123.4,
         "日期时间": "2026/12/24 12:08:50"},
        {"代码": "5", "中文名称": "重复低价", "最新价": 0, "日期时间": "2026/12/24 12:08:50"},
        {"代码": "700", "中文名称": "腾讯控股", "最新价": 600.0, "日期时间": "2026/12/24 12:08:50"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(stock_hk_spot_sina=lambda: df))
    spot = fetch.fetch_hk_spot()
    assert set(spot) == {"00005", "00700"}
    assert spot["00005"]["price"] == 123.4
    assert spot["00005"]["price_date"] == "2026-12-24"
    assert spot["00005"]["name"] == "汇丰控股"


def test_fetch_fx_and_errors(monkeypatch):
    df = FakeDF([
        {"货币对": "HKD/CNY", "买报价": 0.852, "卖报价": 0.85278},
        {"货币对": "USD/CNY", "买报价": 6.68123, "卖报价": 6.68127},
        {"货币对": "CNY/MYR", "买报价": None, "卖报价": None},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(fx_spot_quote=lambda: df))
    fx = fetch.fetch_fx()
    assert fx["HKD/CNY"] == pytest.approx((0.852 + 0.85278) / 2)
    assert fx["USD/CNY"] == pytest.approx(6.68125)
    # 缺 HKD/CNY → FetchError
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        fx_spot_quote=lambda: FakeDF([{"货币对": "USD/CNY", "买报价": 7, "卖报价": 7.1}])))
    with pytest.raises(fetch.FetchError):
        fetch.fetch_fx()


def _hk_fin_frame():
    return FakeDF([
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2026-09-30 00:00:00",
         "DATE_TYPE_CODE": "004", "BPS": "46.867733", "BASIC_EPS": "4.57",
         "EPS_TTM": "6.062091", "ROE_AVG": "8.774546", "CURRENCY": "人民币"},
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2026-06-30 00:00:00",
         "DATE_TYPE_CODE": "002", "BPS": "45.402498", "BASIC_EPS": "2.98",
         "EPS_TTM": "6.014946", "ROE_AVG": "5.840159", "CURRENCY": "人民币"},
        {"SECURITY_NAME_ABBR": "招商银行", "REPORT_DATE": "2025-12-31 00:00:00",
         "DATE_TYPE_CODE": "001", "BPS": "43.434762", "BASIC_EPS": "5.70",
         "EPS_TTM": "5.954874", "ROE_AVG": "12.019822", "CURRENCY": "人民币"},
    ])


def test_fetch_hk_financial_cny(monkeypatch):
    seen = {}

    def _ind(symbol=None, indicator=None):
        seen.update(symbol=symbol, indicator=indicator)
        return _hk_fin_frame()

    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_financial_hk_analysis_indicator_em=_ind))
    fin = fetch.fetch_hk_financial("03968")
    assert seen == {"symbol": "03968", "indicator": "报告期"}
    assert fin["fin_currency"] == "CNY"
    assert fin["report_period"] == "2026-09-30" and fin["annual_report_period"] == "2025-12-31"
    assert fin["bps"] == pytest.approx(46.867733)
    assert fin["eps"] == 4.57 and fin["eps_ttm"] == pytest.approx(6.062091)
    assert fin["eps_annual"] == 5.70
    assert fin["roe"] == pytest.approx(0.12019822, abs=1e-6)
    assert "平均ROE" in fin["roe_basis"] and "需可持续化" in fin["roe_basis"]
    assert fin["roe_latest"] == pytest.approx(0.08774546, abs=1e-6)
    assert "未年化" in fin["roe_latest_basis"]
    # 港股无质量指标/披露日 → None（未获取，不猜）
    for key in ("npl_ratio", "provision_coverage", "cet1", "nim", "disclosure_date"):
        assert fin[key] is None


def test_fetch_hk_financial_usd_reporter_values_are_hkd(monkeypatch):
    # 汇丰：CURRENCY 在 美元/HKD 间跳变，但数值为港元列示 → fin_currency=HKD
    df = FakeDF([
        {"SECURITY_NAME_ABBR": "汇丰控股", "REPORT_DATE": "2026-09-30 00:00:00",
         "DATE_TYPE_CODE": "004", "BPS": "77.148203", "BASIC_EPS": "8.553577",
         "EPS_TTM": "10.393908", "ROE_AVG": "11.020553", "CURRENCY": "HKD"},
        {"SECURITY_NAME_ABBR": "汇丰控股", "REPORT_DATE": "2025-12-31 00:00:00",
         "DATE_TYPE_CODE": "001", "BPS": "72.963275", "BASIC_EPS": "8.504848",
         "EPS_TTM": "8.635788", "ROE_AVG": "11.013627", "CURRENCY": "美元"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_financial_hk_analysis_indicator_em=lambda symbol=None, indicator=None: df))
    fin = fetch.fetch_hk_financial("00005")
    assert fin["fin_currency"] == "HKD"
    assert fin["annual_currency_text"] == "美元"
    assert fin["bps"] == pytest.approx(77.148203)


def test_parse_hkd_amount_variants():
    assert fetch.parse_hkd_amount("每股派港币0.29元") == 0.29
    assert fetch.parse_hkd_amount("每股派人民币1.003元(相当于港币1.153271元)") == pytest.approx(1.153271)
    assert fetch.parse_hkd_amount("每股派美元0.1元,每股派港元0.783194元") == pytest.approx(0.783194)
    assert fetch.parse_hkd_amount("每股派人民币0.21575元(相当于港币0.252021元(计算值))") == pytest.approx(0.252021)
    assert fetch.parse_hkd_amount("每股派人民币0.18元") is None
    assert fetch.parse_hkd_amount(None) is None


def test_fetch_hk_dividend_picks_latest_final_fy(monkeypatch):
    df = FakeDF([
        {"财政年度": "2026", "分配类型": "中期分配", "分红方案": "每股派人民币1.043元(相当于港币1.218458元)"},
        {"财政年度": "2026", "分配类型": "中期分配", "分红方案": "每股派港币0.10元"},
        {"财政年度": "2025", "分配类型": "年度分配", "分红方案": "每股派人民币1.003元(相当于港币1.153271元)"},
        {"财政年度": "2025", "分配类型": "中期分配", "分红方案": "每股派人民币1.013元(相当于港币1.118595元)"},
        {"财政年度": "2024", "分配类型": "年度分配", "分红方案": "每股派港币9.99元"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_hk_dividend_payout_em=lambda symbol=None: df))
    div = fetch.fetch_hk_dividend("03968")
    assert div["fiscal_year"] == 2025
    assert div["dps"] == pytest.approx(1.153271 + 1.118595)
    assert div["has_special"] is False


def test_fetch_hk_dividend_quarterly_and_special(monkeypatch):
    df = FakeDF([
        {"财政年度": "2026", "分配类型": "一季度分配", "分红方案": "每股派港币0.29元"},
        {"财政年度": "2025", "分配类型": "年度分配", "分红方案": "每股派港币1.255元"},
        {"财政年度": "2025", "分配类型": "三季度分配", "分红方案": "每股派港币0.29元"},
        {"财政年度": "2025", "分配类型": "中期分配", "分红方案": "每股派港币0.29元"},
        {"财政年度": "2025", "分配类型": "一季度分配", "分红方案": "每股派港币0.29元"},
        {"财政年度": "2025", "分配类型": "特别分配", "分红方案": "每股派港币0.10元"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_hk_dividend_payout_em=lambda symbol=None: df))
    div = fetch.fetch_hk_dividend("02388")
    assert div["fiscal_year"] == 2025
    assert div["dps"] == pytest.approx(1.255 + 0.29 * 3 + 0.10)
    assert div["has_special"] is True


def test_fetch_hk_dividend_hsbc_quarters(monkeypatch):
    df = FakeDF([
        {"财政年度": "2025", "分配类型": "四季度分配", "分红方案": "每股派美元0.45元(相当于港币3.522942元)"},
        {"财政年度": "2025", "分配类型": "三季度分配", "分红方案": "每股派美元0.1元(相当于港币0.777722元)"},
        {"财政年度": "2025", "分配类型": "二季度分配", "分红方案": "每股派美元0.1元(相当于港币0.777678元)"},
        {"财政年度": "2025", "分配类型": "一季度分配", "分红方案": "每股派美元0.1元(相当于港币0.783972元)"},
        {"财政年度": "2026", "分配类型": "一季度分配", "分红方案": "每股派美元0.1元(相当于港币0.783188元)"},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_hk_dividend_payout_em=lambda symbol=None: df))
    div = fetch.fetch_hk_dividend("00005")
    assert div["fiscal_year"] == 2025
    assert div["dps"] == pytest.approx(3.522942 + 0.777722 + 0.777678 + 0.783972)


def test_fetch_valuation_history_merges_pb_pe(monkeypatch):
    from datetime import date as D

    def _baidu(symbol=None, indicator=None, period=None):
        assert period == "近五年"
        if indicator == "市净率":
            return FakeDF([
                {"date": D(2026, 12, 24), "value": 0.93},
                {"date": D(2026, 12, 25), "value": 0.94},
                {"date": D(2026, 12, 23), "value": float("nan")},
            ])
        assert indicator == "市盈率(TTM)"
        return FakeDF([
            {"date": D(2026, 12, 25), "value": 7.27},
            {"date": D(2026, 12, 24), "value": 7.25},
        ])

    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(stock_zh_valuation_baidu=_baidu))
    rows = fetch.fetch_valuation_history("CN", "600036")
    assert [r["date"] for r in rows] == ["2026-12-24", "2026-12-25"]
    assert rows[1] == {"date": "2026-12-25", "pb": 0.94, "pe": 7.27}
    # 空序列 → FetchError
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_zh_valuation_baidu=lambda symbol=None, indicator=None, period=None: FakeDF([])))
    with pytest.raises(fetch.FetchError):
        fetch.fetch_valuation_history("CN", "600036")
    with pytest.raises(fetch.FetchError):
        fetch.fetch_valuation_history("US", "JPM")


def test_fetch_hk_market_cap(monkeypatch):
    df = FakeDF([
        {"date": date(2026, 12, 24), "value": 21100.0},
        {"date": date(2026, 12, 25), "value": 21101.46},
    ])
    monkeypatch.setattr(fetch, "_ak", lambda: _fake_ak(
        stock_hk_valuation_baidu=lambda symbol=None, indicator=None, period=None: df))
    mc = fetch.fetch_hk_market_cap("00005")
    assert mc["market_cap"] == pytest.approx(21101.46e8)
    assert mc["date"] == "2026-12-25"


# ---------------------------------------------------------------------------
# 超时 / 重试
# ---------------------------------------------------------------------------
def test_call_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr(fetch, "_sleep", lambda *_: None)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("reset")
        return 7

    assert fetch._call(flaky, label="flaky", retries=2, timeout=5) == 7
    assert calls["n"] == 2


def test_call_exhausts_retries():
    calls = {"n": 0}

    def always_bad():
        calls["n"] += 1
        raise ConnectionError("reset")

    with pytest.raises(fetch.FetchError) as ei:
        fetch._call(always_bad, label="bad", retries=2, timeout=5)
    assert calls["n"] == 2
    assert "bad 失败（尝试 2 次）" in str(ei.value)


def test_call_timeout_is_bounded():
    def slow():
        time.sleep(0.5)
        return 1

    t0 = time.time()
    with pytest.raises(fetch.FetchError) as ei:
        fetch._call(slow, label="slow", retries=1, timeout=0.05)
    assert time.time() - t0 < 0.45
    assert "未返回" in str(ei.value)
