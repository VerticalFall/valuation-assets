# -*- coding: utf-8 -*-
"""Unix 5 段 cron → APScheduler CronTrigger（修正 day_of_week 星期语义差异）。

APScheduler 3.x 的 ``CronTrigger.from_crontab`` 直接复用其自身 day_of_week 解析：
数字 **0=周一**（0=mon … 6=sun）。而 Unix crontab 的星期字段语义为
**0/7=周日、1=周一 … 6=周六**。两者混用会把 ``1-5`` 解释成“周二–周六”：
周一被跳过、周六空跑（由交易日守卫兜底跳过），属于静默错义。

本模块先把 Unix 星期字段（支持 ``*``、单值、逗号列表、范围 ``a-b``、星期名 mon-fri 等）
转换为 APScheduler 语义后再构造 ``CronTrigger``；其余 4 段（分/时/日/月）原样传入。
配置里的原始 cron 字符串保持不变，仅用于人类可读展示（API 继续返回原字符串）。

无法安全转换的 day_of_week（如 ``L``、``*/2``、``fri-mon`` 等）抛 ``ValueError``，
由调用方显式捕获并回退到明确的 ``mon-fri``（记录警告），绝不静默错义。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger("valuationos.cron")

# APScheduler day_of_week 名称：0=周一 … 6=周日
AP_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Unix 星期名称 → Unix 数字（周日=0）
_UNIX_NAME_TO_NUM = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}

# Unix 星期数字 → APScheduler（0=周一 … 6=周日）
_UNIX_NUM_TO_AP = {0: 6, 1: 0, 2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6}


def _parse_dow_value(token: str) -> int:
    """单个星期值（数字 0–7 或三字母名称）→ Unix 星期数字（0–6）。"""
    t = (token or "").strip().lower()
    if not t:
        raise ValueError("day_of_week 含空值")
    if t.isdigit():
        n = int(t)
        if not 0 <= n <= 7:
            raise ValueError(f"day_of_week 数字越界（应为 0–7）：{token!r}")
        return n  # 保留 7 以便范围 5-7 正确展开；最终映射时 7 与 0 同为周日
    if t in _UNIX_NAME_TO_NUM:
        return _UNIX_NAME_TO_NUM[t]
    raise ValueError(f"无法识别的 day_of_week 值：{token!r}（支持 0–7 / sun…sat）")


def convert_unix_dow_to_apscheduler(dow: str) -> str:
    """Unix day_of_week 字段 → APScheduler day_of_week 表达式。

    - ``*`` 原样返回；
    - ``1-5`` → ``mon,tue,wed,thu,fri``；
    - ``0-4`` → ``sun,mon,tue,wed,thu``（Unix 语义，周日至周四）；
    - ``mon-fri`` → ``mon,tue,wed,thu,fri``；
    - 逗号列表逐项转换后取并集（如 ``1,3,5`` → ``mon,wed,fri``）。
    任何无法安全转换的写法抛 ``ValueError``。
    """
    raw = (dow or "").strip()
    if not raw:
        raise ValueError("day_of_week 为空")
    if raw == "*":
        return "*"

    unix_days: set[int] = set()
    for chunk in raw.split(","):
        part = chunk.strip()
        if not part:
            raise ValueError(f"day_of_week 含空项：{raw!r}")
        if "-" in part:
            start_s, _, end_s = part.partition("-")
            if not start_s.strip() or not end_s.strip() or "-" in end_s:
                raise ValueError(f"无法识别的 day_of_week 范围：{part!r}")
            start, end = _parse_dow_value(start_s), _parse_dow_value(end_s)
            if start > end:
                raise ValueError(f"day_of_week 范围起点大于终点：{part!r}")
            unix_days.update(range(start, end + 1))
        else:
            unix_days.add(_parse_dow_value(part))

    ap_days = sorted({_UNIX_NUM_TO_AP[d] for d in unix_days})
    return ",".join(AP_DAY_NAMES[d] for d in ap_days)


def cron_trigger(expr: str, timezone) -> CronTrigger:
    """用 Unix 5 段 cron 表达式构造 APScheduler CronTrigger（星期字段已按 Unix 语义转换）。

    非法表达式（字段数、星期写法、分/时/日/月取值）抛 ``ValueError``，由调用方回退。
    """
    parts = str(expr or "").split()
    if len(parts) != 5:
        raise ValueError(f"cron 需为 5 段（分 时 日 月 周）：{expr!r}")
    minute, hour, day, month, dow = parts
    converted_dow = convert_unix_dow_to_apscheduler(dow)
    try:
        return CronTrigger(
            minute=minute, hour=hour, day=day, month=month,
            day_of_week=converted_dow, timezone=timezone,
        )
    except ValueError:
        raise
    except Exception as exc:  # 其他解析异常也视为非法表达式
        raise ValueError(f"cron 表达式无效：{expr!r}（{exc}）") from exc


_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_hhmm(value: str) -> tuple[int, int]:
    """``HH:MM``（00:00–23:59）→ (hour, minute)；非法抛 ValueError。"""
    m = _HHMM_RE.match(str(value or "").strip())
    if not m:
        raise ValueError(f"时间需为 HH:MM（00:00–23:59）：{value!r}")
    return int(m.group(1)), int(m.group(2))


def hhmm_to_cron(value: str, weekdays: str = "1-5") -> str:
    """``HH:MM`` + 固定星期 → Unix 5 段 cron（“分 时 日 月 周”）。"""
    hour, minute = parse_hhmm(value)
    return f"{minute} {hour} * * {weekdays}"


def format_hhmm(hour: int, minute: int) -> str:
    return f"{int(hour):02d}:{int(minute):02d}"


def cron_hhmm(expr: str) -> tuple[int, int] | None:
    """从只含单值的分/时字段解析 (hour, minute)；复杂写法返回 None（不猜）。"""
    parts = str(expr or "").split()
    if len(parts) != 5:
        return None
    minute_s, hour_s = parts[0], parts[1]
    if not (minute_s.isdigit() and hour_s.isdigit()):
        return None
    minute, hour = int(minute_s), int(hour_s)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def next_fire_times(expr: str, timezone, now: datetime, count: int = 3) -> list[str]:
    """未来 ``count`` 次触发时间（ISO 字符串）；表达式非法返回空列表。"""
    try:
        trigger = cron_trigger(expr, timezone)
    except ValueError:
        return []
    out: list[str] = []
    prev = None
    cursor = now
    for _ in range(int(count)):
        nxt = trigger.get_next_fire_time(prev, cursor)
        if nxt is None:
            break
        out.append(nxt.isoformat(timespec="seconds"))
        prev = nxt
        cursor = nxt
    return out
