# -*- coding: utf-8 -*-
"""SQLite 元数据层：任务、报告索引、韭菜指数、确认单。"""
from __future__ import annotations

import sqlite3

from .config import DATA_DIR

DB_PATH = DATA_DIR / "valuationos.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,                 -- research | leek
    status TEXT NOT NULL,               -- queued | running | succeeded | failed | canceled
    title TEXT,
    params TEXT,                        -- JSON
    intake TEXT,                        -- JSON：确认单问答
    session_id TEXT,
    log_path TEXT,
    output_dir TEXT,
    error TEXT,
    usage TEXT,                         -- JSON
    created_at TEXT,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    code TEXT,
    market TEXT,
    name TEXT,
    report_date TEXT,
    title TEXT,
    rating TEXT,
    quality TEXT,
    confidence TEXT,
    dir_path TEXT,
    source TEXT,                        -- workshop | history
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS leek_days (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD（交易日）
    status TEXT,
    scores TEXT,                        -- JSON：五温度计
    dir_path TEXT,
    degraded TEXT,                      -- JSON：缺失/降级输入清单
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS intake_sessions (
    id TEXT PRIMARY KEY,
    company TEXT,
    market TEXT,
    code TEXT,
    questions TEXT,                     -- JSON
    answers TEXT,                       -- JSON
    status TEXT,                        -- open | confirmed | expired
    created_at TEXT
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
