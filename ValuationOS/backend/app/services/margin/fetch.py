# -*- coding: utf-8 -*-
"""两市融资余额抓取与回补（交易所官方为主源；金十仅作深市历史骨架）。

数据源（PM 实测，2026-12）
- 沪市：``ak.stock_margin_sse(start_date, end_date)`` 官方区间；
  融资余额单位为元；SSE 偶尔 10s 读超时 → 重试 + 保留旧值。
- 深市最新：``ak.stock_margin_szse(date)`` 官方逐日，融资余额单位为亿元（×1e8 入库）。
- 深市历史：``ak.stock_margin_szse_js()`` 金十历史（元），截至 2026-11-05，
  2023–2025 有缺口；缺口由官方逐日补，最多 80 天/轮，断点续跑。

原则
- 只写有效正数；缺失不写 0；
- 合计由 store 在落库后按“双边同日”重算；
- 官方值优先于金十：重叠日金十值不得覆盖官方值；
- 每轮回补上限 ``SZSE_BACKFILL_MAX_PER_RUN``，state 记录 ``backfill_remaining``。
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger("valuationos.margin")
TZ = ZoneInfo("Asia/Shanghai")

BACKFILL_START = "2021-01-01"           # 首次/5 年回补起点
RECENT_LOOKBACK_DAYS = 60               # 日常 SSE 区间窗口（自然日）
SZSE_BACKFILL_MAX_PER_RUN = 80          # 每轮深市官方逐日补缺上限
SSE_RETRY_ATTEMPTS = 3                  # 首次 + 2 次重试
SSE_RETRY_BASE_DELAY_S = 1.5
SZSE_CALL_INTERVAL_S = 0.2              # 官方逐日调用间隔（礼貌限速）
VALIDATE_OVERLAP_DAYS = 3               # 与官方校验的金十重叠日数量


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return f


def _positive(v) -> float | None:
    f = _num(v)
    if f is None or f <= 0:
        return None
    return f


def _iso_date(v) -> str | None:
    """date/datetime/Timestamp/YYYYMMDD/ISO → YYYY-MM-DD。"""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    if len(s) >= 10 and s[4] in "-/":
        return s[:10].replace("/", "-")
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s[:10] if len(s) >= 10 else None


def _with_retry(fn, *, attempts: int = SSE_RETRY_ATTEMPTS,
                base_delay: float = SSE_RETRY_BASE_DELAY_S,
                sleep=time.sleep):
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as err:  # noqa: BLE001 - 数据源异常统一兜底
            last = err
            if i < attempts - 1:
                sleep(base_delay * (2 ** i))
    raise last  # type: ignore[misc]


def _ak_fn(*names: str):
    import akshare as ak

    for name in names:
        fn = getattr(ak, name, None)
        if callable(fn):
            return fn
    raise AttributeError(f"akshare 缺少接口：{' / '.join(names)}")


def _ymd(iso: str) -> str:
    return iso.replace("-", "")


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def parse_sse_frame(df) -> dict[str, float]:
    """上交所融资余额（元）→ {YYYY-MM-DD: 元}；无效/非正余额丢弃。"""
    out: dict[str, float] = {}
    if df is None:
        return out
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        iso = _iso_date(row.get("信用交易日期") or row.get("date"))
        if not iso:
            continue
        bal = _positive(row.get("融资余额"))
        if bal is None:
            continue
        out[iso] = bal
    return out


def parse_szse_official_frame(df) -> float | None:
    """深交所官方单日返回（亿元）→ 元；无有效值返回 None。"""
    if df is None:
        return None
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        # 官方返回 1 行；兼容列名变化
        bal = _positive(row.get("融资余额") or row.get("融资余额(亿元)")
                        or row.get("szse_fin_balance"))
        if bal is not None:
            return bal * 1e8
    return None


def parse_szse_jin10_frame(df) -> dict[str, float]:
    """金十深市历史融资余额（元）→ {YYYY-MM-DD: 元}。"""
    out: dict[str, float] = {}
    if df is None:
        return out
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        iso = _iso_date(row.get("日期") or row.get("date"))
        if not iso:
            continue
        bal = _positive(row.get("融资余额"))
        if bal is None:
            continue
        out[iso] = bal
    return out


# ---------------------------------------------------------------------------
# 抓取（网络；仅供刷新线程调用）
# ---------------------------------------------------------------------------
def fetch_sse_range(start: str, end: str, *, sse_fn=None) -> dict[str, float]:
    sse_fn = sse_fn or _ak_fn("stock_margin_sse")
    df = sse_fn(start_date=_ymd(start), end_date=_ymd(end))
    return parse_sse_frame(df)


SZSE_HTTP_URL = "http://www.szse.cn/api/report/ShowReport/data"


def parse_szse_http_json(data) -> float | None:
    """深交所官方 ShowReport JSON（HTTP 备用）→ 元。

    结构：[{metadata, data:[{jrrzye: "10,407.71", ...}]}]；单位亿元。
    """
    if isinstance(data, dict):
        data = [data]
    try:
        rows = data[0].get("data") or []
    except (AttributeError, IndexError, TypeError):
        return None
    if not rows:
        return None
    raw = rows[0].get("jrrzye")
    if raw is None:
        return None
    try:
        return _positive(str(raw).replace(",", "")) * 1e8
    except (TypeError, ValueError):
        return None


def _get_szse_json(day: str, http_json_fn=None):
    if http_json_fn is not None:
        return http_json_fn(day)
    import requests

    params = {
        "SHOWTYPE": "JSON",
        "CATALOGID": "1837_xxpl",
        "txtDate": day,
        "tab1PAGENO": "1",
        "random": "0.7425245522795993",
    }
    headers = {
        "Referer": "https://www.szse.cn/disclosure/margin/object/index.html",
        "User-Agent": "Mozilla/5.0",
    }
    resp = requests.get(SZSE_HTTP_URL, params=params, headers=headers,
                        timeout=20)
    resp.raise_for_status()
    return resp.json()


def fetch_szse_official(day: str, *, szse_fn=None,
                        http_json_fn=None) -> float | None:
    """深交所官方逐日融资余额（元）。

    主路径为 akshare HTTPS 接口；HTTPS 被代理/网络阻断时回退到同一官方
    ShowReport API 的 HTTP 入口（数据同源），仍失败返回 None。
    """
    if szse_fn is not None:
        return parse_szse_official_frame(szse_fn(date=_ymd(day)))
    try:
        fn = _ak_fn("stock_margin_szse")
        value = parse_szse_official_frame(fn(date=_ymd(day)))
        if value is not None:
            return value
    except Exception as exc:  # noqa: BLE001 - 回退到官方 HTTP 入口
        log.warning("深交所 HTTPS 接口失败，尝试官方 HTTP 入口：%s", exc)
    try:
        return parse_szse_http_json(_get_szse_json(_ymd(day), http_json_fn))
    except Exception as exc:  # noqa: BLE001
        log.warning("深交所官方 HTTP 入口失败：%s", exc)
        return None


def fetch_szse_jin10(*, js_fn=None) -> dict[str, float]:
    js_fn = js_fn or _ak_fn("stock_margin_szse_js")
    df = js_fn()
    return parse_szse_jin10_frame(df)


def validate_overlap(jin10_map: dict[str, float],
                     official_map: dict[str, float]) -> dict:
    """比较金十与官方重叠日（元）。容忍 1 元或 1e-6 相对误差。"""
    mismatches: list[dict] = []
    checked = 0
    for day, official in official_map.items():
        jv = jin10_map.get(day)
        if jv is None or official is None:
            continue
        checked += 1
        if abs(official - jv) > max(1.0, abs(official) * 1e-6):
            mismatches.append({"date": day, "jin10": jv, "official": official})
    return {"checked": checked, "mismatches": mismatches}


# ---------------------------------------------------------------------------
# 回补编排（并入 volume_refresh 的 margin 阶段；失败隔离）
# ---------------------------------------------------------------------------
def _row(day: str, *, sse=None, szse=None, fetched_at: str) -> dict:
    return {
        "date": day,
        "sse_fin_balance": sse,
        "szse_fin_balance": szse,
        "sse_source": "sse_official" if sse is not None else None,
        "szse_source": "szse_official" if szse is not None else None,
        "fetched_at": fetched_at,
    }


def refresh_margin(mode: str = "auto", *, now: datetime | None = None,
                   sse_fn=None, szse_fn=None, js_fn=None,
                   sleep=time.sleep,
                   szse_interval: float = SZSE_CALL_INTERVAL_S) -> dict:
    """拉取沪市最近区间 + 深市金十历史 + 官方逐日补缺（≤80 天/轮）。

    返回执行摘要（不抛出网络异常；由调用方记入 volume run summary）。
    ``mode="full"`` 或库内无任何融资数据 → 5 年全量；否则最近 60 天。
    """
    from . import store

    now = now or datetime.now(TZ)
    today = now.date()
    today_iso = today.isoformat()
    fetched_at = now_iso()
    errors: list[dict] = []

    try:
        full = mode == "full" or store.count_rows() == 0
    except Exception:
        full = True
    start = BACKFILL_START if full else (
        today - timedelta(days=RECENT_LOOKBACK_DAYS)).isoformat()
    end = today.isoformat()

    # 1) 沪市官方区间（重试 2 次；失败保留旧值）
    sse_map: dict[str, float] = {}
    try:
        sse_map = _with_retry(
            lambda: fetch_sse_range(start, end, sse_fn=sse_fn),
            attempts=SSE_RETRY_ATTEMPTS, sleep=sleep)
        if not sse_map:
            errors.append({"source": "sse_official", "error": "返回空数据"})
    except Exception as exc:  # noqa: BLE001
        errors.append({"source": "sse_official",
                       "error": f"{type(exc).__name__}: {exc}"})
        log.warning("上交所融资余额抓取失败（保留旧值）：%s", exc)
    sse_rows = [_row(d, sse=v, fetched_at=fetched_at)
                for d, v in sorted(sse_map.items())]
    written_sse = store.upsert_daily(sse_rows)

    # 2) 深市金十历史（首次/全量或库内无深市历史时抓取；仅作历史骨架）
    jin10_map: dict[str, float] = {}
    jin_rows: list[dict] = []
    validation: dict | None = None
    need_jin10 = full
    try:
        need_jin10 = need_jin10 or store.count_szse_rows() == 0
    except Exception:
        need_jin10 = True
    if need_jin10:
        try:
            jin10_map = fetch_szse_jin10(js_fn=js_fn)
            jin10_map = {d: v for d, v in jin10_map.items()
                         if BACKFILL_START <= d <= end}
            # 与已入库的官方深市值校验（先读后写）
            existing = store.read_daily()
            official_existing = {
                r["date"]: r["szse_fin_balance"] for r in existing
                if r.get("szse_source") == "szse_official"
                and r.get("szse_fin_balance") is not None
            }
            validation = validate_overlap(jin10_map, official_existing)
            jin_rows = [_row(d, szse=v, fetched_at=fetched_at)
                        for d, v in sorted(jin10_map.items())]
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "szse_jin10",
                           "error": f"{type(exc).__name__}: {exc}"})
            log.warning("金十深市历史抓取失败（保留旧值）：%s", exc)
    written_jin10 = store.upsert_daily(jin_rows)

    # 3) 与官方重叠日校验（金十最后 3 个日期，逐日查官方；差异以官方为准）
    overlap_checked_days = 0
    if jin10_map:
        candidates = [d for d in sorted(jin10_map) if d < today_iso][
            -VALIDATE_OVERLAP_DAYS:]
        official_overlap: dict[str, float] = {}
        for i, day in enumerate(candidates):
            try:
                val = fetch_szse_official(day, szse_fn=szse_fn)
                if val is not None:
                    official_overlap[day] = val
            except Exception as exc:  # noqa: BLE001
                errors.append({"source": "szse_official", "date": day,
                               "error": f"{type(exc).__name__}: {exc}"})
            if i < len(candidates) - 1 and szse_interval:
                sleep(szse_interval)
        overlap_checked_days = len(official_overlap)
        if official_overlap:
            check = validate_overlap(jin10_map, official_overlap)
            if validation is None:
                validation = check
            else:
                validation = {
                    "checked": validation.get("checked", 0) + check["checked"],
                    "mismatches": (validation.get("mismatches") or [])
                    + check["mismatches"],
                }
            if check["mismatches"]:
                log.warning("金十深市与官方重叠日存在差异：%s", check["mismatches"][:3])
            store.upsert_daily([_row(d, szse=v, fetched_at=fetched_at)
                                for d, v in sorted(official_overlap.items())])

    # 4) 深市官方逐日补缺（最新缺口优先；≤80 天/轮，断点续跑）
    missing = store.missing_szse_days(BACKFILL_START)
    missing = sorted(missing, reverse=True)[:SZSE_BACKFILL_MAX_PER_RUN]
    official_rows: list[dict] = []
    batch: list[dict] = []
    written_official = 0
    for i, day in enumerate(missing):
        try:
            val = fetch_szse_official(day, szse_fn=szse_fn)
            if val is not None:
                row = _row(day, szse=val, fetched_at=fetched_at)
                official_rows.append(row)
                batch.append(row)
                if len(batch) >= 10:
                    written_official += store.upsert_daily(batch)
                    batch = []
            else:
                errors.append({"source": "szse_official", "date": day,
                               "error": "返回空数据（未披露/非交易日）"})
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": "szse_official", "date": day,
                           "error": f"{type(exc).__name__}: {exc}"})
        if i < len(missing) - 1 and szse_interval:
            sleep(szse_interval)
    if batch:
        written_official += store.upsert_daily(batch)

    # 5) 健康检查 + state
    try:
        health = store.health(now=now)
    except Exception:
        log.warning("融资健康检查失败", exc_info=True)
        health = {"paired_days": 0, "last_date": None, "missing_recent": [],
                  "backfill_remaining": len(missing), "source_sse": None,
                  "source_szse": None}
    backfill_remaining = health.get("backfill_remaining")
    if backfill_remaining is None:
        backfill_remaining = len(missing)

    prev_state = store.read_state() or {}
    last_validation = validation if validation is not None else prev_state.get(
        "last_validation")
    if last_validation is not None and validation is not None:
        last_validation = {**last_validation, "checked_at": fetched_at,
                           "official_checked_days": overlap_checked_days}

    any_written = (written_sse + written_jin10 + written_official) > 0
    if not any_written and not health.get("paired_days"):
        status = "failed"
    elif errors or backfill_remaining > 0:
        status = "degraded"
    else:
        status = "succeeded"

    outcome = {
        "status": status,
        "mode": "full" if full else "recent",
        "range_start": start,
        "range_end": end,
        "sse_days": len(sse_map),
        "szse_jin10_days": len(jin10_map),
        "szse_official_days": len(official_rows),
        "written_sse": written_sse,
        "written_szse_jin10": written_jin10,
        "written_szse_official": written_official,
        "paired_days": health.get("paired_days"),
        "last_date": health.get("last_date"),
        "sse_last_date": health.get("sse_last_date"),
        "szse_last_date": health.get("szse_last_date"),
        "missing_recent": health.get("missing_recent"),
        "backfill_remaining": backfill_remaining,
        "source_sse": health.get("source_sse"),
        "source_szse": health.get("source_szse"),
        "overlap_validation": last_validation,
        "errors": errors[:10],
        "fetched_at": fetched_at,
        "trigger": mode,
    }
    try:
        store.write_state({
            "updated_at": fetched_at,
            "last_refresh": outcome,
            "backfill_remaining": backfill_remaining,
            "last_validation": last_validation,
        })
    except Exception:
        log.warning("融资 state 写入失败", exc_info=True)
    return outcome
