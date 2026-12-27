# -*- coding: utf-8 -*-
"""A2 数据源：同花顺 90 行业映射/新浪回退、财联社快讯过滤/回退/上限、meta.sources 组装。

全部 mock，不联网。
"""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from app.services.leek import fetch

AS_OF = "2026-12-09"
THROTTLE = SimpleNamespace(wait=lambda host: None)


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch):
    monkeypatch.setattr(fetch, "with_retry", lambda fn, attempts=3, base_delay=5.0: fn())


# ---------- 同花顺 90 行业 ----------
def _ths_df() -> pd.DataFrame:
    return pd.DataFrame([
        {"序号": 1, "板块": "旅游及酒店", "涨跌幅": 1.72, "总成交量": 832.05,
         "总成交额": 63.0, "净流入": -2.05, "上涨家数": 20, "下跌家数": 14,
         "均价": 7.57, "领涨股": "西安饮食", "领涨股-最新价": 7.55,
         "领涨股-涨跌幅": 10.06},
        {"序号": 2, "板块": "电机", "涨跌幅": 1.66, "总成交量": 287.9,
         "总成交额": 48.68, "净流入": -0.46, "上涨家数": 18, "下跌家数": 8,
         "均价": 16.91, "领涨股": "迪贝电气", "领涨股-最新价": 15.62,
         "领涨股-涨跌幅": 10.0},
    ])


def test_ths_boards_mapping(monkeypatch):
    monkeypatch.setattr("akshare.stock_board_industry_summary_ths", lambda: _ths_df())
    degraded: list[dict] = []
    boards, info = fetch.fetch_sector_boards_ths(THROTTLE, degraded)

    assert info["source"] == "ths"
    assert info["count"] == 2
    assert info["fetched_at"]
    b = boards["THS-旅游及酒店"]
    assert b == {
        "name": "旅游及酒店", "pct": 1.72, "main": -2.05, "amt": 63.0,
        "up": 20, "down": 14, "lead": "西安饮食", "lead_pct": 10.06,
    }
    assert boards["THS-电机"]["lead"] == "迪贝电气"
    assert not degraded


def test_ths_failure_falls_back_to_sina(monkeypatch):
    def boom():
        raise RuntimeError("ths 502")

    monkeypatch.setattr("akshare.stock_board_industry_summary_ths", boom)
    sina = pd.DataFrame([{"板块": "陶瓷行业", "涨跌幅": 0.5,
                          "总成交额": 120_000_000.0}])
    monkeypatch.setattr("akshare.stock_sector_spot", lambda indicator=None: sina)

    degraded: list[dict] = []
    boards, info = fetch.fetch_sector_boards_ths(THROTTLE, degraded)

    assert info["source"] == "sina"
    assert info["count"] == 1
    assert "SINA-陶瓷行业" in boards
    assert boards["SINA-陶瓷行业"]["main"] is None
    assert any("分类较旧" in d["reason"] for d in degraded)


def test_ths_empty_falls_back_and_records_reason(monkeypatch):
    monkeypatch.setattr("akshare.stock_board_industry_summary_ths", lambda: pd.DataFrame())
    monkeypatch.setattr("akshare.stock_sector_spot",
                        lambda indicator=None: pd.DataFrame([{"板块": "陶瓷行业", "涨跌幅": 0.5,
                                                              "总成交额": 1e8}]))
    degraded: list[dict] = []
    boards, info = fetch.fetch_sector_boards_ths(THROTTLE, degraded)
    assert info["source"] == "sina"
    assert any("为空" in d["reason"] for d in degraded)


# ---------- 财联社快讯 ----------
def _news_row(title: str, date_: str = AS_OF, time_: str = "10:00:00") -> dict:
    return {"标题": title, "内容": "", "发布日期": date_, "发布时间": time_}


def test_news_filter_window_keywords_and_cap(monkeypatch):
    base = [
        _news_row(f"央行与A股ETF快讯{i}", time_=f"{9 + i // 8:02d}:{(i * 13) % 60:02d}:00")
        for i in range(25)
    ]
    outside = [
        _news_row("央行深夜公告", time_="18:30:00"),
        _news_row("央行早间公告", time_="08:59:00"),
        _news_row("足球比赛结果", time_="10:00:00"),
        _news_row("央行昨日旧闻", date_="2026-12-08", time_="10:00:00"),
    ]
    monkeypatch.setattr("akshare.stock_news_global_cls",
                        lambda symbol="全部": pd.DataFrame(base + outside))

    degraded: list[dict] = []
    news, src = fetch.fetch_news(AS_OF, THROTTLE, degraded)

    assert src == "cls"
    assert len(news) == fetch.NEWS_MAX_ITEMS  # 上限 20 条
    assert all("央行" in n["title"] for n in news)
    assert all("09:00" <= n["time"] <= "16:00" for n in news)
    assert all(n["source"] == "财联社" for n in news)
    times = [n["time"] for n in news]
    assert times == sorted(times)


def test_news_window_boundaries_inclusive(monkeypatch):
    rows = [
        _news_row("央行九点整消息", time_="09:00:00"),
        _news_row("央行十六点整消息", time_="16:00:00"),
        _news_row("央行十六点零一消息", time_="16:01:30"),
        _news_row("足球场边新闻", time_="12:00:00"),
    ]
    monkeypatch.setattr("akshare.stock_news_global_cls",
                        lambda symbol="全部": pd.DataFrame(rows))
    news, src = fetch.fetch_news(AS_OF, THROTTLE, [])
    assert src == "cls"
    assert [n["time"] for n in news] == ["09:00", "16:00"]


def test_news_falls_back_to_em_then_none(monkeypatch):
    def boom():
        raise RuntimeError("cls down")

    monkeypatch.setattr("akshare.stock_news_global_cls", boom)
    em = pd.DataFrame([{"标题": "券商板块异动", "摘要": "x",
                        "发布时间": "2026-12-09 10:30:00", "链接": "u"}])
    monkeypatch.setattr("akshare.stock_news_global_em", lambda: em)

    news, src = fetch.fetch_news(AS_OF, THROTTLE, [])
    assert src == "em"
    assert news[0]["title"] == "券商板块异动"
    assert news[0]["time"] == "10:30"
    assert news[0]["source"] == "东财"

    def boom_em():
        raise RuntimeError("em down")

    def boom_cx():
        raise RuntimeError("cx down")

    monkeypatch.setattr("akshare.stock_news_global_em", boom_em)
    monkeypatch.setattr("akshare.stock_news_main_cx", boom_cx)
    degraded: list[dict] = []
    news2, src2 = fetch.fetch_news(AS_OF, THROTTLE, degraded)
    assert news2 == [] and src2 == "none"
    assert any("均不可用" in d["reason"] for d in degraded)


def test_news_skips_em_when_breaker_tripped(monkeypatch):
    calls = {"em": 0}

    def boom():
        raise RuntimeError("cls down")

    def em():
        calls["em"] += 1
        return pd.DataFrame([{"标题": "A股异动", "发布时间": "2026-12-09 10:00:00"}])

    monkeypatch.setattr("akshare.stock_news_global_cls", boom)
    monkeypatch.setattr("akshare.stock_news_global_em", em)
    monkeypatch.setattr("akshare.stock_news_main_cx", boom)
    breaker = fetch.EmCircuitBreaker()
    breaker.failure(RuntimeError("Push2RateLimitError 限流"))

    news, src = fetch.fetch_news(AS_OF, THROTTLE, [], breaker=breaker)
    assert calls["em"] == 0  # 熔断后跳过东财快讯
    assert news == [] and src == "none"


# ---------- collect 组装 meta.sources / meta.boards ----------
def test_collect_sets_boards_news_sources_and_bundle(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(fetch, "load_bundle", lambda as_of: None)
    saved: dict = {}

    def fake_save(as_of, bundle):
        saved["bundle"] = bundle
        return tmp_path

    monkeypatch.setattr(fetch, "save_bundle", fake_save)
    monkeypatch.setattr(
        fetch, "fetch_indices",
        lambda *a, **k: ({n: [] for n in fetch.INDEX_SYMBOLS},
                         {n: "tx" for n in fetch.INDEX_SYMBOLS}))
    monkeypatch.setattr(fetch, "fetch_breadth",
                        lambda *a, **k: {"up": 3000, "down": 2000, "stat_date": AS_OF})
    monkeypatch.setattr(fetch, "fetch_pools",
                        lambda *a, **k: ({"tc": 10, "pool": []}, {"tc": 3, "pool": []}, 1, False))
    monkeypatch.setattr(
        fetch, "fetch_sector_boards_ths",
        lambda *a, **k: ({"THS-X": {"name": "X", "pct": 1.0, "main": 2.0}},
                         {"source": "ths", "count": 1, "fetched_at": "2026-12-09T17:00:00"}))
    monkeypatch.setattr(fetch, "fetch_etf_spot", lambda *a, **k: {})
    monkeypatch.setattr(fetch, "build_etfs", lambda *a, **k: {})
    monkeypatch.setattr(fetch, "build_zt_hist",
                        lambda *a, **k: ([], {"repaired": 0, "backup": None}))
    monkeypatch.setattr(fetch, "fetch_news",
                        lambda *a, **k: ([{"title": "A股快讯", "time": "10:00", "source": "财联社"}], "cls"))
    monkeypatch.setattr(fetch, "fetch_minute_timeline",
                        lambda *a, **k: {"rows": [{"time": "09:35"}], "tail30": {}})

    bundle = fetch.collect(AS_OF)

    assert bundle["meta"]["sources"]["boards"] == "ths"
    assert bundle["meta"]["sources"]["news"] == "cls"
    assert bundle["meta"]["boards"]["source"] == "ths"
    assert bundle["meta"]["boards"]["count"] == 1
    assert bundle["news"][0]["title"] == "A股快讯"
    assert bundle["timeline"]["rows"]
    q = bundle["meta"]["quality"]
    assert q["boards"]["source"] == "ths" and q["boards"]["count"] == 1
    assert q["boards"]["fetched_at"] == "2026-12-09T17:00:00"
    assert q["news"]["source"] == "cls" and q["news"]["count"] == 1
    assert q["timeline"]["ok"] is True and q["timeline"]["points"] == 1
    assert saved["bundle"] is bundle
