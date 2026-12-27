# -*- coding: utf-8 -*-
"""银行三锚估值（纯计算：无状态、不写库、不触网、不调 LLM）。

三锚并列（**不自动加权、不做综合分**）：
- PB–ROE：合理 PB=(ROE−g)/(Ke−g)，每股价值=合理 PB×BPS（Ke>g 且 ROE>g 才适用）；
- RI（剩余收益）：5 年显式 ROE×BV 路径 + 退出 PB=1.0（终值超额=0），
  价值 = BPS + Σ(ROE×BV_{t−1} − Ke×BV_{t−1})/(1+Ke)^t；返回逐年 BV/RI/现值中间量；
- DDM（两阶段）：D_t=EPS_t×支付率，EPS 按 g 增长，终值 D_{N+1}/(Ke−g)；
- pe_crosscheck：正常化 EPS × 合理 PE（默认 PE=支付率/(Ke−g)，Gordon），仅辅助；
- reverse：现价隐含 ROE（g+PB_obs×(Ke−g)）、隐含 g、隐含退出 PB/PE；
- bands：主锚价值>0 时 0/10/20/30% 观察价与安全边际；
- sensitivity_grid：ROE × Ke 3×3（PB–ROE 每股价值，不可用格标 null+原因）；
- scenarios：悲观/基准/乐观三情景（默认在基准上 ROE±2pp、g±0.5pp、Ke∓0.5pp，可覆盖）。

默认假设（D9）：Ke=10%、g=3%；可持续 ROE 预填最新年报 ROE（报告值 → 需可持续化）；
支付率 = 最新完整年度 DPS/年报 EPS，缺失 → 30% 并标注；三情景/默认值均标注来源。
比率为小数（0.12=12%）；价值/价格为每股、报价币种；公式版本 ``bank-valuation-v1``。
核函数复用 ``app.services.valuation_core``（pb_roe_value / implied_roe / implied_growth /
prices / bank / eps），不修改其语义。
"""
from __future__ import annotations

import math

from .. import valuation_core as vc

FORMULA_VERSION = "bank-valuation-v1"

DEFAULT_KE = 0.10
DEFAULT_G = 0.03
DEFAULT_PAYOUT = 0.30
DEFAULT_YEARS = 5
KE_REF_RANGE = (0.095, 0.115)

KE_BOUNDS = (0.01, 0.50)
G_BOUNDS = (-0.20, 0.20)
ROE_BOUNDS = (0.0, 1.0)
PAYOUT_BOUNDS = (0.0, 1.0)
EPS_BOUNDS = (-1e4, 1e4)
BPS_BOUNDS = (0.0, 1e5)
PRICE_BOUNDS = (0.0, 1e7)
FAIR_PE_BOUNDS = (0.0, 200.0)
YEARS_BOUNDS = (1, 20)
PB_BOUNDS = (0.0, 100.0)

ROE_GRID_STEP = 0.02   # ROE 轴 ±2 个百分点
KE_GRID_STEP = 0.01    # Ke 轴 ±1 个百分点

SCENARIO_ORDER = ("conservative", "base", "optimistic")
SCENARIO_LABELS = {"conservative": "悲观", "base": "基准", "optimistic": "乐观"}
# 默认情景相对基准的偏移（可被 scenarios 覆盖）；百分点按小数
SCENARIO_DELTAS = {
    "conservative": {"roe": -0.02, "ke": +0.005, "g": -0.005},
    "optimistic": {"roe": +0.02, "ke": -0.005, "g": +0.005},
}
SCENARIO_KEYS = ("roe", "ke", "g", "payout")
ASSUMPTION_KEYS = ("roe", "ke", "g", "payout", "bps", "eps", "dps", "price",
                   "years", "fair_pe", "norm_eps", "pb")

DISCLAIMER = "仅供研究，不构成买卖指令；三锚并列不自动加权，不构成综合评分或评级。"


class ValuationInputError(ValueError):
    """假设输入非法（API 层映射为 422）。"""


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _finite(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _check_range(name: str, v: float | None, lo: float, hi: float,
                 label: str, *, lo_open: bool = False) -> float | None:
    if v is None:
        return None
    f = _finite(v)
    if f is None:
        raise ValuationInputError(f"{name} 必须为有限数值（比率用小数，如 0.12=12%）")
    ok_lo = (f > lo) if lo_open else (f >= lo)
    if not (ok_lo and f <= hi):
        left = "(" if lo_open else "["
        raise ValuationInputError(f"{label} 超出合理范围 {left}{lo:g}, {hi:g}]")
    return f


def _pct_text(x: float) -> str:
    return f"{x * 100:.1f}%"


def _price_metrics(value: float | None, price: float | None) -> dict:
    """安全边际 / 到价值空间 / 0–30% 观察价；value<=0 或价格缺失 → 全 None（不造负价）。"""
    if value is None or value <= 0 or price is None or price <= 0:
        return {"margin": None, "upside": None, "watch_prices": None}
    p = vc.prices(value, price)
    if p.get("margin") is None:
        return {"margin": None, "upside": None, "watch_prices": None,
                "warning": p.get("warning")}
    return {"margin": p["margin"], "upside": p["upside"], "watch_prices": p["bands"]}


def _not_applicable(model: str, reason: str, **extra) -> dict:
    return {"model": model, "applicable": False, "reason": reason, "value": None,
            "margin": None, "upside": None, "watch_prices": None, **extra}


# ---------------------------------------------------------------------------
# 默认假设与输入校验
# ---------------------------------------------------------------------------
def build_assumptions(facts: dict | None, overrides: dict | None = None) -> tuple[dict, list[str]]:
    """合并默认假设（来自 facts，D9 口径）与用户覆盖；返回 (assumptions, missing)。

    assumptions[k] = {"value": float|None, "label": str, "source": "fact_default|default|input"}
    """
    facts = facts or {}
    defaults: dict[str, dict] = {}

    roe = _finite(facts.get("roe"))
    defaults["roe"] = {
        "value": roe,
        "label": (facts.get("roe_basis") or "最新年报 ROE（报告值，需可持续化）") if roe is not None
        else "缺少最新年报 ROE：请手动输入可持续 ROE",
        "source": "fact_default" if roe is not None else "missing",
    }
    defaults["ke"] = {"value": DEFAULT_KE,
                      "label": f"默认假设（参考区间 {KE_REF_RANGE[0]*100:.1f}–{KE_REF_RANGE[1]*100:.1f}%）",
                      "source": "default"}
    defaults["g"] = {"value": DEFAULT_G, "label": "默认假设", "source": "default"}

    payout = _finite(facts.get("payout_ratio"))
    if payout is not None and 0 <= payout <= 1:
        defaults["payout"] = {"value": payout,
                              "label": "最新完整年度 DPS ÷ 年报 EPS（报告值）",
                              "source": "fact_default"}
    else:
        defaults["payout"] = {"value": DEFAULT_PAYOUT,
                              "label": "缺少年度分红，默认 30%",
                              "source": "default"}

    bps = _finite(facts.get("bps"))
    defaults["bps"] = {
        "value": bps,
        "label": (f"报告期 BPS（{facts.get('report_period') or '—'}）" if bps is not None
                  else "缺少 BPS"),
        "source": "fact_default" if bps is not None else "missing",
    }
    eps = _finite(facts.get("eps_annual"))
    defaults["eps"] = {
        "value": eps,
        "label": (f"最新年报 EPS（{facts.get('annual_report_period') or '—'}）"
                  if eps is not None else "缺少年报 EPS"),
        "source": "fact_default" if eps is not None else "missing",
    }
    dps = _finite(facts.get("dps"))
    defaults["dps"] = {
        "value": dps,
        "label": ("最新完整年度 DPS（报价币种）" if dps is not None else "缺少年度 DPS"),
        "source": "fact_default" if dps is not None else "missing",
    }
    price = _finite(facts.get("price"))
    defaults["price"] = {
        "value": price,
        "label": (f"现价（{facts.get('price_date') or '—'}，{facts.get('currency') or '—'}）"
                  if price is not None else "缺少现价（行情尚未刷新）"),
        "source": "fact_default" if price is not None else "missing",
    }
    defaults["years"] = {"value": DEFAULT_YEARS, "label": "默认显式期 5 年", "source": "default"}
    defaults["fair_pe"] = {"value": None, "label": "默认由 支付率/(Ke−g) 计算", "source": "default"}
    defaults["norm_eps"] = {"value": eps, "label": "默认取年报 EPS（可改）",
                            "source": "fact_default" if eps is not None else "missing"}
    defaults["pb"] = {"value": _finite(facts.get("pb")),
                      "label": ("行情 PB（" + str(facts.get("pb_kind") or "vendor") + "）"
                                if _finite(facts.get("pb")) is not None else "缺少 PB"),
                      "source": "fact_default" if _finite(facts.get("pb")) is not None else "missing"}

    overrides = overrides or {}
    unknown = set(overrides) - set(ASSUMPTION_KEYS)
    if unknown:
        raise ValuationInputError(f"未知假设字段 {sorted(unknown)}")

    out = {k: dict(v) for k, v in defaults.items()}
    for key in ASSUMPTION_KEYS:
        raw = overrides.get(key)
        if raw is None:
            continue
        if key == "years":
            if isinstance(raw, bool):
                raise ValuationInputError("years 须为整数")
            try:
                f = float(raw)
            except (TypeError, ValueError):
                raise ValuationInputError("years 须为整数") from None
            if not math.isfinite(f) or f != int(f):
                raise ValuationInputError("years 须为整数")
            iv = int(f)
            if not (YEARS_BOUNDS[0] <= iv <= YEARS_BOUNDS[1]):
                raise ValuationInputError(f"years 超出范围 [{YEARS_BOUNDS[0]}, {YEARS_BOUNDS[1]}]")
            out["years"] = {"value": iv, "label": "用户输入", "source": "input"}
            continue
        if key == "roe":
            v = _check_range("roe", raw, ROE_BOUNDS[0], ROE_BOUNDS[1], "可持续 ROE")
        elif key == "ke":
            v = _check_range("ke", raw, KE_BOUNDS[0], KE_BOUNDS[1], "Ke（要求回报）", lo_open=True)
        elif key == "g":
            v = _check_range("g", raw, G_BOUNDS[0], G_BOUNDS[1], "永续增长 g")
        elif key == "payout":
            v = _check_range("payout", raw, PAYOUT_BOUNDS[0], PAYOUT_BOUNDS[1], "支付率")
        elif key == "bps":
            v = _check_range("bps", raw, BPS_BOUNDS[0], BPS_BOUNDS[1], "BPS", lo_open=True)
        elif key == "eps":
            v = _check_range("eps", raw, EPS_BOUNDS[0], EPS_BOUNDS[1], "EPS")
        elif key == "dps":
            v = _check_range("dps", raw, 0.0, EPS_BOUNDS[1], "DPS")
        elif key == "price":
            v = _check_range("price", raw, PRICE_BOUNDS[0], PRICE_BOUNDS[1], "现价", lo_open=True)
        elif key == "fair_pe":
            v = _check_range("fair_pe", raw, FAIR_PE_BOUNDS[0], FAIR_PE_BOUNDS[1], "合理 PE", lo_open=True)
        elif key == "norm_eps":
            v = _check_range("norm_eps", raw, EPS_BOUNDS[0], EPS_BOUNDS[1], "正常化 EPS")
        else:  # pb
            v = _check_range("pb", raw, PB_BOUNDS[0], PB_BOUNDS[1], "PB", lo_open=True)
        out[key] = {"value": v, "label": "用户输入", "source": "input"}

    # 用户改了 eps 而没单独给 norm_eps → 正常化 EPS 默认跟随（可再单独覆盖）
    if out["eps"]["source"] == "input" and out["norm_eps"]["source"] != "input":
        out["norm_eps"] = {"value": out["eps"]["value"],
                           "label": "默认跟随 EPS 假设（可单独改 norm_eps）",
                           "source": "default"}

    missing = []
    if out["bps"]["value"] is None:
        missing.append("bps")
    if out["roe"]["value"] is None:
        missing.append("roe")
    if out["eps"]["value"] is None:
        missing.append("eps")
    if out["price"]["value"] is None:
        missing.append("price")
    return out, missing


def assumption_values(assumptions: dict) -> dict:
    return {k: v["value"] for k, v in assumptions.items()}


# ---------------------------------------------------------------------------
# 三锚
# ---------------------------------------------------------------------------
def pb_roe_anchor(roe, ke, g, bps, price) -> dict:
    """PB–ROE 稳态：合理 PB=(ROE−g)/(Ke−g)，每股价值=合理 PB×BPS。"""
    model = "pb_roe"
    formula = "合理PB=(ROE−g)/(Ke−g)；每股价值=合理PB×BPS；安全边际=1−现价/价值"
    if bps is None:
        return _not_applicable(model, "缺少 BPS（每股净资产），请先刷新数据或手动输入", formula=formula)
    if roe is None:
        return _not_applicable(model, "缺少可持续 ROE，请手动输入", formula=formula)
    if ke is None or g is None:
        return _not_applicable(model, "缺少 Ke 或 g", formula=formula)
    if ke <= g:
        return _not_applicable(model, "不适用：要求回报必须大于永续增长（Ke > g）",
                               formula=formula, inputs={"roe": roe, "ke": ke, "g": g, "bps": bps})
    if roe <= g:
        return _not_applicable(model, "不适用：可持续 ROE 必须大于永续增长（ROE > g）",
                               formula=formula, inputs={"roe": roe, "ke": ke, "g": g, "bps": bps})
    try:
        value = vc.pb_roe_value(roe, ke, g, bps)
    except ValueError as exc:  # 核心校验兜底（范围/正数）
        return _not_applicable(model, str(exc), formula=formula)
    fair_pb = (roe - g) / (ke - g)
    out = {"model": model, "applicable": True, "reason": None, "formula": formula,
           "inputs": {"roe": roe, "ke": ke, "g": g, "bps": bps},
           "fair_pb": fair_pb, "value": value}
    out.update(_price_metrics(value, price))
    if out.get("margin") is None and price is None:
        out["price_note"] = "缺少现价，无法计算安全边际/观察价"
    return out


def ri_anchor(bps, roe, payout, ke, price, years: int = DEFAULT_YEARS, g=None) -> dict:
    """剩余收益模型（5 年显式 + 退出 PB=1.0 终值）：返回逐年 BV/RI/现值中间量。

    与估值卡口径一致：传入 g 且 Ke≤g 时整卡判不适用（不给出价值）。
    """
    model = "ri"
    formula = ("BV_t=BV_{t−1}+EPS_t−DPS_t；RI_t=(ROE−Ke)×BV_{t−1}；"
               "价值=BPS+Σ RI_t/(1+Ke)^t（终值超额=0，退出 PB=1.0）")
    if bps is None:
        return _not_applicable(model, "缺少 BPS（每股净资产），请先刷新数据或手动输入", formula=formula)
    if roe is None:
        return _not_applicable(model, "缺少可持续 ROE，请手动输入", formula=formula)
    if payout is None:
        return _not_applicable(model, "缺少支付率", formula=formula)
    if ke is None:
        return _not_applicable(model, "缺少 Ke", formula=formula)
    if g is not None and ke <= g:
        return _not_applicable(model, "不适用：要求回报必须大于永续增长（Ke > g）", formula=formula)
    if payout < 0 or payout > 1:
        return _not_applicable(model, "支付率超出 [0, 1]", formula=formula)
    n = int(years)
    bv = bps
    schedule = []
    pv_ri_total = 0.0
    for t in range(1, n + 1):
        bv_start = bv
        earn = bv_start * roe
        dps = earn * payout
        bv_end = bv_start + earn - dps
        ri = earn - ke * bv_start
        disc = (1.0 + ke) ** t
        pv_ri = ri / disc
        pv_ri_total += pv_ri
        schedule.append({
            "year": t, "bv_start": bv_start, "eps": earn, "dps": dps,
            "bv_end": bv_end, "ri": ri, "discount": disc, "pv_ri": pv_ri,
        })
        bv = bv_end
    value = bps + pv_ri_total
    terminal_bv = schedule[-1]["bv_end"]
    out = {"model": model, "applicable": True, "reason": None, "formula": formula,
           "inputs": {"bps": bps, "roe": roe, "payout": payout, "ke": ke, "years": n,
                      "exit_pb": 1.0},
           "value": value, "bps": bps, "pv_ri_total": pv_ri_total,
           "terminal_bv": terminal_bv,
           "terminal_bv_pv": terminal_bv / (1.0 + ke) ** n,
           "terminal_weight": (terminal_bv / (1.0 + ke) ** n) / value if value > 0 else None,
           "schedule": schedule}
    out.update(_price_metrics(value, price))
    if out.get("margin") is None and price is None:
        out["price_note"] = "缺少现价，无法计算安全边际/观察价"
    return out


def ddm_anchor(eps, payout, ke, g, price, years: int = DEFAULT_YEARS) -> dict:
    """两阶段 DDM：D_t=EPS_t×支付率，EPS 按 g 增长，终值 D_{N+1}/(Ke−g)。"""
    model = "ddm"
    formula = ("EPS_t=EPS_0×(1+g)^t；D_t=EPS_t×支付率；"
               "价值=Σ D_t/(1+Ke)^t + [D_{N+1}/(Ke−g)]/(1+Ke)^N")
    if eps is None:
        return _not_applicable(model, "缺少年报 EPS，请手动输入", formula=formula)
    if eps <= 0:
        return _not_applicable(model, "EPS 非正，DDM 不适用（请检查或输入正常化 EPS）", formula=formula)
    if payout is None:
        return _not_applicable(model, "缺少支付率", formula=formula)
    if payout <= 0:
        return _not_applicable(model, "支付率为 0，DDM 价值为 0", formula=formula)
    if ke is None or g is None:
        return _not_applicable(model, "缺少 Ke 或 g", formula=formula)
    if ke <= g:
        return _not_applicable(model, "不适用：要求回报必须大于永续增长（Ke > g）", formula=formula)
    n = int(years)
    schedule = []
    pv_total = 0.0
    for t in range(1, n + 1):
        eps_t = eps * (1.0 + g) ** t
        dps_t = eps_t * payout
        disc = (1.0 + ke) ** t
        pv = dps_t / disc
        pv_total += pv
        schedule.append({"year": t, "eps": eps_t, "dps": dps_t,
                         "discount": disc, "pv": pv})
    dps_next = eps * (1.0 + g) ** (n + 1) * payout
    terminal_value = dps_next / (ke - g)
    pv_terminal = terminal_value / (1.0 + ke) ** n
    value = pv_total + pv_terminal
    out = {"model": model, "applicable": True, "reason": None, "formula": formula,
           "inputs": {"eps": eps, "payout": payout, "ke": ke, "g": g, "years": n},
           "value": value, "eps0": eps, "dps0": eps * payout,
           "pv_dividends": pv_total, "terminal_dps": dps_next,
           "terminal_value": terminal_value, "pv_terminal": pv_terminal,
           "terminal_weight": pv_terminal / value if value > 0 else None,
           "schedule": schedule}
    out.update(_price_metrics(value, price))
    if out.get("margin") is None and price is None:
        out["price_note"] = "缺少现价，无法计算安全边际/观察价"
    return out


def pe_crosscheck(eps_norm, fair_pe, payout, ke, g, price, fair_pe_source: str) -> dict:
    """辅助交叉验证：正常化 EPS × 合理 PE（默认 Gordon PE = 支付率/(Ke−g)）。"""
    model = "pe_crosscheck"
    if eps_norm is None:
        return _not_applicable(model, "缺少正常化 EPS", formula="价值=正常化 EPS×合理 PE")
    if eps_norm <= 0:
        return _not_applicable(model, "正常化 EPS 非正，不适用",
                               formula="价值=正常化 EPS×合理 PE")
    formula = "价值=正常化 EPS×合理 PE"
    if fair_pe is None:
        if ke is None or g is None or payout is None or ke <= g or payout <= 0:
            return _not_applicable(model, "缺少合理 PE（可手动输入；默认=支付率/(Ke−g)，需 Ke>g）",
                                   formula=formula)
        fair_pe = payout / (ke - g)
        fair_pe_source = "computed:gordon=payout/(Ke−g)"
        formula = "价值=正常化 EPS×[支付率/(Ke−g)]（Gordon 合理 PE）"
    value = eps_norm * fair_pe
    out = {"model": model, "applicable": True, "reason": None, "formula": formula,
           "auxiliary": True, "inputs": {"norm_eps": eps_norm, "fair_pe": fair_pe},
           "fair_pe": fair_pe, "fair_pe_source": fair_pe_source,
           "value": value}
    out.update(_price_metrics(value, price))
    return out


# ---------------------------------------------------------------------------
# 反求
# ---------------------------------------------------------------------------
def reverse_metrics(price, bps, roe, ke, g, payout, eps, facts_pb,
                    years: int = DEFAULT_YEARS) -> dict:
    """现价隐含：ROE、g、退出 PB/PE（单变量反求，其余假设不变；非预测）。"""
    pb_obs = None
    pb_source = None
    if price is not None and bps is not None and bps > 0:
        pb_obs = price / bps
        pb_source = "computed:price/bps"
    elif facts_pb is not None:
        pb_obs = facts_pb
        pb_source = "vendor:facts.pb"

    out: dict = {"pb_observed": pb_obs, "pb_observed_source": pb_source,
                 "note": "单变量反求（其余假设不变），不是预测；仅用于检验现价隐含假设。"}
    # 隐含 ROE = g + PB_obs × (Ke − g)
    if pb_obs is None or ke is None or g is None:
        out["implied_roe"] = {"applicable": False,
                              "reason": "需要现价（或 PB）与 Ke、g"}
    elif ke <= g:
        out["implied_roe"] = {"applicable": False, "reason": "不适用：要求回报必须大于永续增长（Ke > g）"}
    else:
        try:
            v = vc.implied_roe(pb_obs, ke, g)
            out["implied_roe"] = {"applicable": True, "reason": None, "value": v,
                                  "formula": "ROE_隐含 = g + PB_obs×(Ke−g)"}
        except ValueError as exc:
            out["implied_roe"] = {"applicable": False, "reason": str(exc)}

    # 隐含 g = (ROE − PB_obs×Ke)/(1−PB_obs)
    if pb_obs is None or roe is None or ke is None:
        out["implied_g"] = {"applicable": False, "reason": "需要现价（或 PB）与 ROE、Ke"}
    else:
        try:
            v = vc.implied_growth(pb_obs, roe, ke)
            out["implied_g"] = {"applicable": True, "reason": None, "value": v,
                                "formula": "g_隐含 = (ROE − PB_obs×Ke)/(1−PB_obs)"}
        except ValueError as exc:
            reason = str(exc)
            if "pb 等于 1" in reason:
                reason = "不适用：PB 等于 1 时无法反求 g（分母为 0）"
            elif "不自洽" in reason:
                reason = "不适用：反求 g 不满足稳态条件 g < Ke（输入与稳态 PB–ROE 不自洽）"
            out["implied_g"] = {"applicable": False, "reason": reason}

    # 隐含退出 PB / PE：required_exit = (price − PV(D))×(1+Ke)^N
    if price is None or price <= 0:
        out["implied_exit"] = {"applicable": False, "reason": "缺少现价，无法反求退出倍数"}
        return out
    if ke is None:
        out["implied_exit"] = {"applicable": False, "reason": "缺少 Ke"}
        return out
    n = int(years)
    exit_out: dict = {"applicable": True, "reason": None}
    # 隐含退出 PB（RI 路径：BV_t = BV_{t-1} + BV_{t-1}×ROE×(1−payout)）
    if bps is not None and roe is not None and payout is not None:
        bv = bps
        pv_div = 0.0
        for t in range(1, n + 1):
            earn = bv * roe
            dps = earn * payout
            pv_div += dps / (1.0 + ke) ** t
            bv = bv + earn - dps
        required_exit = (price - pv_div) * (1.0 + ke) ** n
        exit_out["implied_exit_pb"] = required_exit / bv if bv > 0 else None
        exit_out["ri_terminal_bv"] = bv
    else:
        exit_out["implied_exit_pb"] = None
        exit_out["implied_exit_pb_reason"] = "需要 BPS、ROE 与支付率"
    # 隐含退出 PE（DDM 路径：EPS_t = EPS_0×(1+g)^t）
    if eps is not None and eps > 0 and g is not None and payout is not None and ke > g:
        eps_t = eps
        pv_div = 0.0
        for t in range(1, n + 1):
            eps_t = eps * (1.0 + g) ** t
            pv_div += eps_t * payout / (1.0 + ke) ** t
        eps_n = eps * (1.0 + g) ** n
        required_exit_pe = (price - pv_div) * (1.0 + ke) ** n
        exit_out["implied_exit_pe"] = required_exit_pe / eps_n if eps_n > 0 else None
        exit_out["ddm_terminal_eps"] = eps_n
    else:
        exit_out["implied_exit_pe"] = None
        exit_out["implied_exit_pe_reason"] = "需要正 EPS、g、支付率，且 Ke > g"
    out["implied_exit"] = exit_out
    return out


# ---------------------------------------------------------------------------
# 3×3 敏感性（ROE × Ke，PB–ROE 每股价值；不可用格 null+原因）
# ---------------------------------------------------------------------------
def sensitivity_grid(roe, ke, g, bps, roe_step: float = ROE_GRID_STEP,
                     ke_step: float = KE_GRID_STEP) -> dict:
    base_roe = roe if roe is not None else 0.10
    base_ke = ke if ke is not None else DEFAULT_KE
    roes = [round(base_roe + d, 6) for d in (-roe_step, 0.0, roe_step)]
    kes = [round(base_ke + d, 6) for d in (-ke_step, 0.0, ke_step)]
    rows = [{"roe": r, "label": _pct_text(r)} for r in roes]
    cols = [{"ke": k, "label": _pct_text(k)} for k in kes]
    cells: list[list[dict]] = []
    for r in roes:
        line = []
        for k in kes:
            if r < ROE_BOUNDS[0] or r > ROE_BOUNDS[1]:
                line.append({"value": None, "applicable": False, "reason": "ROE 超出范围"})
            elif k <= 0 or k > KE_BOUNDS[1]:
                line.append({"value": None, "applicable": False, "reason": "Ke 超出范围"})
            else:
                anchor = pb_roe_anchor(r, k, g, bps, None)
                line.append({"value": anchor.get("value"),
                             "applicable": bool(anchor.get("applicable")),
                             "reason": anchor.get("reason")})
        cells.append(line)
    return {
        "model": "pb_roe",
        "formula": "格内为 PB–ROE 每股价值（合理PB×BPS）；行=可持续 ROE ±2pp，列=Ke ±1pp",
        "base": {"roe": roe, "ke": ke, "g": g, "bps": bps},
        "rows": rows, "cols": cols, "cells": cells,
    }


# ---------------------------------------------------------------------------
# 三情景
# ---------------------------------------------------------------------------
def build_scenarios(values: dict, scenario_overrides: dict | None,
                    years: int = DEFAULT_YEARS) -> dict:
    overrides = scenario_overrides or {}
    if not isinstance(overrides, dict):
        raise ValuationInputError("scenarios 须为对象 {conservative|base|optimistic: {...}}")
    unknown_sc = set(overrides) - set(SCENARIO_ORDER)
    if unknown_sc:
        raise ValuationInputError(f"未知情景 {sorted(unknown_sc)}（限 conservative/base/optimistic）")
    base_roe, base_ke, base_g = values.get("roe"), values.get("ke"), values.get("g")
    base_payout = values.get("payout")
    bps, eps, price = values.get("bps"), values.get("eps"), values.get("price")

    result: dict = {}
    for name in SCENARIO_ORDER:
        ov = overrides.get(name) or {}
        if not isinstance(ov, dict):
            raise ValuationInputError(f"情景 {name} 须为字段对象")
        unknown_keys = set(ov) - set(SCENARIO_KEYS)
        if unknown_keys:
            raise ValuationInputError(f"情景 {name} 含未知字段 {sorted(unknown_keys)}")
        # 默认偏移（base 无偏移）
        delta = SCENARIO_DELTAS.get(name, {})
        r = base_roe + delta.get("roe", 0.0) if base_roe is not None else None
        k = base_ke + delta.get("ke", 0.0) if base_ke is not None else None
        gg = base_g + delta.get("g", 0.0) if base_g is not None else None
        p = base_payout
        source = "default_delta" if (delta and name != "base") else "same_as_base"
        # 用户覆盖（在默认偏移后的值上覆盖）
        for key, val in ov.items():
            if val is None:
                continue
            if key == "roe":
                r = _check_range("roe", val, ROE_BOUNDS[0], ROE_BOUNDS[1], f"情景 {name} 的 ROE")
            elif key == "ke":
                k = _check_range("ke", val, KE_BOUNDS[0], KE_BOUNDS[1], f"情景 {name} 的 Ke", lo_open=True)
            elif key == "g":
                gg = _check_range("g", val, G_BOUNDS[0], G_BOUNDS[1], f"情景 {name} 的 g")
            else:  # payout
                p = _check_range("payout", val, PAYOUT_BOUNDS[0], PAYOUT_BOUNDS[1], f"情景 {name} 的支付率")
            source = "override"
        # 偏移后越界 → 夹到合法边界内（避免产生非法假设）
        if r is not None:
            r = min(max(r, ROE_BOUNDS[0]), ROE_BOUNDS[1])
        if k is not None:
            k = min(max(k, KE_BOUNDS[0] + 1e-9), KE_BOUNDS[1])
        if gg is not None:
            gg = min(max(gg, G_BOUNDS[0]), G_BOUNDS[1])
        anchors = {
            "pb_roe": pb_roe_anchor(r, k, gg, bps, price),
            "ri": ri_anchor(bps, r, p, k, price, years, g=gg),
            "ddm": ddm_anchor(eps, p, k, gg, price, years),
        }
        slim = {key: {"applicable": a.get("applicable"), "reason": a.get("reason"),
                      "value": a.get("value"), "margin": a.get("margin")}
                for key, a in anchors.items()}
        result[name] = {"label": SCENARIO_LABELS[name], "source": source,
                        "assumptions": {"roe": r, "ke": k, "g": gg, "payout": p},
                        "anchors": slim}
    return result


# ---------------------------------------------------------------------------
# 总入口
# ---------------------------------------------------------------------------
def evaluate(facts: dict | None, overrides: dict | None = None,
             scenario_overrides: dict | None = None) -> dict:
    """评估一家银行的三锚估值卡（纯函数）。facts 为 bank_metrics 公共字段（可为 None）。"""
    facts = dict(facts or {})
    assumptions, missing_assumptions = build_assumptions(facts, overrides)
    v = assumption_values(assumptions)
    price = v["price"]
    years = v["years"]

    a_pb = pb_roe_anchor(v["roe"], v["ke"], v["g"], v["bps"], price)
    a_ri = ri_anchor(v["bps"], v["roe"], v["payout"], v["ke"], price, years, g=v["g"])
    a_ddm = ddm_anchor(v["eps"], v["payout"], v["ke"], v["g"], price, years)
    a_pe = pe_crosscheck(v["norm_eps"], v["fair_pe"], v["payout"], v["ke"], v["g"],
                         price, fair_pe_source="computed:gordon" if v["fair_pe"] is None
                         else "input")
    anchors = {"pb_roe": a_pb, "ri": a_ri, "ddm": a_ddm, "pe_crosscheck": a_pe}

    primary = None
    for key in ("pb_roe", "ri", "ddm"):
        if anchors[key].get("applicable") and anchors[key].get("value") is not None:
            primary = key
            break

    bands = None
    if primary is None:
        bands = {"source": None, "value": None, "margin": None, "upside": None,
                 "watch_prices": None,
                 "reason": "三锚均不适用，不显示观察价（请检查假设/缺失项）"}
    else:
        pv = anchors[primary].get("value")
        if pv is None or pv <= 0:
            bands = {"source": primary, "value": pv, "margin": None, "upside": None,
                     "watch_prices": None, "reason": "价值非正，不显示分档价"}
        elif price is None:
            bands = {"source": primary, "value": pv, "margin": None, "upside": None,
                     "watch_prices": None, "reason": "缺少现价，无法计算观察价"}
        else:
            pm = _price_metrics(pv, price)
            bands = {"source": primary, "value": pv, "margin": pm["margin"],
                     "upside": pm["upside"], "watch_prices": pm["watch_prices"],
                     "reason": None}
    bands["note"] = "观察价按主锚价值×0/90/80/70% 计算；主锚默认 PB–ROE（非综合加权值）" \
        if primary else None

    rev = reverse_metrics(price, v["bps"], v["roe"], v["ke"], v["g"], v["payout"],
                          v["eps"], v["pb"], years)
    grid = sensitivity_grid(v["roe"], v["ke"], v["g"], v["bps"])
    scenarios = build_scenarios(v, scenario_overrides, years)

    labels = {
        "facts": "事实（行情/报告，来自银行数据底座，不随假设改变）",
        "assumptions": "假设（默认值可调，每项带 source：fact_default/default/input）",
        "computed": "计算（本接口纯函数复算，可手算复核）",
    }
    tags = {
        "facts": ["facts.price", "facts.pb", "facts.roe", "facts.bps", "facts.eps_annual",
                  "facts.dps", "facts.payout_ratio", "facts.dividend_yield",
                  "facts.report_period", "facts.npl_ratio", "facts.cet1", "facts.nim"],
        "assumptions": [f"assumptions_used.{k}" for k in ASSUMPTION_KEYS],
        "computed": ["anchors.pb_roe.fair_pb", "anchors.*.value", "anchors.*.margin",
                     "anchors.*.watch_prices", "bands", "reverse", "sensitivity_grid",
                     "scenarios"],
    }

    facts_public = {k: facts.get(k) for k in (
        "price", "price_date", "market_cap", "market_cap_cny", "pb", "pb_kind", "pe",
        "pe_kind", "roe", "roe_basis", "roe_latest", "roe_latest_basis", "bps", "eps",
        "eps_ttm", "eps_annual", "dps", "payout_ratio", "dividend_yield", "report_period",
        "disclosure_date", "annual_report_period", "annual_disclosure_date",
        "npl_ratio", "provision_coverage", "cet1", "nim", "capital_adequacy", "tier1",
        "fin_currency", "fx_quote_to_fin", "pb_hist_median", "pb_pct_5y",
        "stale", "stale_reason", "fetched_at")}

    notes = [
        "三锚并列展示，不自动加权、不输出综合分；主锚仅用于观察价默认来源。",
        "可持续 ROE 默认预填最新年报报告值（需可持续化）；支付率默认取最新完整年度，缺失则 30%。",
    ]
    if facts.get("pe_kind") == "ttm":
        notes.append("PE 为 TTM 口径（pe_kind=ttm），非动态 PE。")
    elif facts.get("pe_kind") == "dynamic":
        notes.append("PE 为动态口径（pe_kind=dynamic），不等于 TTM。")

    return {
        "market": None, "code": None, "name": facts.get("name"),  # 由路由补齐
        "currency": facts.get("currency"),
        "price": price, "price_date": facts.get("price_date"),
        "formula_version": FORMULA_VERSION,
        "labels": labels, "tags": tags,
        "facts": facts_public,
        "assumptions_used": assumptions,
        "anchors": anchors,
        "primary_anchor": primary,
        "bands": bands,
        "reverse": rev,
        "sensitivity_grid": grid,
        "scenarios": scenarios,
        "valuation_available": primary is not None,
        "missing": missing_assumptions,
        "notes": notes,
        "disclaimer": DISCLAIMER,
        "ke_reference_range": list(KE_REF_RANGE),
        "defaults_note": ("默认假设：Ke 10%（参考区间 9.5–11.5%）、g 3%、"
                          "可持续 ROE=最新年报报告值（需可持续化）、支付率=最新完整年度或 30%。"),
    }


def default_inputs(facts: dict | None) -> dict:
    """GET 详情页预填输入（与 POST /valuation 默认值同源）。"""
    assumptions, missing = build_assumptions(facts, None)
    return {"defaults": assumptions, "missing": missing,
            "formula_version": FORMULA_VERSION,
            "ke_reference_range": list(KE_REF_RANGE)}
