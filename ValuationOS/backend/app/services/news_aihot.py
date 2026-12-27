# -*- coding: utf-8 -*-
"""AI Hot 官方 API 直连适配器（全直连，无仓库桥）。

- 端点：https://aihot.news/api/v1/dailies/latest 与 /dailies/{YYYY-MM-DD}
  （官方公开接口，无需 key；08:00 发布；历史可回溯到 2026-04-22，更早日期 404）。
- 服务端强制压缩：不带 Accept-Encoding 返回 406；设置 ``gzip, br``（无 brotli
  依赖时只请求 ``gzip``，服务端同样接受）。
- schema：``report.date / report.generatedAt / report.sections[].label /
  sections[].items[]``；item 字段 ``id/title/summary/source{name}/links{original,
  aihot}/attribution{name,url}``。
- 任何失败抛 ``AihotError(kind, message)``，由同步流程记录 upstream_status；
  **绝不覆盖历史旧稿**（历史 digest/快照只读；同日期已有官方旧稿且条目更多时保护）。
"""
from __future__ import annotations

import gzip
import json
import re
import socket
import urllib.error
import urllib.request
import zlib
from datetime import date as date_cls

from .news_parse import safe_url

API_URL = "https://aihot.news/api/v1/dailies/latest"
API_URL_TMPL = "https://aihot.news/api/v1/dailies/{day}"
USER_AGENT = "ValuationOS/0.6 (personal local reader)"
MAX_BYTES = 8 * 1024 * 1024
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AihotError(Exception):
    def __init__(self, kind: str, message: str, status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status    # HTTP 状态码（如 404），供回补逐日判定缺口


def _brotli_available() -> bool:
    try:
        import brotli  # type: ignore  # noqa: F401
        return True
    except Exception:
        try:
            import brotlicffi  # type: ignore  # noqa: F401
            return True
        except Exception:
            return False


def _decode_body(raw: bytes, encoding: str) -> bytes:
    enc = (encoding or "").strip().lower()
    try:
        if enc == "gzip" or raw[:2] == b"\x1f\x8b":
            return gzip.decompress(raw)
        if enc in ("br", "brotli"):
            try:
                import brotli  # type: ignore
            except Exception:
                try:
                    import brotlicffi as brotli  # type: ignore
                except Exception as exc:
                    raise AihotError(
                        "compression_error",
                        "服务端返回 brotli 压缩，但本机缺少 brotli 解压库",
                    ) from exc
            return brotli.decompress(raw)
        if enc == "deflate":
            try:
                return zlib.decompress(raw)
            except zlib.error:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
        return raw
    except AihotError:
        raise
    except Exception as exc:
        raise AihotError("compression_error", f"解压响应失败：{exc}") from exc


def fetch_latest(timeout: float = 30.0, opener=None) -> dict:
    """请求“最新”接口并返回 JSON dict；失败抛 AihotError（kind 可入库展示）。"""
    return _fetch_json(API_URL, timeout=timeout, opener=opener)


def fetch_date(day: str, timeout: float = 30.0, opener=None) -> dict:
    """按日期请求 ``/api/v1/dailies/YYYY-MM-DD``（历史回补用）。"""
    if not _DATE_RE.match(str(day or "")):
        raise AihotError("schema_error", f"日期非法：{day!r}")
    return _fetch_json(API_URL_TMPL.format(day=day), timeout=timeout, opener=opener)


def _fetch_json(url: str, timeout: float = 30.0, opener=None) -> dict:
    enc_header = "gzip, br" if _brotli_available() else "gzip"
    opener = opener or urllib.request.urlopen
    attempts = [enc_header]
    if enc_header != "gzip":
        attempts.append("gzip")   # brotli 解压异常时降级重试一次
    last_exc: AihotError | None = None
    for header in attempts:
        req = urllib.request.Request(url, headers={
            "Accept-Encoding": header,
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })
        try:
            with opener(req, timeout=timeout) as resp:
                raw = resp.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise AihotError("schema_error", "响应体超过大小上限")
                status = getattr(resp, "status", 200)
                enc = resp.headers.get("Content-Encoding", "") if resp.headers else ""
        except urllib.error.HTTPError as exc:
            if exc.code == 406 and header != "gzip":
                last_exc = AihotError("http_406", "服务端要求压缩编码（406）",
                                      status=406)
                continue
            raise AihotError("api_error", f"HTTP {exc.code}",
                             status=exc.code) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise AihotError("timeout", f"请求超时：{exc}") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise AihotError("timeout", f"请求超时：{reason}") from exc
            raise AihotError("api_error", f"网络错误：{reason or exc}") from exc
        except AihotError:
            raise
        except Exception as exc:
            raise AihotError("api_error", f"请求失败：{exc}") from exc

        try:
            body = _decode_body(raw, enc)
        except AihotError as exc:
            last_exc = exc
            if header != "gzip":
                continue
            raise
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AihotError("schema_error", f"响应不是合法 JSON：{exc}") from exc
        if not isinstance(data, dict):
            raise AihotError("schema_error", "响应顶层不是对象")
        if status != 200:
            raise AihotError("api_error", f"HTTP {status}")
        return data
    raise last_exc or AihotError("api_error", "请求失败")


def _text(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def parse_payload(data: dict) -> dict:
    """把新接口 JSON 映射为 {date, generated_at, title, markdown, items, attribution}。"""
    report = data.get("report") if isinstance(data, dict) else None
    if not isinstance(report, dict):
        raise AihotError("schema_error", "缺少 report 对象")
    day = _text(report.get("date"))
    if not day or not _DATE_RE.match(day):
        raise AihotError("schema_error", f"report.date 非法：{day!r}")
    try:
        day = date_cls.fromisoformat(day).isoformat()
    except ValueError as exc:
        raise AihotError("schema_error", f"report.date 非法：{day!r}") from exc

    generated_at = _text(report.get("generatedAt"))
    sections = report.get("sections")
    if not isinstance(sections, list):
        raise AihotError("schema_error", "缺少 report.sections 数组")

    att = report.get("attribution") if isinstance(report.get("attribution"), dict) else {}
    att_name = _text(att.get("name")) or "AI Hot 官方"
    links = report.get("links") if isinstance(report.get("links"), dict) else {}
    att_url = safe_url(att.get("url")) or safe_url(links.get("aihot")) \
        or f"https://aihot.news/daily/{day}"
    title = f"AI HOT 日报 · {day}"

    items: list[dict] = []
    md_parts: list[str] = [f"# 🔥 {title}", ""]
    lead = report.get("lead") if isinstance(report.get("lead"), dict) else None
    if lead and (_text(lead.get("title")) or _text(lead.get("leadParagraph"))):
        lead_title = _text(lead.get("title")) or ""
        lead_para = _text(lead.get("leadParagraph")) or ""
        if lead_title and lead_para:
            md_parts.append(f"> **{lead_title}**：{lead_para}")
        elif lead_title or lead_para:
            md_parts.append(f"> {lead_title or lead_para}")
        md_parts.append("")
    md_parts.append(
        f"> 来源：[{att_name}]({att_url}) · 生成于 {generated_at or '未知时间'} · "
        "ValuationOS 直连 AI Hot 官方公开 API（aihot.news）"
    )
    md_parts.append("")

    for section in sections:
        if not isinstance(section, dict):
            continue
        label = _text(section.get("label")) or "未分区"
        sec_items = section.get("items")
        if not isinstance(sec_items, list):
            continue
        usable = [it for it in sec_items if isinstance(it, dict) and _text(it.get("title"))]
        if not usable:
            continue
        md_parts.append(f"## {label}")
        md_parts.append("")
        for it in usable:
            it_title = _text(it.get("title")) or ""
            summary = _text(it.get("summary"))
            source = it.get("source") if isinstance(it.get("source"), dict) else {}
            source_name = _text(source.get("name"))
            it_links = it.get("links") if isinstance(it.get("links"), dict) else {}
            url = safe_url(it_links.get("original")) or safe_url(it_links.get("aihot"))
            it_att = it.get("attribution") if isinstance(it.get("attribution"), dict) else {}
            it_att_name = _text(it_att.get("name"))
            it_att_url = safe_url(it_att.get("url"))
            line = f"1. **{it_title}**"
            if source_name:
                line += f" — {source_name}"
            md_parts.append(line)
            if summary:
                md_parts.append(f"   {summary}")
            if url:
                md_parts.append(f"   [查看原文]({url})")
            elif it_att_url:
                md_parts.append(f"   [查看原文]({it_att_url})")
            if it_att_name and it_att_url and (it_att_name, it_att_url) != (att_name, att_url):
                md_parts.append(f"   *attribution: [{it_att_name}]({it_att_url})*")
            md_parts.append("")
            items.append({
                "section": label,
                "title": it_title,
                "summary": summary,
                "url": url,
                "platform": source_name,
                "rank": None,
                "published_time": None,
            })
    # 统一重编号：每个分区都从 1 开始会与 (source,date,ord) 冲突，按全文顺序重排
    md_parts = _renumber_markdown_items(md_parts)
    md_parts.append("---")
    md_parts.append(
        f"*数据来源: [{att_name}]({att_url}) · 由 ValuationOS 直连 AI Hot 官方 "
        "公开 API（aihot.news）生成，仅个人非商业本地阅读；原文版权归原作者。*"
    )
    markdown = "\n".join(md_parts).strip() + "\n"
    return {
        "date": day,
        "generated_at": generated_at,
        "title": title,
        "markdown": markdown,
        "items": items,
        "item_count": len(items),
        "attribution": f"{att_name}（{att_url}）",
        "attribution_url": att_url,
        "attribution_name": att_name,
    }


def _renumber_markdown_items(md_parts: list[str]) -> list[str]:
    n = 0
    out: list[str] = []
    for line in md_parts:
        if re.match(r"^1\. \*\*", line):
            n += 1
            line = re.sub(r"^1\.", f"{n}.", line, count=1)
        out.append(line)
    return out
