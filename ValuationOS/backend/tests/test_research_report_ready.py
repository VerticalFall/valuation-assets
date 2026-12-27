# -*- coding: utf-8 -*-
"""初稿早见：MD 首次出现 → 阶段事件 + 一次索引扫描；无 MD 不触发；监控随任务退出。

全部使用临时目录与 mock 进程，不启动真实研究、不访问网络。
"""
from __future__ import annotations

import threading
import time

import pytest

from app.services import reports_index
from app.services import research_jobs as jobs


class FakeJob:
    """最小 ProcessJob 替身：只记录 emit。"""

    def __init__(self, job_id: str):
        self.job_id = job_id
        self.events: list[dict] = []

    def emit(self, kind: str, summary: str = "", payload: dict | None = None) -> None:
        self.events.append({"kind": kind, "summary": summary, "payload": payload or {}})


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_report_ready_seen", set())
    yield


def _scan_counter(monkeypatch) -> list[int]:
    scans: list[int] = []
    monkeypatch.setattr(reports_index, "scan_all", lambda: scans.append(1))
    return scans


def test_no_md_does_not_trigger_event_or_scan(tmp_path, monkeypatch):
    scans = _scan_counter(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    (out / "估值模型.xlsx").write_bytes(b"x")  # 非 MD 不触发
    job = FakeJob("job-none")
    assert jobs._mark_report_ready(job, out) is None
    assert job.events == []
    assert scans == []
    assert not jobs._report_ready_path("job-none").exists()


def test_md_first_detected_once_event_and_scan(tmp_path, monkeypatch):
    scans = _scan_counter(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    md = out / "贵州茅台-600519.SH-巴菲特框架研究-2026-12-11.md"
    md.write_text("# 文字报告初稿", encoding="utf-8")

    job = FakeJob("job-first")
    first = jobs._mark_report_ready(job, out)
    assert first is not None and first["files"][0]["name"] == md.name
    assert [e["kind"] for e in job.events] == ["report_ready"]
    assert md.name in job.events[0]["summary"]
    assert len(scans) == 1
    marker = jobs._report_ready_path("job-first")
    assert marker.exists()

    # 再次探测（轮询/完成后的重复触发）不再 emit、不再扫描 —— 幂等
    assert jobs._mark_report_ready(job, out) is None
    assert len(job.events) == 1
    assert len(scans) == 1


def test_scan_failure_does_not_break_detection(tmp_path, monkeypatch):
    def _boom():
        raise RuntimeError("scan failed")

    monkeypatch.setattr(reports_index, "scan_all", _boom)
    out = tmp_path / "out"
    out.mkdir()
    (out / "稿.md").write_text("x", encoding="utf-8")
    job = FakeJob("job-scan-fail")
    info = jobs._mark_report_ready(job, out)
    assert info is not None
    assert [e["kind"] for e in job.events] == ["report_ready"]
    assert jobs._report_ready_path("job-scan-fail").exists()


def test_get_job_exposes_report_ready_fields(tmp_path, monkeypatch):
    scans = _scan_counter(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    first = out / "a-研究-2026-12-11.md"
    first.write_text("# v1", encoding="utf-8")
    jobs._mark_report_ready(FakeJob("job-api"), out)
    assert scans == [1]

    # 初稿文件清单以交付目录当前状态为准（后续修订/新增不丢）
    second = out / "b-研究-2026-12-11.md"
    second.write_text("# v2", encoding="utf-8")

    class _Cursor:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return dict(self._row)

    class _Conn:
        def __init__(self, row):
            self._row = row

        def execute(self, *_args, **_kwargs):
            return _Cursor(self._row)

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    row = {"id": "job-api", "params": "{}", "output_dir": str(out), "status": "running"}
    monkeypatch.setattr(jobs.db, "connect", lambda: _Conn(row))
    data = jobs.get_job("job-api")
    assert data["report_ready_at"]
    assert [f["name"] for f in data["report_ready_files"]] == [first.name, second.name]

    # 无标记的旧任务：字段存在但为空（API 兼容）
    other = {"id": "job-plain", "params": "{}", "output_dir": str(out), "status": "succeeded"}
    monkeypatch.setattr(jobs.db, "connect", lambda: _Conn(other))
    plain = jobs.get_job("job-plain")
    assert plain["report_ready_at"] is None and plain["report_ready_files"] == []


def test_watcher_exits_after_first_report(tmp_path, monkeypatch):
    scans = _scan_counter(monkeypatch)
    monkeypatch.setattr(jobs, "REPORT_WATCH_INTERVAL_S", 0.01)
    out = tmp_path / "out"
    out.mkdir()
    (out / "稿.md").write_text("x", encoding="utf-8")
    job = FakeJob("job-watch-once")
    stop = threading.Event()
    t = threading.Thread(target=jobs._watch_report_ready, args=(job, out, stop), daemon=True)
    t.start()
    t.join(timeout=2)
    assert not t.is_alive()
    assert [e["kind"] for e in job.events] == ["report_ready"]
    assert len(scans) == 1


def test_watcher_stops_on_flag_without_md(tmp_path, monkeypatch):
    scans = _scan_counter(monkeypatch)
    monkeypatch.setattr(jobs, "REPORT_WATCH_INTERVAL_S", 0.01)
    out = tmp_path / "out"
    out.mkdir()
    job = FakeJob("job-watch-stop")
    stop = threading.Event()
    t = threading.Thread(target=jobs._watch_report_ready, args=(job, out, stop), daemon=True)
    t.start()
    time.sleep(0.05)
    stop.set()
    t.join(timeout=2)
    assert not t.is_alive()
    assert job.events == [] and scans == []


def _run_with_fake_process(tmp_path, monkeypatch, *, canceled: bool, write_md: bool = True):
    """跑一次真实 _run 编排：FakeProcessJob 按场景写 MD/退出，验证早扫 + 终扫 + 监控退出。"""
    scans = _scan_counter(monkeypatch)
    monkeypatch.setattr(jobs, "REPORT_WATCH_INTERVAL_S", 0.01)
    out = tmp_path / "out"
    out.mkdir()
    job_id = "job-run"

    updates: list[dict] = []
    monkeypatch.setattr(jobs, "_update", lambda jid, **fields: updates.append(fields))
    monkeypatch.setattr(jobs, "get_job",
                        lambda jid: {"id": jid, "status": "queued", "output_dir": str(out)})

    class FakeProcessJob:
        def __init__(self, jid, workdir, **_kwargs):
            self.job_id = jid
            self.workdir = workdir
            self.canceled = False
            self.error = None
            self.result_text = ""
            self.result_subtype = "success"
            self.exit_code = 0 if write_md else 1
            self.max_turns = None
            self.session_id = None
            self.usage = None

        def emit(self, *_a, **_k):
            return None

        def run(self, _prompt):
            if write_md:
                (out / "公司-研究-2026-12-11.md").write_text("# 初稿", encoding="utf-8")
                # 等早期监控完成探测（最多 2s），避免并发调度造成偶发漏检
                deadline = time.time() + 2
                while time.time() < deadline and not jobs._report_ready_path(self.job_id).exists():
                    time.sleep(0.01)
            self.canceled = canceled
            if canceled:
                self.error = "用户取消"

        def tail_text(self, limit: int = 6000):
            return ""

    monkeypatch.setattr(jobs, "ProcessJob", FakeProcessJob)
    jobs._run(job_id, "prompt", out, {"mode": "full"})

    if write_md:
        assert jobs._report_ready_path(job_id).exists()
        assert len(scans) == 2  # 初稿一次 + 完成/退出后一次（扫描本身幂等）
    else:
        assert not jobs._report_ready_path(job_id).exists()
        assert scans == []
    status = updates[-1]["status"]
    expected = "canceled" if canceled else ("succeeded" if write_md else "failed")
    assert status == expected
    leaks = [t for t in threading.enumerate()
             if t.name == f"report-watch-{job_id}" and t.is_alive()]
    assert leaks == []


def test_run_early_scan_then_final_scan(tmp_path, monkeypatch):
    _run_with_fake_process(tmp_path, monkeypatch, canceled=False)


def test_run_canceled_stops_watcher(tmp_path, monkeypatch):
    _run_with_fake_process(tmp_path, monkeypatch, canceled=True)


def test_run_failure_stops_watcher_without_md(tmp_path, monkeypatch):
    _run_with_fake_process(tmp_path, monkeypatch, canceled=False, write_md=False)
