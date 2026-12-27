# -*- coding: utf-8 -*-
"""系统路由：健康检查、模块注册、设置（校验/并发即时生效/调度可编辑+热应用）。"""
from __future__ import annotations

import logging
import os
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, HTTPException

from .. import VERSION, config as config_module
from ..config import RESEARCH_MODES, get_settings, load_base_config, save_settings
from ..services import ai_providers, research_jobs
from ..services import dividend_scheduler
from ..services import news_scheduler
from ..services.bank import scheduler as bank_scheduler
from ..services.cron_utils import (
    cron_hhmm, cron_trigger, format_hhmm, hhmm_to_cron,
    next_fire_times, parse_hhmm,
)
from ..services.intake import DELIVERABLE_WHITELIST
from ..services.leek import scheduler as leek_scheduler
from ..services.national_team import scheduler as national_team_scheduler
# 模块清单唯一源在 services/system_map.py（系统地图与 /api/modules 共用一份；group/order 在 MODULE_META）
from ..services.system_map import module_items

log = logging.getLogger("valuationos.system")
TZ = ZoneInfo("Asia/Shanghai")

router = APIRouter(tags=["system"])

# 国家队调度可被这些环境变量覆盖（只按名称检查是否设置，不读取/展示值）
NATIONAL_ENV_NAMES = {
    "enabled": "NATIONAL_TEAM_ENABLED",
    "cron": "NATIONAL_TEAM_CRON",
    "retry_cron": "NATIONAL_TEAM_RETRY_CRON",
    "rmse_max": "NATIONAL_TEAM_RMSE_MAX",
}

# 资讯/总结调度可被这些环境变量覆盖
NEWS_ENV_NAMES = {
    "enabled": "NEWS_ENABLED",
    "time": "NEWS_CRON",
    "retry_time": "NEWS_RETRY_CRON",
    "afternoon_time": "NEWS_AFTERNOON_CRON",
    "afternoon_retry_time": "NEWS_AFTERNOON_RETRY_CRON",
    "evening_time": "NEWS_EVENING_CRON",
    "summary_enabled": "NEWS_SUMMARY_ENABLED",
    "summary_time": "NEWS_SUMMARY_CRON",
    "summary_retry_time": "NEWS_SUMMARY_RETRY_CRON",
    "summary_watchdog_enabled": "NEWS_SUMMARY_WATCHDOG_ENABLED",
}

# 调度任务 → config 字段映射
SCHEDULE_FIELDS = {
    "leek": {
        "enabled": "leek_enabled",
        "time": "leek_cron",
        "retry_time": None,          # 韭菜重试为固定三档（15:35/16:35/17:35，代码实现）
    },
    "national": {
        "enabled": "national_team_enabled",
        "time": "national_team_cron",
        "retry_time": "national_team_retry_cron",
    },
    "dividend": {
        "enabled": "dividend_enabled",
        "time": "dividend_cron",
        "retry_time": "dividend_retry_cron",
    },
    "news": {
        "enabled": "news_enabled",
        "time": "news_cron",
        "retry_time": "news_retry_cron",
        "afternoon_time": "news_afternoon_cron",
        "afternoon_retry_time": "news_afternoon_retry_cron",
        "evening_time": "news_evening_cron",
        "summary_enabled": "news_summary_enabled",
        "summary_time": "news_summary_cron",
        "summary_retry_time": "news_summary_retry_cron",
    },
    # 银行 16:15 自动刷新：时点固定，仅开关可配（bank_refresh_enabled）
    "banks": {
        "enabled": "bank_refresh_enabled",
        "time": None,
        "retry_time": None,
    },
}

# 各任务的星期语义：资讯每日（含周末），其余维持工作日
SCHEDULE_WEEKDAYS = {
    "leek": "1-5",
    "national": "1-5",
    "dividend": "1-5",
    "news": "*",
    "banks": "1-5",
}

DEFAULT_TIMES = {
    "leek": "15:05",
    "national": "21:30",
    "national_retry": "22:30",
    "dividend": "19:30",
    "dividend_retry": "20:30",
    "news": "08:05",
    "news_retry": "08:30",
    "news_afternoon": "15:05",
    "news_afternoon_retry": "15:35",
    "news_summary": "09:00",
    "news_summary_retry": "09:30",
    "banks": "16:15",
}

LEEK_LATEST_MAIN = "15:30"     # 主跑必须早于首档重试（15:35），留出采集时间


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _env_set(name: str) -> bool:
    return os.environ.get(name) not in (None, "")


def _hhmm(expr: str | None, fallback: str) -> str:
    parsed = cron_hhmm(expr or "")
    if parsed is None:
        try:
            h, m = parse_hhmm(fallback)
            return format_hhmm(h, m)
        except ValueError:
            return fallback
    return format_hhmm(*parsed)


def _relation_ok(main_hhmm: str, retry_hhmm: str) -> bool:
    try:
        return parse_hhmm(retry_hhmm) > parse_hhmm(main_hhmm)
    except ValueError:
        return False


def validate_settings_patch(patch: dict) -> dict[str, str]:
    """校验 PUT /settings 的已知字段；返回 {字段: 错误}，空 dict 表示通过。

    未知字段忽略（旧前端兼容）；有任一错误时调用方不得写入任何字段。
    包括 schedules 块（HH:MM、先后顺序、韭菜 <15:50、国家队环境变量只读）。
    """
    errors: dict[str, str] = {}

    if "max_concurrent_research" in patch:
        value = patch["max_concurrent_research"]
        if not _is_int(value) or not (1 <= value <= 4):
            errors["max_concurrent_research"] = "并发上限必须是 1-4 的整数"

    if "research_timeout_min" in patch:
        value = patch["research_timeout_min"]
        if not _is_int(value) or not (10 <= value <= 600):
            errors["research_timeout_min"] = "研究超时必须是 10-600 分钟的整数"

    if "default_research_mode" in patch:
        if patch["default_research_mode"] not in RESEARCH_MODES:
            errors["default_research_mode"] = "默认研究模式必须是 quick 或 full"

    if "default_deliverables" in patch:
        value = patch["default_deliverables"]
        if not isinstance(value, list) or not value:
            errors["default_deliverables"] = "默认交付物必须是非空列表"
        else:
            bad = [x for x in value if not isinstance(x, str) or x not in DELIVERABLE_WHITELIST]
            if bad:
                errors["default_deliverables"] = (
                    "默认交付物只能包含：" + "、".join(DELIVERABLE_WHITELIST)
                )

    if "ai_provider" in patch:
        value = patch["ai_provider"]
        if not isinstance(value, str) or not ai_providers.provider_exists(value):
            errors["ai_provider"] = "AI 供应商不存在"

    if "fast_model" in patch and not isinstance(patch["fast_model"], str):
        errors["fast_model"] = "快速模型必须是字符串"

    # 旧字段类型兜底（不改变旧前端 payload 兼容性）
    for field in ("vault_root", "claude_cmd", "claude_model"):
        if field in patch and not isinstance(patch[field], str):
            errors[field] = "必须是字符串"
    if "backend_port" in patch and not _is_int(patch["backend_port"]):
        errors["backend_port"] = "必须是整数"
    for field in ("leek_enabled", "leek_catch_up", "leek_llm_enabled",
                  "national_team_enabled", "dividend_enabled", "news_enabled",
                  "news_summary_enabled", "news_summary_watchdog_enabled",
                  "bank_refresh_enabled", "bank_us_enabled"):
        if field in patch and not isinstance(patch[field], bool):
            errors[field] = "必须是布尔值"
    if "bank_alert_pb_pct" in patch:
        value = patch["bank_alert_pb_pct"]
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not (0.0 <= float(value) <= 1.0)):
            errors["bank_alert_pb_pct"] = "PB 分位阈值必须是 0–1 的小数（如 0.2 表示 20%）"
    for field, env in (("national_team_enabled", "NATIONAL_TEAM_ENABLED"),
                       ("news_enabled", "NEWS_ENABLED"),
                       ("news_summary_enabled", "NEWS_SUMMARY_ENABLED"),
                       ("news_summary_watchdog_enabled",
                        "NEWS_SUMMARY_WATCHDOG_ENABLED")):
        if field in patch and _env_set(env):
            errors[field] = f"被环境变量 {env} 覆盖，只读"

    # 原始 cron 字段：允许旧接口直接设置，但必须合法；被环境变量覆盖时只读
    raw_cron_env = {
        "national_team_cron": "NATIONAL_TEAM_CRON",
        "national_team_retry_cron": "NATIONAL_TEAM_RETRY_CRON",
        "news_cron": "NEWS_CRON",
        "news_retry_cron": "NEWS_RETRY_CRON",
        "news_afternoon_cron": "NEWS_AFTERNOON_CRON",
        "news_afternoon_retry_cron": "NEWS_AFTERNOON_RETRY_CRON",
        "news_evening_cron": "NEWS_EVENING_CRON",
        "news_summary_cron": "NEWS_SUMMARY_CRON",
        "news_summary_retry_cron": "NEWS_SUMMARY_RETRY_CRON",
    }
    for field in ("leek_cron", "national_team_cron", "national_team_retry_cron",
                  "dividend_cron", "dividend_retry_cron",
                  "news_cron", "news_retry_cron",
                  "news_afternoon_cron", "news_afternoon_retry_cron",
                  "news_evening_cron", "news_summary_cron",
                  "news_summary_retry_cron"):
        if field not in patch:
            continue
        env = raw_cron_env.get(field)
        if env and _env_set(env):
            errors[field] = f"被环境变量 {env} 覆盖，只读"
            continue
        if field == "news_evening_cron" and patch[field] in ("", None):
            continue      # 空 = 关闭可选晚间主跑
        try:
            cron_trigger(str(patch[field]), TZ)
        except ValueError:
            errors[field] = "cron 表达式无效"

    _validate_schedules_block(patch.get("schedules"), errors)
    return errors


def _validate_schedules_block(block, errors: dict[str, str]) -> None:
    if block is None:
        return
    if not isinstance(block, dict):
        errors["schedules"] = "必须是对象"
        return
    s = get_settings()
    effective = {
        "leek": {"time": _hhmm(s.leek_cron, DEFAULT_TIMES["leek"]), "retry_time": None},
        "national": {"time": _hhmm(s.national_team_cron, DEFAULT_TIMES["national"]),
                     "retry_time": _hhmm(s.national_team_retry_cron,
                                         DEFAULT_TIMES["national_retry"])},
        "dividend": {"time": _hhmm(s.dividend_cron, DEFAULT_TIMES["dividend"]),
                     "retry_time": _hhmm(s.dividend_retry_cron,
                                         DEFAULT_TIMES["dividend_retry"])},
        "news": {
            "time": _hhmm(s.news_cron, DEFAULT_TIMES["news"]),
            "retry_time": _hhmm(s.news_retry_cron, DEFAULT_TIMES["news_retry"]),
            "afternoon_time": _hhmm(s.news_afternoon_cron,
                                    DEFAULT_TIMES["news_afternoon"]),
            "afternoon_retry_time": _hhmm(
                s.news_afternoon_retry_cron, DEFAULT_TIMES["news_afternoon_retry"]),
            "summary_time": _hhmm(s.news_summary_cron,
                                  DEFAULT_TIMES["news_summary"]),
            "summary_retry_time": _hhmm(
                s.news_summary_retry_cron, DEFAULT_TIMES["news_summary_retry"]),
            "evening_time": (_hhmm(s.news_evening_cron, "")
                             if str(s.news_evening_cron or "").strip() else ""),
        },
        "banks": {"time": DEFAULT_TIMES["banks"], "retry_time": None},
    }
    env_for = {
        "leek": {},
        "national": {
            "enabled": "NATIONAL_TEAM_ENABLED",
            "time": "NATIONAL_TEAM_CRON",
            "retry_time": "NATIONAL_TEAM_RETRY_CRON",
        },
        "dividend": {},
        "news": NEWS_ENV_NAMES,
        "banks": {},
    }
    for task in ("leek", "national", "dividend", "news", "banks"):
        cfg = block.get(task)
        if cfg is None:
            continue
        if not isinstance(cfg, dict):
            errors[f"schedules.{task}"] = "必须是对象"
            continue
        if "enabled" in cfg:
            if not isinstance(cfg["enabled"], bool):
                errors[f"schedules.{task}.enabled"] = "必须是布尔值"
            env = env_for[task].get("enabled")
            if env and _env_set(env):
                errors[f"schedules.{task}.enabled"] = f"被环境变量 {env} 覆盖，只读"
        if "time" in cfg:
            if task == "banks":
                errors["schedules.banks.time"] = "银行刷新时点固定为 16:15，不可修改"
            else:
                try:
                    parse_hhmm(cfg["time"])
                except (ValueError, TypeError) as exc:
                    errors[f"schedules.{task}.time"] = str(exc)
                else:
                    effective[task]["time"] = str(cfg["time"]).strip()
                env = env_for[task].get("time")
                if env and _env_set(env):
                    errors[f"schedules.{task}.time"] = f"被环境变量 {env} 覆盖，只读"
        if "retry_time" in cfg:
            if task == "leek":
                errors["schedules.leek.retry_time"] = (
                    "韭菜重试为固定三档（15:35/16:35/17:35，18:30 截止），不可单独设置")
            elif task == "banks":
                errors["schedules.banks.retry_time"] = "银行刷新无单独重试时间"
            else:
                try:
                    parse_hhmm(cfg["retry_time"])
                except (ValueError, TypeError) as exc:
                    errors[f"schedules.{task}.retry_time"] = str(exc)
                else:
                    effective[task]["retry_time"] = str(cfg["retry_time"]).strip()
                env = env_for[task].get("retry_time")
                if env and _env_set(env):
                    errors[f"schedules.{task}.retry_time"] = (
                        f"被环境变量 {env} 覆盖，只读")

    news_cfg = block.get("news") if isinstance(block.get("news"), dict) else {}
    for key in ("afternoon_time", "afternoon_retry_time",
                "summary_time", "summary_retry_time"):
        if key not in news_cfg:
            continue
        try:
            parse_hhmm(news_cfg[key])
        except (ValueError, TypeError) as exc:
            errors[f"schedules.news.{key}"] = str(exc)
        else:
            effective["news"][key] = str(news_cfg[key]).strip()
        env = NEWS_ENV_NAMES.get(key)
        if env and _env_set(env):
            errors[f"schedules.news.{key}"] = f"被环境变量 {env} 覆盖，只读"
    if "evening_time" in news_cfg:
        raw_evening = news_cfg["evening_time"]
        if raw_evening not in ("", None):
            try:
                parse_hhmm(raw_evening)
            except (ValueError, TypeError) as exc:
                errors["schedules.news.evening_time"] = str(exc)
            else:
                effective["news"]["evening_time"] = str(raw_evening).strip()
        else:
            effective["news"]["evening_time"] = ""
        env = NEWS_ENV_NAMES.get("evening_time")
        if env and _env_set(env):
            errors["schedules.news.evening_time"] = f"被环境变量 {env} 覆盖，只读"
    if "summary_enabled" in news_cfg:
        if not isinstance(news_cfg["summary_enabled"], bool):
            errors["schedules.news.summary_enabled"] = "必须是布尔值"
        env = NEWS_ENV_NAMES.get("summary_enabled")
        if env and _env_set(env):
            errors["schedules.news.summary_enabled"] = f"被环境变量 {env} 覆盖，只读"
    if "summary_watchdog_enabled" in news_cfg:
        if not isinstance(news_cfg["summary_watchdog_enabled"], bool):
            errors["schedules.news.summary_watchdog_enabled"] = "必须是布尔值"
        env = NEWS_ENV_NAMES.get("summary_watchdog_enabled")
        if env and _env_set(env):
            errors["schedules.news.summary_watchdog_enabled"] = (
                f"被环境变量 {env} 覆盖，只读")

    if effective["leek"]["time"] and effective["leek"]["time"] >= LEEK_LATEST_MAIN:
        errors.setdefault("schedules.leek.time",
                          f"韭菜主跑必须早于 {LEEK_LATEST_MAIN}（首档重试 15:35 前）")
    for task in ("national", "dividend", "news"):
        main_t, retry_t = effective[task]["time"], effective[task]["retry_time"]
        if main_t and retry_t and not _relation_ok(main_t, retry_t):
            errors.setdefault(f"schedules.{task}.retry_time",
                              "重试时间必须晚于主跑时间")
    news = effective["news"]
    news_pairs = (
        (news.get("afternoon_time"), news.get("afternoon_retry_time"),
         "schedules.news.afternoon_retry_time", "下午重试必须晚于下午主跑"),
        (news.get("summary_time"), news.get("summary_retry_time"),
         "schedules.news.summary_retry_time", "总结重试必须晚于总结主跑"),
    )
    for main_t, retry_t, field, message in news_pairs:
        if main_t and retry_t and not _relation_ok(main_t, retry_t):
            errors.setdefault(field, message)
    # 每日总结（09:00/09:30）已与下午同步（15:05/15:35）解耦，不再要求晚于下午重试


def _derive_schedule_fields(patch: dict) -> dict:
    """schedules 块 → config 字段（仅限校验通过的调用路径）。"""
    fields: dict = {}
    block = patch.get("schedules")
    if isinstance(block, dict):
        for task, cfg in block.items():
            mapping = SCHEDULE_FIELDS.get(task)
            if not mapping or not isinstance(cfg, dict):
                continue
            weekdays = SCHEDULE_WEEKDAYS.get(task, "1-5")
            if "enabled" in cfg and mapping["enabled"]:
                fields[mapping["enabled"]] = bool(cfg["enabled"])
            for key, field in (
                ("time", mapping.get("time")),
                ("retry_time", mapping.get("retry_time")),
                ("afternoon_time", mapping.get("afternoon_time")),
                ("afternoon_retry_time", mapping.get("afternoon_retry_time")),
                ("summary_time", mapping.get("summary_time")),
                ("summary_retry_time", mapping.get("summary_retry_time")),
            ):
                if not (key in cfg and field):
                    continue
                if task == "leek" and key != "time":
                    continue
                fields[field] = hhmm_to_cron(str(cfg[key]), weekdays=weekdays)
            if task == "news" and "evening_time" in cfg and mapping.get(
                    "evening_time") is not None:
                value = cfg["evening_time"]
                fields[mapping["evening_time"]] = (
                    "" if value in ("", None)
                    else hhmm_to_cron(str(value), weekdays=weekdays))
            if task == "news" and "summary_enabled" in cfg:
                fields["news_summary_enabled"] = bool(cfg["summary_enabled"])
            if task == "news" and "summary_watchdog_enabled" in cfg:
                fields["news_summary_watchdog_enabled"] = bool(
                    cfg["summary_watchdog_enabled"])
    return fields


def _affected_schedulers(patch: dict, derived: dict) -> list[str]:
    tasks: set[str] = set()
    block = patch.get("schedules")
    if isinstance(block, dict):
        tasks.update(t for t in block if t in SCHEDULE_FIELDS)
    for task, mapping in SCHEDULE_FIELDS.items():
        for field in (mapping.get("enabled"), mapping.get("time"),
                      mapping.get("retry_time")):
            if field and field in derived:
                tasks.add(task)
    raw_map = {
        "leek_enabled": "leek", "leek_cron": "leek",
        "national_team_enabled": "national", "national_team_cron": "national",
        "national_team_retry_cron": "national",
        "dividend_enabled": "dividend", "dividend_cron": "dividend",
        "dividend_retry_cron": "dividend",
        "news_enabled": "news", "news_cron": "news", "news_retry_cron": "news",
        "news_afternoon_cron": "news", "news_afternoon_retry_cron": "news",
        "news_evening_cron": "news", "news_summary_enabled": "news",
        "news_summary_cron": "news", "news_summary_retry_cron": "news",
        "news_summary_watchdog_enabled": "news",
        "bank_refresh_enabled": "banks",
    }
    for field in patch:
        if field in raw_map:
            tasks.add(raw_map[field])
    return sorted(tasks)


def _apply_scheduler(task: str) -> None:
    if task == "leek":
        leek_scheduler.apply_schedule()
    elif task == "national":
        national_team_scheduler.apply_schedule()
    elif task == "dividend":
        dividend_scheduler.apply_schedule()
    elif task == "news":
        news_scheduler.apply_schedule()
    elif task == "banks":
        bank_scheduler.apply_schedule()


def _national_team_readonly() -> dict:
    s = get_settings()
    overrides = [
        env for field, env in NATIONAL_ENV_NAMES.items()
        if os.environ.get(env) not in (None, "")
    ]
    return {
        "enabled": s.national_team_enabled,
        "cron": s.national_team_cron,
        "retry_cron": s.national_team_retry_cron,
        "env_overridden": bool(overrides),
        "env_overrides": overrides,
        "editable": False,
    }


# ---------------------------------------------------------------------------
# 调度展示（GET /settings.schedules）
# ---------------------------------------------------------------------------
def _preview(expr: str, now: datetime, count: int = 3) -> list[str]:
    return next_fire_times(expr, TZ, now, count)


def schedules_payload(now: datetime | None = None) -> dict:
    now = now or datetime.now(TZ)
    s = get_settings()
    out: dict = {}

    leek_main = _hhmm(s.leek_cron, DEFAULT_TIMES["leek"])
    leek_tiers = [t.strftime("%H:%M") for t in leek_scheduler.RETRY_TIMES]
    leek_retry = leek_tiers[0] if leek_tiers else None
    leek_preview = _preview(s.leek_cron, now) if s.leek_enabled else []
    out["leek"] = {
        "enabled": s.leek_enabled,
        "time": leek_main,
        "retry_time": leek_retry,
        "retry_times": leek_tiers,
        "retry_window_end": leek_scheduler.RETRY_WINDOW_END.strftime("%H:%M"),
        "next_run": leek_preview[0] if leek_preview else None,
        "next_runs": leek_preview,
        "cron": s.leek_cron,
        "retry_cron": None,
        "retry_next_run": None,
        "retry_next_runs": [],
        "env_overridden": False,
        "env_overrides": [],
        "editable": True,
        "editable_fields": ["enabled", "time"],
        "note": ("15:05 早版主跑；关键数据缺失/降级自动重试 15:35/16:35/17:35，"
                 "18:30 截止，质量达标即停（不可单独设置）"),
    }

    nat_overrides = [env for key, env in NATIONAL_ENV_NAMES.items()
                     if key in ("enabled", "cron", "retry_cron") and _env_set(env)]
    nat_fields = ["enabled", "time", "retry_time"]
    if _env_set(NATIONAL_ENV_NAMES["enabled"]):
        nat_fields.remove("enabled")
    if _env_set(NATIONAL_ENV_NAMES["cron"]):
        nat_fields.remove("time")
    if _env_set(NATIONAL_ENV_NAMES["retry_cron"]):
        nat_fields.remove("retry_time")
    nat_main = _hhmm(s.national_team_cron, DEFAULT_TIMES["national"])
    nat_retry = _hhmm(s.national_team_retry_cron, DEFAULT_TIMES["national_retry"])
    nat_preview = _preview(s.national_team_cron, now) if s.national_team_enabled else []
    nat_retry_preview = _preview(s.national_team_retry_cron, now) \
        if s.national_team_enabled else []
    out["national"] = {
        "enabled": s.national_team_enabled,
        "time": nat_main,
        "retry_time": nat_retry,
        "next_run": nat_preview[0] if nat_preview else None,
        "next_runs": nat_preview,
        "cron": s.national_team_cron,
        "retry_cron": s.national_team_retry_cron,
        "retry_next_run": nat_retry_preview[0] if nat_retry_preview else None,
        "retry_next_runs": nat_retry_preview,
        "env_overridden": bool(nat_overrides),
        "env_overrides": nat_overrides,
        "editable": bool(nat_fields),
        "editable_fields": nat_fields,
    }

    div_main = _hhmm(s.dividend_cron, DEFAULT_TIMES["dividend"])
    div_retry = _hhmm(s.dividend_retry_cron, DEFAULT_TIMES["dividend_retry"])
    div_preview = _preview(s.dividend_cron, now) if s.dividend_enabled else []
    div_retry_preview = _preview(s.dividend_retry_cron, now) \
        if s.dividend_enabled else []
    div_final_preview = _preview("45 22 * * 1-5", now) \
        if s.dividend_enabled else []
    out["dividend"] = {
        "enabled": s.dividend_enabled,
        "time": div_main,
        "retry_time": div_retry,
        "final_time": "22:45",
        "next_run": div_preview[0] if div_preview else None,
        "next_runs": div_preview,
        "cron": s.dividend_cron,
        "retry_cron": s.dividend_retry_cron,
        "retry_next_run": div_retry_preview[0] if div_retry_preview else None,
        "retry_next_runs": div_retry_preview,
        "final_next_run": div_final_preview[0] if div_final_preview else None,
        "env_overridden": False,
        "env_overrides": [],
        "editable": True,
        "editable_fields": ["enabled", "time", "retry_time"],
        "note": "22:45 终版固定时点（紧跟国家队 22:30 份额），当日已成功则去重跳过",
    }

    news_main = _hhmm(s.news_cron, DEFAULT_TIMES["news"])
    news_retry = _hhmm(s.news_retry_cron, DEFAULT_TIMES["news_retry"])
    news_afternoon = _hhmm(s.news_afternoon_cron, DEFAULT_TIMES["news_afternoon"])
    news_afternoon_retry = _hhmm(
        s.news_afternoon_retry_cron, DEFAULT_TIMES["news_afternoon_retry"])
    news_summary_t = _hhmm(s.news_summary_cron, DEFAULT_TIMES["news_summary"])
    news_summary_retry = _hhmm(
        s.news_summary_retry_cron, DEFAULT_TIMES["news_summary_retry"])
    evening_cron = str(s.news_evening_cron or "").strip()
    news_evening = _hhmm(evening_cron, "") if evening_cron else ""
    news_preview = _preview(s.news_cron, now) if s.news_enabled else []
    news_retry_preview = _preview(s.news_retry_cron, now) if s.news_enabled else []
    news_afternoon_preview = _preview(s.news_afternoon_cron, now) \
        if s.news_enabled else []
    news_afternoon_retry_preview = _preview(s.news_afternoon_retry_cron, now) \
        if s.news_enabled else []
    news_evening_preview = _preview(evening_cron, now) \
        if s.news_enabled and evening_cron else []
    summary_preview = _preview(s.news_summary_cron, now) \
        if s.news_enabled and s.news_summary_enabled else []
    summary_retry_preview = _preview(s.news_summary_retry_cron, now) \
        if s.news_enabled and s.news_summary_enabled else []
    news_overrides = [env for env in NEWS_ENV_NAMES.values() if _env_set(env)]
    news_editable = ["enabled", "time", "retry_time", "afternoon_time",
                     "afternoon_retry_time", "evening_time", "summary_enabled",
                     "summary_time", "summary_retry_time",
                     "summary_watchdog_enabled"]
    for key, env in NEWS_ENV_NAMES.items():
        if _env_set(env) and key in news_editable:
            news_editable.remove(key)
    out["news"] = {
        "enabled": s.news_enabled,
        "time": news_main,
        "retry_time": news_retry,
        "afternoon_time": news_afternoon,
        "afternoon_retry_time": news_afternoon_retry,
        "evening_time": news_evening,
        "summary_enabled": s.news_summary_enabled,
        "summary_time": news_summary_t,
        "summary_retry_time": news_summary_retry,
        "summary_watchdog_enabled": bool(
            getattr(s, "news_summary_watchdog_enabled", True)),
        "next_run": news_preview[0] if news_preview else None,
        "next_runs": news_preview,
        "cron": s.news_cron,
        "retry_cron": s.news_retry_cron,
        "retry_next_run": news_retry_preview[0] if news_retry_preview else None,
        "retry_next_runs": news_retry_preview,
        "afternoon_next_run": news_afternoon_preview[0]
        if news_afternoon_preview else None,
        "afternoon_next_runs": news_afternoon_preview,
        "afternoon_retry_next_run": news_afternoon_retry_preview[0]
        if news_afternoon_retry_preview else None,
        "afternoon_retry_next_runs": news_afternoon_retry_preview,
        "evening_next_run": news_evening_preview[0]
        if news_evening_preview else None,
        "evening_next_runs": news_evening_preview,
        "evening_cron": evening_cron,
        "summary_next_run": summary_preview[0] if summary_preview else None,
        "summary_next_runs": summary_preview,
        "summary_retry_next_run": summary_retry_preview[0]
        if summary_retry_preview else None,
        "summary_retry_next_runs": summary_retry_preview,
        "summary_cron": s.news_summary_cron,
        "summary_retry_cron": s.news_summary_retry_cron,
        "afternoon_cron": s.news_afternoon_cron,
        "afternoon_retry_cron": s.news_afternoon_retry_cron,
        "env_overridden": bool(news_overrides),
        "env_overrides": news_overrides,
        "editable": bool(news_editable),
        "editable_fields": news_editable,
        "note": ("资讯每日同步（含周末）：08:05 本日早间采集 / 08:30 同步重试；"
                 "15:05 合并主跑（AI Hot + TrendRadar newsnow 快照）/ 15:35 重试"
                 "（仅刷新资讯，不驱动总结）；晚间二次主跑可选（默认关闭）；"
                 "每日总结 09:00 / 09:30 重试（09:00–21:00 每 10 分钟看门狗补跑，"
                 "21:00 仍无有效输入记 missed）"),
    }
    bank_enabled = bool(s.bank_refresh_enabled)
    bank_preview = _preview(bank_scheduler.SCHEDULE_CRON, now) if bank_enabled else []
    out["banks"] = {
        "enabled": bank_enabled,
        "time": bank_scheduler.SCHEDULE_TIME_TEXT,
        "retry_time": None,
        "next_run": bank_preview[0] if bank_preview else None,
        "next_runs": bank_preview,
        "cron": bank_scheduler.SCHEDULE_CRON,
        "retry_next_run": None,
        "retry_next_runs": [],
        "env_overridden": False,
        "env_overrides": [],
        "editable": True,
        "editable_fields": ["enabled"],
        "note": ("工作日 16:15 自动行情刷新（默认开、可关）；当日已有成功刷新"
                 "（手动/自动/补跑）则去重跳过；启动补跑；时点固定 16:15"),
    }
    return out


def _settings_payload() -> dict:
    s = get_settings()
    payload = asdict(s)
    payload["derived"] = {
        "out_root": str(s.out_root),
        "tato_root": str(s.tato_root),
        "vault_library_root": str(s.vault_library_root),
        "buffett_skill_dir": str(s.buffett_skill_dir),
        "buffett_skill_found": (s.buffett_skill_dir / "SKILL.md").exists(),
        "leek_spec_dir": str(s.leek_spec_dir),
        "leek_spec_found": (s.leek_spec_dir / "SKILL.md").exists(),
        "dividend_dir": str(s.dividend_dir),
        "dividend_found": s.dividend_dir.exists(),
        "bank_skill_dir": str(s.bank_skill_dir),
        "bank_skill_found": (s.bank_skill_dir / "SKILL.md").exists(),
        "vault_found": s.out_root.parent.exists(),
    }
    state = research_jobs.semaphore_state()
    payload["concurrency_effective"] = state["limit"]
    payload["concurrency_pending"] = state["pending"]
    payload["concurrency_running"] = state["running"]
    payload["national_team"] = _national_team_readonly()
    payload["schedules"] = schedules_payload()
    return payload


@router.get("/health")
def health():
    return {"status": "ok", "version": VERSION, "time": datetime.now().isoformat(timespec="seconds")}


@router.get("/modules")
def modules():
    # 旧字段（id/name/seal/path/desc）原样保留，新增侧栏分组 group / 排序 order
    return {"items": module_items()}


@router.get("/settings")
def settings_get():
    return _settings_payload()


@router.put("/settings")
def settings_put(patch: dict = Body(...)):
    """保存设置：字段级校验 + 原子写入 + 调度热应用（失败回滚配置）。

    - schedules 块使用 HH:MM + 工作日，不暴露原始 cron；
    - NATIONAL_TEAM_* 环境变量覆盖的字段只读；
    - 保存后对 leek/national/dividend 的 APScheduler job 重排，无需重启；
      当前正在运行的任务不受影响。
    """
    errors = validate_settings_patch(patch)
    if errors:
        raise HTTPException(
            status_code=400,
            detail={"message": "设置校验失败", "errors": errors},
        )
    schedule_fields = _derive_schedule_fields(patch)
    affected = _affected_schedulers(patch, schedule_fields)
    old_base = load_base_config()
    try:
        saved = save_settings({**patch, **schedule_fields})
    except Exception as exc:
        log.exception("设置原子写入失败")
        raise HTTPException(500, detail={"message": f"配置写入失败：{exc}"}) from None

    try:
        for task in affected:
            _apply_scheduler(task)   # 禁用→stop；启用→start/reschedule
    except Exception as exc:
        log.exception("调度热应用失败，回滚设置")
        try:
            config_module.write_config_atomic(old_base)
            config_module.load_settings()
        except Exception:
            log.exception("设置回滚写入失败")
        for task in affected:
            try:
                _apply_scheduler(task)
            except Exception:
                log.warning("回滚后重新应用 %s 调度失败", task, exc_info=True)
        raise HTTPException(
            500,
            detail={"message": "调度热应用失败，已回滚设置", "error": str(exc)},
        ) from None

    if "ai_provider" in patch:
        ai_providers.set_active(saved.ai_provider)
    if "max_concurrent_research" in patch:
        research_jobs.rebuild_semaphore(saved.max_concurrent_research)
    return _settings_payload()


@router.get("/system/leek-scheduler")
def leek_scheduler_status():
    """韭菜调度/运行只读状态（字段语义见 scheduler.scheduler_status 文档）。

    注意：last_run 为最新报告日期（旧字段，非调度执行时间）；
    真实自动运行看 last_auto_run，手动看 last_manual_run，最新报告看 last_report。
    """
    return leek_scheduler.scheduler_status()
