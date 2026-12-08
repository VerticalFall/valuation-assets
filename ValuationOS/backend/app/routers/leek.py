# -*- coding: utf-8 -*-
"""韭菜指数路由：运行/回放、历史台账、报告文件。"""
from __future__ import annotations

import json
import re
from datetime import date as date_cls
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from .. import db
from ..services.leek import calendar as trade_cal
from ..services.leek import pipeline

router = APIRouter(tags=["leek"])

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _records(where: str = "", params: tuple = (), limit: int = 120) -> list[dict]:
    sql = (
        "SELECT date,status,scores,dir_path,degraded,created_at FROM leek_days "
        f"{where} ORDER BY date DESC LIMIT {limit}"
    )
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def _parse_json(raw):
    if not raw:
        return []
    try:
        return json.loads(raw)
    except Exception:
        return []


@router.get("/leek/days")
def leek_days():
    return {
        "items": [
            {
                "date": r["date"],
                "status": r["status"],
                "scores": _parse_json(r["scores"]),
                "created_at": r["created_at"],
            }
            for r in _records()
        ]
    }


@router.get("/leek/days/{day}")
def leek_day(day: str):
    if not _DATE_RE.match(day):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    rows = _records("WHERE date=?", (day,), 1)
    if not rows:
        raise HTTPException(404, "该日期尚未生成报告")
    r = rows[0]
    d = Path(r["dir_path"])
    files: dict[str, str | None] = {"html": None, "png": None}
    if d.exists():
        for p in sorted(d.glob("*.html")):
            files["html"] = p.name
        for p in sorted(d.glob("*.png")):
            files["png"] = p.name
    return {
        "date": r["date"],
        "status": r["status"],
        "scores": _parse_json(r["scores"]),
        "degraded": _parse_json(r["degraded"]),
        "files": files,
        "created_at": r["created_at"],
    }


@router.post("/leek/run")
def leek_run(payload: dict = Body(default={})):
    mode = payload.get("mode", "live")
    as_of = payload.get("date") or trade_cal.last_trading_day().isoformat()
    if not _DATE_RE.match(str(as_of)):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    risk = None
    if payload.get("risk_attack") is not None and payload.get("risk_defense") is not None:
        risk = (float(payload["risk_attack"]), float(payload["risk_defense"]))
    try:
        return pipeline.run_leek(
            as_of,
            replay=(mode == "replay"),
            force=bool(payload.get("force")),
            risk_override=risk,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # 数据源/渲染失败直接反馈给界面
        raise HTTPException(500, f"{type(e).__name__}: {e}")


def _serve(day: str, kind: str) -> FileResponse:
    if not _DATE_RE.match(day):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    rows = _records("WHERE date=?", (day,), 1)
    if not rows:
        raise HTTPException(404, "该日期尚未生成报告")
    d = Path(rows[0]["dir_path"])
    pattern = "*.html" if kind == "html" else "*.png"
    files = sorted(d.glob(pattern)) if d.exists() else []
    if not files:
        raise HTTPException(404, "报告文件不存在")
    media = "text/html; charset=utf-8" if kind == "html" else "image/png"
    return FileResponse(files[0], media_type=media)


@router.get("/leek/days/{day}/html")
def leek_html(day: str):
    return _serve(day, "html")


@router.get("/leek/days/{day}/png")
def leek_png(day: str):
    return _serve(day, "png")
