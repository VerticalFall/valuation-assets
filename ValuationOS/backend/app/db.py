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
    code TEXT,                          -- 规范化代码（600519.SH / 00700.HK / AAPL / 000660.KS）
    market TEXT,                        -- 白名单：A股 | 港股 | 美股 | 韩股 | 未知
    name TEXT,
    report_date TEXT,
    title TEXT,
    rating TEXT,
    quality TEXT,                       -- 规范化为整数分值（写入 int，TEXT 亲和存为字符串）
    confidence TEXT,                    -- 统一 0-100 整数（原始值见 raw_confidence）
    dir_path TEXT,
    source TEXT,                        -- workshop | history
    created_at TEXT,
    raw_code TEXT,                      -- 目录名原始代码（追溯用，不参与展示）
    raw_market TEXT,                    -- 目录名原始市场（追溯用）
    raw_title TEXT,                     -- 清洗前标题
    raw_quality TEXT,                   -- 原始质量分文本
    raw_confidence TEXT,                -- 原始置信度文本
    confidence_label TEXT,              -- 高 | 中高 | 中 | 中低 | 低
    version INTEGER,                    -- 同公司同报告日的第几版（从 1 起）
    is_latest INTEGER,                  -- 1 = 该组最新版
    file_mtime REAL                     -- 主 Markdown 修改时间（版本排序依据）
);

CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(report_date);

-- 每次内容修订只追加一条研究事实记录。原始附件继续留在个人库。
CREATE TABLE IF NOT EXISTS report_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL,
    code TEXT, market TEXT, report_date TEXT, version INTEGER,
    captured_at TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshot_report ON report_snapshots(report_id, id);
CREATE INDEX IF NOT EXISTS idx_snapshot_company ON report_snapshots(code, market, report_date);
CREATE TABLE IF NOT EXISTS report_checks (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES report_snapshots(id),
    checked_at TEXT NOT NULL,
    note TEXT NOT NULL,
    closed INTEGER NOT NULL CHECK(closed IN (0,1))
);
CREATE INDEX IF NOT EXISTS idx_checks_snapshot ON report_checks(snapshot_id, id);

-- 旧报告“标记无效”：只存元数据，不删除/不改写原始文件；重扫索引保留标记。
CREATE TABLE IF NOT EXISTS report_invalidations (
    report_id TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT
);

CREATE TABLE IF NOT EXISTS leek_days (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD（交易日）
    status TEXT,
    scores TEXT,                        -- JSON：五温度计
    dir_path TEXT,
    degraded TEXT,                      -- JSON：缺失/降级输入清单
    quality TEXT,                       -- JSON：关键数据完整性（布尔/覆盖率/来源）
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

CREATE TABLE IF NOT EXISTS leek_runs (
    id TEXT PRIMARY KEY,
    date TEXT,                          -- 报告所属交易日 YYYY-MM-DD
    trigger TEXT,                       -- auto | manual | catch_up | retry | backfill
    status TEXT,                        -- running | succeeded | degraded | failed | canceled
    stage TEXT,                         -- collect/score/narrate/render/archive/done ...
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT                   -- JSON：执行摘要（分数/质量/时长/文件等）
);

CREATE INDEX IF NOT EXISTS idx_leek_runs_date ON leek_runs(date);
CREATE INDEX IF NOT EXISTS idx_leek_runs_started ON leek_runs(started_at);

CREATE TABLE IF NOT EXISTS national_team_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,                       -- auto | manual | catch_up | retry
    status TEXT,                        -- running | succeeded | degraded | failed
    stage TEXT,                         -- 1/8 ... 8/8 | done
    started_at TEXT,
    finished_at TEXT,
    share_date TEXT,                    -- 沪市 11 只逐日份额末日
    price_date TEXT,
    total_mv REAL,
    net_wide REAL,                      -- 沪市 11 只宽基当日净申购
    net_growth REAL,                    -- 沪市 11 只成长当日净申购
    full_net REAL,                      -- 16 只全口径（缺基准/价格时为 NULL，不写 0）
    model_ok INTEGER,
    stale INTEGER,
    payload_path TEXT,
    html_path TEXT,
    log_path TEXT,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_nt_runs_started ON national_team_runs(started_at);

-- ---------------------------------------------------------------------------
-- 红利指数/ETF 数据底座（E1）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dividend_index (
    code TEXT PRIMARY KEY,
    name TEXT,
    publisher TEXT,
    base_date TEXT,
    launch_date TEXT,
    sample_size INTEGER,
    methodology_summary TEXT,
    weighting TEXT,
    rebalance TEXT,
    constraints TEXT,
    methodology_version TEXT,
    methodology_effective TEXT,
    source_url TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS dividend_index_daily (
    code TEXT NOT NULL,
    date TEXT NOT NULL,
    close REAL,
    pe_ttm REAL,
    amount REAL,                        -- 成交金额（中证 index_hist_csindex，亿元）
    total_return REAL,                  -- 全收益指数收盘（同一 date 对齐）
    source TEXT,
    fetched_at TEXT,
    UNIQUE(code, date)
);
CREATE INDEX IF NOT EXISTS idx_div_daily_code_date ON dividend_index_daily(code, date);

CREATE TABLE IF NOT EXISTS dividend_index_snapshot (
    code TEXT NOT NULL,
    asof TEXT NOT NULL,                 -- 价格/PE 数据日
    close REAL,
    pe_ttm REAL,
    pe_pct_5y REAL,
    pe_pct_10y REAL,
    price_baseline REAL,
    price_band_low REAL,
    price_band_high REAL,
    price_z REAL,
    dy1 REAL,
    dy2 REAL,
    tr_1y REAL,
    tr_3y REAL,
    tr_5y REAL,
    weight_asof TEXT,
    source TEXT,
    fetched_at TEXT,
    -- 扩展列：估值口径日期 / 手工标记 / 过期状态 / 计算说明
    pe1 REAL,
    pe2 REAL,
    valuation_date TEXT,
    manual INTEGER DEFAULT 0,
    stale INTEGER DEFAULT 0,
    stale_reason TEXT,
    notes_json TEXT,
    UNIQUE(code, asof)
);

CREATE TABLE IF NOT EXISTS dividend_weight_snapshot (
    index_code TEXT NOT NULL,
    asof TEXT NOT NULL,
    constituent_code TEXT,
    constituent_name TEXT,
    weight REAL,
    industry_l1 TEXT,
    industry_l2 TEXT,
    source TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_div_weight ON dividend_weight_snapshot(index_code, asof);

CREATE TABLE IF NOT EXISTS dividend_industry_snapshot (
    index_code TEXT NOT NULL,
    asof TEXT NOT NULL,
    level INTEGER NOT NULL,             -- 1=一级 2=二级
    industry TEXT,
    weight REAL,
    coverage REAL,                      -- 0..1，未映射权重不计入 industry
    source TEXT
);
CREATE INDEX IF NOT EXISTS idx_div_industry ON dividend_industry_snapshot(index_code, asof);

CREATE TABLE IF NOT EXISTS dividend_etf (
    code TEXT PRIMARY KEY,
    name TEXT,
    index_code TEXT,
    exchange TEXT,
    price REAL,
    price_date TEXT,
    shares REAL,
    aum_est REAL,                       -- 份额×收盘价（估算，非净资产）
    pcf_date TEXT,
    fee_manage REAL,
    fee_custody REAL,                   -- NULL + fee_note="待核"
    fee_note TEXT,
    source TEXT,
    fetched_at TEXT,
    shares_date TEXT,
    stale INTEGER DEFAULT 0,
    stale_reason TEXT
);

CREATE TABLE IF NOT EXISTS dividend_etf_basket (
    code TEXT NOT NULL,
    asof TEXT NOT NULL,
    constituent_code TEXT,
    constituent_name TEXT,
    weight REAL,
    industry_l1 TEXT,
    industry_l2 TEXT,
    source TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_div_basket ON dividend_etf_basket(code, asof);

CREATE TABLE IF NOT EXISTS dividend_refresh_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,                       -- auto | manual | retry | catch_up
    status TEXT,                        -- running | succeeded | degraded | failed
    stage TEXT,
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_div_runs_started ON dividend_refresh_runs(started_at);

-- ---------------------------------------------------------------------------
-- 资讯（N1）：来源元数据 / 日报 digest / 条目 / 同步运行台账
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS news_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_key TEXT NOT NULL UNIQUE,     -- aihot | trendradar（核心）；daily_picks（归档）
    name TEXT NOT NULL,
    kind TEXT,                           -- daily_report | hotlist_snapshot | editorial_picks_archive
    cadence TEXT,                        -- daily | frozen
    expected_lag_days INTEGER DEFAULT 1, -- 新鲜度阈值（天）
    attribution TEXT,
    license_note TEXT,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS news_digests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,               -- news_sources.source_key
    date TEXT NOT NULL,                 -- YYYY-MM-DD（文件日期；适配器为 API report.date）
    title TEXT,
    body_md TEXT,
    body_hash TEXT NOT NULL,            -- sha256(body_md)，幂等依据
    file_path TEXT,                     -- 本地快照路径（仓库源）
    remote_path TEXT,                   -- 上游仓库内相对路径
    commit_sha TEXT,
    fetched_at TEXT,
    item_count INTEGER DEFAULT 0,
    parse_status TEXT NOT NULL DEFAULT 'ok',  -- ok | partial | failed
    upstream_status TEXT,               -- ok | api_ok | parse_error | ...
    is_adapter INTEGER NOT NULL DEFAULT 0,
    UNIQUE(source, date)
);
CREATE INDEX IF NOT EXISTS idx_news_digests_source_date ON news_digests(source, date);
CREATE INDEX IF NOT EXISTS idx_news_digests_date ON news_digests(date);

CREATE TABLE IF NOT EXISTS news_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    date TEXT NOT NULL,
    ord INTEGER NOT NULL,
    section TEXT,
    title TEXT,
    summary TEXT,
    url TEXT,
    platform TEXT,
    rank INTEGER,
    published_time TEXT,
    company_matches TEXT,               -- JSON: [{name, code, report_ids, has_report}]
    UNIQUE(source, date, ord)
);
CREATE INDEX IF NOT EXISTS idx_news_items_source_date ON news_items(source, date);
CREATE INDEX IF NOT EXISTS idx_news_items_date ON news_items(date);

CREATE TABLE IF NOT EXISTS news_sync_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,                       -- auto | manual | retry | catch_up | backfill（独立记账）
    status TEXT,                        -- running | succeeded | degraded | failed
    stage TEXT,                         -- aihot | trendradar | done | error ...
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_sync_started ON news_sync_runs(started_at);

-- 每日情报总结（I4）：按日期唯一；mode=llm|fallback；不计来源健康/覆盖率
CREATE TABLE IF NOT EXISTS news_summaries (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD（总结日期 = 最新数据日）
    status TEXT NOT NULL,               -- ok | degraded | fallback
    mode TEXT,                          -- llm | fallback
    model TEXT,
    trigger TEXT,                       -- auto | retry | manual | backfill
    generated_at TEXT,
    updated_at TEXT,
    error TEXT,
    body_md TEXT,
    meta_json TEXT,                     -- JSON：数据口径/源日期/缺口/模式
    input_json TEXT                     -- JSON：输入摘要（源/条数/平台/长度）
);
CREATE INDEX IF NOT EXISTS idx_news_summaries_generated ON news_summaries(generated_at);

-- 每日总结运行台账（PM5）：每次 auto/retry/catch_up/manual/backfill 尝试一条；
-- 不存密钥/完整堆栈/敏感路径（错误仅存脱敏摘要）。
CREATE TABLE IF NOT EXISTS news_summary_runs (
    id TEXT PRIMARY KEY,
    date TEXT,                          -- 总结目标日 YYYY-MM-DD
    trigger TEXT,                       -- auto | retry | catch_up | manual | backfill
    status TEXT,                        -- running | ok | degraded | fallback | failed | waiting_inputs | unavailable | skipped
    mode TEXT,                          -- llm | fallback | NULL
    reason TEXT,                        -- 失败/等待/跳过原因码（preflight_failed/model_error/partial_data/data_not_ready/skipped...）
    error_code TEXT,                    -- auth_unavailable | missing_model | not_configured | cli_not_found
    error TEXT,                         -- 错误摘要（脱敏、截断，无密钥/堆栈/路径）
    data_dates_json TEXT,               -- JSON：{aihot, trendradar}
    readiness TEXT,                     -- ready | partial | none
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER,
    model TEXT,
    prompt_version TEXT,
    preflight_json TEXT                 -- JSON：模型预检结果（不含密钥）
);
CREATE INDEX IF NOT EXISTS idx_news_summary_runs_started ON news_summary_runs(started_at);
CREATE INDEX IF NOT EXISTS idx_news_summary_runs_date ON news_summary_runs(date);

-- ---------------------------------------------------------------------------
-- 重大事件时间线（PM 6A）：实体词表 / 事件 / 抽取窗口台账
-- 日期只用日报/快照日期（news_items.date），不存/不伪造精确时刻；
-- 每条事件必须引用 news_items.id（evidence_item_ids JSON，代码校验 100% 命中，不引用外部链接）。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS news_timeline_entities (
    entity TEXT PRIMARY KEY,            -- 稳定 key（小写英文，如 openai / anthropic / nvidia）
    display_name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'company',  -- company | research | other
    aliases TEXT NOT NULL DEFAULT '[]', -- JSON：主体名/品牌别名（强匹配：候选召回 + 实体解析）
    clues TEXT NOT NULL DEFAULT '[]',   -- JSON：模型/产品名线索（弱匹配：仅辅助候选召回，可配置）
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS news_timeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,               -- news_timeline_entities.entity
    entity_kind TEXT,                   -- 写入时实体类别快照（company/research/other）
    date TEXT NOT NULL,                 -- YYYY-MM-DD（日报/快照日期）
    event_type TEXT NOT NULL,           -- model|product|funding|partnership|regulation|people|earnings|security|research
    importance INTEGER NOT NULL CHECK(importance BETWEEN 1 AND 5),
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    source TEXT NOT NULL,               -- aihot | trendradar（引用证据的来源，取最早/主证据）
    source_date TEXT NOT NULL,          -- = date（所引用证据的最早日期）
    evidence_item_ids TEXT NOT NULL,    -- JSON: [news_items.id, ...] 非空
    url TEXT,                           -- 仅取证据条目原始 url（http/https），可为 NULL
    model TEXT,
    prompt_version TEXT,
    created_at TEXT,
    updated_at TEXT,
    UNIQUE(entity, date, title)         -- 防重复事件（同实体+同日+同标题唯一）
);
CREATE INDEX IF NOT EXISTS idx_news_timeline_events_entity_date ON news_timeline_events(entity, date);
CREATE INDEX IF NOT EXISTS idx_news_timeline_events_date ON news_timeline_events(date);
CREATE INDEX IF NOT EXISTS idx_news_timeline_events_type ON news_timeline_events(event_type);

-- 抽取窗口台账：同一 (entity, window_from, window_to) 记录候选哈希与处理状态；
-- 重复运行按“候选哈希（含 prompt 版本）+ status=ok”幂等跳过；--rebuild 或候选变化时
-- 重跑并在事务内替换该实体在该窗口日期内的事件（同日期不跨批）。
CREATE TABLE IF NOT EXISTS news_timeline_windows (
    entity TEXT NOT NULL,
    window_from TEXT NOT NULL,
    window_to TEXT NOT NULL,
    candidate_hash TEXT NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    event_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,               -- ok | failed
    model TEXT,
    prompt_version TEXT,
    error TEXT,
    processed_at TEXT,
    PRIMARY KEY (entity, window_from, window_to)
);

-- ---------------------------------------------------------------------------
-- 两市量能（V1）：日成交额底表 + 刷新运行台账
-- 口径：上证综指 sh000001 amount + 深证成指 sz399001 amount（含 B 股，
-- 不含北交所/基金/债券）；金额单位元，成交量单位股。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS market_volume_daily (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD（交易日）
    sh_amount REAL,                     -- 沪市成交额，元
    sz_amount REAL,                     -- 深市成交额，元
    total_amount REAL,                  -- 两市合计，元；写入时校验 = sh + sz
    sh_volume REAL,                     -- 股
    sz_volume REAL,
    sh_close REAL,                      -- 上证指数收盘
    sz_close REAL,                      -- 深证成指收盘
    source TEXT,                        -- tx | em
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_market_volume_daily_date ON market_volume_daily(date);

CREATE TABLE IF NOT EXISTS volume_refresh_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,                       -- auto | manual | catch_up
    status TEXT,                        -- running | succeeded | degraded | failed
    stage TEXT,                         -- start | fetch | store | done | error
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_volume_runs_started ON volume_refresh_runs(started_at);

-- ---------------------------------------------------------------------------
-- 两市融资余额（M1）：交易所 T+1 披露的杠杆资金存量；单位元
-- 合计仅当沪/深同日都有值时写入（不跨日求和、缺失不写 0）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS market_margin_daily (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD（交易日）
    sse_fin_balance REAL,               -- 沪市融资余额（元）
    szse_fin_balance REAL,              -- 深市融资余额（元；官方返回亿元 ×1e8）
    total_fin_balance REAL,             -- 双边同日之和（元）
    sse_source TEXT,                    -- sse_official | jin10
    szse_source TEXT,                   -- szse_official | jin10
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_margin_date ON market_margin_daily(date);

-- ---------------------------------------------------------------------------
-- 海外与商品（M1）：宏观日序列长表（白名单 series）
-- us_yield_1y|us_yield_5y|us_yield_10y|us_yield_30y|sp500|nasdaq|
-- xau_usd_oz|brent_usd_bbl|copper_cents_lb|dxy|vix
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS macro_asset_daily (
    series TEXT NOT NULL,
    date TEXT NOT NULL,
    value REAL,
    source TEXT,
    fetched_at TEXT,
    PRIMARY KEY (series, date)
);
CREATE INDEX IF NOT EXISTS idx_macro_asset_date ON macro_asset_daily(date);

-- 美联储目标利率变更事件（官方页解析结果）
CREATE TABLE IF NOT EXISTS macro_rate_events (
    date TEXT PRIMARY KEY,              -- 生效日 YYYY-MM-DD
    direction TEXT,                     -- hike | cut
    change_bp INTEGER,
    target_low REAL,
    target_high REAL,
    source TEXT,
    fetched_at TEXT
);

-- 宏观刷新运行台账（风格照 volume_refresh_runs）
CREATE TABLE IF NOT EXISTS macro_refresh_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,
    status TEXT,
    stage TEXT,
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_macro_runs_started ON macro_refresh_runs(started_at);

-- ---------------------------------------------------------------------------
-- 银行估值（B1）：指标快照 + 历史估值序列 + 刷新台账
-- 规则：缺失/未获取字段为 NULL（不写 0、不造假）；A+H 拆行不合并；
-- 每行 sources_json 记录来源接口/日期口径，flags_json 记录口径提示。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bank_metrics (
    market TEXT NOT NULL,               -- CN | HK | US
    code TEXT NOT NULL,                 -- CN 6位 | HK 5位 | US ticker
    name TEXT,
    category TEXT,                      -- 国有大行|股份行|城商行|农商行|内银H股|香港本地及国际
    currency TEXT,                      -- 报价币种 CNY | HKD | USD
    price REAL,
    price_date TEXT,                    -- YYYY-MM-DD
    market_cap REAL,                    -- 报价币种元
    market_cap_cny REAL,                -- 人民币元（港股经 HKD/CNY 折算；缺失 NULL）
    pb REAL,
    pb_kind TEXT,                       -- vendor | computed
    pe REAL,
    pe_kind TEXT,                       -- dynamic | ttm
    roe REAL,                           -- 最新年报 ROE（小数，报告值；需可持续化）
    roe_basis TEXT,
    roe_latest REAL,                    -- 最新报告期 ROE（小数，期间累计未年化）
    roe_latest_basis TEXT,
    bps REAL,                           -- 最新报告期每股净资产
    eps REAL,                           -- 最新报告期基本每股收益（累计）
    eps_ttm REAL,
    eps_annual REAL,                    -- 最新年报基本每股收益
    dps REAL,                           -- 最新完整年度每股分红（报价币种）
    payout_ratio REAL,                  -- dps / 年报 EPS（同币种）
    dividend_yield REAL,                -- dps / price
    report_period TEXT,                 -- 最新报告期 YYYY-MM-DD
    disclosure_date TEXT,               -- 最新报告期披露日（港股无此字段 → NULL）
    annual_report_period TEXT,          -- 最新年报期 YYYY-MM-DD
    annual_disclosure_date TEXT,
    npl_ratio REAL,                     -- 不良贷款率 %（港股未获取 → NULL）
    provision_coverage REAL,            -- 拨备覆盖率 %（港股未获取 → NULL）
    cet1 REAL,                          -- 核心一级资本充足率 %（港股未获取 → NULL）
    nim REAL,                           -- 净息差 %（港股未获取 → NULL）
    capital_adequacy REAL,              -- 资本充足率 %（A股参考字段）
    tier1 REAL,                         -- 一级资本充足率 %（A股参考字段）
    fin_currency TEXT,                  -- 财报/指标计值币种 CNY | HKD
    fx_quote_to_fin REAL,               -- 1 单位报价币种 = ? 财报币种（A=1）
    pb_hist_median REAL,                -- 近五年历史 PB 中位数（bank_pb_daily）
    pb_pct_5y REAL,                     -- 近五年 PB 分位（0–1，越小越便宜）
    stale INTEGER NOT NULL DEFAULT 0,
    stale_reason TEXT,
    sources_json TEXT,
    flags_json TEXT,
    fetched_at TEXT,
    PRIMARY KEY (market, code)
);
CREATE INDEX IF NOT EXISTS idx_bank_metrics_market ON bank_metrics(market, category);

CREATE TABLE IF NOT EXISTS bank_pb_daily (
    market TEXT NOT NULL,
    code TEXT NOT NULL,
    date TEXT NOT NULL,                 -- YYYY-MM-DD
    pb REAL,
    pe REAL,
    dividend_yield REAL,                -- 本轮无低成本历史源 → NULL
    source TEXT,                        -- baidu
    fetched_at TEXT,
    PRIMARY KEY (market, code, date)
);
CREATE INDEX IF NOT EXISTS idx_bank_pb_daily_code ON bank_pb_daily(market, code, date);

CREATE TABLE IF NOT EXISTS bank_refresh_runs (
    id TEXT PRIMARY KEY,
    trigger TEXT,                       -- manual
    status TEXT,                        -- running | succeeded | degraded | failed
    stage TEXT,                         -- start | quotes | fundamentals | history | done | error
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    summary_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_bank_runs_started ON bank_refresh_runs(started_at);

-- 银行关注/自选（P2）：只存 (market, code)；标的存在性由 universe 校验
CREATE TABLE IF NOT EXISTS bank_watchlist (
    market TEXT NOT NULL,               -- CN | HK（US 启用后可为 US）
    code TEXT NOT NULL,
    created_at TEXT,
    PRIMARY KEY (market, code)
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


# 研报库清洗增量列：旧库按需 ALTER，新库由 SCHEMA 直接建出
REPORTS_MIGRATIONS = (
    ("raw_code", "TEXT"),
    ("raw_market", "TEXT"),
    ("raw_title", "TEXT"),
    ("raw_quality", "TEXT"),
    ("raw_confidence", "TEXT"),
    ("confidence_label", "TEXT"),
    ("version", "INTEGER"),
    ("is_latest", "INTEGER"),
    ("file_mtime", "REAL"),
    ("audit_json", "TEXT"),
    ("snapshot_id", "INTEGER"),
)


def init_db() -> None:
    from .services.tracking import SCHEMA as TRACKING_SCHEMA
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.executescript(TRACKING_SCHEMA)
        # 轻量迁移：旧库补 quality 列
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(leek_days)").fetchall()}
        if "quality" not in cols:
            conn.execute("ALTER TABLE leek_days ADD COLUMN quality TEXT")
        # 轻量迁移：旧库补研报规范化列（幂等）
        report_cols = {r["name"] for r in conn.execute("PRAGMA table_info(reports)").fetchall()}
        for name, typ in REPORTS_MIGRATIONS:
            if name not in report_cols:
                conn.execute(f"ALTER TABLE reports ADD COLUMN {name} {typ}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(report_date)")
        # 轻量迁移：红利日线补成交金额列（幂等；旧行保持 NULL，不写 0）
        daily_cols = {r["name"] for r in
                      conn.execute("PRAGMA table_info(dividend_index_daily)").fetchall()}
        if "amount" not in daily_cols:
            conn.execute("ALTER TABLE dividend_index_daily ADD COLUMN amount REAL")
        # 重大事件时间线（PM 6A）：播种默认主体词表（幂等；INSERT OR IGNORE 不覆盖用户修改）
        from .services.news_timeline import seed_default_entities
        seed_default_entities(conn)
