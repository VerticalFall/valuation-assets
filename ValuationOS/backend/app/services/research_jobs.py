# -*- coding: utf-8 -*-
"""巴菲特研究任务编排：prompt 构造、ProcessJob 执行、产物验收与入库。"""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

from .. import db
from ..config import DATA_DIR, get_settings
from . import reports_index
from .agent_runner import ProcessJob

PROMPT_FILE = Path(__file__).resolve().parents[2] / "resources" / "prompts" / "buffett_research.md"
SAFE_RE = re.compile(r"[^0-9A-Za-z一-鿿.\-]+")

DEFAULT_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘", "PDF"]

_running: dict[str, ProcessJob] = {}
_lock = threading.Lock()
_sem: threading.BoundedSemaphore | None = None


def _semaphore() -> threading.BoundedSemaphore:
    global _sem
    if _sem is None:
        _sem = threading.BoundedSemaphore(max(1, get_settings().max_concurrent_research))
    return _sem


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sanitize(name: str, fallback: str = "未命名") -> str:
    cleaned = SAFE_RE.sub("_", name.strip()).strip("_")
    return cleaned or fallback


def jobs_root() -> Path:
    p = DATA_DIR / "jobs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def events_path(job_id: str) -> Path:
    return jobs_root() / job_id / "events.jsonl"


def _update(job_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with db.connect() as conn:
        conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))


def mark_orphans() -> None:
    """服务重启后，把中断的排队/运行中任务标记失败。"""
    with db.connect() as conn:
        conn.execute(
            "UPDATE jobs SET status='failed', error=?, finished_at=? "
            "WHERE type='research' AND status IN ('queued','running')",
            ("服务重启导致任务中断", _now()),
        )


def build_prompt(params: dict, out_dir: Path, workdir: Path) -> str:
    s = get_settings()
    tmpl = PROMPT_FILE.read_text(encoding="utf-8")
    deliverables = "、".join(params["deliverables"]) if params.get("deliverables") else "、".join(DEFAULT_DELIVERABLES)
    repl = {
        "{{SKILL_DIR}}": str(s.buffett_skill_dir),
        "{{OUT_DIR}}": str(out_dir),
        "{{WORKDIR}}": str(workdir),
        "{{COMPANY}}": params["company"],
        "{{CODE}}": params["code"],
        "{{MARKET}}": params["market"],
        "{{DATE}}": params["report_date"],
        "{{FOCUS}}": params["focus"],
        "{{DELIVERABLES}}": deliverables,
    }
    for key, value in repl.items():
        tmpl = tmpl.replace(key, value)
    return tmpl


def create_job(payload: dict) -> dict:
    company = (payload.get("company") or "").strip()
    if not company:
        raise ValueError("公司名称必填")
    market_raw = (payload.get("market") or "自动识别").strip()
    code = (payload.get("code") or "").strip() or "待核实"
    focus = (payload.get("focus") or "无特别要求，按标准完整研究执行").strip()
    deliverables = payload.get("deliverables") or DEFAULT_DELIVERABLES
    if not isinstance(deliverables, list):
        deliverables = DEFAULT_DELIVERABLES

    s = get_settings()
    report_date = date.today().isoformat()
    market_dir = _sanitize(market_raw if market_raw != "自动识别" else "待定", "待定")
    folder = f"{_sanitize(code, '待核实')}-{report_date}"
    out_dir = s.out_root / "个股研究" / market_dir / folder
    job_id = uuid.uuid4().hex[:12]
    workdir = jobs_root() / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)

    params = {
        "company": company, "code": code, "market": market_raw,
        "focus": focus, "deliverables": deliverables,
        "report_date": report_date, "out_dir": str(out_dir), "workdir": str(workdir),
    }
    prompt = build_prompt(params, out_dir, workdir)
    (workdir / "params.json").write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")

    with db.connect() as conn:
        conn.execute(
            """INSERT INTO jobs(id,type,status,title,params,output_dir,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (job_id, "research", "queued", f"{company}（{code}）巴菲特框架研究",
             json.dumps(params, ensure_ascii=False), str(out_dir), _now()),
        )
    threading.Thread(target=_run, args=(job_id, prompt, out_dir, params), daemon=True, name=f"research-{job_id}").start()
    return get_job(job_id) or {}


def _run(job_id: str, prompt: str, out_dir: Path, params: dict) -> None:
    with _semaphore():
        job = ProcessJob(job_id, jobs_root() / job_id,
                         timeout_min=get_settings().research_timeout_min)
        with _lock:
            _running[job_id] = job
        _update(job_id, status="running", started_at=_now())
        try:
            job.run(prompt)
        finally:
            artifacts: list[str] = []
            if out_dir.exists():
                artifacts = sorted(p.name for p in out_dir.iterdir() if p.is_file())
            has_md = any(a.endswith(".md") for a in artifacts)
            if job.canceled:
                status = "canceled"
            elif job.exit_code == 0 and has_md:
                status = "succeeded"
            elif artifacts:
                status = "partial"
            else:
                status = "failed"
            _update(
                job_id, status=status, finished_at=_now(),
                session_id=job.session_id,
                usage=json.dumps(job.usage, ensure_ascii=False) if job.usage else None,
                error=job.error,
            )
            if artifacts:
                try:
                    reports_index.scan_all()
                except Exception:
                    pass
            with _lock:
                _running.pop(job_id, None)


def _artifact_list(out_dir: str | None) -> list[dict]:
    if not out_dir:
        return []
    d = Path(out_dir)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.iterdir(), key=lambda x: x.name):
        if p.is_file():
            kind = reports_index.KIND_BY_SUFFIX.get(p.suffix.lower(), "other")
            out.append({"name": p.name, "kind": kind, "size": p.stat().st_size})
    return out


def get_job(job_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
    try:
        data["params"] = json.loads(data.get("params") or "{}")
    except Exception:
        data["params"] = {}
    data["artifacts"] = _artifact_list(data.get("output_dir"))
    with _lock:
        data["live"] = job_id in _running
    return data


def list_jobs(limit: int = 50) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id,status,title,created_at,started_at,finished_at,output_dir,error "
            "FROM jobs WHERE type='research' ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def cancel_job(job_id: str) -> bool:
    with _lock:
        job = _running.get(job_id)
    if job:
        job.cancel()
        return True
    row = get_job(job_id)
    if row and row["status"] in ("queued", "running"):
        _update(job_id, status="canceled", finished_at=_now(), error="用户在排队中取消")
        return True
    return False
