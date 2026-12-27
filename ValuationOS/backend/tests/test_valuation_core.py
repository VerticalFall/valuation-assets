# -*- coding: utf-8 -*-
"""共享估值内核 valuation_core 的黄金数值、反求回代、非法输入与 CLI 测试。

全部离线、仅标准库数学；不依赖桌面原文件，不触网。
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from app.services import valuation_core as vc

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "valuation_calc.py"


# ---------------------------------------------------------------------------
# 输入构造
# ---------------------------------------------------------------------------
def eps_base(**overrides):
    data = dict(eps=5.8, growth=.06, payout=.7, pe=14, rate=.10, years=5)
    data.update(overrides)
    return data


def eps_payload(price=95, **overrides):
    return {"name": "美的·假设", "currency": "CNY", "price": price, "model": "eps",
            "scenarios": {"基准": eps_base(**overrides)}}


def bank_scenario(**overrides):
    data = dict(bvps=12, roe=.12, payout=.4, pb=.9, rate=.11, years=5)
    data.update(overrides)
    return data


def bank_payload(price=10, **overrides):
    return {"name": "虚构银行", "currency": "HKD", "price": price, "model": "bank",
            "scenarios": {"示例": bank_scenario(**overrides)}}


def fcff_scenario(**overrides):
    data = dict(flows=[-10, 12, 18, 24, 31], next_flow=32, terminal_growth=.025,
                wacc=.10, bridge=-20, shares=10)
    data.update(overrides)
    return data


def fcff_payload(price=30, **overrides):
    return {"name": "虚构科技企业", "currency": "USD", "price": price, "model": "fcff",
            "scenarios": {"示例": fcff_scenario(**overrides)}}


def equity_scenario(**overrides):
    data = dict(dividends=[.6, .7, .8], rate=.1, exit_price=11)
    data.update(overrides)
    return data


def equity_payload(price=10, **overrides):
    return {"name": "虚构每份分派", "currency": "CNY", "price": price, "model": "equity",
            "scenarios": {"示例": equity_scenario(**overrides)}}


# ---------------------------------------------------------------------------
# 黄金数值（移植 luoge.py check 的回归算例）
# ---------------------------------------------------------------------------
def test_prices_bands_and_non_positive_value():
    out = vc.prices(20, 10)
    assert out["margin"] == pytest.approx(.5)
    assert out["upside"] == pytest.approx(1.0)
    assert set(out["bands"]) == {"0%", "10%", "20%", "30%"}
    assert out["bands"]["0%"] == pytest.approx(20)
    assert out["bands"]["20%"] == pytest.approx(16)
    assert out["bands"]["30%"] == pytest.approx(14)
    assert "warning" not in out

    zero = vc.prices(0, 10)
    assert zero["value"] == 0
    assert zero["margin"] is None and zero["upside"] is None
    assert zero["bands"] == {} and zero["warning"]
    neg = vc.prices(-5, 10)
    assert neg["value"] == -5
    assert neg["margin"] is None and neg["upside"] is None
    assert neg["bands"] == {} and neg["warning"]

    with pytest.raises(ValueError):
        vc.prices(10, 0)
    with pytest.raises(ValueError):
        vc.prices(float("nan"), 10)
    with pytest.raises(ValueError):
        vc.prices(10, float("inf"))


def test_eps_golden_values():
    res = vc.calc(eps_payload())["results"]["基准"]
    expected = {"value": 85.66168351, "exit_price": 108.6639169, "irr": .07538641,
                "margin": -.10901393, "required_growth": .08426142}
    for key, val in expected.items():
        assert math.isclose(res[key], val, abs_tol=1e-7), (key, res[key], val)
    assert math.isclose(res["pv_exit"] + res["pv_div"], res["value"], abs_tol=1e-7)
    assert res["grid"]["+0pp"]["1.0x"] == res["value"]
    assert math.isclose(res["bands"]["20%"], res["value"] * .8, abs_tol=1e-7)
    assert set(res["bands"]) == {"0%", "10%", "20%", "30%"}
    assert set(res["hurdle_values"]) == {"8%", "10%", "12%"}
    assert res["hurdle_values"]["10%"] == pytest.approx(res["value"])
    assert res["hurdle_values"]["8%"] > res["value"] > res["hurdle_values"]["12%"]
    # 路径与分派
    assert math.isclose(res["eps_path"][-1], 5.8 * 1.06 ** 5, abs_tol=1e-9)
    assert res["eps_path"][-1] == pytest.approx(res["exit_price"] / 14)
    assert res["distributions"] == pytest.approx(sum(res["dividends"]))
    assert res["terminal_weight"] == pytest.approx(res["pv_exit"] / res["value"])
    assert math.isclose(res["required_pe"], 15.937647153762102, abs_tol=1e-7)
    # 与 luoge 一致的行列标签
    assert list(res["grid"]) == ["-2pp", "+0pp", "+2pp"]
    assert list(res["grid"]["+0pp"]) == ["0.8x", "1.0x", "1.2x"]
    assert res["grid_axes"].startswith("行是各年 growth")
    # 直接模型入口与 calc 等价
    assert vc.eps(95, eps_base())["value"] == pytest.approx(res["value"])


def test_eps_growth_as_vector():
    vector = eps_base(growth=[.04, .05, .06, .07, .08])
    res = vc.eps(95, vector)
    assert len(res["eps_path"]) == 5
    assert res["grid"]["+0pp"]["1.0x"] == res["value"]
    # 统一增长反求回代
    uniform = eps_base(growth=res["required_growth"])
    assert vc.eps(95, uniform)["value"] == pytest.approx(95, abs=1e-6)


def test_bank_golden_and_grid():
    res = vc.calc(bank_payload())["results"]["示例"]
    assert math.isclose(res["bvps_path"][-1], 12 * (1 + .12 * .6) ** 5, abs_tol=1e-7)
    # 手算逐年 BV、分派与退出价
    b, divs, path = 12.0, [], []
    for _ in range(5):
        earn = b * .12
        b = b + earn * .6
        divs.append(earn * .4)
        path.append(b)
    value = vc.pv(divs, .11) + path[-1] * .9 / 1.11 ** 5
    assert res["value"] == pytest.approx(value)
    assert res["bvps_path"] == pytest.approx(path)
    assert res["dividends"] == pytest.approx(divs)
    assert res["exit_price"] == pytest.approx(path[-1] * .9)
    assert res["grid"]["+0pp"]["1.0x"] == res["value"]
    assert res["grid_axes"].startswith("行是各年 roe")
    assert res["bands"]["20%"] == pytest.approx(res["value"] * .8)
    assert set(res["hurdle_values"]) == {"8%", "10%", "12%"}
    # 统一 ROE 反求回代
    req = res["required_roe"]
    assert math.isclose(req, .08786345248139205, abs_tol=1e-7)
    assert vc.bank(10, bank_scenario(roe=req))["value"] == pytest.approx(10, abs=1e-6)
    # 退出 PB 反求回代
    re_pb = res["required_pb"]
    assert vc.bank(10, bank_scenario(pb=re_pb))["value"] == pytest.approx(10, abs=1e-6)
    # 价格等于价值时 margin=0
    hit = vc.calc(bank_payload(price=res["value"]))["results"]["示例"]
    assert hit["margin"] == pytest.approx(0, abs=1e-12)
    # 直接模型入口与 calc 等价
    assert vc.bank(10, bank_scenario())["value"] == pytest.approx(res["value"])


def test_bank_grid_negative_cells_are_none():
    res = vc.calc(bank_payload(roe=.01))["results"]["示例"]
    assert res["grid"]["-2pp"] == {"0.8x": None, "1.0x": None, "1.2x": None}
    assert res["grid"]["+0pp"]["1.0x"] == res["value"]
    json.dumps(res, allow_nan=False)


def test_fcff_golden_and_finite_residual():
    res = vc.calc(fcff_payload())["results"]["示例"]
    expected = (-10 / 1.1 + 12 / 1.1 ** 2 + 18 / 1.1 ** 3 + 24 / 1.1 ** 4
                + (31 + 32 / .075) / 1.1 ** 5 - 20) / 10
    assert res["value"] == pytest.approx(expected)
    assert res["ev"] == pytest.approx(res["pv_flows"] + res["pv_terminal"])
    assert res["implied_ev"] == pytest.approx(30 * 10 - (-20))
    assert res["terminal_weight"] == pytest.approx(res["pv_terminal"] / res["ev"])
    assert math.isclose(res["required_next_flow"], 32.61391500000001, abs_tol=1e-7)
    # grid 标签与 luoge 一致：行 WACC ±1%，列 g ±0.5%
    assert list(res["grid"]) == ["9.000%", "10.000%", "11.000%"]
    assert list(res["grid"]["10.000%"]) == ["2.000%", "2.500%", "3.000%"]
    assert res["grid"]["10.000%"]["2.500%"] == pytest.approx(res["value"])
    assert res["grid_axes"].startswith("行 WACC，列 永续增速")
    # 现价=价值时反求永续首年现金流回到输入 32
    hit = vc.calc(fcff_payload(price=res["value"]))["results"]["示例"]
    assert hit["margin"] == pytest.approx(0, abs=1e-12)
    assert hit["required_next_flow"] == pytest.approx(32, abs=1e-7)
    # 直接模型入口（fcff / enterprise）等价
    assert vc.fcff(30, fcff_scenario())["value"] == pytest.approx(res["value"])
    assert vc.enterprise(30, fcff_scenario())["value"] == pytest.approx(res["value"])

    # 有限期残值例
    mine = dict(flows=[10, 11], residual=0, wacc=.1, bridge=-4, shares=2)
    finite = vc.calc(dict(fcff_payload(), scenarios={"矿山": mine}))["results"]["矿山"]
    assert finite["value"] == pytest.approx((10 / 1.1 + 11 / 1.21 - 4) / 2)
    assert "required_residual" in finite and "required_next_flow" not in finite
    assert finite["required_residual"] == pytest.approx(
        (30 * 2 + 4 - finite["pv_flows"]) * 1.1 ** 2, abs=1e-7)
    assert finite["grid_axes"].startswith("行 WACC，列 期末残值")
    hit2 = vc.calc(dict(fcff_payload(price=finite["value"]),
                        scenarios={"矿山": mine}))["results"]["矿山"]
    assert hit2["required_residual"] == pytest.approx(0, abs=1e-7)
    assert hit2["margin"] == pytest.approx(0, abs=1e-12)


def test_fcff_grid_invalid_wacc_cells_are_none():
    low = vc.calc(fcff_payload(wacc=.03, terminal_growth=.025))["results"]["示例"]
    assert low["grid"]["2.000%"] == {"2.000%": None, "2.500%": None, "3.000%": None}
    assert low["grid"]["3.000%"]["2.500%"] == pytest.approx(low["value"])
    json.dumps(low, allow_nan=False)


def test_equity_golden_and_irr():
    res = vc.calc(equity_payload())["results"]["示例"]
    assert res["value"] == pytest.approx(.6 / 1.1 + .7 / 1.21 + 11.8 / 1.331)
    assert res["distributions"] == pytest.approx(2.1)
    assert res["pv_div"] == pytest.approx(.6 / 1.1 + .7 / 1.21 + .8 / 1.331)
    assert res["pv_exit"] == pytest.approx(11 / 1.331)
    assert res["irr"] == pytest.approx(.09959144085342164, abs=1e-9)
    # IRR 回代：按 IRR 折现的分派 + 期末价现值 = 价格
    n = len(res["dividends"])
    assert vc.pv(res["dividends"], res["irr"]) + res["exit_price"] / (1 + res["irr"]) ** n \
        == pytest.approx(10)
    assert res["hurdle_values"]["10%"] == pytest.approx(res["value"])
    assert res["hurdle_values"]["8%"] == pytest.approx(10.522913173804804, abs=1e-7)
    assert res["bands"]["30%"] == pytest.approx(res["value"] * .7)
    assert res["terminal_weight"] == pytest.approx(res["pv_exit"] / res["value"])
    assert vc.equity(10, .1, [.6, .7, .8], 11)["value"] == pytest.approx(res["value"])
    # 价格=价值时 margin=0
    hit = vc.calc(equity_payload(price=res["value"]))["results"]["示例"]
    assert hit["margin"] == pytest.approx(0, abs=1e-12)


def test_equity_zero_value_and_no_root():
    out = vc.equity(10, .1, [0, 0], 0)
    assert out["value"] == 0
    assert out["margin"] is None and out["upside"] is None
    assert out["bands"] == {} and out["warning"]
    assert out["irr"] is None and out["irr_note"]
    assert out["terminal_weight"] is None
    json.dumps(out, allow_nan=False)


def test_golden_check_passes():
    message = vc.golden_check()
    assert "通过" in message


# ---------------------------------------------------------------------------
# 非法输入拒绝
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("adj", [
    {"growth": [.2]}, {"pe": -1}, {"pe": 0}, {"years": 0}, {"years": 61},
    {"years": 5.0}, {"payout": 70}, {"payout": -.1}, {"payout": [.7, .7]},
    {"growth": float("nan")}, {"eps": 0}, {"rate": 1.2}, {"foo": 1},
])
def test_eps_invalid_inputs_rejected(adj):
    with pytest.raises(ValueError):
        vc.calc(dict(eps_payload(), scenarios={"错": dict(eps_base(), **adj)}))


@pytest.mark.parametrize("adj", [
    {"bvps": 0}, {"roe": -.1}, {"roe": 3.1}, {"pb": -1}, {"pb": 0},
    {"payout": 1.01}, {"years": 0}, {"rate": -.1}, {"foo": 1},
    {"roe": float("inf")}, {"bvps": float("nan")},
])
def test_bank_invalid_inputs_rejected(adj):
    with pytest.raises(ValueError):
        vc.calc(dict(bank_payload(), scenarios={"错": dict(bank_scenario(), **adj)}))


@pytest.mark.parametrize("adj", [
    {"wacc": .025}, {"wacc": .02}, {"wacc": .10, "terminal_growth": .10},
    {"residual": 10}, {"shares": 0}, {"shares": -1}, {"next_flow": 0},
    {"next_flow": float("nan")}, {"flows": []}, {"flows": [1.0] * 61},
    {"flows": [1.0, float("nan")]}, {"foo": 1}, {"bridge": float("inf")},
])
def test_fcff_invalid_inputs_rejected(adj):
    with pytest.raises(ValueError):
        vc.calc(dict(fcff_payload(), scenarios={"错": dict(fcff_scenario(), **adj)}))


def test_fcff_missing_terminal_fields_rejected():
    data = {k: v for k, v in fcff_scenario().items()
            if k not in ("next_flow", "terminal_growth")}
    with pytest.raises(ValueError, match="next_flow"):
        vc.calc(dict(fcff_payload(), scenarios={"错": data}))


def test_equity_invalid_inputs_rejected():
    with pytest.raises(ValueError, match="不可为负"):
        vc.equity(10, .1, [-.1, .2], 11)
    with pytest.raises(ValueError, match="不可为负"):
        vc.equity(10, .1, [.1, .2], -1)
    with pytest.raises(ValueError):
        vc.equity(10, 1.5, [.1], 11)
    with pytest.raises(ValueError):
        vc.equity(10, -.1, [.1], 11)
    with pytest.raises(ValueError):
        vc.equity(10, .1, [.1, float("nan")], 11)
    with pytest.raises(ValueError):
        vc.equity(0, .1, [.1], 11)
    with pytest.raises(ValueError):
        vc.equity(10, .1, [], 11)
    with pytest.raises(ValueError):
        vc.equity(10, .1, [.1] * 61, 11)
    with pytest.raises(ValueError):
        vc.equity(10, .1, .5, 11)
    with pytest.raises(ValueError):
        vc.calc(dict(equity_payload(), scenarios={"错": dict(equity_scenario(), rate=2)}))
    with pytest.raises(ValueError):
        vc.calc(dict(equity_payload(), scenarios={
            "错": dict(equity_scenario(), dividends=[])}))


@pytest.mark.parametrize("payload", [
    "not-a-dict",
    [1, 2],
    {"name": "x", "currency": "CNY", "price": 10, "model": "dcf", "scenarios": {"a": {}}},
    {"name": "x", "currency": "CNY", "price": 0, "model": "equity",
     "scenarios": {"a": equity_scenario()}},
    {"name": "x", "currency": "CNY", "price": -1, "model": "equity",
     "scenarios": {"a": equity_scenario()}},
    {"name": "x", "currency": "CNY", "price": 10, "model": "equity", "scenarios": {}},
    {"name": " ", "currency": "CNY", "price": 10, "model": "equity",
     "scenarios": {"a": equity_scenario()}},
    {"name": "x", "currency": "", "price": 10, "model": "equity",
     "scenarios": {"a": equity_scenario()}},
    {"name": "x", "currency": "CNY", "price": 10, "model": "equity",
     "scenarios": {"a": equity_scenario()}, "extra": 1},
    {"name": "x", "currency": "CNY", "price": 10, "model": "equity", "scenarios": {"a": "no"}},
    {"name": "x", "currency": "CNY", "price": 10, "model": "equity", "scenarios": {"a": {}}},
    {"name": "x", "currency": "CNY", "price": 10, "model": "eps",
     "scenarios": {"a": eps_base(), **{f"s{i}": eps_base() for i in range(30)}}},
])
def test_payload_invalid_rejected(payload):
    with pytest.raises(ValueError):
        vc.calc(payload)


def test_no_root_returns_none_not_fabricated():
    out = vc.calc(bank_payload(price=1e12))["results"]["示例"]
    assert out["required_roe"] is None
    json.dumps(out, allow_nan=False)
    out2 = vc.calc(eps_payload(price=1e12))["results"]["基准"]
    assert out2["required_growth"] is None
    json.dumps(out2, allow_nan=False)


def test_unique_rejects_duplicate_keys():
    with pytest.raises(ValueError, match="重复"):
        vc.unique([("a", 1), ("a", 2)])
    assert vc.unique([("a", 1)]) == {"a": 1}


# ---------------------------------------------------------------------------
# 回代校验
# ---------------------------------------------------------------------------
def test_back_substitution_and_price_equals_value():
    for obj in vc.sample():
        results = vc.calc(obj)["results"]
        for label, out in results.items():
            if "irr" in out and out["irr"] is not None:
                n = len(out["dividends"])
                assert vc.pv(out["dividends"], out["irr"]) \
                    + out["exit_price"] / (1 + out["irr"]) ** n == pytest.approx(obj["price"])
            # 价格=价值时 margin=0、upside=0
            hit = vc.calc(dict(obj, price=out["value"]))["results"][label]
            assert hit["margin"] == pytest.approx(0, abs=1e-9)
            assert hit["upside"] == pytest.approx(0, abs=1e-9)
            if "required_next_flow" in hit:
                assert hit["required_next_flow"] == pytest.approx(
                    obj["scenarios"][label]["next_flow"], abs=1e-7)
            if "required_roe" in hit:
                assert hit["required_roe"] == pytest.approx(
                    obj["scenarios"][label]["roe"], abs=1e-7)
            scenario = obj["scenarios"][label]
            if "required_growth" in hit and isinstance(scenario["growth"], (int, float)):
                assert vc.eps(obj["price"], dict(scenario, growth=out["required_growth"]))[
                    "value"] == pytest.approx(obj["price"], abs=1e-6)
            if "required_pe" in out:
                assert vc.eps(obj["price"], dict(scenario, pe=out["required_pe"]))[
                    "value"] == pytest.approx(obj["price"], abs=1e-6)
            if "required_pb" in out:
                assert vc.bank(obj["price"], dict(scenario, pb=out["required_pb"]))[
                    "value"] == pytest.approx(obj["price"], abs=1e-6)


def test_grid_base_cell_matches_value_for_all_samples():
    for obj in vc.sample():
        if obj["model"] not in ("eps", "bank"):
            continue
        for label, out in vc.calc(obj)["results"].items():
            assert out["grid"]["+0pp"]["1.0x"] == out["value"], (obj["model"], label)


# ---------------------------------------------------------------------------
# 稳态 PB–ROE 辅助
# ---------------------------------------------------------------------------
def test_pb_roe_helpers_and_applicability():
    value = vc.pb_roe_value(roe=.12, ke=.10, g=.03, bps=10)
    assert value / 10 == pytest.approx((.12 - .03) / (.10 - .03))
    assert value / 10 == pytest.approx(1.2857142857142856)
    assert value == pytest.approx(12.857142857142854)
    # 与文档示例一致：现价 10 → 安全边际 22.22%，20% 观察价 10.29
    priced = vc.prices(value, 10)
    assert priced["margin"] == pytest.approx(0.2222222222222222)
    assert priced["bands"]["20%"] == pytest.approx(10.285714285714285)
    # 反求
    assert vc.implied_roe(pb=1.0, ke=.10, g=.03) == pytest.approx(.10)
    assert vc.implied_roe(pb=value / 10, ke=.10, g=.03) == pytest.approx(.12)
    assert vc.implied_growth(pb=value / 10, roe=.12, ke=.10) == pytest.approx(.03)
    # Ke<=g / ROE<=g / PB=1 / 非正 BPS 不适用
    with pytest.raises(ValueError, match="Ke > g"):
        vc.pb_roe_value(roe=.12, ke=.03, g=.03, bps=10)
    with pytest.raises(ValueError, match="Ke > g"):
        vc.pb_roe_value(roe=.12, ke=.02, g=.03, bps=10)
    with pytest.raises(ValueError, match="ROE > g"):
        vc.pb_roe_value(roe=.03, ke=.10, g=.03, bps=10)
    with pytest.raises(ValueError, match="ROE > g"):
        vc.pb_roe_value(roe=.02, ke=.10, g=.03, bps=10)
    with pytest.raises(ValueError):
        vc.pb_roe_value(roe=.12, ke=.10, g=.03, bps=0)
    with pytest.raises(ValueError):
        vc.pb_roe_value(roe=float("nan"), ke=.10, g=.03, bps=10)
    with pytest.raises(ValueError):
        vc.implied_growth(pb=1.0, roe=.12, ke=.10)
    with pytest.raises(ValueError):
        vc.implied_roe(pb=1.0, ke=.03, g=.03)
    with pytest.raises(ValueError):
        vc.implied_roe(pb=-1.0, ke=.10, g=.03)


# ---------------------------------------------------------------------------
# 示例渲染与薄 CLI
# ---------------------------------------------------------------------------
def test_sample_calc_render_keys():
    items = vc.sample()
    assert len(items) == 4
    rendered = "\n".join(vc.render(vc.calc(item)) for item in items)
    assert "美的" in rendered and "虚构银行" in rendered and "FCFF" in rendered
    assert "8% →" in rendered and "20% →" in rendered


def _run_cli(args, stdin: bytes | None = None):
    return subprocess.run([sys.executable, str(CLI), *args], input=stdin,
                          capture_output=True)


def test_cli_check_and_demo():
    proc = _run_cli(["check"])
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "通过" in proc.stdout.decode("utf-8")

    demo = _run_cli(["demo"])
    assert demo.returncode == 0, demo.stderr.decode("utf-8", "replace")
    text = demo.stdout.decode("utf-8")
    assert "美的" in text and "情景" in text

    demo_json = _run_cli(["demo", "--json"])
    assert demo_json.returncode == 0
    rows = json.loads(demo_json.stdout.decode("utf-8"))
    assert len(rows) == 4 and rows[0]["model"] == "eps"


def test_cli_calc_stdin_and_file(tmp_path):
    payload = eps_payload()
    data = json.dumps([payload], ensure_ascii=False).encode("utf-8")
    proc = _run_cli(["calc", "-", "--json"], stdin=data)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    rows = json.loads(proc.stdout.decode("utf-8"))
    assert rows[0]["results"]["基准"]["value"] == pytest.approx(85.66168350841407)

    path = tmp_path / "input.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    proc2 = _run_cli(["calc", str(path)])
    assert proc2.returncode == 0, proc2.stderr.decode("utf-8", "replace")
    assert "85.66" in proc2.stdout.decode("utf-8")


def test_cli_invalid_returns_nonzero(tmp_path):
    bad = eps_payload()
    bad["scenarios"]["基准"]["payout"] = 70
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    proc = _run_cli(["calc", str(path)])
    assert proc.returncode != 0
    err = proc.stderr.decode("utf-8", "replace")
    assert "未完成" in err and "payout" in err

    # NaN 字面量同样拒绝
    nan_payload = '{"name":"x","currency":"CNY","price":NaN,"model":"eps","scenarios":{}}'
    proc2 = _run_cli(["calc", "-"], stdin=nan_payload.encode("utf-8"))
    assert proc2.returncode != 0
    assert "NaN" in proc2.stderr.decode("utf-8", "replace")

    # 缺失文件 / 非 JSON / 空数组均非零退出
    assert _run_cli(["calc", str(tmp_path / "missing.json")]).returncode != 0
    assert _run_cli(["calc", "-"], stdin=b"not json").returncode != 0
    assert _run_cli(["calc", "-"], stdin=b"[]").returncode != 0
    # 未知子命令非零退出
    assert _run_cli(["ask", "x"]).returncode != 0
