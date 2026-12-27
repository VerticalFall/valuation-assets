# -*- coding: utf-8 -*-
"""市场温度路由：只读快照 + 手动刷新入口。

- ``GET /api/market/temperature``：只读本地快照，不触网；缺失 available=false；
  ``?full=1`` 额外返回 HS300 日线降采样序列（full_series，≤260 点）。
- ``POST /api/market/refresh``：后台刷新，202；已有运行 409。
- ``GET /api/market/refresh/status``：运行状态 + 最近一次记录。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..services import market_refresh, market_store, market_validation

router = APIRouter(tags=["market"])


@router.get("/market/temperature")
def market_temperature(full: int = Query(0, ge=0, le=1)):
    """市场位置温度（沪深300 五因子）+ 股债利差 + 历史顶底标注。"""
    return market_store.public_payload(full=bool(full))


@router.get("/market/validation")
def market_validation_report(horizon: int = 60):
    """只读本地完整日线与当晚快照，分别检验 60 / 240 交易日后续表现。"""
    if horizon not in (60, 240):
        raise HTTPException(422, "观察窗口仅支持 60 或 240 个交易日")
    return market_validation.validation_payload(horizon)


@router.post("/market/refresh", status_code=202)
def market_refresh_start():
    try:
        run_id = market_refresh.start_run(trigger="manual")
    except market_refresh.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/market/refresh/status")
def market_refresh_status():
    return market_refresh.status()
