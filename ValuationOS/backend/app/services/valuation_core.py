# -*- coding: utf-8 -*-
"""共享可复算估值内核（纯标准库、无网络、无文件读写、不读环境变量）。

适配自洛格价值录 luoge-value v1.0 的四种离线模型与反求/分档语义：
- eps：EPS×退出 PE（含统一增长反求、退出 PE 反求、3×3 网格）
- bank：BV–ROE×退出 PB（含统一 ROE 反求、退出 PB 反求、3×3 网格）
- equity：逐年每股分派 + 期末价（股东 IRR、门槛价 8%/10%/12%、0%/10%/20%/30% 分档）
- fcff：企业自由现金流 + 股权桥（永续或有限期残值、反求永续首年现金流/残值、WACC×g 网格）

所有比率为小数，分派与价格采用同一报价币种。非法输入一律抛出 ValueError。
本模块是纯函数库：不参与研究审计闸门，也不发起任何外部调用。
"""
from __future__ import annotations

import json
import math

__all__ = [
    "prices", "equity", "eps_or_bank", "eps", "bank", "fcff", "enterprise",
    "calc", "sample", "render", "fmt", "unique", "pv", "solve", "golden_check",
    "pb_roe_value", "implied_roe", "implied_growth",
]


# ---------------------------------------------------------------------------
# 输入校验
# ---------------------------------------------------------------------------
def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _num(v, label="数值"):
    _require(type(v) in (float, int) and math.isfinite(v),
             f"{label} 必须为有限数值，百分率用小数")
    return v


def _field(d, k, lo=None, hi=None):
    _require(k in d, f"缺少字段 {k}")
    v = _num(d[k], k)
    _require((lo is None or v >= lo) and (hi is None or v <= hi),
             f"{k} 超出范围 [{lo}, {hi}]")
    return v


def _positive(d, k):
    v = _field(d, k)
    _require(v > 0, f"{k} 必须大于零")
    return v


def _vector(d, k, n=None, lo=None, hi=None):
    _require(k in d, f"缺少字段 {k}")
    raw = d[k]
    if n is not None and not isinstance(raw, list):
        raw = [raw] * n
    _require(isinstance(raw, list) and 1 <= len(raw) <= 60
             and (n is None or n == len(raw)),
             f"{k} 必须按期给值，长度 1–60，和年数一致")
    return [_field({k: v}, k, lo, hi) for v in raw]


def _only(d, keys):
    _require(isinstance(d, dict), "情景须为字段对象")
    unknown = set(d) - set(keys.split())
    _require(not unknown, f"未知字段 {sorted(unknown)}，请核实模型")


def pv(flows, r):
    """年末现金流按折现率 r 的现值合计（t=1..N）。"""
    return math.fsum(v / (1 + r) ** t for t, v in enumerate(flows, 1))


def solve(fn, lo, hi):
    """连续单调函数在区间内的零点。无解时不截断伪造结果，返回 None。"""
    a, b = fn(lo), fn(hi)
    if a == 0:
        return lo
    if b == 0:
        return hi
    if (a > 0) == (b > 0):
        return None
    for _ in range(90):
        mid = (lo + hi) / 2
        if (fn(mid) > 0) == (a > 0):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------------------------------------------------------------------------
# 分档价与股权分派模型
# ---------------------------------------------------------------------------
def prices(value: float, price: float) -> dict:
    """安全边际、到价值空间与 0%/10%/20%/30% 观察价。

    价值<=0 时不给负目标价或分档价：margin/upside 为 None，bands 为空，附 warning。
    """
    v = _num(value, "value")
    p = _num(price, "price")
    _require(p > 0, "price 必须大于零")
    if v <= 0:
        return dict(value=v, margin=None, upside=None, bands={},
                    warning="股权估值非正，请复核融资和清偿顺位")
    return dict(value=v, margin=1 - p / v, upside=v / p - 1,
                bands={str(i) + "%": v * (1 - i / 100) for i in (0, 10, 20, 30)})


def equity(price: float, rate: float, dividends, exit_price: float) -> dict:
    """逐年每股分派 + 期末价模型（等距完整年度、年末分派）。

    返回股东 IRR（解 V(r)=P）、8%/10%/12% 门槛价、各档观察价、分派/终值现值与占比。
    无根时 irr=None 并附 irr_note；价值<=0 时不输出安全边际与分档价。
    """
    p = _num(price, "price")
    _require(p > 0, "price 必须大于零")
    r = _field({"rate": rate}, "rate", 0, 1)
    _require(isinstance(dividends, (list, tuple)), "dividends 必须为列表")
    div = [_num(x, "dividends") for x in dividends]
    _require(1 <= len(div) <= 60, "dividends 长度 1–60")
    end = _num(exit_price, "exit_price")
    _require(end >= 0 and all(x >= 0 for x in div), "股权分派和期末价格不可为负")
    n = len(div)

    def val(rate_):
        return pv(div, rate_) + end / (1 + rate_) ** n

    v = val(r)
    irr = solve(lambda x: val(x) - p, -.999, 100) if v else None
    result = prices(v, p)
    result.update(dividends=div, distributions=sum(div), pv_div=pv(div, r), rate=r,
                  exit_price=end, pv_exit=end / (1 + r) ** n, irr=irr,
                  terminal_weight=(end / (1 + r) ** n / v if v else None),
                  required_exit=(p - pv(div, r)) * (1 + r) ** n,
                  hurdle_values={f"{i}%": val(i / 100) for i in (8, 10, 12)})
    if irr is None:
        result["irr_note"] = "无根或超出搜索区间，不解释为 0%"
    return result


# ---------------------------------------------------------------------------
# EPS×PE 与 BV–ROE×PB 模型（含反求与 3×3 网格）
# ---------------------------------------------------------------------------
def eps_or_bank(price: float, data: dict, bank: bool) -> dict:
    """eps（bank=False）与 bank（bank=True）的共用实现。

    eps：逐年 EPS 按 growth 增长，D_t=E_t×payout_t，P_N=E_N×PE。
    bank：逐年 Earn_t=B_{t-1}×ROE_t，B_t=B_{t-1}+Earn_t×(1−payout_t)，
          D_t=Earn_t×payout_t，P_N=B_N×PB。
    统一反求的 rate 变量为 growth（区间 [-0.999, 3]）或 roe（区间 [0, 3]）；
    3×3 网格：行=各年该变量同加 -2/+0/+2 百分点，列=退出倍数 ×0.8/1.0/1.2。
    """
    p = _num(price, "price")
    _require(p > 0, "price 必须大于零")
    r = _field(data, "rate", 0, 1)
    _require("years" in data, "缺少字段 years")
    n = data["years"]
    _require(type(n) is int and 1 <= n <= 60, "years 应为 1–60 的整数")
    _only(data, "rate years payout " + ("bvps roe pb" if bank else "eps growth pe"))
    start = _positive(data, "bvps" if bank else "eps")
    pays = _vector(data, "payout", n, 0, 1)
    rates = _vector(data, "roe" if bank else "growth", n, 0 if bank else -0.999, 3)
    mult = _positive(data, "pb" if bank else "pe")

    def simulate(gs):
        x, div, values = start, [], []
        for g, pay in zip(gs, pays):
            if bank:
                earn = x * g
                x += earn * (1 - pay)
            else:
                x *= 1 + g
                earn = x
            div.append(earn * pay)
            values.append(x)
        return div, values

    def value(gs, m):
        ds, seq = simulate(gs)
        return pv(ds, r) + seq[-1] * m / (1 + r) ** n

    div, path = simulate(rates)
    out = equity(p, r, div, path[-1] * mult)
    out["bvps_path" if bank else "eps_path"] = path
    key = "roe" if bank else "growth"
    out["required_" + key] = solve(lambda x: value([x] * n, mult) - p,
                                   0 if bank else -0.999, 3)
    out["required_" + ("pb" if bank else "pe")] = out["required_exit"] / path[-1]
    out["grid_axes"] = "行是各年 " + key + " 同加百分点，列是退出倍数乘以系数，格内为今天价值"
    grid = {}
    for b in (-2, 0, 2):
        gs = [x + b / 100 for x in rates]
        grid[f"{b:+d}pp"] = {
            f"{m:.1f}x": value(gs, mult * m)
            if min(gs) >= (0 if bank else -0.999) else None
            for m in (.8, 1., 1.2)
        }
    out["grid"] = grid
    return out


def eps(price: float, data: dict) -> dict:
    """EPS×退出 PE 模型（eps_or_bank 的等价入口）。"""
    return eps_or_bank(price, data, False)


def bank(price: float, data: dict) -> dict:
    """BV–ROE×退出 PB 模型（eps_or_bank 的等价入口）。"""
    return eps_or_bank(price, data, True)


# ---------------------------------------------------------------------------
# FCFF 企业自由现金流 + 股权桥
# ---------------------------------------------------------------------------
def enterprise(price: float, data: dict) -> dict:
    """FCFF 模型：显式期 flows + 终值（永续 next_flow/(WACC−g) 或有限期 residual）。

    股权价值 = (EV + bridge) / shares；bridge 为现金与投资减债务等净额（可为负）。
    反求：required_residual 或 required_next_flow（由现价反推）。
    3×3 网格：行 WACC ±1 个百分点，列永续增速 g ±0.5 个百分点（有限期残值按 ±max(1,|残值|×20%)）。
    WACC<=g 或 WACC<=0 的单元格为 None。
    """
    p = _num(price, "price")
    _require(p > 0, "price 必须大于零")
    _only(data, "wacc flows bridge shares residual next_flow terminal_growth")
    w = _field(data, "wacc", .000001, 1)
    sh, bridge = _positive(data, "shares"), _field(data, "bridge")
    flows = _vector(data, "flows")
    n = len(flows)
    finite = "residual" in data
    if finite:
        _require("next_flow" not in data and "terminal_growth" not in data,
                 "有限期残值与永续模型互斥")
        term = _field(data, "residual")
    else:
        _require("next_flow" in data and "terminal_growth" in data,
                 "永续模型需要 next_flow 与 terminal_growth")
        g = _field(data, "terminal_growth", -.999, 1)
        _require(w > g, "WACC 必须大于永续增速")
        nxt = _positive(data, "next_flow")
        term = nxt / (w - g)
    ops = pv(flows, w)
    tail = term / (1 + w) ** n
    ev = ops + tail
    out = prices((ev + bridge) / sh, p)
    implied = p * sh - bridge
    out.update(pv_flows=ops, pv_terminal=tail, ev=ev, bridge=bridge, shares=sh, wacc=w,
               implied_ev=implied, terminal_weight=tail / ev if ev > 0 else None)
    required = (implied - ops) * (1 + w) ** n
    out["required_residual" if finite else "required_next_flow"] = (
        required if finite else required * (w - g))

    def gridcell(a, b):
        if a <= 0 or (not finite and a <= b):
            return None
        tv = b if finite else nxt / (a - b)
        return (pv(flows, a) + tv / (1 + a) ** n + bridge) / sh

    out["grid_axes"] = "行 WACC，列 " + ("期末残值" if finite else "永续增速") + "，格内为今天每股价值"
    cols = ([term - max(1, abs(term) * .2), term, term + max(1, abs(term) * .2)]
            if finite else [g - .005, g, g + .005])
    out["grid"] = {f"{a:.3%}": {(f"{b:.6g}" if finite else f"{b:.3%}"): gridcell(a, b)
                                 for b in cols} for a in [w - .01, w, w + .01]}
    return out


def fcff(price: float, data: dict) -> dict:
    """FCFF 模型（enterprise 的等价入口）。"""
    return enterprise(price, data)


# ---------------------------------------------------------------------------
# 稳态 PB–ROE 辅助（银行/资本约束）
# ---------------------------------------------------------------------------
def pb_roe_value(roe: float, ke: float, g: float, bps: float) -> float:
    """稳态 PB–ROE：PB=(ROE−g)/(Ke−g)，每股价值=BPS×PB；要求 Ke>g 且 ROE>g。"""
    roe = _num(roe, "roe")
    ke = _num(ke, "ke")
    g = _num(g, "g")
    bps = _num(bps, "bps")
    _require(0 <= roe <= 3, "roe 超出范围 [0, 3]")
    _require(0 < ke <= 1, "ke 超出范围 (0, 1]")
    _require(-0.999 <= g < 1, "g 超出范围 [-0.999, 1)")
    _require(bps > 0, "bps 必须大于零")
    _require(ke > g, "不适用：要求回报必须大于永续增长（Ke > g）")
    _require(roe > g, "不适用：可持续 ROE 必须大于永续增长（ROE > g）")
    return bps * (roe - g) / (ke - g)


def implied_roe(pb: float, ke: float, g: float) -> float:
    """稳态 PB–ROE 反求隐含 ROE：ROE=g+PB×(Ke−g)，要求 Ke>g。"""
    pb = _num(pb, "pb")
    ke = _num(ke, "ke")
    g = _num(g, "g")
    _require(pb > 0, "pb 必须大于零")
    _require(0 < ke <= 1, "ke 超出范围 (0, 1]")
    _require(-0.999 <= g < 1, "g 超出范围 [-0.999, 1)")
    _require(ke > g, "不适用：要求回报必须大于永续增长（Ke > g）")
    return g + pb * (ke - g)


def implied_growth(pb: float, roe: float, ke: float) -> float:
    """稳态 PB–ROE 反求隐含 g：g=(ROE−PB×Ke)/(1−PB)，要求 PB≠1 且结果 g<Ke。"""
    pb = _num(pb, "pb")
    roe = _num(roe, "roe")
    ke = _num(ke, "ke")
    _require(pb > 0, "pb 必须大于零")
    _require(0 <= roe <= 3, "roe 超出范围 [0, 3]")
    _require(0 < ke <= 1, "ke 超出范围 (0, 1]")
    _require(pb != 1, "pb 等于 1 时无法反求 g（分母为 0）")
    g = (roe - pb * ke) / (1 - pb)
    _require(g > -1, "反求 g 超出有效范围（须大于 −100%）")
    _require(g < ke, "反求 g 不满足稳态条件 g < Ke，输入与稳态 PB–ROE 不自洽")
    return g


# ---------------------------------------------------------------------------
# 场景封装（与 luoge.py 的 calc/sample/render/unique 语义一致）
# ---------------------------------------------------------------------------
def calc(data: dict) -> dict:
    """按 {model, price, scenarios, name, currency} 计算 1–30 个情景。"""
    _require(isinstance(data, dict), "输入须为估值对象")
    _only(data, "model price scenarios name currency")
    model = data.get("model")
    _require(model in ("eps", "bank", "equity", "fcff"), "模型限 eps、bank、equity、fcff")
    p = _positive(data, "price")
    sc = data.get("scenarios")
    _require(isinstance(sc, dict) and 1 <= len(sc) <= 30, "需要 1–30 个情景")
    for key in ("currency", "name"):
        v = data.get(key)
        _require(isinstance(v, str) and v.strip(), f"缺少 {key}")
    res = {key: data[key] for key in ("name", "currency", "model", "price")}
    res["results"] = {}
    for label, d in sc.items():
        _require(isinstance(d, dict), "情景须为字段对象")
        try:
            if model == "equity":
                _only(d, "dividends exit_price rate")
                out = equity(p, _field(d, "rate", 0, 1),
                             _vector(d, "dividends", lo=0), _field(d, "exit_price", 0))
            elif model == "fcff":
                out = enterprise(p, d)
            else:
                out = eps_or_bank(p, d, model == "bank")
            json.dumps(out, allow_nan=False)
            res["results"][label] = out
        except (KeyError, ValueError, ArithmeticError, TypeError) as err:
            raise ValueError(f"{label} 输入有误或字段缺失 {err}") from err
    return res


def sample() -> list:
    """四组虚构示例输入（回归算例，非实时行情）。"""
    def eps_(g, pe, start=5.8):
        return dict(eps=start, growth=g, pe=pe, years=5, payout=.7, rate=.10)

    return [
        dict(name="美的·历史讨论的假设，非行情", currency="CNY", price=95, model="eps",
             scenarios={"压力": eps_(0, 11), "基准": eps_(.06, 14), "乐观": eps_(.09, 17),
                        "盈利敏感性": eps_(.06, 14, 6.36)}),
        dict(name="虚构银行", currency="HKD", price=10, model="bank",
             scenarios={"示例": dict(bvps=12, roe=.12, payout=.4, pb=.9, rate=.11, years=5)}),
        dict(name="虚构科技企业·百万美元和百万股", currency="USD", price=30, model="fcff",
             scenarios={"示例": dict(flows=[-10, 12, 18, 24, 31], next_flow=32,
                                    terminal_growth=.025, wacc=.10, bridge=-20, shares=10)}),
        dict(name="虚构每份分派", currency="CNY", price=10, model="equity",
             scenarios={"示例": dict(dividends=[.6, .7, .8], rate=.1, exit_price=11)})]


def fmt(v, pct=False):
    return "—" if v is None else (f"{v:.2%}" if pct else f"{v:.2f}")


def render(res: dict) -> str:
    """把 calc 的单个结果渲染为 Markdown 文本。"""
    f = res["model"] == "fcff"
    lines = [f"### {res['name']} · {res['currency']} · 对照价 {res['price']}", "",
             "|情景|今天价值|安全边际|到价值空间|期末价|分派合计|股东 IRR|终值权重|",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, o in res["results"].items():
        keys = ["value", "margin", "upside", "exit_price", "distributions", "irr", "terminal_weight"]
        lines.append("|" + k + "|" + "|".join(
            fmt(o.get(a), a in ("margin", "upside", "irr", "terminal_weight"))
            for a in keys) + "|")
    if f:
        lines.extend(["", "FCFF 只给企业与股权现值。终值权重按 EV，金额与股数沿用输入单位。"])
    for k, o in res["results"].items():
        lines += ["", f"**{k}**", ""]
        if f:
            lines += [f"- 显式期现值 {fmt(o['pv_flows'])}，终值现值 {fmt(o['pv_terminal'])}，"
                      f"EV {fmt(o['ev'])}，桥接净额 {fmt(o['bridge'])}，隐含 EV {fmt(o['implied_ev'])}"]
        else:
            lines += [f"- 分派现值 {fmt(o['pv_div'])}，退出价现值 {fmt(o['pv_exit'])}，"
                      f"目标回报 {fmt(o['rate'], True)}",
                      "- 目标回报与对应价格　" + "　".join(
                          f"{a} → {fmt(b)}" for a, b in o["hurdle_values"].items())]
        names = {"exit": "期末股价", "growth": "统一 EPS 年增长率", "roe": "统一 ROE",
                 "pe": "退出 PE", "pb": "退出 PB", "next_flow": "永续首年 FCFF",
                 "residual": "期末残值"}
        for key, title in names.items():
            if "required_" + key in o:
                val = o["required_" + key]
                lines.append(f"- 单独反求{title}　" + (
                    fmt(val, key in ("growth", "roe")) if val is not None else "给定范围内无解"))
        if o["bands"]:
            lines += ["- 折价与对应价格　" + "　".join(
                f"{a} → {fmt(b)}" for a, b in o["bands"].items())]
        for key in ("warning", "irr_note"):
            if key in o:
                lines += ["- " + o[key]]
        if "grid" in o:
            grid = o["grid"]
            lines += ["", o["grid_axes"], "", "|行 / 列|" + "|".join(next(iter(grid.values()))) + "|",
                      "|---|---:|---:|---:|"]
            lines.extend("|" + row + "|" + "|".join(fmt(x) for x in vals.values()) + "|"
                         for row, vals in grid.items())
    return "\n".join(lines)


def unique(pairs):
    """JSON object_pairs_hook：拒绝重复字段。"""
    obj = {}
    for key, val in pairs:
        _require(key not in obj, f"JSON 字段重复 {key}")
        obj[key] = val
    return obj


# ---------------------------------------------------------------------------
# 离线黄金自检（纯计算，不读文件、不联网）
# ---------------------------------------------------------------------------
def golden_check() -> str:
    """移植 luoge.py check() 的离线黄金用例：基准数值、回代、非法输入拒绝。"""
    def near(a, b, eps=1e-7):
        _require(math.isclose(a, b, abs_tol=eps), f"复算差异 {a} / {b}")

    def reject(data):
        try:
            calc(data)
        except (ValueError, KeyError):
            return
        raise ValueError("无效输入未被拒绝")

    a, b, c, d = sample()
    x = calc(a)["results"]["基准"]
    for key, v in {"value": 85.66168351, "exit_price": 108.6639169, "irr": .07538641,
                   "margin": -.10901393, "required_growth": .08426142}.items():
        near(x[key], v)
    near(x["pv_exit"] + x["pv_div"], x["value"])
    near(x["grid"]["+0pp"]["1.0x"], x["value"])
    near(x["bands"]["20%"], x["value"] * .8)
    near(calc(b)["results"]["示例"]["bvps_path"][-1], 12 * (1 + .12 * .6) ** 5)
    near(calc(c)["results"]["示例"]["value"],
         (-10 / 1.1 + 12 / 1.1 ** 2 + 18 / 1.1 ** 3 + 24 / 1.1 ** 4
          + (31 + 32 / .075) / 1.1 ** 5 - 20) / 10)
    near(calc(d)["results"]["示例"]["value"], .6 / 1.1 + .7 / 1.21 + 11.8 / 1.331)
    finite = dict(c, scenarios={"矿山": dict(flows=[10, 11], residual=0, wacc=.1,
                                            bridge=-4, shares=2)})
    near(calc(finite)["results"]["矿山"]["value"], (10 / 1.1 + 11 / 1.21 - 4) / 2)
    e = a["scenarios"]["基准"]
    for adj in ({"growth": [.2]}, {"pe": -1}, {"years": 0}, {"payout": 70},
                {"growth": float("nan")}, {"foo": 1}):
        reject(dict(a, scenarios={"错": dict(e, **adj)}))
    reject(dict(a, price=0))
    for adj in ({"wacc": .025}, {"residual": 10}, {"shares": 0}):
        reject(dict(c, scenarios={"错": dict(c["scenarios"]["示例"], **adj)}))
    for obj in (a, b, c, d, finite):
        items = calc(obj)["results"]
        for k, o in items.items():
            if "irr" in o:
                near(pv(o["dividends"], o["irr"])
                     + o["exit_price"] / (1 + o["irr"]) ** len(o["dividends"]), obj["price"])
            hit = calc(dict(obj, price=o["value"]))["results"][k]
            near(hit["margin"], 0)
            if "required_next_flow" in hit:
                near(hit["required_next_flow"], obj["scenarios"][k]["next_flow"])
            if "required_roe" in hit:
                near(hit["required_roe"], obj["scenarios"][k]["roe"])
    return "通过：四种模型、有限期残值、反求、现值回代、非法输入。离线自检未发起任何外部调用。"
