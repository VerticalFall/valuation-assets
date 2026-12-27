# -*- coding: utf-8 -*-
"""国家队归档：site/index.html、payload.json、运行日志 → vault/research/国家队持仓/{份额日}/。

- HTML 文件名带日期与 run_id，避免浏览器缓存命中旧文件；
- 同名文件已存在时追加时间戳，绝不覆盖既有归档；
- 只写国家队目录，不触碰韭菜指数归档。
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path

from ...config import DATA_DIR, get_settings

log = logging.getLogger("valuationos.national_team")

NT_DATA_DIR = DATA_DIR / "national_team"
ARCHIVE_FOLDER = "国家队持仓"


def archive_dir_for(share_date: str, vault_root: str | Path | None = None) -> Path:
    root = Path(vault_root) if vault_root else Path(get_settings().vault_root)
    return root / "research" / ARCHIVE_FOLDER / str(share_date)


def _target_without_overwrite(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stamp = datetime.now().strftime("%H%M%S")
    return dest.with_name(f"{dest.stem}_{stamp}{dest.suffix}")


def archive_run(run_id: str, summary: dict, *, log_path: Path | str | None = None,
                vault_root: str | Path | None = None) -> dict:
    """复制运行时产物到归档目录；返回 {dir, html_path, payload_path, log_path}。"""
    share_date = str(summary.get("share_date") or datetime.now().strftime("%Y-%m-%d"))
    src_dir = Path(NT_DATA_DIR)
    src_payload = src_dir / "payload.json"
    src_html = src_dir / "site" / "index.html"
    if not src_html.is_file():
        raise FileNotFoundError(f"页面不存在：{src_html}")
    if not src_payload.is_file():
        raise FileNotFoundError(f"payload 不存在：{src_payload}")

    dest_dir = archive_dir_for(share_date, vault_root)
    dest_dir.mkdir(parents=True, exist_ok=True)

    html_path = _target_without_overwrite(
        dest_dir / f"国家队ETF持仓看板_{share_date}_{run_id}.html")
    payload_path = _target_without_overwrite(
        dest_dir / f"payload_{share_date}_{run_id}.json")

    shutil.copy2(src_html, html_path)
    shutil.copy2(src_payload, payload_path)

    log_dest = None
    if log_path:
        lp = Path(log_path)
        if lp.is_file():
            dest = _target_without_overwrite(dest_dir / f"run_{run_id}.log")
            shutil.copy2(lp, dest)
            log_dest = str(dest)

    log.info("国家队归档完成：%s", dest_dir)
    return {
        "dir": str(dest_dir),
        "html_path": str(html_path),
        "payload_path": str(payload_path),
        "log_path": log_dest,
    }
