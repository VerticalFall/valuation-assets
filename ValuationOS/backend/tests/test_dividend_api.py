# -*- coding: utf-8 -*-
"""红利数据底座：存储/刷新编排失败保留旧快照/API 契约（fixture，不联网）。"""
from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app import main as main_module
from app.routers import dividend as dividend_router
from app.services import dividend_data as data
from app.services import dividend_refresh as refresh
from app.services import dividend_store as store

TODAY = date.today().isoformat()
WEIGHT_ASOF = "2026-11-30"


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    return app_db


@pytest.fixture()
def client(tmp_db):
    return TestClient(main_module.app)


# ---------------------------------------------------------------------------
# 数据种子
# ---------------------------------------------------------------------------
def _seed_snapshot(code="000922", *, close=5507.42, pe=9.10, stale=0,
                   manual=0, asof=None):
    store.upsert_index_meta({**{k: v for k, v in data.CORE_INDICES[code].items()
                               if k not in ("tr_code", "aliases")},
                             "code": code, "updated_at": "2026-12-09T20:00:00+08:00"})
    store.write_snapshot({
        "code": code, "asof": asof or TODAY, "close": close, "pe_ttm": pe,
        "pe_pct_5y": 98.2, "pe_pct_10y": 83.4,
        "price_baseline": 5642.0, "price_band_low": 5448.0,
        "price_band_high": 5843.0, "price_z": -0.69,
        "dy1": 4.46, "dy2": 4.27, "pe1": 9.34, "pe2": 10.86,
        "valuation_date": TODAY, "tr_1y": 5.0, "tr_3y": 28.7, "tr_5y": 38.6,
        "weight_asof": WEIGHT_ASOF, "source": "中证指数",
        "fetched_at": "2026-12-09T20:00:00+08:00",
        "manual": manual, "stale": stale,
        "stale_reason": "手工 factsheet" if manual else None,
        "notes_json": {"pe_percentile": {"10y": {"pct": 83.4, "samples": 2429,
                                                 "insufficient": False}}},
    })


def _seed_weights(code="000922"):
    rows = [
        {"code": "600036", "name": "招商银行", "weight": 10.0,
         "industry_l1": "金融", "industry_l2": "银行"},
        {"code": "601088", "name": "中国神华", "weight": 8.0,
         "industry_l1": "能源", "industry_l2": "能源"},
        {"code": "601006", "name": "大秦铁路", "weight": 6.0,
         "industry_l1": "工业", "industry_l2": "交通运输"},
        {"code": "600519", "name": "贵州茅台", "weight": 5.0,
         "industry_l1": "主要消费", "industry_l2": "食品、饮料与烟草"},
        {"code": "000333", "name": "美的集团", "weight": 4.0,
         "industry_l1": "可选消费", "industry_l2": "耐用消费品"},
    ]
    store.write_weights(code, WEIGHT_ASOF, rows, "中证指数", "2026-12-09T20:00:00+08:00")
    agg = {"level1": [{"industry": "金融", "weight": 27.0},
                      {"industry": "能源", "weight": 22.8},
                      {"industry": "工业", "weight": 15.1},
                      {"industry": "主要消费", "weight": 11.1},
                      {"industry": "可选消费", "weight": 6.0}],
           "level2": [{"industry": "银行", "weight": 24.9},
                      {"industry": "能源", "weight": 22.8},
                      {"industry": "交通运输", "weight": 15.1},
                      {"industry": "食品、饮料与烟草", "weight": 11.1}],
           "coverage": 0.996, "unmapped_weight": 0.4}
    store.write_industry(code, WEIGHT_ASOF, agg, "中证指数·官方CICS行业分类", 1)
    store.write_industry(code, WEIGHT_ASOF, agg, "中证指数·官方CICS行业分类", 2)


def _seed_etf(code="512890", *, basket=False):
    static = data.CORE_ETFS[code]
    store.upsert_etf({
        "code": code, "name": static["name"], "index_code": static["index_code"],
        "exchange": static["exchange"], "price": 1.24, "price_date": TODAY,
        "shares": 2.3e10, "shares_date": TODAY,
        "aum_est": round(2.3e10 * 1.24, 2), "pcf_date": TODAY if basket else None,
        "fee_manage": static["fee_manage"], "fee_custody": static["fee_custody"],
        "fee_note": static["fee_note"], "source": "新浪财经 + 上交所",
        "fetched_at": "2026-12-09T20:00:00+08:00", "stale": 0, "stale_reason": None,
    })
    if basket:
        rows = [
            {"code": "600036", "name": "招商银行", "weight": 11.56,
             "industry_l1": "金融", "industry_l2": "银行"},
            {"code": "600519", "name": "贵州茅台", "weight": 9.42,
             "industry_l1": "主要消费", "industry_l2": "食品、饮料与烟草"},
            {"code": "000333", "name": "美的集团", "weight": 9.67,
             "industry_l1": "可选消费", "industry_l2": "耐用消费品"},
        ]
        store.write_basket(code, TODAY, rows, "交易所 PCF 篮子（腾讯行情估算市值占比）",
                           "2026-12-09T20:00:00+08:00")


def _seed_all():
    _seed_snapshot("000922")
    _seed_snapshot("H30269", close=11293.16, pe=8.65)
    _seed_snapshot("930955", close=11878.00, pe=9.35)
    _seed_snapshot("CSPSADRP", close=None, pe=11.57, stale=1, manual=1,
                   asof="2025-11-28")
    _seed_weights("000922")
    _seed_etf("512890", basket=True)
    _seed_etf("515100")
    store.start_record("manual", "seed-run", "2026-12-09T20:00:00+08:00")
    store.finish_record("seed-run", "succeeded", stage="done",
                        finished_at="2026-12-09T20:01:00+08:00",
                        summary={"counts": {"indices_ok": 3, "indices_total": 3}})


# ---------------------------------------------------------------------------
# API 契约
# ---------------------------------------------------------------------------
def test_overview_contract(client):
    _seed_all()
    r = client.get("/api/dividend/overview")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["indices"]) == 4
    card = next(i for i in body["indices"] if i["code"] == "000922")
    assert card["close"] == 5507.42
    assert card["pe_ttm"] == 9.10
    assert card["dy1"] == 4.46
    assert card["pe_pct_10y"] == 83.4
    assert card["price_z"] == -0.69
    assert card["weight_asof"] == WEIGHT_ASOF
    assert card["asof"] == TODAY
    assert card["stale"] is False
    assert card["key_industries"]["bank"] == 24.9
    assert card["methodology_version"] == "V1.3"
    sp = next(i for i in body["indices"] if i["code"] == "CSPSADRP")
    assert sp["manual"] is True and sp["stale"] is True and sp["asof"] == "2025-11-28"
    assert body["last_run"]["status"] == "succeeded"
    assert len(body["etfs"]) == 4
    etf = next(e for e in body["etfs"] if e["code"] == "512890")
    assert etf["fee_manage"] == 0.50
    assert etf["aum_note"].startswith("规模=份额×收盘价")
    assert etf["stale"] is False
    missing = next(e for e in body["etfs"] if e["code"] == "563020")
    assert missing["price"] is None and missing["stale"] is True
    assert missing["fee_note"] and "已核" in missing["fee_note"]
    # 门户卡：low-vol bank share 缺失时不应伪造
    h = next(i for i in body["indices"] if i["code"] == "H30269")
    assert h["key_industries"]["bank"] is None


def test_compare_contract_and_validation(client):
    _seed_all()
    r = client.get("/api/dividend/compare", params={"codes": "000922,H30269"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["codes"] == ["000922", "H30269"]
    item = body["items"][0]
    assert item["methodology"]["weighting"] == "股息率加权"
    assert item["industry"]["key"]["bank"] == 24.9
    assert item["industry"]["coverage"] == 0.996
    assert item["top10"][0]["name"] == "招商银行"
    assert item["etfs"] == [] or all(e["index_code"] == "000922" for e in item["etfs"])
    h = body["items"][1]
    assert h["methodology"]["effective"] == "2026-12-14"
    assert h["methodology"]["warning"] and "12-14" in h["methodology"]["warning"]
    assert h["metrics"]["weight_asof"] == WEIGHT_ASOF

    assert client.get("/api/dividend/compare?codes=BAD").status_code == 400
    assert client.get("/api/dividend/compare?codes=").status_code == 400
    assert client.get(
        "/api/dividend/compare?codes=000922,H30269,930955,CSPSADRP,H30269"
    ).status_code == 400
    # 去重后 4 个合法
    ok = client.get(
        "/api/dividend/compare?codes=000922,H30269,930955,CSPSADRP").status_code
    assert ok == 200


def test_index_and_etf_detail(client):
    _seed_all()
    r = client.get("/api/dividend/index/000922")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == "000922" and body["top10"]
    assert body["top10_source"].startswith("中证指数")
    sp = client.get("/api/dividend/index/CSPSADRP").json()
    assert sp["manual"] is True and sp["note"]
    assert client.get("/api/dividend/index/399324").status_code == 404

    e = client.get("/api/dividend/etf/512890").json()
    assert e["code"] == "512890"
    assert e["aum_est"] == round(2.3e10 * 1.24, 2)
    assert e["basket"]["asof"] == TODAY
    assert e["basket"]["industry_l1"][0]["industry"] == "金融"
    e2 = client.get("/api/dividend/etf/563020").json()
    assert e2["price"] is None and e2["stale"] is True
    assert client.get("/api/dividend/etf/999999").status_code == 404


def test_search_contract(client):
    _seed_all()
    for q, code in (("低波50", "H30269"), ("512890", "512890"),
                    ("标普红利", "CSPSADRP"), ("标普红利", "562060"),
                    ("zhongzhenghongli", "000922")):
        r = client.get("/api/dividend/search", params={"q": q})
        assert r.status_code == 200
        items = r.json()["items"]
        assert any(i["code"] == code for i in items), (q, items)
    empty = client.get("/api/dividend/search", params={"q": ""}).json()
    assert empty["items"] == []


def test_refresh_post_202_409_and_runs(client, monkeypatch):
    _seed_all()
    monkeypatch.setattr(refresh, "start_run", lambda trigger="manual": "rid-1")
    r = client.post("/api/dividend/refresh")
    assert r.status_code == 202
    assert r.json() == {"run_id": "rid-1", "status": "running"}

    def boom(trigger="manual"):
        raise refresh.RunInProgress("已有运行")

    monkeypatch.setattr(refresh, "start_run", boom)
    assert client.post("/api/dividend/refresh").status_code == 409

    runs = client.get("/api/dividend/runs?limit=5").json()["items"]
    assert runs and runs[0]["id"] == "seed-run"
    status = client.get("/api/dividend/refresh/status")
    assert status.status_code == 200
    body = status.json()
    for key in ("enabled", "cron", "retry_cron", "scheduler_running", "next_run",
                "last_run", "stale", "stale_indices", "stale_etfs"):
        assert key in body
    assert body["last_run"]["id"] == "seed-run"


def test_old_dividend_endpoints_kept(client):
    assert client.get("/api/dividend/framework").status_code == 200
    assert client.get("/api/dividend/workbooks").status_code == 200


# ---------------------------------------------------------------------------
# 刷新：失败保留旧快照 + stale；不写 0
# ---------------------------------------------------------------------------
def test_refresh_failure_keeps_previous_snapshot_and_marks_stale(tmp_db, monkeypatch):
    _seed_snapshot("000922", close=5507.42, stale=0)

    def fail(*a, **k):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(refresh.data, "fetch_index_all", fail)
    monkeypatch.setattr(refresh.data, "load_cics_map", fail)
    monkeypatch.setattr(refresh.data, "fetch_etf_scale", fail)
    monkeypatch.setattr(refresh.data, "fetch_etf_history", fail)
    monkeypatch.setattr(refresh.data.time, "sleep", lambda s: None)
    monkeypatch.setattr(refresh.data, "_sleep", lambda s=0.4: None)

    result = refresh.run_now("manual")
    assert result["status"] in ("failed", "degraded")

    snap = store.latest_snapshot("000922")
    assert snap["asof"] == TODAY
    assert snap["close"] == 5507.42          # 旧快照保留
    assert snap["stale"] == 1
    assert snap["stale_reason"] and "刷新失败" in snap["stale_reason"]
    rows = store.list_runs(5)
    assert rows and rows[0]["status"] in ("failed", "degraded")
    # 不写 0：没有任何 asof 新行、没有 close=0 的行
    with app_db.connect() as conn:
        zero = conn.execute(
            "SELECT COUNT(*) AS n FROM dividend_index_snapshot WHERE close=0"
        ).fetchone()["n"]
    assert zero == 0


# ---------------------------------------------------------------------------
# 刷新：成功链路（fixture 假数据，验证指标/行业/权重/ETF/标普手工）
# ---------------------------------------------------------------------------
def _business_days(start: str, end: str) -> list[str]:
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    out, cur = [], d0
    while cur <= d1:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _daily_frame(base: float) -> pd.DataFrame:
    days = _business_days("2019-01-01", TODAY)
    rows = []
    for i, d in enumerate(days):
        rows.append({
            "日期": d,
            "收盘": round(base * math.exp(0.0002 * i) * (1 + 0.03 * math.sin(i / 50)), 2),
            "滚动市盈率": round(8 + 2 * math.sin(i / 70), 2),
        })
    return pd.DataFrame(rows)


def _weights_frame(code: str, n: int) -> pd.DataFrame:
    rows = []
    if code == "000922":
        # 98 只各 1.0 + 1 只 1.6 + 1 只未映射 0.4 = 100（覆盖率 99.6%）
        for i in range(n - 2):
            rows.append({"日期": WEIGHT_ASOF, "成分券代码": f"{i + 1:06d}",
                         "成分券名称": f"C{i}", "权重": 1.0})
        rows.append({"日期": WEIGHT_ASOF, "成分券代码": "000199",
                     "成分券名称": "映射股", "权重": 1.6})
        rows.append({"日期": WEIGHT_ASOF, "成分券代码": "999999",
                     "成分券名称": "未映射股", "权重": 0.4})
    else:
        w = 100.0 / n
        for i in range(n):
            rows.append({"日期": WEIGHT_ASOF, "成分券代码": f"{i + 1:06d}",
                         "成分券名称": f"C{i}", "权重": w})
    return pd.DataFrame(rows)


def _cics_map() -> dict:
    groups = [("金融", "银行"), ("能源", "能源"), ("工业", "交通运输"),
              ("主要消费", "食品、饮料与烟草"), ("可选消费", "耐用消费品")]
    return {f"{i:06d}": {"l1": groups[i % 5][0], "l2": groups[i % 5][1]}
            for i in range(1, 200)}


def _install_success_mocks(monkeypatch):
    daily = {}
    for code, base in (("000922", 5000), ("H00922", 6200), ("H30269", 11000),
                       ("H20269", 12500), ("930955", 11800), ("H20955", 13000)):
        daily[code] = _daily_frame(base)
    monkeypatch.setattr(refresh.data, "fetch_index_daily",
                        lambda symbol, **k: daily[symbol])
    values = {
        "000922": ("2026-12-09", 9.34, 10.86, 4.46, 4.27),
        "H30269": ("2026-12-09", 8.80, 8.09, 4.56, 4.79),
        "930955": ("2026-12-09", 9.60, 10.10, 4.49, 4.82),
    }
    monkeypatch.setattr(refresh.data, "fetch_index_value", lambda code: pd.DataFrame({
        "日期": [values[code][0]], "市盈率1": [values[code][1]],
        "市盈率2": [values[code][2]], "股息率1": [values[code][3]],
        "股息率2": [values[code][4]],
    }))
    monkeypatch.setattr(refresh.data, "fetch_index_weights",
                        lambda code: _weights_frame(code, data.CORE_INDICES[code]["sample_size"]))
    monkeypatch.setattr(refresh.data, "fetch_index_all", lambda: pd.DataFrame({
        "指数代码": ["000922", "H30269", "930955"],
        "指数简称": ["中证红利", "红利低波", "红利低波100"],
        "基日": ["2004-12-31", "2005-12-30", "2005-12-30"],
        "发布时间": ["2008-05-26", "2013-12-19", "2017-05-26"],
        "样本数量": [100, 50, 100],
    }))
    monkeypatch.setattr(refresh.data, "load_cics_map",
                        lambda *a, **k: (_cics_map(),
                                         {"file": "fixture", "rows": 199,
                                          "source": "中证指数·官方CICS行业分类"}))
    monkeypatch.setattr(refresh.data, "fetch_etf_history", lambda symbol: pd.DataFrame({
        "date": ["2026-12-08", TODAY], "close": [1.20, 1.24],
    }))
    monkeypatch.setattr(refresh.data, "fetch_etf_scale", lambda d: pd.DataFrame({
        "基金代码": list(data.CORE_ETFS),
        "基金简称": [data.CORE_ETFS[c]["name"] for c in data.CORE_ETFS],
        "统计日期": [TODAY] * len(data.CORE_ETFS),
        "基金份额": [2.3e10, 1.0e10, 4.0e9, 2.2e9],
    }))
    monkeypatch.setattr(refresh.data, "fetch_etf_holdings", lambda code: pd.DataFrame({
        "证券代码": [f"{i + 1:06d}" for i in range(100)],
        "证券简称": [f"H{i}" for i in range(100)],
        "市值占比": [1.0] * 100,
    }))
    monkeypatch.setattr(refresh.data, "fetch_etf_pcf",
                        lambda code: pd.DataFrame({"交易日期": [TODAY]}))
    monkeypatch.setattr(refresh.data.time, "sleep", lambda s: None)
    monkeypatch.setattr(refresh.data, "_sleep", lambda s=0.4: None)
    monkeypatch.setattr("app.services.leek.calendar.last_trading_day",
                        lambda ref=None: date.fromisoformat(TODAY))
    # 原始数据落盘在测试中禁用（不污染 backend/data）
    monkeypatch.setattr(refresh.data, "save_raw", lambda *a, **k: None)


def test_refresh_success_writes_all_snapshots(tmp_db, monkeypatch):
    # 模拟行情只生成周一到周五。周末运行时让模拟交易日与最后一根日线一致。
    monkeypatch.setitem(globals(), "TODAY", _business_days("2019-01-01", TODAY)[-1])
    _install_success_mocks(monkeypatch)
    result = refresh.run_now("manual")
    assert result["status"] == "succeeded", result

    snap = store.latest_snapshot("000922")
    assert snap["asof"] == TODAY
    assert snap["close"] == _daily_frame(5000).iloc[-1]["收盘"]
    assert snap["pe_ttm"] is not None
    assert snap["pe_pct_10y"] is not None
    assert snap["dy1"] == 4.46 and snap["pe1"] == 9.34
    assert snap["weight_asof"] == WEIGHT_ASOF
    assert snap["stale"] == 0

    asof, weights = store.latest_weights("000922")
    assert asof == WEIGHT_ASOF and len(weights) == 100
    ind = store.latest_industry("000922")
    assert ind["coverage"] == 0.996
    assert any(x["industry"] == "金融" for x in ind["level1"])
    assert any(x["industry"] == "银行" for x in ind["level2"])
    assert round(sum(x["weight"] for x in ind["level1"]), 1) == 99.6

    h = store.latest_snapshot("H30269")
    assert h["weight_asof"] == WEIGHT_ASOF
    payload = store.index_payload("H30269")
    assert payload["methodology"]["warning"]  # 12-14 生效 > 11-30 权重日

    etf = store.etf_row("512890")
    assert etf["price"] == 1.24 and etf["price_date"] == TODAY
    assert etf["shares"] == 2.3e10
    assert etf["aum_est"] == round(2.3e10 * 1.24, 2)
    assert etf["pcf_date"] == TODAY
    basket = store.latest_basket("512890")
    assert basket and len(basket["rows"]) == 100

    sp = store.latest_snapshot("CSPSADRP")
    assert sp["manual"] == 1 and sp["asof"] == "2025-11-28"
    assert sp["pe_ttm"] == 11.57 and sp["dy1"] == 4.85
    sp_ind = store.latest_industry("CSPSADRP")
    assert sp_ind["asof"] == TODAY
    assert sp_ind["source"].startswith("ETF PCF 篮子")

    run = store.latest_run()
    assert run["status"] == "succeeded" and run["trigger"] == "manual"
    overview = store.overview_payload()
    assert overview["stale"] is False
    assert len(overview["indices"]) == 4
    assert len(overview["etfs"]) == 4
