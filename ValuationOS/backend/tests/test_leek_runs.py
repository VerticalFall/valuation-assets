# -*- coding: utf-8 -*-
"""leek_runs 运行台账：trigger 记录、running→succeeded/degraded、异常→failed、中断标记、PNG 非致命。"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app.main import app
from app.routers import leek as leek_router
from app.services.leek import fetch, pipeline, runlog
from app.services.leek import narrative_llm

DAY = "2026-12-09"
PREV = "2026-12-08"


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    yield app_db


def _trading_days(end: str = DAY, n: int = 25) -> list[str]:
    d = date.fromisoformat(end)
    out: list[str] = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return sorted(out)


DAYS = _trading_days()


def _bundle(*, critical_ok: bool = True, mode: str = "live") -> dict:
    rows = [{"date": d, "close": 100.0 + i, "amount": 5000.0 + i, "pct": 0.5}
            for i, d in enumerate(DAYS)]
    idx = {name: [dict(r) for r in rows] for name in fetch.INDEX_SYMBOLS}
    etfs = {
        code: {"name": code, "rows": [
            {"date": PREV, "close": 1.0, "amount": 100.0, "pct": 0.1},
            {"date": DAY, "close": 1.0, "amount": 110.0, "pct": 0.2},
        ]}
        for code in fetch.ETF_MAIN
    }
    return {
        "raw": {
            "idx": idx,
            "breadth": {"up": 3000, "down": 2000, "stat_date": DAY, "limitdown": 3},
            "zt": {"tc": 50, "pool": [{"lbc": 3}]},
            "zb": {"tc": 10, "pool": []},
            "dt_tc": 5,
            "dt": {"tc": 5, "unavailable": False},
            "zt_hist": [[d, 20] for d in DAYS[-20:]],
            "boards": [],
        },
        "etfs": etfs,
        "stocks_key": {},
        "boards_extra": {"SINA-X": {"name": "X", "pct": 1.0, "amt": 100.0}},
        "etf_spot": {},
        "meta": {
            "as_of": DAY,
            "mode": mode,
            "quality": {"critical_ok": critical_ok,
                        "missing": [] if critical_ok else ["缺失测试项"]},
            "degraded": [],
        },
    }


@pytest.fixture()
def run_env(tmp_path, monkeypatch):
    """把 run_leek 的 I/O 全部 mock 掉：数据、渲染、LLM、日历、归档目录。"""
    monkeypatch.setattr(pipeline.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(pipeline.trade_cal, "prev_trading_day",
                        lambda d: date.fromisoformat(PREV))
    archive = tmp_path / f"{DAY}-全天"
    monkeypatch.setattr(pipeline, "archive_dir", lambda as_of: archive)
    monkeypatch.setattr(narrative_llm, "enrich", lambda report, bundle, scores, timeout=0:
                        (report, {"used": False, "error": "测试未启用"}))

    def fake_render(report, out_dir: Path):
        out_dir.mkdir(parents=True, exist_ok=True)
        html = out_dir / "fake.html"
        html.write_text("<html>fake</html>", encoding="utf-8")
        return {"html": str(html), "png": str(out_dir / "fake.png"),
                "png_size": [100, 100], "png_error": None, "cjk": 10}

    monkeypatch.setattr(pipeline.render, "render_report", fake_render)
    return archive


def _patch_collect(monkeypatch, bundle: dict, seen: dict | None = None):
    def fake_collect(as_of, *, replay=False, force=False, progress=None):
        if seen is not None:
            seen.update(as_of=as_of, replay=replay, force=force)
        return json.loads(json.dumps(bundle))

    monkeypatch.setattr(fetch, "collect", fake_collect)


def test_run_records_running_then_succeeded_with_trigger(tmp_db, run_env, monkeypatch):
    bundle = _bundle()
    running_seen: dict = {}

    def fake_collect(as_of, *, replay=False, force=False, progress=None):
        rows = runlog.runs_for_date(as_of)
        running_seen["rows"] = rows
        return json.loads(json.dumps(bundle))

    monkeypatch.setattr(fetch, "collect", fake_collect)
    summary = pipeline.run_leek(DAY, replay=False, trigger="auto",
                                risk_override=(1.0, 0.0))

    assert summary["status"] == "succeeded"
    assert summary["trigger"] == "auto"
    assert summary["run_id"]
    # 采集阶段时已存在 running 记录（开始时插入）
    assert running_seen["rows"], "run_leek 应在开始时插入 running 记录"
    assert running_seen["rows"][0]["status"] == "running"
    assert running_seen["rows"][0]["trigger"] == "auto"

    run = runlog.latest_run(("auto",))
    assert run is not None and run["status"] == "succeeded"
    assert run["date"] == DAY and run["trigger"] == "auto"
    assert run["started_at"] and run["finished_at"]
    assert run["finished_at"] >= run["started_at"]
    assert run["stage"] == "done"
    sm = run["summary"]
    assert sm["date"] == DAY and sm["status"] == "succeeded"
    assert sm["critical_ok"] is True
    assert sm["mode"] == "live"
    assert isinstance(sm["scores"], dict) and "market_heat" in sm["scores"]
    assert isinstance(sm["files"], dict)
    assert isinstance(sm["duration_s"], (int, float))
    assert sm["quality"]["critical_ok"] is True


def test_run_records_degraded_status(tmp_db, run_env, monkeypatch):
    bundle = _bundle(critical_ok=False)
    _patch_collect(monkeypatch, bundle)
    summary = pipeline.run_leek(DAY, replay=False, trigger="catch_up",
                                risk_override=(1.0, 0.0))
    assert summary["status"] == "degraded"
    run = runlog.latest_run(("catch_up",))
    assert run is not None and run["status"] == "degraded"
    assert run["summary"]["status"] == "degraded"
    assert run["summary"]["critical_ok"] is False


def test_run_exception_records_failed_and_reraises(tmp_db, run_env, monkeypatch):
    def boom(as_of, *, replay=False, force=False, progress=None):
        raise RuntimeError("采集爆炸")

    monkeypatch.setattr(fetch, "collect", boom)
    with pytest.raises(RuntimeError):
        pipeline.run_leek(DAY, replay=False, trigger="manual")
    run = runlog.latest_run(("manual",))
    assert run is not None and run["status"] == "failed"
    assert "采集爆炸" in (run["error"] or "")
    assert run["finished_at"]


def test_png_failure_is_non_fatal(tmp_db, run_env, monkeypatch):
    bundle = _bundle()
    _patch_collect(monkeypatch, bundle)

    def render_without_png(report, out_dir: Path):
        out_dir.mkdir(parents=True, exist_ok=True)
        html = out_dir / "fake.html"
        html.write_text("<html>fake</html>", encoding="utf-8")
        return {"html": str(html), "png": None, "png_size": None,
                "png_error": "RuntimeError: Chrome not found", "cjk": 10}

    monkeypatch.setattr(pipeline.render, "render_report", render_without_png)
    summary = pipeline.run_leek(DAY, replay=False, trigger="manual",
                                risk_override=(1.0, 0.0))
    assert summary["status"] == "succeeded"  # PNG 失败不影响报告状态
    assert summary["files"]["png"] is None
    assert "Chrome" in summary["files"]["png_error"]
    meta = json.loads((Path(summary["archive_dir"]) / "_data" / "meta.json")
                      .read_text(encoding="utf-8"))
    assert "Chrome" in meta["png_error"]


def test_mark_interrupted_marks_stale_running(tmp_db):
    run_id = runlog.start_run(DAY, "auto", stage="collect")
    n = runlog.mark_interrupted("后端重启：运行中断")
    assert n == 1
    run = runlog.get_run(run_id)
    assert run["status"] == "failed"
    assert "中断" in run["error"]


def test_manual_run_route_passes_manual_trigger(monkeypatch):
    captured: dict = {}

    def fake_run(as_of, **kwargs):
        captured["as_of"] = as_of
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(leek_router.pipeline, "run_leek", fake_run)
    client = TestClient(app)
    resp = client.post("/api/leek/run", json={"mode": "live", "date": DAY})
    assert resp.status_code == 200
    assert captured["trigger"] == "manual"
