# -*- coding: utf-8 -*-
"""个股研究任务路由：创建、列表、详情、SSE 进度、取消。"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse

from ..services import research_jobs

router = APIRouter(tags=["research"])

DONE_STATUSES = {"succeeded", "failed", "canceled", "partial", "paused"}


@router.get("/research/jobs")
def research_jobs_list():
    return {"items": research_jobs.list_jobs()}


@router.post("/research/jobs")
def research_job_create(payload: dict = Body(...)):
    try:
        return research_jobs.create_job(payload)
    except ValueError as err:
        raise HTTPException(400, str(err))


@router.get("/research/jobs/{job_id}")
def research_job_detail(job_id: str):
    row = research_jobs.get_job(job_id)
    if not row:
        raise HTTPException(404, "任务不存在")
    return row


@router.post("/research/jobs/{job_id}/cancel")
def research_job_cancel(job_id: str):
    if not research_jobs.get_job(job_id):
        raise HTTPException(404, "任务不存在")
    research_jobs.cancel_job(job_id)
    return {"ok": True}


@router.post("/research/jobs/{job_id}/resume")
def research_job_resume(job_id: str):
    if not research_jobs.get_job(job_id):
        raise HTTPException(404, "任务不存在")
    row = research_jobs.resume_job(job_id)
    if not row:
        raise HTTPException(409, "当前状态不可继续（任务运行中、已完成或已重新排队）")
    return row


@router.get("/research/jobs/{job_id}/events")
async def research_job_events(job_id: str):
    if not research_jobs.get_job(job_id):
        raise HTTPException(404, "任务不存在")
    path = research_jobs.events_path(job_id)

    async def gen():
        offset = 0
        while True:
            if path.exists():
                with path.open("r", encoding="utf-8") as f:
                    f.seek(offset)
                    chunk = f.read()
                    offset = f.tell()
                for line in chunk.splitlines():
                    if line.strip():
                        yield f"data: {line}\n\n"
            row = research_jobs.get_job(job_id)
            status = row["status"] if row else "failed"
            if status in DONE_STATUSES:
                if path.exists():
                    with path.open("r", encoding="utf-8") as f:
                        f.seek(offset)
                        chunk = f.read()
                        offset = f.tell()
                    for line in chunk.splitlines():
                        if line.strip():
                            yield f"data: {line}\n\n"
                yield f"event: done\ndata: {json.dumps({'status': status}, ensure_ascii=False)}\n\n"
                break
            await asyncio.sleep(0.8)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- 公司搜索 / 确认单（grilling intake）/ 任务产物文件 ----
@router.get("/companies/search")
def companies_search(q: str = "", market: str = ""):
    from ..services import company_search

    return {"items": company_search.search(q, market=market or None)}


@router.post("/research/intake")
def research_intake_create(payload: dict = Body(...)):
    from ..services import intake

    try:
        return intake.create_session(payload)
    except ValueError as err:
        raise HTTPException(400, str(err))


@router.get("/research/intake/{intake_id}")
def research_intake_detail(intake_id: str):
    from ..services import intake

    row = intake.get_session(intake_id)
    if not row:
        raise HTTPException(404, "确认单不存在")
    return row


@router.post("/research/intake/{intake_id}/answers")
def research_intake_answers(intake_id: str, payload: dict = Body(...)):
    from ..services import intake

    try:
        return intake.answer_session(intake_id, payload.get("answers") or {})
    except KeyError as err:
        raise HTTPException(404, str(err).strip("'"))
    except ValueError as err:
        raise HTTPException(400, str(err))


@router.get("/research/jobs/{job_id}/files/{name}")
def research_job_file(job_id: str, name: str):
    from pathlib import Path

    from fastapi.responses import FileResponse

    row = research_jobs.get_job(job_id)
    if not row or not row.get("output_dir"):
        raise HTTPException(404, "任务不存在或没有产物目录")
    base = Path(row["output_dir"]).resolve()
    target = (base / name).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise HTTPException(403, "非法路径")
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target)
