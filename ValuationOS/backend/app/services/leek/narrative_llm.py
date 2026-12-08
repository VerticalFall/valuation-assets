# -*- coding: utf-8 -*-
"""韭菜指数 LLM 文案层：claude -p 在规则稿基础上改写叙事字段。

安全边界（任何一条不满足 → 该字段回退规则稿，整体不失败）：
- 数字白名单：文本中的数字必须出现在「事实 JSON / 规则稿」的数字集合中（容差 0.5%）；
- HTML 白名单：仅 b/em/br/strong/i，去属性、去 script；
- 字数上限逐字段校验；数组数量精确校验；
- CLI 超时 / JSON 解析失败 / 校验异常 → 原样返回规则稿。
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from ..agent_cli import run_claude_p
from .scoring import ScoreResult

PROMPT_FILE = Path(__file__).resolve().parents[3] / "resources" / "prompts" / "leek_narrative.md"

ALLOWED_TAGS = {"b", "em", "br", "strong", "i"}
TAG_RE = re.compile(r"<\s*(/?)\s*([a-zA-Z0-9]+)([^>]*)>")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

LIMITS = {
    "title_phrase": 40,
    "h1_html": 150,
    "lead_html": 300,
    "top10_title": 40,
    "top10_desc": 60,
    "top10_desc_item": 55,
    "deep_ding": 80,
    "census_head": 80,
    "census_kicker": 140,
    "census_verdict": 140,
    "etf_why": 200,
    "etf_verdict": 160,
    "conflict": 100,
    "scenario": 70,
}


def _sanitize(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"<script.*?</script>", "", text, flags=re.S | re.I)

    def repl(m: re.Match) -> str:
        closing, tag = m.group(1), m.group(2).lower()
        if tag not in ALLOWED_TAGS:
            return ""
        if closing:
            return f"</{tag}>"
        return "<br>" if tag == "br" else f"<{tag}>"

    return TAG_RE.sub(repl, text).strip()


def _plain(text: str) -> str:
    return _sanitize(text).replace("<br>", " ").replace("<b>", "").replace("</b>", "")


def _walk_numbers(obj, out: list[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, str):
        out.extend(float(x) for x in NUM_RE.findall(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_numbers(v, out)


def _numbers_ok(text: str, allowed: list[float]) -> bool:
    for v in (float(x) for x in NUM_RE.findall(_plain(text))):
        if not any(abs(v - a) <= max(0.011, abs(a) * 0.005) for a in allowed):
            return False
    return True


def build_facts(bundle: dict, scores: dict[str, ScoreResult], report: dict) -> dict:
    """事实 JSON：只给 LLM 它需要引用的关键数字（避免长上下文）。"""
    raw = bundle["raw"]
    idx = {}
    for name, rows in raw.get("idx", {}).items():
        if rows:
            idx[name] = {"close": rows[-1].get("close"), "pct": rows[-1].get("pct")}
    breadth = raw.get("breadth", {})
    up, down = breadth.get("up", 0), breadth.get("down", 0)
    zt, zb = raw.get("zt", {}), raw.get("zb", {})
    seal = (zt.get("tc", 0) / max(1, zt.get("tc", 0) + zb.get("tc", 0)) * 100)
    top_boards = [
        {"name": c["name"], "pct": c["pct"], "amt_yi": c.get("amt"), "zt_n": c["zt_n"]}
        for c in (report.get("_candidates") or [])[:10]
    ] if report.get("_candidates") else []
    etf = report.get("etf") or {}
    facts = {
        "date": bundle["meta"]["as_of"],
        "indices": idx,
        "breadth": {
            "up": up, "down": down,
            "up_pct": round(up / (up + down) * 100, 1) if (up + down) else None,
            "limitdown": breadth.get("limitdown"),
        },
        "limit": {
            "zt": zt.get("tc", 0), "zb": zb.get("tc", 0), "dt": raw.get("dt_tc", 0),
            "seal_rate_pct": round(seal, 1),
            "max_board": max([int(s.get("lbc") or 0) for s in zt.get("pool", [])] or [0]),
        },
        "scores": {k: {"score": s.score, "label": s.label, "note": s.note} for k, s in scores.items()},
        "etf_summary": {
            "max_mult": etf.get("_max_mult"), "broad_avg": etf.get("_broad_avg"),
            "total_yi": round((etf.get("_total") or 0) / 1e8, 1),
            "stamp": etf.get("stamp_big"),
        },
        "top_boards": top_boards,
        "degraded": [d.get("reason", "") for d in bundle.get("meta", {}).get("degraded", [])],
    }
    return facts


def _draft_subset(report: dict) -> dict:
    """给 LLM 的规则稿子集（已含全部可引用数字）。"""
    draft = {
        "title_phrase": report["title_phrase"],
        "h1_html": report["hero"]["h1_html"],
        "lead_html": report["hero"]["lead_html"],
        "badges": [b["text"] for b in report["hero"]["badges"]],
        "thermos": [{"name": t["name"], "score": t["score"], "desc": t["desc"]} for t in report["thermos"]],
        "top10": [{"name": i["name"], "tag": i["tag"], "desc": i["desc"]} for i in report["top10"]],
        "deeps": [{"name": d["name"], "tag": d["tag"], "rows": d["rows"], "lv": d["lv"]} for d in report["deeps"]],
        "census_rows": [{"name": r["name"], "total": r["total"]} for r in report["census_rows"]],
        "etf": None,
        "scenario_titles": [s["title"] for s in report["scenarios"]],
    }
    if report.get("etf"):
        draft["etf"] = {
            "stamp": report["etf"]["stamp_big"],
            "rows": [{"name": r["name"], "ratio": r["ratio"], "note": r["note"]} for r in report["etf"]["rows"]],
        }
    return draft


def _extract_json(raw: str) -> dict:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("输出中未找到 JSON 对象")
    return json.loads(text[start:end + 1])


def _merge(report: dict, data: dict, allowed: list[float]) -> tuple[dict, list[str]]:
    out = copy.deepcopy(report)
    applied: list[str] = []

    def take_text(key: str, value, limit_key: str, *, tags: bool = True) -> str | None:
        if value is None:
            return None
        text = _sanitize(value) if tags else _plain(value)
        if not text or len(text) > LIMITS[limit_key]:
            return None
        if not _numbers_ok(text, allowed):
            return None
        applied.append(key)
        return text

    t = take_text("title_phrase", data.get("title_phrase"), "title_phrase", tags=False)
    if t:
        out["title_phrase"] = t
    t = take_text("h1_html", data.get("h1_html"), "h1_html")
    if t:
        out["hero"]["h1_html"] = t
    t = take_text("lead_html", data.get("lead_html"), "lead_html")
    if t:
        if "一句话看懂" not in t:
            t = "<b>一句话看懂：</b>" + t
        out["hero"]["lead_html"] = t
    t = take_text("top10_title", data.get("top10_title"), "top10_title")
    if t:
        out["top10_title"] = t
    t = take_text("top10_desc", data.get("top10_desc"), "top10_desc")
    if t:
        out["top10_desc"] = t

    descs = data.get("top10_descs")
    if isinstance(descs, list) and len(descs) == len(out["top10"]):
        ok = True
        texts = []
        for d in descs:
            x = _sanitize(d)
            if not x or len(x) > LIMITS["top10_desc_item"] or not _numbers_ok(x, allowed):
                ok = False
                break
            texts.append(x)
        if ok:
            for item, x in zip(out["top10"], texts):
                item["desc"] = x
            applied.append("top10_descs")

    dings = data.get("deep_dings")
    if isinstance(dings, list) and len(dings) == len(out["deeps"]):
        ok = True
        texts = []
        for d in dings:
            x = _sanitize(d)
            if not x or len(x) > LIMITS["deep_ding"] or not _numbers_ok(x, allowed):
                ok = False
                break
            texts.append(x)
        if ok:
            for item, x in zip(out["deeps"], texts):
                item["ding"] = x
            applied.append("deep_dings")

    census = data.get("census") or {}
    t = take_text("census.head", census.get("head_html"), "census_head")
    if t:
        out["census_head_html"] = t
    t = take_text("census.kicker", census.get("kicker_html"), "census_kicker")
    if t:
        out["census_kicker_html"] = t
    t = take_text("census.verdict", census.get("verdict_html"), "census_verdict")
    if t:
        out["census_verdict_html"] = t

    if out.get("etf"):
        etf = data.get("etf") or {}
        t = take_text("etf.why", etf.get("why_html"), "etf_why")
        if t:
            out["etf"]["why_html"] = t
        t = take_text("etf.verdict", etf.get("det_verdict_html"), "etf_verdict")
        if t:
            out["etf"]["det_verdict_html"] = t

    conflicts = data.get("conflicts")
    if isinstance(conflicts, list) and len(conflicts) == 3:
        markers = ("多头", "空头", "关键变量")
        for i, c in enumerate(conflicts):
            x = _sanitize(c)
            if x and len(x) <= LIMITS["conflict"] and _numbers_ok(x, allowed) and markers[i] in x:
                out["conflicts"][i] = x
                applied.append(f"conflicts[{i}]")

    texts = data.get("scenario_texts")
    if isinstance(texts, list) and len(texts) == len(out["scenarios"]):
        for item, x in zip(out["scenarios"], texts):
            x = _sanitize(x)
            if x and len(x) <= LIMITS["scenario"] and _numbers_ok(x, allowed):
                item["text"] = x
                applied.append("scenario_texts")
                break  # 全部应用成功才标记一次
    return out, applied


def enrich(
    report: dict,
    bundle: dict,
    scores: dict[str, ScoreResult],
    *,
    timeout: float = 180,
) -> tuple[dict, dict]:
    """在规则稿基础上做一次 LLM 改写；任何失败都返回原稿。"""
    try:
        facts = build_facts(bundle, scores, report)
        draft = _draft_subset(report)
        prompt = (
            PROMPT_FILE.read_text(encoding="utf-8")
            .replace("{{N_TOP10}}", str(len(report["top10"])))
            .replace("{{N_DEEP}}", str(len(report["deeps"])))
            .replace("{{FACTS}}", json.dumps(facts, ensure_ascii=False, default=str))
            .replace("{{DRAFT}}", json.dumps(draft, ensure_ascii=False, default=str))
        )
        raw = run_claude_p(prompt, timeout=timeout)
        data = _extract_json(raw)

        allowed: list[float] = []
        _walk_numbers(facts, allowed)
        _walk_numbers(draft, allowed)

        merged, applied = _merge(report, data, allowed)
        return merged, {"used": True, "applied": applied}
    except Exception as err:  # noqa: BLE001 - 任何失败都回退规则稿
        return report, {"used": False, "error": f"{type(err).__name__}: {str(err)[:300]}"}
