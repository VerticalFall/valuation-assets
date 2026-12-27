# -*- coding: utf-8 -*-
"""AI 供应商注册表（Anthropic 兼容 v1）。

边界
- 元数据落在 backend/data/ai_providers.json（不含密钥）；
- 密钥独立落在 backend/data/secrets.json，仅后端读写（Windows 尝试用 icacls 收紧权限，
  失败不阻断）；GET / 事件 / 日志永不返回明文；
- 内置 ``local``（跟随本机 Claude CLI，继承宿主环境）：不可覆盖/删除；
- 预置模板只用于前端快速填充，不自动创建 provider。

本模块只依赖 config，不依赖 agent_cli，避免循环导入。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from ..config import DATA_DIR, get_settings

PROVIDERS_FILE = DATA_DIR / "ai_providers.json"
SECRETS_FILE = DATA_DIR / "secrets.json"
# local（本机 Claude CLI）的隔离配置目录，用于只读判断登录态（与 agent_cli.CLAUDE_HOME 一致）
LOCAL_CLAUDE_DIR = DATA_DIR / "claude"

LOCAL_PROVIDER_ID = "local"
AUTH_MODES = ("bearer", "x-api-key")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
_HINT_MASK = "****"

# 模型调用失败文本中的鉴权类错误（如 CLI 未登录 / 401 / 无效 key）→ auth_unavailable
_AUTH_ERROR_RE = re.compile(
    r"(not\s+logged\s+in|not\s+authenticated|please\s+log\s*in|login\s+required|"
    r"unauthorized|invalid\s+(?:api\s*key|x-api-key|token)|authentication|"
    r"auth(?:entication)?\s+failed|permission\s+denied|forbidden|"
    r"no\s+credentials|\b401\b|\b403\b|oauth)",
    re.I,
)
_SECRET_ENV_NAMES = (
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
)

# 预置模板（用户可添加；协议均为 Anthropic 兼容，模型名可自由修改）。
TEMPLATES = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/anthropic",
        "auth_mode": "x-api-key",
        "model": "deepseek-flash",
        "fast_model": "",
    },
    {
        "id": "kimi",
        "name": "Kimi（Moonshot）",
        "base_url": "https://api.moonshot.cn/anthropic",
        "auth_mode": "bearer",
        "model": "kimi-k3[1m]",
        "fast_model": "",
    },
    {
        "id": "zai",
        "name": "Z.AI（GLM）",
        "base_url": "https://api.z.ai/api/anthropic",
        "auth_mode": "bearer",
        "model": "glm-5.x",
        "fast_model": "",
    },
    {
        "id": "custom",
        "name": "自定义 Anthropic 兼容",
        "base_url": "",
        "auth_mode": "bearer",
        "model": "",
        "fast_model": "",
    },
]


# --------------------------------------------------------------------------
# 文件读写（原子写；损坏时回退默认，不阻塞应用启动）
# --------------------------------------------------------------------------
def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _restrict_permissions(path: Path) -> None:
    """尽力收紧 secrets.json 权限；任何失败都忽略（不阻断保存）。"""
    try:
        if os.name != "nt":
            path.chmod(0o600)
            return
    except OSError:
        return
    user = os.environ.get("USERNAME") or ""
    if not user:
        return
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True, timeout=10,
        )
    except Exception:  # noqa: BLE001 - 权限收紧失败不阻断
        pass


def _read_providers_state() -> dict:
    try:
        raw = json.loads(PROVIDERS_FILE.read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    items = raw.get("providers") if isinstance(raw, dict) else []
    providers = []
    for rec in items if isinstance(items, list) else []:
        if not isinstance(rec, dict):
            continue
        pid = str(rec.get("id") or "")
        if pid == LOCAL_PROVIDER_ID or not _ID_RE.match(pid):
            continue
        providers.append({
            "id": pid,
            "name": str(rec.get("name") or pid),
            "base_url": str(rec.get("base_url") or ""),
            "auth_mode": str(rec.get("auth_mode") or "bearer"),
            "model": str(rec.get("model") or ""),
            "fast_model": str(rec.get("fast_model") or ""),
        })
    active = raw.get("active") if isinstance(raw, dict) else None
    return {"version": 1, "active": str(active or LOCAL_PROVIDER_ID), "providers": providers}


def _write_providers_state(providers: list[dict], active: str) -> None:
    _atomic_write_json(PROVIDERS_FILE, {
        "version": 1,
        "active": active,
        "providers": providers,
    })


def _read_secrets() -> dict:
    try:
        raw = json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v}


def _write_secrets(secrets: dict) -> None:
    _atomic_write_json(SECRETS_FILE, secrets)
    _restrict_permissions(SECRETS_FILE)


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------
def validate_id(pid: str) -> str:
    pid = str(pid or "").strip()
    if pid == LOCAL_PROVIDER_ID:
        raise ValueError("local 为内置供应商，不能创建或覆盖")
    if not _ID_RE.match(pid):
        raise ValueError("id 仅允许字母、数字、下划线、连字符（1-40 位，字母或数字开头）")
    return pid


def validate_base_url(url: str) -> str:
    url = str(url or "").strip()
    if not url:
        raise ValueError("base_url 必填")
    try:
        parts = urlsplit(url)
    except ValueError as err:
        raise ValueError(f"base_url 非法：{err}") from None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("base_url 必须是 http(s) 地址")
    if parts.username or parts.password:
        raise ValueError("base_url 不得包含用户名或密码")
    return url


def validate_auth_mode(mode: str) -> str:
    mode = str(mode or "").strip()
    if mode not in AUTH_MODES:
        raise ValueError("auth_mode 必须是 bearer 或 x-api-key")
    return mode


def _validate_provider_payload(payload: dict) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("name 必填")
    if len(name) > 60:
        raise ValueError("name 最长 60 字")
    base_url = validate_base_url(payload.get("base_url"))
    auth_mode = validate_auth_mode(payload.get("auth_mode"))
    model = str(payload.get("model") or "").strip()
    if not model:
        raise ValueError("model 必填（供应商的研究模型）")
    fast_model = str(payload.get("fast_model") or "").strip()
    return {
        "name": name,
        "base_url": base_url,
        "auth_mode": auth_mode,
        "model": model,
        "fast_model": fast_model,
    }


def _key_hint(key: str | None) -> str:
    if not key:
        return ""
    return _HINT_MASK + key[-4:]


def _public(rec: dict, secret: str | None) -> dict:
    return {
        "id": rec["id"],
        "name": rec.get("name") or rec["id"],
        "base_url": rec.get("base_url") or "",
        "auth_mode": rec.get("auth_mode") or "inherit",
        "model": rec.get("model") or "",
        "fast_model": rec.get("fast_model") or "",
        "has_key": bool(secret),
        "key_hint": _key_hint(secret),
        "is_builtin": rec["id"] == LOCAL_PROVIDER_ID,
    }


def _local_record() -> dict:
    s = get_settings()
    return {
        "id": LOCAL_PROVIDER_ID,
        "name": "跟随本机 Claude CLI",
        "base_url": "",
        "auth_mode": "inherit",
        "model": s.claude_model or "",
        "fast_model": s.fast_model or "",
    }


# --------------------------------------------------------------------------
# 查询
# --------------------------------------------------------------------------
def effective_active_id() -> str:
    """当前 active provider（与任务实际解析一致）：settings 值有效则用它，否则 local。

    ai_providers.json 里的 active 是同步镜像；删除/损坏等异常一律回退 local，
    避免 GET 展示的供应商与实际任务使用的供应商不一致。
    """
    s = get_settings()
    pid = str(s.ai_provider or LOCAL_PROVIDER_ID)
    if pid == LOCAL_PROVIDER_ID:
        return LOCAL_PROVIDER_ID
    return pid if provider_exists(pid) else LOCAL_PROVIDER_ID


def list_providers() -> dict:
    state = _read_providers_state()
    secrets = _read_secrets()
    providers = [_public(_local_record(), None)]
    providers.extend(_public(rec, secrets.get(rec["id"])) for rec in state["providers"])
    return {"active": effective_active_id(), "providers": providers,
            "templates": TEMPLATES, "preflight": preflight()}


def get_provider(pid: str) -> dict | None:
    """公共视图：绝不含明文密钥。"""
    pid = str(pid or "").strip()
    if pid == LOCAL_PROVIDER_ID:
        return _public(_local_record(), None)
    state = _read_providers_state()
    for rec in state["providers"]:
        if rec["id"] == pid:
            return _public(rec, _read_secrets().get(pid))
    return None


def provider_exists(pid: str) -> bool:
    return get_provider(pid) is not None


def get_secret(pid: str) -> str | None:
    return _read_secrets().get(str(pid or ""))


# --------------------------------------------------------------------------
# 写入
# --------------------------------------------------------------------------
def set_secret(pid: str, key: str) -> None:
    key = str(key or "").strip()
    if not key:
        return
    secrets = _read_secrets()
    secrets[str(pid)] = key
    _write_secrets(secrets)


def clear_secret(pid: str) -> None:
    secrets = _read_secrets()
    if str(pid) in secrets:
        secrets.pop(str(pid), None)
        _write_secrets(secrets)


def upsert_provider(payload: dict) -> dict:
    """新增或更新自定义 provider；api_key 只写，空值表示不修改，clear_key=true 才清除。"""
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是 JSON 对象")
    state = _read_providers_state()
    raw_id = str(payload.get("id") or "").strip()
    if raw_id:
        pid = validate_id(raw_id)
    else:
        pid = "p-" + uuid.uuid4().hex[:8]
    fields = _validate_provider_payload(payload)
    existing = next((p for p in state["providers"] if p["id"] == pid), None)
    if existing is None:
        rec = {"id": pid, **fields}
        state["providers"].append(rec)
    else:
        existing.update(fields)
        rec = existing
    _write_providers_state(state["providers"], state["active"])

    api_key = payload.get("api_key")
    if payload.get("clear_key") is True:
        clear_secret(pid)
    elif isinstance(api_key, str) and api_key.strip():
        set_secret(pid, api_key)
    return _public(rec, get_secret(pid))


def delete_provider(pid: str) -> bool:
    pid = str(pid or "").strip()
    if pid == LOCAL_PROVIDER_ID:
        raise ValueError("local 为内置供应商，不能删除")
    state = _read_providers_state()
    remaining = [p for p in state["providers"] if p["id"] != pid]
    if len(remaining) == len(state["providers"]):
        return False
    active = state["active"] if state["active"] != pid else LOCAL_PROVIDER_ID
    _write_providers_state(remaining, active)
    clear_secret(pid)
    return True


def set_active(pid: str) -> str:
    pid = str(pid or "").strip() or LOCAL_PROVIDER_ID
    if not provider_exists(pid):
        raise ValueError(f"AI 供应商不存在：{pid}")
    state = _read_providers_state()
    _write_providers_state(state["providers"], pid)
    return pid


# --------------------------------------------------------------------------
# 模型解析（研究 / 快速）
# --------------------------------------------------------------------------
def resolve_models(provider_id: str | None = None) -> dict:
    """返回 {provider, research_model, fast_model}；provider 为公共视图（无 key）。

    - local：研究模型沿用 claude_model；快速模型 = fast_model 或研究模型；
    - 自定义：研究模型 = provider.model；快速模型 = provider.fast_model
      或 settings.fast_model 或研究模型。
    - provider_id 不存在时回退 local，避免删除供应商后任务崩溃。
    """
    s = get_settings()
    pid = str(provider_id or s.ai_provider or LOCAL_PROVIDER_ID).strip()
    rec = get_provider(pid)
    if rec is None:
        rec = _public(_local_record(), None)
    if rec["id"] == LOCAL_PROVIDER_ID:
        research = s.claude_model or ""
        fast = s.fast_model or research
    else:
        research = rec.get("model") or ""
        fast = rec.get("fast_model") or s.fast_model or research
    return {"provider": rec, "research_model": research, "fast_model": fast}


# --------------------------------------------------------------------------
# 生成前预检（只读，不发起模型调用，不回显密钥）
# --------------------------------------------------------------------------
def _resolve_claude_cmd() -> str | None:
    """解析 claude 可执行文件路径（只读；不抛异常）。"""
    s = get_settings()
    cmd = str(s.claude_cmd or "claude").strip() or "claude"
    try:
        found = shutil.which(cmd)
    except Exception:  # noqa: BLE001 - 预检不抛异常
        found = None
    if found:
        return found
    try:
        if Path(cmd).is_file():
            return str(Path(cmd))
    except OSError:
        pass
    return None


def _local_login_state() -> str:
    """只读判断本机 Claude CLI 是否有可见登录凭据：ok / missing。

    依据：host 环境变量里的 Anthropic 凭据，或 local 隔离配置目录
    ``.claude.json`` 中的 oauthAccount / primaryApiKey / 已批准的 key 记录。
    不发起任何模型调用；不读取/输出凭据值。
    """
    for name in _SECRET_ENV_NAMES:
        if str(os.environ.get(name) or "").strip():
            return "ok"
    path = LOCAL_CLAUDE_DIR / ".claude.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "missing"
    if not isinstance(raw, dict):
        return "missing"
    if raw.get("oauthAccount") or raw.get("primaryApiKey"):
        return "ok"
    approved = raw.get("customApiKeyResponses")
    if isinstance(approved, dict) and approved.get("approved"):
        return "ok"
    return "missing"


def preflight(provider_id: str | None = None, *, purpose: str = "fast") -> dict:
    """生成前模型预检（只读，不发起模型调用、不返回密钥）。

    返回结构化结果：{ok, code, message, provider_id, provider_name, model}。
    code：ok / not_configured / auth_unavailable / missing_model / cli_not_found。
    错误信息为可操作提示，不含任何密钥明文。
    """
    try:
        s = get_settings()
        requested = str(
            provider_id if provider_id is not None else (s.ai_provider or "")
        ).strip()
        pid = requested or LOCAL_PROVIDER_ID
        provider_name: str | None
        model: str
        if pid == LOCAL_PROVIDER_ID:
            rec = _local_record()
            provider_name = rec.get("name") or LOCAL_PROVIDER_ID
            model = str((s.claude_model if purpose == "research"
                         else (s.fast_model or s.claude_model)) or "").strip()
        else:
            rec = get_provider(pid)
            if rec is None:
                return {
                    "ok": False, "code": "not_configured",
                    "message": (f"AI 供应商不存在：{pid}；"
                                "请在设置页重新选择或配置 AI 供应商"),
                    "provider_id": pid, "provider_name": None, "model": None,
                }
            provider_name = rec.get("name") or pid
            if not str(rec.get("base_url") or "").strip():
                return {
                    "ok": False, "code": "not_configured",
                    "message": f"AI 供应商「{provider_name}」未配置 base_url（请在设置页补全）",
                    "provider_id": pid, "provider_name": provider_name, "model": None,
                }
            if purpose == "research":
                model = str(rec.get("model") or "").strip()
            else:
                model = str(rec.get("fast_model") or s.fast_model
                            or rec.get("model") or "").strip()
            if not model:
                return {
                    "ok": False, "code": "missing_model",
                    "message": (f"AI 供应商「{provider_name}」未配置模型"
                                "（请在设置页填写 model/fast_model）"),
                    "provider_id": pid, "provider_name": provider_name, "model": None,
                }
            if not get_secret(pid):
                return {
                    "ok": False, "code": "auth_unavailable",
                    "message": (f"AI 供应商「{provider_name}」未配置 API Key"
                                "（请在设置页填写密钥）"),
                    "provider_id": pid, "provider_name": provider_name,
                    "model": model,
                }

        if not _resolve_claude_cmd():
            return {
                "ok": False, "code": "cli_not_found",
                "message": (f"未找到 Claude CLI：{s.claude_cmd or 'claude'}"
                            "（请在设置中修改 claude_cmd 或安装 Claude CLI）"),
                "provider_id": pid, "provider_name": provider_name,
                "model": model or None,
            }
        if pid == LOCAL_PROVIDER_ID and _local_login_state() != "ok":
            return {
                "ok": False, "code": "auth_unavailable",
                "message": ("本机 Claude CLI 未登录/未配置（未检测到登录态）；"
                            "请在服务器账户下登录 Claude CLI"
                            "（CLAUDE_CONFIG_DIR=backend/data/claude），"
                            "或在设置页配置自定义 AI 供应商与 API Key"),
                "provider_id": pid, "provider_name": provider_name,
                "model": model or None,
            }
        return {
            "ok": True, "code": "ok",
            "message": (f"AI 供应商「{provider_name}」已就绪"
                        + (f"（模型 {model}）" if model else "")),
            "provider_id": pid, "provider_name": provider_name,
            "model": model or None,
        }
    except Exception as exc:  # noqa: BLE001 - 预检自身绝不抛异常
        return {
            "ok": False, "code": "not_configured",
            "message": f"模型预检失败：{type(exc).__name__}",
            "provider_id": provider_id or None, "provider_name": None,
            "model": None,
        }


# --------------------------------------------------------------------------
# 错误归类 / 密钥脱敏（日志、API、总结正文均不得出现密钥）
# --------------------------------------------------------------------------
def classify_model_error(text: str | None) -> str | None:
    """把模型调用失败文本归类；鉴权类返回 auth_unavailable，其余 None。"""
    if _AUTH_ERROR_RE.search(str(text or "")):
        return "auth_unavailable"
    return None


def is_auth_error(text: str | None) -> bool:
    return classify_model_error(text) == "auth_unavailable"


def redact_secrets(text: str | None, extra: str | None = None) -> str:
    """把文本中出现的任何已存密钥/host 凭据替换为 ****（幂等、脱敏用）。"""
    out = str(text or "")
    if not out:
        return out
    values: list[str] = []
    try:
        values.extend(_read_secrets().values())
    except Exception:  # noqa: BLE001
        pass
    for name in _SECRET_ENV_NAMES:
        value = os.environ.get(name)
        if value:
            values.append(str(value))
    if extra:
        values.append(str(extra))
    for value in sorted(set(values), key=len, reverse=True):
        if value and len(value) >= 4 and value in out:
            out = out.replace(value, _HINT_MASK)
    return out
