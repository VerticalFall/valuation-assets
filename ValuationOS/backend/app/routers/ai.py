# -*- coding: utf-8 -*-
"""AI 供应商路由（Anthropic 兼容 v1）：列表/新增更新/删除/测试连接。

安全边界
- GET 永不返回密钥；POST 的 api_key 只写；
- 测试连接不落盘、不回显/不打印 key；同一时间只允许一个测试；
- 测试走 `claude -p --max-turns 1`，60s 超时，错误分类
  cli_not_found / unauthorized / not_found / timeout / network / unknown。
"""
from __future__ import annotations

import re
import subprocess
import threading
import time

from fastapi import APIRouter, Body, HTTPException

from ..config import get_settings, save_settings
from ..services import ai_providers
from ..services.agent_cli import claude_env, resolve_claude

router = APIRouter(tags=["ai"])

TEST_TIMEOUT_S = 60
TEST_PROMPT = "只回复 OK。不要调用任何工具，不要读取任何文件。"
_TEST_LOCK = threading.Lock()

_UNAUTHORIZED_RE = re.compile(
    r"(401|403|unauthorized|invalid\s+api\s*key|invalid\s+x-api-key|authentication|"
    r"auth\s+failed|invalid\s+token|permission\s+denied|forbidden)",
    re.I,
)
_NOT_FOUND_RE = re.compile(
    r"(404|not\s+found|does\s+not\s+exist|unknown\s+model|no\s+such\s+model|model_not_found)",
    re.I,
)
_NETWORK_RE = re.compile(
    r"(timeout|timed\s+out|connection|connect\s+error|network|dns|refused|unreachable|"
    r"ssl|certificate|getaddrinfo|econn|socket)",
    re.I,
)


def classify_test_failure(text: str) -> str:
    """把 CLI 失败的 stderr/stdout 归类为可操作的错误类型。"""
    low = str(text or "")
    if _UNAUTHORIZED_RE.search(low):
        return "unauthorized"
    if _NOT_FOUND_RE.search(low):
        return "not_found"
    if _NETWORK_RE.search(low):
        return "network"
    return "unknown"


def _sanitize(text: str | None, secret: str | None) -> str:
    out = str(text or "")
    if secret:
        out = out.replace(secret, "****")
    return out.strip()[:300]


def _resolve_test_target(payload: dict) -> tuple[dict | None, str, str]:
    """返回 (env provider, model, 用于脱敏的 key)。密钥只在内存中使用。"""
    pid = str(payload.get("provider_id") or "").strip()
    if pid:
        rec = ai_providers.get_provider(pid)
        if rec is None:
            raise HTTPException(404, f"AI 供应商不存在：{pid}")
        if rec["id"] == ai_providers.LOCAL_PROVIDER_ID:
            # local：继承宿主环境（不读取/不使用 secrets.json 里的 local key）
            return None, get_settings().claude_model or "", ""
        return dict(rec), rec.get("model") or "", ai_providers.get_secret(pid) or ""

    try:
        base_url = ai_providers.validate_base_url(payload.get("base_url"))
        auth_mode = ai_providers.validate_auth_mode(payload.get("auth_mode"))
    except ValueError as err:
        raise HTTPException(400, str(err)) from None
    model = str(payload.get("model") or "").strip()
    if not model:
        raise HTTPException(400, "model 必填")
    provider: dict = {"id": "__draft__", "base_url": base_url, "auth_mode": auth_mode}
    secret = ""
    api_key = payload.get("api_key")
    if isinstance(api_key, str) and api_key.strip():
        secret = api_key.strip()
        provider["_api_key"] = secret  # 仅本次调用内存使用，不落盘
    return provider, model, secret


@router.get("/ai/providers")
def ai_providers_list():
    """供应商列表（含内置 local 与预置模板）；active 为当前生效 id。"""
    return ai_providers.list_providers()


@router.post("/ai/providers")
def ai_provider_upsert(payload: dict = Body(...)):
    """新增/更新自定义供应商；api_key 只写，返回体不含明文。"""
    try:
        rec = ai_providers.upsert_provider(payload)
    except ValueError as err:
        raise HTTPException(400, str(err)) from None
    return {"provider": rec, "active": ai_providers.effective_active_id()}


@router.delete("/ai/providers/{provider_id}")
def ai_provider_delete(provider_id: str):
    """删除自定义供应商；local 拒绝；运行中任务不受影响（启动时已固化环境）。"""
    try:
        ok = ai_providers.delete_provider(provider_id)
    except ValueError as err:
        raise HTTPException(400, str(err)) from None
    if not ok:
        raise HTTPException(404, "AI 供应商不存在")
    if get_settings().ai_provider == provider_id:
        # 删除当前供应商 → 回退 local（config 与元数据保持一致）
        save_settings({"ai_provider": ai_providers.LOCAL_PROVIDER_ID})
    return {"ok": True, "active": ai_providers.effective_active_id()}


@router.post("/ai/test")
def ai_test(payload: dict | None = Body(default=None)):
    """测试连接：provider_id 使用已存 key；或草稿 {base_url, auth_mode, api_key?, model}。

    不持久化、不回显密钥；响应仅 ok/latency_ms/error_type/message。
    """
    if not _TEST_LOCK.acquire(blocking=False):
        return {
            "ok": False, "latency_ms": 0, "error_type": "busy",
            "message": "已有连接测试在进行中，请稍后再试",
        }
    try:
        payload = payload or {}
        provider, model, secret = _resolve_test_target(payload)
        try:
            claude = resolve_claude()
        except Exception as err:  # noqa: BLE001 - CLI 不存在是预期错误分类
            return {
                "ok": False, "latency_ms": 0, "error_type": "cli_not_found",
                "message": _sanitize(str(err), secret),
            }

        argv = claude + ["-p", "--output-format", "text", "--max-turns", "1"]
        if model:
            argv += ["--model", model]
        env = claude_env({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}, provider=provider)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                argv,
                input=TEST_PROMPT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TEST_TIMEOUT_S,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error_type": "timeout",
                "message": f"连接测试超时（{TEST_TIMEOUT_S}s）",
            }
        except FileNotFoundError as err:
            return {
                "ok": False,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error_type": "cli_not_found",
                "message": _sanitize(str(err), secret),
            }
        except OSError as err:
            return {
                "ok": False,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error_type": "network",
                "message": _sanitize(str(err), secret),
            }

        latency_ms = int((time.monotonic() - started) * 1000)
        combined = f"{proc.stderr or ''}\n{proc.stdout or ''}"
        if proc.returncode == 0:
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "error_type": None,
                "message": _sanitize(proc.stdout, secret)[:120],
            }
        return {
            "ok": False,
            "latency_ms": latency_ms,
            "error_type": classify_test_failure(combined),
            "message": _sanitize(combined, secret),
        }
    finally:
        _TEST_LOCK.release()
