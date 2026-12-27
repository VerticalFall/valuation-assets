"""个股研究的本地复算和交叉核验。只读，不发起行情请求，不执行工作簿公式。

python research_audit.py /path/to/research.json 只输出复算值，适合出稿前调用。
金额和股数分别以原币亿元和亿股计，现价/估值为每股原币。比率用小数。
"""
from __future__ import annotations

import json
import math
import re
from datetime import date
from pathlib import Path

MAX_PRICE_AGE = 5  # 缺交易日历时的兜底上限，显式目标收盘日必须匹配
_CASES = ("bear", "base", "bull")
_NUM = r"([-+]?\d[\d,]*(?:\.\d+)?)"
_ISO = r"(\d{4}-\d{2}-\d{2})"
_PRICE_NUM = (r"(?:HK\$|US\$|[$¥￥])?[ \t]*" + _NUM
              + r"(?![\d.,%年月]|[AEQ]\b|\s*[-–—~～]\s*[\d$])")
_RATINGS = ("买入|增持|观察|中性|持有|减持|回避|卖出|便宜|合理偏低|合理偏贵|合理|"
            "略贵|极度昂贵|非常贵|很贵|偏贵|极贵|高估(?!值)|昂贵")
_RATING_RE = re.compile(r"(?:评级|结论)\s*[：:|｜]\s*(" + _RATINGS + r")")


def _number(v) -> float | None:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return None
    return float(v) if abs(v) <= 1e30 else None


def _required(v, key):
    num = _number(v)
    if num is None:
        raise ValueError(f"{key} 须为有限数值")
    return num


def _positive(v, key):
    value = _required(v, key)
    if value <= 0:
        raise ValueError(f"{key} 须为正数")
    return value


def _date(value):
    if isinstance(value, str) and re.fullmatch(_ISO, value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return None


def _string(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _mode(value) -> str:
    """完整模式为默认；只有显式 quick 才启用最小核验，避免放宽完整模式。"""
    if isinstance(value, str) and value.strip().lower() == "quick":
        return "quick"
    return "full"


def _finite_token(token: str):
    n = float(token)
    if not math.isfinite(n):
        raise ValueError("不支持 NaN 或无穷大")
    return n


def _load(path: Path) -> dict:
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("文件超过 1 MB")
    raw = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=_finite_token,
                     parse_float=_finite_token)
    if not isinstance(raw, dict):
        raise ValueError("根节点应为对象")
    return raw


def calculate_scenario(scenario: dict, shares: float) -> float:
    """整年期末折现，终值用下一年现金流。仅 PE 时不需要现金流参数。"""
    if not isinstance(scenario, dict):
        raise ValueError("情景必须是对象")
    weight = _required(scenario.get("dcf_weight"), "dcf_weight")
    if not 0 <= weight <= 1:
        raise ValueError("dcf_weight 需在 0–1")
    dcf = multiple = 0.0
    if weight > 0:
        shares = _positive(shares, "shares")
        flows = scenario.get("cash_flows")
        if not isinstance(flows, list) or not 1 <= len(flows) <= 50:
            raise ValueError("cash_flows 需有 1–50 个年度值")
        flows = [_required(v, f"cash_flows[{i}]") for i, v in enumerate(flows)]
        rate = _positive(scenario.get("discount_rate"), "discount_rate")
        growth = _required(scenario.get("terminal_growth"), "terminal_growth")
        if not -1 < growth < rate <= 10:
            raise ValueError("永续增长率须大于 -100% 且低于折现率，利率用小数")
        terminal = _positive(scenario.get("terminal_cash_flow", flows[-1] * (1 + growth)),
                             "terminal_cash_flow")
        bridge = _required(scenario.get("equity_bridge"), "equity_bridge")
        pv = sum(v / (1 + rate) ** t for t, v in enumerate(flows, 1))
        tv = terminal / (rate - growth) / (1 + rate) ** len(flows)
        dcf = (pv + tv + bridge) / shares
    if weight < 1:
        multiple = _positive(scenario.get("eps"), "eps") * _positive(scenario.get("pe"), "pe")
    return _positive(dcf * weight + multiple * (1 - weight), "每股价值")


def _price_issues(data):
    report = _date(data.get("report_date"))
    priced = _date(data.get("price_date"))
    target = _date(data.get("target_price_date"))
    period = _date(data.get("report_period"))
    disclosure = _date(data.get("disclosure_date"))
    if not report:
        yield "report_date", "报告日无效"
    if not priced or (_number(data.get("price")) or 0) <= 0:
        yield "missing_price", "价格待更新，缺少有效收盘价或价格日"
    elif report:
        age = (report - priced).days
        if age < 0:
            yield "future_price", "价格日晚于报告日，不能用于历史研究"
        if age > MAX_PRICE_AGE:
            yield "stale_price", f"价格待更新，{priced} 距报告日 {age} 天，超过 {MAX_PRICE_AGE} 个自然日"
        if target and target != priced:
            yield "wrong_close", f"价格待更新，价格日 {priced} 与目标收盘日 {target} 不符"
    if report and ((period and period > report) or (disclosure and disclosure > report)):
        yield "lookahead", "财报期或公告日晚于报告日，存在前视数据"
    if disclosure and period and disclosure < period:
        yield "disclosure_order", "公告日早于财报期末，请检查报告期"


def recalculate(data: dict, mode: str | None = None) -> dict:
    """允许只完成部分情景，逐项标出不能计算的原因，不拿报告声称值填补空白。

    quick 模式只保留价格/前视/复权等安全门；可选日期与 DCF 字段缺失不再阻断，
    也不把不完整情景计为错误。完整模式（默认）保持原有严格规则。
    """
    quick = _mode(mode if mode is not None else data.get("mode")) == "quick"
    issues = list(_price_issues(data))
    if data.get("schema_version") == 1:
        for key in ("target_price_date", "report_period", "disclosure_date"):
            value = data.get(key)
            if not _date(value):
                if not quick:
                    issues.append((key, f"{key} 缺失或日期无效，暂缓价格结论"))
                elif not _blank(value):
                    issues.append((key, f"{key} 日期无效，暂缓价格结论"))
        if data.get("adjustment") not in ("不复权", "未复权", "unadjusted", "raw"):
            value = data.get("adjustment")
            if not quick:
                issues.append(("adjustment", "当前市值核验需要原始收盘价，请确认复权口径"))
            elif not _blank(value):
                issues.append(("adjustment", "当前市值核验需要原始收盘价，请确认复权口径"))
    errors = {}
    values = {}
    cases = data.get("scenarios")
    for key in _CASES:
        try:
            case = cases.get(key) if isinstance(cases, dict) else None
            values[key] = calculate_scenario(case, data.get("shares"))
        except ValueError as exc:
            if not quick:
                errors[key] = str(exc)
    base, price, shares = values.get("base"), _number(data.get("price")), _number(data.get("shares"))
    return {
        "computed_scenarios": values, "errors": errors, "base_value": base,
        "market_cap": price * shares if not issues and (price or 0) > 0 and (shares or 0) > 0 else None,
        "margin": _number(1 - price / base) if base and not issues else None,
        "price_status": "blocked" if issues else "ok", "price_issues": dict(issues),
    }


def _extract(pattern, text):
    found = re.search(pattern, text)
    return found.group(1) if found else None


def _read_num(pattern, text):
    num = _extract(pattern, text)
    return _number(float(num.replace(",", ""))) if num else None


def _legacy_value(plain):
    # 优先选正文明确区分过的综合基准价值。单一方法的内在价值可能另有口径。
    for label in (r"基准(?:情景|综合)?价值(?:仍为|为)?", r"基准内在价值", r"合理价值",
                  r"基准(?=\s*[\d$])"):
        values = [float(v.replace(",", "")) for v in re.findall(
            label + r"[|：:\s约]*" + _PRICE_NUM, plain)]
        if values:
            value = _number(values[0])
            if value and value > 0 and all(math.isclose(n, value, rel_tol=0.002) for n in values):
                return value
            # 同一标签出现冲突，不自行挑选首个匹配值。
            return None
    return None


def _strip(text):
    return text.replace("**", "").replace("−", "-").replace("\u3000", " ")


def _legacy_assumptions(plain):
    """限于明确标为基准的情景表，兼容两种行列方向。"""
    inputs = {}
    headers = []
    for line in plain.splitlines():
        if not line.startswith("|"):
            headers = []
            continue
        cells = [s.strip() for s in line.strip("|").split("|")]
        if not headers:
            headers = cells
            continue
        if len(headers) != len(cells):
            continue
        if cells[0] == "基准":
            pairs = zip(headers[1:], cells[1:])
        elif "基准" in headers:
            pairs = [(cells[0], cells[headers.index("基准")])]
        else:
            continue
        for label, value in pairs:
            if label in ("永续 g", "永续增长率", "永续增长", "g"):
                label = "永续增长"
            if label in ("Ke", "WACC", "永续增长", "折现率") and re.fullmatch(r"-?\d+(\.\d+)?%", value):
                inputs.setdefault(label, value)
    return inputs


def _legacy(text: str) -> dict:
    """兼容旧稿，只读取带标签的摘要和口径，不把日期首段或表号当作现价。"""
    plain = _strip(text)
    head = plain[:4000]
    dated = r"(?:价格日|股价日)\s*[:：|｜]?\s*"
    price_date = _extract(dated + _ISO, head)
    price = _read_num(dated + r"\d{4}-\d{2}-\d{2}[\t ：:]*(?:收盘价?)?[：: ]*" + _PRICE_NUM, head)
    if price is None:
        price = _read_num(r"(?:现价|股价|当前价|收盘价)(?: *[:：|] *| +)" + _PRICE_NUM, head)
    shares = _read_num(r"(?:总股本|股本|股数|÷)[|：:\s约]*" + _NUM + r"\s*亿股", plain)
    base = _legacy_value(plain)
    margin = _read_num(r"安全边际(?:（[^）\n]{0,10}）)?[|：:\s约]*" + _NUM + r"\s*%", head)
    weights = []
    for line in head.splitlines():
        if re.search("质量评?分", line):
            weights = re.findall(r"\d+\s*/\s*(\d{1,2})\b", line)
            if len(weights) > 1 and sum(map(int, weights)) == 100:
                break
            weights = []
    quality = _read_num(r"质量评?分[|：:\s]*" + _NUM, head)
    score = " / ".join(weights) if weights else None
    disclosure = _extract(r"(?:公告日|披露日)[：: |]*" + _ISO, head)
    if not disclosure:
        disclosure = _extract(r"(?:最新财报|财报截止)[^|\n｜]{0,70}?" + _ISO + r"\s*(?:披露|提交)", head)
    period = _extract(r"报告期[^|\n｜]{0,22}?(?:至|到|~|—|–)\s*" + _ISO, head)
    if not period:
        period = _extract(r"(?:报告期|最新财报|财报截止)[^|\n｜]{0,40}?" + _ISO + r"(?!\s*(?:披露|提交))", head)
    currency = _extract(r"(?:币种(?:/单位|/准则)?|listing_currency)[：: |]*(人民币|美元|港元|CNY|USD|HKD|KRW)", head)
    method = _extract(r"(所有者收益折现|所有者收益 DCF|FCFF 折现|FCFE 折现)", plain)
    if not method and "DCF" in plain:
        method = "DCF"
    return {
        "price_date": price_date, "price": price if price_date else None,
        "report_period": period, "shares": shares, "assumptions": _legacy_assumptions(plain),
        "currency": {"人民币": "CNY", "美元": "USD", "港元": "HKD"}.get(currency, currency),
        "disclosure_date": disclosure, "adjustment": None, "method": method,
        "base_value": base, "margin": margin / 100 if margin is not None else None,
        "rating": _extract(_RATING_RE, head), "quality": quality, "score_scheme": score,
        "market_cap": _read_num(r"总?市值[|：:\s]*" + _NUM + r"\s*亿", head),
    }


def _different(a, b, key):
    if a is None or b is None:
        return False
    # 原币及市值允许展示舍入，安全边际容许 0.15 个百分点。
    if key == "margin":
        return abs(a - b) > 0.0015
    return not math.isclose(a, b, rel_tol=0.001, abs_tol=0.01)


def _check_units(data, text, issue):
    entries = data.get("battery_sales", [])
    if not isinstance(entries, list):
        issue("battery_sales", "battery_sales 需为数组")
        entries = []
    checks = []
    for i, row in enumerate(entries):
        if not isinstance(row, dict):
            row = {}
        checks.append((f"battery_sales[{i}]", *(_number(row.get(k)) for k in
                       ("volume_gwh", "price_per_wh", "revenue_yi"))))
    pattern = (_NUM + r"\s*GWh\s*[×x*]\s*(?:单位收入|单价)?\s*" + _NUM
               + r"\s*元\s*/\s*Wh\s*[=＝≈]\s*" + _NUM + r"\s*亿元")
    for index, line in enumerate(text.splitlines(), 1):
        for match in re.finditer(pattern, _strip(line), flags=re.IGNORECASE):
            checks.append((f"正文第 {index} 行", *(float(v.replace(",", "")) for v in match.groups())))
    for source, volume, price, revenue in checks:
        if any((value or 0) <= 0 for value in (volume, price, revenue)):
            issue("unit_inputs", f"{source} 缺正数销量、单价或收入（volume_gwh/price_per_wh/revenue_yi）",
                  blocked=True)
        elif not math.isclose(volume * price * 10, revenue, rel_tol=0.01):
            issue("unit_conversion", f"{source} 换算不符。{volume:g} GWh × {price:g} 元/Wh × 10 "
                  f"应为 {volume * price * 10:,.2f} 亿元，记录为 {revenue:,.2f} 亿元，"
                  f"按该收入反推约 {revenue / volume / 10:g} 元/Wh。请核对亿元/GWh 与元/Wh",
                  blocked=True)


def _period_key(value):
    """把表头年份/期间归一为可跨表对齐的键，无法识别时返回 None。"""
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", "", value).upper()
    match = re.match(r"^(\d{4})(.*)$", text)
    if not match:
        return None
    year, rest = match.groups()
    rest = rest.strip("（）()")
    if not rest:
        return year
    if rest.startswith("A"):
        return year + "A"
    if rest.startswith("E"):
        return year + "E"
    if "9M" in rest:
        return year + "9M"
    if "H1" in rest or "中报" in rest or "半年" in rest:
        return year + "H1"
    if "H2" in rest:
        return year + "H2"
    quarter = re.search(r"[1-4]Q|Q[1-4]", rest)
    if quarter:
        return year + "Q" + re.search(r"[1-4]", quarter.group(0)).group(0)
    if rest.startswith("年") or "年度" in rest:
        return year + "A"
    return None


def _header_before(rows, index, lookback=10):
    for j in range(index - 1, max(-1, index - 1 - lookback), -1):
        row = rows[j]
        recognized = sum(1 for cell in row[1:]
                         if _period_key(getattr(cell, "value", None)))
        if recognized >= 2:
            return j, row
    return None, None


def _period_cells(row, header, title):
    values = {}
    for col in range(1, min(len(row), len(header))):
        cell = row[col]
        number = _number(getattr(cell, "value", None))
        if number is None:
            continue
        label = getattr(header[col], "value", None)
        key = _period_key(label)
        if key is None:
            continue
        coord = getattr(cell, "coordinate", None) or f"col{col + 1}"
        loc = f"{title}!{coord}" if title else str(coord)
        values[key] = (number, loc, str(label).strip())
    return values


def _check_unit_sheets(book, issue):
    """只读复算工作簿单位表：销量（GWh）× 单位收入（元/Wh）× 10 = 营业收入（亿元）。"""
    tables = {}
    revenues = {}
    for sheet in book:
        title = getattr(sheet, "title", "") or ""
        try:
            rows = list(sheet.iter_rows(min_row=1, max_row=200, max_col=20))
        except Exception:
            continue
        for index, row in enumerate(rows):
            if not row:
                continue
            label = getattr(row[0], "value", None)
            if not isinstance(label, str):
                continue
            label = label.strip()
            if re.fullmatch(r"销量\s*[（(]\s*GWh\s*[）)]", label):
                kind = "volume"
            elif re.fullmatch(r"单位收入\s*[（(]\s*元\s*/\s*Wh\s*[）)]", label):
                kind = "price"
            elif re.fullmatch(r"营业收入(?:\s*[（(]\s*亿元\s*[）)])?", label):
                kind = "revenue"
            else:
                continue
            header_index, header = _header_before(rows, index)
            if header is None:
                continue
            values = _period_cells(row, header, title)
            if not values:
                continue
            if kind == "revenue":
                for period, entry in values.items():
                    revenues.setdefault(period, []).append(entry[:2])
            else:
                bucket = tables.setdefault((title, header_index), {"volume": [], "price": []})
                bucket[kind].append(values)
    for bucket in tables.values():
        for volumes in bucket["volume"]:
            for prices in bucket["price"]:
                for period, (volume, volume_loc, period_label) in volumes.items():
                    priced = prices.get(period)
                    if not priced or volume <= 0:
                        continue
                    price, price_loc, _ = priced
                    if price <= 0:
                        continue
                    candidates = revenues.get(period)
                    if not candidates:
                        continue
                    expected = volume * price * 10
                    if any(math.isclose(expected, value, rel_tol=0.01) for value, _ in candidates):
                        continue
                    revenue, revenue_loc = min(candidates, key=lambda item: abs(item[0] - expected))
                    ratio = expected / revenue if revenue else None
                    hint = ("疑似单位换算差 10 倍" if ratio and (
                        math.isclose(ratio, 10, rel_tol=0.05) or math.isclose(ratio, .1, rel_tol=0.05))
                        else "单位换算不符")
                    issue("unit_conversion",
                          f"{price_loc} 单位收入 {price:g} 元/Wh × {volume_loc} 销量 {volume:g} GWh"
                          f"（{period_label}）× 10 应为 {expected:,.2f} 亿元，与 {revenue_loc} "
                          f"营业收入 {revenue:,.2f} 亿元不符，按收入反推约 {revenue / volume / 10:g} 元/Wh，"
                          f"{hint}。请核对亿元/GWh 与元/Wh", blocked=True)


def _check_workbook(path, data, issue):
    """只读检查公式依赖形态与账面数值，不声称对 Excel 进行过全表重算。"""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        summaries = [s for s in book if re.search("一图流|概览|摘要|核验|Summary", s.title, re.I)]
        fixed = []
        seen = set()
        for sheet in summaries:
            for row in sheet.iter_rows(max_row=100, max_col=12):
                if not isinstance(row[0].value, str):
                    continue
                label = row[0].value.strip()
                key = next((k for k, pat in (
                    ("base_value", r"^基准(?:内在)?价值"),
                    ("price", r"^(?:现价|股价)(?:$|[（(])"),
                    ("margin", r"^安全边际"),
                    ("shares", r"^总股本"),
                    ("market_cap", r"^总市值"),
                ) if re.search(pat, label)), None)
                cell = row[1]
                if not key or cell.value is None:
                    continue
                loc = f"{sheet.title}!{cell.coordinate}"
                if cell.data_type == "f":
                    seen.add(key)
                    if "#REF!" in cell.value:
                        issue("formula_ref", f"{loc} 引用了无效单元格")
                elif _number(cell.value) is not None:
                    seen.add(key)
                    fixed.append(loc)
                    if _different(_number(cell.value), data.get(key), key):
                        issue("workbook_conflict", f"{loc} 的 {label} 与研究数据不符")
        if fixed:
            issue("static_summary", "工作簿摘要为固定数值，假设变动后无法联动。请检查 " + "、".join(fixed[:8]))
        _check_unit_sheets(book, issue)
        if data.get("structured"):
            if not {"price", "base_value", "margin"} <= seen:
                issue("workbook_fields", f"{path.name} 未找到可核查的摘要行，请检查“核验”表")
            else:
                _check_cached(path, data, issue)
    finally:
        book.close()


def _check_cached(path, data, issue):
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if "核验" not in book.sheetnames:
            issue("workbook_sheet", f"{path.name} 未提供“核验”表")
            return
        missing = []
        keys = ("price", "shares", "market_cap", "base_value", "margin")
        for i, (cell, key) in enumerate(zip(book["核验"].iter_rows(min_col=2, max_col=2, max_row=5,
                                                                 values_only=True), keys), 1):
            if _number(cell[0]) is None:
                missing.append(f"B{i}")
            elif _different(cell[0], data.get(key), key):
                issue("workbook_conflict", f"核验!B{i} 缓存值 {cell[0]} 与 {key} 不符，请复算")
        if missing:
            issue("workbook_cache", "工作簿未保存完整的公式结果，需在表格软件重算后核对 核验!" + "、".join(missing))
    finally:
        book.close()


def _check_export(text, data, issue, source="正文", quick=False):
    values = _legacy(text)
    for key in ("price", "base_value", "margin"):
        expected = data.get(key)
        if expected is None:
            continue
        if quick and key == "margin" and values.get(key) is None:
            continue  # quick 最小稿可不披露安全边际，但给出的值仍须一致
        if values.get(key) is None:
            issue("export_missing", f"{source} 未提取到 {key}，无法与 research.json 核对")
        elif _different(values[key], expected, key):
            issue("export_conflict", f"{source} {key} 为 {values[key]:g}，research.json 为 {expected:g}",
                  blocked=key == "price")
    for key in ("price_date", "rating", "currency"):
        if key == "currency" and quick and data.get(key) is None:
            continue  # quick 可省略币种；正文给出的币种不据此判冲突
        if key != "currency" and data.get(key) is not None and values.get(key) is None:
            issue("export_missing", f"{source} 未提取到 {key}，请核对")
        if values.get(key) and values[key] != data.get(key):
            issue("export_conflict", f"{source} {key} 与 research.json 不符", blocked=True)


def _normalized_code(value):
    return (_string(value) or "").upper().strip()


def _same_code(actual, expected):
    a, b = map(_normalized_code, (actual, expected))
    if a == b:
        return True
    # 只兼容明确的裸代码和带市场的代码，不能合并跨交易所或美股类别后缀。
    for short, full in ((a, b), (b, a)):
        if short.isdigit() and re.fullmatch(r"\d+\.(?:SH|SZ|BJ|HK|KS|KQ)", full):
            return short.lstrip("0") == full.split(".")[0].lstrip("0")
    return False


def _structured(raw, code, report_date, issue, mode=None):
    if raw.get("schema_version") != 1:
        issue("schema_version", "research.json 需要 schema_version=1", blocked=True)
    if not _string(raw.get("code")) or (code and not _same_code(raw["code"], code)):
        issue("security_code", f"research.json 代码与报告标的 {code} 不符", blocked=True)
    if raw.get("report_date") != report_date:
        issue("report_date", "research.json 报告日与目录不符", blocked=True)
    if mode is None:
        raw_mode = raw.get("mode", raw.get("research_mode"))
        if _blank(raw_mode):
            mode = "full"
        elif str(raw_mode).strip().lower() in ("quick", "full"):
            mode = str(raw_mode).strip().lower()
        else:
            mode = "full"
            issue("mode", f"research.json 的 mode 无效（{raw_mode!r}），按完整模式核验")
    else:
        mode = _mode(mode)
    quick = mode == "quick"
    result = {"mode": mode}
    for k in ("price_date", "target_price_date", "report_period", "disclosure_date",
              "currency", "adjustment", "method", "market", "rating", "score_scheme"):
        result[k] = _string(raw.get(k))
    for k in ("currency", "market", "adjustment", "method"):
        if not result[k] and not quick:
            issue(f"missing_{k}", f"research.json 缺少 {k}")
    # score_scheme 诚实留 null 不判错（不伪精确）；完整模式其余必填项仍严格核验
    for k in ("price", "shares", "market_cap", "base_value", "margin", "quality", "confidence"):
        result[k] = _number(raw.get(k))
    for k in ("quality", "confidence"):
        raw_val = raw.get(k)
        val = result[k]
        if raw_val is None:
            result[k] = None
            if k == "quality" and not quick:
                issue("invalid_quality", "research.json 缺少有效的 quality（0–100）")
            continue  # confidence 诚实留空不判错；quick 下 quality 亦可省略
        if val is None or not 0 <= val <= 100:
            result[k] = None
            issue(f"invalid_{k}", f"research.json 缺少有效的 {k}（0–100）")
    if not re.fullmatch(_RATINGS, result["rating"] or ""):
        result["rating"] = None
        issue("rating", "research.json 缺少规范评级，保留原文")
    if (not quick or result["currency"] is not None) and not re.fullmatch(
            r"[A-Z]{3}", result["currency"] or ""):
        issue("currency", "需要统一每股价格和估值币种，并填写三位币种代码")
    if (result["shares"] or 0) <= 0:
        issue("shares", "股本缺失或非正，请按亿股填报")
    if (result["market_cap"] or 0) <= 0:
        issue("market_cap", "缺少有效市值（原币亿元）")
    assumptions = raw.get("assumptions")
    result["assumptions"] = assumptions if isinstance(assumptions, dict) else {}
    if not result["assumptions"] and (not quick or (assumptions is not None
                                                    and not isinstance(assumptions, dict))):
        issue("assumptions", "缺少可复核的关键假设")
    sources = raw.get("sources")
    result["sources"] = [v.strip() for v in sources if _string(v)] if isinstance(sources, list) else []
    if not result["sources"] and (not quick or (sources is not None
                                                and not isinstance(sources, list))):
        issue("sources", "未列出可追溯来源")
    cases = raw.get("scenarios")
    result["scenarios"] = cases if isinstance(cases, dict) else {}
    return result


def audit_report(directory: Path, text: str, report_date: str, code: str,
                 mode: str | None = None) -> dict:
    """按报告日而非机器当前日期做内部一致性核验，旧稿和无效文件永远不返回 passed。

    research.json 通过顶层 mode=quick 声明快速模式（缺省按完整模式严格核验）；
    也可由调用方显式传入 mode（测试/后续任务）。quick 只省略可选字段与 DCF 情景，
    价格日、前视、单位、股本/市值、评级与基准一致性门禁保持生效。
    """
    directory = Path(directory)
    issues = []

    def issue(key, msg, blocked=False):
        issues.append({"code": key, "level": "blocked" if blocked else "review", "message": msg})

    raw = {}
    path = directory / "research.json"
    if path.exists():
        try:
            raw = _load(path)
            if not raw:
                raise ValueError("内容为空")
        except (OSError, ValueError, RecursionError) as exc:
            issue("invalid_json", f"research.json 无法读取。{exc}", blocked=True)
    else:
        issue("legacy", "旧稿无 research.json，仅按正文提取，未完成结构化核验")

    data = _structured(raw, code, report_date, issue, mode=mode) if raw else _legacy(text)
    if not raw:
        data["mode"] = "full"
    quick = data.get("mode") == "quick"
    data.update(structured=bool(raw), code=code, report_date=report_date, issues=issues,
                raw_rating=data.get("rating"))
    data.setdefault("sources", [])
    data.setdefault("assumptions", {})
    data.setdefault("scenarios", {})
    data.setdefault("confidence", None)
    data.setdefault("market", None)
    data.setdefault("target_price_date", None)
    if raw:
        data["schema_version"] = raw.get("schema_version")

    computed = recalculate(data, mode=data.get("mode"))
    data["computed_scenarios"] = computed["computed_scenarios"]
    data["computed_market_cap"] = computed["market_cap"]
    for key, msg in computed["price_issues"].items():
        issue(key, msg, blocked=True)
    if _different(data["market_cap"], computed["market_cap"], "market_cap"):
        issue("cap_mismatch", f"市值与价格 × 股本不符，复算 {computed['market_cap']:,.2f} 亿元")
    elif not raw and data["market_cap"] is None:
        data["market_cap"] = computed["market_cap"]
    export_data = data
    if raw:
        if quick and data.get("margin") is None and not computed["price_issues"]:
            export_price = _number(data.get("price"))
            export_base = _number(data.get("base_value"))
            if export_price is not None and export_base and export_base > 0:
                export_data = {**data, "margin": _number(1 - export_price / export_base)}
        for key, error in computed["errors"].items():
            issue("scenario_inputs", f"scenarios.{key} 无法复算。{error}")
        values = computed["computed_scenarios"]
        for key, value in values.items():
            shown = _number(data["scenarios"][key].get("value"))
            if shown is None or _different(shown, value, key):
                issue("scenario_mismatch", f"scenarios.{key}.value 缺失或不符，复算每股 {value:,.2f}")
        if len(values) == 3 and not values["bear"] <= values["base"] <= values["bull"]:
            issue("scenario_order", "情景顺序异常，应为悲观 ≤ 基准 ≤ 乐观")
        if not data["base_value"] or data["base_value"] < 0:
            issue("base_missing", "缺少正的每股基准价值")
        elif _different(data["base_value"], computed["base_value"], "base_value"):
            issue("base_mismatch", f"基准价值与情景复算不符，复算每股 {computed['base_value']:,.2f}")
        _check_export(text, export_data, issue, quick=quick)
    elif not data.get("base_value"):
        issue("base_missing", "未找到唯一明确的基准价值，请查看正文")
    else:
        single = _read_num(r"基准内在价值[|：:\s约]*" + _PRICE_NUM, _strip(text)[:4000])
        if _different(single, data["base_value"], "base_value"):
            issue("valuation_basis", f"正文也列出单项内在价值 {single:g}，此处按明确标注的基准价值 "
                  f"{data['base_value']:g} 复算，请复核权重")

    # 旧稿缺模型参数时，按已披露价格和基准值作独立算术校验。
    # quick 允许省略完整情景，以 research.json 的 base_value 与价格复算/核对安全边际。
    basis = computed["base_value"] if raw else data["base_value"]
    if raw and quick and basis is None:
        basis = data["base_value"]
    if not computed["price_issues"] and (basis or 0) > 0:
        expected = _number(1 - data["price"] / basis)
        if expected is None:
            issue("margin_invalid", "安全边际超出可复算范围，请核对每股价值")
        elif _different(data["margin"], expected, "margin") or (
                raw and not quick and data["margin"] is None):
            issue("margin_mismatch", f"安全边际缺失或与 1 − 现价 / 基准价值不符，复算 {expected:.2%}")
        # 避免在同一摘要里并排显示不同口径的每股价值和折价。
        data["margin"] = expected if data["base_value"] and not _different(
            basis, data["base_value"], "base_value") else None
    else:
        data["margin"] = None
    _check_units(raw, text, issue)
    for file in sorted(directory.glob("*.xlsx")):
        if file.name.startswith("~$"):
            continue
        try:
            _check_workbook(file, data, issue)
        except Exception:
            issue("workbook_read", f"{file.name} 无法读取，未通过工作簿核验")
    if raw:
        for file in sorted(directory.glob("*.html")):
            try:
                html = file.read_text(encoding="utf-8-sig")
                plain = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
                _check_export(re.sub(r"<[^>]+>", " ", plain), export_data, issue, file.name,
                              quick=quick)
            except (OSError, ValueError):
                issue("dashboard_read", f"{file.name} 无法读取，未通过仪表盘核验")
    if any(i["level"] == "blocked" for i in issues):
        data.update(status="blocked", rating=None, margin=None)
    else:
        data["status"] = "review" if issues else "passed"
    # 独立复核用原始输入，不接受作者写入 research.json 的核验状态。
    # status 只表述内部算术，展示及发布另受独立复核约束。
    if raw:
        from .independent_review import independent_review
        from .reports_index import _code_from_token
        normalized = _code_from_token(code, data.get("market")) or code
        data["independent_review"] = independent_review(raw, text, normalized, report_date, data["mode"])
    return data


if __name__ == "__main__":
    import argparse
    import sys

    cli = argparse.ArgumentParser(description="只读复算 research.json（价格、股本、DCF/PE 情景）")
    cli.add_argument("report", type=Path)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        output = recalculate(_load(cli.parse_args().report))
    except (OSError, ValueError, RecursionError) as err:
        cli.error(str(err))
    print(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2))
