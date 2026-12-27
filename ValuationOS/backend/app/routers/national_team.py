# -*- coding: utf-8 -*-
"""国家队持仓路由：调度/运行状态、手动运行、运行台账、最新摘要与归档页面。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from ..config import get_settings
from ..services.national_team import payload, readiness, runner
from ..services.national_team import scheduler as nt_scheduler

router = APIRouter(tags=["national-team"])


@router.get("/national-team/status")
def national_team_status():
    return nt_scheduler.scheduler_status()


@router.get("/national-team/readiness")
def national_team_readiness():
    """16:00/18:30/20:00 就绪探测状态（只读本地，不触网）。

    status: ready | pending（待披露）| no_data | closed | not_probed。
    """
    return readiness.latest_state()


@router.post("/national-team/run", status_code=202)
def national_team_run():
    """手动触发一次真实刷新（后台运行）。运行中返回 409。"""
    try:
        run_id = runner.start_run(trigger="manual")
    except runner.RunInProgress as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/national-team/runs")
def national_team_runs(limit: int = Query(20, ge=1, le=100)):
    return {"items": [runner.run_payload(r) for r in runner.list_runs(limit)]}


@router.get("/national-team/runs/{run_id}")
def national_team_run_detail(run_id: str):
    run = runner.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run 不存在")
    return runner.run_payload(run)


@router.get("/national-team/latest")
def national_team_latest():
    """最新 payload 摘要（含份额日/价格日/stale/口径桥接/模型状态）。"""
    s = get_settings()
    try:
        summary = payload.load_payload(rmse_max=float(s.national_team_rmse_max))
    except payload.PayloadError as e:
        return JSONResponse({"available": False, "error": str(e)})
    return summary


@router.get("/national-team/latest/payload")
def national_team_latest_payload():
    """完整 payload（供前端原生摘要/图表使用）。

    只读响应内联修复深市 asof/stale（N3），并附加 holdings_estimate / metrics_meta（N4/N5）；
    不写回磁盘，除上述修复外的数值与归档 payload 一致。
    """
    s = get_settings()
    try:
        return JSONResponse(payload.annotated_payload(
            rmse_max=float(s.national_team_rmse_max)))
    except payload.PayloadError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


@router.get("/national-team/latest/html")
def national_team_latest_html():
    """最新一次成功归档的 HTML（文件名带日期与 run_id，不缓存旧页面）。"""
    for run in runner.list_runs(50):
        html_path = run.get("html_path")
        if not html_path:
            continue
        p = Path(html_path)
        if p.is_file():
            return FileResponse(
                p, media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-store, max-age=0"},
            )
    raise HTTPException(status_code=404, detail="尚无归档页面")
