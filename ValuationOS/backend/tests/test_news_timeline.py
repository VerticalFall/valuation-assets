# -*- coding: utf-8 -*-
"""重大事件时间线（PM 6A 后端）离线测试：全部 fake LLM，不联网、不调真实 CLI。

覆盖：表初始化幂等 + 默认实体词表/别名；候选查询（AI Hot 分区、04-22→07-02
AI Hot-only、TrendRadar 别名/company_matches、排除体育娱乐、排除归档源）；批次
切分（同一日期不跨批/窗口上限）；解析与严格校验（证据必在候选、日期范围与最早
证据一致、类型枚举、重要度 1–5、禁 URL/交易词、长度、去重）；幂等/增量/重建/
失败重试/预检失败不写；API 过滤/排序/未知实体/非法参数；脚本 dry-run 计划与参数。
"""
from __future__ import annotations

import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as config
import app.db as db
from app import main as main_module
from app.services import news_brief as brief
from app.services import news_store as store
from app.services import news_timeline as tl

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILD = _load("news_timeline_build_script",
              ROOT / "scripts" / "news_timeline_build.py")


def _ok_preflight():
    return {"ok": True, "code": "ok", "message": "ok",
            "provider_id": "test", "model": "fake-fast"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "timeline.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(brief.ai_providers, "preflight",
                        lambda *a, **k: _ok_preflight())
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path, news=news_dir)


def _seed_aihot(day: str, items: list[dict], *,
                upstream_status: str | None = None):
    if upstream_status is None:
        upstream_status = ("api_backfill" if day < "2026-07-03" else "api_ok")
    store.upsert_digest(
        "aihot", day, title=f"AI HOT 日报 · {day}",
        body_md=f"# AI HOT 日报 · {day}\n\n> lead\n", item_count=len(items),
        parse_status="ok", upstream_status=upstream_status, is_adapter=True,
        items=items)


def _seed_tr(day: str, items: list[dict], *, fetched_at: str | None = None):
    store.upsert_digest(
        "trendradar", day, title=f"TrendRadar 热榜快照 · {day}",
        body_md=f"# TrendRadar 热榜快照 · {day}\n\n> lead\n",
        item_count=len(items), parse_status="ok",
        upstream_status="newsnow_snapshot", fetched_at=fetched_at, items=items)


def _ai(section: str, title: str, summary: str = "摘要", url=None,
        company_matches=None) -> dict:
    return {"section": section, "title": title, "summary": summary,
            "url": url, "platform": "来源", "rank": None,
            "published_time": None,
            "company_matches": company_matches or []}


def _tr(platform: str, title: str, summary=None, url=None, rank: int = 1,
        section: str = "科技", company_matches=None) -> dict:
    return {"section": section, "title": title, "summary": summary,
            "url": url, "platform": platform, "rank": rank,
            "published_time": None,
            "company_matches": company_matches or []}


def _cand(cid: int, day: str, source: str = "aihot", title: str = "标题",
          url=None, priority: int = 0) -> dict:
    return {"id": cid, "date": day, "source": source,
            "section": "模型发布/更新", "title": title, "summary": "摘要",
            "url": url, "priority": priority, "matched": "strong"}


OPENAI = {"entity": "openai", "display_name": "OpenAI", "category": "company"}


def _ev(**over) -> dict:
    ev = {
        "entity": "openai", "date": "2026-12-23", "event_type": "model",
        "importance": 4, "title": "OpenAI 发布新模型",
        "summary": "OpenAI 发布新一代旗舰模型，能力与成本均有显著变化。",
        "evidence_item_ids": [1],
    }
    ev.update(over)
    return ev


def _out(*events) -> str:
    return json.dumps({"events": list(events)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 1) 表初始化幂等 + 默认实体词表
# ---------------------------------------------------------------------------
def test_init_db_idempotent_and_default_entities_seeded(env):
    db.init_db()
    db.init_db()
    ents = tl.list_entities(include_disabled=True)
    keys = [e["entity"] for e in ents]
    assert len(keys) == len(tl.DEFAULT_ENTITIES) == 17
    assert len(set(keys)) == 17
    expected = {
        "openai", "anthropic", "google", "meta", "xai", "microsoft", "nvidia",
        "amd", "apple", "amazon", "deepseek", "qwen", "doubao", "kimi",
        "minimax", "ascend", "hunyuan",
    }
    assert set(keys) == expected
    orders = [e["sort_order"] for e in ents]
    assert orders == sorted(orders)
    for e in ents:
        assert e["display_name"]
        assert e["category"] in tl.ENTITY_CATEGORIES
        assert isinstance(e["aliases"], list) and e["aliases"]
        assert isinstance(e["clues"], list)
        assert e["enabled"] is True
        assert e["event_count"] == 0 and e["latest_date"] is None
    # 表结构：三张新表存在
    with db.connect() as conn:
        names = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert {"news_timeline_entities", "news_timeline_events",
            "news_timeline_windows"} <= names

    # 幂等：用户修改过的实体不被再次 init 覆盖；新增实体保留
    tl.upsert_entity("openai", "OpenAI（自定义）", category="company",
                     aliases=["OpenAI", "开放人工智能"], clues=["ChatGPT"],
                     enabled=True)
    tl.upsert_entity("ai2", "Allen Institute for AI", category="research",
                     aliases=["AI2"], clues=["OLMo"], sort_order=999)
    db.init_db()
    assert len(tl.list_entities(include_disabled=True)) == 18
    assert tl.get_entity("openai")["display_name"] == "OpenAI（自定义）"
    assert tl.get_entity("ai2")["category"] == "research"
    # 禁用后默认列表不返回；显式 resolve 仍可解析（查询历史事件）
    tl.upsert_entity("ai2", "Allen Institute for AI", category="research",
                     aliases=["AI2", "艾伦研究所"], clues=["OLMo"],
                     enabled=False, sort_order=999)
    assert "ai2" not in [e["entity"] for e in tl.list_entities()]
    assert tl.resolve_entity("AI2")["entity"] == "ai2"
    assert "ai2" in [e["entity"]
                     for e in tl.list_entities(include_disabled=True)]
    # upsert_entity 参数校验
    with pytest.raises(ValueError):
        tl.upsert_entity("Bad Key", "x")
    with pytest.raises(ValueError):
        tl.upsert_entity("okkey", "x", category="unknown")


def test_entity_resolution_and_default_aliases(env):
    cases = {
        "openai": "openai", "OpenAI": "openai", "ChatGPT": "openai",
        "anthropic": "anthropic", "Anthropic": "anthropic",
        "Claude": "anthropic",
        "谷歌": "google", "DeepMind": "google", "Alphabet": "google",
        "英伟达": "nvidia", "NVIDIA": "nvidia", "NVDA": "nvidia",
        "英伟达 / NVIDIA": "nvidia",
        "通义千问": "qwen", "Qwen": "qwen",
        "豆包": "doubao", "Kimi": "kimi", "MiniMax": "minimax",
        "昇腾": "ascend", "华为": "ascend",
        "混元": "hunyuan", "腾讯": "hunyuan",
        "苹果": "apple", "Amazon": "amazon", "xAI": "xai", "Grok": "xai",
        "Meta": "meta", "Llama": "meta",
    }
    for needle, key in cases.items():
        ent = tl.resolve_entity(needle)
        assert ent is not None and ent["entity"] == key, needle
    assert tl.resolve_entity("不存在的实体xyz") is None
    assert tl.resolve_entity("") is None and tl.resolve_entity(None) is None
    # DeepMind 并入 google 别名（用户拍板），不是独立实体
    assert "deepmind" not in [e["entity"] for e in tl.list_entities()]
    # 事件类型枚举至少覆盖 9 类
    required = ("model", "product", "funding", "partnership", "regulation",
                "people", "earnings", "security", "research")
    for code in required:
        assert code in tl.EVENT_TYPES and tl.EVENT_TYPE_LABELS[code]
    assert set(tl.EVENT_TYPES) == set(tl.EVENT_TYPE_LABELS)
    assert tl.MIN_DISPLAY_IMPORTANCE == 3


def test_term_regex_word_boundaries():
    meta_rx = tl._term_regex("Meta")
    assert meta_rx.search("Meta 发布新模型")
    assert not meta_rx.search("metadata 与 metaverse")
    gpt_rx = tl._term_regex("GPT")
    assert gpt_rx.search("GPT-5 发布") and gpt_rx.search("GPT4o")
    assert not gpt_rx.search("ChatGPT 新功能")
    amd_rx = tl._term_regex("AMD")
    assert amd_rx.search("AMD 发布 MI400")
    assert not amd_rx.search("RAMDisk 技术")
    cjk = tl._term_regex("英伟达")
    assert cjk.search("英伟达财报超预期")
    assert not cjk.search("英伟")


# ---------------------------------------------------------------------------
# 2) 候选查询
# ---------------------------------------------------------------------------
def test_candidates_cover_aihot_only_era_and_exclude_unrelated(env):
    _seed_aihot("2026-05-10", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-5.5 模型",
            "OpenAI 发布新一代旗舰模型，推理能力提升。",
            url="https://example.com/openai-1"),
        _ai("产品发布/更新", "OpenAI 推出 ChatGPT 新功能",
            "ChatGPT 新增工作区功能。"),
        _ai("行业动态", "Anthropic 与某云厂商达成合作", "某云厂商合作消息。"),
        _ai("技巧与观点", "OpenAI 提示词技巧大全", "教你写提示词。"),
        _ai("论文研究", "OpenAI 发布新基准研究", "论文摘要。"),
    ])
    _seed_aihot("2026-05-11", [
        _ai("行业动态", "健康医疗 AI 合作：OpenAI 与医院共建系统",
            "OpenAI 医疗合作进展。"),
    ])
    _seed_tr("2026-07-10", [
        _tr("财联社热门", "英伟达发布新一代 AI 芯片",
            url="https://example.com/nvda-1", rank=1),
        _tr("微博", "英伟达赞助足球联赛球队引热议", rank=2),
        _tr("百度热搜", "AI 芯片新突破", rank=3,
            company_matches=[{"name": "英伟达", "code": "NVDA"}]),
        _tr("微博", "OpenAI 与 Anthropic 联手推出新标准", rank=4),
        _tr("微博", "一条与 AI 无关的热点", rank=5),
    ])
    # 归档源（daily_picks）不得进入候选
    store.upsert_digest(
        "daily_picks", "2026-05-10", title="每日精选", body_md="# 精选\n",
        item_count=1, upstream_status="ok",
        items=[{"title": "OpenAI 每日精选"}])

    openai = tl.resolve_entity("openai")
    cands = tl.query_candidates(openai, "2026-04-22", "2026-12-23")
    titles = [c["title"] for c in cands]
    assert "OpenAI 发布 GPT-5.5 模型" in titles
    assert "OpenAI 推出 ChatGPT 新功能" in titles
    assert "OpenAI 发布新基准研究" in titles
    assert "OpenAI 提示词技巧大全" not in titles      # 技巧与观点排除
    assert "Anthropic 与某云厂商达成合作" not in titles
    assert "OpenAI 每日精选" not in titles             # 归档源排除
    # 07-03 之前只有 AI Hot 证据：这些日期的候选全部 source=aihot
    assert all(c["source"] == "aihot" for c in cands if c["date"] < "2026-07-03")
    # 07-03 起可含 TrendRadar 证据（如“OpenAI 与 Anthropic 联手推出新标准”）
    assert {c["source"] for c in cands} == {"aihot", "trendradar"}
    # 04-22→07-02 仅 AI Hot 证据，日期如实：含 2026-05-10（< 07-03）
    d510 = [c for c in cands if c["date"] == "2026-05-10"]
    assert len(d510) == 3
    assert all(c["source"] == "aihot" for c in d510)
    assert any(c["date"] == "2026-05-11" for c in cands)
    # AI Hot 不套用世界/宏观排除词：健康/医院不误伤公司新闻
    assert "健康医疗 AI 合作：OpenAI 与医院共建系统" in titles
    # URL 仅保留 http(s)
    by_title = {c["title"]: c for c in cands}
    assert by_title["OpenAI 发布 GPT-5.5 模型"]["url"] == \
        "https://example.com/openai-1"

    # 日期范围过滤
    only_510 = tl.query_candidates(openai, "2026-05-10", "2026-05-10")
    assert {c["date"] for c in only_510} == {"2026-05-10"}
    assert len(only_510) == 3

    # TrendRadar：别名/company_matches 命中 + 排除体育娱乐
    nvidia = tl.resolve_entity("nvidia")
    nv = tl.query_candidates(nvidia, "2026-04-22", "2026-12-23")
    nv_titles = [c["title"] for c in nv]
    assert "英伟达发布新一代 AI 芯片" in nv_titles
    assert "AI 芯片新突破" in nv_titles          # company_matches 命中
    assert "英伟达赞助足球联赛球队引热议" not in nv_titles  # 体育排除
    nv_by_title = {c["title"]: c for c in nv}
    assert nv_by_title["英伟达发布新一代 AI 芯片"]["source"] == "trendradar"
    assert nv_by_title["英伟达发布新一代 AI 芯片"]["section"] == "财联社热门"
    assert nv_by_title["AI 芯片新突破"]["matched"] == "strong"

    # 其他实体：OpenAI/Anthropic 的 TR 标题同时进入各自候选
    anthropic = tl.resolve_entity("anthropic")
    an_titles = [c["title"] for c in
                 tl.query_candidates(anthropic, "2026-07-01", "2026-07-31")]
    assert "OpenAI 与 Anthropic 联手推出新标准" in an_titles


def test_candidates_dedupe_clean_and_prefer_aihot(env):
    _seed_aihot("2026-07-10", [
        _ai("模型发布/更新", "<b>OpenAI</b> 发布同名模型",
            "带 <i>HTML</i> 的摘要 https://bad.example/x 文本。",
            url="javascript:alert(1)"),
        _ai("模型发布/更新", "OpenAI 重复标题", "摘要 A。"),
        _ai("产品发布/更新", "OpenAI 重复标题", "摘要 B（同源同标题去重）。"),
    ])
    _seed_tr("2026-07-10", [
        _tr("财联社热门", "OpenAI 发布同名模型", rank=1),
        _tr("微博", "OpenAI 发布同名模型", rank=2),
        _tr("微博", "Meta 独立新闻", rank=3),
    ])
    openai = tl.resolve_entity("openai")
    cands = tl.query_candidates(openai, "2026-07-10", "2026-07-10")
    titles = [c["title"] for c in cands]
    assert titles.count("OpenAI 重复标题") == 1
    same = [c for c in cands if "发布同名模型" in c["title"]]
    assert len(same) == 1
    assert same[0]["source"] == "aihot"          # 同日期同标题优先 AI Hot
    assert same[0]["title"] == "OpenAI 发布同名模型"   # 去 HTML
    assert "HTML" in same[0]["summary"] and "http" not in same[0]["summary"]
    assert same[0]["url"] is None                 # 非 http(s) 链接丢弃
    meta = tl.resolve_entity("meta")
    mc = tl.query_candidates(meta, "2026-07-10", "2026-07-10")
    assert [c["title"] for c in mc] == ["Meta 独立新闻"]


# ---------------------------------------------------------------------------
# 3) 批次切分
# ---------------------------------------------------------------------------
def test_make_batches_date_disjoint_and_window_limited():
    cands = [
        _cand(1, "2026-12-01", priority=0), _cand(2, "2026-12-01", priority=1),
        _cand(3, "2026-12-02"), _cand(4, "2026-12-05"),
        _cand(5, "2026-12-20"), _cand(6, "2026-12-21"),
    ]
    batches = tl.make_batches(cands, batch_size=3, max_window_days=5)
    spans = [(b["date_from"], b["date_to"], b["count"]) for b in batches]
    assert spans == [("2026-12-01", "2026-12-02", 3),
                     ("2026-12-05", "2026-12-05", 1),
                     ("2026-12-20", "2026-12-21", 2)]
    # 同一日期不跨批；候选不丢不重
    all_dates = [d for b in batches for d in b["dates"]]
    assert len(all_dates) == len(set(all_dates))
    ids = [i for b in batches for i in b["candidate_ids"]]
    assert sorted(ids) == [1, 2, 3, 4, 5, 6]
    # 哈希稳定；候选变化后哈希变化
    assert tl.make_batches(cands, batch_size=3, max_window_days=5)[0][
        "candidate_hash"] == batches[0]["candidate_hash"]
    changed = [dict(c) for c in cands]
    changed[0]["title"] = "标题已变化"
    assert tl.make_batches(changed, batch_size=3, max_window_days=5)[0][
        "candidate_hash"] != batches[0]["candidate_hash"]

    # 单日候选超 batch_size：该日单独成批（不拆分）
    big_day = [_cand(i, "2026-12-10") for i in range(1, 6)] + [
        _cand(9, "2026-12-11")]
    b2 = tl.make_batches(big_day, batch_size=3, max_window_days=30)
    assert [(b["date_from"], b["count"]) for b in b2] == [
        ("2026-12-10", 5), ("2026-12-11", 1)]

    # max_window_days 限制日期跨度
    daily = [_cand(i, f"2026-11-{i:02d}") for i in range(1, 8)]
    b3 = tl.make_batches(daily, batch_size=100, max_window_days=3)
    assert [(b["date_from"], b["date_to"]) for b in b3] == [
        ("2026-11-01", "2026-11-03"), ("2026-11-04", "2026-11-06"),
        ("2026-11-07", "2026-11-07")]
    assert tl.make_batches([]) == []


# ---------------------------------------------------------------------------
# 4) 解析与严格校验
# ---------------------------------------------------------------------------
def test_parse_valid_fenced_empty_and_derived_fields():
    cands = [
        _cand(1, "2026-12-23", "aihot", title="OpenAI 发布 GPT-5.5",
              url="https://example.com/1"),
        _cand(2, "2026-12-24", "aihot", title="OpenAI 发布产品",
              url="https://example.com/2"),
        _cand(3, "2026-12-24", "trendradar", title="OpenAI 热榜新闻",
              url="javascript:alert(1)"),
    ]
    events, problem = tl.parse_llm_output(
        _out(_ev()),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None and len(events) == 1
    e = events[0]
    assert e["entity"] == "openai" and e["entity_kind"] == "company"
    assert e["date"] == "2026-12-23" and e["source_date"] == "2026-12-23"
    assert e["source"] == "aihot" and e["url"] == "https://example.com/1"
    assert e["evidence_item_ids"] == [1]
    assert e["event_type"] == "model" and e["importance"] == 4

    # ```json 围栏与前后缀文字均可解析
    fenced = "好的，以下是结果：\n```json\n" + _out(_ev()) + "\n```\n"
    events, problem = tl.parse_llm_output(
        fenced, entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None and len(events) == 1

    # 空事件数合法
    events, problem = tl.parse_llm_output(
        '{"events": []}', entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None and events == []

    # 数字字符串证据 id 接受；HTML 被清理；importance 1..5 均接受
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids=["1"], importance=1,
                 title="<b>OpenAI 发布</b>", summary="<i>摘要</i>内容：模型发布与影响。")),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None
    assert events[0]["evidence_item_ids"] == [1]
    assert events[0]["importance"] == 1
    assert events[0]["title"] == "OpenAI 发布"
    assert events[0]["summary"] == "摘要 内容：模型发布与影响。"

    # 多源证据：source/source_date/url 由主证据推导（同日 aihot 优先于 trendradar）
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-24", evidence_item_ids=[3, 2])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None
    e = events[0]
    assert e["source"] == "aihot"                 # 主证据 = aihot（同日优先）
    assert e["source_date"] == "2026-12-24"
    assert e["evidence_item_ids"] == [2, 3]
    assert e["url"] == "https://example.com/2"    # aihot 主证据
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-24", evidence_item_ids=[3])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None
    assert events[0]["source"] == "trendradar"
    assert events[0]["url"] is None               # javascript: 链接绝不透传

    # research 类别实体：entity_kind 写入快照
    ai2 = {"entity": "ai2", "display_name": "AI2", "category": "research"}
    ev = _ev(entity="ai2", date="2026-12-23", evidence_item_ids=[1])
    events, problem = tl.parse_llm_output(
        _out(ev), entity=ai2, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None and events[0]["entity_kind"] == "research"


def test_parse_rejects_evidence_not_in_input():
    cands = [_cand(1, "2026-12-23")]
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids=[999])), entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert events is None and "不在输入候选" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids=[])), entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert events is None and "非空数组" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids=["abc"])), entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert events is None and "非法 id" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids=[True])), entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert events is None and "非法 id" in problem
    # 证据非数组
    events, problem = tl.parse_llm_output(
        _out(_ev(evidence_item_ids="1")), entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert events is None and "非空数组" in problem


def test_parse_rejects_date_mismatch_out_of_range_and_bad_format():
    cands = [_cand(1, "2026-12-20"), _cand(2, "2026-12-23")]
    # date 与引用证据日期不一致（晚于证据日）
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-23", evidence_item_ids=[1])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-20", date_to="2026-12-23")
    assert events is None and "最早日期" in problem
    # 早于证据日
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-20", evidence_item_ids=[2])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-20", date_to="2026-12-23")
    assert events is None and "最早日期" in problem
    # 越界：批次范围外（即便候选里不含该日）
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-30", evidence_item_ids=[1])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-20", date_to="2026-12-23")
    assert events is None and "超出批次范围" in problem
    # 非法格式
    for bad in ("2026/12/23", "2026-13-01", "20261223", 20261223, None):
        events, problem = tl.parse_llm_output(
            _out(_ev(date=bad)), entity=OPENAI, candidates=cands,
            date_from="2026-12-20", date_to="2026-12-23")
        assert events is None and "date 非法" in problem, bad
    # 多证据跨日：允许的映射 = 事件日期取引用证据的最早日期
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-23", evidence_item_ids=[1, 2])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-20", date_to="2026-12-23")
    assert events is None
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-20", evidence_item_ids=[1, 2])),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-20", date_to="2026-12-23")
    assert problem is None and events[0]["date"] == "2026-12-20"
    assert events[0]["source_date"] == "2026-12-20"
    assert events[0]["evidence_item_ids"] == [1, 2]


def test_parse_rejects_bad_type_importance_entity_and_fields():
    cands = [_cand(1, "2026-12-23")]
    kw = dict(entity=OPENAI, candidates=cands,
              date_from="2026-12-23", date_to="2026-12-23")

    events, problem = tl.parse_llm_output(_out(_ev(event_type="ipo")), **kw)
    assert events is None and "event_type 非法" in problem
    events, problem = tl.parse_llm_output(_out(_ev(event_type=1)), **kw)
    assert events is None and "event_type 非法" in problem

    for bad_imp in (0, 6, -1, "4", 4.0, True, None):
        events, problem = tl.parse_llm_output(_out(_ev(importance=bad_imp)), **kw)
        assert events is None and "importance" in problem, bad_imp
    for good_imp in (1, 3, 5):
        events, problem = tl.parse_llm_output(_out(_ev(importance=good_imp)), **kw)
        assert problem is None, good_imp

    events, problem = tl.parse_llm_output(_out(_ev(entity="google")), **kw)
    assert events is None and "entity 与输入实体不一致" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(entity="Anthropic")),
        entity={"entity": "anthropic", "display_name": "Anthropic",
                "category": "company"},
        candidates=cands, date_from="2026-12-23", date_to="2026-12-23")
    assert problem is None

    # 多余字段（如 url/source）一律拒绝（防模型伪造链接/来源）
    events, problem = tl.parse_llm_output(
        _out(_ev(url="evil.example/x")), **kw)
    assert events is None and "多余字段" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(source="trendradar")), **kw)
    assert events is None and "多余字段" in problem
    # 缺字段
    ev = _ev()
    del ev["summary"]
    events, problem = tl.parse_llm_output(_out(ev), **kw)
    assert events is None and "缺少字段" in problem
    # 顶层多余字段 / events 非数组 / 非对象
    text = json.dumps({"events": [], "note": "extra"}, ensure_ascii=False)
    events, problem = tl.parse_llm_output(text, **kw)
    assert events is None and "多余字段" in problem
    events, problem = tl.parse_llm_output('{"events": {}}', **kw)
    assert events is None and "应为数组" in problem
    events, problem = tl.parse_llm_output('[]', **kw)
    assert events is None and "顶层应为对象" in problem
    events, problem = tl.parse_llm_output(
        _out("not-an-object"), **kw)
    assert events is None and "应为对象" in problem

    # 长度限制
    events, problem = tl.parse_llm_output(
        _out(_ev(title="长" * (tl.MAX_EVENT_TITLE_CHARS + 1))), **kw)
    assert events is None and "title 超过长度上限" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(summary="长" * (tl.MAX_EVENT_SUMMARY_CHARS + 1))), **kw)
    assert events is None and "summary 超过长度上限" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(summary="短")), **kw)
    assert events is None and "summary 过短" in problem

    # 单批事件数上限
    many = [_ev(title=f"OpenAI 事件{i}") for i in
            range(tl.MAX_EVENTS_PER_BATCH + 1)]
    events, problem = tl.parse_llm_output(_out(*many), **kw)
    assert events is None and "单批事件数超过上限" in problem


def test_parse_rejects_urls_trading_terms_and_bad_json():
    cands = [_cand(1, "2026-12-23")]
    kw = dict(entity=OPENAI, candidates=cands,
              date_from="2026-12-23", date_to="2026-12-23")

    events, problem = tl.parse_llm_output(
        _out(_ev(summary="OpenAI 发布新模型详见 http://evil.example/x 页面。")), **kw)
    assert events is None and "外链" in problem
    events, problem = tl.parse_llm_output(
        _out(_ev(title="OpenAI 新模型目标价上调")), **kw)
    assert events is None and "交易指令词" in problem
    for term in ("买入", "卖出", "加仓", "减仓", "目标价", "抄底", "逃顶",
                 "建议买入", "建议卖出", "强烈推荐", "仓位建议"):
        events, problem = tl.parse_llm_output(
            _out(_ev(summary=f"OpenAI 发布新模型，市场{term}情绪明显。")), **kw)
        assert events is None and "交易指令词" in problem, term

    events, problem = tl.parse_llm_output("not json at all", **kw)
    assert events is None and "JSON" in problem
    events, problem = tl.parse_llm_output('{"events": [', **kw)
    assert events is None and "解析失败" in problem
    events, problem = tl.parse_llm_output("   ", **kw)
    assert events is None and "为空" in problem
    events, problem = tl.parse_llm_output("x" * (tl.MAX_OUTPUT_CHARS + 1), **kw)
    assert events is None and "超过长度上限" in problem


def test_parse_dedupes_same_date_title_keeps_other_dates():
    cands = [_cand(1, "2026-12-23"), _cand(2, "2026-12-24")]
    events, problem = tl.parse_llm_output(
        _out(
            _ev(title="OpenAI 发布 GPT-5.5"),
            _ev(title="OpenAI  发布  GPT-5.5"),      # 空白差异 → 视为重复
            _ev(date="2026-12-24", title="OpenAI 发布 GPT-5.5",
                evidence_item_ids=[2]),              # 不同日期不算重复
        ),
        entity=OPENAI, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-24")
    assert problem is None
    assert len(events) == 2
    assert [e["date"] for e in events] == ["2026-12-23", "2026-12-24"]
    assert events[0]["evidence_item_ids"] == [1]


# ---------------------------------------------------------------------------
# 5) 入库 / 幂等 / 增量 / 失败 / 预检 / dry-run
# ---------------------------------------------------------------------------
def _fake_one_event(calls: list[str] | None = None, title_prefix: str = "重大事件"):
    """假 LLM：每批取最早候选生成 1 条合法事件（确定性、可计数）。"""
    def fake(prompt: str) -> str:
        if calls is not None:
            calls.append(prompt)
        m = re.search(r'"entity":"([a-z0-9_]+)"', prompt)
        key = m.group(1) if m else ""
        cands = re.findall(
            r"^- id=(\d+) \| date=(\d{4}-\d{2}-\d{2}) \| source=([a-z]+) \|",
            prompt, re.M)
        if not cands:
            return json.dumps({"events": []}, ensure_ascii=False)
        cid, day, _src = cands[0]
        return json.dumps({"events": [{
            "entity": key, "date": day, "event_type": "model",
            "importance": 4, "title": f"{title_prefix}{cid}",
            "summary": f"基于候选条目 {cid} 的重大事件摘要，包含关键进展与影响。",
            "evidence_item_ids": [int(cid)],
        }]}, ensure_ascii=False)
    return fake


def _seed_basic_history():
    _seed_aihot("2026-05-10", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-5.5 模型",
            "OpenAI 发布新一代旗舰模型。"),
        _ai("模型发布/更新", "Anthropic 发布 Claude 新版本",
            "Anthropic 发布 Claude 新模型。"),
    ])
    _seed_aihot("2026-12-23", [
        _ai("产品发布/更新", "OpenAI 推出 ChatGPT 新功能",
            "ChatGPT 新增智能体功能。"),
        _ai("模型发布/更新", "Anthropic 发布 Claude 4.8",
            "Anthropic 发布新模型。"),
    ])
    _seed_tr("2026-12-23", [
        _tr("财联社热门", "英伟达发布新一代 AI 芯片",
            url="https://example.com/nvda", rank=1),
    ])


def _events_rows(entity: str | None = None):
    with db.connect() as conn:
        if entity:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM news_timeline_events WHERE entity=? ORDER BY date, id",
                (entity,)).fetchall()]
        return [dict(r) for r in conn.execute(
            "SELECT * FROM news_timeline_events ORDER BY entity, date, id").fetchall()]


def _windows_rows():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM news_timeline_windows ORDER BY entity, window_from, window_to"
        ).fetchall()]


def test_run_timeline_apply_idempotent_rebuild_and_evidence_join(env):
    _seed_basic_history()
    calls: list[str] = []
    out = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "anthropic", "nvidia"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(calls), preflight=_ok_preflight,
        model="fake-fast")
    assert out["status"] == "succeeded" and out["exit_code"] == 0, out
    assert out["counts"]["entities"] == 3
    assert out["counts"]["batches"] == 3
    assert out["counts"]["processed_batches"] == 3
    assert out["counts"]["skipped_batches"] == 0
    assert out["counts"]["events"] == 3
    assert len(calls) == 3

    rows = _events_rows()
    assert len(rows) == 3
    by_entity = {r["entity"]: r for r in rows}
    # 04-22→07-02 仅 AI Hot：openai/anthropic 事件日期 2026-05-10，source=aihot
    assert by_entity["openai"]["date"] == "2026-05-10"
    assert by_entity["openai"]["source"] == "aihot"
    assert by_entity["openai"]["source_date"] == "2026-05-10"
    assert by_entity["anthropic"]["date"] == "2026-05-10"
    assert by_entity["nvidia"]["date"] == "2026-12-23"
    assert by_entity["nvidia"]["source"] == "trendradar"
    assert by_entity["nvidia"]["url"] == "https://example.com/nvda"
    assert by_entity["openai"]["prompt_version"] == tl.PROMPT_VERSION
    assert by_entity["openai"]["model"] == "fake-fast"
    # 证据 100% 命中 news_items
    with db.connect() as conn:
        item_ids = {r["id"] for r in conn.execute("SELECT id FROM news_items")}
    for r in rows:
        ev_ids = json.loads(r["evidence_item_ids"])
        assert ev_ids and all(i in item_ids for i in ev_ids)
        assert r["event_type"] in tl.EVENT_TYPES
        assert 1 <= r["importance"] <= 5
    wins = _windows_rows()
    assert len(wins) == 3 and all(w["status"] == "ok" for w in wins)
    assert all(w["event_count"] == 1 for w in wins)

    # 重复运行：窗口台账命中（候选哈希 + prompt 版本）→ 全部 skipped，不调 LLM
    first_ids = sorted(r["id"] for r in rows)
    calls2: list[str] = []
    out2 = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "anthropic", "nvidia"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(calls2), preflight=_ok_preflight,
        model="fake-fast")
    assert out2["status"] == "succeeded" and out2["exit_code"] == 0
    assert out2["counts"]["processed_batches"] == 0
    assert out2["counts"]["skipped_batches"] == 3
    assert out2["counts"]["events"] == 0
    assert calls2 == []
    assert sorted(r["id"] for r in _events_rows()) == first_ids

    # --rebuild：重跑并事务替换，不产生重复
    calls3: list[str] = []
    out3 = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "anthropic", "nvidia"],
        apply=True, rebuild=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(calls3, title_prefix="重建事件"),
        preflight=_ok_preflight, model="fake-fast")
    assert out3["status"] == "succeeded" and len(calls3) == 3
    assert out3["counts"]["processed_batches"] == 3
    assert out3["counts"]["events"] == 3
    assert out3["counts"]["removed_events"] == 3
    rows3 = _events_rows()
    assert len(rows3) == 3
    assert all(r["title"].startswith("重建事件") for r in rows3)
    assert sorted(r["id"] for r in rows3) != first_ids
    with db.connect() as conn:
        dup = conn.execute(
            "SELECT COUNT(*) AS n FROM (SELECT entity, date, title, COUNT(*) c "
            "FROM news_timeline_events GROUP BY entity, date, title HAVING c > 1)"
        ).fetchone()["n"]
    assert dup == 0


def test_run_timeline_incremental_single_day_keeps_history(env):
    _seed_basic_history()
    out = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "anthropic"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(), preflight=_ok_preflight, model="fake-fast")
    assert out["status"] == "succeeded"
    before = _events_rows("openai")
    assert len(before) == 1 and before[0]["date"] == "2026-05-10"
    an_before = _events_rows("anthropic")

    # 新增一天数据（12-24），只构建该日 → 仅新增 12-24 事件，不改历史
    _seed_aihot("2026-12-24", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-6 预览版",
            "OpenAI 发布新模型预览。"),
    ])
    calls: list[str] = []
    out2 = tl.run_timeline(
        "2026-12-24", "2026-12-24", ["openai"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(calls), preflight=_ok_preflight,
        model="fake-fast")
    assert out2["status"] == "succeeded"
    assert out2["counts"]["batches"] == 1
    assert out2["counts"]["processed_batches"] == 1
    assert out2["counts"]["events"] == 1
    assert len(calls) == 1
    after = _events_rows("openai")
    assert len(after) == 2
    assert after[0]["id"] == before[0]["id"] and after[0]["date"] == "2026-05-10"
    assert after[1]["date"] == "2026-12-24"
    assert json.loads(after[1]["evidence_item_ids"])
    assert _events_rows("anthropic") == an_before    # 其他实体历史未动
    # 已有窗口台账未被改写；新增一个 12-24 窗口
    wins = [w for w in _windows_rows() if w["entity"] == "openai"]
    assert sorted((w["window_from"], w["window_to"]) for w in wins) == [
        ("2026-05-10", "2026-12-23"), ("2026-12-24", "2026-12-24")]

    # 重复该日增量：窗口命中 → skipped
    out3 = tl.run_timeline(
        "2026-12-24", "2026-12-24", ["openai"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(), preflight=_ok_preflight, model="fake-fast")
    assert out3["counts"]["skipped_batches"] == 1
    assert out3["counts"]["processed_batches"] == 0


def test_run_timeline_failure_keeps_old_events_and_retries(env):
    _seed_basic_history()
    out = tl.run_timeline(
        "2026-12-23", "2026-12-23", ["openai"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(), preflight=_ok_preflight, model="fake-fast")
    assert out["status"] == "succeeded"
    old = _events_rows("openai")
    assert len(old) == 1
    old_id = old[0]["id"]

    # 模型给出非法证据 id（不在输入候选）→ 整批拒绝；不写事件、不动旧事件
    def bad_llm(prompt: str) -> str:
        return _out(_ev(
            date="2026-12-23", evidence_item_ids=[99999],
            title="伪造事件"))

    out_bad = tl.run_timeline(
        "2026-12-23", "2026-12-23", ["openai"],
        apply=True, rebuild=True, batch_size=40, max_window_days=400,
        run_llm=bad_llm, preflight=_ok_preflight, retries=1,
        model="fake-fast")
    assert out_bad["status"] == "failed" and out_bad["exit_code"] == 1
    assert out_bad["counts"]["failed_batches"] == 1
    assert out_bad["failed"] and "不在输入候选" in out_bad["failed"][0]["error"]
    assert out_bad["failed"][0]["attempts"] == 2       # retries=1 → 2 次尝试
    assert [r["id"] for r in _events_rows("openai")] == [old_id]   # 旧事件保留
    win = [w for w in _windows_rows()
           if w["entity"] == "openai" and w["window_from"] == "2026-12-23"][0]
    assert win["status"] == "failed" and win["error"]

    # 非 rebuild 重跑：failed 窗口不跳过；模型恢复后成功替换
    calls: list[str] = []
    out_ok = tl.run_timeline(
        "2026-12-23", "2026-12-23", ["openai"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(calls, title_prefix="恢复事件"),
        preflight=_ok_preflight, model="fake-fast")
    assert out_ok["status"] == "succeeded"
    assert out_ok["counts"]["processed_batches"] == 1
    assert len(calls) == 1
    rows = _events_rows("openai")
    assert len(rows) == 1 and rows[0]["title"].startswith("恢复事件")
    assert rows[0]["id"] != old_id
    win2 = [w for w in _windows_rows()
            if w["entity"] == "openai" and w["window_from"] == "2026-12-23"][0]
    assert win2["status"] == "ok"


def test_run_timeline_preflight_failure_writes_nothing_no_llm(env):
    _seed_basic_history()
    calls: list[str] = []

    def fake_llm(prompt: str) -> str:
        calls.append(prompt)
        return _out()

    out = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai"],
        apply=True, run_llm=fake_llm,
        preflight=lambda: {"ok": False, "code": "auth_unavailable",
                           "message": "未登录", "model": None},
        model="fake-fast")
    assert out["status"] == "preflight_failed" and out["exit_code"] == 3
    assert calls == []
    assert _events_rows() == []
    assert _windows_rows() == []


def test_run_timeline_dry_run_is_offline_and_reports_plan(env):
    _seed_basic_history()

    def boom(*a, **k):
        raise AssertionError("dry-run 不得调用模型/预检")

    out = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "nvidia"],
        apply=False, batch_size=40, max_window_days=400,
        run_llm=boom, preflight=boom)
    assert out["status"] == "dry-run" and out["exit_code"] == 0
    assert out["totals"]["entities"] == 2
    assert out["totals"]["candidates"] == 3          # openai 2 + nvidia 1
    assert out["totals"]["batches"] == 2
    assert out["totals"]["planned_calls"] == 2
    assert out["totals"]["skipped_batches"] == 0
    assert out["totals"]["existing_events"] == 0
    ent = {e["entity"]: e for e in out["entities"]}
    assert ent["openai"]["candidates"] == 2
    assert ent["openai"]["batches"][0]["date_from"] == "2026-05-10"
    assert ent["openai"]["batches"][0]["date_to"] == "2026-12-23"
    assert ent["openai"]["batches"][0]["skip"] is False
    assert ent["nvidia"]["batches"][0]["date_from"] == "2026-12-23"
    assert _events_rows() == [] and _windows_rows() == []

    plan_out = tl.format_plan(out)
    assert plan_out["mode"] == "dry-run"
    assert plan_out["totals"]["planned_calls"] == 2
    assert plan_out["entities"][0]["windows"][0]["candidates"] in (1, 2)
    assert "candidate_hash" not in json.dumps(plan_out["entities"])

    # 构建后 dry-run 应显示 skipped / planned_calls=0
    tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "nvidia"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=_fake_one_event(), preflight=_ok_preflight, model="fake-fast")
    out2 = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "nvidia"],
        apply=False, batch_size=40, max_window_days=400,
        run_llm=boom, preflight=boom)
    assert out2["totals"]["skipped_batches"] == 2
    assert out2["totals"]["planned_calls"] == 0
    assert out2["totals"]["existing_events"] == 2


def test_run_timeline_consecutive_failures_abort(env):
    _seed_basic_history()
    calls: list[str] = []

    def bad_llm(prompt: str) -> str:
        calls.append(prompt)
        return "not json"

    out = tl.run_timeline(
        "2026-04-22", "2026-12-23", ["openai", "anthropic", "nvidia"],
        apply=True, batch_size=40, max_window_days=400,
        run_llm=bad_llm, preflight=_ok_preflight, retries=0,
        max_consecutive_failures=1, model="fake-fast")
    assert out["aborted"] is True
    assert out["counts"]["failed_batches"] == 1
    assert out["counts"]["processed_batches"] == 0
    assert len(calls) == 1                       # 第一批失败即中止
    assert out["status"] == "aborted" and out["exit_code"] == 1
    assert _events_rows() == []


def test_run_timeline_usage_errors(env):
    _seed_basic_history()
    out = tl.run_timeline("2026-12-23", "2026-12-23", ["no-such-entity"],
                          apply=False)
    assert out["status"] == "usage_error" and out["exit_code"] == 2
    out = tl.run_timeline("2026-12-30", "2026-12-01", ["openai"], apply=False)
    assert out["status"] == "usage_error" and out["exit_code"] == 2
    out = tl.run_timeline("2026/12/23", "2026-12-23", ["openai"], apply=False)
    assert out["status"] == "usage_error" and out["exit_code"] == 2
    with pytest.raises(ValueError):
        tl.parse_range("2025-01-01", "2026-12-31")   # > 400 天


def test_store_batch_result_guards_missing_evidence_and_replaces(env):
    _seed_aihot("2026-12-23", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-5.5 模型", "摘要。")])
    entity = tl.resolve_entity("openai")
    cands = tl.query_candidates(entity, "2026-12-23", "2026-12-23")
    assert len(cands) == 1
    batch = tl.make_batches(cands)[0]
    events, problem = tl.parse_llm_output(
        _out(_ev(date="2026-12-23",
                 evidence_item_ids=[cands[0]["id"]])),
        entity=entity, candidates=cands,
        date_from="2026-12-23", date_to="2026-12-23")
    assert problem is None
    stored = tl._store_batch_result(entity, batch, events, model="fake")
    assert stored == {"inserted": 1, "removed": 0}
    rows = _events_rows("openai")
    assert len(rows) == 1 and rows[0]["entity_kind"] == "company"

    # 直接构造指向不存在 news_items 的证据：入库层再次防御 → TimelineError
    fake_event = dict(events[0], evidence_item_ids=[999999],
                      title="不存在证据事件")
    with pytest.raises(tl.TimelineError):
        tl._store_batch_result(entity, batch, [fake_event], model="fake")
    # 事务回滚：旧事件仍在，窗口保持 ok
    assert len(_events_rows("openai")) == 1
    assert _windows_rows()[0]["status"] == "ok"

    # 正常替换：先删窗口内旧事件再插入
    new_event = dict(events[0], title="替换后的事件")
    stored2 = tl._store_batch_result(entity, batch, [new_event], model="fake")
    assert stored2 == {"inserted": 1, "removed": 1}
    rows2 = _events_rows("openai")
    assert len(rows2) == 1 and rows2[0]["title"] == "替换后的事件"


# ---------------------------------------------------------------------------
# 5.5) 每日增量计划/状态（只读；Q2：ok 窗口不因候选哈希变化重建）
# ---------------------------------------------------------------------------
def _snapshot_timeline_db():
    with db.connect() as conn:
        return {
            "events": [tuple(r) for r in conn.execute(
                "SELECT id, entity, date, title, updated_at "
                "FROM news_timeline_events ORDER BY id").fetchall()],
            "windows": [tuple(r) for r in conn.execute(
                "SELECT entity, window_from, window_to, status, processed_at "
                "FROM news_timeline_windows ORDER BY entity, window_from, window_to"
            ).fetchall()],
            "items": int(conn.execute(
                "SELECT COUNT(*) AS n FROM news_items").fetchone()["n"]),
            "entities": [tuple(r) for r in conn.execute(
                "SELECT entity, enabled, updated_at FROM news_timeline_entities "
                "ORDER BY entity").fetchall()],
            "summaries": [tuple(r) for r in conn.execute(
                "SELECT date, status, mode, generated_at "
                "FROM news_summaries ORDER BY date").fetchall()],
        }


def _insert_summary(day: str, *, mode: str = "llm", status: str = "ok"):
    ts = f"{day}T09:01:00+08:00"
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO news_summaries"
            "(date,status,mode,model,trigger,generated_at,updated_at,error,"
            " body_md,meta_json,input_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (day, status, mode, "fake", "auto", ts, ts, None, "# s", "{}", "{}"))


def test_plan_day_pending_read_only_and_no_candidate_entities_ignored(env):
    _seed_aihot("2026-12-24", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-6 预览版", "OpenAI 新模型。"),
        _ai("模型发布/更新", "Anthropic 发布 Claude 新版本", "Claude 更新。"),
    ])
    _seed_tr("2026-12-24", [
        _tr("财联社热门", "英伟达发布新一代 AI 芯片", rank=1),
    ])
    before = _snapshot_timeline_db()
    plan = tl.plan_day("2026-12-24")
    assert plan["day"] == "2026-12-24"
    assert plan["planned_calls"] == 3
    assert plan["entities_pending"] == ["openai", "anthropic", "nvidia"]
    assert plan["entities_failed"] == [] and plan["entities_done"] == []
    assert plan["candidates_today"] == 3
    assert plan["events_today"] == 0 and plan["windows_ok"] == 0
    assert plan["last_built_at"] is None and plan["last_error"] is None
    # 无候选主体不算待建（17 启用 - 3 有候选 = 14）
    assert len(plan["entities_no_candidates"]) == 14
    assert "google" in plan["entities_no_candidates"]
    assert "google" not in plan["entities_pending"]
    detail = {e["entity"]: e for e in plan["entities"]}
    assert detail["openai"]["candidates"] == 1 and detail["openai"]["pending"] is True
    assert detail["google"]["candidates"] == 0 and detail["google"]["pending"] is False

    now = datetime(2026, 12, 24, 10, 0, tzinfo=tl.TZ)
    st = tl.status_payload("2026-12-24", now=now)
    for key in ("day", "state", "planned_calls", "entities_pending",
                "entities_failed", "events_today", "last_built_at",
                "last_error", "enabled", "running", "summary", "entities"):
        assert key in st, key
    # 当日总结缺失 → waiting_summary（不自动构建）
    assert st["state"] == "waiting_summary"
    assert st["summary"]["ready"] is False
    assert st["planned_calls"] == 3
    assert _snapshot_timeline_db() == before      # plan_day/status_payload 只读

    _insert_summary("2026-12-24")
    before2 = _snapshot_timeline_db()
    st2 = tl.status_payload("2026-12-24", now=now)
    assert st2["state"] == "pending" and st2["summary"]["ready"] is True
    assert st2["entities_pending"] == ["openai", "anthropic", "nvidia"]
    assert st2["planned_calls"] == 3 and st2["events_today"] == 0
    # 09:00 前 / 21:00 起（含 21:00 整）→ before_window / after_window
    assert tl.status_payload(
        "2026-12-24", now=datetime(2026, 12, 24, 8, 50, tzinfo=tl.TZ)
    )["state"] == "before_window"
    assert tl.status_payload(
        "2026-12-24", now=datetime(2026, 12, 24, 21, 0, tzinfo=tl.TZ)
    )["state"] == "after_window"
    assert _snapshot_timeline_db() == before2     # 总结就绪后的状态查询同样只读


def test_plan_day_failed_window_is_pending_with_error(env):
    _seed_aihot("2026-12-24", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-6 预览版", "OpenAI 新模型。"),
    ])
    _insert_summary("2026-12-24")
    entity = tl.resolve_entity("openai")
    batch = tl.make_batches(
        tl.query_candidates(entity, "2026-12-24", "2026-12-24"))[0]
    tl._mark_window_failed("openai", batch, error="模型输出 JSON 解析失败：boom")
    plan = tl.plan_day("2026-12-24")
    assert plan["planned_calls"] == 1
    assert plan["entities_pending"] == ["openai"]
    assert plan["entities_failed"] == ["openai"]
    assert plan["windows_failed"] == 1 and plan["windows_ok"] == 0
    assert "boom" in plan["last_error"]
    st = tl.status_payload("2026-12-24",
                           now=datetime(2026, 12, 24, 10, 0, tzinfo=tl.TZ))
    assert st["state"] == "failed"
    assert "boom" in st["last_error"]
    assert st["entities_pending"] == ["openai"]
    assert st["entities_failed"] == ["openai"]


def test_plan_day_ok_window_done_even_when_candidate_hash_changes_q2(env):
    _seed_aihot("2026-12-24", [
        _ai("模型发布/更新", "OpenAI 发布 GPT-6 预览版", "OpenAI 新模型。"),
    ])
    out = tl.run_timeline(
        "2026-12-24", "2026-12-24", ["openai"], apply=True,
        run_llm=_fake_one_event(), preflight=_ok_preflight, model="fake-fast")
    assert out["status"] == "succeeded"
    _insert_summary("2026-12-24")
    now = datetime(2026, 12, 24, 16, 0, tzinfo=tl.TZ)
    st = tl.status_payload("2026-12-24", now=now)
    assert st["state"] == "done"
    assert st["planned_calls"] == 0 and st["entities_pending"] == []
    assert st["events_today"] == 1 and st["windows_ok"] == 1
    assert st["last_built_at"]
    # 模拟下午 15:05 刷新：同日条目被替换（id 变化）→ 候选哈希变化
    store.upsert_digest(
        "aihot", "2026-12-24", title="AI HOT 日报 · 2026-12-24（下午刷新）",
        body_md="# AI HOT 日报 · 2026-12-24（下午刷新）\n\n> lead\n",
        item_count=1, parse_status="ok", upstream_status="api_ok",
        is_adapter=True, force=True,
        items=[_ai("模型发布/更新", "OpenAI 发布 GPT-6 预览版（下午更新）",
                   "OpenAI 新模型（刷新）。")])
    entity = tl.resolve_entity("openai")
    cands = tl.query_candidates(entity, "2026-12-24", "2026-12-24")
    assert len(cands) == 1
    win = [w for w in _windows_rows() if w["entity"] == "openai"][0]
    assert win["status"] == "ok"
    assert tl._candidate_hash(cands) != win["candidate_hash"]   # 哈希确实变了
    # Q2：已 ok 主体仍算 done，不重建（看门狗按 ok 窗口语义，不看哈希）
    plan2 = tl.plan_day("2026-12-24")
    assert plan2["planned_calls"] == 0
    assert plan2["entities_pending"] == [] and plan2["entities_done"] == ["openai"]
    st2 = tl.status_payload("2026-12-24", now=now)
    assert st2["state"] == "done" and st2["planned_calls"] == 0
    assert st2["events_today"] == 1
    # 对照：plan_timeline 的候选哈希 skip 语义会认为需重跑（故看门狗不复用它）
    assert tl.plan_timeline(
        "2026-12-24", "2026-12-24", ["openai"])["totals"]["planned_calls"] == 1


def test_plan_day_status_running_disabled_no_candidates_and_invalid(env, monkeypatch):
    now = datetime(2026, 12, 24, 10, 0, tzinfo=tl.TZ)
    st = tl.status_payload("2026-12-24", now=now)
    assert st["state"] == "no_candidates"       # 无候选、无窗口/事件
    assert st["planned_calls"] == 0
    # running：进程内时间线构建锁被占用
    tl._RUN_LOCK.acquire()
    try:
        assert tl.is_running() is True
        assert tl.status_payload("2026-12-24", now=now)["state"] == "running"
    finally:
        tl._RUN_LOCK.release()
    assert tl.is_running() is False
    # disabled：总结开关关闭 → 跟随 summary 开关
    monkeypatch.setattr(tl, "get_settings", lambda: SimpleNamespace(
        news_enabled=True, news_summary_enabled=False))
    st_dis = tl.status_payload("2026-12-24", now=now)
    assert st_dis["state"] == "disabled" and st_dis["enabled"] is False
    monkeypatch.setattr(tl, "get_settings", lambda: SimpleNamespace(
        news_enabled=False, news_summary_enabled=True))
    assert tl.status_payload("2026-12-24", now=now)["state"] == "disabled"
    with pytest.raises(ValueError):
        tl.plan_day("2026/12/24")
    with pytest.raises(ValueError):
        tl.status_payload("not-a-day", now=now)


# ---------------------------------------------------------------------------
# 6) 只读 API
# ---------------------------------------------------------------------------
def _insert_event(entity: str, day: str, *, etype: str = "model",
                  importance: int = 4, title: str = "测试事件",
                  summary: str = "测试事件摘要内容足够长，包含关键进展。",
                  evidence=(1,), source: str = "aihot", url=None):
    ts = tl.now_iso()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO news_timeline_events"
            "(entity, entity_kind, date, event_type, importance, title, summary, "
            " source, source_date, evidence_item_ids, url, model, prompt_version, "
            " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (entity, "company", day, etype, importance, title, summary,
             source, day, json.dumps(list(evidence)), url, "fake-model",
             tl.PROMPT_VERSION, ts, ts))


@pytest.fixture()
def api_env(env, monkeypatch):
    from app.routers import system as system_module
    from app.routers import news as news_router
    monkeypatch.setattr(system_module, "_apply_scheduler",
                        lambda task: None)
    monkeypatch.setattr(news_router.news_scheduler, "scheduler_status",
                        lambda *a, **k: {})
    monkeypatch.setattr(news_router.news_sync, "is_running", lambda: False)
    client = TestClient(main_module.app)
    return SimpleNamespace(client=client, tmp=env.tmp)


def test_api_timeline_entities_and_events_filters(api_env):
    _insert_event("anthropic", "2026-12-23", etype="model", importance=5,
                  title="Anthropic 发布 Claude 4.8", evidence=(1,),
                  url="https://example.com/a1")
    _insert_event("anthropic", "2026-12-20", etype="product", importance=3,
                  title="Anthropic 推出 Claude Code 更新", evidence=(2,))
    _insert_event("anthropic", "2026-12-01", etype="funding", importance=2,
                  title="Anthropic 完成新一轮融资", evidence=(3,))
    _insert_event("openai", "2026-12-23", etype="model", importance=4,
                  title="OpenAI 发布 GPT-5.5", evidence=(4,))
    _insert_event("nvidia", "2026-11-15", etype="earnings", importance=3,
                  title="英伟达发布财报", evidence=(5,),
                  source="trendradar")
    _insert_event("google", "2026-10-01", etype="regulation", importance=5,
                  title="Google 面临监管诉讼", evidence=(6,))
    c = api_env.client

    # 实体列表（不遮蔽：/news/timeline/entities 不被其他通配路由吞掉）
    r = c.get("/api/news/timeline/entities")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True and body["count"] == 17
    assert body["min_display_importance"] == 3
    assert {t["code"] for t in body["event_types"]} == set(tl.EVENT_TYPES)
    ents = {e["entity"]: e for e in body["entities"]}
    assert ents["anthropic"]["display_name"] == "Anthropic"
    assert ents["anthropic"]["category"] == "company"
    assert ents["anthropic"]["event_count"] == 3
    assert ents["anthropic"]["latest_date"] == "2026-12-23"
    assert ents["anthropic"]["aliases"] and ents["anthropic"]["key"] == "anthropic"
    assert ents["nvidia"]["event_count"] == 1
    assert ents["nvidia"]["latest_date"] == "2026-11-15"
    assert ents["amd"]["event_count"] == 0 and ents["amd"]["latest_date"] is None
    assert all(e["enabled"] for e in body["entities"])
    r2 = c.get("/api/news/timeline/entities?include_disabled=1")
    assert r2.status_code == 200 and r2.json()["count"] == 17

    # 事件列表：默认按 date 倒序；字段齐全
    r = c.get("/api/news/timeline/events")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 6 and body["count"] == 6
    assert body["unknown_entity"] is False
    dates = [e["date"] for e in body["events"]]
    assert dates == ["2026-12-23", "2026-12-23", "2026-12-20",
                     "2026-12-01", "2026-11-15", "2026-10-01"]
    # 同日期按 importance 降序（5 在 4 前）
    assert [e["entity"] for e in body["events"][:2]] == ["anthropic", "openai"]
    ev = body["events"][0]
    for key in ("id", "entity", "display_name", "date", "event_type",
                "event_type_label", "importance", "title", "summary",
                "source", "source_date", "evidence_item_ids", "url"):
        assert key in ev, key
    assert ev["display_name"] == "Anthropic"
    assert ev["event_type"] == "model"
    assert ev["event_type_label"] == tl.EVENT_TYPE_LABELS["model"]
    assert isinstance(ev["evidence_item_ids"], list)
    assert ev["evidence_item_ids"] == [1]
    assert ev["url"] == "https://example.com/a1"
    nv = [e for e in body["events"] if e["entity"] == "nvidia"][0]
    assert nv["source"] == "trendradar" and nv["source_date"] == "2026-11-15"

    # 实体过滤：key / 展示名 / 别名（大小写不敏感）
    for needle in ("anthropic", "Anthropic", "anthropic AI", "Claude"):
        r = c.get("/api/news/timeline/events", params={"entity": needle})
        assert r.status_code == 200
        b = r.json()
        assert b["total"] == 3 and b["unknown_entity"] is False, needle
        assert {e["entity"] for e in b["events"]} == {"anthropic"}
        assert [e["date"] for e in b["events"]] == [
            "2026-12-23", "2026-12-20", "2026-12-01"]
        assert b["filters"]["display_name"] == "Anthropic"
    r = c.get("/api/news/timeline/events",
              params={"entity": "anthropic", "min_importance": 3})
    assert r.status_code == 200 and r.json()["total"] == 2
    assert [e["importance"] for e in r.json()["events"]] == [5, 3]
    r = c.get("/api/news/timeline/events",
              params={"entity": "anthropic", "min_importance": 5})
    assert r.json()["total"] == 1
    r = c.get("/api/news/timeline/events", params={"entity": "openai"})
    assert r.json()["total"] == 1

    # 类型过滤（单值/逗号分隔）
    r = c.get("/api/news/timeline/events", params={"type": "model"})
    assert r.json()["total"] == 2
    assert {e["event_type"] for e in r.json()["events"]} == {"model"}
    r = c.get("/api/news/timeline/events", params={"type": "model,product"})
    assert r.json()["total"] == 3
    r = c.get("/api/news/timeline/events",
              params={"entity": "anthropic", "type": "product"})
    assert r.json()["total"] == 1

    # 时间范围过滤
    r = c.get("/api/news/timeline/events",
              params={"from": "2026-12-01", "to": "2026-12-20"})
    assert r.json()["total"] == 2
    assert [e["date"] for e in r.json()["events"]] == [
        "2026-12-20", "2026-12-01"]
    r = c.get("/api/news/timeline/events", params={"from": "2026-12-23"})
    assert r.json()["total"] == 2
    r = c.get("/api/news/timeline/events", params={"to": "2026-10-01"})
    assert r.json()["total"] == 1

    # 分页
    r = c.get("/api/news/timeline/events", params={"limit": 2, "offset": 1})
    b = r.json()
    assert b["total"] == 6 and b["count"] == 2 and b["limit"] == 2
    assert b["offset"] == 1
    assert [e["date"] for e in b["events"]] == ["2026-12-23", "2026-12-20"]


def test_api_timeline_unknown_entity_and_bad_params_not_500(api_env):
    _insert_event("openai", "2026-12-23", evidence=(1,))
    c = api_env.client

    # 未知实体 → 200 空列表（不 500）
    r = c.get("/api/news/timeline/events", params={"entity": "unknown_xyz"})
    assert r.status_code == 200
    b = r.json()
    assert b["events"] == [] and b["total"] == 0 and b["count"] == 0
    assert b["unknown_entity"] is True

    # 非法参数 → 422（不是 500）
    assert c.get("/api/news/timeline/events",
                 params={"type": "bogus"}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"from": "2026/12/01"}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"to": "not-a-date"}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"from": "2026-12-23", "to": "2026-12-01"}
                 ).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"min_importance": 9}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"min_importance": -1}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"limit": 0}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"limit": 999}).status_code == 422
    assert c.get("/api/news/timeline/events",
                 params={"offset": -1}).status_code == 422

    # 路由不遮蔽既有接口
    assert c.get("/api/news/summary/latest").status_code == 200
    assert c.get("/api/news/summary/2026-12-23").status_code == 404
    assert c.get("/api/news/feed").status_code == 200
    assert c.get("/api/news/coverage").status_code == 200


def test_api_timeline_status_read_only_and_fields(api_env):
    c = api_env.client
    _insert_event("anthropic", "2026-12-23", title="Anthropic 发布 Claude 4.8")
    before = _snapshot_timeline_db()
    r = c.get("/api/news/timeline/status")
    assert r.status_code == 200
    body = r.json()
    for key in ("available", "day", "state", "enabled", "running",
                "prompt_version", "planned_calls", "entities_pending",
                "entities_failed", "entities_done", "candidates_today",
                "events_today", "windows_ok", "windows_failed",
                "last_built_at", "last_error", "next_watchdog_run",
                "scheduler_running", "summary", "entities"):
        assert key in body, key
    assert body["available"] is True
    assert body["day"] == datetime.now(tl.TZ).date().isoformat()
    assert body["state"] in ("done", "pending", "running", "waiting_summary",
                             "failed", "disabled", "before_window",
                             "after_window", "no_candidates")
    assert _snapshot_timeline_db() == before      # GET 只读：不写任何表
    # 指定日期（历史日）可查
    r2 = c.get("/api/news/timeline/status", params={"day": "2026-12-23"})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["day"] == "2026-12-23" and b2["events_today"] == 1
    # 非法 day → 422（不是 200/500）；路由不遮蔽实体/事件接口
    assert c.get("/api/news/timeline/status",
                 params={"day": "2026/12/24"}).status_code == 422
    assert c.get("/api/news/timeline/status",
                 params={"day": "not-a-day"}).status_code == 422
    assert c.get("/api/news/timeline/entities").status_code == 200
    assert c.get("/api/news/timeline/events").status_code == 200
    assert _snapshot_timeline_db() == before


def test_parse_event_types_helper_and_events_payload_direct(env):
    assert tl.parse_event_types(None) is None
    assert tl.parse_event_types("") is None
    assert tl.parse_event_types("model, funding") == ["model", "funding"]
    assert tl.parse_event_types("model,,model") == ["model"]
    assert tl.parse_event_types(["model", "security"]) == ["model", "security"]
    with pytest.raises(ValueError):
        tl.parse_event_types("bogus")
    with pytest.raises(ValueError):
        tl.parse_event_types("model,bogus")
    # 服务层直接调用：未知实体返回空；非法日期/类型抛 ValueError
    out = tl.events_payload(entity="unknown_xyz")
    assert out["events"] == [] and out["unknown_entity"] is True
    with pytest.raises(ValueError):
        tl.events_payload(date_from="2026/12/23")
    with pytest.raises(ValueError):
        tl.events_payload(date_from="2026-12-23", date_to="2026-12-01")
    with pytest.raises(ValueError):
        tl.events_payload(event_type="bogus")
    with pytest.raises(ValueError):
        tl.events_payload(min_importance=6)
    out = tl.events_payload(entity="openai", limit=999)
    assert out["limit"] == 200 and out["total"] == 0


# ---------------------------------------------------------------------------
# 7) 构建脚本（dry-run 计划 / 参数 / 预检失败）
# ---------------------------------------------------------------------------
def _split_two_json(stdout: str) -> tuple[dict, dict]:
    """脚本输出 = 第一行 header JSON +（apply 时若干单行进度 JSON）+ 最终 JSON。"""
    lines = stdout.strip().splitlines()
    header = json.loads(lines[0])
    for i in range(1, len(lines)):
        seg = "\n".join(lines[i:])
        if not seg.lstrip().startswith("{"):
            continue
        try:
            return header, json.loads(seg)
        except json.JSONDecodeError:
            continue
    raise AssertionError("未找到最终 JSON 摘要")


def test_script_dry_run_plan_list_entities_and_cli_errors(env, capsys):
    _seed_basic_history()

    # --dry-run：离线计划（不调模型/不预检），输出各实体候选数/预计调用次数
    rc = BUILD.main(["--dry-run", "--from", "2026-04-22", "--to", "2026-12-23",
                     "--entities", "openai,anthropic"])
    assert rc == 0
    out = capsys.readouterr().out
    header, plan = _split_two_json(out)
    assert header["mode"] == "dry-run"
    assert header["prompt_version"] == tl.PROMPT_VERSION
    assert plan["mode"] == "dry-run" and plan["status"] == "dry-run"
    assert plan["from"] == "2026-04-22" and plan["to"] == "2026-12-23"
    # 默认窗口上限 30 天：2026-05-10 与 2026-12-23 跨度 227 天 → 每实体 2 批
    assert plan["totals"] == {
        "entities": 2, "candidates": 4, "batches": 4,
        "skipped_batches": 0, "planned_calls": 4, "existing_events": 0}
    ents = {e["entity"]: e for e in plan["entities"]}
    assert ents["openai"]["display_name"] == "OpenAI"
    assert ents["openai"]["candidates"] == 2
    assert ents["openai"]["planned_calls"] == 2
    assert ents["openai"]["existing_events"] == 0
    win = ents["openai"]["windows"][0]
    assert win["from"] == "2026-05-10" and win["to"] == "2026-05-10"
    assert win["candidates"] == 1 and win["skip"] is False
    assert ents["openai"]["windows"][1]["from"] == "2026-12-23"
    assert ents["openai"]["windows"][1]["candidates"] == 1
    assert "note" in plan and plan["rebuild"] is False
    # 未指定 --entities 时默认全部启用实体（17 个）
    rc = BUILD.main(["--dry-run", "--from", "2026-12-23", "--to", "2026-12-23"])
    assert rc == 0
    _h, plan_all = _split_two_json(capsys.readouterr().out)
    assert plan_all["totals"]["entities"] == 17
    assert plan_all["totals"]["candidates"] == 3      # 12-23: openai+anthropic+nvidia
    # 不指定 --to 时默认本地最新数据日
    rc = BUILD.main(["--dry-run", "--entities", "openai"])
    assert rc == 0
    _h, plan_def = _split_two_json(capsys.readouterr().out)
    assert plan_def["from"] == "2026-04-22"
    assert plan_def["to"] == "2026-12-23"
    # dry-run 未写事件/窗口
    assert _events_rows() == [] and _windows_rows() == []

    # --list-entities
    rc = BUILD.main(["--list-entities"])
    assert rc == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 17
    assert len(listed["event_types"]) == 9
    assert any(e["entity"] == "anthropic" and "Claude" in e["clues"]
               for e in listed["entities"])

    # 参数错误 → exit 2
    assert BUILD.main(["--dry-run", "--apply"]) == 2
    assert BUILD.main(["--dry-run", "--entities", "no-such"]) == 2
    assert BUILD.main(["--dry-run", "--from", "2026-12-30",
                       "--to", "2026-12-01"]) == 2
    assert BUILD.main(["--dry-run", "--batch", "0"]) == 2
    capsys.readouterr()


def test_script_apply_preflight_failure_exit_3(env, monkeypatch, capsys):
    _seed_basic_history()
    monkeypatch.setattr(
        tl.news_brief, "model_preflight",
        lambda: {"ok": False, "code": "auth_unavailable",
                 "message": "本机 Claude CLI 未登录", "model": None})
    rc = BUILD.main(["--apply", "--from", "2026-12-23", "--to", "2026-12-23",
                     "--entities", "openai"])
    assert rc == 3
    out = capsys.readouterr().out
    header, summary = _split_two_json(out)
    assert header["mode"] == "apply"
    assert summary["status"] == "preflight_failed"
    assert summary["preflight"]["ok"] is False
    assert summary["preflight"]["code"] == "auth_unavailable"
    assert summary["counts"]["processed_batches"] == 0
    assert _events_rows() == [] and _windows_rows() == []


def test_script_apply_full_flow_with_fake_llm(env, monkeypatch, capsys):
    """脚本 --apply 主流程（fake LLM 注入 service.run_timeline 默认 runner 之外的
    路径）：通过替换 tl._default_run_claude 验证脚本参数到入库的连通性。"""
    _seed_basic_history()
    calls: list[str] = []
    monkeypatch.setattr(tl, "_default_run_claude", _fake_one_event(calls))
    monkeypatch.setattr(tl.news_brief, "model_preflight", _ok_preflight)
    rc = BUILD.main(["--apply", "--from", "2026-12-23", "--to", "2026-12-23",
                     "--entities", "openai,nvidia"])
    assert rc == 0
    out = capsys.readouterr().out
    header, summary = _split_two_json(out)
    assert header["mode"] == "apply"
    assert summary["status"] == "succeeded"
    assert summary["counts"]["entities"] == 2
    assert summary["counts"]["processed_batches"] == 2
    assert summary["counts"]["events"] == 2
    assert summary["preflight"]["ok"] is True
    assert len(calls) == 2
    rows = _events_rows()
    assert {r["entity"] for r in rows} == {"openai", "nvidia"}
    assert all(r["date"] == "2026-12-23" for r in rows)
    # 再跑同一命令：全部 skipped（脚本退出 0）
    rc2 = BUILD.main(["--apply", "--from", "2026-12-23", "--to", "2026-12-23",
                      "--entities", "openai,nvidia"])
    assert rc2 == 0
    _h2, summary2 = _split_two_json(capsys.readouterr().out)
    assert summary2["counts"]["skipped_batches"] == 2
    assert summary2["counts"]["processed_batches"] == 0
    assert len(calls) == 2
