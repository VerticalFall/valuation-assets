# -*- coding: utf-8 -*-
"""两市量能抓取：腾讯证券日线为主源，东财仅备用（带熔断）。

主源
- ``ak.index_zh_daily_tx(symbol, start_date, end_date)``：按年分页调用，
  每次请求之间最小间隔 2.5s；akshare 已把 amount 统一为元、volume 统一为股。
- 只输出“两边都有有效 amount”的日期；total = sh + sz（写入前校验）。

备用
- ``ak.index_zh_daily_em``：仅在腾讯某一边整体缺失时尝试；限流/连续断连熔断。
  amount 按东财 push2his 原始口径视为元（本次未能在线复核，已在 summary 注明）。

本模块不做任何文件/DB 写入；纯抓取 + 解析，便于离线单测（可注入 tx_fn/em_fn）。
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("valuationos.volume")
TZ = ZoneInfo("Asia/Shanghai")

BACKFILL_START = "2021-01-01"     # 首次回补起点（5 年）
RECENT_LOOKBACK_DAYS = 60         # 日常增量窗口（自然日）
TX_MIN_INTERVAL_S = 2.5           # 腾讯/东财请求最小间隔（秒）

INDEX_SYMBOLS = (("sh", "sh000001"), ("sz", "sz399001"))


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
class HostThrottle:
    """请求级节流：相邻请求至少间隔 min_interval 秒（默认 2.5s）。"""

    def __init__(self, min_interval: float = TX_MIN_INTERVAL_S,
                 sleep=time.sleep, clock=time.monotonic):
        self.min_interval = max(0.0, float(min_interval))
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self.calls = 0

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            gap = now - self._last
            if gap < self.min_interval:
                self._sleep(self.min_interval - gap)
        self._last = self._clock()
        self.calls += 1


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f  # NaN


def _valid_amount(v) -> float | None:
    f = _num(v)
    if f is None or f <= 0:
        return None
    return f


def _iso_date(v) -> str | None:
    """把 date/datetime/字符串/Timestamp 归一为 YYYY-MM-DD。"""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    # pandas Timestamp / ISO 字符串
    return s[:10] if len(s) >= 10 else None


def split_year_chunks(start: str, end: str) -> list[tuple[str, str]]:
    """把 [start, end]（YYYY-MM-DD 或 YYYYMMDD）按自然年切块（腾讯按年分页）。"""
    def _d(s: str) -> date:
        s = s.replace("-", "")
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))

    a, b = _d(start), _d(end)
    if b < a:
        raise ValueError(f"end {end} 早于 start {start}")
    chunks: list[tuple[str, str]] = []
    for year in range(a.year, b.year + 1):
        lo = max(a, date(year, 1, 1))
        hi = min(b, date(year, 12, 31))
        if lo <= hi:
            chunks.append((lo.strftime("%Y%m%d"), hi.strftime("%Y%m%d")))
    return chunks


def _with_retry(fn, *, attempts: int = 2, base_delay: float = 2.0,
                sleep=time.sleep):
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as err:  # noqa: BLE001 - 数据源异常统一兜底
            last = err
            if i < attempts - 1:
                sleep(base_delay * (2 ** i))
    raise last  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 腾讯解析
# ---------------------------------------------------------------------------
def parse_tx_frame(df) -> dict[str, dict]:
    """解析 akshare index_zh_daily_tx 的 DataFrame → {date: {close, volume, amount}}。

    - amount 无效（None/NaN/<=0）的行丢弃（绝不写 0）；
    - volume/close 缺失保留 None；
    - 同一日期重复时后者覆盖（akshare 已去重，防御性处理）。
    """
    out: dict[str, dict] = {}
    if df is None:
        return out
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        iso = _iso_date(row.get("date"))
        if not iso:
            continue
        amount = _valid_amount(row.get("amount"))
        if amount is None:
            continue
        out[iso] = {
            "close": _num(row.get("close")),
            "volume": _num(row.get("volume")),
            "amount": amount,
        }
    return out


def build_pairs(sh_map: dict[str, dict], sz_map: dict[str, dict],
                *, source: str, fetched_at: str) -> list[dict]:
    """只保留双边都有有效 amount 的日期，并生成落库行（total=sh+sz）。"""
    rows: list[dict] = []
    for iso in sorted(set(sh_map) & set(sz_map)):
        sh, sz = sh_map[iso], sz_map[iso]
        sh_amt, sz_amt = _valid_amount(sh.get("amount")), _valid_amount(sz.get("amount"))
        if sh_amt is None or sz_amt is None:
            continue
        total = sh_amt + sz_amt
        # 校验 total = sh + sz（浮点误差容忍）
        if abs(total - (sh_amt + sz_amt)) > max(1.0, total * 1e-9):
            log.warning("两市成交额校验失败 %s：sh=%s sz=%s total=%s",
                        iso, sh_amt, sz_amt, total)
            continue
        rows.append({
            "date": iso,
            "sh_amount": sh_amt,
            "sz_amount": sz_amt,
            "total_amount": total,
            "sh_volume": _num(sh.get("volume")),
            "sz_volume": _num(sz.get("volume")),
            "sh_close": _num(sh.get("close")),
            "sz_close": _num(sz.get("close")),
            "source": source,
            "fetched_at": fetched_at,
        })
    return rows


def fetch_symbol_tx(symbol: str, start: str, end: str, *,
                    tx_fn, throttle: HostThrottle | None = None) -> dict[str, dict]:
    """腾讯按年分页抓取单一指数（每请求间隔 ≥2.5s）。"""
    throttle = throttle or HostThrottle()
    out: dict[str, dict] = {}
    for chunk_start, chunk_end in split_year_chunks(start, end):
        throttle.wait()
        df = _with_retry(lambda: tx_fn(symbol=symbol, start_date=chunk_start,
                                       end_date=chunk_end))
        out.update(parse_tx_frame(df))
    return out


# ---------------------------------------------------------------------------
# 东财备用（熔断）
# ---------------------------------------------------------------------------
class EmCircuitBreaker:
    """东财备用源熔断：限流/连续断连后本次运行不再尝试。"""

    def __init__(self, trip_after_disconnects: int = 2):
        self.trip_after_disconnects = trip_after_disconnects
        self.tripped = False
        self.reason = ""
        self.consecutive_disconnects = 0

    def allow(self) -> bool:
        return not self.tripped

    def success(self) -> None:
        self.consecutive_disconnects = 0

    def failure(self, err: Exception) -> bool:
        msg = f"{type(err).__name__}: {err}"
        low = msg.lower()
        rate_limited = ("push2ratelimit" in low or "rate limit" in low
                        or "too many requests" in low or "限流" in msg)
        disconnected = ("remotedisconnected" in low or "connection aborted" in low
                        or "remote end closed" in low or "connection reset" in low)
        if disconnected:
            self.consecutive_disconnects += 1
        if rate_limited or (disconnected
                            and self.consecutive_disconnects >= self.trip_after_disconnects):
            if not self.tripped:
                self.tripped = True
                self.reason = msg
        return self.tripped

    def snapshot(self) -> dict:
        return {"tripped": self.tripped, "reason": self.reason}


def parse_em_frame(df) -> dict[str, dict]:
    """东财 index_zh_daily_em 解析（列同腾讯；amount 视为元）。"""
    out: dict[str, dict] = {}
    if df is None:
        return out
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        iso = _iso_date(row.get("date"))
        if not iso:
            continue
        amount = _valid_amount(row.get("amount"))
        if amount is None:
            continue
        out[iso] = {
            "close": _num(row.get("close")),
            "volume": _num(row.get("volume")),
            "amount": amount,
        }
    return out


def fetch_symbol_em(symbol: str, start: str, end: str, *,
                    em_fn, throttle: HostThrottle | None = None) -> dict[str, dict]:
    throttle = throttle or HostThrottle()
    out: dict[str, dict] = {}
    start_s = start.replace("-", "")
    end_s = end.replace("-", "")
    for chunk_start, chunk_end in split_year_chunks(start, end):
        throttle.wait()
        df = _with_retry(lambda: em_fn(symbol=symbol, start_date=chunk_start,
                                       end_date=chunk_end))
        out.update(parse_em_frame(df))
    return out


# ---------------------------------------------------------------------------
# 组合抓取（主 + 备）
# ---------------------------------------------------------------------------
def _ak_fn(*names: str):
    import akshare as ak

    for name in names:
        fn = getattr(ak, name, None)
        if callable(fn):
            return fn
    raise AttributeError(f"akshare 缺少接口：{' / '.join(names)}")


def fetch_range(start: str, end: str, *,
                tx_fn=None, em_fn=None,
                throttle: HostThrottle | None = None,
                include_em_fallback: bool = True) -> dict:
    """抓取 [start, end] 区间两会成交额，返回配对行与质量信息。

    返回：
      rows        配对后的落库行（只有双边有效 amount 的日期）
      source      tx | em | mixed | none
      sh_dates/sz_dates/paired  各边覆盖与配对数量
      errors      [{source, symbol, error}]
      em          熔断器快照（未尝试时为 {tripped: false, reason: ""}）
      fetched_at  Asia/Shanghai ISO 时间
    """
    throttle = throttle or HostThrottle()
    fetched_at = now_iso()
    errors: list[dict] = []
    breaker = EmCircuitBreaker()

    if tx_fn is None:
        try:
            tx_fn = _ak_fn("index_zh_daily_tx")
        except AttributeError:
            tx_fn = None
    if include_em_fallback and em_fn is None:
        try:
            em_fn = _ak_fn("index_zh_daily_em", "index_zh_hist_em")
        except AttributeError:
            em_fn = None

    maps: dict[str, dict[str, dict]] = {"sh": {}, "sz": {}}
    em_used: set[str] = set()
    for side, symbol in INDEX_SYMBOLS:
        ok = False
        if tx_fn is not None:
            try:
                maps[side] = fetch_symbol_tx(symbol, start, end, tx_fn=tx_fn,
                                             throttle=throttle)
                ok = bool(maps[side])
                if not ok:
                    errors.append({"source": "tx", "symbol": symbol,
                                   "error": "返回空数据"})
            except Exception as exc:  # noqa: BLE001
                errors.append({"source": "tx", "symbol": symbol,
                               "error": f"{type(exc).__name__}: {exc}"})
                log.warning("腾讯量能抓取失败 %s：%s", symbol, exc)
        if not ok and em_fn is not None and breaker.allow():
            try:
                maps[side] = fetch_symbol_em(symbol, start, end, em_fn=em_fn,
                                             throttle=throttle)
                if maps[side]:
                    breaker.success()
                    em_used.add(side)
                else:
                    errors.append({"source": "em", "symbol": symbol,
                                   "error": "返回空数据"})
            except Exception as exc:  # noqa: BLE001
                breaker.failure(exc)
                errors.append({"source": "em", "symbol": symbol,
                               "error": f"{type(exc).__name__}: {exc}"})
                log.warning("东财量能备用抓取失败 %s：%s", symbol, exc)
        if not maps[side]:
            # 该边全失败：后续配对会自然为空；记录显式错误
            if not any(e.get("symbol") == symbol for e in errors):
                errors.append({"source": "none", "symbol": symbol,
                               "error": "所有数据源均不可用"})

    source_set = set(em_used)
    if not source_set:
        source = "tx"
    elif len(em_used) == len(INDEX_SYMBOLS):
        source = "em"
    else:
        source = "mixed"
    # 每行 source 以实际使用源为准：有任何一边来自 EM → em（标明备用口径）
    row_source = "em" if em_used else "tx"

    rows = build_pairs(maps["sh"], maps["sz"], source=row_source,
                       fetched_at=fetched_at)
    if not rows and source_set:
        source = "em" if source == "em" else "mixed"
    if not rows and not source_set:
        source = "none"

    return {
        "rows": rows,
        "source": source,
        "sh_dates": len(maps["sh"]),
        "sz_dates": len(maps["sz"]),
        "paired": len(rows),
        "errors": errors,
        "em": breaker.snapshot(),
        "fetched_at": fetched_at,
    }
