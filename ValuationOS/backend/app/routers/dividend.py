# -*- coding: utf-8 -*-
"""红利专区路由：数据底座 API（overview/compare/index/etf/search/refresh/runs）
+ 保留旧框架文档、工作簿取表、文件下载接口。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from ..services import dividend as dividend_service
from ..services import dividend_data as data
from ..services import dividend_refresh as refresh
from ..services import dividend_scheduler as scheduler
from ..services import dividend_store as store
from ..services import workbook

router = APIRouter(tags=["dividend"])


# ---------------------------------------------------------------------------
# 数据底座（E1）
# ---------------------------------------------------------------------------
@router.get("/dividend/overview")
def dividend_overview():
    """核心指数卡片 + ETF 摘要 + 最近刷新 run。GET 只读本地快照。"""
    return store.overview_payload()


@router.get("/dividend/compare")
def dividend_compare(codes: str = Query(..., description="逗号分隔，1-4 个核心指数代码")):
    raw = [c.strip().upper() for c in str(codes or "").split(",") if c.strip()]
    if not raw or len(raw) > 4:
        raise HTTPException(400, detail="codes 需为 1-4 个核心指数代码")
    # 保持顺序去重
    seen: list[str] = []
    for c in raw:
        if c not in seen:
            seen.append(c)
    if not seen:
        raise HTTPException(400, detail="codes 需为 1-4 个核心指数代码")
    unknown = [c for c in seen if c not in data.CORE_INDICES]
    if unknown:
        raise HTTPException(400, detail=f"不支持的指数代码：{', '.join(unknown)}")
    return store.compare_payload(seen)


@router.get("/dividend/index/{code}")
def dividend_index_detail(code: str):
    payload = store.index_payload(code.upper())
    if payload is None:
        raise HTTPException(404, detail="指数不存在（仅支持核心 4 指数）")
    return payload


@router.get("/dividend/index/{code}/series")
def dividend_index_series(
    code: str,
    days: int = Query(1825, ge=30, le=5000, description="回溯自然日"),
    points: int = Query(260, ge=10, le=260, description="降采样点数上限"),
):
    """红利指数日线序列（只读本地 dividend_index_daily；≤260 点）。"""
    code = code.upper()
    if code not in data.CORE_INDICES:
        raise HTTPException(404, detail="指数不存在（仅支持核心 4 指数）")
    return store.daily_series(code, days=days, points=points)


@router.get("/dividend/etf/{code}")
def dividend_etf_detail(code: str):
    code = code.upper()
    static = data.CORE_ETFS.get(code)
    row = store.etf_row(code)
    if static is None and row is None:
        raise HTTPException(404, detail="ETF 不存在（仅支持核心 4 ETF）")
    if row is None:
        return {
            "code": code,
            "name": (static or {}).get("name"),
            "index_code": (static or {}).get("index_code"),
            "exchange": (static or {}).get("exchange"),
            "price": None, "price_date": None,
            "shares": None, "shares_date": None, "aum_est": None,
            "aum_note": "规模=份额×收盘价（估算），不是基金净资产",
            "pcf_date": None,
            "fee_manage": (static or {}).get("fee_manage"),
            "fee_custody": (static or {}).get("fee_custody"),
            "fee_note": (static or {}).get("fee_note"),
            "source": None, "fetched_at": None,
            "stale": True, "stale_reason": "尚无快照；请先执行刷新",
            "basket": None,
        }
    payload = store._etf_public(row, include_basket=True)
    if payload and not payload.get("basket") and (static or {}).get("basket"):
        payload["basket"] = None
    return payload


@router.get("/dividend/search")
def dividend_search(q: str = Query("", description="名称/代码/拼音/别名")):
    return {"q": q, "items": store.search(q)}


@router.post("/dividend/refresh", status_code=202)
def dividend_refresh_start():
    """手动触发一次真实刷新（后台运行）。运行中返回 409。"""
    try:
        run_id = refresh.start_run(trigger="manual")
    except refresh.RunInProgress as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/dividend/refresh/status")
def dividend_refresh_status():
    return scheduler.scheduler_status()


@router.get("/dividend/runs")
def dividend_runs(limit: int = Query(20, ge=1, le=100)):
    return {"items": [store.run_payload(r) for r in store.list_runs(limit)]}


# ---------------------------------------------------------------------------
# 旧接口（保留：框架文档 / 工作簿 / 文件）
# ---------------------------------------------------------------------------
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
