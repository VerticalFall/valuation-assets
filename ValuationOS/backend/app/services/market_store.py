# -*- coding: utf-8 -*-
"""市场温度快照存储：JSON 快照 / 历史日快照 / 运行记录，全部原子写。

- ``backend/data/market/snapshot.json``：最新完整快照（含五因子/股债利差/顶底标注）；
- ``backend/data/market/close.json``：15:35 收盘点位快照（close/close_as_of/close_source，
  与官方估值日期分离，绝不用 T-1 PE/10Y 重算当日温度）；
- ``backend/data/market/history.json``：每日一条紧凑快照（按 as_of 去重，保留 ≤2000 条）；
- ``backend/data/market/runs.json``：刷新运行记录（≤50 条）。

原则：GET 只读本地文件，不触网、不写库；缺失一律 None，绝不写 0；
快照缺失返回 available=false（不编造）；stale 按交易日/20:30 边界与数据日过旧判断。

API 日期拆分（M2）：
- ``close_as_of/close_source``：点位日期与来源（15:35 行情快照，可先于官方估值）；
- ``valuation_as_of``：五因子温度所用官方日线/PE 的数据日（PE 与温度同日）；
- ``pending_today``：当日（交易日 15:00 后）官方估值尚未更新 → 页面显示“待官方估值”；
- ``bond_yield_as_of``：10Y 国债自己的数据日（可能是 T-1，不冒充实时）。
"""
from __future__ import annotations

import bisect
import json
import os
import tempfile
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ..config import DATA_DIR
from . import market_temp as temp_mod

TZ = ZoneInfo("Asia/Shanghai")
MARKET_DIR = DATA_DIR / "market"
HISTORY_MAX = 2000
RUNS_MAX = 50

CLOSE_READY_TIME = dtime(15, 0)        # 交易日 15:00 后才存在“当日收盘点位”
OFFICIAL_STALE_BOUNDARY = dtime(20, 30)  # 20:30 后官方估值仍未更新 → stale
OFFICIAL_CLOSE_SOURCE = "中证指数 index_hist_csindex(000300)（官方日线，与 PE 同日）"


def _path(name: str) -> Path:
    return MARKET_DIR / name


def ensure_dir() -> None:
    MARKET_DIR.mkdir(parents=True, exist_ok=True)


def atomic_write_json(path: Path, payload) -> None:
    """临时文件 + os.replace 原子写（失败不留半截文件）。"""
    ensure_dir()
    fd, tmp_name = tempfile.mkstemp(prefix=".market-", suffix=".json",
                                    dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def _read_json(path: Path, default):
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# ---------------------------------------------------------------------------
# 快照 + 历史日快照
# ---------------------------------------------------------------------------
def load_snapshot() -> dict | None:
    snap = _read_json(_path("snapshot.json"), None)
    return snap if isinstance(snap, dict) else None


def save_snapshot(snapshot: dict) -> None:
    ensure_dir()
    atomic_write_json(_path("snapshot.json"), snapshot)
    append_history(snapshot)


# ---------------------------------------------------------------------------
# 收盘点位快照（15:35；与官方估值日期分离）
# ---------------------------------------------------------------------------
def load_close_snapshot() -> dict | None:
    snap = _read_json(_path("close.json"), None)
    return snap if isinstance(snap, dict) else None


def save_close_snapshot(payload: dict) -> dict:
    """原子写 close.json；同日覆盖、绝不回退到更旧日期（同日闸门）。"""
    ensure_dir()
    prev = load_close_snapshot()
    prev_date = (prev or {}).get("close_as_of")
    new_date = payload.get("close_as_of")
    if prev_date and new_date and str(new_date) < str(prev_date):
        raise ValueError(
            f"收盘点位日期 {new_date} 早于现有快照 {prev_date}，拒绝回退")
    atomic_write_json(_path("close.json"), payload)
    return payload


# ---------------------------------------------------------------------------
# 交易日历（只读缓存，不触网；缺失时按工作日近似并标注）
# ---------------------------------------------------------------------------
def _cached_calendar() -> list[str] | None:
    try:
        from .leek import calendar as trade_cal

        dates, _meta = trade_cal.load_calendar_cached_only()
        return dates
    except Exception:
        return None


def is_trading_day_cached(d: date) -> bool:
    dates = _cached_calendar()
    if dates is not None:
        return d.isoformat() in set(dates)
    return d.weekday() < 5


def last_trading_day_cached(now: datetime) -> date:
    dates = _cached_calendar()
    iso = now.date().isoformat()
    if dates:
        idx = bisect.bisect_right(dates, iso) - 1
        if idx >= 0:
            return date.fromisoformat(dates[idx])
    d = now.date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def prev_trading_day_cached(d: date) -> date:
    """严格早于 d 的最近交易日（缓存不可用时按工作日近似）。"""
    dates = _cached_calendar()
    if dates:
        idx = bisect.bisect_left(dates, d.isoformat()) - 1
        if idx >= 0:
            return date.fromisoformat(dates[idx])
    x = d - timedelta(days=1)
    while x.weekday() >= 5:
        x -= timedelta(days=1)
    return x


def expected_valuation_day(now: datetime | None = None) -> dict:
    """当前时点“应有官方估值日”（stale 判定用，不触网）。

    - 交易日 20:30 前：官方当日估值通常未发布，应有估值日为前一交易日；
    - 交易日 20:30 后：应有估值日为当日（19:30/20:30 红利钩子兜底后仍未更新即 stale）；
    - 非交易日：应有估值日为最近交易日（周五）。
    """
    now = now or datetime.now(TZ)
    today = now.date()
    last = last_trading_day_cached(now)
    trading_today = is_trading_day_cached(today)
    if trading_today and last == today and now.time() < OFFICIAL_STALE_BOUNDARY:
        return {"date": prev_trading_day_cached(today).isoformat(),
                "boundary": "before_20:30", "trading_day": True}
    return {"date": last.isoformat(),
            "boundary": "after_20:30" if trading_today else "non_trading_day",
            "trading_day": bool(trading_today)}


def pending_state(snap: dict | None, now: datetime | None = None) -> dict:
    """当日官方估值待披露状态（交易日 15:00 后，估值日 < 当日 → pending）。"""
    now = now or datetime.now(TZ)
    today = now.date()
    valuation_as_of = (snap or {}).get("as_of")
    trading_today = is_trading_day_cached(today)
    expected = expected_valuation_day(now)
    pending = bool(
        trading_today
        and now.time() >= CLOSE_READY_TIME
        and (not valuation_as_of or str(valuation_as_of) < today.isoformat())
    )
    reason = None
    if pending:
        boundary_note = ("20:30 后仍未发布将标 stale"
                         if now.time() >= OFFICIAL_STALE_BOUNDARY
                         else "等待 18:40 官方尝试 / 19:30·20:30 红利钩子兜底")
        reason = (f"待官方估值：温度仍为 {valuation_as_of or '无'}，"
                  f"目标 {today.isoformat()}；{boundary_note}")
    return {
        "pending_today": pending,
        "pending_reason": reason,
        "expected_valuation_as_of": expected["date"],
        "valuation_as_of": valuation_as_of,
    }


def load_history() -> list[dict]:
    data = _read_json(_path("history.json"), [])
    return data if isinstance(data, list) else []


def recorded_signal(row: dict | None, now: datetime | None = None) -> dict | None:
    """只接受估值日收盘后、当晚有确切时间的读数。旧版记录不含 recorded_*。"""
    if not isinstance(row, dict):
        return None
    original = "recorded_at" in row or "recorded_temp" in row
    stamp = row.get("recorded_at" if original else "updated_at")
    value = row.get("recorded_temp" if original else "temp")
    if type(value) not in (float, int) or not 0 <= value <= 100:
        return None
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None or (now is not None and when > now):
        return None
    local = when.astimezone(TZ)
    if local.date().isoformat() == row.get("date") and local.time() >= CLOSE_READY_TIME:
        return {"recorded_at": stamp, "recorded_temp": value}
    return None


def append_history(snapshot: dict) -> None:
    """按 as_of 去重追加每日紧凑快照（保留最近 HISTORY_MAX 条）。"""
    if not snapshot.get("as_of"):
        return
    entry = {
        "date": snapshot.get("as_of"),
        "temp": snapshot.get("temp"),
        "close": snapshot.get("close"),
        "pe_ttm": snapshot.get("pe_ttm"),
        "factors": snapshot.get("factors"),
        "bond_yield": snapshot.get("bond_yield"),
        "equity_bond_spread": snapshot.get("equity_bond_spread"),
        "updated_at": snapshot.get("updated_at"),
    }
    history = load_history()
    previous = next((h for h in history if h.get("date") == entry["date"]), None)
    # 同日记录可在之后刷新时被覆盖。另存首次收盘后取得的温度，
    # 避免隔日修订后的值被当作当晚可见信息，或抹去已有的实录样本。
    entry.update(recorded_signal(previous) or recorded_signal(entry) or {})
    hist = [h for h in history if h.get("date") != entry["date"]]
    hist.append(entry)
    hist.sort(key=lambda h: h.get("date") or "")
    hist = hist[-HISTORY_MAX:]
    atomic_write_json(_path("history.json"), hist)


# ---------------------------------------------------------------------------
# 运行记录
# ---------------------------------------------------------------------------
def load_runs() -> list[dict]:
    data = _read_json(_path("runs.json"), [])
    return data if isinstance(data, list) else []


def record_run(run: dict) -> None:
    runs = [r for r in load_runs() if r.get("id") != run.get("id")]
    runs.append(run)
    runs.sort(key=lambda r: r.get("started_at") or "")
    atomic_write_json(_path("runs.json"), runs[-RUNS_MAX:])


def update_run(run_id: str, **fields) -> None:
    runs = load_runs()
    found = False
    for r in runs:
        if r.get("id") == run_id:
            r.update(fields)
            found = True
            break
    if not found:
        runs.append({"id": run_id, **fields})
    runs.sort(key=lambda r: r.get("started_at") or "")
    atomic_write_json(_path("runs.json"), runs[-RUNS_MAX:])


def latest_run() -> dict | None:
    runs = load_runs()
    return runs[-1] if runs else None


def mark_interrupted(reason: str, finished_at: str | None = None) -> int:
    """后端重启：把残留 running 记录标 failed（不删除历史）。"""
    finished_at = finished_at or temp_mod.now_iso()
    runs = load_runs()
    count = 0
    for r in runs:
        if r.get("status") == "running":
            r["status"] = "failed"
            r["error"] = reason
            r["finished_at"] = finished_at
            count += 1
    if count:
        atomic_write_json(_path("runs.json"), runs)
    return count


# ---------------------------------------------------------------------------
# 只读 API 组装
# ---------------------------------------------------------------------------
def _age_days(asof: str | None, ref: date | None = None) -> int | None:
    if not asof:
        return None
    try:
        return ((ref or date.today()) - date.fromisoformat(asof)).days
    except Exception:
        return None


def _missing_payload(notes: list[str] | None = None) -> dict:
    """快照缺失：available=false，所有数值为 None（不写 0）。"""
    return {
        "available": False,
        "as_of": None,
        "updated_at": None,
        "benchmark": {"code": temp_mod.BENCHMARK_CODE,
                      "name": temp_mod.BENCHMARK_NAME,
                      "publisher": temp_mod.BENCHMARK_PUBLISHER},
        "close": None,
        "close_as_of": None,
        "close_source": None,
        "valuation_as_of": None,
        "bond_yield_as_of": None,
        "pending_today": False,
        "pending_reason": None,
        "expected_valuation_as_of": None,
        "pe_ttm": None,
        "temp": None,
        "zone": None,
        "prev_temp": None,
        "temp_20d_ago": None,
        "factors": {k: None for k in temp_mod.WEIGHTS},
        "weights": dict(temp_mod.WEIGHTS_PCT),
        "contributions": {k: None for k in temp_mod.WEIGHTS},
        "series": [],
        "bond_yield": None,
        "bond": {"value": None, "date": None, "stale": True,
                 "source": temp_mod.BOND_SOURCE, "note": "尚无快照"},
        "earnings_yield": None,
        "equity_bond_spread": None,
        "dividend_spreads": {},
        "history_markers": [dict(m) for m in temp_mod.HISTORY_MARKERS],
        "marker_stats": temp_mod.marker_stats(),
        "marker_source": temp_mod.MARKER_SOURCE,
        "marker_note": temp_mod.MARKER_NOTE,
        "reference": dict(temp_mod.SITE_REFERENCE),
        "notes": notes or [
            "尚无市场温度快照：等待 15:35 收盘点位 / 18:40 官方估值尝试 / "
            "红利刷新（工作日 19:30/20:30）或 POST /api/market/refresh",
            "位置标注/研究参考，不构成买卖建议",
        ],
        "source": "本地市场温度快照（尚无数据）",
        "stale": True,
        "stale_reason": "尚无快照",
        "vanes": temp_mod.build_vanes(None, None, None, None),
        "disclaimer": temp_mod.MARKER_DISCLAIMER,
    }


def _apply_date_fields(out: dict, close_snap: dict | None,
                       now: datetime) -> dict:
    """合并 close.json（点位）与官方估值日期，并计算 pending_today。"""
    valuation_as_of = out.get("as_of")
    out["valuation_as_of"] = valuation_as_of
    out["bond_yield_as_of"] = (out.get("bond") or {}).get("date")
    close_date = (close_snap or {}).get("close_as_of")
    if close_snap and close_date and (
            not valuation_as_of or str(close_date) >= str(valuation_as_of)):
        out["close"] = close_snap.get("close")
        out["close_as_of"] = close_date
        out["close_source"] = close_snap.get("close_source")
    else:
        out["close_as_of"] = valuation_as_of
        out["close_source"] = OFFICIAL_CLOSE_SOURCE if valuation_as_of else None
    out.update(pending_state(out, now))
    return out


def public_payload(full: bool = False, now: datetime | None = None) -> dict:
    """GET /api/market/temperature 的只读载荷；按交易日/20:30 边界动态计算 stale。

    - close_as_of/close_source 可先于 valuation_as_of（15:35 点位快照）；
    - pending_today=true 时温度仍为旧估值日（页面显示“待官方估值”）；
    - 20:30 后官方估值仍未更新 → stale（附原因），但绝不写 0/不伪造。
    """
    now = now or datetime.now(TZ)
    close_snap = load_close_snapshot()
    snap = load_snapshot()
    if not snap:
        out = _missing_payload()
        _apply_date_fields(out, close_snap, now)
        out["stale"] = True
        out["stale_reason"] = "尚无快照"
        return out
    out = dict(snap)
    out.pop("_validation_daily", None)
    if not full:
        out.pop("full_series", None)
    if "vanes" not in out:
        # 旧快照兼容：本地只读国家队摘要补齐四大风向标（不触网）
        nt = None
        try:
            from .national_team import payload as nt_payload

            nt = nt_payload.latest_summary()
        except Exception:
            nt = None
        out["vanes"] = temp_mod.build_vanes(
            out.get("pe_ttm"), out.get("factors"), out.get("as_of"), nt)

    _apply_date_fields(out, close_snap, now)
    age = _age_days(out.get("as_of"), ref=now.date())
    expected = expected_valuation_day(now)
    reasons = []
    if out.get("stale_reason"):
        reasons.append(str(out.get("stale_reason")))
    if age is not None and age > temp_mod.STALE_DAYS:
        reasons.append(f"数据日 {out.get('as_of')} 距今 {age} 天未更新")
    stale_by_trading_day = bool(
        out.get("as_of") and str(out["as_of"]) < expected["date"])
    if stale_by_trading_day:
        if expected["boundary"] == "after_20:30":
            reasons.append(
                f"官方估值尚未更新至 {expected['date']}（20:30 后仍未发布）")
        else:
            reasons.append(f"官方估值尚未更新至 {expected['date']}")
    bond = out.get("bond") or {}
    if bond.get("stale"):
        reasons.append("10Y 国债收益率为沿用值（stale）")
    out["stale"] = bool(out.get("stale")) or bool(
        age is not None and age > temp_mod.STALE_DAYS) or stale_by_trading_day
    out["stale_reason"] = "；".join(reasons) or None
    return out


def status_payload(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    snap = load_snapshot()
    close = load_close_snapshot()
    pending = pending_state(snap, now)
    close_date = (close or {}).get("close_as_of") or (snap or {}).get("as_of")
    return {
        "running": False,   # 由 market_refresh 覆盖为实际状态
        "active_run": None,
        "last_run": latest_run(),
        "snapshot_as_of": (snap or {}).get("as_of"),
        "snapshot_updated_at": (snap or {}).get("updated_at"),
        "valuation_as_of": (snap or {}).get("as_of"),
        "close_as_of": close_date,
        "close_source": ((close or {}).get("close_source")
                         or (OFFICIAL_CLOSE_SOURCE if snap else None)),
        "close_snapshot_updated_at": (close or {}).get("fetched_at"),
        "pending_today": pending["pending_today"],
        "pending_reason": pending["pending_reason"],
        "expected_valuation_as_of": pending["expected_valuation_as_of"],
        "schedule": {"close_snapshot": "15:35", "official_attempt": "18:40",
                     "dividend_fallback": "19:30/20:30",
                     "startup_catch_up": "17:30 后"},
        "scheduler": None,
        "note": "15:35 收盘点位快照 → 18:40 官方估值尝试（CSIndex+10Y，同日闸门）"
                "→ 19:30/20:30 红利钩子兜底；不新增独立设置卡",
    }
