# -*- coding: utf-8 -*-
"""设置 API：校验/原子性/默认值持久化/AI 供应商切换/并发即时生效/只读调度字段。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import main as main_module
from app.services import ai_providers as ap
from app.services import agent_cli
from app.services import research_jobs as jobs

KEY = "sk-settings-secret-9876"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(ap, "PROVIDERS_FILE", tmp_path / "ai_providers.json")
    monkeypatch.setattr(ap, "SECRETS_FILE", tmp_path / "secrets.json")
    monkeypatch.setattr(agent_cli, "CLAUDE_HOME", tmp_path / "claude")
    for name in ("NATIONAL_TEAM_ENABLED", "NATIONAL_TEAM_CRON",
                 "NATIONAL_TEAM_RETRY_CRON", "NATIONAL_TEAM_RMSE_MAX"):
        monkeypatch.delenv(name, raising=False)
    old_gate = jobs._sem
    jobs._sem = None
    try:
        yield SimpleNamespace(tmp=tmp_path, client=TestClient(main_module.app))
    finally:
        jobs._sem = old_gate


def _read_config(env) -> dict:
    return json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))


def test_get_settings_defaults_and_fields(env):
    body = env.client.get("/api/settings").json()
    assert body["default_research_mode"] == "quick"
    assert body["default_deliverables"] == ["文字报告", "Excel 模型", "图表仪表盘"]
    assert body["ai_provider"] == "local"
    assert body["fast_model"] == ""
    assert body["concurrency_effective"] == 1
    assert body["concurrency_pending"] is None
    # 旧字段保持
    for field in ("vault_root", "claude_cmd", "claude_model", "max_concurrent_research",
                  "research_timeout_min", "leek_cron", "national_team_cron",
                  "national_team_retry_cron", "derived"):
        assert field in body


def test_put_old_frontend_payload_is_compatible(env):
    payload = {
        "vault_root": str(env.tmp / "vault"),
        "claude_cmd": "claude",
        "claude_model": "",
        "max_concurrent_research": 2,
        "research_timeout_min": 120,
        "leek_llm_enabled": True,
        "backend_port": 8770,
    }
    r = env.client.put("/api/settings", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["max_concurrent_research"] == 2
    assert body["vault_root"] == str(env.tmp / "vault")
    assert _read_config(env)["max_concurrent_research"] == 2


def test_put_invalid_is_atomic_with_field_errors(env):
    env.client.put("/api/settings", json={"max_concurrent_research": 2})
    before = config.CONFIG_FILE.read_bytes()

    r = env.client.put("/api/settings", json={
        "max_concurrent_research": 9,
        "research_timeout_min": 5,
        "default_research_mode": "deep",
        "default_deliverables": ["PPT"],
        "ai_provider": "ghost",
        "fast_model": 123,
    })
    assert r.status_code == 400
    errors = r.json()["detail"]["errors"]
    assert set(errors) == {
        "max_concurrent_research", "research_timeout_min", "default_research_mode",
        "default_deliverables", "ai_provider", "fast_model",
    }
    # 原子性：文件一个字节都不变
    assert config.CONFIG_FILE.read_bytes() == before
    assert env.client.get("/api/settings").json()["max_concurrent_research"] == 2


def test_put_unknown_fields_ignored(env):
    r = env.client.put("/api/settings", json={
        "unknown_xyz": {"a": 1},
        "max_concurrent_research": 2,
    })
    assert r.status_code == 200
    assert "unknown_xyz" not in r.json()
    assert "unknown_xyz" not in _read_config(env)


def test_research_defaults_persist(env):
    r = env.client.put("/api/settings", json={
        "default_research_mode": "full",
        "default_deliverables": ["文字报告", "PDF"],
        "fast_model": "flash-m",
    })
    assert r.status_code == 200
    saved = _read_config(env)
    assert saved["default_research_mode"] == "full"
    assert saved["default_deliverables"] == ["文字报告", "PDF"]
    assert saved["fast_model"] == "flash-m"

    # 模拟进程重载
    config._settings = None
    body = env.client.get("/api/settings").json()
    assert body["default_research_mode"] == "full"
    assert body["default_deliverables"] == ["文字报告", "PDF"]
    assert body["fast_model"] == "flash-m"


def test_ai_provider_must_exist_and_switch_active(env):
    client = env.client
    r = client.put("/api/settings", json={"ai_provider": "nope"})
    assert r.status_code == 400
    assert "ai_provider" in r.json()["detail"]["errors"]

    r = client.post("/api/ai/providers", json={
        "id": "p1",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/anthropic",
        "auth_mode": "x-api-key",
        "model": "deepseek-flash",
    })
    assert r.status_code == 200

    r = client.put("/api/settings", json={"ai_provider": "p1"})
    assert r.status_code == 200
    assert r.json()["ai_provider"] == "p1"
    assert client.get("/api/ai/providers").json()["active"] == "p1"
    assert _read_config(env)["ai_provider"] == "p1"

    # 删除当前供应商 → 回退 local（config 同步）
    r = client.delete("/api/ai/providers/p1")
    assert r.status_code == 200
    assert client.get("/api/settings").json()["ai_provider"] == "local"
    assert client.get("/api/ai/providers").json()["active"] == "local"


def test_concurrency_immediate_when_idle_and_pending_when_running(env):
    client = env.client
    r = client.put("/api/settings", json={"max_concurrent_research": 2})
    body = r.json()
    assert body["concurrency_effective"] == 2
    assert body["concurrency_pending"] is None

    # 模拟一个运行中的任务占住闸门
    gate = jobs._semaphore()
    gate.__enter__()
    try:
        r = client.put("/api/settings", json={"max_concurrent_research": 3})
        body = r.json()
        assert body["concurrency_effective"] == 2   # 仍按旧上限
        assert body["concurrency_pending"] == 3     # 结束后生效
        assert body["concurrency_running"] == 1
    finally:
        gate.__exit__(None, None, None)

    body = client.get("/api/settings").json()
    assert body["concurrency_effective"] == 3
    assert body["concurrency_pending"] is None

    # 保存同值不应制造 pending
    gate = jobs._semaphore()
    gate.__enter__()
    try:
        body = client.put("/api/settings", json={"max_concurrent_research": 3}).json()
        assert body["concurrency_pending"] is None
    finally:
        gate.__exit__(None, None, None)


def test_concurrency_defaults_query_does_not_create_gate(env):
    # GET 只读：不应为了查询而创建闸门
    body = env.client.get("/api/settings").json()
    assert body["concurrency_effective"] == 1
    assert jobs._sem is None


def test_settings_get_readonly_national_team(env, monkeypatch):
    body = env.client.get("/api/settings").json()
    nt = body["national_team"]
    assert nt["enabled"] is True
    assert nt["cron"] == "30 21 * * 1-5"
    assert nt["retry_cron"] == "30 22 * * 1-5"
    assert nt["env_overridden"] is False
    assert nt["env_overrides"] == []
    assert nt["editable"] is False
    # 旧 national/leek 字段保持
    assert body["national_team_enabled"] is True
    assert body["leek_cron"] == "5 15 * * 1-5"

    monkeypatch.setenv("NATIONAL_TEAM_CRON", "0 0 * * *")
    nt2 = env.client.get("/api/settings").json()["national_team"]
    assert nt2["env_overridden"] is True
    assert "NATIONAL_TEAM_CRON" in nt2["env_overrides"]


def test_settings_and_providers_never_contain_secret(env):
    client = env.client
    client.post("/api/ai/providers", json={
        "id": "p1",
        "name": "Kimi",
        "base_url": "https://api.moonshot.cn/anthropic",
        "auth_mode": "bearer",
        "model": "kimi-k3[1m]",
        "api_key": KEY,
    })
    client.put("/api/settings", json={"ai_provider": "p1"})

    assert KEY not in client.get("/api/settings").text
    assert KEY not in client.get("/api/ai/providers").text
    assert KEY not in config.CONFIG_FILE.read_text(encoding="utf-8")
    # 密钥只存在独立 secrets 文件
    assert KEY in ap.SECRETS_FILE.read_text(encoding="utf-8")


def test_vault_layout_derived_paths_and_bank_skill(env):
    """新 vault 布局：默认资产根在项目内 vault/；派生路径 research/library；新增 bank_skill_dir。

    现有 API 字段名（out_root/tato_root/...）保持不变，仅新增派生字段。
    """
    body = env.client.get("/api/settings").json()
    vault = config.PROJECT_DIR / "vault"
    assert config.DEFAULT_VAULT == vault
    assert body["vault_root"] == str(vault)
    d = body["derived"]
    assert d["out_root"] == str(vault / "research")
    assert d["tato_root"] == str(vault / "library")
    assert d["vault_library_root"] == str(vault / "library")
    assert d["buffett_skill_dir"] == str(
        vault / "library" / "估值skills（持续更新）" / "巴菲特skills-改良版" / "skills" / "buffett")
    assert d["leek_spec_dir"] == str(vault / "library" / "韭菜指数-v4（可直接跑）")
    assert d["dividend_dir"] == str(vault / "library" / "红利专区")
    assert d["bank_skill_dir"] == str(
        vault / "library" / "估值skills（持续更新）" / "银行估值skills" / "bank-research-excel")
    for key in ("out_root", "tato_root", "buffett_skill_dir", "buffett_skill_found",
                "leek_spec_dir", "leek_spec_found", "dividend_dir", "dividend_found",
                "vault_found", "bank_skill_dir", "bank_skill_found"):
        assert key in d


def test_settings_put_custom_vault_root_rederives_paths(env):
    custom = env.tmp / "custom-vault"
    r = env.client.put("/api/settings", json={"vault_root": str(custom)})
    assert r.status_code == 200, r.text
    d = r.json()["derived"]
    assert d["out_root"] == str(custom / "research")
    assert d["tato_root"] == str(custom / "library")
    assert d["bank_skill_dir"] == str(
        Path(custom) / "library" / "估值skills（持续更新）" / "银行估值skills" / "bank-research-excel")
