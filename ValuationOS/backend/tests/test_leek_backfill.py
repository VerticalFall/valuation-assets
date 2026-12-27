# -*- coding: utf-8 -*-
"""历史回补：降级打分、路由模式与归档保护。"""
from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app.main import app
from app.services.leek import pipeline, scoring
from app.routers import leek as leek_router


def test_market_heat_without_breadth_is_degraded():
    r = scoring.market_heat(100.0, 100.0, None)
    assert r.score == 65  # 量比 100% → 基础分 65，无 B 修正
    assert r.degraded is True
    assert "涨跌家数缺失" in r.note

    full = scoring.market_heat(100.0, 100.0, 0.70)
    assert full.degraded is False
    assert full.score == 73  # 65 + 8（上涨占比偏离 50% 达上限）


def _backfill_bundle() -> dict:
    idx = {
        "上证指数": [
            {"date": "2026-10-07", "amount": 4000.0, "close": 100.0},
            {"date": "2026-10-08", "amount": 5000.0, "close": 101.0},
        ],
        "深证成指": [
            {"date": "2026-10-07", "amount": 4000.0, "close": 100.0},
            {"date": "2026-10-08", "amount": 4000.0, "close": 100.5},
        ],
    }
    etf_spot = {
        "512000": {"name": "券商ETF", "pct": 1.2},
        "512480": {"name": "半导体ETF", "pct": 1.0},
        "512660": {"name": "军工ETF", "pct": 1.4},
        "512400": {"name": "有色ETF", "pct": 0.8},
        "512800": {"name": "银行ETF", "pct": -1.0},
        "512690": {"name": "酒ETF", "pct": -1.2},
        "159611": {"name": "电力ETF", "pct": -0.8},
        "510880": {"name": "红利ETF", "pct": -1.0},
    }
    return {
        "raw": {
            "idx": idx,
            "breadth": {},
            "zt": {"tc": 0, "pool": [], "unavailable": True},
            "zb": {"tc": 0, "pool": [], "unavailable": True},
            "dt_tc": 0,
            "zt_hist": [],
            "boards": [],
        },
        "etfs": {},
        "stocks_key": {},
        "boards_extra": {},
        "etf_spot": etf_spot,
        "meta": {"mode": "backfill", "degraded": []},
    }


def test_compute_scores_backfill_partial_reconstruction():
    scores, degraded = pipeline.compute_scores(_backfill_bundle())

    # 讨论热度与风险偏好可完整重建
    assert scores["discussion"].degraded is False
    assert scores["discussion"].score > 50  # 成交额环比 +12.5%
    assert scores["risk_appetite"].degraded is False
    assert scores["risk_appetite"].score > 50  # 进攻组均涨 > 防御组

    # 市场热度降级、赚钱效应/恐贪情绪不可回补
    assert scores["market_heat"].degraded is True
    assert scores["market_heat"].score == 65
    assert scores["money_effect"].degraded is True
    assert scores["fear_greed"].degraded is True
    assert any("涨跌家数" in msg for msg in degraded)


def test_backup_existing_archive(tmp_path, monkeypatch):
    out = tmp_path / "2026-01-30-全天"
    out.mkdir()
    (out / "report.html").write_text("old", encoding="utf-8")
    monkeypatch.setattr(pipeline, "archive_dir", lambda as_of: out)

    bak = pipeline._backup_existing_archive("2026-01-30")
    assert bak is not None and bak.exists()
    assert (bak / "report.html").read_text(encoding="utf-8") == "old"
    assert not out.exists()

    # 空目录不备份
    out.mkdir()
    assert pipeline._backup_existing_archive("2026-01-30") is None


def test_router_backfill_normalizes_to_last_trading_day(monkeypatch):
    client = TestClient(app)
    captured: dict = {}

    def fake_run(as_of, **kwargs):
        captured["as_of"] = as_of
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(pipeline, "run_leek", fake_run)
    monkeypatch.setattr(leek_router.trade_cal, "last_trading_day",
                        lambda d=None: date(2026, 1, 30))

    resp = client.post("/api/leek/run", json={"mode": "backfill", "date": "2026-01-31"})
    assert resp.status_code == 200
    assert captured["as_of"] == "2026-01-30"
    assert captured["backfill"] is True
    assert captured["replay"] is False
    assert captured["trigger"] == "backfill"

    bad = client.post("/api/leek/run", json={"mode": "unknown", "date": "2026-01-31"})
    assert bad.status_code == 400
