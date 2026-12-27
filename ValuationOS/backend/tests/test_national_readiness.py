# -*- coding: utf-8 -*-
"""国家队就绪探测（S4）：16:00/18:30/20:00 只读份额披露状态，不写终版、不触网。

全部假时钟 / 假台账 / tmp 状态文件；不启动 refresh.py，不联网。
"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.routers import national_team as nt_router
from app.services.national_team import readiness
from app.services.national_team import scheduler as nt_sched

TZ = ZoneInfo("Asia/Shanghai")
DATES = ["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09",
         "2026-12-10", "2026-12-11"]


@pytest.fixture()
def fake_calendar(monkeypatch):
    monkeypatch.setattr(readiness, "_cached_calendar", lambda: (DATES, True))


@pytest.fixture()
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "readiness.json"
    monkeypatch.setattr(readiness, "READINESS_FILE", path)
    return path


def test_pending_before_disclosure(fake_calendar):
    latest = {"id": "r1", "status": "succeeded", "share_date": "2026-12-10"}
    out = readiness.evaluate(datetime(2026, 12, 11, 16, 0, tzinfo=TZ),
                             latest_run=latest)
    assert out["status"] == "pending"
    assert out["ready"] is False
    assert out["target_date"] == "2026-12-11"
    assert out["latest_share_date"] == "2026-12-10"
    assert "待披露" in out["reason"]
    assert out["probe_times"] == ["16:00", "18:30", "20:00"]


def test_ready_when_share_date_covers_target(fake_calendar):
    latest = {"id": "r2", "status": "succeeded", "share_date": "2026-12-11"}
    out = readiness.evaluate(datetime(2026, 12, 11, 20, 0, tzinfo=TZ),
                             latest_run=latest)
    assert out["status"] == "ready" and out["ready"] is True


def test_no_data_and_closed(fake_calendar):
    out = readiness.evaluate(datetime(2026, 12, 11, 16, 0, tzinfo=TZ),
                             latest_run=None)
    assert out["status"] == "no_data"

    # 周六：closed；目标份额日为最近交易日（周五）
    out2 = readiness.evaluate(datetime(2026, 12, 12, 16, 0, tzinfo=TZ),
                              latest_run={"id": "r3", "status": "succeeded",
                                          "share_date": "2026-12-11"})
    assert out2["status"] == "closed"
    assert out2["target_date"] == "2026-12-11"


def test_probe_records_history_atomically(state_file, fake_calendar):
    first = readiness.probe_and_record(
        datetime(2026, 12, 11, 16, 0, tzinfo=TZ),
        latest_run={"id": "r1", "status": "succeeded",
                    "share_date": "2026-12-10"})
    assert first["status"] == "pending"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert state["status"] == "pending" and len(state["history"]) == 1

    second = readiness.probe_and_record(
        datetime(2026, 12, 11, 18, 30, tzinfo=TZ),
        latest_run={"id": "r2", "status": "succeeded",
                    "share_date": "2026-12-11"})
    assert second["status"] == "ready"
    state2 = json.loads(state_file.read_text(encoding="utf-8"))
    assert state2["status"] == "ready"
    assert len(state2["history"]) == 2
    assert state2["history"][-1]["status"] == "ready"


def test_latest_state_missing_and_written(state_file, fake_calendar):
    missing = readiness.latest_state()
    assert missing["available"] is False and missing["status"] == "not_probed"
    readiness.probe_and_record(
        datetime(2026, 12, 11, 20, 0, tzinfo=TZ),
        latest_run={"id": "r2", "status": "succeeded",
                    "share_date": "2026-12-11"})
    got = readiness.latest_state()
    assert got["available"] is True
    assert got["status"] == "ready"


def test_scheduler_probe_guards_and_records(monkeypatch):
    calls: list[datetime] = []
    monkeypatch.setattr(nt_sched, "get_settings",
                        lambda: SimpleNamespace(national_team_enabled=True))
    monkeypatch.setattr(nt_sched, "datetime", SimpleNamespace(
        now=lambda tz=None: datetime(2026, 12, 11, 16, 0, tzinfo=TZ)))
    monkeypatch.setattr(nt_sched.readiness, "probe_and_record",
                        lambda now=None: calls.append(now) or {"status": "pending"})
    nt_sched.run_readiness_probe()
    assert len(calls) == 1

    # 周末不探测
    monkeypatch.setattr(nt_sched, "datetime", SimpleNamespace(
        now=lambda tz=None: datetime(2026, 12, 12, 16, 0, tzinfo=TZ)))
    nt_sched.run_readiness_probe()
    assert len(calls) == 1


def test_readiness_api_returns_state(state_file, fake_calendar):
    readiness.probe_and_record(
        datetime(2026, 12, 11, 16, 0, tzinfo=TZ),
        latest_run={"id": "r1", "status": "succeeded",
                    "share_date": "2026-12-10"})
    client = TestClient(main_module.app)
    body = client.get("/api/national-team/readiness").json()
    assert body["available"] is True
    assert body["status"] == "pending"
    assert body["target_date"] == "2026-12-11"
    assert body["probe_times"] == ["16:00", "18:30", "20:00"]
