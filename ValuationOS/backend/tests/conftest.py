# -*- coding: utf-8 -*-
"""测试全局约束：融资阶段默认打桩（离线测试不触网）。

融资专项测试可直接调用 app.services.margin.* 的解析/存储函数；需要真实
refresh_margin 的测试请声明 ``real_margin_refresh`` fixture。
"""
from __future__ import annotations

import pytest

import app.config as app_config
from app.services.margin import fetch as margin_fetch

_REAL_REFRESH_MARGIN = margin_fetch.refresh_margin
_REAL_CONFIG_FILE = app_config.CONFIG_FILE
_ORIGINAL_MIGRATE_ON_DISK = app_config._migrate_config_on_disk


@pytest.fixture(autouse=True)
def _no_live_margin_stage(monkeypatch):
    def _stub(mode: str = "auto", *args, **kwargs) -> dict:
        return {"status": "skipped", "reason": "test-stub", "errors": []}

    monkeypatch.setattr(margin_fetch, "refresh_margin", _stub)
    return _stub


@pytest.fixture(autouse=True)
def _no_real_config_migration(monkeypatch):
    """测试不得迁移/改写真实 backend/data/config.json。

    指向真实配置路径时只读不写（保持内存值）；测试 monkeypatch 到临时文件时
    仍走真实迁移逻辑，确保迁移测试有效。
    """
    def _guarded(raw: dict) -> dict:
        if app_config.CONFIG_FILE == _REAL_CONFIG_FILE:
            return raw
        return _ORIGINAL_MIGRATE_ON_DISK(raw)

    monkeypatch.setattr(app_config, "_migrate_config_on_disk", _guarded)


@pytest.fixture()
def real_margin_refresh(monkeypatch, _no_live_margin_stage):
    """恢复真实的 refresh_margin（供融资回补单元测试使用）。"""
    monkeypatch.setattr(margin_fetch, "refresh_margin", _REAL_REFRESH_MARGIN)
    return _REAL_REFRESH_MARGIN
