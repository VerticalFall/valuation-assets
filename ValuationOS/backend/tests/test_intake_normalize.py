# -*- coding: utf-8 -*-
"""研究输入结构化：整句→合法代码、待核实回退、market/deliverables 白名单、focus 清洗。"""
from __future__ import annotations

import json

from app.services import intake


def _params(session: dict, answers: dict) -> dict:
    return intake.answers_to_params(session, answers)


def test_whole_sentence_to_clean_code_and_market():
    p = _params(
        {"company": "苹果", "market": "美股", "code": ""},
        {"market": "自动识别（Agent 核实）", "code": "是，AAPL（纳斯达克），无类别歧义。",
         "mode": "quick"},
    )
    assert p["code"] == "AAPL"
    assert p["market"] == "美股"

    p = _params(
        {"company": "美的集团", "market": "", "code": ""},
        {"market": "以 A 股（深交所）为主市场，H 股仅作可比与折价参考。",
         "code": "000333.SZ，人民币计价，A 股普通股。"},
    )
    assert p["code"] == "000333.SZ"
    assert p["market"] == "A股"

    p = _params(
        {"company": "贵州茅台", "market": "", "code": ""},
        {"market": "A股（上交所）。", "code": "600519.SH（上交所主板 A 股，人民币普通股）。"},
    )
    assert p["code"] == "600519.SH"
    assert p["market"] == "A股"


def test_hk_ks_and_market_inference_from_code():
    # 港股裸代码（来自联想选择，如 00700）补 .HK；市场按代码推断
    p = _params({"company": "腾讯控股", "market": "", "code": "00700"},
                {"market": "自动识别", "code": ""})
    assert p["code"] == "00700.HK"
    assert p["market"] == "港股"

    p = _params({"company": "三星电子", "market": "", "code": ""},
                {"code": "000660.KS", "market": "自动识别"})
    assert p["code"] == "000660.KS"
    assert p["market"] == "韩股"

    p = _params({"company": "苹果", "market": "", "code": ""},
                {"code": "AAPL", "market": "自动识别"})
    assert p["code"] == "AAPL"
    assert p["market"] == "美股"


def test_unextractable_code_becomes_pending():
    for raw in ("待核实（Agent 按市场核实）", "是，按市场核实", "请帮我研究一下", "确认"):
        p = _params({"company": "某公司", "market": "", "code": ""}, {"code": raw})
        assert p["code"] == "待核实"
    p = _params({"company": "某公司", "market": "", "code": ""},
                {"code": "是", "market": "是，按市场核实"})
    assert p["code"] == "待核实"
    assert p["market"] == "自动识别"


def test_market_whitelist():
    assert intake.normalize_market("是，按美股（NASDAQ）研究，美元计价、US GAAP 口径。") == "美股"
    assert intake.normalize_market("A股（上交所）。") == "A股"
    assert intake.normalize_market("港股，港交所主板") == "港股"
    assert intake.normalize_market("韩国交易所 KOSPI 上市") == "韩股"
    assert intake.normalize_market("自动识别（Agent 核实）") == "自动识别"
    assert intake.normalize_market("随便写点") == "自动识别"
    assert intake.normalize_market("是") == "自动识别"
    assert set(intake.MARKET_WHITELIST) == {"A股", "港股", "美股", "韩股", "自动识别"}
    # answers_to_params 的最终 market 一定落在白名单内
    for raw in ("是", "随便写点", "按市场核实", "NASDAQ 风格"):
        p = _params({"company": "X", "market": "", "code": "待核实"}, {"market": raw})
        assert p["market"] in intake.MARKET_WHITELIST


def test_market_answer_priority_over_code_inference():
    # 显式答案优先；自动识别时才按代码推断
    p = _params({"company": "X", "market": "", "code": ""}, {"market": "A股", "code": "AAPL"})
    assert p["market"] == "A股"
    p = _params({"company": "X", "market": "", "code": ""}, {"market": "自动识别", "code": "AAPL"})
    assert p["market"] == "美股"


def test_deliverables_whitelist_and_text_report_required():
    assert intake.normalize_deliverables("是", "quick") == ["文字报告", "Excel 模型", "图表仪表盘"]
    assert intake.normalize_deliverables("是", "full") == [
        "文字报告", "Excel 模型", "图表仪表盘", "PDF"]
    assert intake.normalize_deliverables("文字报告 + Excel 模型 + 图表仪表盘。", "quick") == [
        "文字报告", "Excel 模型", "图表仪表盘"]
    assert intake.normalize_deliverables("文字报告，不含 PDF", "full") == ["文字报告"]
    junk = intake.normalize_deliverables("乱七八糟", "quick")
    assert "文字报告" in junk
    assert all(item in intake.DELIVERABLE_WHITELIST for item in junk)
    p = _params({"company": "X"}, {"deliverables": "Excel 模型"})
    assert p["deliverables"][0] == "文字报告"


def test_focus_cutoff_cleaned_and_bounded():
    p = _params({"company": "X"}, {"focus": "第一行\n第二行\n\n第三行"})
    assert "\n" not in p["focus"]
    assert p["focus"] == "第一行 第二行 第三行"

    p = _params({"company": "X"}, {"focus": "重点" + "长" * 1000})
    assert len(p["focus"]) <= intake.FOCUS_MAX_LEN

    p = _params({"company": "X"}, {"focus": "分红", "cutoff": "截至2025年报\n第二行"})
    assert "\n" not in p["focus"]
    assert "分红" in p["focus"]
    assert "数据截止口径" in p["focus"]

    # 确认词不写入 focus
    p = _params({"company": "X"}, {"focus": "是"})
    assert p["focus"] == intake.FOCUS_DEFAULT


def test_confirmation_resolves_to_question_recommend():
    session = {
        "company": "苹果",
        "market": "",
        "code": "",
        "questions": json.dumps([
            {"key": "code", "title": "代码", "body": "", "recommend": "是，AAPL（纳斯达克）。"},
            {"key": "market", "title": "市场", "body": "", "recommend": "按美股（NASDAQ）研究。"},
        ], ensure_ascii=False),
    }
    p = _params(session, {"code": "是", "market": "确认"})
    assert p["code"] == "AAPL"
    assert p["market"] == "美股"


def test_no_sentence_leaks_into_structured_fields():
    p = _params(
        {"company": "美的集团", "market": "", "code": ""},
        {
            "market": "是，按美股（NASDAQ）研究，美元计价、US GAAP 口径。",
            "code": "是，AAPL（纳斯达克），无类别歧义。",
            "focus": "是",
            "deliverables": "是",
            "cutoff": "是",
        },
    )
    assert p["code"] == "AAPL"
    assert p["market"] == "美股"
    assert p["focus"] == intake.FOCUS_DEFAULT
    assert "数据截止口径" not in p["focus"]
    assert all(item in intake.DELIVERABLE_WHITELIST for item in p["deliverables"])
