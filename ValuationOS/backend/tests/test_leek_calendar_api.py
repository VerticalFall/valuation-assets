# -*- coding: utf-8 -*-
"""韭菜日历 API 与历史对账（只读）：交易日/周末/未来/无报告日期、归档未入台账条目。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.main import app
from app.routers import leek as leek_router

TZ = ZoneInfo("Asia/Shanghai")
AS_OF = "2026-12-09"


class _FakeDatetime:
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 9, 16, 0, tzinfo=tz or TZ)


def _weekdays(start: str, end: str) -> list[str]:
    d = date.fromisoformat(start)
    last = date.fromisoformat(end)
    out: list[str] = []
    while d <= last:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


DATES = _weekdays("2026-11-01", "2026-12-31")


def _client(monkeypatch, *, dates=DATES, records=None, cal_meta=None):
    monkeypatch.setattr(leek_router, "datetime", _FakeDatetime)
    monkeypatch.setattr(
        leek_router.trade_cal, "load_calendar_cached_only",
        lambda: (dates, cal_meta or {"ok": True, "stale": False,
                                     "updated_at": "2026-12-09T08:00:00",
                                     "source": "memory", "note": None}),
    )
    recs = records or []
    monkeypatch.setattr(leek_router, "_month_records", lambda y, m: recs)
    return TestClient(app)


def test_calendar_days_flags(monkeypatch):
    records = [
        {"date": AS_OF, "status": "succeeded",
         "quality": json.dumps({"critical_ok": True}, ensure_ascii=False)},
        {"date": "2026-12-08", "status": "degraded", "quality": None},
    ]
    client = _client(monkeypatch, records=records)
    r = client.get("/api/leek/calendar", params={"year": 2026, "month": 12})
    assert r.status_code == 200
    body = r.json()
    assert body["today"] == AS_OF
    assert body["last_trading_day"] == AS_OF
    assert body["calendar_ok"] is True

    days = {d["date"]: d for d in body["days"]}
    assert len(body["days"]) == 31

    # 交易日：有报告
    assert days[AS_OF]["trading"] is True
    assert days[AS_OF]["has_report"] is True
    assert days[AS_OF]["status"] == "succeeded"
    assert days[AS_OF]["critical_ok"] is True
    assert days[AS_OF]["quality_present"] is True

    # 未来交易日：trading=true 但无报告
    assert days["2026-12-10"]["trading"] is True
    assert days["2026-12-10"]["has_report"] is False

    # 周末：非交易日
    assert days["2026-12-12"]["trading"] is False  # 周六
    assert days["2026-12-13"]["trading"] is False  # 周日

    # 交易日但库内无报告（quality 未记录）
    assert days["2026-12-04"]["trading"] is True
    assert days["2026-12-04"]["has_report"] is False
    assert days["2026-12-04"]["quality_present"] is False


def test_calendar_invalid_params(monkeypatch):
    client = _client(monkeypatch)
    assert client.get("/api/leek/calendar", params={"year": 1999, "month": 12}).status_code == 422
    assert client.get("/api/leek/calendar", params={"year": 2026, "month": 0}).status_code == 422
    assert client.get("/api/leek/calendar", params={"year": 2026, "month": 13}).status_code == 422
    assert client.get("/api/leek/calendar", params={"year": "abc", "month": 1}).status_code == 422
    assert client.get("/api/leek/calendar").status_code == 422


def test_calendar_missing_or_stale_cache_returns_null_trading(monkeypatch):
    client = _client(
        monkeypatch, dates=None,
        cal_meta={"ok": False, "stale": True, "updated_at": None,
                  "source": "none", "note": "交易日历缓存缺失或已过期"},
    )
    r = client.get("/api/leek/calendar", params={"year": 2026, "month": 12})
    assert r.status_code == 200
    body = r.json()
    assert body["calendar_ok"] is False
    assert body["calendar_note"]
    assert body["last_trading_day"] is None
    assert all(d["trading"] is None for d in body["days"])  # 诚实空值，不瞎猜


def test_leek_days_merges_archive_only_entry(monkeypatch, tmp_path):
    root = tmp_path / "vault" / "research" / "韭菜指数"
    orphan = root / "2026-12-04-全天"
    orphan.mkdir(parents=True)
    (orphan / "12月4号-全天-韭菜指数.html").write_text("<html>old</html>", encoding="utf-8")
    backup = root / f"{AS_OF}-全天_backup-20261209-173100"
    backup.mkdir(parents=True)

    monkeypatch.setattr(leek_router, "get_settings",
                        lambda: SimpleNamespace(out_root=tmp_path / "vault" / "research"))
    db_rows = [{
        "date": AS_OF, "status": "succeeded", "scores": json.dumps([]),
        "quality": None, "created_at": "2026-12-09T17:31:05",
    }]
    monkeypatch.setattr(leek_router, "_records", lambda *a, **k: db_rows)

    client = TestClient(app)
    r = client.get("/api/leek/days")
    assert r.status_code == 200
    items = {i["date"]: i for i in r.json()["items"]}

    # 12-04：仅归档、未入台账，不伪造成功与分数
    assert items["2026-12-04"]["status"] == "archived"
    assert items["2026-12-04"]["in_ledger"] is False
    assert items["2026-12-04"]["quality_present"] is False
    assert items["2026-12-04"]["scores"] == []
    assert items["2026-12-04"]["quality"] is None

    # 12-09：DB 行原样，quality=null → quality_present=false
    assert items[AS_OF]["in_ledger"] is True
    assert items[AS_OF]["status"] == "succeeded"
    assert items[AS_OF]["quality_present"] is False

    # *_backup-* 目录不得被当成归档日期
    assert not any("backup" in d for d in items)
