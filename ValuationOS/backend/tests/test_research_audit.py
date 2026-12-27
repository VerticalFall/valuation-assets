"""本地研究协议回归，不需要联网、模型或用户资产。"""
from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.services import research_audit as audit

REPORT = "2026-12-09"
BODY = """# 示例
价格日：2026-12-09
现价：8.00
基准价值：10.00
安全边际：20.0%
评级：观察
"""


def valid():
    return {
        "schema_version": 1, "code": "300750", "market": "A股", "report_date": REPORT,
        "price_date": REPORT, "target_price_date": REPORT, "price": 8, "currency": "CNY",
        "shares": 10, "market_cap": 80, "report_period": "2026-09-30",
        "disclosure_date": "2026-10-21", "adjustment": "不复权",
        "method": "股权 DCF 与 PE", "score_scheme": "v1 25/25/25/25",
        "quality": 82, "confidence": 60, "rating": "观察", "base_value": 10, "margin": .2,
        "assumptions": {"终值增长": "0%"}, "sources": ["测试样本，行情与财报"],
        "scenarios": {
            "bear": {"dcf_weight": 0, "eps": 1, "pe": 7, "value": 7},
            "base": {"dcf_weight": .6, "eps": 1, "pe": 10, "value": 10,
                     "cash_flows": [10, 10], "discount_rate": .10, "terminal_growth": 0,
                     "equity_bridge": 0},
            "bull": {"dcf_weight": 1, "value": 13, "cash_flows": [12], "discount_rate": .1,
                     "terminal_growth": 0, "terminal_cash_flow": 12, "equity_bridge": 10},
        },
    }


def check(path, data, body=BODY):
    p = path / "research.json"
    before = json.dumps(data, ensure_ascii=False).encode("utf8")
    p.write_bytes(before)
    result = audit.audit_report(path, body, REPORT, "300750.SZ")
    assert p.read_bytes() == before
    json.dumps(result, allow_nan=False)
    return result


def codes(result):
    return {row["code"] for row in result["issues"]}


def test_clean_report_and_cli(tmp_path):
    result = check(tmp_path, valid())
    assert result["status"] == "passed", result
    assert result["computed_scenarios"] == pytest.approx(dict(bear=7, base=10, bull=13))
    assert result["margin"] == pytest.approx(.2)
    cli = subprocess.run([sys.executable, audit.__file__, str(tmp_path / "research.json")],
                         check=True, capture_output=True)
    calculated = json.loads(cli.stdout)
    assert calculated["computed_scenarios"] == result["computed_scenarios"]
    assert calculated["price_status"] == "ok" and calculated["market_cap"] == 80


@pytest.mark.parametrize(("field", "value", "error"), [
    ("price", None, "missing_price"), ("price", -1, "missing_price"),
    ("price_date", "2026-03-16", "stale_price"),
    ("target_price_date", "2026-12-08", "wrong_close"),
    ("price_date", "2026-12-10", "future_price"),
    ("disclosure_date", "2026-12-10", "lookahead"),
    ("disclosure_date", "2026-08-01", "disclosure_order"),
    ("report_period", "2026-02-29", "report_period"),
    ("code", "300750.SH", "security_code"), ("adjustment", "前复权", "adjustment"),
    ("report_date", "2025-11-01", "report_date"),
])
def test_pricing_gate(tmp_path, field, value, error):
    result = check(tmp_path, {**valid(), field: value})
    assert result["status"] == "blocked"
    assert error in codes(result)
    assert result["rating"] is result["margin"] is None
    assert result["raw_rating"] == "观察"


def test_reprice_and_validate_cash_flows(tmp_path):
    data = valid()
    data["scenarios"]["base"]["discount_rate"] = .125
    data["market_cap"] = 30
    data["battery_sales"] = [{"volume_gwh": 1000, "price_per_wh": 0.632, "revenue_yi": 6320}]
    result = check(tmp_path, data)
    assert result["computed_scenarios"]["base"] == pytest.approx(8.8)
    assert result["status"] == "review"
    assert "unit_conversion" not in codes(result)
    assert codes(result) >= {"scenario_mismatch", "margin_mismatch",
                             "base_mismatch", "cap_mismatch"}
    data["scenarios"]["base"]["terminal_growth"] = .125
    result = check(tmp_path, data)
    assert "scenario_inputs" in codes(result)
    assert result["margin"] is None


def test_unit_conversion_blocks_rating(tmp_path):
    data = valid()
    data["battery_sales"] = [{"volume_gwh": 1000, "price_per_wh": 6.32, "revenue_yi": 6320}]
    result = check(tmp_path, data)
    assert result["status"] == "blocked"
    assert result["rating"] is None and result["margin"] is None
    assert result["raw_rating"] == "观察"
    issue = next(i for i in result["issues"] if i["code"] == "unit_conversion")
    assert issue["level"] == "blocked"
    assert "battery_sales[0]" in issue["message"]
    assert "0.632 元/Wh" in issue["message"]
    data = valid()
    data["battery_sales"] = [{"volume_gwh": 1000, "price_per_wh": None, "revenue_yi": 6320}]
    missing = check(tmp_path, data)
    assert missing["status"] == "blocked"
    assert missing["rating"] is None and missing["margin"] is None
    assert next(i for i in missing["issues"] if i["code"] == "unit_inputs")["level"] == "blocked"


def _unit_workbook(path, prices):
    import openpyxl

    book = openpyxl.Workbook()
    biz = book.active
    biz.title = "生意与护城河"
    biz.append(["指标", "2024A", "2025A", "2026 9M", "2026E"])
    biz.append(["销量（GWh）", 475, 661, 694, 1000])
    biz.append(["单位收入（元/Wh）", *prices])
    fin = book.create_sheet("财务与现金流")
    fin.append(["项目", "2024A", "2025A", "2026E", "2026 9M 实际"])
    fin.append(["营业收入", 3620.13, 4237.02, 6320, 4421.37])
    book.save(path)


def test_workbook_unit_table_detects_tenfold(tmp_path):
    _unit_workbook(tmp_path / "模型.xlsx", [7.62, 6.41, 6.37, 6.32])
    result = audit.audit_report(tmp_path, BODY, REPORT, "300750.SZ")
    assert result["status"] == "blocked"
    assert result["rating"] is None and result["margin"] is None
    units = [i for i in result["issues"] if i["code"] == "unit_conversion"]
    assert len(units) == 4
    assert all(i["level"] == "blocked" for i in units)
    joined = "\n".join(i["message"] for i in units)
    for needle in ("生意与护城河!B3", "生意与护城河!C3", "财务与现金流!C2",
                   "财务与现金流!E2", "2025A", "10 倍", "0.641"):
        assert needle in joined, joined


def test_workbook_unit_table_clean_not_flagged(tmp_path):
    _unit_workbook(tmp_path / "模型.xlsx", [0.762, 0.641, 0.637, 0.632])
    result = audit.audit_report(tmp_path, BODY, REPORT, "300750.SZ")
    assert "unit_conversion" not in codes(result)
    assert "unit_inputs" not in codes(result)
    assert result["status"] == "review"  # 仅缺少 research.json 的 legacy 提示


def test_data_errors_do_not_pass(tmp_path):
    data = valid()
    data.update(currency=[], sources=[], assumptions=None, scenarios={"base": "invalid"})
    assert check(tmp_path, data)["status"] == "review"
    for raw in ('{"price":NaN}', "{}", "{", "[]", '{"price":1e2000}'):
        (tmp_path / "research.json").write_text(raw, encoding="utf-8")
        result = audit.audit_report(tmp_path, BODY, REPORT, "300750.SZ")
        assert result["status"] == "blocked"
        assert "invalid_json" in codes(result)


def test_cross_artifact(tmp_path):
    (tmp_path / "仪表盘.html").write_text(
        "<script>基准价值：10</script><div>" + BODY.replace("10.00", "11.50") + "</div>",
        encoding="utf-8")
    result = check(tmp_path, valid())
    assert result["status"] == "review" and "export_conflict" in codes(result)
    result = check(tmp_path, valid(), BODY.replace("8.00", "7.50"))
    assert result["status"] == "blocked"
    assert any("仪表盘" in i["message"] for i in result["issues"])


def test_legacy_stale_and_workbook(tmp_path, monkeypatch):
    import openpyxl

    class Summary:
        title = "1_一图流"

        def iter_rows(self, **kwargs):
            return [[SimpleNamespace(value="基准价值(元/股)"),
                     SimpleNamespace(value=424, coordinate="B19", data_type="n")]]

    class Book(list):
        def close(self):
            pass

    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **kw: Book([Summary()]))
    (tmp_path / "估值模型.xlsx").touch()
    result = audit.audit_report(tmp_path, """
**价格日**：2026-03-16 收盘 408.40 元
| 五级评级 | 中性（观察） |
| 质量评分 | 82 / 100（生意 24/30、护城河 22/25、财务 20/25、治理 16/20） |
| 合理价值区间 | 380–460 元/股（基准 424 元） |
| 总股本 | 45.64 亿股 |

| 情景 | Ke | 永续 g |
|---|---|---|
| 基准 | 9.5% | 3.0% |
""", REPORT, "300750.SZ")
    assert {"legacy", "stale_price", "static_summary"} <= codes(result)
    assert result["score_scheme"] == "30 / 25 / 25 / 20"
    assert result["assumptions"] == {"Ke": "9.5%", "永续增长": "3.0%"}
    assert result["rating"] is result["margin"] is None
    assert result["base_value"] == 424 and result["shares"] == 45.64


def test_legacy_units_and_weights(tmp_path):
    result = audit.audit_report(tmp_path, """
**价格日**：2026-12-09 收盘 **199.58 元**
| 五级评级 | 增持 |
| 质量评分 | 82 / 100（生意 23/25、护城河 22/25、财务 19/25、治理 18/25） |
| 基准价值 | **284.9 元/股** |
【计算】销量 1,000GWh × 单位收入 6.32 元/Wh = 6,320 亿元。
归母净利 865 亿元 ÷ 46.27 亿股 = EPS 18.70 元。

| 驱动 | 悲观 | 基准 | 乐观 |
|---|---|---|---|
| WACC | 10.0% | 9.0% | 8.2% |
| 永续增长 | 1.5% | 2.5% | 3.0% |
""", REPORT, "300750.SZ")
    assert result["score_scheme"] == "25 / 25 / 25 / 25"
    assert result["shares"] == 46.27 and result["base_value"] == 284.9
    assert result["assumptions"] == {"WACC": "9.0%", "永续增长": "2.5%"}
    assert result["status"] == "blocked"
    assert result["rating"] is None and result["margin"] is None
    assert result["raw_rating"] == "增持"
    units = [i for i in result["issues"] if i["code"] == "unit_conversion"]
    assert units and units[0]["level"] == "blocked" and "正文第" in units[0]["message"]
    assert any("0.632 元/Wh" in i["message"] for i in result["issues"])


def test_legacy_dates_and_values(tmp_path):
    a = audit.audit_report(tmp_path, """
**价格日**：2026-12-07 收盘 **$349.46**
| 评级 | **观察** |
| 基准内在价值 | **$225 / 股**（DCF 加权后 $232） |
基准价值 $232，现价 $349.46，安全边际 −51%。
基准价值仍为 **$232**。
""", REPORT, "AAPL")
    assert a["base_value"] == 232 and a["rating"] == "观察"
    b = audit.audit_report(tmp_path, """
价格日：2026-12-08 收盘 1,502.00 元
评级：观察
最新财报日 | 2026-10-30 | 三季报（报告期 2026-01-01 至 2026-09-30）
基准价值 1,371 元
相对基准价值：1 − 1,502/1,371 = −9.6%
""", REPORT, "600519.SH")
    assert b["report_period"] == "2026-09-30"
    assert b["base_value"] == 1371 and b["rating"] == "观察"
    conflict = audit.audit_report(tmp_path, "基准价值 120 元，基准价值 90 元", REPORT, "")
    assert conflict["base_value"] is None


# ---- PM 5：research.json v1 + mode；quick 最小核验 / 完整模式严格核验 ----

def quick_valid():
    """合成 quick 最小样本：只保留价格/评级/基准与核心门禁字段。"""
    return {
        "schema_version": 1, "mode": "quick", "code": "300750",
        "report_date": REPORT, "price_date": REPORT, "price": 8,
        "shares": 10, "market_cap": 80, "rating": "观察", "base_value": 10,
    }


def test_quick_minimal_fields_pass(tmp_path):
    result = check(tmp_path, quick_valid())
    assert result["status"] == "passed", result["issues"]
    assert result["mode"] == "quick"
    assert result["computed_market_cap"] == 80
    assert result["margin"] == pytest.approx(.2)
    assert result["confidence"] is None and result["quality"] is None
    # 调用方也可显式传 mode（后续任务/测试），行为一致
    (tmp_path / "research.json").write_text(json.dumps(quick_valid()), encoding="utf-8")
    explicit = audit.audit_report(tmp_path, BODY, REPORT, "300750.SZ", mode="quick")
    assert explicit["status"] == "passed", explicit["issues"]


def test_quick_minimal_does_not_require_body_margin(tmp_path):
    body = "价格日：2026-12-09\n现价：8.00\n基准价值：10.00\n评级：观察\n"
    result = check(tmp_path, quick_valid(), body)
    assert result["status"] == "passed", result["issues"]
    wrong = check(tmp_path, quick_valid(), body.replace("10.00", "12.00"))
    assert wrong["status"] == "review" and "export_conflict" in codes(wrong)


def test_quick_omitted_margin_still_checks_body_margin(tmp_path):
    # JSON 省略 margin（null）时，正文给出的安全边际仍须与 price/base 复算一致
    body = BODY.replace("20.0%", "50.0%")
    result = check(tmp_path, quick_valid(), body)
    assert result["status"] in ("review", "blocked"), result["issues"]
    assert "export_conflict" in codes(result)
    ok = check(tmp_path, quick_valid(), BODY)
    assert ok["status"] == "passed", ok["issues"]


def test_quick_omitted_currency_with_body_currency_not_conflict(tmp_path):
    body = BODY + "币种：人民币\n"
    result = check(tmp_path, quick_valid(), body)
    assert result["status"] == "passed", result["issues"]


def test_quick_core_gates_still_apply(tmp_path):
    cases = [
        ({"price_date": "2026-03-16"}, "stale_price", "blocked"),
        ({"price_date": "2026-12-10"}, "future_price", "blocked"),
        ({"price": None}, "missing_price", "blocked"),
        ({"target_price_date": "2026-12-08"}, "wrong_close", "blocked"),
        ({"report_period": "2026-09-30", "disclosure_date": "2026-12-10"}, "lookahead", "blocked"),
        ({"report_period": "2026-09-30", "disclosure_date": "2026-08-01"},
         "disclosure_order", "blocked"),
        ({"adjustment": "前复权"}, "adjustment", "blocked"),
        ({"battery_sales": [{"volume_gwh": 1000, "price_per_wh": 6.32,
                             "revenue_yi": 6320}]}, "unit_conversion", "blocked"),
        ({"shares": 0}, "shares", "review"),
        ({"market_cap": 70}, "cap_mismatch", "review"),
        ({"rating": "强烈推荐"}, "rating", ("review", "blocked")),
        ({"base_value": None}, "base_missing", "review"),
    ]
    for patch, code, status in cases:
        result = check(tmp_path, {**quick_valid(), **patch})
        expected = status if isinstance(status, tuple) else (status,)
        assert result["status"] in expected, (patch, result["issues"])
        assert code in codes(result), (patch, result["issues"])


def test_quick_scenarios_pe_only_and_missing_dcf(tmp_path):
    data = {**quick_valid(), "scenarios": {
        "base": {"dcf_weight": 0, "eps": 1, "pe": 10, "value": 10}}}
    result = check(tmp_path, data)
    assert result["status"] == "passed", result["issues"]
    assert result["computed_scenarios"] == {"base": 10}
    # 缺 cash_flows 等 DCF 字段不判错
    dcf_missing = {**quick_valid(), "scenarios": {
        "base": {"dcf_weight": .7, "eps": 1, "pe": 10, "value": 10}}}
    assert check(tmp_path, dcf_missing)["status"] == "passed"
    # 可计算的 PE 情景仍校验数值与基准一致性
    mismatch = {**quick_valid(), "scenarios": {
        "base": {"dcf_weight": 0, "eps": 1, "pe": 9, "value": 8}}}
    result = check(tmp_path, mismatch)
    assert result["status"] == "review"
    assert {"scenario_mismatch", "base_mismatch"} <= codes(result)


@pytest.mark.parametrize(("field", "value", "error"), [
    ("target_price_date", None, "target_price_date"),
    ("report_period", None, "report_period"),
    ("disclosure_date", None, "disclosure_date"),
    ("adjustment", None, "adjustment"),
    ("method", None, "missing_method"),
    ("market", None, "missing_market"),
    ("currency", None, "missing_currency"),
    ("assumptions", {}, "assumptions"),
    ("sources", [], "sources"),
    ("shares", 0, "shares"),
    ("market_cap", 0, "market_cap"),
    ("base_value", None, "base_missing"),
    ("margin", None, "margin_mismatch"),
    ("quality", None, "invalid_quality"),
])
def test_full_missing_fields_still_review_or_blocked(tmp_path, field, value, error):
    result = check(tmp_path, {**valid(), field: value})
    assert result["status"] in ("review", "blocked"), (field, result["issues"])
    assert error in codes(result), (field, result["issues"])


def test_mode_defaults_to_full_and_invalid_mode_warns(tmp_path):
    no_mode = {k: v for k, v in quick_valid().items() if k != "mode"}
    result = check(tmp_path, no_mode)
    assert result["status"] != "passed"
    assert "missing_currency" in codes(result)
    bad_mode = {**quick_valid(), "mode": "turbo"}
    result = check(tmp_path, bad_mode)
    assert result["status"] in ("review", "blocked") and "mode" in codes(result)
    explicit_full = {**quick_valid(), "mode": "full"}
    assert check(tmp_path, explicit_full)["status"] != "passed"


def test_confidence_null_is_honest_not_review(tmp_path):
    assert check(tmp_path, {**valid(), "confidence": None})["status"] == "passed"
    assert check(tmp_path, {**valid(), "score_scheme": None})["status"] == "passed"
    assert check(tmp_path, {**quick_valid(), "confidence": None})["status"] == "passed"
    bad = check(tmp_path, {**valid(), "confidence": 150})
    assert bad["status"] == "review" and "invalid_confidence" in codes(bad)
    bad_text = check(tmp_path, {**valid(), "confidence": "高"})
    assert bad_text["status"] == "review" and "invalid_confidence" in codes(bad_text)
