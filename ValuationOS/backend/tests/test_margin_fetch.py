# -*- coding: utf-8 -*-
"""融资余额：SSE/SZSE/金十解析、单位换算、双边合计、缺口/补缺、COALESCE（离线）。"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app import db as app_db
from app.services.leek import calendar as leek_calendar
from app.services.margin import fetch as margin_fetch
from app.services.margin import store as margin_store

FIXTURES = Path(__file__).parent / "fixtures" / "margin"
TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    monkeypatch.setattr(margin_store, "MARGIN_DIR", tmp_path / "margin")
    monkeypatch.setattr(
        margin_store, "expected_data_day",
        lambda now=None: {"date": "2026-12-09", "source": "calendar",
                          "note": None})
    monkeypatch.setattr(margin_store, "missing_recent",
                        lambda n=60, now=None: [])
    return tmp_path


@pytest.fixture()
def sse_df() -> pd.DataFrame:
    return pd.read_csv(FIXTURES / "sse_sample.csv",
                       dtype={"信用交易日期": str})


@pytest.fixture()
def jin10_df() -> pd.DataFrame:
    return pd.read_csv(FIXTURES / "szse_jin10_sample.csv",
                       dtype={"日期": str})


def _szse_df(amount_yi: float) -> pd.DataFrame:
    return pd.DataFrame([{"融资余额": amount_yi}])


# ---------------------------------------------------------------------------
# 解析 / 单位
# ---------------------------------------------------------------------------
def test_parse_sse_sample_units(sse_df):
    parsed = margin_fetch.parse_sse_frame(sse_df)
    assert len(parsed) == 14
    assert parsed["2026-12-09"] == pytest.approx(1_149_094_333_658.0)
    assert all(v > 0 for v in parsed.values())


def test_parse_szse_official_yi_to_yuan():
    df = pd.read_csv(FIXTURES / "szse_official_sample.csv")
    value = margin_fetch.parse_szse_official_frame(df)
    assert value == pytest.approx(10_407.71e8)
    assert margin_fetch.parse_szse_official_frame(
        pd.DataFrame([{"融资余额": None}])) is None
    assert margin_fetch.parse_szse_official_frame(
        pd.DataFrame([{"融资余额": 0}])) is None


def test_parse_szse_jin10_sample_yuan(jin10_df):
    parsed = margin_fetch.parse_szse_jin10_frame(jin10_df)
    assert parsed["2026-11-05"] == pytest.approx(1_090_179_947_092.0)
    assert parsed["2026-10-16"] == pytest.approx(1_193_506_759_710.0)


def test_szse_official_http_fallback(monkeypatch):
    payload = [{"metadata": {}, "data": [{"jrrzye": "10,407.71"}]}]
    assert margin_fetch.parse_szse_http_json(payload) == pytest.approx(
        10_407.71e8)
    assert margin_fetch.parse_szse_http_json([{"data": []}]) is None

    def ak_down(*names):
        raise ConnectionError("https blocked")

    monkeypatch.setattr(margin_fetch, "_ak_fn", ak_down)
    value = margin_fetch.fetch_szse_official(
        "20261209", http_json_fn=lambda day: payload)
    assert value == pytest.approx(10_407.71e8)


def test_parse_drops_invalid_and_date_formats():
    sse = margin_fetch.parse_sse_frame(pd.DataFrame([
        {"信用交易日期": "20261209", "融资余额": 1e12},
        {"信用交易日期": "2026-12-08", "融资余额": 0},
        {"信用交易日期": "2026-12-07", "融资余额": None},
        {"信用交易日期": None, "融资余额": 1e12},
    ]))
    assert set(sse) == {"2026-12-09"}
    jin10 = margin_fetch.parse_szse_jin10_frame(pd.DataFrame([
        {"日期": "2026-11-05", "融资余额": 1.09e12},
        {"日期": "2026/11/04", "融资余额": 1.08e12},
        {"日期": "bad", "融资余额": 1.0},
    ]))
    assert jin10["2026-11-05"] == pytest.approx(1.09e12)
    assert jin10["2026-11-04"] == pytest.approx(1.08e12)


# ---------------------------------------------------------------------------
# 存储：COALESCE / 官方优先 / 双边合计 / 缺口
# ---------------------------------------------------------------------------
def test_upsert_coalesce_official_priority_and_total(env):
    day = "2026-12-09"
    # 仅沪市：total 必须为 NULL（不跨日/不单边求和）
    margin_store.upsert_daily([{
        "date": day, "sse_fin_balance": 1_149_094_333_658.0,
        "sse_source": "sse_official",
        "fetched_at": "t1"}])
    row = margin_store.read_daily()[-1]
    assert row["sse_fin_balance"] == pytest.approx(1_149_094_333_658.0)
    assert row["total_fin_balance"] is None
    # 深市金十补充：同日双边 → total = 沪+深
    margin_store.upsert_daily([{
        "date": day, "szse_fin_balance": 1_040_771_000_000.0,
        "szse_source": "jin10", "fetched_at": "t2"}])
    row = margin_store.read_daily()[-1]
    assert row["szse_fin_balance"] == pytest.approx(1_040_771_000_000.0)
    assert row["total_fin_balance"] == pytest.approx(
        1_149_094_333_658.0 + 1_040_771_000_000.0)
    # 官方值可覆盖金十
    margin_store.upsert_daily([{
        "date": day, "szse_fin_balance": 1_040_771_123_456.0,
        "szse_source": "szse_official", "fetched_at": "t4"}])
    row = margin_store.read_daily()[-1]
    assert row["szse_fin_balance"] == pytest.approx(1_040_771_123_456.0)
    assert row["szse_source"] == "szse_official"
    # 金十新值不得覆盖官方值
    margin_store.upsert_daily([{
        "date": day, "szse_fin_balance": 9_999_999_999.0,
        "szse_source": "jin10", "fetched_at": "t3"}])
    row = margin_store.read_daily()[-1]
    assert row["szse_fin_balance"] == pytest.approx(1_040_771_123_456.0)
    assert row["szse_source"] == "szse_official"
    # 新 NULL/0 不覆盖旧值
    margin_store.upsert_daily([{
        "date": day, "sse_fin_balance": None, "szse_fin_balance": 0,
        "sse_source": "sse_official", "szse_source": "szse_official",
        "fetched_at": "t5"}])
    row = margin_store.read_daily()[-1]
    assert row["sse_fin_balance"] == pytest.approx(1_149_094_333_658.0)
    assert row["szse_fin_balance"] == pytest.approx(1_040_771_123_456.0)
    assert margin_store.count_paired() == 1


def test_missing_szse_days(env):
    margin_store.upsert_daily([
        {"date": "2026-12-08", "sse_fin_balance": 1e12,
         "sse_source": "sse_official", "fetched_at": "t"},
        {"date": "2026-12-09", "sse_fin_balance": 1e12,
         "szse_fin_balance": 9e11, "sse_source": "sse_official",
         "szse_source": "szse_official", "fetched_at": "t"},
        {"date": "2026-12-10", "szse_fin_balance": 9e11,
         "szse_source": "szse_official", "fetched_at": "t"},
    ])
    assert margin_store.missing_szse_days("2021-01-01") == ["2026-12-08"]
    assert margin_store.count_paired() == 1


# ---------------------------------------------------------------------------
# 重叠校验
# ---------------------------------------------------------------------------
def test_validate_overlap_detects_mismatch():
    jin10 = {"2026-11-03": 1.08e12, "2026-11-04": 1.086e12,
             "2026-11-05": 1.09e12}
    official = {"2026-11-03": 1.08e12, "2026-11-04": 1.086e12 + 5e7}
    out = margin_fetch.validate_overlap(jin10, official)
    assert out["checked"] == 2
    assert len(out["mismatches"]) == 1
    assert out["mismatches"][0]["date"] == "2026-11-04"


# ---------------------------------------------------------------------------
# 回补编排
# ---------------------------------------------------------------------------
def _fake_szse_factory(jin10_map: dict[str, float], missing_yi: float = 10_407.71,
                       calls: list | None = None):
    def _fn(date: str):  # noqa: A002 - akshare 参数名
        day = f"{date[:4]}-{date[4:6]}-{date[6:8]}"
        if calls is not None:
            calls.append(day)
        if day in jin10_map:  # 金十重叠日：官方值一致
            return _szse_df(jin10_map[day] / 1e8)
        return _szse_df(missing_yi)

    return _fn


def test_refresh_margin_full_backfill_validation_and_totals(
        env, sse_df, jin10_df, real_margin_refresh):
    jin10_map = margin_fetch.parse_szse_jin10_frame(jin10_df)
    calls: list[str] = []
    out = margin_fetch.refresh_margin(
        mode="full", now=datetime(2026, 12, 10, 17, 40, tzinfo=TZ),
        sse_fn=lambda **kw: sse_df,
        szse_fn=_fake_szse_factory(jin10_map, calls=calls),
        js_fn=lambda: jin10_df, sleep=lambda s: None, szse_interval=0)

    assert out["status"] == "succeeded"
    assert out["backfill_remaining"] == 0
    assert out["overlap_validation"]["checked"] == 3
    assert out["overlap_validation"]["mismatches"] == []
    # 14 个 SSE 日全部补齐深市 → 双边同日 14 天
    row = margin_store.read_daily()[-1]
    assert row["date"] == "2026-12-09"
    assert row["sse_fin_balance"] == pytest.approx(1_149_094_333_658.0)
    assert row["szse_fin_balance"] == pytest.approx(10_407.71e8)
    assert row["total_fin_balance"] == pytest.approx(
        1_149_094_333_658.0 + 10_407.71e8)
    assert margin_store.count_paired() == 14
    assert out["paired_days"] == 14
    # 金十日期不在 SSE 集合：只写深市，不形成合计
    jin10_only = margin_store.read_daily(start="2026-11-05", end="2026-11-05")[0]
    assert jin10_only["sse_fin_balance"] is None
    assert jin10_only["total_fin_balance"] is None
    assert jin10_only["szse_source"] == "szse_official"  # 校验时官方覆盖
    # state 记录
    state = margin_store.read_state()
    assert state["backfill_remaining"] == 0
    assert state["last_validation"]["checked"] == 3


def test_refresh_margin_backfill_limit_newest_first(
        env, monkeypatch, real_margin_refresh):
    sse = pd.DataFrame([
        {"信用交易日期": f"2026120{i}", "融资余额": 1e12 + i}
        for i in (1, 2, 3, 4, 5)
    ])
    monkeypatch.setattr(margin_fetch, "SZSE_BACKFILL_MAX_PER_RUN", 2)
    calls: list[str] = []

    def szse_fn(date):
        day = f"{date[:4]}-{date[4:6]}-{date[6:8]}"
        calls.append(day)
        return _szse_df(9_000.0)

    out = margin_fetch.refresh_margin(
        mode="full", now=datetime(2026, 12, 10, 17, 40, tzinfo=TZ),
        sse_fn=lambda **kw: sse,
        szse_fn=szse_fn,
        js_fn=lambda: pd.DataFrame(columns=["日期", "融资余额"]),
        sleep=lambda s: None, szse_interval=0)
    # 最新缺口优先，且本轮到上限
    assert calls == ["2026-12-05", "2026-12-04"]
    assert out["backfill_remaining"] == 3
    assert out["status"] == "degraded"
    assert margin_store.count_paired() == 2


def test_refresh_margin_sse_failure_keeps_old(
        env, monkeypatch, real_margin_refresh):
    margin_store.upsert_daily([
        {"date": "2026-12-08", "sse_fin_balance": 1.1e12,
         "szse_fin_balance": 1.0e12, "sse_source": "sse_official",
         "szse_source": "szse_official", "fetched_at": "old"},
    ])

    def sse_down(**kwargs):
        raise TimeoutError("read timeout")

    out = margin_fetch.refresh_margin(
        mode="recent", now=datetime(2026, 12, 10, 17, 40, tzinfo=TZ),
        sse_fn=sse_down, szse_fn=lambda date: _szse_df(1.0),
        js_fn=lambda: pd.DataFrame(), sleep=lambda s: None, szse_interval=0)
    assert out["status"] == "degraded"
    assert any(e["source"] == "sse_official" for e in out["errors"])
    row = margin_store.read_daily()[-1]
    assert row["date"] == "2026-12-08"
    assert row["total_fin_balance"] == pytest.approx(2.1e12)


def test_refresh_margin_sse_retry_recovers(env, sse_df, real_margin_refresh):
    calls = {"n": 0}

    def flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("read timeout")
        return sse_df

    out = margin_fetch.refresh_margin(
        mode="full", now=datetime(2026, 12, 10, 17, 40, tzinfo=TZ),
        sse_fn=flaky,
        szse_fn=_fake_szse_factory({}),
        js_fn=lambda: pd.DataFrame(),
        sleep=lambda s: None, szse_interval=0)
    assert calls["n"] == 3
    assert out["status"] == "succeeded"
    assert out["sse_days"] == 14


def test_refresh_margin_szse_errors_do_not_abort(env, real_margin_refresh):
    sse = pd.DataFrame([
        {"信用交易日期": "20261208", "融资余额": 1e12},
        {"信用交易日期": "20261209", "融资余额": 1.1e12},
    ])

    def szse_fn(date):
        if date == "20261209":
            raise ConnectionError("szse down")
        return _szse_df(9_000.0)

    out = margin_fetch.refresh_margin(
        mode="full", now=datetime(2026, 12, 10, 17, 40, tzinfo=TZ),
        sse_fn=lambda **kw: sse, szse_fn=szse_fn,
        js_fn=lambda: pd.DataFrame(), sleep=lambda s: None, szse_interval=0)
    assert out["status"] == "degraded"
    assert out["backfill_remaining"] == 1
    assert margin_store.count_paired() == 1
    days = [r["date"] for r in margin_store.read_paired()]
    assert days == ["2026-12-08"]


# ---------------------------------------------------------------------------
# T+1 期望数据日
# ---------------------------------------------------------------------------
def test_expected_data_day_t_plus_1(monkeypatch):
    monkeypatch.setattr(margin_store, "_calendar_cached",
                        lambda: (["2026-12-09", "2026-12-10"], {}))
    monkeypatch.setattr(leek_calendar, "last_trading_day",
                        lambda ref: date(2026, 12, 10))
    monkeypatch.setattr(leek_calendar, "prev_trading_day",
                        lambda d: date(2026, 12, 9))
    out = margin_store.expected_data_day(
        datetime(2026, 12, 10, 15, 30, tzinfo=TZ))
    assert out["date"] == "2026-12-09"
    # 日历不可用：周六按工作日回退到周五
    monkeypatch.setattr(margin_store, "_calendar_cached", lambda: (None, {}))
    out2 = margin_store.expected_data_day(
        datetime(2026, 12, 12, 10, 0, tzinfo=TZ))
    assert out2["date"] == "2026-12-11"
    assert out2["source"] == "weekday"
