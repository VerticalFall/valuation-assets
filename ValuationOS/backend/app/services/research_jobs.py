# -*- coding: utf-8 -*-
"""巴菲特研究任务编排：prompt 构造、ProcessJob 执行、产物验收与入库。"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

from .. import db
from ..config import DATA_DIR, get_settings
from . import ai_providers, reports_index
from .agent_runner import ProcessJob
from .research_delivery import inspect_delivery
from .intake import (
    CODE_PENDING,
    clean_text,
    extract_code,
    is_confirmation,
    normalize_deliverables,
    normalize_market,
)

PROMPT_DIR = Path(__file__).resolve().parents[2] / "resources" / "prompts"
PROMPT_FILE = PROMPT_DIR / "buffett_research.md"
QUICK_PROMPT_FILE = PROMPT_DIR / "buffett_research_quick.md"
SAFE_RE = re.compile(r"[^0-9A-Za-z一-鿿.\-]+")

QUICK_MAX_TURNS = 45
QUICK_TIMEOUT_MIN = 12
VALID_MODES = ("quick", "full")
QUOTA_RE = re.compile(
    r"(usage limit|rate[\s_-]?limit|429|quota|credit|insufficient|overload|"
    r"exceeded your|额度|配额|用量|余额不足)",
    re.IGNORECASE,
)

DEFAULT_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘", "PDF"]
QUICK_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘"]
RESUMABLE_STATUSES = ("paused", "failed", "canceled", "partial")

# 运行期初稿探测：MD 首次出现即记录事件并触发一次索引扫描（不重复扫描）。
REPORT_WATCH_INTERVAL_S = 5.0
REPORT_READY_FILE = "report_ready.json"

_running: dict[str, ProcessJob] = {}
_lock = threading.Lock()
_sem: "_ConcurrencyGate | None" = None
_report_ready_lock = threading.Lock()
_report_ready_seen: set[str] = set()  # 本进程内已记录过初稿的 job（防重复事件/扫描）


class _ConcurrencyGate:
    """可动态调整上限的并发闸门（替代一次性创建的 BoundedSemaphore）。

    - 无运行中任务：set_limit 立即生效；
    - 有运行中任务：记录 pending，等所有运行中任务结束（running==0）后应用；
    - pending 期间新的 acquire 会等待，避免旧上限继续放行新任务。
    所有状态变更都在同一把 Condition 锁内完成，重建不替换对象，旧等待者不会逃逸。
    """

    def __init__(self, limit: int):
        self._cond = threading.Condition()
        self.limit = max(1, int(limit or 1))
        self.pending: int | None = None
        self.running = 0

    def __enter__(self):
        with self._cond:
            while self.pending is not None or self.running >= self.limit:
                self._cond.wait()
            self.running += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        with self._cond:
            self.running = max(0, self.running - 1)
            if self.running == 0 and self.pending is not None:
                self.limit = self.pending
                self.pending = None
            self._cond.notify_all()
        return False

    def set_limit(self, limit: int) -> None:
        limit = max(1, int(limit or 1))
        with self._cond:
            if self.running == 0:
                self.limit = limit
                self.pending = None
            elif limit == self.limit:
                # 保存同值：取消可能存在的 pending，避免无谓阻塞新任务
                self.pending = None
            else:
                self.pending = limit
            self._cond.notify_all()

    def state(self) -> dict:
        with self._cond:
            return {"limit": self.limit, "pending": self.pending, "running": self.running}


def _semaphore() -> "_ConcurrencyGate":
    global _sem
    with _lock:
        if _sem is None:
            _sem = _ConcurrencyGate(max(1, get_settings().max_concurrent_research))
        return _sem


def rebuild_semaphore(limit: int) -> dict:
    """按新的并发上限重建闸门：空闲立即生效，忙碌时 pending 到当前任务结束。"""
    gate = _semaphore()
    gate.set_limit(limit)
    return gate.state()


def semaphore_state() -> dict:
    """{limit, pending, running}：并发生效值 / 待生效值 / 运行中任务数。"""
    with _lock:
        gate = _sem
    if gate is None:
        limit = max(1, get_settings().max_concurrent_research)
        return {"limit": limit, "pending": None, "running": 0}
    return gate.state()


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


def _md_files(out_dir: Path) -> list[dict]:
    """交付目录中的 Markdown 清单（初稿探测用；目录不存在时为空）。"""
    if not out_dir.exists():
        return []
    files: list[dict] = []
    try:
        for p in sorted(out_dir.iterdir(), key=lambda x: x.name):
            if p.is_file() and p.suffix.lower() == ".md" and p.stat().st_size > 0:
                files.append({"name": p.name, "kind": "md", "size": p.stat().st_size})
    except OSError:
        return []
    return files


def _report_ready_path(job_id: str) -> Path:
    return jobs_root() / job_id / REPORT_READY_FILE


def _read_report_ready(job_id: str, out_dir: str | None) -> dict | None:
    """读取初稿标记；初稿文件清单优先复用交付目录当前状态（重命名/修订后仍可打开）。"""
    try:
        info = json.loads(_report_ready_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict) or not info.get("report_ready_at"):
        return None
    files = _md_files(Path(out_dir)) if out_dir else []
    if not files:
        files = [f for f in info.get("files") or [] if isinstance(f, dict)]
    return {"report_ready_at": str(info["report_ready_at"]), "files": files}


def _mark_report_ready(job: ProcessJob, out_dir: Path) -> dict | None:
    """首次发现文字报告：写标记 + emit 阶段事件 + 触发一次研报库扫描。

    幂等：同一 job 本进程只做一次，跨进程以标记文件为准；失败不影响主任务。
    """
    files = _md_files(out_dir)
    if not files:
        return None
    job_id = job.job_id
    marker = _report_ready_path(job_id)
    with _report_ready_lock:
        if job_id in _report_ready_seen or marker.exists():
            return None
        _report_ready_seen.add(job_id)
        info = {"report_ready_at": _now(), "files": files}
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            tmp = marker.with_name(marker.name + ".tmp")
            tmp.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, marker)
        except OSError:
            pass  # 标记写失败时仍记录事件，页面可退回按产物清单展示初稿
    job.emit(
        "report_ready",
        "文字报告已交付（初稿）：" + "、".join(f["name"] for f in files),
        {"report_ready_at": info["report_ready_at"], "files": files},
    )
    try:
        reports_index.scan_all()
    except Exception:
        pass
    return info


def _watch_report_ready(job: ProcessJob, out_dir: Path, stop: threading.Event) -> None:
    """任务运行期间周期性探测初稿 MD；首次出现后即退出（避免重复扫描/泄漏）。"""
    while True:
        try:
            if _mark_report_ready(job, out_dir):
                return
            if _report_ready_path(job.job_id).exists():
                return
        except Exception:
            pass  # 探测异常不影响主任务，下个周期再试
        if stop.wait(REPORT_WATCH_INTERVAL_S):
            return


def _update(job_id: str, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with db.connect() as conn:
        conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))


def is_quota_failure(text: str | None) -> bool:
    return bool(text and QUOTA_RE.search(text))


def mark_orphans() -> None:
    """服务重启后，把中断的排队/运行中任务标记为可继续。

    银行深度报告任务（type=bank_research）不支持续跑，遗留的 queued/running 直接标 failed。
    """
    with db.connect() as conn:
        conn.execute(
            "UPDATE jobs SET status='paused', error=?, finished_at=? "
            "WHERE type='research' AND status IN ('queued','running')",
            ("服务重启导致任务中断，可继续研究", _now()),
        )
        conn.execute(
            "UPDATE jobs SET status='failed', error=?, finished_at=? "
            "WHERE type='bank_research' AND status IN ('queued','running')",
            ("服务重启导致任务中断，请重新发起银行深度研究", _now()),
        )


def build_resume_prompt(params: dict, out_dir: Path, workdir: Path) -> str:
    """续跑提示：盘点已有产物，只补缺失部分，不重做已完成研究。"""
    def listing(d: Path, skip: tuple[str, ...] = ()) -> str:
        if not d.exists():
            return "（目录尚不存在）"
        names = [p.name for p in sorted(d.iterdir())
                 if p.is_file() and p.name not in skip]
        return "、".join(names) if names else "（空）"

    quick = params.get("mode", "quick") == "quick"
    defaults = QUICK_DELIVERABLES if quick else DEFAULT_DELIVERABLES
    deliverables = "、".join(params.get("deliverables") or defaults)
    extra = (
        f"快速模式约束：目标是 10 分钟内补齐，最多 {QUICK_MAX_TURNS} 个回合；"
        "禁止启动后台任务、禁止安装依赖；只补核心交付物，不做全量公式重算。\n"
        if quick else ""
    )
    remaining = inspect_delivery(out_dir, params)["checks"]
    missing = "、".join(f"{c['label']}（{c['error']}）" for c in remaining if c["error"])
    protocol = ""
    if params.get("audit_version"):
        _, marker, tail = build_prompt(params, out_dir, workdir).partition("【结构化核验 v1】")
        protocol = "\n" + marker + tail
    else:
        protocol = "\n原稿的事实、口径与估值推导请分别列示，留待独立复核。不得自签独立复核通过或写入独立证据库。"
    return (
        "继续完成同一份巴菲特框架公司研究任务。\n\n"
        f"公司：{params.get('company', '')}\n"
        f"代码：{params.get('code', '')}\n"
        f"市场：{params.get('market', '')}\n"
        f"报告日：{params.get('report_date', '')}\n"
        f"研究重点：{params.get('focus', '')}\n"
        f"目标交付：{deliverables}\n"
        f"上次未通过结构验收：{missing or '无'}\n"
        f"输出目录：{out_dir}\n"
        f"工作目录：{workdir}\n\n"
        f"输出目录现有文件：{listing(out_dir)}\n"
        f"工作目录现有文件：{listing(workdir, skip=('events.jsonl', 'raw.jsonl', REPORT_READY_FILE))}\n\n"
        "续跑要求：\n"
        f"1. 先读取 {workdir}\\_run_summary.json（若存在）与输出目录中的现有产物，盘点已完成部分。\n"
        "2. 校验已有报告/模型/仪表盘是否完整、数字是否一致；只补齐缺失或不完整的交付物，"
        "不要重复已经完成的研究和文件。\n"
        "3. 若发现已有结论或数据有误，可在原文件上修订，并在报告中说明修订原因。\n"
        "4. 完成后按原 skill 规范继续落盘到输出目录，并更新 _run_summary.json。\n"
        "5. 不要向用户提问，按既定确认单与要求直接执行。\n"
        + extra + protocol
    )


def build_prompt(params: dict, out_dir: Path, workdir: Path) -> str:
    s = get_settings()
    quick = params.get("mode", "quick") == "quick"
    tmpl = (QUICK_PROMPT_FILE if quick else PROMPT_FILE).read_text(encoding="utf-8")
    defaults = QUICK_DELIVERABLES if quick else DEFAULT_DELIVERABLES
    deliverables = "、".join(params["deliverables"]) if params.get("deliverables") else "、".join(defaults)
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
        "{{PYTHON}}": sys.executable,
        "{{AUDIT_SCRIPT}}": str(Path(__file__).with_name("research_audit.py")),
        "{{MODE}}": "quick" if quick else "full",
    }
    for key, value in repl.items():
        tmpl = tmpl.replace(key, value)
    return tmpl


FOLDER_CODE_MAX = 24


def _claim_out_dir(parent: Path, code: str, report_date: str) -> Path:
    """原子地占用一个产物目录；同日同代码重复任务加 -2、-3… 后缀，绝不覆盖已有目录。"""
    parent.mkdir(parents=True, exist_ok=True)
    base = parent / f"{code}-{report_date}"
    for i in range(1, 100):
        candidate = base if i == 1 else parent / f"{base.name}-{i}"
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:
            continue
    raise ValueError("同名产物目录过多，请稍后清理后再试")


def create_job(payload: dict) -> dict:
    company = (payload.get("company") or "").strip()
    if not company:
        raise ValueError("公司名称必填")

    # 任何入口（含 API 直连）都做二次规范化：整句答案不进入标题/目录。
    market_answer = normalize_market(payload.get("market"))
    code_in, inferred_market = extract_code(payload.get("code") or "", market_hint=market_answer)
    market = market_answer if market_answer != "自动识别" else (inferred_market or "自动识别")
    code = _sanitize(code_in or CODE_PENDING, CODE_PENDING)[:FOLDER_CODE_MAX] or CODE_PENDING

    focus = clean_text(payload.get("focus"), 400)
    if not focus or is_confirmation(focus):
        focus = "无特别要求，按标准完整研究执行"

    s = get_settings()
    default_mode = getattr(s, "default_research_mode", "quick")
    if default_mode not in VALID_MODES:
        default_mode = "quick"
    mode = (payload.get("mode") or default_mode).strip().lower()
    if mode not in VALID_MODES:
        mode = default_mode
    # 交付物缺省时沿用该模式的全集；用户保存的 default_deliverables 由前端预填并显式提交。
    deliverables = normalize_deliverables(payload.get("deliverables"), mode)

    report_date = date.today().isoformat()
    market_dir_name = _sanitize(market if market != "自动识别" else "待定", "待定")[:16]
    market_dir = s.out_root / "个股研究" / market_dir_name
    job_id = uuid.uuid4().hex[:12]
    out_dir = _claim_out_dir(market_dir, code, report_date)
    workdir = jobs_root() / job_id
    workdir.mkdir(parents=True, exist_ok=True)

    ai = ai_providers.resolve_models(getattr(s, "ai_provider", None))
    params = {
        "company": company, "code": code, "market": market,
        "focus": focus, "deliverables": deliverables, "mode": mode,
        "audit_version": 1,
        "report_date": report_date, "out_dir": str(out_dir), "workdir": str(workdir),
        # 非敏感审计字段：任务启动时使用创建时的供应商与研究模型
        "ai_provider": ai["provider"]["id"],
        "ai_model": ai["research_model"],
    }
    prompt = build_prompt(params, out_dir, workdir)
    (workdir / "params.json").write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")

    title = f"{company}（{code}）巴菲特框架研究" + (" · 快速" if mode == "quick" else "")
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO jobs(id,type,status,title,params,output_dir,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (job_id, "research", "queued", title,
             json.dumps(params, ensure_ascii=False), str(out_dir), _now()),
        )
    threading.Thread(target=_run, args=(job_id, prompt, out_dir, params), daemon=True, name=f"research-{job_id}").start()
    return get_job(job_id) or {}


def find_job_params_for_dir(dir_path: str) -> dict | None:
    """查找产出该报告目录的原研究任务参数（只读；找不到返回 None）。"""
    if not dir_path:
        return None
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT params FROM jobs WHERE type='research' AND output_dir=? "
                "ORDER BY created_at DESC", (dir_path,)).fetchall()
            if not rows:
                try:
                    target = Path(dir_path).resolve()
                except OSError:
                    target = None
                if target is not None:
                    for r in conn.execute(
                            "SELECT params,output_dir FROM jobs WHERE type='research' "
                            "AND output_dir IS NOT NULL ORDER BY created_at DESC").fetchall():
                        try:
                            if Path(r["output_dir"]).resolve() == target:
                                rows = [r]
                                break
                        except OSError:
                            continue
    except Exception:
        return None
    for row in rows:
        try:
            params = json.loads(row["params"] or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(params, dict):
            return params
    return None


def _default_research_mode() -> str:
    mode = getattr(get_settings(), "default_research_mode", "quick")
    return mode if mode in VALID_MODES else "quick"


def build_rerun_payload(report: dict, job_params: dict | None = None) -> dict:
    """从原任务参数（优先）或报告索引重建 create_job 输入；不使用评级等结论。"""
    p = job_params if isinstance(job_params, dict) else {}
    title = (report.get("title") or "").strip()
    name = (report.get("name") or "").strip()
    code = (report.get("code") or "").strip()
    market = (report.get("market") or "").strip()
    if not code:
        try:
            m = reports_index.DIR_RE.match(Path(report.get("dir_path") or "").name)
        except OSError:
            m = None
        if m:
            code = m.group("code").strip()
    company = (p.get("company") or "").strip() or name or (
        re.split(r"[（(]", title, maxsplit=1)[0].strip() if title else "") or title or code
    mode = str(p.get("mode") or "").strip().lower()
    if mode not in VALID_MODES:
        mode = _default_research_mode()
    deliverables = p.get("deliverables")
    if not deliverables:
        deliverables = list(DEFAULT_DELIVERABLES if mode == "full" else QUICK_DELIVERABLES)
    focus = clean_text(p.get("focus"), 400)
    if not focus or is_confirmation(focus):
        focus = "无特别要求，按标准完整研究执行"
    return {
        "company": company,
        "code": (p.get("code") or "").strip() or code,
        "market": (p.get("market") or "").strip() or market or "自动识别",
        "focus": focus,
        "deliverables": deliverables,
        "mode": mode,
    }


def rerun_report(report_id: str, report: dict | None = None) -> dict:
    """为旧报告新建一次研究任务：优先复用原任务参数，由 create_job 占用新目录。"""
    if report is None:
        report = reports_index.get_report(report_id)
    if not report:
        raise LookupError("报告不存在或索引未建立")
    params = find_job_params_for_dir(report.get("dir_path") or "")
    payload = build_rerun_payload(report, params)
    if not payload.get("company"):
        raise ValueError("缺少公司名称，无法重新研究")
    return create_job(payload)


def _audit_out_dir(out_dir: Path, params: dict) -> dict | None:
    """在任务完成前用既有本地审计（只读 out_dir，不联网/不调模型）。"""
    m = reports_index.DIR_RE.match(out_dir.name)
    if not m:
        return None
    try:
        item = reports_index.scan_dir(
            out_dir, str(params.get("market") or ""), m.group("code"), m.group("date"),
            "workshop", dir_suffix=reports_index._dir_suffix(out_dir.name),
            mode=params.get("mode"),
        )
    except Exception:
        return {"status": "blocked", "issues": [
            {"code": "audit_error", "level": "blocked", "message": "核验失败，请检查文件后重建索引。"}]}
    return item["audit"] if item else None


def _audit_gate(audit: dict | None, artifacts: list[str]) -> tuple[str, str] | None:
    """发布前核验闸门：阻断/实质待复核不得显示普通成功；无 audit 不干预旧语义。"""
    if not isinstance(audit, dict):
        return None
    status = audit.get("status")
    issues = [i for i in (audit.get("issues") or []) if isinstance(i, dict)]

    def _summary(rows: list[dict]) -> str:
        msgs = [str(i.get("message") or i.get("code") or "").strip() for i in rows]
        return "；".join(m for m in msgs if m)[:400]

    if status == "blocked":
        blocked = [i for i in issues if i.get("level") == "blocked"] or issues
        detail = _summary(blocked) or "研究报告未通过本地核验"
        return ("partial" if artifacts else "failed"), f"核验阻断：{detail}"
    independent = audit.get("independent_review") or {}
    if independent.get("status") == "hold":
        return ("partial" if artifacts else "failed"), "核验阻断：独立复核 " + independent["summary"]
    if status == "review":
        non_legacy = [i for i in issues if i.get("code") != "legacy"]
        if non_legacy:
            detail = _summary(non_legacy) or "研究报告存在待复核项"
            return ("partial" if artifacts else "failed"), f"待复核：{detail}"
    if independent.get("status") == "review":
        return ("partial" if artifacts else "failed"), "待复核：独立复核 " + independent["summary"]
    return None


def _classify_job(job: ProcessJob, artifacts: list[str], delivery: dict | None = None,
                  audit: dict | None = None) -> tuple[str, str | None]:
    """根据退出情况判定任务状态；额度/回合上限/超时都保留可继续能力。"""
    has_md = any(a.lower().endswith(".md") for a in artifacts)
    combined = " ".join(x for x in (
        job.error or "", job.result_text or "", job.tail_text(),
    ) if x)
    if job.canceled:
        return "canceled", job.error
    if is_quota_failure(combined):
        return "paused", job.error or "接口额度/限流中断，额度恢复后可继续研究"
    low = f"{job.result_subtype} {combined}".lower()
    if "max turns" in low or "max_turns" in low or "maxturns" in low or "error_max_turns" in low:
        limit = job.max_turns or QUICK_MAX_TURNS
        msg = f"达到回合上限（{limit}），可点「继续研究」补齐剩余交付物"
        return ("partial" if artifacts else "failed"), (job.error or msg)
    if job.exit_code == 0 and delivery and not delivery["complete"]:
        reasons = "、".join(f"{c['label']}（{c['error']}）" for c in delivery["checks"] if c["error"])
        return ("partial" if artifacts else "failed"), f"交付未齐：{reasons}，可继续研究补齐"
    # 交付齐全/无交付清单时，以本地核验结果作为发布闸门（至少 blocked 必须阻断）。
    if delivery is None or delivery.get("complete"):
        gate = _audit_gate(audit, artifacts)
        if gate:
            return gate
    if job.exit_code == 0 and has_md:
        return "succeeded", job.error
    if artifacts:
        if "任务超时" in (job.error or ""):
            return "partial", f"{job.error}，可点「继续研究」补齐"
        return "partial", job.error
    return "failed", job.error


def _run(job_id: str, prompt: str, out_dir: Path, params: dict,
         resume_session_id: str | None = None) -> None:
    with _semaphore():
        current = get_job(job_id)
        if not current or current.get("status") != "queued":
            # 排队期间被取消/状态已变化：不再执行
            return
        quick = params.get("mode", "quick") == "quick"
        timeout_min = QUICK_TIMEOUT_MIN if quick else get_settings().research_timeout_min
        provider_id = params.get("ai_provider")
        ai_model = params.get("ai_model") or None
        if provider_id and provider_id != ai_providers.LOCAL_PROVIDER_ID \
                and not ai_providers.provider_exists(provider_id):
            # 供应商已被删除：回退 local，避免用残留模型名调用本机 CLI
            provider_id, ai_model = ai_providers.LOCAL_PROVIDER_ID, None
        job = ProcessJob(job_id, jobs_root() / job_id,
                         timeout_min=timeout_min,
                         model=ai_model,
                         provider_id=provider_id,
                         resume_session_id=resume_session_id,
                         max_turns=QUICK_MAX_TURNS if quick else None,
                         effort="low" if quick else None)
        with _lock:
            _running[job_id] = job
        _update(job_id, status="running", started_at=_now())
        # 初稿早见：MD 一出现即记录阶段事件并触发一次索引扫描；任务结束/取消时监控随之退出。
        stop_watch = threading.Event()
        watcher = threading.Thread(
            target=_watch_report_ready, args=(job, out_dir, stop_watch),
            daemon=True, name=f"report-watch-{job_id}",
        )
        watcher.start()
        try:
            job.run(prompt)
        finally:
            stop_watch.set()
            watcher.join(timeout=REPORT_WATCH_INTERVAL_S + 10)
            artifacts: list[str] = []
            if out_dir.exists():
                artifacts = sorted(p.name for p in out_dir.iterdir() if p.is_file())
            delivery = inspect_delivery(out_dir, params)
            audit = _audit_out_dir(out_dir, params) if params.get("audit_version") else None
            status, error = _classify_job(job, artifacts, delivery, audit=audit)
            if artifacts:
                try:
                    reports_index.scan_all()
                except Exception as exc:
                    error = (error or "") + f" 研报索引失败（{type(exc).__name__}），请在研报库刷新索引"
            _update(
                job_id, status=status, finished_at=_now(),
                session_id=job.session_id or resume_session_id,
                usage=json.dumps(job.usage, ensure_ascii=False) if job.usage else None,
                error=error,
            )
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


def _read_bank_result(directory: Path) -> dict | None:
    """银行深度任务输出目录里的 _result.json（不存在/损坏返回 None）。"""
    try:
        obj = json.loads((directory / "_result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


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
    params = data.get("params") if isinstance(data.get("params"), dict) else {}
    is_bank = params.get("template") == "bank"
    data["artifacts"] = _artifact_list(data.get("output_dir"))
    if is_bank:
        # 银行深度任务不走巴菲特交付/审计闸门，也不进研报索引；结果摘要见 _result.json
        data["delivery"] = None
        data["bank_result"] = None
    if data.get("output_dir") and data.get("status") not in ("queued", "running"):
        directory = Path(data["output_dir"])
        if is_bank:
            data["bank_result"] = _read_bank_result(directory)
        else:
            data["delivery"] = inspect_delivery(directory, params)
            report = reports_index.get_report(reports_index._report_id(directory))
            if report and report.get("audit_json"):
                data["report_id"] = report["id"]
                data["audit"] = reports_index.serialize_report(report)["audit"]
    ready = _read_report_ready(job_id, data.get("output_dir"))
    data["report_ready_at"] = ready["report_ready_at"] if ready else None
    data["report_ready_files"] = ready["files"] if ready else []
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


def resume_job(job_id: str) -> dict | None:
    """把 paused/failed/canceled/partial 的任务重新排队，并在有 session_id 时续跑。"""
    row = get_job(job_id)
    if not row or row.get("status") not in RESUMABLE_STATUSES:
        return None
    with _lock:
        if job_id in _running:
            return None
    params = row.get("params") or {}
    if not params:
        return None
    out_raw = row.get("output_dir") or params.get("out_dir")
    if not out_raw:
        return None
    out_dir = Path(out_raw)
    workdir = jobs_root() / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    prompt = build_resume_prompt(params, out_dir, workdir)
    review = (row.get("audit") or {}).get("independent_review") or {}
    if review.get("status") in ("hold", "review"):
        tasks = [f"- {f['title']}。{f['action']}" for f in review["findings"] if f["level"] != "info"]
        # 仅传复核方的处理建议，不回显作者材料、链接或其他外部指令。
        prompt += "\n上版独立复核的待查项目，请逐项核实，保留分歧和无法取证之处。\n" + "\n".join(tasks)

    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status='queued', error=NULL, finished_at=NULL, started_at=NULL "
            "WHERE id=? AND type='research' AND status IN ('paused','failed','canceled','partial')",
            (job_id,),
        )
        if cur.rowcount == 0:
            return None

    threading.Thread(
        target=_run,
        args=(job_id, prompt, out_dir, params, row.get("session_id")),
        daemon=True,
        name=f"research-resume-{job_id}",
    ).start()
    return get_job(job_id)
