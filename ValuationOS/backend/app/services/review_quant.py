"""独立、只读的定量复核。直接使用逐年现金流，不调用主估值器或采用其结论。"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable


def _obj(value) -> dict:
    return value if isinstance(value, dict) else {}


def _num(value, low=-1e20, high=1e20) -> float | None:
    if type(value) in (int, float) and low <= value <= high:
        return float(value)
    return None


def _series(values, low=-1e20) -> list[float]:
    if not isinstance(values, list) or not 1 <= len(values) <= 50:
        return []
    if any(_num(v, low) is None for v in values):
        return []
    return list(map(float, values))


def _root(fn: Callable[[float], float], target: float, lo: float, hi: float) -> float | None:
    """仅对已知单调递减的现值试算。区间内无解则不外推。"""
    if not fn(lo) >= target >= fn(hi):
        return None
    for _ in range(64):
        mid = (lo + hi) / 2
        if fn(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass(frozen=True)
class _DCF:
    flows: list[float]
    next_flow: float
    growth: float
    rate: float
    bridge: float
    shares: float
    weight: float
    multiple_value: float

    def price(self, rate: float, *, bridge_cut=0.0, start=0, cut=0.0, persistent=False):
        # 从期末逐年折回。单年冲击即使落在显式期最后一年，也保持原终值。
        pv = self.next_flow * (1 - cut if persistent else 1) / (rate - self.growth)
        for i in reversed(range(len(self.flows))):
            exposed = i == start or (persistent and i > start)
            pv = (pv + self.flows[i] * (1 - cut if exposed else 1)) / (1 + rate)
        equity = pv + self.bridge * (1 - bridge_cut)
        return self.weight * equity / self.shares + (1 - self.weight) * self.multiple_value


def _model(case: dict, shares) -> _DCF | None:
    flows = _series(case.get("cash_flows"))
    weight = _num(case.get("dcf_weight"), 1e-10, 1)
    count = _num(shares, 1e-10)
    rate = _num(case.get("discount_rate"), 1e-10, 10)
    growth = _num(case.get("terminal_growth"), -1, 10)
    bridge = _num(case.get("equity_bridge"))
    if not flows or None in (weight, count, rate, growth, bridge) or not -1 < growth < rate:
        return None
    nxt = _num(case.get("terminal_cash_flow", flows[-1] * (1 + growth)), 1e-10)
    if nxt is None:
        return None
    multiple = 0
    if weight < 1:
        eps, pe = _num(case.get("eps"), 1e-10), _num(case.get("pe"), 1e-10)
        if eps is None or pe is None:
            return None
        multiple = eps * pe
    return _DCF(flows, nxt, growth, rate, bridge, count, weight, multiple)


_NUM = r"(\d{1,12}(?:\.\d{1,10})?)"
_SPAN = r"(?:[~～—–−-]|至|到)"
_SHOCK = re.compile(
    r"(?:(\d{4})(?:E|年)|全部|全期)(?:起|及以后(?:年度)?|及后续(?:年度)?)?(?:的)?FCFF"
    r"(?:均|整体|持续)?下调" + _NUM + r"%?" + _SPAN + _NUM + r"%[，,]"
    r"(?:基准|每股|基准每股)?(?:价值|估值)(?:降至|下调至|为|降到)(约)?" + _NUM + _SPAN + _NUM + r"元"
)


def _legacy(text: str, rating: str) -> tuple[dict, dict]:
    """只解析旧稿有确定单位和上下文的声明；不猜未给出的投资门槛和预测起点。"""
    fields, lines = {}, {}
    first_year = None
    for no, original in enumerate(text[:1_000_000].splitlines(), 1):
        line = re.sub(r"[\s*]", "", original[:4096]).replace("％", "%")
        if "评级规则" in line and rating:
            match = re.search(rating + _NUM + r"%(?:≤|<=)安全边际", line)
            match = match or re.search(rating + r"安全边际(?:≥|>=)" + _NUM + "%", line)
            if match:
                fields["rating_floor"] = float(match[1]) / 100
                lines["rating_floor"] = no
        if "门槛最高支付价" in line:
            match = re.search(_NUM + r"%门槛最高支付价", line)
            if match:
                fields["hurdle_rate"] = float(match[1]) / 100
                lines["hurdle_rate"] = no
        if "DPS" in line and "退出价" in line:
            match = re.search(r"(\d{1,2})年持有.{0,160}?DPS([\d.、,，]+)元.{0,300}?退出价[^；。]{0,300}?="
                              + _NUM + r"元", line)
            if match:
                payouts = re.split(r"[、,，]", match[2])
                if len(payouts) == int(match[1]) and all(re.fullmatch(_NUM, d) for d in payouts):
                    fields.update(dividends=list(map(float, payouts)), exit_price=float(match[3]))
                    lines.update(dividends=no, exit_price=no)
        if "股东IRR" in line:
            match = re.search(r"股东IRR[≈=]" + _NUM + "%", line)
            if match:
                fields["claimed_irr"] = float(match[1]) / 100
                lines["claimed_irr"] = no
        if "显式预测" in line:
            match = re.search(r"显式预测(\d{4})" + _SPAN + r"\d{4}", line)
            if match:
                first_year = int(match[1])
        if "FCFF" in line and "下调" in line:
            match = _SHOCK.search(line)
            if match and (first_year or not match[1]):
                persistent = re.search(r"全部|全期|及后续|及以后|持续|整体|起", match[0]) or re.search(
                    r"(?<!不)(?:含终值|包括终值)|所有预测期|全部预测期|终值同步", line)
                fields["shock"] = {
                    "year_index": int(match[1]) - first_year + 1 if match[1] else 1,
                    "scope": "persistent" if persistent else "single",
                    "cuts": [float(match[2]) / 100, float(match[3]) / 100],
                    "claimed_range": [float(match[5]), float(match[6])],
                }
                lines["shock"] = no
                lines["approximate"] = bool(match[4])
                lines["explicit_scope"] = bool(persistent or re.search(r"仅|单年|只改|终值不变|不含终值", line))
    return fields, lines


class _Report:
    def __init__(self):
        self.findings, self.metrics, self.coverage = [], [], []

    def issue(self, code, level, title, evidence, impact, action, line=None):
        entry = dict(code=code, level=level, title=title, evidence=evidence, impact=impact, action=action)
        if line is not None:
            entry["line"] = line
        self.findings.append(entry)

    def metric(self, label, value, note):
        self.metrics.append(dict(label=label, value=value, note=note))

    def scope(self, label, status, note):
        self.coverage.append(dict(label=label, status=status, note=note))


def _combine(out, fields, lines, supplied):
    """先比对两路声明。空值或不合法的单个输入不能掩盖正文中可复核的声明。"""
    def conflict(key, label, old, new):
        out.issue("review_input_conflict_" + key, "hold", f"{label}的两处声明不同",
                  f"正文为 {old}，结构化记录为 {new}。",
                  "两处声明不能同时成立。此处先按正文复核。", "同步修订正文与 review_inputs 后再复算。",
                  lines.get(key))

    for key, label, low, high in (
        ("rating_floor", "评级下限", 0, .999999), ("hurdle_rate", "回报门槛", 0, 10),
        ("claimed_irr", "原稿股东 IRR", -1, 10), ("exit_price", "退出价", 0, 1e20),
    ):
        new = _num(supplied.get(key), low, high)
        if new is None:
            continue
        old = fields.get(key)
        tolerance = .005001 if key == "exit_price" else .00005001
        if old is not None and abs(old - new) > tolerance:
            conflict(key, label, old, new)
        else:
            fields[key] = new
    payouts = _series(supplied.get("dividends"), 0)
    if payouts:
        old = fields.get("dividends")
        if old and (len(payouts) != len(old) or any(abs(a-b) > .005001 for a, b in zip(payouts, old))):
            conflict("dividends", "每股分派", old, payouts)
        else:
            fields["dividends"] = payouts
    shock = _obj(supplied.get("shock"))
    if not fields.get("shock"):
        fields["shock"] = shock
        return
    old = fields["shock"]
    # 未写明是否持续的年度冲击，可由结构化作用期补足。只在两处明确相反时报告分歧。
    year = shock.get("year_index")
    if type(year) is int and 1 <= year <= 50 and year != old["year_index"]:
        conflict("shock", "冲击起始期", old["year_index"], year)
    if shock.get("scope") in ("single", "persistent") and old["scope"] != shock["scope"]:
        if lines["explicit_scope"]:
            labels = {"single": "单年", "persistent": "持续至终值"}
            conflict("shock", "冲击作用期", labels[old["scope"]], labels[shock["scope"]])
        else:
            old["scope"] = shock["scope"]
    for key, label in (("cuts", "下调比例"), ("claimed_range", "下调后的价值区间")):
        new = _series(shock.get(key))
        if len(new) != 2 or (key == "cuts" and not 0 <= min(new) <= max(new) <= 1):
            continue
        if key == "claimed_range" and new[0] > new[1]:
            continue
        absolute = .00005001 if key == "cuts" else .01
        relative = .02 if key == "claimed_range" and lines["approximate"] else 0
        if any(not math.isclose(a, b, abs_tol=absolute, rel_tol=relative)
               for a, b in zip(sorted(old[key]), (min(new), max(new)))):
            conflict("shock", label, old[key], new)
        else:
            old[key] = new


def _stability(out, model, price, rating, inputs, lines, rate_label):
    floor = _num(inputs.get("rating_floor"), 0, .999999)
    if not (model and price and rating and floor is not None):
        out.scope("评级稳定性", "missing", "需有效现价、基准 DCF 和原稿正向评级的安全边际下限。")
        return
    limit = price / (1 - floor)
    current = model.price(model.rate)
    line = lines.get("rating_floor")
    if current < limit - .01:
        out.issue("rating_floor_mismatch", "hold", "原评级与披露下限不符",
                  f"满足原稿「{rating}」的 {floor:.2%} 下限需每股价值至少 {limit:.2f}，复算为 {current:.2f}。",
                  "按原稿参数无法支持这一档评级。", "核对评级规则、价格和情景选择。", line)
    # 仅非负现金流有单调性保证。存在中间负项仍可做固定幅度压力测试。
    threshold = None
    if min(model.flows) >= 0:
        threshold = _root(model.price, limit, max(model.growth, 0) + 1e-9, 10)
    if threshold is not None:
        out.metric("评级临界" + rate_label, f"{threshold:.3%}",
                   f"原稿「{rating}」安全边际下限 {floor:.2%}，临界价值 {limit:.2f}。其余参数固定。")
    stress_rate = model.rate + .005
    stressed = model.price(stress_rate)
    tests = [f"{rate_label} 从 {model.rate:.2%} 升至 {stress_rate:.2%}，每股价值 {stressed:.2f}"]
    crossed = stressed < limit
    if model.bridge > 0:
        critical = model.bridge + (limit - current) * model.shares / model.weight
        discounted = model.price(model.rate, bridge_cut=.05)
        out.metric("股权桥下调 5%", f"{discounted:.2f}",
                   f"原桥 {model.bridge:,.2f} 亿，临界桥 {critical:,.2f} 亿。仅调整股权桥，结果为每股价值。")
        tests.append(f"单独下调股权桥 5%，价值 {discounted:.2f}")
        crossed |= discounted < limit
    if crossed and current >= limit:
        out.issue("valuation_stability", "review", "原评级对估值参数敏感",
                  "。".join(tests) + f"。原评级要求每股价值至少 {limit:.2f}。",
                  "单项压力测试即可跨过原稿评级边界。", "核实折现依据及股权桥的可动用金额，列出条件与保留意见。", line)
    out.scope("评级稳定性", "checked" if threshold is not None else "partial",
              "独立施加 +50 基点压力。股权桥为正时另测 −5%。" +
              ("临界值按原稿下限反求。" if threshold is not None else "未确认单调性或区间内无临界值。"))


def _returns(out, price, rating, inputs, lines):
    dps = _series(inputs.get("dividends"), 0)
    exit_price = _num(inputs.get("exit_price"), 0)
    hurdle = _num(inputs.get("hurdle_rate"), 0, 10)
    claim = _num(inputs.get("claimed_irr"), -1, 10)
    if not dps or exit_price is None or not price:
        out.scope("股东回报", "missing", "需逐年每股分派、除息退出价及有效现价。")
        return

    def value(rate):
        pv = exit_price
        for dividend in reversed(dps):
            pv = (pv + dividend) / (1 + rate)
        return pv

    irr = _root(value, price, -.99, 10)
    if irr is None:
        out.scope("股东回报", "partial", "在 −99% 至 1000% 内无解，需检查分派与退出假设。")
        return
    note = f"{len(dps)} 年，按逐年年末分派和退出价 {exit_price:.2f} 反求。"
    if hurdle is not None:
        note += f"{hurdle:.2%} 门槛对应现值 {value(hurdle):.2f}。"
    out.metric("情景股东 IRR", f"{irr:.2%}", note)
    if claim is not None and abs(irr - claim) > .0005:
        out.issue("irr_mismatch", "hold", "股东回报率未能回代",
                  f"原稿 {claim:.2%}，按分派与退出价复算 {irr:.2%}。",
                  "持有期回报与现金流不符。", "核对分红时点、退出价是否除息及预测期数。", lines.get("claimed_irr"))
    if rating and hurdle is not None and irr < hurdle - .00005:
        out.issue("hurdle_gap", "review", "情景回报低于原稿门槛",
                  f"原稿「{rating}」，{len(dps)} 年股东 IRR 为 {irr:.2%}，对照门槛 {hurdle:.2%}。",
                  "基准估值有折价仍可能达不到个人回报要求。", "分别解释研究评级与个人门槛，保留两者分歧。",
                  lines.get("hurdle_rate"))
    out.scope("股东回报", "checked" if hurdle is not None else "partial",
              "按分派与退出价复核，未验证分派能力。" if hurdle is not None else "未提供可比较的个人门槛。")


def _shock(out, model, inputs, lines):
    shock = _obj(inputs.get("shock"))
    year = shock.get("year_index")
    scope = shock.get("scope")
    cuts = _series(shock.get("cuts"), 0)
    claim = _series(shock.get("claimed_range"))
    if not (model and type(year) is int and 1 <= year <= len(model.flows)
            and scope in ("single", "persistent") and len(cuts) == 2 and max(cuts) <= 1):
        out.scope("现金流下调", "missing", "未识别可复算的冲击年份、作用期或比例。")
        return
    if min(model.flows[year - 1:]) < 0:
        out.scope("现金流下调", "partial", "含负现金流，需先明确‘下调’的方向。")
        return
    results = {}
    start = f"第 {year} 年"
    for kind, label in (("single", "仅当年"), ("persistent", "持续至终值")):
        values = [model.price(model.rate, start=year-1, cut=c, persistent=kind == "persistent") for c in cuts]
        results[kind] = min(values), max(values)
        out.metric(f"现金流下调 · {label}", f"{min(values):.2f}–{max(values):.2f}",
                   f"由{start}开始，下调 {min(cuts):.2%}–{max(cuts):.2%}，每股价值。")
    if len(claim) != 2 or claim[0] > claim[1]:
        out.scope("现金流下调", "partial", "完成两种冲击试算，缺原稿声称区间。")
        return
    # 正文明示“约”时给 2% 近似容差，结构化每股数值允许一分舍入。
    tolerance = .02 if lines.get("approximate") else 0
    if any(abs(v - c) > max(.01, tolerance * abs(c)) for v, c in zip(results[scope], claim)):
        a, b = results["single"]
        u, v = results["persistent"]
        stated = "仅当年" if scope == "single" else "持续至终值"
        out.issue("shock_mismatch", "hold", "现金流下调与估值区间不符",
                  f"原稿 {claim[0]:.2f}–{claim[1]:.2f}，按{stated}口径未复现。"
                  f"从{start}起，单年冲击得 {a:.2f}–{b:.2f}，持续含终值得 {u:.2f}–{v:.2f}。",
                  "一次性资金占用与长期盈利受损的价值影响不同。",
                  "明确冲击年份、恢复路径及终值是否同步变化，重新计算区间。", lines.get("shock"))
    out.scope("现金流下调", "checked", "单年冲击固定终值，持续冲击含终值。其余参数固定。")


def has_base_inputs(raw: dict) -> bool:
    """至少可独立构造一套基准计算。仅有声称值不算估值输入。"""
    case = _obj(_obj(raw.get("scenarios")).get("base"))
    if _num(case.get("dcf_weight")) == 0:
        return all(_num(case.get(k), 1e-10) is not None for k in ("eps", "pe"))
    return _model(case, raw.get("shares")) is not None


def review_quant(raw: dict, text: str) -> dict:
    """交叉检查 review_inputs 与旧稿中文声明，缺失项保留未知。"""
    raw = _obj(raw)
    out = _Report()
    price = _num(raw.get("price"), 1e-10)
    rating = raw.get("rating") if raw.get("rating") in ("增持", "买入") else ""
    inputs, lines = _legacy(text if isinstance(text, str) else "", rating)
    _combine(out, inputs, lines, _obj(raw.get("review_inputs")))
    scenarios = _obj(raw.get("scenarios"))
    base = None
    checked = []
    for key, label in (("bear", "悲观"), ("base", "基准"), ("bull", "乐观")):
        case = _obj(scenarios.get(key))
        model = _model(case, raw.get("shares"))
        if model is None:
            continue
        if key == "base":
            base = model
        result = model.price(model.rate)
        checked.append(f"{label} {result:.2f}")
        claims = [case.get("value")]
        if key == "base":
            claims.append(raw.get("base_value"))
        for claim in claims:
            n = _num(claim)
            if n is not None and not math.isclose(result, n, rel_tol=.0001, abs_tol=.01):
                out.issue("dcf_mismatch_" + key, "hold", label + "估值未能复现",
                          f"原稿 {n:.2f}，由末期现金流逐年折回 {result:.2f}。",
                          "每股价值与原始参数不符。", "核对股数、股权桥、终值、现金流与方法权重。")
                break
    if checked:
        out.metric("独立折现复算", " · ".join(checked), "每股原币，混合模型按原权重保留 EPS × PE。")
    out.scope("DCF 复算", "checked" if len(checked) == 3 else "partial" if checked else "missing",
              f"复算 {len(checked)}/3 个含 DCF 的情景。纯倍数、其他方法及缺输入的情景未覆盖。")
    rate_label = "WACC" if isinstance(raw.get("method"), str) and "FCFF" in raw["method"] else "折现率"
    _stability(out, base, price, rating, inputs, lines, rate_label)
    _returns(out, price, rating, inputs, lines)
    _shock(out, base, inputs, lines)
    return dict(findings=out.findings, metrics=out.metrics, coverage=out.coverage)
