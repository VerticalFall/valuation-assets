# -*- coding: utf-8 -*-
"""系统地图路由：只读清单、白名单目录 reveal、白名单文档查看。

安全约束（与 PM 评审一致）：
- GET /api/system-map 恒 200（服务层分段降级，路由层再兜底）；
- POST /api/system-map/reveal 只接受 {"key": str}，key 仅查服务端 registry 白名单，
  不接受任意路径；要求 Content-Type: application/json 且 X-VOS-Action: reveal；
- GET /api/system-map/doc/{key} 仅白名单 md/txt，≤1MB，且必须位于 vault_root 之下；
- 响应不包含 secrets.json 或任何密钥内容。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from ..config import get_settings
from ..services import system_map as system_map_service

log = logging.getLogger("valuationos.system_map")
router = APIRouter(tags=["system-map"])

REVEAL_ACTION_HEADER = "X-VOS-Action"
REVEAL_ACTION_VALUE = "reveal"


@router.get("/system-map")
def system_map_get():
    """系统地图完整清单 + 只读统计 + 索引。页面级恒 200。"""
    try:
        return system_map_service.build_payload()
    except Exception as exc:  # 防御性兜底：build_payload 理论上不再抛错
        log.exception("system-map payload 构建失败，返回降级结构")
        return system_map_service.fallback_payload(str(exc))


@router.post("/system-map/reveal")
async def system_map_reveal(request: Request):
    """在资源管理器中打开白名单目录（仅用户点击触发；测试必须 monkeypatch opener）。"""
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise HTTPException(400, detail="需要 Content-Type: application/json")
    if request.headers.get(REVEAL_ACTION_HEADER) != REVEAL_ACTION_VALUE:
        raise HTTPException(
            400,
            detail=f"缺少或错误的 {REVEAL_ACTION_HEADER} 请求头（应为 {REVEAL_ACTION_VALUE}）",
        )
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, detail="请求体必须是 JSON 对象") from None
    key = body.get("key") if isinstance(body, dict) else None
    if not isinstance(key, str) or not key.strip():
        raise HTTPException(400, detail="缺少字符串字段 key")
    key = key.strip()

    settings = get_settings()
    path = system_map_service.resolve_open_key(key, settings)
    if path is None:
        raise HTTPException(400, detail=f"未知的目录键：{key}")
    if not system_map_service.is_openable(key):
        raise HTTPException(403, detail="该项不可打开（可能包含凭据），请仅复制路径")
    try:
        exists = path.exists()
    except OSError:
        exists = False
    if not exists:
        raise HTTPException(404, detail="路径不存在")
    try:
        ok = system_map_service.open_path(path)
    except Exception:
        log.warning("reveal 打开失败：%s", key, exc_info=True)
        ok = False
    if not ok:
        raise HTTPException(500, detail="打开失败，请复制路径后在资源管理器中打开")
    return {"ok": True, "key": key, "path": str(path)}


@router.get("/system-map/doc/{key}")
def system_map_doc(key: str):
    """白名单本地文档只读查看（md/txt，≤1MB，必须位于 vault_root 之下）。"""
    settings = get_settings()
    try:
        path = system_map_service.resolve_doc(key, settings)
    except KeyError:
        raise HTTPException(404, detail="未知文档") from None
    except FileNotFoundError:
        raise HTTPException(404, detail="文档不存在") from None
    except PermissionError as exc:
        raise HTTPException(403, detail=str(exc) or "文档不可访问") from None
    media_type = ("text/markdown; charset=utf-8"
                  if path.suffix.lower() == ".md"
                  else "text/plain; charset=utf-8")
    return FileResponse(path, media_type=media_type)
