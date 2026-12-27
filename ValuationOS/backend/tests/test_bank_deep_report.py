# -*- coding: utf-8 -*-
"""银行 skill 深度 Excel 报告入口（P2 · 条目 6）：全部离线。

覆盖：confirm 必填/拒绝、未知标的 404、预检失败不建任务、out_dir 不覆盖（-2）、
prompt 占位符替换、收尾分类（无 xlsx→failed / rc0→succeeded / rc1→partial）、
不触发 reports_index、银行目录不在 reports 扫描根、取消/重启遗留处理。
"""
from __future__ import annotations

import contextlib
import json
from datetime import date as real_date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import db
from app import main as main_module
from app.services import reports_index, research_jobs
from app.services.bank import deep_report, store as bank_store

SHEETS = [
    "一图流", "投资者画像", "投资结论", "估值系统", "估值敏感性", "股息估值",
    "财务十年", "资产质量", "同业比较", "巴菲特框架", "数据与来源",
]


class _FakeDate:
    @staticmethod
    def today():
        return real_date(2026, 12, 25)


class _FakeThread:
    """记录线程参数但不执行（创建任务测试用）。"""

    def __init__(self, target=None, args=(), **_kwargs):
        self.target = target
        self.args = args

    def start(self):
        launched.append((self.target, self.args))


class _FakeConn:
    def execute(self, *_args, **_kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


launched: list[tuple] = []


def _settings(tmp: Path) -> SimpleNamespace:
    return SimpleNamespace(
        out_root=tmp / "research",
        bank_skill_dir=tmp / "skill",
        ai_provider="p-fake",
        research_timeout_min=120,
        max_concurrent_research=1,
        claude_model="",
        fast_model="",
    )


@pytest.fixture()
def env(tmp_path, monkeypatch):
    launched.clear()
    db_dir = tmp_path / "db"
    monkeypatch.setattr(db, "DATA_DIR", db_dir)
    monkeypatch.setattr(db, "DB_PATH", db_dir / "test.db")
    db.init_db()
    s = _settings(tmp_path)
    monkeypatch.setattr(deep_report, "get_settings", lambda: s)
    monkeypatch.setattr(research_jobs, "get_settings", lambda: s)
    monkeypatch.setattr(research_jobs, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(deep_report, "date", _FakeDate)
    monkeypatch.setattr(deep_report, "threading",
                        SimpleNamespace(Thread=_FakeThread))
    monkeypatch.setattr(deep_report.refresh, "_active", None)
    monkeypatch.setattr(deep_report.ai_providers, "preflight",
                        lambda provider_id=None, purpose="fast": {
                            "ok": True, "code": "ok", "message": "已就绪",
                            "provider_id": "p-fake", "provider_name": "Fake",
                            "model": "deepseek-flash"})
    monkeypatch.setattr(deep_report.ai_providers, "resolve_models",
                        lambda provider_id=None: {
                            "provider": {"id": "p-fake", "name": "Fake"},
                            "research_model": "deepseek-flash",
                            "fast_model": "deepseek-flash"})
    client = TestClient(main_module.app)
    return SimpleNamespace(client=client, tmp=tmp_path, monkeypatch=monkeypatch,
                           settings=s, out_root=tmp_path / "research")


def _seed_metrics(**over):
    row = {c: None for c in bank_store.METRIC_COLUMNS}
    row.update({
        "market": "CN", "code": "600036", "name": "招商银行", "category": "股份行",
        "currency": "CNY", "price": 44.09, "price_date": "2026-12-25",
        "market_cap": 1111943000000.0, "market_cap_cny": 1111943000000.0,
        "pb": 0.94, "pb_kind": "vendor", "pe": 7.27, "pe_kind": "ttm",
        "roe": 0.1344, "roe_basis": "加权ROE·2025年报（报告值，需可持续化）",
        "roe_latest": 0.101175, "roe_latest_basis": "加权ROE·2026三季报",
        "bps": 46.87, "eps": 4.57, "eps_annual": 5.70,
        "dps": 2.016, "payout_ratio": 0.3537, "dividend_yield": 0.0457,
        "report_period": "2026-09-30", "disclosure_date": "2026-10-31",
        "annual_report_period": "2025-12-31", "annual_disclosure_date": "2026-03-28",
        "npl_ratio": 0.94, "provision_coverage": 389.39, "cet1": 14.39, "nim": 1.82,
        "capital_adequacy": 18.65, "tier1": 16.89,
        "fin_currency": "CNY", "fx_quote_to_fin": 1.0,
        "pb_hist_median": 0.97, "pb_pct_5y": 0.4103,
        "stale": 0, "stale_reason": None,
        "sources_json": {"quote": {"source": "tencent:stock_zh_a_spot_tx",
                                   "price_date": "2026-12-25"},
                         "financial": {"interface": "stock_financial_analysis_indicator_em"},
                         "fetched_at": "2026-12-25T18:47:06+08:00"},
        "flags_json": ["pe_is_ttm"],
        "fetched_at": "2026-12-25T18:47:06+08:00",
    })
    row.update(over)
    bank_store.upsert_metrics(row)
    return row


def _jobs_rows():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY created_at, rowid")]


def _create(env, market="CN", code="600036", confirm=True):
    body = {"confirm": confirm}
    return env.client.post(f"/api/banks/{market}/{code}/deep-report", json=body)


def _no_semaphore(monkeypatch):
    monkeypatch.setattr(research_jobs, "_semaphore", lambda: contextlib.nullcontext())


class _RunJob:
    """测试用 ProcessJob：run() 时按 on_run 写产物。"""

    def __init__(self, job_id, workdir, *, timeout_min, model=None, provider_id=None, **_kw):
        self.job_id = job_id
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.timeout_min = timeout_min
        self.model = model
        self.provider_id = provider_id
        self.on_run = None
        self.canceled = False
        self.error = None
        self.exit_code = 0
        self.session_id = "sess-bank-1"
        self.usage = {"total_cost_usd": 0.0123}
        self.result_text = ""
        self.result_subtype = "success"
        self.tail = ""

    def run(self, prompt):
        if self.on_run:
            self.on_run(self)

    def tail_text(self, limit: int = 6000) -> str:
        return self.tail


# ---------------------------------------------------------------------------
# 入口校验
# ---------------------------------------------------------------------------
def test_confirm_required_and_create(env):
    # 缺少 body / confirm=false → 400；不建任务、不建目录
    r0 = env.client.post("/api/banks/CN/600036/deep-report")
    assert r0.status_code == 400 and "confirm" in r0.json()["detail"]
    r1 = _create(env, confirm=False)
    assert r1.status_code == 400
    assert _jobs_rows() == []
    assert not (env.out_root / "银行估值").exists()

    # 多余字段 → 422（extra=forbid）
    r2 = env.client.post("/api/banks/CN/600036/deep-report",
                         json={"confirm": True, "extra": 1})
    assert r2.status_code == 422
    assert _jobs_rows() == []

    # 非布尔 confirm（宽松转换曾把 "yes" 当 True → 真实建任务，F1）→ 422，绝不建任务/目录
    for bad in ("yes", "true", "on", 1, "1"):
        rb = env.client.post("/api/banks/CN/600036/deep-report", json={"confirm": bad})
        assert rb.status_code == 422, (bad, rb.status_code, rb.text)
    assert _jobs_rows() == []
    assert not (env.out_root / "银行估值").exists()

    # confirm=true → 202
    r = _create(env)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert body["job_id"] and len(body["job_id"]) == 12
    assert body["title"] == "招商银行（600036）银行估值深度研究"
    out_dir = Path(body["out_dir"])
    assert out_dir == env.out_root / "银行估值" / "600036-2026-12-25"
    assert out_dir.is_dir()
    assert body["ai_provider"] == "p-fake" and body["ai_model"] == "deepseek-flash"

    rows = _jobs_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == body["job_id"] and row["type"] == "bank_research"
    assert row["status"] == "queued" and row["output_dir"] == str(out_dir)
    params = json.loads(row["params"])
    assert params["template"] == "bank"
    assert params["deliverables"] == ["xlsx", "md"]
    assert params["report_date"] == "2026-12-25"
    assert "audit_version" not in params
    assert Path(params["workdir"]).is_dir()
    assert (Path(params["workdir"]) / "params.json").exists()

    # 线程目标为银行专用 _run（不是巴菲特 _run）
    assert launched and launched[0][0] is deep_report._run
    job_id, prompt, launched_out, launched_params = launched[0][1]
    assert job_id == body["job_id"]
    assert Path(launched_out) == out_dir
    assert launched_params["template"] == "bank"
    assert isinstance(prompt, str) and prompt.strip()


def test_unknown_target_404_and_us_disabled(env):
    r = _create(env, code="999999")
    assert r.status_code == 404
    assert _jobs_rows() == []
    r_us = _create(env, market="US", code="JPM")
    assert r_us.status_code == 422
    assert _jobs_rows() == []
    r_list = env.client.get("/api/banks/CN/999999/deep-reports")
    assert r_list.status_code == 404


def test_preflight_failure_creates_nothing(env, monkeypatch):
    env.monkeypatch.setattr(
        deep_report.ai_providers, "preflight",
        lambda provider_id=None, purpose="fast": {
            "ok": False, "code": "auth_unavailable",
            "message": "AI 供应商「Fake」未配置 API Key", "provider_id": "p-fake",
            "provider_name": "Fake", "model": "deepseek-flash"})
    r = _create(env)
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert "未配置 API Key" in detail and "auth_unavailable" in detail
    assert _jobs_rows() == []
    assert not (env.out_root / "银行估值").exists()
    assert not (env.tmp / "data" / "jobs").exists()


def test_refresh_running_returns_409(env, monkeypatch):
    env.monkeypatch.setattr(deep_report.refresh, "is_running", lambda: True)
    r = _create(env)
    assert r.status_code == 409
    assert _jobs_rows() == []
    assert not (env.out_root / "银行估值").exists()


def test_out_dir_not_overwritten(env):
    r1 = _create(env)
    assert r1.status_code == 202
    out1 = Path(r1.json()["out_dir"])
    marker = out1 / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    r2 = _create(env)
    assert r2.status_code == 202
    out2 = Path(r2.json()["out_dir"])
    assert out1.name == "600036-2026-12-25"
    assert out2.name == "600036-2026-12-25-2"
    assert out1 != out2 and out2.is_dir()
    assert marker.read_text(encoding="utf-8") == "keep"  # 第一次目录未被覆盖/删除
    rows = _jobs_rows()
    assert len(rows) == 2
    assert rows[0]["output_dir"] != rows[1]["output_dir"]


def test_deep_reports_listing(env):
    r1 = _create(env).json()
    _create(env)
    listing = env.client.get("/api/banks/CN/600036/deep-reports").json()
    ids = {it["job_id"] for it in listing["items"]}
    assert ids == {r1["job_id"], _jobs_rows()[1]["id"]}
    for it in listing["items"]:
        assert set(it) >= {"job_id", "status", "title", "created_at", "out_dir"}
        assert it["status"] == "queued"
    # 其他标的无任务
    assert env.client.get("/api/banks/CN/601398/deep-reports").json()["items"] == []


def test_research_job_detail_reuses_bank_job(env):
    job_id = _create(env).json()["job_id"]
    data = env.client.get(f"/api/research/jobs/{job_id}")
    assert data.status_code == 200
    row = data.json()
    assert row["type"] == "bank_research"
    assert row["params"]["template"] == "bank"
    assert row["delivery"] is None and row["bank_result"] is None
    assert "report_id" not in row and "audit" not in row


def test_cancel_queued_bank_job(env):
    job_id = _create(env).json()["job_id"]
    r = env.client.post(f"/api/research/jobs/{job_id}/cancel")
    assert r.status_code == 200 and r.json()["ok"] is True
    row = [x for x in _jobs_rows() if x["id"] == job_id][0]
    assert row["status"] == "canceled"


def test_mark_orphans_marks_bank_failed(env):
    bank_id = _create(env).json()["job_id"]
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO jobs(id,type,status,title,params,output_dir,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            ("res-1", "research", "running", "巴菲特任务", "{}", str(env.tmp / "x"), "2026-12-25T10:00:00"))
    research_jobs.mark_orphans()
    rows = {r["id"]: r for r in _jobs_rows()}
    assert rows["res-1"]["status"] == "paused"
    assert rows[bank_id]["status"] == "failed"
    assert "重新发起" in rows[bank_id]["error"]


# ---------------------------------------------------------------------------
# prompt 模板
# ---------------------------------------------------------------------------
def test_prompt_placeholders_and_facts(env):
    _seed_metrics()
    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    _job_id, prompt, out_dir, params = args
    s = env.settings
    assert "{{" not in prompt
    assert str(s.bank_skill_dir) in prompt
    assert str(s.bank_skill_dir / "scripts" / "check_bank_report.py") in prompt
    assert str(out_dir) in prompt
    assert str(params["workdir"]) in prompt
    # 事实快照
    for token in ("招商银行", "600036", "股份行", "44.09", "2026-09-30",
                  "0.1344", "46.87", "2.016", "389.39", "pe_is_ttm"):
        assert token in prompt, token
    # 11 表顺序与自检说明
    for name in SHEETS:
        assert name in prompt, name
    assert "check_bank_report.py" in prompt
    assert "银行估值深度-2026-12-25.xlsx" in prompt
    assert "full" in prompt
    assert _job_id == job_id


def test_build_prompt_without_metrics_marks_missing(env):
    out_dir = env.tmp / "o"
    workdir = env.tmp / "w"
    prompt = deep_report.build_prompt(
        {"company": "工商银行", "code": "601398", "market": "CN", "category": "国有大行",
         "report_date": "2026-12-25"}, out_dir, workdir)
    assert "{{" not in prompt
    assert "银行名单" not in prompt  # 不是未知标的报错文案
    assert "不得编造" in prompt
    assert "工商银行" in prompt and "601398" in prompt


# ---------------------------------------------------------------------------
# 收尾判定
# ---------------------------------------------------------------------------
class _DummyJob:
    def __init__(self, *, canceled=False, error=None, tail=""):
        self.canceled = canceled
        self.error = error
        self._tail = tail
        self.session_id = None
        self.usage = None

    def tail_text(self, limit: int = 6000) -> str:
        return self._tail


def test_classify_bank_result_pure(tmp_path):
    xlsx = tmp_path / "a.xlsx"
    # 无 xlsx → failed（带上 job.error）
    st, err = deep_report.classify_bank_result(_DummyJob(error="模型返回错误"), None, None)
    assert st == "failed" and "模型返回错误" in err
    st, err = deep_report.classify_bank_result(_DummyJob(), None, None)
    assert st == "failed" and "未产出" in err
    # 有 xlsx + rc0 → succeeded
    ok = {"rc": 0, "ok": True, "status": "PASS", "problems": [], "sheet_names": SHEETS}
    st, err = deep_report.classify_bank_result(_DummyJob(error="任务超时，终止进程"), xlsx, ok)
    assert st == "succeeded" and err is None
    # 有 xlsx + rc1 → partial，error 带失败摘要（截断）
    bad = {"rc": 1, "ok": False, "status": "FAIL",
           "problems": ["sheet layout does not match full mode",
                        "no charts found in full mode"]}
    st, err = deep_report.classify_bank_result(_DummyJob(), xlsx, bad)
    assert st == "partial"
    assert "结构检查未通过" in err and "rc=1" in err
    assert "sheet layout does not match full mode" in err
    assert "no charts found in full mode" in err
    # canceled 优先
    st, err = deep_report.classify_bank_result(_DummyJob(canceled=True), xlsx, ok)
    assert st == "canceled"
    # 超长 problems 被截断
    long = {"rc": 1, "problems": ["x" * 1000]}
    st, err = deep_report.classify_bank_result(_DummyJob(), xlsx, long)
    assert st == "partial" and len(err) <= 400


# ---------------------------------------------------------------------------
# _run 端到端（fake ProcessJob + fake checker）
# ---------------------------------------------------------------------------
def _write_xlsx(out_dir: Path, name="招商银行-600036-银行估值深度-2026-12-25.xlsx"):
    p = out_dir / name
    p.write_bytes(b"PK\x03\x04fake")
    (out_dir / "summary.md").write_text("# 摘要\n结论…", encoding="utf-8")
    return p


def _fake_check(rc=0, **over):
    base = {"rc": rc, "ok": rc == 0, "status": "PASS" if rc == 0 else "FAIL",
            "mode": "full", "sheet_names": SHEETS, "problems": [],
            "reason": None, "formula_count": 12, "chart_count": 2,
            "cached_formula_errors": [], "stdout": '{"status":"PASS"}', "stderr": ""}
    base.update(over)
    return base


def test_run_success_succeeded_and_no_reports_index(env, monkeypatch):
    holder = {}
    _seed_metrics()
    _no_semaphore(monkeypatch)

    scan_calls = []

    def fail(*_a, **_k):
        scan_calls.append(1)
        raise AssertionError("银行深度任务不得触发 reports_index")
    monkeypatch.setattr(reports_index, "scan_all", fail)
    monkeypatch.setattr(reports_index, "scan_dir", fail)

    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    out_dir, params = args[2], args[3]

    class _Job(_RunJob):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            holder["job"] = self

        def run(self, prompt):
            _write_xlsx(Path(out_dir))

    monkeypatch.setattr(deep_report, "ProcessJob", _Job)
    checked = []
    monkeypatch.setattr(
        deep_report, "run_checker",
        lambda xlsx, s=None: (checked.append(Path(xlsx)), _fake_check())[1])

    deep_report._run(job_id, args[1], Path(out_dir), params)

    row = [r for r in _jobs_rows() if r["id"] == job_id][0]
    assert row["status"] == "succeeded" and row["error"] is None
    assert row["finished_at"] and row["session_id"] == "sess-bank-1"
    assert json.loads(row["usage"])["total_cost_usd"] == 0.0123
    assert len(checked) == 1 and checked[0].suffix == ".xlsx"
    assert holder["job"].timeout_min == 45

    result = json.loads((Path(out_dir) / "_result.json").read_text(encoding="utf-8"))
    assert result["job_id"] == job_id and result["status"] == "succeeded"
    assert result["xlsx"].endswith(".xlsx")
    assert result["sheets"] == SHEETS
    assert result["checker"]["rc"] == 0 and result["checker"]["status"] == "PASS"
    assert result["duration_s"] >= 0 and result["finished_at"]
    assert result["ai_provider"] == "p-fake" and result["ai_model"] == "deepseek-flash"

    detail = research_jobs.get_job(job_id)
    assert detail["status"] == "succeeded"
    assert detail["delivery"] is None
    assert detail["bank_result"]["checker"]["rc"] == 0
    assert "report_id" not in detail and "audit" not in detail
    names = {a["name"] for a in detail["artifacts"]}
    assert {"_result.json", "summary.md"} <= names
    assert any(n.endswith(".xlsx") for n in names)
    assert job_id not in research_jobs._running
    assert scan_calls == []


def test_run_checker_fail_partial(env, monkeypatch):
    _no_semaphore(monkeypatch)

    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    out_dir, params = Path(args[2]), args[3]

    class _Job(_RunJob):
        def run(self, prompt):
            _write_xlsx(out_dir)

    monkeypatch.setattr(deep_report, "ProcessJob", _Job)
    bad = _fake_check(rc=1, status="FAIL",
                      problems=["sheet layout does not match full mode",
                                "no charts found in full mode"],
                      sheet_names=["一图流"])
    monkeypatch.setattr(deep_report, "run_checker", lambda xlsx, s=None: bad)

    deep_report._run(job_id, args[1], out_dir, params)

    row = [r for r in _jobs_rows() if r["id"] == job_id][0]
    assert row["status"] == "partial"
    assert "结构检查未通过" in row["error"] and "rc=1" in row["error"]
    assert "sheet layout does not match full mode" in row["error"]
    result = json.loads((out_dir / "_result.json").read_text(encoding="utf-8"))
    assert result["status"] == "partial"
    assert result["checker"]["rc"] == 1
    assert result["checker"]["problems"] == bad["problems"]
    assert result["sheets"] == ["一图流"]
    detail = research_jobs.get_job(job_id)
    assert detail["status"] == "partial" and detail["bank_result"]["status"] == "partial"


def test_run_no_xlsx_failed(env, monkeypatch):
    _no_semaphore(monkeypatch)
    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    out_dir, params = Path(args[2]), args[3]

    class _Job(_RunJob):
        def run(self, prompt):
            (out_dir / "summary.md").write_text("只有摘要", encoding="utf-8")
            self.error = "模型返回错误：上游超时"
            self.exit_code = 1

    monkeypatch.setattr(deep_report, "ProcessJob", _Job)
    called = []
    monkeypatch.setattr(deep_report, "run_checker",
                        lambda xlsx, s=None: (called.append(xlsx), _fake_check())[1])

    deep_report._run(job_id, args[1], out_dir, params)

    assert called == []  # 无 xlsx 不跑校验
    row = [r for r in _jobs_rows() if r["id"] == job_id][0]
    assert row["status"] == "failed" and "模型返回错误" in row["error"]
    result = json.loads((out_dir / "_result.json").read_text(encoding="utf-8"))
    assert result["status"] == "failed" and result["xlsx"] is None
    assert result["checker"] is None
    assert result["model_error"] and "模型返回错误" in result["model_error"]


def test_run_canceled_keeps_canceled(env, monkeypatch):
    _no_semaphore(monkeypatch)
    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    out_dir, params = Path(args[2]), args[3]

    class _Job(_RunJob):
        def run(self, prompt):
            self.canceled = True
            self.error = "用户取消"

    monkeypatch.setattr(deep_report, "ProcessJob", _Job)
    called = []
    monkeypatch.setattr(deep_report, "run_checker",
                        lambda xlsx, s=None: (called.append(xlsx), _fake_check())[1])
    deep_report._run(job_id, args[1], out_dir, params)
    assert called == []
    row = [r for r in _jobs_rows() if r["id"] == job_id][0]
    assert row["status"] == "canceled"
    result = json.loads((out_dir / "_result.json").read_text(encoding="utf-8"))
    assert result["status"] == "canceled" and result["checker"] is None


def test_run_skips_when_canceled_before_start(env, monkeypatch):
    _no_semaphore(monkeypatch)
    job_id = _create(env).json()["job_id"]
    _target, args = launched[0]
    research_jobs.cancel_job(job_id)  # 排队中被取消（DB 已改 canceled）
    created = []
    monkeypatch.setattr(deep_report, "ProcessJob", lambda *a, **k: created.append(1))
    deep_report._run(job_id, args[1], Path(args[2]), args[3])
    assert created == []
    row = [r for r in _jobs_rows() if r["id"] == job_id][0]
    assert row["status"] == "canceled"


def test_timeout_min_clamped(env):
    assert deep_report._timeout_min(SimpleNamespace(research_timeout_min=120)) == 45
    assert deep_report._timeout_min(SimpleNamespace(research_timeout_min=20)) == 30
    assert deep_report._timeout_min(SimpleNamespace(research_timeout_min=40)) == 40
    assert deep_report._timeout_min(SimpleNamespace(research_timeout_min=0)) == 45


def test_run_checker_forces_utf8_and_parses_sheets(tmp_path, monkeypatch):
    """Windows 管道默认 cp936：子进程需强制 UTF-8，否则中文表名会乱码。"""
    xlsx = tmp_path / "x.xlsx"
    payload = json.dumps({"status": "PASS", "mode": "full", "sheet_names": SHEETS,
                          "problems": [], "formula_count": 5, "chart_count": 1,
                          "cached_formula_errors": []}, ensure_ascii=False)
    captured = {}

    class _Proc:
        returncode = 0
        stdout = payload.encode("utf-8")
        stderr = b""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return _Proc()

    monkeypatch.setattr(deep_report.subprocess, "run", fake_run)
    res = deep_report.run_checker(xlsx, python="py", script=tmp_path / "check.py")
    assert res["rc"] == 0 and res["status"] == "PASS" and res["ok"] is True
    assert res["sheet_names"] == SHEETS
    assert captured["kwargs"]["env"]["PYTHONUTF8"] == "1"
    assert captured["kwargs"]["env"]["PYTHONIOENCODING"] == "utf-8"
    assert captured["argv"][0] == "py" and captured["argv"][2] == str(xlsx)

    # 兼容：子进程仍按 GBK 输出时也能正确解析
    class _ProcGbk(_Proc):
        stdout = payload.encode("gbk")

    monkeypatch.setattr(deep_report.subprocess, "run", lambda *a, **k: _ProcGbk())
    res2 = deep_report.run_checker(xlsx, python="py", script=tmp_path / "check.py")
    assert res2["sheet_names"] == SHEETS and res2["rc"] == 0

    # 非零退出 + problems → rc=1，ok=False
    bad = json.dumps({"status": "FAIL", "mode": "unknown", "sheet_names": ["一图流"],
                      "problems": ["unknown sheet layout"], "formula_count": 0,
                      "chart_count": 0, "cached_formula_errors": []}, ensure_ascii=False)

    class _ProcBad(_Proc):
        returncode = 1
        stdout = bad.encode("utf-8")

    monkeypatch.setattr(deep_report.subprocess, "run", lambda *a, **k: _ProcBad())
    res3 = deep_report.run_checker(xlsx, python="py", script=tmp_path / "check.py")
    assert res3["rc"] == 1 and res3["ok"] is False and res3["status"] == "FAIL"
    assert res3["problems"] == ["unknown sheet layout"]


# ---------------------------------------------------------------------------
# 银行目录不在研报索引扫描根
# ---------------------------------------------------------------------------
def _write_report(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    (d / "报告.md").write_text(
        "# 宁德时代（300750.SZ）\n价格日：2026-12-25 收盘 408.40 元\n评级：观察\n"
        "confidence：中高\n", encoding="utf-8")


def test_bank_dir_not_in_reports_scan_roots(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path / "db")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "db" / "test.db")
    db.init_db()
    vault = tmp_path / "vault"
    research = vault / "research"
    history = vault / "library" / "history"
    history.mkdir(parents=True, exist_ok=True)
    _write_report(research / "个股研究" / "A股" / "300750-2026-12-25")
    bank_dir = research / "银行估值" / "600036-2026-12-25"
    bank_dir.mkdir(parents=True, exist_ok=True)
    (bank_dir / "summary.md").write_text("# 招商银行 深度研究\n评级：观察\n", encoding="utf-8")
    (bank_dir / "招商银行-600036-银行估值深度-2026-12-25.xlsx").write_bytes(b"PK\x03\x04")

    monkeypatch.setattr(reports_index, "get_settings",
                        lambda: SimpleNamespace(buffett_history_dir=history, out_root=research))
    stats = reports_index.scan_all()
    assert stats["stats"]["total"] == 1 and stats["db_after"] == 1
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT dir_path, source FROM reports")]
    assert len(rows) == 1 and rows[0]["source"] == "workshop"
    assert all("银行估值" not in r["dir_path"] for r in rows)

    # 真实配置下：银行目录与两个扫描根互不包含
    from app.config import get_settings
    s = get_settings()
    bank_root = s.out_root / "银行估值"
    roots = [s.buffett_history_dir, s.out_root / "个股研究"]
    for root in roots:
        assert bank_root != root
        assert not bank_root.is_relative_to(root)
        assert not root.is_relative_to(bank_root)
