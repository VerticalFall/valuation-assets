# -*- coding: utf-8 -*-
"""资讯情报台路由（N1 数据/API）：健康、覆盖、今日速览、按日、feed、digest、
同步、每日总结。

所有 GET 只读本地 SQLite / state.json，不触网；缺失返回 available:false 或空。
digest 返回 Markdown 原文（不渲染 HTML）；前端负责消毒。
2026-12-10 源精简：核心源仅 aihot / trendradar；X-Tweets / FollowBuilders 已删除，
其 feed/digest 一律拒绝；每日精选冻结导入、降为归档（需显式 archive=1 读取）。
2026-12-11 直连改造：AI Hot 官方 API + TrendRadar newsnow 快照；总结独立表。
"""
from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, HTTPException, Query

from ..services import news_brief
from ..services import news_scheduler
from ..services import news_store as store
from ..services import news_sync
from ..services import news_timeline

router = APIRouter(tags=["news"])

REMOVED = set(store.REMOVED_SOURCE_KEYS)
KNOWN = set(store.CORE_SOURCE_KEYS) | set(store.ARCHIVE_SOURCE_KEYS)


def _check_date(value: str | None, field: str = "date") -> str | None:
    if value in (None, ""):
        return None
    try:
        return date_cls.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise HTTPException(400, detail=f"{field} 需为 YYYY-MM-DD") from None


def _check_source(source: str | None, *, archive: bool) -> str | None:
    """校验来源：已删除 → 400；归档需 archive=1；未知 → 400。"""
    if source in (None, ""):
        return None
    if source in REMOVED:
        raise HTTPException(
            400, detail=f"来源已删除：{source}（X-Tweets / FollowBuilders 于 2026-12-10 移除）")
    if source not in KNOWN:
        raise HTTPException(
            400, detail=f"未知来源：{source}；核心源：{', '.join(store.CORE_SOURCE_KEYS)}")
    if source in store.ARCHIVE_SOURCE_KEYS and not archive:
        raise HTTPException(
            400, detail="每日精选已冻结并降为归档；显式读取请加 archive=1")
    return source


@router.get("/news/health")
def news_health():
    """两个核心源的来源健康/新鲜度/缺口 + AI-HOT 适配器状态 + 同步时间。

    归档精选另列（archive，不计健康）；已删除源不再出现；上游 _系统健康 不再透出。
    """
    payload = store.health_payload()
    sched = news_scheduler.scheduler_status()
    payload["sync_running"] = news_sync.is_running()
    payload["last_sync"] = payload.get("last_sync") or store.last_run()
    payload["next_sync"] = sched.get("next_run")
    payload["retry_next_run"] = sched.get("retry_next_run")
    payload["afternoon_next_run"] = sched.get("afternoon_next_run")
    payload["afternoon_retry_next_run"] = sched.get("afternoon_retry_next_run")
    payload["evening_next_run"] = sched.get("evening_next_run")
    payload["summary_next_run"] = sched.get("summary_next_run")
    payload["summary_retry_next_run"] = sched.get("summary_retry_next_run")
    payload["summary_watchdog_next_run"] = sched.get("summary_watchdog_next_run")
    payload["summary_watchdog_enabled"] = sched.get("summary_watchdog_enabled")
    payload["timeline_watchdog_next_run"] = sched.get("timeline_watchdog_next_run")
    payload["timeline_running"] = sched.get("timeline_running")
    payload["news_enabled"] = sched.get("enabled")
    payload["summary_enabled"] = sched.get("summary_enabled")
    return payload


@router.get("/news/coverage")
def news_coverage():
    """每源首末日期、在库天数、缺日列表、覆盖率；核心两源 + 归档精选（标注）。"""
    return store.coverage_payload()


@router.get("/news/today")
def news_today(limit: int = Query(5, ge=1, le=20)):
    """今日速览：优先最新有数据的核心源日期；跨源轮转；无数据 available:false。"""
    return store.today_payload(limit=limit)


@router.get("/news/days")
def news_days(
    from_date: str | None = Query(None, alias="from", description="YYYY-MM-DD；默认 to-365"),
    to_date: str | None = Query(None, alias="to", description="YYYY-MM-DD；默认今天"),
    sources: str | None = Query(
        None, description="逗号分隔；默认 aihot,trendradar；daily_picks 需 archive=1"),
    archive: int = Query(0, ge=0, le=1, description="1=包含归档精选"),
    limit: int = Query(366, ge=1, le=366, description="未指定 from 时的窗口天数"),
):
    """按日聚合（含缺失日/缺口来源）；支持 from/to（≤366 天）与来源过滤。"""
    f = _check_date(from_date, "from")
    t = _check_date(to_date, "to")
    try:
        return store.days_payload(
            limit=limit, from_date=f, to_date=t, sources=sources,
            archive=bool(archive))
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from None


@router.get("/news/feed")
def news_feed(
    date: str | None = Query(None, description="YYYY-MM-DD"),
    source: str | None = Query(None, description="aihot/trendradar；daily_picks 需 archive=1"),
    q: str | None = Query(None, description="标题/摘要/来源名 LIKE"),
    company_only: int = Query(0, ge=0, le=1),
    archive: int = Query(0, ge=0, le=1, description="1=包含归档精选"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """条目列表 + total/counts；company_only=1 只返回命中已研究公司的条目。"""
    day = _check_date(date)
    src = _check_source(source, archive=bool(archive))
    return store.feed_payload(
        date=day, source=src, q=q, company_only=bool(company_only),
        limit=limit, offset=offset, archive=bool(archive),
    )


def _check_timeline_date(value: str | None, field: str) -> str | None:
    """时间线接口日期校验：非法返回 422（不返回 500）。"""
    if value in (None, ""):
        return None
    try:
        return date_cls.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise HTTPException(422, detail=f"{field} 需为 YYYY-MM-DD") from None


@router.get("/news/timeline/entities")
def news_timeline_entities(include_disabled: int = Query(0, ge=0, le=1)):
    """重大事件时间线：主体词表（默认仅启用的实体；含事件数/最新日）+ 事件类型枚举。"""
    return news_timeline.list_entities_payload(include_disabled=bool(include_disabled))


@router.get("/news/timeline/events")
def news_timeline_events(
    entity: str | None = Query(
        None, description="实体 key（或展示名/别名，如 anthropic / Anthropic / 英伟达）"),
    from_date: str | None = Query(None, alias="from", description="YYYY-MM-DD（含）"),
    to_date: str | None = Query(None, alias="to", description="YYYY-MM-DD（含）"),
    event_type: str | None = Query(
        None, alias="type", description="事件类型 code，可逗号分隔"),
    min_importance: int = Query(
        0, ge=0, le=5, description="最小重要度（0=不过滤；前端默认展示 3）"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """重大事件时间线只读查询：按 date 倒序；未知实体返回空（unknown_entity=true）；
    非法日期/类型/重要度返回 422。"""
    f = _check_timeline_date(from_date, "from")
    t = _check_timeline_date(to_date, "to")
    if f and t and f > t:
        raise HTTPException(422, detail="from 不能晚于 to")
    try:
        return news_timeline.events_payload(
            entity=entity, date_from=f, date_to=t, event_type=event_type,
            min_importance=min_importance, limit=limit, offset=offset)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None


@router.get("/news/timeline/status")
def news_timeline_status(
    day: str | None = Query(
        None, description="YYYY-MM-DD；默认今天（Asia/Shanghai）"),
):
    """重大事件时间线自动更新状态（只读：不写库、不调用模型、不做预检）。

    ``state``：done（已自动更新）/ pending（待更新）/ running（构建中）/
    waiting_summary（等每日总结 llm+ok/degraded）/ failed（有失败主体，见
    last_error）/ disabled / before_window / after_window / no_candidates；
    ``planned_calls`` 为待建主体数（每主体单日 1 批）；``entities_pending``
    只含未建/failed 且有候选的主体（下午刷新改候选哈希不把已 ok 主体算作待建）。
    """
    d = _check_timeline_date(day, "day")
    try:
        payload = news_timeline.status_payload(day=d)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    try:
        sched = news_scheduler.scheduler_status()
    except Exception:  # noqa: BLE001 - 调度状态补充失败不影响只读状态
        sched = {}
    payload["next_watchdog_run"] = sched.get("timeline_watchdog_next_run")
    payload["scheduler_running"] = sched.get("scheduler_running")
    return payload


@router.get("/news/digest/{source}/{date}")
def news_digest(source: str, date: str):
    """完整 digest（Markdown 原文 + 条目 + meta）；已删除/未知/无数据 404。"""
    if source in REMOVED:
        raise HTTPException(
            404, detail=f"来源已删除：{source}（X-Tweets / FollowBuilders 于 2026-12-10 移除）")
    if source not in KNOWN:
        raise HTTPException(404, detail=f"未知来源：{source}")
    day = _check_date(date)
    payload = store.digest_payload(source, day or date)
    if payload is None:
        raise HTTPException(404, detail="该来源在该日期没有资讯数据")
    return payload


@router.get("/news/summary/latest")
def news_summary_latest():
    """最新一条每日总结（含日期/模式/模型/正文/自动数据口径）。"""
    payload = news_brief.latest_payload()
    sched = news_scheduler.scheduler_status()
    payload["next_run"] = sched.get("summary_next_run")
    payload["retry_next_run"] = sched.get("summary_retry_next_run")
    payload["enabled"] = sched.get("summary_enabled")
    return payload


@router.get("/news/summary/status")
def news_summary_status():
    """总结状态：运行中/今日状态/等待或失败原因/上次尝试/就绪/预检/
    下次重试与看门狗时间（只读；不含密钥/堆栈/敏感路径）。"""
    sched = news_scheduler.scheduler_status()
    sync_running = news_sync.is_running()
    payload = news_brief.status_payload(
        sync_running=sync_running, enabled=sched.get("summary_enabled"))
    payload["enabled"] = sched.get("summary_enabled")
    payload["next_run"] = sched.get("summary_next_run")
    payload["retry_next_run"] = sched.get("summary_retry_next_run")
    payload["watchdog_enabled"] = sched.get("summary_watchdog_enabled")
    payload["watchdog_next_run"] = sched.get("summary_watchdog_next_run")
    payload["sync_running"] = sync_running
    payload["require_same_day"] = news_brief.require_same_day_enabled()
    today = payload.get("today")
    if isinstance(today, dict):
        today["next_retry_at"] = sched.get("summary_retry_next_run")
        today["next_watchdog_at"] = sched.get("summary_watchdog_next_run")
    return payload


@router.get("/news/summary/runs")
def news_summary_runs(limit: int = Query(20, ge=1, le=100)):
    """总结运行台账（只读，最新在前）：每次 auto/retry/catch_up/manual/backfill 尝试一条。"""
    runs = news_brief.list_summary_runs(limit)
    return {"runs": runs, "count": len(runs)}


@router.get("/news/summary/history")
def news_summary_history(limit: int = Query(30, ge=1, le=500)):
    """历史总结轻量列表（只读，按日期倒序；不触发生成、不补写未生成日期）。

    v3 起上限 500（覆盖 07-03→12-23 约 172 天历史补生成）；默认 30 向后兼容。
    """
    return news_brief.history_payload(limit)


@router.get("/news/summary/{date}")
def news_summary_date(date: str):
    """指定日期的每日总结；无则 404，日期非法 400。"""
    day = _check_date(date)
    payload = news_brief.date_payload(day or date)
    if payload is None:
        raise HTTPException(404, detail="该日期没有每日总结")
    return payload


@router.post("/news/summary/run", status_code=202)
def news_summary_start(
    date: str | None = Query(None, description="YYYY-MM-DD；默认最新数据日"),
    force: int = Query(
        0, ge=0, le=1,
        description="1=允许覆盖已有模型总结；手动指定历史日期时必须为 1"),
):
    """手动触发每日总结（后台运行）。运行中返回 409。

    双源同日硬规则：手动指定历史日期（非北京今天）须显式 force=1（否则 400 并提示），
    允许按该日可用数据生成（可能跨日，结果在 meta/数据口径中标注）；自动总结仍严格
    执行双源同日。不指定日期的“立即生成”保持既有行为。
    """
    if news_brief.is_running():
        raise HTTPException(409, detail="每日总结已在生成")
    day = _check_date(date)
    if news_brief.manual_force_required(day, bool(force)):
        raise HTTPException(
            400,
            detail=("手动生成历史日期需显式 force=1（将按该日可用数据生成，"
                    "可能跨日，并在 meta/数据口径中标注）；"
                    "自动总结严格执行双源同日硬规则"))
    notice = None
    if day and news_brief.manual_historical(day):
        notice = ("手动指定历史日期：按该日可用数据生成（可能跨日），"
                  "不参与双源同日自动规则；结果以 meta 标注为准")
    news_brief.start_background_generate("manual", day, force=bool(force))
    payload = {"status": "started", "trigger": "manual", "date": day}
    if notice:
        payload["notice"] = notice
    return payload


@router.post("/news/sync", status_code=202)
def news_sync_start():
    """手动触发一次真实同步（后台运行）。运行中返回 409。行为不变。"""
    if news_sync.is_running():
        raise HTTPException(409, detail="资讯同步已在运行")
    news_sync.start_background_sync("manual")
    return {"status": "started", "trigger": "manual"}


@router.get("/news/sync/status")
def news_sync_status():
    """当前/最近同步状态、最近 10 次常规运行台账、仓库与 AI-HOT 状态。

    回补运行（trigger=backfill）单独记账，不出现在常规台账/last_run。
    """
    payload = news_sync.status_payload()
    sched = news_scheduler.scheduler_status()
    payload["next_run"] = sched.get("next_run")
    payload["retry_next_run"] = sched.get("retry_next_run")
    payload["afternoon_next_run"] = sched.get("afternoon_next_run")
    payload["afternoon_retry_next_run"] = sched.get("afternoon_retry_next_run")
    payload["evening_next_run"] = sched.get("evening_next_run")
    payload["summary_next_run"] = sched.get("summary_next_run")
    payload["summary_retry_next_run"] = sched.get("summary_retry_next_run")
    payload["enabled"] = sched.get("enabled")
    return payload
