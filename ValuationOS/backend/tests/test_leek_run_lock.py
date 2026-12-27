# -*- coding: utf-8 -*-
"""韭菜应用级单运行锁（S3）：调度/手动重复请求 skip/409，异常后释放。

不触网：pipeline.run_leek / 交易日历全部打桩。
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.services.leek import scheduler as sched


@pytest.fixture(autouse=True)
def _clean_gate():
    # 获取并释放，确保起点未上锁
    if sched.acquire_run_gate():
        sched.release_run_gate()
    yield
    if sched.run_gate_locked():
        sched.release_run_gate()


def test_gate_is_exclusive_and_releasable():
    assert sched.acquire_run_gate() is True
    assert sched.run_gate_locked() is True
    assert sched.acquire_run_gate() is False
    sched.release_run_gate()
    assert sched.run_gate_locked() is False
    assert sched.acquire_run_gate() is True
    sched.release_run_gate()


def test_manual_post_returns_409_when_locked(monkeypatch):
    called: list[int] = []
    monkeypatch.setattr(sched.pipeline, "run_leek",
                        lambda *a, **k: called.append(1) or {"status": "ok"})
    assert sched.acquire_run_gate() is True
    try:
        client = TestClient(main_module.app)
        resp = client.post("/api/leek/run", json={"mode": "live"})
        assert resp.status_code == 409
        assert called == []
    finally:
        sched.release_run_gate()


def test_manual_post_releases_gate_on_error(monkeypatch):
    from app.services.leek import calendar as trade_cal

    monkeypatch.setattr(trade_cal, "last_trading_day",
                        lambda *a, **k: date(2026, 12, 11))

    def boom(*a, **k):
        raise ValueError("bad input")

    monkeypatch.setattr(sched.pipeline, "run_leek", boom)
    client = TestClient(main_module.app)
    resp = client.post("/api/leek/run", json={"mode": "live"})
    assert resp.status_code == 400
    # 异常路径也必须释放锁
    assert sched.run_gate_locked() is False
    assert sched.acquire_run_gate() is True
    sched.release_run_gate()


def test_scheduled_run_skips_when_locked(monkeypatch):
    called: list[int] = []
    monkeypatch.setattr(sched, "_is_trading_day", lambda d: True)
    monkeypatch.setattr(sched.pipeline, "run_leek",
                        lambda *a, **k: called.append(1) or {"status": "succeeded"})
    assert sched.acquire_run_gate() is True
    try:
        sched.run_scheduled()
        assert called == []
    finally:
        sched.release_run_gate()


def test_retry_decision_reports_running_when_locked(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.config import Settings

    TZ = ZoneInfo("Asia/Shanghai")
    monkeypatch.setattr(sched, "get_settings", lambda: Settings())
    assert sched.acquire_run_gate() is True
    try:
        d = sched.retry_decision(datetime(2026, 12, 9, 16, 35, tzinfo=TZ))
        assert d["run"] is False and d["reason"] == "running"
    finally:
        sched.release_run_gate()
