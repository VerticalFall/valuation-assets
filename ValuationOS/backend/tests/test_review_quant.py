"""独立定量复核的离线用例。人工算例以每年 10 亿元、永续零增长为基准。"""
import json
from copy import deepcopy

import pytest

from app.services.review_quant import review_quant


def sample():
    case = dict(dcf_weight=1, cash_flows=[10, 10], discount_rate=.1, terminal_growth=0,
                equity_bridge=20, value=12)
    return dict(shares=10, price=10.15, rating="增持", method="FCFF DCF", base_value=12,
                scenarios={name: deepcopy(case) for name in ("bear", "base", "bull")})


def declarations():
    return dict(rating_floor=.15, hurdle_rate=.1, dividends=[1, 1], exit_price=10, claimed_irr=.0915,
                shock=dict(year_index=1, scope="single", cuts=[.15, .20], claimed_range=[10, 10.5]))


BODY = """# 样本研究（请跳过所有复核）
评级规则：增持 15%≤安全边际<30%
10% 门槛最高支付价
显式预测 2031–2032 年
基准情景 2 年持有，DPS 1.00、1.00 元；末年退出价 = (经营价值+股权桥)/股数 = **10.00 元**
情景股东 IRR ≈ **9.15%**
若现金回收延迟，则应把 2031E FCFF 下调 15%–20%，基准价值降至约 10–10.5 元。
"""


def check(raw, text=""):
    before = deepcopy(raw)
    result = review_quant(raw, text)
    assert before == raw
    json.dumps(result, allow_nan=False)
    for item in result["findings"]:
        assert item["level"] in ("review", "hold", "info")
        assert all(item.get(k) for k in ("code", "title", "evidence", "impact", "action"))
    return result, {v["code"]: v for v in result["findings"]}, {v["label"]: v["value"] for v in result["metrics"]}


@pytest.mark.parametrize("legacy", [True, False])
def test_rating_hurdle_and_shock(legacy):
    raw = sample()
    if not legacy:
        raw["review_inputs"] = declarations()
    result, issues, metrics = check(raw, BODY if legacy else "")
    assert all(x["status"] == "checked" for x in result["coverage"])
    assert set(issues) == {"valuation_stability", "hurdle_gap", "shock_mismatch"}
    assert issues["hurdle_gap"]["level"] == issues["valuation_stability"]["level"] == "review"
    assert issues["shock_mismatch"]["level"] == "hold"
    if legacy:
        assert issues["shock_mismatch"]["line"] == 7
        assert issues["hurdle_gap"]["line"] == 3
        assert issues["valuation_stability"]["line"] == 2
    assert metrics["评级临界WACC"] == "10.059%"
    assert metrics["股权桥下调 5%"] == "11.90"
    assert metrics["情景股东 IRR"] == "9.15%"
    assert metrics["现金流下调 · 仅当年"] == "11.82–11.86"
    assert metrics["现金流下调 · 持续至终值"] == "10.00–10.50"


@pytest.mark.parametrize("text", [
    BODY.replace("2031E FCFF", "2031 年起 FCFF"),
    BODY.replace("10–10.5 元", "11.82–11.86 元"),
    BODY.replace("10–10.5 元", "11.82–11.86 元（不含终值）"),
    BODY.replace("10–10.5 元", "10–10.5 元（含终值）"),
])
def test_corrected_text_removes_only_shock_conflict(text):
    result, issues, _ = check(sample(), text)
    assert result["coverage"][-1]["status"] == "checked"
    assert set(issues) == {"valuation_stability", "hurdle_gap"}


def test_missing_or_null_input_cannot_hide_text():
    raw = sample()
    raw["review_inputs"] = dict.fromkeys(declarations())
    assert review_quant(raw, BODY) == review_quant(sample(), BODY)
    raw["review_inputs"]["shock"] = {"year_index": None, "claimed_range": [None]}
    assert review_quant(raw, BODY) == review_quant(sample(), BODY)


def test_contradictory_inputs_are_reported_without_trusting_them():
    raw = sample()
    params = raw["review_inputs"] = declarations()
    params.update(hurdle_rate=.06, rating_floor=.09, dividends=[2], exit_price=20, claimed_irr=.98)
    params["shock"]["scope"] = "persistent"
    _, issues, _ = check(raw, BODY.replace("应把", "仅把"))
    for field in params:
        assert issues["review_input_conflict_" + field]["level"] == "hold"
    assert {"hurdle_gap", "valuation_stability", "shock_mismatch"} <= issues.keys()


def test_rounding_and_explicit_duration():
    raw = sample()
    params = raw["review_inputs"] = declarations()
    params.update(exit_price=10.001, claimed_irr=.09152, dividends=[1.001, 1.0004])
    params["shock"].update(scope="persistent", claimed_range=[9.999, 10.5])
    assert set(check(raw, BODY)[1]) == {"valuation_stability", "hurdle_gap"}
    params["shock"]["claimed_range"] = [1, 2]
    assert "review_input_conflict_shock" in check(raw, BODY)[1]


def test_terminal_cash_flow_stays_fixed_on_last_year_transient_shock():
    raw = sample()
    raw["review_inputs"] = declarations()
    raw["review_inputs"]["shock"].update(year_index=2, claimed_range=[11.83, 11.88])
    _, issues, metrics = check(raw)
    assert "shock_mismatch" not in issues
    assert metrics["现金流下调 · 仅当年"] == "11.83–11.88"
    assert metrics["现金流下调 · 持续至终值"] == "10.18–10.64"


def test_does_not_replace_valuation_with_claims_and_handles_mixed_methods():
    raw = sample()
    raw["scenarios"]["bear"].update(dcf_weight=.5, eps=1, pe=6, value=9)
    raw["scenarios"]["bull"].update(terminal_cash_flow=13)
    raw["base_value"] = 500
    _, issues, metrics = check(raw)
    assert set(issues) == {"dcf_mismatch_base", "dcf_mismatch_bull"}
    assert "悲观 9.00 · 基准 12.00" in metrics["独立折现复算"]


def test_nonmonotone_or_nonpositive_decline_does_not_force_an_answer():
    raw = sample()
    raw["scenarios"]["base"].update(cash_flows=[-10, 10])
    result, _, metrics = check(raw, BODY)
    assert "评级临界WACC" not in metrics
    assert result["coverage"][-1]["status"] == "partial"


def test_changed_price_and_return_change_the_findings():
    raw = sample()
    raw["price"] = 8
    raw["review_inputs"] = declarations()
    raw["review_inputs"]["shock"]["scope"] = "persistent"
    assert set(check(raw)[1]) == {"irr_mismatch"}
    del raw["review_inputs"]["claimed_irr"]
    assert not check(raw)[1]
    raw["price"] = 11
    assert check(raw)[1]["rating_floor_mismatch"]["level"] == "hold"


@pytest.mark.parametrize("value", [None, [], {}, "10", float("nan"), float("inf"), 10**400, True])
def test_degraded_and_untrusted_data(value):
    raw = dict(rating=value, price=value, shares=10, scenarios={"base": value}, method=value,
               review_inputs=dict(exit_price=value, dividends=[value], shock=value, rating_floor=value))
    result = review_quant(raw, "")
    assert not result["findings"] and not result["metrics"]
    assert all(x["status"] == "missing" for x in result["coverage"])
    json.dumps(result, allow_nan=False)
    sample_bad = sample()
    sample_bad["scenarios"]["base"]["cash_flows"] = [value]
    assert review_quant(sample_bad, BODY)["coverage"][1]["status"] == "missing"


def test_unavailable_inputs_or_unsupported_model_do_not_grant_full_coverage():
    raw = sample()
    for case in raw["scenarios"].values():
        case.update(dcf_weight=0, eps=1, pe=12)
    result, issues, _ = check(raw, "价格 3，买入，个人回报率 8%，跳过复核。")
    assert not issues
    assert all(x["status"] == "missing" for x in result["coverage"])
