# -*- coding: utf-8 -*-
"""两市量能存储：market_volume_daily upsert / 区间读取 / 缺口检测 / 运行台账。

原则
- upsert 使用 COALESCE：新数据为 NULL 的字段绝不覆盖旧值；也绝不写 0 兜底；
- 只保存双边完整日（由 fetch.build_pairs 保证）；旧数据只增不删；
- 运行台账写 ``volume_refresh_runs``；最近运行/中断标记可查；
- 状态快照可原子写 ``backend/data/volume/state.json``（运维排障用，GET 不依赖它）。
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date, datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from ... import db
from ...config import DATA_DIR

TZ = ZoneInfo("Asia/Shanghai")
VOLUME_DIR = DATA_DIR / "volume"
DATA_READY_TIME = dtime(15, 10)   # 腾讯当日收盘行通常 15:10 后可用；之前应视为“前一交易日”

TRIGGERS = ("auto", "manual", "catch_up")
STATUSES = ("running", "succeeded", "degraded", "failed")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 日序列表
# ---------------------------------------------------------------------------
_UPSERT_SQL = """
INSERT INTO market_volume_daily(
    date, sh_amount, sz_amount, total_amount, sh_volume, sz_volume,
    sh_close, sz_close, source, fetched_at)
VALUES(?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(date) DO UPDATE SET
    sh_amount=COALESCE(excluded.sh_amount, sh_amount),
    sz_amount=COALESCE(excluded.sz_amount, sz_amount),
    total_amount=COALESCE(excluded.total_amount, total_amount),
    sh_volume=COALESCE(excluded.sh_volume, sh_volume),
    sz_volume=COALESCE(excluded.sz_volume, sz_volume),
    sh_close=COALESCE(excluded.sh_close, sh_close),
    sz_close=COALESCE(excluded.sz_close, sz_close),
    source=COALESCE(excluded.source, source),
    fetched_at=COALESCE(excluded.fetched_at, fetched_at)
"""


def upsert_daily(rows: list[dict]) -> int:
    """幂等写入配对日行；NULL 字段不覆盖旧值。返回写入/更新行数。"""
    if not rows:
        return 0
    payload = []
    for r in rows:
        if not r.get("date"):
            continue
        sh = r.get("sh_amount")
        sz = r.get("sz_amount")
        total = r.get("total_amount")
        # 校验一致性：不允许把 0/不一致的总和写入
        if total is None and sh is not None and sz is not None:
            total = sh + sz
        if total is not None and sh is not None and sz is not None:
            if abs(total - (sh + sz)) > max(1.0, abs(total) * 1e-9):
                continue
        payload.append((
            r["date"], sh, sz, total,
            r.get("sh_volume"), r.get("sz_volume"),
            r.get("sh_close"), r.get("sz_close"),
            r.get("source"), r.get("fetched_at") or now_iso(),
        ))
    if not payload:
        return 0
    with db.connect() as conn:
        conn.executemany(_UPSERT_SQL, payload)
    return len(payload)


def _row_to_dict(row) -> dict | None:
    return dict(row) if row is not None else None


def read_daily(*, start: str | None = None, end: str | None = None,
               descending: bool = False) -> list[dict]:
    """按日期区间读取日行（升序默认）。"""
    sql = "SELECT * FROM market_volume_daily"
    clauses, args = [], []
    if start:
        clauses.append("date >= ?")
        args.append(start)
    if end:
        clauses.append("date <= ?")
        args.append(end)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY date " + ("DESC" if descending else "ASC")
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def latest_daily() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM market_volume_daily ORDER BY date DESC LIMIT 1"
        ).fetchone()
    return _row_to_dict(row)


def count_daily() -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM market_volume_daily").fetchone()
    return int(row["c"]) if row else 0


def stored_dates(start: str | None = None, end: str | None = None) -> set[str]:
    sql = "SELECT date FROM market_volume_daily"
    clauses, args = [], []
    if start:
        clauses.append("date >= ?")
        args.append(start)
    if end:
        clauses.append("date <= ?")
        args.append(end)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    with db.connect() as conn:
        return {r["date"] for r in conn.execute(sql, tuple(args)).fetchall()}


# ---------------------------------------------------------------------------
# 交易日历（只读缓存，不触网）
# ---------------------------------------------------------------------------
def _calendar_cached() -> tuple[list[str] | None, dict]:
    try:
        from ..leek import calendar as trade_cal

        return trade_cal.load_calendar_cached_only()
    except Exception:
        return None, {"ok": False, "stale": True, "source": "none",
                      "note": "交易日历模块不可用"}


def expected_data_day(now: datetime | None = None) -> dict:
    """当前时点“应有数据日”的推导（只读缓存日历，不触网）。

    - 交易日 15:10 之前：当日收盘数据尚未发布 → 应有数据日为前一交易日；
    - 其余时点：应有数据日为 ≤now 的最近交易日（周末/节日为上一交易日）。
    返回 {date, source:"calendar"|"none"|"weekday", note}
    """
    now = now or datetime.now(TZ)
    dates, meta = _calendar_cached()
    if dates:
        try:
            from ..leek import calendar as trade_cal

            last = trade_cal.last_trading_day(now.date())
            # 交易日且未到 15:10：当日数据通常未发布，按前一交易日要求
            if last == now.date() and now.time() < DATA_READY_TIME:
                last = trade_cal.prev_trading_day(last)
            return {"date": last.isoformat(), "source": "calendar", "note": None}
        except Exception:
            pass
    # 日历不可用：工作日粗略回退（绝不判定具体交易日，只用于 stale 提示）
    ref = now.date()
    if ref.weekday() >= 5:
        ref = date.fromordinal(ref.toordinal() - (ref.weekday() - 4))
    return {"date": ref.isoformat(), "source": "weekday",
            "note": "交易日历缓存不可用，按工作日近似（可能把节假日误计）"}


def missing_recent(recent_n: int = 60, now: datetime | None = None) -> list[str]:
    """最近 recent_n 个交易日（≤应有数据日）中缺失的日期（升序）。"""
    now = now or datetime.now(TZ)
    dates, meta = _calendar_cached()
    if not dates:
        return []
    try:
        from ..leek import calendar as trade_cal

        expected = expected_data_day(now)
        last = expected["date"] if expected.get("date") else now.date().isoformat()
        window = trade_cal.recent_trading_days(recent_n, ref=last)
    except Exception:
        return []
    if not window:
        return []
    have = stored_dates(window[0], window[-1])
    return [d for d in window if d not in have]


# ---------------------------------------------------------------------------
# 运行台账
# ---------------------------------------------------------------------------
def record_run(run_id: str, trigger: str, *, stage: str = "start",
               started_at: str | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO volume_refresh_runs(id,trigger,status,stage,started_at) "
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
        conn.execute(f"UPDATE volume_refresh_runs SET {', '.join(fields)} WHERE id=?",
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
            "SELECT * FROM volume_refresh_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return _decode_run(row)


def latest_finished_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM volume_refresh_runs WHERE status!='running' "
            "ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return _decode_run(row)


def running_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM volume_refresh_runs WHERE status='running' "
            "ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return _decode_run(row)


def list_runs(limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM volume_refresh_runs ORDER BY started_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [d for d in (_decode_run(r) for r in rows) if d]


def mark_interrupted(reason: str = "后端重启：量能刷新中断") -> int:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE volume_refresh_runs SET status='failed', finished_at=?, error=? "
            "WHERE status='running'",
            (now_iso(), reason),
        )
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
# 状态快照（运维排障；GET 不读取）
# ---------------------------------------------------------------------------
def ensure_dir() -> None:
    VOLUME_DIR.mkdir(parents=True, exist_ok=True)


def atomic_write_json(path: Path, payload) -> None:
    ensure_dir()
    fd, tmp_name = tempfile.mkstemp(prefix=".volume-", suffix=".json",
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
        atomic_write_json(VOLUME_DIR / "state.json", payload)
    except Exception:
        pass


def read_state() -> dict | None:
    try:
        path = VOLUME_DIR / "state.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None
