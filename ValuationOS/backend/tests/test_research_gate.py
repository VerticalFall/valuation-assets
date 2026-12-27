# -*- coding: utf-8 -*-
"""发布前核验闸门：新任务完成时本地审计，blocked/实质 review 不得显示普通成功。

全部用合成目录/假进程；不联网、不启动真实模型。
"""
from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from app.services import reports_index as ri
from app.services import research_jobs as jobs

REPORT = "2026-12-09"
BODY = """# 示例
价格日：2026-12-09
现价：8.00
基准价值：10.00
安全边际：20.0%
评级：观察
"""


def _valid():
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


_DELIVERY_OK = {"complete": True, "checks": []}
_AUDIT_PASSED = {"status": "passed", "issues": []}
_AUDIT_BLOCKED = {"status": "blocked", "issues": [
    {"code": "stale_price", "level": "blocked", "message": "价格待更新，价格日距报告日超过 5 天"}]}
_AUDIT_REVIEW = {"status": "review", "issues": [
    {"code": "legacy", "level": "review", "message": "旧稿无 research.json"},
    {"code": "export_missing", "level": "review", "message": "正文未提取到 rating，请核对"}]}
_AUDIT_LEGACY_ONLY = {"status": "review", "issues": [
    {"code": "legacy", "level": "review", "message": "旧稿无 research.json，仅按正文提取"}]}


def test_classify_gate_blocked_and_review_not_plain_success():
    ok = _DummyJob()
    md = ["报告.md"]
    # 无 audit / passed → 保持 succeeded
    assert jobs._classify_job(ok, md, _DELIVERY_OK)[0] == "succeeded"
    assert jobs._classify_job(ok, md, _DELIVERY_OK, audit=_AUDIT_PASSED)[0] == "succeeded"
    # 仅 legacy 的 review 属信息性提示 → 仍 succeeded
    assert jobs._classify_job(ok, md, _DELIVERY_OK, audit=_AUDIT_LEGACY_ONLY)[0] == "succeeded"
    # 交付齐全但 blocked → partial + 明确“核验阻断：…”
    status, error = jobs._classify_job(ok, md, _DELIVERY_OK, audit=_AUDIT_BLOCKED)
    assert status == "partial"
    assert error.startswith("核验阻断：") and "价格待更新" in error
    # 无可保留产物 → failed（同样带核验阻断）
    status, error = jobs._classify_job(ok, [], _DELIVERY_OK, audit=_AUDIT_BLOCKED)
    assert status == "failed" and error.startswith("核验阻断：")
    # 非 legacy 的 review → partial + “待复核：…”
    status, error = jobs._classify_job(ok, md, _DELIVERY_OK, audit=_AUDIT_REVIEW)
    assert status == "partial"
    assert error.startswith("待复核：") and "正文未提取到 rating" in error
    # 交付未齐优先于核验闸门，报错口径不混淆
    incomplete = {"complete": False, "checks": [{"label": "PDF", "file": None, "error": "缺少 .pdf"}]}
    status, error = jobs._classify_job(ok, md, incomplete, audit=_AUDIT_BLOCKED)
    assert status == "partial" and error.startswith("交付未齐：")


def test_classify_gate_does_not_override_cancel_quota_max_turns():
    md = ["报告.md"]
    canceled = _DummyJob(canceled=True)
    assert jobs._classify_job(canceled, md, _DELIVERY_OK, audit=_AUDIT_BLOCKED)[0] == "canceled"
    quota = _DummyJob(result_text="You hit your usage limit", exit_code=1)
    assert jobs._classify_job(quota, md, _DELIVERY_OK, audit=_AUDIT_BLOCKED)[0] == "paused"
    max_turns = _DummyJob(subtype="error_max_turns", exit_code=1, result_text="error")
    status, error = jobs._classify_job(max_turns, md, _DELIVERY_OK, audit=_AUDIT_BLOCKED)
    assert status == "partial" and "继续研究" in error and not error.startswith("核验阻断")


def _write_out(out, *, blocked: bool = False):
    out.mkdir(parents=True, exist_ok=True)
    (out / "报告.md").write_text(BODY, encoding="utf-8")
    data = _valid()
    if blocked:
        data["price_date"] = "2026-03-16"
        data["margin"] = None  # 价格日过期时复算不出安全边际；仍应 blocked
    (out / "research.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _params(out):
    return {
        "company": "宁德时代", "code": "300750", "market": "A股", "focus": "测试",
        "deliverables": ["文字报告"], "mode": "full", "audit_version": 1,
        "report_date": REPORT, "out_dir": str(out),
    }


def test_audit_out_dir_passed_and_blocked(tmp_path):
    good = tmp_path / "good" / "300750-2026-12-09"
    _write_out(good)
    audit = jobs._audit_out_dir(good, _params(good))
    assert audit and audit["status"] == "passed", audit
    bad = tmp_path / "bad" / "300750-2026-12-09"
    _write_out(bad, blocked=True)
    audit = jobs._audit_out_dir(bad, _params(bad))
    assert audit and audit["status"] == "blocked", audit
    assert any(i["code"] in ("stale_price", "export_conflict") for i in audit["issues"])
    # 无 MD 目录不产生 audit
    empty = tmp_path / "empty" / "300750-2026-12-09"
    empty.mkdir(parents=True)
    assert jobs._audit_out_dir(empty, _params(empty)) is None


def _run_fake(tmp_path, monkeypatch, *, blocked: bool, audit_version: bool = True):
    out = tmp_path / ("blocked" if blocked else "passed") / "300750-2026-12-09"
    _write_out(out, blocked=blocked)
    params = _params(out)
    if not audit_version:
        params.pop("audit_version")
    updates: list[dict] = []
    monkeypatch.setattr(jobs, "_update", lambda jid, **fields: updates.append(fields))
    monkeypatch.setattr(jobs, "get_job",
                        lambda jid: {"id": jid, "status": "queued", "output_dir": str(out)})
    monkeypatch.setattr(jobs, "get_settings", lambda: SimpleNamespace(
        out_root=tmp_path, buffett_skill_dir=tmp_path, research_timeout_min=120,
        max_concurrent_research=1, default_research_mode="quick"))
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_report_ready_seen", set())
    monkeypatch.setattr(jobs, "REPORT_WATCH_INTERVAL_S", 0.01)
    monkeypatch.setattr(ri, "scan_all", lambda: None)

    class FakeProcessJob:
        def __init__(self, jid, workdir, **_kwargs):
            self.job_id = jid
            self.workdir = workdir
            self.canceled = False
            self.error = None
            self.result_text = ""
            self.result_subtype = "success"
            self.exit_code = 0
            self.max_turns = None
            self.session_id = None
            self.usage = None

        def emit(self, *_a, **_k):
            return None

        def run(self, _prompt):
            time.sleep(0.02)

        def tail_text(self, limit: int = 6000) -> str:
            return ""

    monkeypatch.setattr(jobs, "ProcessJob", FakeProcessJob)
    job_id = f"job-gate-{blocked}-{audit_version}"
    jobs._run(job_id, "prompt", out, params)
    return updates[-1]


def test_run_gate_blocks_bad_audit_and_allows_passed(tmp_path, monkeypatch):
    bad = _run_fake(tmp_path, monkeypatch, blocked=True)
    assert bad["status"] == "partial"
    assert bad["error"].startswith("核验阻断：")
    good = _run_fake(tmp_path, monkeypatch, blocked=False)
    assert good["status"] == "succeeded"
    assert not (good.get("error") or "").startswith("核验阻断")


def test_run_gate_skipped_without_audit_version(tmp_path, monkeypatch):
    # 旧任务/无 audit_version 的合成任务维持原状态语义（blocked 目录也仍 succeeded）
    legacy_run = _run_fake(tmp_path, monkeypatch, blocked=True, audit_version=False)
    assert legacy_run["status"] == "succeeded"
