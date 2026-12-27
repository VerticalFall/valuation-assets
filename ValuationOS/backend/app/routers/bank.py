# -*- coding: utf-8 -*-
"""银行估值路由（/api/banks/*）。

- GET 只读 SQLite（不触网、不写库）：overview / {market}/{code} / refresh/status /
  schedule / runs；
- PUT/DELETE /api/banks/watchlist/{market}/{code}：关注/自选（幂等；允许写）；
- POST /api/banks/refresh：后台线程触发真实刷新（202；运行中 409）；
- POST /api/banks/valuation：无状态纯计算（不写库、不触网、不调 LLM）；
- POST /api/banks/{market}/{code}/deep-report：创建银行 11 表 Excel 深度报告任务（需 confirm=true，
  202；预检失败 503；刷新中 409）；GET .../deep-reports 列出该标的最近任务；
- 未知 market/code/非法参数 → 404/422（不 500）；美股由 bank_us_enabled 控制（默认关）。

路由声明顺序：静态路径（overview / refresh / refresh/status / schedule / watchlist /
runs / valuation）在 ``/{market}/{code}`` 之前，避免被动态段吞掉。
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..services.bank import deep_report, refresh, scheduler as bank_scheduler, store, universe, valuation

router = APIRouter(tags=["banks"])

MARKET_LABELS = {"CN": "A股", "HK": "港股"}


# ---------------------------------------------------------------------------
# 请求模型（extra="forbid"：未知字段 → 422）
# ---------------------------------------------------------------------------
class AssumptionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roe: float | None = None
    ke: float | None = None
    g: float | None = None
    payout: float | None = None
    bps: float | None = None
    eps: float | None = None
    dps: float | None = None
    price: float | None = None
    years: int | None = None
    fair_pe: float | None = None
    norm_eps: float | None = None
    pb: float | None = None


class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roe: float | None = None
    ke: float | None = None
    g: float | None = None
    payout: float | None = None


class ValuationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    market: Literal["CN", "HK"]
    code: str = Field(min_length=1, max_length=16)
    assumptions: AssumptionsIn | None = None
    scenarios: dict[str, ScenarioIn] | None = None


class RefreshIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    force_fundamentals: bool = False
    history: bool = True
    markets: list[Literal["CN", "HK"]] | None = None


class DeepReportIn(BaseModel):
    """银行深度报告：必须显式 confirm=true（严格 JSON 布尔）才创建任务（不自动触发）。

    ``StrictBool``：拒绝 ``"yes"``/``"on"``/``1`` 等宽松转换，只接受 JSON ``true``/``false``；
    缺失/``false`` 由路由的 ``confirm is not True`` 返回 400，非布尔值由 Pydantic 返回 422。
    """
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool | None = None


# ---------------------------------------------------------------------------
# GET /api/banks/overview（只读 SQLite；不触网）
# ---------------------------------------------------------------------------
@router.get("/banks/overview")
def banks_overview(
    market: str = Query("ALL", description="CN | HK | ALL（美股由 bank_us_enabled 控制，默认关）"),
    category: str | None = Query(None, description="国有大行/股份行/城商行/农商行/内银H股/香港本地及国际"),
    q: str = Query("", max_length=64, description="名称/代码/A股对应代码模糊搜索"),
    sort: str = Query("pb", description="排序字段（PB/股息率/ROE/现价/市值/分位…）"),
    order: str = Query("asc", description="asc | desc（null 始终排末尾）"),
    watchlist: bool = Query(False, description="仅看关注/自选（=1）；与 watched=1 等价"),
    watched: bool = Query(False, description="仅看已关注（=1）；watchlist=1 的别名"),
):
    m = str(market or "ALL").strip().upper() or "ALL"
    if m == "US":
        if not universe.us_enabled():
            raise HTTPException(422, detail="美股银行暂未开放（bank_us_enabled=false）")
    elif m not in ("ALL", "CN", "HK"):
        raise HTTPException(422, detail="market 仅支持 CN | HK | ALL")
    if category is not None and category != "":
        if category not in universe.CATEGORY_ORDER:
            raise HTTPException(
                422, detail=f"未知 category：{category}（可选 {list(universe.CATEGORY_ORDER)}）")
    else:
        category = None
    sort_key = str(sort or "").strip() or "pb"   # 空串按默认（前端可传 sort=）
    if sort_key not in store.SORT_FIELDS:
        raise HTTPException(422, detail=f"不支持的 sort 字段：{sort_key}（可选 {list(store.SORT_FIELDS)}）")
    o = str(order or "").strip().lower() or "asc"
    if o not in ("asc", "desc"):
        raise HTTPException(422, detail="order 仅支持 asc | desc")
    return store.overview_payload(market=m, category=category, q=q, sort=sort_key, order=o,
                                  watchlist_only=bool(watchlist or watched))


# ---------------------------------------------------------------------------
# 刷新（手动；后台线程 + 运行锁）
# ---------------------------------------------------------------------------
@router.post("/banks/refresh", status_code=202)
def banks_refresh_start(body: RefreshIn | None = None):
    """触发一次真实刷新（后台运行）。运行中返回 409。"""
    body = body or RefreshIn()
    try:
        run_id = refresh.start_run(trigger="manual", markets=body.markets,
                                   force_fundamentals=body.force_fundamentals,
                                   history=body.history)
    except refresh.RunInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"run_id": run_id, "status": "running"}


@router.get("/banks/refresh/status")
def banks_refresh_status():
    """只读运行状态：running/active_run/last_run/stale 明细 + schedule（16:15 调度状态）。"""
    out = refresh.refresh_status_core()
    out["schedule"] = bank_scheduler.scheduler_status()
    return out


@router.get("/banks/schedule")
def banks_schedule():
    """只读：16:15 自动刷新调度状态（enabled/time/next_run/today_done/last_run 等）。"""
    return bank_scheduler.scheduler_status()


# ---------------------------------------------------------------------------
# 关注/自选（PUT/DELETE 幂等；未知标的 404；非法 market 422）
# ---------------------------------------------------------------------------
def _resolve_watch_target(market: str, code: str) -> dict:
    m = str(market or "").strip().upper()
    if m == "US":
        if not universe.us_enabled():
            raise HTTPException(422, detail="美股银行暂未开放（bank_us_enabled=false）")
    elif m not in ("CN", "HK"):
        raise HTTPException(422, detail="market 仅支持 CN | HK")
    item = universe.get(m, code)
    if item is None:
        raise HTTPException(status_code=404, detail=f"标的不在银行名单内：{m}/{code}")
    return item


@router.put("/banks/watchlist/{market}/{code}")
def banks_watchlist_add(market: str, code: str):
    """加入关注（幂等）：返回 {watched: true, market, code, watched_count}。"""
    item = _resolve_watch_target(market, code)
    store.add_watch(item["market"], item["code"])
    return {"watched": True, "market": item["market"], "code": item["code"],
            "watched_count": store.watchlist_count()}


@router.delete("/banks/watchlist/{market}/{code}")
def banks_watchlist_remove(market: str, code: str):
    """移除关注（幂等）：返回 {watched: false, removed, market, code, watched_count}。"""
    item = _resolve_watch_target(market, code)
    removed = store.remove_watch(item["market"], item["code"])
    return {"watched": False, "removed": removed, "market": item["market"],
            "code": item["code"], "watched_count": store.watchlist_count()}


@router.get("/banks/runs")
def banks_runs(limit: int = Query(20, ge=1, le=100)):
    return {"items": [store.run_payload(r) for r in store.list_runs(limit)]}


# ---------------------------------------------------------------------------
# POST /api/banks/valuation（无状态纯计算；不写库、不触网）
# ---------------------------------------------------------------------------
@router.post("/banks/valuation")
def banks_valuation(body: ValuationIn):
    item = universe.get(body.market, body.code)
    if item is None:
        raise HTTPException(404, detail=f"标的不在银行名单内：{body.market}/{body.code}")
    facts = store.get_metrics(item["market"], item["code"]) or {}
    overrides = body.assumptions.model_dump(exclude_none=True) if body.assumptions else {}
    scenarios = None
    if body.scenarios is not None:
        scenarios = {k: v.model_dump(exclude_none=True) for k, v in body.scenarios.items()}
    try:
        out = valuation.evaluate(facts, overrides, scenarios)
    except valuation.ValuationInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    out["market"] = item["market"]
    out["code"] = item["code"]
    out["name"] = item["name"]
    out["category"] = item["category"]
    out["dual_listed"] = bool(item.get("dual_listed"))
    out["a_code"] = item.get("a_code")
    return out


# ---------------------------------------------------------------------------
# 银行 skill 深度 Excel 报告（P2 · 条目 6；显式 confirm 才创建，不自动触发）
# ---------------------------------------------------------------------------
@router.post("/banks/{market}/{code}/deep-report", status_code=202)
def banks_deep_report_create(market: str, code: str, body: DeepReportIn | None = None):
    """创建银行 11 表 Excel 深度报告任务（复用 research_jobs 的任务/SSE/事件流）。

    - body.confirm 非 True → 400（需显式确认）；
    - market/code 不在银行名单 → 404/422；
    - 模型预检不 ok → 503（不建任务、不建目录）；
    - 银行刷新运行中 → 409；
    - 成功 → 202 {job_id, status:"queued", out_dir, title, ...}。
    """
    body = body or DeepReportIn()
    if body.confirm is not True:
        raise HTTPException(400, detail="需显式确认（confirm=true）后才创建银行深度报告任务")
    item = _resolve_watch_target(market, code)
    try:
        return deep_report.create_bank_deep_job(item["market"], item["code"])
    except LookupError as exc:
        raise HTTPException(404, detail=str(exc)) from None
    except deep_report.PreflightError as exc:
        raise HTTPException(503, detail=str(exc)) from None
    except deep_report.BusyError as exc:
        raise HTTPException(409, detail=str(exc)) from None


@router.get("/banks/{market}/{code}/deep-reports")
def banks_deep_reports(market: str, code: str, limit: int = Query(10, ge=1, le=50)):
    """该银行最近的深度报告任务列表（只读 SQLite；任务详情/事件复用 /api/research/jobs）。"""
    item = _resolve_watch_target(market, code)
    return {"items": deep_report.list_deep_jobs(item["market"], item["code"], limit)}


# ---------------------------------------------------------------------------
# GET /api/banks/{market}/{code}（单行 + 来源 + 默认估值输入）
# ---------------------------------------------------------------------------
@router.get("/banks/{market}/{code}")
def banks_detail(market: str, code: str):
    m = str(market or "").strip().upper()
    if m == "US":
        if not universe.us_enabled():
            raise HTTPException(404, detail="美股银行暂未开放（bank_us_enabled=false）")
    elif m not in ("CN", "HK"):
        raise HTTPException(404, detail="未知市场（仅支持 CN / HK）")
    payload = store.detail_payload(m, code)
    if payload is None:
        raise HTTPException(404, detail=f"标的不在银行名单内：{m}/{code}")
    facts = store.get_metrics(payload["market"], payload["code"]) or {}
    payload["defaults"] = valuation.default_inputs(facts)
    return payload
