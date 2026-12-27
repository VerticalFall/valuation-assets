# -*- coding: utf-8 -*-
"""海外与商品路由：只读 overview + 手动刷新 + 刷新状态。

- ``GET /api/macro/overview?range=1y|3y|5y``：只读本地 DB，不触网；
- ``POST /api/macro/refresh``：后台刷新，202；已有运行 409；
- ``GET /api/macro/refresh/status``：running / last_run / runs / next。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..services.macro import refresh as macro_refresh
from ..services.macro.stats import build_overview

router = APIRouter(tags=["macro"])


@router.get("/macro/overview")
def macro_overview(range: str = Query("1y", pattern="^(1y|3y|5y)$")):
    """海外与商品概览：美债/美联储/美股/商品/金油比（各面板独立 y 轴）。"""
    return build_overview(range)


@router.post("/macro/refresh", status_code=202)
def macro_refresh_start():
    try:
        run_id = macro_refresh.start_run(trigger="manual")
    except macro_refresh.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/macro/refresh/status")
def macro_refresh_status():
    return macro_refresh.status()
