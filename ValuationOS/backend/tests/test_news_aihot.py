# -*- coding: utf-8 -*-
"""AI-HOT 新接口适配：schema / gzip / 406 降级 / attribution（mock，不联网）。"""
from __future__ import annotations

import gzip
import json
import urllib.error
from pathlib import Path

import pytest

from app.services import news_aihot

FIXTURES = Path(__file__).parent / "fixtures" / "news"


class FakeResponse:
    def __init__(self, body: bytes, encoding: str = "gzip", status: int = 200):
        self._body = body
        self.headers = {"Content-Encoding": encoding}
        self.status = status

    def read(self, n: int = -1):
        return self._body[:n] if n is not None and n >= 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_parse_payload_schema_and_attribution():
    data = json.loads((FIXTURES / "aihot_api_latest.json").read_text(encoding="utf-8"))
    parsed = news_aihot.parse_payload(data)
    assert parsed["date"] == "2026-12-10"
    assert parsed["generated_at"].startswith("2026-12-10T00:00:22")
    assert parsed["item_count"] == 12
    assert len(parsed["items"]) == 12
    assert parsed["attribution_name"] == "AIHOT"
    md = parsed["markdown"]
    assert "## 模型发布/更新" in md
    assert "Midjourney" in md
    assert "AIHOT" in md
    assert "[查看原文](https://" in md
    # 每个分区重新编号后仍连续
    assert "1. **" in md and "12. **" in md
    first = parsed["items"][0]
    assert first["section"] == "模型发布/更新"
    assert first["url"].startswith("https://")
    assert first["platform"].startswith("X：")


def test_fetch_latest_gzip_and_headers(monkeypatch):
    data = json.loads((FIXTURES / "aihot_api_latest.json").read_text(encoding="utf-8"))
    raw = gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    seen_headers: list[str] = []

    def opener(req, timeout):
        seen_headers.append(req.get_header("Accept-encoding"))
        return FakeResponse(raw, encoding="gzip")

    out = news_aihot.fetch_latest(opener=opener)
    assert out["report"]["date"] == "2026-12-10"
    assert seen_headers
    assert "gzip" in seen_headers[0]


def test_fetch_latest_406_falls_back_to_gzip(monkeypatch):
    """模拟服务端对 br 返回 406：发送 gzip 后成功。"""
    monkeypatch.setattr(news_aihot, "_brotli_available", lambda: True)
    data = json.loads((FIXTURES / "aihot_api_latest.json").read_text(encoding="utf-8"))
    raw = gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    seen: list[str] = []

    def opener(req, timeout):
        header = req.get_header("Accept-encoding") or ""
        seen.append(header)
        if "br" in header:
            raise urllib.error.HTTPError(
                news_aihot.API_URL, 406, "compression-required", {}, None)
        return FakeResponse(raw, encoding="gzip")

    out = news_aihot.fetch_latest(opener=opener)
    assert out["schemaVersion"] == 1
    assert len(seen) == 2
    assert "br" in seen[0]
    assert seen[1] == "gzip"


def test_timeout_maps_to_timeout_kind():
    def opener(req, timeout):
        raise TimeoutError("boom")

    with pytest.raises(news_aihot.AihotError) as exc:
        news_aihot.fetch_latest(opener=opener)
    assert exc.value.kind == "timeout"


def test_fetch_date_uses_dated_url():
    data = json.loads((FIXTURES / "aihot_api_latest.json").read_text(encoding="utf-8"))
    raw = gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    seen: list[str] = []

    def opener(req, timeout):
        seen.append(req.full_url)
        return FakeResponse(raw, encoding="gzip")

    out = news_aihot.fetch_date("2026-11-01", opener=opener)
    assert out["report"]["date"] == "2026-12-10"
    assert seen == ["https://aihot.news/api/v1/dailies/2026-11-01"]
    with pytest.raises(news_aihot.AihotError) as exc:
        news_aihot.fetch_date("bad-day", opener=opener)
    assert exc.value.kind == "schema_error"


def test_http_404_carries_status_for_backfill_gaps():
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "not-found", {}, None)

    with pytest.raises(news_aihot.AihotError) as exc:
        news_aihot.fetch_date("2026-10-15", opener=opener)
    assert exc.value.status == 404


def test_schema_error_on_missing_date():
    data = json.loads((FIXTURES / "aihot_api_latest.json").read_text(encoding="utf-8"))
    data = {**data, "report": {**data["report"], "date": "not-a-date"}}
    with pytest.raises(news_aihot.AihotError) as exc:
        news_aihot.parse_payload(data)
    assert exc.value.kind == "schema_error"

    with pytest.raises(news_aihot.AihotError) as exc2:
        news_aihot.parse_payload({"report": {"date": "2026-12-10"}})
    assert exc2.value.kind == "schema_error"


def test_api_date_not_today_is_kept_as_is():
    """API 返回滞后日期时按 API 日期入库，不伪装当天。"""
    data = {
        "schemaVersion": 1,
        "report": {
            "date": "2026-12-08",
            "generatedAt": "2026-12-08T00:00:00Z",
            "attribution": {"name": "AIHOT", "url": "https://aihot.news/daily/2026-12-08"},
            "sections": [{"label": "行业动态", "items": [{
                "id": "x", "title": "测试条目", "summary": "摘要",
                "source": {"name": "来源"},
                "links": {"original": "https://example.com/x", "aihot": "https://aihot.news/items/x"},
            }]}],
        },
    }
    parsed = news_aihot.parse_payload(data)
    assert parsed["date"] == "2026-12-08"
    assert parsed["item_count"] == 1
