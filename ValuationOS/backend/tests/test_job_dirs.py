# -*- coding: utf-8 -*-
"""create_job：API 直连二次规范化、安全目录名、同日同代码目录去冲突（不启动真实 CLI）。"""
from __future__ import annotations

from datetime import date as real_date
from types import SimpleNamespace

from app.services import reports_index
from app.services import research_jobs as jobs


class _FakeConn:
    def execute(self, *_args, **_kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _FakeDate:
    @staticmethod
    def today():
        return real_date(2026, 12, 9)


def _setup(tmp_path, monkeypatch) -> list[tuple]:
    launched: list[tuple] = []

    class FakeThread:
        def __init__(self, target=None, args=(), **_kwargs):
            self.target = target
            self.args = args

        def start(self):
            launched.append(self.args)

    monkeypatch.setattr(jobs, "db", SimpleNamespace(connect=lambda: _FakeConn()))
    monkeypatch.setattr(jobs, "threading", SimpleNamespace(Thread=FakeThread))
    monkeypatch.setattr(jobs, "jobs_root", lambda: tmp_path / "jobs")
    monkeypatch.setattr(jobs, "get_job", lambda job_id: {"id": job_id})
    monkeypatch.setattr(jobs, "date", _FakeDate)
    monkeypatch.setattr(
        jobs,
        "get_settings",
        lambda: SimpleNamespace(
            out_root=tmp_path / "out",
            buffett_skill_dir=tmp_path / "skill",
            research_timeout_min=120,
            max_concurrent_research=1,
        ),
    )
    return launched


def test_create_job_normalizes_and_avoids_dir_conflict(tmp_path, monkeypatch):
    launched = _setup(tmp_path, monkeypatch)
    payload = {
        "company": "苹果",
        "code": "是，AAPL（纳斯达克），无类别歧义。",
        "market": "是，按美股（NASDAQ）研究，美元计价、US GAAP 口径。",
        "focus": "是",
        "deliverables": ["文字报告", "是"],
        "mode": "quick",
    }
    jobs.create_job(dict(payload))
    jobs.create_job(dict(payload))

    assert len(launched) == 2
    first, second = launched[0], launched[1]
    out1, out2 = first[2], second[2]
    params = first[3]

    assert params["code"] == "AAPL"
    assert params["market"] == "美股"
    assert params["focus"] == "无特别要求，按标准完整研究执行"
    assert params["deliverables"] == ["文字报告"]

    assert out1.name == "AAPL-2026-12-09"
    assert out2.name == "AAPL-2026-12-09-2"
    assert out1 != out2 and out1.exists() and out2.exists()
    assert "美股" in out1.parts

    m = reports_index.DIR_RE.match(out2.name)
    assert m and m.group("code") == "AAPL" and m.group("date") == "2026-12-09"


def test_create_job_junk_code_market_fallbacks(tmp_path, monkeypatch):
    launched = _setup(tmp_path, monkeypatch)
    jobs.create_job({"company": "某公司", "code": "请按市场核实", "market": "是"})
    out_dir, params = launched[0][2], launched[0][3]
    assert params["code"] == "待核实"
    assert params["market"] == "自动识别"
    assert out_dir.name == "待核实-2026-12-09"
    assert "待定" in out_dir.parts
    assert reports_index.DIR_RE.match(out_dir.name)


def test_dir_re_accepts_duplicate_suffix_without_polluting_code():
    for name in ("AAPL-2026-12-09", "AAPL-2026-12-09-2", "AAPL-2026-12-09-12"):
        m = reports_index.DIR_RE.match(name)
        assert m, name
        assert m.group("code") == "AAPL"
        assert m.group("date") == "2026-12-09"
    # 后缀放在代码侧时也仍可索引（保持旧目录兼容）
    m = reports_index.DIR_RE.match("AAPL-2-2026-12-09")
    assert m and m.group("code") == "AAPL-2"
