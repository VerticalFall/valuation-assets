# -*- coding: utf-8 -*-
"""研究确认单（grilling 式 intake）：生成问题集 → 收集答案 → 创建研究任务。"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from .. import db
from ..config import get_settings
from .agent_cli import run_claude_p

PROMPT_FILE = Path(__file__).resolve().parents[2] / "resources" / "prompts" / "intake_questions.md"

ALLOWED_KEYS = ("market", "code", "focus", "deliverables", "cutoff")

# ---- 结构化字段规范化（服务端兜底，任何入口都走这里） ----
MARKET_WHITELIST = ("A股", "港股", "美股", "韩股", "自动识别")
CODE_PENDING = "待核实"
FOCUS_DEFAULT = "无特别要求，按标准完整研究执行"
CUTOFF_DEFAULT = "报告日取今日，财务数据取最新披露，价格取最近可得收盘"
FOCUS_MAX_LEN = 400
CUTOFF_MAX_LEN = 200

QUICK_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘"]
FULL_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘", "PDF"]
DELIVERABLE_WHITELIST = ("文字报告", "Excel 模型", "图表仪表盘", "PDF")
_DELIVERABLE_ALIASES = {
    "文字报告": ("文字报告",),
    "Excel 模型": ("excel模型", "excel估值模型"),
    "图表仪表盘": ("图表仪表盘", "仪表盘"),
    "PDF": ("pdf",),
}
_DELIVERABLE_NEGATION = r"(不含|不要|无需|不需要|去掉|跳过|没有|不包含|no)"
_NEGATION_RE = re.compile(_DELIVERABLE_NEGATION, re.I)

# “是/确认/OK”之类整句确认：按 grilling 协议视为接受推荐，不原样写入结构化字段
_CONFIRM_RE = re.compile(
    r"^(是|是的|对|对的|好|好的|可以|同意|确认|确认执行|没问题|行|按推荐|采纳推荐|默认|ok|yes)"
    r"[。.!！,，\s]*$",
    re.I,
)

_MARKET_ALIASES = (
    ("A股", ("A股", "沪深", "上交所", "深交所", "北交所", "沪市", "深市", "科创板", "创业板")),
    ("港股", ("港股", "港交所", "香港交易所", "恒生", "H股")),
    ("美股", ("美股", "纳斯达克", "NASDAQ", "NYSE", "纽交所", "美国", "美元", "USGAAP")),
    ("韩股", ("韩股", "韩国", "KOSPI", "KRX", "韩交所")),
)

_CN_SUFFIX_RE = re.compile(r"(?<![\dA-Za-z])(\d{6})\.(SH|SZ|BJ)(?![\dA-Za-z])", re.I)
_KS_SUFFIX_RE = re.compile(r"(?<![\dA-Za-z])(\d{6})\.KS(?![\dA-Za-z])", re.I)
_HK_SUFFIX_RE = re.compile(r"(?<![\dA-Za-z])(\d{4,5})\.HK(?![\dA-Za-z])", re.I)
_BARE_CN_RE = re.compile(r"(?<![\dA-Za-z])(\d{6})(?![\d.A-Za-z])")
_US_TICKER_RE = re.compile(r"(?<![A-Za-z0-9.])([A-Z][A-Z0-9]{0,4}(?:\.[A-Z]{1,2})?)(?![A-Za-z0-9.])")
_US_TICKER_STOP = {
    "US", "GAAP", "HK", "KS", "SH", "SZ", "BJ", "PDF", "PE", "PB", "ROE", "DCF",
    "ETF", "IPO", "AI", "ESG", "CEO", "CFO", "IRR", "WACC", "GDP", "CPI", "OK",
    "LLM", "API", "UI", "ADR", "ADS", "TTM", "YOY", "QOQ", "EPS", "FCF", "NPV",
    "ROIC", "ML", "PR", "II", "III", "IV", "NYSE", "HKEX", "KRX", "A", "H", "B",
}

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
        # 默认 purpose="fast"：确认单走快速模型（provider.fast_model → settings.fast_model → 研究模型）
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


def is_confirmation(text: str) -> bool:
    """整句确认（是/确认/好的/OK…）：按 grilling 协议视为接受推荐。"""
    return bool(_CONFIRM_RE.match(str(text or "").strip()))


def clean_text(raw, limit: int) -> str:
    """折叠空白（含换行）并截断长度；结构化字段不写入超长句子。"""
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    return text[:limit]


def normalize_market(raw) -> str:
    """market → 白名单 {A股, 港股, 美股, 韩股, 自动识别}；无法明确时返回自动识别。"""
    compact = re.sub(r"\s+", "", str(raw or ""))
    if not compact:
        return "自动识别"
    for name, aliases in _MARKET_ALIASES:
        if any(alias in compact for alias in aliases):
            return name
    return "自动识别"


def _exact_us_ticker(text: str) -> str | None:
    token = text.strip().upper()
    if re.fullmatch(r"[A-Z][A-Z0-9]{0,4}(?:\.[A-Z]{1,2})?", token) and token not in _US_TICKER_STOP:
        return token
    return None


def extract_code(raw, market_hint: str = "") -> tuple[str, str | None]:
    """从整句答案中提取合法代码；失败统一返回 (待核实, None)。

    返回 (规范化代码, 推断市场)。合法性：
    - A 股：6 位数字，可带 .SH/.SZ/.BJ
    - 港股：4–5 位数字 + .HK（市场明确时允许省略后缀的纯数字）
    - 美股：全大写字母/数字/. 组成的 ticker
    - 韩股：6 位数字 + .KS（市场明确为韩股时允许省略后缀）
    """
    text = str(raw or "").strip()
    if not text:
        return CODE_PENDING, None

    # 市场已知时，允许用户只填裸代码（如港股 00700 → 00700.HK）
    compact = text.strip(" \t\r\n。；;，,、")
    if market_hint == "韩股" and re.fullmatch(r"\d{6}", compact):
        return f"{compact}.KS", "韩股"
    if market_hint == "港股" and re.fullmatch(r"\d{4,5}", compact):
        return f"{compact}.HK", "港股"

    m = _CN_SUFFIX_RE.search(text)
    if m:
        return f"{m.group(1)}.{m.group(2).upper()}", "A股"
    m = _KS_SUFFIX_RE.search(text)
    if m:
        return f"{m.group(1)}.KS", "韩股"
    m = _HK_SUFFIX_RE.search(text)
    if m:
        return f"{m.group(1)}.HK", "港股"
    m = _BARE_CN_RE.search(text)
    if m:
        return m.group(1), "A股"
    ticker = _exact_us_ticker(text)
    if ticker:
        return ticker, "美股"
    m = _US_TICKER_RE.search(text)
    if m and m.group(1) not in _US_TICKER_STOP:
        return m.group(1), "美股"
    # 裸 4–5 位数字（如 00700）按港股处理
    if re.fullmatch(r"\d{4,5}", compact):
        return f"{compact}.HK", "港股"
    return CODE_PENDING, None


def normalize_deliverables(raw, mode: str = "quick") -> list[str]:
    """deliverables → {文字报告, Excel 模型, 图表仪表盘, PDF} 子集，且必含文字报告。"""
    if isinstance(raw, (list, tuple)):
        text = "、".join(str(x) for x in raw)
    else:
        text = str(raw or "")
    compact = re.sub(r"\s+", "", text).lower()
    chosen: list[str] = []
    for item in DELIVERABLE_WHITELIST:
        aliases = _DELIVERABLE_ALIASES.get(item, (item.lower().replace(" ", ""),))
        hit = False
        for alias in aliases:
            pos = compact.find(alias)
            if pos < 0:
                continue
            # 检查是否被否定（不含 PDF / 无需 Excel 模型 / 跳过仪表盘）
            prefix = compact[max(0, pos - 8):pos]
            if _NEGATION_RE.search(prefix):
                continue
            hit = True
            break
        if hit:
            chosen.append(item)
    if not chosen:
        chosen = list(QUICK_DELIVERABLES if mode == "quick" else FULL_DELIVERABLES)
    if "文字报告" not in chosen:
        chosen.insert(0, "文字报告")
    return chosen


def _session_questions(session: dict) -> list[dict]:
    raw = session.get("questions")
    if isinstance(raw, list):
        return [q for q in raw if isinstance(q, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            return [q for q in data if isinstance(q, dict)] if isinstance(data, list) else []
        except Exception:
            return []
    return []


def _resolve_confirmations(answers: dict, session: dict) -> dict:
    """用户只回“是/确认”时，用对应问题推荐答案参与后续清洗。"""
    recs = {q.get("key"): q.get("recommend") for q in _session_questions(session)}
    out: dict[str, str] = {}
    for key, value in answers.items():
        if is_confirmation(value) and recs.get(key):
            out[key] = str(recs[key]).strip()
        else:
            out[key] = value
    return out


def answers_to_params(session: dict, answers: dict) -> dict:
    """确认单答案 → research_jobs.create_job 的 payload（先做服务端兜底清洗）。"""
    answers = {k: str(v).strip() for k, v in (answers or {}).items() if str(v).strip()}
    answers = _resolve_confirmations(answers, session)

    market_answer = normalize_market(answers.get("market"))
    market_session = normalize_market(session.get("market"))
    explicit_market = market_answer if market_answer != "自动识别" else market_session

    code_raw = answers.get("code") or session.get("code") or ""
    code, inferred_market = extract_code(code_raw, market_hint=explicit_market)
    market = explicit_market if explicit_market != "自动识别" else (inferred_market or "自动识别")

    s = get_settings()
    default_mode = s.default_research_mode if s.default_research_mode in ("quick", "full") else "quick"
    mode = answers.get("mode") if answers.get("mode") in ("quick", "full") else default_mode

    focus = clean_text(answers.get("focus"), FOCUS_MAX_LEN)
    if not focus or is_confirmation(focus):
        focus = FOCUS_DEFAULT
    cutoff = clean_text(answers.get("cutoff"), CUTOFF_MAX_LEN)
    if cutoff and not is_confirmation(cutoff) and cutoff != CUTOFF_DEFAULT:
        focus = f"{focus}（数据截止口径：{cutoff}）"[:FOCUS_MAX_LEN + CUTOFF_MAX_LEN]

    return {
        "company": session["company"],
        "code": code,
        "market": market,
        "mode": mode,
        "focus": focus,
        "deliverables": normalize_deliverables(answers.get("deliverables"), mode),
    }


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
