# -*- coding: utf-8 -*-
"""研报库：索引、详情、产物文件、Markdown、xlsx 预览。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from .. import db

from ..services import reports_index, research_jobs, workbook

router = APIRouter(tags=["reports"])


@router.get("/reports")
def reports_list(
    market: str | None = None,
    q: str | None = None,
    source: str | None = None,
    rating: str | None = None,
    sort: str = "report_date_desc",
    latest_only: bool = True,
    all_versions: bool = False,
    limit: int | None = None,
    offset: int = 0,
    audit_status: str | None = None,
):
    """研报列表：向后兼容旧参数 market/q，新增来源/评级/排序/版本筛选。

    - 默认只返回每条报告的最新版（同日同公司多版按 version 标记）；
      `all_versions=1` 或 `latest_only=0` 可返回全部版本。
    - 响应仍保留 `items` 数组，并新增 `total` 与分面计数。
    """
    return reports_index.list_reports(
        market=market, q=q, source=source, rating=rating, sort=sort,
        latest_only=(False if all_versions else latest_only),
        limit=limit, offset=offset, audit_status=audit_status,
    )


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
    return {**reports_index.serialize_report(r),
            "artifacts": reports_index.artifacts(r["dir_path"]),
            "dashboard": dash.name if dash else None,
            "snapshots": reports_index.snapshots_for(r),
            "checks": reports_index.check_history(report_id),
            "versions": reports_index.versions_for(r)}


class IndependentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: int = Field(gt=0)


@router.post("/reports/{report_id}/independent-review")
def independent_review(report_id: str, data: IndependentRequest):
    try:
        return reports_index.rerun_independent(report_id, data.snapshot_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


class CheckNote(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    snapshot_id: int = Field(gt=0)
    note: str = Field(min_length=1, max_length=1200)
    closed: bool


@router.post("/reports/{report_id}/checks")
def record_check(report_id: str, data: CheckNote):
    if not reports_index.record_check(report_id, data.snapshot_id, data.note, data.closed):
        raise HTTPException(409, "报告已修订或尚未核验，请刷新后核对当前版")
    return {"checked": data.closed}


class InvalidNote(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=reports_index.MAX_INVALID_REASON)


@router.post("/reports/{report_id}/invalid")
def report_mark_invalid(report_id: str, data: InvalidNote):
    """把旧报告标记为无效：只写 DB 元数据（原因/时间），不改原文件与索引快照。"""
    try:
        row = reports_index.mark_invalid(report_id, data.reason)
    except ValueError as err:
        raise HTTPException(400, str(err))
    if not row:
        raise HTTPException(404, "报告不存在或索引未建立")
    return {
        "report_id": report_id,
        "invalid": True,
        "invalid_reason": row["reason"],
        "invalid_at": row["created_at"],
        "source": row.get("source"),
    }


@router.post("/reports/{report_id}/invalid/clear")
def report_clear_invalid(report_id: str):
    """撤销无效标记（幂等）；原文件从未被改写。"""
    row = reports_index.clear_invalid(report_id)
    if row is None:
        raise HTTPException(404, "报告不存在或索引未建立")
    return {"report_id": report_id, "invalid": False, "cleared": row["cleared"]}


@router.post("/reports/{report_id}/rerun")
def report_rerun(report_id: str, payload: dict | None = Body(default=None)):
    """按旧报告重建研究任务（新目录、不覆盖历史）；必须显式 confirm=true。"""
    if not isinstance(payload, dict) or payload.get("confirm") is not True:
        raise HTTPException(400, "重新研究会新建目录并消耗模型额度，请确认后提交 confirm=true")
    r = _row(report_id)
    try:
        job = research_jobs.rerun_report(report_id, report=r)
    except LookupError as err:
        raise HTTPException(404, str(err))
    except ValueError as err:
        raise HTTPException(400, str(err))
    return {**job, "rerun_of": report_id}


@router.get("/reports/{report_id}/snapshots/{snapshot_id}")
def snapshot_text(report_id: str, snapshot_id: int):
    with db.connect() as conn:
        row = conn.execute("SELECT body FROM report_snapshots WHERE id=? AND report_id=?",
                           (snapshot_id, report_id)).fetchone()
    if not row:
        raise HTTPException(404, "未找到该版正文")
    return PlainTextResponse(row["body"])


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
