# -*- coding: utf-8 -*-
"""估值工坊后端配置：路径、模型、调度。配置落盘于 backend/data/config.json。"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]      # .../backend
PROJECT_DIR = BACKEND_DIR.parent                        # .../ValuationOS
DATA_DIR = BACKEND_DIR / "data"
CONFIG_FILE = DATA_DIR / "config.json"
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

DEFAULT_VAULT = Path(r"C:\Users\user\Documents\Obsidian Vault")


@dataclass
class Settings:
    vault_root: str = str(DEFAULT_VAULT)
    claude_cmd: str = "claude"
    claude_model: str = ""              # 空 = 跟随本机 Claude CLI 配置
    max_concurrent_research: int = 1
    research_timeout_min: int = 120
    leek_enabled: bool = True
    leek_cron: str = "10 15 * * 1-5"
    leek_catch_up: bool = True
    leek_llm_enabled: bool = True
    leek_llm_timeout_s: int = 180
    backend_port: int = 8770

    # ---- 由 vault_root 派生 ----
    @property
    def out_root(self) -> Path:
        return Path(self.vault_root) / "06_估值系统"

    @property
    def tato_root(self) -> Path:
        """大土豆开源最新文件（研究资产包）"""
        return Path(self.vault_root) / "大土豆开源最新文件"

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


_settings: Settings | None = None


def load_settings() -> Settings:
    global _settings
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    base = asdict(Settings())
    if CONFIG_FILE.exists():
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        base.update({k: v for k, v in raw.items() if k in base})
    _settings = Settings(**base)
    return _settings


def get_settings() -> Settings:
    return _settings or load_settings()


def save_settings(patch: dict) -> Settings:
    data = asdict(get_settings())
    for k, v in patch.items():
        if k in data:
            data[k] = v
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_settings()


def ensure_dirs() -> None:
    s = get_settings()
    for p in (
        s.out_root,
        s.out_root / "个股研究",
        s.out_root / "韭菜指数",
        DATA_DIR / "jobs",
        DATA_DIR / "cache",
    ):
        p.mkdir(parents=True, exist_ok=True)
