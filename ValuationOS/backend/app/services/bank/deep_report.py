# -*- coding: utf-8 -*-
"""银行 skill 深度 Excel 报告任务（P2 · 条目 6）。

复用 research_jobs 的任务表/进程执行器/并发闸门/事件流（/api/research/jobs/{id} + events SSE），
但使用**银行专用**的 prompt、产物目录、收尾判定与校验：

- 入口：``create_bank_deep_job(market, code)``（需 API 层显式 confirm；本模块不自动触发）；
- 前置校验：标的在 universe（否则 LookupError → 404）；``ai_providers.preflight(purpose="research")``
  不 ok → PreflightError（不建任务、不建目录）；银行刷新运行中 → BusyError（409）；
- 产物目录：``out_root/银行估值/{code}-{report_date}``，复用 ``_claim_out_dir`` 原子占用，
  同日同代码再创建自动加 ``-2``、``-3``，绝不覆盖；
- 执行：ProcessJob（同 research 的 provider/model/超时与 ``_semaphore()`` 串行约束）；
- 收尾（银行专用，不走巴菲特交付/审计闸门）：
    扫描 OUT_DIR 的 .xlsx（排除 ~$ 临时文件）→ 无 xlsx = failed；
    有 xlsx → 用本机 Python 运行 ``scripts/check_bank_report.py``：
      rc==0 → succeeded；rc!=0 → partial（error 带失败摘要）；
    写 OUT_DIR/_result.json；不调用 reports_index.scan_all()（银行目录不在研报索引扫描根）。
- 取消/续跑：取消复用 research_jobs.cancel_job（共享 ``_running``）；银行任务不支持续跑
  （服务重启后遗留 queued/running 由 research_jobs.mark_orphans 标 failed）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from ... import db
from ...config import get_settings
from .. import ai_providers, research_jobs
from ..agent_runner import ProcessJob
from . import refresh, store, universe

PROMPT_FILE = Path(__file__).resolve().parents[3] / "resources" / "prompts" / "bank_research.md"
RESULT_FILE = "_result.json"
JOB_TYPE = "bank_research"
BANK_DIR_NAME = "银行估值"
BANK_DEEP_TIMEOUT_MIN = 45
BANK_DEEP_TIMEOUT_FLOOR = 30
CHECK_TIMEOUT_S = 120
_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


class PreflightError(RuntimeError):
    """模型预检未通过（不创建任务/目录）。"""


class BusyError(RuntimeError):
    """银行数据刷新进行中，暂不创建深度报告任务。"""


def _now() -> str:
    return research_jobs._now()


# ---------------------------------------------------------------------------
# 事实快照（bank_metrics → prompt 里的只读基准输入）
# ---------------------------------------------------------------------------
FACT_KEYS = (
    "name", "category", "currency", "price", "price_date",
    "market_cap", "market_cap_cny", "pb", "pb_kind", "pe", "pe_kind",
    "roe", "roe_basis", "roe_latest", "roe_latest_basis", "bps", "eps",
    "eps_ttm", "eps_annual", "dps", "payout_ratio", "dividend_yield",
    "report_period", "disclosure_date", "annual_report_period",
    "annual_disclosure_date", "npl_ratio", "provision_coverage", "cet1",
    "nim", "capital_adequacy", "tier1", "fin_currency", "fx_quote_to_fin",
    "pb_hist_median", "pb_pct_5y", "stale", "stale_reason", "fetched_at",
)

FACT_NOTES = (
    "price/bps/eps/eps_annual/dps 单位：元/股；market_cap/market_cap_cny 单位：元；"
    "roe/payout_ratio/dividend_yield 为小数（0.1344=13.44%）；"
    "npl_ratio/provision_coverage/cet1/nim/capital_adequacy/tier1 为百分数数值（0.94 即 0.94%）。"
    "缺失为 null，请写「未获取」或「—」，不得编造。"
)


def build_facts(market: str, code: str) -> dict:
    """从 bank_metrics 拼只读事实快照（可 JSON 序列化；缺失不补 0）。"""
    item = universe.get(market, code) or {}
    m = store.get_metrics(str(market or "").upper(), universe.normalize_code(market, code)) or None
    if not m:
        return {
            "market": str(market or "").upper(),
            "code": universe.normalize_code(market, code),
            "name": item.get("name"),
            "category": item.get("category"),
            "note": "bank_metrics 暂无该标的快照；缺失项请标注「未获取」，不得编造。",
        }
    facts = {"market": m.get("market"), "code": m.get("code")}
    for key in FACT_KEYS:
        facts[key] = m.get(key)
    facts["sources"] = m.get("sources_json")
    facts["flags"] = m.get("flags_json") or []
    facts["unit_notes"] = FACT_NOTES
    facts["dual_listed"] = bool(item.get("dual_listed"))
    if item.get("a_code"):
        facts["a_code"] = item.get("a_code")
    return facts


# ---------------------------------------------------------------------------
# prompt 构造
# ---------------------------------------------------------------------------
def check_script_path(s=None) -> Path:
    s = s or get_settings()
    return Path(s.bank_skill_dir) / "scripts" / "check_bank_report.py"


def build_prompt(params: dict, out_dir: Path, workdir: Path) -> str:
    s = get_settings()
    tmpl = PROMPT_FILE.read_text(encoding="utf-8")
    facts = build_facts(params["market"], params["code"])
    repl = {
        "{{BANK_SKILL_DIR}}": str(s.bank_skill_dir),
        "{{OUT_DIR}}": str(out_dir),
        "{{WORKDIR}}": str(workdir),
        "{{COMPANY}}": params["company"],
        "{{CODE}}": params["code"],
        "{{MARKET}}": params["market"],
        "{{CATEGORY}}": params.get("category", ""),
        "{{REPORT_DATE}}": params["report_date"],
        "{{PYTHON}}": sys.executable,
        "{{CHECK_SCRIPT}}": str(check_script_path(s)),
        "{{FACTS_JSON}}": json.dumps(facts, ensure_ascii=False, indent=2, default=str),
    }
    for key, value in repl.items():
        tmpl = tmpl.replace(key, value)
    return tmpl


def _timeout_min(s=None) -> int:
    """银行深度任务超时（分钟）：取 research_timeout_min 并限制在 30–45。"""
    s = s or get_settings()
    try:
        configured = int(getattr(s, "research_timeout_min", 0) or 0)
    except (TypeError, ValueError):
        configured = 0
    if configured <= 0:
        return BANK_DEEP_TIMEOUT_MIN
    return min(BANK_DEEP_TIMEOUT_MIN, max(BANK_DEEP_TIMEOUT_FLOOR, configured))


# ---------------------------------------------------------------------------
# 创建任务
# ---------------------------------------------------------------------------
def create_bank_deep_job(market: str, code: str) -> dict:
    """校验 + 预检 + 原子占用输出目录 + 插入 jobs + 启动后台线程；返回任务摘要。"""
    m = str(market or "").strip().upper()
    item = universe.get(m, code)
    if item is None:
        raise LookupError(f"标的不在银行名单内：{m}/{code}")

    s = get_settings()
    check = ai_providers.preflight(getattr(s, "ai_provider", None), purpose="research")
    if not isinstance(check, dict) or not check.get("ok"):
        code_ = (check or {}).get("code") if isinstance(check, dict) else None
        msg = (check or {}).get("message") if isinstance(check, dict) else None
        raise PreflightError(
            f"模型预检未通过（{code_ or 'not_configured'}）：{msg or 'AI 供应商未就绪'}"
        )
    if refresh.is_running():
        raise BusyError("银行数据正在刷新，请稍后重试")

    report_date = date.today().isoformat()
    job_id = uuid.uuid4().hex[:12]
    out_dir = research_jobs._claim_out_dir(
        s.out_root / BANK_DIR_NAME, item["code"], report_date)
    workdir = research_jobs.jobs_root() / job_id
    workdir.mkdir(parents=True, exist_ok=True)

    ai = ai_providers.resolve_models(getattr(s, "ai_provider", None))
    params = {
        "template": "bank",
        "company": item["name"],
        "code": item["code"],
        "market": item["market"],
        "category": item["category"],
        "report_date": report_date,
        "out_dir": str(out_dir),
        "workdir": str(workdir),
        "deliverables": ["xlsx", "md"],
        "ai_provider": ai["provider"]["id"],
        "ai_model": ai["research_model"],
        "skill_dir": str(s.bank_skill_dir),
    }
    prompt = build_prompt(params, out_dir, workdir)
    (workdir / "params.json").write_text(
        json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")

    title = f"{item['name']}（{item['code']}）银行估值深度研究"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO jobs(id,type,status,title,params,output_dir,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (job_id, JOB_TYPE, "queued", title,
             json.dumps(params, ensure_ascii=False), str(out_dir), _now()),
        )
    threading.Thread(
        target=_run, args=(job_id, prompt, out_dir, params),
        daemon=True, name=f"bank-research-{job_id}",
    ).start()
    return {
        "job_id": job_id,
        "status": "queued",
        "title": title,
        "out_dir": str(out_dir),
        "workdir": str(workdir),
        "market": item["market"],
        "code": item["code"],
        "company": item["name"],
        "category": item["category"],
        "report_date": report_date,
        "ai_provider": params["ai_provider"],
        "ai_model": params["ai_model"],
    }


def list_deep_jobs(market: str, code: str, limit: int = 10) -> list[dict]:
    """最近银行深度任务（只读 SQLite；按 params 的 market/code 过滤）。"""
    m = str(market or "").strip().upper()
    norm = universe.normalize_code(m, code)
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id,status,title,created_at,started_at,finished_at,output_dir,error,params "
            "FROM jobs WHERE type=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (JOB_TYPE, max(limit * 5, 50)),
        ).fetchall()
    out: list[dict] = []
    for r in rows:
        try:
            p = json.loads(r["params"] or "{}")
        except (TypeError, ValueError):
            p = {}
        if not isinstance(p, dict) or p.get("market") != m or p.get("code") != norm:
            continue
        out.append({
            "job_id": r["id"], "status": r["status"], "title": r["title"],
            "created_at": r["created_at"], "started_at": r["started_at"],
            "finished_at": r["finished_at"], "out_dir": r["output_dir"],
            "error": r["error"],
        })
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 产物扫描 + 结构校验（stdlib；子进程调用 check_bank_report.py）
# ---------------------------------------------------------------------------
def find_xlsx(out_dir: Path) -> Path | None:
    """输出目录里的 .xlsx（排除 ~$ 临时文件）；多个取最大。"""
    try:
        if not out_dir.exists():
            return None
        files = [p for p in out_dir.iterdir()
                 if p.is_file() and p.suffix.lower() == ".xlsx" and not p.name.startswith("~$")]
    except OSError:
        return None
    if not files:
        return None
    try:
        return max(files, key=lambda p: (p.stat().st_size, p.name))
    except OSError:
        return files[0]


def _decode_output(raw: bytes) -> str:
    """子进程输出解码：优先 UTF-8，退回本地代码页 / GBK（不抛异常）。"""
    import locale
    for enc in ("utf-8", locale.getpreferredencoding(False), "gbk"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def read_sheet_names(xlsx: Path) -> list[str]:
    """只读 zip 读取 workbook 工作表名（不依赖 openpyxl；失败返回 []）。"""
    try:
        with ZipFile(xlsx) as zf:
            root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = root.find(f"{{{_MAIN_NS}}}sheets")
        if sheets is None:
            return []
        return [s.attrib.get("name", "") for s in sheets]
    except Exception:  # noqa: BLE001 - 结构损坏时由 checker 报失败
        return []


def run_checker(xlsx: Path, *, python: str | None = None, script: Path | None = None,
                timeout_s: int = CHECK_TIMEOUT_S, s=None) -> dict:
    """用本机 Python 运行 check_bank_report.py（只读），返回 {rc, ok, status, ...}。

    子进程强制 UTF-8 输出（PYTHONUTF8=1 / PYTHONIOENCODING=utf-8）：Windows 下管道
    默认按本地代码页（cp936）编码，会把中文表名/路径按 UTF-8 解码成乱码。
    """
    script = script or check_script_path(s)
    py = python or sys.executable
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    rc: int
    stdout = ""
    stderr = ""
    try:
        proc = subprocess.run(
            [str(py), str(script), str(xlsx)],
            capture_output=True, timeout=timeout_s, env=env,
        )
        rc = proc.returncode
        stdout = _decode_output(proc.stdout or b"")
        stderr = _decode_output(proc.stderr or b"")
    except subprocess.TimeoutExpired:
        rc, stdout, stderr = -1, "", f"检查脚本超时（>{timeout_s}s）"
    except OSError as exc:
        rc, stdout, stderr = -1, "", f"检查脚本启动失败：{type(exc).__name__}: {exc}"

    data: dict = {}
    try:
        parsed = json.loads(stdout)
        if isinstance(parsed, dict):
            data = parsed
    except (TypeError, ValueError):
        data = {}
    return {
        "rc": rc,
        "ok": rc == 0,
        "status": data.get("status") if isinstance(data.get("status"), str)
        else ("PASS" if rc == 0 else "FAIL"),
        "mode": data.get("mode"),
        "sheet_names": data.get("sheet_names") or [],
        "expected_sheets": data.get("expected_sheets") or [],
        "problems": data.get("problems") or [],
        "reason": data.get("reason"),
        "formula_count": data.get("formula_count"),
        "chart_count": data.get("chart_count"),
        "cached_formula_errors": data.get("cached_formula_errors") or [],
        "stdout": stdout[:4000],
        "stderr": stderr[:1000],
    }


# ---------------------------------------------------------------------------
# 收尾判定（银行专用）
# ---------------------------------------------------------------------------
def _clean_error(text, limit: int = 400) -> str:
    return ai_providers.redact_secrets(str(text or "")).strip()[:limit]


def no_xlsx_error(job) -> str:
    err = (getattr(job, "error", None) or "").strip()
    if err:
        return _clean_error(err)
    tail = ""
    try:
        tail = (job.tail_text() or "").strip()
    except Exception:  # noqa: BLE001
        tail = ""
    if tail:
        return _clean_error("任务结束但未产出 .xlsx 工作簿：" + tail[-300:])
    return "任务结束但未产出 .xlsx 工作簿"


def checker_failure_summary(check: dict) -> str:
    problems = [str(p) for p in (check.get("problems") or []) if p]
    if not problems and check.get("reason"):
        problems = [str(check["reason"])]
    if not problems and check.get("stderr"):
        problems = [str(check["stderr"])[:200]]
    if not problems:
        problems = [f"检查脚本退出码 {check.get('rc')}，未给出明细"]
    detail = "；".join(problems)
    return _clean_error(f"结构检查未通过（rc={check.get('rc')}）：{detail}")


def classify_bank_result(job, xlsx: Path | None, check: dict | None) -> tuple[str, str | None]:
    """银行深度任务终态：取消→canceled；无 xlsx→failed；rc==0→succeeded；否则 partial。"""
    if getattr(job, "canceled", False):
        return "canceled", _clean_error(job.error or "用户取消")
    if xlsx is None:
        return "failed", no_xlsx_error(job)
    if check and check.get("rc") == 0:
        return "succeeded", None
    return "partial", checker_failure_summary(check or {})


def _write_result(out_dir: Path, payload: dict) -> None:
    try:
        if not out_dir.exists():
            return
        target = out_dir / RESULT_FILE
        tmp = out_dir / (RESULT_FILE + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                       encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 执行线程（与 research_jobs._run 共用并发闸门 / 运行表）
# ---------------------------------------------------------------------------
def _run(job_id: str, prompt: str, out_dir: Path, params: dict) -> None:
    with research_jobs._semaphore():
        current = research_jobs.get_job(job_id)
        if not current or current.get("status") != "queued":
            return  # 排队期间被取消/状态变化：不再执行
        started = time.monotonic()
        s = get_settings()
        target = out_dir if isinstance(out_dir, Path) else Path(out_dir)
        provider_id = params.get("ai_provider")
        ai_model = params.get("ai_model") or None
        if provider_id and provider_id != ai_providers.LOCAL_PROVIDER_ID \
                and not ai_providers.provider_exists(provider_id):
            provider_id, ai_model = ai_providers.LOCAL_PROVIDER_ID, None
        job = ProcessJob(
            job_id, research_jobs.jobs_root() / job_id,
            timeout_min=_timeout_min(s), model=ai_model, provider_id=provider_id,
        )
        with research_jobs._lock:
            research_jobs._running[job_id] = job
        research_jobs._update(job_id, status="running", started_at=_now())

        status = "failed"
        error: str | None = None
        check: dict | None = None
        xlsx: Path | None = None
        model_error: str | None = None
        try:
            job.run(prompt)
            model_error = _clean_error(getattr(job, "error", None) or "") or None
            xlsx = find_xlsx(target)
            if job.canceled:
                status, error = "canceled", _clean_error(job.error or "用户取消")
            elif xlsx is None:
                status, error = classify_bank_result(job, None, None)
            else:
                check = run_checker(xlsx, s=s)
                status, error = classify_bank_result(job, xlsx, check)
        except Exception as exc:  # noqa: BLE001 - 兜底：任务不得停在 running
            xlsx = xlsx or find_xlsx(target)
            status = "failed"
            error = _clean_error(f"内部错误：{type(exc).__name__}: {exc}")
        finally:
            try:
                sheets = list((check or {}).get("sheet_names") or [])
                if not sheets and xlsx is not None:
                    sheets = read_sheet_names(xlsx)
                duration_s = round(time.monotonic() - started, 1)
                result = {
                    "job_id": job_id,
                    "status": status,
                    "company": params.get("company"),
                    "code": params.get("code"),
                    "market": params.get("market"),
                    "category": params.get("category"),
                    "report_date": params.get("report_date"),
                    "xlsx": xlsx.name if xlsx else None,
                    "xlsx_path": str(xlsx) if xlsx else None,
                    "sheets": sheets,
                    "checker": ({
                        "rc": check.get("rc"), "ok": check.get("ok"),
                        "status": check.get("status"), "mode": check.get("mode"),
                        "problems": check.get("problems") or [],
                        "formula_count": check.get("formula_count"),
                        "chart_count": check.get("chart_count"),
                        "cached_formula_errors": check.get("cached_formula_errors") or [],
                        "reason": check.get("reason"),
                        "stdout": (check.get("stdout") or "")[:2000],
                        "stderr": (check.get("stderr") or "")[:500],
                    } if check else None),
                    "error": error,
                    "model_error": model_error,
                    "ai_provider": params.get("ai_provider"),
                    "ai_model": params.get("ai_model"),
                    "duration_s": duration_s,
                    "finished_at": _now(),
                }
                _write_result(target, result)
                research_jobs._update(
                    job_id, status=status, finished_at=_now(),
                    session_id=getattr(job, "session_id", None),
                    usage=json.dumps(job.usage, ensure_ascii=False) if getattr(job, "usage", None) else None,
                    error=error,
                )
            finally:
                with research_jobs._lock:
                    research_jobs._running.pop(job_id, None)
