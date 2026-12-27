# -*- coding: utf-8 -*-
"""数据正确性闸门：breadth 日期不一致不打分、跌停不可得显示—、ETF 当日缺失、EM 熔断、
15:10/重试持久化/启动补跑（degraded 不算完成）、PNG 非致命。全部 mock，不触网。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app import db as app_db
from app.services.leek import calendar as trade_cal
from app.services.leek import fetch, narrative, pipeline, render, runlog
from app.services.leek import scheduler as sched

TZ = ZoneInfo("Asia/Shanghai")
AS_OF = "2026-12-09"
PREV = "2026-12-08"
THROTTLE = SimpleNamespace(wait=lambda host: None)


def _trading_days(end: str = AS_OF, n: int = 25) -> list[str]:
    d = date.fromisoformat(end)
    out: list[str] = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return sorted(out)


DAYS = _trading_days()


def _bundle(*, breadth: dict | None = None, dt_ok: bool = True,
            etf_today: bool = True) -> dict:
    rows = [{"date": d, "close": 100.0 + i, "amount": 5000.0 + i, "pct": 0.5}
            for i, d in enumerate(DAYS)]
    idx = {name: [dict(r) for r in rows] for name in fetch.INDEX_SYMBOLS}
    etf_rows = [{"date": PREV, "close": 1.0, "amount": 100.0, "pct": 0.1}]
    if etf_today:
        etf_rows.append({"date": AS_OF, "close": 1.0, "amount": 110.0, "pct": 0.2})
    etfs = {code: {"name": code, "rows": [dict(r) for r in etf_rows]}
            for code in fetch.ETF_MAIN}
    return {
        "raw": {
            "idx": idx,
            "breadth": breadth if breadth is not None else {
                "up": 3000, "down": 2000, "stat_date": AS_OF, "limitdown": 3},
            "zt": {"tc": 50, "pool": [{"lbc": 3}]},
            "zb": {"tc": 10, "pool": []},
            "dt_tc": 5 if dt_ok else None,
            "dt": {"tc": 5 if dt_ok else None, "unavailable": not dt_ok},
            "zt_hist": [[d, 20] for d in DAYS[-20:]],
            "boards": [],
        },
        "etfs": etfs,
        "stocks_key": {},
        "boards_extra": {"SINA-X": {"name": "X", "pct": 1.0, "amt": 100.0}},
        "etf_spot": {},
        "meta": {"as_of": AS_OF, "mode": "live", "degraded": []},
    }


@pytest.fixture(autouse=True)
def _offline_snapshot_day(monkeypatch):
    """固定“今天”≠AS_OF：腾讯快照分支不触发（测试永不触网）。"""
    monkeypatch.setattr(fetch, "_today_iso", lambda: "2026-12-11")
    return "2026-12-11"


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    sched.reset_retry_state()
    yield app_db
    sched.reset_retry_state()


# ---------- 1. breadth 日期闸门 ----------
def test_breadth_stat_date_mismatch_not_used_for_scoring(monkeypatch):
    monkeypatch.setattr(trade_cal, "prev_trading_day",
                        lambda d: date.fromisoformat(PREV))
    bundle = _bundle(breadth={"up": 500, "down": 4500, "stat_date": PREV,
                              "limitdown": 3})
    scores, degraded = pipeline.compute_scores(bundle, risk_override=(1.0, 0.0))
    # 昨日 breadth 不得参与打分：市场热度只按成交额口径（up_ratio=None）且降级
    assert scores["market_heat"].inputs["up_ratio"] is None
    assert scores["market_heat"].degraded is True
    assert scores["money_effect"].degraded is True and scores["money_effect"].score == 50
    assert any("统计日" in msg for msg in degraded)

    report = narrative.build_report(bundle, scores)
    assert report["thermos"][1]["score"] is None
    assert "/—/" in report["hero"]["lead_html"]
    assert 'aria-label="赚钱效应缺失"' in render.render_html(report)
    text = " ".join(b["text"] for b in report["hero"]["badges"]) + report["hero"]["lead_html"]
    assert f"涨跌家数统计日 {PREV}" in text
    assert "500 涨" not in text  # 不把昨日家数写成今日事实

    q = fetch.assess_bundle_quality(bundle)
    assert q["breadth"]["mismatch"] is True and q["breadth"]["ok"] is False
    assert any("统计日期不一致" in m for m in q["missing"])


def test_breadth_fixture_without_stat_date_unchanged():
    """旧 bundle 无 stat_date：行为不变（黄金回放已由 test_leek_reliability 覆盖）。"""
    bundle = _bundle(breadth={"up": 3000, "down": 2000})
    scores, degraded = pipeline.compute_scores(bundle, risk_override=(1.0, 0.0))
    assert scores["market_heat"].inputs["up_ratio"] is not None
    assert scores["money_effect"].score != 50


# ---------- 2. 跌停池不可得 ----------
def test_dt_unavailable_shows_dash_not_zero(monkeypatch):
    monkeypatch.setattr(trade_cal, "prev_trading_day",
                        lambda d: date.fromisoformat(PREV))
    bundle = _bundle(dt_ok=False)
    scores, _ = pipeline.compute_scores(bundle, risk_override=(1.0, 0.0))
    report = narrative.build_report(bundle, scores)
    text = json.dumps(report, ensure_ascii=False, default=str)
    assert "跌停 —（缺）" in text
    assert "跌停 0" not in text

    q = fetch.assess_bundle_quality(bundle)
    assert q["dt"]["ok"] is False
    assert any("跌停" in m and "—（缺）" in m for m in q["missing"])


# ---------- 3. ETF 新鲜度 ----------
def test_etf_requires_as_of_row():
    stale = _bundle(etf_today=False)
    q = fetch.assess_bundle_quality(stale)
    assert q["etfs"]["ok"] is False
    assert q["etfs"]["as_of_rows"] == 0
    assert q["critical_ok"] is False
    assert any("ETF 当日行缺失" in m for m in q["missing"])

    fresh = _bundle(etf_today=True)
    q2 = fetch.assess_bundle_quality(fresh)
    assert q2["etfs"]["ok"] is True and q2["etfs"]["as_of_rows"] == len(fetch.ETF_MAIN)


def test_risk_appetite_falls_back_to_neutral_when_etf_spot_missing():
    bundle = _bundle(etf_today=False)
    bundle["etf_spot"] = {}
    a, d, src = fetch.risk_appetite_group_pct(bundle)
    assert a is None and d is None
    assert "—（缺）" in src  # 由 pipeline 降级为中性 50（评分口径不变）


# ---------- 4. EM 熔断 ----------
def _index_df(end: str = AS_OF) -> pd.DataFrame:
    dates = ["2026-12-07", PREV, end] if end == AS_OF else ["2026-12-07", PREV]
    return pd.DataFrame({
        "date": dates,
        "open": [100.0] * len(dates),
        "close": [101.0 + i for i in range(len(dates))],
        "high": [102.0] * len(dates),
        "low": [99.0] * len(dates),
        "volume": [1000.0] * len(dates),
        "amount": [10.0] * len(dates),
    })


def test_index_em_circuit_does_not_skip_pools_with_separate_breaker(monkeypatch):
    """push2his（指数）失败不得连坐 push2ex（池）：域间 breaker 隔离。"""
    class Push2RateLimitError(Exception):
        pass

    def em(**_kw):
        raise Push2RateLimitError("push2 rate limit")

    def boom(**_kw):
        raise RuntimeError("source down")

    calls = {"em": 0}

    def fake_attr(*names):
        name = names[0]
        if name == "index_zh_daily_em":
            def wrap_em(**kw):
                calls["em"] += 1
                return em(**kw)
            return wrap_em
        if name in ("index_zh_daily_tx", "index_zh_daily_sina"):
            return boom
        raise AttributeError(name)

    monkeypatch.setattr(fetch, "_ak_attr", fake_attr)
    monkeypatch.setattr(fetch, "with_retry", lambda fn, attempts=3, base_delay=5.0: fn())

    idx_breaker = fetch.EmCircuitBreaker()
    degraded: list[dict] = []
    idx, sources = fetch.fetch_indices(AS_OF, THROTTLE, degraded, breaker=idx_breaker)
    assert calls["em"] == 1  # 指数域限流后本 run 不再尝试指数 EM
    assert idx_breaker.tripped is True
    for name in fetch.INDEX_SYMBOLS:
        assert sources[name] == "none"

    # 池域使用独立 breaker：即使指数域已熔断，池仍照常抓取
    pool_df = pd.DataFrame({"代码": ["600001", "300002"], "名称": ["甲", "乙"],
                            "连板数": [2, 1]})
    monkeypatch.setattr("akshare.stock_zt_pool_em", lambda date=None: pool_df)
    monkeypatch.setattr("akshare.stock_zt_pool_zbgc_em", lambda date=None: pd.DataFrame({"代码": ["600003"]}))
    monkeypatch.setattr("akshare.stock_zt_pool_dtgc_em", lambda date=None: pd.DataFrame({"代码": ["600004"]}))
    pool_breaker = fetch.EmCircuitBreaker()  # 池域独立 breaker（collect 中由 PoolBreaker 承担）
    zt, zb, dt_tc, dt_unavailable = fetch.fetch_pools(
        AS_OF, THROTTLE, degraded, breaker=pool_breaker)
    assert zt.get("unavailable") is not True and zt["tc"] == 2
    assert zb["tc"] == 1
    assert dt_tc == 1 and dt_unavailable is False
    assert pool_breaker.tripped is False

    # 反证：若把指数域 breaker 误用于池（旧耦合），才会跳过
    degraded2: list[dict] = []
    zt2, _, dt2, dt2_unavail = fetch.fetch_pools(
        AS_OF, THROTTLE, degraded2, breaker=idx_breaker)
    assert zt2.get("unavailable") is True
    assert dt2 is None and dt2_unavail is True
    assert any("熔断" in d["reason"] for d in degraded2)

    # 每次 run 重置：新 breaker 不继承上次熔断状态
    assert fetch.EmCircuitBreaker().allow() is True


# ---------- 5. 启动补跑 / 重试持久化 ----------
def test_catch_up_decision_degraded_is_not_done(tmp_db, monkeypatch):
    monkeypatch.setattr(sched.trade_cal, "last_trading_day",
                        lambda d=None: date(2026, 12, 9))
    now = datetime(2026, 12, 9, 16, 0, tzinfo=TZ)

    # 无任何记录 → 补跑
    d = sched.catch_up_decision(now)
    assert d["run"] is True and d["reason"] == "missing_or_degraded"

    # degraded 不算完成 → 仍补跑（关键验收：不把 degraded 当已完成）
    with app_db.connect() as conn:
        conn.execute(
            "INSERT INTO leek_days(date,status,scores,dir_path,degraded,quality,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (AS_OF, "degraded", "[]", "", "[]", None, "2026-12-09T15:15:00"),
        )
    assert sched._already_done(AS_OF) is False
    assert sched.catch_up_decision(now)["run"] is True

    # succeeded → 不再补跑
    with app_db.connect() as conn:
        conn.execute("UPDATE leek_days SET status='succeeded' WHERE date=?", (AS_OF,))
    assert sched._already_done(AS_OF) is True
    d2 = sched.catch_up_decision(now)
    assert d2["run"] is False and d2["reason"] == "already_succeeded"

    # 15:05 前不补跑（新主跑时点）
    d3 = sched.catch_up_decision(datetime(2026, 12, 9, 15, 4, tzinfo=TZ))
    assert d3["run"] is False and d3["reason"] == "before_cutoff"


def test_retry_persisted_in_db_up_to_three_tiers(tmp_db, monkeypatch):
    monkeypatch.setattr(sched.trade_cal, "last_trading_day",
                        lambda d=None: date(2026, 12, 9))
    monkeypatch.setattr(sched.trade_cal, "is_trading_day", lambda d: True)
    now = datetime(2026, 12, 9, 15, 11, tzinfo=TZ)
    summary = {"date": AS_OF, "mode": "live", "status": "degraded",
               "quality": {"critical_ok": False}}
    calls: list[float] = []
    schedule = lambda delay, fn: calls.append(delay)  # noqa: E731

    # 主跑 degraded → 安排下一档 15:35（15:11 → 24 分钟）
    assert sched.maybe_schedule_retry(summary, now=now, schedule=schedule) is True
    assert calls == [24 * 60]
    sched.reset_retry_state()  # 模拟进程重启：内存定时器丢失（DB 计数仍生效）

    # 15:35 首档到点、无 retry 记录 → 执行第 1 档
    d = sched.retry_decision(datetime(2026, 12, 9, 15, 35, tzinfo=TZ))
    assert d["run"] is True and d["slot"] == 1
    rid = runlog.start_run(AS_OF, "retry")
    runlog.finish_run(rid, "degraded")

    # 16:00 第二档未到 → 不再跑（首档已尝试，不能重复消耗档位）
    d = sched.retry_decision(datetime(2026, 12, 9, 16, 0, tzinfo=TZ))
    assert d["run"] is False and d["reason"] == "retry_slots_exhausted"

    # 16:35 第二档 → 第 2 档；17:35 第三档 → 第 3 档
    assert sched.retry_decision(
        datetime(2026, 12, 9, 16, 35, tzinfo=TZ))["slot"] == 2
    rid = runlog.start_run(AS_OF, "retry")
    runlog.finish_run(rid, "degraded")
    assert sched.retry_decision(
        datetime(2026, 12, 9, 17, 35, tzinfo=TZ))["slot"] == 3
    rid = runlog.start_run(AS_OF, "retry")
    runlog.finish_run(rid, "degraded")

    # 三档用尽 → 18:00 不再跑；18:30 后窗口关闭
    assert sched.retry_decision(
        datetime(2026, 12, 9, 18, 0, tzinfo=TZ))["run"] is False
    assert sched.retry_decision(
        datetime(2026, 12, 9, 18, 31, tzinfo=TZ))["reason"] == "window_closed"


def test_retry_stops_when_succeeded(tmp_db, monkeypatch):
    monkeypatch.setattr(sched.trade_cal, "last_trading_day",
                        lambda d=None: date(2026, 12, 9))
    monkeypatch.setattr(sched.trade_cal, "is_trading_day", lambda d: True)
    with app_db.connect() as conn:
        conn.execute(
            "INSERT INTO leek_days(date,status,scores,dir_path,degraded,quality,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (AS_OF, "succeeded", "[]", "", "[]", None, "2026-12-09T15:20:00"),
        )
    d = sched.retry_decision(datetime(2026, 12, 9, 16, 35, tzinfo=TZ))
    assert d["run"] is False and d["reason"] == "succeeded"


def test_retry_pending_derived_from_degraded_auto_run(tmp_db, monkeypatch):
    monkeypatch.setattr(sched.trade_cal, "last_trading_day",
                        lambda d=None: date(2026, 12, 9))
    rid = runlog.start_run(AS_OF, "auto")
    runlog.finish_run(rid, "degraded")
    st = sched._derive_retry_state(datetime(2026, 12, 9, 15, 12, tzinfo=TZ))
    assert st["pending"] is True
    assert st["source"] == "db"
    assert st["retry_at"].startswith("2026-12-09T15:35")

    # 15:35 首档到点仍未尝试 → 重启后按 DB 推导为待执行
    st2 = sched._derive_retry_state(datetime(2026, 12, 9, 15, 40, tzinfo=TZ))
    assert st2["pending"] is True
    assert st2["source"] == "db_overdue"

    # 18:30 后窗口关闭
    st3 = sched._derive_retry_state(datetime(2026, 12, 9, 18, 31, tzinfo=TZ))
    assert st3["pending"] is False
    assert st3["source"] == "closed"


# ---------- 6. PNG 非致命（render 层） ----------
def test_render_report_png_failure_keeps_html(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "render_html",
                        lambda report: "<html><body>中文测试</body></html>")

    def fail_png(*_a, **_k):
        raise RuntimeError("chrome missing")

    monkeypatch.setattr(render, "render_png", fail_png)
    res = render.render_report({"date_cn": "12月9号"}, tmp_path)
    assert res["png"] is None
    assert "chrome missing" in res["png_error"]
    assert Path(res["html"]).exists()
    assert (tmp_path / "_字数.txt").exists()
