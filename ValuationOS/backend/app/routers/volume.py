# -*- coding: utf-8 -*-
"""两市量能路由：只读 overview + 手动刷新 + 刷新状态。

- ``GET /api/volume/overview?range=1y|3y|5y``：只读本地 market_volume_daily，不触网；
  缺失 available=false 且数值为 null（不写 0）。
- ``POST /api/volume/refresh``：后台刷新，202；已有运行 409。
- ``GET /api/volume/refresh/status``：running / last_run / runs / next。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..services.volume import refresh as volume_refresh
from ..services.volume.overview import build_overview

router = APIRouter(tags=["volume"])


@router.get("/volume/overview")
def volume_overview(range: str = Query("1y", pattern="^(1y|3y|5y)$")):
    """两市量能概览：读数 + 1/3/5 年统计 + 序列（≤520 点）+ 极值事件。"""
    return build_overview(range)


@router.post("/volume/refresh", status_code=202)
def volume_refresh_start():
    try:
        run_id = volume_refresh.start_run(trigger="manual")
    except volume_refresh.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/volume/refresh/status")
def volume_refresh_status():
    return volume_refresh.status()
