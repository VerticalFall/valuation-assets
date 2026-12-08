# -*- coding: utf-8 -*-
"""估值工坊 ValuationOS · FastAPI 入口。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import FRONTEND_DIST, ensure_dirs
from .db import init_db
from .routers import dividend, leek, reports, research, system
from .services import research_jobs
from .services.leek import scheduler as leek_scheduler

VERSION = "0.6.0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    init_db()
    research_jobs.mark_orphans()
    leek_scheduler.start_scheduler()
    leek_scheduler.start_catch_up_thread()
    try:
        yield
    finally:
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

for module in (system, research, reports, leek, dividend):
    app.include_router(module.router, prefix="/api")

# 生产模式：托管构建后的前端（开发模式走 Vite 代理）
if FRONTEND_DIST.exists():
    assets = FRONTEND_DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
