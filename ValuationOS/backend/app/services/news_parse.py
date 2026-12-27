# -*- coding: utf-8 -*-
"""资讯 Markdown 解析（核心源：AI-HOT 旧格式 / TrendRadar；每日精选仅保留归档解析）。

原则：**宁可整篇可读，不为了结构化把正文弄坏**。
- 整篇 body_md 永远保留，条目级解析只是搜索/列表的增强；
- 条目解析失败 → parse_status=partial（正文仍可读），文件读取失败 → failed；
- 链接只保留 http/https，其余（javascript: 等）丢弃；文字内容原样保留，前端负责消毒渲染。
- 2026-12-10 源精简：X-Tweets / FollowBuilders 已删除（parser/目录/优先级全部移除）；
  每日精选冻结导入（不再从仓库拉取），仅保留解析器供归档数据读取。
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date as date_cls
from urllib.parse import urlsplit

# 仓库目录 → source_key（仅核心源；_每日精选 已冻结导入，不再出现在这里）
SOURCE_DIRS = {
    "AI-HOT": "aihot",
    "TrendRadar": "trendradar",
}
HEALTH_DIR = "_系统健康"
WHITELIST_DIRS = set(SOURCE_DIRS) | {HEALTH_DIR}

DATE_MD_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")


@dataclass
class ParsedItem:
    ord: int
    section: str | None = None
    title: str = ""
    summary: str | None = None
    url: str | None = None
    platform: str | None = None
    rank: int | None = None
    published_time: str | None = None


@dataclass
class ParsedDigest:
    title: str | None
    items: list[ParsedItem] = field(default_factory=list)
    item_count: int = 0
    parse_status: str = "partial"       # ok | partial | failed
    meta: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
_LEADING_SYMBOLS_RE = re.compile(r"^[^\w\u4e00-\u9fff]+", re.UNICODE)
_TRAILING_COUNT_RE = re.compile(r"\s*[（(]\s*\d+\s*条\s*[)）]\s*$")


def clean_heading(text: str) -> str:
    """去掉标题前导 emoji/符号与尾部“（N 条）”，保留可读文字。"""
    s = (text or "").strip()
    s = _LEADING_SYMBOLS_RE.sub("", s)
    s = _TRAILING_COUNT_RE.sub("", s)
    return s.strip()


def safe_url(raw: str | None) -> str | None:
    """只保留 http/https 链接；HTML 实体还原；其它 scheme 一律丢弃。"""
    if not raw:
        return None
    s = html.unescape(str(raw).strip())
    if not s:
        return None
    # Markdown 链接里可能带 " "title"；只取第一个 token
    if " " in s:
        s = s.split()[0]
    try:
        parts = urlsplit(s)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    return s


def split_frontmatter(text: str) -> tuple[dict, str]:
    """解析 YAML frontmatter 的简单 key: value（不做完整 YAML）。"""
    meta: dict = {}
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            raw = text[3:end]
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip().strip('"').strip("'")
            rest = text[end + 4:]
            body = rest.lstrip("\r\n")
    return meta, body


def _first_h1(body: str) -> str | None:
    for line in body.splitlines():
        m = re.match(r"^#\s+(.+?)\s*$", line)
        if m:
            return clean_heading(m.group(1)) or m.group(1).strip()
    return None


def _h2(line: str) -> str | None:
    m = re.match(r"^##\s+(.+?)\s*$", line)
    return m.group(1) if m else None


def _h3(line: str) -> str | None:
    m = re.match(r"^###\s+(.+?)\s*$", line)
    return m.group(1) if m else None


def _is_blank(line: str) -> bool:
    return not line.strip()


def _is_rule(line: str) -> bool:
    """Markdown 分隔线（---/***/___），用于结束条目摘要收集。"""
    return line.strip() in ("---", "***", "___")


def _safe_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return date_cls.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# AI-HOT（仓库旧格式）
# ---------------------------------------------------------------------------
_AIHOT_ITEM_RE = re.compile(r"^\s*(\d+)\.\s+\*\*(.+?)\*\*\s+[—–]\s+(.+?)\s*$")
# URL 允许一层成对括号（如 javascript:alert(1) 或维基链接），避免半截匹配
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(((?:[^()]|\([^()]*\))*)\)")


def parse_aihot(text: str) -> ParsedDigest:
    meta, body = split_frontmatter(text)
    title = _first_h1(body)
    items: list[ParsedItem] = []
    section: str | None = None
    lines = body.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        h2 = _h2(line)
        if h2 is not None:
            section = clean_heading(h2) or None
            i += 1
            continue
        m = _AIHOT_ITEM_RE.match(line)
        if not m:
            i += 1
            continue
        item_title = m.group(2).strip()
        source_text = m.group(3).strip()
        summary_lines: list[str] = []
        url: str | None = None
        j = i + 1
        while j < len(lines):
            nxt = lines[j]
            if _is_blank(nxt):
                # 空行后若是下一条目/新标题则结束；否则允许隔行摘要继续
                k = j + 1
                while k < len(lines) and _is_blank(lines[k]):
                    k += 1
                if (k >= len(lines) or _h2(lines[k])
                        or _AIHOT_ITEM_RE.match(lines[k]) or _is_rule(lines[k])):
                    break
                j = k
                continue
            if _h2(nxt) or _AIHOT_ITEM_RE.match(nxt) or _is_rule(nxt):
                break
            stripped = nxt.strip()
            link = _MD_LINK_RE.search(stripped)
            if link and ("查看原文" in link.group(1) or not summary_lines):
                if "查看原文" in link.group(1):
                    url = url or safe_url(link.group(2))
                    j += 1
                    continue
            summary_lines.append(stripped)
            j += 1
        summary = "\n".join(s for s in summary_lines if s).strip() or None
        items.append(ParsedItem(
            ord=len(items) + 1, section=section, title=item_title,
            summary=summary, url=url, platform=source_text or None,
        ))
        i = j
    item_count = len(items)
    status = "ok" if items else "partial"
    return ParsedDigest(title=title, items=items, item_count=item_count,
                        parse_status=status,
                        meta={"frontmatter": meta, "repo_date": meta.get("date")})


# ---------------------------------------------------------------------------
# TrendRadar
# ---------------------------------------------------------------------------
_TR_ITEM_RE = re.compile(
    r"^\s*\d+\.\s+\[(.+?)\]\(((?:[^()]|\([^()]*\))*)\)\s*(?:`([^`]*)`)?\s*$")
_TR_RANK_RE = re.compile(r"#\s*(\d+)")


def _parse_tr_meta(raw: str | None) -> tuple[str | None, int | None, str | None]:
    """反引号内容 `平台 · #排名 · 时间` / `Hacker News · 12-07 15:39`。"""
    if not raw:
        return None, None, None
    parts = [p.strip() for p in raw.split("·") if p.strip()]
    if not parts:
        return None, None, None
    platform = parts[0]
    rank = None
    published = None
    for part in parts[1:]:
        m = _TR_RANK_RE.search(part)
        if m:
            try:
                rank = int(m.group(1))
            except ValueError:
                rank = None
        else:
            published = part if published is None else f"{published} · {part}"
    return platform, rank, published


def parse_trendradar(text: str) -> ParsedDigest:
    meta, body = split_frontmatter(text)
    title = _first_h1(body)
    items: list[ParsedItem] = []
    section: str | None = None
    in_item_area = False
    for line in body.splitlines():
        h2 = _h2(line)
        if h2 is not None:
            heading = clean_heading(h2)
            in_item_area = ("热点话题" in heading) or ("RSS" in heading.upper())
            section = heading or None
            continue
        h3 = _h3(line)
        if h3 is not None:
            if in_item_area:
                section = clean_heading(h3) or section
            continue
        if not in_item_area:
            continue
        m = _TR_ITEM_RE.match(line)
        if not m:
            continue
        item_title = m.group(1).strip()
        url = safe_url(m.group(2))
        platform, rank, published = _parse_tr_meta(m.group(3))
        items.append(ParsedItem(
            ord=len(items) + 1, section=section, title=item_title,
            url=url, platform=platform, rank=rank, published_time=published,
        ))
    status = "ok" if items else "partial"
    return ParsedDigest(title=title, items=items, item_count=len(items),
                        parse_status=status,
                        meta={"frontmatter": meta, "repo_date": meta.get("date")})


# ---------------------------------------------------------------------------
# 每日精选（归档：冻结导入后仅用于既有归档数据的解析）
# ---------------------------------------------------------------------------
_PICK_ITEM_RE = re.compile(r"^\s*\d+\.\s+\*\*(.+?)\*\*\s*$")


def parse_daily_picks(text: str) -> ParsedDigest:
    meta, body = split_frontmatter(text)
    title = _first_h1(body)
    items: list[ParsedItem] = []
    in_picks = False
    current: ParsedItem | None = None
    summary_lines: list[str] = []

    def flush() -> None:
        nonlocal current, summary_lines
        if current is not None:
            current.summary = "\n".join(s for s in summary_lines if s).strip() or None
            items.append(current)
        current = None
        summary_lines = []

    for line in body.splitlines():
        h2 = _h2(line)
        if h2 is not None:
            flush()
            in_picks = "最重要的" in h2 or "今日精选" in h2
            continue
        if not in_picks:
            continue
        m = _PICK_ITEM_RE.match(line)
        if m:
            flush()
            current = ParsedItem(ord=len(items) + 1, section="今日精选",
                                 title=m.group(1).strip())
            continue
        if current is not None:
            stripped = line.strip()
            if stripped.startswith("-"):
                summary_lines.append(stripped.lstrip("-").strip())
            elif stripped:
                summary_lines.append(stripped)
    flush()
    status = "ok" if items else "partial"
    return ParsedDigest(title=title, items=items, item_count=len(items),
                        parse_status=status,
                        meta={"frontmatter": meta, "repo_date": meta.get("date")})


# ---------------------------------------------------------------------------
# 分发 + _系统健康
# ---------------------------------------------------------------------------
PARSERS = {
    "aihot": parse_aihot,
    "trendradar": parse_trendradar,
    "daily_picks": parse_daily_picks,   # 归档解析（冻结导入，不再从仓库拉取）
}


def parse_digest(source_key: str, text: str) -> ParsedDigest:
    parser = PARSERS.get(source_key)
    if parser is None:
        meta, body = split_frontmatter(text or "")
        return ParsedDigest(title=_first_h1(body), items=[], item_count=0,
                            parse_status="partial", meta={"frontmatter": meta})
    return parser(text or "")


_HEALTH_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*([^\|]*?)\s*\|\s*(.*?)\s*\|\s*$")


def parse_system_health(text: str) -> dict:
    """解析 _系统健康 表格为告警摘要；仅作健康信号参考，不作主判据。"""
    alerts: list[dict] = []
    red = yellow = 0
    for line in (text or "").splitlines():
        m = _HEALTH_ROW_RE.match(line)
        if not m:
            continue
        no, item, status, detail = m.groups()
        if "🔴" in status:
            red += 1
        elif "🟡" in status:
            yellow += 1
        alerts.append({"no": int(no), "item": item.strip(),
                       "status": status.strip(), "detail": detail.strip()})
    return {"alerts": alerts, "red": red, "yellow": yellow,
            "available": bool(alerts)}
