"""研究交付、旧库兼容、快照与复盘一体回归，全部用临时样本。"""
import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.services import reports_index as ri, research_jobs as jobs
from app.services.research_delivery import inspect_delivery


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ri, "get_settings", lambda: SimpleNamespace(
        buffett_history_dir=tmp_path / "history", out_root=tmp_path))
    db.init_db()
    return tmp_path / "个股研究" / "A股"


def write_report(vault, folder, day, value=424, name="宁德时代", code="300750.SZ"):
    d = vault / folder
    d.mkdir(parents=True, exist_ok=True)
    path = d / "报告.md"
    path.write_text(f"# {name}（{code}）\n价格日：{day} 收盘 408.40 元\n币种：人民币\n"
                    f"评级：观察\n质量评分：82 / 100（生意 24/30、护城河 22/25、财务 20/25、治理 16/20）\n"
                    f"置信度：中高\n基准价值 {value} 元\n", encoding="utf8")
    return path


def test_upgrade_and_frozen_content(vault):
    client = TestClient(app)
    one = write_report(vault, "300750-2026-12-09", "2026-03-16")
    two = write_report(vault, "300750-2026-12-09-2", "2026-12-09", 284.9)
    write_report(vault, "300750-2026-12-10", "2026-12-10", 287)
    write_report(vault, "600519-2026-12-10", "2026-12-10", 1400, "贵州茅台", "600519.SH")
    os.utime(one, (1900000000, 1900000000))
    ri.scan_all()
    with db.connect() as conn:
        conn.execute("UPDATE reports SET audit_json=NULL, snapshot_id=NULL")
    db.init_db()
    ri.initialize_audits()
    ri.scan_all()
    data = client.get("/api/reports?rating=观察&all_versions=1").json()
    assert data["total"] == 4
    pending = client.get("/api/reports?audit_status=blocked&all_versions=1").json()
    assert pending["total"] == 1
    stale = pending["items"][0]
    assert not stale["is_latest"] and stale["version"] == 1
    assert stale["display_rating"] is None and stale["audit"]["margin"] is None
    assert stale["audit"]["confidence_mapped"]
    assert stale["audit"]["score_scheme"] == "30 / 25 / 25 / 20"
    assert "stale_price" in {i["code"] for i in stale["audit"]["issues"]}
    current = next(r for r in data["items"] if r["version"] == 2)
    assert current["display_rating"] == "观察"
    url = "/api/reports/" + current["id"]
    v1 = client.get(url).json()
    assert len(v1["snapshots"]) == 3
    archived = url + "/snapshots/" + str(v1["snapshot_id"])
    note = {"snapshot_id": v1["snapshot_id"], "note": "核查原文", "closed": True}
    assert client.post(url + "/checks", json=note).status_code == 200
    assert client.get(url).json()["checked"]
    # 仅 legacy 的旧稿提取不计入待办；v1 blocked（stale_price）仍计入
    assert client.get("/api/reports?audit_status=pending&all_versions=1").json()["total"] == 1
    assert client.get("/api/reports?audit_status=legacy&all_versions=1").json()["total"] == 3
    assert client.get("/api/reports?audit_status=review&all_versions=1").json()["total"] == 3
    assert client.get("/api/reports?audit_status=checked&all_versions=1").json()["total"] == 1
    original = two.read_text(encoding="utf8")
    two.write_text(original + "\n复核补充", encoding="utf8")
    ri.scan_all()
    v2 = client.get(url).json()
    assert len(v2["snapshots"]) == 4
    assert v2["snapshot_id"] != v1["snapshot_id"]
    assert not v2["checked"] and len(v2["checks"]) == 1
    assert client.post(url + "/checks", json=note).status_code == 409
    assert client.get("/api/reports?audit_status=pending&all_versions=1").json()["total"] == 1
    assert client.get("/api/reports?audit_status=checked&all_versions=1").json()["total"] == 0
    assert client.get(archived).text == original
    assert client.get(archived.replace(current["id"], stale["id"])).status_code == 404
    assert client.get(url + "/md").text.endswith("复核补充")


def test_structure_and_delivery(vault):
    path = write_report(vault, "300750-2026-12-09", "2026-12-09")
    params = {"deliverables": ["文字报告"]}
    job = SimpleNamespace(canceled=False, error=None, result_text="", result_subtype="success",
                          exit_code=0, tail_text=lambda: "")
    delivery = inspect_delivery(path.parent, params)
    assert jobs._classify_job(job, [path.name], delivery)[0] == "succeeded"
    params.update(deliverables=jobs.DEFAULT_DELIVERABLES, audit_version=1)
    delivery = inspect_delivery(path.parent, params)
    status, error = jobs._classify_job(job, [path.name], delivery)
    assert status == "partial" and all(s in error for s in ["Excel", "PDF", "仪表盘", "research.json"])
    for file in ["corrupt.xlsx", "corrupt.pdf", "report.html", "research.json"]:
        (path.parent / file).write_bytes(b"bad")
    assert sum(bool(c["error"]) for c in inspect_delivery(path.parent, params)["checks"]) == 4
    path.write_bytes(b"")
    assert inspect_delivery(path.parent, params)["checks"][0]["error"] == "空文件"
    job.error = "429 quota"
    assert jobs._classify_job(job, [path.name], delivery)[0] == "paused"
    job.canceled = True
    assert jobs._classify_job(job, [path.name], delivery)[0] == "canceled"


def test_job_detail_separate_delivery_and_audit(vault):
    path = write_report(vault, "300750-2026-12-09", "2026-03-16")
    (path.parent / "research.json").write_text('{"schema_version":1}', encoding="utf8")
    params = {"deliverables": ["文字报告"], "audit_version": 1}
    ri.scan_all()
    with db.connect() as conn:
        conn.execute("INSERT INTO jobs(id,type,status,params,output_dir) VALUES(?,?,?,?,?)",
                     ("sample", "research", "succeeded", json.dumps(params), str(path.parent)))
    data = TestClient(app).get("/api/research/jobs/sample").json()
    assert data["delivery"]["complete"] and data["audit"]["status"] == "blocked"
    assert data["report_id"] == ri._report_id(path.parent)


@pytest.mark.parametrize("mode", ["full", "quick"])
def test_resume_also_calculates(tmp_path, mode):
    params = {"company":"甲", "code":"AAPL", "market":"美股", "report_date":"2026-12-11",
              "mode":mode, "focus":"", "audit_version":1, "deliverables":["文字报告"]}
    for fn in (jobs.build_prompt, jobs.build_resume_prompt):
        prompt = fn(params, tmp_path, tmp_path)
        assert "research_audit.py" in prompt and "research.json" in prompt
        assert "{{AUDIT_SCRIPT}}" not in prompt
        assert f'mode 填 "{mode}"' in prompt
