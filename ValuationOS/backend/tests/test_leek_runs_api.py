# -*- coding: utf-8 -*-
"""韭菜运行台账只读 API：列表倒序/limit/date 过滤、详情 404、空表 []、字段契约。"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app.main import app

DAY = "2026-12-09"
PREV = "2026-12-08"

FIELDS = {"id", "date", "trigger", "status", "stage", "started_at",
          "finished_at", "duration_s", "error", "summary"}


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    yield app_db


def _insert(run_id, *, day=DAY, trigger="manual", status="succeeded", stage="done",
            started_at="2026-12-09T15:10:00+08:00", finished_at="2026-12-09T15:12:30+08:00",
            error=None, summary=None, summary_json=None):
    if summary_json is None and summary is not None:
        summary_json = json.dumps(summary, ensure_ascii=False)
    with app_db.connect() as conn:
        conn.execute(
            "INSERT INTO leek_runs(id,date,trigger,status,stage,started_at,finished_at,"
            "error,summary_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (run_id, day, trigger, status, stage, started_at, finished_at,
             error, summary_json),
        )


def _seed():
    # 特意按非时间顺序插入，验证按 started_at 倒序
    _insert("run-a", started_at="2026-12-09T15:10:00+08:00",
            finished_at="2026-12-09T15:12:30+08:00")                 # 150.0s
    _insert("run-x", day=PREV, started_at="2026-12-09T18:00:00+08:00",
            finished_at="2026-12-09T18:01:00+08:00",
            summary_json="not-json")                                  # 解析失败 → null
    _insert("run-b", trigger="auto", status="degraded",
            started_at="2026-12-09T16:00:00+08:00",
            finished_at="2026-12-09T16:01:00+08:00",
            summary={"date": DAY, "status": "degraded"})              # 60.0s
    _insert("run-c", day=PREV, trigger="auto", status="running",
            stage="collect", started_at="2026-12-09T17:00:00+08:00",
            finished_at=None)                                         # 运行中 → None


def test_runs_list_empty_returns_empty_list(tmp_db):
    client = TestClient(app)
    resp = client.get("/api/leek/runs")
    assert resp.status_code == 200
    assert resp.json() == []


def test_runs_list_desc_limit_and_fields(tmp_db):
    _seed()
    client = TestClient(app)

    items = client.get("/api/leek/runs").json()
    assert [r["id"] for r in items] == ["run-x", "run-c", "run-b", "run-a"]

    for r in items:
        assert set(r) == FIELDS
    by_id = {r["id"]: r for r in items}
    assert by_id["run-a"]["duration_s"] == 150.0
    assert by_id["run-b"]["duration_s"] == 60.0
    assert by_id["run-c"]["duration_s"] is None
    assert by_id["run-b"]["summary"] == {"date": DAY, "status": "degraded"}
    assert by_id["run-x"]["summary"] is None  # summary_json 解析失败
    assert by_id["run-b"]["trigger"] == "auto"
    assert by_id["run-a"]["trigger"] == "manual"

    limited = client.get("/api/leek/runs", params={"limit": 2}).json()
    assert [r["id"] for r in limited] == ["run-x", "run-c"]


def test_runs_list_date_filter(tmp_db):
    _seed()
    client = TestClient(app)

    day_items = client.get("/api/leek/runs", params={"date": DAY}).json()
    assert [r["id"] for r in day_items] == ["run-b", "run-a"]
    assert {r["date"] for r in day_items} == {DAY}

    prev_items = client.get("/api/leek/runs", params={"date": PREV}).json()
    assert [r["id"] for r in prev_items] == ["run-x", "run-c"]

    # date + limit 组合
    combo = client.get("/api/leek/runs", params={"date": PREV, "limit": 1}).json()
    assert [r["id"] for r in combo] == ["run-x"]


def test_runs_list_limit_bounds_and_bad_date(tmp_db):
    _seed()
    client = TestClient(app)
    assert client.get("/api/leek/runs", params={"limit": 1}).status_code == 200
    assert client.get("/api/leek/runs", params={"limit": 100}).status_code == 200
    assert client.get("/api/leek/runs", params={"limit": 0}).status_code == 422
    assert client.get("/api/leek/runs", params={"limit": 101}).status_code == 422
    assert client.get("/api/leek/runs", params={"date": "2026/12/09"}).status_code == 400


def test_run_detail_and_404(tmp_db):
    _seed()
    client = TestClient(app)

    resp = client.get("/api/leek/runs/run-b")
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == FIELDS
    assert data["id"] == "run-b"
    assert data["date"] == DAY
    assert data["duration_s"] == 60.0
    assert data["summary"] == {"date": DAY, "status": "degraded"}

    assert client.get("/api/leek/runs/not-exist").status_code == 404
