# -*- coding: utf-8 -*-
"""估值工坊 ValuationOS · FastAPI 入口。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import VERSION
from .config import FRONTEND_DIST, ensure_dirs
from .db import init_db
from .routers import (
    ai, bank, dividend, leek, macro, margin, market, national_team, news, reports,
    research, system, system_map, tracking, volume,
)
from .services import company_search, reports_index, research_jobs
from .services import dividend_refresh, dividend_scheduler
from .services.bank import refresh as bank_refresh
from .services.bank import scheduler as bank_scheduler
from .services import market_refresh
from .services import market_scheduler
from .services import news_scheduler
from .services.leek import pipeline as leek_pipeline
from .services.leek import scheduler as leek_scheduler
from .services.macro import refresh as macro_refresh
from .services.macro import scheduler as macro_scheduler
from .services.national_team import scheduler as national_team_scheduler
from .services.volume import refresh as volume_refresh

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    init_db()
    research_jobs.mark_orphans()
    reports_index.initialize_audits()
    bank_refresh.mark_interrupted()
    company_search.ensure_prewarm()
    market_refresh.mark_interrupted()
    volume_refresh.mark_interrupted()
    macro_refresh.mark_interrupted()
    # 市场温度/两市量能随既有流程更新；宏观新增晨间调度（06:40/08:30），不新增设置卡
    dividend_refresh.register_post_run_hook(market_refresh.on_dividend_refresh_finished)
    dividend_refresh.register_post_run_hook(volume_refresh.on_dividend_refresh_finished)
    dividend_refresh.register_post_run_hook(macro_refresh.on_dividend_refresh_finished)
    leek_pipeline.register_post_run_hook(volume_refresh.on_leek_run_finished)
    leek_pipeline.register_post_run_hook(macro_refresh.on_leek_run_finished)
    leek_scheduler.start_scheduler()
    leek_scheduler.start_catch_up_thread()
    volume_refresh.start_catch_up_thread()
    macro_scheduler.start_scheduler()
    macro_refresh.start_catch_up_thread()
    national_team_scheduler.start_scheduler()
    national_team_scheduler.start_catch_up_thread()
    dividend_scheduler.start_scheduler()
    dividend_scheduler.start_catch_up_thread()
    market_scheduler.start_scheduler()
    market_scheduler.start_catch_up_thread()
    news_scheduler.start_scheduler()
    news_scheduler.start_catch_up_thread()
    bank_scheduler.start_scheduler()
    bank_scheduler.start_catch_up_thread()
    try:
        yield
    finally:
        bank_scheduler.stop_scheduler()
        news_scheduler.stop_scheduler()
        market_scheduler.stop_scheduler()
        dividend_scheduler.stop_scheduler()
        national_team_scheduler.stop_scheduler()
        macro_scheduler.stop_scheduler()
        leek_scheduler.stop_scheduler()


app = FastAPI(title="估值工坊 ValuationOS", version=VERSION, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8770",
        "http://127.0.0.1:8770",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

for module in (system, system_map, research, reports, leek, dividend, national_team,
               market, ai, news, volume, margin, macro, tracking, bank):
    app.include_router(module.router, prefix="/api")

# 生产模式：托管构建后的前端（开发模式走 Vite 代理）
if FRONTEND_DIST.exists():
    assets = FRONTEND_DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        # 只允许读取 dist 内部文件；任何 ../、绝对路径或符号链接逃逸一律 404。
        root = FRONTEND_DIST.resolve()
        candidate = (root / full_path).resolve() if full_path else None
        if candidate is not None:
            try:
                candidate.relative_to(root)
            except ValueError:
                raise HTTPException(status_code=404, detail="Not Found")
            if candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(root / "index.html")
