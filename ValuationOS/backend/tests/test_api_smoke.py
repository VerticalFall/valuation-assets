# -*- coding: utf-8 -*-
"""只读 API 冒烟：不触发 lifespan（无调度器/子进程），依赖本地已有 DB 与缓存。"""
from fastapi.testclient import TestClient

from app import db
from app.main import app

db.init_db()
client = TestClient(app)


def test_health_and_modules():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    r = client.get("/api/modules")
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 6


def test_settings_roundtrip_get():
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert "vault_root" in body and "derived" in body


def test_reports_index_and_detail():
    r = client.get("/api/reports")
    assert r.status_code == 200
    items = r.json()["items"]
    if not items:
        return
    rid = items[-1]["id"]
    d = client.get(f"/api/reports/{rid}")
    assert d.status_code == 200
    assert "artifacts" in d.json()


def test_leek_days_and_detail():
    r = client.get("/api/leek/days")
    assert r.status_code == 200
    items = r.json()["items"]
    if not items:
        return
    day = items[-1]["date"]
    d = client.get(f"/api/leek/days/{day}")
    assert d.status_code == 200


def test_dividend_workbooks_and_grid():
    r = client.get("/api/dividend/workbooks")
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 2
    g = client.get("/api/dividend/workbooks/红利可持续性评分表.xlsx/xlsx")
    assert g.status_code == 200
    body = g.json()
    assert "grid" in body and body["grid"]


def test_company_search_endpoint_responds():
    r = client.get("/api/companies/search", params={"q": "茅台"})
    assert r.status_code == 200
    assert "items" in r.json()
