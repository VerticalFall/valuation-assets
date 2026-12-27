# -*- coding: utf-8 -*-
"""资讯条目 → 公司/研报 保守匹配（纯函数，不联网）。"""
from __future__ import annotations

from app.services.news_match import build_matcher

REPORTS = [
    {"id": "r1", "code": "300750.SZ", "name": "宁德时代", "market": "A股"},
    {"id": "r2", "code": "300750.SZ", "name": "宁德时代", "market": "A股"},
    {"id": "r3", "code": "NVDA", "name": "英伟达", "market": "美股"},
    {"id": "r4", "code": "V", "name": "V", "market": "美股"},
    {"id": "r5", "code": "MA", "name": "万事达卡", "market": "美股"},
]
CACHE = [
    {"code": "600519", "name": "贵州茅台", "market": "A股"},
    {"code": "00700", "name": "腾讯控股", "market": "港股"},
]


def test_matches_report_name_and_merges_versions():
    m = build_matcher(REPORTS, CACHE)
    out = m.match("宁德时代发布新一代电池；宁德时代与车企合作")
    assert len(out) == 1
    assert out[0]["name"] == "宁德时代"
    assert out[0]["code"] == "300750.SZ"
    assert out[0]["has_report"] is True
    assert set(out[0]["report_ids"]) == {"r1", "r2"}


def test_matches_cache_only_name_without_report():
    m = build_matcher(REPORTS, CACHE)
    out = m.match("贵州茅台三季度业绩说明")
    assert len(out) == 1
    assert out[0]["name"] == "贵州茅台"
    assert out[0]["has_report"] is False
    assert out[0]["report_ids"] == []


def test_matches_ticker_code_word_boundary():
    m = build_matcher(REPORTS, CACHE)
    out = m.match("NVDA 盘后上涨，AI 资本开支超预期")
    assert [e["name"] for e in out] == ["英伟达"]
    assert out[0]["code"] == "NVDA"
    # 单词边界：XNAVDAX 不应命中
    assert m.match("XNAVDAX") == []
    # 数字代码 300750 也可命中（研报表代码去掉后缀）
    out2 = m.match("A股 300750 放量")
    assert [e["name"] for e in out2] == ["宁德时代"]


def test_short_ambiguous_names_are_skipped():
    m = build_matcher(REPORTS, CACHE)
    # “V” 单字符报表名与 “MA” 两字符代码不参与名称匹配
    assert m.match("V 型反转，MA 均线") == []


def test_no_match_returns_empty_not_guess():
    m = build_matcher(REPORTS, CACHE)
    assert m.match("完全无关的一条热点") == []
    assert m.match("") == []
    assert m.match(None) == []


def test_name_priority_over_cache_duplicate():
    cache = CACHE + [{"code": "300750", "name": "宁德时代", "market": "A股"}]
    m = build_matcher(REPORTS, cache)
    out = m.match("宁德时代")
    assert len(out) == 1
    assert out[0]["has_report"] is True
    assert out[0]["code"] == "300750.SZ"
