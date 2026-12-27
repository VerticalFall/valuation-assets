"""从复核方维护的披露摘录重建可比数据。拒绝研报自带的证据包、外链和复核结论。"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .research_audit import _load, _number

EVIDENCE_ROOT = Path(__file__).resolve().parents[2] / "resources" / "review_evidence"
_RECEIVABLES = ("ar", "notes", "financing", "contracts")


def _iso(s):
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ValueError("日期格式错误")
    return date.fromisoformat(s)


def _document(doc, cutoff):
    link = urlsplit(doc["url"])
    if link.scheme != "https" or not link.hostname or link.username or link.fragment:
        raise ValueError("证据链接应为原始披露的 HTTPS 地址")
    if not isinstance(doc["label"], str) or not doc["label"].strip():
        raise ValueError("缺少披露名称")
    period = _iso(doc["period"])
    if not period <= _iso(doc["published"]) <= cutoff:
        raise ValueError("披露与研究时点不匹配")
    return period


def _link(doc, section):
    page = doc["pages"][section]
    if type(page) is not int or not 1 <= page <= 10000:
        raise ValueError("缺少有效页码")
    return {"label": f"{doc['label']} · 第 {page} 页", "url": f"{doc['url']}#page={page}"}


def _yi(value):
    number = _number(value)
    if number is None:
        raise ValueError("摘录字段须为以千元为单位的数值")
    return number / 100000


def _match(lines, pattern):
    return next((i for i, line in enumerate(lines, 1) if re.search(pattern, line)), None)


def _attribution(doc, lines, out):
    """仅处理有明确数字和肯定式因果表述的句子。余额、公允价值变动与处置收益须分拆。"""
    if "fair_value_gain" not in doc:
        return
    gain = _yi(doc["fair_value_gain"])
    driver = doc["principal_driver"]
    if not isinstance(driver, str) or not driver.strip():
        raise ValueError("未记录变动主因")
    out["coverage"].append({"label": "公允价值变动归因", "status": "partial",
                            "note": f"{doc['label']}第 {doc['pages']['attribution']} 页，"
                                    f"变动主因是{driver}。仅检查明确带金额的归因。"})
    groups = (r"权益工具|权益类投资|股权重估", r"衍生(?:品|金融工具|工具|金融资产)|套保|汇率对冲")
    matched = [g for g in groups if re.search(g, driver)]
    if len(matched) != 1 or gain <= 0:
        return
    contrary = next(g for g in groups if g != matched[0])
    for i, line in enumerate(lines, 1):
        if not re.search("公允价值|交易性金融资产|重估", line):
            continue
        for sentence in re.split(r"[。；;！？]", line):
            if (not re.search(contrary, sentence) or re.search(matched[0], sentence)
                    or not re.search(r"来自|重估|归因|主要系|源于|导致|所致|贡献", sentence)
                    or re.search(r"并非|不能|不是|不应|未证实|待核|不确定|错误|无法|假设|是否|尚无|不宜|非由|不来自|可能|若|例如|预计|[？?]", sentence)):
                continue
            amounts = re.findall(r"(?<![\d.])(\d{1,8}(?:\.\d{1,4})?)\s*亿", sentence)
            if not any(abs(float(x) - gain) <= .5 * 10 ** (-len(x.partition(".")[2])) for x in amounts):
                continue
            out["findings"].append({
                "code": "gain_attribution", "level": "hold", "line": i,
                "title": "公允价值收益的归因与披露有分歧",
                "evidence": f"原文「{sentence.strip(' |')[:150]}」。本期公允价值变动收益 {gain:.2f} 亿元。"
                            f"公司将同比变化主要归因于{driver}，将投资收益的变化主要归因于{doc['investment_income_driver']}。",
                "impact": "需区分权益投资重估和汇兑套保，分别判断金融资产风险和经常性利润，"
                          "已剔除两项的经营利润未必需要调整。",
                "action": "核对公允价值变动、投资处置和汇兑损益三项明细，区分期间收益与期末资产余额，修订归因后复核。",
                "sources": [_link(doc, "attribution")]})
            return


def _comparables(cur, prev, lines, out):
    def amounts(d):
        b = d["balance"]
        return sum(_yi(b[k]) for k in _RECEIVABLES), _yi(b["inventory"]), _yi(b["ar"])
    now, before = amounts(cur), amounts(prev)
    def change(x, y):
        return f"{x / y - 1:+.2%}" if y > 0 else "基数非正，无法计算"
    ar, inv, single = (change(x, y) for x, y in zip(now, before))
    received, paid, net = (_yi(cur["cash"][k]) - _yi(prev["cash"][k])
                           for k in ("received", "paid", "cfo"))
    links = [_link(doc, key) for key in ("balance", "cash") for doc in (cur, prev)]
    out["coverage"].append({"label": "营运资金与现金流", "status": "checked",
                            "note": f"{prev['period']} 与 {cur['period']} 合并报表，资产用期末余额，现金流用年初至今。"})
    out["metrics"].extend([
        {"label": "应收四项同比", "value": ar, "note": f"{before[0]:.2f} → {now[0]:.2f} 亿元，含应收账款、票据、应收款项融资和合同资产。"},
        {"label": "存货同比", "value": inv, "note": f"{before[1]:.2f} → {now[1]:.2f} 亿元。"},
        {"label": "收现与采购付现增量之差", "value": f"{received-paid:+.2f} 亿元",
         "note": f"销售收现同比 {received:+.2f} 亿元，采购付现同比 {paid:+.2f} 亿元，经营现金流净额同比 {net:+.2f} 亿元。"}])
    idx = _match(lines, r"应收账款[^\n]{0,110}(?:较.{0,12}年末|较年初).{0,130}(?:收入|回款|存货)")
    has_yoy = all(_match(lines, key + r"[^。；|]{0,28}同比") for key in ("应收(?:账款|四项)", "存货"))
    mixed = bool(idx and not has_yoy)
    out["findings"].append({
        "code": "working_capital", "level": "review" if mixed else "info",
        "title": "年末变动需补同季对照" if mixed else "同季营运资金对照",
        "evidence": f"应收账款同比 {single}，应收四项合计同比 {ar}，存货同比 {inv}。"
                    f"销售收现增加额减采购付现增加额为 {received-paid:+.2f} 亿元，经营现金流变动 {net:+.2f} 亿元。",
        "impact": "单一时点和单项应收不足以解释回款质量。增量差额只描述收支变化，不能单独证明库存或渠道原因。",
        "action": "分拆票据转让、存货与采购付款节奏，比较同季周转天数及期后回款。", "sources": links,
        **({"line": idx} if idx else {})})


def review_evidence(raw, text, code, report_date):
    out = {"findings": [], "coverage": [], "metrics": []}

    def missing(note):
        out["coverage"].append({"label": "独立披露摘录", "status": "missing", "note": note})
        return out

    period = raw.get("report_period")
    if not period or not code:
        return missing("缺证券代码或财报期，不能匹配独立披露。")
    try:
        cutoff = _iso(report_date)
        current = _iso(period)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.]{0,18}", code):
            return missing("证券代码未规范化。")
        path = EVIDENCE_ROOT / f"{code}_{period}.json"
        if not path.is_file():
            return missing("该证券和报告期没有复核方的独立摘录，需另查原表。本次未联网。")
        data = _load(path)
        raw_code = str(raw.get("code") or "").strip().upper()
        if (data["schema"] != 1 or data["code"] != code or raw_code not in {code, code.split(".")[0]}
                or (code.endswith((".SZ", ".SH", ".BJ")) and raw.get("market") in ("港股", "美股", "韩股"))
                or data["currency"] != "CNY" or raw.get("currency") != data["currency"]
                or data["basis"] != "合并" or data["unit"] != "千元"
                or raw.get("report_date") != report_date):
            raise ValueError("证券、币种或时间不符")
        doc = data["current"]
        if _document(doc, cutoff) != current:
            raise ValueError("报告期不符")
        lines = text.splitlines()
        out["coverage"].append({"label": "独立披露摘录", "status": "partial",
                                "note": f"{doc['label']}，{doc['published']} 披露。仅核对摘录覆盖的字段，本次未联网。"})
        if raw.get("disclosure_date") != doc["published"]:
            out["findings"].append({"code": "disclosure_conflict", "level": "review", "title": "披露日期待核对",
                                    "evidence": f"独立底稿的披露日为 {doc['published']}。", "impact": "可能影响截止日判断。",
                                    "action": "核查交易所首次公告时间。", "sources": [_link(doc, "balance")]})
        _attribution(doc, lines, out)
        if "prior" in data:
            prev = data["prior"]
            if _document(prev, cutoff) != current.replace(year=current.year - 1):
                raise ValueError("非去年同季")
            _comparables(doc, prev, lines, out)
        r = data.get("restrictions")
        if r and _document(r, cutoff) <= current:
            older = f"{_iso(r['period']).year - 1} 年末"
            idx = _match(lines, r"(?:货币资金|其他非流动资产|受限|质押).{0,65}" + older.replace(" ", r"\s*") + r".{0,48}(?:受限|质押|估算)")
            if idx and not _match(lines, r"(?:受限|质押).{0,50}" + re.escape(r["period"])):
                out["findings"].append({
                    "code": "restricted_assets", "level": "review", "line": idx,
                    "title": "受限资产有更新的披露可供参照",
                    "evidence": f"{r['period']} 受限货币资金 {_yi(r['restricted_cash']):.2f} 亿元，"
                                f"质押的其他非流动资产 {_yi(r['pledged_assets']):.2f} 亿元。原稿沿用 {older} 估计。",
                    "impact": "中期披露仅作参照，无法据此确定季末可支配金额。",
                    "action": "确认受限与经营必需资金、风险资产和财务公司贷款的计入范围，避免遗漏或重复扣减。",
                    "sources": [_link(r, "restricted")]})
        return out
    except (OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError, RecursionError):
        return missing("部分独立摘录无法验证或与当前时点不符，未使用有疑问的项目，请复查底稿。")
