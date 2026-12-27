# -*- coding: utf-8 -*-
"""AI 供应商 v1：CRUD/掩码/env 清洗/模型分工/测试连接错误分类（全部 mock，不联网）。"""
from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as config
from app import main as main_module
from app.routers import ai as ai_router
from app.services import ai_providers as ap
from app.services import agent_cli
from app.services import research_jobs as jobs

KEY = "sk-test-abcd1234"
BASE = {
    "id": "p1",
    "name": "DeepSeek",
    "base_url": "https://api.deepseek.com/anthropic",
    "auth_mode": "x-api-key",
    "model": "deepseek-flash",
    "fast_model": "deepseek-flash-fast",
}


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(ap, "PROVIDERS_FILE", tmp_path / "ai_providers.json")
    monkeypatch.setattr(ap, "SECRETS_FILE", tmp_path / "secrets.json")
    monkeypatch.setattr(agent_cli, "CLAUDE_HOME", tmp_path / "claude")
    old_gate = jobs._sem
    jobs._sem = None
    try:
        yield SimpleNamespace(tmp=tmp_path, client=TestClient(main_module.app))
    finally:
        jobs._sem = old_gate


# --------------------------------------------------------------------------
# CRUD / 掩码 / 无明文
# --------------------------------------------------------------------------
def test_provider_crud_masks_key_and_get_never_returns_plaintext(isolated):
    client = isolated.client
    body = client.get("/api/ai/providers").json()
    assert body["active"] == "local"
    local = body["providers"][0]
    assert local["id"] == "local" and local["is_builtin"] is True
    assert local["has_key"] is False
    assert len(body["templates"]) >= 4

    r = client.post("/api/ai/providers", json={**BASE, "api_key": KEY})
    assert r.status_code == 200, r.text
    assert KEY not in r.text
    rec = r.json()["provider"]
    assert rec["has_key"] is True
    assert rec["key_hint"] == "****1234"
    assert rec["model"] == "deepseek-flash"

    # GET 永不返回明文（列表 + 单个 via settings）
    text = client.get("/api/ai/providers").text
    assert KEY not in text
    assert ap.get_secret("p1") == KEY

    # 空 key 表示不修改
    r = client.post("/api/ai/providers", json={**BASE, "name": "DeepSeek 2"})
    assert r.status_code == 200
    assert ap.get_secret("p1") == KEY
    assert r.json()["provider"]["has_key"] is True

    # clear_key=true 才清除
    r = client.post("/api/ai/providers", json={**BASE, "clear_key": True})
    assert r.status_code == 200
    assert ap.get_secret("p1") is None
    assert r.json()["provider"]["has_key"] is False
    assert r.json()["provider"]["key_hint"] == ""


def test_provider_validation_rejects_bad_input(isolated):
    client = isolated.client
    bad_payloads = [
        {**BASE, "id": "../evil"},
        {**BASE, "id": "local"},
        {**BASE, "base_url": "ftp://example.com/anthropic"},
        {**BASE, "base_url": "https://user:pass@example.com/anthropic"},
        {**BASE, "base_url": ""},
        {**BASE, "auth_mode": "basic"},
        {**BASE, "model": ""},
        {**BASE, "name": ""},
    ]
    for payload in bad_payloads:
        r = client.post("/api/ai/providers", json=payload)
        assert r.status_code == 400, (payload, r.text)
    assert client.get("/api/ai/providers").json()["providers"][0]["id"] == "local"
    assert len(client.get("/api/ai/providers").json()["providers"]) == 1


def test_local_provider_cannot_be_deleted_or_overwritten(isolated):
    client = isolated.client
    r = client.delete("/api/ai/providers/local")
    assert r.status_code == 400
    r = client.post("/api/ai/providers", json={
        **BASE, "id": "local", "name": "覆盖内置",
    })
    assert r.status_code == 400
    assert client.delete("/api/ai/providers/missing").status_code == 404


def test_delete_provider_secret_removed(isolated):
    client = isolated.client
    client.post("/api/ai/providers", json={**BASE, "api_key": KEY})
    assert ap.get_secret("p1") == KEY
    r = client.delete("/api/ai/providers/p1")
    assert r.status_code == 200
    assert ap.get_secret("p1") is None
    assert all(p["id"] != "p1" for p in client.get("/api/ai/providers").json()["providers"])


# --------------------------------------------------------------------------
# env 清洗
# --------------------------------------------------------------------------
def test_claude_env_custom_provider_cleans_host_conflicts(isolated, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-api-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "host-auth-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://host.invalid")
    monkeypatch.setenv("ANTHROPIC_MODEL", "host-model")
    monkeypatch.setenv("CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST", "1")

    ap.set_secret("p1", "bearer-secret")
    provider = {
        "id": "p1",
        "base_url": "https://api.moonshot.cn/anthropic",
        "auth_mode": "bearer",
        "model": "kimi-k3[1m]",
    }
    env = agent_cli.claude_env(provider=provider)
    assert env["ANTHROPIC_BASE_URL"] == "https://api.moonshot.cn/anthropic"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "bearer-secret"
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST" not in env
    # 宿主 ANTHROPIC_MODEL 被清除；自定义 provider 的研究模型作为网关兜底
    assert env["ANTHROPIC_MODEL"] == "kimi-k3[1m]"
    leftovers = {k for k in env if k.upper().startswith("ANTHROPIC_")}
    assert leftovers == {"ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL"}
    assert env["CLAUDE_CONFIG_DIR"].endswith("claude")

    # x-api-key：只保留 ANTHROPIC_API_KEY
    ap.set_secret("p2", "xkey-secret")
    env2 = agent_cli.claude_env(provider={
        "id": "p2",
        "base_url": "https://api.deepseek.com/anthropic",
        "auth_mode": "x-api-key",
    })
    assert env2["ANTHROPIC_API_KEY"] == "xkey-secret"
    assert "ANTHROPIC_AUTH_TOKEN" not in env2
    assert "ANTHROPIC_BASE_URL" in env2

    # 草稿 key（不落盘）优先于已存 key
    env3 = agent_cli.claude_env(provider={
        "id": "__draft__",
        "base_url": "http://127.0.0.1:1/anthropic",
        "auth_mode": "x-api-key",
        "_api_key": "draft-key",
    })
    assert env3["ANTHROPIC_API_KEY"] == "draft-key"


def test_claude_env_local_inherits_host_env(isolated, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-api-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "host-auth-token")
    monkeypatch.setenv("CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST", "1")

    env = agent_cli.claude_env(provider={"id": "local"})
    assert env["ANTHROPIC_API_KEY"] == "host-api-key"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "host-auth-token"
    assert env["CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST"] == "1"
    assert env["CLAUDE_CONFIG_DIR"].endswith("claude")

    env_none = agent_cli.claude_env()
    assert env_none["ANTHROPIC_API_KEY"] == "host-api-key"


# --------------------------------------------------------------------------
# 模型分工：研究 / 快速
# --------------------------------------------------------------------------
def _capture_run(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, "env": kwargs.get("env") or {}})
        return SimpleNamespace(returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr(agent_cli, "resolve_claude", lambda: ["claude"])
    monkeypatch.setattr(agent_cli.subprocess, "run", fake_run)
    return calls


def test_run_claude_p_local_fast_and_research_models(isolated, monkeypatch):
    config.save_settings({"claude_model": "research-m", "fast_model": "fast-m"})
    calls = _capture_run(monkeypatch)

    agent_cli.run_claude_p("hi", timeout=5)  # 默认 purpose=fast
    argv = calls[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "fast-m"

    agent_cli.run_claude_p("hi", timeout=5, purpose="research")
    argv = calls[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "research-m"

    agent_cli.run_claude_p("hi", timeout=5, model="explicit-m")
    argv = calls[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "explicit-m"

    # fast_model 为空 → 继承研究模型
    config.save_settings({"fast_model": ""})
    agent_cli.run_claude_p("hi", timeout=5)
    argv = calls[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "research-m"


def test_run_claude_p_custom_provider_uses_provider_models_and_safe_env(isolated, monkeypatch):
    client = isolated.client
    client.post("/api/ai/providers", json={
        **BASE,
        "model": "strong-model",
        "fast_model": "quick-model",
        "api_key": KEY,
    })
    config.save_settings({"ai_provider": "p1", "claude_model": "ignored-m", "fast_model": "ignored-f"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-key")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "host-token")
    monkeypatch.setenv("CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST", "1")
    calls = _capture_run(monkeypatch)

    agent_cli.run_claude_p("hi", timeout=5)
    argv, env = calls[-1]["argv"], calls[-1]["env"]
    assert argv[argv.index("--model") + 1] == "quick-model"
    assert env["ANTHROPIC_BASE_URL"] == BASE["base_url"]
    assert env["ANTHROPIC_API_KEY"] == KEY
    assert env["ANTHROPIC_MODEL"] == "strong-model"
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST" not in env
    assert all(KEY not in token for token in argv)

    agent_cli.run_claude_p("hi", timeout=5, purpose="research")
    argv = calls[-1]["argv"]
    assert argv[argv.index("--model") + 1] == "strong-model"


def test_resolve_models_missing_provider_falls_back_local(isolated):
    config.save_settings({"ai_provider": "ghost", "claude_model": "local-m"})
    resolved = ap.resolve_models("ghost")
    assert resolved["provider"]["id"] == "local"
    assert resolved["research_model"] == "local-m"
    assert resolved["fast_model"] == "local-m"
    assert ap.effective_active_id() == "local"


def test_process_job_argv_uses_provider_model(isolated, tmp_path):
    client = isolated.client
    client.post("/api/ai/providers", json={**BASE, "model": "provider-m"})
    from app.services.agent_runner import ProcessJob

    pj = ProcessJob("j1", tmp_path / "job", timeout_min=1, provider_id="p1")
    argv = pj.build_argv(["claude"])
    assert argv[argv.index("--model") + 1] == "provider-m"
    assert "p1" not in argv


# --------------------------------------------------------------------------
# 测试连接：错误分类 / 不落盘 / 不回显 / 单并发
# --------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("HTTP 401 Unauthorized: invalid api key", "unauthorized"),
    ("403 Forbidden permission denied", "unauthorized"),
    ("404 model not found: deepseek-flash", "not_found"),
    ("Error: model deepseek-flash does not exist", "not_found"),
    ("Connection refused by api.example.com", "network"),
    ("getaddrinfo failed: DNS", "network"),
    ("something exploded", "unknown"),
])
def test_classify_test_failure(text, expected):
    assert ai_router.classify_test_failure(text) == expected


def _fake_proc(returncode=1, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_ai_test_unknown_provider_404(isolated):
    r = isolated.client.post("/api/ai/test", json={"provider_id": "ghost"})
    assert r.status_code == 404


def test_ai_test_cli_missing(isolated, monkeypatch):
    def boom():
        raise RuntimeError("未找到 Claude CLI：claude")

    monkeypatch.setattr(ai_router, "resolve_claude", boom)
    r = isolated.client.post("/api/ai/test", json={
        "base_url": "https://api.deepseek.com/anthropic",
        "auth_mode": "x-api-key",
        "model": "deepseek-flash",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and body["error_type"] == "cli_not_found"


def test_ai_test_timeout_and_http_errors(isolated, monkeypatch):
    client = isolated.client
    monkeypatch.setattr(ai_router, "resolve_claude", lambda: ["claude"])
    payload = {
        "base_url": "https://api.deepseek.com/anthropic",
        "auth_mode": "x-api-key",
        "model": "deepseek-flash",
    }

    def timeout_run(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="claude", timeout=60)

    monkeypatch.setattr(ai_router, "subprocess", SimpleNamespace(
        run=timeout_run, TimeoutExpired=subprocess.TimeoutExpired,
    ))
    body = client.post("/api/ai/test", json=payload).json()
    assert body["ok"] is False and body["error_type"] == "timeout"

    monkeypatch.setattr(ai_router, "subprocess", SimpleNamespace(
        run=lambda *a, **k: _fake_proc(1, stderr="401 Unauthorized invalid api key"),
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    body = client.post("/api/ai/test", json=payload).json()
    assert body["ok"] is False and body["error_type"] == "unauthorized"

    monkeypatch.setattr(ai_router, "subprocess", SimpleNamespace(
        run=lambda *a, **k: _fake_proc(1, stderr="404 model not found"),
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    body = client.post("/api/ai/test", json=payload).json()
    assert body["ok"] is False and body["error_type"] == "not_found"

    monkeypatch.setattr(ai_router, "subprocess", SimpleNamespace(
        run=lambda *a, **k: _fake_proc(1, stderr="Connection refused"),
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    body = client.post("/api/ai/test", json=payload).json()
    assert body["ok"] is False and body["error_type"] == "network"


def test_ai_test_ok_and_key_never_leaks(isolated, monkeypatch):
    client = isolated.client
    monkeypatch.setattr(ai_router, "resolve_claude", lambda: ["claude"])
    captured = {}

    def run(argv, **kwargs):
        captured["argv"] = argv
        # 故意把 key 回显到 stderr，验证响应脱敏
        return _fake_proc(0, stdout="OK", stderr=f"using key {KEY}")

    monkeypatch.setattr(ai_router, "subprocess", SimpleNamespace(
        run=run, TimeoutExpired=subprocess.TimeoutExpired,
    ))
    r = client.post("/api/ai/test", json={
        "base_url": "http://127.0.0.1:1/anthropic",
        "auth_mode": "bearer",
        "model": "draft-model",
        "api_key": KEY,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert isinstance(body["latency_ms"], int)
    assert KEY not in r.text
    assert all(KEY not in token for token in captured["argv"])
    # 草稿不落盘：secrets.json 不存在 / 不含 key
    assert not ap.SECRETS_FILE.exists()
    assert not ap.PROVIDERS_FILE.exists()


def test_ai_test_only_one_at_a_time(isolated, monkeypatch):
    assert ai_router._TEST_LOCK.acquire(blocking=False)
    try:
        r = isolated.client.post("/api/ai/test", json={
            "base_url": "https://api.deepseek.com/anthropic",
            "auth_mode": "x-api-key",
            "model": "deepseek-flash",
        })
        assert r.status_code == 200
        assert r.json()["ok"] is False
        assert r.json()["error_type"] == "busy"
    finally:
        ai_router._TEST_LOCK.release()


# --------------------------------------------------------------------------
# 生成前只读预检（不调用模型、不泄露密钥）
# --------------------------------------------------------------------------
def _clear_auth_env(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                 "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def test_preflight_local_unauthenticated_and_logged_in(isolated, monkeypatch):
    _clear_auth_env(monkeypatch)
    claude_dir = isolated.tmp / "claude"
    monkeypatch.setattr(ap, "LOCAL_CLAUDE_DIR", claude_dir)
    config.save_settings({"ai_provider": "local", "claude_cmd": sys.executable})

    # 无 .claude.json / 无登录标记 → auth_unavailable
    out = ap.preflight()
    assert out["ok"] is False and out["code"] == "auth_unavailable"
    assert out["provider_id"] == "local"
    assert "未登录" in out["message"]

    # 有登录态（oauthAccount）→ ok
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"accountUuid": "u1"}}), encoding="utf-8")
    out2 = ap.preflight()
    assert out2["ok"] is True and out2["code"] == "ok"
    assert out2["provider_id"] == "local"
    assert "已就绪" in out2["message"]

    # host 环境凭据同样视为已登录
    _clear_auth_env(monkeypatch)
    (claude_dir / ".claude.json").unlink()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-key-1234")
    assert ap.preflight()["ok"] is True
    _clear_auth_env(monkeypatch)

    # CLI 不可解析 → cli_not_found
    config.save_settings({"claude_cmd": str(isolated.tmp / "no-such-claude.exe")})
    out3 = ap.preflight()
    assert out3["ok"] is False and out3["code"] == "cli_not_found"
    assert "未找到 Claude CLI" in out3["message"]


def test_preflight_custom_provider_cases_never_returns_secret(isolated):
    config.save_settings({"claude_cmd": sys.executable, "fast_model": ""})
    # 不存在的 provider → not_configured
    out = ap.preflight("ghost")
    assert out["ok"] is False and out["code"] == "not_configured"

    # 缺少 API Key → auth_unavailable
    r = isolated.client.post("/api/ai/providers", json=BASE)
    assert r.status_code == 200
    config.save_settings({"ai_provider": "p1"})
    out2 = ap.preflight()
    assert out2["ok"] is False and out2["code"] == "auth_unavailable"
    assert "p1" == out2["provider_id"]
    assert "API Key" in out2["message"]

    # 有密钥 → ok，且任何返回都不含密钥明文
    ap.set_secret("p1", KEY)
    out3 = ap.preflight()
    assert out3["ok"] is True and out3["code"] == "ok"
    assert out3["model"] == "deepseek-flash-fast"
    assert KEY not in json.dumps(out3, ensure_ascii=False)

    # 缺模型 → missing_model
    data = json.loads(ap.PROVIDERS_FILE.read_text(encoding="utf-8"))
    data["providers"][0]["model"] = ""
    data["providers"][0]["fast_model"] = ""
    ap.PROVIDERS_FILE.write_text(json.dumps(data), encoding="utf-8")
    out4 = ap.preflight("p1")
    assert out4["ok"] is False and out4["code"] == "missing_model"

    # 缺 base_url → not_configured
    data["providers"][0]["model"] = "deepseek-flash"
    data["providers"][0]["base_url"] = ""
    ap.PROVIDERS_FILE.write_text(json.dumps(data), encoding="utf-8")
    out5 = ap.preflight("p1")
    assert out5["ok"] is False and out5["code"] == "not_configured"


def test_providers_api_exposes_preflight_without_secret(isolated, monkeypatch):
    _clear_auth_env(monkeypatch)
    monkeypatch.setattr(ap, "LOCAL_CLAUDE_DIR", isolated.tmp / "claude")
    config.save_settings({"claude_cmd": sys.executable})
    # local 未登录：列表中可见明确预检结果
    body0 = isolated.client.get("/api/ai/providers").json()
    assert body0["preflight"]["ok"] is False
    assert body0["preflight"]["code"] == "auth_unavailable"

    isolated.client.post("/api/ai/providers", json={**BASE, "api_key": KEY})
    config.save_settings({"ai_provider": "p1"})
    text = isolated.client.get("/api/ai/providers").text
    body = json.loads(text)
    assert body["preflight"]["ok"] is True
    assert body["preflight"]["provider_id"] == "p1"
    assert KEY not in text


@pytest.mark.parametrize("text,expected", [
    ("Error: Not logged in · Please run /login", "auth_unavailable"),
    ("claude -p 失败（退出码 1）：HTTP 401 Unauthorized", "auth_unavailable"),
    ("invalid api key", "auth_unavailable"),
    ("Permission denied", "auth_unavailable"),
    ("claude -p timeout", None),
    ("模型输出包含交易指令词", None),
])
def test_classify_model_error(text, expected):
    assert ap.classify_model_error(text) == expected


def test_redact_secrets_masks_stored_and_env_values(isolated, monkeypatch):
    secret = "sk-redact-me-1234"
    ap.set_secret("p1", secret)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "host-env-secret-99")
    text = f"failed with {secret} and host-env-secret-99 and short"
    out = ap.redact_secrets(text)
    assert secret not in out
    assert "host-env-secret-99" not in out
    assert "****" in out
    assert "short" in out
