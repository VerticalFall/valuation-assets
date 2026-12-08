# -*- coding: utf-8 -*-
"""研究确认单（grilling 式 intake）：生成问题集 → 收集答案 → 创建研究任务。"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from .. import db
from .agent_cli import run_claude_p

PROMPT_FILE = Path(__file__).resolve().parents[2] / "resources" / "prompts" / "intake_questions.md"

ALLOWED_KEYS = ("market", "code", "focus", "deliverables", "cutoff")

STATIC_QUESTIONS = [
    {"key": "market", "title": "上市市场", "body": "这家公司在哪个市场上市？同名/多地上市时以你实际想研究的股份类别为准。", "recommend": "自动识别（Agent 核实）"},
    {"key": "code", "title": "精确代码", "body": "用精确代码锁定标的（可带交易所后缀），避免同名公司混淆。", "recommend": "待核实（Agent 按市场核实）"},
    {"key": "focus", "title": "研究重点", "body": "这次研究最想回答的问题是什么？会给到执行 Agent 作为重点。", "recommend": "无特别要求，按巴菲特框架标准完整研究"},
    {"key": "deliverables", "title": "交付物", "body": "文字报告为必选基线；可加 Excel 模型、图表仪表盘、PDF。", "recommend": "文字报告、Excel 模型、图表仪表盘、PDF"},
    {"key": "cutoff", "title": "数据截止口径", "body": "报告日与数据截止如何取？默认跟随最近可得披露。", "recommend": "报告日取今日，财务数据取最新披露，价格取最近可得收盘"},
]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("输出中未找到 JSON 对象")
    return json.loads(text[start:end + 1])


def _clean_questions(items) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        key = str(it.get("key", "")).strip()
        if key not in ALLOWED_KEYS or key in seen:
            continue
        title = str(it.get("title", "")).strip()[:20]
        body = str(it.get("body", "")).strip()[:120]
        rec = str(it.get("recommend", "")).strip()[:80]
        if not title or not rec:
            continue
        seen.add(key)
        out.append({"key": key, "title": title, "body": body, "recommend": rec})
    keys = {q["key"] for q in out}
    if len(out) < 3 or "market" not in keys or "code" not in keys:
        raise ValueError("问题集不满足约束（需 3–5 题且含 market/code）")
    return out[:5]


def generate_questions(company: str, code: str = "", market: str = "", timeout: float = 75) -> tuple[list[dict], dict]:
    """一次轻量 LLM 调用生成确认单；任何失败回退静态问题集（保证可用性）。"""
    try:
        prompt = (
            PROMPT_FILE.read_text(encoding="utf-8")
            .replace("{{COMPANY}}", company)
            .replace("{{CODE}}", code or "未提供")
            .replace("{{MARKET}}", market or "自动识别")
        )
        raw = run_claude_p(prompt, timeout=timeout)
        questions = _clean_questions(_extract_json(raw).get("questions"))
        return questions, {"used": True}
    except Exception as err:  # noqa: BLE001 - 回退静态问题集
        return [dict(q) for q in STATIC_QUESTIONS], {"used": False, "error": f"{type(err).__name__}: {str(err)[:200]}"}


def create_session(payload: dict) -> dict:
    company = (payload.get("company") or "").strip()
    if not company:
        raise ValueError("公司名称必填")
    code = (payload.get("code") or "").strip()
    market = (payload.get("market") or "").strip()
    questions, llm = generate_questions(company, code, market)
    session_id = uuid.uuid4().hex[:12]
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO intake_sessions(id,company,market,code,questions,answers,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (session_id, company, market, code, json.dumps(questions, ensure_ascii=False), None, "open", _now()),
        )
    return {"id": session_id, "company": company, "questions": questions, "llm": llm}


def _split_list(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[、,，/;；]+", text or "") if p.strip()]
    return parts or None


def answers_to_params(session: dict, answers: dict) -> dict:
    """确认单答案 → research_jobs.create_job 的 payload。"""
    answers = {k: str(v).strip() for k, v in (answers or {}).items() if str(v).strip()}
    params: dict = {"company": session["company"]}
    if answers.get("market"):
        params["market"] = answers["market"]
    elif session.get("market"):
        params["market"] = session["market"]
    if answers.get("code"):
        params["code"] = answers["code"]
    elif session.get("code"):
        params["code"] = session["code"]
    focus = answers.get("focus") or "无特别要求，按标准完整研究执行"
    cutoff = answers.get("cutoff")
    if cutoff and cutoff != "报告日取今日，财务数据取最新披露，价格取最近可得收盘":
        focus = f"{focus}（数据截止口径：{cutoff}）"
    params["focus"] = focus
    deliverables = _split_list(answers.get("deliverables", "文字报告、Excel 模型、图表仪表盘、PDF"))
    if deliverables:
        if "文字报告" not in deliverables:
            deliverables.insert(0, "文字报告")
        params["deliverables"] = deliverables
    return params


def answer_session(session_id: str, answers: dict) -> dict:
    from . import research_jobs  # 延迟导入避免循环

    with db.connect() as conn:
        row = conn.execute("SELECT * FROM intake_sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise KeyError("确认单不存在")
        if row["status"] != "open":
            raise ValueError("确认单已使用或已过期")
        session = dict(row)
        conn.execute(
            "UPDATE intake_sessions SET answers=?, status='confirmed' WHERE id=?",
            (json.dumps(answers, ensure_ascii=False), session_id),
        )
    params = answers_to_params(session, answers)
    job = research_jobs.create_job(params)
    return {"job_id": job.get("id"), "job": job}


def get_session(session_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM intake_sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
    try:
        data["questions"] = json.loads(data.get("questions") or "[]")
    except Exception:
        data["questions"] = []
    try:
        data["answers"] = json.loads(data.get("answers") or "null")
    except Exception:
        data["answers"] = None
    return data
