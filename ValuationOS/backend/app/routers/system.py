# -*- coding: utf-8 -*-
"""系统路由：健康检查、模块注册、设置。"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Body

from ..config import get_settings, save_settings
from ..services.leek import scheduler as leek_scheduler

router = APIRouter(tags=["system"])

MODULES = [
    {"id": "home", "name": "门户", "seal": "堂", "path": "/", "desc": "研究工作台总览"},
    {"id": "research", "name": "个股估值", "seal": "研", "path": "/research", "desc": "巴菲特框架公司研究"},
    {"id": "reports", "name": "研报库", "seal": "档", "path": "/reports", "desc": "历史研究与交付物"},
    {"id": "leek", "name": "韭菜指数", "seal": "韭", "path": "/leek", "desc": "每日市场情绪温度计"},
    {"id": "dividend", "name": "红利专区", "seal": "息", "path": "/dividend", "desc": "红利评分与中证红利"},
    {"id": "settings", "name": "设置", "seal": "设", "path": "/settings", "desc": "路径、模型与调度"},
]


@router.get("/health")
def health():
    return {"status": "ok", "version": "0.6.0", "time": datetime.now().isoformat(timespec="seconds")}


@router.get("/modules")
def modules():
    return {"items": MODULES}


def _settings_payload() -> dict:
    s = get_settings()
    payload = asdict(s)
    payload["derived"] = {
        "out_root": str(s.out_root),
        "tato_root": str(s.tato_root),
        "buffett_skill_dir": str(s.buffett_skill_dir),
        "buffett_skill_found": (s.buffett_skill_dir / "SKILL.md").exists(),
        "leek_spec_dir": str(s.leek_spec_dir),
        "leek_spec_found": (s.leek_spec_dir / "SKILL.md").exists(),
        "dividend_dir": str(s.dividend_dir),
        "dividend_found": s.dividend_dir.exists(),
        "vault_found": s.out_root.parent.exists(),
    }
    return payload


@router.get("/settings")
def settings_get():
    return _settings_payload()


@router.put("/settings")
def settings_put(patch: dict = Body(...)):
    save_settings(patch)
    return _settings_payload()


@router.get("/system/leek-scheduler")
def leek_scheduler_status():
    return leek_scheduler.scheduler_status()
