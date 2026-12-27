"""独立复核。只读原始输入、报告文字和复核方资料，不接收作者给出的复核状态。"""
from __future__ import annotations

import json
import logging
import re
from datetime import date

from .review_evidence import review_evidence
from .review_quant import has_base_inputs, review_quant

VERSION = "1.0"
LOG = logging.getLogger(__name__)


def _check_windows(text, findings):
    for line, s in enumerate(text.splitlines(), 1):
        if not re.search(r"β|beta|贝塔", s, re.I):
            continue
        years = re.search(r"近\s*(\d{1,2})\s*年", s)
        span = re.search(r"(\d{4}-\d\d-\d\d)\s*(?:至|到|~|—)\s*(\d{4}-\d\d-\d\d)", s)
        if not years or not span or re.search("误写|更正|待核", s):
            continue
        try:
            start, end = map(date.fromisoformat, span.groups())
        except ValueError:
            continue
        actual = (end - start).days / 365.25
        if abs(actual - int(years[1])) > .15:
            findings.append({
                "code": "beta_window", "level": "review", "line": line,
                "title": "Beta 的回归年限与起止日期不一致",
                "evidence": f"原稿标注 {years[1]} 年，{span[1]} 至 {span[2]} 约 {actual:.1f} 年。",
                "impact": "样本窗口影响折现率依据，不能仅凭日期差认定 Beta 本身有误。",
                "action": "核对行情序列起点、频率和基准，再确定采用哪个 Beta。"})
            break


def _input_gaps(raw, mode, findings, coverage):
    fields = {"report_period": "报告期", "disclosure_date": "公告日", "currency": "币种", "method": "估值方法"}
    if mode == "quick":
        fields.update(market="市场", target_price_date="目标价格日", adjustment="复权口径")
    missing = [label for key, label in fields.items() if not isinstance(raw.get(key), str) or not raw[key].strip()]
    if not has_base_inputs(raw):
        missing.append("基准情景输入")
    sources = raw.get("sources")
    if not isinstance(sources, list) or not any(isinstance(s, str) and s.strip() for s in sources):
        missing.append("来源")
    if not isinstance(raw.get("assumptions"), dict) or not raw["assumptions"]:
        missing.append("关键假设")
    coverage.append({"label": "研究底稿", "status": "partial" if missing else "checked",
                     "note": "缺少" + "、".join(missing) if missing else "有来源、期间、币种、方法和基准情景记录，仅核对字段。"})
    quick_claim = mode == "quick" and (raw.get("rating") or raw.get("margin") is not None or raw.get("base_value"))
    if missing and (quick_claim or raw.get("rating") in ("买入", "增持")):
        findings.append({
            "code": "insufficient_basis", "level": "hold", "title": "当前评级缺少可追溯的估值依据",
            "evidence": "缺少" + "、".join(missing) + "。",
            "impact": "给定基准价值可以算出折价，但尚不足以支持当前评级。",
            "action": "补录原始出处与方法参数。无法补齐时保留筛选意见和资料缺口，暂缓评级。"})


def independent_review(raw, text, code, report_date, mode):
    findings, metrics, coverage = [], [], []
    _input_gaps(raw, mode, findings, coverage)
    _check_windows(text, findings)
    for label, run in (
        ("披露对照", lambda: review_evidence(raw, text, code, report_date)),
        ("独立试算", lambda: review_quant(raw, text)),
    ):
        try:
            result = run()
            json.dumps(result, allow_nan=False)
            findings.extend(result["findings"])
            metrics.extend(result["metrics"])
            coverage.extend(result["coverage"])
        except Exception:
            LOG.exception("独立复核未完成 %s", label)
            coverage.append({"label": label, "status": "missing", "note": "执行异常，未覆盖。"})
            findings.append({"code": "review_error", "level": "hold", "title": label + "运行异常",
                             "evidence": "未得到可用的复核结果。", "impact": "不能确认该项结论。",
                             "action": "核对原始输入和程序日志，重新复核。"})
    if raw.get("rating") in ("买入", "增持") and any(
            c["label"] == "独立披露摘录" and c["status"] == "missing" for c in coverage):
        findings.append({"code": "source_pending", "level": "review", "title": "正向评级尚缺独立披露对照",
                         "evidence": "未匹配当前证券和期间的独立来源，报告自行列出的来源未回表。",
                         "impact": "无法独立确认核心经营判断。", "action": "复核人核对原始公告后登记依据，或补充独立摘录并重新复核。"})
    findings.sort(key=lambda row: {"hold": 0, "review": 1, "info": 2}[row["level"]])
    hold = sum(f["level"] == "hold" for f in findings)
    review = sum(f["level"] == "review" for f in findings)
    if hold:
        status, summary = "hold", f"{hold} 项重要分歧，{review} 项待核对。暂缓展示评级和安全边际。"
    elif review:
        status, summary = "review", f"{review} 项待核对，请结合原始披露与试算结果判断。"
    elif not any(c["status"] == "checked" and c["label"] != "研究底稿" for c in coverage):
        status, summary = "unavailable", "缺少可复核的适用输入，暂时无法独立判断。"
    else:
        status, summary = "clear", "已检查的项目未发现分歧。未覆盖的项目仍需人工判断。"
    return {"version": VERSION, "status": status, "summary": summary,
            "coverage": coverage, "metrics": metrics, "findings": findings}


def held(audit):
    return (audit.get("independent_review") or {}).get("status") == "hold"
