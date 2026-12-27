# -*- coding: utf-8 -*-
"""资讯解析离线测试：AI-HOT 旧格式 / TrendRadar / 每日精选归档 / 已删源防护。

fixtures 来自公开仓库样本副本（只读），不联网。
"""
from __future__ import annotations

from pathlib import Path

from app.services import news_parse as p

FIXTURES = Path(__file__).parent / "fixtures" / "news"


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_aihot_old_format_items_sections_and_links():
    d = p.parse_digest("aihot", _read("aihot_2026-10-31.md"))
    assert d.parse_status == "ok"
    assert d.item_count == 12
    assert len(d.items) == 12
    assert d.title == "AI HOT 日报 · 2026-10-31"
    sections = [i.section for i in d.items]
    assert sections[0] == "产品发布/更新"
    assert "行业动态" in sections and "论文研究" in sections and "技巧与观点" in sections
    first = d.items[0]
    assert first.ord == 1
    assert "Claude Max" in first.title
    assert first.url.startswith("https://x.com/")
    assert first.summary and "Max 5x" in first.summary
    # 页脚不能被塞进最后一条摘要
    assert "数据来源" not in (d.items[-1].summary or "")


def test_trendradar_items_platform_rank_and_ai_analysis_kept_in_body():
    d = p.parse_digest("trendradar", _read("trendradar_2026-12-08.md"))
    assert d.parse_status == "ok"
    # 49 条热点 + 4 条 RSS（正文结构如此）
    assert d.item_count == 53
    first = d.items[0]
    assert first.section == "中国"
    assert first.platform == "抖音"
    assert first.rank == 2
    assert first.published_time == "10:08"
    assert first.url and first.url.startswith("https://")
    # RSS 条目没有 #排名，但有时间
    rss = [i for i in d.items if i.section == "AI 相关"][-1]
    assert rss.platform == "Hacker News"
    assert rss.rank is None
    assert rss.published_time and "12-0" in rss.published_time


def test_removed_sources_have_no_parser_or_dir():
    """删除彻底性：X-Tweets / FollowBuilders 无目录映射、无解析器。"""
    assert set(p.SOURCE_DIRS) == {"AI-HOT", "TrendRadar"}
    assert "xtweets" not in p.PARSERS
    assert "followbuilders" not in p.PARSERS
    assert p.parse_digest("xtweets", "# x\n").items == []
    assert p.parse_digest("followbuilders", "# x\n").parse_status == "partial"


def test_daily_picks_frozen_but_archive_parser_kept():
    """每日精选冻结导入（不在仓库白名单），归档解析器保留供历史数据。"""
    assert "_每日精选" not in p.SOURCE_DIRS
    assert "_每日精选" not in p.WHITELIST_DIRS
    assert "daily_picks" in p.PARSERS


def test_daily_picks_five_items():
    d = p.parse_digest("daily_picks", _read("daily_picks_2026-12-08.md"))
    assert d.parse_status == "ok"
    assert d.item_count == 5
    assert len(d.items) == 5
    assert d.items[0].section == "今日精选"
    assert "AI云" in d.items[0].title
    assert "事实：" in (d.items[0].summary or "")


def test_unknown_or_empty_is_partial_not_crash():
    d = p.parse_digest("aihot", "")
    assert d.parse_status == "partial"
    d2 = p.parse_digest("trendradar", "# 标题\n\n## 热点话题\n\n没有条目\n")
    assert d2.parse_status == "partial"
    assert d2.item_count == 0


def test_safe_url_blocks_javascript_and_entities():
    assert p.safe_url("javascript:alert(1)") is None
    assert p.safe_url("data:text/html,x") is None
    assert p.safe_url("https://a.com/x?a=1&amp;b=2") == "https://a.com/x?a=1&b=2"
    assert p.safe_url("") is None


def test_javascript_link_item_kept_but_url_dropped():
    text = (
        "# 测试\n\n## 📊 热点话题\n\n### 🔥 分区（2 条）\n\n"
        "1. [危险](javascript:alert(1))  `知乎 · #1 · 10:08`\n"
        "2. [正常](https://example.com/a)  `微博 · #2 · 10:09`\n"
    )
    d = p.parse_digest("trendradar", text)
    assert len(d.items) == 2
    assert d.items[0].url is None
    assert d.items[0].title == "危险"
    assert d.items[1].url == "https://example.com/a"


def test_system_health_summary():
    h = p.parse_system_health(_read("system_health_2026-12-10.md"))
    assert h["available"] is True
    assert h["red"] == 1
    assert h["yellow"] == 4
    assert len(h["alerts"]) == 9
    assert h["alerts"][0]["item"] == "信息源产出"
