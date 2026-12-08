# -*- coding: utf-8 -*-
"""intake 确认单：静态回退与答案解析（不触网、不启动 CLI）。"""
from app.services import intake


def test_static_fallback_when_llm_fails(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("no cli")

    monkeypatch.setattr(intake, "run_claude_p", boom)
    questions, info = intake.generate_questions("贵州茅台")
    assert info["used"] is False
    assert 3 <= len(questions) <= 5
    keys = {q["key"] for q in questions}
    assert "market" in keys and "code" in keys
    assert all(q["recommend"] for q in questions)


def test_answers_to_params_mapping():
    session = {"company": "贵州茅台", "market": "", "code": ""}
    params = intake.answers_to_params(
        session,
        {
            "market": "A股",
            "code": "600519.SH",
            "focus": "分红可持续性",
            "deliverables": "文字报告、Excel 模型",
            "cutoff": "报告日取今日，财务数据取最新披露，价格取最近可得收盘",
        },
    )
    assert params["company"] == "贵州茅台"
    assert params["market"] == "A股"
    assert params["code"] == "600519.SH"
    assert params["focus"] == "分红可持续性"
    assert params["deliverables"] == ["文字报告", "Excel 模型"]


def test_answers_defaults_and_cutoff_note():
    session = {"company": "测试公司", "market": "港股", "code": "0700.HK"}
    params = intake.answers_to_params(session, {"cutoff": "截至 2025 年报"})
    assert params["market"] == "港股"
    assert params["code"] == "0700.HK"
    assert "数据截止口径" in params["focus"]
    assert "文字报告" in params["deliverables"]
