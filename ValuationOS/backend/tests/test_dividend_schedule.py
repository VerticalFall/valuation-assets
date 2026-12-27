# -*- coding: utf-8 -*-
"""调度：HH:MM/cron 预览、设置校验/原子性/热应用/环境覆盖/next_run 三条。

全部使用假时钟与 mock，不启动真实调度触发，不联网。
"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import main as main_module
from app.routers import system as system_module
from app.services import dividend_scheduler as div_sched
from app.services import dividend_store as store
from app.services.cron_utils import (
    cron_hhmm, hhmm_to_cron, next_fire_times, parse_hhmm,
)
from app.services.leek import scheduler as leek_sched
from app.services.national_team import scheduler as nt_sched

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 9, 20, 0, tzinfo=TZ)   # 周三 20:00


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    for name in ("NATIONAL_TEAM_ENABLED", "NATIONAL_TEAM_CRON",
                 "NATIONAL_TEAM_RETRY_CRON", "NATIONAL_TEAM_RMSE_MAX"):
        monkeypatch.delenv(name, raising=False)
    calls: list[str] = []
    monkeypatch.setattr(system_module, "_apply_scheduler", lambda task: calls.append(task))
    yield SimpleNamespace(tmp=tmp_path, client=TestClient(main_module.app), calls=calls)


def _read_config(env) -> dict:
    return json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 纯函数：HH:MM ↔ cron、未来 3 次触发
# ---------------------------------------------------------------------------
def test_hhmm_cron_roundtrip_and_preview_three():
    assert hhmm_to_cron("19:30") == "30 19 * * 1-5"
    assert hhmm_to_cron("00:00") == "0 0 * * 1-5"
    assert cron_hhmm("30 19 * * 1-5") == (19, 30)
    assert cron_hhmm("*/5 19 * * *") is None
    with pytest.raises(ValueError):
        parse_hhmm("24:00")
    with pytest.raises(ValueError):
        parse_hhmm("9:5")

    out = next_fire_times("30 19 * * 1-5", TZ, NOW, 3)
    assert len(out) == 3
    assert out[0].startswith("2026-12-10T19:30")   # 周四（今日 19:30 已过）
    assert out[1].startswith("2026-12-11T19:30")   # 周五
    assert out[2].startswith("2026-12-14T19:30")   # 下周一（周末不触发）


def test_schedules_payload_three_previews_and_disabled(env):
    body = system_module.schedules_payload(now=NOW)
    assert set(body) == {"leek", "national", "dividend", "news", "banks"}
    assert body["leek"]["time"] == "15:05"
    assert body["leek"]["retry_time"] == "15:35"
    assert body["leek"]["retry_times"] == ["15:35", "16:35", "17:35"]
    assert body["leek"]["retry_window_end"] == "18:30"
    assert body["leek"]["next_run"].startswith("2026-12-10T15:05")
    assert len(body["leek"]["next_runs"]) == 3
    assert body["national"]["next_run"].startswith("2026-12-09T21:30")
    assert body["national"]["retry_next_run"].startswith("2026-12-09T22:30")
    assert len(body["national"]["retry_next_runs"]) == 3
    # 19:30 已过 → 红利下一次为 12-10；20:30 重试今日仍待触发；22:45 终版今日
    assert body["dividend"]["next_run"].startswith("2026-12-10T19:30")
    assert body["dividend"]["retry_next_run"].startswith("2026-12-09T20:30")
    assert body["dividend"]["final_time"] == "22:45"
    assert body["dividend"]["final_next_run"].startswith("2026-12-09T22:45")
    assert len(body["dividend"]["next_runs"]) == 3

    env.client.put("/api/settings", json={"schedules": {
        "national": {"enabled": False}}})
    body2 = system_module.schedules_payload(now=NOW)
    assert body2["national"]["enabled"] is False
    assert body2["national"]["next_run"] is None
    assert body2["national"]["next_runs"] == []


# ---------------------------------------------------------------------------
# PUT 校验 / 原子性
# ---------------------------------------------------------------------------
def test_put_invalid_schedule_is_atomic(env):
    env.client.put("/api/settings", json={"max_concurrent_research": 2})
    before = config.CONFIG_FILE.read_bytes()

    r = env.client.put("/api/settings", json={"schedules": {
        "leek": {"time": "25:99"},
        "national": {"time": "21:30", "retry_time": "21:30"},
        "dividend": {"retry_time": "18:00"},
    }})
    assert r.status_code == 400
    errors = r.json()["detail"]["errors"]
    assert "schedules.leek.time" in errors
    assert "schedules.national.retry_time" in errors
    assert "schedules.dividend.retry_time" in errors
    assert config.CONFIG_FILE.read_bytes() == before
    assert env.calls == []          # 校验失败不得触碰调度


def test_put_constraints_leek_late_and_env_readonly(env, monkeypatch):
    r = env.client.put("/api/settings", json={"schedules": {
        "leek": {"time": "15:55"}}})
    assert r.status_code == 400
    assert "早于 15:30" in r.json()["detail"]["errors"]["schedules.leek.time"]

    r = env.client.put("/api/settings", json={"schedules": {
        "leek": {"retry_time": "15:20"}}})
    assert r.status_code == 400

    monkeypatch.setenv("NATIONAL_TEAM_CRON", "0 0 * * *")
    r = env.client.put("/api/settings", json={"schedules": {
        "national": {"time": "21:45"}}})
    assert r.status_code == 400
    assert "NATIONAL_TEAM_CRON" in r.json()["detail"]["errors"]["schedules.national.time"]

    # 未覆盖的字段仍可保存
    r = env.client.put("/api/settings", json={"schedules": {
        "national": {"retry_time": "22:45"}}})
    assert r.status_code == 200, r.text
    saved = _read_config(env)
    assert saved["national_team_retry_cron"] == "45 22 * * 1-5"
    # 环境变量值绝不落盘（只读提示，不假保存）
    assert saved["national_team_cron"] != "0 0 * * *"


def test_put_hot_applies_all_three_tasks(env):
    r = env.client.put("/api/settings", json={"schedules": {
        "leek": {"time": "15:20"},
        "national": {"time": "21:45", "retry_time": "22:45"},
        "dividend": {"time": "19:45", "retry_time": "20:45"},
    }})
    assert r.status_code == 200, r.text
    saved = _read_config(env)
    assert saved["leek_cron"] == "20 15 * * 1-5"
    assert saved["national_team_cron"] == "45 21 * * 1-5"
    assert saved["national_team_retry_cron"] == "45 22 * * 1-5"
    assert saved["dividend_cron"] == "45 19 * * 1-5"
    assert saved["dividend_retry_cron"] == "45 20 * * 1-5"
    assert env.calls == ["dividend", "leek", "national"]

    schedules = r.json()["schedules"]
    assert schedules["leek"]["time"] == "15:20"
    assert schedules["national"]["time"] == "21:45"
    assert schedules["dividend"]["time"] == "19:45"
    assert schedules["dividend"]["retry_time"] == "20:45"
    # next_run 使用新时间（计算得出，无需重启）
    assert schedules["leek"]["next_runs"]
    assert any("T15:20" in x for x in schedules["leek"]["next_runs"])
    assert any("T19:45" in x for x in schedules["dividend"]["next_runs"])


def test_put_apply_failure_rolls_back_config(env, monkeypatch):
    env.client.put("/api/settings", json={"schedules": {
        "dividend": {"time": "19:40"}}})
    before = config.CONFIG_FILE.read_bytes()

    def boom(task):
        if task == "dividend":
            raise RuntimeError("reschedule failed")
        env.calls.append(task)

    monkeypatch.setattr(system_module, "_apply_scheduler", boom)
    r = env.client.put("/api/settings", json={"schedules": {
        "dividend": {"time": "19:50"}}})
    assert r.status_code == 500
    assert "已回滚" in r.json()["detail"]["message"]
    assert config.CONFIG_FILE.read_bytes() == before
    assert env.client.get("/api/settings").json()["dividend_cron"] == "40 19 * * 1-5"


# ---------------------------------------------------------------------------
# apply_schedule 热重排（fake scheduler，不启动真实调度）
# ---------------------------------------------------------------------------
class FakeScheduler:
    def __init__(self):
        self.rescheduled: list[str] = []
        self.shutdown_called = False

    def reschedule_job(self, job_id, trigger=None):
        self.rescheduled.append(job_id)

    def shutdown(self, wait=False):
        self.shutdown_called = True


def _fake_settings(**over):
    base = dict(
        dividend_enabled=True, dividend_cron="30 19 * * 1-5",
        dividend_retry_cron="30 20 * * 1-5",
        national_team_enabled=True, national_team_cron="30 21 * * 1-5",
        national_team_retry_cron="30 22 * * 1-5",
        leek_enabled=True, leek_cron="10 15 * * 1-5",
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_dividend_apply_schedule_reschedules_and_disable(monkeypatch):
    fake = FakeScheduler()
    monkeypatch.setattr(div_sched, "_scheduler", fake)
    monkeypatch.setattr(div_sched, "get_settings",
                        lambda: _fake_settings(dividend_cron="45 19 * * 1-5",
                                               dividend_retry_cron="45 20 * * 1-5"))
    out = div_sched.apply_schedule()
    assert out["scheduler_running"] is True
    assert fake.rescheduled == ["dividend_daily", "dividend_retry", "dividend_final"]

    monkeypatch.setattr(div_sched, "_scheduler", fake)
    monkeypatch.setattr(div_sched, "get_settings",
                        lambda: _fake_settings(dividend_enabled=False))
    out2 = div_sched.apply_schedule()
    assert out2["scheduler_running"] is False
    assert fake.shutdown_called is True
    assert div_sched._scheduler is None

    started = []

    def fake_start():
        div_sched._scheduler = fake
        started.append(1)
        return fake

    monkeypatch.setattr(div_sched, "start_scheduler", fake_start)
    monkeypatch.setattr(div_sched, "_scheduler", None)
    monkeypatch.setattr(div_sched, "get_settings", lambda: _fake_settings())
    out3 = div_sched.apply_schedule()
    assert started == [1] and out3["scheduler_running"] is True


def test_leek_and_national_apply_schedule_reschedule(monkeypatch):
    fake_leek = FakeScheduler()
    monkeypatch.setattr(leek_sched, "_scheduler", fake_leek)
    monkeypatch.setattr(leek_sched, "get_settings",
                        lambda: _fake_settings(leek_cron="20 15 * * 1-5"))
    leek_sched.apply_schedule()
    assert fake_leek.rescheduled == ["leek_full_day"]

    fake_nt = FakeScheduler()
    monkeypatch.setattr(nt_sched, "_scheduler", fake_nt)
    monkeypatch.setattr(nt_sched, "get_settings",
                        lambda: _fake_settings(national_team_cron="45 21 * * 1-5"))
    nt_sched.apply_schedule()
    assert fake_nt.rescheduled == ["national_team_daily", "national_team_retry",
                                   "national_team_readiness"]


# ---------------------------------------------------------------------------
# 红利 20:30 重试 / 启动补跑决策（假时钟 + mock 台账）
# ---------------------------------------------------------------------------
def test_dividend_retry_and_catch_up_decisions(monkeypatch):
    monkeypatch.setattr(div_sched, "get_settings", lambda: _fake_settings())
    monkeypatch.setattr(div_sched.refresh, "is_running", lambda: False)
    monkeypatch.setattr(div_sched.trade_cal, "is_trading_day", lambda d: True)

    monkeypatch.setattr(store, "runs_today", lambda d: [])
    assert div_sched.retry_decision(datetime(2026, 12, 9, 20, 30, tzinfo=TZ))["run"] is True

    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "succeeded"}])
    assert div_sched.retry_decision(datetime(2026, 12, 9, 20, 30, tzinfo=TZ))["run"] is False

    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "failed"},
        {"trigger": "retry", "status": "failed"}])
    assert div_sched.retry_decision(
        datetime(2026, 12, 9, 20, 30, tzinfo=TZ))["reason"] == "retry_attempted"

    monkeypatch.setattr(store, "runs_today", lambda d: [])
    assert div_sched.retry_decision(
        datetime(2026, 12, 9, 21, 5, tzinfo=TZ))["reason"] == "too_late"

    # 启动补跑
    assert div_sched.catch_up_decision(
        datetime(2026, 12, 9, 19, 0, tzinfo=TZ))["reason"] == "before_cutoff"
    monkeypatch.setattr(store, "runs_today", lambda d: [])
    assert div_sched.catch_up_decision(
        datetime(2026, 12, 9, 19, 31, tzinfo=TZ))["run"] is True
    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "succeeded"}])
    assert div_sched.catch_up_decision(
        datetime(2026, 12, 9, 19, 31, tzinfo=TZ))["reason"] == "already_succeeded"


def test_dividend_final_decision_dedupes(monkeypatch):
    monkeypatch.setattr(div_sched, "get_settings", lambda: _fake_settings())
    monkeypatch.setattr(div_sched.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(div_sched.refresh, "is_running", lambda: False)
    t = datetime(2026, 12, 9, 22, 45, tzinfo=TZ)

    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "degraded"}])
    d = div_sched.final_decision(t)
    assert d["run"] is True and d["reason"] == "not_succeeded"

    # 当日已成功 → 终版去重跳过
    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "succeeded"}])
    assert div_sched.final_decision(t)["reason"] == "succeeded"

    # 终版已尝试过 → 不再重复
    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "failed"},
        {"trigger": "final", "status": "degraded"}])
    assert div_sched.final_decision(t)["reason"] == "final_attempted"

    # 运行中 → skip
    monkeypatch.setattr(store, "runs_today", lambda d: [
        {"trigger": "auto", "status": "running"}])
    assert div_sched.final_decision(t)["reason"] == "running"

    # 超过终版迟到窗口
    monkeypatch.setattr(store, "runs_today", lambda d: [])
    assert div_sched.final_decision(
        datetime(2026, 12, 9, 23, 56, tzinfo=TZ))["reason"] == "too_late"


def test_get_settings_includes_schedules(env):
    body = env.client.get("/api/settings").json()
    schedules = body["schedules"]
    for task in ("leek", "national", "dividend", "news"):
        assert schedules[task]["cron"]
        assert schedules[task]["env_overridden"] is False
        assert len(schedules[task]["next_runs"]) == 3
    assert schedules["leek"]["editable_fields"] == ["enabled", "time"]
    assert set(schedules["dividend"]["editable_fields"]) == {"enabled", "time", "retry_time"}
    # 旧字段保持
    assert body["national_team"]["cron"] == "30 21 * * 1-5"
