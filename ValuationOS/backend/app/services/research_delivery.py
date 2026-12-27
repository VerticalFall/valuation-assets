"""按本次任务实际选择的交付物做结构验收。与投资观点核验分开。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .reports_index import _pick_artifact, _pick_md

_TYPES = {"文字报告": ".md", "Excel 模型": ".xlsx", "图表仪表盘": ".html",
          "PDF": ".pdf", "结构化记录": ".json"}


def _check(path: Path) -> str | None:
    if not path.stat().st_size:
        return "空文件"
    suffix = path.suffix.lower()
    if suffix == ".md":
        body = path.read_text(encoding="utf-8-sig").strip()
        if not body or "\x00" in body:
            return "正文为空或无法阅读"
    elif suffix == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, keep_links=False)
        try:
            if not any(cell is not None for sheet in book.worksheets
                       for row in sheet.iter_rows(values_only=True) for cell in row):
                return "工作表没有数据"
        finally:
            book.close()
    elif suffix == ".pdf":
        # 只检查文档头和交叉引用尾部，不声称逐页渲染成功。
        with path.open("rb") as stream:
            if not stream.read(8).startswith(b"%PDF-"):
                return "PDF 文件头损坏"
            stream.seek(max(0, path.stat().st_size - 2048))
            if not re.search(rb"startxref\s+\d+\s+%%EOF\s*$", stream.read()):
                return "PDF 尾部不完整"
    elif suffix == ".html":
        html = path.read_text(encoding="utf-8-sig")
        if not re.search(r"<(?:body|main|section|svg|canvas|div)\b[^>]*>\s*\S", html, re.I):
            return "缺少仪表盘内容"
    elif suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not data:
            return "需要非空 JSON 对象"
    return None


def inspect_delivery(directory: Path, params: dict) -> dict:
    required = list(params.get("deliverables") or ["文字报告"])
    if params.get("audit_version"):
        required.append("结构化记录")
    try:
        files = [p for p in directory.iterdir() if p.is_file() and not p.name.startswith("~$")]
    except OSError:
        files = []
    checks = []
    for label in required:
        suffix = _TYPES.get(label)
        name = None
        try:
            if suffix == ".md":
                path = _pick_md(files)
            elif suffix == ".json":
                path = next((f for f in files if f.name == "research.json"), None)
            else:
                path = _pick_artifact(files, suffix) if suffix else None
            name = path.name if path else None
            error = _check(path) if path else f"缺少 {('research.json' if suffix == '.json' else suffix or label)}"
        except Exception as exc:
            error = f"无法读取（{type(exc).__name__}）"
        checks.append({"label": label, "file": name, "error": error})
    return {"complete": all(not c["error"] for c in checks), "checks": checks}
