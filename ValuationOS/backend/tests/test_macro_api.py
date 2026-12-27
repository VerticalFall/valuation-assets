# -*- coding: utf-8 -*-
"""宏观 API/刷新：契约、range≤520、事件/区间、归一化基础、失败保留、锁。"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.services.macro import refresh as macro_refresh
from app.services.macro import stats as macro_stats
from app.services.macro import store as macro_store

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 10, 17, 40, tzinfo=TZ)

EVENTS = [
    {"date": "2024-09-19", "direction": "cut", "change_bp": -50,
     "target_low": 4.75, "target_high": 5.00},
    {"date": "2025-12-11", "direction": "cut", "change_bp": -25,
     "target_low": 3.50, "target_high": 3.75},
    {"date": "2026-09-17", "direction": "hike", "change_bp": 25,
     "target_low": 3.75, "target_high": 4.00},
    {"date": "2026-12-10", "direction": "hike", "change_bp": 25,
     "target_low": 4.00, "target_high": 4.25},
]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    monkeypatch.setattr(macro_store, "MACRO_DIR", tmp_path / "macro")
    return tmp_path


@pytest.fixture()
def client(env):
    return TestClient(main_module.app)


def _bdays(start: str = "2021-01-04",
           end: str = "2026-12-09") -> list[str]:
    return [d.date().isoformat() for d in pd.bdate_range(start, end)]


def _seed_assets(days: list[str]) -> None:
    rows = []
    n = len(days)
    for i, d in enumerate(days):
        rows.extend([
            {"series": "us_yield_1y", "date": d, "value": 4.30 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "us_yield_5y", "date": d, "value": 4.40 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "us_yield_10y", "date": d, "value": 4.50 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "us_yield_30y", "date": d, "value": 5.00 + i * 0.0001,
             "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "sp500", "date": d, "value": 5000.0 + i,
             "source": "sina_index_us", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "nasdaq", "date": d, "value": 16000.0 + i,
             "source": "sina_index_us", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "xau_usd_oz", "date": d, "value": 3800.0 + i * 0.01,
             "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "brent_usd_bbl", "date": d, "value": 90.0,
             "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "copper_cents_lb", "date": d, "value": 560.0 + i * 0.01,
             "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "dxy", "date": d, "value": 104.0 + i * 0.0001,
             "source": "sina_forex_diniw", "fetched_at": "2026-12-10T06:00:00+08:00"},
            {"series": "vix", "date": d, "value": 20.0 + i * 0.001,
             "source": "cboe_vix_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
        ])
    macro_store.upsert_assets(rows)
    # 覆盖最新一天为 PM 验收值
    last = days[-1]
    macro_store.upsert_assets([
        {"series": "us_yield_1y", "date": last, "value": 4.70,
         "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "us_yield_5y", "date": last, "value": 4.78,
         "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "us_yield_10y", "date": last, "value": 4.92,
         "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "us_yield_30y", "date": last, "value": 5.31,
         "source": "treasury_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "sp500", "date": last, "value": 7258.0698,
         "source": "sina_index_us", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "nasdaq", "date": last, "value": 24063.3828,
         "source": "sina_index_us", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "xau_usd_oz", "date": last, "value": 3832.58,
         "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "brent_usd_bbl", "date": last, "value": 90.00,
         "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "copper_cents_lb", "date": last, "value": 568.95,
         "source": "sina_foreign", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "dxy", "date": last, "value": 104.5666,
         "source": "sina_forex_diniw", "fetched_at": "2026-12-10T06:00:00+08:00"},
        {"series": "vix", "date": last, "value": 20.73,
         "source": "cboe_vix_csv", "fetched_at": "2026-12-10T06:00:00+08:00"},
    ])
    macro_store.upsert_rate_events(EVENTS)


def _record_success(run_id: str = "rok", *,
                    finished_at: str = "2026-12-10T06:41:00+08:00",
                    trigger: str = "auto",
                    errors: list | None = None) -> None:
    macro_store.record_run(run_id, trigger,
                           started_at=finished_at.replace(":41", ":40"))
    macro_store.update_run(
        run_id, status="degraded" if errors else "succeeded",
        finished_at=finished_at, error=None if not errors else "degraded",
        summary={"errors": errors or []})


def _no_forbidden_keys(obj) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            low = str(k).lower()
            if any(x in low for x in ("win_rate", "winrate", "probability",
                                      "prob_")):
                return False
            if not _no_forbidden_keys(v):
                return False
    elif isinstance(obj, list):
        return all(_no_forbidden_keys(v) for v in obj)
    return True


# ---------------------------------------------------------------------------
# 契约
# ---------------------------------------------------------------------------
def test_macro_overview_missing_state(client):
    body = client.get("/api/macro/overview").json()
    assert body["available"] is False
    assert body["updated_at"] is None
    assert body["stale"] is True and body["stale_reason"]
    assert body["range"] == "1y"
    assert body["as_of"] == {"us": None, "events_verified": None}
    assert body["us_yields"]["unit"] == "%"
    assert body["us_yields"]["dates"] == []
    assert body["us_yields"]["latest"] == {
        "date": None, "us_1y": None, "us_5y": None, "us_10y": None,
        "us_30y": None}
    assert body["fed"]["current"] == {"low": None, "high": None, "asof": None}
    assert body["fed"]["events"] == [] and body["fed"]["band"] == []
    assert body["equities"]["dates"] == []
    assert body["equities"]["latest"] == {
        "date": None, "sp500": None, "nasdaq": None}
    assert set(body["commodities"]) == {"xau", "brent", "copper", "dxy", "vix"}
    for item in body["commodities"].values():
        assert item["dates"] == [] and item["values"] == []
        assert item["latest"] is None and item["stale"] is True
    assert body["ratios"]["gold_oil"]["value"] is None
    assert body["ratios"]["gold_oil"]["dates"] == []
    assert "formula" in body["ratios"]["gold_oil"]
    assert body["notes"] and body["disclaimer"]
    assert "不构成投资建议" in body["disclaimer"]
    assert "不展示胜率/概率" in body["disclaimer"]
    assert _no_forbidden_keys(body)
    assert client.get("/api/macro/overview?range=2y").status_code == 422


def test_macro_overview_contract(env):
    days = _bdays(start="2025-06-02", end="2026-12-09")
    _seed_assets(days)
    _record_success()
    body = macro_stats.build_overview("1y", now=NOW)

    assert body["available"] is True
    assert body["as_of"]["us"] == "2026-12-09"
    assert body["as_of"]["events_verified"]
    assert body["updated_at"]

    y = body["us_yields"]
    assert y["latest"]["date"] == "2026-12-09"
    assert y["latest"]["us_1y"] == pytest.approx(4.70)
    assert y["latest"]["us_5y"] == pytest.approx(4.78)
    assert y["latest"]["us_10y"] == pytest.approx(4.92)
    assert y["latest"]["us_30y"] == pytest.approx(5.31)
    assert y["dates"][-1] == "2026-12-09"
    assert len(y["dates"]) == len(y["us_1y"]) == len(y["us_30y"])
    assert y["unit"] == "%"

    fed = body["fed"]
    assert fed["current"] == {"low": 4.00, "high": 4.25,
                              "asof": "2026-12-10"}
    assert [e["date"] for e in fed["events"]] == [
        "2025-12-11", "2026-09-17", "2026-12-10"]
    assert fed["events"][0]["direction"] == "cut"
    assert fed["events"][0]["change_bp"] == -25
    assert fed["events"][-1]["target_high"] == pytest.approx(4.25)
    assert fed["band"][0]["date"] == "2024-09-19"   # 窗口起点前最近事件
    assert fed["verified_at"]

    eq = body["equities"]
    assert eq["latest"]["sp500"] == pytest.approx(7258.07)
    assert eq["latest"]["nasdaq"] == pytest.approx(24063.38)
    assert eq["dates"][-1] == "2026-12-09"
    assert "100" in eq["base_note"] and "基准日" in eq["base_note"]
    assert eq["base_dates"]["sp500"] and eq["base_dates"]["nasdaq"]

    cm = body["commodities"]
    assert cm["xau"]["latest"] == pytest.approx(3832.58)
    assert cm["xau"]["unit"] == "美元/盎司"
    assert cm["brent"]["latest"] == pytest.approx(90.00)
    assert cm["brent"]["unit"] == "美元/桶"
    assert cm["copper"]["latest"] == pytest.approx(568.95)
    assert cm["copper"]["unit"] == "美分/磅"
    assert cm["dxy"]["latest"] == pytest.approx(104.57)   # API 2 位小数
    assert cm["vix"]["latest"] == pytest.approx(20.73)
    for item in cm.values():
        assert item["as_of"] == "2026-12-09"
        assert item["stale"] is False
        assert item["source"]

    ratio = body["ratios"]["gold_oil"]
    assert ratio["value"] == pytest.approx(42.58, abs=0.01)
    assert ratio["as_of"] == "2026-12-09"
    assert "伦敦金" in ratio["formula"] and "布伦特" in ratio["formula"]

    assert body["stale"] is False
    assert _no_forbidden_keys(body)
    text = json.dumps(body, ensure_ascii=False)
    assert "买入" not in text and "卖出" not in text
    assert "胜率" not in text or "不展示胜率" in text


def test_macro_range_downsample_and_event_keep(env):
    days = _bdays()   # 2021-01-04 → 2026-12-09，>1300 交易日
    _seed_assets(days)
    _record_success()
    assert "2022-03-17" in days
    bodies = {r: macro_stats.build_overview(r, now=NOW)
              for r in ("1y", "3y", "5y")}
    for r, body in bodies.items():
        for key in ("dates", "us_1y", "us_5y", "us_10y", "us_30y"):
            assert len(body["us_yields"][key]) <= 520
        assert len(body["equities"]["dates"]) <= 520
        for item in body["commodities"].values():
            assert len(item["dates"]) <= 520
            assert len(item["values"]) == len(item["dates"])
        assert len(body["ratios"]["gold_oil"]["dates"]) <= 520
        assert body["us_yields"]["dates"][-1] == "2026-12-09"
        assert body["us_yields"]["dates"] == sorted(body["us_yields"]["dates"])
    assert len(bodies["1y"]["us_yields"]["dates"]) <= 270
    assert len(bodies["5y"]["us_yields"]["dates"]) == 520
    # 事件日保留（窗口内）
    assert "2022-03-17" in bodies["5y"]["us_yields"]["dates"]
    # range 只改变长度：最新值一致
    assert (bodies["1y"]["us_yields"]["latest"]
            == bodies["5y"]["us_yields"]["latest"])


def test_macro_stale_morning_missing(env):
    days = _bdays(start="2026-09-01", end="2026-12-09")
    _seed_assets(days)
    # 2026-12-10（周四）08:00 后，无当天成功 run → 页面级“今晨尚未刷新”。
    body = macro_stats.build_overview("1y", now=NOW)
    assert body["stale"] is True
    assert "今晨尚未刷新" in body["stale_reason"]
    assert body["refresh"]["morning_missing"] is True
    # 数据内部一致（anchor = 12-09），单序列不因此 stale。
    assert body["commodities"]["vix"]["stale"] is False
    # 当日有成功 run 后不再提示今晨未刷新。
    _record_success()
    body2 = macro_stats.build_overview("1y", now=NOW)
    assert body2["refresh"]["morning_missing"] is None
    assert body2["stale"] is False


def test_macro_stale_lag_two_days_and_one_day_note(env):
    days = _bdays(start="2026-11-02", end="2026-12-09")
    _seed_assets(days)
    _record_success()
    # 删掉 VIX 12-09/12-08 → 落后 anchor 2 个交易日 → stale。
    with app_db.connect() as conn:
        conn.execute("DELETE FROM macro_asset_daily "
                     "WHERE series='vix' AND date>='2026-12-08'")
    body = macro_stats.build_overview("1y", now=NOW)
    vix = body["commodities"]["vix"]
    assert vix["stale"] is True
    assert vix["lag_days"] == 2
    assert "落后" in vix["stale_reason"]
    assert body["stale"] is True and "VIX" in body["stale_reason"]

    # 只落后 1 个交易日 → 不 stale，但给出黄色提示（不静默）。
    with app_db.connect() as conn:
        conn.execute("INSERT INTO macro_asset_daily(series,date,value,source,fetched_at) "
                     "VALUES('vix','2026-12-08',21.5,'cboe_vix_csv','t')")
    body2 = macro_stats.build_overview("1y", now=NOW)
    vix2 = body2["commodities"]["vix"]
    assert vix2["stale"] is False
    assert vix2["lag_days"] == 1
    assert "落后 1 日" in (vix2["lag_note"] or "")
    assert body2["stale"] is False


def test_macro_fetch_error_marks_series_stale(env):
    days = _bdays(start="2026-11-02", end="2026-12-09")
    _seed_assets(days)
    # 当天成功 run（degraded）但 VIX 抓取报错 → 该序列 stale。
    _record_success("rdeg", errors=[{"source": "cboe_vix_csv",
                                     "error": "TimeoutError: down"}])
    body = macro_stats.build_overview("1y", now=NOW)
    assert body["refresh"]["morning_missing"] is None
    vix = body["commodities"]["vix"]
    assert vix["stale"] is True
    assert "抓取报错" in vix["stale_reason"]
    assert body["stale"] is True and "VIX" in body["stale_reason"]
    # 其他序列不受影响。
    assert body["commodities"]["xau"]["stale"] is False


def test_macro_ratio_stale_when_legs_mismatch(env):
    days = _bdays(start="2026-11-02", end="2026-12-09")
    _seed_assets(days)
    _record_success()
    with app_db.connect() as conn:
        conn.execute("DELETE FROM macro_asset_daily "
                     "WHERE series='brent_usd_bbl' AND date='2026-12-09'")
    body = macro_stats.build_overview("1y", now=NOW)
    ratio = body["ratios"]["gold_oil"]
    assert ratio["stale"] is True
    assert "末日不一致" in ratio["stale_reason"]
    assert body["commodities"]["brent"]["lag_days"] == 1
    assert body["commodities"]["brent"]["stale"] is False
    assert body["stale"] is True and "金油比" in body["stale_reason"]


def test_macro_last_run_failed_keeps_old(env):
    days = _bdays(start="2026-11-02", end="2026-12-09")
    _seed_assets(days)
    macro_store.record_run("rfail", "manual",
                           started_at="2026-12-10T15:00:00+08:00")
    macro_store.update_run("rfail", status="failed",
                           finished_at="2026-12-10T15:00:05+08:00",
                           error="ConnectionError: down")
    body = macro_stats.build_overview("1y", now=NOW)
    assert body["stale"] is True
    assert "宏观刷新失败" in body["stale_reason"]
    assert "保留旧数据" in body["stale_reason"]
    # 整次失败 → 每个序列都标 stale（抓取报错语义）。
    assert body["commodities"]["vix"]["stale"] is True


def test_macro_downsample_keeps_global_extremes():
    days = _bdays()
    values = [100.0 + i * 0.01 for i in range(len(days))]
    # 在窗口中部插入极端尖峰/谷值（模拟 VIX）。
    values[600] = 82.7
    values[700] = 9.1
    idx = macro_stats._downsample(days, values, max_points=520)
    assert len(idx) <= 520
    assert 600 in idx and 700 in idx
    assert idx[0] == 0 and idx[-1] == len(days) - 1
    assert len(idx) == len(set(idx))
    # 无值序列也仍满足上限与首末保留。
    idx2 = macro_stats._downsample(days, None, max_points=520)
    assert len(idx2) <= 520 and idx2[0] == 0 and idx2[-1] == len(days) - 1


# ---------------------------------------------------------------------------
# refresh：202/409、状态、失败保留旧值、钩子
# ---------------------------------------------------------------------------
def _patch_ok_fetches(monkeypatch, block_event=None, started_event=None):
    def treasury_rows(years, get_text=None):
        if block_event is not None:
            started_event.set()
            block_event.wait(10)
        return [{"series": "us_yield_10y", "date": "2026-12-09",
                 "value": 4.92, "source": "treasury_csv",
                 "fetched_at": "2026-12-10T17:40:00+08:00"}], []

    monkeypatch.setattr(macro_refresh.fetch_mod, "treasury_rows",
                        treasury_rows)
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_fed_events",
        lambda: ([{"date": "2026-12-10", "direction": "hike",
                   "change_bp": 25, "target_low": 4.0,
                   "target_high": 4.25}], None))
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_us_index",
        lambda symbol, drop_today=None: {"2026-12-09": 7258.07})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_foreign_futures",
        lambda symbol, drop_today=None: {"2026-12-09": 3832.58})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_dxy",
        lambda drop_today=None: {"2026-12-09": 104.5666})
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_vix",
        lambda drop_today=None: {"2026-12-09": 20.73})


def _wait_until(fn, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if fn():
            return True
        time.sleep(0.01)
    return False


def test_macro_refresh_post_202_409_and_status(env, client, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    _patch_ok_fetches(monkeypatch, block_event=release, started_event=started)
    try:
        r1 = client.post("/api/macro/refresh")
        assert r1.status_code == 202
        assert r1.json()["status"] == "running"
        assert started.wait(5)
        assert client.post("/api/macro/refresh").status_code == 409
        st = client.get("/api/macro/refresh/status").json()
        assert st["running"] is True
        for key in ("running", "last_run", "last_success", "runs", "next",
                    "next_retry", "scheduler", "last_dates", "errors"):
            assert key in st
        assert st["next"] and st["next_retry"]
        assert st["scheduler"]["morning_cron"] == "40 6 * * 2-6"
        assert "晨间 06:40" in st["note"]
    finally:
        release.set()
        assert _wait_until(lambda: not macro_refresh.is_running(), 8)
    st2 = client.get("/api/macro/refresh/status").json()
    assert st2["running"] is False
    assert st2["last_run"]["status"] == "succeeded"
    assert st2["last_run"]["trigger"] == "manual"
    assert st2["last_run"]["summary"]["total_written"] > 0
    body = client.get("/api/macro/overview").json()
    assert body["available"] is True
    assert body["us_yields"]["latest"]["us_10y"] == pytest.approx(4.92)


def test_macro_refresh_failure_keeps_old(env, monkeypatch):
    macro_store.upsert_assets([{
        "series": "us_yield_10y", "date": "2026-12-09", "value": 4.92,
        "source": "treasury_csv", "fetched_at": "old"}])
    macro_store.upsert_rate_events(EVENTS)
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "treasury_rows",
        lambda years, get_text=None: ([], [{"source": "treasury_csv",
                                            "error": "ConnectionError: down"}]))
    monkeypatch.setattr(
        macro_refresh.fetch_mod, "fetch_fed_events",
        lambda: ([], "TimeoutError: down"))

    def down(*args, **kwargs):
        raise ConnectionError("down")

    monkeypatch.setattr(macro_refresh.fetch_mod, "fetch_us_index", down)
    monkeypatch.setattr(macro_refresh.fetch_mod, "fetch_foreign_futures", down)
    monkeypatch.setattr(macro_refresh.fetch_mod, "fetch_dxy", down)
    monkeypatch.setattr(macro_refresh.fetch_mod, "fetch_vix", down)
    out = macro_refresh.run_now("manual")
    assert out["status"] == "failed"
    assert out["error"]
    rows = macro_store.read_series("us_yield_10y")
    assert len(rows) == 1 and rows[0]["value"] == pytest.approx(4.92)
    assert macro_store.count_events() == len(EVENTS)
    body = macro_stats.build_overview("1y", now=NOW)
    assert body["stale"] is True
    assert "宏观刷新失败" in body["stale_reason"]


def test_macro_hooks_isolated(env, monkeypatch):
    monkeypatch.setattr(macro_refresh, "start_run",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("boost")))
    out = macro_refresh.on_leek_run_finished({"status": "succeeded"})
    assert out["status"] == "failed"
    assert macro_refresh.on_leek_run_finished({"status": "failed"})["status"] \
        == "skipped"
    assert macro_refresh.on_leek_run_finished(
        {"status": "succeeded", "mode": "backfill"})["status"] == "skipped"
    monkeypatch.setattr(macro_refresh, "run_now",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("div boom")))
    out2 = macro_refresh.on_dividend_refresh_finished(None)
    assert out2["status"] == "failed"
    assert "div boom" in out2["error"]


def test_macro_hook_starts_when_ok(env, monkeypatch):
    captured = {}

    def fake_start(trigger):
        captured["trigger"] = trigger
        return "rid"

    monkeypatch.setattr(macro_refresh, "start_run", fake_start)
    out = macro_refresh.on_leek_run_finished({"status": "degraded"})
    assert out == {"status": "started", "run_id": "rid"}
    assert captured["trigger"] == "leek"


def test_macro_catch_up_decisions(env, monkeypatch):
    d = macro_refresh.catch_up_decision(NOW)
    assert d["run"] is True and d["reason"] == "no_data"
    days = _bdays(start="2026-11-01", end="2026-12-09")
    _seed_assets(days)
    # NOW = 2026-12-10（周四）17:40，当天无成功 run → 晨间补跑。
    d2 = macro_refresh.catch_up_decision(NOW)
    assert d2["run"] is True and d2["reason"] == "morning_missing"
    _record_success()
    d3 = macro_refresh.catch_up_decision(NOW)
    assert d3["run"] is False and d3["reason"] == "already_current"
    # 07:00 前即使没有当天成功 run 也不补跑（等待 06:40 任务完成）。
    before = datetime(2026, 12, 10, 6, 30, tzinfo=TZ)
    assert macro_refresh.catch_up_decision(before)["run"] is False
    # 周二 07:00 整点即进入晨间窗口（当天无成功 run）。
    tue = datetime(2026, 12, 8, 7, 0, tzinfo=TZ)
    d4 = macro_refresh.catch_up_decision(tue)
    assert d4["run"] is True and d4["reason"] == "morning_missing"
    # 周一/周日不在晨间窗口：数据齐且事件在 → 不补跑（不再用 >4 自然日）。
    sunday = datetime(2026, 12, 13, 10, 0, tzinfo=TZ)
    assert macro_refresh.catch_up_decision(sunday)["run"] is False
    # 非晨间窗口缺事件 → 仍兜底补跑。
    with app_db.connect() as conn:
        conn.execute("DELETE FROM macro_rate_events")
    d5 = macro_refresh.catch_up_decision(sunday)
    assert d5["run"] is True and d5["reason"] == "no_events"


def test_macro_mark_interrupted(env):
    macro_store.record_run("r1", "manual", started_at="2026-12-10T15:00:00+08:00")
    assert macro_store.running_run()["id"] == "r1"
    assert macro_store.mark_interrupted() == 1
    assert macro_store.running_run() is None
    assert macro_store.list_runs()[0]["status"] == "failed"


def test_macro_existing_endpoints_still_ok(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/volume/overview").status_code == 200
    assert client.get("/api/margin/overview").status_code == 200
    modules = client.get("/api/modules").json()["items"]
    ids = [m["id"] for m in modules]
    assert ids.index("leek") < ids.index("volume") < ids.index("macro")
    assert ids.index("macro") < ids.index("national_team")
