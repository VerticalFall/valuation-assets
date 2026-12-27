# -*- coding: utf-8 -*-
"""银行 16:15 自动刷新调度（P2 · 条目 7）：决策（假时钟）/ 幂等 / 补跑 / 热应用 / API。"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import db
from app import main as main_module
from app.config import Settings
from app.routers import system as system_module
from app.services.bank import refresh as bank_refresh
from app.services.bank import scheduler as bank_sched
from app.services.bank import store as bank_store
from app.services.bank import universe

TZ = ZoneInfo("Asia/Shanghai")
MON_1620 = datetime(2026, 12, 28, 16, 20, tzinfo=TZ)   # 周一 16:20（交易日）
FRI_2125 = datetime(2026, 12, 25, 21, 25, tzinfo=TZ)   # 周五 21:25（已过 16:15）
SAT_1700 = datetime(2026, 12, 26, 17, 0, tzinfo=TZ)    # 周六


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_dir = tmp_path / "db"
    monkeypatch.setattr(db, "DATA_DIR", db_dir)
    monkeypatch.setattr(db, "DB_PATH", db_dir / "test.db")
    db.init_db()
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(bank_sched, "_scheduler", None)
    monkeypatch.setattr(bank_sched.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(bank_refresh, "is_running", lambda: False)
    calls: list[dict] = []

    def fake_start_run(trigger="manual", **kwargs):
        calls.append({"trigger": trigger, **kwargs})
        return "run-auto-1"

    monkeypatch.setattr(bank_refresh, "start_run", fake_start_run)
    client = TestClient(main_module.app)
    return SimpleNamespace(client=client, tmp=tmp_path, monkeypatch=monkeypatch,
                           calls=calls)


def _add_run(run_id, trigger, status, started, finished=None):
    bank_store.start_record(trigger, run_id, started)
    if status != "running":
        bank_store.finish_record(run_id, status, finished_at=finished or started)


# ---------------------------------------------------------------------------
# 决策（纯函数，假时钟）
# ---------------------------------------------------------------------------
def test_decision_disabled(env):
    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=False))
    d = bank_sched.auto_refresh_decision(MON_1620)
    assert d["run"] is False and d["reason"] == "disabled"


def test_decision_non_trading_day(env):
    d = bank_sched.auto_refresh_decision(SAT_1700)
    assert d["run"] is False and d["reason"] == "non_trading_day"
    env.monkeypatch.setattr(bank_sched.trade_cal, "is_trading_day", lambda d: False)
    d2 = bank_sched.auto_refresh_decision(MON_1620)
    assert d2["run"] is False and d2["reason"] == "non_trading_day"


def test_decision_before_time_and_boundary(env):
    before = datetime(2026, 12, 28, 16, 14, 59, tzinfo=TZ)
    d = bank_sched.auto_refresh_decision(before)
    assert d["run"] is False and d["reason"] == "before_time"
    # 16:15:00 整 → 到点（可触发）
    at = datetime(2026, 12, 28, 16, 15, 0, tzinfo=TZ)
    d2 = bank_sched.auto_refresh_decision(at)
    assert d2["run"] is True and d2["reason"] == "scheduled"


def test_decision_running(env):
    env.monkeypatch.setattr(bank_refresh, "is_running", lambda: True)
    assert bank_sched.auto_refresh_decision(MON_1620)["reason"] == "running"
    env.monkeypatch.setattr(bank_refresh, "is_running", lambda: False)
    # 台账里有 running（如其它进程/遗留）→ 同样跳过
    bank_store.start_record("manual", "r1", "2026-12-28T16:18:00+08:00")
    assert bank_sched.auto_refresh_decision(MON_1620)["reason"] == "running"


def test_decision_already_done_any_trigger(env):
    # 今日 manual succeeded → skip（幂等；trigger 不限）
    _add_run("m1", "manual", "succeeded", "2026-12-28T09:00:00+08:00",
             "2026-12-28T09:05:00+08:00")
    d = bank_sched.auto_refresh_decision(MON_1620)
    assert d["run"] is False and d["reason"] == "already_done"


def test_decision_already_done_auto_and_real_friday_manual(env):
    # 2026-12-25 18:47 手动 succeeded（真实场景）→ 21:25 补跑/定时都不触发
    _add_run("e4731663867e4e52a1992ddd1569607b", "manual", "succeeded",
             "2026-12-25T18:47:06+08:00", "2026-12-25T18:48:47+08:00")
    d = bank_sched.auto_refresh_decision(FRI_2125)
    assert d["run"] is False and d["reason"] == "already_done"
    assert bank_sched.catch_up(FRI_2125)["started"] is False
    assert env.calls == []
    # 同一台账，次日（周一）无成功记录 → 可触发
    assert bank_sched.auto_refresh_decision(MON_1620)["run"] is True


def test_decision_failed_or_degraded_not_done(env):
    _add_run("f1", "auto", "failed", "2026-12-28T16:15:05+08:00")
    assert bank_sched.auto_refresh_decision(MON_1620)["run"] is True
    _add_run("d1", "auto", "degraded", "2026-12-28T16:16:05+08:00")
    # degraded 不算成功（PM 验收：仅 succeeded 去重；失败保留旧快照并标 stale 后再试）
    assert bank_sched.auto_refresh_decision(MON_1620)["run"] is True
    _add_run("a1", "auto", "succeeded", "2026-12-28T16:17:05+08:00")
    assert bank_sched.auto_refresh_decision(MON_1620)["reason"] == "already_done"


def test_decision_yesterday_success_not_done_today(env):
    _add_run("y1", "auto", "succeeded", "2026-12-25T16:15:05+08:00",
             "2026-12-25T16:16:30+08:00")
    d = bank_sched.auto_refresh_decision(MON_1620)
    assert d["run"] is True and d["reason"] == "scheduled"


# ---------------------------------------------------------------------------
# run_scheduled / catch_up（fake start_run）
# ---------------------------------------------------------------------------
def test_run_scheduled_calls_start_run_auto_once(env):
    out = bank_sched.run_scheduled(MON_1620)
    assert out["started"] is True and out["run_id"] == "run-auto-1"
    assert out["reason"] == "scheduled"
    assert env.calls == [{"trigger": "auto"}]
    # 重复 tick：今日已成功 → 幂等跳过，不再 start_run
    _add_run("a1", "auto", "succeeded", "2026-12-28T16:15:05+08:00")
    env.calls.clear()
    out2 = bank_sched.run_scheduled(MON_1620)
    assert out2["started"] is False and out2["reason"] == "already_done"
    assert env.calls == []


def test_run_scheduled_swallows_errors(env):
    def raise_in_progress(trigger="manual", **kw):
        raise bank_refresh.RunInProgress("已有银行刷新在进行中")

    env.monkeypatch.setattr(bank_refresh, "start_run", raise_in_progress)
    out = bank_sched.run_scheduled(MON_1620)
    assert out["started"] is False and out["reason"] == "running"

    def boom(trigger="manual", **kw):
        raise RuntimeError("模拟调度异常")

    env.monkeypatch.setattr(bank_refresh, "start_run", boom)
    out2 = bank_sched.run_scheduled(MON_1620)
    assert out2["started"] is False and out2["reason"] == "error"


def test_catch_up_only_after_time_when_not_done(env):
    # 16:15 前重启 → 不补跑，等定时
    out = bank_sched.catch_up(datetime(2026, 12, 28, 16, 14, tzinfo=TZ))
    assert out["started"] is False and out["reason"] == "before_time"
    assert env.calls == []
    # 16:20 后且今日无成功 → 补跑一次（trigger="catch_up"）
    out2 = bank_sched.catch_up(MON_1620)
    assert out2["started"] is True and env.calls == [{"trigger": "catch_up"}]
    # 今日已成功 → 不补跑
    env.calls.clear()
    _add_run("a1", "auto", "succeeded", "2026-12-28T16:15:05+08:00")
    out3 = bank_sched.catch_up(MON_1620)
    assert out3["started"] is False and out3["reason"] == "already_done"
    assert env.calls == []


def test_start_catch_up_thread_calls_catch_up(env):
    ran = []
    env.monkeypatch.setattr(bank_sched, "catch_up", lambda: ran.append(1))
    t = bank_sched.start_catch_up_thread()
    t.join(timeout=2)
    assert ran == [1]


# ---------------------------------------------------------------------------
# next_run / 调度器生命周期 / 热应用
# ---------------------------------------------------------------------------
def test_next_run_times_workday_1615(env):
    assert bank_sched.next_run_times(FRI_2125)["next_run"] == "2026-12-28T16:15:00+08:00"
    mon = datetime(2026, 12, 28, 9, 0, tzinfo=TZ)
    assert bank_sched.next_run_times(mon)["next_run"] == "2026-12-28T16:15:00+08:00"
    after = datetime(2026, 12, 28, 16, 16, tzinfo=TZ)
    assert bank_sched.next_run_times(after)["next_run"] == "2026-12-29T16:15:00+08:00"
    assert bank_sched.next_run_times(SAT_1700)["next_run"] == "2026-12-28T16:15:00+08:00"
    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=False))
    assert bank_sched.next_run_times(FRI_2125)["next_run"] is None


def test_scheduler_status_fields(env):
    _add_run("m1", "manual", "succeeded", "2026-12-28T09:00:00+08:00",
             "2026-12-28T09:00:05+08:00")
    st = bank_sched.scheduler_status(MON_1620)
    assert st["enabled"] is True and st["time"] == "16:15"
    assert st["cron"] == "15 16 * * 1-5"
    assert st["next_run"] == "2026-12-29T16:15:00+08:00"
    assert st["next_runs"][0] == "2026-12-29T16:15:00+08:00"
    assert len(st["next_runs"]) == 3
    assert st["today_done"] is True
    assert st["today_succeeded"]["id"] == "m1"
    assert st["today_succeeded"]["trigger"] == "manual"
    assert st["last_run"]["id"] == "m1" and st["last_run"]["status"] == "succeeded"
    assert st["scheduler_running"] is False


def test_scheduler_status_disabled(env):
    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=False))
    st = bank_sched.scheduler_status(MON_1620)
    assert st["enabled"] is False
    assert st["next_run"] is None and st["next_runs"] == []
    assert st["today_done"] is False and st["today_succeeded"] is None


class FakeScheduler:
    def __init__(self):
        self.jobs = {}
        self.started = False
        self.shutdown_called = False

    def add_job(self, func, trigger, id=None, **kwargs):
        self.jobs[id] = SimpleNamespace(id=id, func=func, trigger=trigger,
                                        next_run_time=None)

    def start(self):
        self.started = True

    def get_jobs(self):
        return list(self.jobs.values())

    def shutdown(self, wait=False):
        self.shutdown_called = True


def test_start_stop_scheduler_idempotent_and_trigger(env):
    fakes = []

    def factory(timezone=None):
        f = FakeScheduler()
        fakes.append(f)
        return f

    env.monkeypatch.setattr(bank_sched, "BackgroundScheduler", factory)
    s1 = bank_sched.start_scheduler()
    s2 = bank_sched.start_scheduler()   # 幂等
    assert s1 is s2 and len(fakes) == 1 and s1.started is True
    job = s1.jobs[bank_sched.JOB_ID]
    nxt = job.trigger.get_next_fire_time(None, FRI_2125)
    assert nxt.isoformat() == "2026-12-28T16:15:00+08:00"   # 下一个工作日 16:15（跳过周末）
    assert bank_sched.scheduler_status(FRI_2125)["scheduler_running"] is True
    bank_sched.stop_scheduler()
    bank_sched.stop_scheduler()   # 幂等
    assert s1.shutdown_called is True and bank_sched._scheduler is None


def test_start_scheduler_disabled_returns_none(env):
    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=False))
    env.monkeypatch.setattr(bank_sched, "BackgroundScheduler", FakeScheduler)
    assert bank_sched.start_scheduler() is None
    assert bank_sched._scheduler is None


def test_apply_schedule_respects_flag(env):
    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=False))
    assert bank_sched.apply_schedule() == {"scheduler_running": False, "next_run": None}

    env.monkeypatch.setattr(bank_sched, "get_settings",
                            lambda: Settings(bank_refresh_enabled=True))
    started = []

    def fake_start():
        f = FakeScheduler()
        started.append(f)
        bank_sched._scheduler = f
        return f

    env.monkeypatch.setattr(bank_sched, "start_scheduler", fake_start)
    out = bank_sched.apply_schedule()
    assert out["scheduler_running"] is True
    assert out["next_run"] and out["next_run"].endswith("T16:15:00+08:00")
    assert len(started) == 1


# ---------------------------------------------------------------------------
# API：/api/banks/schedule、refresh/status.schedule、/api/settings.schedules.banks
# ---------------------------------------------------------------------------
def test_schedule_api_and_refresh_status(env):
    r = env.client.get("/api/banks/schedule")
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("enabled", "time", "cron", "next_run", "next_runs", "today_done",
                "today_succeeded", "last_run", "scheduler_running"):
        assert key in body
    assert body["enabled"] is True and body["time"] == "16:15"
    assert body["next_run"] and body["next_run"].endswith("T16:15:00+08:00")
    assert body["today_done"] is False

    st = env.client.get("/api/banks/refresh/status")
    assert st.status_code == 200
    data = st.json()
    assert data["schedule"]["time"] == "16:15"
    assert data["schedule"]["enabled"] is True
    # 旧字段保持
    for key in ("running", "active_run", "last_run", "stale_count", "metrics_rows"):
        assert key in data


def test_schedule_updates_via_settings_api(env):
    calls = []
    env.monkeypatch.setattr(system_module, "_apply_scheduler",
                            lambda task: calls.append(task))
    body = env.client.get("/api/settings").json()
    banks = body["schedules"]["banks"]
    assert banks["enabled"] is True and banks["time"] == "16:15"
    assert banks["editable"] is True and banks["editable_fields"] == ["enabled"]
    assert banks["cron"] == "15 16 * * 1-5"
    assert banks["next_run"].endswith("T16:15:00+08:00")
    assert len(banks["next_runs"]) == 3
    assert body["bank_refresh_enabled"] is True
    assert body["bank_alert_pb_pct"] == 0.2
    assert body["bank_us_enabled"] is False

    r = env.client.put("/api/settings", json={"schedules": {"banks": {"enabled": False}}})
    assert r.status_code == 200, r.text
    assert r.json()["schedules"]["banks"]["enabled"] is False
    assert r.json()["schedules"]["banks"]["next_run"] is None
    assert r.json()["bank_refresh_enabled"] is False
    assert calls == ["banks"]
    saved = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved["bank_refresh_enabled"] is False

    # 顶层字段同样可开关并触发热应用
    r2 = env.client.put("/api/settings", json={"bank_refresh_enabled": True})
    assert r2.status_code == 200, r2.text
    assert r2.json()["schedules"]["banks"]["enabled"] is True
    assert calls == ["banks", "banks"]

    # 时点固定 16:15 不可改；无重试时间
    bad = env.client.put("/api/settings", json={"schedules": {"banks": {"time": "16:30"}}})
    assert bad.status_code == 400
    assert "schedules.banks.time" in bad.json()["detail"]["errors"]
    bad2 = env.client.put("/api/settings",
                          json={"schedules": {"banks": {"retry_time": "16:45"}}})
    assert bad2.status_code == 400
    assert "schedules.banks.retry_time" in bad2.json()["detail"]["errors"]


def test_bank_config_fields_validation(env):
    r = env.client.put("/api/settings", json={"bank_alert_pb_pct": 0.15,
                                               "bank_us_enabled": False})
    assert r.status_code == 200, r.text
    assert r.json()["bank_alert_pb_pct"] == 0.15
    saved = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved["bank_alert_pb_pct"] == 0.15 and saved["bank_us_enabled"] is False

    for bad in (1.5, -0.1, "0.2", True):
        resp = env.client.put("/api/settings", json={"bank_alert_pb_pct": bad})
        assert resp.status_code == 400, bad
        assert "bank_alert_pb_pct" in resp.json()["detail"]["errors"]
    resp = env.client.put("/api/settings", json={"bank_refresh_enabled": "yes"})
    assert resp.status_code == 400
    assert "bank_refresh_enabled" in resp.json()["detail"]["errors"]
    resp2 = env.client.put("/api/settings", json={"bank_us_enabled": 1})
    assert resp2.status_code == 400
    assert "bank_us_enabled" in resp2.json()["detail"]["errors"]


# ---------------------------------------------------------------------------
# 美股开关（bank_us_enabled 读配置；默认关时行为不变）
# ---------------------------------------------------------------------------
def test_us_enabled_reads_config_and_default_off(env):
    # 默认配置（未写 config.json）→ 关闭
    assert universe.us_enabled() is False
    env.monkeypatch.setattr(config, "_settings", Settings(bank_us_enabled=True))
    assert universe.us_enabled() is True
    env.monkeypatch.setattr(config, "_settings", Settings(bank_us_enabled=False))
    assert universe.us_enabled() is False
    # 关闭时：US 概览 422、详情 404、关注 422
    assert env.client.get("/api/banks/overview", params={"market": "US"}).status_code == 422
    assert env.client.get("/api/banks/US/JPM").status_code == 404
    assert env.client.put("/api/banks/watchlist/US/JPM").status_code == 422
    assert env.client.post("/api/banks/valuation",
                           json={"market": "US", "code": "JPM"}).status_code == 422
    # 刷新不接受 US
    r = env.client.post("/api/banks/refresh", json={"markets": ["US"]})
    assert r.status_code == 422


def test_us_visible_only_when_enabled(env, monkeypatch):
    us_item = {"market": "US", "code": "JPM", "name": "摩根大通",
               "category": "美国大型银行", "dual_listed": False,
               "a_code": None, "currency": "USD"}
    monkeypatch.setattr(universe, "US", [us_item])
    monkeypatch.setattr(universe, "ALL", [*universe.A_SHARES, *universe.HK_CORE, us_item])
    monkeypatch.setattr(universe, "BY_KEY", {**universe.BY_KEY, ("US", "JPM"): us_item})

    monkeypatch.setattr(config, "_settings", Settings(bank_us_enabled=False))
    assert universe.get("US", "JPM") is None
    assert universe.market_items("US") == []
    assert all(x["market"] != "US" for x in universe.visible_items())
    assert universe.market_counts() == {"CN": 42, "HK": 19, "US": 0}
    ov = env.client.get("/api/banks/overview").json()
    assert len(ov["rows"]) == 61
    assert ov["market_counts"] == {"CN": 42, "HK": 19, "US": 0}
    assert ov["bank_us_enabled"] is False

    monkeypatch.setattr(config, "_settings", Settings(bank_us_enabled=True))
    assert universe.get("US", "JPM")["name"] == "摩根大通"
    assert universe.market_counts() == {"CN": 42, "HK": 19, "US": 1}
    assert any(x["market"] == "US" for x in universe.visible_items())
    ov2 = env.client.get("/api/banks/overview").json()
    assert len(ov2["rows"]) == 62 and ov2["bank_us_enabled"] is True
    us_ov = env.client.get("/api/banks/overview", params={"market": "US"})
    assert us_ov.status_code == 200
    assert [r["code"] for r in us_ov.json()["rows"]] == ["JPM"]
    assert all(r["market"] == "US" for r in us_ov.json()["rows"])
    det = env.client.get("/api/banks/US/JPM")
    assert det.status_code == 200 and det.json()["market"] == "US"
    assert det.json()["has_data"] is False
    assert env.client.put("/api/banks/watchlist/US/JPM").status_code == 200
    assert env.client.delete("/api/banks/watchlist/US/JPM").status_code == 200
