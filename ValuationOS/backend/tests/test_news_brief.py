# -*- coding: utf-8 -*-
"""每日情报总结：结构/封顶/降级/禁用词/失败不覆盖/不影响健康（离线）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import app.db as db
from app.services import news_brief as brief
from app.services import news_scheduler as sched
from app.services import news_store as store
from app.services.news_trendradar_api import PLATFORMS as TR_PLATFORMS

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 11, 15, 41, 0, tzinfo=TZ)
DAY = "2026-12-11"


def _section_items(prefix: str, source: str, n: int = 4) -> list[dict]:
    return [{
        "title": f"{prefix}标题{i}",
        "what": f"{prefix}发生了什么{i}",
        "why": f"{prefix}说明{i}",
        "source": source,
    } for i in range(1, n + 1)]


def _json_brief(ai=None, world=None) -> str:
    ai = _section_items("AI ", "AI Hot") if ai is None else ai
    world = (_section_items("世界", "TrendRadar·华尔街见闻")
             if world is None else world)
    return json.dumps({"ai_companies": ai, "world": world},
                      ensure_ascii=False)


GOOD_DATA = {"ai_companies": _section_items("AI ", "AI Hot"),
             "world": _section_items("世界", "TrendRadar·华尔街见闻")}
GOOD_LLM = json.dumps(GOOD_DATA, ensure_ascii=False)
# 无 TrendRadar 输入时：world 输出空数组（渲染为“输入未覆盖”）
GOOD_LLM_NO_WORLD = _json_brief(world=[])
# 无 AI Hot 公司条目时：ai_companies 输出空数组
GOOD_LLM_NO_AI = _json_brief(ai=[])


def _content_part(body: str) -> str:
    """总结正文（不含系统追加的数据口径段）。"""
    return body.split("\n## 数据口径（自动）")[0]


def _numbered(body: str, heading: str) -> list[str]:
    """取出某板块下的编号行。"""
    section = body.split(f"## {heading}", 1)[1]
    section = section.split("\n## ", 1)[0]
    return [line for line in section.splitlines()
            if re.match(r"^\d+\. ", line)]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "brief.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    # 模型预检默认为通过；需要验证预检失败的用例显式传入 preflight=...
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": True, "code": "ok", "message": "ok",
                         "provider_id": "test"})
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path, news=news_dir)


def _seed_aihot(day: str = DAY, n: int = 5, prefix: str = "AI 条目"):
    items = [{"section": "行业动态", "title": f"{prefix}{i}",
              "summary": f"摘要{i}", "platform": "来源",
              "rank": None, "published_time": None}
             for i in range(n)]
    store.upsert_digest(
        "aihot", day, title=f"AI HOT 日报 · {day}", body_md=f"# AI\n",
        item_count=n, parse_status="ok", upstream_status="api_ok",
        is_adapter=True, items=items)


def _seed_tr(day: str = DAY, complete: bool = True,
             extra_items: list[dict] | None = None,
             fetched_at: str | None = None, force: bool = False):
    """默认 11 平台各 5 条（完整快照）；complete=False 仅 3 个平台（partial）。

    标题带“宏观政策/市场”关键词以通过世界/宏观预筛；非世界平台
    （微博/抖音/知乎等）会被预筛排除，但仍计入快照平台完整性。
    """
    platforms = [(p["name"], 5) for p in TR_PLATFORMS]
    if not complete:
        platforms = platforms[:3]
    items = []
    for platform, n in platforms:
        for i in range(n):
            items.append({
                "section": platform,
                "title": f"{platform}宏观政策与市场热点{i}",
                "summary": None, "url": f"https://example.com/{platform}/{i}",
                "platform": platform, "rank": i + 1, "published_time": None,
            })
    if extra_items:
        items.extend(extra_items)
    store.upsert_digest(
        "trendradar", day, title=f"TrendRadar 热榜快照 · {day}",
        body_md="# 热榜\n", item_count=len(items), parse_status="ok",
        upstream_status="newsnow_snapshot", is_adapter=False, items=items,
        fetched_at=fetched_at, force=force)


def test_generate_llm_structure_caps_and_data_section(env):
    _seed_aihot(n=70)
    _seed_tr()
    calls: list[str] = []

    def fake_llm(prompt: str) -> str:
        calls.append(prompt)
        return GOOD_LLM

    out = brief.generate(run_claude=fake_llm, now=NOW)
    assert out["status"] == "ok" and out["mode"] == "llm", out
    assert len(calls) == 1                      # 单次 claude -p
    assert "{{INPUTS}}" not in calls[0]
    assert "2026-12-11" in calls[0]
    row = brief.get_summary(DAY)
    assert row["mode"] == "llm" and row["status"] == "ok"
    body = row["body_md"]
    for heading in brief.REQUIRED_HEADINGS:
        assert f"## {heading}" in body
    assert "## 数据口径（自动）" in body
    assert "AI Hot 官方" in body and "TrendRadar" in body
    assert "不构成投资建议" in body
    assert "news_daily_brief/v3" in body
    for term in brief.FORBIDDEN_TERMS:
        assert term not in body
    # v2 双板块编号格式：标题（北京时间）+ 过去一日口径 + 两板块各自 1..N + 字段齐全
    assert "# 每日情报总结 · 2026-12-11（北京时间）" in body
    assert "> 过去一日：AI Hot 日报 12-11 + TrendRadar 12-11 快照" in body
    ai_lines = _numbered(body, brief.AI_HEADING)
    world_lines = _numbered(body, brief.WORLD_HEADING)
    assert len(ai_lines) == 4 and len(world_lines) == 4
    assert [int(line.split(".", 1)[0]) for line in ai_lines] == [1, 2, 3, 4]
    assert [int(line.split(".", 1)[0]) for line in world_lines] == [1, 2, 3, 4]
    assert ai_lines[0] == ("1. **AI 标题1**｜发生了什么：AI 发生了什么1｜"
                           "为什么重要：AI 说明1（来源：AI Hot）")
    assert world_lines[0] == ("1. **世界标题1**｜发生了什么：世界发生了什么1｜"
                              "为什么重要：世界说明1（来源：TrendRadar·华尔街见闻）")
    assert "http://" not in body and "https://" not in body
    assert brief._hanzi_count(_content_part(body)) <= brief.MAX_BRIEF_HANZI
    # 输入封顶：AI Hot 60；TrendRadar 世界/宏观 6 平台各前 5 共 30；11 平台齐全
    assert row["input"]["aihot_items"] == 60
    assert row["input"]["trendradar_items"] == 30
    assert len(row["input"]["platforms_present"]) == 11
    assert row["input"]["platforms_missing"] == []
    path = env.news / "summary" / f"{DAY}.md"
    assert path.exists()
    assert path.read_text(encoding="utf-8") == body


def test_fallback_when_llm_fails(env):
    _seed_aihot(n=4)
    _seed_tr()

    def boom(prompt: str) -> str:
        raise RuntimeError("claude -p timeout")

    out = brief.generate(run_claude=boom, now=NOW)
    assert out["status"] == "fallback" and out["mode"] == "fallback"
    row = brief.get_summary(DAY)
    assert row["mode"] == "fallback" and row["status"] == "fallback"
    assert "自动降级" in row["body_md"]
    assert "仅摘录" in row["body_md"]
    for heading in brief.REQUIRED_HEADINGS:
        assert f"## {heading}" in row["body_md"]
    assert "降级·仅摘录，未做重要性排序" in row["body_md"]
    assert "确定性降级" in row["body_md"]
    assert "claude -p timeout" in row["body_md"]
    ai_lines = _numbered(row["body_md"], brief.AI_HEADING)
    world_lines = _numbered(row["body_md"], brief.WORLD_HEADING)
    assert [int(x.split(".")[0]) for x in ai_lines] == [1, 2, 3, 4]
    assert len(world_lines) >= 1 and world_lines[0].startswith("1. ")
    for line in ai_lines + world_lines:
        assert "发生了什么：" in line and "为什么重要：" in line and "（来源：" in line
    assert "http://" not in row["body_md"] and "https://" not in row["body_md"]


def test_forbidden_llm_output_falls_back(env):
    _seed_aihot(n=2)
    bad = GOOD_LLM + "\n- 目标价 100 元。\n"

    out = brief.generate(run_claude=lambda p: bad, now=NOW)
    assert out["status"] == "fallback"
    row = brief.get_summary(DAY)
    assert "目标价" not in row["body_md"]
    assert "交易指令词" in row["error"]


def test_fallback_excerpts_filter_forbidden_items(env):
    _seed_aihot(n=0)
    store.upsert_digest(
        "aihot", DAY, title="AI", body_md="# AI\n", item_count=1,
        parse_status="ok", upstream_status="api_ok", is_adapter=True,
        items=[{"section": "行业", "title": "建议买入某股票",
                "summary": None, "platform": "来源"}])
    _seed_tr()

    def boom(prompt):
        raise RuntimeError("offline")

    out = brief.generate(run_claude=boom, now=NOW)
    assert out["status"] == "fallback"
    body = brief.get_summary(DAY)["body_md"]
    assert "建议买入" not in body
    assert "买入" not in body
    # AI 条目被过滤后，AI 板块写“输入未覆盖”；世界板块由 TrendRadar 摘录
    ai_lines = _numbered(body, brief.AI_HEADING)
    assert ai_lines[0].startswith("1. **输入未覆盖**")
    assert "TrendRadar·今日头条" in body
    assert "热点" in body


def test_llm_failure_does_not_overwrite_existing_llm(env):
    _seed_aihot(n=3)
    _seed_tr()
    first = brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    assert first["status"] == "ok"
    before = brief.get_summary(DAY)

    def boom(prompt):
        raise RuntimeError("late failure")

    second = brief.generate(run_claude=boom, force=True, now=NOW)
    assert second["status"] == "failed"
    assert second["preserved"] is True
    after = brief.get_summary(DAY)
    assert after["body_md"] == before["body_md"]
    assert after["mode"] == "llm" and after["status"] == "ok"


def test_fallback_upgraded_to_llm_on_retry(env):
    _seed_aihot(n=3)
    _seed_tr()

    def boom(prompt):
        raise RuntimeError("first fail")

    assert brief.generate(run_claude=boom, now=NOW)["status"] == "fallback"
    assert brief.get_summary(DAY)["mode"] == "fallback"
    out = brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "ok"
    row = brief.get_summary(DAY)
    assert row["mode"] == "llm"
    assert "自动降级" not in row["body_md"]


def test_no_inputs_unavailable_writes_nothing(env):
    out = brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "unavailable"
    assert brief.get_summary(DAY) is None
    assert not (env.news / "summary").exists()


def test_auto_waits_when_data_not_today_and_manual_date_still_works(env):
    _seed_aihot(day="2026-12-10", n=2)
    calls: list[str] = []
    out = brief.generate(trigger="auto",
                         run_claude=lambda p: calls.append(p) or GOOD_LLM,
                         now=NOW)
    assert calls == []                       # 双源非当日：不调用模型
    assert out["status"] == "waiting_inputs" and out["date"] == DAY
    assert out["readiness"] == "none"
    assert out["data_dates"] == {"aihot": "2026-12-10", "trendradar": None}
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "waiting_inputs" and state["date"] == DAY
    assert "2026-12-10" in state["last_error"]
    assert brief.get_summary(DAY) is None
    assert brief.get_summary("2026-12-10") is None
    assert not (env.news / "summary").exists()       # 不写当天正文
    # 手动指定历史日期须显式 force=1；无 TrendRadar 输入，world 输出空数组
    out2 = brief.generate("2026-12-10", trigger="manual", force=True,
                          run_claude=lambda p: GOOD_LLM_NO_WORLD, now=NOW)
    assert out2["status"] in ("ok", "degraded") and out2["date"] == "2026-12-10"
    assert out2["mode"] == "llm"
    assert brief.get_summary("2026-12-10") is not None


def test_missing_trendradar_marks_degraded_and_gap(env):
    _seed_aihot(n=2)
    out = brief.generate(run_claude=lambda p: GOOD_LLM_NO_WORLD, now=NOW)
    assert out["status"] == "degraded" and out["mode"] == "llm"
    row = brief.get_summary(DAY)
    assert "TrendRadar 本地无数据" in row["body_md"]
    assert row["meta"]["gaps"]
    world_lines = _numbered(row["body_md"], brief.WORLD_HEADING)
    assert world_lines[0].startswith("1. **输入未覆盖**")
    assert len(world_lines) == 1


def test_partial_snapshot_marks_degraded_and_platform_gap(env):
    _seed_aihot(n=2)
    _seed_tr(complete=False)
    out = brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "degraded"
    row = brief.get_summary(DAY)
    assert "TrendRadar 快照缺平台" in row["body_md"]
    assert len(row["input"]["platforms_missing"]) == 8


# ---------------------------------------------------------------------------
# 数据就绪：ready / partial / none、缺口口径、09:30 升级
# ---------------------------------------------------------------------------
def test_readiness_ready_both_sources_today_ok_and_meta(env):
    _seed_aihot(n=3)
    _seed_tr()
    out = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "ok" and out["mode"] == "llm"
    row = brief.get_summary(DAY)
    assert row["meta"]["readiness"] == "ready"
    assert row["meta"]["gaps"] == []
    assert row["meta"]["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    assert row["meta"]["sources"]["aihot"]["fetched_at"]
    assert row["meta"]["sources"]["trendradar"]["fetched_at"]
    assert row["input"]["readiness"] == "ready"
    body = row["body_md"]
    assert "过去一日：AI Hot 日报 12-11 + TrendRadar 12-11 快照" in body
    assert "不伪造 24 小时精度" in body
    assert "抓取 " in body and "生成时间：" in body
    assert "就绪：ready" in body
    assert "缺口：无" in body


def test_readiness_partial_aihot_yesterday_trendradar_today_degraded(env):
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY)
    # 双源同日硬规则：自动路径遇 partial 不生成、不写稿（真实 12-23 混日场景）
    auto = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert auto["status"] == "waiting_inputs"
    assert auto["readiness"] == "partial"
    assert auto["missing_sources"] == ["aihot"]
    assert auto["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}
    assert brief.get_summary(DAY) is None
    assert not (env.news / "summary").exists()
    # 手动“立即生成”按当前可用数据生成 → degraded + 缺口标注
    out = brief.generate(trigger="manual", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "degraded" and out["mode"] == "llm"
    assert out["notice"] and "partial" in out["notice"]
    row = brief.get_summary(DAY)
    gap = "AI Hot 数据日为 2026-12-10（总结日 2026-12-11）"
    assert row["meta"]["readiness"] == "partial"
    assert gap in row["meta"]["gaps"]
    assert row["meta"]["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}
    assert row["meta"]["sources"]["aihot"]["date"] == "2026-12-10"
    assert row["input"]["aihot_items"] == 2          # 用 <= 当天的最新 digest
    body = row["body_md"]
    assert gap in body
    assert "过去一日：AI Hot 日报 12-10 + TrendRadar 12-11 快照" in body
    assert "就绪：partial" in body
    assert "提示：" in body


def test_readiness_partial_only_aihot_today_uses_latest_trendradar_digest(env):
    _seed_aihot(day=DAY, n=2)
    _seed_tr(day="2026-12-10")
    # 硬规则：自动路径 partial 等待
    auto = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert auto["status"] == "waiting_inputs"
    assert auto["missing_sources"] == ["trendradar"]
    assert brief.get_summary(DAY) is None
    # 手动立即生成 → degraded
    out = brief.generate(trigger="manual", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out["status"] == "degraded"
    row = brief.get_summary(DAY)
    gap = "TrendRadar 数据日为 2026-12-10（总结日 2026-12-11）"
    assert row["meta"]["readiness"] == "partial"
    assert gap in row["meta"]["gaps"]
    assert row["meta"]["data_dates"] == {"aihot": DAY, "trendradar": "2026-12-10"}
    assert row["input"]["trendradar_items"] > 0      # 缺源用最新 digest
    assert gap in row["body_md"]
    assert "过去一日：AI Hot 日报 12-11 + TrendRadar 12-10 快照" in row["body_md"]


def test_readiness_partial_from_yesterday_digest_helpers(env):
    """AI Hot 昨天 + TrendRadar 今天（真实 12-23 场景）：partial。"""
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY)
    readiness = brief.data_readiness(DAY)
    assert readiness == {"date": DAY, "aihot": False, "trendradar": True,
                         "ready": False, "status": "partial"}
    avail = brief.inputs_available(now=NOW)
    assert avail["available"] is True
    assert avail["readiness"] == "partial"
    assert avail["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}
    assert avail["date"] == DAY


def test_auto_both_sources_old_returns_waiting_inputs_without_writing(env):
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day="2026-12-10")
    calls: list[str] = []
    t0900 = datetime(2026, 12, 11, 9, 0, tzinfo=TZ)
    out = brief.generate(trigger="auto",
                         run_claude=lambda p: calls.append(p) or GOOD_LLM,
                         now=t0900)
    assert calls == []
    assert out["status"] == "waiting_inputs" and out["date"] == DAY
    assert out["readiness"] == "none"
    assert out["data_dates"] == {"aihot": "2026-12-10",
                                 "trendradar": "2026-12-10"}
    assert brief.get_summary(DAY) is None
    assert brief.get_summary("2026-12-10") is None
    assert not (env.news / "summary").exists()
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "waiting_inputs"
    assert state["readiness"] == "none"
    assert state["data_dates"] == {"aihot": "2026-12-10",
                                   "trendradar": "2026-12-10"}


def test_0930_retry_upgrades_degraded_to_ok_after_aihot_arrives(env, monkeypatch):
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY)
    t0900 = datetime(2026, 12, 11, 9, 0, tzinfo=TZ)
    # 09:00 AI Hot 当日未到：硬规则下不生成（等待），09:30 重试也不生成
    first = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                           now=t0900)
    assert first["status"] == "waiting_inputs"
    assert first["readiness"] == "partial"
    assert brief.get_summary(DAY) is None

    # 09:20 AI Hot 当日数据到达 → readiness ready
    _seed_aihot(day=DAY, n=3)
    t0930 = datetime(2026, 12, 11, 9, 30, tzinfo=TZ)
    assert brief.inputs_available(now=t0930)["readiness"] == "ready"
    monkeypatch.setattr(sched, "get_settings", lambda: SimpleNamespace(
        news_enabled=True, news_summary_enabled=True,
        news_summary_cron="0 9 * * *", news_summary_retry_cron="30 9 * * *",
        news_summary_watchdog_enabled=True,
        news_summary_require_same_day=True))
    decision = sched.summary_retry_decision(t0930)
    assert decision["run"] is True and decision["readiness"] == "ready"

    calls: list[str] = []
    second = brief.generate(trigger="retry",
                            run_claude=lambda p: calls.append(p) or GOOD_LLM,
                            now=t0930)
    assert len(calls) == 1
    assert second["status"] == "ok" and second["mode"] == "llm"
    row = brief.get_summary(DAY)
    assert row["status"] == "ok" and row["meta"]["gaps"] == []
    assert row["meta"]["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    assert "过去一日：AI Hot 日报 12-11 + TrendRadar 12-11 快照" in row["body_md"]

    # 已有 llm+ok：跳过且不覆盖
    third = brief.generate(trigger="retry",
                           run_claude=lambda p: calls.append(p) or GOOD_LLM,
                           now=t0930)
    assert third["status"] == "skipped" and len(calls) == 1
    assert brief.get_summary(DAY)["body_md"] == row["body_md"]


def test_manual_past_date_generates_without_overwriting_today(env):
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day="2026-12-10")
    _seed_aihot(day=DAY, n=2)
    _seed_tr(day=DAY)
    out_today = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                               now=NOW)
    assert out_today["status"] == "ok"
    today_body = brief.get_summary(DAY)["body_md"]
    # 手动指定历史日期：硬规则下须显式 force=1（无 force 不写任何总结）
    calls: list[str] = []
    needs = brief.generate("2026-12-10", trigger="manual",
                           run_claude=lambda p: calls.append(p) or GOOD_LLM,
                           now=NOW)
    assert needs["status"] == "needs_force" and calls == []
    assert brief.get_summary("2026-12-10") is None
    assert "force" in needs["error"]
    # 显式 force：按该日数据生成，并在 meta/数据口径中提示历史手动路径
    out_past = brief.generate("2026-12-10", trigger="manual", force=True,
                              run_claude=lambda p: calls.append(p) or GOOD_LLM,
                              now=NOW)
    assert out_past["status"] == "ok" and out_past["date"] == "2026-12-10"
    assert out_past["notice"] and "历史日期" in out_past["notice"]
    past_row = brief.get_summary("2026-12-10")
    assert past_row["mode"] == "llm" and past_row["meta"]["readiness"] == "ready"
    assert past_row["meta"]["manual"] is True
    assert past_row["meta"]["notice"]
    assert "提示：" in past_row["body_md"]
    past_body = past_row["body_md"]
    # 再次手动生成（无 force）：旧 llm+ok 不重写（needs_force 亦不覆盖旧稿）
    again = brief.generate("2026-12-10", trigger="manual",
                           run_claude=lambda p: GOOD_LLM, now=NOW)
    assert again["status"] == "needs_force"
    assert brief.get_summary("2026-12-10")["body_md"] == past_body
    assert brief.get_summary(DAY)["body_md"] == today_body


def test_summary_does_not_affect_health_or_coverage(env):
    _seed_aihot(n=2)
    _seed_tr()
    before_health = store.health_payload(now=NOW)
    before_cov = store.coverage_payload(now=NOW)
    brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    after_health = store.health_payload(now=NOW)
    after_cov = store.coverage_payload(now=NOW)
    assert [(s["source"], s["item_count"], s["latest_date"])
            for s in before_health["sources"]] == \
        [(s["source"], s["item_count"], s["latest_date"])
         for s in after_health["sources"]]
    assert before_cov == after_cov


# ---------------------------------------------------------------------------
# 模型预检 / 鉴权错误归类 / 密钥脱敏 / 降级升级 / missed
# ---------------------------------------------------------------------------
def test_preflight_failure_does_not_call_model_and_marks_auth_unavailable(env):
    _seed_aihot(n=3)
    _seed_tr()
    calls: list[str] = []

    def fake_run(prompt: str) -> str:
        calls.append(prompt)
        return GOOD_LLM

    out = brief.generate(
        run_claude=fake_run, now=NOW,
        preflight=lambda: {"ok": False, "code": "auth_unavailable",
                           "message": "本机 Claude CLI 未登录/未配置",
                           "provider_id": "local"})
    assert calls == []                       # 预检失败不调用模型、不空转
    assert out["status"] == "fallback" and out["mode"] == "fallback"
    assert out["error"].startswith("auth_unavailable")
    assert out["error_code"] == "auth_unavailable"
    row = brief.get_summary(DAY)
    assert row["mode"] == "fallback" and row["status"] == "fallback"
    assert row["error"].startswith("auth_unavailable")
    assert "auth_unavailable" in row["body_md"]
    assert "自动降级" in row["body_md"]
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "auth_unavailable"
    assert "auth_unavailable" in state["last_error"]


def test_preflight_failure_preserves_existing_summary(env):
    _seed_aihot(n=3)
    _seed_tr()
    first = brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    assert first["status"] == "ok"
    before = brief.get_summary(DAY)

    calls: list[str] = []
    out = brief.generate(
        run_claude=lambda p: calls.append(p) or GOOD_LLM, force=True, now=NOW,
        preflight=lambda: {"ok": False, "code": "missing_model",
                           "message": "AI 供应商未配置模型"})
    assert calls == []
    assert out["status"] == "failed" and out["preserved"] is True
    assert out["error"].startswith("missing_model")
    after = brief.get_summary(DAY)
    assert after["body_md"] == before["body_md"]
    assert after["mode"] == "llm" and after["status"] == "ok"
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "missing_model"
    assert state["preserved"] is True


def test_not_logged_in_runtime_error_classified_auth_unavailable(env):
    _seed_aihot(n=3)
    _seed_tr()

    def not_logged(prompt: str) -> str:
        raise RuntimeError(
            "claude -p 失败（退出码 1）：Error: Not logged in · Please run /login")

    out = brief.generate(run_claude=not_logged, now=NOW)
    assert out["status"] == "fallback"
    assert out["error"].startswith("auth_unavailable")
    assert "Not logged in" in out["error"]
    row = brief.get_summary(DAY)
    assert row["error"].startswith("auth_unavailable")
    assert "auth_unavailable" in row["body_md"]
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "auth_unavailable"


def test_secret_never_leaks_into_error_body_or_state(env, monkeypatch):
    secret = "sk-ultra-secret-9876"
    monkeypatch.setattr(brief.ai_providers, "SECRETS_FILE",
                        env.tmp / "secrets.json")
    brief.ai_providers.set_secret("p1", secret)
    _seed_aihot(n=3)
    _seed_tr()

    def leaky(prompt: str) -> str:
        raise RuntimeError(f"HTTP 401 Unauthorized: invalid api key {secret}")

    out = brief.generate(run_claude=leaky, now=NOW)
    row = brief.get_summary(DAY)
    state = store.load_state()["news_summary"]
    blob = json.dumps({"out": out, "row": row, "state": state},
                      ensure_ascii=False, default=str)
    assert secret not in blob
    assert "****" in row["error"]
    assert "auth_unavailable" in out["error"]
    assert "auth_unavailable" in store.load_state()["news_summary"]["last_error"]


def test_llm_degraded_can_be_upgraded_without_force(env):
    _seed_aihot(n=2)                         # 缺少 TrendRadar → degraded
    first = brief.generate(run_claude=lambda p: GOOD_LLM_NO_WORLD, now=NOW)
    assert first["status"] == "degraded"
    row = brief.get_summary(DAY)
    assert row["mode"] == "llm" and row["status"] == "degraded"

    _seed_tr()                               # 数据补齐后重试升级
    calls: list[str] = []
    out = brief.generate(run_claude=lambda p: calls.append(p) or GOOD_LLM,
                         now=NOW)
    assert len(calls) == 1
    assert out["status"] == "ok" and out["mode"] == "llm"
    assert brief.get_summary(DAY)["status"] == "ok"


def test_llm_ok_without_force_is_skipped(env):
    _seed_aihot(n=2)
    _seed_tr()
    calls: list[str] = []
    first = brief.generate(run_claude=lambda p: calls.append(p) or GOOD_LLM,
                           now=NOW)
    assert first["status"] == "ok"
    second = brief.generate(run_claude=lambda p: calls.append(p) or GOOD_LLM,
                            now=NOW)
    assert second["status"] == "skipped" and second["preserved"] is True
    assert len(calls) == 1


def test_auto_retry_catch_up_wait_when_no_today_data(env):
    _seed_aihot(day="2026-12-10", n=2)
    for trigger in ("auto", "retry", "catch_up"):
        calls: list[str] = []
        out = brief.generate(trigger=trigger,
                             run_claude=lambda p, c=calls: c.append(p) or GOOD_LLM,
                             now=NOW)
        assert calls == []
        assert out["status"] == "waiting_inputs" and out["date"] == DAY
        assert store.load_state()["news_summary"]["last_status"] == "waiting_inputs"
        assert brief.get_summary(DAY) is None
        assert brief.get_summary("2026-12-10") is None
    assert not (env.news / "summary").exists()


def test_mark_missed_writes_state_without_fake_summary(env):
    out = brief.mark_missed(now=NOW, reason="21:00 截止仍无有效的当日情报输入")
    assert out["marked"] is True
    assert brief.get_summary(DAY) is None
    assert not (env.news / "summary").exists()      # 不写伪“今日稿”
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "missed" and state["date"] == DAY
    assert "21:00" in state["last_error"]

    # 幂等：同日再次标记不重复覆盖
    again = brief.mark_missed(now=NOW, reason="again")
    assert again["marked"] is False and again["reason"] == "already_missed"

    # 已有当日 llm+ok 时绝不标记 missed
    _seed_aihot(n=2)
    _seed_tr()
    brief.generate(run_claude=lambda p: GOOD_LLM, now=NOW)
    out3 = brief.mark_missed(now=NOW, reason="should-not-apply")
    assert out3["marked"] is False and out3["reason"] == "has_valid_summary"
    assert store.load_state()["news_summary"]["last_status"] == "ok"


def test_status_payload_exposes_preflight_without_secret(env, monkeypatch):
    secret = "sk-status-secret-1234"
    monkeypatch.setattr(brief.ai_providers, "SECRETS_FILE",
                        env.tmp / "secrets.json")
    brief.ai_providers.set_secret("p1", secret)
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": False, "code": "auth_unavailable",
                         "message": "AI 供应商未配置 API Key"})
    payload = brief.status_payload()
    assert payload["preflight"]["ok"] is False
    assert payload["preflight"]["code"] == "auth_unavailable"
    assert secret not in json.dumps(payload, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# PM 4（v3）：prompt v3 JSON schema / 双板块编号渲染 / 输入筛选 / 降级稿
# ---------------------------------------------------------------------------
def test_prompt_v3_schema_and_scope_requirements():
    assert brief.PROMPT_VERSION == "news_daily_brief/v3"
    text = brief.PROMPT_FILE.read_text(encoding="utf-8")
    for token in ("JSON", "ai_companies", "world", "title", "what", "why",
                  "source", "3–8", "3–6", "12", "2400", "AI Hot",
                  "TrendRadar·", "体育", "娱乐", "明星", "普通社会", "http",
                  "目标价", "买卖", "数据口径", "通俗白话", "为什么重要",
                  "值得关注", "值得期待", "输入未覆盖", "至少输出 1 条"):
        assert token in text, token
    assert "{{DAILY_DATE}}" in text and "{{INPUTS}}" in text
    # 旧 v2 prompt 副本保留以便回退
    assert brief.PROMPT_V2_FILE.exists()
    v2_text = brief.PROMPT_V2_FILE.read_text(encoding="utf-8")
    assert "4–6" in v2_text and "1500" in v2_text
    # 常量：分板块 min/max、合计上限、2400 汉字
    assert brief.SECTION_MIN_ITEMS == {"ai_companies": 3, "world": 3}
    assert brief.SECTION_MAX_ITEMS == {"ai_companies": 8, "world": 6}
    assert brief.MAX_TOTAL_ITEMS == 12
    assert brief.MAX_BRIEF_HANZI == 2400


def _inputs_for(ai_n: int, tr_n: int) -> dict:
    return {"date": DAY,
            "time_window": "过去一日：AI Hot 日报 12-11 + "
                           "TrendRadar 12-11 快照",
            "aihot_items": [{}] * ai_n,
            "trendradar_items": [{}] * tr_n}


def test_parse_llm_output_fenced_and_validation_rules():
    ok = " \n```json\n" + GOOD_LLM + "\n```\n  "
    data, problem = brief._parse_llm_output(ok)
    assert problem is None and len(data["ai_companies"]) == 4
    # 向后兼容：v2 样例输出（4+4 条、旧文本长度）仍通过 v3 校验
    assert brief._validate_llm_output(GOOD_LLM) is None
    # 来源空格归一化
    spaced = json.loads(GOOD_LLM)
    spaced["world"][0]["source"] = "TrendRadar · 财联社热门"
    normalized, problem = brief._parse_llm_output(
        "```\n" + json.dumps(spaced, ensure_ascii=False) + "\n```")
    assert problem is None
    assert normalized["world"][0]["source"] == "TrendRadar·财联社热门"

    def _err(text):
        return brief._validate_llm_output(text) or ""

    assert "JSON" in _err("### 三条要点\n1. 不是 JSON")
    baddata = json.loads(GOOD_LLM)
    baddata["ai_companies"][0].pop("why")
    assert "缺少字段" in _err(json.dumps(baddata, ensure_ascii=False))
    # AI 9 条拒绝（3–8）
    baddata = json.loads(GOOD_LLM)
    baddata["ai_companies"] = baddata["ai_companies"] * 2 + [
        baddata["ai_companies"][0]]
    assert len(baddata["ai_companies"]) == 9
    assert "3–8" in _err(json.dumps(baddata, ensure_ascii=False))
    # 世界 7 条拒绝（3–6）——即使输入足够
    baddata = json.loads(GOOD_LLM)
    baddata["world"] = (baddata["world"] * 2)[:7]
    baddata["ai_companies"] = baddata["ai_companies"][:3]
    err_w = brief._validate_llm_output(
        json.dumps(baddata, ensure_ascii=False), _inputs_for(20, 30)) or ""
    assert "3–6" in err_w
    baddata = json.loads(GOOD_LLM)
    baddata["ai_companies"][0]["source"] = "微博"
    assert "来源不合规" in _err(json.dumps(baddata, ensure_ascii=False))
    baddata = json.loads(GOOD_LLM)
    baddata["world"][0]["source"] = "TrendRadar·不存在的平台"
    assert "来源不合规" in _err(json.dumps(baddata, ensure_ascii=False))
    baddata = json.loads(GOOD_LLM)
    baddata["ai_companies"][0]["what"] = "详见 https://example.com/x"
    err = _err(json.dumps(baddata, ensure_ascii=False))
    assert "外链" in err or "JSON" in err
    baddata = json.loads(GOOD_LLM)
    baddata["world"][0]["why"] = "建议加仓"
    assert "交易指令词" in _err(json.dumps(baddata, ensure_ascii=False))
    baddata = json.loads(GOOD_LLM)
    baddata["world"][0]["title"] = "孙颖莎挺进女单决赛"
    assert "体育/娱乐" in _err(json.dumps(baddata, ensure_ascii=False))
    baddata = json.loads(GOOD_LLM)
    baddata["extra"] = []
    assert "多余字段" in _err(json.dumps(baddata, ensure_ascii=False))
    # 无输入板块：空数组/“输入未覆盖”可接受，编造条目被拒
    no_tr = {"date": DAY, "time_window": "过去一日：AI Hot 日报 12-11 + "
             "TrendRadar 缺失 快照", "aihot_items": [{}],
             "trendradar_items": []}
    assert "不得输出条目" in (
        brief._validate_llm_output(GOOD_LLM, no_tr) or "")
    assert brief._validate_llm_output(GOOD_LLM_NO_WORLD, no_tr) is None
    marker = json.loads(GOOD_LLM)
    marker["world"] = [{"title": "输入未覆盖", "what": "输入未覆盖",
                        "why": "输入未覆盖", "source": "TrendRadar"}]
    assert brief._validate_llm_output(
        json.dumps(marker, ensure_ascii=False), no_tr) is None
    # 总汉字 > 2400 拒绝（AI 8 条 × 420 汉字）
    big = [{"title": "标" * 20, "what": "发" * 300, "why": "说" * 100,
            "source": "AI Hot"} for _ in range(8)]
    assert "汉字" in _err(_json_brief(ai=big))


def test_v3_dynamic_counts_and_insufficient_input_relaxation():
    """Q3 验收：AI 3–8、世界 3–6、合计 ≤12；输入不足时 2 条允许（最少 1 条），
    输入充足时 2 条拒绝；AI 9/世界 7 拒绝。"""
    ai = _section_items("AI ", "AI Hot", 8)
    world = _section_items("世界", "TrendRadar·华尔街见闻", 6)
    full = _inputs_for(20, 20)
    # AI 8 + 世界 4 = 12 通过；AI 6 + 世界 6 = 12 通过
    assert brief._validate_llm_output(
        _json_brief(ai=ai, world=world[:4]), full) is None
    assert brief._validate_llm_output(
        _json_brief(ai=ai[:6], world=world), full) is None
    # 合计 13（AI 7 + 世界 6）拒绝
    err = brief._validate_llm_output(
        _json_brief(ai=ai[:7], world=world), full) or ""
    assert "合计" in err and "12" in err
    # 输入不足（AI 候选 2 条）：AI 2 条允许；1 条也允许（最少 1 条）
    ai2 = _json_brief(ai=ai[:2], world=world[:4])
    assert brief._validate_llm_output(ai2, _inputs_for(2, 20)) is None
    assert brief._validate_llm_output(
        _json_brief(ai=ai[:1], world=world[:4]), _inputs_for(2, 20)) is None
    # 输入充足（AI 候选 20 条）：AI 2 条拒绝（需 3–8）
    err2 = brief._validate_llm_output(ai2, _inputs_for(20, 20)) or ""
    assert "3–8" in err2 and "当前 2 条" in err2
    # 有输入但该板块输出 0 条 → 拒绝（至少 1 条）
    zero_ai = json.loads(ai2)
    zero_ai["ai_companies"] = []
    errz = brief._validate_llm_output(
        json.dumps(zero_ai, ensure_ascii=False), _inputs_for(1, 20)) or ""
    assert "至少 1 条" in errz
    # 世界板块同样：输入不足（TR 2 条）2 条允许；输入充足 2 条拒绝
    w2 = _json_brief(ai=ai[:4], world=world[:2])
    assert brief._validate_llm_output(w2, _inputs_for(20, 2)) is None
    errw = brief._validate_llm_output(w2, _inputs_for(20, 20)) or ""
    assert "3–6" in errw
    # AI 9 / 世界 7 即使输入充足也拒绝
    err9 = brief._validate_llm_output(
        _json_brief(ai=ai + ai[:1], world=world[:3]),
        _inputs_for(30, 20)) or ""
    assert "3–8" in err9
    err7 = brief._validate_llm_output(
        _json_brief(ai=ai[:4], world=world + world[:1]),
        _inputs_for(20, 30)) or ""
    assert "3–6" in err7


def test_json_fenced_output_renders_two_numbered_sections(env):
    _seed_aihot(n=4)
    _seed_tr()
    fenced = "  \n```json\n" + GOOD_LLM + "\n```\n  "
    out = brief.generate(run_claude=lambda p: fenced, now=NOW)
    assert out["status"] == "ok" and out["mode"] == "llm"
    body = brief.get_summary(DAY)["body_md"]
    assert "# 每日情报总结 · 2026-12-11（北京时间）" in body
    assert "> 过去一日：AI Hot 日报 12-11 + TrendRadar 12-11 快照" in body
    ai_lines = _numbered(body, brief.AI_HEADING)
    world_lines = _numbered(body, brief.WORLD_HEADING)
    assert [int(x.split(".")[0]) for x in ai_lines] == [1, 2, 3, 4]
    assert [int(x.split(".")[0]) for x in world_lines] == [1, 2, 3, 4]
    for line in ai_lines:
        assert "**" in line and "发生了什么：" in line
        assert "为什么重要：" in line and "（来源：AI Hot）" in line
    for line in world_lines:
        assert "（来源：TrendRadar·华尔街见闻）" in line
    assert "http://" not in body and "https://" not in body


def test_json_parse_failure_falls_back_same_structure(env):
    _seed_aihot(n=4)
    _seed_tr()
    out = brief.generate(run_claude=lambda p: "## 三条要点\n1. 不是 JSON",
                         now=NOW)
    assert out["status"] == "fallback" and out["mode"] == "fallback"
    body = brief.get_summary(DAY)["body_md"]
    content = _content_part(body)
    for heading in brief.REQUIRED_HEADINGS:
        assert f"## {heading}" in content
    assert "降级·仅摘录，未做重要性排序" in content
    assert brief._hanzi_count(content) <= brief.MAX_BRIEF_HANZI
    ai_lines = _numbered(body, brief.AI_HEADING)
    world_lines = _numbered(body, brief.WORLD_HEADING)
    assert [int(x.split(".")[0]) for x in ai_lines] == \
        list(range(1, len(ai_lines) + 1))
    assert [int(x.split(".")[0]) for x in world_lines] == \
        list(range(1, len(world_lines) + 1))
    assert len(ai_lines) == 4 and len(world_lines) >= 1
    for line in ai_lines + world_lines:
        assert "**" in line and "发生了什么：" in line
        assert "为什么重要：" in line and "（来源：" in line
    assert "http://" not in body and "https://" not in body
    assert "JSON" in out["error"] or "JSON" in body


def test_sports_entertainment_filtered_from_input_world_and_fallback(env):
    _seed_aihot(n=4)
    tr_items = [
        {"section": "今日头条", "title": "孙颖莎挺进女单决赛", "summary": None,
         "platform": "今日头条", "rank": 1, "published_time": None},
        {"section": "百度热搜", "title": "王楚钦3比4不敌雨果无缘决赛",
         "summary": None, "platform": "百度热搜", "rank": 2,
         "published_time": None},
        {"section": "今日头条", "title": "把准六大问题 抓好明年经济",
         "summary": None, "platform": "今日头条", "rank": 3,
         "published_time": None},
        {"section": "华尔街见闻", "title": "美联储宣布降息 市场大涨",
         "summary": None, "platform": "华尔街见闻", "rank": 1,
         "published_time": None},
        {"section": "华尔街见闻", "title": "刘德华演唱会感谢所有太太",
         "summary": None, "platform": "华尔街见闻", "rank": 2,
         "published_time": None},
        {"section": "微博", "title": "孙颖莎夺冠引热议", "summary": None,
         "platform": "微博", "rank": 1, "published_time": None},
        {"section": "今日头条", "title": "网约车平台为啥屡罚不改",
         "summary": None, "platform": "今日头条", "rank": 4,
         "published_time": None},
    ]
    store.upsert_digest(
        "trendradar", DAY, title=f"TrendRadar 热榜快照 · {DAY}",
        body_md="# 热榜\n", item_count=len(tr_items), parse_status="ok",
        upstream_status="newsnow_snapshot", is_adapter=False, items=tr_items)
    inputs = brief.load_inputs(DAY, NOW)
    titles = [it["title"] for it in inputs["trendradar_items"]]
    assert "美联储宣布降息 市场大涨" in titles
    assert "把准六大问题 抓好明年经济" in titles
    for excluded in ("孙颖莎", "王楚钦", "刘德华", "网约车"):
        assert all(excluded not in t for t in titles)
    prompt = brief._prompt_for(inputs)
    assert "孙颖莎" not in prompt and "王楚钦" not in prompt
    assert "TrendRadar 世界/宏观候选" in prompt

    bad_data = json.loads(GOOD_LLM)
    bad_data["world"][0] = {
        "title": "孙颖莎挺进女单决赛", "what": "孙颖莎晋级决赛",
        "why": "体育赛事", "source": "TrendRadar·今日头条"}
    out = brief.generate(
        run_claude=lambda p: json.dumps(bad_data, ensure_ascii=False), now=NOW)
    assert out["status"] == "fallback"
    assert "体育/娱乐" in out["error"]
    body = brief.get_summary(DAY)["body_md"]
    assert "孙颖莎" not in body and "王楚钦" not in body
    assert "刘德华" not in body
    world_lines = _numbered(body, brief.WORLD_HEADING)
    assert any("美联储宣布降息" in line for line in world_lines)


def test_fallback_cleans_urls_html_and_caps_hanzi(env):
    aihot_items = [{
        "section": "行业动态",
        "title": f"<b>AI 公司发布模型{i}</b> https://x.com/status/{i}",
        "summary": f"<p>摘要{i}</p> 详情 https://example.com/a/{i} " + "长" * 300,
        "platform": "来源",
    } for i in range(1, 9)]
    store.upsert_digest(
        "aihot", DAY, title="AI", body_md="# AI\n", item_count=len(aihot_items),
        parse_status="ok", upstream_status="api_ok", is_adapter=True,
        items=aihot_items)
    _seed_tr()

    def boom(prompt):
        raise RuntimeError("offline")

    out = brief.generate(run_claude=boom, now=NOW)
    assert out["status"] == "fallback"
    body = brief.get_summary(DAY)["body_md"]
    content = _content_part(body)
    assert "http" not in content and "https" not in content
    assert "<b>" not in content and "<p>" not in content
    assert "降级·仅摘录，未做重要性排序" in content
    assert brief._hanzi_count(content) <= brief.MAX_BRIEF_HANZI
    ai_lines = _numbered(body, brief.AI_HEADING)
    world_lines = _numbered(body, brief.WORLD_HEADING)
    assert len(ai_lines) >= 1 and len(world_lines) >= 1
    assert [int(x.split(".")[0]) for x in ai_lines] == \
        list(range(1, len(ai_lines) + 1))
    assert [int(x.split(".")[0]) for x in world_lines] == \
        list(range(1, len(world_lines) + 1))


def test_llm_over_hanzi_limit_falls_back(env):
    _seed_aihot(n=4)
    _seed_tr()
    # 8 条 × 420 汉字 = 3360 > 2400（条数合规但总汉字超限）
    big = [{"title": "标" * 20, "what": "发" * 300, "why": "说" * 100,
            "source": "AI Hot"} for _ in range(8)]
    out = brief.generate(run_claude=lambda p: _json_brief(ai=big), now=NOW)
    assert out["status"] == "fallback"
    assert "汉字" in out["error"]
    body = brief.get_summary(DAY)["body_md"]
    assert brief._hanzi_count(_content_part(body)) <= brief.MAX_BRIEF_HANZI


def test_aihot_company_related_prioritized_non_company_excluded(env):
    items = (
        [{"section": "论文研究", "title": f"论文{i}", "summary": None,
          "platform": "来源"} for i in range(3)]
        + [{"section": "行业动态", "title": f"行业{i}", "summary": None,
            "platform": "来源",
            "company_matches": ([{"name": "英伟达", "code": "NVDA"}]
                                if i == 0 else [])}
           for i in range(3)]
        + [{"section": "产品发布/更新", "title": "产品0", "summary": None,
            "platform": "来源"}])
    store.upsert_digest(
        "aihot", DAY, title="AI", body_md="# AI\n", item_count=len(items),
        parse_status="ok", upstream_status="api_ok", is_adapter=True,
        items=items)
    _seed_tr()
    inputs = brief.load_inputs(DAY, NOW)
    titles = [it["title"] for it in inputs["aihot_items"]]
    assert titles[0] == "行业0"            # company_matches 优先
    assert "论文0" not in titles and "论文1" not in titles
    assert set(titles) == {"行业0", "行业1", "行业2", "产品0"}


def test_ai_no_company_items_writes_uncovered(env):
    store.upsert_digest(
        "aihot", DAY, title="AI", body_md="# AI\n", item_count=2,
        parse_status="ok", upstream_status="api_ok", is_adapter=True,
        items=[{"section": "论文研究", "title": "论文一条", "summary": None,
                "platform": "来源"},
               {"section": "技巧与观点", "title": "技巧一条", "summary": None,
                "platform": "来源"}])
    _seed_tr()
    inputs = brief.load_inputs(DAY, NOW)
    assert inputs["aihot_items"] == []
    assert any("无公司相关条目" in gap for gap in inputs["gaps"])
    # LLM 输出 ai_companies 空数组 → 渲染“输入未覆盖”
    out = brief.generate(run_claude=lambda p: GOOD_LLM_NO_AI, now=NOW)
    assert out["status"] == "degraded" and out["mode"] == "llm"
    body = brief.get_summary(DAY)["body_md"]
    ai_lines = _numbered(body, brief.AI_HEADING)
    assert len(ai_lines) == 1
    assert ai_lines[0].startswith("1. **输入未覆盖**")
    assert "AI Hot 当日无公司相关条目" in body
    # 确定性降级稿同样写“输入未覆盖”
    fallback = brief.build_fallback_markdown(inputs, "offline")
    fb_ai = _numbered(fallback, brief.AI_HEADING)
    assert len(fb_ai) == 1 and fb_ai[0].startswith("1. **输入未覆盖**")


def test_legacy_v1_five_section_summary_kept_readable_not_rewritten(env):
    legacy_body = (
        "# 每日情报总结 · 2026-12-11\n\n"
        "## 三条要点\n1. 旧稿要点\n\n## AI 产业\n- 旧稿\n\n"
        "## 世界与宏观\n- 旧稿\n\n## 跨源共振\n- 旧稿\n\n"
        "## 跟踪清单\n- 旧稿\n\n## 数据口径（自动）\n- 旧口径\n")
    brief._upsert_summary({
        "date": DAY, "status": "ok", "mode": "llm", "model": "m",
        "trigger": "manual",
        "generated_at": NOW.isoformat(timespec="seconds"),
        "updated_at": NOW.isoformat(timespec="seconds"), "error": None,
        "body_md": legacy_body,
        "meta": {"prompt_version": "news_daily_brief/v1"},
        "input": {},
    })
    _seed_aihot(n=2)
    _seed_tr()
    calls: list[str] = []
    out = brief.generate(run_claude=lambda p: calls.append(p) or GOOD_LLM,
                         now=NOW)
    assert out["status"] == "skipped" and calls == []
    row = brief.get_summary(DAY)
    assert row["body_md"] == legacy_body
    assert "三条要点" in row["body_md"]
    assert brief.date_payload(DAY)["body_md"] == legacy_body


# ---------------------------------------------------------------------------
# PM5/6：运行台账（news_summary_runs）/ 状态等待原因 / 历史列表
# ---------------------------------------------------------------------------
def _runs(limit: int = 20) -> list[dict]:
    return brief.list_summary_runs(limit)


def test_run_ledger_records_success_skip_degraded_and_manual(env):
    _seed_aihot(n=3)
    _seed_tr()
    first = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                           now=NOW)
    assert first["status"] == "ok"
    runs = _runs()
    assert len(runs) == 1
    r = runs[0]
    for key in ("id", "date", "trigger", "status", "mode", "reason",
                "error_code", "error", "data_dates", "readiness",
                "started_at", "finished_at", "duration_ms", "model",
                "prompt_version"):
        assert key in r
    assert r["trigger"] == "auto" and r["status"] == "ok"
    assert r["mode"] == "llm" and r["date"] == DAY
    assert r["reason"] is None and r["error"] is None
    assert r["readiness"] == "ready"
    assert r["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    assert r["finished_at"] and r["duration_ms"] is not None
    assert r["prompt_version"] == brief.PROMPT_VERSION

    # 已有 llm+ok：再次自动尝试记 skipped（每次尝试都入账）
    second = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                            now=NOW)
    assert second["status"] == "skipped"
    runs = _runs()
    assert len(runs) == 2
    assert runs[0]["status"] == "skipped" and runs[0]["reason"] == "has_llm_ok"
    assert runs[0]["mode"] == "llm"

    # 手动 force 成功也入账
    third = brief.generate(trigger="manual", force=True,
                           run_claude=lambda p: GOOD_LLM, now=NOW)
    assert third["status"] == "ok"
    runs = _runs()
    assert len(runs) == 3 and runs[0]["trigger"] == "manual"


def test_run_ledger_records_degraded_partial_data(env):
    _seed_aihot(n=3)                     # 缺 TrendRadar → partial → 手动立即生成 degraded
    out = brief.generate(trigger="manual", run_claude=lambda p: GOOD_LLM_NO_WORLD,
                         now=NOW)
    assert out["status"] == "degraded"
    r = _runs()[0]
    assert r["status"] == "degraded" and r["mode"] == "llm"
    assert r["reason"] == "partial_data"
    assert r["readiness"] == "partial"
    assert r["data_dates"] == {"aihot": DAY, "trendradar": None}


def test_run_ledger_records_waiting_unavailable_preflight_and_error(env):
    # 1) auto 且双源非当日 → waiting_inputs
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day="2026-12-10")
    t0900 = datetime(2026, 12, 11, 9, 0, tzinfo=TZ)
    out = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                         now=t0900)
    assert out["status"] == "waiting_inputs"
    r = _runs()[0]
    assert r["status"] == "waiting_inputs"
    assert r["reason"] == "data_not_ready"
    assert r["readiness"] == "none"
    assert r["data_dates"] == {"aihot": "2026-12-10",
                               "trendradar": "2026-12-10"}
    assert r["error"] and "未就绪" in r["error"]

    # 2) 手动且完全无输入 → unavailable（历史日期显式 force）
    out2 = brief.generate("2026-12-09", trigger="manual", force=True,
                          run_claude=lambda p: GOOD_LLM, now=NOW)
    assert out2["status"] == "unavailable"
    r = _runs()[0]
    assert r["status"] == "unavailable" and r["reason"] == "no_inputs"

    # 3) 预检失败且无旧稿 → fallback + auth_unavailable
    _seed_aihot(n=3)
    _seed_tr()
    out3 = brief.generate(
        trigger="manual", run_claude=lambda p: GOOD_LLM, now=NOW,
        preflight=lambda: {"ok": False, "code": "auth_unavailable",
                           "message": "本机 Claude CLI 未登录"})
    assert out3["status"] == "fallback" and out3["mode"] == "fallback"
    r = _runs()[0]
    assert r["status"] == "fallback" and r["mode"] == "fallback"
    assert r["reason"] == "preflight_failed"
    assert r["error_code"] == "auth_unavailable"
    assert r["preflight"]["code"] == "auth_unavailable"
    assert "auth_unavailable" in r["error"]

    # 4) 预检失败且已有旧稿 → failed + preserved（不覆盖旧稿）
    before = brief.get_summary(DAY)
    out4 = brief.generate(
        trigger="manual", force=True, run_claude=lambda p: GOOD_LLM, now=NOW,
        preflight=lambda: {"ok": False, "code": "auth_unavailable",
                           "message": "未登录"})
    assert out4["status"] == "failed" and out4["preserved"] is True
    r = _runs()[0]
    assert r["status"] == "failed" and r["reason"] == "preflight_failed"
    assert r["error_code"] == "auth_unavailable"
    assert brief.get_summary(DAY)["body_md"] == before["body_md"]

    # 5) 模型调用异常 → fallback（无旧稿：另一日，历史日期显式 force）
    out5 = brief.generate(
        "2026-12-10", trigger="manual", force=True, now=NOW,
        run_claude=lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    assert out5["status"] == "fallback"
    r = _runs()[0]
    assert r["status"] == "fallback" and r["reason"] == "model_error"
    assert "boom" in r["error"]


def test_run_ledger_redacts_secret_and_paths(env, monkeypatch):
    secret = "sk-ledger-secret-4321"
    monkeypatch.setattr(brief.ai_providers, "SECRETS_FILE",
                        env.tmp / "secrets.json")
    brief.ai_providers.set_secret("p1", secret)
    _seed_aihot(n=3)
    _seed_tr()

    def leaky(prompt: str) -> str:
        raise RuntimeError(
            f"failed key {secret} at C:\\Users\\Administrator\\secret\\x.json "
            "/home/alice/.claude/creds.json")

    out = brief.generate(run_claude=leaky, now=NOW)
    assert out["status"] == "fallback"
    runs = _runs()
    blob = json.dumps(runs, ensure_ascii=False, default=str)
    assert secret not in blob
    assert "****" in runs[0]["error"]
    assert "C:\\Users" not in blob and "/home/alice" not in blob
    assert "<path>" in runs[0]["error"]
    # 预检失败/模型失败都不影响台账查询
    status = brief.status_payload(now=NOW, sync_running=False, enabled=True)
    assert secret not in json.dumps(status, ensure_ascii=False, default=str)


def test_status_payload_today_waiting_reasons(env, monkeypatch):
    t0800 = datetime(2026, 12, 11, 8, 0, tzinfo=TZ)
    t0910 = datetime(2026, 12, 11, 9, 10, tzinfo=TZ)
    _seed_aihot(n=3)
    _seed_tr()

    # 未到点
    st = brief.status_payload(now=t0800, sync_running=False, enabled=True)
    assert st["today"]["date"] == DAY
    assert st["today"]["waiting_code"] == "before_window"
    assert st["today"]["waiting_label"] == "未到点"
    assert st["today"]["has_valid"] is False and st["today"]["has_llm_ok"] is False
    assert st["readiness"]["status"] == "ready"
    assert st["readiness"]["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    assert "last_attempt" in st and "last_runs" in st

    # 采集中
    st = brief.status_payload(now=t0910, sync_running=True, enabled=True)
    assert st["today"]["waiting_code"] == "syncing"
    assert st["today"]["waiting_label"] == "采集中"

    # 未鉴权（预检失败）
    st_bad = brief.status_payload(
        now=t0910, sync_running=False, enabled=True)
    assert st_bad["preflight"]["ok"] is True  # fixture 默认预检通过

    # 生成中
    monkeypatch.setattr(brief, "is_running", lambda: True)
    st = brief.status_payload(now=t0910, sync_running=False, enabled=True)
    assert st["running"] is True
    assert st["today"]["waiting_code"] == "generating"
    monkeypatch.setattr(brief, "is_running", lambda: False)

    # 等待输入（双源非当日）
    seed_env_none = brief.status_payload(
        now=datetime(2026, 12, 12, 9, 30, tzinfo=TZ), sync_running=False,
        enabled=True)
    assert seed_env_none["readiness"]["status"] == "none"
    assert seed_env_none["today"]["waiting_code"] == "waiting_inputs"
    assert seed_env_none["today"]["waiting_label"] == "等待输入"

    # 生成完成 → done
    out = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM,
                         now=t0910)
    assert out["status"] == "ok"
    st = brief.status_payload(now=t0910, sync_running=False, enabled=True)
    assert st["today"]["has_valid"] is True
    assert st["today"]["has_llm_ok"] is True
    assert st["today"]["waiting_code"] == "done"
    assert st["today"]["last_attempt"]["status"] == "ok"
    assert st["last_attempt"]["status"] == "ok"

    # 21:00 后无有效稿（当日输入就绪但未生成）→ missed
    _seed_aihot(day="2026-12-13", n=2)
    _seed_tr(day="2026-12-13")
    st_late = brief.status_payload(
        now=datetime(2026, 12, 13, 21, 30, tzinfo=TZ), sync_running=False,
        enabled=True)
    assert st_late["readiness"]["status"] == "ready"
    assert st_late["today"]["waiting_code"] == "missed"
    assert st_late["today"]["waiting_label"] == "已错过"


def test_status_payload_preflight_labels_and_fallback_failed(env, monkeypatch):
    _seed_aihot(n=3)
    _seed_tr()
    t0910 = datetime(2026, 12, 11, 9, 10, tzinfo=TZ)
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": False, "code": "auth_unavailable",
                         "message": "本机 Claude CLI 未登录/未配置"})
    st = brief.status_payload(now=t0910, sync_running=False, enabled=True)
    assert st["preflight"]["ok"] is False
    assert st["today"]["waiting_code"] == "auth_unavailable"
    assert st["today"]["waiting_label"] == "未鉴权"
    assert "未登录" in st["today"]["waiting_detail"]

    # 预检恢复 + 已有降级稿 → failed（已降级）
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": True, "code": "ok", "message": "ok"})
    out = brief.generate(trigger="auto", now=t0910,
                         run_claude=lambda p: (_ for _ in ()).throw(
                             RuntimeError("offline")))
    assert out["status"] == "fallback"
    st = brief.status_payload(now=t0910, sync_running=False, enabled=True)
    assert st["today"]["waiting_code"] == "failed"
    assert st["today"]["waiting_label"] == "已降级"
    assert "offline" in st["today"]["waiting_detail"]

    # 停用
    st_off = brief.status_payload(now=t0910, sync_running=False, enabled=False)
    assert st_off["today"]["waiting_code"] == "disabled"


def test_history_payload_order_fields_and_readonly(env):
    brief._upsert_summary({
        "date": "2026-12-11", "status": "ok", "mode": "llm", "model": "m1",
        "trigger": "manual", "generated_at": "2026-12-11T09:05:00+08:00",
        "updated_at": "2026-12-11T09:05:00+08:00", "error": None,
        "body_md": "# 旧稿", "meta": {"prompt_version": "news_daily_brief/v1"},
        "input": {},
    })
    brief._upsert_summary({
        "date": "2026-12-13", "status": "fallback", "mode": "fallback",
        "model": None, "trigger": "auto",
        "generated_at": "2026-12-13T09:00:00+08:00",
        "updated_at": "2026-12-13T09:00:00+08:00",
        "error": "auth_unavailable: Not logged in", "body_md": "# 降级",
        "meta": {"prompt_version": "news_daily_brief/v2"}, "input": {},
    })
    payload = brief.history_payload(10)
    assert payload["available"] is True
    assert [i["date"] for i in payload["items"]] == ["2026-12-13", "2026-12-11"]
    first = payload["items"][0]
    for key in ("date", "status", "mode", "trigger", "generated_at",
                "error", "prompt_version"):
        assert key in first
    assert first["mode"] == "fallback" and first["trigger"] == "auto"
    assert "Not logged in" in first["error"]
    assert "body_md" not in first
    assert payload["items"][1]["mode"] == "llm"
    assert payload["total"] == 2 and payload["count"] == 2
    assert "双源同日" in payload["note"] and "批量补生成" in payload["note"]
    assert "不补写" not in payload["note"]
    # 只读：不触发生成、不新增 summary
    assert brief.get_summary("2026-12-14") is None
    assert brief.get_summary("2026-12-12") is None
    assert len(_runs()) == 0


def test_mark_interrupted_summary_runs(env):
    run_id = brief._start_summary_run("auto", DAY, now=NOW)
    assert _runs()[0]["status"] == "running"
    assert brief.mark_interrupted_summary_runs() == 1
    r = _runs()[0]
    assert r["status"] == "failed" and r["reason"] == "interrupted"
    assert r["finished_at"]
    assert brief.mark_interrupted_summary_runs() == 0


def test_record_skipped_run_ledger(env):
    run_id = brief.record_skipped_run(
        "retry", reason="sync_running", error="资讯同步运行中", now=NOW)
    r = _runs()[0]
    assert r["id"] == run_id
    assert r["status"] == "skipped" and r["trigger"] == "retry"
    assert r["reason"] == "sync_running"
    assert "资讯同步运行中" in r["error"]
    assert r["finished_at"] and r["duration_ms"] == 0


def test_generating_status_and_running_ledger_visible(env):
    _seed_aihot(n=3)
    _seed_tr()
    seen: dict = {}

    def slow_llm(prompt: str) -> str:
        seen["status"] = brief.status_payload(
            now=NOW, sync_running=False, enabled=True)
        seen["runs"] = _runs()
        return GOOD_LLM

    out = brief.generate(trigger="auto", run_claude=slow_llm, now=NOW)
    assert out["status"] == "ok"
    running = seen["runs"][0]
    assert running["status"] == "running" and running["date"] == DAY
    assert running["finished_at"] is None
    st = seen["status"]
    assert st["running"] is True
    assert st["today"]["waiting_code"] == "generating"
    assert st["today"]["waiting_label"] == "生成中"
    assert st["today"]["last_attempt"]["id"] == running["id"]
    assert st["last_attempt"]["status"] == "running"
    # 完成后同一条台账更新为 ok，状态为 done
    final = _runs()[0]
    assert final["id"] == running["id"] and final["status"] == "ok"
    assert final["finished_at"] and final["duration_ms"] is not None
    after = brief.status_payload(now=NOW, sync_running=False, enabled=True)
    assert after["running"] is False
    assert after["today"]["waiting_code"] == "done"
    assert after["today"]["has_llm_ok"] is True


# ---------------------------------------------------------------------------
# 批次1（2026-12-23）：双源同日硬规则 + 启动先补采 + 就绪后升级（假时钟）
# ---------------------------------------------------------------------------
def _sched_settings(**overrides):
    base = dict(
        news_enabled=True, news_cron="5 8 * * *",
        news_retry_cron="30 8 * * *",
        news_afternoon_cron="5 15 * * *",
        news_afternoon_retry_cron="35 15 * * *",
        news_evening_cron="", news_summary_enabled=True,
        news_summary_cron="0 9 * * *",
        news_summary_retry_cron="30 9 * * *",
        news_summary_watchdog_enabled=True,
        news_summary_require_same_day=True)
    base.update(overrides)
    return SimpleNamespace(**base)


def test_trendradar_snapshot_freshness_rule(env):
    """newsnow 快照抓取 < 当日 08:00 不算当日（12-23 凌晨快照场景）；≥08:00 才算。"""
    _seed_aihot(day=DAY, n=2)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T01:25:00+08:00")
    assert brief.data_readiness(DAY) == {
        "date": DAY, "aihot": True, "trendradar": False,
        "ready": False, "status": "partial"}
    inputs = brief.load_inputs(DAY, NOW)
    assert inputs["readiness"] == "partial"
    assert inputs["missing_sources"] == ["trendradar"]
    assert "TrendRadar" in inputs["missing_detail"]
    assert any("早于 08:00 主跑" in g for g in inputs["gaps"])
    assert inputs["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    # 自动路径：partial 不生成（等待）
    auto = brief.generate(trigger="auto", run_claude=lambda p: GOOD_LLM, now=NOW)
    assert auto["status"] == "waiting_inputs"
    assert auto["missing_sources"] == ["trendradar"]
    assert brief.get_summary(DAY) is None

    # 15:05 再抓（≥08:00）→ 算当日，ready
    _seed_tr(day=DAY, fetched_at=f"{DAY}T15:05:00+08:00", force=True)
    assert brief.data_readiness(DAY) == {
        "date": DAY, "aihot": True, "trendradar": True,
        "ready": True, "status": "ready"}
    inputs2 = brief.load_inputs(DAY, NOW)
    assert inputs2["missing_sources"] == []
    assert not any("早于 08:00 主跑" in g for g in inputs2["gaps"])

    # 历史官方日报（非 newsnow_snapshot）不受抓取时间限制
    store.upsert_digest(
        "trendradar", "2026-12-09", title="TrendRadar 官方日报",
        body_md="# 官方日报\n", item_count=1, parse_status="ok",
        upstream_status="ok", is_adapter=False,
        items=[{"section": "华尔街见闻", "title": "美联储宏观政策与市场",
                "summary": None, "platform": "华尔街见闻", "rank": 1}],
        fetched_at="2026-12-09T22:00:00+08:00")
    assert brief.data_readiness("2026-12-09")["trendradar"] is True


def test_startup_catch_up_1109_syncs_then_generates_ok_same_day(env, monkeypatch):
    """验收1：12-23 01:25 采到 AI Hot 12-22 + TR 凌晨快照且 08:05 错过；
    11:09 启动巡检 → 先补采（12-23 双源 fetched_at ≥ 08:00），再生成 ok。"""
    day_new, day_prev = "2026-12-23", "2026-12-22"
    t1109 = datetime(2026, 12, 23, 11, 9, 0, tzinfo=TZ)
    _seed_aihot(day=day_prev, n=2)
    _seed_tr(day=day_new, fetched_at=f"{day_new}T01:25:20+08:00")
    monkeypatch.setattr(sched.store, "last_usable_finished_at",
                        lambda: f"{day_new}T01:25:23+08:00")
    monkeypatch.setattr(sched.news_sync, "is_running", lambda: False)
    monkeypatch.setattr(sched, "get_settings", lambda: _sched_settings())
    monkeypatch.setattr(brief, "require_same_day_enabled", lambda: True)
    # 启动前：AI Hot 12-22 + TR 01:25 凌晨快照 → 双源均不计当日
    assert brief.data_readiness(day_new)["status"] == "none"
    # 24h 内同步过，但 11:09 已过 08:00 且当日未就绪 → 先补采
    decision = sched.catch_up_decision(t1109)
    assert decision["run"] is True and decision["reason"] == "today_data_not_ready"

    order: list[str] = []

    def fake_sync(trigger):
        order.append(f"sync:{trigger}")
        _seed_aihot(day=day_new, n=3)
        _seed_tr(day=day_new, fetched_at=f"{day_new}T11:09:20+08:00",
                 force=True)
        return {"status": "succeeded"}

    def fake_llm(prompt):
        order.append("llm")
        return GOOD_LLM

    monkeypatch.setattr(sched.news_sync, "run_now", fake_sync)
    monkeypatch.setattr(brief, "_default_run_claude", fake_llm)

    sched.catch_up(now=t1109)

    assert order == ["sync:catch_up", "llm"]      # 先补采，再生成
    assert brief.data_readiness(day_new)["status"] == "ready"
    row = brief.get_summary(day_new)
    assert row["status"] == "ok" and row["mode"] == "llm"
    assert row["meta"]["readiness"] == "ready"
    assert row["meta"]["gaps"] == []
    assert row["meta"]["data_dates"] == {"aihot": day_new, "trendradar": day_new}
    assert row["meta"]["sources"]["trendradar"]["fetched_at"] \
        == f"{day_new}T11:09:20+08:00"
    assert f"AI Hot 日报 {day_new[5:]}" in row["body_md"]


def test_watchdog_0730_hard_rule_waits_without_writing_summary(env, monkeypatch):
    """验收2：07:30 AI Hot 当日未发布 → 看门狗不写 news_summaries，状态 waiting_inputs。"""
    t0730 = datetime(2026, 12, 11, 7, 30, tzinfo=TZ)
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T01:25:00+08:00")
    monkeypatch.setattr(brief, "require_same_day_enabled", lambda: True)
    monkeypatch.setattr(sched, "get_settings", lambda: _sched_settings())
    out = sched.run_summary_watchdog_scheduled(t0730)
    assert out["run"] is False and out["reason"] == "waiting_inputs"
    assert brief.get_summary(DAY) is None
    assert not (env.news / "summary").exists()        # 不写今日稿
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "waiting_inputs" and state["date"] == DAY
    assert state["readiness"] == "none"
    assert state["missing_sources"] == ["aihot", "trendradar"]
    assert state["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}
    assert "AI Hot" in state["last_error"]
    assert "08:00" in state["last_error"]             # 凌晨快照说明


def test_watchdog_1510_upgrades_degraded_once_to_ok(env, monkeypatch):
    """验收3：当日已 degraded（跨日口径）且 15:05 双源就绪，15:10 看门狗升级一次转 ok；
    之后巡检 succeeded 不再重复。"""
    t1100 = datetime(2026, 12, 11, 11, 0, tzinfo=TZ)
    t1510 = datetime(2026, 12, 11, 15, 10, tzinfo=TZ)
    t1520 = datetime(2026, 12, 11, 15, 20, tzinfo=TZ)
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T01:25:00+08:00")
    monkeypatch.setattr(brief, "require_same_day_enabled", lambda: True)
    monkeypatch.setattr(sched, "get_settings", lambda: _sched_settings())
    calls: list[str] = []
    monkeypatch.setattr(brief, "_default_run_claude",
                        lambda p: calls.append(p) or GOOD_LLM)

    # 11:00 手动“立即生成”：跨日口径 → degraded（aihot 12-10 × tr 12-11）
    first = brief.generate(trigger="manual", now=t1100)
    assert first["status"] == "degraded"
    row = brief.get_summary(DAY)
    assert row["meta"]["data_dates"] == {"aihot": "2026-12-10",
                                         "trendradar": DAY}
    assert "过去一日：AI Hot 日报 12-10 + TrendRadar 12-11 快照" in row["body_md"]

    # 15:05 同步后双源当日就绪（AI Hot 12-11 + TR 15:05 快照）
    _seed_aihot(day=DAY, n=3)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T15:05:20+08:00", force=True)
    assert brief.data_readiness(DAY)["status"] == "ready"

    d = sched.summary_watchdog_decision(t1510)
    assert d["run"] is True and d["reason"] == "upgrade_degraded"
    out = sched.run_summary_watchdog_scheduled(t1510)
    assert out["run"] is True and out["reason"] == "upgrade_degraded"
    row = brief.get_summary(DAY)
    assert row["status"] == "ok" and row["mode"] == "llm"
    assert row["meta"]["data_dates"] == {"aihot": DAY, "trendradar": DAY}
    assert row["meta"]["gaps"] == []
    assert row["meta"]["sources"]["trendradar"]["fetched_at"] \
        == f"{DAY}T15:05:20+08:00"
    assert len(calls) == 2            # 1 次 degraded + 1 次升级

    # 之后巡检：已 ok → succeeded，不再重复（不调用模型）
    again = sched.run_summary_watchdog_scheduled(t1520)
    assert again["run"] is False and again["reason"] == "succeeded"
    assert len(calls) == 2


def test_watchdog_degraded_upgrade_is_debounced_after_failure(env, monkeypatch):
    """升级只尝试一次：失败保留 degraded 后，下一次巡检不再反复触发升级。"""
    t1100 = datetime(2026, 12, 11, 11, 0, tzinfo=TZ)
    t1510 = datetime(2026, 12, 11, 15, 10, tzinfo=TZ)
    t1520 = datetime(2026, 12, 11, 15, 20, tzinfo=TZ)
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T01:25:00+08:00")
    monkeypatch.setattr(brief, "require_same_day_enabled", lambda: True)
    monkeypatch.setattr(sched, "get_settings", lambda: _sched_settings())
    first = brief.generate(trigger="manual",
                           run_claude=lambda p: GOOD_LLM, now=t1100)
    assert first["status"] == "degraded"
    _seed_aihot(day=DAY, n=3)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T15:05:20+08:00", force=True)

    calls: list[str] = []

    def boom(prompt):
        calls.append(prompt)
        raise RuntimeError("model offline")

    monkeypatch.setattr(brief, "_default_run_claude", boom)
    out = sched.run_summary_watchdog_scheduled(t1510)
    assert out["run"] is True
    assert len(calls) == 1
    row = brief.get_summary(DAY)
    assert row["status"] == "degraded" and row["mode"] == "llm"  # 旧稿保留

    d2 = sched.summary_watchdog_decision(t1520)
    assert d2["run"] is False and d2["reason"] == "succeeded"
    assert d2.get("upgrade_attempted") is True
    again = sched.run_summary_watchdog_scheduled(t1520)
    assert again["run"] is False
    assert len(calls) == 1


def test_watchdog_2100_missed_records_missing_source_and_latest_dates(env, monkeypatch):
    """验收4：21:00 仍缺 AI Hot 当日 → 只写 state=missed，不写当日稿；
    状态含缺失源与最新数据日。"""
    t2150 = datetime(2026, 12, 11, 21, 50, tzinfo=TZ)
    _seed_aihot(day="2026-12-10", n=2)
    _seed_tr(day=DAY, fetched_at=f"{DAY}T15:05:00+08:00")
    monkeypatch.setattr(brief, "require_same_day_enabled", lambda: True)
    monkeypatch.setattr(sched, "get_settings", lambda: _sched_settings())
    out = sched.run_summary_watchdog_scheduled(t2150)
    assert out["run"] is False and out["reason"] == "missed"
    assert brief.get_summary(DAY) is None
    assert not (env.news / "summary").exists()        # 不写今日稿
    state = store.load_state()["news_summary"]
    assert state["last_status"] == "missed" and state["date"] == DAY
    assert state["missing_sources"] == ["aihot"]
    assert state["data_dates"] == {"aihot": "2026-12-10", "trendradar": DAY}
    assert state["readiness"] == "partial"
    assert "AI Hot" in state["last_error"]
    assert "2026-12-10" in state["last_error"]


def test_manual_historical_force_cross_day_degraded_with_notice(env):
    """手动指定历史日期 force=1：允许跨日生成 degraded，并在 meta/数据口径提示。"""
    _seed_aihot(day="2026-12-10", n=2)
    out = brief.generate("2026-12-10", trigger="manual", force=True,
                         run_claude=lambda p: GOOD_LLM_NO_WORLD, now=NOW)
    assert out["status"] == "degraded" and out["mode"] == "llm"
    assert out["notice"] and "历史日期" in out["notice"]
    row = brief.get_summary("2026-12-10")
    assert row["meta"]["readiness"] == "partial"
    assert row["meta"]["manual"] is True
    assert row["meta"]["notice"]
    assert row["meta"]["data_dates"] == {"aihot": "2026-12-10",
                                         "trendradar": None}
    assert "提示：" in row["body_md"]
