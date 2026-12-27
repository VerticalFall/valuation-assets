# -*- coding: utf-8 -*-
"""深市份额「完整日」判定（纯函数，不联网、不读写文件）。

背景（2026-12 事故）：12-10 深交所全表 79 页只抓到 2 页、5 只目标全部未命中，
旧版 fetch_szse_share.py 仍把当日 key 写进 szse_share.json，build_payload.py
用 max(keys) 选份额日，于是 asof_share_szse 被错标为 12-10、szse_stale 被置 false。

这里集中定义口径，供 fetch_szse_share.py / build_payload.py / refresh.py 共用：
- 完整日：该日缓存里 5 只目标代码全部存在；
- 最近一次抓取（szse_meta.json）若明确未接受（accepted=false）或页未取全，
  且没有旧完整值可保留，则该日不得作为份额日；
- 最近完整命中日 = 从缓存中挑选满足上述条件的最新日期（应为 2026-11-06）。
"""
from __future__ import annotations

WATCH = ["159919", "159845", "159629", "159915", "159977"]
SZSE_PREFIX = "159"


def day_complete(day_map, watch=None) -> bool:
    """该日数据是否包含全部目标代码（值为 None 视为缺失）。"""
    watch = WATCH if watch is None else watch
    if not isinstance(day_map, dict):
        return False
    for code in watch:
        if day_map.get(code) is None:
            return False
    return True


def count_hits(day_map, watch=None) -> int:
    watch = WATCH if watch is None else watch
    if not isinstance(day_map, dict):
        return 0
    return sum(1 for code in watch if day_map.get(code) is not None)


def attempt_rejected(date, meta) -> bool:
    """szse_meta 是否明确否定了该日抓取。

    兼容旧版 meta（无 accepted 字段）：pages_ok=false 视为未接受。
    新版 meta 以 accepted 为准（“缓存里保留了同日旧完整值”时 accepted=true）。
    """
    if not isinstance(meta, dict):
        return False
    if str(meta.get("date") or "") != str(date):
        return False
    accepted = meta.get("accepted")
    if accepted is False:
        return True
    if accepted is True:
        return False
    return meta.get("pages_ok") is False


def day_accepted(date, day_map, meta=None, watch=None) -> bool:
    """该日能否作为深市官方份额日展示（5 只全命中且未被最近一次抓取否定）。"""
    if not day_complete(day_map, watch):
        return False
    return not attempt_rejected(date, meta)


def complete_dates(share, meta=None, watch=None) -> list[str]:
    """缓存中所有可用（完整且未被否定）的份额日，升序。"""
    if not isinstance(share, dict):
        return []
    days = [str(d) for d, v in share.items() if day_accepted(d, v, meta, watch)]
    return sorted(days)


def latest_complete_date(share, meta=None, watch=None) -> str | None:
    """最近完整命中日；没有则返回 None（调用方必须按 stale 处理，不得回退到当日）。"""
    days = complete_dates(share, meta, watch)
    return days[-1] if days else None


def merge_day(cache, date, data, info, watch=None) -> tuple[bool, str]:
    """把一次抓取结果并入缓存（原地修改 cache/info），返回 (accepted, action)。

    - 本次页全 + 5 只全命中 → 写入当日 key，action="written"；
    - 否则不得写入当日 key：若缓存里已有同日完整值则保留（"kept_previous_complete"），
      若只有残缺 key（旧 bug 产物）则删除（"rejected"）。
    """
    watch = WATCH if watch is None else watch
    if not isinstance(cache, dict):
        cache = {}
    date = str(date or "").strip()
    # 日期缺失时不写 key（不能把抓取结果挂在空字符串日期下）
    complete = bool(date) and bool(info.get("pages_ok")) and not (info.get("szse_missing") or [])
    info["attempt_complete"] = complete
    if complete:
        cache.setdefault(str(date), {}).update(data or {})
        action = "written"
    elif day_complete(cache.get(str(date)), watch):
        action = "kept_previous_complete"
    else:
        cache.pop(str(date), None)
        action = "rejected"
    accepted = day_complete(cache.get(str(date)), watch) and (
        complete or action == "kept_previous_complete")
    info["accepted"] = bool(accepted)
    info["cache_action"] = action
    # 合并后缓存中的最近完整命中日（拒绝的残缺 key 已删除）
    info["fallback_asof"] = latest_complete_date(cache, None, watch)
    return bool(accepted), action
