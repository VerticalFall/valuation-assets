# -*- coding: utf-8 -*-
"""SPA fallback 回归：绝不返回 frontend/dist 之外的文件（防路径穿越）。"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

import app.main as main_module


@pytest.fixture()
def dist(tmp_path, monkeypatch):
    root = tmp_path / "dist"
    root.mkdir()
    (root / "index.html").write_text("<html>spa-index</html>", encoding="utf-8")
    (root / "app.js").write_text("console.log('asset')", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET-OUTSIDE-DIST", encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", root)
    return root


def _response_path(response) -> Path:
    assert isinstance(response, FileResponse)
    return Path(response.path)


def test_serves_static_file_inside_dist(dist):
    assert _response_path(main_module.spa_fallback("app.js")) == (dist / "app.js")


def test_unknown_spa_route_gets_index(dist):
    assert _response_path(main_module.spa_fallback("settings")) == (dist / "index.html")


def test_parent_traversal_rejected(dist):
    with pytest.raises(HTTPException) as exc:
        main_module.spa_fallback("../secret.txt")
    assert exc.value.status_code == 404


def test_absolute_path_rejected(dist):
    with pytest.raises(HTTPException):
        main_module.spa_fallback("C:\\Windows\\win.ini")


@pytest.mark.parametrize("url", [
    "/..%2Fsecret.txt",
    "/%2E%2E/secret.txt",
    "/..%5Csecret.txt",
])
def test_encoded_traversal_never_leaks_via_http(dist, url):
    client = TestClient(main_module.app)
    resp = client.get(url)
    assert "TOP-SECRET-OUTSIDE-DIST" not in resp.text
    # 404（被拒）或 SPA index 均可接受，但绝不能是真实文件内容。
    assert resp.status_code in (200, 404)
    if resp.status_code == 200:
        assert "spa-index" in resp.text
