# -*- coding: utf-8 -*-
"""银行三锚估值纯函数（不写库、不触网）：PM 验收例、核心一致性、边界与非法输入。"""
from __future__ import annotations

import json
import math

import pytest

from app.services import valuation_core as vc
from app.services.bank import valuation as v


def _facts(**over):
    base = {
        "name": "招商银行", "currency": "CNY", "price": 10.0, "price_date": "2026-12-25",
        "pb": 1.0, "pb_kind": "vendor", "pe": 7.0, "pe_kind": "ttm",
        "bps": 10.0, "roe": 0.12, "roe_basis": "加权ROE·2025年报（ROEJQ，报告值，需可持续化）",
        "eps_annual": 1.0, "dps": 0.30, "payout_ratio": 0.30, "dividend_yield": 0.03,
        "report_period": "2026-09-30", "annual_report_period": "2025-12-31",
        "market_cap": 1e12, "market_cap_cny": 1e12, "npl_ratio": 0.94,
        "provision_coverage": 389.39, "cet1": 14.39, "nim": 1.82,
    }
    base.update(over)
    return base


def _no_nan(obj):
    json.dumps(obj, allow_nan=False)
    return obj


# ---------------------------------------------------------------------------
# PM 验收例（条目 5 #2）
# ---------------------------------------------------------------------------
def test_pm_acceptance_example():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    pb = out["anchors"]["pb_roe"]
    assert pb["applicable"] is True
    assert pb["fair_pb"] == pytest.approx(1.2857142857, abs=1e-9)
    assert pb["value"] == pytest.approx(12.857142857, abs=1e-7)
    assert pb["margin"] == pytest.approx(0.2222222222, abs=1e-9)
    assert pb["watch_prices"]["20%"] == pytest.approx(10.285714286, abs=1e-7)
    assert pb["watch_prices"]["0%"] == pytest.approx(pb["value"], abs=1e-12)
    assert pb["watch_prices"]["10%"] == pytest.approx(11.571428571, abs=1e-7)
    assert pb["watch_prices"]["30%"] == pytest.approx(9.0, abs=1e-7)
    # 现价隐含 ROE = g + PB_obs×(Ke−g) = 3% + 1.0×7% = 10.00%
    assert out["reverse"]["implied_roe"]["applicable"] is True
    assert out["reverse"]["implied_roe"]["value"] == pytest.approx(0.10, abs=1e-12)
    assert out["reverse"]["pb_observed"] == pytest.approx(1.0)
    assert out["primary_anchor"] == "pb_roe"
    assert out["bands"]["source"] == "pb_roe"
    assert out["bands"]["value"] == pytest.approx(pb["value"], abs=1e-12)
    assert out["bands"]["watch_prices"]["20%"] == pytest.approx(10.285714286, abs=1e-7)
    assert out["formula_version"] == v.FORMULA_VERSION
    assert "facts" in out["labels"] and "assumptions" in out["labels"] and "computed" in out["labels"]
    _no_nan(out)


# ---------------------------------------------------------------------------
# RI / DDM 与共享内核一致 + 中间量可复算
# ---------------------------------------------------------------------------
def test_ri_matches_core_and_intermediates():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.40, "price": 10.0, "eps": 1.0, "years": 5})
    ri = out["anchors"]["ri"]
    assert ri["applicable"] is True
    core = vc.bank(10.0, {"bvps": 10.0, "roe": [0.12] * 5, "payout": [0.40] * 5,
                          "pb": 1.0, "rate": 0.10, "years": 5})
    assert ri["value"] == pytest.approx(core["value"], abs=1e-9)
    # 逐年中间量：BV 递推、RI、现值回加
    bv = 10.0
    pv_sum = 0.0
    for i, row in enumerate(ri["schedule"], start=1):
        assert row["year"] == i
        assert row["bv_start"] == pytest.approx(bv)
        earn = bv * 0.12
        dps = earn * 0.40
        assert row["eps"] == pytest.approx(earn)
        assert row["dps"] == pytest.approx(dps)
        assert row["bv_end"] == pytest.approx(bv + earn - dps)
        assert row["ri"] == pytest.approx(earn - 0.10 * bv)
        assert row["pv_ri"] == pytest.approx(row["ri"] / 1.10 ** i)
        pv_sum += row["pv_ri"]
        bv = row["bv_end"]
    assert ri["terminal_bv"] == pytest.approx(10.0 * (1 + 0.12 * 0.60) ** 5)
    assert ri["pv_ri_total"] == pytest.approx(pv_sum)
    assert ri["value"] == pytest.approx(10.0 + pv_sum, abs=1e-10)
    assert ri["margin"] == pytest.approx(1 - 10.0 / ri["value"])


def test_ddm_matches_core_and_intermediates():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": 1.0, "years": 5})
    ddm = out["anchors"]["ddm"]
    assert ddm["applicable"] is True
    fair_pe = 0.30 * 1.03 / (0.10 - 0.03)
    core = vc.eps(10.0, {"eps": 1.0, "growth": [0.03] * 5, "payout": [0.30] * 5,
                         "pe": fair_pe, "rate": 0.10, "years": 5})
    assert ddm["value"] == pytest.approx(core["value"], abs=1e-9)
    # 手算：D_t=1.0×1.03^t×0.3；终值 D_6/(0.10−0.03)
    pv = sum(1.0 * 1.03 ** t * 0.30 / 1.10 ** t for t in range(1, 6))
    tv = (1.0 * 1.03 ** 6 * 0.30) / (0.10 - 0.03) / 1.10 ** 5
    assert ddm["value"] == pytest.approx(pv + tv, abs=1e-12)
    assert ddm["terminal_value"] == pytest.approx(1.03 ** 6 * 0.30 / 0.07)
    assert ddm["pv_terminal"] == pytest.approx(tv)
    assert ddm["dps0"] == pytest.approx(0.30)
    assert ddm["schedule"][0]["dps"] == pytest.approx(0.30 * 1.03)
    assert len(ddm["schedule"]) == 5


# ---------------------------------------------------------------------------
# 不适用边界：Ke<=g / ROE<=g / 缺 BPS / 缺 EPS / 缺现价
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("ke,g", [(0.10, 0.10), (0.10, 0.12), (0.08, 0.10)])
def test_ke_le_g_all_anchors_not_applicable(ke, g):
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": ke, "g": g,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    for key in ("pb_roe", "ri", "ddm"):
        a = out["anchors"][key]
        assert a["applicable"] is False, key
        assert a["value"] is None and a["margin"] is None and a["watch_prices"] is None
        assert "要求回报必须大于永续增长" in a["reason"]
    assert out["primary_anchor"] is None
    assert out["valuation_available"] is False
    assert out["bands"]["watch_prices"] is None
    assert out["bands"]["reason"]
    assert out["reverse"]["implied_roe"]["applicable"] is False
    # 3×3 网格：Ke<=g 的列不可用；全部格无 NaN/∞/负值
    grid = out["sensitivity_grid"]
    assert len(grid["cells"]) == 3 and all(len(row) == 3 for row in grid["cells"])
    for row in grid["cells"]:
        for cell in row:
            assert cell["value"] is None or (math.isfinite(cell["value"]) and cell["value"] > 0)
    _no_nan(out)


def test_roe_le_g_pb_roe_not_applicable_ri_and_ddm_still_ok():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.03, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    assert out["anchors"]["pb_roe"]["applicable"] is False
    assert "ROE 必须大于永续增长" in out["anchors"]["pb_roe"]["reason"]
    # RI 不使用 g：ROE<Ke → 价值低于 BPS，仍给出可复算结果
    assert out["anchors"]["ri"]["applicable"] is True
    assert out["anchors"]["ri"]["value"] < 10.0
    assert out["anchors"]["ddm"]["applicable"] is True
    assert out["primary_anchor"] == "ri"
    assert out["bands"]["source"] == "ri"
    assert out["valuation_available"] is True
    _no_nan(out)


def test_missing_bps_and_eps_not_applicable():
    out = v.evaluate({}, {"roe": 0.30, "ke": 0.10, "g": 0.03, "payout": 0.30,
                          "price": 10.0})
    for key in ("pb_roe", "ri"):
        assert out["anchors"][key]["applicable"] is False
        assert "缺少 BPS" in out["anchors"][key]["reason"]
    assert out["anchors"]["ddm"]["applicable"] is False
    assert "EPS" in out["anchors"]["ddm"]["reason"]
    assert out["valuation_available"] is False
    assert out["primary_anchor"] is None
    assert "bps" in out["missing"] and "eps" in out["missing"]
    # 网格全不可用但结构完整
    for row in out["sensitivity_grid"]["cells"]:
        for cell in row:
            assert cell["value"] is None and cell["applicable"] is False
    _no_nan(out)


def test_price_missing_still_computes_value_without_bands():
    out = v.evaluate({"bps": 10.0, "roe": 0.12}, {"ke": 0.10, "g": 0.03,
                                                  "payout": 0.30, "eps": 1.0})
    pb = out["anchors"]["pb_roe"]
    assert pb["applicable"] is True
    assert pb["value"] == pytest.approx(12.857142857, abs=1e-7)
    assert pb["margin"] is None and pb["watch_prices"] is None
    assert out["bands"]["watch_prices"] is None
    assert "现价" in out["bands"]["reason"]
    assert out["reverse"]["implied_exit"]["applicable"] is False
    assert "price" in out["missing"]
    _no_nan(out)


def test_zero_payout_ddm_not_applicable_and_helper_non_positive_value():
    out = v.evaluate(_facts(price=10.0), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                          "payout": 0.0, "price": 10.0, "eps": 1.0})
    assert out["anchors"]["ddm"]["applicable"] is False
    assert "支付率为 0" in out["anchors"]["ddm"]["reason"]
    # 非正价值不产生负目标价/分档价（复用 core.prices 语义）
    for bad in (0.0, -5.0):
        pm = v._price_metrics(bad, 10.0)
        assert pm["margin"] is None and pm["watch_prices"] is None
    assert v._price_metrics(12.0, None)["watch_prices"] is None
    _no_nan(out)


def test_negative_eps_ddm_not_applicable():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": -1.0})
    assert out["anchors"]["ddm"]["applicable"] is False
    assert "EPS 非正" in out["anchors"]["ddm"]["reason"]
    assert out["anchors"]["pe_crosscheck"]["applicable"] is False
    _no_nan(out)


# ---------------------------------------------------------------------------
# 网格 / 反求 / 情景
# ---------------------------------------------------------------------------
def test_grid_shape_step_and_invalid_cells():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.095,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    grid = out["sensitivity_grid"]
    assert [r["roe"] for r in grid["rows"]] == pytest.approx([0.10, 0.12, 0.14])
    assert [c["ke"] for c in grid["cols"]] == pytest.approx([0.09, 0.10, 0.11])
    assert len(grid["cells"]) == 3 and all(len(r) == 3 for r in grid["cells"])
    # ke=9% 列：Ke < g → 不可用
    for row in grid["cells"]:
        assert row[0]["applicable"] is False and row[0]["value"] is None
        assert "Ke > g" in row[0]["reason"]
    # 中间格 = 基准 PB–ROE 价值
    assert grid["cells"][1][1]["value"] == pytest.approx(
        out["anchors"]["pb_roe"]["value"], abs=1e-12)
    # 右上格：ROE 14% × Ke 11% → 10×(0.14−0.095)/(0.11−0.095) = 30.0
    assert grid["cells"][2][2]["value"] == pytest.approx(30.0, abs=1e-9)


def test_reverse_implied_growth_and_exit_multiples():
    # PB_obs=0.8, ROE=9%, Ke=10% → g=(0.09−0.08)/(1−0.8)=0.05
    out = v.evaluate({"bps": 10.0, "roe": 0.09}, {"bps": 10.0, "roe": 0.09, "ke": 0.10,
                                                  "g": 0.03, "payout": 0.30,
                                                  "price": 8.0, "eps": 1.0})
    rev = out["reverse"]
    assert rev["pb_observed"] == pytest.approx(0.8)
    assert rev["implied_roe"]["value"] == pytest.approx(0.03 + 0.8 * 0.07)
    assert rev["implied_g"]["applicable"] is True
    assert rev["implied_g"]["value"] == pytest.approx(0.05, abs=1e-9)
    # 隐含退出倍数与核心 required_pb / required_pe 一致
    out2 = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                 "payout": 0.30, "price": 12.0, "eps": 1.0, "years": 5})
    data_bank = {"bvps": 10.0, "roe": [0.12] * 5, "payout": [0.30] * 5,
                 "pb": 1.0, "rate": 0.10, "years": 5}
    assert out2["reverse"]["implied_exit"]["implied_exit_pb"] == pytest.approx(
        vc.bank(12.0, data_bank)["required_pb"], abs=1e-9)
    fair_pe = 0.30 * 1.03 / 0.07
    data_eps = {"eps": 1.0, "growth": [0.03] * 5, "payout": [0.30] * 5,
                "pe": fair_pe, "rate": 0.10, "years": 5}
    assert out2["reverse"]["implied_exit"]["implied_exit_pe"] == pytest.approx(
        vc.eps(12.0, data_eps)["required_pe"], abs=1e-9)
    # PB_obs=1 时无法反求 g
    assert out["reverse"]["implied_g"]["applicable"] is True
    out3 = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                 "payout": 0.30, "price": 10.0, "eps": 1.0})
    assert out3["reverse"]["implied_g"]["applicable"] is False
    assert "PB 等于 1" in out3["reverse"]["implied_g"]["reason"]
    _no_nan(out3)


def test_scenarios_defaults_and_overrides():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    sc = out["scenarios"]
    assert list(sc) == ["conservative", "base", "optimistic"]
    assert sc["base"]["assumptions"] == {"roe": 0.12, "ke": 0.10, "g": 0.03, "payout": 0.30}
    assert sc["base"]["source"] == "same_as_base"
    assert sc["conservative"]["assumptions"]["roe"] == pytest.approx(0.10)
    assert sc["conservative"]["assumptions"]["ke"] == pytest.approx(0.105)
    assert sc["conservative"]["assumptions"]["g"] == pytest.approx(0.025)
    assert sc["conservative"]["source"] == "default_delta"
    assert sc["optimistic"]["assumptions"]["roe"] == pytest.approx(0.14)
    assert sc["conservative"]["anchors"]["pb_roe"]["value"] == pytest.approx(
        10.0 * (0.10 - 0.025) / (0.105 - 0.025), abs=1e-9)
    # 覆盖：只在对应情景生效，不改基准
    out2 = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                 "payout": 0.30, "price": 10.0, "eps": 1.0},
                      {"conservative": {"roe": 0.08, "payout": 0.20}})
    assert out2["scenarios"]["conservative"]["assumptions"]["roe"] == pytest.approx(0.08)
    assert out2["scenarios"]["conservative"]["assumptions"]["payout"] == pytest.approx(0.20)
    assert out2["scenarios"]["conservative"]["source"] == "override"
    assert out2["scenarios"]["base"]["assumptions"]["roe"] == pytest.approx(0.12)
    assert out2["assumptions_used"]["roe"]["value"] == pytest.approx(0.12)
    with pytest.raises(v.ValuationInputError):
        v.evaluate(_facts(), {}, {"unknown": {"roe": 0.1}})
    with pytest.raises(v.ValuationInputError):
        v.evaluate(_facts(), {}, {"base": {"foo": 1}})
    _no_nan(out)


# ---------------------------------------------------------------------------
# 默认假设口径（D9）
# ---------------------------------------------------------------------------
def test_defaults_d9_and_labels():
    assumptions, missing = v.build_assumptions(_facts(), None)
    assert assumptions["ke"]["value"] == 0.10 and assumptions["ke"]["source"] == "default"
    assert assumptions["g"]["value"] == 0.03 and assumptions["g"]["source"] == "default"
    assert "默认假设" in assumptions["ke"]["label"]
    assert "9.5" in assumptions["ke"]["label"] and "11.5" in assumptions["ke"]["label"]
    assert assumptions["roe"]["value"] == 0.12 and assumptions["roe"]["source"] == "fact_default"
    assert "需可持续化" in assumptions["roe"]["label"]
    assert assumptions["payout"]["value"] == 0.30 and assumptions["payout"]["source"] == "fact_default"
    assert assumptions["bps"]["value"] == 10.0
    assert assumptions["eps"]["value"] == 1.0
    assert assumptions["price"]["value"] == 10.0
    assert assumptions["years"]["value"] == 5
    assert missing == []

    # 缺支付率 → 默认 30% 且显著标注
    facts = _facts(payout_ratio=None)
    a2, _ = v.build_assumptions(facts, None)
    assert a2["payout"]["value"] == 0.30
    assert a2["payout"]["source"] == "default"
    assert "默认 30%" in a2["payout"]["label"]
    # 用户覆盖 → source=input
    a3, _ = v.build_assumptions(facts, {"ke": 0.11, "roe": 0.10, "payout": 0.4})
    assert a3["ke"] == {"value": 0.11, "label": "用户输入", "source": "input"}
    assert a3["roe"]["source"] == "input"
    assert a3["payout"]["value"] == 0.40
    # 无 facts → ke/g 默认仍在，其余 missing
    a4, miss = v.build_assumptions(None, None)
    assert a4["ke"]["value"] == 0.10 and a4["g"]["value"] == 0.03
    assert set(miss) >= {"bps", "roe", "eps", "price"}


def test_input_validation_rejects_bad_values():
    bad_cases = [
        {"roe": 5}, {"roe": -0.1}, {"ke": 0}, {"ke": 0.9}, {"g": 0.5}, {"g": -0.5},
        {"payout": 1.5}, {"payout": -0.1}, {"bps": 0}, {"bps": -1}, {"price": 0},
        {"price": -3}, {"years": 0}, {"years": 21}, {"years": 2.5}, {"fair_pe": 0},
        {"pb": 0}, {"foo": 1}, {"ke": float("nan")}, {"roe": float("inf")},
    ]
    for ov in bad_cases:
        with pytest.raises(v.ValuationInputError):
            v.build_assumptions(_facts(), ov)
    with pytest.raises(v.ValuationInputError):
        v.build_assumptions(_facts(), {"years": True})


def test_no_weighted_composite_and_facts_isolated():
    out = v.evaluate(_facts(), {"bps": 10.0, "roe": 0.12, "ke": 0.10, "g": 0.03,
                                "payout": 0.30, "price": 10.0, "eps": 1.0})
    # 三锚并列：没有综合分/加权字段
    for key in ("composite", "weighted_value", "score", "overall_value"):
        assert key not in out
    # 观察价直接取自主锚价值（不是三锚平均）
    pv = out["bands"]["value"]
    assert pv == pytest.approx(out["anchors"]["pb_roe"]["value"], abs=1e-12)
    vals = [out["anchors"][k]["value"] for k in ("pb_roe", "ri", "ddm")]
    assert len({round(x, 6) for x in vals}) == 3
    # 事实区不随假设改变
    out2 = v.evaluate(_facts(), {"ke": 0.12, "g": 0.02, "roe": 0.10, "payout": 0.4,
                                 "bps": 9.0, "price": 9.0, "eps": 0.9})
    assert out["facts"] == out2["facts"]
    _no_nan(out2)
