# -*- coding: utf-8 -*-
"""资讯历史回补（真实数据操作，幂等）：AI-HOT 按日 API / TrendRadar 历史 rawdb。

注意：本脚本是**历史修复工具**，不属于日常运行链路；2026-12-11 起常规同步
不再下载仓库 zip、不再请求 rawdb/代理，TrendRadar 日常数据由 newsnow 快照提供。

用法（在 ValuationOS 目录下）：
    # 先 dry-run 看逐日计划（不写库/不写文件、不记运行台账）
    backend\\.venv\\Scripts\\python.exe scripts\\news_backfill.py --source aihot \\
        --from 2026-11-01 --to 2026-12-09 --dry-run
    # 真实回补
    backend\\.venv\\Scripts\\python.exe scripts\\news_backfill.py --source aihot \\
        --from 2026-11-01 --to 2026-12-09 --apply
    backend\\.venv\\Scripts\\python.exe scripts\\news_backfill.py --source trendradar \\
        --from 2026-08-28 --to 2026-12-10 --apply

约定：
- 限速 0.8s/日（--delay 可调，最低 0.3s），失败指数退避重试；逐日记录 404/失败并继续；
- 幂等：唯一 (source,date)、body_hash 一致即 skipped，items 整日重建；
- AI-HOT：复用 news_aihot 适配器/normalizer，写 adapter/aihot/<date>.md；
  **不更新 state.aihot_adapter 的“最新日”状态**（旧日期不得污染最新状态）；
- TrendRadar：只有本地无官方 digest 时才尝试 rawdb；已存在的官方日报绝不覆盖。
  生成“原始热榜补录”digest（upstream_status=rawdb_backfill，醒目标注），
  官方日报后到由常规同步按 body_hash 覆盖；rawdb 404/解析风险大则如实记录缺失；
- 运行台账 trigger=backfill，与常规 sync_runs 分离：不计 runs_today / 重试判定 /
  last_usable_finished_at / 最近运行列表。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date as date_cls, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import BACKEND_DIR  # noqa: E402
from app.services import news_aihot, news_parse  # noqa: E402
from app.services import news_store as store  # noqa: E402
from app.services import news_sync  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
TR_RAWDB_TMPL = ("https://raw.githubusercontent.com/VerticalFall/TrendRadar/"
                 "master/output/news/{day}.db")
USER_AGENT = "ValuationOS/0.6 (personal local backfill)"
MAX_RAWDB_BYTES = 64 * 1024 * 1024
DEFAULT_DELAY = 0.8
MAX_RANGE_DAYS = 366
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class UpstreamMissing(Exception):
    """上游明确 404（该日无数据），不重试。"""


class RawdbError(Exception):
    """rawdb schema 不可靠/解析失败，如实跳过，不造数据。"""


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def parse_range(from_str: str, to_str: str) -> list[str]:
    if not _DATE_RE.match(from_str or "") or not _DATE_RE.match(to_str or ""):
        raise ValueError("--from/--to 需为 YYYY-MM-DD")
    try:
        start = date_cls.fromisoformat(from_str)
        end = date_cls.fromisoformat(to_str)
    except ValueError as exc:
        raise ValueError(f"日期非法：{exc}") from None
    if start > end:
        raise ValueError("--from 不能晚于 --to")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"回补范围不能超过 {MAX_RANGE_DAYS} 天")
    return [(start + timedelta(days=i)).isoformat()
            for i in range((end - start).days + 1)]


def _rel_path(path: Path) -> str:
    try:
        return str(path.relative_to(BACKEND_DIR))
    except ValueError:
        return str(path)


def _write_md(kind: str, day: str, text: str) -> Path:
    """写快照：AI-HOT → adapter/aihot；TrendRadar 补录 → vault/trendradar。"""
    base = store.ADAPTER_DIR / "aihot" if kind == "aihot" else (
        store.VAULT_DIR / "trendradar")
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{day}.md"
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return path


def _http_get(url: str, timeout: float = 60.0) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "*/*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RAWDB_BYTES + 1)
    if len(raw) > MAX_RAWDB_BYTES:
        raise RawdbError("rawdb 超过大小上限")
    return raw


def _retry(fn, *, attempts: int = 3, base_delay: float = 2.0):
    """网络失败指数退避；404 直接抛 UpstreamMissing；schema 错误不重试。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except (UpstreamMissing, RawdbError, ValueError):
            raise
        except news_aihot.AihotError as exc:
            if exc.status == 404:
                raise UpstreamMissing(f"HTTP 404：{exc.message}") from exc
            last = exc
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise UpstreamMissing("HTTP 404") from exc
            if exc.code < 500:
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last = exc
        if i < attempts - 1:
            time.sleep(base_delay * (2 ** i))
    raise last if last else RuntimeError("重试失败")


# ---------------------------------------------------------------------------
# AI-HOT 逐日
# ---------------------------------------------------------------------------
def backfill_aihot_day(day: str, *, apply: bool, fetch_day=None,
                       matcher=None) -> dict:
    fetch_day = fetch_day or news_aihot.fetch_date
    existing = store.digest_meta("aihot", day)
    if existing and existing.get("parse_status") == "ok":
        # 历史/既有旧稿不重写（含少条目保护）；补录只针对缺失日
        return {"date": day, "action": "skipped",
                "item_count": int(existing.get("item_count") or 0),
                "protected": True}
    data = _retry(lambda: fetch_day(day))
    parsed = news_aihot.parse_payload(data)
    if parsed["date"] != day:
        return {"date": day, "action": "failed",
                "error": f"API 返回日期 {parsed['date']} 与请求 {day} 不一致"}
    if not apply:
        return {"date": day, "action": "would_apply",
                "item_count": parsed["item_count"]}
    items = []
    for it in parsed["items"]:
        it = dict(it)
        text = f"{it['title']}\n{it.get('summary') or ''}"
        it["company_matches"] = matcher.match(text) if matcher is not None else []
        items.append(it)
    path = _write_md("aihot", day, parsed["markdown"])
    result = store.upsert_digest(
        "aihot", day, title=parsed["title"], body_md=parsed["markdown"],
        file_path=_rel_path(path), remote_path=None,
        item_count=parsed["item_count"], parse_status="ok",
        upstream_status="api_backfill", is_adapter=True, items=items,
    )
    return {"date": day, "action": result["action"],
            "item_count": parsed["item_count"]}
    # 注意：不调用 store.update_state("aihot_adapter", ...)，旧日期不得覆盖最新状态。


# ---------------------------------------------------------------------------
# TrendRadar rawdb 解析
# ---------------------------------------------------------------------------
def _ident(name: str) -> str:
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name or ""):
        raise RawdbError(f"非法列名：{name!r}")
    return name


def parse_tr_rawdb(raw: bytes, day: str) -> dict:
    """解析上游原始榜单 SQLite；schema 不可靠时抛 RawdbError（不造数据）。"""
    if not raw.startswith(b"SQLite format 3\x00"):
        raise RawdbError("不是 SQLite 文件（缺少 SQLite 头）")
    fd, tmp_name = tempfile.mkstemp(prefix=".tr-rawdb-", suffix=".db")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:   # mkstemp 返回的文件描述符
            f.write(raw)
        conn = sqlite3.connect(str(tmp))
        conn.row_factory = sqlite3.Row
        try:
            tables = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "news_items" not in tables:
                raise RawdbError(
                    f"rawdb 无 news_items 表（tables={sorted(tables)}），跳过不造数据")
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(news_items)")}
            if "title" not in cols:
                raise RawdbError("news_items 缺少 title 列")
            platform_expr = "NULL"
            join_sql = ""
            if "platforms" in tables and "platform_id" in cols:
                join_sql = "LEFT JOIN platforms p ON p.id = n.platform_id"
                platform_expr = "p.name"
            elif "platform" in cols:
                platform_expr = "n.platform"
            rank_expr = "n.rank" if "rank" in cols else "NULL"
            url_expr = "n.url" if "url" in cols else "NULL"
            time_col = None
            for cand in ("last_crawl_time", "first_crawl_time", "crawl_time"):
                if cand in cols:
                    time_col = cand
                    break
            time_expr = f"n.{_ident(time_col)}" if time_col else "NULL"
            crawl = None
            if "crawl_records" in tables:
                ccols = {r["name"] for r in conn.execute(
                    "PRAGMA table_info(crawl_records)")}
                if {"crawl_time", "total_items"} <= ccols:
                    crawl = conn.execute(
                        "SELECT crawl_time, total_items FROM crawl_records "
                        "ORDER BY id DESC LIMIT 1").fetchone()
            rows = conn.execute(
                f"SELECT n.title AS title, {platform_expr} AS platform, "
                f"{rank_expr} AS rank, {url_expr} AS url, {time_expr} AS ts "
                f"FROM news_items n {join_sql} "
                f"ORDER BY (n.rank IS NULL), n.rank, n.id").fetchall()
        finally:
            conn.close()
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass

    items: list[dict] = []
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        title = (r["title"] or "").strip()
        if not title:
            continue
        platform = (r["platform"] or "").strip() or "未分类"
        rank = r["rank"] if isinstance(r["rank"], int) else None
        url = news_parse.safe_url(r["url"])
        ts = (str(r["ts"]).strip() if r["ts"] is not None else None) or None
        item = {"section": platform, "title": title, "summary": None,
                "url": url, "platform": platform, "rank": rank,
                "published_time": ts}
        items.append(item)
        grouped.setdefault(platform, []).append(item)
    if not items:
        raise RawdbError("rawdb 无可用条目（news_items 为空或无 title）")

    crawl_time = str(crawl["crawl_time"]) if crawl else "未知"
    total = int(crawl["total_items"]) if crawl and crawl["total_items"] else len(items)
    md: list[str] = [
        f"# TrendRadar 原始热榜补录 · {day}",
        "",
        "> ⚠️ **原始热榜补录（rawdb_backfill）**：来自上游原始榜单 SQLite，"
        "不含官方 AI 分析与 RSS；官方日报到达后会由常规同步自动覆盖。",
        f"> 来源：TrendRadar 历史 rawdb（上游历史补录 `output/news/{day}.db`）· "
        f"抓取批次 {crawl_time} · {total} 条 · 本地回补于 {now_iso()}",
        "",
        "## 🔥 热点话题 · 原始榜单补录",
        "",
    ]
    n = 0
    for platform, entries in grouped.items():
        md.append(f"### {platform}")
        md.append("")
        for it in entries:
            n += 1
            meta_parts = [platform]
            if it["rank"] is not None:
                meta_parts.append(f"#{it['rank']}")
            if it["published_time"]:
                meta_parts.append(it["published_time"])
            meta = " · ".join(meta_parts)
            if it["url"]:
                md.append(f"{n}. [{it['title']}]({it['url']})  `{meta}`")
            else:
                md.append(f"{n}. {it['title']}  `{meta}`")
        md.append("")
    md.append("---")
    md.append("*本文件由回补脚本按上游 rawdb 生成，仅个人本地阅读；原文版权归原作者。*")
    return {
        "title": f"TrendRadar 原始热榜补录 · {day}",
        "markdown": "\n".join(md).strip() + "\n",
        "items": items,
        "crawl_time": crawl_time,
        "total": total,
    }


def _trendradar_official_present(day: str) -> bool:
    try:
        with store.db.connect() as conn:
            row = conn.execute(
                "SELECT upstream_status FROM news_digests "
                "WHERE source='trendradar' AND date=?", (day,)).fetchone()
    except Exception:
        return False
    if row is None:
        return False
    return (row["upstream_status"] or "") != "rawdb_backfill"


def backfill_trendradar_day(day: str, *, apply: bool, fetch_raw=None,
                            matcher=None) -> dict:
    if _trendradar_official_present(day):
        return {"date": day, "action": "official_present"}
    fetch_raw = fetch_raw or (lambda d: _http_get(TR_RAWDB_TMPL.format(day=d)))
    raw = _retry(lambda: fetch_raw(day))
    parsed = parse_tr_rawdb(raw, day)
    if not apply:
        return {"date": day, "action": "would_apply",
                "item_count": len(parsed["items"]),
                "total": parsed["total"], "crawl_time": parsed["crawl_time"]}
    items = []
    for it in parsed["items"]:
        it = dict(it)
        text = f"{it['title']}\n{it.get('summary') or ''}"
        it["company_matches"] = matcher.match(text) if matcher is not None else []
        items.append(it)
    path = _write_md("trendradar", day, parsed["markdown"])
    result = store.upsert_digest(
        "trendradar", day, title=parsed["title"], body_md=parsed["markdown"],
        file_path=_rel_path(path), remote_path=None,
        item_count=len(parsed["items"]), parse_status="ok",
        upstream_status="rawdb_backfill", is_adapter=False, items=items,
    )
    return {"date": day, "action": result["action"],
            "item_count": len(parsed["items"]),
            "total": parsed["total"], "crawl_time": parsed["crawl_time"]}


# ---------------------------------------------------------------------------
# 回补主流程（运行台账 trigger=backfill，独立于常规 sync_runs）
# ---------------------------------------------------------------------------
def backfill_run(source: str, days: list[str], *, apply: bool,
                 delay: float = DEFAULT_DELAY, fetch_aihot=None,
                 fetch_raw=None, matcher=None) -> dict:
    if source not in ("aihot", "trendradar"):
        raise ValueError("source 仅支持 aihot / trendradar")
    delay = max(0.3, float(delay))
    matcher = matcher if matcher is not None else (
        news_sync._build_matcher() if apply else None)
    run_id = store.start_run("backfill") if apply else None
    results: list[dict] = []
    try:
        for i, day in enumerate(days):
            try:
                if source == "aihot":
                    result = backfill_aihot_day(
                        day, apply=apply, fetch_day=fetch_aihot, matcher=matcher)
                else:
                    result = backfill_trendradar_day(
                        day, apply=apply, fetch_raw=fetch_raw, matcher=matcher)
            except UpstreamMissing as exc:
                result = {"date": day, "action": "missing_upstream",
                          "error": str(exc)[:300]}
            except RawdbError as exc:
                result = {"date": day, "action": "skipped_schema",
                          "error": str(exc)[:300]}
            except Exception as exc:   # noqa: BLE001 - 逐日记录并继续
                result = {"date": day, "action": "failed",
                          "error": f"{type(exc).__name__}: {exc}"[:500]}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if i < len(days) - 1:
                time.sleep(delay)

        def _count(action: str) -> int:
            return sum(1 for r in results if r.get("action") == action)

        counts = {
            "inserted": _count("inserted"),
            "updated": _count("updated"),
            "skipped": _count("skipped"),
            "would_apply": _count("would_apply"),
            "official_present": _count("official_present"),
            "missing_upstream": _count("missing_upstream"),
            "skipped_schema": _count("skipped_schema"),
            "failed": _count("failed"),
        }
        if not apply:
            status = "dry-run"
            error = None
        else:
            okish = counts["inserted"] + counts["updated"] + counts["skipped"]
            if counts["failed"] and not okish:
                status = "failed"
            elif counts["failed"] or counts["missing_upstream"] or counts["skipped_schema"]:
                status = "degraded"
            else:
                status = "succeeded"
            error_parts = []
            if counts["missing_upstream"]:
                error_parts.append(
                    f"{counts['missing_upstream']} 天上游无数据（404）")
            if counts["skipped_schema"]:
                error_parts.append(f"{counts['skipped_schema']} 天 rawdb schema 跳过")
            if counts["failed"]:
                error_parts.append(f"{counts['failed']} 天失败")
            error = "；".join(error_parts) or None
        summary = {
            "source": source,
            "from": days[0] if days else None,
            "to": days[-1] if days else None,
            "dates": len(days),
            "mode": "apply" if apply else "dry-run",
            "counts": counts,
            "results": results,
            "finished_at": now_iso(),
        }
        if apply and run_id:
            store.finish_run(run_id, status, "done", error, summary)
        return {"run_id": run_id, "status": status, "error": error,
                "summary": summary}
    except BaseException as exc:
        if apply and run_id:
            try:
                store.finish_run(run_id, "failed", "error",
                                 f"{type(exc).__name__}: {exc}"[:2000],
                                 {"source": source, "results": results})
            except Exception:
                pass
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="资讯历史回补（AI-HOT / TrendRadar rawdb）")
    parser.add_argument("--source", required=True, choices=["aihot", "trendradar"])
    parser.add_argument("--from", dest="from_date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--to", dest="to_date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true", help="只探测，不写库/文件/台账")
    parser.add_argument("--apply", action="store_true", help="真实写入（幂等）")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY,
                        help=f"每日间隔秒数（默认 {DEFAULT_DELAY}，最低 0.3）")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        print("--dry-run 与 --apply 不能同时使用", file=sys.stderr)
        return 2
    try:
        days = parse_range(args.from_date, args.to_date)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    apply = bool(args.apply)
    print(json.dumps({
        "mode": "apply" if apply else "dry-run",
        "source": args.source, "from": days[0], "to": days[-1],
        "dates": len(days), "delay": args.delay,
    }, ensure_ascii=False), flush=True)
    try:
        out = backfill_run(args.source, days, apply=apply, delay=args.delay)
    except Exception as exc:   # noqa: BLE001
        print(f"[failed] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    summary = out["summary"]
    print(json.dumps({
        "status": out["status"],
        "run_id": out["run_id"],
        "error": out["error"],
        "counts": summary["counts"],
        "dates": summary["dates"],
        "source": summary["source"],
        "from": summary["from"],
        "to": summary["to"],
    }, ensure_ascii=False, indent=2))
    if out["status"] in ("failed",):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
