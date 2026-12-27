# -*- coding: utf-8 -*-
"""收盘点位快照源（M1，15:35）：腾讯/新浪沪深300 日线，严格校验日期与时间。

背景（2026-12-11 PM 评审）
- 中证官方日线/PE 当日行通常 18:00 后才发布，15:00–18:00 只能用行情源拿收盘点位；
- 15:35 任务**只写点位快照**（close/close_as_of/close_source），绝不用 T-1 的
  PE/10Y 重算当日五因子温度；
- 校验：本地时钟必须 ≥ 15:00，且行情数据日期必须等于当日（交易日）；
  两者任一不满足 → 视为不可用（不写 T-1 冒充当日）。

数据源（akshare 薄包装，测试可 monkeypatch；GET 不触网）
- 腾讯：``index_zh_daily_tx(symbol="sh000300")``（兼容旧名 stock_zh_index_daily_tx）
- 新浪：``index_zh_daily_sina(symbol="sh000300")``（兼容旧名 stock_zh_index_daily）
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, time as dtime
from zoneinfo import ZoneInfo

log = logging.getLogger("valuationos.market.quote")
TZ = ZoneInfo("Asia/Shanghai")

INDEX_SYMBOL = "sh000300"
CLOSE_READY_TIME = dtime(15, 0)   # 收盘后（本地时钟）才允许快照

TX_SOURCE = "腾讯日线 index_zh_daily_tx(sh000300)"
SINA_SOURCE = "新浪日线 index_zh_daily_sina(sh000300)"


def _num(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _iso(v) -> str | None:
    if v is None:
        return None
    try:
        if isinstance(v, (datetime, date)):
            return v.date().isoformat() if isinstance(v, datetime) else v.isoformat()
        s = str(v).strip()
        if not s or s.lower() in ("nan", "nat", "none"):
            return None
        return s[:10]
    except Exception:
        return None


def _ak_call(names: tuple[str, ...], **kwargs):
    import akshare as ak

    for name in names:
        fn = getattr(ak, name, None)
        if callable(fn):
            return fn(**kwargs)
    raise AttributeError(f"akshare 缺少接口：{' / '.join(names)}")


def fetch_tx_daily(symbol: str = INDEX_SYMBOL):
    """腾讯沪深300日线（含当日行；15:30 后通常已有收盘价）。"""
    return _ak_call(("index_zh_daily_tx", "stock_zh_index_daily_tx"),
                    symbol=symbol)


def fetch_sina_daily(symbol: str = INDEX_SYMBOL):
    """新浪沪深300日线（备用源）。"""
    return _ak_call(("index_zh_daily_sina", "stock_zh_index_daily"),
                    symbol=symbol)


def parse_daily_close(df) -> dict | None:
    """日线 DataFrame → 最新一行 {date, close}（升序取末行；字段缺失返回 None）。"""
    if df is None or len(df) == 0:
        return None
    latest: dict | None = None
    for _, row in df.iterrows():
        d = _iso(row.get("date", row.get("日期")))
        close = _num(row.get("close", row.get("收盘")))
        if not d or close is None:
            continue
        if latest is None or d > latest["date"]:
            latest = {"date": d, "close": close}
    return latest


def _validate(quote: dict | None, now: datetime) -> tuple[bool, str | None]:
    """校验日期=当日、本地时钟≥15:00；返回 (ok, 失败原因)。"""
    if quote is None:
        return False, "日线为空"
    if now.time() < CLOSE_READY_TIME:
        return False, f"本地时钟 {now.strftime('%H:%M')} 早于 15:00，拒绝收盘快照"
    today = now.date().isoformat()
    if quote.get("date") != today:
        return False, f"数据日 {quote.get('date')} 不是当日 {today}"
    return True, None


def fetch_close_snapshot(now: datetime | None = None) -> dict:
    """拉取并校验沪深300收盘点位（腾讯主源 → 新浪备用）。

    返回 {close, close_as_of, close_source, fetched_at, attempts}；
    两源都不可用/未通过校验时抛 ValueError（附带尝试明细，调用方保留旧快照）。
    """
    now = now or datetime.now(TZ)
    attempts: list[dict] = []
    for source, fn in ((TX_SOURCE, fetch_tx_daily), (SINA_SOURCE, fetch_sina_daily)):
        try:
            quote = parse_daily_close(fn())
            ok, reason = _validate(quote, now)
            attempts.append({
                "source": source,
                "date": (quote or {}).get("date"),
                "close": (quote or {}).get("close"),
                "ok": ok,
                "reason": reason,
            })
            if ok:
                return {
                    "close": quote["close"],
                    "close_as_of": quote["date"],
                    "close_source": source,
                    "fetched_at": now.isoformat(timespec="seconds"),
                    "attempts": attempts,
                }
        except Exception as exc:  # noqa: BLE001 - 单源失败切下一源
            attempts.append({"source": source, "ok": False,
                             "reason": f"{type(exc).__name__}: {exc}"})
            log.warning("收盘点位源失败（%s）：%s", source, exc)
    reasons = "；".join(f"{a['source']}: {a.get('reason')}" for a in attempts)
    raise ValueError(f"沪深300 收盘点位不可用（{reasons or '无尝试'}）")
