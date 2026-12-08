# -*- coding: utf-8 -*-
"""研报库：索引、详情、产物文件、Markdown、xlsx 预览。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

from ..services import reports_index, workbook

router = APIRouter(tags=["reports"])


@router.get("/reports")
def reports_list(market: str | None = None, q: str | None = None):
    return {"items": reports_index.list_reports(market=market, q=q)}


@router.post("/reports/scan")
def reports_scan():
    return reports_index.scan_all()


def _row(report_id: str) -> dict:
    r = reports_index.get_report(report_id)
    if not r:
        raise HTTPException(404, "报告不存在或索引未建立")
    return r


@router.get("/reports/{report_id}")
def report_detail(report_id: str):
    r = _row(report_id)
    dash = reports_index.primary_dashboard(r["dir_path"])
    return {**r, "artifacts": reports_index.artifacts(r["dir_path"]),
            "dashboard": dash.name if dash else None}


@router.get("/reports/{report_id}/md")
def report_markdown(report_id: str):
    r = _row(report_id)
    text = reports_index.markdown_text(r["dir_path"])
    if text is None:
        raise HTTPException(404, "未找到 Markdown 正文")
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/reports/{report_id}/files/{name}")
def report_file(report_id: str, name: str):
    r = _row(report_id)
    base = Path(r["dir_path"]).resolve()
    target = (base / name).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise HTTPException(403, "非法路径")
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)


@router.get("/reports/{report_id}/sheets")
def report_sheets(report_id: str):
    r = _row(report_id)
    xlsx = reports_index.primary_xlsx(r["dir_path"])
    if xlsx is None:
        raise HTTPException(404, "该报告没有 xlsx 产物")
    return {"file": xlsx.name, "sheets": workbook.list_sheets(xlsx)}


@router.get("/reports/{report_id}/xlsx")
def report_xlsx(report_id: str, sheet: str | None = None):
    r = _row(report_id)
    xlsx = reports_index.primary_xlsx(r["dir_path"])
    if xlsx is None:
        raise HTTPException(404, "该报告没有 xlsx 产物")
    return {"file": xlsx.name, **workbook.sheet_grid(xlsx, sheet)}
