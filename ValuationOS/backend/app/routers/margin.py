# -*- coding: utf-8 -*-
"""两市融资余额路由：只读 overview（无独立刷新 POST）。

- 融资刷新并入现有 ``POST /api/volume/refresh`` 的 margin 阶段（不新增调度器）；
- ``GET /api/margin/overview?range=1y|3y|5y`` 只读本地 DB，不触网；
- 缺失 available=false 且数值为 null（不写 0）。
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from ..services.margin.store import build_overview

router = APIRouter(tags=["margin"])


@router.get("/margin/overview")
def margin_overview(range: str = Query("1y", pattern="^(1y|3y|5y)$")):
    """融资余额概览：合计/沪深分项、1/3/5 年分位与变化、质量与 T+1 提示。"""
    return build_overview(range)
