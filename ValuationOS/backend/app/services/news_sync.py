# -*- coding: utf-8 -*-
"""资讯同步（全直连）：AI Hot 官方 API + TrendRadar newsnow 热榜快照。

- AI Hot：``GET https://aihot.news/api/v1/dailies/latest`` 直连（官方公开、无 key、
  gzip、08:00 发布）；按日 API 仅用于近期缺日补齐（不重写已有旧稿）。
- TrendRadar：无官方公开日报 API；直连 newsnow 当前热榜快照（11 平台，
  ``news_trendradar_api``），``upstream_status=newsnow_snapshot``，日期为抓取日。
- 不再下载 GitHub zip、不再走 rawdb 或代理；历史 vault 快照与历史 digest 只读保留。
- 失败保留旧快照与旧 digest，运行台账/state 记录真实错误，不静默；两个源互不
  影响：一个失败不阻止另一个入库，整体按“全部失败→failed、部分失败→degraded”
  记账。
- 并发保护：进程锁 + 运行台账；手动/定时/重试/补跑共用同一入口。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from datetime import date as date_cls, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..config import BACKEND_DIR, DATA_DIR
from . import news_aihot, news_trendradar_api
from . import news_store as store
from .news_match import build_matcher

log = logging.getLogger("valuationos.news")
TZ = ZoneInfo("Asia/Shanghai")

COMPANY_CACHE_FILE = DATA_DIR / "cache" / "company_list.json"
MAX_GAP_FILL_DAYS = 7          # 官方历史可补的最大窗口（只补本地缺失日）

_LOCK = threading.Lock()
_active: dict | None = None


class RunInProgress(Exception):
    pass


# ---------------------------------------------------------------------------
# 快照与公司匹配
# ---------------------------------------------------------------------------
def _write_snapshot(source: str, day: str, text: str) -> Path:
    dest_dir = store.ADAPTER_DIR / source
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{day}.md"
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == text:
                return path
        except OSError:
            pass
    fd, tmp = tempfile.mkstemp(prefix=".news-md-", suffix=".md",
                               dir=str(dest_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    return path


def _rel_path(path: Path) -> str:
    try:
        return str(path.relative_to(BACKEND_DIR))
    except ValueError:
        return str(path)


def _load_cache_items() -> list[dict]:
    try:
        if not COMPANY_CACHE_FILE.exists():
            return []
        data = json.loads(COMPANY_CACHE_FILE.read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []
    except Exception:
        log.warning("读取公司搜索缓存失败，跨链匹配仅用研报表", exc_info=True)
        return []


def _build_matcher():
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT id, code, name, market FROM reports").fetchall()
        return build_matcher([dict(r) for r in rows], _load_cache_items())
    except Exception:
        log.warning("构建公司匹配索引失败，本次跳过硬匹配", exc_info=True)
        return None


def _items_with_matches(parsed, matcher) -> list[dict]:
    """兼容旧回补脚本/测试的条目匹配辅助（parsed.items 为 dict 列表）。"""
    out: list[dict] = []
    for item in getattr(parsed, "items", None) or []:
        if not isinstance(item, dict):
            continue
        text = f"{item.get('title') or ''}\n{item.get('summary') or ''}"
        matches = matcher.match(text) if matcher is not None else []
        out.append({**item, "company_matches": matches})
    return out


def _sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# AI Hot 官方 API 直连
# ---------------------------------------------------------------------------
def _adapter_error_state(kind: str, message: str) -> dict:
    state = store.load_state()
    prev = state.get("aihot_adapter") if isinstance(
        state.get("aihot_adapter"), dict) else {}
    value = {
        "status": kind,
        "error": (message or "")[:500],
        "checked_at": store.now_iso(),
        "date": prev.get("date"),
        "generated_at": prev.get("generated_at"),
        "last_ok_at": prev.get("last_ok_at"),
        "schema_version": prev.get("schema_version"),
        "attribution": prev.get("attribution"),
        "item_count": prev.get("item_count"),
    }
    store.update_state("aihot_adapter", value)
    return value


def _guard_existing(source: str, day: str, new_count: int) -> str | None:
    """返回保护原因：历史旧稿/旧适配器条目更多时返回非空，不覆盖。"""
    existing = store.digest_meta(source, day)
    if existing is None:
        return None
    if existing.get("parse_status") == "ok":
        if not existing.get("is_adapter"):
            return "historical_digest"
        if int(existing.get("item_count") or 0) > int(new_count or 0):
            return "fewer_items"
    return None


def _write_aihot_day(day: str, parsed: dict, matcher, *, upstream_status: str,
                     state_update: bool) -> dict:
    path = _write_snapshot("aihot", day, parsed["markdown"])
    items = []
    for it in parsed["items"]:
        it = dict(it)
        text = f"{it['title']}\n{it.get('summary') or ''}"
        it["company_matches"] = matcher.match(text) if matcher is not None else []
        items.append(it)
    action = store.upsert_digest(
        "aihot", day, title=parsed["title"], body_md=parsed["markdown"],
        file_path=_rel_path(path), remote_path=None,
        item_count=parsed["item_count"], parse_status="ok",
        upstream_status=upstream_status, is_adapter=True, items=items)
    return {"date": day, "action": action["action"],
            "item_count": parsed["item_count"], "path": str(path)}


def _fill_missing_days(parsed: dict, matcher, fetch_day,
                       latest_local: str | None) -> dict:
    """最新接口成功后，补齐本地缺失的近 N 天（只写缺失日，不改旧稿）。"""
    if not latest_local:
        return {"requested": [], "written": [], "skipped": [], "failed": []}
    try:
        start = date_cls.fromisoformat(latest_local) + timedelta(days=1)
        end = date_cls.fromisoformat(parsed["date"]) - timedelta(days=1)
    except ValueError:
        return {"requested": [], "written": [], "skipped": [], "failed": []}
    if start > end:
        return {"requested": [], "written": [], "skipped": [], "failed": []}
    days = [(start + timedelta(days=i)).isoformat()
            for i in range((end - start).days + 1)][:MAX_GAP_FILL_DAYS]
    out = {"requested": days, "written": [], "skipped": [], "failed": []}
    for day in days:
        if store.digest_meta("aihot", day):
            out["skipped"].append(day)
            continue
        try:
            data = fetch_day(day)
            day_parsed = news_aihot.parse_payload(data)
            if day_parsed["date"] != day:
                out["failed"].append(
                    {"date": day, "error": f"API 日期 {day_parsed['date']} 不一致"})
                continue
            _write_aihot_day(day, day_parsed, matcher,
                             upstream_status="api_ok", state_update=False)
            out["written"].append(day)
        except Exception as exc:   # noqa: BLE001 - 单日缺失不阻断主流程
            out["failed"].append(
                {"date": day, "error": f"{type(exc).__name__}: {exc}"[:300]})
    return out


def run_adapter(matcher=None, *, fetch=None, fetch_day=None,
                fill_missing: bool = True) -> dict:
    """调用 AI Hot 官方最新接口并入库；失败只记录状态，不覆盖旧稿。"""
    fetch = fetch or news_aihot.fetch_latest
    fetch_day = fetch_day or news_aihot.fetch_date
    try:
        data = fetch()
        parsed = news_aihot.parse_payload(data)
    except news_aihot.AihotError as exc:
        state = _adapter_error_state(exc.kind, exc.message)
        log.warning("AI Hot 官方接口失败（%s）：%s", exc.kind, exc.message)
        return {"status": "failed", "kind": exc.kind,
                "error": exc.message, "date": None, "state": state}
    except Exception as exc:   # noqa: BLE001
        state = _adapter_error_state("api_error", str(exc))
        log.warning("AI Hot 官方接口异常：%s", exc)
        return {"status": "failed", "kind": "api_error", "error": str(exc),
                "date": None, "state": state}

    day = parsed["date"]
    guarded = _guard_existing("aihot", day, parsed["item_count"])
    if guarded:
        checked_at = store.now_iso()
        state = store.update_state("aihot_adapter", {
            "status": "ok",
            "error": None,
            "date": day,
            "generated_at": parsed["generated_at"],
            "checked_at": checked_at,
            "last_ok_at": checked_at,
            "attribution": parsed.get("attribution"),
            "item_count": parsed["item_count"],
            "guarded": guarded,
            "schema_version": data.get("schemaVersion") if isinstance(data, dict) else None,
        })
        log.info("AI Hot %s 已存在更完整旧稿（%s），保护不覆盖", day, guarded)
        return {"status": "ok", "action": "protected", "guarded": guarded,
                "date": day, "items": parsed["item_count"], "state": state,
                "gap_fill": {"requested": [], "written": [], "skipped": [],
                             "failed": []}}

    latest_before = store.latest_digest_date("aihot")
    try:
        written = _write_aihot_day(day, parsed, matcher,
                                   upstream_status="api_ok", state_update=True)
    except Exception as exc:   # noqa: BLE001
        state = _adapter_error_state("write_error", str(exc))
        log.warning("AI Hot 入库失败：%s", exc)
        return {"status": "failed", "kind": "write_error", "error": str(exc),
                "date": day, "state": state}

    gap_fill = {"requested": [], "written": [], "skipped": [], "failed": []}
    if fill_missing:
        try:
            gap_fill = _fill_missing_days(parsed, matcher, fetch_day,
                                          latest_before)
        except Exception as exc:   # noqa: BLE001
            log.warning("AI Hot 缺日补齐异常：%s", exc)
            gap_fill = {"requested": [], "written": [], "skipped": [],
                        "failed": [{"error": str(exc)[:300]}]}

    checked_at = store.now_iso()
    state = store.update_state("aihot_adapter", {
        "status": "ok",
        "error": None,
        "date": day,
        "generated_at": parsed["generated_at"],
        "checked_at": checked_at,
        "last_ok_at": checked_at,
        "attribution": parsed.get("attribution"),
        "item_count": parsed["item_count"],
        "guarded": None,
        "schema_version": data.get("schemaVersion") if isinstance(data, dict) else None,
    })
    return {"status": "ok", "action": written["action"], "date": day,
            "generated_at": parsed["generated_at"],
            "items": parsed["item_count"], "gap_fill": gap_fill, "state": state}


def run_trendradar(matcher=None) -> dict:
    """TrendRadar newsnow 快照入库（失败保留旧数据）。"""
    return news_trendradar_api.run_snapshot(matcher=matcher)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def _stage(run_id: str, name: str) -> None:
    store.update_run_stage(run_id, name)
    if _active is not None and _active.get("run_id") == run_id:
        _active["stage"] = name


def _execute(run_id: str) -> tuple[dict, str, str | None]:
    started = datetime.now(TZ)
    summary: dict = {"started_at": started.isoformat(timespec="seconds")}
    matcher = _build_matcher()

    _stage(run_id, "aihot")
    try:
        adapter = run_adapter(matcher)
    except Exception as exc:   # noqa: BLE001
        log.exception("AI Hot 同步异常")
        adapter = {"status": "failed", "kind": "api_error", "error": str(exc),
                   "date": None}
    summary["adapter"] = {k: v for k, v in adapter.items() if k != "state"}

    _stage(run_id, "trendradar")
    try:
        trendradar = run_trendradar(matcher)
    except Exception as exc:   # noqa: BLE001
        log.exception("TrendRadar 快照同步异常")
        trendradar = {"status": "failed", "error": str(exc), "date": None}
    summary["trendradar"] = {k: v for k, v in trendradar.items() if k != "state"}

    adapter_ok = adapter.get("status") == "ok"
    tr_status = trendradar.get("status")
    tr_ok = tr_status in ("ok", "protected")
    tr_partial = tr_status == "partial"
    if not adapter_ok and not tr_ok and not tr_partial:
        status = "failed"
    elif not adapter_ok or not tr_ok or tr_partial:
        status = "degraded"
    else:
        status = "succeeded"

    error_parts: list[str] = []
    if not adapter_ok:
        error_parts.append("AI Hot：" + (
            f"{adapter.get('kind') or adapter.get('status')} "
            f"{adapter.get('error') or ''}".strip()))
    if not tr_ok and not tr_partial:
        error_parts.append("TrendRadar：" + (
            f"{tr_status} {trendradar.get('error') or ''}".strip()))
    elif tr_partial:
        names = "、".join(
            f.get("name") or f.get("id") or "?"
            for f in trendradar.get("failed_platforms") or [])
        error_parts.append(f"TrendRadar 缺平台：{names or '部分平台'}")
    gaps = (adapter.get("gap_fill") or {}).get("failed") or []
    if gaps:
        error_parts.append(f"AI Hot 缺日补齐失败 {len(gaps)} 天")
        if status == "succeeded":
            status = "degraded"
    error = "；".join(error_parts)[:2000] or None

    finished = datetime.now(TZ)
    summary["finished_at"] = finished.isoformat(timespec="seconds")
    summary["duration_s"] = round((finished - started).total_seconds(), 1)
    return summary, status, error


def run_now(trigger: str = "manual") -> dict:
    """同步一次；并发时抛 RunInProgress。始终写运行台账，异常不吞掉错误。"""
    global _active
    if not _LOCK.acquire(blocking=False):
        raise RunInProgress("资讯同步已在运行")
    run_id: str | None = None
    try:
        run_id = store.start_run(trigger)
        _active = {"run_id": run_id, "trigger": trigger,
                   "stage": "start", "started_at": store.now_iso()}
        summary, status, error = _execute(run_id)
        store.finish_run(run_id, status, "done", error, summary)
        log.info("资讯同步完成：%s trigger=%s status=%s duration=%ss",
                 run_id, trigger, status, summary.get("duration_s"))
        return {"run_id": run_id, "trigger": trigger, "status": status,
                "error": error, "summary": summary}
    except Exception as exc:
        log.exception("资讯同步失败：%s", exc)
        if run_id:
            try:
                store.finish_run(run_id, "failed", "error", str(exc)[:2000],
                                 {"error": str(exc)})
            except Exception:
                log.exception("写资讯同步失败台账失败")
        return {"run_id": run_id, "trigger": trigger, "status": "failed",
                "error": str(exc), "summary": {}}
    finally:
        _active = None
        _LOCK.release()


def start_background_sync(trigger: str = "manual") -> None:
    def _target():
        try:
            run_now(trigger)
        except RunInProgress as exc:
            log.info("资讯同步已有运行中，跳过本次 %s：%s", trigger, exc)
        except Exception:
            log.exception("后台资讯同步异常")
    threading.Thread(target=_target, name="news-sync", daemon=True).start()


def is_running() -> bool:
    return _LOCK.locked()


def active_run() -> dict | None:
    return dict(_active) if _active else None


def status_payload() -> dict:
    runs = store.list_runs(10)
    state = store.load_state()
    return {
        "running": is_running(),
        "active": active_run(),
        "last_run": runs[0] if runs else None,
        "last_success_at": store.last_usable_finished_at(),
        "runs": runs,
        "ai_hot": state.get("aihot_adapter"),
        "trendradar": state.get("trendradar_snapshot"),
    }
