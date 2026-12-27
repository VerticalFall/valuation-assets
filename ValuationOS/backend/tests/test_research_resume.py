# -*- coding: utf-8 -*-
"""研究任务续跑：额度识别、事件序号续接、续跑 prompt 与状态 CAS。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.main import app
from app.routers import research as research_router
from app.services import research_jobs as jobs
from app.services.agent_runner import ProcessJob


def test_quota_failure_patterns():
    assert jobs.is_quota_failure("API Error: 429 Too Many Requests")
    assert jobs.is_quota_failure("You have hit your usage limit. It will reset at 3pm.")
    assert jobs.is_quota_failure("credit balance is too low")
    assert jobs.is_quota_failure("当前账号额度已用尽")
    assert not jobs.is_quota_failure("process exited with code 1")
    assert not jobs.is_quota_failure("")


def test_resume_prompt_lists_existing_artifacts(tmp_path):
    out_dir = tmp_path / "out"
    workdir = tmp_path / "work"
    out_dir.mkdir()
    workdir.mkdir()
    (out_dir / "宇通客车-研究.md").write_text("partial", encoding="utf-8")
    (out_dir / "600066-估值模型.xlsx").write_text("x", encoding="utf-8")
    (workdir / "_run_summary.json").write_text("{}", encoding="utf-8")

    prompt = jobs.build_resume_prompt(
        {
            "company": "宇通客车",
            "code": "600066.SH",
            "market": "A股",
            "focus": "检查分红可持续性",
            "deliverables": ["文字报告", "Excel 模型"],
            "report_date": "2026-12-08",
        },
        out_dir,
        workdir,
    )
    assert "_run_summary.json" in prompt
    assert "宇通客车" in prompt
    assert "不要重复已经完成的研究和文件" in prompt
    assert "宇通客车-研究.md" in prompt
    assert "600066-估值模型.xlsx" in prompt


def test_event_seq_continues_after_resume(tmp_path):
    job = ProcessJob("j1", tmp_path, timeout_min=1, resume_session_id="sid-123")
    with job.events_path.open("w", encoding="utf-8") as f:
        for seq in (1, 2, 7):
            f.write(json.dumps({"seq": seq, "kind": "status", "summary": "old"}, ensure_ascii=False) + "\n")
    job._init_seq()
    job.emit("status", "resume")
    last = json.loads(job.events_path.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert last["seq"] == 8


class _FakeCursor:
    def __init__(self, rowcount: int):
        self.rowcount = rowcount


class _FakeConn:
    def __init__(self, rowcount: int):
        self.rowcount = rowcount

    def execute(self, *_args, **_kwargs):
        return _FakeCursor(self.rowcount)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _paused_row(tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    return {
        "id": "job-1",
        "status": "paused",
        "session_id": "sid-abc",
        "output_dir": str(out_dir),
        "params": {"company": "宇通客车", "code": "600066.SH", "market": "A股",
                   "deliverables": ["文字报告"], "report_date": "2026-12-08"},
    }


def test_resume_job_cas_and_session_handoff(tmp_path, monkeypatch):
    row = _paused_row(tmp_path)
    monkeypatch.setattr(jobs, "get_job", lambda job_id: row)
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs.db, "connect", lambda: _FakeConn(1))
    captured: dict = {}

    class FakeThread:
        def __init__(self, target=None, args=(), **_kwargs):
            captured["target"] = target
            captured["args"] = args

        def start(self):
            return None

    monkeypatch.setattr(jobs.threading, "Thread", FakeThread)

    result = jobs.resume_job("job-1")
    assert result is not None
    assert captured["target"] is jobs._run
    assert captured["args"][0] == "job-1"
    assert captured["args"][4] == "sid-abc"  # resume_session_id 透传


def test_resume_job_conflict_when_cas_fails(tmp_path, monkeypatch):
    row = _paused_row(tmp_path)
    monkeypatch.setattr(jobs, "get_job", lambda job_id: row)
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs.db, "connect", lambda: _FakeConn(0))
    monkeypatch.setattr(jobs.threading, "Thread",
                        lambda *a, **k: type("T", (), {"start": lambda self: None})())
    assert jobs.resume_job("job-1") is None


def test_resume_job_refuses_running(tmp_path, monkeypatch):
    row = _paused_row(tmp_path)
    row["status"] = "running"
    monkeypatch.setattr(jobs, "get_job", lambda job_id: row)
    assert jobs.resume_job("job-1") is None


def test_resume_endpoint_status_codes(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(research_router.research_jobs, "get_job",
                        lambda job_id: {"id": job_id, "status": "paused"})
    monkeypatch.setattr(research_router.research_jobs, "resume_job",
                        lambda job_id: {"id": job_id, "status": "queued"})
    assert client.post("/api/research/jobs/x/resume").status_code == 200

    monkeypatch.setattr(research_router.research_jobs, "resume_job", lambda job_id: None)
    assert client.post("/api/research/jobs/x/resume").status_code == 409

    monkeypatch.setattr(research_router.research_jobs, "get_job", lambda job_id: None)
    assert client.post("/api/research/jobs/x/resume").status_code == 404
