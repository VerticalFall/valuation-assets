# -*- coding: utf-8 -*-
"""两市量能抓取/存储：解析、单位、双边完整、按年分页、限速、熔断、upsert、缺口（离线）。"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app import db as app_db
from app.services.leek import calendar as leek_calendar
from app.services.volume import fetch, store

FIXTURES = Path(__file__).parent / "fixtures" / "volume"
TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    return app_db


@pytest.fixture()
def tmp_volume(tmp_path, monkeypatch):
    path = tmp_path / "volume"
    monkeypatch.setattr(store, "VOLUME_DIR", path)
    return path


def _tx_df(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["date", "open", "close", "high", "low",
                                       "volume", "turnover", "amount"])


# ---------------------------------------------------------------------------
# 解析 / 单位
# ---------------------------------------------------------------------------
def test_parse_real_fixture_units():
    df = pd.read_csv(FIXTURES / "tx_sh000001.csv", dtype={"date": str})
    parsed = fetch.parse_tx_frame(df)
    row = parsed["2026-12-09"]
    assert row["amount"] == pytest.approx(685_917_037_300, rel=1e-6)   # 元
    assert row["volume"] and row["volume"] > 0                          # 股
    assert row["close"] == pytest.approx(3635.07, abs=0.01)
    assert len(parsed) == 1438


def test_parse_drops_invalid_amount_and_keeps_none_fields():
    df = _tx_df([
        {"date": "2026-12-08", "close": 3600.0, "volume": 1e9, "amount": 1e11},
        {"date": "2026-12-09", "close": None, "volume": None, "amount": None},
        {"date": "2026-12-10", "close": 3610.0, "volume": None, "amount": 0},
        {"date": None, "close": 1.0, "volume": 1.0, "amount": 1e8},
    ])
    parsed = fetch.parse_tx_frame(df)
    assert set(parsed) == {"2026-12-08"}
    assert parsed["2026-12-08"]["close"] == 3600.0


def test_build_pairs_requires_both_sides_and_valid_total():
    sh = {"2026-12-08": {"amount": 100.0, "volume": 10.0, "close": 3000.0},
          "2026-12-09": {"amount": 200.0, "volume": 20.0, "close": 3010.0},
          "2026-12-10": {"amount": None, "volume": 1.0, "close": 3020.0}}
    sz = {"2026-12-08": {"amount": 150.0, "volume": 15.0, "close": 10000.0},
          "2026-12-10": {"amount": 300.0, "volume": 30.0, "close": 10100.0}}
    rows = fetch.build_pairs(sh, sz, source="tx", fetched_at="t")
    assert [r["date"] for r in rows] == ["2026-12-08"]
    r = rows[0]
    assert r["total_amount"] == 250.0
    assert r["sh_amount"] + r["sz_amount"] == r["total_amount"]


# ---------------------------------------------------------------------------
# 按年分页 / 限速
# ---------------------------------------------------------------------------
def test_split_year_chunks():
    assert fetch.split_year_chunks("2024-06-01", "2025-03-01") == [
        ("20240601", "20241231"), ("20250101", "20250301")]
    assert fetch.split_year_chunks("2026-01-01", "2026-01-31") == [
        ("20260101", "20260131")]
    with pytest.raises(ValueError):
        fetch.split_year_chunks("2026-02-01", "2026-01-01")


def test_host_throttle_min_interval():
    class FakeClock:
        t = 0.0

        def __call__(self):
            return self.t

    clock = FakeClock()
    sleeps: list[float] = []

    def _sleep(s):
        sleeps.append(s)
        clock.t += s

    th = fetch.HostThrottle(2.5, sleep=_sleep, clock=clock)
    th.wait()
    th.wait()
    th.wait()
    assert sleeps == [2.5, 2.5]
    assert th.calls == 3


def test_fetch_symbol_tx_pages_per_year_with_throttle():
    calls: list[tuple] = []

    def fake_tx(symbol, start_date, end_date):
        calls.append((symbol, start_date, end_date))
        d = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
        return _tx_df([{"date": d, "close": 3000.0, "volume": 1e9,
                        "amount": 2e11}])

    th = fetch.HostThrottle(0, sleep=lambda s: None)
    maps = fetch.fetch_symbol_tx("sh000001", "2024-06-01", "2025-03-01",
                                 tx_fn=fake_tx, throttle=th)
    assert len(calls) == 2
    assert calls[0][1] == "20240601" and calls[1][1] == "20250101"
    assert set(maps) == {"2024-06-01", "2025-01-01"}
    assert th.calls == 2


def test_fetch_range_pairs_two_symbols():
    def fake_tx(symbol, start_date, end_date):
        d = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
        amount = 2e11 if symbol == "sh000001" else 3e11
        return _tx_df([{"date": d, "close": 3000.0, "volume": 1e9,
                        "amount": amount}])

    th = fetch.HostThrottle(0, sleep=lambda s: None)
    res = fetch.fetch_range("2024-06-01", "2025-03-01", tx_fn=fake_tx,
                            em_fn=None, throttle=th, include_em_fallback=False)
    assert res["source"] == "tx"
    assert len(res["rows"]) == 2
    for r in res["rows"]:
        assert r["total_amount"] == 5e11
        assert r["source"] == "tx"
    assert res["paired"] == 2
    assert not res["errors"]


def test_fetch_range_em_fallback_and_breaker():
    def tx_down(symbol, start_date, end_date):
        raise ConnectionError("tx down")

    def em_ok(symbol, start_date, end_date):
        d = f"{start_date[:4]}-{start_date[4:6]}-{start_date[6:8]}"
        return pd.DataFrame([{"date": d, "close": 1.0, "volume": 1.0,
                              "amount": 1e11}])

    th = fetch.HostThrottle(0, sleep=lambda s: None)
    res = fetch.fetch_range("2026-01-01", "2026-01-31", tx_fn=tx_down,
                            em_fn=em_ok, throttle=th)
    assert res["source"] == "em"
    assert res["rows"] and res["rows"][0]["source"] == "em"
    assert any(e["source"] == "tx" for e in res["errors"])

    class Push2RateLimitError(RuntimeError):
        pass

    def em_limit(symbol, start_date, end_date):
        raise Push2RateLimitError("push2 行情服务器断连（限流）")

    res2 = fetch.fetch_range("2026-01-01", "2026-01-31", tx_fn=tx_down,
                             em_fn=em_limit, throttle=th)
    assert res2["rows"] == []
    assert res2["em"]["tripped"] is True
    assert res2["source"] == "none"


# ---------------------------------------------------------------------------
# 存储：upsert COALESCE / 区间 / 缺口 / 期望数据日
# ---------------------------------------------------------------------------
def _row(day: str, *, sh=1e11, sz=1e11, sh_vol=1e9, sz_vol=1e9,
         sh_close=3600.0, sz_close=11000.0, source="tx", fetched_at="t1"):
    return {"date": day, "sh_amount": sh, "sz_amount": sz,
            "total_amount": sh + sz, "sh_volume": sh_vol, "sz_volume": sz_vol,
            "sh_close": sh_close, "sz_close": sz_close,
            "source": source, "fetched_at": fetched_at}


def test_upsert_coalesce_keeps_old_on_null(tmp_db, tmp_volume):
    assert store.upsert_daily([_row("2026-12-09")]) == 1
    # 第二次：金额更新，但 volume/close 为 NULL → 保留旧值
    n = store.upsert_daily([{
        "date": "2026-12-09", "sh_amount": 1.1e11, "sz_amount": 1.1e11,
        "total_amount": 2.2e11, "sh_volume": None, "sz_volume": None,
        "sh_close": None, "sz_close": None, "source": "tx",
        "fetched_at": "t2"}])
    assert n == 1
    row = store.latest_daily()
    assert row["total_amount"] == pytest.approx(2.2e11)
    assert row["sh_volume"] == 1e9 and row["sh_close"] == 3600.0
    assert row["fetched_at"] == "t2"


def test_upsert_rejects_inconsistent_total(tmp_db, tmp_volume):
    bad = _row("2026-12-10")
    bad["total_amount"] = 5.0
    assert store.upsert_daily([bad]) == 0
    assert store.count_daily() == 0


def test_read_range_order_and_counts(tmp_db, tmp_volume):
    store.upsert_daily([_row("2026-12-08"), _row("2026-12-09"),
                        _row("2026-12-10")])
    assert store.count_daily() == 3
    rows = store.read_daily(start="2026-12-09", end="2026-12-10")
    assert [r["date"] for r in rows] == ["2026-12-09", "2026-12-10"]
    assert store.read_daily(descending=True)[0]["date"] == "2026-12-10"
    assert store.stored_dates("2026-12-09") == {"2026-12-09", "2026-12-10"}


def test_expected_data_day_before_and_after_1510(monkeypatch):
    monkeypatch.setattr(store, "_calendar_cached",
                        lambda: (["2026-12-09", "2026-12-10"], {}))
    monkeypatch.setattr(leek_calendar, "last_trading_day",
                        lambda ref: date(2026, 12, 10) if str(ref) >= "2026-12-10"
                        else date(2026, 12, 9))
    monkeypatch.setattr(leek_calendar, "prev_trading_day",
                        lambda d: date(2026, 12, 9))
    before = store.expected_data_day(datetime(2026, 12, 10, 14, 15, tzinfo=TZ))
    assert before["date"] == "2026-12-09"
    after = store.expected_data_day(datetime(2026, 12, 10, 15, 30, tzinfo=TZ))
    assert after["date"] == "2026-12-10"


def test_missing_recent_detects_gap(tmp_db, tmp_volume, monkeypatch):
    store.upsert_daily([_row("2026-12-08")])
    monkeypatch.setattr(store, "_calendar_cached",
                        lambda: (["2026-12-08", "2026-12-09"], {}))
    monkeypatch.setattr(store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-09",
                                          "source": "calendar", "note": None})
    monkeypatch.setattr(leek_calendar, "recent_trading_days",
                        lambda n, ref=None: ["2026-12-08", "2026-12-09"])
    assert store.missing_recent(60) == ["2026-12-09"]


def test_run_record_and_interrupt(tmp_db, tmp_volume):
    store.record_run("r1", "manual", stage="start", started_at="2026-12-10T14:00:00+08:00")
    assert store.running_run()["id"] == "r1"
    store.update_run("r1", status="succeeded", stage="done",
                     finished_at="2026-12-10T14:00:30+08:00",
                     summary={"written_rows": 10})
    payload = store.run_payload(store.latest_finished_run())
    assert payload["status"] == "succeeded"
    assert payload["summary"]["written_rows"] == 10
    assert payload["duration_s"] == 30.0
    # 中断清理：running → failed，不删除记录
    store.record_run("r2", "auto")
    assert store.mark_interrupted() == 1
    assert store.running_run() is None
    assert len(store.list_runs()) == 2
