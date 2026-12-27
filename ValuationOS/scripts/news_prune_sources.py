# -*- coding: utf-8 -*-
"""删除已下线的 X-Tweets / FollowBuilders 资讯数据（先备份，再事务删除）。

前置：代码已先行精简（news_parse.SOURCE_DIRS / news_store.SOURCES 不再包含
这两个源），ensure_sources 不会重插；停服后执行以避免并发写入。

用法（在 ValuationOS 目录下）：
    backend\\.venv\\Scripts\\python.exe scripts\\news_prune_sources.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts\\news_prune_sources.py --apply

备份目录 backend/data/news/_removed_sources_20261210/：
- valuationos.db.backup-<时间戳>   SQLite `.backup`（删除前全库）
- state.json                       删除前 state 副本
- vault/xtweets/、vault/followbuilders/   删除前快照副本
- audit-<时间戳>.json              审计 JSON（行数/文件数/备份路径/保留期）
- RETENTION.txt                    备份保留 30 天说明（2026-12-10 起）

幂等：数据已清空时重复 --apply 不备份、不删除，报告 0 行。
每日精选数据保留不动（冻结导入、降为归档），仅确保其来源元数据标记为归档。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402
from app.services import news_store as store  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
SOURCES = ("xtweets", "followbuilders")
BACKUP_DIRNAME = "_removed_sources_20261210"
RETENTION_DAYS = 30


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(db.DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def collect_counts() -> dict:
    vault = store.VAULT_DIR
    vault_files = {}
    for key in SOURCES:
        d = vault / key
        vault_files[key] = len(list(d.glob("*.md"))) if d.exists() else 0
    with _db_connect() as conn:
        marks = ",".join("?" for _ in SOURCES)
        digests = conn.execute(
            f"SELECT COUNT(*) FROM news_digests WHERE source IN ({marks})",
            SOURCES).fetchone()[0]
        items = conn.execute(
            f"SELECT COUNT(*) FROM news_items WHERE source IN ({marks})",
            SOURCES).fetchone()[0]
        sources = conn.execute(
            f"SELECT COUNT(*) FROM news_sources WHERE source_key IN ({marks})",
            SOURCES).fetchone()[0]
        keep = conn.execute(
            "SELECT COUNT(*) FROM news_digests WHERE source='daily_picks'"
        ).fetchone()[0]
        keep_items = conn.execute(
            "SELECT COUNT(*) FROM news_items WHERE source='daily_picks'"
        ).fetchone()[0]
    state = store.load_state()
    repo = state.get("repo") if isinstance(state.get("repo"), dict) else {}
    files_by_source = repo.get("files_by_source") if isinstance(
        repo.get("files_by_source"), dict) else {}
    state_keys = {k: files_by_source.get(k) for k in SOURCES if k in files_by_source}
    return {
        "news_digests": int(digests or 0),
        "news_items": int(items or 0),
        "news_sources": int(sources or 0),
        "vault_files": vault_files,
        "vault_total_files": sum(vault_files.values()),
        "state_files_by_source": state_keys,
        "daily_picks_kept": {"digests": int(keep or 0), "items": int(keep_items or 0)},
    }


def _backup_db(dest: Path) -> None:
    src = sqlite3.connect(str(db.DB_PATH))
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _copy_vault_dir(src: Path, dest: Path) -> int:
    """复制 vault 目录并返回 md 数；目标已存在时加时间戳后缀避免覆盖。"""
    if not src.exists():
        return 0
    count = len(list(src.glob("*.md")))
    target = dest
    if target.exists():
        target = dest.with_name(f"{dest.name}-{datetime.now(TZ):%Y%m%d-%H%M%S}")
    shutil.copytree(src, target)
    return count


def _delete_db_rows() -> dict:
    with store.db.connect() as conn:
        marks = ",".join("?" for _ in SOURCES)
        cur_items = conn.execute(
            f"DELETE FROM news_items WHERE source IN ({marks})", SOURCES)
        cur_digests = conn.execute(
            f"DELETE FROM news_digests WHERE source IN ({marks})", SOURCES)
        cur_sources = conn.execute(
            f"DELETE FROM news_sources WHERE source_key IN ({marks})", SOURCES)
        return {
            "news_items": cur_items.rowcount or 0,
            "news_digests": cur_digests.rowcount or 0,
            "news_sources": cur_sources.rowcount or 0,
        }


def _update_state(backup_state: Path | None) -> list[str]:
    state = store.load_state()
    repo = state.get("repo") if isinstance(state.get("repo"), dict) else None
    removed_keys: list[str] = []
    if repo is not None:
        files_by_source = repo.get("files_by_source")
        if isinstance(files_by_source, dict):
            for key in SOURCES:
                if key in files_by_source:
                    files_by_source.pop(key)
                    removed_keys.append(key)
            repo["removed_sources"] = {
                "keys": list(SOURCES),
                "removed_at": now_iso(),
                "backup": str(backup_state) if backup_state else None,
            }
            store.save_state(state)
    return removed_keys


def run(dry_run: bool) -> dict:
    counts = collect_counts()
    backup_root = store.NEWS_DIR / BACKUP_DIRNAME
    summary = {
        "mode": "dry-run" if dry_run else "apply",
        "generated_at": now_iso(),
        "backup_dir": str(backup_root),
        "before": counts,
    }
    pending = (counts["news_digests"] + counts["news_items"]
               + counts["news_sources"] + counts["vault_total_files"])
    if dry_run:
        summary["status"] = "planned" if pending else "already_clean"
        summary["would_delete"] = {
            "news_digests": counts["news_digests"],
            "news_items": counts["news_items"],
            "news_sources": counts["news_sources"],
            "vault_files": counts["vault_total_files"],
        }
        return summary

    if pending == 0:
        summary["status"] = "already_clean"
        summary["deleted"] = {"news_digests": 0, "news_items": 0,
                              "news_sources": 0, "vault_files": 0}
        return summary

    # ---- 1) 备份（DB .backup + vault 两目录 + state.json） ----
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
    db_backup = backup_root / f"valuationos.db.backup-{stamp}"
    _backup_db(db_backup)

    state_backup = None
    if store.STATE_FILE.exists():
        state_backup = backup_root / f"state.json-{stamp}"
        shutil.copy2(store.STATE_FILE, state_backup)

    vault_backup_files: dict[str, int] = {}
    for key in SOURCES:
        vault_backup_files[key] = _copy_vault_dir(
            store.VAULT_DIR / key, backup_root / "vault" / key)

    # ---- 2) 事务删除 DB 行 ----
    deleted_db = _delete_db_rows()

    # ---- 3) 删除 vault 两个目录 ----
    removed_dirs: dict[str, int] = {}
    for key in SOURCES:
        d = store.VAULT_DIR / key
        if d.exists():
            removed_dirs[key] = len(list(d.glob("*.md")))
            shutil.rmtree(d)

    # ---- 4) 更新 state.files_by_source / 派生缓存 ----
    removed_state_keys = _update_state(state_backup)

    # ---- 5) 每日精选归档标记（保留数据；冻结导入；不计健康） ----
    store.ensure_sources()
    with _db_connect() as conn:
        picks = conn.execute(
            "SELECT COUNT(*) FROM news_digests WHERE source='daily_picks'"
        ).fetchone()[0]
        picks_items = conn.execute(
            "SELECT COUNT(*) FROM news_items WHERE source='daily_picks'"
        ).fetchone()[0]
        picks_src = conn.execute(
            "SELECT kind, enabled FROM news_sources WHERE source_key='daily_picks'"
        ).fetchone()

    deleted_total = {
        "news_digests": deleted_db["news_digests"],
        "news_items": deleted_db["news_items"],
        "news_sources": deleted_db["news_sources"],
        "vault_files": sum(removed_dirs.values()),
        "vault_dirs": removed_dirs,
        "state_files_by_source_keys": removed_state_keys,
    }
    audit = {
        "operation": "remove_sources",
        "status": "applied",
        "generated_at": now_iso(),
        "sources_removed": list(SOURCES),
        "code_changed_first": True,
        "backup_dir": str(backup_root),
        "backup": {
            "db": str(db_backup),
            "state": str(state_backup) if state_backup else None,
            "vault_files": vault_backup_files,
        },
        "deleted": deleted_total,
        "daily_picks": {
            "action": "kept_archive",
            "digests": int(picks or 0),
            "items": int(picks_items or 0),
            "kind": picks_src["kind"] if picks_src else None,
            "enabled": picks_src["enabled"] if picks_src else None,
            "note": "冻结导入、降为归档；不计健康/默认按日源；数据保留等待用户确认",
        },
        "retention_days": RETENTION_DAYS,
        "delete_backup_after": (datetime.now(TZ)
                                + timedelta(days=RETENTION_DAYS)).date().isoformat(),
        "rollback": "恢复 DB/vault/state 备份并回退代码（本轮未提交 git）",
    }
    audit_path = backup_root / f"audit-{stamp}.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    (backup_root / "RETENTION.txt").write_text(
        f"本目录为 X-Tweets / FollowBuilders 删除前备份，保留 {RETENTION_DAYS} 天。\n"
        f"删除时间：{audit['generated_at']}\n"
        f"最早可清理日期：{audit['delete_backup_after']}\n"
        "清理前请确认无需回退（回退=恢复备份+回退代码）。\n",
        encoding="utf-8",
    )
    summary.update({
        "status": "applied",
        "audit": str(audit_path),
        "backup": audit["backup"],
        "deleted": deleted_total,
        "daily_picks": audit["daily_picks"],
        "delete_backup_after": audit["delete_backup_after"],
    })
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="删除 X-Tweets / FollowBuilders 资讯数据（先备份）")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不备份不删除")
    parser.add_argument("--apply", action="store_true", help="备份后真实删除")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        print("--dry-run 与 --apply 不能同时使用", file=sys.stderr)
        return 2
    dry_run = not args.apply
    result = run(dry_run=dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
