# -*- coding: utf-8 -*-
"""Claude Code CLI 任务执行器：子进程 + stream-json 事件流 + 取消。

职责边界
- 只负责"跑一个 claude -p 任务并把过程变成事件"；
- 业务编排（prompt 构造、产物验收、入库）在 research_jobs.py；
- 事件缓冲在内存并追加写入 <workdir>/events.jsonl，SSE 消费方按文件轮询，支持断线重连。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

from ..config import get_settings
from . import ai_providers
from .agent_cli import claude_env, resolve_claude


def _summ(v, limit: int = 280) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s.replace("\n", " ")[:limit]


class ProcessJob:
    def __init__(self, job_id: str, workdir: Path, *, timeout_min: int,
                 model: str | None = None, resume_session_id: str | None = None,
                 max_turns: int | None = None, effort: str | None = None,
                 provider_id: str | None = None):
        self.job_id = job_id
        self.workdir = workdir
        self.timeout_s = max(60, timeout_min * 60)
        self.model = model
        self.provider_id = provider_id
        self.resume_session_id = resume_session_id
        self.max_turns = max_turns
        self.effort = effort
        workdir.mkdir(parents=True, exist_ok=True)
        self.events_path = workdir / "events.jsonl"
        self.raw_path = workdir / "raw.jsonl"
        self.prompt_path = workdir / "prompt.txt"
        self.process: subprocess.Popen | None = None
        self.canceled = False
        self.finished = False
        self.exit_code: int | None = None
        self.session_id: str | None = None
        self.result_text = ""
        self.result_is_error = False
        self.result_subtype = ""
        self.usage: dict | None = None
        self.error: str | None = None
        self._seq = 0
        self._tail: list[str] = []
        self._lock = threading.Lock()

    def tail_text(self, limit: int = 6000) -> str:
        """最近输出（摘要行），用于识别额度/限流等错误。"""
        return "\n".join(self._tail)[-limit:]

    def _init_seq(self) -> None:
        """续跑同一 job 时，事件序号从已有最大值继续，避免 SSE 端重复。"""
        if not self.events_path.exists():
            return
        last = 0
        try:
            for line in self.events_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                obj = json.loads(line)
                last = max(last, int(obj.get("seq") or 0))
        except Exception:
            return
        self._seq = last

    def emit(self, kind: str, summary: str = "", payload: dict | None = None) -> None:
        with self._lock:
            self._seq += 1
            evt = {
                "seq": self._seq,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "kind": kind,
                "summary": summary,
                "payload": payload or {},
            }
            with self.events_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(evt, ensure_ascii=False) + "\n")

    def _handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        with self.raw_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        self._tail.append(_summ(line, 500))
        self._tail = self._tail[-80:]
        try:
            data = json.loads(line)
        except Exception:
            self.emit("stderr", _summ(line))
            return

        t = data.get("type")
        if t == "system":
            if data.get("subtype") == "init":
                self.session_id = data.get("session_id")
                self.emit("init", f"会话启动 · 可用工具 {len(data.get('tools', []))} 个", {"session_id": self.session_id})
            # 其余 system 事件（thinking_tokens 等）不进入时间轴
        elif t == "assistant":
            for block in (data.get("message") or {}).get("content", []):
                btype = block.get("type")
                if btype == "text":
                    self.emit("text", _summ(block.get("text", ""), 1500))
                elif btype == "tool_use":
                    inp = block.get("input") or {}
                    detail = (inp.get("description") or inp.get("command") or inp.get("file_path")
                              or inp.get("query") or inp.get("pattern") or "")
                    self.emit("tool_call", f"{block.get('name')}: {_summ(detail)}",
                              {"tool": block.get("name"), "input": _summ(inp, 500)})
        elif t == "user":
            for block in (data.get("message") or {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
                    self.emit("tool_result", _summ(text, 400), {"is_error": bool(block.get("is_error"))})
        elif t == "result":
            self.result_text = data.get("result") or ""
            self.result_is_error = bool(data.get("is_error"))
            self.result_subtype = str(data.get("subtype") or "")
            self.usage = data.get("usage") or {}
            self.emit("result", _summ(self.result_text, 600),
                      {k: data.get(k) for k in
                       ("subtype", "is_error", "total_cost_usd", "duration_ms", "num_turns") if k in data})
        else:
            self.emit("raw", _summ(line))

    def build_argv(self, claude: list[str]) -> list[str]:
        settings = get_settings()
        if self.resume_session_id:
            session_args = ["--resume", str(self.resume_session_id)]
        else:
            session_args = ["--session-id", str(uuid.uuid4())]
        argv = claude + [
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--dangerously-skip-permissions",
            "--add-dir", str(settings.tato_root),
            "--add-dir", str(settings.out_root),
            *session_args,
        ]
        model = self.model
        if not model and self.provider_id:
            rec = ai_providers.get_provider(self.provider_id)
            model = (rec or {}).get("model") or ""
        model = model or settings.claude_model
        if model:
            argv += ["--model", model]
        if self.max_turns:
            argv += ["--max-turns", str(self.max_turns)]
        if self.effort:
            argv += ["--effort", self.effort]
        return argv

    def run(self, prompt: str) -> None:
        try:
            claude = resolve_claude()
        except Exception as err:
            self.error = str(err)
            self.emit("error", self.error)
            self.finished = True
            return
        argv = self.build_argv(claude)
        self._init_seq()
        if self.prompt_path.exists():
            prev = self.workdir / f"prompt.prev.{time.strftime('%Y%m%d-%H%M%S')}.txt"
            i = 1
            while prev.exists():
                prev = self.workdir / f"prompt.prev.{time.strftime('%Y%m%d-%H%M%S')}-{i}.txt"
                i += 1
            self.prompt_path.rename(prev)
        self.prompt_path.write_text(prompt, encoding="utf-8")
        self.emit("status", "任务续跑" if self.resume_session_id else "任务启动",
                  {"cmd": " ".join(argv[:2]) + " ..."})
        provider = ai_providers.get_provider(self.provider_id) if self.provider_id else None
        env = claude_env({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}, provider=provider)
        try:
            self.process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
        except Exception as err:
            self.error = f"启动失败：{err}"
            self.emit("error", self.error)
            self.finished = True
            return

        try:
            self.process.stdin.write(prompt)  # type: ignore[union-attr]
            self.process.stdin.close()  # type: ignore[union-attr]
        except Exception:
            pass

        deadline = time.monotonic() + self.timeout_s
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._handle_line(line)
            if self.canceled:
                break
            if time.monotonic() > deadline:
                self.emit("error", "任务超时，终止进程")
                self._kill()
                break

        try:
            self.exit_code = self.process.wait(timeout=30)
        except Exception:
            self._kill()
            self.exit_code = -1
        self.finished = True
        if self.canceled:
            self.emit("status", "任务已取消（用户手动终止）")
        elif self.result_is_error and not self.error:
            self.error = _summ(self.result_text, 500) or "模型返回错误"
            self.emit("error", self.error)
        elif self.exit_code not in (0, None) and not self.result_text:
            self.error = self.error or f"进程退出码 {self.exit_code}"
            self.emit("error", self.error)
        else:
            self.emit("status", "任务结束", {"exit_code": self.exit_code})

    def _kill(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                               capture_output=True)
            else:
                self.process.terminate()
        except Exception:
            pass

    def cancel(self) -> None:
        self.canceled = True
        self._kill()
