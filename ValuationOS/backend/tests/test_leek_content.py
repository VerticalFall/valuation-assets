# -*- coding: utf-8 -*-
"""A2 内容补齐：分钟时间轴、行业资金双栏、验证点对答案、代表个股、L1-L5 估算标识、
LLM 透明化、字数预算与黄金回归。全部 mock，不联网。
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from app import db as app_db
from app.services.leek import fetch, narrative, narrative_llm, pipeline, render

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
SCORE_KEYS = ("market_heat", "money_effect", "discussion", "fear_greed", "risk_appetite")


def _boards() -> dict:
    boards = {
        "THS-旅游及酒店": {"name": "旅游及酒店", "pct": 1.72, "main": 12.3, "amt": 63.0,
                       "up": 20, "down": 14, "lead": "西安饮食", "lead_pct": 10.06},
        "THS-半导体及元件": {"name": "半导体及元件", "pct": -1.2, "main": -35.4, "amt": 480.0,
                        "up": 10, "down": 40, "lead": "某半导体", "lead_pct": 10.0},
        "THS-银行": {"name": "银行", "pct": 0.8, "main": 5.1, "amt": 210.0,
                   "up": 20, "down": 5, "lead": "工商银行", "lead_pct": 1.2},
        "THS-电机": {"name": "电机", "pct": 1.66, "main": -0.46, "amt": 48.68,
                   "up": 18, "down": 8, "lead": "迪贝电气", "lead_pct": 10.0},
    }
    for i in range(6):
        boards[f"THS-测试{i}"] = {
            "name": f"测试板块{i}", "pct": 0.9 - i * 0.3,
            "main": (-1) ** i * (3 + i), "amt": 100 + i,
            "up": 10, "down": 10, "lead": f"样例股{i}", "lead_pct": 3.0,
        }
    return boards


def _news() -> list[dict]:
    return [
        {"title": f"财联社12月9日电，央行公开市场操作与A股ETF资金动向受关注，板块轮动加快（示例{i}）",
         "time": f"{9 + i // 2:02d}:{10 + i % 6 * 7:02d}", "source": "财联社"}
        for i in range(10)
    ]


def _timeline() -> dict:
    return {
        "title": "尾盘节奏还原 · 5分钟K线关键时点",
        "note": ("尾盘30分钟（14:30–15:00）成交占全天：300ETF 18.3%、上证 15.1%。"
                 "来源：新浪 5分钟K线（指数/ETF 收盘口径）。"),
        "source": "sina:stock_zh_a_hist_min_sina",
        "rows": [
            {"time": t, "market": "沪 +0.25% / 深 +0.10%",
             "etf": "300ETF +0.15% · 累计120亿", "read": "窄幅拉锯",
             "highlight": t >= "14:30"}
            for t in fetch.TIMELINE_POINTS
        ],
        "tail30": {"etf_pct": 18.3, "index_pct": 15.1},
        "close_pct": {},
    }


def _bundle(*, with_boards: bool = True, with_content: bool = True) -> dict:
    rows = [{"date": d, "close": 100.0 + i, "amount": 5000.0 + i * 10, "pct": 0.3}
            for i, d in enumerate(DAYS)]
    idx = {name: [dict(r) for r in rows] for name in fetch.INDEX_SYMBOLS}
    zt_pool = [
        {"c": "600001", "m": 1, "n": "西安饮食", "p": 12.0, "zdp": 10.06,
         "amount": 2.3e9, "lbc": 2, "hybk": "旅游酒店"},
        {"c": "601002", "m": 1, "n": "中国中免", "p": 80.0, "zdp": 9.99,
         "amount": 5.1e9, "lbc": 1, "hybk": "旅游酒店"},
        {"c": "002003", "m": 0, "n": "某半导体", "p": 30.0, "zdp": 10.0,
         "amount": 1.2e9, "lbc": 1, "hybk": "半导体"},
    ]
    etfs = {
        code: {"name": code, "rows": [
            {"date": PREV, "close": 1.0, "amount": 100.0, "pct": 0.1},
            {"date": AS_OF, "close": 1.0, "amount": 110.0, "pct": 0.2},
        ]}
        for code in fetch.ETF_MAIN
    }
    etf_spot = {
        "512000": {"name": "券商ETF", "price": 1.0, "pct": 1.0, "amount": 1e8},
        "512480": {"name": "半导体ETF", "price": 1.0, "pct": 1.5, "amount": 1e8},
        "512660": {"name": "军工ETF", "price": 1.0, "pct": 0.8, "amount": 1e8},
        "512400": {"name": "有色ETF", "price": 1.0, "pct": 1.2, "amount": 1e8},
        "512800": {"name": "银行ETF", "price": 1.0, "pct": 0.5, "amount": 1e8},
        "512690": {"name": "酒ETF", "price": 1.0, "pct": 0.1, "amount": 1e8},
        "159611": {"name": "电力ETF", "price": 1.0, "pct": 0.2, "amount": 1e8},
        "510880": {"name": "红利ETF", "price": 1.0, "pct": 0.3, "amount": 1e8},
    }
    boards = _boards() if with_boards else {}
    return {
        "raw": {
            "idx": idx,
            "breadth": {"up": 3000, "down": 2000, "stat_date": AS_OF, "limitdown": 3},
            "zt": {"tc": 53, "pool": zt_pool},
            "zb": {"tc": 21, "pool": []},
            "dt_tc": 7,
            "dt": {"tc": 7, "unavailable": False},
            "zt_hist": [[d, 20] for d in DAYS[-20:]],
            "boards": [],
        },
        "etfs": etfs,
        "stocks_key": {},
        "boards_extra": boards,
        "etf_spot": etf_spot,
        "news": _news() if with_content else [],
        "timeline": _timeline() if with_content else None,
        "meta": {
            "as_of": AS_OF,
            "mode": "live",
            "sources": {
                "boards": "ths" if with_boards else "none",
                "news": "cls" if with_content else "none",
            },
            "boards": {"source": "ths" if with_boards else "none",
                       "count": len(boards), "fetched_at": "2026-12-09T17:00:00"},
            "degraded": [],
        },
    }


def _scores(bundle: dict):
    scores, degraded = pipeline.compute_scores(bundle, risk_override=(1.0, 0.0))
    return scores, degraded


# ---------- 尾盘时间轴 ----------
def _minute_df() -> pd.DataFrame:
    rows = [{"day": "2026-12-08 15:00:00", "open": 100.0, "high": 100.0,
             "low": 100.0, "close": 100.0, "volume": 1, "amount": 10.0}]
    closes = {"09:35": 101.0, "10:00": 101.5, "10:30": 102.0, "11:30": 102.5,
              "13:05": 103.0, "14:00": 103.5, "14:30": 104.0, "15:00": 105.0}
    for t, c in closes.items():
        amount = 30.0 if t in ("14:30", "15:00") else 10.0
        rows.append({"day": f"2026-12-09 {t}:00", "open": c, "high": c,
                     "low": c, "close": c, "volume": 1, "amount": amount})
    return pd.DataFrame(rows)


def test_minute_timeline_has_at_least_six_points_and_tail_ratio(monkeypatch):
    monkeypatch.setattr("akshare.stock_zh_a_hist_min_sina",
                        lambda symbol=None, period="5", adjust="": _minute_df())
    monkeypatch.setattr(fetch, "with_retry",
                        lambda fn, attempts=3, base_delay=5.0: fn())
    degraded: list[dict] = []
    timeline = fetch.fetch_minute_timeline(AS_OF, THROTTLE, degraded)

    assert timeline is not None
    assert len(timeline["rows"]) >= 6
    assert [r["time"] for r in timeline["rows"]] == fetch.TIMELINE_POINTS
    assert timeline["tail30"]["etf_pct"] == pytest.approx(50.0)
    assert timeline["tail30"]["index_pct"] == pytest.approx(50.0)
    last = timeline["rows"][-1]
    assert "+5.00%" in last["market"]
    assert "300ETF +5.00%" in last["etf"]
    assert "尾盘30分钟" in timeline["note"]
    assert not degraded


def test_minute_timeline_failure_returns_none_with_degraded(monkeypatch):
    def boom(symbol=None, period="5", adjust=""):
        raise RuntimeError("sina minute down")

    monkeypatch.setattr("akshare.stock_zh_a_hist_min_sina", boom)
    monkeypatch.setattr(fetch, "with_retry",
                        lambda fn, attempts=3, base_delay=5.0: fn())
    degraded: list[dict] = []
    timeline = fetch.fetch_minute_timeline(AS_OF, THROTTLE, degraded)
    assert timeline is None
    assert any(d["dataset"] == "timeline" for d in degraded)


def test_minute_timeline_too_few_points_returns_none(monkeypatch):
    df = pd.DataFrame([
        {"day": "2026-12-08 15:00:00", "close": 100.0, "amount": 10.0},
        {"day": "2026-12-09 09:35:00", "close": 101.0, "amount": 10.0},
        {"day": "2026-12-09 15:00:00", "close": 102.0, "amount": 10.0},
    ])
    monkeypatch.setattr("akshare.stock_zh_a_hist_min_sina",
                        lambda symbol=None, period="5", adjust="": df)
    monkeypatch.setattr(fetch, "with_retry",
                        lambda fn, attempts=3, base_delay=5.0: fn())
    degraded: list[dict] = []
    assert fetch.fetch_minute_timeline(AS_OF, THROTTLE, degraded) is None
    assert any("关键时点" in d["reason"] for d in degraded)


# ---------- 主力资金双栏 ----------
def test_funds_top5_inflow_outflow_with_industry_scope_note():
    bundle = _bundle()
    funds = narrative.build_funds(bundle)
    assert funds is not None
    assert len(funds["inflow"]) == 5
    assert len(funds["outflow"]) == 5
    inflow_vals = [float(r["val"].split("净流入 ")[1].split("亿")[0]) for r in funds["inflow"]]
    outflow_vals = [float(r["val"].split("净流入 ")[1].split("亿")[0]) for r in funds["outflow"]]
    assert inflow_vals == sorted(inflow_vals, reverse=True)
    assert outflow_vals == sorted(outflow_vals)
    assert all(v > 0 for v in inflow_vals)
    assert all(v < 0 for v in outflow_vals)
    assert "行业口径" in funds["note_html"]
    assert "不是个股/国家队" in funds["note_html"]
    # 领涨股进入资金行
    assert any("领涨" in r["val"] for r in funds["inflow"] + funds["outflow"])


def test_funds_none_without_net_inflow_data():
    bundle = _bundle(with_boards=False)
    assert narrative.build_funds(bundle) is None
    bundle2 = _bundle()
    for b in bundle2["boards_extra"].values():
        b["main"] = None
    assert narrative.build_funds(bundle2) is None


# ---------- 验证点对答案 ----------
def test_verify_next_has_three_computable_items():
    bundle = _bundle()
    scores, _ = _scores(bundle)
    vn = narrative.build_verify_next(bundle, scores)
    assert vn["date"] == AS_OF
    assert [it["key"] for it in vn["items"]] == ["up_ratio", "zt_count", "top_board"]
    assert vn["items"][0]["threshold"] == 60          # 3000/(3000+2000)
    assert vn["items"][1]["threshold"] == 53
    assert vn["items"][2]["name"] == "旅游及酒店"


def test_verify_answers_prev_with_pass_partial_and_fail():
    bundle = _bundle()
    prev_report = {"verify_next": {"date": PREV, "items": [
        {"key": "up_ratio", "q": "上涨占比≥63%", "threshold": 63},   # 60% → 部分
        {"key": "zt_count", "q": "涨停家数≥40家", "threshold": 40},  # 53 → ✓
        {"key": "top_board", "q": "最强板块电机仍居前10", "name": "电机"},  # 第2 → ✓
    ]}}
    verify = narrative.build_verify(bundle, prev_report)
    assert verify["label"].startswith("昨日三问 · 对答案")
    assert len(verify["rows"]) == 3
    assert [r["verdict"] for r in verify["rows"]] == ["部分", "✓", "✓"]
    assert all(len(r["q"]) <= 30 and len(r["a"]) <= 30 for r in verify["rows"])

    prev_fail = {"verify_next": {"date": PREV, "items": [
        {"key": "up_ratio", "q": "上涨占比≥70%", "threshold": 70},   # 60 → ✗
        {"key": "zt_count", "q": "涨停家数≥99家", "threshold": 99},  # 53 → ✗
        {"key": "top_board", "q": "最强板块银行仍居前10", "name": "银行"},
    ]}}
    verify2 = narrative.build_verify(bundle, prev_fail)
    assert [r["verdict"] for r in verify2["rows"]] == ["✗", "✗", "✓"]
    # 打脸必须写一句原因
    assert "打脸与缺口归因" in verify2["note_html"]
    assert "低于预判" in verify2["note_html"]


def test_verify_unavailable_data_marks_dash_not_fabricated():
    bundle = _bundle(with_boards=False)
    bundle["raw"]["breadth"] = {"up": 500, "down": 4500, "stat_date": PREV}
    bundle["raw"]["zt"]["unavailable"] = True
    prev_report = {"verify_next": {"date": PREV, "items": [
        {"key": "up_ratio", "q": "上涨占比≥60%", "threshold": 60},
        {"key": "zt_count", "q": "涨停家数≥40家", "threshold": 40},
        {"key": "top_board", "q": "最强板块银行仍居前10", "name": "银行"},
    ]}}
    verify = narrative.build_verify(bundle, prev_report)
    assert [r["verdict"] for r in verify["rows"]] == ["—", "—", "—"]
    assert "数据不足以" in verify["note_html"]


def test_verify_without_prev_explains_unable_to_answer():
    bundle = _bundle()
    verify = narrative.build_verify(bundle, None)
    assert verify["rows"] == []
    assert "无法对答案" in verify["note_html"]

    no_points = narrative.build_verify(bundle, {"disc": []})
    assert no_points["rows"] == []
    assert "未生成可计算验证点" in no_points["note_html"]


# ---------- 代表个股 ----------
def test_representative_stocks_in_top10_and_deep_cards():
    bundle = _bundle()
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    top1 = report["top10"][0]
    assert top1["stk"] and "西安饮食" in top1["stk"]
    assert "中国中免" in top1["stk"]  # 涨停池按板块匹配（成交额前 2）
    deep1 = report["deeps"][0]
    assert any(row[0] == "个股" and "西安饮食" in row[1] for row in deep1["rows"])
    # 无≥15样本：不输出 L1-L5 百分比/断症，只显示样本不足
    assert deep1["lv"] is None and deep1["lv_est"] is False
    assert "样本不足" in deep1["ding"]
    assert report["lv_estimated"] is False
    assert "样本不足" in report["lv_estimate_note"]


# ---------- 模板：三块内容 + 样本不足徽标 + 消息面 ----------
def test_rendered_html_contains_new_sections_and_estimate_badge():
    bundle = _bundle()
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    html = render.render_html(report)
    assert "尾盘节奏还原" in html
    assert "尾盘30分钟" in html
    assert "资金流入方向（行业口径）" in html
    assert "行业口径，不是个股/国家队" in html
    assert "消息面速览" in html
    assert "财联社" in html
    assert "est-badge" in html
    assert "样本不足" in html
    # 禁词：不输出伪讨论度分数与固定断症模板
    assert "讨论度" not in html
    assert "断症：" not in html
    assert "L1+L2" not in html
    assert "代表：" in html


# ---------- 字数预算与黄金回归 ----------
def _word_fixture_report() -> dict:
    bundle = _bundle()
    scores, _ = _scores(bundle)
    prev_report = {"verify_next": {"date": PREV, "items": [
        {"key": "up_ratio", "q": "上涨占比≥60%", "threshold": 60},
        {"key": "zt_count", "q": "涨停家数≥53家", "threshold": 53},
        {"key": "top_board", "q": "最强板块旅游及酒店仍居前10", "name": "旅游及酒店"},
    ]}}
    return narrative.build_report(bundle, scores, prev_report=prev_report)


def test_visible_cjk_within_budget():
    report = _word_fixture_report()
    html = render.render_html(report)
    cjk = render.count_cjk(html)
    assert 2800 <= cjk <= 4500, f"可见中文字符 {cjk} 不在 2800–4500 预算内"


def test_golden_replay_scores_unchanged():
    fixture = Path(__file__).parent / "fixtures" / "leek" / "2026-10-29" / "raw.json"
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    bundle = {"raw": raw, "meta": {"as_of": "2026-10-29", "mode": "replay"},
              "etfs": {}, "boards_extra": {}, "stocks_key": {}}
    scores, _ = pipeline.compute_scores(bundle, risk_override=(-2.3, -0.4))
    assert [scores[k].score for k in SCORE_KEYS] == [42, 30, 52, 66, 14]


# ---------- LLM 透明化 ----------
def test_llm_facts_include_board_leads_but_not_news_numbers():
    bundle = _bundle()
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    facts = narrative_llm.build_facts(bundle, scores, report)
    assert facts["top_boards"]
    assert facts["top_boards"][0]["lead"] == "西安饮食"
    assert facts["top_boards"][0]["main_yi"] is not None
    # 新闻标题只作为独立上下文，不混入事实数字集合
    facts_text = json.dumps(facts, ensure_ascii=False)
    assert "央行公开市场操作" not in facts_text


def test_llm_news_titles_passed_separately_to_prompt(monkeypatch):
    captured: dict = {}

    def fake_cli(prompt, timeout=0):
        captured["prompt"] = prompt
        raise RuntimeError("cli boom")

    monkeypatch.setattr(narrative_llm, "run_claude_p", fake_cli)
    bundle = _bundle()
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    merged, info = narrative_llm.enrich(report, bundle, scores)
    assert info["used"] is False and "cli boom" in info["error"]
    assert "【当日快讯标题" in captured["prompt"]
    assert "央行公开市场操作" in captured["prompt"]


def test_llm_numeric_whitelist_unchanged(monkeypatch):
    bundle = _bundle()
    scores, _ = _scores(bundle)
    report = narrative.build_report(bundle, scores)
    original_lead = report["hero"]["lead_html"]

    # 12345 只出现在新闻标题/不存在于 facts/draft → 必须被拒
    bad = json.dumps({
        "title_phrase": "测试", "h1_html": "测试", "lead_html": "涨停12345家，A股异动",
        "top10_title": "测试", "top10_desc": "测试",
    }, ensure_ascii=False)
    monkeypatch.setattr(narrative_llm, "run_claude_p", lambda p, timeout=0: bad)
    merged, info = narrative_llm.enrich(report, bundle, scores)
    assert info["used"] is True
    assert merged["hero"]["lead_html"] == original_lead  # 数字未过白名单 → 回退
    assert "lead_html" not in (info.get("applied") or [])

    # 53 是 facts 中的涨停家数 → 允许
    good = json.dumps({
        "title_phrase": "测试", "h1_html": "测试", "lead_html": "涨停53家，A股异动",
        "top10_title": "测试", "top10_desc": "测试",
    }, ensure_ascii=False)
    monkeypatch.setattr(narrative_llm, "run_claude_p", lambda p, timeout=0: good)
    merged2, info2 = narrative_llm.enrich(report, bundle, scores)
    assert "53" in merged2["hero"]["lead_html"]
    assert "lead_html" in info2["applied"]


# ---------- LLM 状态持久化（pipeline） ----------
@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    yield app_db


def _run_env(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline.trade_cal, "is_trading_day", lambda d: True)
    monkeypatch.setattr(pipeline.trade_cal, "prev_trading_day",
                        lambda d: date.fromisoformat(PREV))
    monkeypatch.setattr(pipeline, "archive_dir",
                        lambda as_of: tmp_path / f"{as_of}-全天")
    monkeypatch.setattr(pipeline, "get_settings",
                        lambda: SimpleNamespace(leek_llm_enabled=True, leek_llm_timeout_s=5))

    def fake_render(report, out_dir: Path):
        out_dir.mkdir(parents=True, exist_ok=True)
        html = out_dir / "fake.html"
        html.write_text("<html>fake</html>", encoding="utf-8")
        return {"html": str(html), "png": None, "png_size": None,
                "png_error": None, "cjk": 10}

    monkeypatch.setattr(pipeline.render, "render_report", fake_render)

    bundle = _bundle()

    def fake_collect(as_of, *, replay=False, force=False, progress=None):
        return json.loads(json.dumps(bundle))

    monkeypatch.setattr(fetch, "collect", fake_collect)
    return tmp_path / f"{AS_OF}-全天"


def test_pipeline_persists_llm_success_and_archives_new_files(tmp_db, tmp_path, monkeypatch):
    archive = _run_env(monkeypatch, tmp_path)

    def fake_enrich(report, bundle, scores, timeout=0):
        report = json.loads(json.dumps(report))
        report["hero"]["lead_html"] = "<b>一句话看懂：</b>LLM 改写示例"
        return report, {"used": True, "applied": ["lead_html"]}

    monkeypatch.setattr(narrative_llm, "enrich", fake_enrich)
    summary = pipeline.run_leek(AS_OF, replay=False, trigger="manual")

    meta = json.loads((archive / "_data" / "meta.json").read_text(encoding="utf-8"))
    assert meta["llm"]["used"] is True
    assert meta["llm"]["applied"] == ["lead_html"]
    assert meta["quality"]["llm"]["used"] is True

    with app_db.connect() as conn:
        row = conn.execute("SELECT quality FROM leek_days WHERE date=?", (AS_OF,)).fetchone()
    quality = json.loads(row["quality"])
    assert quality["llm"] == {"used": True, "applied": ["lead_html"], "error": None}

    narrative_json = json.loads((archive / "_data" / "narrative.json").read_text(encoding="utf-8"))
    assert any("LLM 改写" in line for line in narrative_json["disc"])
    assert narrative_json["verify_next"]["items"]
    for name in ("news.json", "timeline.json", "funds.json", "verify.json"):
        assert (archive / "_data" / name).exists(), name
    assert summary["status"] == "succeeded"


def test_pipeline_persists_llm_failure_and_fallback_visible(tmp_db, tmp_path, monkeypatch):
    archive = _run_env(monkeypatch, tmp_path)
    monkeypatch.setattr(narrative_llm, "enrich",
                        lambda report, bundle, scores, timeout=0:
                        (report, {"used": False, "error": "TimeoutError: cli timeout"}))
    pipeline.run_leek(AS_OF, replay=False, trigger="manual")

    meta = json.loads((archive / "_data" / "meta.json").read_text(encoding="utf-8"))
    assert meta["llm"]["used"] is False
    assert "cli timeout" in meta["llm"]["error"]
    assert meta["quality"]["llm"]["used"] is False
    narrative_json = json.loads((archive / "_data" / "narrative.json").read_text(encoding="utf-8"))
    assert any("LLM 失败回退规则稿" in line for line in narrative_json["disc"])
