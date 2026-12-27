# -*- coding: utf-8 -*-
"""历史每日总结批量补生成脚本（prompt v3）离线测试：
dry-run 计划 / 升级旧稿 / 缺口跳过 / 幂等 / 预检失败不写 / 默认不写降级稿 /
trigger=backfill 台账 / 连续失败中止。全部 fake LLM，不联网。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.db as db
from app.services import news_brief as brief
from app.services import news_store as store
from app.services.news_trendradar_api import PLATFORMS as TR_PLATFORMS

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BACKFILL = _load("news_summary_backfill_script",
                 ROOT / "scripts" / "news_summary_backfill.py")

DAY = "2026-12-11"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "backfill.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": True, "code": "ok", "message": "ok",
                         "provider_id": "test"})
    db.init_db()
    store.ensure_sources()
    return SimpleNamespace(tmp=tmp_path, news=news_dir)


def _items(prefix: str, source: str, n: int) -> list[dict]:
    return [{
        "title": f"{prefix}标题{i}",
        "what": f"{prefix}发生了什么{i}：具体主体动作与关键数字。",
        "why": f"{prefix}原因{i}：对行业与市场的直接影响。",
        "source": source,
    } for i in range(1, n + 1)]


def _good(ai: int = 4, world: int = 4) -> str:
    return json.dumps({
        "ai_companies": _items("AI ", "AI Hot", ai),
        "world": _items("世界", "TrendRadar·华尔街见闻", world),
    }, ensure_ascii=False)


def _seed_aihot(day: str, n: int = 4):
    items = [{"section": "行业动态", "title": f"{day} AI 条目{i}",
              "summary": f"摘要{i}", "platform": "来源", "rank": None,
              "published_time": None} for i in range(n)]
    store.upsert_digest(
        "aihot", day, title=f"AI HOT 日报 · {day}", body_md="# AI\n",
        item_count=n, parse_status="ok", upstream_status="api_backfill",
        is_adapter=True, items=items)


def _seed_tr(day: str, n_per_platform: int = 2,
             upstream_status: str = "ok", fetched_at: str | None = None,
             force: bool = False):
    items = []
    for plat in TR_PLATFORMS:
        name = plat["name"]
        for i in range(n_per_platform):
            items.append({
                "section": name,
                "title": f"{name}宏观政策与市场热点{i}",
                "summary": None, "url": f"https://example.com/{name}/{i}",
                "platform": name, "rank": i + 1, "published_time": None,
            })
    store.upsert_digest(
        "trendradar", day, title=f"TrendRadar 日报 · {day}",
        body_md="# 热榜\n", item_count=len(items), parse_status="ok",
        upstream_status=upstream_status, is_adapter=False, items=items,
        fetched_at=fetched_at, force=force)


def _seed_day(day: str, ai_n: int = 4):
    _seed_aihot(day, ai_n)
    _seed_tr(day)


def _put_summary(day: str, *, status: str = "ok", mode: str = "llm",
                 prompt_version: str = "news_daily_brief/v1",
                 trigger: str = "manual", body: str = "# 旧稿\n"):
    brief._upsert_summary({
        "date": day, "status": status, "mode": mode,
        "model": "m" if mode == "llm" else None, "trigger": trigger,
        "generated_at": f"{day}T09:00:00+08:00",
        "updated_at": f"{day}T09:00:00+08:00", "error": None,
        "body_md": body,
        "meta": {"prompt_version": prompt_version,
                 "data_dates": {"aihot": day, "trendradar": day},
                 "gaps": []},
        "input": {},
    })


def _numbered(body: str, heading: str) -> list[str]:
    section = body.split(f"## {heading}", 1)[1]
    section = section.split("\n## ", 1)[0]
    return [line for line in section.splitlines()
            if line[:1].isdigit() and ". " in line[:4]]


def _content_part(body: str) -> str:
    """总结正文（不含系统追加的数据口径段）。"""
    return body.split("\n## 数据口径（自动）")[0]


# ---------------------------------------------------------------------------
# dry-run
# ---------------------------------------------------------------------------
def test_dry_run_plan_lists_upgrades_gaps_and_missing(env):
    dates = [f"2026-12-{d:02d}" for d in range(1, 24)]
    for day in dates:
        _seed_aihot(day)
        if day == "2026-12-03":
            continue                       # 真缺口日：TrendRadar 无 digest
        _seed_tr(day)
    _put_summary("2026-12-11", status="ok", mode="llm",
                 prompt_version="news_daily_brief/v1")
    _put_summary("2026-12-13", status="fallback", mode="fallback",
                 prompt_version="news_daily_brief/v1")
    _put_summary("2026-12-23", status="ok", mode="llm",
                 prompt_version="news_daily_brief/v2")

    out = BACKFILL.run_backfill(dates, apply=False)
    assert out["status"] == "dry-run" and out["exit_code"] == 0
    counts = out["counts"]
    assert counts["range_days"] == 23
    assert counts["candidates"] == 22
    assert counts["missing_days"] == 1
    assert counts["generate"] == 19
    assert counts["upgrade"] == 3
    assert counts["skip_done"] == 0
    # 缺口日：12-03 标注跳过
    assert [g["date"] for g in out["gap_days"]] == ["2026-12-03"]
    assert "TrendRadar" in out["gap_days"][0]["reasons"][0]
    # 已有旧稿按策略标记升级（12-11 v1 ok / 12-13 fallback / 12-23 v2 ok）
    upgrades = {u["date"]: u["existing"] for u in out["upgrades"]}
    assert list(upgrades) == ["2026-12-11", "2026-12-13", "2026-12-23"]
    assert upgrades["2026-12-11"]["prompt_version"] == "news_daily_brief/v1"
    assert upgrades["2026-12-11"]["status"] == "ok"
    assert upgrades["2026-12-13"]["mode"] == "fallback"
    assert upgrades["2026-12-23"]["prompt_version"] == "news_daily_brief/v2"
    by_date = {r["date"]: r for r in out["results"]}
    assert by_date["2026-12-03"]["action"] == "gap"
    assert by_date["2026-12-03"]["status"] == "gap_skipped"
    for day in ("2026-12-11", "2026-12-13", "2026-12-23"):
        assert by_date[day]["action"] == "upgrade"
    for day in [f"2026-12-{d:02d}" for d in range(14, 23)]:
        assert by_date[day]["action"] == "generate"
        assert by_date[day]["readiness"] == "ready"
        assert by_date[day]["aihot_candidates"] == 4
        assert by_date[day]["trendradar_candidates"] > 0
    assert by_date["2026-12-12"]["action"] == "generate"
    # dry-run 不写库/不写正文/不记台账
    assert len(brief.list_summaries(100)) == 3
    assert brief.list_summary_runs() == []
    assert not (env.news / "summary").exists()
    assert brief.get_summary("2026-12-14") is None


def test_plan_day_marks_snapshot_before_08_and_missing(env):
    _seed_aihot("2026-12-11")
    _seed_tr("2026-12-11", upstream_status="newsnow_snapshot",
             fetched_at="2026-12-11T01:25:00+08:00")
    plan = BACKFILL.plan_day("2026-12-11")
    assert plan["action"] == "gap"
    assert any("08:00" in r or "早于" in r for r in plan["reasons"])
    # 04-22→07-02 单源日（无 TrendRadar）→ gap（不生成单源总结）
    _seed_aihot("2026-05-01")
    plan2 = BACKFILL.plan_day("2026-05-01")
    assert plan2["action"] == "gap"
    assert "TrendRadar" in plan2["reasons"][0]


# ---------------------------------------------------------------------------
# apply：生成 / 升级 / 幂等 / 台账 / 低候选
# ---------------------------------------------------------------------------
def test_apply_generates_upgrades_records_backfill_and_is_idempotent(
        env, monkeypatch):
    for day in ("2026-12-11", "2026-12-13", "2026-12-14"):
        _seed_aihot(day, n=2)              # 低候选：AI 仅 2 条 → 放宽下限
        _seed_tr(day)
    _put_summary("2026-12-11", status="ok", mode="llm",
                 prompt_version="news_daily_brief/v1", body="# 旧 v1\n")
    _put_summary("2026-12-13", status="fallback", mode="fallback",
                 prompt_version="news_daily_brief/v1", body="# 旧降级\n")
    calls: list[str] = []
    monkeypatch.setattr(
        brief, "_default_run_claude",
        lambda p: calls.append(p) or _good(ai=2, world=3))

    days = ["2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14"]
    out = BACKFILL.run_backfill(days, apply=True)
    assert out["status"] == "succeeded" and out["exit_code"] == 0
    counts = out["counts"]
    # 12-12 无任何 digest → 缺口跳过；其余 3 天（2 升级 + 1 生成）全部 ok
    assert counts["candidates"] == 3 and counts["missing_days"] == 1
    assert counts["ok"] == 3 and counts["degraded"] == 0
    assert counts["failed"] == 0 and counts["fallback"] == 0
    assert counts["upgrade"] == 2 and counts["upgraded_done"] == 2
    assert counts["generate"] == 1
    assert len(calls) == 3
    assert [g["date"] for g in out["gap_days"]] == ["2026-12-12"]

    for day in ("2026-12-11", "2026-12-13", "2026-12-14"):
        row = brief.get_summary(day)
        assert row["mode"] == "llm" and row["status"] == "ok"
        assert row["trigger"] == "backfill"
        assert row["meta"]["prompt_version"] == "news_daily_brief/v3"
        assert row["meta"]["trigger"] == "backfill"
        assert row["meta"]["data_dates"] == {"aihot": day,
                                             "trendradar": day}
        body = row["body_md"]
        content = _content_part(body)
        assert "news_daily_brief/v3" in body
        assert "为什么重要：" in content and "说明：" not in content
        assert len(_numbered(body, brief.AI_HEADING)) == 2  # 输入不足 2 条放宽
        assert len(_numbered(body, brief.WORLD_HEADING)) == 3
        path = env.news / "summary" / f"{day}.md"
        assert path.exists() and path.read_text(encoding="utf-8") == body

    runs = brief.list_summary_runs(20)
    assert len(runs) == 3
    for run in runs:
        assert run["trigger"] == "backfill"
        assert run["status"] == "ok" and run["mode"] == "llm"
        assert run["prompt_version"] == "news_daily_brief/v3"
        assert run["data_dates"] == {"aihot": run["date"],
                                     "trendradar": run["date"]}
    assert set(r["date"] for r in runs) == {
        "2026-12-11", "2026-12-13", "2026-12-14"}

    # 幂等：重复运行全部 skipped，不再调用模型、不新增台账、不改正文
    before_bodies = {d: brief.get_summary(d)["body_md"]
                     for d in ("2026-12-11", "2026-12-13", "2026-12-14")}
    again = BACKFILL.run_backfill(days, apply=True)
    assert again["status"] == "succeeded" and again["exit_code"] == 0
    ac = again["counts"]
    assert ac["skip_done"] == 3 and ac["skipped"] == 3
    assert ac["ok"] == 0 and ac["upgraded_done"] == 0
    assert ac["missing_days"] == 1
    assert len(calls) == 3
    assert len(brief.list_summary_runs(20)) == 3
    for d, body in before_bodies.items():
        assert brief.get_summary(d)["body_md"] == body


def test_zero_item_aihot_day_generates_degraded_uncovered_and_rerun_skips(
        env, monkeypatch):
    """AI Hot 当日 digest 存在但 0 条 → 仍属双源同日候选：AI 板块“输入未覆盖”，
    status=degraded；重复运行 skip（幂等）。"""
    day = "2026-12-05"
    store.upsert_digest(
        "aihot", day, title="AI HOT 日报", body_md="# AI\n", item_count=0,
        parse_status="ok", upstream_status="ok", is_adapter=True, items=[])
    _seed_tr(day)
    calls: list[str] = []
    monkeypatch.setattr(
        brief, "_default_run_claude",
        lambda p: calls.append(p) or _good(ai=0, world=4))

    out = BACKFILL.run_backfill([day], apply=True)
    assert out["status"] == "succeeded"
    assert out["counts"]["degraded"] == 1 and out["counts"]["ok"] == 0
    row = brief.get_summary(day)
    assert row["status"] == "degraded" and row["mode"] == "llm"
    assert row["trigger"] == "backfill"
    assert row["meta"]["data_dates"] == {"aihot": day, "trendradar": day}
    assert row["meta"]["prompt_version"] == "news_daily_brief/v3"
    body = row["body_md"]
    ai_lines = _numbered(body, brief.AI_HEADING)
    assert len(ai_lines) == 1 and ai_lines[0].startswith("1. **输入未覆盖**")
    assert len(_numbered(body, brief.WORLD_HEADING)) == 4
    assert "为什么重要：" in body

    again = BACKFILL.run_backfill([day], apply=True)
    assert again["status"] == "succeeded"
    assert again["counts"]["skip_done"] == 1
    assert again["counts"]["skipped"] == 1
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# 预检失败 / 默认不写 fallback / 连续失败中止 / 跨日守卫
# ---------------------------------------------------------------------------
def test_preflight_failure_exits_before_writing(env, monkeypatch):
    _seed_day("2026-12-14")
    gen_calls: list[str] = []
    failing = lambda: {"ok": False, "code": "auth_unavailable",
                       "message": "本机 Claude CLI 未登录"}  # noqa: E731
    out = BACKFILL.run_backfill(
        ["2026-12-14"], apply=True,
        run_generate=lambda day: gen_calls.append(day) or {},
        preflight=failing)
    assert out["status"] == "preflight_failed"
    assert out["exit_code"] == 3
    assert out["preflight"]["code"] == "auth_unavailable"
    assert gen_calls == []
    assert brief.get_summary("2026-12-14") is None
    assert brief.list_summary_runs() == []
    assert not (env.news / "summary").exists()
    # dry-run 同样预检失败退出
    out2 = BACKFILL.run_backfill(["2026-12-14"], apply=False,
                                 preflight=failing)
    assert out2["exit_code"] == 3 and out2["status"] == "preflight_failed"

    # main() 退出码 3（预检失败不写）；同时传 --dry-run/--apply → 2
    monkeypatch.setattr(
        brief.ai_providers, "preflight",
        lambda *a, **k: {"ok": False, "code": "auth_unavailable",
                         "message": "未登录"})
    rc = BACKFILL.main(["--apply", "--from", "2026-12-14",
                        "--to", "2026-12-14"])
    assert rc == 3
    assert brief.get_summary("2026-12-14") is None
    assert brief.list_summary_runs() == []
    assert BACKFILL.main(["--dry-run", "--apply"]) == 2
    assert BACKFILL.main(["--from", "2026-13-01", "--to", "2026-12-14"]) == 2


def test_model_failure_writes_no_fallback_and_preserves_old(env, monkeypatch):
    _seed_aihot("2026-12-14", n=3)
    _seed_tr("2026-12-14")
    _put_summary("2026-12-13", status="fallback", mode="fallback",
                 prompt_version="news_daily_brief/v1", trigger="auto",
                 body="# 旧降级稿\n")
    _seed_day("2026-12-13")

    def boom(prompt):
        raise RuntimeError("model offline")

    monkeypatch.setattr(brief, "_default_run_claude", boom)
    # 无旧稿 + 模型失败：默认不写降级稿（重试 1 次 → 共 2 次尝试）
    out = BACKFILL.run_backfill(["2026-12-14"], apply=True, retries=1)
    assert out["status"] == "failed" and out["exit_code"] == 1
    assert out["counts"]["failed"] == 1 and out["counts"]["fallback"] == 0
    assert out["failed"][0]["date"] == "2026-12-14"
    assert out["failed"][0]["attempts"] == 2
    assert "offline" in out["failed"][0]["error"]
    assert brief.get_summary("2026-12-14") is None
    assert not (env.news / "summary" / "2026-12-14.md").exists()
    runs = brief.list_summary_runs(20)
    assert len(runs) == 2
    assert all(r["trigger"] == "backfill" and r["status"] == "failed"
               and r["mode"] is None for r in runs)
    assert runs[0]["reason"] == "model_error"
    with db.connect() as conn:
        modes = [r["mode"] for r in conn.execute(
            "SELECT mode FROM news_summaries WHERE date='2026-12-14'"
        ).fetchall()]
    assert modes == []                      # 12-14 未写任何降级稿

    # 已有旧稿（fallback）+ 模型失败：保留旧稿，不覆盖
    out2 = BACKFILL.run_backfill(["2026-12-13"], apply=True, retries=0)
    assert out2["counts"]["failed"] == 1
    old = brief.get_summary("2026-12-13")
    assert old["mode"] == "fallback" and old["body_md"] == "# 旧降级稿\n"
    assert old["trigger"] == "auto" and old["meta"]["prompt_version"] \
        == "news_daily_brief/v1"

    # 模型输出不合法（非 JSON）→ 同样 failed，不写降级稿
    monkeypatch.setattr(brief, "_default_run_claude",
                        lambda p: "### 不是 JSON")
    out3 = BACKFILL.run_backfill(["2026-12-14"], apply=True, retries=0)
    assert out3["counts"]["failed"] == 1
    assert brief.get_summary("2026-12-14") is None


def test_allow_fallback_explicit_writes_fallback_v3_structure(env, monkeypatch):
    _seed_day("2026-12-14")

    def boom(prompt):
        raise RuntimeError("offline")

    monkeypatch.setattr(brief, "_default_run_claude", boom)
    out = BACKFILL.run_backfill(["2026-12-14"], apply=True, retries=0,
                                allow_fallback=True)
    assert out["counts"]["fallback"] == 1
    row = brief.get_summary("2026-12-14")
    assert row["mode"] == "fallback" and row["status"] == "fallback"
    assert row["trigger"] == "backfill"
    body = row["body_md"]
    content = _content_part(body)
    assert "为什么重要：" in content and "说明：" not in content
    assert "自动降级" in body
    assert row["meta"]["prompt_version"] == "news_daily_brief/v3"


def test_consecutive_failures_abort_remaining_days(env):
    for d in range(10, 14):
        _seed_day(f"2026-12-{d:02d}")
    days = [f"2026-12-{d:02d}" for d in range(10, 14)]
    out = BACKFILL.run_backfill(
        days, apply=True, retries=0, max_consecutive_failures=2,
        run_generate=lambda day: {"status": "failed", "error": "boom"})
    assert out["status"] == "aborted" and out["exit_code"] == 1
    assert out["aborted"] is True and out["aborted_at"] == "2026-12-11"
    assert out["counts"]["failed"] == 2
    assert out["not_attempted_days"] == 2
    assert [f["date"] for f in out["failed"]] == ["2026-12-10",
                                                  "2026-12-11"]
    assert out["results"][-1]["status"] == "aborted"


def test_backfill_generate_guard_rejects_cross_day_and_writes_nothing(env):
    # AI Hot 最新只到 12-10；TrendRadar 有 12-11 → 跨日，不得生成
    _seed_aihot("2026-12-10")
    _seed_tr("2026-12-11")
    calls: list[str] = []
    out = brief.generate(
        "2026-12-11", trigger="backfill", force=True,
        run_claude=lambda p: calls.append(p) or _good())
    assert out["status"] == "skipped"
    assert out["reason"] == "cross_day_not_allowed"
    assert calls == []
    assert brief.get_summary("2026-12-11") is None
    runs = brief.list_summary_runs(10)
    assert len(runs) == 1
    assert runs[0]["trigger"] == "backfill"
    assert runs[0]["status"] == "skipped"
    assert runs[0]["reason"] == "cross_day_not_allowed"
    # 快照早于 08:00 也不算双源同日
    _seed_aihot("2026-12-11")
    _seed_tr("2026-12-11", upstream_status="newsnow_snapshot",
             fetched_at="2026-12-11T01:25:00+08:00", force=True)
    out2 = brief.generate("2026-12-11", trigger="backfill", force=True,
                          run_claude=lambda p: calls.append(p) or _good())
    assert out2["status"] == "skipped"
    assert out2["reason"] == "cross_day_not_allowed"
    assert calls == []
    assert brief.get_summary("2026-12-11") is None


def test_parse_range_defaults_and_validation():
    days = BACKFILL.parse_range(BACKFILL.DEFAULT_FROM, BACKFILL.DEFAULT_TO)
    assert len(days) == 174 and days[0] == "2026-07-03" \
        and days[-1] == "2026-12-23"
    with pytest.raises(ValueError):
        BACKFILL.parse_range("2026-12-23", "2026-07-03")
    with pytest.raises(ValueError):
        BACKFILL.parse_range("bad", "2026-12-23")
