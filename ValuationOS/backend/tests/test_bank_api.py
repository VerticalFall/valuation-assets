# -*- coding: utf-8 -*-
"""银行模块 API 契约 + 刷新编排（全部离线：fake fetch / 临时 DB / 临时缓存目录）。"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import db
from app import main as main_module
from app.services.bank import fetch as bank_fetch
from app.services.bank import refresh as bank_refresh
from app.services.bank import store as bank_store
from app.services.bank import universe


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------
@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_dir = tmp_path / "db"
    monkeypatch.setattr(db, "DATA_DIR", db_dir)
    monkeypatch.setattr(db, "DB_PATH", db_dir / "test.db")
    db.init_db()
    monkeypatch.setattr(bank_store, "BANKS_DIR", tmp_path / "banks")
    monkeypatch.setattr(bank_fetch, "THROTTLE_SECONDS", 0.0)
    monkeypatch.setattr(bank_fetch, "BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(bank_fetch, "_sleep", lambda *_: None)
    monkeypatch.setattr(bank_refresh, "_active", None)
    monkeypatch.setattr(bank_refresh, "_run_lock", threading.Lock())
    client = TestClient(main_module.app)
    return SimpleNamespace(client=client, tmp=tmp_path, monkeypatch=monkeypatch)


def _seed(**over):
    row = {c: None for c in bank_store.METRIC_COLUMNS}
    row.update({
        "market": "CN", "code": "600036", "name": "招商银行", "category": "股份行",
        "currency": "CNY", "price": 44.09, "price_date": "2026-12-25",
        "market_cap": 1111943000000.0, "market_cap_cny": 1111943000000.0,
        "pb": 0.94, "pb_kind": "vendor", "pe": 7.27, "pe_kind": "ttm",
        "roe": 0.1344, "roe_basis": "加权ROE·2025年报（ROEJQ，报告值，需可持续化）",
        "roe_latest": 0.101175, "roe_latest_basis": "加权ROE·2026三季报（期间累计，未年化）",
        "bps": 46.87, "eps": 4.57, "eps_ttm": None, "eps_annual": 5.70,
        "dps": 2.016, "payout_ratio": 0.3537, "dividend_yield": 0.0457,
        "report_period": "2026-09-30", "disclosure_date": "2026-10-31",
        "annual_report_period": "2025-12-31", "annual_disclosure_date": "2026-03-28",
        "npl_ratio": 0.94, "provision_coverage": 389.39, "cet1": 14.39, "nim": 1.82,
        "capital_adequacy": 18.65, "tier1": 16.89,
        "fin_currency": "CNY", "fx_quote_to_fin": 1.0,
        "pb_hist_median": 0.92, "pb_pct_5y": 0.35,
        "stale": 0, "stale_reason": None,
        "sources_json": {"quote": {"source": "tencent:stock_zh_a_spot_tx",
                                   "price_date": "2026-12-25"},
                         "financial": {"interface": "stock_financial_analysis_indicator_em"},
                         "fetched_at": "2026-12-25T19:00:00+08:00"},
        "flags_json": ["pe_is_ttm"],
        "fetched_at": "2026-12-25T19:00:00+08:00",
    })
    row.update(over)
    bank_store.upsert_metrics(row)
    return row


def _fake_history_rows():
    start = date(2026, 1, 1)
    rows = []
    for i in range(60):
        pb = round(1.2 - (i % 10) * 0.05, 4)   # 0.75..1.20；末值 0.75
        rows.append({"date": (start + timedelta(days=3 * i)).isoformat(),
                     "pb": pb, "pe": round(5.0 + (i % 10) * 0.2, 2)})
    return rows


def _install_fakes(monkeypatch):
    def a_spot():
        rows = {}
        for item in universe.A_SHARES:
            code = item["code"]
            rows[code] = {"code": code, "name": item["name"],
                          "price": 10.0 + (int(code) % 50) / 100.0,
                          "pb": round(0.80 + (int(code) % 7) / 10.0, 2),
                          "pe": 6.5, "pe_kind": "ttm", "market_cap": 1e11,
                          "pb_kind": "vendor"}
        rows["600036"].update(price=44.09, pb=0.94, pe=7.27, market_cap=11119.43e8)
        rows["002142"].update(price=35.69, pb=0.96, pe=7.36, market_cap=2356.82e8)
        rows["601169"].update(price=6.14, pb=0.45, pe=6.07, market_cap=1298.18e8)
        return {"source": "tencent", "rows": rows}

    def hk_spot():
        out = {}
        for item in universe.HK_CORE:
            out[item["code"]] = {"code": item["code"], "name": item["name"],
                                 "price": 20.0, "price_date": "2026-12-24"}
        out["03968"].update(price=54.0)
        out["00005"].update(price=123.4)
        return out

    def hk_ah():
        return {}

    def fx():
        return {"HKD/CNY": 0.85, "USD/CNY": 6.68}

    def a_fin(code):
        return {"name": None, "fin_currency": "CNY", "report_period": "2026-09-30",
                "disclosure_date": "2026-10-31", "annual_report_period": "2025-12-31",
                "annual_disclosure_date": "2026-03-28", "bps": 46.87, "eps": 4.57,
                "eps_ttm": None, "eps_annual": 5.70, "roe": 0.1344,
                "roe_basis": "加权ROE·2025年报（ROEJQ，报告值，需可持续化）",
                "roe_latest": 0.101175,
                "roe_latest_basis": "加权ROE·2026三季报（期间累计，未年化）",
                "npl_ratio": 0.94, "provision_coverage": 389.39, "cet1": 14.39,
                "nim": 1.82, "capital_adequacy": 18.65, "tier1": 16.89,
                "quality_period": "2026-09-30",
                "source": {"interface": "stock_financial_analysis_indicator_em"}}

    def a_div(code):
        return {"fiscal_year": 2025, "dps": 2.016, "components": [], "has_special": False,
                "note": None, "source": {"interface": "stock_dividend_cninfo"}}

    def hk_fin(code):
        if code == "00005":
            return {"name": "汇丰控股", "fin_currency": "HKD", "currency_text": "HKD",
                    "report_period": "2026-09-30", "disclosure_date": None,
                    "annual_report_period": "2025-12-31", "annual_disclosure_date": None,
                    "bps": 77.148203, "eps": 8.553577, "eps_ttm": 10.393908,
                    "eps_annual": 8.504848, "roe": 0.110136, "roe_basis": "平均ROE·2025年报",
                    "roe_latest": 0.110206, "roe_latest_basis": "平均ROE·2026-09-30",
                    "npl_ratio": None, "provision_coverage": None, "cet1": None,
                    "nim": None, "capital_adequacy": None, "tier1": None,
                    "quality_period": None,
                    "source": {"interface": "stock_financial_hk_analysis_indicator_em"}}
        if code == "03968":
            return {"name": "招商银行", "fin_currency": "CNY", "currency_text": "人民币",
                    "report_period": "2026-09-30", "disclosure_date": None,
                    "annual_report_period": "2025-12-31", "annual_disclosure_date": None,
                    "bps": 46.867733, "eps": 4.57, "eps_ttm": 6.062091,
                    "eps_annual": 5.70, "roe": 0.120198, "roe_basis": "平均ROE·2025年报",
                    "roe_latest": 0.087745, "roe_latest_basis": "平均ROE·2026-09-30",
                    "npl_ratio": None, "provision_coverage": None, "cet1": None,
                    "nim": None, "capital_adequacy": None, "tier1": None,
                    "quality_period": None,
                    "source": {"interface": "stock_financial_hk_analysis_indicator_em"}}
        return {"name": None, "fin_currency": "HKD", "currency_text": "港元",
                "report_period": "2026-06-30", "disclosure_date": None,
                "annual_report_period": "2025-12-31", "annual_disclosure_date": None,
                "bps": 30.0, "eps": 1.0, "eps_ttm": 2.0, "eps_annual": 2.0,
                "roe": 0.10, "roe_basis": "平均ROE·2025年报", "roe_latest": 0.05,
                "roe_latest_basis": "平均ROE·2026-06-30",
                "npl_ratio": None, "provision_coverage": None, "cet1": None, "nim": None,
                "capital_adequacy": None, "tier1": None, "quality_period": None,
                "source": {"interface": "stock_financial_hk_analysis_indicator_em"}}

    def hk_div(code):
        dps = {"03968": 2.271866, "00005": 5.862314}.get(code, 1.2)
        return {"fiscal_year": 2025, "dps": dps, "components": [], "has_special": False,
                "note": None, "source": {"interface": "stock_hk_dividend_payout_em"}}

    def hk_mc(code):
        return {"market_cap": 21101.46e8 if code == "00005" else 2.0e11,
                "date": "2026-12-25"}

    def history(market, code):
        return _fake_history_rows()

    for name, fn in (
        ("fetch_a_spot", a_spot), ("fetch_hk_spot", hk_spot),
        ("fetch_hk_ah_spot", hk_ah), ("fetch_fx", fx),
        ("fetch_a_financial", a_fin), ("fetch_a_dividend", a_div),
        ("fetch_hk_financial", hk_fin), ("fetch_hk_dividend", hk_div),
        ("fetch_hk_market_cap", hk_mc), ("fetch_valuation_history", history),
    ):
        monkeypatch.setattr(bank_fetch, name, fn)


def _poll_done(client, timeout=10.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get("/api/banks/refresh/status")
        assert r.status_code == 200
        last = r.json()
        if not last["running"]:
            return last
        time.sleep(0.05)
    raise AssertionError(f"refresh 未在 {timeout}s 内完成：{last}")


# ---------------------------------------------------------------------------
# 模块注册
# ---------------------------------------------------------------------------
def test_modules_api_includes_banks(env):
    r = env.client.get("/api/modules")
    assert r.status_code == 200
    banks = [m for m in r.json()["items"] if m["id"] == "banks"]
    assert len(banks) == 1
    b = banks[0]
    assert b["name"] == "银行估值" and b["seal"] == "银" and b["path"] == "/banks"
    assert b["group"] == "invest-market" and b["order"] == 95
    assert "银行" in b["desc"]


# ---------------------------------------------------------------------------
# GET /api/banks/overview
# ---------------------------------------------------------------------------
def test_overview_empty_universe_honest(env):
    r = env.client.get("/api/banks/overview")
    assert r.status_code == 200
    body = r.json()
    assert len(body["rows"]) == 61
    assert body["counts"] == {"rows": 61, "with_data": 0, "stale": 0, "missing": 61}
    assert body["market_counts"] == {"CN": 42, "HK": 19, "US": 0}
    assert body["as_of"] is None
    assert body["bank_us_enabled"] is False
    assert body["last_run"] is None
    assert all(row["has_data"] is False and row["stale"] is True and row["pb"] is None
               for row in body["rows"])
    assert body["rows"][0]["stale_reason"] == "尚无快照，请先刷新"
    # 市场/分类筛选
    cn = env.client.get("/api/banks/overview", params={"market": "CN"}).json()
    assert len(cn["rows"]) == 42
    assert cn["category_counts"] == {"国有大行": 6, "股份行": 9, "城商行": 17, "农商行": 10}
    hk = env.client.get("/api/banks/overview", params={"market": "HK"}).json()
    assert len(hk["rows"]) == 19
    assert hk["category_counts"] == {"内银H股": 14, "香港本地及国际": 5}
    state = env.client.get("/api/banks/overview",
                           params={"market": "CN", "category": "国有大行"}).json()
    assert len(state["rows"]) == 6 and all(r["category"] == "国有大行" for r in state["rows"])


def test_overview_filters_search_sort(env):
    _seed()  # 600036 pb 0.94
    _seed(market="CN", code="002142", name="宁波银行", category="城商行", pb=0.96, roe=0.1311)
    _seed(market="CN", code="601169", name="北京银行", category="城商行", pb=0.45, roe=0.0611)
    _seed(market="HK", code="03968", name="招商银行", category="内银H股", pb=0.98,
          a_code="600036", dual_listed=True, currency="HKD")
    body = env.client.get("/api/banks/overview", params={"market": "CN", "sort": "pb", "order": "asc"}).json()
    assert body["counts"]["with_data"] == 3 and body["counts"]["missing"] == 39
    ordered = [r["code"] for r in body["rows"]]
    # 有数据的按 pb 升序在前：北京 0.45 → 招商 0.94 → 宁波 0.96；null 在末尾
    assert ordered[:3] == ["601169", "600036", "002142"]
    assert all(r["pb"] is None for r in body["rows"][3:])
    desc = env.client.get("/api/banks/overview", params={"market": "CN", "sort": "pb", "order": "desc"}).json()
    assert [r["code"] for r in desc["rows"][:3]] == ["002142", "600036", "601169"]
    assert all(r["pb"] is None for r in desc["rows"][3:])
    # 搜索（名称/代码/A 股对应代码）
    q = env.client.get("/api/banks/overview", params={"market": "CN", "q": "招商"}).json()
    assert [r["code"] for r in q["rows"]] == ["600036"]
    hk_q = env.client.get("/api/banks/overview", params={"market": "HK", "q": "600036"}).json()
    assert [r["code"] for r in hk_q["rows"]] == ["03968"]
    assert hk_q["rows"][0]["dual_listed"] is True and hk_q["rows"][0]["a_code"] == "600036"
    # 分类 + 排序按股息率
    cat = env.client.get("/api/banks/overview", params={"market": "CN", "category": "城商行", "sort": "pb"}).json()
    assert len(cat["rows"]) == 17
    assert cat["rows"][0]["code"] == "601169"
    assert body["summary"]["pb_median"] == 0.94
    assert body["as_of"] == "2026-12-25"


def test_overview_invalid_params_422(env):
    for params in (
        {"market": "US"}, {"market": "JP"}, {"sort": "drop_table"},
        {"order": "sideways"}, {"category": "不存在分类"},
    ):
        r = env.client.get("/api/banks/overview", params=params)
        assert r.status_code == 422, (params, r.text)


def test_overview_empty_query_strings_use_defaults(env):
    r = env.client.get("/api/banks/overview?market=CN&category=&q=&sort=&order=")
    assert r.status_code == 200
    assert len(r.json()["rows"]) == 42
    r2 = env.client.get("/api/banks/overview?market=&sort=&order=")
    assert r2.status_code == 200 and len(r2.json()["rows"]) == 61


def test_get_endpoints_are_read_only_and_never_touch_network(env):
    _seed()

    def _boom(*args, **kwargs):
        raise AssertionError("GET 不得触网")

    for name in ("fetch_a_spot", "fetch_hk_spot", "fetch_fx", "fetch_a_financial",
                 "fetch_a_dividend", "fetch_hk_financial", "fetch_hk_dividend",
                 "fetch_hk_market_cap", "fetch_valuation_history", "fetch_hk_ah_spot"):
        env.monkeypatch.setattr(bank_fetch, name, _boom)
    env.monkeypatch.setattr(bank_fetch, "_ak", _boom)
    env.monkeypatch.setattr(bank_fetch, "_call", _boom)

    for url in ("/api/banks/overview", "/api/banks/CN/600036",
                "/api/banks/HK/03968", "/api/banks/refresh/status", "/api/banks/runs"):
        r = env.client.get(url)
        assert r.status_code == 200, (url, r.text)


# ---------------------------------------------------------------------------
# GET /api/banks/{market}/{code}
# ---------------------------------------------------------------------------
def test_detail_known_unknown_and_defaults(env):
    _seed()
    r = env.client.get("/api/banks/CN/600036")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "招商银行" and body["has_data"] is True
    assert body["pb"] == 0.94 and body["pe_kind"] == "ttm" and body["bps"] == 46.87
    assert body["sources"]["quote"]["source"] == "tencent:stock_zh_a_spot_tx"
    assert "pe_is_ttm" in body["flags"]
    assert body["history"]["pb_hist_n"] == 0  # 未写入历史 → 0，不造数
    d = body["defaults"]["defaults"]
    assert d["ke"]["value"] == 0.10 and d["ke"]["source"] == "default"
    assert d["g"]["value"] == 0.03 and d["g"]["source"] == "default"
    assert d["roe"]["value"] == pytest.approx(0.1344) and d["roe"]["source"] == "fact_default"
    assert "需可持续化" in d["roe"]["label"]
    assert d["payout"]["value"] == pytest.approx(0.3537)
    assert d["bps"]["value"] == 46.87 and d["price"]["value"] == 44.09
    assert body["defaults"]["missing"] == []
    # 名单内但无数据 → 200 诚实空态；未知代码/市场 → 404
    unseeded = env.client.get("/api/banks/CN/002839")
    assert unseeded.status_code == 200
    assert unseeded.json()["has_data"] is False and unseeded.json()["name"] == "张家港行"
    assert unseeded.json()["defaults"]["defaults"]["ke"]["value"] == 0.10
    assert env.client.get("/api/banks/CN/999999").status_code == 404
    assert env.client.get("/api/banks/XX/600036").status_code == 404
    assert env.client.get("/api/banks/US/JPM").status_code == 404
    # 港股代码补零：/HK/5 → 00005
    short = env.client.get("/api/banks/HK/5")
    assert short.status_code == 200 and short.json()["code"] == "00005"


# ---------------------------------------------------------------------------
# POST /api/banks/valuation
# ---------------------------------------------------------------------------
def test_valuation_api_pm_example(env):
    _seed()
    r = env.client.post("/api/banks/valuation", json={
        "market": "CN", "code": "600036",
        "assumptions": {"bps": 10, "roe": 0.12, "ke": 0.10, "g": 0.03,
                        "payout": 0.30, "price": 10, "eps": 1.0}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["market"] == "CN" and body["code"] == "600036" and body["name"] == "招商银行"
    pb = body["anchors"]["pb_roe"]
    assert pb["fair_pb"] == pytest.approx(1.285714, abs=1e-6)
    assert pb["value"] == pytest.approx(12.857143, abs=1e-5)
    assert pb["margin"] == pytest.approx(0.222222, abs=1e-6)
    assert body["reverse"]["implied_roe"]["value"] == pytest.approx(0.10, abs=1e-9)
    assert body["bands"]["watch_prices"]["20%"] == pytest.approx(10.285714, abs=1e-5)
    assert body["primary_anchor"] == "pb_roe"
    assert body["formula_version"] == "bank-valuation-v1"
    assert "计算" in body["labels"]["computed"]
    assert body["assumptions_used"]["bps"]["source"] == "input"
    assert body["assumptions_used"]["ke"]["source"] == "input"
    # 三情景 + 3×3 网格
    assert set(body["scenarios"]) == {"conservative", "base", "optimistic"}
    assert len(body["sensitivity_grid"]["cells"]) == 3
    # 响应无 NaN/Infinity
    assert "NaN" not in r.text and "Infinity" not in r.text
    json.loads(r.text)


def test_valuation_api_defaults_from_metrics(env):
    _seed()
    r = env.client.post("/api/banks/valuation", json={"market": "CN", "code": "600036"})
    assert r.status_code == 200
    body = r.json()
    used = body["assumptions_used"]
    assert used["roe"]["value"] == pytest.approx(0.1344) and used["roe"]["source"] == "fact_default"
    assert used["ke"]["value"] == 0.10 and used["ke"]["source"] == "default"
    assert used["g"]["value"] == 0.03 and used["g"]["source"] == "default"
    assert used["payout"]["value"] == pytest.approx(0.3537) and used["payout"]["source"] == "fact_default"
    assert used["bps"]["value"] == 46.87 and used["eps"]["value"] == 5.70
    assert used["price"]["value"] == 44.09
    expected = 46.87 * (0.1344 - 0.03) / (0.10 - 0.03)
    assert body["anchors"]["pb_roe"]["value"] == pytest.approx(expected, abs=1e-6)
    assert body["facts"]["price"] == 44.09 and body["facts"]["roe"] == pytest.approx(0.1344)
    assert body["facts"]["report_period"] == "2026-09-30"
    # 三锚并列，无综合加权字段
    for key in ("composite", "weighted_value", "score"):
        assert key not in body


def test_valuation_api_edge_cases(env):
    _seed()
    # Ke = g → 不适用，不产生 NaN/∞/负目标价
    r = env.client.post("/api/banks/valuation", json={
        "market": "CN", "code": "600036",
        "assumptions": {"ke": 0.10, "g": 0.10}})
    assert r.status_code == 200
    body = r.json()
    assert body["valuation_available"] is False
    assert body["primary_anchor"] is None
    for key in ("pb_roe", "ri", "ddm"):
        assert body["anchors"][key]["applicable"] is False
        assert "要求回报必须大于永续增长" in body["anchors"][key]["reason"]
        assert body["anchors"][key]["value"] is None
    assert body["bands"]["watch_prices"] is None
    assert "NaN" not in r.text and "Infinity" not in r.text
    # 未刷新过的标的：缺 BPS/EPS → 估值不可用并写明缺失项
    r2 = env.client.post("/api/banks/valuation", json={
        "market": "CN", "code": "002839", "assumptions": {"roe": 0.11}})
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["valuation_available"] is False
    assert set(b2["missing"]) >= {"bps", "eps", "price"}
    assert "缺少 BPS" in b2["anchors"]["pb_roe"]["reason"]
    # 情景覆盖 + 乐观/悲观同步更新
    r3 = env.client.post("/api/banks/valuation", json={
        "market": "CN", "code": "600036",
        "scenarios": {"optimistic": {"roe": 0.16, "g": 0.04}}})
    assert r3.status_code == 200
    sc = r3.json()["scenarios"]
    assert sc["optimistic"]["assumptions"]["roe"] == pytest.approx(0.16)
    assert sc["optimistic"]["assumptions"]["g"] == pytest.approx(0.04)
    assert sc["optimistic"]["source"] == "override"
    assert sc["optimistic"]["anchors"]["pb_roe"]["value"] > sc["base"]["anchors"]["pb_roe"]["value"]
    assert sc["conservative"]["anchors"]["pb_roe"]["value"] < sc["base"]["anchors"]["pb_roe"]["value"]


def test_valuation_api_invalid_inputs(env):
    _seed()
    url = "/api/banks/valuation"
    assert env.client.post(url, json={"market": "CN", "code": "999999"}).status_code == 404
    assert env.client.post(url, json={"market": "US", "code": "JPM"}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"foo": 1}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"roe": 5}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"payout": 1.5}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"years": 0}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"bps": -1}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "assumptions": {"price": 0}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "scenarios": {"unknown": {"roe": 0.1}}}).status_code == 422
    assert env.client.post(url, json={"market": "CN", "code": "600036",
                                      "scenarios": {"base": {"foo": 1}}}).status_code == 422
    assert env.client.post(url, content=b"{not json",
                           headers={"Content-Type": "application/json"}).status_code == 422
    assert env.client.post(url, json={"code": "600036"}).status_code == 422


def test_valuation_is_stateless(env):
    _seed()
    before = len(bank_store.list_metrics())
    r = env.client.post("/api/banks/valuation", json={
        "market": "CN", "code": "600036",
        "assumptions": {"ke": 0.11, "g": 0.02, "roe": 0.12, "bps": 20, "eps": 2, "price": 15}})
    assert r.status_code == 200
    assert len(bank_store.list_metrics()) == before
    assert bank_store.list_runs() == []
    # 计算不写缓存文件
    cache_dir = env.tmp / "banks" / "cache"
    assert not cache_dir.exists() or not list(cache_dir.iterdir())
    # 事实未被假设改写：再次默认计算仍用 DB 原始 facts
    r2 = env.client.post("/api/banks/valuation", json={"market": "CN", "code": "600036"})
    assert r2.json()["assumptions_used"]["bps"]["value"] == 46.87


# ---------------------------------------------------------------------------
# 刷新：运行锁 409 / 真实（fake fetch）流程 / 降级保留快照
# ---------------------------------------------------------------------------
def test_refresh_lock_returns_409(env):
    _install_fakes(env.monkeypatch)
    lock = bank_refresh._run_lock
    assert lock.acquire(blocking=False)
    try:
        r = env.client.post("/api/banks/refresh", json={})
        assert r.status_code == 409
        assert "进行中" in r.json()["detail"]
    finally:
        lock.release()
    # 释放后可正常启动（202；空 body 合法 → 使用默认参数）
    r2 = env.client.post("/api/banks/refresh")
    assert r2.status_code == 202
    assert r2.json()["status"] == "running" and r2.json()["run_id"]
    status = _poll_done(env.client)
    assert status["running"] is False
    assert status["last_run"]["status"] == "succeeded"


def test_refresh_full_flow_and_overview(env):
    _install_fakes(env.monkeypatch)
    r = env.client.post("/api/banks/refresh", json={})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    status = _poll_done(env.client)
    last = status["last_run"]
    assert last["id"] == run_id and last["status"] == "succeeded"
    summary = last["summary"]
    assert summary["counts"]["CN"] == {"total": 42, "ok": 42, "stale": 0, "missing": 0}
    assert summary["counts"]["HK"] == {"total": 19, "ok": 19, "stale": 0, "missing": 0}
    assert summary["quote_sources"]["CN"] == "tencent:stock_zh_a_spot_tx"
    assert summary["quote_sources"]["HK"] == "sina:stock_hk_spot_sina"
    assert summary["fx"]["HKD/CNY"] == pytest.approx(0.85)
    assert summary["history"]["ok"] == 61 and summary["history"]["failed"] == 0
    assert len(bank_store.list_metrics()) == 61
    assert status["stale_count"] == 0 and status["metrics_rows"] == 61

    c = bank_store.get_metrics("CN", "600036")
    assert c["price"] == 44.09 and c["pb"] == 0.94 and c["pe"] == 7.27
    assert c["pe_kind"] == "ttm" and c["pb_kind"] == "vendor"
    assert c["market_cap"] == pytest.approx(11119.43e8)
    assert c["roe"] == pytest.approx(0.1344) and c["bps"] == 46.87 and c["eps_annual"] == 5.70
    assert c["dps"] == pytest.approx(2.016)
    assert c["payout_ratio"] == pytest.approx(0.3537)
    assert c["dividend_yield"] == pytest.approx(2.016 / 44.09, abs=1e-4)
    assert c["npl_ratio"] == 0.94 and c["cet1"] == 14.39 and c["nim"] == 1.82
    assert c["stale"] == 0 and c["stale_reason"] is None
    assert c["price_date"] == c["fetched_at"][:10]
    assert c["sources_json"]["quote"]["price_date_basis"] == "fetch_date"
    assert "pe_is_ttm" in c["flags_json"]
    # 5 年分位（历史末值 0.75 在 0.75..1.20 序列中 → 10% 分位）
    assert c["pb_hist_median"] == pytest.approx(0.975, abs=1e-6)
    assert c["pb_pct_5y"] == pytest.approx(0.1, abs=1e-6)

    hk = bank_store.get_metrics("HK", "03968")
    assert hk["price"] == 54.0 and hk["price_date"] == "2026-12-24"
    assert hk["fin_currency"] == "CNY" and hk["fx_quote_to_fin"] == pytest.approx(0.85)
    assert hk["pb"] == pytest.approx(54.0 * 0.85 / 46.867733, abs=1e-3)
    assert hk["pb_kind"] == "computed"
    assert hk["pe"] == pytest.approx(54.0 * 0.85 / 6.062091, abs=1e-3)
    assert hk["pe_kind"] == "ttm"
    assert hk["dps"] == pytest.approx(2.271866)
    # payout = dps / (年报EPS折港元) = 2.271866 / (5.70/0.85)
    assert hk["payout_ratio"] == pytest.approx(2.271866 / (5.70 / 0.85), abs=1e-3)
    assert hk["dividend_yield"] == pytest.approx(2.271866 / 54.0, abs=1e-3)
    assert hk["market_cap_cny"] == pytest.approx(2.0e11 * 0.85)
    # 港股质量指标未获取 → None（不写 0）+ flags
    for key in ("npl_ratio", "provision_coverage", "cet1", "nim", "disclosure_date"):
        assert hk[key] is None
    assert "quality_unavailable_hk" in hk["flags_json"]
    assert "disclosure_missing" in hk["flags_json"]
    assert "hk_pb_computed" in hk["flags_json"]

    h = bank_store.get_metrics("HK", "00005")
    assert h["fin_currency"] == "HKD" and h["fx_quote_to_fin"] == 1.0
    assert h["pb"] == pytest.approx(123.4 / 77.148203, abs=1e-3)
    assert h["market_cap"] == pytest.approx(21101.46e8)
    assert h["market_cap_cny"] == pytest.approx(21101.46e8 * 0.85)

    # 200 + 只读组装
    ov = env.client.get("/api/banks/overview", params={"market": "CN", "sort": "pb"}).json()
    assert ov["counts"] == {"rows": 42, "with_data": 42, "stale": 0, "missing": 0}
    assert ov["as_of"] == c["price_date"]
    assert ov["last_run"]["id"] == run_id and ov["last_run"]["status"] == "succeeded"
    hk_ov = env.client.get("/api/banks/overview", params={"market": "HK"}).json()
    assert hk_ov["counts"] == {"rows": 19, "with_data": 19, "stale": 0, "missing": 0}
    assert hk_ov["as_of"] == "2026-12-24"
    # runs 台账
    runs = env.client.get("/api/banks/runs").json()["items"]
    assert len(runs) == 1 and runs[0]["status"] == "succeeded"
    assert runs[0]["summary"]["counts"]["ok"] == 61
    # 详情带历史分位 + 默认估值输入
    detail = env.client.get("/api/banks/CN/600036").json()
    assert detail["history"]["pb_pct_5y"] == pytest.approx(0.1)
    assert detail["defaults"]["defaults"]["roe"]["value"] == pytest.approx(0.1344)
    # 刷新后估值 API 默认可算
    val = env.client.post("/api/banks/valuation", json={"market": "HK", "code": "03968"}).json()
    assert val["valuation_available"] is True
    assert val["anchors"]["pb_roe"]["applicable"] is True
    assert val["assumptions_used"]["roe"]["source"] == "fact_default"
    json.loads(json.dumps(val, allow_nan=False))


def test_refresh_uses_cache_within_ttl_and_force_refetches(env):
    _install_fakes(env.monkeypatch)
    counts = {"a_fin": 0, "a_div": 0, "hk_fin": 0, "hk_div": 0, "hist": 0}
    a_fin, a_div = bank_fetch.fetch_a_financial, bank_fetch.fetch_a_dividend
    hk_fin, hk_div = bank_fetch.fetch_hk_financial, bank_fetch.fetch_hk_dividend
    hist = bank_fetch.fetch_valuation_history

    def w_a_fin(code):
        counts["a_fin"] += 1
        return a_fin(code)

    def w_a_div(code):
        counts["a_div"] += 1
        return a_div(code)

    def w_hk_fin(code):
        counts["hk_fin"] += 1
        return hk_fin(code)

    def w_hk_div(code):
        counts["hk_div"] += 1
        return hk_div(code)

    def w_hist(market, code):
        counts["hist"] += 1
        return hist(market, code)

    env.monkeypatch.setattr(bank_fetch, "fetch_a_financial", w_a_fin)
    env.monkeypatch.setattr(bank_fetch, "fetch_a_dividend", w_a_div)
    env.monkeypatch.setattr(bank_fetch, "fetch_hk_financial", w_hk_fin)
    env.monkeypatch.setattr(bank_fetch, "fetch_hk_dividend", w_hk_div)
    env.monkeypatch.setattr(bank_fetch, "fetch_valuation_history", w_hist)

    res1 = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert res1["status"] == "succeeded"
    assert counts["a_fin"] == 42 and counts["a_div"] == 42
    # 第二次（TTL 内、不强制）→ 财报/分红全部命中缓存，不重抓
    res2 = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert res2["status"] == "succeeded"
    assert counts["a_fin"] == 42 and counts["a_div"] == 42
    assert res2["summary"]["cache"]["fin_cached"] == 42
    # 强制刷新 → 全部重抓
    res3 = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False,
                                force_fundamentals=True)
    assert res3["status"] == "succeeded"
    assert counts["a_fin"] == 84 and counts["a_div"] == 84
    # 港股 + 历史
    res4 = bank_refresh.run_now(trigger="manual", markets=["HK"], history=True)
    assert res4["status"] == "succeeded"
    assert counts["hk_fin"] == 19 and counts["hk_div"] == 19
    assert counts["hist"] == 19
    assert res4["summary"]["history"]["ok"] == 19


def test_refresh_degraded_keeps_previous_snapshot(env):
    _install_fakes(env.monkeypatch)
    first = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert first["status"] == "succeeded"
    before = bank_store.get_metrics("CN", "600036")
    assert before["stale"] == 0

    # 模拟招商银行财报抓取失败（先移除其缓存，使本次刷新无法回退旧缓存）
    real_fin = bank_fetch.fetch_a_financial

    def flaky_fin(code):
        if code == "600036":
            raise bank_fetch.FetchError("模拟财报源失败")
        return real_fin(code)

    (env.tmp / "banks" / "cache" / "fin_CN_600036.json").unlink()
    env.monkeypatch.setattr(bank_fetch, "fetch_a_financial", flaky_fin)
    res = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert res["status"] == "degraded"
    assert res["summary"]["counts"]["CN"]["ok"] == 41
    assert res["summary"]["counts"]["CN"]["stale"] == 1
    failed = res["summary"]["failed"]
    assert len(failed) == 1 and failed[0]["code"] == "600036"
    assert failed[0]["status"] == "stale" and "模拟财报源失败" in failed[0]["error"]
    # 上次成功快照不被清空，只标 stale
    after = bank_store.get_metrics("CN", "600036")
    assert after["stale"] == 1
    assert "保留上次快照" in after["stale_reason"] and "模拟财报源失败" in after["stale_reason"]
    for key in ("price", "pb", "bps", "roe", "eps_annual", "dps", "market_cap"):
        assert after[key] == before[key], key
    assert after["sources_json"] == before["sources_json"]
    # 其他银行正常更新（stale=0），再次 GET 仍 200
    other = bank_store.get_metrics("CN", "002142")
    assert other["stale"] == 0
    status = env.client.get("/api/banks/refresh/status").json()
    assert status["stale_count"] == 1
    assert status["stale"][0]["code"] == "600036"
    ov = env.client.get("/api/banks/overview", params={"market": "CN"})
    assert ov.status_code == 200
    assert ov.json()["counts"]["stale"] == 1
    assert ov.json()["last_run"]["status"] == "degraded"
    runs = env.client.get("/api/banks/runs").json()["items"]
    assert [r["status"] for r in runs[:2]] == ["degraded", "succeeded"]


def test_refresh_fetch_failure_with_cache_uses_stale_cache_and_marks_stale(env):
    """财报抓取失败但本地有过期缓存：沿用缓存并更新行情，该行标 stale、run 判 degraded。"""
    _install_fakes(env.monkeypatch)
    assert bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)["status"] == "succeeded"
    before = bank_store.get_metrics("CN", "600036")
    real_fin = bank_fetch.fetch_a_financial
    env.monkeypatch.setattr(bank_fetch, "fetch_a_financial", lambda code: (
        (_ for _ in ()).throw(bank_fetch.FetchError("模拟财报源失败"))
        if code == "600036" else real_fin(code)))
    # 行情源给出新的招商银行价格
    real_spot = bank_fetch.fetch_a_spot

    def spot2():
        snap = real_spot()
        snap["rows"]["600036"]["price"] = 46.0
        snap["rows"]["600036"]["pb"] = 0.98
        return snap

    env.monkeypatch.setattr(bank_fetch, "fetch_a_spot", spot2)
    res = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False,
                               force_fundamentals=True)
    assert res["status"] == "degraded"
    assert res["summary"]["counts"]["cache_stale"] == 1
    assert res["summary"]["counts"]["CN"]["ok"] == 42
    row = bank_store.get_metrics("CN", "600036")
    assert row["stale"] == 1
    assert "使用过期缓存" in row["stale_reason"]
    assert "stale_cache_used" in row["flags_json"]
    # 行情已更新，财报沿用旧缓存（bps/roe 不变）
    assert row["price"] == 46.0 and row["pb"] == 0.98
    assert row["bps"] == before["bps"] and row["roe"] == before["roe"]


def test_refresh_retry_clears_stale(env):
    _install_fakes(env.monkeypatch)
    assert bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)["status"] == "succeeded"
    real_fin = bank_fetch.fetch_a_financial
    # 移除 601169 的财报缓存 → 抓取失败时无处回退 → 保留旧快照并标 stale
    (env.tmp / "banks" / "cache" / "fin_CN_601169.json").unlink()
    env.monkeypatch.setattr(bank_fetch, "fetch_a_financial", lambda code: (
        (_ for _ in ()).throw(bank_fetch.FetchError("down")) if code == "601169" else real_fin(code)))
    res = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert res["status"] == "degraded"
    assert bank_store.get_metrics("CN", "601169")["stale"] == 1
    # 恢复后再次刷新（601169 缓存缺失 → 重新抓取成功）→ stale 清零
    env.monkeypatch.setattr(bank_fetch, "fetch_a_financial", real_fin)
    res2 = bank_refresh.run_now(trigger="manual", markets=["CN"], history=False)
    assert res2["status"] == "succeeded"
    row = bank_store.get_metrics("CN", "601169")
    assert row["stale"] == 0 and row["stale_reason"] is None


def test_refresh_all_sources_fail_reports_failed_without_500(env):
    def _boom(*args, **kwargs):
        raise bank_fetch.FetchError("网络不可用（模拟）")

    for name in ("fetch_a_spot", "fetch_hk_spot", "fetch_hk_ah_spot", "fetch_fx"):
        env.monkeypatch.setattr(bank_fetch, name, _boom)
    r = env.client.post("/api/banks/refresh", json={"history": False})
    assert r.status_code == 202
    status = _poll_done(env.client)
    last = status["last_run"]
    assert last["status"] == "failed"
    summary = last["summary"]
    assert summary["counts"]["ok"] == 0
    assert summary["counts"]["CN"]["missing"] == 42
    assert summary["counts"]["HK"]["missing"] == 19
    assert len(summary["failed"]) == 61
    assert bank_store.list_metrics() == []
    assert last["error"] and "网络不可用" in last["error"]
    # 页面仍 200 诚实空态
    ov = env.client.get("/api/banks/overview")
    assert ov.status_code == 200
    assert ov.json()["counts"]["with_data"] == 0 and ov.json()["counts"]["missing"] == 61
    runs = env.client.get("/api/banks/runs").json()["items"]
    assert runs[0]["status"] == "failed"


def test_refresh_hk_quotes_fail_but_cn_succeeds_degraded(env):
    _install_fakes(env.monkeypatch)

    def _boom(*args, **kwargs):
        raise bank_fetch.FetchError("港股源不可用（模拟）")

    env.monkeypatch.setattr(bank_fetch, "fetch_hk_spot", _boom)
    res = bank_refresh.run_now(trigger="manual", history=False)
    assert res["status"] == "degraded"
    counts = res["summary"]["counts"]
    assert counts["CN"] == {"total": 42, "ok": 42, "stale": 0, "missing": 0}
    assert counts["HK"] == {"total": 19, "ok": 0, "stale": 0, "missing": 19}
    assert len(bank_store.list_metrics()) == 42
    assert bank_store.get_metrics("HK", "00005") is None


def test_refresh_history_failure_is_degraded_and_preserves_stats(env):
    _install_fakes(env.monkeypatch)
    assert bank_refresh.run_now(trigger="manual", markets=["CN"], history=True)["status"] == "succeeded"
    before = bank_store.get_metrics("CN", "600036")
    assert before["pb_pct_5y"] == pytest.approx(0.1)

    def _boom(market, code):
        raise bank_fetch.FetchError("历史接口失败（模拟）")

    env.monkeypatch.setattr(bank_fetch, "fetch_valuation_history", _boom)
    res = bank_refresh.run_now(trigger="manual", markets=["CN"], history=True)
    assert res["status"] == "degraded"
    assert res["summary"]["history"]["ok"] == 0
    assert res["summary"]["history"]["failed"] == 42
    after = bank_store.get_metrics("CN", "600036")
    # 旧分位统计保留（COALESCE/携带），并追加 history_failed flag
    assert after["pb_pct_5y"] == before["pb_pct_5y"]
    assert after["pb_hist_median"] == before["pb_hist_median"]
    assert "history_failed" in after["flags_json"]
    assert after["stale"] == 0  # 历史阶段失败不把行情/财报行标 stale


def test_mark_interrupted(env):
    bank_store.start_record("manual", "run-stuck", "2026-12-25T19:00:00+08:00")
    assert bank_store.latest_run()["status"] == "running"
    n = bank_refresh.mark_interrupted()
    assert n == 1
    last = bank_store.latest_run()
    assert last["status"] == "failed" and "中断" in last["error"]


# ---------------------------------------------------------------------------
# universe / store 细节
# ---------------------------------------------------------------------------
def test_universe_counts_and_dual_listed():
    assert len(universe.A_SHARES) == 42
    assert len(universe.HK_CORE) == 19
    assert universe.category_counts("CN") == {"国有大行": 6, "股份行": 9, "城商行": 17, "农商行": 10}
    assert universe.category_counts("HK") == {"内银H股": 14, "香港本地及国际": 5}
    assert universe.US == [] and universe.BANK_US_ENABLED is False
    keys = [(x["market"], x["code"]) for x in universe.ALL]
    assert len(keys) == len(set(keys))
    # 张家港行 002839 显式在列（名称不含“银行”）
    zjg = universe.get("CN", "002839")
    assert zjg and zjg["name"] == "张家港行" and zjg["category"] == "农商行"
    # 恒生银行 00011 已剔除
    assert universe.get("HK", "00011") is None
    # A+H 拆行：14 只 dual_listed，a_code 均指向 A 股名单；5 只香港本地/国际
    dual = [x for x in universe.HK_CORE if x["dual_listed"]]
    assert len(dual) == 14
    cn_codes = {x["code"] for x in universe.A_SHARES}
    for x in dual:
        assert x["a_code"] in cn_codes, x
    assert sum(1 for x in universe.HK_CORE if not x["dual_listed"]) == 5
    # 代码规范化
    assert universe.normalize_code("CN", "600036.SH") == "600036"
    assert universe.normalize_code("HK", "5") == "00005"
    assert universe.normalize_code("HK", "3968.HK") == "03968"


def test_history_stats_window_and_min_points(env):
    _seed()
    # 样本不足 → None
    bank_store.upsert_pb_daily("CN", "600036", _fake_history_rows()[:5], "baidu", "t")
    st = bank_store.history_stats("CN", "600036")
    assert st["pb_hist_median"] is None and st["pb_pct_5y"] is None and st["pb_hist_n"] == 5
    # 写入 60 点（近 6 个月）→ 计算
    bank_store.upsert_pb_daily("CN", "600036", _fake_history_rows(), "baidu", "t")
    st = bank_store.history_stats("CN", "600036")
    assert st["pb_hist_n"] == 60
    assert st["pb_hist_median"] == pytest.approx(0.975)
    assert st["pb_pct_5y"] == pytest.approx(0.1)
    # 超过 5 年的旧点不进窗口
    old = [{"date": f"2019-01-{d:02d}", "pb": 9.9, "pe": 1.0} for d in range(1, 20)]
    bank_store.upsert_pb_daily("CN", "600036", old, "baidu", "t")
    st2 = bank_store.history_stats("CN", "600036")
    assert st2["pb_hist_n"] == 60 and st2["pb_hist_median"] == pytest.approx(0.975)
    stats = bank_store.update_history_stats("CN", "600036")
    assert stats["pb_pct_5y"] == pytest.approx(0.1)
    row = bank_store.get_metrics("CN", "600036")
    assert row["pb_hist_median"] == pytest.approx(0.975)
    assert row["pb_pct_5y"] == pytest.approx(0.1)
