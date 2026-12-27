# -*- coding: utf-8 -*-
"""快速研究模式：prompt 预算、回合/思考档参数、状态判定与 intake 透传。"""
from __future__ import annotations

from pathlib import Path

from app.services import intake
from app.services import research_jobs as jobs
from app.services.agent_runner import ProcessJob


def _params(mode: str) -> dict:
    return {
        "company": "贵州茅台",
        "code": "600519.SH",
        "market": "A股",
        "focus": "检查分红可持续性",
        "deliverables": ["文字报告", "Excel 模型", "图表仪表盘"],
        "report_date": "2026-12-08",
        "mode": mode,
    }


def test_quick_prompt_has_time_budget_and_no_installs(tmp_path):
    out_dir = tmp_path / "out"
    workdir = tmp_path / "work"
    prompt = jobs.build_prompt(_params("quick"), out_dir, workdir)
    assert "快速研究执行器" in prompt
    assert "目标 10 分钟" in prompt
    assert f"最多 {jobs.QUICK_MAX_TURNS} 个回合" in prompt
    assert "禁止启动后台任务" in prompt
    assert "禁止 pip / npm 安装" in prompt
    assert 'mode 填 "quick"' in prompt
    assert "最小必填" in prompt and "dcf_weight=0" in prompt
    assert "{{" not in prompt


def test_full_prompt_is_the_complete_research(tmp_path):
    prompt = jobs.build_prompt(_params("full"), tmp_path / "out", tmp_path / "work")
    assert "巴菲特框架完整研究" in prompt
    assert "快速研究执行器" not in prompt
    assert 'mode 填 "full"' in prompt
    assert "本次为完整模式" in prompt


def test_full_prompt_md_first_and_no_temp_installs(tmp_path):
    params = _params("full")
    params["deliverables"] = ["文字报告"]
    prompt = jobs.build_prompt(params, tmp_path / "out", tmp_path / "work")
    # 文字报告先行 + 修订同步 + 交付物范围 + 禁止临时安装
    assert "文字研究报告" in prompt
    assert "禁止把 MD 拖到最后" in prompt
    assert "修订记录" in prompt and "版本" in prompt
    assert "仅生成清单内项目" in prompt
    assert "禁止临时 pip" in prompt
    assert "交付物：文字报告" in prompt
    assert "PDF" not in prompt.split("交付物：", 1)[1].split("\n", 1)[0]
    assert "{{" not in prompt


def test_quick_prompt_text_only_skips_excel_dashboard(tmp_path):
    params = _params("quick")
    params["deliverables"] = ["文字报告"]
    prompt = jobs.build_prompt(params, tmp_path / "out", tmp_path / "work")
    assert "仅含文字报告" in prompt
    assert "交付物：文字报告" in prompt


def test_intake_mode_propagates_and_quick_skips_pdf():
    session = {"company": "测试公司", "market": "A股", "code": "600000"}
    quick = intake.answers_to_params(session, {"mode": "quick"})
    assert quick["mode"] == "quick"
    assert "PDF" not in quick["deliverables"]
    assert "文字报告" in quick["deliverables"]

    full = intake.answers_to_params(session, {"mode": "full"})
    assert full["mode"] == "full"
    assert "PDF" in full["deliverables"]

    # “仅文字报告”预设（full 深度 + 只交付 MD）必须被后端接受
    text_only = intake.answers_to_params(
        session, {"mode": "full", "deliverables": "文字报告"})
    assert text_only["mode"] == "full"
    assert text_only["deliverables"] == ["文字报告"]


def test_argv_includes_turn_and_effort_limits(tmp_path):
    job = ProcessJob("j-argv", tmp_path, timeout_min=12, max_turns=45, effort="low")
    argv = job.build_argv(["claude"])
    assert argv[argv.index("--max-turns") + 1] == "45"
    assert argv[argv.index("--effort") + 1] == "low"
    full = ProcessJob("j-full", tmp_path / "f", timeout_min=120)
    assert "--max-turns" not in full.build_argv(["claude"])
    assert "--effort" not in full.build_argv(["claude"])


class _DummyJob:
    def __init__(self, *, canceled=False, error=None, result_text="", subtype="success",
                 exit_code=0, max_turns=45, tail=""):
        self.canceled = canceled
        self.error = error
        self.result_text = result_text
        self.result_subtype = subtype
        self.exit_code = exit_code
        self.max_turns = max_turns
        self._tail = tail

    def tail_text(self, limit: int = 6000) -> str:
        return self._tail


def test_classify_max_turns_stays_resumable():
    job = _DummyJob(subtype="error_max_turns", exit_code=1, result_text="error")
    status, error = jobs._classify_job(job, ["a.md"])
    assert status == "partial"
    assert "继续研究" in (error or "")
    status, _ = jobs._classify_job(job, [])
    assert status == "failed"


def test_classify_quota_and_success():
    quota = _DummyJob(result_text="You hit your usage limit", exit_code=1)
    assert jobs._classify_job(quota, ["a.md"])[0] == "paused"
    ok = _DummyJob(exit_code=0)
    assert jobs._classify_job(ok, ["a.md"])[0] == "succeeded"
    timeout = _DummyJob(exit_code=-1, error="任务超时，终止进程")
    status, error = jobs._classify_job(timeout, ["a.md"])
    assert status == "partial" and "继续研究" in (error or "")
