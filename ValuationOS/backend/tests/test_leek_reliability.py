# -*- coding: utf-8 -*-
"""韭菜数据采集可靠性：指数回退/新鲜度、涨停台账只写可验值、覆盖率、来源标注、单次重试。"""
from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from app.services.leek import fetch, pipeline
from app.services.leek import scheduler

TZ = ZoneInfo("Asia/Shanghai")
AS_OF = "2026-12-09"

TRADING_DAYS = [
    "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18",
    "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25",
    "2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02",
    "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09",
]

THROTTLE = SimpleNamespace(wait=lambda host: None)


@pytest.fixture(autouse=True)
def _clear_retry_state():
    scheduler.reset_retry_state()
    yield
    scheduler.reset_retry_state()


@pytest.fixture(autouse=True)
def _offline_snapshot_day(monkeypatch):
    """固定“今天”≠AS_OF：腾讯快照分支不触发（测试永不触网）。"""
    monkeypatch.setattr(fetch, "_today_iso", lambda: "2026-12-11")
    return "2026-12-11"


def _index_df(end: str = AS_OF, with_amount: bool = True) -> pd.DataFrame:
    dates = ["2026-12-07", "2026-12-08"]
    if end == AS_OF:
        dates.append(AS_OF)
    data = {
        "date": dates,
        "open": [100.0] * len(dates),
        "close": [101.0 + i for i in range(len(dates))],
        "high": [102.0] * len(dates),
        "low": [99.0] * len(dates),
        "volume": [1000.0] * len(dates),
    }
    if with_amount:
        data["amount"] = [10.0] * len(dates)
    return pd.DataFrame(data)


def _patch_index_sources(monkeypatch, *, em, tx, sina) -> dict:
    calls = {"em": 0, "tx": 0, "sina": 0}
    originals = {"index_zh_daily_em": em, "index_zh_daily_tx": tx, "index_zh_daily_sina": sina}
    src_of = {
        "index_zh_daily_em": "em",
        "index_zh_daily_tx": "tx",
        "index_zh_daily_sina": "sina",
    }

    def fake_attr(*names):
        name = names[0]
        if name not in originals:
            raise AttributeError(name)

        def wrapper(**kwargs):
            calls[src_of[name]] += 1
            return originals[name](**kwargs)

        return wrapper

    monkeypatch.setattr(fetch, "_ak_attr", fake_attr)
    monkeypatch.setattr(fetch, "with_retry", lambda fn, attempts=3, base_delay=5.0: fn())
    return calls


def test_tx_daily_primary_em_never_called(monkeypatch):
    """腾讯日K 有当日 amount → 主源；东财指数移出主链（TX 成功时完全不触达 EM）。"""
    def em(**_kw):
        raise AssertionError("TX 已满足当日数据，不应触达东财指数")

    def tx(**_kw):
        return _index_df(AS_OF, with_amount=True)

    def sina(**_kw):
        return _index_df(AS_OF, with_amount=False)

    calls = _patch_index_sources(monkeypatch, em=em, tx=tx, sina=sina)
    degraded: list[dict] = []
    meta: dict = {}
    idx, sources = fetch.fetch_indices(AS_OF, THROTTLE, degraded, meta_out=meta)

    assert calls["em"] == 0  # EM 移出主链：TX 成功即不触达
    assert calls["sina"] == len(fetch.INDEX_SYMBOLS)  # 新浪仅用于收盘校验
    for name in fetch.INDEX_SYMBOLS:
        assert sources[name] == "tx"
        assert idx[name][-1]["date"] == AS_OF
        assert idx[name][-1]["amount"] == 10.0
        assert meta[name]["snapshot"] is False
        # 双源 close 校验：TX 101.0 vs 新浪 101.0 → 通过
        assert meta[name]["validation"]["ok"] is True
    assert not any("不得冒充当天" in d["reason"] for d in degraded)


def test_em_index_last_resort_trips_only_index_breaker(monkeypatch):
    """TX/新浪均失败时才尝试东财；EM 限流 → 指数域熔断（池/新闻使用独立 breaker）。"""
    def em(**_kw):
        raise RuntimeError("Push2RateLimitError 限流")

    def tx(**_kw):
        raise RuntimeError("tx down")

    def sina(**_kw):
        raise RuntimeError("sina down")

    calls = _patch_index_sources(monkeypatch, em=em, tx=tx, sina=sina)
    breaker = fetch.EmCircuitBreaker()
    degraded: list[dict] = []
    idx, sources = fetch.fetch_indices(AS_OF, THROTTLE, degraded, breaker=breaker)

    assert calls["em"] >= 1  # 第一个指数触发熔断后不再逐个重试
    assert breaker.tripped is True
    for name in fetch.INDEX_SYMBOLS:
        assert sources[name] == "none"
        assert idx[name] == []
    assert any("所有指数源均不可用" in d["reason"] for d in degraded)
    # 新的池域/快讯域 breaker 不继承指数域熔断
    assert fetch.EmCircuitBreaker().allow() is True


def test_all_sources_without_as_of_marks_missing_and_neutral(monkeypatch):
    def em(**_kw):
        raise RuntimeError("EM down")

    def tx(**_kw):
        return _index_df("2026-12-08", with_amount=True)

    def sina(**_kw):
        return _index_df("2026-12-08", with_amount=False)

    _patch_index_sources(monkeypatch, em=em, tx=tx, sina=sina)
    degraded: list[dict] = []
    idx, sources = fetch.fetch_indices(AS_OF, THROTTLE, degraded)

    for name in fetch.INDEX_SYMBOLS:
        assert sources[name] == "tx"  # 同为陈旧数据时优先带成交额的腾讯
        assert idx[name][-1]["date"] == "2026-12-08"
        assert any(d.get("dataset") == f"idx.{name}" and "不得冒充当天" in d["reason"]
                   for d in degraded)

    bundle = {
        "raw": {
            "idx": idx,
            "breadth": {"up": 1000, "down": 4000, "stat_date": AS_OF},
            "zt": {"tc": 20, "pool": []},
            "zb": {"tc": 10, "pool": []},
            "dt_tc": 3,
            "zt_hist": [[d, 10] for d in TRADING_DAYS],
            "boards": [],
        },
        "etfs": {"510300": {"rows": []}},
        "boards_extra": {"SINA-X": {"name": "X", "pct": 1.0}},
        "meta": {
            "as_of": AS_OF,
            "sources": {f"idx.{n}": s for n, s in sources.items()},
        },
    }
    scores, deg = pipeline.compute_scores(bundle)
    assert scores["market_heat"].score == 50 and scores["market_heat"].degraded
    assert scores["discussion"].score == 50 and scores["discussion"].degraded
    assert any("指数数据未更新" in msg for msg in deg)

    quality = fetch.assess_bundle_quality(bundle)
    assert quality["index_as_of"]["ok"] is False
    assert quality["amount"]["ok"] is False
    assert quality["critical_ok"] is False
    assert pipeline.final_status(deg, quality) == "degraded"
    # 正常路径不应因“降级”之外的数据完整而被判 succeeded
    assert pipeline.final_status([], {"critical_ok": True}) == "succeeded"
    assert pipeline.final_status([], {"critical_ok": False}) == "degraded"


def _fresh_idx() -> dict:
    rows = [
        {"date": "2026-12-08", "close": 100.0, "amount": 5000.0, "pct": 1.0},
        {"date": AS_OF, "close": 101.0, "amount": 6000.0, "pct": 2.0},
    ]
    return {name: [dict(r) for r in rows] for name in fetch.INDEX_SYMBOLS}


def test_zt_hist_failure_never_writes_zero_and_repairs_1208(tmp_path, monkeypatch):
    ledger_path = tmp_path / "zt_counts.json"
    initial = {
        "2026-11-12": 0, "2026-11-13": 0, "2026-11-16": 0, "2026-11-17": 0,
        "2026-11-18": 0, "2026-11-19": 23, "2026-11-20": 28, "2026-11-23": 146,
        "2026-11-24": 55, "2026-11-25": 51,
    }
    ledger_path.write_text(json.dumps(initial), encoding="utf-8")
    monkeypatch.setattr(fetch, "ZT_LEDGER", ledger_path)
    monkeypatch.setattr(fetch.trade_cal, "recent_trading_days",
                        lambda n, ref=None: TRADING_DAYS)

    def fake_pool(date=None):
        if date == "20261208":
            return pd.DataFrame({"代码": [f"{i:06d}" for i in range(108)]})
        if date in ("20261112", "20261113", "20261116", "20261117", "20261118"):
            return pd.DataFrame()  # 超保留期返回空：不可确认为 0
        raise RuntimeError("network")

    monkeypatch.setattr("akshare.stock_zt_pool_em", fake_pool)

    degraded: list[dict] = []
    values, coverage = fetch.build_zt_hist(AS_OF, 53, THROTTLE, degraded)
    by_date = dict(values)

    assert by_date["2026-12-08"] == 108  # 机会式修复
    assert by_date["2026-11-12"] is None  # 空池→missing，不写 0
    assert by_date["2026-11-26"] is None  # 抓取失败→missing
    assert by_date[AS_OF] == 53
    assert coverage["repaired"] == 1
    assert coverage["valid"] == 7  # 5 个旧有效值 + 12-08 + 12-09
    assert coverage["valid"] < coverage["min_required"]

    on_disk = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert on_disk["2026-12-08"] == 108
    assert on_disk["2026-11-26"] is None
    assert on_disk["2026-11-12"] is None
    assert 0 not in on_disk.values()
    assert any(p.name.startswith("zt_counts.json.bak-") for p in tmp_path.iterdir())
    assert any("覆盖率" in d["reason"] or "低于" in d["reason"] for d in degraded)


def test_money_effect_degraded_when_hist_coverage_insufficient():
    hist = [[d, 10] for d in TRADING_DAYS[:7]] + [[d, None] for d in TRADING_DAYS[7:]]
    bundle = {
        "raw": {
            "idx": _fresh_idx(),
            "breadth": {"up": 3000, "down": 2000, "stat_date": AS_OF},
            "zt": {"tc": 53, "pool": [{"lbc": 3}]},
            "zb": {"tc": 21, "pool": []},
            "dt_tc": 7,
            "zt_hist": hist,
        },
        "meta": {"as_of": AS_OF},
    }
    scores, degraded = pipeline.compute_scores(bundle)
    me = scores["money_effect"]
    assert me.degraded is True
    assert "覆盖率" in me.note
    assert me.inputs["zt_mean20"] == 10.0  # 只用 7 个有效值，None 不参与
    # 市场热度/讨论热度使用当天成交额，不再固定 50
    assert scores["market_heat"].score != 50
    assert scores["discussion"].score != 50


def test_golden_replay_semantics_unchanged():
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "leek" / "2026-10-29" / "raw.json"
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    bundle = {
        "raw": raw,
        "meta": {"as_of": "2026-10-29", "mode": "replay"},
        "etfs": {}, "boards_extra": {}, "stocks_key": {},
    }
    scores, _ = pipeline.compute_scores(bundle)
    # 2026-10-29 黄金口径不得因可靠性改造而变化
    assert scores["market_heat"].score == 42
    assert scores["money_effect"].score == 30
    assert scores["discussion"].score == 52
    assert scores["fear_greed"].score == 66


def test_quality_sources_and_coverage_fields():
    bundle = {
        "raw": {
            "idx": _fresh_idx(),
            "breadth": {"up": 3000, "down": 2000, "stat_date": AS_OF},
            "zt": {"tc": 53, "pool": []},
            "zb": {"tc": 21, "pool": []},
            "dt_tc": 7,
            "zt_hist": [[d, 10] for d in TRADING_DAYS],
        },
        "etfs": {"510300": {"rows": [{"date": AS_OF, "close": 4.0, "amount": 100.0, "pct": 1.0}]}},
        "boards_extra": {"SINA-X": {}},
        "meta": {
            "as_of": AS_OF,
            "sources": {f"idx.{n}": "tx" for n in fetch.INDEX_SYMBOLS},
        },
    }
    q = fetch.assess_bundle_quality(bundle)
    assert q["index_as_of"]["ok"] is True
    assert q["amount"]["ok"] is True
    assert q["breadth"]["ok"] is True
    assert q["dt"]["ok"] is True
    assert q["etfs"]["ok"] is True and q["etfs"]["as_of_rows"] == 1
    assert q["zt_hist_coverage"]["valid"] == 20
    assert q["critical_ok"] is True
    assert q["missing"] == []
    assert all(v["source"] == "tx" for v in q["index_as_of"]["per_index"].values())


def test_retry_scheduled_into_next_tier(monkeypatch):
    calls: list[float] = []
    monkeypatch.setattr(scheduler, "_retry_runs", lambda day: [])
    monkeypatch.setattr(scheduler, "_already_done", lambda day: False)
    summary = {"date": AS_OF, "mode": "live", "quality": {"critical_ok": False},
               "status": "degraded"}
    now = datetime(2026, 12, 9, 15, 11, tzinfo=TZ)
    schedule = lambda delay, fn: calls.append(delay)  # noqa: E731

    # 15:11 → 下一档 15:35（24 分钟），同进程重复调用不重复排程
    assert scheduler.maybe_schedule_retry(summary, now=now, schedule=schedule) is True
    assert scheduler.maybe_schedule_retry(summary, now=now, schedule=schedule) is False
    assert calls == [24 * 60]
    st = scheduler._derive_retry_state(now)
    assert st["pending"] is True and st["source"] == "timer"
    scheduler.reset_retry_state()

    # 关键数据齐全 / 回放 / 非当日 / 周末 均不安排
    ok = {"date": AS_OF, "mode": "live", "quality": {"critical_ok": True}, "status": "succeeded"}
    assert scheduler.maybe_schedule_retry(ok, now=now, schedule=schedule) is False
    replay = {"date": AS_OF, "mode": "replay", "quality": {"critical_ok": False},
              "status": "degraded"}
    assert scheduler.maybe_schedule_retry(replay, now=now, schedule=schedule) is False
    yesterday = {"date": "2026-12-08", "mode": "live",
                 "quality": {"critical_ok": False}, "status": "degraded"}
    assert scheduler.maybe_schedule_retry(yesterday, now=now, schedule=schedule) is False
    weekend = {"date": "2026-12-12", "mode": "live", "quality": {"critical_ok": False},
               "status": "degraded"}
    assert scheduler.maybe_schedule_retry(
        weekend, now=datetime(2026, 12, 12, 10, 0, tzinfo=TZ), schedule=schedule) is False

    # 18:30 后窗口关闭 → 不再安排
    assert scheduler.maybe_schedule_retry(
        summary, now=datetime(2026, 12, 9, 18, 31, tzinfo=TZ), schedule=schedule) is False

    # 三档均尝试过但质量未达标 → 不再安排
    monkeypatch.setattr(scheduler, "_retry_runs",
                        lambda day: [{"trigger": "retry"}] * 3)
    scheduler.reset_retry_state()
    assert scheduler.maybe_schedule_retry(summary, now=now, schedule=schedule) is False


def test_day_detail_api_exposes_quality(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.routers import leek as leek_router

    quality = {"critical_ok": False, "missing": ["两市成交额缺失（市场热度/讨论热度不可用）"]}
    row = {
        "date": AS_OF, "status": "degraded", "scores": "[]", "degraded": "[]",
        "quality": json.dumps(quality, ensure_ascii=False),
        "dir_path": str(tmp_path), "created_at": "2026-12-09T18:00:00",
    }
    monkeypatch.setattr(leek_router, "_records", lambda *a, **k: [row])
    client = TestClient(app)
    resp = client.get(f"/api/leek/days/{AS_OF}")
    assert resp.status_code == 200
    assert resp.json()["quality"] == quality
