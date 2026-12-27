# -*- coding: utf-8 -*-
"""红利专区（一期只读）：框架文档 + 两个工作簿 + PDF。"""
from __future__ import annotations

from pathlib import Path

from ..config import get_settings
from . import workbook

FRAMEWORK_DOCS = [("红利研究框架", "00-红利研究框架.md")]
WORKBOOKS = [
    ("红利可持续性评分表", "红利可持续性评分表.xlsx"),
    ("中证红利量化更新", "10.13中证红利2026量化更新.xlsx"),
]
EXTRA_FILES = [("评分表 PDF 打印版", "红利可持续性评分表.pdf")]


def _safe_name(name: str) -> bool:
    return bool(name) and "/" not in name and "\\" not in name and ".." not in name


def _loc_fields(path: Path, vault_root: str) -> dict:
    """返回文件相对资产根（posix）与绝对路径，供前端展示/打开（不写死旧目录名）。"""
    try:
        rel = path.resolve().relative_to(Path(vault_root).resolve()).as_posix()
    except (ValueError, OSError):
        rel = None
    return {"rel_path": rel, "abs_path": str(path)}


def framework_list() -> list[dict]:
    s = get_settings()
    return [
        {"title": title, "name": name, "exists": (s.dividend_dir / name).exists(),
         **_loc_fields(s.dividend_dir / name, s.vault_root)}
        for title, name in FRAMEWORK_DOCS
    ]


def framework_text(name: str) -> str | None:
    s = get_settings()
    if not _safe_name(name):
        return None
    p = s.dividend_dir / name
    if not p.exists() or p.suffix.lower() != ".md":
        return None
    return p.read_text(encoding="utf-8", errors="replace")


def workbook_list() -> list[dict]:
    s = get_settings()
    items = []
    for title, name in WORKBOOKS:
        p = s.dividend_dir / name
        sheets: list[str] = []
        if p.exists():
            try:
                sheets = [sh["name"] for sh in workbook.list_sheets(p)]
            except Exception:
                sheets = []
        items.append({"title": title, "name": name, "exists": p.exists(), "sheets": sheets,
                      **_loc_fields(p, s.vault_root)})
    for title, name in EXTRA_FILES:
        p = s.dividend_dir / name
        items.append({"title": title, "name": name, "exists": p.exists(), "sheets": [],
                      **_loc_fields(p, s.vault_root)})
    return items


def file_path(name: str) -> Path | None:
    s = get_settings()
    if not _safe_name(name):
        return None
    p = (s.dividend_dir / name).resolve()
    try:
        p.relative_to(s.dividend_dir.resolve())
    except ValueError:
        return None
    return p if p.exists() and p.is_file() else None


def workbook_path(name: str) -> Path | None:
    p = file_path(name)
    return p if p and p.suffix.lower() == ".xlsx" else None
