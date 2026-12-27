# -*- coding: utf-8 -*-
"""估值工坊后端配置：路径、模型、调度。配置落盘于 backend/data/config.json。

配置迁移（S1，2026-12-11；v4，2026-12-23）
- ``config_version`` 标记磁盘配置的调度默认值版本；当前为 4（2026-12-23）。
- v1→v2：韭菜主跑 ``leek_cron`` 由 ``10 15 * * 1-5``（15:10）改为
  ``5 15 * * 1-5``（15:05，早版；多档重试由代码实现）。
- v2→v3：资讯由“22:30 主跑 + 23:30 重试”改为“08:20 晨间主跑 + 09:00 重试”，
  新增 15:05 合并主跑 / 15:35 重试、可选晚间二次主跑（默认关闭）与
  每日总结（15:40 生成 / 16:10 重试）。仅把仍“等于旧默认”的字段升级；
  用户自定义值保留；新字段缺失时补齐 v3 默认值。
- v3→v4：早间链路重排为“08:05 采集 + 08:30 同步重试 + 09:00 总结 +
  09:30 总结重试”；仅迁移仍等于 v3 旧默认的四个字段（08:20/09:00/15:40/16:10），
  保留 15:05/15:35 下午同步，保留用户自定义值；新增看门狗开关
  ``news_summary_watchdog_enabled``（缺失时补默认 True）。
- 国家队/红利主跑与重试时间新旧默认一致（21:30/22:30、19:30/20:30），迁移不改变。
- 环境变量覆盖的字段（``NATIONAL_TEAM_*`` / ``NEWS_*``）不迁移、不落盘。
- 迁移写盘前把原文件备份为 ``config.json.bak-YYYYmmdd-HHMMSS``，再用
  ``write_config_atomic`` 临时文件 + ``os.replace`` 原子写入；解析失败不覆盖。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("valuationos.config")

BACKEND_DIR = Path(__file__).resolve().parents[1]      # .../backend
PROJECT_DIR = BACKEND_DIR.parent                        # .../ValuationOS
DATA_DIR = BACKEND_DIR / "data"
CONFIG_FILE = DATA_DIR / "config.json"
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

# 新装/脱离 config.json 时的默认资产根：项目内 ValuationOS\vault（迁移后布局）
# vault/research（研究产物）、vault/library（研究资产）、vault/archive（归档）。
DEFAULT_VAULT = PROJECT_DIR / "vault"

# 新建研究默认值（与 frontend/src/pages/ResearchNew.tsx 的 QUICK_DELIVERABLES 一致）
RESEARCH_MODES = ("quick", "full")
DEFAULT_RESEARCH_MODE = "quick"
DEFAULT_DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘"]

# ---------------------------------------------------------------------------
# 配置版本与迁移表
# ---------------------------------------------------------------------------
CONFIG_VERSION = 4
CONFIG_VERSION_DATE = "2026-12-23"

# v1（2026-12 之前）调度默认值 → v2 默认值。
# 仅当磁盘值仍严格等于旧默认时才迁移；用户自定义值一律保留。
_V1_TO_V2_DEFAULTS = {
    "leek_cron": ("10 15 * * 1-5", "5 15 * * 1-5"),
    "national_team_cron": ("30 21 * * 1-5", "30 21 * * 1-5"),
    "national_team_retry_cron": ("30 22 * * 1-5", "30 22 * * 1-5"),
    "dividend_cron": ("30 19 * * 1-5", "30 19 * * 1-5"),
    "dividend_retry_cron": ("30 20 * * 1-5", "30 20 * * 1-5"),
}

# v2 资讯调度默认值 → v3（晨间 08:20/09:00；下午与总结由新字段承担）。
# 旧字段 news_cron/news_retry_cron 语义改为“晨间主跑/重试”，保留字段名兼容设置 API。
_V2_TO_V3_DEFAULTS = {
    "news_cron": ("30 22 * * *", "20 8 * * *"),
    "news_retry_cron": ("30 23 * * *", "0 9 * * *"),
}

# v3 新增字段默认值（磁盘缺失时补齐；不作为“用户自定义”覆盖）
_V3_NEW_DEFAULTS = {
    "news_afternoon_cron": "5 15 * * *",
    "news_afternoon_retry_cron": "35 15 * * *",
    "news_evening_cron": "",
    "news_summary_enabled": True,
    "news_summary_cron": "40 15 * * *",
    "news_summary_retry_cron": "10 16 * * *",
}

# v3 资讯调度旧默认 → v4（早间 08:05/08:30；总结 09:00/09:30；下午 15:05/15:35 不变）。
# 仅当磁盘值仍严格等于 v3 旧默认时才迁移；用户自定义值一律保留。
_V3_TO_V4_DEFAULTS = {
    "news_cron": ("20 8 * * *", "5 8 * * *"),
    "news_retry_cron": ("0 9 * * *", "30 8 * * *"),
    "news_summary_cron": ("40 15 * * *", "0 9 * * *"),
    "news_summary_retry_cron": ("10 16 * * *", "30 9 * * *"),
}

# v4 新增字段默认值（磁盘缺失时补齐；不作为“用户自定义”覆盖）
_V4_NEW_DEFAULTS = {
    "news_summary_watchdog_enabled": True,
}

# 可被环境变量覆盖的配置字段（覆盖时迁移与保存都不得改写磁盘值）
CONFIG_ENV_FIELDS = {
    "national_team_enabled": "NATIONAL_TEAM_ENABLED",
    "national_team_cron": "NATIONAL_TEAM_CRON",
    "national_team_retry_cron": "NATIONAL_TEAM_RETRY_CRON",
    "national_team_rmse_max": "NATIONAL_TEAM_RMSE_MAX",
    "news_enabled": "NEWS_ENABLED",
    "news_cron": "NEWS_CRON",
    "news_retry_cron": "NEWS_RETRY_CRON",
    "news_afternoon_cron": "NEWS_AFTERNOON_CRON",
    "news_afternoon_retry_cron": "NEWS_AFTERNOON_RETRY_CRON",
    "news_evening_cron": "NEWS_EVENING_CRON",
    "news_summary_enabled": "NEWS_SUMMARY_ENABLED",
    "news_summary_cron": "NEWS_SUMMARY_CRON",
    "news_summary_retry_cron": "NEWS_SUMMARY_RETRY_CRON",
    "news_summary_watchdog_enabled": "NEWS_SUMMARY_WATCHDOG_ENABLED",
    "news_summary_require_same_day": "NEWS_SUMMARY_REQUIRE_SAME_DAY",
}


def env_overridden_fields(env=None, *, env_fields=None) -> set[str]:
    """当前环境变量覆盖的配置字段集合（空字符串视为未设置）。"""
    env = os.environ if env is None else env
    mapping = env_fields if env_fields is not None else CONFIG_ENV_FIELDS
    return {
        field for field, name in mapping.items()
        if env.get(name) not in (None, "")
    }


def _raw_version(raw: dict) -> int:
    try:
        return int(raw.get("config_version") or 1)
    except (TypeError, ValueError):
        return 1


def migrate_config_dict(raw: dict, *, env=None, env_fields=None) -> tuple[dict, dict]:
    """纯函数：返回 (迁移后的配置 dict, 迁移信息)；不读写磁盘、不修改入参。

    信息结构：{from_version, to_version, version_bumped, changed, added, env_skipped}
    - 已是当前版本 → 原样副本，version_bumped=False；
    - 逐级应用 v1→v2→v3→v4；只改仍等于旧默认的字段，用户自定义值保留；
    - 新增字段缺失时补默认值（记为 added），不覆盖已有值；
    - 环境变量覆盖的字段跳过（env_skipped），磁盘值保持不变。
    """
    migrated = dict(raw or {})
    info = {
        "from_version": _raw_version(migrated),
        "to_version": CONFIG_VERSION,
        "version_bumped": False,
        "changed": [],
        "added": [],
        "env_skipped": [],
    }
    if info["from_version"] >= CONFIG_VERSION:
        return migrated, info

    env_set = env_overridden_fields(env, env_fields=env_fields)

    def _apply(steps: dict[str, tuple[str, str]], *, fill_missing: bool = False):
        for field, (old_value, new_value) in steps.items():
            if field in env_set:
                if field not in info["env_skipped"]:
                    info["env_skipped"].append(field)
                continue
            if old_value == new_value:
                continue
            if migrated.get(field) == old_value:
                migrated[field] = new_value
                # 本版本刚补齐的字段随迁移链继续升级时仍记为 added
                if field not in info["added"] and field not in info["changed"]:
                    info["changed"].append(field)
            elif fill_missing and field not in migrated:
                migrated[field] = new_value
                info["added"].append(field)

    def _fill_new_defaults(defaults: dict):
        for field, default in defaults.items():
            if field in env_set:
                if field not in info["env_skipped"]:
                    info["env_skipped"].append(field)
                continue
            if field not in migrated:
                migrated[field] = default
                info["added"].append(field)

    if info["from_version"] < 2:
        _apply(_V1_TO_V2_DEFAULTS)
    if info["from_version"] < 3:
        _apply(_V2_TO_V3_DEFAULTS, fill_missing=True)
        _fill_new_defaults(_V3_NEW_DEFAULTS)
    if info["from_version"] < 4:
        _apply(_V3_TO_V4_DEFAULTS)
        _fill_new_defaults(_V4_NEW_DEFAULTS)

    migrated["config_version"] = CONFIG_VERSION
    info["version_bumped"] = True
    return migrated, info


def _backup_config_file() -> Path | None:
    """迁移写盘前备份：config.json.bak-YYYYmmdd-HHMMSS（重名时追加序号）。"""
    if not CONFIG_FILE.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak-{stamp}")
    i = 1
    while bak.exists():
        bak = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak-{stamp}-{i}")
        i += 1
    bak.write_bytes(CONFIG_FILE.read_bytes())
    return bak


@dataclass
class Settings:
    config_version: int = CONFIG_VERSION  # 磁盘配置调度默认值版本（见 migrate_config_dict）
    vault_root: str = str(DEFAULT_VAULT)
    claude_cmd: str = "claude"
    claude_model: str = ""              # 空 = 跟随本机 Claude CLI 配置
    max_concurrent_research: int = 1
    research_timeout_min: int = 120
    default_research_mode: str = DEFAULT_RESEARCH_MODE
    default_deliverables: list[str] = field(default_factory=lambda: list(DEFAULT_DELIVERABLES))
    ai_provider: str = "local"          # 当前 AI 供应商 id（local = 跟随本机 Claude CLI）
    fast_model: str = ""                # 快速模型（叙事/确认单）；空 = 继承研究模型
    leek_enabled: bool = True
    leek_cron: str = "5 15 * * 1-5"     # 交易日 15:05 早版（多档重试 15:35/16:35/17:35 由代码实现）
    leek_catch_up: bool = True
    leek_llm_enabled: bool = True
    leek_llm_timeout_s: int = 180
    national_team_enabled: bool = True
    national_team_cron: str = "30 21 * * 1-5"        # 工作日 21:30（SSE 份额 18:00~21:00 披露）
    national_team_retry_cron: str = "30 22 * * 1-5"  # 失败/份额未到 → 当晚 22:30 重试一次
    national_team_rmse_max: float = 100.0            # 反推模型 RMSE 门槛（亿元）
    dividend_enabled: bool = True
    dividend_cron: str = "30 19 * * 1-5"             # 工作日 19:30（CSI 日频/估值收盘后）
    dividend_retry_cron: str = "30 20 * * 1-5"       # 主跑失败/未就绪 → 当晚 20:30 重试一次
    # 银行估值（P2）：工作日 16:15 自动行情刷新（默认开、可关）；PB 低分位提示阈值；美股实验池默认关
    bank_refresh_enabled: bool = True
    bank_alert_pb_pct: float = 0.20                  # PB 近 5 年分位 ≤ 该值（0–1 小数）提示
    bank_us_enabled: bool = False                    # 美股实验池（数据源未齐，默认关）
    news_enabled: bool = True
    news_cron: str = "5 8 * * *"                     # 每日 08:05 晨间采集（AI Hot 官方 08:00 发布）
    news_retry_cron: str = "30 8 * * *"              # 每日 08:30 晨间同步重试（按双源数据就绪判定）
    news_afternoon_cron: str = "5 15 * * *"          # 每日 15:05 合并主跑（AI Hot + newsnow 快照；仅刷新资讯）
    news_afternoon_retry_cron: str = "35 15 * * *"   # 每日 15:35 合并重试（仅刷新资讯，不驱动总结）
    news_evening_cron: str = ""                      # 可选晚间二次主跑；空 = 关闭（22:30 不再默认）
    news_summary_enabled: bool = True
    news_summary_cron: str = "0 9 * * *"             # 09:00 每日总结（早间采集之后）
    news_summary_retry_cron: str = "30 9 * * *"      # 09:30 总结一次重试
    news_summary_watchdog_enabled: bool = True       # 09:00–21:00 每 10 分钟看门狗补跑（可关闭）
    news_summary_require_same_day: bool = True       # 双源同日硬规则（False=回退旧的 partial 降级行为）
    backend_port: int = 8770

    # ---- 由 vault_root 派生（新布局：vault/research + vault/library + vault/archive） ----
    @property
    def out_root(self) -> Path:
        """研究产物根（原 06_估值系统 → vault/research）；内部子目录名不变。"""
        return Path(self.vault_root) / "research"

    @property
    def tato_root(self) -> Path:
        """研究资产库（原 大土豆开源最新文件 → vault/library）；内部相对结构不变。"""
        return Path(self.vault_root) / "library"

    @property
    def vault_library_root(self) -> Path:
        """tato_root 的语义别名（vault/library）；API 现有字段名 tato_root 保持不变。"""
        return self.tato_root

    @property
    def buffett_skill_dir(self) -> Path:
        return self.tato_root / "估值skills（持续更新）" / "巴菲特skills-改良版" / "skills" / "buffett"

    @property
    def buffett_history_dir(self) -> Path:
        return self.tato_root / "估值skills（持续更新）" / "巴菲特skills-改良版" / "输出"

    @property
    def leek_spec_dir(self) -> Path:
        return self.tato_root / "韭菜指数-v4（可直接跑）"

    @property
    def dividend_dir(self) -> Path:
        return self.tato_root / "红利专区"

    @property
    def bank_skill_dir(self) -> Path:
        """银行估值技能权威副本（library 内，随 vault 一起管理）。"""
        return self.tato_root / "估值skills（持续更新）" / "银行估值skills" / "bank-research-excel"


_settings: Settings | None = None


def _env_override(base: dict) -> None:
    """国家队/资讯调度可用环境变量覆盖（不改 config.json 既有字段）。"""
    mapping = {
        "national_team_enabled": ("NATIONAL_TEAM_ENABLED", "bool"),
        "national_team_cron": ("NATIONAL_TEAM_CRON", "str"),
        "national_team_retry_cron": ("NATIONAL_TEAM_RETRY_CRON", "str"),
        "national_team_rmse_max": ("NATIONAL_TEAM_RMSE_MAX", "float"),
        "news_enabled": ("NEWS_ENABLED", "bool"),
        "news_cron": ("NEWS_CRON", "str"),
        "news_retry_cron": ("NEWS_RETRY_CRON", "str"),
        "news_afternoon_cron": ("NEWS_AFTERNOON_CRON", "str"),
        "news_afternoon_retry_cron": ("NEWS_AFTERNOON_RETRY_CRON", "str"),
        "news_evening_cron": ("NEWS_EVENING_CRON", "str"),
        "news_summary_enabled": ("NEWS_SUMMARY_ENABLED", "bool"),
        "news_summary_cron": ("NEWS_SUMMARY_CRON", "str"),
        "news_summary_retry_cron": ("NEWS_SUMMARY_RETRY_CRON", "str"),
        "news_summary_watchdog_enabled": ("NEWS_SUMMARY_WATCHDOG_ENABLED", "bool"),
        "news_summary_require_same_day": ("NEWS_SUMMARY_REQUIRE_SAME_DAY", "bool"),
    }
    for field, (env, kind) in mapping.items():
        raw = os.environ.get(env)
        if raw is None or raw == "":
            continue
        try:
            if kind == "bool":
                base[field] = raw.strip().lower() in ("1", "true", "yes", "on")
            elif kind == "float":
                base[field] = float(raw)
            else:
                base[field] = raw.strip()
        except (TypeError, ValueError):
            pass


def _migrate_config_on_disk(raw: dict) -> dict:
    """按版本迁移磁盘配置并原子写回（写前备份）；解析失败/写失败不阻断启动。"""
    try:
        migrated, info = migrate_config_dict(raw)
    except Exception:
        log.warning("配置迁移计算失败，沿用原配置", exc_info=True)
        return raw
    if not info.get("version_bumped"):
        return raw
    try:
        backup = _backup_config_file()
        write_config_atomic(migrated)
        log.info("配置已迁移到 v%s（%s）：字段 %s；环境变量跳过 %s；备份 %s",
                 info["to_version"], CONFIG_VERSION_DATE,
                 info["changed"] or "无", info["env_skipped"] or "无",
                 backup.name if backup else "无原文件")
    except Exception:
        log.warning("配置迁移写盘失败（内存继续使用迁移后值）", exc_info=True)
    return migrated


def load_base_config() -> dict:
    """默认值 + config.json（不含环境变量覆盖），供原子保存使用。

    读取时执行一次带版本号的迁移（仅旧默认字段；用户自定义与环境变量覆盖
    保持不变，news 字段不动）；写盘前备份、原子写入。文件不存在（新装）或
    解析失败时绝不覆盖原文件。
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    base = asdict(Settings())
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
            parse_ok = False
        else:
            parse_ok = isinstance(raw, dict)
        if not isinstance(raw, dict):
            parse_ok = False
            raw = {}
        if parse_ok:
            raw = _migrate_config_on_disk(raw)
        base.update({k: v for k, v in raw.items() if k in base})
    return base


def write_config_atomic(data: dict) -> None:
    """临时文件 + os.replace 原子写 config.json（失败不留半截文件）。"""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".json",
                                    dir=str(CONFIG_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_name, CONFIG_FILE)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def load_settings() -> Settings:
    global _settings
    base = load_base_config()
    _env_override(base)
    _settings = Settings(**base)
    return _settings


def get_settings() -> Settings:
    return _settings or load_settings()


def save_settings(patch: dict) -> Settings:
    """字段级原子保存：基于磁盘原值（不含环境变量覆盖）合并 patch。

    必须从 load_base_config() 出发，否则会把 NATIONAL_TEAM_* 环境变量覆盖值
    误写入 config.json（“假保存”），环境覆盖字段应始终保持只读。
    """
    data = load_base_config()
    for k, v in patch.items():
        if k in data:
            data[k] = v
    write_config_atomic(data)
    return load_settings()


def ensure_dirs() -> None:
    s = get_settings()
    for p in (
        s.out_root,
        s.out_root / "个股研究",
        s.out_root / "韭菜指数",
        s.out_root / "国家队持仓",
        DATA_DIR / "jobs",
        DATA_DIR / "cache",
        DATA_DIR / "national_team",
        DATA_DIR / "national_team" / "logs",
        DATA_DIR / "dividend",
        DATA_DIR / "dividend" / "raw",
        DATA_DIR / "market",
        DATA_DIR / "volume",
        DATA_DIR / "margin",
        DATA_DIR / "macro",
        DATA_DIR / "banks",
        DATA_DIR / "banks" / "cache",
        DATA_DIR / "news",
        DATA_DIR / "news" / "vault",
        DATA_DIR / "news" / "summary",
        DATA_DIR / "news" / "adapter" / "aihot",
        DATA_DIR / "news" / "adapter" / "trendradar",
    ):
        p.mkdir(parents=True, exist_ok=True)
