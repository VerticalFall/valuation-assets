# -*- coding: utf-8 -*-
"""宏观长表 / 美联储事件 / 运行台账的存储层（只读写，不触网）。

原则
- series 白名单固定；value 必须为有限正数（不写 0/NaN/NULL 覆盖旧值）；
- upsert 全程 COALESCE：抓取失败保留旧值；
- GET 只读本地 DB / state.json。
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ... import db
from ...config import DATA_DIR
from .fetch import SERIES_WHITELIST

TZ = ZoneInfo("Asia/Shanghai")
MACRO_DIR = DATA_DIR / "macro"

TRIGGERS = ("auto", "manual", "catch_up", "retry", "leek", "dividend")
STATUSES = ("running", "succeeded", "degraded", "failed")
# 可用（视为“有成功 run”）的状态：degraded 表示部分源失败但旧值保留。
SUCCESS_STATUSES = ("succeeded", "degraded")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _valid_value(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f <= 0:
        return None
    return f


# ---------------------------------------------------------------------------
# 宏观日序列
# ---------------------------------------------------------------------------
_ASSET_UPSERT = """
INSERT INTO macro_asset_daily(series, date, value, source, fetched_at)
VALUES(?,?,?,?,?)
ON CONFLICT(series, date) DO UPDATE SET
    value=COALESCE(excluded.value, value),
    source=COALESCE(excluded.source, source),
    fetched_at=COALESCE(excluded.fetched_at, fetched_at)
"""


def upsert_assets(rows: list[dict]) -> int:
    payload = []
    for r in rows or []:
        series = (r.get("series") or "").strip()
        day = (r.get("date") or "").strip()
        if series not in SERIES_WHITELIST or not day:
            continue
        value = _valid_value(r.get("value"))
        if value is None:
            continue
        payload.append((series, day, value, r.get("source"),
                        r.get("fetched_at") or now_iso()))
    if not payload:
        return 0
    with db.connect() as conn:
        conn.executemany(_ASSET_UPSERT, payload)
    return len(payload)


def read_series(series: str, *, start: str | None = None,
                end: str | None = None) -> list[dict]:
    if series not in SERIES_WHITELIST:
        raise ValueError(f"未知 series：{series}")
    sql = "SELECT series, date, value, source, fetched_at FROM macro_asset_daily WHERE series=?"
    args: list = [series]
    if start:
        sql += " AND date>=?"
        args.append(start)
    if end:
        sql += " AND date<=?"
        args.append(end)
    sql += " ORDER BY date ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def series_map(series: str) -> dict[str, float]:
    return {r["date"]: r["value"] for r in read_series(series)}


def series_whitelist() -> tuple[str, ...]:
    return SERIES_WHITELIST


def last_dates() -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    with db.connect() as conn:
        for series in SERIES_WHITELIST:
            row = conn.execute(
                "SELECT MAX(date) AS d FROM macro_asset_daily WHERE series=?",
                (series,)).fetchone()
            out[series] = row["d"] if row else None
    return out


def latest_values() -> dict[str, dict | None]:
    out: dict[str, dict | None] = {}
    with db.connect() as conn:
        for series in SERIES_WHITELIST:
            row = conn.execute(
                "SELECT date, value, source, fetched_at FROM macro_asset_daily "
                "WHERE series=? ORDER BY date DESC LIMIT 1", (series,)).fetchone()
            out[series] = dict(row) if row else None
    return out


def count_assets() -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM macro_asset_daily").fetchone()
    return int(row["c"]) if row else 0


def max_fetched_at() -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(fetched_at) AS t FROM macro_asset_daily").fetchone()
    return row["t"] if row else None


# ---------------------------------------------------------------------------
# 美联储目标利率事件
# ---------------------------------------------------------------------------
_EVENT_UPSERT = """
INSERT INTO macro_rate_events(
    date, direction, change_bp, target_low, target_high, source, fetched_at)
VALUES(?,?,?,?,?,?,?)
ON CONFLICT(date) DO UPDATE SET
    direction=COALESCE(excluded.direction, direction),
    change_bp=COALESCE(excluded.change_bp, change_bp),
    target_low=COALESCE(excluded.target_low, target_low),
    target_high=COALESCE(excluded.target_high, target_high),
    source=COALESCE(excluded.source, source),
    fetched_at=COALESCE(excluded.fetched_at, fetched_at)
"""


def upsert_rate_events(events: list[dict]) -> int:
    fetched_at = now_iso()
    payload = []
    for e in events or []:
        day = (e.get("date") or "").strip()
        direction = e.get("direction")
        if not day or direction not in ("hike", "cut"):
            continue
        change_bp = e.get("change_bp")
        try:
            change_bp = int(change_bp)
        except (TypeError, ValueError):
            continue
        low = e.get("target_low")
        high = e.get("target_high")
        try:
            low = float(low)
            high = float(high)
        except (TypeError, ValueError):
            continue
        if high < low:
            low, high = high, low
        payload.append((day, direction, change_bp, low, high,
                        "federalreserve_openmarket", fetched_at))
    if not payload:
        return 0
    with db.connect() as conn:
        conn.executemany(_EVENT_UPSERT, payload)
    return len(payload)


def read_events(*, start: str | None = None, end: str | None = None) -> list[dict]:
    sql = ("SELECT date, direction, change_bp, target_low, target_high, "
           "source, fetched_at FROM macro_rate_events")
    clauses, args = [], []
    if start:
        clauses.append("date>=?")
        args.append(start)
    if end:
        clauses.append("date<=?")
        args.append(end)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY date ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def events_verified_at() -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(fetched_at) AS t FROM macro_rate_events").fetchone()
    return row["t"] if row else None


def count_events() -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM macro_rate_events").fetchone()
    return int(row["c"]) if row else 0


# ---------------------------------------------------------------------------
# 运行台账（macro_refresh_runs）
# ---------------------------------------------------------------------------
def record_run(run_id: str, trigger: str, *, stage: str = "start",
               started_at: str | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO macro_refresh_runs(id,trigger,status,stage,started_at) "
            "VALUES(?,?,?,?,?)",
            (run_id, trigger, "running", stage, started_at or now_iso()),
        )


def update_run(run_id: str, *, status: str | None = None,
               stage: str | None = None, finished_at: str | None = None,
               error: str | None = None, summary: dict | None = None) -> None:
    fields, args = [], []
    if status is not None:
        fields.append("status=?")
        args.append(status)
    if stage is not None:
        fields.append("stage=?")
        args.append(stage)
    if finished_at is not None:
        fields.append("finished_at=?")
        args.append(finished_at)
    if error is not None:
        fields.append("error=?")
        args.append(error)
    if summary is not None:
        fields.append("summary_json=?")
        args.append(json.dumps(summary, ensure_ascii=False, default=str))
    if not fields:
        return
    args.append(run_id)
    with db.connect() as conn:
        conn.execute(f"UPDATE macro_refresh_runs SET {', '.join(fields)} WHERE id=?",
                     tuple(args))


def _decode_run(row) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    raw = data.pop("summary_json", None)
    try:
        data["summary"] = json.loads(raw) if raw else None
    except Exception:
        data["summary"] = None
    return data


def latest_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM macro_refresh_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return _decode_run(row)


def latest_finished_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM macro_refresh_runs WHERE status!='running' "
            "ORDER BY started_at DESC LIMIT 1").fetchone()
    return _decode_run(row)


def running_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM macro_refresh_runs WHERE status='running' "
            "ORDER BY started_at DESC LIMIT 1").fetchone()
    return _decode_run(row)


def list_runs(limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM macro_refresh_runs ORDER BY started_at DESC LIMIT ?",
            (int(limit),)).fetchall()
    return [d for d in (_decode_run(r) for r in rows) if d]


def runs_finished_on(date_iso: str) -> list[dict]:
    """某日（Asia/Shanghai，按 finished_at 日期）已结束的刷新记录，升序。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM macro_refresh_runs "
            "WHERE status!='running' AND finished_at LIKE ? "
            "ORDER BY started_at ASC", (f"{date_iso}%",)).fetchall()
    return [d for d in (_decode_run(r) for r in rows) if d]


def successful_run_on(date_iso: str) -> dict | None:
    """某日最后一次可用（succeeded/degraded）刷新；无则 None。"""
    rows = [r for r in runs_finished_on(date_iso)
            if r.get("status") in SUCCESS_STATUSES]
    return rows[-1] if rows else None


def latest_success_run() -> dict | None:
    marks = ",".join("?" for _ in SUCCESS_STATUSES)
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT * FROM macro_refresh_runs WHERE status IN ({marks}) "
            "ORDER BY finished_at DESC LIMIT 1", SUCCESS_STATUSES).fetchone()
    return _decode_run(row)


def mark_interrupted(reason: str = "后端重启：宏观刷新中断") -> int:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE macro_refresh_runs SET status='failed', finished_at=?, error=? "
            "WHERE status='running'", (now_iso(), reason))
        return int(cur.rowcount or 0)


def duration_s(run: dict | None) -> float | None:
    if not run or not run.get("started_at") or not run.get("finished_at"):
        return None
    try:
        started = datetime.fromisoformat(run["started_at"])
        finished = datetime.fromisoformat(run["finished_at"])
        return round((finished - started).total_seconds(), 1)
    except Exception:
        return None


def run_payload(run: dict | None) -> dict | None:
    if not run:
        return None
    return {
        "id": run.get("id"),
        "trigger": run.get("trigger"),
        "status": run.get("status"),
        "stage": run.get("stage"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "duration_s": duration_s(run),
        "error": run.get("error"),
        "summary": run.get("summary"),
    }


# ---------------------------------------------------------------------------
# state.json（运维排障；GET 只读，不触网）
# ---------------------------------------------------------------------------
def ensure_dir() -> None:
    MACRO_DIR.mkdir(parents=True, exist_ok=True)


def _atomic_write_json(path: Path, payload) -> None:
    ensure_dir()
    fd, tmp_name = tempfile.mkstemp(prefix=".macro-", suffix=".json",
                                    dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def write_state(payload: dict) -> None:
    try:
        _atomic_write_json(MACRO_DIR / "state.json", payload)
    except Exception:
        pass


def read_state() -> dict | None:
    try:
        path = MACRO_DIR / "state.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None
