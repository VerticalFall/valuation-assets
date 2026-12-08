# -*- coding: utf-8 -*-
"""A股公司名称/代码检索：akshare 全量表本地缓存 + 子串匹配。

- 首次使用或缓存过期（>30 天）时后台刷新，检索永远不阻塞；
- 离线/akshare 不可用时退化为空结果，界面仍可直接手输；
- 缓存文件：backend/data/cache/company_list.json
"""
from __future__ import annotations

import json
import threading
import time

from ..config import DATA_DIR

CACHE_FILE = DATA_DIR / "cache" / "company_list.json"
REFRESH_TTL_DAYS = 30

_refreshing = False
_lock = threading.Lock()


def _read_cache() -> dict:
    if not CACHE_FILE.exists():
        return {}
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _is_stale(cache: dict) -> bool:
    if not cache.get("items"):
        return True
    try:
        return time.time() - float(cache.get("fetched_at", 0)) > REFRESH_TTL_DAYS * 86400
    except Exception:
        return True


def refresh_async() -> None:
    """后台刷新全量代码表（akshare 一次调用；失败不影响检索）。"""
    global _refreshing
    with _lock:
        if _refreshing:
            return
        _refreshing = True

    def _run() -> None:
        global _refreshing
        try:
            import akshare as ak

            df = ak.stock_info_a_code_name()
            items = []
            for r in df.itertuples(index=False):
                code = str(getattr(r, "code", "") or "").strip()
                name = str(getattr(r, "name", "") or "").strip()
                if code:
                    items.append({"code": code, "name": name})
            if items:
                CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                CACHE_FILE.write_text(
                    json.dumps({"fetched_at": time.time(), "items": items}, ensure_ascii=False),
                    encoding="utf-8",
                )
        except Exception:
            pass
        finally:
            with _lock:
                _refreshing = False

    threading.Thread(target=_run, name="company-list-refresh", daemon=True).start()


def search(q: str, limit: int = 10) -> list[dict]:
    q = (q or "").strip()
    if not q:
        return []
    cache = _read_cache()
    if _is_stale(cache):
        refresh_async()
    ql = q.lower()
    hits = []
    for it in cache.get("items") or []:
        code = str(it.get("code", ""))
        name = str(it.get("name", ""))
        if not code and not name:
            continue
        if ql in code.lower() or ql in name.lower():
            rank = 0 if name.lower().startswith(ql) else 1 if code.lower().startswith(ql) else 2
            hits.append((rank, len(name), {"code": code, "name": name, "market": "A股"}))
    hits.sort(key=lambda x: (x[0], x[1]))
    return [h[2] for h in hits[:limit]]
