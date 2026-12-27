# -*- coding: utf-8 -*-
"""资讯 v4 调度：08:05/08:30 + 15:05/15:35 + 可选晚间 + 总结 09:00/09:30 + 看门狗。"""
from __future__ import annotations

import threading
import time
from datetime import datetime, time as dtime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services import news_scheduler as sched
from app.services.cron_utils import cron_trigger, next_fire_times

TZ = ZoneInfo("Asia/Shanghai")
DAY = "2026-12-11"
_REAL_MORNING_DATA_READY = sched._morning_data_ready


def _settings(enabled=True, cron="5 8 * * *", retry="30 8 * * *",
              afternoon="5 15 * * *", afternoon_retry="35 15 * * *",
              evening="", summary_enabled=True,
              summary="0 9 * * *", summary_retry="30 9 * * *",
              watchdog=True, require_same_day=True):
    return SimpleNamespace(
        news_enabled=enabled, news_cron=cron, news_retry_cron=retry,
        news_afternoon_cron=afternoon,
        news_afternoon_retry_cron=afternoon_retry,
        news_evening_cron=evening,
        news_summary_enabled=summary_enabled,
        news_summary_cron=summary,
        news_summary_retry_cron=summary_retry,
        news_summary_watchdog_enabled=watchdog,
        news_summary_require_same_day=require_same_day,
    )


def _ok_preflight():
    return {"ok": True, "code": "ok", "message": "ok", "provider_id": "test"}


def test_news_is_daily_including_weekend():
    out = next_fire_times("5 8 * * *", TZ,
                          datetime(2026, 12, 11, 9, 0, tzinfo=TZ), 2)
    assert out[0].startswith("2026-12-12T08:05")   # 周六
    assert out[1].startswith("2026-12-13T08:05")   # 周日
    trigger = cron_trigger("5 8 * * *", TZ)
    nxt = trigger.get_next_fire_time(None, datetime(2026, 12, 14, 9, 0, tzinfo=TZ))
    assert nxt.isoformat() == "2026-12-15T08:05:00+08:00"   # 周二


def test_defaults_v4():
    assert sched.FIRST_RUN_TIME.strftime("%H:%M") == "08:05"
    assert sched.RETRY_TIME.strftime("%H:%M") == "08:30"
    assert sched.AFTERNOON_TIME.strftime("%H:%M") == "15:05"
    assert sched.AFTERNOON_RETRY_TIME.strftime("%H:%M") == "15:35"
    assert sched.SUMMARY_TIME.strftime("%H:%M") == "09:00"
    assert sched.SUMMARY_RETRY_TIME.strftime("%H:%M") == "09:30"
    assert sched.SUMMARY_WATCHDOG_START == dtime(9, 0)
    assert sched.SUMMARY_WATCHDOG_END == dtime(21, 0)
    assert sched.SUMMARY_WATCHDOG_MINUTES == 10


@pytest.fixture()
def mocked(monkeypatch):
    monkeypatch.setattr(sched, "get_settings", lambda: _settings())
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched.store, "runs_today", lambda d: [])
    monkeypatch.setattr(
        sched, "_morning_data_ready",
        lambda day: {"date": day, "aihot": True, "trendradar": True,
                     "ready": True})
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_timeline, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_brief, "model_preflight", _ok_preflight)
    monkeypatch.setattr(sched.news_brief, "get_summary", lambda day: None)
    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: None)
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True,
                          "date": (now or datetime.now(TZ)).date().isoformat()})
    yield monkeypatch


def _run(trigger="auto", status="succeeded", at="2026-12-11T08:06:00+08:00"):
    return {"trigger": trigger, "status": status, "started_at": at}


def test_morning_retry_decision_reasons(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 8, 30, tzinfo=TZ)
    assert sched.retry_decision(now, "morning")["run"] is True

    monkeypatch.setattr(sched.store, "runs_today",
                        lambda d: [_run(at="2026-12-11T08:06:00+08:00")])
    assert sched.retry_decision(now, "morning")["reason"] == "succeeded"

    # 早于窗口（例如 07:00 的旧运行）不阻止晨间重试
    monkeypatch.setattr(sched.store, "runs_today",
                        lambda d: [_run(at="2026-12-11T07:00:00+08:00")])
    assert sched.retry_decision(now, "morning")["run"] is True

    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(trigger="retry", status="failed", at="2026-12-11T08:25:00+08:00")])
    assert sched.retry_decision(now, "morning")["reason"] == "retry_attempted"

    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(status="running", at="2026-12-11T08:06:00+08:00")])
    assert sched.retry_decision(now, "morning")["reason"] == "running"

    monkeypatch.setattr(sched.news_sync, "is_running", lambda: True)
    assert sched.retry_decision(now, "morning")["reason"] == "running"

    monkeypatch.setattr(sched, "get_settings", lambda: _settings(enabled=False))
    assert sched.retry_decision(now, "morning")["reason"] == "disabled"


def test_morning_retry_uses_data_readiness_not_single_run_status(mocked):
    """上一次运行 succeeded 但双源当日数据不齐 → 08:30 仍重试一次。"""
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 8, 30, tzinfo=TZ)
    monkeypatch.setattr(sched.store, "runs_today",
                        lambda d: [_run(at="2026-12-11T08:06:00+08:00")])
    monkeypatch.setattr(
        sched, "_morning_data_ready",
        lambda day: {"date": day, "aihot": True, "trendradar": False,
                     "ready": False})
    decision = sched.retry_decision(now, "morning")
    assert decision["run"] is True
    assert decision["reason"] == "data_not_ready"
    assert decision["readiness"]["trendradar"] is False

    # 已重试过仍不就绪 → 不再重复
    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(at="2026-12-11T08:06:00+08:00"),
        _run(trigger="retry", status="degraded", at="2026-12-11T08:31:00+08:00")])
    assert sched.retry_decision(now, "morning")["reason"] == "retry_attempted"


def test_morning_retry_readiness_states(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 8, 30, tzinfo=TZ)
    monkeypatch.setattr(sched.store, "runs_today",
                        lambda d: [_run(at="2026-12-11T08:06:00+08:00")])
    for status, aihot, tr in (("partial", True, False),
                              ("partial", False, True),
                              ("none", False, False)):
        monkeypatch.setattr(
            sched, "_morning_data_ready",
            lambda day, s=status, a=aihot, t=tr: {
                "date": day, "aihot": a, "trendradar": t,
                "ready": s == "ready", "status": s})
        d = sched.retry_decision(now, "morning")
        assert d["run"] is True and d["reason"] == "data_not_ready"
        assert d["readiness"]["status"] == status
    # 已重试过（即便仍单源）→ 不重复
    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(at="2026-12-11T08:06:00+08:00"),
        _run(trigger="retry", status="succeeded", at="2026-12-11T08:31:00+08:00")])
    assert sched.retry_decision(now, "morning")["reason"] == "retry_attempted"


def test_morning_data_ready_reads_digest_meta(mocked):
    monkeypatch = mocked
    metas = {
        "aihot": {"parse_status": "ok", "item_count": 10},
        "trendradar": {"parse_status": "ok", "item_count": 50},
    }
    monkeypatch.setattr(sched.store, "digest_meta",
                        lambda source, day: metas.get(source))
    ready = _REAL_MORNING_DATA_READY(DAY)
    assert ready["ready"] is True and ready["aihot"] is True
    assert ready["trendradar"] is True and ready["status"] == "ready"

    metas["trendradar"] = None
    ready2 = _REAL_MORNING_DATA_READY(DAY)
    assert ready2["ready"] is False and ready2["aihot"] is True
    assert ready2["status"] == "partial"

    metas["trendradar"] = {"parse_status": "partial", "item_count": 5}
    ready3 = _REAL_MORNING_DATA_READY(DAY)
    assert ready3["ready"] is True and ready3["status"] == "ready"

    # 双源均非当日/缺失 → none（不复用旧 digest 冒充就绪）
    metas["aihot"] = None
    metas["trendradar"] = None
    none = _REAL_MORNING_DATA_READY(DAY)
    assert none["ready"] is False and none["status"] == "none"
    assert none["aihot"] is False and none["trendradar"] is False

    def boom(source, day):
        raise RuntimeError("db down")
    monkeypatch.setattr(sched.store, "digest_meta", boom)
    # DB 异常按就绪处理，避免额外重试
    err = _REAL_MORNING_DATA_READY(DAY)
    assert err["ready"] is True and err["error"] is True


def test_morning_data_ready_reuses_brief_readiness(mocked):
    monkeypatch = mocked
    monkeypatch.setattr(
        sched.news_brief, "data_readiness",
        lambda day: {"date": day, "aihot": True, "trendradar": False,
                     "ready": False, "status": "partial"})
    out = _REAL_MORNING_DATA_READY(DAY)
    assert out["ready"] is False and out["status"] == "partial"
    assert out["aihot"] is True and out["trendradar"] is False


def test_morning_retry_too_late(mocked):
    mocked.setattr(sched.store, "runs_today", lambda d: [])
    assert sched.retry_decision(
        datetime(2026, 12, 11, 9, 31, tzinfo=TZ), "morning")["reason"] == "too_late"


def test_afternoon_retry_independent_of_morning(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 15, 35, tzinfo=TZ)
    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(at="2026-12-11T08:06:00+08:00")])
    assert sched.retry_decision(now, "afternoon")["run"] is True

    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(at="2026-12-11T08:06:00+08:00"),
        _run(at="2026-12-11T15:06:00+08:00")])
    assert sched.retry_decision(now, "afternoon")["reason"] == "succeeded"

    monkeypatch.setattr(sched.store, "runs_today", lambda d: [
        _run(trigger="auto", status="degraded", at="2026-12-11T15:06:00+08:00"),
        _run(trigger="retry", status="failed", at="2026-12-11T15:20:00+08:00")])
    assert sched.retry_decision(now, "afternoon")["reason"] == "retry_attempted"

    assert sched.retry_decision(
        datetime(2026, 12, 11, 16, 6, tzinfo=TZ), "afternoon")["reason"] == "too_late"


def test_summary_retry_decision_v4(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 9, 30, tzinfo=TZ)
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})
    assert sched.summary_retry_decision(now)["run"] is True

    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": "2026-12-10"})
    assert sched.summary_retry_decision(now)["reason"] == "stale_inputs"
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})

    # 当日已有 llm+ok → 跳过
    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: {
        "date": DAY, "mode": "llm", "status": "ok",
        "generated_at": f"{DAY}T09:01:00+08:00"})
    assert sched.summary_retry_decision(now)["reason"] == "succeeded"

    # llm+degraded 不一律跳过：输入可用时允许重试升级
    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: {
        "date": DAY, "mode": "llm", "status": "degraded",
        "generated_at": f"{DAY}T09:01:00+08:00"})
    decision = sched.summary_retry_decision(now)
    assert decision["run"] is True

    # fallback 允许重试升级
    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: {
        "date": DAY, "mode": "fallback", "status": "fallback",
        "generated_at": f"{DAY}T09:01:00+08:00"})
    assert sched.summary_retry_decision(now)["run"] is True

    # 昨日 llm+ok 不算当日成功
    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: {
        "date": "2026-12-10", "mode": "llm", "status": "ok",
        "generated_at": "2026-12-10T09:01:00+08:00"})
    assert sched.summary_retry_decision(now)["run"] is True

    monkeypatch.setattr(sched.news_brief, "latest_summary", lambda: None)
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": False})
    assert sched.summary_retry_decision(now)["reason"] == "no_inputs"

    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: True)
    assert sched.summary_retry_decision(now)["reason"] == "running"

    monkeypatch.setattr(sched.news_brief, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: True)
    assert sched.summary_retry_decision(now)["reason"] == "sync_running"

    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(summary_enabled=False))
    assert sched.summary_retry_decision(now)["reason"] == "disabled"


def test_summary_retry_deadline_is_0930_plus_30m(mocked):
    monkeypatch = mocked
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})
    # 10:00 整仍允许（边界）；10:01 已过截止
    assert sched.summary_retry_decision(
        datetime(2026, 12, 11, 10, 0, tzinfo=TZ))["run"] is True
    assert sched.summary_retry_decision(
        datetime(2026, 12, 11, 10, 1, tzinfo=TZ))["reason"] == "too_late"


def test_summary_retry_and_watchdog_waiting_inputs(mocked):
    """双源同日硬规则：partial/none 一律 waiting_inputs 不生成；回退开关关闭时才允许 partial。"""
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 9, 30, tzinfo=TZ)
    dated_old = {"aihot": "2026-12-10", "trendradar": "2026-12-10"}
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": "2026-12-10",
                          "readiness": "none", "data_dates": dated_old})
    d = sched.summary_retry_decision(now)
    assert d["run"] is False and d["reason"] == "waiting_inputs"
    assert d["data_dates"] == dated_old

    # 单源今日（partial）：硬规则下 09:30 不重试（等待双源同日就绪）
    partial = {"available": True, "date": DAY, "readiness": "partial",
               "data_dates": {"aihot": "2026-12-10", "trendradar": DAY},
               "missing_sources": ["aihot"]}
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: partial)
    d2 = sched.summary_retry_decision(now)
    assert d2["run"] is False and d2["reason"] == "waiting_inputs"
    assert d2["readiness"] == "partial"
    assert d2["missing_sources"] == ["aihot"]

    # 看门狗窗口内：none → waiting_inputs 不触发；partial → 同样等待
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": "2026-12-10",
                          "readiness": "none", "data_dates": dated_old})
    w = sched.summary_watchdog_decision(datetime(2026, 12, 11, 9, 20, tzinfo=TZ))
    assert w["run"] is False and w["reason"] == "waiting_inputs"
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: partial)
    w2 = sched.summary_watchdog_decision(datetime(2026, 12, 11, 9, 20, tzinfo=TZ))
    assert w2["run"] is False and w2["reason"] == "waiting_inputs"
    assert w2.get("mark_waiting") is True

    # ready 才可补跑
    ready = {"available": True, "date": DAY, "readiness": "ready",
             "data_dates": {"aihot": DAY, "trendradar": DAY},
             "missing_sources": []}
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: ready)
    w_ready = sched.summary_watchdog_decision(
        datetime(2026, 12, 11, 9, 20, tzinfo=TZ))
    assert w_ready["run"] is True and w_ready["reason"] == "missing_or_fallback"

    # 21:00 后 none（仅旧数据）→ missed_reason=no_inputs（无有效当日输入）
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": "2026-12-10",
                          "readiness": "none", "data_dates": dated_old})
    w3 = sched.summary_watchdog_decision(datetime(2026, 12, 11, 21, 5, tzinfo=TZ))
    assert w3["mark_missed"] is True and w3["missed_reason"] == "no_inputs"
    # 21:00 后 partial（缺一源当日）→ 硬规则下仍视为无有效当日输入（no_inputs）
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: partial)
    w4 = sched.summary_watchdog_decision(datetime(2026, 12, 11, 21, 5, tzinfo=TZ))
    assert w4["mark_missed"] is True and w4["missed_reason"] == "no_inputs"
    assert w4["missing_sources"] == ["aihot"]
    assert w4["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}

    # 回退开关关闭：恢复旧口径（partial 可重试/补跑，21:00 后 partial 记 no_summary）
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(require_same_day=False))
    assert sched.summary_retry_decision(now)["run"] is True
    w_legacy = sched.summary_watchdog_decision(
        datetime(2026, 12, 11, 9, 20, tzinfo=TZ))
    assert w_legacy["run"] is True and w_legacy["reason"] == "missing_or_fallback"
    w_legacy_late = sched.summary_watchdog_decision(
        datetime(2026, 12, 11, 21, 5, tzinfo=TZ))
    assert w_legacy_late["missed_reason"] == "no_summary"


def _valid_row(mode="llm", status="ok", day=DAY):
    return {"date": day, "mode": mode, "status": status,
            "generated_at": f"{day}T09:01:00+08:00"}


def test_summary_watchdog_decision_window_and_states(mocked):
    monkeypatch = mocked
    # 09:00 前：不补跑、不记 missed
    d = sched.summary_watchdog_decision(datetime(2026, 12, 11, 8, 50, tzinfo=TZ))
    assert d["run"] is False and d["reason"] == "before_window"

    # 09:20 无当日总结且输入可用 → 补跑
    now = datetime(2026, 12, 11, 9, 20, tzinfo=TZ)
    d = sched.summary_watchdog_decision(now)
    assert d["run"] is True and d["reason"] == "missing_or_fallback"

    # 已有 llm+ok / llm+degraded → 跳过
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("llm", "ok", day))
    assert sched.summary_watchdog_decision(now)["reason"] == "succeeded"
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("llm", "degraded", day))
    assert sched.summary_watchdog_decision(now)["reason"] == "succeeded"
    # fallback → 允许补跑升级
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("fallback", "fallback", day))
    assert sched.summary_watchdog_decision(now)["run"] is True

    monkeypatch.setattr(sched.news_brief, "get_summary", lambda day: None)
    # 无当日输入 → 跳过（不记 missed）
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": False})
    assert sched.summary_watchdog_decision(now)["reason"] == "no_inputs"

    # 数据日非当日 → 跳过
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": "2026-12-10"})
    assert sched.summary_watchdog_decision(now)["reason"] == "stale_inputs"
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})

    # 同步/总结运行中 → 跳过（下次巡检处理）
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: True)
    assert sched.summary_watchdog_decision(now)["reason"] == "sync_running"
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: True)
    assert sched.summary_watchdog_decision(now)["reason"] == "running"
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: False)

    # 预检失败：无降级稿时补跑一次以写入明确错误；已有降级稿则跳过避免空转
    monkeypatch.setattr(
        sched.news_brief, "model_preflight",
        lambda: {"ok": False, "code": "auth_unavailable", "message": "未登录"})
    d = sched.summary_watchdog_decision(now)
    assert d["run"] is True and d["reason"] == "preflight_failed"
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("fallback", "fallback", day))
    d = sched.summary_watchdog_decision(now)
    assert d["run"] is False and d["reason"] == "auth_unavailable"
    monkeypatch.setattr(sched.news_brief, "get_summary", lambda day: None)
    monkeypatch.setattr(sched.news_brief, "model_preflight", _ok_preflight)

    # 开关与禁用
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(watchdog=False))
    assert sched.summary_watchdog_decision(now)["reason"] == "watchdog_disabled"
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(summary_enabled=False))
    assert sched.summary_watchdog_decision(now)["reason"] == "disabled"
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(enabled=False))
    assert sched.summary_watchdog_decision(now)["reason"] == "disabled"


def test_summary_watchdog_missed_after_21(mocked):
    monkeypatch = mocked
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": False})
    late = datetime(2026, 12, 11, 21, 5, tzinfo=TZ)
    d = sched.summary_watchdog_decision(late)
    assert d["run"] is False and d["reason"] == "missed"
    assert d["mark_missed"] is True and d["missed_reason"] == "no_inputs"

    # 21:00 整即关闭补跑窗口
    d0 = sched.summary_watchdog_decision(datetime(2026, 12, 11, 21, 0, tzinfo=TZ))
    assert d0["mark_missed"] is True

    # 有当日输入但仍无 llm 总结 → 同样 missed（不写伪今日稿）
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("fallback", "fallback", day))
    d2 = sched.summary_watchdog_decision(late)
    assert d2["mark_missed"] is True and d2["missed_reason"] == "no_summary"

    # 已有 llm+ok → 不再 missed
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _valid_row("llm", "ok", day))
    d3 = sched.summary_watchdog_decision(late)
    assert d3["reason"] == "succeeded" and "mark_missed" not in d3


def test_watchdog_runner_runs_once_then_skips(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 9, 20, tzinfo=TZ)
    summaries: dict = {}
    calls: list[dict] = []

    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: summaries.get(day))
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": True, "date": DAY})

    def fake_generate(*, trigger="manual", now=None, day=None, force=False):
        calls.append({"trigger": trigger, "now": now})
        # 模拟成功写入 llm+ok 当日总结
        summaries[DAY] = _valid_row("llm", "ok", DAY)
        return {"status": "ok", "mode": "llm", "date": DAY}

    monkeypatch.setattr(sched.news_brief, "generate", fake_generate)
    out = sched.run_summary_watchdog_scheduled(now)
    assert out["run"] is True
    assert calls == [{"trigger": "catch_up", "now": now}]

    # 下一次巡检：已有 llm+ok → 跳过，不再调用模型
    out2 = sched.run_summary_watchdog_scheduled(
        datetime(2026, 12, 11, 9, 30, tzinfo=TZ))
    assert out2["run"] is False and out2["reason"] == "succeeded"
    assert len(calls) == 1


def test_watchdog_runner_marks_missed_without_writing_summary(mocked):
    monkeypatch = mocked
    late = datetime(2026, 12, 11, 21, 5, tzinfo=TZ)
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: {"available": False})
    generated: list = []
    missed: list[dict] = []
    monkeypatch.setattr(sched.news_brief, "generate",
                        lambda **kw: generated.append(kw) or {"status": "ok"})
    monkeypatch.setattr(
        sched.news_brief, "mark_missed",
        lambda now=None, reason=None: missed.append(
            {"now": now, "reason": reason}) or {"marked": True})
    out = sched.run_summary_watchdog_scheduled(late)
    assert out["run"] is False and out["reason"] == "missed"
    assert generated == []
    assert len(missed) == 1
    assert missed[0]["now"] == late
    assert "21:00" in missed[0]["reason"]


def test_catch_up_sync_then_watchdog(mocked):
    monkeypatch = mocked
    order: list[str] = []
    monkeypatch.setattr(sched, "catch_up_decision",
                        lambda: {"run": True, "reason": "never_synced"})
    monkeypatch.setattr(
        sched.news_sync, "run_now",
        lambda trigger: order.append(f"sync:{trigger}") or {"status": "succeeded"})
    monkeypatch.setattr(sched, "run_summary_watchdog_scheduled",
                        lambda *a, **k: order.append("watchdog"))
    sched.catch_up()
    assert order == ["sync:catch_up", "watchdog"]


def test_catch_up_still_runs_watchdog_when_sync_in_progress(mocked):
    monkeypatch = mocked
    order: list[str] = []
    monkeypatch.setattr(sched, "catch_up_decision",
                        lambda: {"run": True, "reason": "never_synced"})

    def busy(trigger):
        raise sched.news_sync.RunInProgress("busy")

    monkeypatch.setattr(sched.news_sync, "run_now", busy)
    monkeypatch.setattr(sched, "run_summary_watchdog_scheduled",
                        lambda *a, **k: order.append("watchdog"))
    sched.catch_up()
    assert order == ["watchdog"]


def test_catch_up_decision_24h_window(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)

    monkeypatch.setattr(sched.store, "last_usable_finished_at", lambda: None)
    assert sched.catch_up_decision(now)["reason"] == "never_synced"

    monkeypatch.setattr(sched.store, "last_usable_finished_at",
                        lambda: "2026-12-10T08:00:00+08:00")
    assert sched.catch_up_decision(now)["reason"] == "recent_sync"

    monkeypatch.setattr(sched.store, "last_usable_finished_at",
                        lambda: "2026-12-09T08:00:00+08:00")
    d = sched.catch_up_decision(now)
    assert d["run"] is True and d["reason"] == "stale_over_24h"

    monkeypatch.setattr(sched.news_sync, "is_running", lambda: True)
    assert sched.catch_up_decision(now)["reason"] == "running"

    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched, "get_settings", lambda: _settings(enabled=False))
    assert sched.catch_up_decision(now)["reason"] == "disabled"


# ---------------------------------------------------------------------------
# 批次1（同日硬规则 + 启动先补采 + 就绪后升级）：假时钟决策用例
# ---------------------------------------------------------------------------
def test_catch_up_decision_pre_syncs_after_0800_when_today_not_ready(mocked):
    """12-23 11:09 场景：24h 内同步过但今日双源未就绪 → 08:00 后先补采；07:30 不补采。"""
    monkeypatch = mocked
    monkeypatch.setattr(sched.store, "last_usable_finished_at",
                        lambda: "2026-12-23T01:25:23+08:00")
    not_ready = {"date": DAY, "aihot": False, "trendradar": False,
                 "ready": False, "status": "none"}
    monkeypatch.setattr(sched, "_morning_data_ready", lambda day: not_ready)

    # 07:30：AI Hot 当日未发布 → 不触发“当日缺数补采”，沿用 24h 判定
    early = sched.catch_up_decision(datetime(2026, 12, 23, 7, 30, tzinfo=TZ))
    assert early["run"] is False and early["reason"] == "recent_sync"

    # 11:09：已过 08:00 且今日双源未就绪 → 先补采
    late = sched.catch_up_decision(datetime(2026, 12, 23, 11, 9, tzinfo=TZ))
    assert late["run"] is True and late["reason"] == "today_data_not_ready"
    assert late["readiness"]["ready"] is False

    # 补采后当日就绪 → 回到 recent_sync 语义
    ready = {"date": DAY, "aihot": True, "trendradar": True,
             "ready": True, "status": "ready"}
    monkeypatch.setattr(sched, "_morning_data_ready", lambda day: ready)
    after = sched.catch_up_decision(datetime(2026, 12, 23, 11, 12, tzinfo=TZ))
    assert after["run"] is False and after["reason"] == "recent_sync"


def test_watchdog_0730_marks_waiting_without_writing_summary(mocked):
    """07:30 AI Hot 当日未发布：看门狗返回 waiting_inputs + mark_waiting，不生成。"""
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 7, 30, tzinfo=TZ)
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": "2026-12-10",
                          "readiness": "none",
                          "data_dates": {"aihot": "2026-12-10",
                                         "trendradar": None},
                          "missing_sources": ["aihot", "trendradar"]})
    d = sched.summary_watchdog_decision(now)
    assert d["run"] is False and d["reason"] == "waiting_inputs"
    assert d.get("mark_waiting") is True
    assert d["missing_sources"] == ["aihot", "trendradar"]
    assert d["data_dates"] == {"aihot": "2026-12-10", "trendradar": None}

    # 数据已就绪（07:30 前已齐）→ 09:00 前不生成、也不写 waiting（before_window）
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": DAY,
                          "readiness": "ready",
                          "data_dates": {"aihot": DAY, "trendradar": DAY},
                          "missing_sources": []})
    d2 = sched.summary_watchdog_decision(now)
    assert d2["run"] is False and d2["reason"] == "before_window"
    assert "mark_waiting" not in d2


def test_watchdog_upgrades_degraded_once_when_ready(mocked):
    """degraded 在 readiness 变 ready 后允许升级一次；之后（含失败后）不再重复。"""
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 15, 10, tzinfo=TZ)
    degraded = {"date": DAY, "mode": "llm", "status": "degraded",
                "generated_at": f"{DAY}T11:10:27+08:00"}
    ready = {"available": True, "date": DAY, "readiness": "ready",
             "data_dates": {"aihot": DAY, "trendradar": DAY},
             "missing_sources": []}
    partial = {"available": True, "date": DAY, "readiness": "partial",
               "data_dates": {"aihot": "2026-12-10", "trendradar": DAY},
               "missing_sources": ["aihot"]}
    monkeypatch.setattr(sched.news_brief, "get_summary", lambda day: degraded)
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: ready)

    # 原始 degraded 生成于 11:10；尚无更晚的 ready 尝试 → 允许升级一次
    monkeypatch.setattr(
        sched.news_brief, "last_summary_run",
        lambda day=None: {"date": DAY, "status": "degraded",
                          "started_at": f"{DAY}T11:09:23+08:00",
                          "readiness": "partial",
                          "data_dates": {"aihot": "2026-12-10",
                                         "trendradar": DAY}})
    d = sched.summary_watchdog_decision(now)
    assert d["run"] is True and d["reason"] == "upgrade_degraded"
    assert d["readiness"] == "ready"

    # 升级尝试后（成功/失败皆然）：台账有更晚的 ready 运行 → 不再重复
    monkeypatch.setattr(
        sched.news_brief, "last_summary_run",
        lambda day=None: {"date": DAY, "status": "failed",
                          "started_at": f"{DAY}T15:10:00+08:00",
                          "readiness": "ready",
                          "data_dates": {"aihot": DAY, "trendradar": DAY}})
    d2 = sched.summary_watchdog_decision(now)
    assert d2["run"] is False and d2["reason"] == "succeeded"
    assert d2.get("upgrade_attempted") is True

    # 数据仍 partial（未就绪）→ 接受 degraded，不升级
    monkeypatch.setattr(sched.news_brief, "last_summary_run", lambda day=None: None)
    monkeypatch.setattr(sched.news_brief, "inputs_available",
                        lambda now=None: partial)
    d3 = sched.summary_watchdog_decision(now)
    assert d3["run"] is False and d3["reason"] == "succeeded"


def test_watchdog_missed_carries_missing_source_and_latest_date(mocked):
    """21:00 仍缺一源当日 → missed（含缺失源与最新数据日），不写稿。"""
    monkeypatch = mocked
    late = datetime(2026, 12, 11, 21, 5, tzinfo=TZ)
    monkeypatch.setattr(
        sched.news_brief, "inputs_available",
        lambda now=None: {"available": True, "date": DAY,
                          "readiness": "partial",
                          "data_dates": {"aihot": "2026-12-10",
                                         "trendradar": DAY},
                          "missing_sources": ["aihot"]})
    d = sched.summary_watchdog_decision(late)
    assert d["run"] is False and d["reason"] == "missed"
    assert d["mark_missed"] is True and d["missed_reason"] == "no_inputs"
    assert d["missing_sources"] == ["aihot"]
    assert d["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}

    generated: list = []
    missed: list[dict] = []
    monkeypatch.setattr(sched.news_brief, "generate",
                        lambda **kw: generated.append(kw) or {"status": "ok"})
    monkeypatch.setattr(
        sched.news_brief, "mark_missed",
        lambda now=None, reason=None: missed.append(
            {"now": now, "reason": reason}) or {"marked": True})
    out = sched.run_summary_watchdog_scheduled(late)
    assert out["run"] is False and out["reason"] == "missed"
    assert generated == []
    assert len(missed) == 1
    assert "AI Hot" in missed[0]["reason"]
    assert "2026-12-10" in missed[0]["reason"]


def test_next_run_times_respects_configured_crons(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)
    times = sched.next_run_times(now)
    assert times["next_run"].startswith("2026-12-11T08:05")
    assert times["retry_next_run"].startswith("2026-12-11T08:30")
    assert times["afternoon_next_run"].startswith("2026-12-10T15:05")
    assert times["afternoon_retry_next_run"].startswith("2026-12-10T15:35")
    assert times["summary_next_run"].startswith("2026-12-11T09:00")
    assert times["summary_retry_next_run"].startswith("2026-12-11T09:30")
    assert times["evening_next_run"] is None

    monkeypatch.setattr(sched, "get_settings", lambda: _settings(
        cron="0 7 * * *", retry="30 7 * * *",
        afternoon="0 16 * * *", afternoon_retry="30 16 * * *",
        evening="0 22 * * *"))
    times2 = sched.next_run_times(now)
    assert times2["next_run"].startswith("2026-12-11T07:00")
    assert times2["afternoon_next_run"].startswith("2026-12-10T16:00")
    assert times2["evening_next_run"].startswith("2026-12-10T22:00")


def test_scheduler_status_fields(mocked):
    monkeypatch = mocked
    status = sched.scheduler_status(datetime(2026, 12, 10, 12, 0, tzinfo=TZ))
    for key in ("enabled", "cron", "retry_cron", "afternoon_cron",
                "afternoon_retry_cron", "evening_cron", "summary_enabled",
                "summary_cron", "summary_watchdog_enabled", "next_run",
                "retry_next_run", "afternoon_next_run",
                "afternoon_retry_next_run", "evening_next_run",
                "summary_next_run", "summary_retry_next_run",
                "next_runs", "afternoon_next_runs"):
        assert key in status
    assert status["enabled"] is True
    assert status["evening_cron"] == ""
    assert status["next_run"].startswith("2026-12-11T08:05")
    assert status["retry_next_run"].startswith("2026-12-11T08:30")
    assert status["summary_next_run"].startswith("2026-12-11T09:00")
    assert status["summary_retry_next_run"].startswith("2026-12-11T09:30")
    assert status["summary_watchdog_enabled"] is True
    assert status["afternoon_next_run"].startswith("2026-12-10T15:05")
    assert len(status["next_runs"]) == 3
    assert len(status["afternoon_next_runs"]) == 3


def test_job_specs_include_summary_watchdog_9_to_21_every_10min(mocked):
    specs = {spec["id"]: spec for spec in sched._job_specs(_settings())}
    assert "news_summary_watchdog" in specs
    trigger = specs["news_summary_watchdog"]["trigger"]
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 8, 59, tzinfo=TZ)
    ).isoformat() == "2026-12-11T09:00:00+08:00"
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 9, 1, tzinfo=TZ)
    ).isoformat() == "2026-12-11T09:10:00+08:00"
    # 21:00 仍有一次巡检（用于记 missed；21:00 后巡检只做幂等 missed 判定，不再补跑）
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 21, 0, tzinfo=TZ)
    ).isoformat() == "2026-12-11T21:00:00+08:00"
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 22, 0, tzinfo=TZ)
    ).isoformat() == "2026-12-12T09:00:00+08:00"

    # 关闭看门狗或总结时不再注册该 job
    specs_off = {spec["id"]: spec for spec in sched._job_specs(
        _settings(watchdog=False))}
    assert "news_summary_watchdog" not in specs_off
    specs_summary_off = {spec["id"]: spec for spec in sched._job_specs(
        _settings(summary_enabled=False))}
    assert "news_summary_watchdog" not in specs_summary_off


# ---------------------------------------------------------------------------
# 批次1：时间线每日自动增量看门狗（每日总结完成后）
# ---------------------------------------------------------------------------
def _llm_summary_row(day=DAY, status="ok"):
    return {"date": day, "mode": "llm", "status": status,
            "generated_at": f"{day}T09:01:00+08:00"}


def _wait_unlocked(lock, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not lock.locked():
            return True
        time.sleep(0.01)
    return False


def test_timeline_watchdog_constants_next_run_and_job_specs(mocked):
    monkeypatch = mocked
    assert sched.TIMELINE_WATCHDOG_START == dtime(9, 0)
    assert sched.TIMELINE_WATCHDOG_END == dtime(21, 0)
    assert sched.TIMELINE_WATCHDOG_MINUTES == 10
    assert sched.TIMELINE_WATCHDOG_CRON == "*/10 9-21 * * *"
    now = datetime(2026, 12, 11, 9, 1, tzinfo=TZ)
    assert sched.timeline_watchdog_next_run(now).startswith(
        "2026-12-11T09:10")
    # cron hour 9-21 与总结看门狗同款：21:00 后仍会触发但决策 after_window 跳过
    assert sched.timeline_watchdog_next_run(
        datetime(2026, 12, 11, 21, 5, tzinfo=TZ)
    ).startswith("2026-12-11T21:10")
    assert sched.timeline_watchdog_next_run(
        datetime(2026, 12, 11, 22, 0, tzinfo=TZ)
    ).startswith("2026-12-12T09:00")
    times = sched.next_run_times(now, _settings())
    assert times["timeline_watchdog_next_run"].startswith("2026-12-11T09:10")
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(summary_enabled=False))
    assert sched.timeline_watchdog_next_run(now) is None
    monkeypatch.setattr(sched, "get_settings", lambda: _settings(enabled=False))
    assert sched.timeline_watchdog_next_run(now) is None
    monkeypatch.setattr(sched, "get_settings", lambda: _settings())

    specs = {spec["id"]: spec for spec in sched._job_specs(_settings())}
    assert "news_timeline_watchdog" in specs
    assert specs["news_timeline_watchdog"]["func"] is \
        sched.run_timeline_watchdog_scheduled
    trigger = specs["news_timeline_watchdog"]["trigger"]
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 8, 59, tzinfo=TZ)
    ).isoformat() == "2026-12-11T09:00:00+08:00"
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 9, 1, tzinfo=TZ)
    ).isoformat() == "2026-12-11T09:10:00+08:00"
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 21, 0, tzinfo=TZ)
    ).isoformat() == "2026-12-11T21:00:00+08:00"
    assert trigger.get_next_fire_time(
        None, datetime(2026, 12, 11, 22, 0, tzinfo=TZ)
    ).isoformat() == "2026-12-12T09:00:00+08:00"
    # 随 news_summary_enabled 注册；总结关闭 → 不注册
    assert "news_timeline_watchdog" not in {
        spec["id"] for spec in sched._job_specs(_settings(summary_enabled=False))}
    # 总结看门狗开关（news_summary_watchdog_enabled）不影响时间线看门狗注册
    assert "news_timeline_watchdog" in {
        spec["id"] for spec in sched._job_specs(_settings(watchdog=False))}


def test_timeline_watchdog_decision_states(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)
    plan_pending = {"entities_pending": ["openai", "nvidia"],
                    "entities_failed": [], "planned_calls": 2,
                    "events_today": 0}
    plan_done = {"entities_pending": [], "entities_failed": [],
                 "planned_calls": 0, "events_today": 5}
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day))
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: plan_pending)

    # pending：总结 llm+ok 且有待建主体 → run（只携带待建主体列表）
    d = sched.timeline_watchdog_decision(now)
    assert d["run"] is True and d["reason"] == "pending"
    assert d["day"] == DAY and d["entities"] == ["openai", "nvidia"]
    assert d["planned_calls"] == 2

    # llm+degraded 同样通过门槛
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day, "degraded"))
    assert sched.timeline_watchdog_decision(now)["run"] is True

    # done：无待建主体（已 ok/无候选）→ 不再调用
    monkeypatch.setattr(sched.news_timeline, "plan_day", lambda day: plan_done)
    assert sched.timeline_watchdog_decision(now)["run"] is False
    assert sched.timeline_watchdog_decision(now)["reason"] == "done"

    # 失败主体也只在待建列表里（下一轮只重试失败主体）
    failed_plan = {"entities_pending": ["nvidia"], "entities_failed": ["nvidia"],
                   "planned_calls": 1, "events_today": 3}
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: failed_plan)
    d = sched.timeline_watchdog_decision(now)
    assert d["run"] is True and d["entities"] == ["nvidia"]
    assert d["entities_failed"] == ["nvidia"] and d["planned_calls"] == 1

    # summary_not_ready：无总结 / fallback / 非 llm 失败
    for row in (None, {"date": DAY, "mode": "fallback", "status": "fallback"},
                {"date": DAY, "mode": "llm", "status": "failed"}):
        monkeypatch.setattr(sched.news_brief, "get_summary",
                            lambda day, r=row: r)
        d = sched.timeline_watchdog_decision(now)
        assert d["run"] is False and d["reason"] == "summary_not_ready"

    # 运行中互斥：sync / summary / timeline
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day))
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: plan_pending)
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: True)
    assert sched.timeline_watchdog_decision(now)["reason"] == "sync_running"
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: True)
    assert sched.timeline_watchdog_decision(now)["reason"] == "summary_running"
    monkeypatch.setattr(sched.news_brief, "is_running", lambda: False)
    monkeypatch.setattr(sched.news_timeline, "is_running", lambda: True)
    assert sched.timeline_watchdog_decision(now)["reason"] == "timeline_running"
    monkeypatch.setattr(sched.news_timeline, "is_running", lambda: False)

    # 窗口：09:00 前 → before_window；21:00 起（含 21:00 整）→ after_window
    d = sched.timeline_watchdog_decision(
        datetime(2026, 12, 11, 8, 50, tzinfo=TZ))
    assert d["run"] is False and d["reason"] == "before_window"
    for late in (datetime(2026, 12, 11, 21, 0, tzinfo=TZ),
                 datetime(2026, 12, 11, 21, 5, tzinfo=TZ)):
        d = sched.timeline_watchdog_decision(late)
        assert d["run"] is False and d["reason"] == "after_window"

    # 开关：总结关闭 / 资讯关闭 → disabled
    monkeypatch.setattr(sched, "get_settings",
                        lambda: _settings(summary_enabled=False))
    assert sched.timeline_watchdog_decision(now)["reason"] == "disabled"
    monkeypatch.setattr(sched, "get_settings", lambda: _settings(enabled=False))
    assert sched.timeline_watchdog_decision(now)["reason"] == "disabled"


def test_timeline_watchdog_runner_params_single_flight_and_retry(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 10, 0, tzinfo=TZ)
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day))
    plans = {
        "first": {"entities_pending": ["openai", "nvidia"],
                  "entities_failed": [], "planned_calls": 2, "events_today": 0},
        "retry": {"entities_pending": ["nvidia"], "entities_failed": ["nvidia"],
                  "planned_calls": 1, "events_today": 2},
        "done": {"entities_pending": [], "entities_failed": [],
                 "planned_calls": 0, "events_today": 4},
    }
    state = {"name": "first"}
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: plans[state["name"]])
    calls: list[dict] = []
    finished = threading.Event()

    def fake_run_timeline(*args, **kwargs):
        calls.append({
            "args": args, "kwargs": kwargs,
            "thread": threading.current_thread().name,
            "daemon": threading.current_thread().daemon,
        })
        finished.set()
        return {"status": "succeeded", "counts": {"processed_batches": 2}}

    monkeypatch.setattr(sched.news_timeline, "run_timeline", fake_run_timeline)

    out = sched.run_timeline_watchdog_scheduled(now)
    assert out["run"] is True and out["started"] is True
    assert out["entities"] == ["openai", "nvidia"]
    assert finished.wait(5)
    assert _wait_unlocked(sched._TIMELINE_LOCK)
    call = calls[0]
    # 只把待建主体列表传给 run_timeline；单日 day→day；rebuild=False；retries=1
    assert call["args"] == (DAY, DAY, ["openai", "nvidia"])
    kw = call["kwargs"]
    assert kw["apply"] is True and kw["rebuild"] is False
    assert kw["retries"] == 1 and kw["max_consecutive_failures"] == 3
    assert callable(kw["progress"])
    assert call["thread"] == "news-timeline" and call["daemon"] is True

    # 下一轮只剩 failed 主体 nvidia → 只重试它（已 ok 主体不重建）
    state["name"] = "retry"
    finished.clear()
    out2 = sched.run_timeline_watchdog_scheduled(now)
    assert out2["run"] is True and out2["entities"] == ["nvidia"]
    assert finished.wait(5)
    assert _wait_unlocked(sched._TIMELINE_LOCK)
    assert calls[1]["args"] == (DAY, DAY, ["nvidia"])

    # 已完成 → 不调用、不新增
    state["name"] = "done"
    out3 = sched.run_timeline_watchdog_scheduled(now)
    assert out3["run"] is False and out3["reason"] == "done"
    assert len(calls) == 2

    # 单飞：锁被占用（构建中）→ timeline_running，不调用、不阻塞
    assert sched._TIMELINE_LOCK.acquire(blocking=False)
    try:
        state["name"] = "first"
        out4 = sched.run_timeline_watchdog_scheduled(now)
        assert out4["run"] is False and out4["reason"] == "timeline_running"
    finally:
        sched._TIMELINE_LOCK.release()
    assert len(calls) == 2


def test_catch_up_triggers_timeline_watchdog_when_pending(mocked):
    monkeypatch = mocked
    now = datetime(2026, 12, 11, 10, 30, tzinfo=TZ)
    order: list[str] = []
    monkeypatch.setattr(sched, "catch_up_decision",
                        lambda *a, **k: {"run": False, "reason": "recent_sync"})
    monkeypatch.setattr(sched, "run_summary_watchdog_scheduled",
                        lambda *a, **k: order.append("summary_watchdog"))
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day))
    monkeypatch.setattr(sched.news_timeline, "plan_day", lambda day: {
        "entities_pending": ["openai", "anthropic"], "entities_failed": [],
        "planned_calls": 2, "events_today": 0})
    finished = threading.Event()
    calls: list[dict] = []

    def fake_run_timeline(*args, **kwargs):
        order.append("timeline_build")
        calls.append({"args": args, "kwargs": kwargs})
        finished.set()
        return {"status": "succeeded", "counts": {"processed_batches": 2}}

    monkeypatch.setattr(sched.news_timeline, "run_timeline", fake_run_timeline)
    sched.catch_up(now)
    assert order[0] == "summary_watchdog"
    assert finished.wait(5)
    assert _wait_unlocked(sched._TIMELINE_LOCK)
    assert order == ["summary_watchdog", "timeline_build"]
    assert calls[0]["args"] == (DAY, DAY, ["openai", "anthropic"])
    assert calls[0]["kwargs"]["rebuild"] is False
    assert calls[0]["kwargs"]["retries"] == 1
    assert calls[0]["kwargs"]["apply"] is True


def test_catch_up_timeline_watchdog_skips_outside_window_done_or_no_summary(
        mocked):
    monkeypatch = mocked
    calls: list = []
    monkeypatch.setattr(sched, "catch_up_decision",
                        lambda *a, **k: {"run": False, "reason": "recent_sync"})
    monkeypatch.setattr(sched, "run_summary_watchdog_scheduled",
                        lambda *a, **k: None)
    monkeypatch.setattr(
        sched.news_timeline, "run_timeline",
        lambda *a, **k: calls.append((a, k)) or {"status": "succeeded"})
    monkeypatch.setattr(sched.news_brief, "get_summary",
                        lambda day: _llm_summary_row(day))
    pending_plan = {"entities_pending": ["openai"], "entities_failed": [],
                    "planned_calls": 1, "events_today": 0}
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: pending_plan)

    # 21:00 后：不自动运行
    sched.catch_up(datetime(2026, 12, 11, 21, 5, tzinfo=TZ))
    assert calls == [] and not sched._TIMELINE_LOCK.locked()
    # 09:00 前：不运行
    sched.catch_up(datetime(2026, 12, 11, 8, 30, tzinfo=TZ))
    assert calls == [] and not sched._TIMELINE_LOCK.locked()
    # 窗口内但已完成：不运行
    monkeypatch.setattr(sched.news_timeline, "plan_day", lambda day: {
        "entities_pending": [], "entities_failed": [],
        "planned_calls": 0, "events_today": 3})
    sched.catch_up(datetime(2026, 12, 11, 10, 30, tzinfo=TZ))
    assert calls == [] and not sched._TIMELINE_LOCK.locked()
    # 窗口内但当日总结未就绪：不运行
    monkeypatch.setattr(sched.news_timeline, "plan_day",
                        lambda day: pending_plan)
    monkeypatch.setattr(sched.news_brief, "get_summary", lambda day: None)
    sched.catch_up(datetime(2026, 12, 11, 10, 30, tzinfo=TZ))
    assert calls == [] and not sched._TIMELINE_LOCK.locked()


def test_scheduler_status_includes_timeline_fields(mocked):
    monkeypatch = mocked
    monkeypatch.setattr(sched.news_timeline, "is_running", lambda: True)
    status = sched.scheduler_status(datetime(2026, 12, 10, 12, 1, tzinfo=TZ))
    assert status["timeline_running"] is True
    assert status["timeline_watchdog_next_run"].startswith(
        "2026-12-10T12:10")
    assert "timeline_watchdog_next_run" in sched.next_run_times(
        datetime(2026, 12, 10, 12, 1, tzinfo=TZ))
