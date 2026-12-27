"""跟踪工作区在临时库回放，禁止触碰用户研究与原始研报。"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db
from app.routers.tracking import router
from app.services import tracking


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "tracking.db")
    monkeypatch.setattr(tracking, "_now", lambda: datetime(2026, 12, 16, 1, tzinfo=tracking.TZ))
    db.init_db()
    with db.connect() as conn:
        conn.executemany("INSERT INTO reports(id, name, code, report_date, version, snapshot_id) "
                         "VALUES (?, ?, ?, ?, ?, ?)", [
            ("one", "测试公司", "300750.SZ", "2026-12-09", 1, 1),
            ("two", "测试公司", "300750.SZ", "2026-12-09", 2, 2),
            ("other", "其他公司", "AAPL", "2026-12-15", 1, 3),
        ])
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return TestClient(app, base_url="http://testserver/api/tracking/")


def follow(client):
    res = client.post("watches", json={"report": {"report_id": "one", "snapshot_id": 1}})
    assert res.status_code == 200
    return res.json()["id"]


def summary(client):
    return client.get("summary").json()


def board(client):
    return client.get("watches").json()["items"]


THESIS = dict(thesis="毛利率企稳", invalidation="连续两季下行", metric="毛利率", period="2026Q4",
              forecast=20, unit="%", due_date="2026-12-16", report={"report_id": "one", "snapshot_id": 1})
REVIEW = dict(expected_reviews=0, verdict="支持", actual=21, evidence="季报第 3 页", reason="原材料成本回落",
              next_date="2027-03-31", report={"report_id": "two", "snapshot_id": 2})


def test_follow_review_and_restore(client):
    w = follow(client)
    assert follow(client) == w
    assert summary(client) == {"watch_count": 1, "due_count": 0, "update_count": 1}
    tid = client.post(f"watches/{w}/theses", json=THESIS).json()["id"]
    assert summary(client)["due_count"] == 1
    review_url = f"theses/{tid}/reviews"
    first = client.post(review_url, json=REVIEW)
    assert first.json()["delta"] == 1 and first.json()["delta_pct"] == 5
    assert client.post(review_url, json=REVIEW).status_code == 409
    assert summary(client)["due_count"] == 0
    second = {**REVIEW, "expected_reviews": 1, "verdict": "反驳", "actual": 0, "next_date": None}
    assert client.post(review_url, json=second).json()["delta_pct"] == -100
    db.init_db()
    item = board(client)[0]["theses"][0]
    assert item["forecast"] == 20 and item["snapshot_id"] == 1
    assert [r["actual"] for r in item["reviews"]] == [21, 0]
    assert item["reviews"][0]["snapshot_id"] == 2
    assert item["next_date"] is None and not item["due"]
    assert client.patch(f"theses/{tid}", json={"archived": True}).is_success
    assert client.post(review_url, json={**REVIEW, "expected_reviews": 2}).status_code == 409
    assert client.patch(f"theses/{tid}", json={"archived": False}).is_success
    assert client.patch(f"watches/{w}", json={"archived": True}).is_success
    assert summary(client) == {"watch_count": 0, "due_count": 0, "update_count": 0}
    assert client.post(f"watches/{w}/theses", json=THESIS).status_code == 409
    assert client.patch(f"watches/{w}", json={"archived": False}).is_success
    assert len(board(client)[0]["theses"][0]["reviews"]) == 2


def test_updates_and_report_identity(client):
    w = follow(client)
    assert client.post(f"watches/{w}/seen", json={"report_id": "other", "snapshot_id": 3}).status_code == 400
    assert client.post(f"watches/{w}/seen", json=REVIEW["report"]).is_success
    assert summary(client)["update_count"] == 0
    with db.connect() as conn:
        conn.execute("UPDATE reports SET snapshot_id=4 WHERE id='two'")
    assert summary(client)["update_count"] == 1
    assert client.post(f"watches/{w}/seen", json=REVIEW["report"]).status_code == 409
    assert client.post(f"watches/{w}/seen", json={"report_id": "two", "snapshot_id": 4}).is_success
    assert summary(client)["update_count"] == 0
    with db.connect() as conn:
        conn.execute("INSERT INTO reports(id,code,report_date,version,snapshot_id) VALUES('new','300750.SZ','2026-12-16',1,5)")
    assert summary(client)["update_count"] == 1
    assert board(client)[0]["reports"][0]["id"] == "new"


@pytest.mark.parametrize("forecast, actual, delta, pct", [
    (0, 15, 15, None), (-20, -15, 5, 25), (None, 0, None, None),
    (0.1, 0.3, 0.2, 200), (1, None, None, None), (0, 0, 0, None),
])
def test_forecast_error(forecast, actual, delta, pct):
    assert tracking._delta(forecast, actual) == {"delta": delta, "delta_pct": pct}


def test_manual_watch_validation_and_qualitative(client):
    assert client.post("watches", json={"code": "aapl", "name": "苹果"}).json()["code"] == "AAPL"
    assert client.post("watches", json={"code": "700", "name": "腾讯"}).json()["code"] == "00700.HK"
    assert client.post("watches", json={"code": "", "name": "   "}).status_code == 400
    w = client.post("watches", json={"code": "300750", "name": "测试公司"}).json()
    assert w["code"] == "300750.SZ"
    assert summary(client)["update_count"] == 0
    url = f"watches/{w['id']}/theses"
    for invalid in [{"thesis": " "}, {"unit": ""}, {"period": ""}, {"forecast": "nan"}, {"due_date": "2026-02-30"}]:
        assert client.post(url, json={**THESIS, **invalid}).status_code == 422
    tid = client.post(url, json={**THESIS, "forecast": None, "unit": ""}).json()["id"]
    assert client.post(f"theses/{tid}/reviews", json=REVIEW).status_code == 400
    assert client.post(f"theses/{tid}/reviews", json={**REVIEW, "actual": None}).json()["delta"] is None


def test_suggestions_are_explicit_triggers_from_a_fixed_snapshot(client):
    body = """
| 指标 | 当前值（期间） | 触发条件 | 后续核查 |
|---|---|---|---|
| 单季毛利率 | 20.69% | <18.5% 连续两季 | 拆产品结构 |

| 风险路径 | 触发信号 | 当前值 |
| :--- | --- | --- |
| **现金转化恶化** | CFO/归母 < 1.0 | 1.39 |

| 指标 | 当前值 | 预测 |
| 经营现金流 | 13 | 18 |
"""
    with db.connect() as conn:
        conn.execute("INSERT INTO report_snapshots(report_id,digest,payload,body,captured_at) "
                     "VALUES('one','hash','{}',?,'2026-12-16')",
                     (body,))
    assert client.get("reports/other/suggestions?snapshot_id=1").status_code == 404
    assert client.get("reports/one/suggestions?snapshot_id=1").json()["items"] == [
        {"metric": "单季毛利率", "invalidation": "<18.5% 连续两季"},
        {"metric": "现金转化恶化", "invalidation": "CFO/归母 < 1.0"},
    ]
