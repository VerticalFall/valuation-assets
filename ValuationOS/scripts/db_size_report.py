# -*- coding: utf-8 -*-
"""数据库只读大小报告（PM 条目 8；只读，不写库）。

用法（在 ValuationOS 目录下）：
    backend\\.venv\\Scripts\\python.exe scripts\\db_size_report.py
    backend\\.venv\\Scripts\\python.exe scripts\\db_size_report.py --db backend\\data\\valuationos.db
    backend\\.venv\\Scripts\\python.exe scripts\\db_size_report.py --json
    backend\\.venv\\Scripts\\python.exe scripts\\db_size_report.py --top 15 --runs 7

说明：
- 以 SQLite URI `mode=ro` + `PRAGMA query_only=ON` 只读打开，不执行任何写操作
  （不建表、不改 PRAGMA、不做 checkpoint/optimize、不删除备份）；
- 输出：DB 文件大小（含 -wal/-shm）、journal_mode / page_size / page_count / FTS5，
  表数量与各表行数、dbstat 空间 Top、新闻覆盖摘要、LIKE 查询耗时、FTS5 阈值提示、
  年增粗估、备份文件概况；
- 决策落档见 README「数据增长与保持 SQLite 决策（2026-12-23）」。
- 退出码：0 成功；2 参数/文件错误。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "backend" / "data" / "valuationos.db"

# FTS5 触发阈值（与 README 决策一致）：条目数超过该值，或 LIKE 查询 p95（本次以 max 近似）超过该毫秒数。
FTS5_ROW_THRESHOLD = 50_000
LIKE_MS_THRESHOLD = 100.0
DEFAULT_TERMS = ("英伟达", "Anthropic", "美联储")
DEFAULT_RUNS = 5
DEFAULT_TOP = 12

CORE_SOURCES = ("aihot", "trendradar")


def _mib(n: float) -> str:
    return f"{n / (1024 * 1024):.2f} MiB"


def _kib(n: float) -> str:
    return f"{n / 1024:.1f} KiB"


def _qi(name: str) -> str:
    """SQLite 标识符转义（表名来自 sqlite_master，非用户输入）。"""
    return '"' + str(name).replace('"', '""') + '"'


def open_readonly(path: Path) -> sqlite3.Connection:
    """只读打开（mode=ro）；不创建、不写入数据库文件。"""
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _tables(conn: sqlite3.Connection) -> list[str]:
    return [
        str(r["name"])
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _scalar(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    row = conn.execute(sql, args).fetchone()
    return int(row[0] or 0) if row is not None and row[0] is not None else 0


def _like_bench(conn: sqlite3.Connection, terms, runs: int) -> list[dict]:
    """news_items 上模拟 feed 的 LIKE 全表扫描（title/summary），返回 min/median/max 毫秒。"""
    out: list[dict] = []
    if not _has_table(conn, "news_items"):
        return out
    sql = "SELECT COUNT(*) FROM news_items WHERE title LIKE ? OR summary LIKE ?"
    for term in terms:
        pat = f"%{term}%"
        hits = _scalar(conn, sql, (pat, pat))  # 预热 1 次
        times: list[float] = []
        for _ in range(max(1, runs)):
            t0 = time.perf_counter()
            conn.execute(sql, (pat, pat)).fetchone()
            times.append((time.perf_counter() - t0) * 1000.0)
        ordered = sorted(times)
        out.append(
            {
                "term": term,
                "hits": hits,
                "runs": len(times),
                "min_ms": round(ordered[0], 2),
                "median_ms": round(statistics.median(times), 2),
                "max_ms": round(ordered[-1], 2),
            }
        )
    return out


def _fts5_available(conn: sqlite3.Connection) -> bool:
    try:
        return bool(conn.execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0])
    except sqlite3.DatabaseError:
        try:
            opts = [str(r[0]) for r in conn.execute("PRAGMA compile_options").fetchall()]
            return any("FTS5" in o.upper() for o in opts)
        except sqlite3.DatabaseError:
            return False


def _backups(db_path: Path) -> dict:
    """同目录下的备份文件概况（只 stat；不删除）。"""
    main: list[dict] = []
    sidecar_bytes = 0
    try:
        for p in sorted(db_path.parent.glob(db_path.name + "*")):
            if p.name == db_path.name:
                continue
            if not p.is_file():
                continue
            if p.name.endswith(("-wal", "-shm")):
                sidecar_bytes += p.stat().st_size
                continue
            main.append({"name": p.name, "size_bytes": p.stat().st_size})
    except OSError:
        pass
    return {
        "count": len(main),
        "total_bytes": sum(b["size_bytes"] for b in main) + sidecar_bytes,
        "main_files": main,
    }


def collect(db_path: Path, top_n: int = DEFAULT_TOP, terms=DEFAULT_TERMS, runs: int = DEFAULT_RUNS) -> dict:
    stat = db_path.stat()
    report: dict = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "db": {
            "path": str(db_path.resolve()),
            "size_bytes": stat.st_size,
            "size_mib": round(stat.st_size / (1024 * 1024), 2),
        },
        "sidecars": {
            "wal_bytes": (Path(str(db_path) + "-wal").stat().st_size
                          if Path(str(db_path) + "-wal").is_file() else 0),
            "shm_bytes": (Path(str(db_path) + "-shm").stat().st_size
                          if Path(str(db_path) + "-shm").is_file() else 0),
        },
    }

    conn = open_readonly(db_path)
    try:
        report["sqlite"] = {
            "version": str(conn.execute("SELECT sqlite_version()").fetchone()[0]),
            "journal_mode": str(conn.execute("PRAGMA journal_mode").fetchone()[0]),
            "page_size": _scalar(conn, "PRAGMA page_size"),
            "page_count": _scalar(conn, "PRAGMA page_count"),
            "freelist_count": _scalar(conn, "PRAGMA freelist_count"),
            "fts5_available": _fts5_available(conn),
        }

        tables = _tables(conn)
        rows = []
        for t in tables:
            try:
                n = _scalar(conn, f"SELECT COUNT(*) FROM {_qi(t)}")
            except sqlite3.DatabaseError:
                n = -1
            rows.append({"table": t, "rows": n})
        rows.sort(key=lambda r: (-r["rows"], r["table"]))
        report["tables"] = {"count": len(tables), "rows": rows}

        # dbstat：各表/索引占用（SQLite 含 dbstat 时可查；不可用则跳过）。
        dbstat: dict = {"available": False, "top": [], "news_related_bytes": 0}
        try:
            top_rows = conn.execute(
                "SELECT name, SUM(pgsize) AS bytes, COUNT(*) AS pages FROM dbstat "
                "GROUP BY name ORDER BY bytes DESC LIMIT ?",
                (int(top_n),),
            ).fetchall()
            dbstat["available"] = True
            dbstat["top"] = [
                {
                    "name": str(r["name"]),
                    "bytes": int(r["bytes"] or 0),
                    "mib": round(float(r["bytes"] or 0) / (1024 * 1024), 2),
                    "pages": int(r["pages"] or 0),
                }
                for r in top_rows
            ]
            dbstat["news_related_bytes"] = _scalar(
                conn,
                "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name IN ('news_digests','news_items') "
                "OR name LIKE 'idx_news_items%' OR name LIKE 'idx_news_digests%' "
                "OR name LIKE 'sqlite_autoindex_news_items%' OR name LIKE 'sqlite_autoindex_news_digests%'",
            )
        except sqlite3.DatabaseError:
            pass
        report["dbstat"] = dbstat

        # 新闻覆盖摘要（表可能不存在于新库）。
        news: dict = {
            "digests_by_source": [],
            "items_by_source": [],
            "core_items": 0,
            "archive_items": 0,
            "summaries": None,
            "summary_runs": None,
            "timeline_entities": None,
            "timeline_events": None,
        }
        if _has_table(conn, "news_digests"):
            news["digests_by_source"] = [
                {
                    "source": str(r["source"]),
                    "days": int(r["days"] or 0),
                    "first_date": r["first_date"],
                    "last_date": r["last_date"],
                    "item_count": int(r["item_count"] or 0),
                    "body_bytes": int(r["body_bytes"] or 0),
                }
                for r in conn.execute(
                    "SELECT source, COUNT(*) AS days, MIN(date) AS first_date, MAX(date) AS last_date, "
                    "COALESCE(SUM(item_count), 0) AS item_count, "
                    "COALESCE(SUM(LENGTH(CAST(body_md AS BLOB))), 0) AS body_bytes "
                    "FROM news_digests GROUP BY source ORDER BY source"
                ).fetchall()
            ]
        if _has_table(conn, "news_items"):
            news["items_by_source"] = [
                {"source": str(r["source"]), "items": int(r["items"] or 0)}
                for r in conn.execute(
                    "SELECT source, COUNT(*) AS items FROM news_items GROUP BY source ORDER BY items DESC"
                ).fetchall()
            ]
            by_src = {x["source"]: x["items"] for x in news["items_by_source"]}
            news["core_items"] = sum(by_src.get(s, 0) for s in CORE_SOURCES)
            news["archive_items"] = by_src.get("daily_picks", 0)
        if _has_table(conn, "news_summaries"):
            news["summaries"] = _scalar(conn, "SELECT COUNT(*) FROM news_summaries")
        if _has_table(conn, "news_summary_runs"):
            news["summary_runs"] = _scalar(conn, "SELECT COUNT(*) FROM news_summary_runs")
        if _has_table(conn, "news_timeline_entities"):
            news["timeline_entities"] = _scalar(conn, "SELECT COUNT(*) FROM news_timeline_entities")
        if _has_table(conn, "news_timeline_events"):
            news["timeline_events"] = _scalar(conn, "SELECT COUNT(*) FROM news_timeline_events")
        report["news"] = news

        # LIKE 基准。
        bench = _like_bench(conn, terms, runs)
        report["like_bench"] = bench

        # FTS5 阈值判定。
        news_items_rows = _scalar(conn, "SELECT COUNT(*) FROM news_items") if _has_table(conn, "news_items") else 0
        max_like_ms = max((b["max_ms"] for b in bench), default=0.0)
        fts_tables = []
        try:
            fts_tables = [
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND "
                    "(name LIKE '%_fts%' OR UPPER(COALESCE(sql,'')) LIKE '%USING FTS5%')"
                ).fetchall()
            ]
        except sqlite3.DatabaseError:
            pass
        row_triggered = news_items_rows > FTS5_ROW_THRESHOLD
        ms_triggered = max_like_ms > LIKE_MS_THRESHOLD
        triggered = row_triggered or ms_triggered
        report["fts5"] = {
            "available": report["sqlite"]["fts5_available"],
            "existing_tables": fts_tables,
            "news_items_rows": news_items_rows,
            "row_threshold": FTS5_ROW_THRESHOLD,
            "max_like_ms": round(max_like_ms, 2),
            "like_threshold_ms": LIKE_MS_THRESHOLD,
            "triggered": triggered,
            "advice": (
                "已触发 FTS5 阈值：建议新增 news_items FTS5 虚拟表（保留 LIKE 回退），仍不必迁移 DuckDB/Postgres。"
                if triggered
                else "未触发：保持 SQLite (WAL) + LIKE 全表扫描；达到阈值再新增 FTS5 虚拟表，不迁移 DuckDB/Postgres。"
            ),
        }

        # 年增粗估：优先用近期双源满量日均；否则回退全期平均。
        growth: dict = {
            "core_span_days": _scalar(
                conn,
                "SELECT COUNT(DISTINCT date) FROM news_digests WHERE source IN ('aihot','trendradar')",
            ) if _has_table(conn, "news_digests") else 0,
            "recent_days": 0,
            "recent_avg_items_per_day": None,
            "recent_avg_body_kib_per_day": None,
            "recent_est_kib_per_day": None,
            "recent_est_mib_per_year": None,
            "avg_est_kib_per_day": None,
            "avg_est_mib_per_year": None,
        }
        items_bytes = 0
        if _has_table(conn, "news_items"):
            n_items = _scalar(conn, "SELECT COUNT(*) FROM news_items")
            if n_items > 0:
                try:
                    items_bytes = _scalar(
                        conn,
                        "SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name IN "
                        "('news_items','sqlite_autoindex_news_items_1','idx_news_items_source_date','idx_news_items_date')",
                    )
                except sqlite3.DatabaseError:
                    items_bytes = 0
        bytes_per_item = (items_bytes / max(1, _scalar(conn, "SELECT COUNT(*) FROM news_items"))) if items_bytes else 0.0
        if _has_table(conn, "news_digests") and growth["core_span_days"] > 0:
            span = growth["core_span_days"]
            if dbstat["news_related_bytes"] > 0:
                per_day = dbstat["news_related_bytes"] / span
                growth["avg_est_kib_per_day"] = round(per_day / 1024, 1)
                growth["avg_est_mib_per_year"] = round(per_day * 365 / (1024 * 1024), 1)
            try:
                recent = conn.execute(
                    "SELECT d.date AS date, SUM(d.item_count) AS items, "
                    "SUM(LENGTH(CAST(d.body_md AS BLOB))) AS body_bytes "
                    "FROM news_digests d WHERE d.date IN ("
                    "  SELECT date FROM news_digests WHERE source IN ('aihot','trendradar') "
                    "  GROUP BY date HAVING COUNT(DISTINCT source) = 2"
                    ") GROUP BY d.date ORDER BY d.date DESC LIMIT 7"
                ).fetchall()
            except sqlite3.DatabaseError:
                recent = []
            if recent:
                n = len(recent)
                avg_items = sum(float(r["items"] or 0) for r in recent) / n
                avg_body = sum(float(r["body_bytes"] or 0) for r in recent) / n
                per_day = avg_body + avg_items * bytes_per_item
                growth["recent_days"] = n
                growth["recent_avg_items_per_day"] = round(avg_items, 1)
                growth["recent_avg_body_kib_per_day"] = round(avg_body / 1024, 1)
                growth["recent_est_kib_per_day"] = round(per_day / 1024, 1)
                growth["recent_est_mib_per_year"] = round(per_day * 365 / (1024 * 1024), 1)
        report["growth"] = growth

        report["backups"] = _backups(db_path)
    finally:
        conn.close()
    return report


def render_text(r: dict) -> str:
    lines: list[str] = []
    add = lines.append
    db = r["db"]
    sq = r["sqlite"]
    side = r["sidecars"]
    add("=== 估值工坊数据库只读大小报告 ===")
    add(f"生成时间（本地）: {r['generated_at']}")
    add(f"DB 文件: {db['path']}")
    add(f"  主文件: {_mib(db['size_bytes'])} ({db['size_bytes']:,} 字节)")
    add(f"  WAL: {_mib(side['wal_bytes'])}   SHM: {_kib(side['shm_bytes'])}")
    add(
        f"SQLite {sq['version']} · journal_mode={sq['journal_mode']} · page_size={sq['page_size']} "
        f"· page_count={sq['page_count']} · freelist={sq['freelist_count']} · FTS5={'可用' if sq['fts5_available'] else '不可用'}"
    )
    add("")
    add(f"表数量: {r['tables']['count']}")
    add("各表行数（降序）:")
    for row in r["tables"]["rows"]:
        add(f"  {row['table']:<34} {row['rows']:>10,}")
    add("")
    ds = r["dbstat"]
    if ds["available"]:
        add(f"DB 空间 Top {len(ds['top'])}（dbstat，含索引；news 主表+索引合计 {_mib(ds['news_related_bytes'])}）:")
        for i, item in enumerate(ds["top"], 1):
            add(f"  {i:>2}. {item['name']:<34} {item['mib']:>7.2f} MiB  ({item['pages']} 页)")
    else:
        add("DB 空间 Top: dbstat 不可用（跳过）")
    add("")

    news = r["news"]
    add("新闻覆盖摘要:")
    for d in news["digests_by_source"]:
        add(
            f"  news_digests[{d['source']}]: {d['days']} 天 · {d['first_date']} -> {d['last_date']} "
            f"· {d['item_count']:,} 条 · 正文 {_mib(d['body_bytes'])}"
        )
    if news["items_by_source"]:
        parts = " / ".join(f"{x['source']} {x['items']:,}" for x in news["items_by_source"])
        add(f"  news_items: 核心 {news['core_items']:,} 条（AI Hot + TrendRadar）+ 归档 {news['archive_items']:,} 条（{parts}）")
    if news["summaries"] is not None:
        add(
            f"  news_summaries: {news['summaries']} 篇 · news_summary_runs: {news['summary_runs']} 条台账"
        )
    if news["timeline_entities"] is not None or news["timeline_events"] is not None:
        add(f"  时间线: 实体 {news['timeline_entities']} 个 · 事件 {news['timeline_events']} 条")
    add("")

    add("LIKE 查询耗时（news_items 全表扫描 title/summary；每次含预热后计时）:")
    if r["like_bench"]:
        for b in r["like_bench"]:
            add(
                f"  「{b['term']}」 命中 {b['hits']:,} · min {b['min_ms']} ms / median {b['median_ms']} ms / "
                f"max {b['max_ms']} ms（{b['runs']} 次）"
            )
    else:
        add("  news_items 表不存在或未测得耗时")
    add("")

    fts = r["fts5"]
    add("FTS5 阈值提示:")
    add(
        f"  触发阈值：news_items 行数 > {fts['row_threshold']:,} 或 LIKE p95 > {fts['like_threshold_ms']:.0f} ms"
        f"（本次以 max 近似）；当前行数 {fts['news_items_rows']:,} · LIKE max {fts['max_like_ms']} ms"
    )
    add(f"  FTS5 {'可用' if fts['available'] else '不可用'}；现有 FTS 表: {', '.join(fts['existing_tables']) or '无'}")
    add(f"  结论: {fts['advice']}")
    add("")

    g = r["growth"]
    add("增长估算（粗估；未计其他业务表增长）:")
    add(f"  核心跨度 {g['core_span_days']} 天")
    if g["avg_est_mib_per_year"] is not None:
        add(
            f"  全期平均：news 主表+索引折算约 {g['avg_est_kib_per_day']} KiB/日 -> 约 {g['avg_est_mib_per_year']} MiB/年"
        )
    if g["recent_est_mib_per_year"] is not None:
        add(
            f"  近期双源满量（近 {g['recent_days']} 个双源日）：约 {g['recent_avg_items_per_day']} 条/日、"
            f"日报正文约 {g['recent_avg_body_kib_per_day']} KiB/日 -> 约 {g['recent_est_kib_per_day']} KiB/日"
            f"（约 {g['recent_est_mib_per_year']} MiB/年，含索引）"
        )
    add("")

    bk = r["backups"]
    add(f"备份文件（同目录 {Path(db['path']).parent}）:")
    add(f"  共 {bk['count']} 份主备份，合计 {_mib(bk['total_bytes'])}（不自动删除；建议保留近期 1-2 份，旧备份手动清理）")
    for b in bk["main_files"][-8:]:
        add(f"  {b['name']}  {_mib(b['size_bytes'])}")
    if bk["count"] > 8:
        add(f"  ... 其余 {bk['count'] - 8} 份略")
    add("")
    add("说明：本脚本以 SQLite URI mode=ro + PRAGMA query_only=ON 只读打开，不写库、不删除任何文件。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    # 统一 UTF-8 输出，避免 Windows 管道/重定向按 cp936 编码导致乱码。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="数据库只读大小报告（不写库）")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="valuationos.db 路径（默认 backend/data/valuationos.db）")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP, help="dbstat 空间 Top 数量（默认 12）")
    parser.add_argument("--terms", default=",".join(DEFAULT_TERMS), help="LIKE 基准关键词（逗号分隔）")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="每个关键词计时次数（默认 5）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认文本报告）")
    args = parser.parse_args(argv)

    db_path = Path(args.db).expanduser()
    if not db_path.is_absolute():
        db_path = (Path.cwd() / db_path) if (Path.cwd() / db_path).exists() else (ROOT / db_path)
    if not db_path.is_file():
        print(f"找不到数据库文件：{db_path}", file=sys.stderr)
        return 2

    terms = tuple(t.strip() for t in str(args.terms or "").split(",") if t.strip()) or DEFAULT_TERMS
    try:
        report = collect(db_path, top_n=max(1, args.top), terms=terms, runs=max(1, args.runs))
    except sqlite3.DatabaseError as exc:
        print(f"读取数据库失败（只读）：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
