# -*- coding: utf-8 -*-
"""资讯条目 → 已研究公司/代码 的保守匹配。

来源：
- reports 表（研报表，约 37 行；同公司多版本合并 report_ids）；
- company_search 本地缓存（A/港/美全量列表，仅按名称匹配）。

原则：**匹配不到就为空，不猜测**。
- 中文名至少 2 字；纯 ASCII 名至少 3 字符（避免 “V”/“MA” 这类高频词误伤）；
- 代码只匹配研报表代码（全词边界），且只对 ≥3 位字母代码或 ≥5 位数字代码生效；
- 名称索引按前两个字符分桶（bigram）降低逐条扫描成本。
"""
from __future__ import annotations

import re

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _norm_name(name: str | None) -> str:
    return re.sub(r"[\s\u3000]+", "", str(name or "")).strip()


def _name_ok(name: str) -> bool:
    if not name:
        return False
    if _CJK_RE.search(name):
        return len(name) >= 2
    return len(name) >= 3


class CompanyMatcher:
    def __init__(self):
        self._entries: dict[str, dict] = {}   # display_name -> entry
        self._by_name: list[tuple[str, dict]] = []  # (lower name, entry)
        self._bigram: dict[str, list[dict]] = {}
        self._codes: list[tuple[str, dict]] = []
        self._built = False

    # -- 构建 -------------------------------------------------------------
    def add(self, name: str | None, code: str | None = None, market: str | None = None,
            report_id: str | None = None, has_report: bool = False) -> None:
        display = _norm_name(name)
        if not _name_ok(display):
            return
        entry = self._entries.get(display)
        if entry is None:
            entry = {"name": display, "code": None, "market": market,
                     "report_ids": [], "has_report": False}
            self._entries[display] = entry
        if code:
            code_s = str(code).strip().upper()
            if code_s and not entry["code"]:
                entry["code"] = code_s
        if has_report:
            entry["has_report"] = True
        if report_id and report_id not in entry["report_ids"]:
            entry["report_ids"].append(report_id)
        self._built = False

    def add_report(self, row: dict) -> None:
        self.add(row.get("name"), row.get("code"), row.get("market"),
                 report_id=row.get("id"), has_report=True)

    def add_cache_item(self, item: dict) -> None:
        self.add(item.get("name"), item.get("code"), item.get("market"),
                 has_report=False)

    def build(self) -> None:
        if self._built:
            return
        self._by_name = []
        self._bigram = {}
        self._codes = []
        for entry in self._entries.values():
            lower = entry["name"].lower()
            self._by_name.append((lower, entry))
            if len(lower) >= 2:
                self._bigram.setdefault(lower[:2], []).append(entry)
            code = entry["code"]
            if entry["has_report"] and code:
                self._register_codes(code, entry)
        self._built = True

    def _register_codes(self, code: str, entry: dict) -> None:
        upper = code.upper()
        if re.fullmatch(r"[A-Z][A-Z0-9.\-]{2,}", upper) and len(upper) >= 3:
            self._codes.append((upper, entry))
        base = upper.split(".")[0]
        if base != upper and base.isdigit() and len(base) >= 5:
            self._codes.append((base, entry))

    # -- 匹配 -------------------------------------------------------------
    def match(self, text: str | None) -> list[dict]:
        if not text:
            return []
        self.build()
        hay = text.lower()
        found: list[dict] = []
        seen: set[str] = set()

        checked_bigrams: set[str] = set()
        for i in range(max(len(hay) - 1, 0)):
            key = hay[i:i + 2]
            if key in checked_bigrams:
                continue
            checked_bigrams.add(key)
            for entry in self._bigram.get(key, ()):
                if entry["name"] in seen:
                    continue
                if entry["name"].lower() in hay:
                    seen.add(entry["name"])
                    found.append(entry)

        for code, entry in self._codes:
            if entry["name"] in seen:
                continue
            pattern = (rf"(?<![\d]){re.escape(code)}(?![\d])"
                       if code.isdigit()
                       else rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])")
            if re.search(pattern, text):
                seen.add(entry["name"])
                found.append(entry)

        found.sort(key=lambda e: (not e["has_report"], e["name"]))
        return [{
            "name": e["name"],
            "code": e["code"],
            "market": e["market"],
            "report_ids": list(e["report_ids"]),
            "has_report": bool(e["has_report"]),
        } for e in found]


def build_matcher(report_rows: list[dict], cache_items: list[dict]) -> CompanyMatcher:
    matcher = CompanyMatcher()
    for row in report_rows or []:
        matcher.add_report(row)
    for item in cache_items or []:
        matcher.add_cache_item(item)
    matcher.build()
    return matcher
