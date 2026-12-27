# -*- coding: utf-8 -*-
"""两市量能 API/刷新/挂接：契约、缺失、stale、range、202/409、hook 隔离、补跑决策。"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.services.leek import pipeline as leek_pipeline
from app.services.volume import fetch, overview, refresh, store

FIXTURES = Path(__file__).parent / "fixtures" / "volume"


def _seed_rows() -> list[dict]:
    sh = fetch.parse_tx_frame(pd.read_csv(FIXTURES / "tx_sh000001.csv",
                                          dtype={"date": str}))
    sz = fetch.parse_tx_frame(pd.read_csv(FIXTURES / "tx_sz399001.csv",
                                          dtype={"date": str}))
    return fetch.build_pairs(sh, sz, source="tx",
                             fetched_at="2026-12-10T14:15:00+08:00")


def _row(day: str = "2026-12-09") -> dict:
    sh, sz = 685_917_037_300.0, 735_905_180_700.0
    return {"date": day, "sh_amount": sh, "sz_amount": sz,
            "total_amount": sh + sz, "sh_volume": 1e9, "sz_volume": 1e9,
            "sh_close": 3635.07, "sz_close": 11000.0, "source": "tx",
            "fetched_at": "2026-12-10T14:15:00+08:00"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    monkeypatch.setattr(store, "VOLUME_DIR", tmp_path / "volume")
    monkeypatch.setattr(store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-09",
                                          "source": "calendar", "note": None})
    monkeypatch.setattr(store, "missing_recent", lambda n=60, now=None: [])
    monkeypatch.setattr(store, "_calendar_cached", lambda: (None, {"ok": False}))
    return tmp_path


@pytest.fixture()
def client(env):
    return TestClient(main_module.app)


def _wait_until(fn, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if fn():
            return True
        time.sleep(0.01)
    return False


def _no_forbidden_keys(obj) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            low = str(k).lower()
            if any(x in low for x in ("win_rate", "winrate", "probability", "prob_")):
                return False
            if not _no_forbidden_keys(v):
                return False
    elif isinstance(obj, list):
        return all(_no_forbidden_keys(v) for v in obj)
    return True


# ---------------------------------------------------------------------------
# overview 契约
# ---------------------------------------------------------------------------
def test_overview_missing_state_no_fake_zeros(client):
    body = client.get("/api/volume/overview").json()
    assert body["available"] is False
    assert body["as_of"] is None and body["updated_at"] is None
    assert body["stale"] is True and body["stale_reason"]
    assert "沪市+深市" in body["caliber"]
    assert set(body["latest"]) == {
        "total_yi", "sh_yi", "sz_yi", "sh_close", "pct_1y", "pct_3y",
        "pct_5y", "z_250", "ma20_yi", "ma60_yi", "ma250_yi",
        "ratio20_pct", "yoy_pct"}
    assert all(v is None for v in body["latest"].values())
    assert set(body["stats"]) == {"1y", "3y", "5y"}
    for window in body["stats"].values():
        assert set(window) == {"mean_yi", "median_yi", "std_yi",
                               "p5_yi", "p95_yi"}
        assert all(v is None for v in window.values())
    for key in ("dates", "total_yi", "ma20_yi", "ma60_yi", "ma250_yi",
                "sh_close"):
        assert body["series"][key] == []
    assert body["extremes"] == []
    assert body["quality"]["row_count"] == 0
    assert body["quality"]["last_date"] is None
    assert body["related"] == {}
    assert client.get("/api/volume/overview?range=2y").status_code == 422


def test_overview_contract_and_anchor(env, client):
    store.upsert_daily(_seed_rows())
    body = client.get("/api/volume/overview?range=1y").json()
    assert body["available"] is True
    assert body["as_of"] == "2026-12-09"
    assert body["latest"]["total_yi"] == pytest.approx(14218.2, abs=0.1)
    assert body["latest"]["sh_yi"] == pytest.approx(6859.2, abs=0.1)
    assert body["latest"]["sz_yi"] == pytest.approx(7359.1, abs=0.1)
    assert body["latest"]["pct_1y"] == pytest.approx(2.4, abs=0.15)
    assert body["latest"]["pct_3y"] == pytest.approx(41.3, abs=0.3)
    assert body["latest"]["pct_5y"] == pytest.approx(64.8, abs=0.3)
    assert body["latest"]["z_250"] == pytest.approx(-1.49, abs=0.05)
    assert body["latest"]["ratio20_pct"] == pytest.approx(86.1, abs=0.2)
    assert body["latest"]["yoy_pct"] == pytest.approx(-25.3, abs=0.3)
    assert body["stats"]["1y"]["mean_yi"] == pytest.approx(23206, abs=6)
    assert body["stats"]["3y"]["mean_yi"] == pytest.approx(16479, abs=6)
    assert body["stats"]["5y"]["mean_yi"] == pytest.approx(13604, abs=6)
    assert body["extremes"], "应有极值事件"
    for ev in body["extremes"]:
        assert {"start", "end", "peak_date", "peak_yi", "kind", "label",
                "position_pct", "days", "sh_close"} <= set(ev)
        assert ev["kind"] in ("high", "low")
        assert "参考" in ev["label"] or ev["label"] in ("放量（非高位）",
                                                        "缩量（非低位）")
    assert body["quality"]["row_count"] == 1438
    assert body["quality"]["source"] == "tx"
    assert _no_forbidden_keys(body)
    # 不出现“买入/卖出/顶部确认”等建议性字样（免责声明除外允许“买卖信号”否定句）
    text = json.dumps(body, ensure_ascii=False)
    assert "买入" not in text and "卖出" not in text
    assert "顶部确认" not in text


def test_overview_range_series_lengths(env, client):
    store.upsert_daily(_seed_rows())
    bodies = {r: client.get(f"/api/volume/overview?range={r}").json()
              for r in ("1y", "3y", "5y")}
    assert len(bodies["1y"]["series"]["dates"]) <= 250
    assert len(bodies["3y"]["series"]["dates"]) <= 520
    assert len(bodies["5y"]["series"]["dates"]) <= 520
    assert len(bodies["5y"]["series"]["dates"]) == 520
    for r, body in bodies.items():
        dates = body["series"]["dates"]
        assert dates == sorted(dates)
        assert dates[-1] == "2026-12-09"
        assert len(body["series"]["ma250_yi"]) == len(dates)
        assert len(body["series"]["sh_close"]) == len(dates)
    assert bodies["3y"]["series"]["dates"][0] >= bodies["5y"]["series"]["dates"][0]
    # 统计窗口不因 range 变化（1/3/5 年同时返回）
    assert bodies["1y"]["stats"] == bodies["5y"]["stats"]


def test_overview_stale_when_behind_and_last_failed(env, monkeypatch):
    store.upsert_daily([_row("2026-12-08"), _row("2026-12-09")])
    from datetime import datetime
    from zoneinfo import ZoneInfo

    monkeypatch.setattr(store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-10",
                                          "source": "calendar", "note": None})
    body = overview.build_overview("1y", now=datetime.now(ZoneInfo("Asia/Shanghai")))
    assert body["stale"] is True
    assert "2026-12-09" in body["stale_reason"]
    assert "2026-12-10" in body["stale_reason"]

    # 最近一次刷新失败 → 即便数据日等于期望日也显式提示（保留旧数据）
    store.record_run("rfail", "manual", started_at="2026-12-10T15:00:00+08:00")
    store.update_run("rfail", status="failed", finished_at="2026-12-10T15:00:05+08:00",
                     error="ConnectionError: tx down")
    monkeypatch.setattr(store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-09",
                                          "source": "calendar", "note": None})
    body2 = overview.build_overview("1y")
    assert body2["stale"] is True
    assert "刷新失败" in body2["stale_reason"] and "保留旧数据" in body2["stale_reason"]


# ---------------------------------------------------------------------------
# refresh：202/409、状态、失败保留旧数据
# ---------------------------------------------------------------------------
def test_refresh_post_202_409_and_status(env, client, monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def blocking_fetch(start, end, **kwargs):
        started.set()
        release.wait(10)
        return {"rows": [_row("2026-12-09")], "source": "tx",
                "sh_dates": 1, "sz_dates": 1, "paired": 1,
                "errors": [], "em": {"tripped": False, "reason": ""},
                "fetched_at": "2026-12-10T14:30:00+08:00"}

    monkeypatch.setattr(refresh.fetch_mod, "fetch_range", blocking_fetch)
    try:
        r1 = client.post("/api/volume/refresh")
        assert r1.status_code == 202
        assert r1.json()["status"] == "running"
        assert started.wait(5)
        assert client.post("/api/volume/refresh").status_code == 409
        st = client.get("/api/volume/refresh/status").json()
        assert st["running"] is True
        for key in ("running", "last_run", "runs", "next", "note"):
            assert key in st
        assert st["next"] is None
    finally:
        release.set()
        assert _wait_until(lambda: not refresh.is_running(), 5)
    st2 = client.get("/api/volume/refresh/status").json()
    assert st2["running"] is False
    assert st2["last_run"]["status"] == "succeeded"
    assert st2["last_run"]["trigger"] == "manual"
    assert store.latest_daily()["date"] == "2026-12-09"


def test_refresh_failure_keeps_old_data(env, monkeypatch):
    store.upsert_daily([_row("2026-12-08")])
    monkeypatch.setattr(
        refresh.fetch_mod, "fetch_range",
        lambda start, end, **kwargs: {
            "rows": [], "source": "none", "sh_dates": 0, "sz_dates": 0,
            "paired": 0,
            "errors": [{"source": "tx", "symbol": "sh000001",
                        "error": "ConnectionError: down"},
                       {"source": "em", "symbol": "sh000001",
                        "error": "Push2RateLimitError: 限流"}],
            "em": {"tripped": True, "reason": "限流"},
            "fetched_at": "2026-12-10T14:30:00+08:00"})
    out = refresh.run_now("manual", "recent")
    assert out["status"] == "failed"
    assert out["error"]
    row = store.latest_daily()
    assert row["date"] == "2026-12-08"            # 旧数据保留
    assert row["total_amount"] == pytest.approx(1_421_822_218_000.0)
    body = overview.build_overview("1y")
    assert body["available"] is True
    assert body["quality"]["last_date"] == "2026-12-08"
    assert body["stale"] is True
    assert "保留旧数据" in body["stale_reason"]


def test_refresh_auto_uses_full_when_empty(env, monkeypatch):
    calls = {}

    def fake_fetch(start, end, **kwargs):
        calls["start"] = start
        return {"rows": [_row("2026-12-09")], "source": "tx",
                "sh_dates": 1, "sz_dates": 1, "paired": 1, "errors": [],
                "em": {"tripped": False, "reason": ""}, "fetched_at": "t"}

    monkeypatch.setattr(refresh.fetch_mod, "fetch_range", fake_fetch)
    out = refresh.run_now("manual")           # mode auto + 空库 → full
    assert out["status"] == "succeeded"
    assert out["summary"]["mode"] == "full"
    assert calls["start"] == fetch.BACKFILL_START
    # 已有数据后再跑 → recent 60 天
    out2 = refresh.run_now("manual")
    assert out2["summary"]["mode"] == "recent"


# ---------------------------------------------------------------------------
# 启动补跑决策
# ---------------------------------------------------------------------------
def test_catch_up_decisions(env, monkeypatch):
    d = refresh.catch_up_decision()
    assert d["run"] is True and d["mode"] == "full" and d["reason"] == "no_data"
    store.upsert_daily([_row("2026-12-09")])
    d2 = refresh.catch_up_decision()
    assert d2["run"] is False and d2["reason"] == "already_current"
    monkeypatch.setattr(store, "expected_data_day",
                        lambda now=None: {"date": "2026-12-10",
                                          "source": "calendar", "note": None})
    d3 = refresh.catch_up_decision()
    assert d3["run"] is True and d3["mode"] == "recent"
    assert d3["last_date"] == "2026-12-09" and d3["expected_date"] == "2026-12-10"


# ---------------------------------------------------------------------------
# 挂接隔离：hook 失败不影响主流程
# ---------------------------------------------------------------------------
def test_leek_post_hooks_isolated_and_volume_hook_failure():
    saved = list(leek_pipeline._POST_RUN_HOOKS)
    called = []

    def ok_hook(summary):
        called.append(summary.get("status"))
        return {"status": "ok"}

    def bad_hook(summary):
        raise RuntimeError("hook boom")

    try:
        leek_pipeline._POST_RUN_HOOKS[:] = [ok_hook, bad_hook]
        outcomes = leek_pipeline._run_post_hooks({"status": "succeeded"})
        assert called == ["succeeded"]
        assert outcomes["ok_hook"]["status"] == "ok"
        assert outcomes["bad_hook"]["status"] == "failed"
    finally:
        leek_pipeline._POST_RUN_HOOKS[:] = saved


def test_volume_hooks_never_raise(env, monkeypatch):
    monkeypatch.setattr(refresh, "start_run",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boost")))
    out = refresh.on_leek_run_finished({"status": "succeeded"})
    assert out["status"] == "failed"
    # 韭菜失败/回补不触发
    assert refresh.on_leek_run_finished({"status": "failed"})["status"] == "skipped"
    assert refresh.on_leek_run_finished(
        {"status": "succeeded", "mode": "backfill"})["status"] == "skipped"
    monkeypatch.setattr(refresh, "run_now",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("div boom")))
    out2 = refresh.on_dividend_refresh_finished(None)
    assert out2["status"] == "failed"
    assert "div boom" in out2["error"]


def test_volume_hooks_start_when_ok(env, monkeypatch):
    captured = {}

    def fake_start(trigger, mode):
        captured["trigger"] = trigger
        captured["mode"] = mode
        return "rid"

    monkeypatch.setattr(refresh, "start_run", fake_start)
    out = refresh.on_leek_run_finished({"status": "succeeded"})
    assert out == {"status": "started", "run_id": "rid"}
    assert captured == {"trigger": "auto", "mode": "recent"}
    out2 = refresh.on_leek_run_finished({"status": "degraded"})
    assert out2["status"] == "started"


# ---------------------------------------------------------------------------
# 现有端点在量能模块加载后仍正常
# ---------------------------------------------------------------------------
def test_existing_endpoints_still_ok(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/leek/days").status_code == 200
    assert client.get("/api/market/temperature").status_code == 200
