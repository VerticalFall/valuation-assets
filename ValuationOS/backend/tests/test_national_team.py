# -*- coding: utf-8 -*-
"""国家队持仓后端：payload 红线校验、RMSE 门槛、stale、运行台账/API、调度与迁移。"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import db as app_db
from app.config import Settings
from app.main import app
from app.routers import national_team as nt_router
from app.services.national_team import archiver
from app.services.national_team import payload as nt_payload
from app.services.national_team import runner
from app.services.national_team import scheduler as nt_scheduler

TZ = ZoneInfo("Asia/Shanghai")

SSE_CODES = ["510300", "510310", "510330", "510050", "510180",
             "510500", "512500", "512100", "560010", "588000", "588080"]
SZSE_CODES = ["159919", "159845", "159629", "159915", "159977"]
ALL_CODES = SSE_CODES + SZSE_CODES

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = PROJECT_ROOT / "skills" / "national-team-etf"
RUNTIME_DIR = PROJECT_ROOT / "backend" / "data" / "national_team"


def make_payload(**over) -> dict:
    """构造一份结构完整、通过校验的 payload（16 只 / 11+5 / 完整 sh0+pxS）。"""
    share_date = over.pop("share_date", "2026-12-08")
    s0 = over.pop("s0", "2026-12-05")
    price_date = over.pop("price_date", share_date)
    etfs = []
    for i, code in enumerate(ALL_CODES):
        default_shnow = 100 + i
        shnow = over.pop(f"shnow_{code}", default_shnow)
        px = 2.0 + i * 0.1
        etfs.append({
            "code": code, "name": f"ETF{i}", "grp": "沪深300" if i % 2 == 0 else "科创",
            "wide": i % 2 == 0,
            "sh630": 50.0, "inst630": 40.0, "per630": 10.0,
            "shnow": shnow, "px": px, "mv": round(shnow * px, 2),
            "shDay": share_date, "pxDay": price_date,
            "shSource": "szse" if code.startswith("159") else "sse",
            "pxSource": "em", "nav630": 1.5,
        })
    sh0 = {c: 90 + i for i, c in enumerate(ALL_CODES)}
    px_s = {c: 2.0 + i * 0.1 for i, c in enumerate(ALL_CODES)}
    payload = {
        "etfs": etfs,
        "daily": {"dates": ["2026-12-04", s0, share_date],
                  "cum": [100.0, 110.0, 120.0], "net": [0.0, 10.0, 20.0]},
        "roll": {}, "hist": {"verified": False, "p2606": 1, "p2506": 2},
        "seq": {"dates": ["2026-12-04", s0, share_date],
                "bw": [0.0, 10.0, 20.0], "bg": [0.0, 5.0, 6.0],
                "cov": [11, 11, 11],
                "lastSh": {c: 100 + i for i, c in enumerate(SSE_CODES)},
                "lastDate": share_date},
        "ref": {"S": share_date, "S0": s0, "P": price_date or share_date,
                "sh0": sh0, "pxS": px_s,
                "pxS0": dict(px_s), "sh0_missing_copy": {},
                "noDaily": [], "price_missing": []},
        "asof": "2026-12-09 21:40",
        "asof_share": share_date,
        "asof_share_szse": price_date,
        "asof_price": price_date,
        "latest_trading_day": price_date or share_date,
        "hist_verified": False,
        "szse_missing": [],
        "est": {"b0": -137.2, "b1": 0.71, "rmse": 56.0, "n": 87, "model_ok": True,
                "model_gate": {"rmse_max": 100.0, "min_samples": 60,
                               "turnover_cov": 11, "min_turnover_cov": 10}},
    }
    payload.update(over)
    return payload


# ---------------------------------------------------------------------------
# payload 校验/摘要
# ---------------------------------------------------------------------------
def test_payload_summary_bridge_dates_and_sums():
    p = make_payload()
    s = nt_payload.validate_payload(p)
    assert s["bridge"]["sse"] == 11 and s["bridge"]["szse"] == 5 and s["bridge"]["total"] == 16
    assert s["share_date"] == "2026-12-08" and s["price_date"] == "2026-12-08"
    assert s["share_stale"] is False and s["price_stale"] is False and s["stale"] is False
    assert s["net_wide"] == 20.0 and s["net_growth"] == 6.0 and s["net_sse"] == 26.0
    assert s["cum_net"] == 120.0
    expected_full = round(sum((100 + i - (90 + i)) * (2.0 + i * 0.1) for i in range(16)), 1)
    assert s["full_net"] == expected_full
    expected_mv = round(sum((100 + i) * (2.0 + i * 0.1) for i in range(16)), 1)
    assert s["total_mv"] == expected_mv
    assert s["model_ok"] is True and s["model_rmse"] == 56.0
    assert s["hist_verified"] is False
    assert any("复权" in w for w in s["warnings"])  # 红线3：不展示未核验同比
    assert s["share_sources"].get("sse") == 11 and s["share_sources"].get("szse") == 5


def test_missing_share_or_price_is_null_not_zero():
    p = make_payload()
    for c in SZSE_CODES:
        p["ref"]["sh0"][c] = None          # 深市无上一交易日官方份额
    p["ref"]["pxS"]["510300"] = None        # 价格缺失
    p["ref"]["price_missing"] = ["510300"]
    p["ref"]["noDaily"] = list(SZSE_CODES)
    s = nt_payload.validate_payload(p)
    assert s["full_net"] is None           # 不写 0
    assert set(s["full_net_missing"]) == set(SZSE_CODES) | {"510300"}
    assert s["net_sse"] == 26.0            # 沪市 11 只序列口径不受影响
    assert any("待披露" in w for w in s["warnings"])


def test_same_day_basis_rejected():
    p = make_payload()
    p["ref"]["S0"] = p["ref"]["S"]
    with pytest.raises(nt_payload.PayloadError) as e:
        nt_payload.validate_payload(p)
    assert "红线2" in str(e.value)

    p2 = make_payload()
    # S0 是更早日期，但 sh0 与当日份额完全相同（当日份额减当日份额）
    p2["ref"]["sh0"] = {c: 100 + i for i, c in enumerate(ALL_CODES)}
    with pytest.raises(nt_payload.PayloadError) as e2:
        nt_payload.validate_payload(p2)
    assert "红线2" in str(e2.value)


def test_f84_override_is_rejected_and_fallback_is_flagged():
    p = make_payload()
    p["etfs"][0]["shSource"] = "f84"
    p["etfs"][0]["shDay"] = p["asof_share"]      # f84 冒充官方份额日
    with pytest.raises(nt_payload.PayloadError) as e:
        nt_payload.validate_payload(p)
    assert "红线1" in str(e.value)

    p2 = make_payload()
    p2["etfs"][0]["shSource"] = "f84"
    p2["etfs"][0]["shDay"] = None               # 官方缺失时的兜底，允许但必须标注
    s = nt_payload.validate_payload(p2)
    assert "510300" in s["f84_codes"]
    assert any("f84" in w for w in s["warnings"])


def test_daily_share_count_must_be_16_11_5():
    p = make_payload()
    p["etfs"] = p["etfs"][:15]
    with pytest.raises(nt_payload.PayloadError):
        nt_payload.validate_payload(p)


def test_rmse_gate():
    p = make_payload()
    p["est"]["rmse"] = 267.5
    s = nt_payload.validate_payload(p, rmse_max=100.0)
    assert s["model_ok"] is False

    p2 = make_payload()
    p2["est"]["rmse"] = 56.0
    assert nt_payload.validate_payload(p2, rmse_max=100.0)["model_ok"] is True

    p3 = make_payload()
    p3["est"]["n"] = 20
    assert nt_payload.validate_payload(p3)["model_ok"] is False

    p4 = make_payload()
    p4["est"]["rmse"] = 267.5
    p4["est"]["model_ok"] = False
    assert nt_payload.validate_payload(p4)["model_ok"] is False


def test_stale_flags():
    p = make_payload(share_date="2026-12-08", price_date="2026-12-09")
    p["latest_trading_day"] = "2026-12-09"
    p["share_stale"] = True                     # 份额日 12-08 落后最近交易日 12-09
    s = nt_payload.validate_payload(p)
    assert s["share_stale"] is True and s["price_stale"] is True and s["stale"] is True

    p2 = make_payload(share_date="2026-12-09", price_date="2026-12-09")
    p2["latest_trading_day"] = "2026-12-09"
    p2["share_stale"] = False
    s2 = nt_payload.validate_payload(p2)
    assert s2["stale"] is False


def test_szse_stale_is_flagged():
    p = make_payload(share_date="2026-12-09", price_date="2026-12-09")
    p["latest_trading_day"] = "2026-12-09"
    p["asof_share_szse"] = "2026-11-06"         # 深交所表陈旧
    s = nt_payload.validate_payload(p)
    assert s["szse_stale"] is True
    assert any("深市份额日" in w for w in s["warnings"])


def _poison_szse_claim(p):
    """复刻 12-10 发布 payload：声称 12-10 但 5 只深市 ETF 实际只有 11-06 份额。"""
    p["latest_trading_day"] = "2026-12-10"
    p["asof_share_szse"] = "2026-12-10"
    p["szse_stale"] = False
    p["szse_missing"] = list(SZSE_CODES)
    for e in p["etfs"]:
        if e["code"].startswith("159"):
            e["shDay"] = "2026-11-06"
    return p


def test_szse_claimed_day_mismatch_falls_back_to_actual_etf_days():
    p = _poison_szse_claim(make_payload(share_date="2026-12-10", s0="2026-12-09",
                                        price_date="2026-12-10"))
    s = nt_payload.validate_payload(p)
    assert s["asof_share_szse"] == "2026-11-06"     # 回退最近完整命中日
    assert s["szse_stale"] is True                  # 不得被 payload 的 false 覆盖
    assert s["szse_missing"] == []                  # 5 只都有 11-06 官方值，不是“未命中”
    assert s["szse_share"]["fallback"] is True
    assert s["szse_share"]["payload_claimed_asof"] == "2026-12-10"
    assert s["szse_share"]["source"] == "szse_official"
    assert any("2026-11-06" in w and "深市" in w for w in s["warnings"])
    # 沪市数值不受深市修复影响
    assert s["net_sse"] == 26.0 and s["cum_net"] == 120.0


def test_szse_missing_when_no_official_day():
    p = make_payload()
    p["asof_share_szse"] = "2026-12-08"
    for e in p["etfs"]:
        if e["code"].startswith("159"):
            e["shDay"] = None
    s = nt_payload.validate_payload(p)
    assert s["asof_share_szse"] is None
    assert s["szse_stale"] is True
    assert set(s["szse_missing"]) == set(SZSE_CODES)
    assert s["szse_share"]["source"] is None


def test_szse_latest_attempt_from_sidecar_meta():
    meta = {
        "date": "2026-12-10", "pages_ok": False, "pagecount": 79, "pages_fetched": 2,
        "failed_pages": list(range(2, 80)), "rows": 20,
        "watch_hit": {c: False for c in SZSE_CODES},
        "szse_missing": list(SZSE_CODES), "accepted": False,
        "attempt_complete": False,
    }
    p = _poison_szse_claim(make_payload(share_date="2026-12-10", s0="2026-12-09",
                                        price_date="2026-12-10"))
    s = nt_payload.validate_payload(p, szse_meta=meta)
    att = s["szse_share"]["latest_attempt"]
    assert att["date"] == "2026-12-10" and att["pages_fetched"] == 2
    assert att["pagecount"] == 79 and att["hit"] == 0 and att["watch_total"] == 5
    assert att["attempt_complete"] is False and att["accepted"] is False
    assert any("2/79" in w for w in s["warnings"])
    assert s["asof_share_szse"] == "2026-11-06"


def test_latest_api_corrects_szse_read_only(tmp_path, monkeypatch):
    p = _poison_szse_claim(make_payload(share_date="2026-12-10", s0="2026-12-09",
                                        price_date="2026-12-10"))
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "szse_meta.json").write_text(json.dumps({
        "date": "2026-12-10", "pages_ok": False, "pagecount": 79, "pages_fetched": 2,
        "watch_hit": {c: False for c in SZSE_CODES},
        "szse_missing": list(SZSE_CODES), "accepted": False,
    }), encoding="utf-8")
    before = payload_path.read_bytes()
    monkeypatch.setattr(nt_payload, "PAYLOAD_PATH", payload_path)
    client = TestClient(app)

    d = client.get("/api/national-team/latest").json()
    assert d["available"] is True
    assert d["asof_share_szse"] == "2026-11-06" and d["szse_stale"] is True
    assert d["szse_missing"] == []
    assert d["szse_share"]["latest_attempt"]["pages_fetched"] == 2

    raw = client.get("/api/national-team/latest/payload").json()
    assert raw["asof_share_szse"] == "2026-11-06"   # 响应内联修正，不写盘
    assert raw["szse_stale"] is True
    assert raw["szse_missing"] == []
    assert "holdings_estimate" in raw and "metrics_meta" in raw
    assert raw["daily"]["cum"][-1] == p["daily"]["cum"][-1]   # 其余数值不变
    assert payload_path.read_bytes() == before


# ---------------------------------------------------------------------------
# N4 持仓估算三档 / N5 口径元数据（不改数值，只加结构化标签）
# ---------------------------------------------------------------------------
def _with_estimate_components(p, stock=100.0, wide_add=10.0, growth_add=None):
    growth_add = 20.0 if growth_add is None else growth_add
    for e in p["etfs"]:
        e["instv"] = stock
        e["addv"] = wide_add if e["wide"] else growth_add
    return p


def test_holdings_estimate_three_tiers_not_total_mv():
    p = _with_estimate_components(make_payload())
    s = nt_payload.validate_payload(p)
    he = s["holdings_estimate"]
    # 8 只宽基 / 8 只成长：存量 1600、宽基新增 80、成长新增 160
    assert he["available"] is True
    assert he["conservative"] == 1200.0          # 0.7*1600 + 80
    assert he["neutral"] == 1408.0               # 0.8*1600 + 80 + 0.3*160
    assert he["aggressive"] == 1840.0            # 1600 + 80 + 160（上界）
    assert he["range"] == [1200.0, 1840.0]
    assert he["estimated"] is True and he["official"] is False
    assert he["as_of"] == "2026-12-08"
    assert he["share_asof"]["sse"] == "2026-12-08"
    assert "推算" in he["note"] and "官方" in he["note"]
    # 16 只总规模（份额×价格）是另一口径，绝不等于持仓估算
    assert s["total_mv"] != he["aggressive"]
    assert s["metrics_meta"]["total_mv"]["is_holdings"] is False


def test_holdings_estimate_matches_archived_7498_8536_10870():
    """用发布 payload 的逐只 instv/addv 复算，必须命中归档三档（不读运行时数据）。"""
    # (code, wide, instv, addv) —— 与 2026-12-10 payload 的逐只组件一致
    comps = [
        ("510300", True, 519.1, 1659.0), ("510310", True, 409.7, 872.1),
        ("510330", True, 306.6, 683.1), ("510050", True, 72.1, 539.6),
        ("510180", True, 160.3, -0.1), ("510500", True, 180.7, 675.9),
        ("512500", True, 51.6, 18.2), ("512100", True, 50.5, 753.7),
        ("560010", True, 59.1, 19.4), ("588000", False, 189.4, 1083.1),
        ("588080", False, 198.1, 632.6), ("159919", True, 263.2, 304.4),
        ("159845", True, 28.9, 68.1), ("159629", True, 6.6, 21.3),
        ("159915", False, 159.9, 815.4), ("159977", False, 34.6, 33.7),
    ]
    p = make_payload()
    for e, (code, wide, instv, addv) in zip(p["etfs"], comps):
        assert e["code"] == code
        e["wide"] = wide
        e["instv"] = instv
        e["addv"] = addv
    s = nt_payload.validate_payload(p)
    he = s["holdings_estimate"]
    assert (he["conservative"], he["neutral"], he["aggressive"]) == (7498.0, 8536.0, 10870.0)
    assert he["components"] == {"stock_revalued": 2690.4, "wide_add": 5614.7,
                                "growth_add": 2564.8}
    assert he["estimated"] is True and he["official"] is False
    # 11,896 亿（16 只全体持有人总规模）与持仓三档是不同口径
    assert s["total_mv"] == round(sum(e["shnow"] * e["px"] for e in p["etfs"]), 1)
    assert s["total_mv"] != 10870.0


def test_holdings_estimate_unavailable_without_components():
    s = nt_payload.validate_payload(make_payload())   # fixture 无 instv/addv
    he = s["holdings_estimate"]
    assert he["available"] is False
    assert he["conservative"] is None and he["neutral"] is None
    assert he["aggressive"] is None and he["range"] is None
    assert set(he["missing"]) == set(ALL_CODES)


def test_metrics_meta_scope_start_valuation_and_numbers_unchanged():
    p = _with_estimate_components(make_payload())
    s = nt_payload.validate_payload(p)
    mm = s["metrics_meta"]
    assert set(mm) == {"cum_net", "net_sse", "full_net", "total_mv", "roll_add"}

    cum = mm["cum_net"]
    assert cum["value"] == s["cum_net"] == 120.0
    assert cum["scope"] == "sse_11" and cum["start"] == "2026-12-04"
    assert cum["asof"] == "2026-12-08" and cum["valuation"] == "latest_price"
    assert cum["estimated"] is True and cum["official"] is False
    assert "国家队" in cum["note"]

    assert mm["net_sse"]["value"] == s["net_sse"] == 26.0
    assert mm["full_net"]["scope"] == "all_16"
    assert mm["total_mv"]["value"] == s["total_mv"]
    assert mm["total_mv"]["is_holdings"] is False
    assert mm["total_mv"]["valuation"] == "close_price"
    assert "不是国家队持仓" in mm["total_mv"]["note"]
    assert "全体持有人" in mm["total_mv"]["name"]

    # roll_add 用逐只 addv 精确合计（16 只 × 分别为 10/20）→ 240，且不改 roll.add
    assert mm["roll_add"]["value"] == 240.0 == s["roll_add"]
    assert mm["roll_add"]["start"] == "2026-07-01"
    assert mm["roll_add"]["base"] == "2026-06-30"
    assert mm["roll_add"]["estimated"] is True


# ---------------------------------------------------------------------------
# 运行台账 / API（mock runner，不跑真实子进程）
# ---------------------------------------------------------------------------
@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(app_db, "DB_PATH", tmp_path / "test.db")
    app_db.init_db()
    yield app_db


def test_run_record_lifecycle(tmp_db):
    summary = nt_payload.validate_payload(make_payload())
    run_id = "run-lifecycle"
    runner.start_record("manual", run_id)
    rec = runner.get_run(run_id)
    assert rec["status"] == "running" and rec["trigger"] == "manual"
    runner.set_stage(run_id, "4/8")
    assert runner.get_run(run_id)["stage"] == "4/8"
    runner.finish_record(run_id, "succeeded", stage="done", summary=summary,
                         payload_path="p.json", html_path="h.html", log_path="l.log")
    rec = runner.get_run(run_id)
    assert rec["status"] == "succeeded" and rec["share_date"] == summary["share_date"]
    assert rec["net_wide"] == summary["net_wide"] and rec["full_net"] == summary["full_net"]
    assert rec["model_ok"] == 1 and rec["stale"] == 0
    assert rec["finished_at"] and runner.duration_s(rec) is not None
    payload_out = runner.run_payload(rec)
    assert payload_out["id"] == run_id and payload_out["status"] == "succeeded"


def test_run_api_202_and_409(tmp_db, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(nt_router.runner, "start_run", lambda trigger="manual": "rid-1")
    resp = client.post("/api/national-team/run")
    assert resp.status_code == 202
    assert resp.json()["run_id"] == "rid-1"

    def boom(trigger="manual"):
        raise runner.RunInProgress("已有运行")

    monkeypatch.setattr(nt_router.runner, "start_run", boom)
    resp = client.post("/api/national-team/run")
    assert resp.status_code == 409


def test_runs_api_and_404(tmp_db):
    summary = nt_payload.validate_payload(make_payload())
    runner.start_record("manual", "rid-list")
    runner.finish_record("rid-list", "succeeded", stage="done", summary=summary)
    client = TestClient(app)
    data = client.get("/api/national-team/runs?limit=5").json()
    assert any(r["id"] == "rid-list" for r in data["items"])
    assert client.get("/api/national-team/runs/rid-list").status_code == 200
    assert client.get("/api/national-team/runs/nope").status_code == 404


# ---------------------------------------------------------------------------
# runner 子进程生命周期（用本地假 refresh.py，不联网）
# ---------------------------------------------------------------------------
FAKE_REFRESH = r'''
import json, os, sys
from pathlib import Path
src = json.load(open(os.environ["FAKE_PAYLOAD"], encoding="utf-8"))
Path("payload.json").write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
Path("site").mkdir(exist_ok=True)
Path("site/index.html").write_text("<html>fake dashboard</html>", encoding="utf-8")
for i in range(1, 9):
    print(f"[{i}/8] fake step {i}")
if os.environ.get("FAKE_EXIT") == "1":
    sys.exit(3)
'''


@pytest.fixture()
def fake_runner_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "national_team"
    data_dir.mkdir()
    (data_dir / "site").mkdir()
    fake_script = tmp_path / "fake_refresh.py"
    fake_script.write_text(FAKE_REFRESH, encoding="utf-8")
    payload_file = tmp_path / "fake_payload.json"
    payload_file.write_text(json.dumps(make_payload(), ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(runner, "NT_DATA_DIR", data_dir)
    monkeypatch.setattr(runner, "LOGS_DIR", data_dir / "logs")
    monkeypatch.setattr(runner, "REFRESH_SCRIPT", fake_script)
    monkeypatch.setenv("FAKE_PAYLOAD", str(payload_file))

    vault = tmp_path / "vault"
    monkeypatch.setattr(archiver, "NT_DATA_DIR", data_dir)
    monkeypatch.setattr(archiver, "get_settings",
                        lambda: SimpleNamespace(vault_root=str(vault)))
    return {"data_dir": data_dir, "vault": vault, "script": fake_script}


def test_runner_success_archives_and_records(tmp_db, fake_runner_env):
    fake = fake_runner_env
    result = runner.run_now("manual")
    assert result["status"] == "succeeded", result
    assert result["summary"]["share_date"] == "2026-12-08"
    log_text = Path(result["log_path"]).read_text(encoding="utf-8")
    assert "[8/8] fake step 8" in log_text
    run = runner.get_run(result["run_id"])
    assert run["status"] == "succeeded" and run["stage"] == "done"
    html = Path(run["html_path"])
    assert html.is_file() and "fake dashboard" in html.read_text(encoding="utf-8")
    assert "国家队持仓" in str(html) and "2026-12-08" in str(html)
    assert html.is_relative_to(fake["vault"] / "research")
    archive_payload = Path(run["payload_path"])
    assert archive_payload.is_file()
    assert archive_payload.is_relative_to(fake["vault"] / "research")


def test_runner_failure_keeps_previous_payload_and_html(tmp_db, fake_runner_env, monkeypatch):
    fake = fake_runner_env
    prev_payload = fake["data_dir"] / "payload.json"
    prev_html = fake["data_dir"] / "site" / "index.html"
    prev_payload.write_text('{"prev": true}', encoding="utf-8")
    prev_html.write_text("<html>previous</html>", encoding="utf-8")

    monkeypatch.setenv("FAKE_EXIT", "1")
    result = runner.run_now("manual")
    assert result["status"] == "failed"
    assert prev_payload.read_text(encoding="utf-8") == '{"prev": true}'
    assert prev_html.read_text(encoding="utf-8") == "<html>previous</html>"
    run = runner.get_run(result["run_id"])
    assert run["status"] == "failed" and run["error"]


def test_runner_failure_without_previous_removes_partial(tmp_db, fake_runner_env, monkeypatch):
    fake = fake_runner_env
    monkeypatch.setenv("FAKE_EXIT", "1")
    result = runner.run_now("manual")
    assert result["status"] == "failed"
    assert not (fake["data_dir"] / "payload.json").exists()
    assert not (fake["data_dir"] / "site" / "index.html").exists()


def test_only_one_run_at_a_time(tmp_db, fake_runner_env):
    runner._run_lock.acquire()
    try:
        with pytest.raises(runner.RunInProgress):
            runner.run_now("manual")
        with pytest.raises(runner.RunInProgress):
            runner.start_run("manual")
    finally:
        runner._run_lock.release()


def test_run_env_sets_data_dir_utf8_unbuffered(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "NT_DATA_DIR", tmp_path)
    env = runner._run_env()
    assert env["NT_DATA_DIR"] == str(tmp_path)
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONUNBUFFERED"] == "1"
    assert "NT_RMSE_MAX" in env


def test_stage_parser_updates_stage(monkeypatch):
    seen = []
    monkeypatch.setattr(runner, "set_stage", lambda rid, st: seen.append((rid, st)))

    class _Log:
        def write(self, s):
            pass

        def flush(self):
            pass

    class _Proc:
        stdout = ["[1/8] one\n", "noise\n", "[3/8] two\n", "[8/8] done\n"]

    runner._read_stream(_Proc(), _Log(), "rid")
    assert seen == [("rid", "1/8"), ("rid", "3/8"), ("rid", "8/8")]


# ---------------------------------------------------------------------------
# 调度：21:30 主跑、22:30 重试、启动补跑
# ---------------------------------------------------------------------------
def _settings():
    return SimpleNamespace(
        national_team_enabled=True,
        national_team_cron="30 21 * * 1-5",
        national_team_retry_cron="30 22 * * 1-5",
        national_team_rmse_max=100.0,
    )


def test_next_run_times_2130_and_2230():
    s = Settings()
    assert s.national_team_cron == "30 21 * * 1-5"
    assert s.national_team_retry_cron == "30 22 * * 1-5"
    # 周三 20:00 → 当天 21:30 / 22:30；22:45 → 次日（周四）
    out = nt_scheduler.next_run_times(datetime(2026, 12, 9, 20, 0, tzinfo=TZ), _settings())
    assert out["next_run"].startswith("2026-12-09T21:30")
    assert out["retry_next_run"].startswith("2026-12-09T22:30")
    out2 = nt_scheduler.next_run_times(datetime(2026, 12, 9, 22, 45, tzinfo=TZ), _settings())
    assert out2["next_run"].startswith("2026-12-10T21:30")
    assert out2["retry_next_run"].startswith("2026-12-10T22:30")
    # 周一 09:00 → 当天 21:30 / 22:30（旧 from_crontab("1-5") 会跳到周二）
    out3 = nt_scheduler.next_run_times(datetime(2026, 12, 14, 9, 0, tzinfo=TZ), _settings())
    assert out3["next_run"].startswith("2026-12-14T21:30")
    assert out3["retry_next_run"].startswith("2026-12-14T22:30")
    # 周五 23:59 / 周六 10:00 → 下周一，不在周末空跑
    out4 = nt_scheduler.next_run_times(datetime(2026, 12, 11, 23, 59, tzinfo=TZ), _settings())
    assert out4["next_run"].startswith("2026-12-14T21:30")
    assert out4["retry_next_run"].startswith("2026-12-14T22:30")
    out5 = nt_scheduler.next_run_times(datetime(2026, 12, 12, 10, 0, tzinfo=TZ), _settings())
    assert out5["next_run"].startswith("2026-12-14T21:30")
    assert out5["retry_next_run"].startswith("2026-12-14T22:30")


def test_retry_decision_and_pending(monkeypatch):
    now = datetime(2026, 12, 9, 22, 30, tzinfo=TZ)
    monkeypatch.setattr(nt_scheduler, "get_settings", _settings)

    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "degraded", "stale": 1, "started_at": "x"}
    ])
    assert nt_scheduler.retry_decision(now)["run"] is True
    pending = nt_scheduler.retry_pending_state(datetime(2026, 12, 9, 21, 50, tzinfo=TZ))
    assert pending["pending"] is True and pending["retry_at"].startswith("2026-12-09T22:30")

    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "succeeded", "stale": 0, "started_at": "x"}
    ])
    assert nt_scheduler.retry_decision(now)["run"] is False
    assert nt_scheduler.retry_pending_state(
        datetime(2026, 12, 9, 21, 50, tzinfo=TZ))["pending"] is False

    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "failed", "stale": None, "started_at": "x"}
    ])
    assert nt_scheduler.retry_decision(now)["run"] is True

    # 已重试过 → 不再重试（每个交易日最多一次）
    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "failed", "stale": None, "started_at": "x"},
        {"id": "b", "trigger": "retry", "status": "failed", "stale": None, "started_at": "y"},
    ])
    assert nt_scheduler.retry_decision(now)["run"] is False
    # 窗口关闭（晚于 22:30 的 pending 不再成立）
    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "degraded", "stale": 1, "started_at": "x"}
    ])
    assert nt_scheduler.retry_pending_state(
        datetime(2026, 12, 9, 22, 45, tzinfo=TZ))["pending"] is False


def test_catch_up_decision(monkeypatch):
    monkeypatch.setattr(nt_scheduler, "get_settings", _settings)
    monkeypatch.setattr(nt_scheduler.trade_cal, "is_trading_day", lambda d: True)

    monkeypatch.setattr(nt_scheduler.runner, "is_running", lambda: False)
    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [])
    assert nt_scheduler.catch_up_decision(
        datetime(2026, 12, 9, 21, 0, tzinfo=TZ))["run"] is False      # 未到 21:30
    assert nt_scheduler.catch_up_decision(
        datetime(2026, 12, 9, 21, 31, tzinfo=TZ))["run"] is True      # 无成功 run → 补跑

    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [
        {"id": "a", "trigger": "auto", "status": "succeeded"}
    ])
    assert nt_scheduler.catch_up_decision(
        datetime(2026, 12, 9, 21, 31, tzinfo=TZ))["run"] is False

    monkeypatch.setattr(nt_scheduler.runner, "runs_today", lambda d: [])
    monkeypatch.setattr(nt_scheduler.runner, "is_running", lambda: True)
    assert nt_scheduler.catch_up_decision(
        datetime(2026, 12, 9, 21, 31, tzinfo=TZ))["run"] is False

    monkeypatch.setattr(nt_scheduler.runner, "is_running", lambda: False)
    monkeypatch.setattr(nt_scheduler.trade_cal, "is_trading_day", lambda d: False)
    assert nt_scheduler.catch_up_decision(
        datetime(2026, 12, 9, 21, 31, tzinfo=TZ))["run"] is False     # 非交易日


# ---------------------------------------------------------------------------
# 迁移与红线：文件存在、无桌面运行引用、模板 static/模型门槛
# ---------------------------------------------------------------------------
def test_migration_files_present_and_consistent():
    assert (SKILL_DIR / "SKILL.md").is_file()
    for name in ("method.md", "data-sources.md", "checklist.md"):
        assert (SKILL_DIR / "references" / name).is_file()
    for name in ("refresh.py", "build_payload.py", "fetch_nav_series.py",
                 "fetch_px_hist.py", "fetch_szse_share.py", "fetch_turnover.py",
                 "szse_util.py"):
        assert (SKILL_DIR / "scripts" / name).is_file()
    seed_data = SKILL_DIR / "scripts" / "data"
    seed_files = sorted(p.name for p in seed_data.iterdir() if p.is_file())
    assert "template.html" in seed_files and "sse_daily.json" in seed_files
    assert "szse_share.json" in seed_files and "etf_rows.json" in seed_files
    assert (RUNTIME_DIR / "template.html").is_file()
    for f in ("sse_daily.json", "szse_share.json", "etf_rows.json",
              "px_hist.json", "nav_series.json", "turnover.json", "hs300.json",
              "etf_holders.json", "nav630.json", "nav2506.json"):
        assert (RUNTIME_DIR / f).is_file(), f
    # 种子数据与模板必须存在（刷新后运行时目录允许出现 site/payload/logs）
    assert (RUNTIME_DIR / "template.html").stat().st_size > 10_000


def _load_script(name: str, mod_name: str):
    import importlib.util
    path = SKILL_DIR / "scripts" / name
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_szse_module():
    return _load_script("fetch_szse_share.py", "nt_fetch_szse")


def _load_szse_util():
    return _load_script("szse_util.py", "nt_szse_util")


def _complete_szse_day(day="2026-11-06", value=100.0):
    return {c: value for c in SZSE_CODES}


def test_szse_page_validation_and_missing_targets(monkeypatch):
    mod = _load_szse_module()
    pages = {
        1: [{"metadata": {"subname": "2026-12-09", "pagecount": "2"},
             "data": [{"sys_key": "https://www.szse.cn/x?code=159919", "dqgm": "10,000"}]}],
        2: [{"metadata": {"subname": "2026-12-09", "pagecount": "2"},
             "data": [{"sys_key": "https://www.szse.cn/x?code=159845", "dqgm": "20000"}]}],
    }

    def fake_get(url, timeout=25):
        return pages[2] if "PAGENO=2" in url else pages[1]

    monkeypatch.setattr(mod, "get", fake_get)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    d, data, info = mod.fetch(None)
    assert d == "2026-12-09"
    assert info["pagecount"] == 2 and info["pages_ok"] is True
    assert data["159919"] == 1.0 and data["159845"] == 2.0
    assert info["szse_missing"] == ["159629", "159915", "159977"]

    def broken_page(url, timeout=25):
        if "PAGENO=2" in url:
            raise RuntimeError("page down")
        return pages[1]

    monkeypatch.setattr(mod, "get", broken_page)
    _, _, info2 = mod.fetch(None)
    assert info2["pages_ok"] is False and info2["failed_pages"] == [2]


# ---------------------------------------------------------------------------
# N3 深市份额新鲜度：2/79 页、0/5 命中不得写当日 key；asof 回退最近完整日
# ---------------------------------------------------------------------------
def test_szse_util_complete_day_and_latest_complete_date():
    util = _load_szse_util()
    full = _complete_szse_day()
    partial = {"159919": 1.0}
    assert util.day_complete(full) is True
    assert util.day_complete(partial) is False
    assert util.count_hits(full) == 5 and util.count_hits(partial) == 1

    share = {"2026-11-05": _complete_szse_day(), "2026-11-06": full,
             "2026-12-10": {"500001": 9.9}}
    assert util.latest_complete_date(share) == "2026-11-06"
    # 旧版 meta（无 accepted）：pages_ok=false 否定当日；完整旧日仍可用
    legacy_meta = {"date": "2026-11-06", "pages_ok": False}
    assert util.latest_complete_date(share, legacy_meta) == "2026-11-05"
    # 新版 meta 明确 accepted=true（保留了同日旧完整值）→ 仍用当日
    kept_meta = {"date": "2026-11-06", "pages_ok": False, "accepted": True}
    assert util.latest_complete_date(share, kept_meta) == "2026-11-06"


def _fake_szse_pages(pagecount: int, rows, monkeypatch, mod):
    pages = {1: [{"metadata": {"subname": "2026-12-10", "pagecount": str(pagecount)},
                  "data": rows}]}
    for pg in range(2, pagecount + 1):
        pages[pg] = [{"metadata": {"subname": "2026-12-10", "pagecount": str(pagecount)},
                      "data": []}]

    def fake_get(url, timeout=25):
        m = re.search(r"PAGENO=(\d+)", url)
        return pages[int(m.group(1))]

    monkeypatch.setattr(mod, "get", fake_get)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    return pages


def test_szse_2_of_79_pages_does_not_write_day_key(monkeypatch):
    mod = _load_szse_module()
    util = _load_szse_util()
    # 第 1 页只有 20 只无关代码，第 2~79 页全部失败（现状事故复刻）
    unrelated = [{"sys_key": f"https://www.szse.cn/x?code=5000{i:02d}", "dqgm": "10000"}
                 for i in range(20)]
    first = [{"metadata": {"subname": "2026-12-10", "pagecount": "79"},
              "data": unrelated}]

    def flaky(url, timeout=25):
        if re.search(r"PAGENO=1(&|$)", url):
            return first
        if re.search(r"PAGENO=2(&|$)", url):
            return [{"metadata": {"subname": "2026-12-10", "pagecount": "79"},
                     "data": unrelated[:5]}]          # 第 2 页成功，3~79 页失败
        raise RuntimeError("page down")

    monkeypatch.setattr(mod, "get", flaky)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    d, data, info = mod.fetch(None)
    assert d == "2026-12-10"
    assert info["pagecount"] == 79 and info["pages_fetched"] == 2
    assert info["pages_ok"] is False and info["complete"] is False
    assert info["watch_hit_n"] == 0 and info["szse_missing"] == SZSE_CODES

    cache = {"2026-11-06": _complete_szse_day()}
    accepted, action = util.merge_day(cache, d, data, info)
    assert accepted is False and action == "rejected"
    assert info["accepted"] is False and info["fallback_asof"] == "2026-11-06"
    assert "2026-12-10" not in cache                       # 不得写当日空壳 key
    assert cache["2026-11-06"] == _complete_szse_day()     # 旧完整值保留


def test_szse_zero_of_five_hits_rejected_and_poisoned_key_removed(monkeypatch):
    mod = _load_szse_module()
    util = _load_szse_util()
    unrelated = [{"sys_key": f"https://www.szse.cn/x?code=5000{i:02d}", "dqgm": "10000"}
                 for i in range(20)]
    _fake_szse_pages(3, unrelated, monkeypatch, mod)
    d, data, info = mod.fetch(None)
    assert info["pages_ok"] is True and info["complete"] is False
    assert info["watch_hit_n"] == 0

    # 旧 bug 已写入 12-10 残缺 key（无目标代码）：本次不命中时应清除，避免被 max(keys) 选中
    cache = {"2026-11-06": _complete_szse_day(), "2026-12-10": {"500001": 9.9}}
    accepted, action = util.merge_day(cache, d, data, info)
    assert accepted is False and action == "rejected"
    assert "2026-12-10" not in cache
    assert info["fallback_asof"] == "2026-11-06"


def test_szse_complete_hit_writes_day_key(monkeypatch):
    mod = _load_szse_module()
    util = _load_szse_util()
    rows = [{"sys_key": f"https://www.szse.cn/x?code={c}", "dqgm": "123456"}
            for c in SZSE_CODES]
    _fake_szse_pages(2, rows, monkeypatch, mod)
    d, data, info = mod.fetch(None)
    assert info["pages_ok"] is True and info["complete"] is True
    assert info["watch_hit_n"] == 5 and info["szse_missing"] == []

    cache = {"2026-11-06": _complete_szse_day()}
    accepted, action = util.merge_day(cache, d, data, info)
    assert accepted is True and action == "written"
    assert "2026-12-10" in cache and cache["2026-12-10"]["159919"] == 12.3456
    assert info["fallback_asof"] == "2026-12-10"


def test_szse_incomplete_retry_keeps_same_day_complete_value(monkeypatch):
    mod = _load_szse_module()
    util = _load_szse_util()
    unrelated = [{"sys_key": "https://www.szse.cn/x?code=500001", "dqgm": "10000"}]
    _fake_szse_pages(8, unrelated, monkeypatch, mod)
    d, data, info = mod.fetch(None)
    assert info["complete"] is False

    cache = {"2026-12-10": _complete_szse_day(value=7.0),
             "2026-11-06": _complete_szse_day()}
    accepted, action = util.merge_day(cache, d, data, info)
    assert action == "kept_previous_complete" and accepted is True
    assert cache["2026-12-10"]["159919"] == 7.0          # 不被部分数据覆盖/清掉
    assert info["fallback_asof"] == "2026-12-10"


def test_no_desktop_runtime_references():
    # 运行时不得引用桌面来源路径（README 记录来源除外）；拆分字面量避免自匹配
    word_a, word_b = "Desk" + "top", "国家" + "队"
    pattern = re.compile(word_a + r".{0,120}" + word_b)
    roots = [PROJECT_ROOT / "backend" / "app", PROJECT_ROOT / "frontend" / "src",
             SKILL_DIR / "scripts"]
    hits = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".py", ".ts", ".tsx", ".js", ".html"):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            if pattern.search(text):
                hits.append(str(p))
    assert hits == []
    readme = (SKILL_DIR / "README.md").read_text(encoding="utf-8")
    assert "国家队持仓查询" in readme and "2026-12-09" in readme and "21:30" in readme


def test_skill_red_lines_and_template_static_and_model_gate():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "六条红线" in skill
    for phrase in ("份额永不被实时行情字段覆盖", "上一交易日官方份额", "先复权",
                   "禁止出现两个未标口径", "待披露", "一句人话结论"):
        assert phrase in skill, phrase
    tpl = (SKILL_DIR / "scripts" / "data" / "template.html").read_text(encoding="utf-8")
    assert "STATIC_MODE" in tpl and "static" in tpl
    assert "ES.model_ok!==false" in tpl
    assert "待披露" in tpl
    # 不再用当日份额兜底缺失基准（红线2）
    assert "REF.sh0[e.code]:e.shnow" not in tpl
    assert "REF.sh0[e.code]:nowSh[e.code]" not in tpl
