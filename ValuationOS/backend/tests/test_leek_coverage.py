"""历史 v4 分数和当前展示必须能同时追溯，无需本地台账。"""
import json

from app.routers import leek
from app.services.leek import scoring


def test_real_neutral_and_partial_neutral_are_not_placeholders():
    rows = [{"key": key, "score": 50} for key in scoring.DIMENSIONS]
    assert scoring.summarize_scores(rows)["mean"] == 50
    rows[0].update(degraded=True, inputs={"amount_today": 23, "up_ratio": None})
    summary = scoring.summarize_scores(rows)
    assert summary["valid"] == 4 and summary["partial"] == 1
    assert summary["mean"] is None
    assert summary["items"][0]["score"] == 50
    rows.pop()
    summary = scoring.summarize_scores(rows)
    assert summary["valid"] == 3 and summary["mean"] is None
    assert summary["items"][-1]["score"] is None
    assert scoring.summarize_scores([])["valid"] == 0


def test_dec10_list_matches_detail_keeps_raw_but_omits_fallback(monkeypatch, tmp_path):
    scores = [
        {"key": "market_heat", "score": 73},
        {"key": "discussion", "score": 75},
        {"key": "money_effect", "score": 50, "inputs": {}, "degraded": True, "note": "涨停池不可用"},
        {"key": "fear_greed", "score": 50, "inputs": {}, "degraded": True, "note": "炸板池不可用"},
        {"key": "risk_appetite", "score": 56},
    ]
    row = {"date": "2026-12-10", "status": "degraded", "scores": json.dumps(scores),
           "dir_path": str(tmp_path), "created_at": None, "degraded": "[]", "quality": None}
    monkeypatch.setattr(leek, "_records", lambda *args: [row])
    monkeypatch.setattr(leek, "_archive_only_days", lambda known: [])
    item = leek.leek_days()["items"][0]
    summary = item["score_summary"]
    assert summary == leek.leek_day(row["date"])["score_summary"]
    assert item["scores"] == scores
    assert summary["valid"] == 3 and summary["total"] == 5
    assert summary["mean"] is None and summary["partial"] == 0
    assert [s["score"] for s in summary["items"]] == [73, None, 75, None, 56]
    assert summary["items"][1]["note"] == "涨停池不可用"
