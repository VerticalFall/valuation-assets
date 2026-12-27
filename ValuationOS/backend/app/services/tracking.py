"""按规范证券代码跟踪研究假设。预测不可回写，每次核查向复盘表追加一行。"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import db
from .reports_index import extract_code, market_from_code

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracking_watches (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    seen_report TEXT,
    seen_snapshot INTEGER
);
CREATE TABLE IF NOT EXISTS tracking_theses (
    id INTEGER PRIMARY KEY,
    watch_id INTEGER NOT NULL REFERENCES tracking_watches(id),
    thesis TEXT NOT NULL,
    invalidation TEXT NOT NULL,
    metric TEXT NOT NULL,
    period TEXT NOT NULL,
    forecast REAL,
    unit TEXT NOT NULL,
    evidence TEXT NOT NULL,
    report_id TEXT,
    snapshot_id INTEGER,
    due_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS tracking_theses_watch ON tracking_theses(watch_id);
CREATE TABLE IF NOT EXISTS tracking_reviews (
    id INTEGER PRIMARY KEY,
    thesis_id INTEGER NOT NULL REFERENCES tracking_theses(id),
    sequence INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    actual REAL,
    evidence TEXT NOT NULL,
    reason TEXT NOT NULL,
    report_id TEXT,
    snapshot_id INTEGER,
    next_date TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(thesis_id, sequence)
);
"""

TZ = ZoneInfo("Asia/Shanghai")


def _now() -> datetime:
    return datetime.now(TZ)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class ReportRef(_Input):
    report_id: str = Field(min_length=1, max_length=128)
    snapshot_id: int | None = None


class Watch(_Input):
    code: str = Field(default="", max_length=16)
    name: str = Field(default="", max_length=80)
    report: ReportRef | None = None


class Archive(_Input):
    archived: bool


class Thesis(_Input):
    thesis: str = Field(min_length=1, max_length=1500)
    invalidation: str = Field(min_length=1, max_length=1000)
    metric: str = Field(min_length=1, max_length=100)
    period: str = Field(default="", max_length=64)
    forecast: float | None = Field(default=None, ge=-1e25, le=1e25)
    unit: str = Field(default="", max_length=24)
    evidence: str = Field(default="", max_length=1500)
    report: ReportRef | None = None
    due_date: date

    @model_validator(mode="after")
    def validate_unit(self):
        if self.forecast is not None and not (self.period and self.unit):
            raise ValueError("数值预测需填写期间和单位")
        return self


class Review(_Input):
    expected_reviews: int = Field(ge=0)
    verdict: Literal["支持", "反驳", "暂不确定", "无关"]
    actual: float | None = Field(default=None, ge=-1e25, le=1e25)
    evidence: str = Field(min_length=1, max_length=1500)
    reason: str = Field(min_length=1, max_length=1500)
    report: ReportRef | None = None
    next_date: date | None = None


def monitoring_rows(body: str) -> list[dict]:
    """只提取表头明确的监控行。触发阈值不能预填成预测值。"""
    rows = []
    metric = trigger = None
    width = 0
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            metric = trigger = None
            continue
        cells = [cell.strip().replace("**", "") for cell in line.strip("|").split("|")]
        if metric is None or trigger is None:
            metric = next((i for i, col in enumerate(cells)
                           if col.startswith(("指标", "监控指标", "核查指标", "风险路径", "风险项"))), None)
            trigger = next((i for i, col in enumerate(cells)
                            if col.startswith(("触发条件", "触发信号", "失效条件", "预警阈值"))), None)
            width = len(cells)
        elif width == len(cells) and cells[metric] and cells[trigger]:
            if re.fullmatch(r"[-: ]+", cells[metric]):
                continue
            rows.append({"metric": cells[metric][:100], "invalidation": cells[trigger][:1000]})
            if len(rows) == 16:
                break
    return rows


def suggestions(report_id: str, snapshot_id: int) -> dict:
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT body FROM report_snapshots WHERE report_id=? AND id=?",
                           (report_id, snapshot_id)).fetchone()
        if not row:
            raise HTTPException(404, "研报快照不存在")
        return {"items": monitoring_rows(row["body"])}


def _delta(forecast: float | None, actual: float | None) -> dict:
    """偏差 = 实际 - 原预测。相对偏差使用预测绝对值，负预测时仍反映方向。"""
    if forecast is None or actual is None:
        return {"delta": None, "delta_pct": None}
    base = Decimal(str(forecast))
    diff = Decimal(str(actual)) - base
    percentage = diff * 100 / abs(base) if base else None
    return {
        "delta": float(diff),
        "delta_pct": float(percentage) if percentage is not None and abs(percentage) <= Decimal("1e308") else None,
    }


def _report(conn: sqlite3.Connection, ref: ReportRef | None, code: str = "") -> sqlite3.Row | None:
    if ref is None:
        return None
    row = conn.execute("SELECT id, code, name, snapshot_id FROM reports WHERE id=?", (ref.report_id,)).fetchone()
    if not row:
        raise HTTPException(404, "研报不存在，请刷新索引")
    if ref.snapshot_id != row["snapshot_id"]:
        raise HTTPException(409, "研报内容已更新，请刷新后重新核对")
    if code and code != row["code"]:
        raise HTTPException(400, "关联研报不属于当前证券")
    return row


def add_watch(data: Watch) -> dict:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _report(conn, data.report)
        if row:
            code, name = row["code"], row["name"]
        else:
            raw = data.code.upper()
            code = extract_code("", raw, "", "港股" if raw.isdigit() and len(raw) < 6 else None)
            name = data.name
        if not market_from_code(code) or not name:
            raise HTTPException(400, "需提供公司名与有效证券代码，如 600519.SH、00700.HK 或 AAPL")
        if not row:
            row = conn.execute(
                "SELECT id, snapshot_id FROM reports WHERE code=? ORDER BY report_date DESC, "
                "version DESC, snapshot_id DESC, id DESC LIMIT 1", (code,)
            ).fetchone()
        # 已关注时重复提交不更新基线，不丢失待查研报。
        conn.execute(
            "INSERT INTO tracking_watches(code,name,created_at,seen_report,seen_snapshot) VALUES(?,?,?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET archived=0",
            (code, name, _now().isoformat(timespec="seconds"), row and row["id"], row and row["snapshot_id"]),
        )
        result = conn.execute("SELECT id,code,name FROM tracking_watches WHERE code=?", (code,)).fetchone()
        return dict(result)


def archive(item: Literal["watches", "theses"], item_id: int, archived: bool) -> dict:
    table = {"watches": "tracking_watches", "theses": "tracking_theses"}[item]
    with closing(db.connect()) as conn, conn:
        changed = conn.execute(f"UPDATE {table} SET archived=? WHERE id=?", (archived, item_id))
        if not changed.rowcount:
            raise HTTPException(404, "未找到跟踪记录")
    return {"archived": archived}


def _watch(conn: sqlite3.Connection, watch_id: int) -> str:
    watch = conn.execute("SELECT code, archived FROM tracking_watches WHERE id=?", (watch_id,)).fetchone()
    if not watch:
        raise HTTPException(404, "未关注此公司")
    if watch["archived"]:
        raise HTTPException(409, "请先恢复关注")
    return watch["code"]


def mark_seen(watch_id: int, ref: ReportRef) -> dict:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        _report(conn, ref, _watch(conn, watch_id))
        conn.execute("UPDATE tracking_watches SET seen_report=?,seen_snapshot=? WHERE id=?",
                     (ref.report_id, ref.snapshot_id, watch_id))
        return {"ok": True}


def add_thesis(watch_id: int, data: Thesis) -> dict:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        report = _report(conn, data.report, _watch(conn, watch_id))
        cur = conn.execute(
            "INSERT INTO tracking_theses(watch_id,thesis,invalidation,metric,period,forecast,unit,evidence,"
            "report_id,snapshot_id,due_date,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (watch_id, data.thesis, data.invalidation, data.metric, data.period, data.forecast, data.unit,
             data.evidence, report and report["id"], report and report["snapshot_id"],
             data.due_date.isoformat(), _now().isoformat(timespec="seconds")),
        )
        return {"id": cur.lastrowid}


def add_review(thesis_id: int, data: Review) -> dict:
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        item = conn.execute("SELECT * FROM tracking_theses WHERE id=?", (thesis_id,)).fetchone()
        if not item:
            raise HTTPException(404, "假设不存在")
        if item["archived"]:
            raise HTTPException(409, "请先恢复假设")
        report = _report(conn, data.report, _watch(conn, item["watch_id"]))
        if data.actual is not None and not item["unit"]:
            raise HTTPException(400, "未声明单位的定性假设不能输入实际数值")
        previous = conn.execute("SELECT count(*) FROM tracking_reviews WHERE thesis_id=?", (thesis_id,)).fetchone()[0]
        if previous != data.expected_reviews:
            raise HTTPException(409, "已有更新的复核记录，请刷新后核对，避免重复提交")
        cur = conn.execute(
            "INSERT INTO tracking_reviews(thesis_id,sequence,verdict,actual,evidence,reason,report_id,"
            "snapshot_id,next_date,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (thesis_id, previous + 1, data.verdict, data.actual, data.evidence, data.reason,
             report and report["id"], report and report["snapshot_id"],
             data.next_date.isoformat() if data.next_date else None, _now().isoformat(timespec="seconds")),
        )
        return {"id": cur.lastrowid, **_delta(item["forecast"], data.actual)}


def board(*, summary_only: bool = False) -> dict:
    today = _now().date().isoformat()
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN")
        watches = {row["id"]: dict(row) for row in conn.execute(
            "SELECT * FROM tracking_watches ORDER BY archived, id DESC"
        )}
        companies = {w["code"]: w for w in watches.values()}
        for w in watches.values():
            w.update(archived=bool(w["archived"]), reports=[], theses=[], due_count=0)
        for row in conn.execute(
            "SELECT r.id,r.code,r.report_date,r.version,r.snapshot_id FROM reports r "
            "JOIN tracking_watches w ON w.code=r.code "
            "ORDER BY r.report_date DESC,r.version DESC,r.snapshot_id DESC,r.id DESC"
        ):
            companies[row["code"]]["reports"].append(dict(row))
        for w in watches.values():
            latest = w["reports"][0] if w["reports"] else None
            w["has_update"] = bool(latest and (
                w["seen_report"] != latest["id"] or w["seen_snapshot"] != latest["snapshot_id"]
            ))

        theses = {}
        for row in conn.execute("SELECT * FROM tracking_theses ORDER BY archived,id DESC"):
            t = dict(row)
            t.update(archived=bool(t["archived"]), reviews=[], next_date=t["due_date"])
            theses[t["id"]] = t
            watches[t["watch_id"]]["theses"].append(t)
        sql = ("SELECT thesis_id,next_date FROM tracking_reviews WHERE id IN "
               "(SELECT MAX(id) FROM tracking_reviews GROUP BY thesis_id)" if summary_only
               else "SELECT * FROM tracking_reviews ORDER BY id")
        for row in conn.execute(sql):
            t = theses[row["thesis_id"]]
            t["next_date"] = row["next_date"]
            if not summary_only:
                t["reviews"].append({**dict(row), **_delta(t["forecast"], row["actual"])})
        for t in theses.values():
            t["due"] = bool(not t["archived"] and t["next_date"] and t["next_date"] <= today)
            if t["due"]:
                watches[t["watch_id"]]["due_count"] += 1
        active = [w for w in watches.values() if not w["archived"]]
        summary = {
            "watch_count": len(active),
            "due_count": sum(w["due_count"] for w in active),
            "update_count": sum(w["has_update"] for w in active),
        }
        if summary_only:
            return summary
        return {"today": today, **summary, "items": list(watches.values())}
