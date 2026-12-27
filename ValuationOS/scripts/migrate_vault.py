# -*- coding: utf-8 -*-
"""一次性 Vault 迁移脚本：旧 4 目录 → ValuationOS\\vault（复制 + 旧目录冻结保留，绝不删除）。

用法（--apply 必须在后端停服后运行；默认 --dry-run 只预览不写任何文件）：
    backend\\.venv\\Scripts\\python.exe scripts\\migrate_vault.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts\\migrate_vault.py --apply
    backend\\.venv\\Scripts\\python.exe scripts\\migrate_vault.py --verify

规则（PM 条目 1 / 用户 D1/D2/D3/D10）：
- 只复制，不删除任何旧目录 / 旧备份 / 重复副本 / 旧文件：
    <workspace>\\06_估值系统            → vault\\research
    <workspace>\\大土豆开源最新文件       → vault\\library
    <workspace>\\jiucai-daily-workflow-v3 (1)\\jiucai-daily-workflow-v3
        （瘦身代码快照：jiucai.py/engine/baseline/assets/README.md/*.cmd/requirements.txt）
                                        → vault\\archive\\legacy\\jiucai-workflow-v3-code
        （work/ + work-cn/ 打包）         → vault\\archive\\legacy\\jiucai-workflow-v3-runs.zip
    <workspace>\\银行估值系统技能包（2026年10月15日传播版）
                                        → vault\\archive\\duplicates\\银行估值系统技能包（2026-10-15）
- 逐文件清单 / 大小 / SHA256 校验（源=目标，missing=0）；zip 校验条目数 / 总大小 / CRC。
- 迁移前备份 DB（SQLite backup API 一致性快照）与 config.json。
- config.json：vault_root → ValuationOS\\vault（临时文件 + os.replace 原子写）。
- DB（单事务）：旧绝对路径前缀替换 + reports.id 按 sha1(dir_path.lower())[:12] 重算并级联
  report_snapshots / report_invalidations / tracking_*。
- 生成 vault\\MIGRATION.md、vault\\migration-manifest.json、vault\\README.md。
- 幂等可重跑：已完成时只校验并报告，不做重复修改。
- 不提交 git；遇到 127.0.0.1:8770 仍在监听时 --apply 默认拒绝执行（需先停服）。
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # ...\ValuationOS
WORKSPACE = ROOT.parent                              # ...\valuation-assets
VAULT = ROOT / "vault"
BACKEND_DATA = ROOT / "backend" / "data"
DB_PATH = BACKEND_DATA / "valuationos.db"
CONFIG_PATH = BACKEND_DATA / "config.json"
MANIFEST_PATH = VAULT / "migration-manifest.json"
MIGRATION_MD = VAULT / "MIGRATION.md"
VAULT_README = VAULT / "README.md"

OLD_RESEARCH = WORKSPACE / "06_估值系统"
OLD_LIBRARY = WORKSPACE / "大土豆开源最新文件"
OLD_JIUCAI_PARENT = WORKSPACE / "jiucai-daily-workflow-v3 (1)"
OLD_JIUCAI = OLD_JIUCAI_PARENT / "jiucai-daily-workflow-v3"
OLD_BANK = WORKSPACE / "银行估值系统技能包（2026年10月15日传播版）"

NEW_RESEARCH = VAULT / "research"
NEW_LIBRARY = VAULT / "library"
NEW_ARCHIVE = VAULT / "archive"
NEW_JIUCAI_CODE = NEW_ARCHIVE / "legacy" / "jiucai-workflow-v3-code"
NEW_JIUCAI_ZIP = NEW_ARCHIVE / "legacy" / "jiucai-workflow-v3-runs.zip"
NEW_BANK_DUP = NEW_ARCHIVE / "duplicates" / "银行估值系统技能包（2026-10-15）"

# DB 里旧绝对路径前缀 → 新前缀（注意只替换这两个旧 vault 根，不动 ValuationOS\backend\data 路径）
PAIRS = [
    (str(OLD_RESEARCH), str(NEW_RESEARCH)),
    (str(OLD_LIBRARY), str(NEW_LIBRARY)),
]

JIUCAI_TOP_FILES = [
    "README.md", "jiucai.py", "requirements.txt",
    "Windows-Daily.cmd", "Windows-Demo.cmd", "Windows-Setup.cmd",
]
JIUCAI_TOP_DIRS = ["engine", "baseline", "assets"]
JIUCAI_RUNS_DIRS = ["work", "work-cn"]
EXCLUDE_DIRS = {"__pycache__"}
EXCLUDE_PATTERNS = ("*.pyc", "*.pyo")

COUNT_TABLES = [
    "jobs", "reports", "report_snapshots", "report_invalidations", "report_checks",
    "leek_days", "leek_runs", "national_team_runs",
    "tracking_theses", "tracking_reviews", "tracking_watches",
]

REPORT_CASCADE = [
    ("report_snapshots", "report_id"),
    ("report_invalidations", "report_id"),
    ("tracking_theses", "report_id"),
    ("tracking_reviews", "report_id"),
    ("tracking_watches", "seen_report"),
]


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha256_file(path: Path, bufsize: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(bufsize)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _human(n: int) -> str:
    x = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if x < 1024 or unit == "GB":
            return f"{x:.1f} {unit}" if unit != "B" else f"{int(x)} B"
        x /= 1024
    return f"{n} B"


def _port_open(host: str = "127.0.0.1", port: int = 8770, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _swap_prefix(value: str | None, pairs=PAIRS) -> str | None:
    """按旧→新前缀替换（大小写不敏感匹配旧前缀；保留尾部原样）。"""
    if not value or not isinstance(value, str):
        return value
    low = value.lower()
    for old, new in pairs:
        if low.startswith(old.lower()):
            tail = value[len(old):]
            if not tail or tail[0] in ("\\", "/"):
                return new + tail
    return value


def _transform_json(obj, pairs=PAIRS):
    if isinstance(obj, str):
        return _swap_prefix(obj, pairs)
    if isinstance(obj, list):
        return [_transform_json(x, pairs) for x in obj]
    if isinstance(obj, dict):
        return {k: _transform_json(v, pairs) for k, v in obj.items()}
    return obj


def _walk_tree(root: Path, *, exclude_dirs=EXCLUDE_DIRS, exclude_patterns=EXCLUDE_PATTERNS):
    """遍历目录，返回 (files[(abs, rel_posix)], dirs[rel_posix])（不跟随符号链接）。"""
    files: list[tuple[Path, str]] = []
    dirs: list[str] = []
    if not root.is_dir():
        return files, dirs
    for cur, dnames, fnames in os.walk(root, followlinks=False):
        dnames[:] = sorted(d for d in dnames if d not in exclude_dirs)
        rel_dir = Path(cur).relative_to(root)
        if str(rel_dir) != ".":
            dirs.append(rel_dir.as_posix())
        for name in sorted(fnames):
            if any(fnmatch.fnmatch(name, pat) for pat in exclude_patterns):
                continue
            p = Path(cur) / name
            if p.is_symlink():
                continue
            rel = (rel_dir / name).as_posix() if str(rel_dir) != "." else name
            files.append((p, rel))
    return files, dirs


def _tree_stats(root: Path, *, exclude_dirs=EXCLUDE_DIRS, exclude_patterns=EXCLUDE_PATTERNS) -> dict:
    files, dirs = _walk_tree(root, exclude_dirs=exclude_dirs, exclude_patterns=exclude_patterns)
    return {"files": len(files), "dirs": len(dirs), "bytes": sum(p.stat().st_size for p, _ in files)}


def _count_tree_all(root: Path) -> dict:
    """不做任何排除的全量统计（用于报告源目录真实规模）。"""
    return _tree_stats(root, exclude_dirs=set(), exclude_patterns=())


def _slim_code_inventory(src_root: Path) -> tuple[list[tuple[Path, str]], int]:
    """瘦身代码快照清单：顶层选定文件 + engine/baseline/assets（排除 __pycache__/*.pyc）。"""
    items: list[tuple[Path, str]] = []
    for name in JIUCAI_TOP_FILES:
        p = src_root / name
        if p.is_file():
            items.append((p, name))
    for dname in JIUCAI_TOP_DIRS:
        files, _ = _walk_tree(src_root / dname)
        for p, rel in files:
            items.append((p, f"{dname}/{rel}"))
    return items, sum(p.stat().st_size for p, _ in items)


def _like_patterns(pairs=PAIRS) -> list[str]:
    """LIKE 模式：普通路径前缀 + JSON 转义后的前缀（双反斜杠），避免漏掉 JSON 列。"""
    out: list[str] = []
    for old, _ in pairs:
        out.append(f"%{old}%")
        esc = old.replace("\\", "\\\\")
        if esc != old:
            out.append(f"%{esc}%")
    return out


def _like_count(conn: sqlite3.Connection, table: str, col: str, patterns: list[str]) -> int:
    where = " OR ".join([f'CAST("{col}" AS TEXT) LIKE ?' for _ in patterns])
    try:
        return conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}', patterns).fetchone()[0]
    except sqlite3.Error:
        return 0


# ---------------------------------------------------------------------------
# 复制 + 逐文件哈希校验
# ---------------------------------------------------------------------------
def copy_tree_verified(src: Path, dst: Path, *, exclude_dirs=EXCLUDE_DIRS,
                       exclude_patterns=EXCLUDE_PATTERNS, log=print) -> dict:
    """复制目录树到 dst（幂等：目标已一致则跳过），逐文件 SHA256 对比源。

    返回 {entries: {rel: {size, sha256}}, files, bytes, copied, verified_existing,
          missing, mismatch, extra}。不删除任何源文件；目标里多出的文件只统计不删。
    """
    files, dirs = _walk_tree(src, exclude_dirs=exclude_dirs, exclude_patterns=exclude_patterns)
    dst.mkdir(parents=True, exist_ok=True)
    for d in dirs:
        (dst / d).mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict] = {}
    copied = 0
    verified_existing = 0
    missing = 0
    mismatch = 0
    total_bytes = 0
    for sp, rel in files:
        dp = dst / rel
        size = sp.stat().st_size
        total_bytes += size
        src_hash = _sha256_file(sp)
        entries[rel] = {"size": size, "sha256": src_hash}
        dp.parent.mkdir(parents=True, exist_ok=True)
        if dp.is_file():
            try:
                ok = dp.stat().st_size == size and _sha256_file(dp) == src_hash
            except OSError:
                ok = False
            if ok:
                verified_existing += 1
                continue
        shutil.copy2(sp, dp)
        copied += 1
        if _sha256_file(dp) != src_hash:
            mismatch += 1
            raise RuntimeError(f"复制后哈希不一致：{rel}")
    # 统计目标中多出的文件（只统计，不删除）
    dst_files, _ = _walk_tree(dst, exclude_dirs=exclude_dirs, exclude_patterns=exclude_patterns)
    extra = sorted(rel for _, rel in dst_files if rel not in entries)
    log(f"  复制 {src} → {dst}: files={len(entries)} bytes={total_bytes} "
        f"(copied={copied}, existing_ok={verified_existing}, extra={len(extra)})")
    return {
        "source": str(src), "target": str(dst),
        "entries": entries, "files": len(entries), "bytes": total_bytes,
        "copied": copied, "verified_existing": verified_existing,
        "missing": missing, "mismatch": mismatch, "extra": extra,
    }


def copy_selected_verified(src_root: Path, dst_root: Path, top_files: list[str],
                           top_dirs: list[str], *, log=print) -> dict:
    """复制指定顶层文件 + 顶层目录（瘦身快照）；同样逐文件哈希校验。"""
    entries: dict[str, dict] = {}
    copied = 0
    existing = 0
    missing_files: list[str] = []
    for name in top_files:
        sp = src_root / name
        if not sp.is_file():
            missing_files.append(name)
            continue
        rel = name
        dp = dst_root / rel
        dp.parent.mkdir(parents=True, exist_ok=True)
        size = sp.stat().st_size
        src_hash = _sha256_file(sp)
        entries[rel] = {"size": size, "sha256": src_hash}
        if dp.is_file() and dp.stat().st_size == size and _sha256_file(dp) == src_hash:
            existing += 1
        else:
            shutil.copy2(sp, dp)
            copied += 1
            if _sha256_file(dp) != src_hash:
                raise RuntimeError(f"复制后哈希不一致：{rel}")
    for dname in top_dirs:
        sdir = src_root / dname
        if not sdir.is_dir():
            missing_files.append(dname + "/")
            continue
        files, dirs = _walk_tree(sdir)
        (dst_root / dname).mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (dst_root / dname / d).mkdir(parents=True, exist_ok=True)
        for sp, rel_in_dir in files:
            rel = f"{dname}/{rel_in_dir}"
            dp = dst_root / rel
            dp.parent.mkdir(parents=True, exist_ok=True)
            size = sp.stat().st_size
            src_hash = _sha256_file(sp)
            entries[rel] = {"size": size, "sha256": src_hash}
            if dp.is_file() and dp.stat().st_size == size and _sha256_file(dp) == src_hash:
                existing += 1
            else:
                shutil.copy2(sp, dp)
                copied += 1
                if _sha256_file(dp) != src_hash:
                    raise RuntimeError(f"复制后哈希不一致：{rel}")
    dst_files, _ = _walk_tree(dst_root)
    extra = sorted(rel for _, rel in dst_files if rel not in entries)
    log(f"  复制瘦身代码快照 {src_root} → {dst_root}: files={len(entries)} "
        f"bytes={sum(e['size'] for e in entries.values())} "
        f"(copied={copied}, existing_ok={existing}, extra={len(extra)})")
    return {
        "source": str(src_root), "target": str(dst_root),
        "entries": entries, "files": len(entries),
        "bytes": sum(e["size"] for e in entries.values()),
        "copied": copied, "verified_existing": existing,
        "missing": 0 if not missing_files else len(missing_files),
        "missing_items": missing_files, "mismatch": 0, "extra": extra,
    }


# ---------------------------------------------------------------------------
# jiucai work/work-cn → zip
# ---------------------------------------------------------------------------
def _runs_source_inventory(src_root: Path) -> tuple[list[tuple[Path, str]], int]:
    items: list[tuple[Path, str]] = []
    total = 0
    for dname in JIUCAI_RUNS_DIRS:
        base = src_root / dname
        if not base.is_dir():
            continue
        for cur, dnames, fnames in os.walk(base, followlinks=False):
            dnames.sort()
            for name in sorted(fnames):
                p = Path(cur) / name
                if p.is_symlink():
                    continue
                rel = p.relative_to(src_root).as_posix()
                items.append((p, rel))
                total += p.stat().st_size
    items.sort(key=lambda x: x[1])
    return items, total


def verify_runs_zip(zip_path: Path, expected_count: int | None = None,
                    expected_bytes: int | None = None, src_root: Path | None = None,
                    spot: int = 10, log=print) -> dict:
    """校验 zip：条目数、解压总大小、CRC（testzip）、抽样条目 sha256 与源文件一致。"""
    out = {
        "path": str(zip_path), "exists": zip_path.is_file(), "ok": False,
        "entries": None, "uncompressed_bytes": None, "zip_bytes": None,
        "sha256": None, "crc_ok": False, "spot_checked": 0, "spot_mismatch": 0,
        "error": None,
    }
    if not zip_path.is_file():
        out["error"] = "zip 不存在"
        return out
    out["zip_bytes"] = zip_path.stat().st_size
    out["sha256"] = _sha256_file(zip_path)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            out["entries"] = len(infos)
            out["uncompressed_bytes"] = sum(i.file_size for i in infos)
            bad = zf.testzip()
            out["crc_ok"] = bad is None
            if bad is not None:
                out["error"] = f"CRC 校验失败：{bad}"
            # 抽样：按条目名幂等挑选（头尾各半）对比源文件 sha256
            if src_root is not None and infos:
                names = sorted(i.filename for i in infos)
                n = len(names)
                picks = sorted(set(
                    [names[0], names[-1]] +
                    [names[(k * n) // max(spot, 1)] for k in range(1, max(spot, 1))]
                ))[: max(spot + 2, 1)]
                checked = 0
                mism = 0
                for name in picks:
                    sp = src_root / name
                    if not sp.is_file():
                        continue
                    h = hashlib.sha256()
                    with zf.open(name) as f:
                        while True:
                            b = f.read(1024 * 1024)
                            if not b:
                                break
                            h.update(b)
                    checked += 1
                    if h.hexdigest() != _sha256_file(sp):
                        mism += 1
                out["spot_checked"] = checked
                out["spot_mismatch"] = mism
    except (zipfile.BadZipFile, OSError) as exc:
        out["error"] = f"zip 读取失败：{exc}"
        return out
    ok = bool(out["crc_ok"])
    if expected_count is not None and out["entries"] != expected_count:
        ok = False
        out["error"] = f"条目数不符：zip={out['entries']} 源={expected_count}"
    if expected_bytes is not None and out["uncompressed_bytes"] != expected_bytes:
        ok = False
        out["error"] = f"解压总大小不符：zip={out['uncompressed_bytes']} 源={expected_bytes}"
    if out["spot_mismatch"]:
        ok = False
        out["error"] = f"抽样哈希不一致 {out['spot_mismatch']} 个"
    out["ok"] = ok
    log(f"  zip 校验 {zip_path.name}: entries={out['entries']} "
        f"uncompressed={out['uncompressed_bytes']} zip_bytes={out['zip_bytes']} "
        f"crc_ok={out['crc_ok']} spot={out['spot_checked']}/{out['spot_mismatch']} ok={out['ok']}")
    return out


def build_runs_zip(src_root: Path, zip_path: Path, *, log=print) -> dict:
    items, total = _runs_source_inventory(src_root)
    fingerprint = hashlib.sha256(
        "\n".join(f"{rel}:{p.stat().st_size}" for p, rel in items).encode("utf-8")
    ).hexdigest()
    if zip_path.is_file():
        cur = verify_runs_zip(zip_path, len(items), total, src_root, log=log)
        if cur["ok"]:
            cur["fingerprint"] = fingerprint
            cur["rebuilt"] = False
            return cur
        log("  已有 zip 校验未通过 → 重新生成")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = zip_path.with_name(zip_path.name + ".tmp")
    t0 = time.time()
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1,
                             allowZip64=True) as zf:
            for p, rel in items:
                zf.write(p, rel)
        os.replace(tmp, zip_path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    out = verify_runs_zip(zip_path, len(items), total, src_root, log=log)
    out["fingerprint"] = fingerprint
    out["rebuilt"] = True
    out["seconds"] = round(time.time() - t0, 1)
    log(f"  已生成 zip：{zip_path}（{out['entries']} 条目，{_human(out['zip_bytes'])}，"
        f"{out['seconds']}s）")
    return out


# ---------------------------------------------------------------------------
# 备份
# ---------------------------------------------------------------------------
def _unique_path(base: Path) -> Path:
    if not base.exists():
        return base
    i = 1
    while True:
        cand = base.with_name(f"{base.name}-{i}")
        if not cand.exists():
            return cand
        i += 1


def backup_db(stamp: str, log=print) -> dict:
    """SQLite backup API 一致性快照（含 WAL 中已提交数据；单文件自包含）。"""
    target = _unique_path(BACKEND_DATA / f"valuationos.db.bak-{stamp}")
    src = sqlite3.connect(str(DB_PATH))
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
            checks = dst.execute("PRAGMA integrity_check").fetchone()[0]
            src_counts = _table_counts(src)
            dst_counts = _table_counts(dst)
        finally:
            dst.close()
    finally:
        src.close()
    if checks != "ok":
        raise RuntimeError(f"DB 备份 integrity_check 失败：{checks}")
    if src_counts != dst_counts:
        raise RuntimeError("DB 备份与源库行数不一致")
    log(f"  DB 一致性快照：{target.name}（{_human(target.stat().st_size)}，integrity_check=ok，"
        f"行数与源库一致）")
    return {"path": str(target), "bytes": target.stat().st_size, "integrity_check": checks,
            "counts": dst_counts, "sha256": _sha256_file(target)}


def backup_config(stamp: str, log=print) -> dict:
    target = _unique_path(BACKEND_DATA / f"config.json.bak-{stamp}")
    shutil.copy2(CONFIG_PATH, target)
    log(f"  config 备份：{target.name}（{target.stat().st_size} B）")
    return {"path": str(target), "bytes": target.stat().st_size, "sha256": _sha256_file(target)}


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
def _read_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def migrate_config(log=print) -> dict:
    raw = _read_config()
    old_root = raw.get("vault_root")
    new_root = str(VAULT)
    changed = old_root != new_root
    if changed:
        raw["vault_root"] = new_root
        _write_json_atomic(CONFIG_PATH, raw)
        log(f"  config.json vault_root: {old_root} → {new_root}")
    else:
        log(f"  config.json vault_root 已是新根：{new_root}")
    return {"before": old_root, "after": new_root, "changed": changed}


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------
def _table_counts(conn: sqlite3.Connection) -> dict:
    out = {}
    for t in COUNT_TABLES:
        try:
            out[t] = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        except sqlite3.Error:
            out[t] = None
    return out


def _scan_old_prefixes(conn: sqlite3.Connection, pairs=PAIRS) -> dict:
    """扫描全库所有表/文本列里是否还有旧前缀（含 JSON 转义形式；返回 {table.col: count}）。"""
    hits: dict[str, int] = {}
    patterns = _like_patterns(pairs)
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for t in tables:
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
        for c in cols:
            n = _like_count(conn, t, c, patterns)
            if n:
                hits[f"{t}.{c}"] = n
    return hits


def _db_plan(conn: sqlite3.Connection, pairs=PAIRS) -> dict:
    """只读计算迁移将影响的行数（dry-run 报告用）。"""
    patterns = _like_patterns(pairs)
    return {
        "jobs.output_dir": _like_count(conn, "jobs", "output_dir", patterns),
        "jobs.params": _like_count(conn, "jobs", "params", patterns),
        "reports.dir_path": _like_count(conn, "reports", "dir_path", patterns),
        "report_snapshots.rows": conn.execute("SELECT COUNT(*) FROM report_snapshots").fetchone()[0],
        "leek_days.dir_path": _like_count(conn, "leek_days", "dir_path", patterns),
        "leek_runs.summary_json": _like_count(conn, "leek_runs", "summary_json", patterns),
        "national_team_runs.payload_path": _like_count(
            conn, "national_team_runs", "payload_path", patterns),
        "national_team_runs.html_path": _like_count(
            conn, "national_team_runs", "html_path", patterns),
        "old_prefix_rows_total": sum(_scan_old_prefixes(conn, pairs).values()),
    }


def migrate_db(pairs=PAIRS, log=print) -> dict:
    """单事务：旧前缀替换 + reports.id 重算与级联。返回统计与 old→new id 映射。"""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    stats = {
        "jobs": 0, "jobs_output_dir": 0, "jobs_params": 0,
        "reports": 0, "report_snapshots": 0, "report_invalidations": 0,
        "tracking_theses": 0, "tracking_reviews": 0, "tracking_watches": 0,
        "leek_days": 0, "leek_runs": 0,
        "national_team_runs": 0, "national_team_payload_path": 0, "national_team_html_path": 0,
    }
    id_map: dict[str, str] = {}
    before_counts = _table_counts(conn)
    try:
        conn.execute("BEGIN IMMEDIATE")
        # 1) jobs：output_dir + params.out_dir（JSON 中全部旧前缀字符串）
        for r in conn.execute("SELECT id, output_dir, params FROM jobs").fetchall():
            new_out = _swap_prefix(r["output_dir"], pairs) if r["output_dir"] else r["output_dir"]
            new_params = r["params"]
            params_changed = False
            if r["params"]:
                obj = json.loads(r["params"])
                obj2 = _transform_json(obj, pairs)
                if obj2 != obj:
                    new_params = json.dumps(obj2, ensure_ascii=False)
                    params_changed = True
            if new_out != r["output_dir"] or params_changed:
                conn.execute("UPDATE jobs SET output_dir=?, params=? WHERE id=?",
                             (new_out, new_params, r["id"]))
                stats["jobs"] += 1
                stats["jobs_output_dir"] += int(new_out != r["output_dir"])
                stats["jobs_params"] += int(params_changed)

        # 2) reports：重算 id（sha1(dir_path.lower())[:12]）并级联
        rows = conn.execute("SELECT id, dir_path FROM reports").fetchall()
        moves: list[tuple[str, str, str]] = []
        for r in rows:
            old_id = r["id"]
            new_dir = _swap_prefix(r["dir_path"], pairs)
            if new_dir == r["dir_path"]:
                continue
            new_id = hashlib.sha1(new_dir.lower().encode("utf-8")).hexdigest()[:12]
            moves.append((old_id, new_id, new_dir))
        new_ids = [m[1] for m in moves]
        if len(set(new_ids)) != len(new_ids):
            raise RuntimeError("reports 新 id 出现重复，已回滚")
        if moves:
            for old_id, _, _ in moves:
                conn.execute("UPDATE reports SET id=? WHERE id=?", ("__migrating__" + old_id, old_id))
            for old_id, new_id, new_dir in moves:
                conn.execute("UPDATE reports SET id=?, dir_path=? WHERE id=?",
                             (new_id, new_dir, "__migrating__" + old_id))
                id_map[old_id] = new_id
            stats["reports"] = len(moves)
            for old_id, new_id in id_map.items():
                for table, col in REPORT_CASCADE:
                    cur = conn.execute(
                        f'UPDATE "{table}" SET "{col}"=? WHERE "{col}"=?', (new_id, old_id))
                    if cur.rowcount:
                        key = table if table in stats else f"{table}"
                        stats[key] = stats.get(key, 0) + cur.rowcount

        # 3) leek_days.dir_path
        for r in conn.execute("SELECT date, dir_path FROM leek_days").fetchall():
            nd = _swap_prefix(r["dir_path"], pairs) if r["dir_path"] else r["dir_path"]
            if nd != r["dir_path"]:
                conn.execute("UPDATE leek_days SET dir_path=? WHERE date=?", (nd, r["date"]))
                stats["leek_days"] += 1

        # 4) leek_runs.summary_json（files.html / files.png 等路径字符串）
        for r in conn.execute("SELECT id, summary_json FROM leek_runs").fetchall():
            sj = r["summary_json"]
            if not sj:
                continue
            try:
                obj = json.loads(sj)
            except ValueError:
                continue
            obj2 = _transform_json(obj, pairs)
            if obj2 != obj:
                conn.execute("UPDATE leek_runs SET summary_json=? WHERE id=?",
                             (json.dumps(obj2, ensure_ascii=False), r["id"]))
                stats["leek_runs"] += 1

        # 5) national_team_runs payload_path / html_path（log_path 在 backend/data，不动）
        for r in conn.execute(
                "SELECT id, payload_path, html_path FROM national_team_runs").fetchall():
            np_ = _swap_prefix(r["payload_path"], pairs) if r["payload_path"] else r["payload_path"]
            nh = _swap_prefix(r["html_path"], pairs) if r["html_path"] else r["html_path"]
            if np_ != r["payload_path"] or nh != r["html_path"]:
                conn.execute(
                    "UPDATE national_team_runs SET payload_path=?, html_path=? WHERE id=?",
                    (np_, nh, r["id"]))
                stats["national_team_runs"] += 1
                stats["national_team_payload_path"] += int(np_ != r["payload_path"])
                stats["national_team_html_path"] += int(nh != r["html_path"])

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    after_counts = _table_counts(conn)
    conn.close()
    log(f"  DB 迁移完成：jobs={stats['jobs']}（output_dir {stats['jobs_output_dir']} / "
        f"params {stats['jobs_params']}），reports={stats['reports']}（级联 "
        f"report_snapshots={stats['report_snapshots']}），leek_days={stats['leek_days']}，"
        f"leek_runs={stats['leek_runs']}，national_team_runs={stats['national_team_runs']}")
    return {"stats": stats, "id_map": id_map,
            "before_counts": before_counts, "after_counts": after_counts}


def _connect_ro() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def _verify_tree(src: Path, dst: Path, *, exclude_dirs=EXCLUDE_DIRS,
                 exclude_patterns=EXCLUDE_PATTERNS, allow_extra: bool = False) -> dict:
    """逐文件对比源与目标。allow_extra=True 时允许目标出现迁移后新写入的文件（如国家队/研究产物）。"""
    files, _ = _walk_tree(src, exclude_dirs=exclude_dirs, exclude_patterns=exclude_patterns)
    missing = 0
    mismatch = 0
    ok = 0
    for sp, rel in files:
        dp = dst / rel
        if not dp.is_file():
            missing += 1
            continue
        if dp.stat().st_size != sp.stat().st_size or _sha256_file(dp) != _sha256_file(sp):
            mismatch += 1
        else:
            ok += 1
    dst_files, _ = _walk_tree(dst, exclude_dirs=exclude_dirs, exclude_patterns=exclude_patterns)
    src_rels = {r for _, r in files}
    extra_names = sorted(rel for _, rel in dst_files if rel not in src_rels)
    extra = len(extra_names)
    passed = missing == 0 and mismatch == 0 and (allow_extra or extra == 0)
    return {"source_files": len(files), "ok": ok, "missing": missing, "mismatch": mismatch,
            "extra": extra, "extra_sample": extra_names[:10],
            "extra_allowed": allow_extra, "passed": passed}


def verify_all(expected: dict | None = None, *, log=print) -> dict:
    """只读校验：文件树逐文件哈希、zip、DB 断言、config。返回 {ok, ...}。"""
    expected = expected or {}
    findings: list[str] = []
    result: dict = {"generated_at": now_iso(), "ok": True, "findings": findings}

    def fail(msg: str):
        findings.append(msg)

    # --- 1) 目录存在 ---
    for p in (VAULT, NEW_RESEARCH, NEW_LIBRARY, NEW_ARCHIVE, NEW_JIUCAI_CODE, NEW_BANK_DUP):
        if not p.is_dir():
            fail(f"缺少目录：{p}")
    if not NEW_JIUCAI_ZIP.is_file():
        fail(f"缺少 zip：{NEW_JIUCAI_ZIP}")

    # --- 2) 文件树逐文件哈希（源 vs 目标；research/library 允许迁移后运行新写入的 extra 文件） ---
    if OLD_RESEARCH.is_dir() and NEW_RESEARCH.is_dir():
        v = _verify_tree(OLD_RESEARCH, NEW_RESEARCH, allow_extra=True)
        result["research"] = v
        if not v["passed"]:
            fail(f"research 校验未通过：{v}")
    else:
        fail("research 源或目标目录缺失，无法校验")
    if OLD_LIBRARY.is_dir() and NEW_LIBRARY.is_dir():
        v = _verify_tree(OLD_LIBRARY, NEW_LIBRARY, allow_extra=True)
        result["library"] = v
        if not v["passed"]:
            fail(f"library 校验未通过：{v}")
    else:
        fail("library 源或目标目录缺失，无法校验")
    # 瘦身代码快照（源仅选中的顶层文件+目录）
    if OLD_JIUCAI.is_dir() and NEW_JIUCAI_CODE.is_dir():
        ok = miss = mism = 0
        expected_entries: set[str] = set()
        for name in JIUCAI_TOP_FILES:
            sp = OLD_JIUCAI / name
            if not sp.is_file():
                continue
            expected_entries.add(name)
            dp = NEW_JIUCAI_CODE / name
            if not dp.is_file():
                miss += 1
            elif dp.stat().st_size != sp.stat().st_size or _sha256_file(dp) != _sha256_file(sp):
                mism += 1
            else:
                ok += 1
        for dname in JIUCAI_TOP_DIRS:
            sdir = OLD_JIUCAI / dname
            if not sdir.is_dir():
                continue
            files, _ = _walk_tree(sdir)
            for sp, rel in files:
                key = f"{dname}/{rel}"
                expected_entries.add(key)
                dp = NEW_JIUCAI_CODE / key
                if not dp.is_file():
                    miss += 1
                elif dp.stat().st_size != sp.stat().st_size or _sha256_file(dp) != _sha256_file(sp):
                    mism += 1
                else:
                    ok += 1
        dst_files, _ = _walk_tree(NEW_JIUCAI_CODE)
        extra = len([1 for _, rel in dst_files if rel not in expected_entries])
        v = {"source_files": len(expected_entries), "ok": ok, "missing": miss,
             "mismatch": mism, "extra": extra, "passed": miss == 0 and mism == 0 and extra == 0}
        result["jiucai_code"] = v
        if not v["passed"]:
            fail(f"jiucai_code 校验未通过：{v}")
    else:
        fail("jiucai 源目录或代码快照目标目录缺失，无法校验")
    # 银行技能重复副本归档
    if OLD_BANK.is_dir() and NEW_BANK_DUP.is_dir():
        v = _verify_tree(OLD_BANK, NEW_BANK_DUP)
        result["bank_duplicate"] = v
        if not v["passed"]:
            fail(f"bank_duplicate 校验未通过：{v}")
    else:
        fail("银行技能包源或归档目标目录缺失，无法校验")

    # --- 3) zip ---
    if OLD_JIUCAI.is_dir() and NEW_JIUCAI_ZIP.is_file():
        items, total = _runs_source_inventory(OLD_JIUCAI)
        z = verify_runs_zip(NEW_JIUCAI_ZIP, len(items), total, OLD_JIUCAI, log=log)
        result["jiucai_zip"] = z
        if not z["ok"]:
            fail(f"zip 校验未通过：{z.get('error')}")
    elif NEW_JIUCAI_ZIP.is_file():
        z = verify_runs_zip(NEW_JIUCAI_ZIP, log=log)
        result["jiucai_zip"] = z
        if not z["ok"]:
            fail(f"zip 校验未通过：{z.get('error')}")

    # --- 4) config ---
    try:
        cfg = _read_config()
        result["config_vault_root"] = cfg.get("vault_root")
        if cfg.get("vault_root") != str(VAULT):
            fail(f"config.json vault_root 不是新根：{cfg.get('vault_root')}")
    except Exception as exc:
        fail(f"读取 config.json 失败：{exc}")

    # --- 5) DB 断言 ---
    try:
        conn = _connect_ro()
        try:
            old_hits = _scan_old_prefixes(conn)
            result["old_prefix_hits"] = old_hits
            if old_hits:
                fail(f"DB 仍有旧前缀残留：{old_hits}")
            counts = _table_counts(conn)
            result["db_counts"] = counts
            if expected.get("before_counts"):
                # 迁移不减少任何表的行数；服务重启后调度/补跑/扫描会新增行（如 national_team_runs、
                # leek_runs、reports），属正常运行写入，只记录增长；行数减少才判失败（防数据丢失）。
                grown = {}
                for t in COUNT_TABLES:
                    b = expected["before_counts"].get(t)
                    c = counts.get(t)
                    if b is None or c is None:
                        continue
                    if c < b:
                        fail(f"表 {t} 行数减少：迁移前 {b} → 现在 {c}")
                    elif c > b:
                        grown[t] = {"before": b, "after": c}
                if grown:
                    result["counts_grown_after_migration"] = grown
            # reports.id == sha1(dir_path.lower())[:12]，无重复、无缺失目录
            reports = conn.execute("SELECT id, dir_path, source, is_latest FROM reports").fetchall()
            bad_id = []
            missing_dirs = []
            bad_prefix = []
            for r in reports:
                h = hashlib.sha1(r["dir_path"].lower().encode("utf-8")).hexdigest()[:12]
                if h != r["id"]:
                    bad_id.append(r["id"])
                if not os.path.isdir(r["dir_path"]):
                    missing_dirs.append(r["dir_path"])
                if not (r["dir_path"].startswith(str(NEW_LIBRARY) + "\\")
                        or r["dir_path"].startswith(str(NEW_RESEARCH) + "\\")):
                    bad_prefix.append(r["dir_path"])
            ids = [r["id"] for r in reports]
            result["reports"] = {
                "count": len(reports), "unique_ids": len(set(ids)),
                "latest": sum(1 for r in reports if r["is_latest"] == 1),
                "by_source": {s: sum(1 for r in reports if r["source"] == s)
                              for s in sorted({r["source"] for r in reports})},
                "bad_id": bad_id, "missing_dirs": len(missing_dirs),
                "bad_prefix": len(bad_prefix),
            }
            if len(set(ids)) != len(ids):
                fail("reports.id 存在重复")
            if bad_id:
                fail(f"reports.id 与 dir_path 不匹配：{bad_id[:5]}")
            if missing_dirs:
                fail(f"reports.dir_path 缺失目录 {len(missing_dirs)} 个：{missing_dirs[:3]}")
            if bad_prefix:
                fail(f"reports.dir_path 有 {len(bad_prefix)} 条不是新 vault 前缀：{bad_prefix[:2]}")
            # 快照关联
            unlinked = conn.execute(
                "SELECT COUNT(*) FROM report_snapshots WHERE report_id NOT IN (SELECT id FROM reports)"
            ).fetchone()[0]
            result["snapshots_unlinked"] = unlinked
            if unlinked:
                fail(f"report_snapshots 有 {unlinked} 行未关联 reports")
            # jobs / leek_days / national_team 路径前缀 + 存在性
            path_checks = {
                "jobs.output_dir": ("jobs", "output_dir", True),
                "leek_days.dir_path": ("leek_days", "dir_path", True),
                "national_team_runs.payload_path": ("national_team_runs", "payload_path", False),
                "national_team_runs.html_path": ("national_team_runs", "html_path", False),
            }
            new_prefixes = (str(NEW_RESEARCH) + "\\", str(NEW_LIBRARY) + "\\")
            path_result = {}
            for label, (table, col, is_dir) in path_checks.items():
                rows = conn.execute(
                    f'SELECT "{col}" AS v FROM "{table}" WHERE "{col}" IS NOT NULL').fetchall()
                vals = [r["v"] for r in rows]
                wrong = [v for v in vals if not v.startswith(new_prefixes)]
                missing = [v for v in vals if not (os.path.isdir(v) if is_dir else os.path.isfile(v))]
                path_result[label] = {"rows": len(vals), "wrong_prefix": len(wrong),
                                      "missing": len(missing)}
                if wrong:
                    fail(f"{label} 有 {len(wrong)} 行不是新前缀")
                if missing:
                    fail(f"{label} 有 {len(missing)} 行目标不存在：{missing[:2]}")
            # jobs.params 内 out_dir
            bad_params = 0
            params_rows = 0
            for r in conn.execute("SELECT params FROM jobs").fetchall():
                try:
                    od = json.loads(r["params"]).get("out_dir")
                except Exception:
                    continue
                if od:
                    params_rows += 1
                if od and (not od.startswith(new_prefixes) or not os.path.isdir(od)):
                    bad_params += 1
            path_result["jobs.params.out_dir"] = {"rows": params_rows, "wrong_prefix": 0,
                                                  "missing": bad_params}
            if bad_params:
                fail(f"jobs.params.out_dir 有 {bad_params} 行无效")
            # leek_runs.summary_json 内旧前缀（含 JSON 转义形式）
            old_leek = _like_count(conn, "leek_runs", "summary_json", _like_patterns(PAIRS))
            path_result["leek_runs.summary_json(old_prefix_rows)"] = {"rows": old_leek}
            if old_leek:
                fail(f"leek_runs.summary_json 仍有 {old_leek} 行旧前缀")
            result["paths"] = path_result
        finally:
            conn.close()
    except Exception as exc:
        fail(f"DB 校验异常：{exc}")

    result["ok"] = not findings
    log(f"校验结果：{'PASS' if result['ok'] else 'FAIL'}")
    for f in findings:
        log(f"  ✗ {f}")
    return result


# ---------------------------------------------------------------------------
# 文档生成
# ---------------------------------------------------------------------------
def _write_vault_readme(log=print) -> None:
    text = f"""# ValuationOS\\vault（研究资产根）

本目录由 `scripts/migrate_vault.py` 于 {now_iso()} 从旧顶层目录**复制**而来；
旧目录（`06_估值系统/`、`大土豆开源最新文件/`、`jiucai-daily-workflow-v3 (1)/`、
`银行估值系统技能包（2026年10月15日传播版）/`）**冻结只读保留、未删除**，验收签字后再由用户决定清理。
`ValuationOS/vault/` 已在仓库根 `.gitignore` 与 `ValuationOS/.gitignore` 中忽略，不纳入 git。

## 布局

- `research/` — 原 `06_估值系统`（内部子目录名不变）：`个股研究/`、`韭菜指数/`、`国家队持仓/`（含 14 个 `_backup-*` 原样保留）
- `library/` — 原 `大土豆开源最新文件`（内部相对路径不变）：`估值skills（持续更新）/`（含 `银行估值skills/bank-research-excel` 银行技能权威副本）、`韭菜指数-v4（可直接跑）/`、`红利专区/`、`个股研究专区/`、`显卡估值skill/`、`00-总架构.*`
- `archive/legacy/jiucai-workflow-v3-code/` — 原 v3 工作流瘦身代码快照
- `archive/legacy/jiucai-workflow-v3-runs.zip` — 原 `work/` + `work-cn/` 全部运行数据打包
- `archive/duplicates/银行估值系统技能包（2026-10-15）/` — 银行技能传播版重复副本归档

## 说明

- 旧→新映射、校验摘要（文件数 / 大小 / SHA256 / zip 条目）、DB 迁移前后行数、reports.id 映射与**回滚步骤**见 `MIGRATION.md`。
- 逐文件清单（rel / size / sha256）见 `migration-manifest.json`。
"""
    VAULT_README.write_text(text, encoding="utf-8")


def _write_migration_md(manifest: dict, log=print) -> None:
    m = manifest
    trees = m.get("trees", {})
    z = m.get("jiucai_zip", {})
    db = m.get("db", {})
    backups = m.get("backups", {})
    id_map: dict = db.get("reports_id_map", {})
    before = db.get("before_counts", {})
    after = db.get("after_counts", {})
    stats = db.get("stats", {})

    def tree_row(name: str, label: str) -> str:
        t = trees.get(name, {})
        return (f"| {label} | `{t.get('source')}` | `{t.get('target')}` | "
                f"{t.get('files')} | {t.get('bytes')} | {t.get('missing', 0)} | "
                f"{t.get('mismatch', 0)} | {'通过' if t.get('files') and not t.get('missing') and not t.get('mismatch') else '待校验'} |")

    lines: list[str] = []
    lines.append("# Vault 迁移记录（旧 4 目录 → ValuationOS\\vault）")
    lines.append("")
    lines.append(f"- 迁移时间：{m.get('applied_at') or now_iso()}")
    lines.append(f"- 迁移方式：**停服 → 复制 → 逐文件校验 → 切换配置/DB → 启动验证**（用户 D1/D2/D3/D10）")
    lines.append("- 原则：**只复制、不删除**。旧 4 目录（含 14 个 `_backup-*`、重复副本）原样冻结只读保留，验收签字后再由用户决定清理。")
    lines.append("- 不提交 git；`ValuationOS/vault/` 已在 `.gitignore` 中忽略。")
    lines.append("")
    lines.append("## 1. 旧 → 新路径映射")
    lines.append("")
    lines.append("| 类别 | 旧路径（源，保留不删） | 新路径（目标） | 相对结构 |")
    lines.append("|---|---|---|---|")
    lines.append(f"| 研究产物 | `{OLD_RESEARCH}` | `{NEW_RESEARCH}` | 内部子目录不变：个股研究 / 韭菜指数 / 国家队持仓 |")
    lines.append(f"| 研究资产 | `{OLD_LIBRARY}` | `{NEW_LIBRARY}` | 内部相对路径不变（估值skills（持续更新）/、韭菜指数-v4（可直接跑）/、红利专区/、个股研究专区/、显卡估值skill/、00-总架构.*） |")
    lines.append(f"| v3 工作流代码快照 | `{OLD_JIUCAI}` | `{NEW_JIUCAI_CODE}` | jiucai.py / engine/ / baseline/ / assets/ / README.md / *.cmd / requirements.txt |")
    lines.append(f"| v3 工作流运行数据 | `{OLD_JIUCAI}` 下 `work/` + `work-cn/` | `{NEW_JIUCAI_ZIP}` | 打包为 1 个 zip（条目保留 work/、work-cn/ 前缀） |")
    lines.append(f"| 银行技能重复副本 | `{OLD_BANK}` | `{NEW_BANK_DUP}` | 原目录树原样归档；权威副本在 `{NEW_LIBRARY}\\估值skills（持续更新）\\银行估值skills\\bank-research-excel` |")
    lines.append("")
    lines.append("## 2. 文件清单与哈希校验（源 = 目标，逐文件大小 + SHA256）")
    lines.append("")
    lines.append("| 类别 | 源路径 | 目标路径 | 文件数 | 字节数 | missing | mismatch | 结果 |")
    lines.append("|---|---|---|---:|---:|---:|---:|---|")
    lines.append(tree_row("research", "research"))
    lines.append(tree_row("library", "library"))
    lines.append(tree_row("jiucai_code", "jiucai code"))
    lines.append(tree_row("bank_duplicate", "bank duplicate"))
    lines.append("")
    lines.append(f"- zip：`{z.get('path')}`；条目数 **{z.get('entries')}**；解压总大小 **{z.get('uncompressed_bytes')}** 字节；"
                 f"zip 大小 **{z.get('zip_bytes')}** 字节；SHA256 `{z.get('sha256')}`；CRC/testzip={'通过' if z.get('crc_ok') else '未通过'}；"
                 f"抽样校验 {z.get('spot_checked')} 条 / 不一致 {z.get('spot_mismatch')}。")
    lines.append("- 逐文件 rel / size / sha256 清单见同目录 `migration-manifest.json`。")
    lines.append("- 旧目录未删除：迁移后源目录仍存在且未修改；服务重启后新写入只落 `ValuationOS\\vault\\research\\...`。")
    lines.append("")
    lines.append("## 3. 备份")
    lines.append("")
    lines.append(f"- DB 一致性快照（SQLite backup API，含 WAL 已提交数据，单文件自包含）：`{backups.get('db', {}).get('path')}`")
    lines.append(f"  - 大小 {backups.get('db', {}).get('bytes')} 字节；integrity_check={backups.get('db', {}).get('integrity_check')}；SHA256 `{backups.get('db', {}).get('sha256')}`")
    lines.append(f"- config 备份：`{backups.get('config', {}).get('path')}`（SHA256 `{backups.get('config', {}).get('sha256')}`）")
    lines.append("- `ai_providers.json` / `secrets.json` 本次未修改，无需备份恢复。")
    lines.append("")
    lines.append("## 4. config.json 变更")
    lines.append("")
    lines.append(f"- `vault_root`：`{db.get('config', {}).get('before')}` → `{db.get('config', {}).get('after')}`（临时文件 + `os.replace` 原子写）")
    lines.append("- `backend/app/config.py`：`DEFAULT_VAULT` → `PROJECT_DIR / \"vault\"`；派生属性 `out_root → vault/research`、`tato_root → vault/library`；新增 `vault_library_root`（别名）、`bank_skill_dir`；现有 API 字段名不变。")
    lines.append("")
    lines.append("## 5. DB 迁移")
    lines.append("")
    lines.append("- 规则：旧前缀 `C:\\Users\\Administrator\\Desktop\\valuation-assets\\06_估值系统` → `...\\ValuationOS\\vault\\research`；"
                 "`...\\大土豆开源最新文件` → `...\\ValuationOS\\vault\\library`；`reports.id = sha1(dir_path.lower())[:12]` 重算并级联 "
                 "`report_snapshots.report_id` / `report_invalidations.report_id` / `tracking_theses.report_id` / `tracking_reviews.report_id` / `tracking_watches.seen_report`。")
    lines.append("- 单事务执行（BEGIN IMMEDIATE … COMMIT）；`national_team_runs.log_path` 与 `ValuationOS\\backend\\data\\...` 路径不变。")
    lines.append("")
    lines.append("| 表 | 迁移前行数 | 迁移后行数 | 改写行数 |")
    lines.append("|---|---:|---:|---:|")
    table_stats_key = {
        "jobs": ("jobs",), "reports": ("reports",), "report_snapshots": ("report_snapshots",),
        "report_invalidations": ("report_invalidations",), "report_checks": ("report_checks",),
        "leek_days": ("leek_days",), "leek_runs": ("leek_runs",),
        "national_team_runs": ("national_team_runs",),
        "tracking_theses": ("tracking_theses",), "tracking_reviews": ("tracking_reviews",),
        "tracking_watches": ("tracking_watches",),
    }
    for t in COUNT_TABLES:
        rew = 0
        for k in table_stats_key.get(t, (t,)):
            rew += int(stats.get(k, 0) or 0)
        lines.append(f"| {t} | {before.get(t)} | {after.get(t)} | {rew} |")
    lines.append("")
    lines.append(f"- 改写明细：{json.dumps(stats, ensure_ascii=False)}")
    lines.append("")
    lines.append("### reports.id 旧 → 新映射")
    lines.append("")
    lines.append("| 旧 id | 新 id | dir_path（新） |")
    lines.append("|---|---|---|")
    conn = _connect_ro()
    try:
        for r in conn.execute("SELECT id, dir_path FROM reports ORDER BY report_date DESC, id"):
            old = next((k for k, v in id_map.items() if v == r["id"]), None)
            if old is None:
                lines.append(f"| （未变） | {r['id']} | `{r['dir_path']}` |")
            else:
                lines.append(f"| {old} | {r['id']} | `{r['dir_path']}` |")
    finally:
        conn.close()
    lines.append("")
    lines.append("## 6. 回滚步骤（预案；本次未执行回滚）")
    lines.append("")
    lines.append("1. 停止服务：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\\desktop.ps1 -Stop`（确认 8770 无监听）。")
    lines.append(f"2. 恢复 DB：用 `{backups.get('db', {}).get('path')}` 覆盖 `backend\\data\\valuationos.db`，并删除 `backend\\data\\valuationos.db-wal`、`valuationos.db-shm`（恢复后由 SQLite 重建）。")
    lines.append(f"3. 恢复配置：用 `{backups.get('config', {}).get('path')}` 覆盖 `backend\\data\\config.json`（其中 `vault_root` 为旧根 `C:\\Users\\Administrator\\Desktop\\valuation-assets`）。")
    lines.append("4. 旧 vault 目录仍原样保留（未删除/未修改），无需反向搬运。")
    lines.append("5. 重启服务：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\\desktop.ps1 -NoWindow`；验证 `/api/health` 200、`/api/settings` 的 `vault_root` 为旧根、`/api/reports` 37 条。")
    lines.append("6. 新 `ValuationOS\\vault\\` 可保留或由用户确认后删除；**不得在本脚本内自动删除**。")
    lines.append("")
    lines.append("> 注：`backend/app/config.py` 的默认 `DEFAULT_VAULT` 已改为项目内 `vault/`；回滚到旧根需要 config.json 显式写 `vault_root`（步骤 3 已恢复），不依赖默认值。")
    lines.append("")
    lines.append("## 7. 迁移后验证清单（只读）")
    lines.append("")
    lines.append("- `git check-ignore -v \"ValuationOS/vault/README.md\"` 命中；`git status --short | grep ValuationOS/vault` 为空。")
    lines.append("- `backend\\.venv\\Scripts\\python.exe scripts\\migrate_vault.py --verify` → PASS。")
    lines.append("- `GET /api/settings`（vault_root / derived 指向新根含 `bank_skill_dir`）、`/api/system-map`、`/api/reports`（37 条，31 history + 6 workshop）、`/api/reports/{new_id}`、`/api/leek/days/2026-12-25`、`/api/national-team/latest`、`/api/dividend/overview`、`/api/system-map/doc/buffett_skill` 均 200。")
    lines.append("- `POST /api/reports/scan` 后 `reports` 仍 37 行、无重复 id。")
    lines.append("")
    MIGRATION_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"  已写入 {MIGRATION_MD}")


# ---------------------------------------------------------------------------
# dry-run / apply / verify
# ---------------------------------------------------------------------------
def _preflight() -> tuple[bool, list[str]]:
    problems = []
    for label, p in (("06_估值系统", OLD_RESEARCH), ("大土豆开源最新文件", OLD_LIBRARY),
                     ("jiucai-daily-workflow-v3", OLD_JIUCAI),
                     ("银行估值系统技能包（2026年10月15日传播版）", OLD_BANK)):
        if not p.is_dir():
            problems.append(f"源目录不存在：{label} → {p}")
    if not DB_PATH.is_file():
        problems.append(f"DB 不存在：{DB_PATH}")
    if not CONFIG_PATH.is_file():
        problems.append(f"config 不存在：{CONFIG_PATH}")
    return not problems, problems


def do_dry_run() -> int:
    print("== migrate_vault --dry-run（只读，不写任何文件） ==")
    ok, problems = _preflight()
    for p in problems:
        print("  ✗", p)
    if not ok:
        return 1
    print(f"workspace : {WORKSPACE}")
    print(f"vault     : {VAULT}（exists={VAULT.exists()}）")
    print(f"service   : 127.0.0.1:8770 {'仍在运行（apply 前必须停服）' if _port_open() else '已停止'}")
    for label, src in (("06_估值系统", OLD_RESEARCH), ("大土豆开源最新文件", OLD_LIBRARY),
                       ("jiucai-daily-workflow-v3", OLD_JIUCAI),
                       ("银行估值系统技能包", OLD_BANK)):
        st = _count_tree_all(src)
        print(f"  {label}: files={st['files']} dirs={st['dirs']} bytes={st['bytes']} ({_human(st['bytes'])})")
    code_items, code_bytes = _slim_code_inventory(OLD_JIUCAI)
    print(f"  jiucai 瘦身代码（排除 __pycache__/*.pyc）: files={len(code_items)} "
          f"bytes={code_bytes} ({_human(code_bytes)})")
    runs, runs_bytes = _runs_source_inventory(OLD_JIUCAI)
    print(f"  jiucai work+work-cn: files={len(runs)} bytes={runs_bytes} ({_human(runs_bytes)})")
    print(f"  target exists: research={NEW_RESEARCH.exists()} library={NEW_LIBRARY.exists()} "
          f"jiucai_code={NEW_JIUCAI_CODE.exists()} zip={NEW_JIUCAI_ZIP.exists()} bank_dup={NEW_BANK_DUP.exists()}")
    cfg = _read_config()
    print(f"  config.vault_root: {cfg.get('vault_root')} → {VAULT}")
    conn = _connect_ro()
    try:
        counts = _table_counts(conn)
        plan = _db_plan(conn)
        old_hits = _scan_old_prefixes(conn)
        print(f"  DB counts: {counts}")
        print(f"  DB 待改写：{json.dumps(plan, ensure_ascii=False)}")
        print(f"  DB 旧前缀命中列：{old_hits or '无（已迁移）'}")
    finally:
        conn.close()
    print("dry-run 完成；确认停服后执行 --apply。")
    return 0


def do_apply() -> int:
    print("== migrate_vault --apply ==")
    if _port_open():
        print("  ✗ 127.0.0.1:8770 仍在监听：请先停服（scripts\\desktop.ps1 -Stop）再执行 --apply。")
        return 2
    ok, problems = _preflight()
    for p in problems:
        print("  ✗", p)
    if not ok:
        return 1
    t0 = time.time()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    applied_at = now_iso()

    # --- 是否需要改写 DB / config ---
    conn = _connect_ro()
    try:
        old_hits = _scan_old_prefixes(conn)
        db_before = _table_counts(conn)
    finally:
        conn.close()
    cfg_before = _read_config().get("vault_root")
    need_db = bool(old_hits)
    need_config = cfg_before != str(VAULT)
    print(f"  DB 旧前缀命中：{old_hits or '无'}；config vault_root={cfg_before!r}；"
          f"need_db={need_db} need_config={need_config}")

    # --- 1) 备份（仅在需要改写 DB/config 时做；幂等重跑不重复堆积备份） ---
    b_db = None
    b_cfg = None
    if need_db:
        print("  [1/5] 备份 DB（SQLite backup API 一致性快照）…")
        b_db = backup_db(stamp)
    if need_config:
        b_cfg = backup_config(stamp)
    if not need_db and not need_config:
        print("  [1/5] DB 与 config 已是迁移后状态，无需备份/改写。")

    # --- 2) 复制 4 类资产（逐文件 sha256 校验） ---
    print("  [2/5] 复制资产到 vault/（旧目录只读保留、不删除）…")
    t_research = copy_tree_verified(OLD_RESEARCH, NEW_RESEARCH)
    t_library = copy_tree_verified(OLD_LIBRARY, NEW_LIBRARY)
    t_code = copy_selected_verified(OLD_JIUCAI, NEW_JIUCAI_CODE, JIUCAI_TOP_FILES, JIUCAI_TOP_DIRS)
    t_bank = copy_tree_verified(OLD_BANK, NEW_BANK_DUP)

    # --- 3) work/work-cn → zip ---
    print("  [3/5] 打包 jiucai work+work-cn → zip …")
    z = build_runs_zip(OLD_JIUCAI, NEW_JIUCAI_ZIP)

    # --- 4) config ---
    print("  [4/5] 切换 config.json vault_root …")
    cfg_change = migrate_config()

    # --- 5) DB ---
    print("  [5/5] DB 路径前缀替换 + reports.id 重算/级联（单事务）…")
    if need_db:
        db_res = migrate_db()
    else:
        conn = _connect_ro()
        try:
            db_res = {"stats": {}, "id_map": {}, "before_counts": _table_counts(conn),
                      "after_counts": _table_counts(conn)}
        finally:
            conn.close()
        print("  DB 无旧前缀：跳过改写。")

    # --- manifest / docs ---
    VAULT.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": 1,
        "applied_at": applied_at,
        "workspace": str(WORKSPACE),
        "vault_root": str(VAULT),
        "pairs": PAIRS,
        "trees": {
            "research": {k: v for k, v in t_research.items()},
            "library": {k: v for k, v in t_library.items()},
            "jiucai_code": {k: v for k, v in t_code.items()},
            "bank_duplicate": {k: v for k, v in t_bank.items()},
        },
        "jiucai_zip": z,
        "backups": {"db": b_db, "config": b_cfg, "stamp": stamp},
        "db": {
            "stats": db_res.get("stats", {}),
            "reports_id_map": db_res.get("id_map", {}),
            "before_counts": db_res.get("before_counts", db_before),
            "after_counts": db_res.get("after_counts", {}),
            "config": {"before": cfg_change.get("before"), "after": cfg_change.get("after")},
        },
        "frozen_old_dirs": [
            str(OLD_RESEARCH), str(OLD_LIBRARY), str(OLD_JIUCAI_PARENT), str(OLD_BANK),
        ],
    }
    # 幂等重跑且已有 manifest 时：保留首次迁移的 id 映射 / 统计 / 备份信息（避免被空值覆盖）
    if not need_db and MANIFEST_PATH.is_file():
        try:
            prev = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            pdb = prev.get("db", {})
            for key in ("reports_id_map", "stats", "before_counts", "after_counts"):
                if pdb.get(key):
                    manifest["db"][key] = pdb[key]
            if pdb.get("config", {}).get("before"):
                manifest["db"]["config"]["before"] = pdb["config"]["before"]
            if prev.get("backups"):
                manifest["backups"] = prev["backups"]
            manifest["applied_at"] = prev.get("applied_at") or applied_at
            if prev.get("jiucai_zip", {}).get("fingerprint") and not z.get("rebuilt"):
                manifest["jiucai_zip"]["fingerprint"] = z.get("fingerprint") or prev["jiucai_zip"]["fingerprint"]
        except Exception:
            pass
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_vault_readme()
    _write_migration_md(manifest)

    # --- 校验 ---
    print("  [verify] 迁移后只读校验 …")
    # 清理 manifest 里不需要的大字段用于打印（entries 太大，不打印）
    res = verify_all(expected={"before_counts": manifest["db"]["before_counts"]})
    manifest["verify"] = {k: v for k, v in res.items() if k not in ("findings",)}
    manifest["verify"]["findings"] = res.get("findings", [])
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  完成，用时 {round(time.time() - t0, 1)}s；verify={'PASS' if res['ok'] else 'FAIL'}")
    return 0 if res["ok"] else 1


def do_verify() -> int:
    print("== migrate_vault --verify（只读） ==")
    expected = {}
    if MANIFEST_PATH.is_file():
        try:
            prev = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
            expected = {"before_counts": prev.get("db", {}).get("before_counts")}
        except Exception:
            pass
    res = verify_all(expected=expected)
    print(json.dumps({k: v for k, v in res.items() if k not in ("findings",)},
                     ensure_ascii=False, indent=2)[:4000])
    return 0 if res["ok"] else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ValuationOS Vault 迁移（复制+冻结，不删除旧目录）")
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只读预览（默认）")
    g.add_argument("--apply", action="store_true", help="执行迁移（需停服）")
    g.add_argument("--verify", action="store_true", help="只读校验迁移结果")
    args = parser.parse_args(argv)
    if args.apply:
        return do_apply()
    if args.verify:
        return do_verify()
    return do_dry_run()


if __name__ == "__main__":
    sys.exit(main())
