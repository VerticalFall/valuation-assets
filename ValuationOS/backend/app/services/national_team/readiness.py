# -*- coding: utf-8 -*-
"""国家队“就绪探测”（S4）：16:00/18:30/20:00 轻量只读检查官方份额披露状态。

设计约束（2026-12-11 PM 评审）
- 官方 ETF 份额 16:00 不可得（上交所当日清算后数据约 21:00 后；22:30 稳定）；
  因此 16:00/18:30/20:00 只做“就绪探测”，**不写终版、不覆盖上一日归档**；
- 探测只读本地最近一次官方运行台账（national_team_runs）与交易日历缓存，不触网、
  不启动 refresh.py、不新增官方抓取；判断标准：最近一次官方运行的份额日是否已
  覆盖目标交易日（当日）。UI 可据此显示“待披露（16:00 探测）”。
- 结果写入 ``backend/data/national_team/readiness.json``（原子写，保留最近 50 次
  探测历史），并通过 ``GET /api/national-team/readiness`` 与
  ``/api/national-team/status`` 的 ``readiness`` 字段暴露。
- 若未来改为真实轻量抓取，必须保持只读、单次限流，并在测试中 mock。
"""
from __future__ import annotations

import bisect
import json
import logging
import os
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ...config import DATA_DIR

log = logging.getLogger("valuationos.national_team.readiness")
TZ = ZoneInfo("Asia/Shanghai")

READINESS_FILE = DATA_DIR / "national_team" / "readiness.json"
PROBE_TIMES = ("16:00", "18:30", "20:00")
HISTORY_MAX = 50

_probe_lock = threading.Lock()
_UNSET = object()   # 区分“未传入（去读台账）”与“明确无运行记录（None）”


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 交易日历（只读缓存，不触网；缺失时按工作日近似并标注）
# ---------------------------------------------------------------------------
def _cached_calendar() -> tuple[list[str] | None, bool]:
    """返回 (升序交易日列表, 是否为可靠日历)。不触网。"""
    try:
        from ..leek import calendar as trade_cal

        dates, meta = trade_cal.load_calendar_cached_only()
        if dates:
            return dates, bool(meta.get("ok"))
    except Exception:
        log.debug("读取交易日历缓存失败（按工作日近似）", exc_info=True)
    return None, False


def last_trading_day_cached(now: datetime) -> date:
    dates, _ok = _cached_calendar()
    iso = now.date().isoformat()
    if dates:
        idx = bisect.bisect_right(dates, iso) - 1
        if idx >= 0:
            return date.fromisoformat(dates[idx])
    d = now.date()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def is_trading_day_cached(d: date) -> bool:
    dates, _ok = _cached_calendar()
    if dates is not None:
        return d.isoformat() in set(dates)
    return d.weekday() < 5


# ---------------------------------------------------------------------------
# 评估（纯只读）
# ---------------------------------------------------------------------------
def evaluate(now: datetime | None = None, *, latest_run=_UNSET) -> dict:
    """评估官方份额就绪状态（只读；不触网、不写盘）。

    status：
    - ``ready``：最近一次官方运行的份额日已覆盖目标交易日；
    - ``pending``：目标交易日份额尚未披露（UI 显示“待披露”）；
    - ``no_data``：尚无任何官方运行记录；
    - ``closed``：今天不是交易日（探测只作状态展示）。
    """
    now = now or datetime.now(TZ)
    today = now.date()
    dates, calendar_ok = _cached_calendar()
    trading_today = (today.isoformat() in set(dates)) if dates is not None \
        else today.weekday() < 5
    target = today if trading_today else last_trading_day_cached(now)

    if latest_run is _UNSET:
        try:
            from . import runner

            latest_run = runner.latest_run()
        except Exception:
            log.warning("读取国家队运行台账失败（按无数据处理）", exc_info=True)
            latest_run = None

    share_date = None
    run_id = None
    run_status = None
    if latest_run:
        share_date = (str(latest_run.get("share_date"))
                      if latest_run.get("share_date") else None)
        run_id = latest_run.get("id")
        run_status = latest_run.get("status")

    if not trading_today:
        status = "closed"
        reason = f"今天非交易日；目标份额日 {target.isoformat()}（仅状态展示）"
    elif share_date and share_date >= target.isoformat():
        status = "ready"
        reason = f"官方份额日 {share_date} 已覆盖目标交易日 {target.isoformat()}"
    elif share_date:
        status = "pending"
        reason = (f"待披露：官方份额日 {share_date} 尚未覆盖目标交易日 "
                  f"{target.isoformat()}")
    elif latest_run is None:
        status = "no_data"
        reason = f"尚无官方运行记录；目标交易日 {target.isoformat()} 待披露"
    else:
        status = "pending"
        reason = (f"待披露：最近官方运行（{run_status or 'unknown'}）未写入份额日；"
                  f"目标交易日 {target.isoformat()}")

    return {
        "available": True,
        "status": status,
        "ready": status == "ready",
        "reason": reason,
        "target_date": target.isoformat(),
        "trading_day": trading_today,
        "latest_share_date": share_date,
        "latest_run_id": run_id,
        "latest_run_status": run_status,
        "probe_at": now.isoformat(timespec="seconds"),
        "probe_times": list(PROBE_TIMES),
        "calendar_source": "cache" if calendar_ok else (
            "cache_stale" if dates is not None else "weekday_fallback"),
        "source": "national_team_runs 最近一次官方运行（只读本地台账，不触网）",
        "note": "就绪探测不写终版、不覆盖上一日；官方份额通常 21:00 后披露，"
                "21:30 主跑 / 22:30 重试为正式口径",
    }


# ---------------------------------------------------------------------------
# 状态持久化（原子写；失败只记日志）
# ---------------------------------------------------------------------------
def _read_state() -> dict | None:
    try:
        if not READINESS_FILE.exists():
            return None
        data = json.loads(READINESS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _atomic_write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".readiness-", suffix=".json",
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


def probe_and_record(now: datetime | None = None, *,
                     latest_run=_UNSET) -> dict:
    """执行一次就绪探测并落盘（原子写，历史保留最近 50 条）；返回探测结果。"""
    now = now or datetime.now(TZ)
    with _probe_lock:
        payload = evaluate(now, latest_run=latest_run)
        prev = _read_state() or {}
        history = [h for h in (prev.get("history") or []) if isinstance(h, dict)]
        entry = {
            "probed_at": payload["probe_at"],
            "status": payload["status"],
            "target_date": payload["target_date"],
            "latest_share_date": payload["latest_share_date"],
        }
        history.append(entry)
        out = {
            **payload,
            "updated_at": now_iso(),
            "history": history[-HISTORY_MAX:],
        }
        try:
            _atomic_write(READINESS_FILE, out)
        except Exception:
            log.warning("就绪探测结果写入失败（不影响主流程）", exc_info=True)
        log.info("国家队就绪探测：%s（target=%s，latest_share=%s）",
                 payload["status"], payload["target_date"],
                 payload["latest_share_date"])
        return out


def latest_state() -> dict:
    """最近一次已落盘的探测结果（只读）；无记录时返回 available=false。"""
    state = _read_state()
    if not state:
        return {
            "available": False,
            "status": "not_probed",
            "ready": False,
            "reason": "尚未执行就绪探测（16:00/18:30/20:00 自动执行）",
            "target_date": None,
            "latest_share_date": None,
            "probe_at": None,
            "probe_times": list(PROBE_TIMES),
            "history": [],
        }
    return {**state, "available": True}
