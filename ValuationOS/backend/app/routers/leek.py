# -*- coding: utf-8 -*-
"""韭菜指数路由：运行/回放、历史台账、报告文件。"""
from __future__ import annotations

import bisect
import json
import re
from datetime import date as date_cls
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse

from .. import db
from ..config import get_settings
from ..services.leek import calendar as trade_cal
from ..services.leek import pipeline
from ..services.leek.scoring import summarize_scores
from ..services.leek import runlog
from ..services.leek import scheduler as leek_scheduler

router = APIRouter(tags=["leek"])

_ARCHIVE_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-全天$")

TZ = ZoneInfo("Asia/Shanghai")
CLOSE_TIME = dtime(15, 0)          # 15:05 早版主跑之前的收盘缓冲：仍以上一个交易日为准
MISSING_WINDOW = 60                 # 无任何记录时最多统计的交易日数

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _records(where: str = "", params: tuple = (), limit: int = 120) -> list[dict]:
    sql = (
        "SELECT date,status,scores,dir_path,degraded,quality,created_at FROM leek_days "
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


def _parse_obj(raw) -> dict | None:
    if not raw:
        return None
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else None
    except Exception:
        return None


def _quality_of(row: dict) -> dict | None:
    """完整性元数据：DB 优先，旧记录回退到归档 _data/meta.json。"""
    q = _parse_obj(row.get("quality"))
    if q:
        return q
    dir_path = row.get("dir_path")
    if not dir_path:
        return None
    try:
        meta = json.loads((Path(dir_path) / "_data" / "meta.json").read_text(encoding="utf-8"))
        quality = meta.get("quality")
        return quality if isinstance(quality, dict) else None
    except Exception:
        return None


def _latest_record() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT date,status,quality,created_at FROM leek_days ORDER BY date DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def _expected_trading_day(now: datetime, dates: list[str]) -> str | None:
    """当前应已出报的最近交易日：交易日 15:05 早版主跑前仍以上一个交易日为准。"""
    iso = now.date().isoformat()
    idx = bisect.bisect_right(dates, iso) - 1
    if idx < 0:
        return None
    expected = dates[idx]
    if expected == iso and now.time() < CLOSE_TIME:
        idx -= 1
        if idx < 0:
            return None
        expected = dates[idx]
    return expected


def build_leek_status(now: datetime | None = None) -> dict:
    """只读新鲜度状态：最近一期、应出报交易日、缺失交易日数、stale。"""
    now = now or datetime.now(TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ)
    latest = _latest_record()
    latest_date = latest.get("date") if latest else None
    latest_status = latest.get("status") if latest else None
    dates = trade_cal.load_calendar()
    expected = _expected_trading_day(now, dates)
    missing: list[str] = []
    if expected:
        hi = bisect.bisect_right(dates, expected)
        if latest_date and latest_date >= expected:
            lo = hi  # 已有当日期记录 → 不算缺失
        elif latest_date:
            lo = bisect.bisect_right(dates, latest_date)
        else:
            lo = max(0, hi - MISSING_WINDOW)
        missing = dates[lo:hi]
    latest_quality = _parse_obj(latest.get("quality")) if latest else None
    return {
        "latest_date": latest_date,
        "latest_status": latest_status,
        "latest_quality": latest_quality,
        "latest_critical_ok": (
            latest_quality.get("critical_ok") if latest_quality else None
        ),
        "last_trading_day": expected,
        "missing_count": len(missing),
        "missing_days": missing[-10:],
        "stale": bool(missing),
        "checked_at": now.isoformat(timespec="seconds"),
        "scheduler": leek_scheduler.scheduler_status(),
    }


@router.get("/leek/status")
def leek_status():
    return build_leek_status()


@router.get("/leek/runs")
def leek_runs(
    limit: int = Query(20, ge=1, le=100, description="返回条数 1-100"),
    date: str | None = Query(None, description="按报告交易日过滤 YYYY-MM-DD"),
):
    """只读运行台账：按 started_at 倒序；date 可选。"""
    if date is not None and not _DATE_RE.match(date):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    return [runlog.run_payload(r) for r in runlog.list_runs(limit=limit, day=date)]


@router.get("/leek/runs/{run_id}")
def leek_run_detail(run_id: str):
    run = runlog.get_run(run_id)
    if run is None:
        raise HTTPException(404, "运行记录不存在")
    return runlog.run_payload(run)


def _month_records(year: int, month: int) -> list[dict]:
    """某月 leek_days（只读）。"""
    start = f"{year:04d}-{month:02d}-01"
    end = f"{year:04d}-{month:02d}-31"
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date,status,quality FROM leek_days WHERE date BETWEEN ? AND ? "
            "ORDER BY date",
            (start, end),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/leek/calendar")
def leek_calendar(
    year: int = Query(..., ge=2000, le=2100, description="年份 2000-2100"),
    month: int = Query(..., ge=1, le=12, description="月份 1-12"),
):
    """只读月历：每天 {date, trading, has_report, status, critical_ok, quality_present}。

    交易日历来自本地缓存（不触网）；缓存缺失/过期且进程内未加载时 trading=null 并标注，
    不猜测交易日。today/last_trading_day 按 Asia/Shanghai 计算。
    """
    now = datetime.now(TZ)
    today = now.date()
    dates, cal_meta = trade_cal.load_calendar_cached_only()
    date_set = set(dates) if dates else None

    if month == 12:
        first_next = date_cls(year + 1, 1, 1)
    else:
        first_next = date_cls(year, month + 1, 1)
    first = date_cls(year, month, 1)
    n_days = (first_next - first).days

    recs = {r["date"]: r for r in _month_records(year, month)}
    days: list[dict] = []
    for i in range(n_days):
        d = date_cls(year, month, i + 1)
        iso = d.isoformat()
        rec = recs.get(iso)
        quality = _parse_obj(rec.get("quality")) if rec else None
        days.append({
            "date": iso,
            "trading": (iso in date_set) if date_set is not None else None,
            "has_report": rec is not None,
            "status": rec.get("status") if rec else None,
            "critical_ok": quality.get("critical_ok") if isinstance(quality, dict) else None,
            "quality_present": quality is not None,
        })

    last_trading = None
    if dates:
        idx = bisect.bisect_right(dates, today.isoformat()) - 1
        if idx >= 0:
            last_trading = dates[idx]

    return {
        "year": year,
        "month": month,
        "today": today.isoformat(),
        "last_trading_day": last_trading,
        "calendar_ok": cal_meta.get("ok", False),
        "calendar_stale": cal_meta.get("stale", True),
        "calendar_updated_at": cal_meta.get("updated_at"),
        "calendar_note": cal_meta.get("note"),
        "days": days,
    }


def _archive_only_days(known: set[str]) -> list[dict]:
    """归档目录中对不上 DB 的日期（如 2026-12-04）：返回 status=archived，不伪造分数/成功。

    只读扫描 settings.out_root/韭菜指数/*-全天，排除 *_backup-*；不改归档文件与 DB。
    """
    try:
        root = get_settings().out_root / "韭菜指数"
    except Exception:
        return []
    if not root.exists():
        return []
    out: list[dict] = []
    try:
        entries = list(root.iterdir())
    except Exception:
        return []
    for p in entries:
        try:
            if not p.is_dir():
                continue
        except Exception:
            continue
        m = _ARCHIVE_DIR_RE.match(p.name)
        if not m or m.group(1) in known:
            continue
        out.append({
            "date": m.group(1),
            "status": "archived",
            "scores": [],
            "quality": None,
            "quality_present": False,
            "in_ledger": False,
            "created_at": None,
        })
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def _scores(row: dict) -> dict:
    scores = _parse_json(row.get("scores"))
    if not isinstance(scores, list):
        scores = []
    return {"scores": scores, "score_summary": summarize_scores(scores)}


@router.get("/leek/days")
def leek_days():
    rows = _records()
    items: list[dict] = []
    for r in rows:
        quality = _parse_obj(r.get("quality"))
        items.append({
            "date": r["date"],
            "status": r["status"],
            **_scores(r),
            "quality": quality,
            "quality_present": quality is not None,
            "in_ledger": True,
            "created_at": r["created_at"],
        })
    items.extend(_archive_only_days({r["date"] for r in rows}))
    items.sort(key=lambda x: x["date"], reverse=True)
    return {"items": items}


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
    quality = _quality_of(r)
    return {
        "date": r["date"],
        "status": r["status"],
        **_scores(r),
        "degraded": _parse_json(r["degraded"]),
        "quality": quality,
        "quality_present": quality is not None,
        "files": files,
        "created_at": r["created_at"],
    }


@router.post("/leek/run")
def leek_run(payload: dict = Body(default={})):
    mode = payload.get("mode", "live")
    if mode not in ("live", "replay", "backfill"):
        raise HTTPException(400, "mode 应为 live / replay / backfill")
    as_of = payload.get("date") or trade_cal.last_trading_day().isoformat()
    if mode == "backfill":
        # 历史回补允许输入任意日期，自动归一到 ≤ 该日的最近交易日（如 2026-01-31 → 2026-01-30）
        try:
            as_of = trade_cal.last_trading_day(str(as_of)).isoformat()
        except Exception as e:
            raise HTTPException(400, f"无法确定 {as_of} 之前最近的交易日：{e}")
    if not _DATE_RE.match(str(as_of)):
        raise HTTPException(400, "日期格式应为 YYYY-MM-DD")
    risk = None
    if payload.get("risk_attack") is not None and payload.get("risk_defense") is not None:
        risk = (float(payload["risk_attack"]), float(payload["risk_defense"]))
    trigger = "backfill" if mode == "backfill" else "manual"
    # 应用级单运行锁：调度主跑/重试/补跑与手动请求共用；重复请求返回 409
    try:
        leek_scheduler.run_gate_acquire_or_raise()
    except leek_scheduler.RunInProgress as e:
        raise HTTPException(409, str(e)) from None
    try:
        return pipeline.run_leek(
            as_of,
            replay=(mode == "replay"),
            force=bool(payload.get("force")),
            backfill=(mode == "backfill"),
            risk_override=risk,
            trigger=trigger,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except Exception as e:  # 数据源/渲染失败直接反馈给界面
        raise HTTPException(500, f"{type(e).__name__}: {e}")
    finally:
        leek_scheduler.release_run_gate()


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
