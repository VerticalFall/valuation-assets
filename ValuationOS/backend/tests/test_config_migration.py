# -*- coding: utf-8 -*-
"""配置迁移（S1/v4）：新装 / 旧默认 / 用户自定义 / 环境变量覆盖。

全部使用 tmp_path 与假环境变量；不读写真实 backend/data/config.json。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import app.config as config


@pytest.fixture()
def cfgfile(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_FILE", path)
    monkeypatch.setattr(config, "_settings", None)
    for name in config.CONFIG_ENV_FIELDS.values():
        monkeypatch.delenv(name, raising=False)
    return path


def _backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(path.name + ".bak-*"))


def test_new_install_uses_v4_defaults_without_writing(cfgfile):
    assert not cfgfile.exists()
    base = config.load_base_config()
    assert base["config_version"] == config.CONFIG_VERSION == 4
    assert base["leek_cron"] == "5 15 * * 1-5"
    assert base["national_team_cron"] == "30 21 * * 1-5"
    assert base["national_team_retry_cron"] == "30 22 * * 1-5"
    assert base["dividend_cron"] == "30 19 * * 1-5"
    assert base["dividend_retry_cron"] == "30 20 * * 1-5"
    # v4 资讯：08:05 采集 / 08:30 同步重试；下午 15:05/15:35；总结 09:00/09:30；晚间默认关闭
    assert base["news_cron"] == "5 8 * * *"
    assert base["news_retry_cron"] == "30 8 * * *"
    assert base["news_afternoon_cron"] == "5 15 * * *"
    assert base["news_afternoon_retry_cron"] == "35 15 * * *"
    assert base["news_evening_cron"] == ""
    assert base["news_summary_enabled"] is True
    assert base["news_summary_cron"] == "0 9 * * *"
    assert base["news_summary_retry_cron"] == "30 9 * * *"
    assert base["news_summary_watchdog_enabled"] is True
    # 新装不主动创建/覆盖配置文件
    assert not cfgfile.exists()
    assert _backups(cfgfile) == []


def test_v1_and_v2_defaults_migrate_with_backup_and_atomic_write(cfgfile):
    old_raw = {
        "vault_root": "D:/custom-vault",
        "research_timeout_min": 90,
        "leek_cron": "10 15 * * 1-5",              # v1 旧默认 → 15:05
        "national_team_cron": "30 21 * * 1-5",     # 新旧一致
        "news_cron": "30 22 * * *",                # v2 旧默认 → 08:20 → 08:05
        "news_retry_cron": "30 23 * * *",          # v2 旧默认 → 09:00 → 08:30
        "unknown_key": {"keep": True},             # 未知字段原样保留
    }
    cfgfile.write_text(json.dumps(old_raw, ensure_ascii=False), encoding="utf-8")

    base = config.load_base_config()
    assert base["leek_cron"] == "5 15 * * 1-5"
    assert base["news_cron"] == "5 8 * * *"
    assert base["news_retry_cron"] == "30 8 * * *"
    assert base["news_afternoon_cron"] == "5 15 * * *"
    assert base["news_afternoon_retry_cron"] == "35 15 * * *"
    assert base["news_summary_cron"] == "0 9 * * *"
    assert base["news_summary_retry_cron"] == "30 9 * * *"
    assert base["news_summary_watchdog_enabled"] is True
    assert base["config_version"] == 4
    assert base["vault_root"] == "D:/custom-vault"
    assert base["research_timeout_min"] == 90

    saved = json.loads(cfgfile.read_text(encoding="utf-8"))
    assert saved["leek_cron"] == "5 15 * * 1-5"
    assert saved["news_cron"] == "5 8 * * *"
    assert saved["news_retry_cron"] == "30 8 * * *"
    assert saved["news_summary_cron"] == "0 9 * * *"
    assert saved["news_summary_retry_cron"] == "30 9 * * *"
    assert saved["news_evening_cron"] == ""
    assert saved["config_version"] == 4
    assert saved["unknown_key"] == {"keep": True}

    backups = _backups(cfgfile)
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == old_raw

    # 幂等：再次加载不再产生新备份
    config.load_base_config()
    assert len(_backups(cfgfile)) == 1


def test_v3_defaults_migrate_to_v4_only_four_fields(cfgfile):
    old_raw = {
        "config_version": 3,
        "leek_cron": "20 15 * * 1-5",                # 自定义保留
        "news_cron": "20 8 * * *",                   # v3 旧默认 → 08:05
        "news_retry_cron": "0 9 * * *",              # v3 旧默认 → 08:30
        "news_afternoon_cron": "5 15 * * *",         # 不变（15:05）
        "news_afternoon_retry_cron": "35 15 * * *",  # 不变（15:35）
        "news_evening_cron": "",
        "news_summary_enabled": True,
        "news_summary_cron": "40 15 * * *",          # v3 旧默认 → 09:00
        "news_summary_retry_cron": "10 16 * * *",    # v3 旧默认 → 09:30
    }
    cfgfile.write_text(json.dumps(old_raw, ensure_ascii=False), encoding="utf-8")
    migrated, info = config.migrate_config_dict(old_raw, env={})
    assert migrated["config_version"] == 4
    assert set(info["changed"]) == {
        "news_cron", "news_retry_cron",
        "news_summary_cron", "news_summary_retry_cron",
    }
    assert "news_summary_watchdog_enabled" in info["added"]
    assert migrated["news_cron"] == "5 8 * * *"
    assert migrated["news_retry_cron"] == "30 8 * * *"
    assert migrated["news_summary_cron"] == "0 9 * * *"
    assert migrated["news_summary_retry_cron"] == "30 9 * * *"
    assert migrated["news_afternoon_cron"] == "5 15 * * *"
    assert migrated["news_afternoon_retry_cron"] == "35 15 * * *"
    assert migrated["leek_cron"] == "20 15 * * 1-5"
    assert migrated["news_summary_watchdog_enabled"] is True

    base = config.load_base_config()
    assert base["config_version"] == 4
    assert base["news_cron"] == "5 8 * * *"
    assert base["news_retry_cron"] == "30 8 * * *"
    assert base["news_summary_cron"] == "0 9 * * *"
    assert base["news_summary_retry_cron"] == "30 9 * * *"
    assert base["leek_cron"] == "20 15 * * 1-5"
    saved = json.loads(cfgfile.read_text(encoding="utf-8"))
    assert saved["config_version"] == 4
    assert saved["news_summary_watchdog_enabled"] is True
    backups = _backups(cfgfile)
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == old_raw

    # 幂等
    config.load_base_config()
    assert len(_backups(cfgfile)) == 1


def test_v3_custom_fields_preserved_and_env_skipped(cfgfile):
    raw = {
        "config_version": 3,
        "news_cron": "0 7 * * *",                    # 自定义保留
        "news_retry_cron": "0 9 * * *",              # 旧默认 → 08:30
        "news_summary_cron": "40 15 * * *",          # 旧默认 → 09:00
        "news_summary_retry_cron": "10 16 * * *",    # 旧默认 → 09:30
    }
    migrated, info = config.migrate_config_dict(
        raw, env={"NEWS_SUMMARY_CRON": "15 9 * * *"})
    assert migrated["news_cron"] == "0 7 * * *"
    assert migrated["news_retry_cron"] == "30 8 * * *"
    assert migrated["news_summary_cron"] == "40 15 * * *"   # env 覆盖：磁盘值不改
    assert migrated["news_summary_retry_cron"] == "30 9 * * *"
    assert "news_summary_cron" in info["env_skipped"]
    assert set(info["changed"]) == {"news_retry_cron", "news_summary_retry_cron"}
    assert migrated["config_version"] == 4


def test_user_custom_cron_preserved(cfgfile):
    custom = {
        "config_version": 2,
        "leek_cron": "20 15 * * 1-5",
        "national_team_cron": "45 21 * * 1-5",
        "news_cron": "0 7 * * *",                 # 用户自定义晨间时间
        "news_retry_cron": "0 0 * * *",           # 用户自定义重试
    }
    cfgfile.write_text(json.dumps(custom, ensure_ascii=False), encoding="utf-8")

    base = config.load_base_config()
    assert base["leek_cron"] == "20 15 * * 1-5"   # 自定义保留
    assert base["national_team_cron"] == "45 21 * * 1-5"
    assert base["news_cron"] == "0 7 * * *"
    assert base["news_retry_cron"] == "0 0 * * *"
    assert base["config_version"] == 4
    # 新字段补齐 v4 默认
    assert base["news_afternoon_cron"] == "5 15 * * *"
    assert base["news_summary_enabled"] is True
    assert base["news_summary_cron"] == "0 9 * * *"
    assert base["news_summary_retry_cron"] == "30 9 * * *"
    assert base["news_summary_watchdog_enabled"] is True
    saved = json.loads(cfgfile.read_text(encoding="utf-8"))
    assert saved["leek_cron"] == "20 15 * * 1-5"
    assert saved["news_cron"] == "0 7 * * *"
    assert saved["news_retry_cron"] == "0 0 * * *"
    assert saved["news_afternoon_cron"] == "5 15 * * *"
    assert len(_backups(cfgfile)) == 1


def test_env_override_fields_not_rewritten():
    # 生产映射：NATIONAL_TEAM_CRON / NEWS_CRON 覆盖时这些字段跳过迁移
    raw = {"leek_cron": "10 15 * * 1-5",
           "national_team_cron": "30 21 * * 1-5",
           "news_cron": "30 22 * * *"}
    migrated, info = config.migrate_config_dict(
        raw, env={"NATIONAL_TEAM_CRON": "15 21 * * *",
                  "NEWS_CRON": "10 8 * * *"})
    assert migrated["leek_cron"] == "5 15 * * 1-5"
    assert migrated["national_team_cron"] == "30 21 * * 1-5"
    assert migrated["news_cron"] == "30 22 * * *"
    assert "national_team_cron" in info["env_skipped"]
    assert "news_cron" in info["env_skipped"]
    assert info["changed"] == ["leek_cron"]
    assert migrated["config_version"] == 4
    # news_retry 未覆盖但缺失：补齐 v3 后再随 v4 升级为 08:30（记为 added）
    assert migrated["news_retry_cron"] == "30 8 * * *"
    assert migrated["news_summary_cron"] == "0 9 * * *"
    assert migrated["news_summary_retry_cron"] == "30 9 * * *"

    # 通用机制：任意字段配置了环境变量映射时同样跳过（测试用 LEEK_CRON_TEST）
    raw2 = {"leek_cron": "10 15 * * 1-5"}
    migrated2, info2 = config.migrate_config_dict(
        raw2, env={"LEEK_CRON_TEST": "1"}, env_fields={"leek_cron": "LEEK_CRON_TEST"})
    assert migrated2["leek_cron"] == "10 15 * * 1-5"
    assert info2["env_skipped"] == ["leek_cron"]
    assert info2["changed"] == []
    assert migrated2["config_version"] == 4


def test_current_version_is_noop_and_corrupt_file_not_overwritten(cfgfile):
    current = {"config_version": 4, "leek_cron": "10 15 * * 1-5",
               "news_cron": "30 22 * * *"}
    cfgfile.write_text(json.dumps(current), encoding="utf-8")
    base = config.load_base_config()
    assert base["leek_cron"] == "10 15 * * 1-5"   # 已是最新版本：不迁移
    assert base["news_cron"] == "30 22 * * *"
    assert _backups(cfgfile) == []

    cfgfile.write_text("{broken json", encoding="utf-8")
    base2 = config.load_base_config()
    assert base2["config_version"] == 4          # 内存回退默认
    assert cfgfile.read_text(encoding="utf-8") == "{broken json"  # 不覆盖损坏文件
