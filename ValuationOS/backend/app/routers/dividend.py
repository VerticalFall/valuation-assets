# -*- coding: utf-8 -*-
"""红利专区路由：框架文档、工作簿取表、文件下载。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

from ..services import dividend as dividend_service
from ..services import workbook

router = APIRouter(tags=["dividend"])


@router.get("/dividend/framework")
def dividend_framework_list():
    return {"items": dividend_service.framework_list()}


@router.get("/dividend/framework/{name}")
def dividend_framework(name: str):
    text = dividend_service.framework_text(name)
    if text is None:
        raise HTTPException(404, "文档不存在")
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/dividend/workbooks")
def dividend_workbooks():
    return {"items": dividend_service.workbook_list()}


@router.get("/dividend/workbooks/{name}/sheets")
def dividend_workbook_sheets(name: str):
    path = dividend_service.workbook_path(name)
    if path is None:
        raise HTTPException(404, "工作簿不存在")
    return {"file": path.name, "sheets": workbook.list_sheets(path)}


@router.get("/dividend/workbooks/{name}/xlsx")
def dividend_workbook_grid(name: str, sheet: str | None = None):
    path = dividend_service.workbook_path(name)
    if path is None:
        raise HTTPException(404, "工作簿不存在")
    return {"file": path.name, **workbook.sheet_grid(path, sheet)}


@router.get("/dividend/files/{name}")
def dividend_file(name: str):
    path = dividend_service.file_path(name)
    if path is None:
        raise HTTPException(404, "文件不存在")
    return FileResponse(path)
