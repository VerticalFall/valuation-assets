# -*- coding: utf-8 -*-
"""A股/港股/美股公司名称与代码检索：akshare 全量表本地缓存 + 拼音/子串模糊匹配。

- 首次使用或缓存过期（>30 天）时后台刷新，检索永远不阻塞；
- 离线/akshare 不可用时沿用旧缓存，界面仍可直接手输；
- 缓存文件：backend/data/cache/company_list.json
"""
from __future__ import annotations

import json
import threading
import time

from ..config import DATA_DIR

CACHE_FILE = DATA_DIR / "cache" / "company_list.json"
REFRESH_TTL_DAYS = 30

MARKET_A = "A股"
MARKET_HK = "港股"
MARKET_US = "美股"
MARKETS = (MARKET_A, MARKET_HK, MARKET_US)
MARKET_PRIORITY = {MARKET_A: 0, MARKET_HK: 1, MARKET_US: 2}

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
        now = time.time()
        fetched = float(cache.get("fetched_at", 0))
        sources = cache.get("sources") or {}
        has_error = any(str(v).startswith("error") for v in sources.values())
        retry = cache.get("next_retry")
        if retry and now >= float(retry):
            return True  # 上次有市场刷新失败（如被限流），到点后重试
        if has_error and not retry:
            return now - fetched > 3600  # 兼容旧缓存：有失败市场时 1 小时后重试
        return now - fetched > REFRESH_TTL_DAYS * 86400
    except Exception:
        return True


def _pinyin_fields(name: str) -> tuple[str, str]:
    """返回 (全拼, 首字母)，如 贵州茅台 → (guizhoumaotai, gzmt)。"""
    try:
        from pypinyin import Style, lazy_pinyin

        full = "".join(lazy_pinyin(name, errors="ignore")).lower()
        initials = "".join(lazy_pinyin(name, style=Style.FIRST_LETTER, errors="ignore")).lower()
        return full, initials
    except Exception:
        return "", ""


def _decorate(code: str, name: str, market: str) -> dict:
    full, initials = _pinyin_fields(name)
    return {
        "code": code,
        "name": name,
        "market": market,
        "pinyin": initials,
        "pinyin_full": full,
    }


def _fetch_market(market: str) -> list[dict]:
    import akshare as ak

    items: list[dict] = []
    if market == MARKET_A:
        df = ak.stock_info_a_code_name()
        for r in df.itertuples(index=False):
            code = str(getattr(r, "code", "") or "").strip()
            name = str(getattr(r, "name", "") or "").strip()
            if code and name:
                items.append(_decorate(code, name, MARKET_A))
    elif market == MARKET_HK:
        df = ak.stock_hk_spot_em()
        for r in df.itertuples(index=False):
            code = str(getattr(r, "代码", "") or "").strip()
            name = str(getattr(r, "名称", "") or "").strip()
            if code.isdigit():
                code = code.zfill(5)
            if code and name:
                items.append(_decorate(code, name, MARKET_HK))
    elif market == MARKET_US:
        df = ak.stock_us_spot_em()
        for r in df.itertuples(index=False):
            raw = str(getattr(r, "代码", "") or "").strip()
            code = raw.split(".", 1)[1] if "." in raw else raw
            name = str(getattr(r, "名称", "") or "").strip()
            if code and name:
                items.append(_decorate(code, name, MARKET_US))
    return items


def _dedupe(items: list[dict]) -> list[dict]:
    seen: dict[tuple[str, str], dict] = {}
    for it in items:
        key = (it["market"], it["code"])
        if key not in seen:
            seen[key] = it
    return list(seen.values())


def refresh_async() -> None:
    """后台刷新 A/HK/US 代码表；单源失败时沿用该市场旧缓存。"""
    global _refreshing
    with _lock:
        if _refreshing:
            return
        _refreshing = True

    def _run() -> None:
        global _refreshing
        try:
            previous = _read_cache().get("items") or []
            fresh: list[dict] = []
            errors: list[str] = []
            for market in MARKETS:
                try:
                    fresh.extend(_fetch_market(market))
                except Exception:
                    errors.append(market)
                    fresh.extend(
                        _decorate(str(it.get("code", "")), str(it.get("name", "")), market)
                        for it in previous
                        if (it.get("market") or MARKET_A) == market and it.get("code")
                    )
            items = _dedupe(fresh)
            if items:
                CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "fetched_at": time.time(),
                    "sources": {
                        m: ("error:cache" if m in errors else "akshare") for m in MARKETS
                    },
                    # 有市场失败时 1 小时后重试，不必等 30 天 TTL
                    "next_retry": (time.time() + 3600) if errors else None,
                    "items": items,
                }
                CACHE_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        finally:
            with _lock:
                _refreshing = False

    threading.Thread(target=_run, name="company-list-refresh", daemon=True).start()


def ensure_prewarm() -> None:
    """缓存缺失或过期时后台预热（应用启动/首次搜索时调用）。"""
    cache = _read_cache()
    if _is_stale(cache):
        refresh_async()


def _rank(it: dict, ql: str) -> int | None:
    code = str(it.get("code", "")).lower()
    name = str(it.get("name", "")).lower()
    pinyin = str(it.get("pinyin", "")).lower()
    pinyin_full = str(it.get("pinyin_full", "")).lower()
    if ql == name or ql == code:
        return 0
    if name.startswith(ql):
        return 1
    if (pinyin and pinyin.startswith(ql)) or (pinyin_full and pinyin_full.startswith(ql)):
        return 2
    if code.startswith(ql):
        return 3
    if ql in name:
        return 4
    if (pinyin and ql in pinyin) or (pinyin_full and ql in pinyin_full):
        return 5
    if ql in code:
        return 6
    return None


def search(q: str, market: str | None = None, limit: int = 10) -> list[dict]:
    q = (q or "").strip()
    if not q:
        return []
    cache = _read_cache()
    if _is_stale(cache):
        refresh_async()
    ql = q.lower()
    market_filter = market if market in MARKETS else None

    hits: list[tuple[int, int, int, dict]] = []
    for raw in cache.get("items") or []:
        item = raw if "market" in raw else _decorate(
            str(raw.get("code", "")), str(raw.get("name", "")), MARKET_A
        )
        if not item.get("code") and not item.get("name"):
            continue
        if market_filter and item.get("market") != market_filter:
            continue
        rank = _rank(item, ql)
        if rank is None:
            continue
        out = {
            "code": str(item.get("code", "")),
            "name": str(item.get("name", "")),
            "market": str(item.get("market") or MARKET_A),
        }
        hits.append((rank, len(out["name"]), MARKET_PRIORITY.get(out["market"], 9), out))
    hits.sort(key=lambda x: (x[0], x[1], x[2]))
    return [h[3] for h in hits[:limit]]
