# -*- coding: utf-8 -*-
"""韭菜新鲜度状态：stale/缺失交易日计算、scheduler 扩展字段、启动补跑配置。"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app import db as app_db
from app.routers import leek as leek_router
from app.services.leek import scheduler as sched

TZ = ZoneInfo("Asia/Shanghai")
DATES = ["2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
         "2026-12-07", "2026-12-08", "2026-12-09"]


def _patch_status(monkeypatch, latest):
    monkeypatch.setattr(leek_router.trade_cal, "load_calendar", lambda *a, **k: DATES)
    monkeypatch.setattr(leek_router, "_latest_record", lambda: latest)
    monkeypatch.setattr(leek_router.leek_scheduler, "scheduler_status", lambda: {"running": False})


def test_status_stale_after_close(monkeypatch):
    _patch_status(monkeypatch, {"date": "2026-10-29", "status": "succeeded", "created_at": "x"})
    st = leek_router.build_leek_status(datetime(2026, 12, 9, 16, 30, tzinfo=TZ))
    assert st["latest_date"] == "2026-10-29"
    assert st["latest_status"] == "succeeded"
    assert st["last_trading_day"] == "2026-12-09"
    assert st["missing_count"] == 4  # 10-30, 12-07, 12-08, 12-09
    assert st["missing_days"][-1] == "2026-12-09"
    assert st["stale"] is True


def test_status_before_close_expects_previous_day(monkeypatch):
    _patch_status(monkeypatch, {"date": "2026-12-08", "status": "degraded", "created_at": "x"})
    st = leek_router.build_leek_status(datetime(2026, 12, 9, 10, 0, tzinfo=TZ))
    assert st["last_trading_day"] == "2026-12-08"
    assert st["missing_count"] == 0
    assert st["stale"] is False


def test_status_fresh_after_close(monkeypatch):
    _patch_status(monkeypatch, {"date": "2026-12-09", "status": "succeeded", "created_at": "x"})
    st = leek_router.build_leek_status(datetime(2026, 12, 9, 16, 30, tzinfo=TZ))
    assert st["last_trading_day"] == "2026-12-09"
    assert st["missing_count"] == 0
    assert st["stale"] is False


def test_status_no_records(monkeypatch):
    _patch_status(monkeypatch, None)
    st = leek_router.build_leek_status(datetime(2026, 12, 9, 16, 30, tzinfo=TZ))
    assert st["latest_date"] is None
    assert st["missing_count"] == len(DATES)
    assert st["stale"] is True


def test_status_endpoint_route(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(
        leek_router,
        "build_leek_status",
        lambda: {"latest_date": None, "stale": True, "missing_count": 3},
    )
    client = TestClient(app)
    r = client.get("/api/leek/status")
    assert r.status_code == 200
    assert r.json()["stale"] is True


def test_scheduler_status_includes_last_run(monkeypatch):
    monkeypatch.setattr(sched, "_scheduler", None)
    monkeypatch.setattr(sched.runlog, "latest_report", lambda: {
        "date": "2026-12-09", "status": "degraded", "created_at": "2026-12-09T17:31:05",
        "quality_present": True, "critical_ok": False,
    })
    monkeypatch.setattr(sched.runlog, "latest_finished_run", lambda triggers=None: (
        {"id": "r1", "date": "2026-12-09", "trigger": "auto", "status": "degraded",
         "stage": "done", "started_at": "2026-12-09T15:10:00+08:00",
         "finished_at": "2026-12-09T15:12:30+08:00", "error": None, "summary": None}
        if triggers and "auto" in triggers else None
    ))
    monkeypatch.setattr(sched.runlog, "running_run", lambda: None)
    monkeypatch.setattr(sched, "_derive_retry_state", lambda now=None: {
        "pending": False, "retry_at": None, "date": None, "source": None})
    st = sched.scheduler_status()
    assert st["running"] is False
    assert st["scheduler_running"] is False
    assert st["jobs"] == []
    assert st["next_run"] is None
    # last_run 旧字段：最新报告日期（不是调度时间）
    assert st["last_run"] == "2026-12-09"
    assert st["last_status"] == "degraded"
    # 新字段：真实自动运行
    assert st["last_auto_run"]["trigger"] == "auto"
    assert st["last_auto_run"]["duration_s"] == 150.0
    assert st["last_manual_run"] is None
    assert st["last_report"]["quality_present"] is True
    assert st["catch_up"] is True
    assert st["cron"] == "5 15 * * 1-5"
    assert st["retry_tiers"] == ["15:35", "16:35", "17:35"]
    assert st["retry_window_end"] == "18:30"


def test_scheduler_status_without_records(monkeypatch):
    monkeypatch.setattr(sched, "_scheduler", None)
    monkeypatch.setattr(sched.runlog, "latest_report", lambda: None)
    monkeypatch.setattr(sched.runlog, "latest_finished_run", lambda triggers=None: None)
    monkeypatch.setattr(sched.runlog, "running_run", lambda: None)
    monkeypatch.setattr(sched, "_derive_retry_state", lambda now=None: {
        "pending": False, "retry_at": None, "date": None, "source": None})
    st = sched.scheduler_status()
    assert st["last_run"] is None
    assert st["last_status"] is None
    assert st["last_auto_run"] is None
    assert st["last_manual_run"] is None
    assert st["last_report"] is None


def test_config_catch_up_and_cron(tmp_path, monkeypatch):
    """用临时 config.json 验证配置读取（不回读/改写用户目录下的真实配置）。"""
    import json

    import app.config as config
    from app.config import load_settings

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({
        "config_version": 2, "leek_catch_up": True, "leek_cron": "5 15 * * 1-5",
    }), encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", cfg)
    monkeypatch.setattr(config, "_settings", None)

    raw = json.loads(cfg.read_text(encoding="utf-8"))
    assert raw["leek_catch_up"] is True
    assert raw["leek_cron"] == "5 15 * * 1-5"
    s = load_settings()
    assert s.leek_catch_up is True
    assert s.leek_cron == "5 15 * * 1-5"
    assert s.config_version == config.CONFIG_VERSION == 4
