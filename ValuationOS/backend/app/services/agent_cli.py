# -*- coding: utf-8 -*-
"""Claude Code CLI 子进程封装（共享：韭菜文案 LLM 层、巴菲特研究任务执行、供应商测试）。

环境构造规则
- local（跟随本机 Claude CLI）/未指定：继承宿主环境 + CLAUDE_CONFIG_DIR（保持旧行为）；
- 自定义 Anthropic 兼容供应商：从干净环境开始（移除所有 ANTHROPIC_* 与
  CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST），按 auth_mode 只保留一种鉴权，
  并设置 ANTHROPIC_BASE_URL；密钥只进入子进程环境，绝不进入 argv / 日志 / 事件。
"""
from __future__ import annotations

import os
import shutil
import subprocess

from ..config import DATA_DIR, get_settings
from . import ai_providers

# 估值工坊专属的 Claude CLI 配置/会话目录：与 CC Haha 的 ~/.claude 隔离，
# 避免研究/intake 会话出现在桌面端会话列表里。
CLAUDE_HOME = DATA_DIR / "claude"


def _is_custom(provider: dict | None) -> bool:
    return bool(
        provider
        and provider.get("id") != ai_providers.LOCAL_PROVIDER_ID
        and str(provider.get("base_url") or "").strip()
    )


def claude_env(extra: dict[str, str] | None = None, provider: dict | None = None) -> dict[str, str]:
    """构造子进程环境。

    provider=None 或内置 local：继承宿主环境（旧行为）。
    自定义 provider：干净 env + 唯一鉴权 + ANTHROPIC_BASE_URL。
    测试草稿可通过 provider["_api_key"] 传入临时密钥（不落盘、不回显）。
    """
    CLAUDE_HOME.mkdir(parents=True, exist_ok=True)
    if _is_custom(provider):
        env = {
            k: v for k, v in os.environ.items()
            if not k.upper().startswith("ANTHROPIC_")
            and k.upper() != "CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST"
        }
        env["CLAUDE_CONFIG_DIR"] = str(CLAUDE_HOME)
        env["ANTHROPIC_BASE_URL"] = str(provider.get("base_url")).strip()
        key = provider.get("_api_key")
        if key is None:
            key = ai_providers.get_secret(str(provider.get("id") or ""))
        if key:
            if provider.get("auth_mode") == "bearer":
                env.pop("ANTHROPIC_API_KEY", None)
                env["ANTHROPIC_AUTH_TOKEN"] = key
            else:  # x-api-key（默认）
                env.pop("ANTHROPIC_AUTH_TOKEN", None)
                env["ANTHROPIC_API_KEY"] = key
        # 模型优先用 argv 的 --model（快速/研究各取所需）；同时把研究模型写入
        # ANTHROPIC_MODEL 作为网关侧的兜底（CLI 文档：--model 覆盖 ANTHROPIC_MODEL）。
        if provider.get("model"):
            env["ANTHROPIC_MODEL"] = str(provider["model"])
    else:
        env = dict(os.environ)
        env["CLAUDE_CONFIG_DIR"] = str(CLAUDE_HOME)
    if extra:
        env.update(extra)
    return env


def resolve_claude() -> list[str]:
    """解析 claude 可执行文件；Windows 下 .cmd/.bat 需经 cmd.exe 调用。"""
    s = get_settings()
    cmd = s.claude_cmd or "claude"
    path = shutil.which(cmd)
    if not path:
        raise RuntimeError(f"未找到 Claude CLI：{cmd}（可在设置中修改 claude_cmd）")
    if path.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/d", "/s", "/c", path]
    return [path]


def resolve_task_model(provider_id: str | None, model: str | None, purpose: str) -> tuple[dict, str]:
    """解析本次调用使用的 provider 与研究/快速模型。"""
    resolved = ai_providers.resolve_models(provider_id)
    use_model = model
    if use_model is None:
        use_model = resolved["fast_model"] if purpose == "fast" else resolved["research_model"]
    return resolved["provider"], use_model or ""


def run_claude_p(
    prompt: str,
    *,
    timeout: float = 180,
    model: str | None = None,
    provider_id: str | None = None,
    purpose: str = "fast",
    extra_args: list[str] | None = None,
) -> str:
    """一次性（-p）调用，prompt 经 stdin 传入（避免 Windows 命令行长度/转义限制）。

    provider_id 为空时跟随 settings.ai_provider；purpose="fast" 用快速模型
    （provider.fast_model → settings.fast_model → 研究模型），"research" 用研究模型。
    非零退出码抛 RuntimeError。
    """
    provider, use_model = resolve_task_model(provider_id, model, purpose)
    argv = resolve_claude() + ["-p", "--output-format", "text", "--max-turns", "1"]
    if use_model:
        argv += ["--model", use_model]
    if extra_args:
        argv += extra_args

    proc = subprocess.run(
        argv,
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=claude_env({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}, provider=provider),
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"claude -p 失败（退出码 {proc.returncode}）：{(proc.stderr or proc.stdout or '')[-300:]}"
        )
    return proc.stdout.strip()
