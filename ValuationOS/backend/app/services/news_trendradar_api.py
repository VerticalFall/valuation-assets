# -*- coding: utf-8 -*-
"""TrendRadar 直连 newsnow 热榜快照（替代 GitHub 仓库桥）。

- 官方 TrendRadar（https://trendradar.sandev.cc）没有公开日报 API；其数据源是
  newsnow（https://github.com/ourongxing/newsnow）的当前热榜接口：
  ``GET https://newsnow.busiyi.world/api/s?id={platform}&latest``。
- 平台 id 严格按 TrendRadar 官方 config 的 11 个来源（见 ``PLATFORMS``）。
- newsnow 公开实例无 SLA、无按天历史；这里只抓“当前快照”，日期取抓取日
  （Asia/Shanghai），**不是官方日报**，无 AI 分析/RSS。
- 需要浏览器 UA；单平台失败不写假数据：部分成功按 partial 入库，全部失败只记
  state（保留上一次快照与旧 digest），由同步台账标 degraded。
- 历史官方日报与 rawdb 补录保留：同日期已有非 newsnow_snapshot 的 digest 时
  一律保护，绝不覆盖。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ..config import BACKEND_DIR
from . import news_store as store
from .news_parse import safe_url

log = logging.getLogger("valuationos.news")
TZ = ZoneInfo("Asia/Shanghai")

NEWSNOW_BASE = "https://newsnow.busiyi.world/api/s"
ATTRIBUTION = ("TrendRadar 官网（https://trendradar.sandev.cc）· "
               "newsnow 公开实例（https://newsnow.busiyi.world）")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/91.0.4472.124 Safari/537.36")
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
    "Cache-Control": "no-cache",
}
TIMEOUT = 10.0
MAX_BYTES = 8 * 1024 * 1024
REQUEST_INTERVAL = 0.5        # 平台间礼貌间隔（秒）
MAX_ITEMS_PER_PLATFORM = 50

# TrendRadar 官方 config（v2.5）platforms 的 11 个来源，顺序保持一致
PLATFORMS: tuple[dict, ...] = (
    {"id": "toutiao", "name": "今日头条"},
    {"id": "baidu", "name": "百度热搜"},
    {"id": "wallstreetcn-hot", "name": "华尔街见闻"},
    {"id": "thepaper", "name": "澎湃新闻"},
    {"id": "bilibili-hot-search", "name": "bilibili 热搜"},
    {"id": "cls-hot", "name": "财联社热门"},
    {"id": "ifeng", "name": "凤凰网"},
    {"id": "tieba", "name": "贴吧"},
    {"id": "weibo", "name": "微博"},
    {"id": "douyin", "name": "抖音"},
    {"id": "zhihu", "name": "知乎"},
)
PLATFORM_BY_ID = {p["id"]: p for p in PLATFORMS}
SNAPSHOT_STATUS = "newsnow_snapshot"


class TrendRadarError(Exception):
    def __init__(self, kind: str, message: str, status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _rel_path(path: Path) -> str:
    try:
        return str(path.relative_to(BACKEND_DIR))
    except ValueError:
        return str(path)


def _http_get_json(url: str, timeout: float = TIMEOUT, opener=None) -> dict:
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise TrendRadarError("schema_error", "响应体超过大小上限")
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        raise TrendRadarError("http_error", f"HTTP {exc.code}",
                              status=exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise TrendRadarError("network_error", f"网络错误：{reason}") from exc
    except TrendRadarError:
        raise
    except Exception as exc:   # noqa: BLE001
        raise TrendRadarError("network_error", f"请求失败：{exc}") from exc
    if status != 200:
        raise TrendRadarError("http_error", f"HTTP {status}", status=status)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrendRadarError("schema_error", f"响应不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise TrendRadarError("schema_error", "响应顶层不是对象")
    return data


def _parse_items(payload: dict, platform: dict) -> list[dict]:
    status = str(payload.get("status") or "").strip().lower()
    if status not in ("success", "cache"):
        raise TrendRadarError("api_status", f"newsnow 状态异常：{status or '空'}")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raise TrendRadarError("schema_error", "缺少 items 数组")
    items: list[dict] = []
    seen: set[str] = set()
    for raw in raw_items:
        if len(items) >= MAX_ITEMS_PER_PLATFORM:
            break
        if not isinstance(raw, dict):
            continue
        title = raw.get("title")
        if isinstance(title, float) or title is None:
            continue
        title = str(title).strip()
        if not title:
            continue
        key = " ".join(title.split())
        if key in seen:
            continue
        seen.add(key)
        url = safe_url(raw.get("url")) or safe_url(raw.get("mobileUrl"))
        items.append({
            "section": platform["name"],
            "title": title,
            "summary": None,
            "url": url,
            "platform": platform["name"],
            "rank": len(items) + 1,
            "published_time": None,
        })
    if not items:
        raise TrendRadarError("empty_items", "该平台无可用条目")
    return items


def fetch_platform(platform: dict, *, timeout: float = TIMEOUT,
                   opener=None) -> dict:
    """抓取单个平台当前热榜；失败抛 TrendRadarError。"""
    pid = platform["id"]
    url = f"{NEWSNOW_BASE}?id={urllib.parse.quote(pid)}&latest"
    payload = _http_get_json(url, timeout=timeout, opener=opener)
    items = _parse_items(payload, platform)
    updated = payload.get("updatedTime")
    return {
        "id": pid,
        "name": platform["name"],
        "status": "ok",
        "items": items,
        "updated_time": updated,
        "error": None,
    }


def fetch_snapshot(*, fetch=None, sleep=None, now: datetime | None = None,
                   platforms=None, timeout: float = TIMEOUT) -> dict:
    """逐平台抓取当前热榜快照；单平台失败记录错误并继续。

    ``fetch`` 可注入 ``(platform_dict) -> dict``（测试/离线）；默认走 newsnow。
    """
    fetch = fetch or (lambda p: fetch_platform(p, timeout=timeout))
    sleep = sleep or time.sleep
    now = now or datetime.now(TZ)
    plist = list(platforms if platforms is not None else PLATFORMS)
    results: list[dict] = []
    for idx, platform in enumerate(plist):
        try:
            res = fetch(platform)
            if not isinstance(res, dict):
                raise TrendRadarError("schema_error", "抓取结果不是对象")
            if res.get("status") != "ok":
                raise TrendRadarError("platform_error",
                                      str(res.get("error") or "平台失败"))
            if not isinstance(res.get("items"), list) or not res["items"]:
                raise TrendRadarError("empty_items", "该平台无可用条目")
            results.append(res)
        except TrendRadarError as exc:
            results.append({
                "id": platform["id"], "name": platform["name"],
                "status": "failed", "items": [], "error": exc.message[:300],
            })
        except Exception as exc:   # noqa: BLE001 - 单平台异常不阻断其他平台
            results.append({
                "id": platform["id"], "name": platform["name"],
                "status": "failed", "items": [],
                "error": f"{type(exc).__name__}: {exc}"[:300],
            })
        if idx < len(plist) - 1:
            try:
                sleep(REQUEST_INTERVAL)
            except Exception:
                pass
    ok = [r for r in results if r["status"] == "ok"]
    failed = [r for r in results if r["status"] != "ok"]
    return {
        "date": now.date().isoformat(),
        "fetched_at": now.isoformat(timespec="seconds"),
        "platforms": results,
        "ok_platforms": len(ok),
        "failed_platforms": len(failed),
        "total_platforms": len(results),
        "item_count": sum(len(r["items"]) for r in ok),
        "errors": [{"id": r["id"], "name": r["name"], "error": r["error"]}
                   for r in failed],
    }


def _md_title(title: str) -> str:
    return title.replace("[", "［").replace("]", "］").replace("\n", " ")


def build_digest(snapshot: dict) -> dict:
    """快照 → digest（标题/正文/条目）；全平台失败抛 TrendRadarError。"""
    if int(snapshot.get("ok_platforms") or 0) <= 0:
        raise TrendRadarError(
            "all_failed", "newsnow 11 个平台全部失败，保留上次快照/不写假数据")
    day = snapshot["date"]
    title = f"TrendRadar 热榜快照 · {day}"
    ok = [r for r in snapshot["platforms"] if r["status"] == "ok"]
    failed = [r for r in snapshot["platforms"] if r["status"] != "ok"]
    item_count = sum(len(r["items"]) for r in ok)
    md: list[str] = [
        f"# 🔥 {title}",
        "",
        "> ⚠️ **newsnow 热榜快照（newsnow_snapshot）**：公开实例当前热榜，"
        "非 TrendRadar 官方日报，无 AI 分析/RSS；日期为本地抓取日。",
        f"> 来源：{ATTRIBUTION} · 平台 {len(ok)}/{snapshot.get('total_platforms')} · "
        f"共 {item_count} 条 · 抓取于 {snapshot.get('fetched_at')}",
        "",
        "## 🔥 热点话题",
        "",
    ]
    if failed:
        md.append("> 缺口：" + "、".join(
            f"{r['name']}（{r.get('error') or '失败'}）" for r in failed))
        md.append("")
    for platform in ok:
        md.append(f"### {platform['name']}")
        md.append("")
        for it in platform["items"]:
            meta = f"{platform['name']} · #{it['rank']}"
            if it.get("url"):
                md.append(f"{it['rank']}. [{_md_title(it['title'])}]({it['url']})  `{meta}`")
            else:
                md.append(f"{it['rank']}. {_md_title(it['title'])}  `{meta}`")
        md.append("")
    md.append("---")
    md.append(
        f"*数据来源：{ATTRIBUTION} · 由 ValuationOS 直连 newsnow 公开实例生成，"
        "仅个人本地阅读；原文版权归原作者。*"
    )
    items = [it for platform in ok for it in platform["items"]]
    return {
        "date": day,
        "title": title,
        "markdown": "\n".join(md).strip() + "\n",
        "items": items,
        "item_count": item_count,
        "partial": bool(failed),
        "failed_platforms": [{"id": r["id"], "name": r["name"],
                              "error": r.get("error")} for r in failed],
    }


def _write_snapshot(day: str, text: str) -> Path:
    """快照写入 adapter/trendradar（历史 vault 文件保持只读，绝不覆盖）。"""
    dest_dir = store.ADAPTER_DIR / "trendradar"
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{day}.md"
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == text:
                return path
        except OSError:
            pass
    fd, tmp = tempfile.mkstemp(prefix=".tr-snap-", suffix=".md",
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


def _update_snapshot_state(**fields) -> dict:
    prev = store.load_state().get("trendradar_snapshot")
    prev = prev if isinstance(prev, dict) else {}
    value = {**prev, **fields}
    store.update_state("trendradar_snapshot", value)
    return value


def run_snapshot(matcher=None, *, fetch=None, sleep=None,
                 now: datetime | None = None) -> dict:
    """抓取并入库 TrendRadar newsnow 快照；失败保留上次数据并记 state。"""
    mode = "live"
    try:
        snapshot = fetch_snapshot(fetch=fetch, sleep=sleep, now=now)
    except Exception as exc:   # noqa: BLE001 - fetch_snapshot 已按平台兜底
        log.warning("TrendRadar 快照抓取异常：%s", exc)
        state = _update_snapshot_state(
            status="failed", checked_at=now_iso(),
            error=f"{type(exc).__name__}: {exc}"[:500])
        return {"status": "failed", "mode": mode, "error": str(exc),
                "state": state, "date": None}

    checked = now_iso()
    if int(snapshot.get("ok_platforms") or 0) <= 0:
        error = "newsnow 11 个平台全部失败"
        state = _update_snapshot_state(
            status="failed", checked_at=checked, error=error,
            failed=snapshot.get("errors"))
        log.warning("TrendRadar 快照全平台失败：%s", snapshot.get("errors"))
        return {"status": "failed", "mode": mode, "error": error,
                "state": state, "date": None, "snapshot": {
                    "ok_platforms": 0, "failed_platforms": snapshot.get(
                        "failed_platforms")}}

    day = snapshot["date"]
    existing = store.digest_meta("trendradar", day)
    if existing and (existing.get("upstream_status") or "") != SNAPSHOT_STATUS:
        # 历史官方日报 / rawdb 补录 / 其它旧稿：只读，绝不覆盖
        state = _update_snapshot_state(
            status="protected", checked_at=checked,
            error="同日已有非快照 digest，已保护不覆盖", date=day)
        log.info("TrendRadar %s 已有非快照 digest，保护不覆盖", day)
        return {"status": "protected", "action": "protected", "date": day,
                "state": state}

    digest = build_digest(snapshot)
    items = []
    for it in digest["items"]:
        it = dict(it)
        text = f"{it['title']}\n{it.get('summary') or ''}"
        it["company_matches"] = matcher.match(text) if matcher is not None else []
        items.append(it)
    path = _write_snapshot(day, digest["markdown"])
    status = "partial" if digest["partial"] else "ok"
    action = store.upsert_digest(
        "trendradar", day, title=digest["title"], body_md=digest["markdown"],
        file_path=_rel_path(path), remote_path=None,
        item_count=digest["item_count"],
        parse_status="partial" if digest["partial"] else "ok",
        upstream_status=SNAPSHOT_STATUS, is_adapter=False, items=items)
    error = None
    if digest["partial"]:
        error = "缺平台：" + "、".join(
            f["name"] for f in digest["failed_platforms"])
    state = _update_snapshot_state(
        status=status, date=day, checked_at=checked,
        last_ok_at=checked, item_count=digest["item_count"],
        ok_platforms=snapshot.get("ok_platforms"),
        failed_platforms=snapshot.get("failed_platforms"),
        failed=digest["failed_platforms"], error=error,
        attribution=ATTRIBUTION, fetched_at=snapshot.get("fetched_at"))
    return {"status": status, "date": day, "items": digest["item_count"],
            "action": action["action"], "partial": digest["partial"],
            "failed_platforms": digest["failed_platforms"], "state": state}
