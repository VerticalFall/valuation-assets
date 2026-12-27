# -*- coding: utf-8 -*-
"""红利温度（同一五因子尺子）/ 日线成交额 / series 端点（全离线 fixture）。"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.services import dividend_data as data
from app.services import dividend_store as store
from app.services import market_temp as mt

FIXTURES = Path(__file__).parent / "fixtures" / "market"
DIV_CSV = FIXTURES / "div_000922_daily.csv"
TODAY = "2026-12-09"


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    return app_db


@pytest.fixture()
def client(tmp_db):
    return TestClient(main_module.app)


def _price_rows():
    df = pd.read_csv(DIV_CSV, dtype={"日期": str})
    return data.parse_daily(df)


def _seed_daily(code="000922", *, with_amount=True, rows=None,
                limit=None):
    price_rows = rows if rows is not None else _price_rows()
    if limit:
        price_rows = price_rows[-limit:]
    daily = data.build_daily_rows(price_rows, [])
    if not with_amount:
        for r in daily:
            r["amount"] = None
    store.write_daily(code, daily, "中证指数", "2026-12-10T01:00:00+08:00")
    return daily


# ---------------------------------------------------------------------------
# DB 迁移：amount 列（幂等）+ 解析 + 写读
# ---------------------------------------------------------------------------
def test_amount_migration_idempotent_and_old_db_upgraded(tmp_path, monkeypatch):
    db_path = tmp_path / "old.db"
    monkeypatch.setattr(app_db, "DB_PATH", db_path)
    # 先造一个“旧库”：无 amount 列
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE dividend_index_daily (code TEXT NOT NULL, date TEXT NOT NULL,"
        " close REAL, pe_ttm REAL, total_return REAL, source TEXT, fetched_at TEXT,"
        " UNIQUE(code, date))")
    conn.commit()
    conn.close()

    app_db.init_db()
    app_db.init_db()
    cols = [r[1] for r in sqlite3.connect(db_path).execute(
        "PRAGMA table_info(dividend_index_daily)").fetchall()]
    assert cols.count("amount") == 1
    # 迁移后可直接写入 amount
    with app_db.connect() as c:
        c.execute("INSERT INTO dividend_index_daily(code,date,close,amount) "
                  "VALUES('000922','2026-12-09',1.0,2.0)")


def test_parse_daily_amount_and_build_rows():
    df = pd.DataFrame({
        "日期": ["2026-12-08", "2026-12-09"],
        "收盘": [5499.92, 5507.42],
        "滚动市盈率": [9.20, 9.10],
        "成交金额": [558.36, 599.22],
    })
    rows = data.parse_daily(df)
    assert [r["amount"] for r in rows] == [558.36, 599.22]
    built = data.build_daily_rows(rows, [{"date": "2026-12-09", "close": 1.2}])
    assert built[-1]["amount"] == 599.22
    assert built[-1]["total_return"] == 1.2
    assert built[0]["total_return"] is None


def test_write_daily_coalesces_amount(tmp_db):
    _seed_daily(limit=10)
    with app_db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM dividend_index_daily "
                         "WHERE amount IS NOT NULL").fetchone()["n"]
    assert n == 10
    # 后续刷新 amount 缺失时，不得把已回填的 amount 覆盖成 NULL
    rows = [{"date": "2026-12-09", "close": 5507.42, "pe_ttm": 9.1,
             "amount": None, "total_return": None}]
    store.write_daily("000922", rows, "中证指数", "2026-12-10T02:00:00+08:00")
    hist = store.daily_history("000922")
    assert hist[-1]["amount"] == 599.22
    with app_db.connect() as conn:
        fetched = conn.execute(
            "SELECT fetched_at FROM dividend_index_daily "
            "WHERE code='000922' AND date='2026-12-09'").fetchone()["fetched_at"]
    assert fetched == "2026-12-10T02:00:00+08:00"


# ---------------------------------------------------------------------------
# 红利温度
# ---------------------------------------------------------------------------
def test_dividend_temperature_full_uses_amount(tmp_db):
    _seed_daily()
    out = store.dividend_temperature("000922")
    assert out["status"] == "ok"
    assert out["available"] is True
    assert out["partial"] is False
    assert out["temp"] == pytest.approx(60.1, abs=0.5)
    assert out["zone"]["key"] == "neutral"
    assert set(out["weights"]) == {"pos", "ma", "mom", "val", "heat"}
    assert out["factors"]["heat"] is not None
    assert out["asof"] == TODAY


def test_dividend_temperature_partial_without_amount(tmp_db):
    _seed_daily(with_amount=False)
    out = store.dividend_temperature("000922")
    assert out["status"] == "partial"
    assert out["available"] is False
    assert out["temp"] is None
    assert out["partial"] is True
    assert out["factors"]["heat"] is None
    assert out["factors"]["pos"] is not None
    assert out["factors"]["val"] is not None
    assert "成交热度未接入" in out["note"]


def test_dividend_temperature_unavailable_short_or_missing(tmp_db):
    out = store.dividend_temperature("000922")
    assert out["status"] == "unavailable" and out["temp"] is None
    _seed_daily(limit=200)
    out2 = store.dividend_temperature("000922")
    assert out2["status"] == "unavailable"
    assert out2["temp"] is None
    assert "样本不足" in out2["note"]


def test_dividend_temperature_cspsadrp_manual(tmp_db):
    out = store.dividend_temperature("CSPSADRP")
    assert out["status"] == "manual"
    assert out["available"] is False
    assert out["temp"] is None
    assert "手工" in out["note"]


def _seed_snapshot(code="000922", *, close=5507.42, pe=9.10, asof=TODAY):
    store.upsert_index_meta({**{k: v for k, v in data.CORE_INDICES[code].items()
                               if k not in ("tr_code", "aliases")},
                             "code": code})
    store.write_snapshot({
        "code": code, "asof": asof, "close": close, "pe_ttm": pe,
        "pe_pct_5y": 98.2, "pe_pct_10y": 83.4,
        "price_baseline": 5642.0, "price_band_low": 5448.0,
        "price_band_high": 5843.0, "price_z": -0.69,
        "dy1": 4.46, "dy2": 4.27, "tr_1y": 5.0, "tr_3y": 28.7, "tr_5y": 38.6,
        "weight_asof": "2026-11-30", "source": "中证指数",
        "fetched_at": "2026-12-09T20:00:00+08:00",
        "manual": 0, "stale": 0, "stale_reason": None,
        "notes_json": {"pe_percentile": {"10y": {"pct": 83.4}}},
    })


def test_overview_and_compare_add_temperature_only(tmp_db):
    _seed_snapshot("000922")
    _seed_snapshot("H30269", close=11293.16, pe=8.65)
    _seed_snapshot("930955", close=11878.0, pe=9.35)
    _seed_snapshot("CSPSADRP", close=None, pe=11.57, asof="2025-11-28")
    _seed_daily("000922")
    _seed_daily("H30269", rows=_load_rows_scaled(11293.16))
    _seed_daily("930955", rows=_load_rows_scaled(11878.0))

    overview = store.overview_payload()
    card = next(i for i in overview["indices"] if i["code"] == "000922")
    assert card["close"] == 5507.42           # 既有字段不变
    assert card["temperature"]["temp"] == pytest.approx(60.1, abs=0.5)
    sp = next(i for i in overview["indices"] if i["code"] == "CSPSADRP")
    assert sp["temperature"]["status"] == "manual"
    assert sp["temperature"]["temp"] is None

    compare = store.compare_payload(["000922", "H30269"])
    assert compare["items"][0]["temperature"]["temp"] == pytest.approx(
        60.1, abs=0.5)
    assert "temperature" in compare["items"][1]


def _load_rows_scaled(scale):
    rows = _price_rows()
    ratio = scale / rows[-1]["close"]
    for r in rows:
        r["close"] = round(r["close"] * ratio, 2)
    return rows


# ---------------------------------------------------------------------------
# series 端点
# ---------------------------------------------------------------------------
def test_series_contract_downsample_and_extremes(client, tmp_db):
    _seed_daily()
    _seed_snapshot()
    r = client.get("/api/dividend/index/000922/series",
                   params={"days": 1825, "points": 60})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    assert body["code"] == "000922"
    assert body["asof"] == TODAY
    assert len(body["dates"]) == len(body["close"]) == len(body["pe_ttm"]) \
        == len(body["total_return"]) <= 60
    assert body["dates"] == sorted(body["dates"])
    assert body["dates"][-1] == TODAY
    # 降采样保留区间首尾与收盘极值
    cutoff = (date.fromisoformat(TODAY).toordinal() - 1825)
    window = [d for d in _price_rows()
              if date.fromisoformat(d["date"]).toordinal() >= cutoff]
    closes = [x["close"] for x in window]
    assert body["dates"][0] == window[0]["date"]
    assert min(closes) in body["close"]
    assert max(closes) in body["close"]
    assert body["band"]["baseline"] is not None
    assert body["band"]["low"] < body["band"]["baseline"] < body["band"]["high"]
    assert body["notes"] and body["source"]


def test_series_unknown_code_404_and_manual_unavailable(client, tmp_db):
    _seed_daily()
    assert client.get("/api/dividend/index/399324/series").status_code == 404
    sp = client.get("/api/dividend/index/CSPSADRP/series")
    assert sp.status_code == 200
    body = sp.json()
    assert body["available"] is False
    assert body["reason"] and "手工" in body["reason"]
    assert "dates" not in body
    # 已知自动指数但无本地日线 → available=false（不编造）
    h = client.get("/api/dividend/index/H30269/series").json()
    assert h["available"] is False
    assert h["reason"]


def test_series_points_validation(client, tmp_db):
    assert client.get("/api/dividend/index/000922/series?points=500") \
        .status_code == 422
    assert client.get("/api/dividend/index/000922/series?days=5") \
        .status_code == 422
