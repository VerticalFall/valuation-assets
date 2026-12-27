# -*- coding: utf-8 -*-
"""国家队刷新运行器：子进程执行 skills/national-team-etf/scripts/refresh.py。

- 环境变量 NT_DATA_DIR=backend/data/national_team、PYTHONUTF8=1、cwd=NT_DATA_DIR；
- 超时 600s；stdout/stderr 全部写入 backend/data/national_team/logs/{run_id}.log；
- 解析 refresh.py 的 [n/8] 阶段标记更新 DB stage；
- 失败不覆盖上一份 payload/HTML（运行前快照、失败回滚；从未有过则移除半成品）；
- 进程内同一时间只允许一个 run。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ... import db
from ...config import DATA_DIR, PROJECT_DIR, get_settings
from . import archiver, payload

log = logging.getLogger("valuationos.national_team")
TZ = ZoneInfo("Asia/Shanghai")

SKILL_DIR = PROJECT_DIR / "skills" / "national-team-etf"
REFRESH_SCRIPT = SKILL_DIR / "scripts" / "refresh.py"
NT_DATA_DIR = DATA_DIR / "national_team"
LOGS_DIR = NT_DATA_DIR / "logs"

TIMEOUT_S = 600
STAGE_RE = re.compile(r"\[(\d)/8\]")

_run_lock = threading.Lock()
_active: dict | None = None


class RunInProgress(RuntimeError):
    """已有国家队运行在进行中。"""


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def new_run_id() -> str:
    return uuid.uuid4().hex


def _ensure_dirs() -> None:
    NT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def is_running() -> bool:
    return _active is not None


def current_run() -> dict | None:
    return dict(_active) if _active else None


# --------------------------------------------------------------------------
# DB 台账（写入失败只记日志，绝不影响运行主流程）
# --------------------------------------------------------------------------
def start_record(trigger: str, run_id: str) -> None:
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO national_team_runs(id,trigger,status,stage,started_at) "
                "VALUES(?,?,?,?,?)",
                (run_id, trigger, "running", "start", now_iso()),
            )
    except Exception:
        log.warning("national_team_runs 写入失败（开始，不影响运行）：%s", run_id, exc_info=True)


def set_stage(run_id: str, stage: str) -> None:
    try:
        with db.connect() as conn:
            conn.execute("UPDATE national_team_runs SET stage=? WHERE id=?", (stage, run_id))
    except Exception:
        log.debug("national_team_runs 阶段更新失败：%s %s", run_id, stage, exc_info=True)


def finish_record(
    run_id: str,
    status: str,
    *,
    stage: str | None = None,
    error: str | None = None,
    summary: dict | None = None,
    payload_path: str | None = None,
    html_path: str | None = None,
    log_path: str | None = None,
) -> None:
    s = summary or {}
    stale_any = s.get("stale") or s.get("szse_stale")
    stale_val = 1 if stale_any else 0 if (s.get("stale") is not None or s.get("szse_stale") is not None) else None
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE national_team_runs SET status=?, finished_at=?, stage=?, error=?, "
                "share_date=?, price_date=?, total_mv=?, net_wide=?, net_growth=?, full_net=?, "
                "model_ok=?, stale=?, payload_path=?, html_path=?, log_path=? WHERE id=?",
                (
                    status,
                    now_iso(),
                    stage,
                    error,
                    s.get("share_date"),
                    s.get("price_date"),
                    s.get("total_mv"),
                    s.get("net_wide"),
                    s.get("net_growth"),
                    s.get("full_net"),
                    1 if s.get("model_ok") else 0 if s.get("model_ok") is not None else None,
                    stale_val,
                    payload_path,
                    html_path,
                    log_path,
                    run_id,
                ),
            )
    except Exception:
        log.warning("national_team_runs 写入失败（结束，不影响结果）：%s %s", run_id, status,
                    exc_info=True)


def mark_interrupted(reason: str = "后端重启：运行中断") -> int:
    try:
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE national_team_runs SET status='failed', finished_at=?, error=? "
                "WHERE status='running'",
                (now_iso(), reason),
            )
            return int(cur.rowcount or 0)
    except Exception:
        log.warning("national_team_runs 中断标记失败", exc_info=True)
        return 0


def _row_to_dict(row) -> dict | None:
    return dict(row) if row is not None else None


def get_run(run_id: str) -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM national_team_runs WHERE id=?", (run_id,)
            ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def latest_run() -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM national_team_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def list_runs(limit: int = 20) -> list[dict]:
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM national_team_runs ORDER BY started_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def runs_today(day_iso: str) -> list[dict]:
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM national_team_runs WHERE started_at LIKE ? ORDER BY started_at ASC",
                (f"{day_iso}%",),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def running_run() -> dict | None:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM national_team_runs WHERE status='running' "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return _row_to_dict(row)
    except Exception:
        return None


def duration_s(run: dict | None) -> float | None:
    if not run or not run.get("finished_at"):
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
        "share_date": run.get("share_date"),
        "price_date": run.get("price_date"),
        "total_mv": run.get("total_mv"),
        "net_wide": run.get("net_wide"),
        "net_growth": run.get("net_growth"),
        "full_net": run.get("full_net"),
        "model_ok": (bool(run["model_ok"]) if run.get("model_ok") is not None else None),
        "stale": (bool(run["stale"]) if run.get("stale") is not None else None),
        "payload_path": run.get("payload_path"),
        "html_path": run.get("html_path"),
        "log_path": run.get("log_path"),
        "error": run.get("error"),
    }


# --------------------------------------------------------------------------
# 运行
# --------------------------------------------------------------------------
def _snapshot(run_id: str) -> dict:
    backup: dict[str, str] = {}
    bdir = NT_DATA_DIR / ".backup" / run_id
    for rel in ("payload.json", "site/index.html"):
        src = NT_DATA_DIR / rel
        if src.is_file():
            dst = bdir / Path(rel).name
            bdir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            backup[str(src)] = str(dst)
    return backup


def _restore(backup: dict) -> None:
    for src, dst in backup.items():
        try:
            shutil.copy2(dst, src)
        except Exception:
            log.warning("回滚失败：%s", src, exc_info=True)
    for rel in ("payload.json", "site/index.html"):
        src = NT_DATA_DIR / rel
        if str(src) not in backup and src.exists():
            try:
                src.unlink()
            except Exception:
                log.warning("清理半成品失败：%s", src, exc_info=True)


def refresh_command() -> list[str]:
    return [sys.executable, str(REFRESH_SCRIPT)]


def _run_env() -> dict:
    env = dict(os.environ)
    env["NT_DATA_DIR"] = str(NT_DATA_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"   # 让 [n/8] 阶段标记实时落日志/DB，而不是等进程结束
    env["NT_RMSE_MAX"] = str(get_settings().national_team_rmse_max)
    return env


def _read_stream(proc, logf, run_id: str) -> None:
    try:
        for line in proc.stdout:
            logf.write(line)
            logf.flush()
            m = STAGE_RE.search(line)
            if m:
                set_stage(run_id, f"{m.group(1)}/8")
    except Exception:
        log.debug("读取 refresh.py 输出失败", exc_info=True)


def _execute(trigger: str, run_id: str, *, timeout: int = TIMEOUT_S) -> dict:
    _ensure_dirs()
    log_path = LOGS_DIR / f"{run_id}.log"
    rc = None
    timed_out = False
    launch_error = None
    backup = _snapshot(run_id)

    with open(log_path, "w", encoding="utf-8") as logf:
        logf.write(f"# national-team run {run_id} trigger={trigger} "
                   f"started={now_iso()} timeout={timeout}s\n")
        logf.flush()
        proc = None
        try:
            proc = subprocess.Popen(
                refresh_command(),
                cwd=str(NT_DATA_DIR),
                env=_run_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except Exception as e:
            launch_error = f"启动 refresh.py 失败：{type(e).__name__}: {e}"
            logf.write(launch_error + "\n")
        if proc is not None:
            reader = threading.Thread(target=_read_stream, args=(proc, logf, run_id), daemon=True)
            reader.start()
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    rc = proc.wait(timeout=10)
                except Exception:
                    rc = -1
            reader.join(timeout=10)
            logf.write(f"\n# exit={rc} timed_out={timed_out}\n")
            logf.flush()

    if launch_error or timed_out or rc != 0:
        error = launch_error or (f"运行超时（{timeout}s）" if timed_out else f"refresh.py 退出码 {rc}")
        _restore(backup)
        finish_record(run_id, "failed", stage="error", error=error, log_path=str(log_path))
        return {"run_id": run_id, "status": "failed", "error": error,
                "log_path": str(log_path), "summary": None, "archive": {}}

    try:
        summary = payload.load_payload(
            NT_DATA_DIR / "payload.json",
            rmse_max=float(get_settings().national_team_rmse_max),
        )
    except payload.PayloadError as e:
        _restore(backup)
        finish_record(run_id, "failed", stage="validate",
                      error=f"payload 校验失败：{e}", log_path=str(log_path))
        return {"run_id": run_id, "status": "failed", "error": f"payload 校验失败：{e}",
                "log_path": str(log_path), "summary": None, "archive": {}}

    archive_paths: dict = {}
    try:
        archive_paths = archiver.archive_run(run_id, summary, log_path=log_path)
    except Exception as e:
        log.warning("国家队归档失败（运行本身成功，保留运行时文件）：%s", e, exc_info=True)

    status = "degraded" if (summary.get("stale") or summary.get("szse_stale")) else "succeeded"
    finish_record(
        run_id, status, stage="done", summary=summary,
        payload_path=archive_paths.get("payload_path") or str(NT_DATA_DIR / "payload.json"),
        html_path=archive_paths.get("html_path"),
        log_path=str(log_path),
    )
    return {
        "run_id": run_id,
        "status": status,
        "error": None,
        "log_path": str(log_path),
        "summary": summary,
        "archive": archive_paths,
    }


def _set_active(trigger: str, run_id: str) -> None:
    global _active
    _active = {"id": run_id, "trigger": trigger, "started_at": now_iso()}


def start_run(trigger: str = "manual", *, timeout: int = TIMEOUT_S) -> str:
    """异步启动（POST /run 用）；已有运行 → RunInProgress。返回 run_id。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有国家队运行在进行中")
    run_id = new_run_id()
    try:
        start_record(trigger, run_id)
        _set_active(trigger, run_id)
        threading.Thread(
            target=_worker, args=(trigger, run_id, timeout),
            name=f"nt-run-{run_id[:8]}", daemon=True,
        ).start()
    except Exception:
        _run_lock.release()
        raise
    return run_id


def run_now(trigger: str = "auto", *, timeout: int = TIMEOUT_S) -> dict:
    """同步运行（调度/补跑/测试用）；已有运行 → RunInProgress。"""
    if not _run_lock.acquire(blocking=False):
        raise RunInProgress("已有国家队运行在进行中")
    run_id = new_run_id()
    try:
        start_record(trigger, run_id)
        _set_active(trigger, run_id)
        return _execute(trigger, run_id, timeout=timeout)
    finally:
        _clear_active()
        _run_lock.release()


def _clear_active() -> None:
    global _active
    _active = None


def _worker(trigger: str, run_id: str, timeout: int) -> None:
    try:
        _execute(trigger, run_id, timeout=timeout)
    except Exception:
        log.exception("国家队运行异常：%s", run_id)
        finish_record(run_id, "failed", stage="error", error="运行器内部异常")
    finally:
        _clear_active()
        _run_lock.release()
