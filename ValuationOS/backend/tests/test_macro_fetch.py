# -*- coding: utf-8 -*-
"""宏观抓取/解析：财政部 CSV、Fed HTML、新浪美股/外盘、DXY、VIX、金油比（离线）。"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import pytest

from app import db as app_db
from app.services.macro import fetch as macro_fetch
from app.services.macro import store as macro_store

FIXTURES = Path(__file__).parent / "fixtures" / "macro"


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    monkeypatch.setattr(macro_store, "MACRO_DIR", tmp_path / "macro")
    return app_db


# ---------------------------------------------------------------------------
# 美国财政部 CSV（按列名，2025+ 含 1.5 Month）
# ---------------------------------------------------------------------------
def test_treasury_2026_headers_by_name():
    text = (FIXTURES / "treasury_2026.csv").read_text(encoding="utf-8")
    assert "1.5 Month" in text.splitlines()[0]
    rows = macro_fetch.parse_treasury_csv(text)
    by_key = {(r["series"], r["date"]): r["value"] for r in rows}
    assert by_key[("us_yield_1y", "2026-12-09")] == pytest.approx(4.70)
    assert by_key[("us_yield_5y", "2026-12-09")] == pytest.approx(4.78)
    assert by_key[("us_yield_10y", "2026-12-09")] == pytest.approx(4.92)
    assert by_key[("us_yield_30y", "2026-12-09")] == pytest.approx(5.31)
    # 1.5 Month 的 4.33 不能被误当 5Y
    assert by_key[("us_yield_5y", "2026-12-09")] != pytest.approx(4.33)


def test_treasury_2021_headers_and_units():
    text = (FIXTURES / "treasury_2021.csv").read_text(encoding="utf-8")
    rows = macro_fetch.parse_treasury_csv(text)
    by_key = {(r["series"], r["date"]): r["value"] for r in rows}
    assert by_key[("us_yield_1y", "2021-12-31")] == pytest.approx(0.39)
    assert by_key[("us_yield_10y", "2021-12-31")] == pytest.approx(1.52)
    assert by_key[("us_yield_30y", "2021-12-31")] == pytest.approx(1.90)


def test_treasury_skips_empty_and_invalid_rows():
    text = ("Date,\"1 Yr\",\"5 Yr\",\"10 Yr\",\"30 Yr\"\n"
            "12/10/2026,,,,\n"
            "bad-row,4.7,4.8,4.9,5.3\n"
            "12/09/2026,4.70,4.78,4.92,5.31\n")
    rows = macro_fetch.parse_treasury_csv(text)
    dates = {r["date"] for r in rows}
    assert dates == {"2026-12-09"}
    assert len(rows) == 4


def test_treasury_fetch_failure_returns_error(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def down(url):
        raise ConnectionError("treasury down")

    rows, err = macro_fetch.fetch_treasury_year(2026, get_text=down)
    assert rows == []
    assert "ConnectionError" in err


# ---------------------------------------------------------------------------
# 美联储 HTML
# ---------------------------------------------------------------------------
def test_fed_html_parses_2026_and_2025():
    html = (FIXTURES / "fed_openmarket_sample.html").read_text(encoding="utf-8")
    events = macro_fetch.parse_fed_html(html)
    by_date = {e["date"]: e for e in events}
    assert by_date["2026-12-10"] == {
        "date": "2026-12-10", "direction": "hike", "change_bp": 25,
        "target_low": 4.00, "target_high": 4.25}
    assert by_date["2026-09-17"]["target_low"] == pytest.approx(3.75)
    assert by_date["2026-09-17"]["target_high"] == pytest.approx(4.00)
    assert by_date["2025-12-11"]["direction"] == "cut"
    assert by_date["2025-12-11"]["change_bp"] == -25
    assert by_date["2025-12-11"]["target_low"] == pytest.approx(3.50)
    assert by_date["2025-12-11"]["target_high"] == pytest.approx(3.75)
    assert [e["date"] for e in events] == sorted(e["date"] for e in events)


def test_fed_html_single_point_level_and_empty_rows():
    html = """<html><body><h4>2008</h4><table>
    <tr><td>October 8</td><td>0</td><td>50</td><td>1.25</td></tr>
    <tr><td></td><td></td><td></td><td></td></tr>
    </table></body></html>"""
    events = macro_fetch.parse_fed_html(html)
    assert events == [{"date": "2008-10-08", "direction": "cut",
                       "change_bp": -50, "target_low": 1.25,
                       "target_high": 1.25}]


def test_fed_fetch_failure(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def down(url):
        raise TimeoutError("fed down")

    events, err = macro_fetch.fetch_fed_events(get_text=down)
    assert events == []
    assert "TimeoutError" in err


# ---------------------------------------------------------------------------
# 新浪美股 / 外盘 / DXY / VIX
# ---------------------------------------------------------------------------
def test_sina_us_index_parse():
    df = pd.read_csv(FIXTURES / "sina_us_inx_sample.csv",
                     dtype={"date": str})
    values = macro_fetch.parse_sina_daily_frame(df)
    assert values["2026-12-09"] == pytest.approx(7258.0698)
    df2 = pd.read_csv(FIXTURES / "sina_us_ixic_sample.csv",
                      dtype={"date": str})
    values2 = macro_fetch.parse_sina_daily_frame(df2)
    assert values2["2026-12-09"] == pytest.approx(24063.3828)


def test_foreign_futures_drop_today_unfinished_row():
    for name, expected in (("sina_xau_sample.csv", 3832.58),
                           ("sina_oil_sample.csv", 90.00),
                           ("sina_hg_sample.csv", 568.95)):
        df = pd.read_csv(FIXTURES / name, dtype={"date": str})
        values = macro_fetch.parse_sina_daily_frame(
            df, drop_today="2026-12-10")
        assert values["2026-12-09"] == pytest.approx(expected)
        assert "2026-12-10" not in values


def test_dxy_jsonp_field_order_and_drop_today():
    text = (FIXTURES / "sina_dxy_sample.txt").read_text(encoding="utf-8")
    values = macro_fetch.parse_dxy_jsonp(text)
    # O/L/H/C：close 是第 5 个字段；12-10 为未收盘行
    assert values["2026-12-09"] == pytest.approx(104.5666)
    assert values["2026-12-09"] != pytest.approx(105.2441)  # 不是 H
    assert values["2026-12-09"] != pytest.approx(104.5516)  # 不是 L
    dropped = macro_fetch.parse_dxy_jsonp(text, drop_today="2026-12-10")
    assert "2026-12-10" not in dropped
    assert len(dropped) == len(values) - 1


def test_vix_csv_parse_and_url_redirect(monkeypatch):
    text = (FIXTURES / "cboe_vix_sample.csv").read_text(encoding="utf-8")
    values = macro_fetch.parse_vix_csv(text)
    assert values["2026-12-09"] == pytest.approx(20.73)
    called = {}

    def fake_get(url):
        called["url"] = url
        return text

    values2 = macro_fetch.fetch_vix(get_text=fake_get,
                                    drop_today="2026-12-10")
    assert called["url"] == macro_fetch.VIX_URL
    assert "https://cdn.cboe.com/" in called["url"]
    assert values2["2026-12-09"] == pytest.approx(20.73)


def test_gold_oil_ratio_from_real_fixtures():
    xau_df = pd.read_csv(FIXTURES / "sina_xau_sample.csv",
                         dtype={"date": str})
    oil_df = pd.read_csv(FIXTURES / "sina_oil_sample.csv",
                         dtype={"date": str})
    xau = macro_fetch.parse_sina_daily_frame(xau_df, drop_today="2026-12-10")
    oil = macro_fetch.parse_sina_daily_frame(oil_df, drop_today="2026-12-10")
    ratio = xau["2026-12-09"] / oil["2026-12-09"]
    assert ratio == pytest.approx(42.58, abs=0.01)


# ---------------------------------------------------------------------------
# 存储：白名单 / COALESCE / 事件保留
# ---------------------------------------------------------------------------
def test_upsert_assets_whitelist_and_coalesce(tmp_db):
    day = "2026-12-09"
    assert macro_store.upsert_assets([
        {"series": "us_yield_10y", "date": day, "value": 4.92,
         "source": "treasury_csv", "fetched_at": "t1"},
        {"series": "not_a_series", "date": day, "value": 1.0,
         "source": "x", "fetched_at": "t1"},
        {"series": "vix", "date": day, "value": 0,
         "source": "x", "fetched_at": "t1"},
    ]) == 1
    # NULL/0 不覆盖旧值
    macro_store.upsert_assets([
        {"series": "us_yield_10y", "date": day, "value": None,
         "source": "x", "fetched_at": "t2"},
        {"series": "us_yield_10y", "date": day, "value": 0,
         "source": "x", "fetched_at": "t3"},
    ])
    rows = macro_store.read_series("us_yield_10y")
    assert rows[0]["value"] == pytest.approx(4.92)
    assert rows[0]["fetched_at"] == "t1"
    with pytest.raises(ValueError):
        macro_store.read_series("unknown")


def test_upsert_rate_events_keep_old_on_empty(tmp_db):
    events = [{"date": "2026-12-10", "direction": "hike", "change_bp": 25,
               "target_low": 4.00, "target_high": 4.25}]
    assert macro_store.upsert_rate_events(events) == 1
    assert macro_store.upsert_rate_events([]) == 0
    rows = macro_store.read_events()
    assert len(rows) == 1
    assert rows[0]["target_low"] == pytest.approx(4.00)
    assert macro_store.events_verified_at()
