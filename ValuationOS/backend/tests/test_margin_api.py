# -*- coding: utf-8 -*-
"""融资余额 API：契约、缺失、range、no-zero、stale、量能刷新 margin 阶段。"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.services.margin import store as margin_store
from app.services.volume import refresh as volume_refresh
from app.services.volume import store as volume_store

FIXTURES = Path(__file__).parent / "fixtures" / "margin"
YI = 1e8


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
    monkeypatch.setattr(volume_store, "VOLUME_DIR", tmp_path / "volume")
    monkeypatch.setattr(
        volume_store, "expected_data_day",
        lambda now=None: {"date": "2026-12-09", "source": "calendar",
                          "note": None})
    monkeypatch.setattr(volume_store, "missing_recent",
                        lambda n=60, now=None: [])
    return tmp_path


@pytest.fixture()
def client(env):
    return TestClient(main_module.app)


def _bdays(start: str = "2021-01-04", end: str = "2026-12-09") -> list[str]:
    return [d.date().isoformat() for d in pd.bdate_range(start, end)]


def _seed_history() -> list[str]:
    """5 年 + 双边合计序列（最新 2026-12-09 = 21,898.65 亿；1 年 -11.9% / 5 年 +27.1%）。"""
    days = _bdays()
    rows = []
    for day in days:
        if day <= "2021-12-09":
            total = 1.72254e12
        elif day <= "2025-12-09":
            total = 2.48536e12
        elif day == days[-1]:
            total = 2.189865e12
        else:
            total = 2.3e12
        sse = 1.149094333658e12 if day == days[-1] else total * 0.6
        szse = 1.040771e12 if day == days[-1] else total * 0.4
        rows.append({"date": day, "sse_fin_balance": sse,
                     "szse_fin_balance": szse, "total_fin_balance": total,
                     "sse_source": "sse_official",
                     "szse_source": "szse_official",
                     "fetched_at": "2026-12-10T17:40:00+08:00"})
    margin_store.upsert_daily(rows)
    return days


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
def test_margin_overview_missing_state(client):
    body = client.get("/api/margin/overview").json()
    assert body["available"] is False
    assert body["as_of"] is None and body["updated_at"] is None
    assert body["stale"] is True and body["stale_reason"]
    assert body["range"] == "1y"
    assert "T+1" in body["lag_note"]
    assert "不构成买卖信号" in body["disclaimer"]
    assert set(body["latest"]) == {
        "total_yi", "sse_yi", "szse_yi", "chg_1y_pct", "chg_5y_pct",
        "chg_1y_yi", "chg_5y_yi", "pct_1y", "pct_3y", "pct_5y"}
    assert all(v is None for v in body["latest"].values())
    for key in ("dates", "total_yi", "sse_yi", "szse_yi"):
        assert body["series"][key] == []
    for key in ("last_date", "sse_last_date", "szse_last_date",
                "missing_recent", "backfill_remaining", "source_sse",
                "source_szse", "validation_note", "paired_days"):
        assert key in body["quality"]
    assert body["quality"]["paired_days"] == 0
    assert _no_forbidden_keys(body)
    assert client.get("/api/margin/overview?range=2y").status_code == 422


def test_margin_overview_contract_and_anchor(env, client):
    days = _seed_history()
    body = client.get("/api/margin/overview?range=1y").json()
    assert body["available"] is True
    assert body["as_of"] == "2026-12-09"
    assert body["latest"]["total_yi"] == pytest.approx(21898.65, abs=0.1)
    assert body["latest"]["sse_yi"] == pytest.approx(11490.9, abs=0.1)
    assert body["latest"]["szse_yi"] == pytest.approx(10407.7, abs=0.1)
    assert body["latest"]["chg_1y_pct"] == pytest.approx(-11.9, abs=0.2)
    assert body["latest"]["chg_5y_pct"] == pytest.approx(27.1, abs=0.3)
    assert body["latest"]["chg_1y_yi"] == pytest.approx(-2954.95, abs=5)
    assert body["latest"]["pct_1y"] is not None
    assert body["latest"]["pct_5y"] is not None
    assert body["quality"]["last_date"] == "2026-12-09"
    assert body["quality"]["paired_days"] == len(days)
    assert body["quality"]["backfill_remaining"] == 0
    assert body["quality"]["source_sse"] == "sse_official"
    assert body["quality"]["source_szse"] == "szse_official"
    assert "无缺失" in body["quality"]["validation_note"]
    # 1y 按日历截取；5y = 全回补窗口（paired_days 全量，series ≤520 点）
    assert body["series"]["dates"][0] >= "2025-12-09"
    assert body["series"]["dates"][-1] == "2026-12-09"
    body5 = client.get("/api/margin/overview?range=5y").json()
    assert len(body5["series"]["dates"]) == 520
    assert body5["series"]["dates"][0] == days[0]
    assert body5["series"]["dates"][-1] == days[-1]
    assert body5["quality"]["paired_days"] == len(days)
    # series 数值与库内合计一致
    assert body5["series"]["total_yi"][-1] == pytest.approx(21898.65, abs=0.1)
    assert _no_forbidden_keys(body)


def test_margin_overview_stale_and_run_failure(env, client, monkeypatch):
    _seed_history()
    monkeypatch.setattr(
        margin_store, "expected_data_day",
        lambda now=None: {"date": "2026-12-10", "source": "calendar",
                          "note": None})
    body = client.get("/api/margin/overview?range=1y").json()
    assert body["stale"] is True
    assert "2026-12-09" in body["stale_reason"]
    assert "2026-12-10" in body["stale_reason"]
    # 最近一次融资阶段失败 → 即使数据日达标也提示保留旧值
    volume_store.record_run("rfail", "manual",
                            started_at="2026-12-10T15:00:00+08:00")
    volume_store.update_run(
        "rfail", status="degraded", finished_at="2026-12-10T15:01:00+08:00",
        summary={"margin": {"status": "failed",
                            "errors": [{"source": "sse_official",
                                        "error": "TimeoutError: down"}]}})
    monkeypatch.setattr(
        margin_store, "expected_data_day",
        lambda now=None: {"date": "2026-12-09", "source": "calendar",
                          "note": None})
    body2 = client.get("/api/margin/overview?range=1y").json()
    assert body2["stale"] is True
    assert "融资刷新失败" in body2["stale_reason"]


def test_margin_overview_no_fake_zero_for_unpaired(env, client):
    margin_store.upsert_daily([
        {"date": "2026-12-08", "sse_fin_balance": 1.1e12,
         "sse_source": "sse_official", "fetched_at": "t"},
    ])
    body = client.get("/api/margin/overview?range=1y").json()
    assert body["available"] is False
    assert body["quality"]["sse_last_date"] == "2026-12-08"
    assert body["quality"]["szse_last_date"] is None
    assert body["quality"]["paired_days"] == 0
    assert all(v is None for v in body["latest"].values())


def test_margin_source_labels(env, client):
    margin_store.upsert_daily([{
        "date": "2026-12-09", "sse_fin_balance": 1.14e12,
        "szse_fin_balance": 1.04e12, "sse_source": "sse_official",
        "szse_source": "szse_official", "fetched_at": "t"}])
    body = client.get("/api/margin/overview").json()
    assert "上交所官方" in body["source"] and "深交所官方" in body["source"]


# ---------------------------------------------------------------------------
# 量能刷新集成：summary 带 margin，失败隔离
# ---------------------------------------------------------------------------
def test_volume_refresh_includes_margin_summary(env, client, monkeypatch):
    def fake_margin(mode):
        return {"status": "succeeded", "mode": mode, "paired_days": 1438,
                "backfill_remaining": 0, "errors": []}

    monkeypatch.setattr(volume_refresh, "_run_margin_stage", fake_margin)
    monkeypatch.setattr(
        volume_refresh.fetch_mod, "fetch_range",
        lambda start, end, **kwargs: {
            "rows": [{"date": "2026-12-09", "sh_amount": 1e11,
                      "sz_amount": 1e11, "total_amount": 2e11,
                      "sh_volume": 1e9, "sz_volume": 1e9,
                      "sh_close": 3600.0, "sz_close": 11000.0,
                      "source": "tx", "fetched_at": "t"}],
            "source": "tx", "sh_dates": 1, "sz_dates": 1, "paired": 1,
            "errors": [], "em": {"tripped": False, "reason": ""},
            "fetched_at": "t"})
    out = volume_refresh.run_now("manual", "recent")
    assert out["summary"]["margin"]["status"] == "succeeded"
    st = client.get("/api/volume/refresh/status").json()
    assert st["last_run"]["summary"]["margin"]["paired_days"] == 1438


def test_volume_refresh_margin_stage_failure_isolated(env, client, monkeypatch):
    from app.services.margin import fetch as margin_fetch

    def broken(mode):
        raise RuntimeError("margin boom")

    monkeypatch.setattr(margin_fetch, "refresh_margin", broken)
    monkeypatch.setattr(
        volume_refresh.fetch_mod, "fetch_range",
        lambda start, end, **kwargs: {
            "rows": [{"date": "2026-12-09", "sh_amount": 1e11,
                      "sz_amount": 1e11, "total_amount": 2e11,
                      "sh_volume": 1e9, "sz_volume": 1e9,
                      "sh_close": 3600.0, "sz_close": 11000.0,
                      "source": "tx", "fetched_at": "t"}],
            "source": "tx", "sh_dates": 1, "sz_dates": 1, "paired": 1,
            "errors": [], "em": {"tripped": False, "reason": ""},
            "fetched_at": "t"})
    out = volume_refresh.run_now("manual", "recent")
    assert out["status"] == "succeeded"          # 量能不受融资失败影响
    assert out["summary"]["margin"]["status"] == "failed"
    assert "margin boom" in out["summary"]["margin"]["error"]


def test_margin_fixtures_carry_expected_latest():
    sse = pd.read_csv(FIXTURES / "sse_sample.csv",
                      dtype={"信用交易日期": str})
    from app.services.margin import fetch as margin_fetch

    parsed = margin_fetch.parse_sse_frame(sse)
    assert parsed["2026-12-09"] / YI == pytest.approx(11490.9433, abs=0.001)
    text = json.dumps(parsed)
    assert "NaN" not in text
