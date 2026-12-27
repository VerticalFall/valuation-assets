# -*- coding: utf-8 -*-
"""资讯存储与只读查询：来源元数据 / digest / 条目 / 同步台账 / 健康 / 速览。

原则：
- GET 只读本地 SQLite 与 state.json，不触网；缺失显示 available:false 或空，绝不写假数据；
- digest 按 (source,date) 唯一、条目按 (source,date,ord) 唯一，body_hash 幂等；
- AI Hot 官方直连 digest 与 TrendRadar newsnow 快照分开标注（upstream_status）；
  历史 vault/digest 只读，新同步不重写旧稿；
- 同步失败保留旧快照与旧 digest，只更新运行台账与 state；
- 每日总结存 news_summaries，不计入来源健康/覆盖率。
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import uuid
from datetime import date as date_cls, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..config import DATA_DIR

TZ = ZoneInfo("Asia/Shanghai")

NEWS_DIR = DATA_DIR / "news"
VAULT_DIR = NEWS_DIR / "vault"
ADAPTER_DIR = NEWS_DIR / "adapter"
STATE_FILE = NEWS_DIR / "state.json"

GAP_DAYS = 14

# 2026-12-10 源精简：核心源仅 aihot / trendradar；
# X-Tweets / FollowBuilders 已从代码与数据中删除；每日精选冻结导入、降为归档。
CORE_SOURCE_KEYS = ("aihot", "trendradar")
ARCHIVE_SOURCE_KEYS = ("daily_picks",)
REMOVED_SOURCE_KEYS = ("xtweets", "followbuilders")
BACKFILL_TRIGGER = "backfill"

# source_key 固定；顺序即“今日速览”的来源优先级（仅核心源）
SOURCE_PRIORITY = {
    "aihot": 1,
    "trendradar": 2,
}

SOURCES = [
    {
        "source_key": "aihot", "name": "AI-HOT", "kind": "daily_report",
        "cadence": "daily", "expected_lag_days": 1,
        "attribution": "AI Hot 官方（https://aihot.news）",
        "license_note": "官方公开 API（无需 key，gzip）；个人非商业本地阅读，保留 attribution 与原文链接",
        "enabled": 1,
    },
    {
        "source_key": "trendradar", "name": "世界新闻（TrendRadar）", "kind": "hotlist_snapshot",
        "cadence": "daily", "expected_lag_days": 1,
        "attribution": "TrendRadar 官网（https://trendradar.sandev.cc）· newsnow 公开实例（https://newsnow.busiyi.world）",
        "license_note": ("newsnow 公开热榜快照，无官方 AI 分析/RSS；公开实例无 SLA，"
                         "缺失平台按 partial；仅个人本地阅读"),
        "enabled": 1,
    },
    {
        # 归档源：保留既有数据与显式读取，冻结导入，不计健康/默认按日源
        "source_key": "daily_picks", "name": "每日精选", "kind": "editorial_picks_archive",
        "cadence": "frozen", "expected_lag_days": 1,
        "attribution": "历史归档 / _每日精选（上游 LLM 编辑摘要，无原文链接）",
        "license_note": "上游 DeepSeek 生成；仅个人本地阅读；2026-12-10 起冻结导入",
        "enabled": 0,
    },
]

SOURCE_BY_KEY = {s["source_key"]: s for s in SOURCES}


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def ensure_sources() -> None:
    """固定核心源 + 精选归档元数据（幂等；不改用户已有 enabled）。

    - 核心源仅 aihot / trendradar；
    - daily_picks 标记 kind=editorial_picks_archive、cadence=frozen、enabled=0
      （冻结导入，不计健康/默认按日源）；
    - 已删除源（xtweets / followbuilders）不再插入；历史行由
      ``scripts/news_prune_sources.py`` 清理，此函数绝不复建。
    """
    with db.connect() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO news_sources"
            "(source_key,name,kind,cadence,expected_lag_days,attribution,license_note,enabled) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [(s["source_key"], s["name"], s["kind"], s["cadence"],
              s["expected_lag_days"], s["attribution"], s["license_note"],
              s["enabled"]) for s in SOURCES],
        )
        # 显示名与归档标记（对既有 DB 行做一次幂等修正；不触碰 enabled 以外的用户设置）
        for s in SOURCES:
            if s["kind"] == "editorial_picks_archive":
                conn.execute(
                    "UPDATE news_sources SET kind=?, cadence=?, enabled=0 "
                    "WHERE source_key=? AND (kind!=? OR cadence!=? OR enabled!=0)",
                    (s["kind"], s["cadence"], s["source_key"],
                     s["kind"], s["cadence"]),
                )
            else:
                # 核心源：名称/类型/节奏/归属随直连改造幂等更新；enabled 保持用户设置
                conn.execute(
                    "UPDATE news_sources SET name=?, kind=?, cadence=?, "
                    "attribution=?, license_note=? WHERE source_key=? AND ("
                    "name!=? OR kind IS NOT ? OR cadence IS NOT ? "
                    "OR attribution IS NOT ? OR license_note IS NOT ?)",
                    (s["name"], s["kind"], s["cadence"], s["attribution"],
                     s["license_note"], s["source_key"], s["name"], s["kind"],
                     s["cadence"], s["attribution"], s["license_note"]),
                )


def _source_rows() -> list[dict]:
    ensure_sources()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM news_sources ORDER BY id").fetchall()
    return [{**dict(r)} for r in rows]


def _parse_json(raw, default):
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default


# ---------------------------------------------------------------------------
# state.json（AI-HOT 适配器状态 / 仓库健康摘要）
# ---------------------------------------------------------------------------
def load_state() -> dict:
    try:
        if not STATE_FILE.exists():
            return {}
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state: dict) -> None:
    NEWS_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".news-state-", suffix=".json",
                               dir=str(NEWS_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def update_state(section: str, value) -> dict:
    state = load_state()
    state[section] = value
    save_state(state)
    return state


# ---------------------------------------------------------------------------
# digest / items 写
# ---------------------------------------------------------------------------
def _item_rows_count(conn, source: str, date: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM news_items WHERE source=? AND date=?",
        (source, date)).fetchone()
    return int(row["n"] if row else 0)


def upsert_digest(
    source: str,
    date: str,
    title: str | None,
    body_md: str,
    *,
    file_path: str | None = None,
    remote_path: str | None = None,
    commit_sha: str | None = None,
    item_count: int = 0,
    parse_status: str = "ok",
    upstream_status: str | None = None,
    is_adapter: bool = False,
    items: list[dict] | None = None,
    force: bool = False,
    fetched_at: str | None = None,
) -> dict:
    """按 (source,date,body_hash) 幂等写入；返回 {action, items}。

    - action: inserted | updated | skipped | protected（仓库旧数据不覆盖适配器）
    - items 中的 company_matches 允许是 list（写入 JSON）或已是 JSON 字符串。
    - fetched_at 缺省为当前时间；测试可显式传入以验证快照抓取时间规则。
    """
    body = body_md or ""
    body_hash = __import__("hashlib").sha256(body.encode("utf-8")).hexdigest()
    item_count = int(item_count or 0)
    is_adapter_int = 1 if is_adapter else 0
    fetched_at = fetched_at or now_iso()
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM news_digests WHERE source=? AND date=?",
            (source, date)).fetchone()
        if existing is not None:
            if existing["is_adapter"] and not is_adapter:
                return {"action": "protected", "items": 0}
            same_hash = existing["body_hash"] == body_hash
            existing_items = _item_rows_count(conn, source, date)
            expected_items = len(items or [])
            needs_items = expected_items > 0 and existing_items == 0
            if same_hash and existing["parse_status"] == "ok" and not needs_items and not force:
                return {"action": "skipped", "items": 0}
            conn.execute(
                "UPDATE news_digests SET title=?, body_md=?, body_hash=?, "
                "file_path=COALESCE(?, file_path), remote_path=COALESCE(?, remote_path), "
                "commit_sha=COALESCE(?, commit_sha), fetched_at=?, item_count=?, "
                "parse_status=?, upstream_status=?, is_adapter=? "
                "WHERE source=? AND date=?",
                (title, body, body_hash, file_path, remote_path, commit_sha,
                 fetched_at, item_count, parse_status, upstream_status,
                 is_adapter_int, source, date),
            )
            action = "updated"
        else:
            conn.execute(
                "INSERT INTO news_digests"
                "(source,date,title,body_md,body_hash,file_path,remote_path,commit_sha,"
                "fetched_at,item_count,parse_status,upstream_status,is_adapter) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (source, date, title, body, body_hash, file_path, remote_path,
                 commit_sha, fetched_at, item_count, parse_status,
                 upstream_status, is_adapter_int),
            )
            action = "inserted"

        if items is not None:
            conn.execute(
                "DELETE FROM news_items WHERE source=? AND date=?", (source, date))
            rows = []
            for idx, item in enumerate(items):
                matches = item.get("company_matches")
                if isinstance(matches, (list, dict)):
                    matches_json = json.dumps(matches, ensure_ascii=False)
                else:
                    matches_json = matches if matches is not None else "[]"
                rows.append((
                    source, date, idx + 1,
                    item.get("section"), item.get("title"), item.get("summary"),
                    item.get("url"), item.get("platform"), item.get("rank"),
                    item.get("published_time"), matches_json,
                ))
            if rows:
                conn.executemany(
                    "INSERT INTO news_items"
                    "(source,date,ord,section,title,summary,url,platform,rank,"
                    "published_time,company_matches) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    rows,
                )
    return {"action": action, "items": len(items or [])}


# ---------------------------------------------------------------------------
# 同步运行台账
# ---------------------------------------------------------------------------
def start_run(trigger: str) -> str:
    run_id = uuid.uuid4().hex
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO news_sync_runs"
            "(id,trigger,status,stage,started_at) VALUES(?,?,?,?,?)",
            (run_id, trigger, "running", "start", now_iso()),
        )
    return run_id


def update_run_stage(run_id: str, stage: str) -> None:
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE news_sync_runs SET stage=? WHERE id=?", (stage, run_id))
    except Exception:
        pass


def finish_run(run_id: str, status: str, stage: str = "done",
               error: str | None = None, summary: dict | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE news_sync_runs SET status=?, stage=?, finished_at=?, error=?, "
            "summary_json=? WHERE id=?",
            (status, stage, now_iso(), error,
             json.dumps(summary or {}, ensure_ascii=False), run_id),
        )


def mark_interrupted(error: str = "后端重启：资讯同步中断") -> int:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE news_sync_runs SET status='failed', stage='interrupted', "
            "finished_at=?, error=COALESCE(error, ?) WHERE status='running'",
            (now_iso(), error),
        )
        return cur.rowcount or 0


def _run_payload(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    d["summary"] = _parse_json(d.pop("summary_json", None), {})
    return d


def list_runs(limit: int = 10, include_backfill: bool = False) -> list[dict]:
    """常规同步运行台账；回补运行（trigger=backfill）默认分离，不进最近列表。"""
    sql = "SELECT * FROM news_sync_runs"
    args: list = []
    if not include_backfill:
        sql += " WHERE COALESCE(trigger,'')!=?"
        args.append(BACKFILL_TRIGGER)
    sql += " ORDER BY started_at DESC, rowid DESC LIMIT ?"
    args.append(int(limit))
    with db.connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_run_payload(r) for r in rows]


def last_run() -> dict | None:
    runs = list_runs(1)
    return runs[0] if runs else None


def runs_today(day: str) -> list[dict]:
    """当日常规同步运行（排除回补），供晨间/下午重试窗口判定。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM news_sync_runs WHERE started_at LIKE ? "
            "AND COALESCE(trigger,'')!=? ORDER BY started_at DESC",
            (f"{day}%", BACKFILL_TRIGGER)).fetchall()
    return [_run_payload(r) for r in rows]


def last_usable_finished_at() -> str | None:
    """最近一次“有可用产出”的常规同步完成时间（succeeded / degraded）。

    回补运行不参与该判定：历史回补不能伪造“刚刚同步成功”。
    """
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(finished_at) AS t FROM news_sync_runs "
            "WHERE status IN ('succeeded','degraded') "
            "AND COALESCE(trigger,'')!=?", (BACKFILL_TRIGGER,)).fetchone()
    return row["t"] if row and row["t"] else None


# ---------------------------------------------------------------------------
# digest 查询
# ---------------------------------------------------------------------------
def latest_digest_date(source: str | None = None, adapter_only: bool | None = None) -> str | None:
    sql = "SELECT MAX(date) AS d FROM news_digests WHERE 1=1"
    args: list = []
    if source:
        sql += " AND source=?"
        args.append(source)
    if adapter_only is not None:
        sql += " AND is_adapter=?"
        args.append(1 if adapter_only else 0)
    with db.connect() as conn:
        row = conn.execute(sql, args).fetchone()
    return row["d"] if row and row["d"] else None


def digest_dates(source: str) -> set[str]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date FROM news_digests WHERE source=?", (source,)).fetchall()
    return {r["date"] for r in rows}


def digest_meta_map(source: str) -> dict[str, dict]:
    """{date: {body_hash, parse_status, is_adapter, item_count}}，供增量同步判定。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT date, body_hash, parse_status, is_adapter, item_count "
            "FROM news_digests WHERE source=?", (source,)).fetchall()
    return {r["date"]: dict(r) for r in rows}


def digest_meta(source: str, date: str) -> dict | None:
    """单日 digest 元数据（同步保护判定：历史/旧稿不被少条目覆盖）。"""
    try:
        date_cls.fromisoformat(str(date))
    except ValueError:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM news_digests WHERE source=? AND date=?",
            (source, date)).fetchone()
    return dict(row) if row else None


def _digest_lead(body_md: str | None) -> str | None:
    """digest 级卡片摘要：取第一个非空引用行（如“2 位博主 · 12 条推文”）。"""
    if not body_md:
        return None
    for line in body_md.splitlines():
        s = line.strip()
        if s.startswith(">") and len(s) > 2:
            content = s.lstrip("> ").strip()
            if content and not content.startswith("来源"):
                return content
    return None


def _source_map() -> dict[str, dict]:
    return {s["source_key"]: s for s in _source_rows()}


def _sources_meta(keys) -> dict[str, dict]:
    src_map = _source_map()
    return {
        key: {
            "name": src_map.get(key, {}).get("name") or key,
            "kind": src_map.get(key, {}).get("kind"),
            "attribution": src_map.get(key, {}).get("attribution"),
            "license_note": src_map.get(key, {}).get("license_note"),
        }
        for key in keys
    }


def digest_payload(source: str, date: str) -> dict | None:
    try:
        date_cls.fromisoformat(date)
    except ValueError:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM news_digests WHERE source=? AND date=?",
            (source, date)).fetchone()
        if row is None:
            return None
        items = conn.execute(
            "SELECT * FROM news_items WHERE source=? AND date=? ORDER BY ord",
            (source, date)).fetchall()
    src = _source_map().get(source, {})
    meta = {
        "source_name": src.get("name"),
        "source_kind": src.get("kind"),
        "attribution": src.get("attribution"),
        "license_note": src.get("license_note"),
        "upstream_status": row["upstream_status"],
        "parse_status": row["parse_status"],
        "is_adapter": bool(row["is_adapter"]),
        "item_count": row["item_count"],
        "fetched_at": row["fetched_at"],
        "file_path": row["file_path"],
        "remote_path": row["remote_path"],
        "commit_sha": row["commit_sha"],
        # 归档源标记（每日精选）：供前端折叠展示，不参与来源健康/计数
        "archive": source in ARCHIVE_SOURCE_KEYS,
        "derived": source in ARCHIVE_SOURCE_KEYS,
    }
    return {
        "source": source,
        "date": row["date"],
        "title": row["title"],
        "body_md": row["body_md"] or "",
        "items": [_item_payload(i) for i in items],
        "meta": meta,
    }


def _item_payload(row) -> dict:
    d = dict(row)
    d["company_matches"] = _parse_json(d.get("company_matches"), [])
    d["rank"] = d.get("rank")
    return d


# ---------------------------------------------------------------------------
# 健康
# ---------------------------------------------------------------------------
def _days_between(today: date_cls, value: str | None) -> int | None:
    if not value:
        return None
    try:
        d = date_cls.fromisoformat(value)
    except ValueError:
        return None
    return max((today - d).days, -9999)


def _status_for_lag(lag: int | None, expected: int) -> str:
    if lag is None:
        return "error"
    if lag <= expected:
        return "fresh"
    if lag <= expected + 2:
        return "lagging"
    return "stale"


def _gaps(conn, source: str, today: date_cls) -> list[str]:
    start = today - timedelta(days=GAP_DAYS)
    rows = conn.execute(
        "SELECT date FROM news_digests WHERE source=? AND date>=? AND date<?",
        (source, start.isoformat(), today.isoformat())).fetchall()
    have = {r["date"] for r in rows}
    return [(start + timedelta(days=i)).isoformat()
            for i in range(GAP_DAYS)
            if (start + timedelta(days=i)).isoformat() not in have]


def health_payload(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    today = now.date()
    by_key = {s["source_key"]: s for s in _source_rows()}
    state = load_state()
    adapter_state = state.get("aihot_adapter") if isinstance(
        state.get("aihot_adapter"), dict) else {}
    snapshot_state = state.get("trendradar_snapshot") if isinstance(
        state.get("trendradar_snapshot"), dict) else {}
    sources_out: list[dict] = []
    any_data = False
    with db.connect() as conn:
        for key in CORE_SOURCE_KEYS:
            src = by_key.get(key) or {
                "source_key": key, "name": key,
                "expected_lag_days": 1, "attribution": None,
                "license_note": None, "enabled": 1,
            }
            expected = int(src.get("expected_lag_days") or 1)
            latest_row = conn.execute(
                "SELECT date FROM news_digests WHERE source=? ORDER BY date DESC LIMIT 1",
                (key,)).fetchone()
            latest = latest_row["date"] if latest_row else None
            adapter_latest = None
            if key == "aihot":
                adapter_latest = latest_digest_date("aihot", adapter_only=True)
                repo_latest_aihot = latest_digest_date("aihot", adapter_only=False)
                if adapter_latest:
                    latest = adapter_latest
                elif repo_latest_aihot:
                    latest = repo_latest_aihot
            lag = _days_between(today, latest)
            gaps = _gaps(conn, key, today)
            item_row = conn.execute(
                "SELECT SUM(item_count) AS n FROM news_digests "
                "WHERE source=? AND date=?",
                (key, latest)).fetchone() if latest else None
            item_count = int(item_row["n"] or 0) if item_row else 0
            parse_row = conn.execute(
                "SELECT parse_status, upstream_status, is_adapter FROM news_digests "
                "WHERE source=? AND date=?", (key, latest)).fetchone() if latest else None

            if lag is None:
                status = "error"
            elif key == "aihot" and not adapter_latest and lag > expected + 2:
                status = "retired"
            else:
                status = _status_for_lag(lag, expected)

            if key == "aihot":
                upstream_status = adapter_state.get("status") or (
                    "adapter_ready" if adapter_latest else "unknown")
                if adapter_state.get("error"):
                    upstream_status = f"{upstream_status}: {adapter_state['error']}"
            else:
                upstream_status = (parse_row["upstream_status"] if parse_row else None) \
                    or (parse_row["parse_status"] if parse_row else "no_data")
                snap_status = snapshot_state.get("status")
                if snap_status in ("failed", "partial") and snapshot_state.get("error"):
                    upstream_status = f"{snap_status}: {snapshot_state['error']}"
                if snap_status == "failed" and lag is not None and lag > expected:
                    status = "stale"

            if latest:
                any_data = True
            sources_out.append({
                "source": key,
                "name": src["name"],
                "kind": src.get("kind"),
                "latest_date": latest,
                "lag_days": lag,
                "status": status,
                "expected_lag_days": expected,
                "gaps": gaps,
                "upstream_status": upstream_status,
                "parse_status": parse_row["parse_status"] if parse_row else None,
                "is_adapter": bool(parse_row["is_adapter"]) if parse_row else False,
                "item_count": item_count,
                "attribution": src["attribution"],
                "license_note": src["license_note"],
                "enabled": bool(src["enabled"]),
            })

    # 归档精选：只报告存在，不参与健康判定/源计数
    archive_out: list[dict] = []
    with db.connect() as conn:
        for key in ARCHIVE_SOURCE_KEYS:
            src = by_key.get(key) or {}
            row = conn.execute(
                "SELECT COUNT(*) AS n, MAX(date) AS d FROM news_digests "
                "WHERE source=?", (key,)).fetchone()
            archive_out.append({
                "source": key,
                "name": src.get("name") or "每日精选",
                "kind": src.get("kind") or "editorial_picks_archive",
                "latest_date": row["d"] if row else None,
                "digest_days": int(row["n"] or 0) if row else 0,
                "archive": True,
                "derived": True,
                "note": "上游 LLM 编辑摘要（无原文链接）；2026-12-10 起冻结导入，保留历史归档，不计来源健康",
            })

    repo_latest = latest_digest_date("aihot", adapter_only=False)
    adapter_latest = latest_digest_date("aihot", adapter_only=True)
    repo_note = "无历史 AI-HOT 快照（旧仓库桥已退役）"
    if repo_latest:
        repo_note = (
            f"历史 AI-HOT 快照停更于 {repo_latest}（旧仓库桥已退役，只读保留）；"
            "当前直连 AI Hot 官方 API（aihot.news）"
        )
    if adapter_state.get("error"):
        repo_note += f"；最近官方接口调用失败：{adapter_state.get('status')}"
    ai_hot = {
        "adapter_date": adapter_latest or adapter_state.get("date"),
        "repo_latest": repo_latest,     # 兼容旧前端：历史快照末日（非仓库运行态）
        "repo_note": repo_note,
        "direct": True,
        "api_url": "https://aihot.news/api/v1/dailies/latest",
        "adapter_status": adapter_state.get("status"),
        "adapter_checked_at": adapter_state.get("checked_at"),
        "adapter_error": adapter_state.get("error"),
    }
    trend_radar = {
        "snapshot_status": snapshot_state.get("status"),
        "snapshot_date": snapshot_state.get("date"),
        "checked_at": snapshot_state.get("checked_at"),
        "last_ok_at": snapshot_state.get("last_ok_at"),
        "ok_platforms": snapshot_state.get("ok_platforms"),
        "failed_platforms": snapshot_state.get("failed_platforms"),
        "item_count": snapshot_state.get("item_count"),
        "error": snapshot_state.get("error"),
        "attribution": snapshot_state.get("attribution"),
    }

    notes = [
        "资讯每日 08:05 晨间采集（AI Hot 官方最新）+ 08:30 同步重试（按双源当日数据就绪）；"
        "15:05 合并主跑（AI Hot 最新 + TrendRadar newsnow 快照）+ 15:35 重试（仅刷新资讯）；"
        "每日总结 09:00 生成 / 09:30 重试（09:00–21:00 每 10 分钟看门狗补跑，"
        "21:00 仍无有效输入记 missed）；"
        "可选晚间二次主跑默认关闭；启动时若最近一次可用同步超过 24 小时会自动补跑。",
        "数据全部落在本地（SQLite + 本地快照），页面只读本地，不触网。",
        "TrendRadar 为 newsnow 公开实例的当前热榜快照（11 平台，无官方 AI 分析/RSS），"
        "仅供参考；历史官方日报与 rawdb 补录保留，不回补 10-15/12-03。",
        "AI Hot 官方 API 直连（08:00 发布，无需 key）；历史缺口可用 "
        "scripts/news_backfill.py 按日回补（不重写已有旧稿）。",
        "每日精选为上游 LLM 编辑摘要（无原文链接），已冻结导入并降为归档，不计入来源健康。",
    ]
    return {
        "available": any_data,
        "sources": sources_out,
        "archive": archive_out,
        "last_sync": last_run(),
        "last_success_at": last_usable_finished_at(),
        "ai_hot": ai_hot,
        "trend_radar": trend_radar,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# 今日速览 / 按日 / feed
# ---------------------------------------------------------------------------
def _digest_card(row, src: dict, kind: str = "digest") -> dict:
    row = dict(row)
    return {
        "id": None,
        "kind": kind,
        "source": row["source"],
        "source_name": src.get("name"),
        "date": row["date"],
        "title": row["title"],
        "summary": _digest_lead(row["body_md"]),
        "url": None,
        "section": None,
        "platform": None,
        "rank": None,
        "published_time": None,
        "company_matches": [],
        "digest_only": True,
        "item_count": row["item_count"],
        "is_adapter": bool(row["is_adapter"]),
        "upstream_status": row.get("upstream_status"),
        "attribution": src.get("attribution"),
    }


def _feed_item(row, src: dict, kind: str = "item",
               is_adapter: bool = False,
               upstream_status: str | None = None) -> dict:
    d = _item_payload(row)
    return {
        "id": d["id"],
        "kind": kind,
        "source": d["source"],
        "source_name": src.get("name"),
        "date": d["date"],
        "title": d["title"],
        "summary": d["summary"],
        "url": d["url"],
        "section": d["section"],
        "platform": d["platform"],
        "rank": d["rank"],
        "published_time": d["published_time"],
        "company_matches": d["company_matches"],
        "digest_only": False,
        "item_count": None,
        "is_adapter": bool(is_adapter),
        "upstream_status": upstream_status if upstream_status is not None
        else d.get("upstream_status"),
        "attribution": src.get("attribution"),
    }


def today_payload(limit: int = 5, now: datetime | None = None) -> dict:
    """今日速览：最新有数据的核心源日期；归档精选不参与。"""
    ensure_sources()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(date) AS d FROM news_digests "
            "WHERE source IN ('aihot','trendradar')").fetchone()
        latest = row["d"] if row else None
        if not latest:
            return {"available": False, "date": None, "items": [], "total": 0,
                    "sources_meta": _sources_meta(CORE_SOURCE_KEYS)}
        src_map = _source_map()
        digests = conn.execute(
            "SELECT * FROM news_digests WHERE date=? "
            "AND source IN ('aihot','trendradar') ORDER BY source", (latest,)
        ).fetchall()
        groups: list[tuple[int, list[dict]]] = []
        for d in digests:
            d = dict(d)
            src = src_map.get(d["source"], {})
            items = conn.execute(
                "SELECT * FROM news_items WHERE source=? AND date=? "
                "ORDER BY (rank IS NULL), rank, ord", (d["source"], d["date"])
            ).fetchall()
            entries = [_feed_item(
                i, src, is_adapter=bool(d.get("is_adapter")),
                upstream_status=d.get("upstream_status")) for i in items]
            if not entries and int(d.get("item_count") or 0) > 0:
                entries = [_digest_card(d, src)]
            if entries:
                groups.append((SOURCE_PRIORITY.get(d["source"], 99), entries))
    groups.sort(key=lambda g: g[0])
    # 跨源轮转（不再有“精选置顶”）
    out: list[dict] = []
    round_no = 0
    while len(out) < limit and groups:
        added = False
        for _p, group in groups:
            if round_no < len(group):
                out.append(group[round_no])
                added = True
                if len(out) >= limit:
                    break
        if not added:
            break
        round_no += 1
    total = sum(len(g) for _, g in groups)
    return {"available": True, "date": latest, "items": out, "total": total,
            "sources_meta": _sources_meta(CORE_SOURCE_KEYS)}


def resolve_days_sources(sources: str | list[str] | tuple[str, ...] | None,
                         archive: bool = False) -> list[str]:
    """解析 /news/days 的 sources 参数；默认核心两源，归档需显式 archive=1。"""
    if sources in (None, "") and archive:
        return [*CORE_SOURCE_KEYS, *ARCHIVE_SOURCE_KEYS]
    if sources in (None, ""):
        return list(CORE_SOURCE_KEYS)
    if isinstance(sources, str):
        requested = [s.strip() for s in sources.split(",") if s.strip()]
    else:
        requested = [str(s).strip() for s in sources if str(s).strip()]
    if not requested:
        return list(CORE_SOURCE_KEYS)
    out: list[str] = []
    for key in requested:
        if key in REMOVED_SOURCE_KEYS:
            raise ValueError(f"来源已删除：{key}（X-Tweets / FollowBuilders 于 2026-12-10 移除）")
        if key in ARCHIVE_SOURCE_KEYS:
            if not archive:
                raise ValueError(f"归档来源 {key} 需显式 archive=1 才能查询")
        elif key not in CORE_SOURCE_KEYS:
            raise ValueError(f"未知来源：{key}；可用：{', '.join(CORE_SOURCE_KEYS)}")
        if key not in out:
            out.append(key)
    if archive:
        for key in ARCHIVE_SOURCE_KEYS:
            if key not in out:
                out.append(key)
    return out


def _parse_day(value: str | None, field: str) -> date_cls | None:
    if value in (None, ""):
        return None
    try:
        return date_cls.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"{field} 需为 YYYY-MM-DD") from None


def days_payload(limit: int = 366, from_date: str | None = None,
                 to_date: str | None = None, sources=None,
                 archive: bool = False, now: datetime | None = None) -> dict:
    """按日聚合：支持 from/to（≤366 天）与 sources 过滤，默认核心两源。

    返回区间内**每一天**的条目（含缺失日），按日期倒序；缺日诚实标注，
    不再依赖 30 天窗口。归档精选仅在显式 archive=1 / sources=daily_picks
    （同时 archive=1）时出现。
    """
    ensure_sources()
    now = now or datetime.now(TZ)
    today = now.date()
    key_list = resolve_days_sources(sources, archive=archive)
    from_d = _parse_day(from_date, "from")
    to_d = _parse_day(to_date, "to") or today
    if from_d is None:
        span = max(1, min(int(limit or 366), 366)) - 1
        from_d = to_d - timedelta(days=span)
    if from_d > to_d:
        raise ValueError("from 不能晚于 to")
    if (to_d - from_d).days + 1 > 366:
        raise ValueError("日期范围不能超过 366 天")
    placeholders = ",".join("?" for _ in key_list)
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT source,date,item_count,parse_status,upstream_status,is_adapter "
            f"FROM news_digests "
            f"WHERE date>=? AND date<=? AND source IN ({placeholders})",
            [from_d.isoformat(), to_d.isoformat(), *key_list],
        ).fetchall()
    by_date: dict[str, dict] = {}
    for r in rows:
        slot = by_date.setdefault(
            r["date"], {"counts": {}, "present": [], "upstream": {}})
        slot["counts"][r["source"]] = int(slot["counts"].get(r["source"], 0)) + int(
            r["item_count"] or 0)
        slot["upstream"][r["source"]] = {
            "upstream_status": r["upstream_status"],
            "parse_status": r["parse_status"],
            "is_adapter": bool(r["is_adapter"]),
        }
        slot["present"].append(r["source"])
    dates_out: list[dict] = []
    any_data = False
    span_days = (to_d - from_d).days
    for i in range(span_days + 1):
        day = to_d - timedelta(days=i)
        key = day.isoformat()
        slot = by_date.get(key, {"counts": {}, "present": [], "upstream": {}})
        present = sorted(set(slot["present"]), key=lambda s: SOURCE_PRIORITY.get(s, 99))
        missing = [s for s in key_list if s not in present]
        total = sum(slot["counts"].get(s, 0) for s in present)
        if present:
            any_data = True
        status = "missing" if not present else ("complete" if not missing else "partial")
        dates_out.append({
            "date": key,
            "counts": {s: slot["counts"].get(s, 0) for s in present},
            "total": total,
            "gaps": missing,
            "present": present,
            "upstream": {s: slot["upstream"].get(s) for s in present},
            "status": status,
        })
    return {
        "available": any_data,
        "from": from_d.isoformat(),
        "to": to_d.isoformat(),
        "sources": key_list,
        "sources_meta": _sources_meta(key_list),
        "archive_included": any(k in ARCHIVE_SOURCE_KEYS for k in key_list),
        "items": dates_out,
    }


def _coverage_for(conn, key: str, src: dict, archive: bool) -> dict:
    rows = conn.execute(
        "SELECT date FROM news_digests WHERE source=? ORDER BY date", (key,)
    ).fetchall()
    dates = [r["date"] for r in rows]
    first = dates[0] if dates else None
    last = dates[-1] if dates else None
    present = len(dates)
    missing: list[str] = []
    span = None
    coverage = None
    if first and last:
        first_d = date_cls.fromisoformat(first)
        last_d = date_cls.fromisoformat(last)
        span = (last_d - first_d).days + 1
        have = set(dates)
        missing = [(first_d + timedelta(days=i)).isoformat()
                   for i in range(span)
                   if (first_d + timedelta(days=i)).isoformat() not in have]
        coverage = round(present / span, 4) if span else None
    item_row = conn.execute(
        "SELECT SUM(item_count) AS n FROM news_digests WHERE source=?",
        (key,)).fetchone()
    return {
        "source": key,
        "name": src.get("name") or key,
        "kind": src.get("kind"),
        "first_date": first,
        "last_date": last,
        "present_days": present,
        "span_days": span,
        "missing_days": missing,
        "missing_count": len(missing),
        "coverage": coverage,
        "item_count": int(item_row["n"] or 0) if item_row else 0,
        "archive": archive,
        "derived": archive,
    }


def coverage_payload(now: datetime | None = None) -> dict:
    """每源首末日期、在库天数、缺日列表、覆盖率；与 DB 一致，缺日如实列出。"""
    ensure_sources()
    now = now or datetime.now(TZ)
    by_key = {s["source_key"]: s for s in _source_rows()}
    core: list[dict] = []
    archive: list[dict] = []
    with db.connect() as conn:
        for key in CORE_SOURCE_KEYS:
            core.append(_coverage_for(conn, key, by_key.get(key, {}), False))
        for key in ARCHIVE_SOURCE_KEYS:
            archive.append(_coverage_for(conn, key, by_key.get(key, {}), True))
    return {
        "available": any(s["present_days"] for s in core),
        "as_of": now.date().isoformat(),
        "sources": core,
        "archive": archive,
    }


def _has_digests(conn, date: str | None = None,
                 sources: list[str] | None = None) -> bool:
    conds: list[str] = []
    args: list = []
    if date:
        conds.append("date=?")
        args.append(date)
    if sources:
        conds.append(f"source IN ({','.join('?' for _ in sources)})")
        args.extend(sources)
    sql = "SELECT 1 FROM news_digests"
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " LIMIT 1"
    return conn.execute(sql, args).fetchone() is not None


def feed_payload(date: str | None = None, source: str | None = None,
                 q: str | None = None, company_only: bool = False,
                 limit: int = 50, offset: int = 0,
                 archive: bool = False) -> dict:
    ensure_sources()
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    where = ["i.source NOT IN ('xtweets','followbuilders')"]
    args: list = []
    if date:
        where.append("i.date=?")
        args.append(date)
    if source:
        if source in ARCHIVE_SOURCE_KEYS and not archive:
            return {"available": False, "q": q or "", "date": date,
                    "source": source, "items": [], "total": 0, "counts": {},
                    "limit": limit, "offset": offset,
                    "archive_included": False}
        where.append("i.source=?")
        args.append(source)
    elif not archive:
        where.append("i.source NOT IN ('daily_picks')")
    if q:
        like = f"%{str(q).strip()}%"
        where.append("(i.title LIKE ? OR i.summary LIKE ? OR s.name LIKE ?)")
        args.extend([like, like, like])
    if company_only:
        where.append("i.company_matches IS NOT NULL AND i.company_matches != '' "
                     "AND i.company_matches != '[]'")
    where_sql = " AND ".join(where)
    order_sql = (
        "i.date DESC, CASE i.source WHEN 'aihot' THEN 1 "
        "WHEN 'trendradar' THEN 2 WHEN 'daily_picks' THEN 9 "
        "ELSE 8 END, (i.rank IS NULL), i.rank, i.ord"
    )
    with db.connect() as conn:
        total_row = conn.execute(
            f"SELECT COUNT(*) AS n FROM news_items i "
            f"JOIN news_sources s ON s.source_key=i.source WHERE {where_sql}",
            args).fetchone()
        total = int(total_row["n"] if total_row else 0)
        rows = conn.execute(
            f"SELECT i.*, COALESCE(d.is_adapter,0) AS digest_is_adapter, "
            f"d.upstream_status AS digest_upstream_status "
            f"FROM news_items i "
            f"JOIN news_sources s ON s.source_key=i.source "
            f"LEFT JOIN news_digests d ON d.source=i.source AND d.date=i.date "
            f"WHERE {where_sql} "
            f"ORDER BY {order_sql} LIMIT ? OFFSET ?",
            args + [limit, offset]).fetchall()
        count_rows = conn.execute(
            f"SELECT i.source AS source, COUNT(*) AS n FROM news_items i "
            f"JOIN news_sources s ON s.source_key=i.source WHERE {where_sql} "
            "GROUP BY i.source", args).fetchall()
        avail_sources = [source] if source else (
            [*CORE_SOURCE_KEYS, *ARCHIVE_SOURCE_KEYS] if archive
            else list(CORE_SOURCE_KEYS))
        available = _has_digests(conn, date, avail_sources)
    src_map = _source_map()
    counts = {r["source"]: int(r["n"]) for r in count_rows}
    return {
        "available": available,
        "q": q or "",
        "date": date,
        "source": source,
        "items": [_feed_item(
            r, src_map.get(r["source"], {}),
            is_adapter=bool(r["digest_is_adapter"]),
            upstream_status=r["digest_upstream_status"]) for r in rows],
        "total": total,
        "counts": counts,
        "sources_meta": _sources_meta(avail_sources),
        "limit": limit,
        "offset": offset,
        "archive_included": bool(archive),
    }
