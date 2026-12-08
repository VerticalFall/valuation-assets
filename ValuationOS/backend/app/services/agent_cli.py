# -*- coding: utf-8 -*-
"""Claude Code CLI 子进程封装（共享：韭菜文案 LLM 层、巴菲特研究任务执行）。"""
from __future__ import annotations

import shutil
import subprocess

from ..config import get_settings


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


def run_claude_p(
    prompt: str,
    *,
    timeout: float = 180,
    model: str | None = None,
    extra_args: list[str] | None = None,
) -> str:
    """一次性（-p）调用，prompt 经 stdin 传入（避免 Windows 命令行长度/转义限制）。

    非零退出码抛 RuntimeError。
    """
    settings = get_settings()
    argv = resolve_claude() + ["-p", "--output-format", "text", "--max-turns", "1"]
    use_model = settings.claude_model if model is None else model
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
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"claude -p 失败（退出码 {proc.returncode}）：{(proc.stderr or proc.stdout or '')[-300:]}"
        )
    return proc.stdout.strip()
