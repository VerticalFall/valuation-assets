# -*- coding: utf-8 -*-
"""源清理脚本离线测试：备份→删除→审计、幂等（重复 apply 0 行）、保留每日精选。

临时 SQLite + 临时 vault，不联网。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.db as db
from app.services import news_store as store

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PRUNE = _load("news_prune_script", ROOT / "scripts" / "news_prune_sources.py")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "prune.db")
    news_dir = tmp_path / "news"
    monkeypatch.setattr(store, "NEWS_DIR", news_dir)
    monkeypatch.setattr(store, "VAULT_DIR", news_dir / "vault")
    monkeypatch.setattr(store, "ADAPTER_DIR", news_dir / "adapter")
    monkeypatch.setattr(store, "STATE_FILE", news_dir / "state.json")
    db.init_db()
    store.ensure_sources()

    vault = news_dir / "vault"
    for key, count in (("xtweets", 2), ("followbuilders", 1), ("aihot", 1),
                       ("trendradar", 1), ("daily_picks", 1)):
        d = vault / key
        d.mkdir(parents=True, exist_ok=True)
        for i in range(count):
            (d / f"2026-12-0{i + 1}.md").write_text(f"# {key} {i}\n", encoding="utf-8")

    store.upsert_digest(
        "xtweets", "2026-12-01", title="X", body_md="# X\n",
        item_count=1, upstream_status="ok",
        items=[{"title": "推文"}])
    store.upsert_digest(
        "followbuilders", "2026-12-01", title="FB", body_md="# FB\n",
        item_count=0, upstream_status="ok", items=[])
    store.upsert_digest(
        "aihot", "2026-12-10", title="AI", body_md="# AI\n",
        item_count=1, upstream_status="api_ok", is_adapter=True,
        items=[{"title": "AI 条目"}])
    store.upsert_digest(
        "trendradar", "2026-12-08", title="TR", body_md="# TR\n",
        item_count=1, upstream_status="ok", items=[{"title": "新闻"}])
    store.upsert_digest(
        "daily_picks", "2026-12-08", title="精选", body_md="# 精选\n",
        item_count=1, upstream_status="ok", items=[{"title": "精选条目"}])
    # 模拟历史 news_sources 行（生产环境有 2 行）
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO news_sources(source_key,name,kind,enabled) "
            "VALUES('xtweets','X-Tweets','daily_report',1)")
        conn.execute(
            "INSERT OR IGNORE INTO news_sources(source_key,name,kind,enabled) "
            "VALUES('followbuilders','FollowBuilders','daily_report',1)")

    store.save_state({"repo": {
        "files_by_source": {"xtweets": 2, "followbuilders": 1, "aihot": 1},
        "error": None,
    }})
    return SimpleNamespace(tmp=tmp_path, news=news_dir, vault=vault)


def _db_counts():
    with db.connect() as conn:
        xd = conn.execute(
            "SELECT COUNT(*) n FROM news_digests WHERE source IN "
            "('xtweets','followbuilders')").fetchone()["n"]
        xi = conn.execute(
            "SELECT COUNT(*) n FROM news_items WHERE source IN "
            "('xtweets','followbuilders')").fetchone()["n"]
        xs = conn.execute(
            "SELECT COUNT(*) n FROM news_sources WHERE source_key IN "
            "('xtweets','followbuilders')").fetchone()["n"]
        picks = conn.execute(
            "SELECT COUNT(*) n FROM news_digests WHERE source='daily_picks'"
        ).fetchone()["n"]
        picks_items = conn.execute(
            "SELECT COUNT(*) n FROM news_items WHERE source='daily_picks'"
        ).fetchone()["n"]
    return int(xd), int(xi), int(xs), int(picks), int(picks_items)


def test_dry_run_makes_no_changes(env):
    before = _db_counts()
    result = PRUNE.run(dry_run=True)
    assert result["status"] == "planned"
    assert result["would_delete"]["news_digests"] == 2
    assert result["would_delete"]["vault_files"] == 3
    assert _db_counts() == before
    assert (env.vault / "xtweets").exists()
    assert not (env.news / PRUNE.BACKUP_DIRNAME).exists()


def test_apply_backup_delete_audit_and_keep_picks(env):
    result = PRUNE.run(dry_run=False)
    assert result["status"] == "applied"
    assert result["deleted"]["news_digests"] == 2
    assert result["deleted"]["news_items"] == 1
    assert result["deleted"]["news_sources"] == 2
    assert result["deleted"]["vault_files"] == 3
    assert result["deleted"]["vault_dirs"] == {"xtweets": 2, "followbuilders": 1}

    # DB：已删源零残留；精选数据保留且元数据归档
    xd, xi, xs, picks, picks_items = _db_counts()
    assert (xd, xi, xs) == (0, 0, 0)
    assert picks == 1 and picks_items == 1
    with db.connect() as conn:
        row = conn.execute(
            "SELECT kind,enabled,cadence FROM news_sources "
            "WHERE source_key='daily_picks'").fetchone()
    assert row["kind"] == "editorial_picks_archive"
    assert row["enabled"] == 0 and row["cadence"] == "frozen"

    # vault：两目录删除，核心/精选目录保留
    assert not (env.vault / "xtweets").exists()
    assert not (env.vault / "followbuilders").exists()
    for keep in ("aihot", "trendradar", "daily_picks"):
        assert (env.vault / keep).exists()

    # state.files_by_source 已更新
    state = store.load_state()
    files = state["repo"]["files_by_source"]
    assert "xtweets" not in files and "followbuilders" not in files
    assert files["aihot"] == 1
    assert "removed_sources" in state["repo"]

    # 备份 + 审计 + 保留期
    backup = env.news / PRUNE.BACKUP_DIRNAME
    assert backup.exists()
    db_backups = list(backup.glob("valuationos.db.backup-*"))
    assert len(db_backups) == 1 and db_backups[0].stat().st_size > 0
    assert list(backup.glob("state.json-*"))
    assert (backup / "vault" / "xtweets" / "2026-12-01.md").exists()
    assert (backup / "vault" / "followbuilders" / "2026-12-01.md").exists()
    audits = list(backup.glob("audit-*.json"))
    assert len(audits) == 1
    audit = json.loads(audits[0].read_text(encoding="utf-8"))
    assert audit["operation"] == "remove_sources"
    assert audit["status"] == "applied"
    assert audit["sources_removed"] == ["xtweets", "followbuilders"]
    assert audit["retention_days"] == 30
    assert audit["daily_picks"]["action"] == "kept_archive"
    assert audit["daily_picks"]["digests"] == 1
    assert audit["deleted"]["vault_files"] == 3
    assert audit["delete_backup_after"]
    assert (backup / "RETENTION.txt").exists()


def test_repeat_apply_is_noop(env):
    first = PRUNE.run(dry_run=False)
    assert first["status"] == "applied"
    backup = env.news / PRUNE.BACKUP_DIRNAME
    audits_before = len(list(backup.glob("audit-*.json")))
    db_backups_before = len(list(backup.glob("valuationos.db.backup-*")))

    second = PRUNE.run(dry_run=False)
    assert second["status"] == "already_clean"
    assert second["deleted"] == {"news_digests": 0, "news_items": 0,
                                 "news_sources": 0, "vault_files": 0}
    assert len(list(backup.glob("audit-*.json"))) == audits_before
    assert len(list(backup.glob("valuationos.db.backup-*"))) == db_backups_before
    # 核心与精选数据不受影响
    xd, xi, xs, picks, picks_items = _db_counts()
    assert (xd, xi, xs) == (0, 0, 0)
    assert picks == 1 and picks_items == 1
