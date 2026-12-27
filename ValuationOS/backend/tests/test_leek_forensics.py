# -*- coding: utf-8 -*-
"""韭菜止血（L1/L2/L3）：指数收盘快照兜底/双源校验、push2his/push2ex 熔断隔离、
乐咕涨停跌停兜底与 0 双源确认、占位/伪数据清理、来源一致、12-11 只读探测重建。

全部离线：固定 fixture / mock，不触网、不写 backend/data。
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from app.services.leek import fetch, narrative, narrative_llm, pipeline, render, scoring

AS_OF = "2026-12-11"
PREV = "2026-12-10"
THROTTLE = SimpleNamespace(wait=lambda host: None)
FIXTURE = Path(__file__).parent / "fixtures" / "leek" / "2026-12-11" / "reconstruction.json"


@pytest.fixture(autouse=True)
def _fast_retry(monkeypatch):
    monkeypatch.setattr(fetch, "with_retry",
                        lambda fn, attempts=3, base_delay=5.0: fn())
    # 固定“今天”，让快照分支可离线测试（不依赖真实日期）
    monkeypatch.setattr(fetch, "_today_iso", lambda: AS_OF)


def _index_df(dates, closes=None, amounts=None) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame({
        "date": dates,
        "open": [100.0] * n,
        "close": closes if closes is not None else [100.0] * n,
        "high": [101.0] * n,
        "low": [99.0] * n,
        "volume": [1000.0] * n,
        "amount": amounts if amounts is not None else [10.0] * n,
    })


def _patch_sources(monkeypatch, *, em, tx, sina):
    calls = {"em": 0, "tx": 0, "sina": 0}
    fns = {"index_zh_daily_em": ("em", em),
           "index_zh_daily_tx": ("tx", tx),
           "index_zh_daily_sina": ("sina", sina)}

    def fake_attr(*names):
        name = names[0]
        if name not in fns:
            raise AttributeError(name)
        key, fn = fns[name]

        def wrapper(**kwargs):
            calls[key] += 1
            return fn(**kwargs)

        return wrapper

    monkeypatch.setattr(fetch, "_ak_attr", fake_attr)
    return calls


def _quote(close, amount, *, day=AS_OF, time="16:14:27", pct=-0.65, prev=None):
    return {"date": day, "time": time, "close": close, "prev_close": prev,
            "open": close, "high": close, "low": close,
            "amount": amount, "pct": pct}


def _snapshot_for(closes: dict, amounts: dict, **kw):
    quotes = {name: _quote(closes[name], amounts[name], **kw) for name in fetch.INDEX_SYMBOLS}
    return lambda as_of, throttle: (quotes, [])


# ---------------------------------------------------------------------------
# L1 指数链路：腾讯日K → 腾讯收盘快照 → 新浪校验/兜底 → 东财置后
# ---------------------------------------------------------------------------
def test_snapshot_fills_missing_today_row_and_history_is_merged(monkeypatch):
    """上证日K只有 12-10（16:39 实况），快照补齐当日行；历史保留，标收盘快照。"""
    closes = {"上证指数": 3629.10, "深证成指": 10684.36,
              "创业板指": 2316.96, "科创50": 1347.97}
    amounts = {"上证指数": 851878483470.0, "深证成指": 862334786079.0,
               "创业板指": 388032166343.0, "科创50": 134881270009.0}

    def tx(symbol="", **_kw):
        if symbol == "sh000001":  # 上证日K滞后：最新只有 12-10
            return _index_df(["2026-12-09", PREV])
        return _index_df(["2026-12-09", PREV, AS_OF])

    def sina(**_kw):
        return _index_df(["2026-12-09", PREV, AS_OF],
                         closes=[100.0, 100.0, 100.0], amounts=[None, None, None])

    _patch_sources(monkeypatch, em=lambda **_: (_ for _ in ()).throw(AssertionError("不应触达 EM")),
                   tx=tx, sina=sina)
    degraded: list[dict] = []
    meta: dict = {}
    idx, sources = fetch.fetch_indices(
        AS_OF, THROTTLE, degraded,
        snapshot_fn=_snapshot_for(closes, amounts), meta_out=meta)

    assert sources["上证指数"] == "tx_snapshot"
    row = idx["上证指数"][-1]
    assert row["date"] == AS_OF and row["close"] == 3629.10
    assert row["amount"] == 851878483470.0
    assert row["snapshot"] is True and row["snapshot_time"] == "16:14:27"
    assert len(idx["上证指数"]) == 3  # 12-09/12-10 历史 + 当日快照
    assert meta["上证指数"]["snapshot"] is True
    assert not any("不得冒充当天" in d["reason"] for d in degraded)
    # 其他指数日K已有当日行 → 日K主源（快照仅用于双源校验）
    assert sources["深证成指"] == "tx"
    assert meta["深证成指"]["snapshot"] is False


def test_tx_snapshot_rejects_old_date_and_before_close_time():
    payload = (
        'v_sh000001="1~上证指数~000001~3629.10~3652.71~3616.70~1~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~'
        '0~0~~20261210150000~-23.61~-0.65~3634.02~3604.43~3629.10/1/851878483470~1~85187848~1.15~16.54";'
    )
    quotes, errors = fetch.fetch_tx_snapshot(
        AS_OF, THROTTLE, symbols={"上证指数": "sh000001"},
        http_get=lambda url: payload)
    assert quotes == {}
    assert any("不一致，不得冒充当日" in e["reason"] for e in errors)

    payload2 = payload.replace("20261210150000", "20261211145900")
    quotes2, errors2 = fetch.fetch_tx_snapshot(
        AS_OF, THROTTLE, symbols={"上证指数": "sh000001"},
        http_get=lambda url: payload2)
    assert quotes2 == {}
    assert any("早于 15:00" in e["reason"] for e in errors2)

    payload3 = payload.replace("20261210150000", "20261211161427")
    quotes3, errors3 = fetch.fetch_tx_snapshot(
        AS_OF, THROTTLE, symbols={"上证指数": "sh000001"},
        http_get=lambda url: payload3)
    assert not errors3
    assert quotes3["上证指数"]["close"] == 3629.10
    assert quotes3["上证指数"]["amount"] == 851878483470.0


def test_snapshot_unavailable_falls_back_to_sina_close_only(monkeypatch):
    """快照不可用且日K无当日 → 新浪 close-only 兜底，amount 缺失并降级。"""
    def tx(**_kw):
        return _index_df(["2026-12-09", PREV])

    def sina(**_kw):
        return _index_df(["2026-12-09", PREV, AS_OF],
                         closes=[100.0, 100.0, 101.0], amounts=[None, None, None])

    _patch_sources(monkeypatch, em=lambda **_: (_ for _ in ()).throw(AssertionError("不应触达 EM")),
                   tx=tx, sina=sina)
    degraded: list[dict] = []
    idx, sources = fetch.fetch_indices(
        AS_OF, THROTTLE, degraded, snapshot_fn=lambda as_of, throttle: ({}, []))

    assert sources["上证指数"] == "sina_close_only"
    assert idx["上证指数"][-1]["date"] == AS_OF
    assert idx["上证指数"][-1]["close"] == 101.0
    assert idx["上证指数"][-1]["amount"] is None
    assert any("close-only 兜底" in d["reason"] for d in degraded)


def test_dual_source_mismatch_marks_degraded(monkeypatch):
    def tx(**_kw):
        return _index_df(["2026-12-09", PREV, AS_OF],
                         closes=[100.0, 100.0, 100.0], amounts=[10.0, 10.0, 1000.0])

    def sina(**_kw):
        return _index_df(["2026-12-09", PREV, AS_OF],
                         closes=[100.0, 100.0, 100.0], amounts=[None, None, None])

    closes = {name: (100.0 if name != "上证指数" else 101.5) for name in fetch.INDEX_SYMBOLS}
    amounts = {name: 1002.0 for name in fetch.INDEX_SYMBOLS}
    _patch_sources(monkeypatch, em=lambda **_: (_ for _ in ()).throw(AssertionError("不应触达 EM")),
                   tx=tx, sina=sina)
    degraded: list[dict] = []
    meta: dict = {}
    idx, sources = fetch.fetch_indices(
        AS_OF, THROTTLE, degraded,
        snapshot_fn=_snapshot_for(closes, amounts), meta_out=meta)

    assert sources["上证指数"] == "tx"  # 主源仍为腾讯日K
    assert any("双源校验超差" in d["reason"] for d in degraded)
    assert meta["上证指数"]["validation"]["ok"] is False


# ---------------------------------------------------------------------------
# L2 熔断隔离 + 乐咕涨停/跌停兜底
# ---------------------------------------------------------------------------
def test_pool_breaker_cross_run_cooldown(tmp_path):
    t = {"now": 1000.0}
    path = tmp_path / "pool_cooldown.json"
    b = fetch.PoolBreaker(path, cooldown_s=600, clock=lambda: t["now"])
    assert b.allow() is True
    assert b.failure(RuntimeError("Push2RateLimitError: 限流")) is True
    assert path.exists()

    # 下一次 run（新 breaker）在冷却期内直接跳过，不再触达 push2ex
    b2 = fetch.PoolBreaker(path, cooldown_s=600, clock=lambda: t["now"])
    assert b2.allow() is False
    assert b2.cooldown_hit is True and "冷却" in b2.reason

    # 冷却到期后允许重试；成功调用清除冷却
    t["now"] += 601
    b3 = fetch.PoolBreaker(path, cooldown_s=600, clock=lambda: t["now"])
    assert b3.allow() is True
    b3.success()
    assert not path.exists()


def test_pool_breaker_ordinary_error_does_not_persist(tmp_path):
    path = tmp_path / "pool_cooldown.json"
    b = fetch.PoolBreaker(path, cooldown_s=600, clock=lambda: 0.0)
    assert b.failure(RuntimeError("network timeout")) is False
    assert not path.exists()


def test_merge_limit_counts_legu_fallback_and_dual_confirmation():
    breadth = {"limitup": 61, "real_limitup": 57, "limitdown": 12,
               "real_limitdown": 5, "stat_date": AS_OF}

    # 池不可用 → 乐咕兜底；跌停按乐咕 12
    degraded: list[dict] = []
    zt, dt_tc, dt_unavail, meta = fetch.merge_limit_counts(
        {"tc": 0, "pool": [], "unavailable": True}, None, True, breadth, degraded)
    assert zt["tc"] == 57 and zt["unavailable"] is False
    assert zt["source"] == "legu" and zt["pool"] == []
    assert dt_tc == 12 and dt_unavail is False and meta["dt_source"] == "legu"
    assert any("乐咕" in d["reason"] for d in degraded)

    # 东财 dt 池与乐咕差异 >10% → 仍展示乐咕口径并标 degraded
    degraded2: list[dict] = []
    _, dt2, _, meta2 = fetch.merge_limit_counts(
        {"tc": 57, "pool": [{"lbc": 5}], "source": "em"}, 6, False, breadth, degraded2)
    assert dt2 == 12 and meta2["dt_source"] == "legu"
    assert any("两源差异" in d["reason"] for d in degraded2)

    # 0 双源确认：东财空池 + 乐咕 0 → 确认 0
    degraded3: list[dict] = []
    zt3, dt3, dt3_unavail, _ = fetch.merge_limit_counts(
        {"tc": 0, "pool": [], "source": "em"}, 0, False,
        {"limitup": 0, "real_limitup": 0, "limitdown": 0}, degraded3)
    assert zt3["tc"] == 0 and not zt3.get("unavailable")
    assert dt3 == 0 and dt3_unavail is False
    assert not any("未获双源确认" in d["reason"] for d in degraded3)

    # 单源 0 → 按缺失处理（不写 0）
    degraded4: list[dict] = []
    zt4, _, _, _ = fetch.merge_limit_counts(
        {"tc": 0, "pool": [], "source": "em"}, None, True,
        {"limitup": None, "real_limitup": None, "limitdown": None}, degraded4)
    assert zt4.get("unavailable") is True and zt4.get("tc") is None
    assert any("未获双源确认" in d["reason"] for d in degraded4)


def _collect_env(monkeypatch, tmp_path):
    monkeypatch.setattr(fetch, "POOL_COOLDOWN_FILE", tmp_path / "pool_cooldown.json")
    monkeypatch.setattr(fetch.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(fetch, "load_bundle", lambda as_of: None)
    saved: dict = {}
    monkeypatch.setattr(fetch, "save_bundle",
                        lambda as_of, bundle: saved.update(bundle) or tmp_path)
    legu = {"up": 2837, "down": 2220, "flat": 163, "halt": 4,
            "limitup": 61, "real_limitup": 57, "limitdown": 12,
            "real_limitdown": 5, "stat_date": AS_OF, "as_of_match": True}

    def fake_indices(as_of, throttle, degraded, *, breaker=None, meta_out=None, **kw):
        breaker.failure(RuntimeError("Push2RateLimitError: 指数限流"))  # 模拟 push2his 熔断
        src = {n: "tx" for n in fetch.INDEX_SYMBOLS}
        rows = {n: [{"date": as_of, "close": 100.0, "amount": 1000.0, "pct": 0.1}]
                for n in fetch.INDEX_SYMBOLS}
        return rows, src

    def fake_pools(as_of, throttle, degraded, *, breaker=None):
        assert breaker is not None and breaker.tripped is False  # 池域未被指数失败连坐
        return ({"tc": 0, "pool": [], "unavailable": True},
                {"tc": 0, "pool": [], "unavailable": True}, None, True)

    def fake_news(as_of, throttle, degraded, *, breaker=None, max_items=20):
        assert breaker is not None and breaker.tripped is False  # 快讯域未被连坐
        return [], "none"

    monkeypatch.setattr(fetch, "fetch_indices", fake_indices)
    monkeypatch.setattr(fetch, "fetch_breadth", lambda *a, **k: dict(legu))
    monkeypatch.setattr(fetch, "fetch_pools", fake_pools)
    monkeypatch.setattr(fetch, "fetch_sector_boards_ths",
                        lambda *a, **k: ({}, {"source": "none", "count": 0, "fetched_at": "t"}))
    monkeypatch.setattr(fetch, "fetch_etf_spot", lambda *a, **k: {})
    monkeypatch.setattr(fetch, "build_etfs", lambda *a, **k: {})
    monkeypatch.setattr(fetch, "fetch_news", fake_news)
    monkeypatch.setattr(fetch, "fetch_minute_timeline", lambda *a, **k: None)
    monkeypatch.setattr(fetch, "build_zt_hist",
                        lambda *a, **k: ([[AS_OF, 57]], {"repaired": 0, "backup": None}))
    return saved


def test_collect_isolates_breakers_and_writes_legu_fallback_raw(monkeypatch, tmp_path):
    saved = _collect_env(monkeypatch, tmp_path)
    bundle = fetch.collect(AS_OF, force=True)
    meta = bundle["meta"]
    assert meta["em_breakers"]["index"]["tripped"] is True
    assert meta["em_breakers"]["pool"]["tripped"] is False
    assert meta["em_breakers"]["news"]["tripped"] is False
    assert meta["sources"]["em_index"] == "circuit_open"
    assert meta["sources"]["em_pool"] == "ok"
    assert meta["sources"]["pools"] == "legu_fallback"
    raw = bundle["raw"]
    assert raw["zt"]["tc"] == 57 and raw["zt"]["source"] == "legu"
    assert raw["zt"]["pool"] == [] and raw["zt"].get("unavailable") is not True
    assert raw["dt_tc"] == 12 and raw["dt"]["source"] == "legu"
    assert raw["legu"]["real_zt"] == 57 and raw["legu"]["dt"] == 12
    # 质量：涨停家数已由乐咕补齐，更不得把“涨停池不可用”当关键缺失；炸板仍缺失
    missing = bundle["meta"]["quality"]["missing"]
    assert not any("涨停家数缺失" in m for m in missing)
    assert any("炸板池不可用" in m for m in missing)
    assert saved["raw"]["zt"]["tc"] == 57  # 已落盘


def test_news_breaker_trips_on_em_news_failure_but_cx_still_tried(monkeypatch):
    def boom():
        raise RuntimeError("cls down")

    def em_boom():
        raise RuntimeError("Push2RateLimitError: 限流")

    cx = pd.DataFrame([{"标题": "A股板块异动", "发布时间": "2026-12-11 10:00:00"}])
    monkeypatch.setattr("akshare.stock_news_global_cls", boom)
    monkeypatch.setattr("akshare.stock_news_global_em", em_boom)
    monkeypatch.setattr("akshare.stock_news_main_cx", lambda: cx)
    breaker = fetch.EmCircuitBreaker()
    degraded: list[dict] = []
    news, src = fetch.fetch_news(AS_OF, THROTTLE, degraded, breaker=breaker)
    assert breaker.tripped is True  # 快讯域独立熔断
    assert src == "cx" and news  # 非东财来源仍继续尝试


# ---------------------------------------------------------------------------
# L3 占位/伪数据清理 + 来源动态
# ---------------------------------------------------------------------------
def _offline_bundle(*, boards_source="ths", news_source="cls", with_news=True,
                    zt_unavailable=False, dt_ok=True):
    rows_stale = [
        {"date": "2026-12-09", "close": 100.0, "amount": 5000.0, "pct": -0.65},
        {"date": PREV, "close": 101.0, "amount": 5100.0, "pct": -0.65},
    ]
    idx = {name: [dict(r) for r in rows_stale] for name in fetch.INDEX_SYMBOLS}
    boards = {}
    if boards_source == "ths":
        boards = {"THS-旅游及酒店": {"name": "旅游及酒店", "pct": 1.72, "main": 12.3,
                                   "amt": 63.0, "up": 20, "down": 14,
                                   "lead": "西安饮食", "lead_pct": 10.06},
                  "THS-银行": {"name": "银行", "pct": 0.8, "main": 5.1, "amt": 210.0,
                             "up": 20, "down": 5, "lead": "工商银行", "lead_pct": 1.2}}
    elif boards_source == "sina":
        boards = {"SINA-X": {"name": "陶瓷行业", "pct": 0.5, "main": None,
                             "amt": 100.0, "up": None, "down": None,
                             "lead": None, "lead_pct": None}}
    news = ([{"title": "央行公开市场操作", "time": "10:00", "source": "财联社"}]
            if with_news else [])
    return {
        "raw": {
            "idx": idx,
            "breadth": {"up": None, "down": None, "stat_date": None},
            "zt": ({"tc": None, "pool": [], "unavailable": True} if zt_unavailable
                   else {"tc": 57, "pool": [{"lbc": 5}], "source": "em"}),
            "zb": {"tc": 0, "pool": [], "unavailable": True},
            "dt_tc": None if not dt_ok else None,
            "dt": {"tc": None, "unavailable": True},
            "zt_hist": [],
            "boards": [],
        },
        "etfs": {},
        "stocks_key": {},
        "boards_extra": boards,
        "etf_spot": {},
        "news": news,
        "timeline": None,
        "meta": {
            "as_of": AS_OF,
            "mode": "live",
            "sources": {"boards": boards_source, "news": news_source,
                        **{f"idx.{n}": "tx" for n in fetch.INDEX_SYMBOLS}},
            "boards": {"source": boards_source, "count": len(boards), "fetched_at": "t"},
            "degraded": [],
        },
    }


def test_narrative_rejects_stale_index_pct_and_uses_placeholders():
    bundle = _offline_bundle(zt_unavailable=True, with_news=False, news_source="none")
    scores, _ = pipeline.compute_scores(bundle, risk_override=(-1.0, 0.0))
    report = narrative.build_report(bundle, scores)
    html = render.render_html(report)

    # 指数未更新：不得在导语/矛盾/标题里出现旧日 -0.65%
    hero_txt = json.dumps(report["hero"], ensure_ascii=False)
    assert "未更新" in hero_txt
    assert "-0.65%" not in hero_txt
    assert "-0.65%" not in json.dumps(report["conflicts"], ensure_ascii=False)
    assert "-0.65%" not in json.dumps(report["scenarios"], ensure_ascii=False)
    # 缺失占位：—（缺），不得把缺失写成 0
    text = json.dumps(report, ensure_ascii=False, default=str)
    assert "—（缺）" in text
    assert "跌停 0" not in text
    assert "涨停 0 家" not in text
    # 伪讨论度分数与固定断症不得出现
    assert "讨论度" not in html
    assert "热度位次" in html  # 有板块时 TOP10 仍展示位次
    assert "断症：" not in html
    assert "L1+L2" not in html
    assert "样本不足" in html
    # 来源行：无快讯时不得署名财联社
    meta_line = report["hero"]["meta_lines"][1]
    assert "快讯：—（缺）" in meta_line
    assert "财联社" not in report["footer_source"]


def test_source_line_matches_actual_sources(monkeypatch):
    bundle = _offline_bundle(boards_source="sina", news_source="none", with_news=False)
    scores, _ = pipeline.compute_scores(bundle, risk_override=(-1.0, 0.0))
    report = narrative.build_report(bundle, scores)
    meta_line = report["hero"]["meta_lines"][1]
    assert "新浪49行业" in meta_line and "同花顺" not in meta_line
    assert "财联社" not in meta_line and "财联社" not in report["footer_source"]
    assert "快讯：—（缺）" in report["footer_source"]

    bundle2 = _offline_bundle(boards_source="ths", news_source="cls", with_news=True)
    scores2, _ = pipeline.compute_scores(bundle2, risk_override=(-1.0, 0.0))
    report2 = narrative.build_report(bundle2, scores2)
    meta2 = report2["hero"]["meta_lines"][1]
    assert "同花顺90行业" in meta2 and "财联社快讯" in meta2
    assert "腾讯日K" in meta2

    # 快照来源显式展示，且指数行标“收盘快照”
    snap_bundle = _offline_bundle()
    snap_bundle["raw"]["idx"]["上证指数"][-1] = {
        "date": AS_OF, "close": 3629.10, "amount": 851878483470.0,
        "pct": -0.65, "snapshot": True, "snapshot_time": "16:14:27"}
    snap_bundle["meta"]["sources"]["idx.上证指数"] = "tx_snapshot"
    scores3, _ = pipeline.compute_scores(snap_bundle, risk_override=(-1.0, 0.0))
    report3 = narrative.build_report(snap_bundle, scores3)
    assert "腾讯收盘快照" in report3["hero"]["meta_lines"][1]
    assert any("收盘快照" in b["text"] for b in report3["hero"]["badges"])


def test_verify_next_skips_fake_baselines_when_data_missing():
    bundle = _offline_bundle(zt_unavailable=True, with_news=False, news_source="none",
                             boards_source="none")
    scores, _ = pipeline.compute_scores(bundle, risk_override=(-1.0, 0.0))
    verify_next = narrative.build_verify_next(bundle, scores)
    # 无涨跌家数/涨停/当日成交额/板块 → 不生成任何验证点，不写 50%/50 家伪基准
    assert verify_next["items"] == []
    text = json.dumps(verify_next, ensure_ascii=False)
    assert "≥50" not in text and "基准默认" not in text


def test_llm_facts_exclude_stale_index_pct():
    bundle = _offline_bundle(zt_unavailable=True, with_news=False, news_source="none")
    scores, _ = pipeline.compute_scores(bundle, risk_override=(-1.0, 0.0))
    report = narrative.build_report(bundle, scores)
    facts = narrative_llm.build_facts(bundle, scores, report)
    sh = facts["indices"]["上证指数"]
    assert sh.get("stale") is True and "pct" not in sh and "close" not in sh
    assert "-0.65" not in json.dumps(facts, ensure_ascii=False)


def test_quality_marks_snapshot_and_missing_amount():
    idx = {n: [{"date": AS_OF, "close": 100.0, "amount": 1.0,
                "snapshot": True, "snapshot_time": "16:14:27"}] for n in fetch.INDEX_SYMBOLS}
    bundle = {"raw": {"idx": idx}, "meta": {"as_of": AS_OF,
                                            "sources": {f"idx.{n}": "tx_snapshot" for n in idx}}}
    q = fetch.assess_bundle_quality(bundle)
    assert q["index_as_of"]["ok"] is True
    assert q["amount"]["ok"] is True
    for per in q["index_as_of"]["per_index"].values():
        assert per["snapshot"] is True
        assert per["source"] == "tx_snapshot"

    idx2 = {n: [{"date": AS_OF, "close": 100.0, "amount": None,
                 "snapshot": True}] for n in fetch.INDEX_SYMBOLS}
    q2 = fetch.assess_bundle_quality(
        {"raw": {"idx": idx2}, "meta": {"as_of": AS_OF,
                                        "sources": {f"idx.{n}": "sina_close_only" for n in idx2}}})
    assert q2["index_as_of"]["ok"] is True
    assert q2["amount"]["ok"] is False
    assert any("成交额" in m for m in q2["missing"])


# ---------------------------------------------------------------------------
# 12-11 只读探测重建：PM 证据目标 67/60/60/68/15（评分为现有口径）
# ---------------------------------------------------------------------------
def _reconstruction_bundle() -> dict:
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    idx = {}
    for name in fetch.INDEX_SYMBOLS:
        idx[name] = []
    for d, combined in fx["amount_series"]:
        for name in ("上证指数", "深证成指"):
            idx[name].append({"date": d, "close": 100.0,
                              "amount": combined / 2, "pct": 0.1})
    for name in fetch.INDEX_SYMBOLS:
        idx[name].append({"date": AS_OF, "close": fx["today_close"][name],
                          "amount": fx["today_amount"][name], "pct": 0.0,
                          "snapshot": True, "snapshot_time": fx["snapshot_time"]})
    ledger = fx["zt_hist_ledger_valid"]
    hist_dates = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]
    zt_hist = [[d, None] for d in hist_dates] + [[d, ledger[d]] for d in sorted(ledger)]
    zt_hist.append([AS_OF, fx["em_pools"]["zt_count"]])
    zt_pool = [{"lbc": fx["em_pools"]["max_board"]}] + [{"lbc": 1}] * (fx["em_pools"]["zt_count"] - 1)
    etf_spot = {}
    for code, pct in zip(("512000", "512480", "512660", "512400"),
                         fx["etf_group_pct"]["attack"]):
        etf_spot[code] = {"name": code, "pct": pct}
    for code, pct in zip(("512800", "512690", "159611", "510880"),
                         fx["etf_group_pct"]["defense"]):
        etf_spot[code] = {"name": code, "pct": pct}
    breadth = dict(fx["breadth"])
    return {
        "raw": {
            "idx": idx,
            "breadth": breadth,
            "zt": {"tc": fx["em_pools"]["zt_count"], "pool": zt_pool, "source": "em"},
            "zb": {"tc": fx["em_pools"]["zb_count"], "pool": [],
                   "unavailable": True},  # 炸板池不可得（PM 试算口径）
            "dt_tc": breadth["limitdown"],
            "dt": {"tc": breadth["limitdown"], "unavailable": False, "source": "legu"},
            "zt_hist": zt_hist,
            "boards": [],
        },
        "etfs": {},
        "stocks_key": {},
        "boards_extra": {},
        "etf_spot": etf_spot,
        "news": [],
        "timeline": None,
        "meta": {"as_of": AS_OF, "mode": "live", "degraded": []},
    }


def test_12011_reconstruction_matches_pm_evidence_target():
    bundle = _reconstruction_bundle()
    scores, degraded = pipeline.compute_scores(bundle)
    got = [scores[k].score for k in ("market_heat", "money_effect", "discussion",
                                     "fear_greed", "risk_appetite")]
    assert got == [67, 60, 60, 68, 15]
    assert scores["fear_greed"].degraded is True  # 炸板池缺失 → 降级口径
    assert "炸板池缺失" in scores["fear_greed"].note
    # 徽标量能差必须是金额（亿元），不得把百分比当亿元展示
    report = narrative.build_report(bundle, scores)
    assert any("较昨放469亿" in b["text"] for b in report["hero"]["badges"])

    # 透明记录：若炸板池可用（同次只读探测 zbgc=15），按封板率口径为 87，不降级。
    # 实际分数随源可用性变化，本测试不把 68 当成“必须发生”的线上结果。
    assert scoring.fear_greed(57, 15, 5).score == 87
