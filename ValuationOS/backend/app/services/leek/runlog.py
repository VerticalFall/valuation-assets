# -*- coding: utf-8 -*-
"""韭菜运行台账（leek_runs）：每次 run 的开始/阶段/结束记录与只读查询。

设计原则
- 台账是“附加信息”：任何写入失败都只记日志，绝不影响报告产出与调度主流程；
- 时间戳统一为 Asia/Shanghai 的 ISO 字符串（带时区），便于跨进程推导 duration/retry；
- trigger 取值：auto（15:10 定时）/ manual（API 手动）/ catch_up（启动补跑）/ retry（自动重试）/ backfill（历史回补）。
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from ... import db

log = logging.getLogger("valuationos.leek")

TZ = ZoneInfo("Asia/Shanghai")
TRIGGERS = ("auto", "manual", "catch_up", "retry", "backfill")
STATUSES = ("running", "succeeded", "degraded", "failed", "canceled")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def new_run_id() -> str:
    return uuid.uuid4().hex


def _row_to_dict(row) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    raw = data.pop("summary_json", None)
    try:
        data["summary"] = json.loads(raw) if raw else None
    except Exception:
        data["summary"] = None
    return data


def start_run(date: str, trigger: str, *, stage: str = "start", run_id: str | None = None) -> str:
    """插入 running 记录并返回 run_id（写入失败仅记日志，返回 id 供后续更新）。"""
    run_id = run_id or new_run_id()
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO leek_runs(id,date,trigger,status,stage,started_at) "
                "VALUES(?,?,?,?,?,?)",
                (run_id, date, trigger, "running", stage, now_iso()),
            )
    except Exception:
        log.warning("leek_runs 写入失败（开始记录，不影响报告）：%s", run_id, exc_info=True)
    return run_id


def set_stage(run_id: str, stage: str) -> None:
    """更新阶段（collect/score/narrate/render/archive/done...），失败仅记日志。"""
    if not run_id or not stage:
        return
    try:
        with db.connect() as conn:
            conn.execute("UPDATE leek_runs SET stage=? WHERE id=?", (stage, run_id))
    except Exception:
        log.debug("leek_runs 阶段更新失败（不影响报告）：%s %s", run_id, stage, exc_info=True)


def finish_run(
    run_id: str,
    status: str,
    *,
    summary: dict | None = None,
    error: str | None = None,
    stage: str | None = None,
) -> None:
    """结束记录：正常 / 降级 / 失败；失败仅记日志，不改写异常语义。"""
    if not run_id:
        return
    try:
        summary_json = None
        if summary is not None:
            summary_json = json.dumps(summary, ensure_ascii=False, default=str)
        with db.connect() as conn:
            if stage:
                conn.execute(
                    "UPDATE leek_runs SET status=?, finished_at=?, error=?, summary_json=?, stage=? "
                    "WHERE id=?",
                    (status, now_iso(), error, summary_json, stage, run_id),
                )
            else:
                conn.execute(
                    "UPDATE leek_runs SET status=?, finished_at=?, error=?, summary_json=? "
                    "WHERE id=?",
                    (status, now_iso(), error, summary_json, run_id),
                )
    except Exception:
        log.warning("leek_runs 写入失败（结束记录，不影响报告）：%s %s", run_id, status, exc_info=True)


def mark_interrupted(reason: str = "后端重启：运行中断") -> int:
    """把遗留的 running 记录标为 failed（进程崩溃/重启后调用），返回影响行数。"""
    try:
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE leek_runs SET status='failed', finished_at=?, error=? "
                "WHERE status='running'",
                (now_iso(), reason),
            )
            return int(cur.rowcount or 0)
    except Exception:
        log.warning("leek_runs 中断标记失败", exc_info=True)
        return 0


def get_run(run_id: str) -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM leek_runs WHERE id=?", (run_id,)
            ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def runs_for_date(day: str) -> list[dict]:
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leek_runs WHERE date=? ORDER BY started_at ASC", (day,)
            ).fetchall()
        return [d for d in (_row_to_dict(r) for r in rows) if d]
    except Exception:
        return []


def list_runs(limit: int = 20, day: str | None = None) -> list[dict]:
    """运行记录列表（只读）：按 started_at 倒序，可选按报告日期过滤。"""
    try:
        with db.connect() as conn:
            if day:
                rows = conn.execute(
                    "SELECT * FROM leek_runs WHERE date=? "
                    "ORDER BY started_at DESC LIMIT ?",
                    (day, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM leek_runs ORDER BY started_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [d for d in (_row_to_dict(r) for r in rows) if d]
    except Exception:
        return []


def latest_run(triggers: tuple[str, ...] | None = None) -> dict | None:
    """最近一条 run（可按 trigger 过滤；running 记录也会返回）。"""
    try:
        with db.connect() as conn:
            if triggers:
                marks = ",".join("?" for _ in triggers)
                row = conn.execute(
                    f"SELECT * FROM leek_runs WHERE trigger IN ({marks}) "
                    "ORDER BY started_at DESC LIMIT 1",
                    tuple(triggers),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM leek_runs ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def latest_finished_run(triggers: tuple[str, ...] | None = None) -> dict | None:
    """最近一条已结束（非 running）的 run。"""
    try:
        with db.connect() as conn:
            if triggers:
                marks = ",".join("?" for _ in triggers)
                row = conn.execute(
                    f"SELECT * FROM leek_runs WHERE status!='running' AND trigger IN ({marks}) "
                    "ORDER BY started_at DESC LIMIT 1",
                    tuple(triggers),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM leek_runs WHERE status!='running' "
                    "ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def running_run() -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM leek_runs WHERE status='running' "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def latest_report() -> dict | None:
    """最新报告（leek_days），含 quality 是否存在的标记。"""
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT date,status,quality,created_at FROM leek_days "
                "ORDER BY date DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        quality = None
        if data.get("quality"):
            try:
                quality = json.loads(data["quality"])
            except Exception:
                quality = None
        data["quality_present"] = quality is not None
        data["critical_ok"] = quality.get("critical_ok") if isinstance(quality, dict) else None
        data["quality"] = quality
        return data
    except Exception:
        return None


def duration_s(run: dict | None) -> float | None:
    """由 started_at/finished_at 推导运行时长（秒）。"""
    if not run:
        return None
    try:
        started = datetime.fromisoformat(run["started_at"])
        if not run.get("finished_at"):
            return None
        finished = datetime.fromisoformat(run["finished_at"])
        return round((finished - started).total_seconds(), 1)
    except Exception:
        return None


def run_payload(run: dict | None) -> dict | None:
    """API 输出的单条 run 摘要（不含大字段 summary 原文，含解析后的 summary）。"""
    if not run:
        return None
    return {
        "id": run.get("id"),
        "date": run.get("date"),
        "trigger": run.get("trigger"),
        "status": run.get("status"),
        "stage": run.get("stage"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "duration_s": duration_s(run),
        "error": run.get("error"),
        "summary": run.get("summary"),
    }
