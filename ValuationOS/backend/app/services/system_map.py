# -*- coding: utf-8 -*-
"""系统地图：全站唯一清单（模块 / 数据根 / 文档 / 索引规则）+ 只读统计 + 本地链接。

约定（与 PM 评审 20261210-200321 一致）：
- 本文件是唯一源：侧栏模块 MODULES 也在这里定义，system 路由从这里导入，
  保证 /api/modules 输出形状不变；新增模块必须同时在 MODULE_META 补条目，
  否则 tests/test_system_map.py::test_system_map_covers_modules 失败。
- build_payload() 恒成功：分段 try/except，单段异常写 error，页面级不 500。
- 统计只读：只递归扫描 vault/research 三个子目录；主计数排除 *_backup-* 目录与 *.bak-* 文件
  并单列 backup_count；目录缺失 exists=false、计数为 null（诚实降级，不写 0）。
- 本地链接：浏览器不能从 http 页打开 file://；目录打开走白名单 key 的 reveal，
  文档查看走白名单 doc key 的只读 GET。绝不在测试里真启动 Explorer。
"""
from __future__ import annotations

import fnmatch
import logging
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..config import DATA_DIR, Settings, get_settings

log = logging.getLogger("valuationos.system_map")
TZ = ZoneInfo("Asia/Shanghai")

MAP_VERSION = "1.1"
MAX_SCAN_ENTRIES = 20000          # 统计条目上限，超出截断并标 truncated
DOC_MAX_BYTES = 1024 * 1024       # 白名单文档 ≤ 1MB
DOC_SUFFIXES = (".md", ".txt")
BACKUP_DIR_GLOB = "*_backup-*"
BACKUP_FILE_GLOB = "*.bak-*"

NOTICE = (
    "只读统计：缺失数据以 null 表示（页面显示 —），不写 0；"
    "本页不会移动、复制或删除任何文件，也不会读取 backend/data 内的凭据内容。"
)

# ---------------------------------------------------------------------------
# 模块清单（/api/modules 的唯一来源；字段与旧实现完全一致）
# ---------------------------------------------------------------------------
MODULES = [
    {"id": "home", "name": "门户", "seal": "堂", "path": "/", "desc": "研究工作台总览"},
    {"id": "research", "name": "个股估值", "seal": "研", "path": "/research", "desc": "巴菲特框架公司研究"},
    {"id": "reports", "name": "研报库", "seal": "档", "path": "/reports", "desc": "历史研究与交付物"},
    {"id": "tracking", "name": "跟踪复盘", "seal": "跟", "path": "/tracking", "desc": "自选公司、投资假设与预测偏差"},
    {"id": "intel", "name": "情报台", "seal": "讯", "path": "/intel", "desc": "AI 热点与世界新闻（本地化资讯）"},
    {"id": "leek", "name": "韭菜指数", "seal": "韭", "path": "/leek", "desc": "每日市场情绪温度计"},
    {"id": "volume", "name": "两市量能", "seal": "量", "path": "/volume", "desc": "两市成交额与融资余额"},
    {"id": "macro", "name": "海外与商品", "seal": "海", "path": "/macro", "desc": "美债·美股·商品·黄金原油"},
    {"id": "national_team", "name": "国家队持仓", "seal": "队", "path": "/national-team", "desc": "ETF 份额与净申购追踪"},
    {"id": "dividend", "name": "红利专区", "seal": "息", "path": "/dividend", "desc": "红利评分与中证红利"},
    {"id": "banks", "name": "银行估值", "seal": "银", "path": "/banks", "desc": "A股/港股银行估值监测与测算"},
    {"id": "settings", "name": "设置", "seal": "设", "path": "/settings", "desc": "路径、模型与调度"},
]

# 侧栏 IA 分组（2026-12-23 PM 评审 · 一期）：四块只做视觉分组，所有页面仍一键直达。
# group：portal（门户）| invest-research（投研→研究）| invest-market（投研→市场）
#        | knowledge（知识库）| settings（底部固定设置）；
#        未声明/未知分组统一输出 "other"（前端显示为“投研 → 其他”，不丢模块）。
# order：组内升序；缺省为 DEFAULT_MODULE_ORDER（排在组末）。
SIDEBAR_GROUPS = (
    "portal", "invest-research", "invest-market", "knowledge", "settings", "other",
)
DEFAULT_MODULE_GROUP = "other"
DEFAULT_MODULE_ORDER = 9999

def _module_group_order(module_id: str) -> tuple[str, int]:
    """取模块的侧栏分组/排序：优先 MODULE_META 的 group/order，缺失/非法回落 other/9999。"""
    meta = MODULE_META.get(module_id, {})
    group = meta.get("group")
    if not isinstance(group, str) or group not in SIDEBAR_GROUPS:
        group = DEFAULT_MODULE_GROUP
    order = meta.get("order")
    if isinstance(order, bool) or not isinstance(order, (int, float)):
        order = DEFAULT_MODULE_ORDER
    return group, order


def module_items() -> list[dict]:
    """/api/modules 输出：旧字段（id/name/seal/path/desc）原样保留 + 新增 group/order。"""
    out = []
    for module in MODULES:
        group, order = _module_group_order(module["id"])
        out.append({**module, "group": group, "order": order})
    return out


def _src(name: str, kind: str) -> dict:
    return {"name": name, "type": kind}  # official | third_party | local


def _refresh(auto: str | None, manual_api: str | None, catch_up: bool) -> dict:
    return {"auto": auto, "manual_api": manual_api, "catch_up": catch_up}


# 模块补充信息：来源 / 兜底 / 存储 / 刷新 / 端点 / 可打开目录 key。
# 键必须覆盖 MODULES 全部 id（缺条目会被覆盖测试判失败）。
MODULE_META: dict[str, dict] = {
    "home": {
        "group": "portal",
        "order": 10,
        # 门户首屏聚合各模块只读 API；其中“市场温度”为本地五因子（2026-12 起分阶段刷新）
        "sources": [
            _src("各模块只读 API 聚合", "local"),
            _src("中证指数 index_hist_csindex(000300)（官方日线/滚动PE/成交额）", "official"),
            _src("腾讯/新浪沪深300 日线（15:35 收盘点位快照）", "third_party"),
            _src("akshare 东财中国10Y国债收益率", "third_party"),
        ],
        "fallback": ("15:35 只写收盘点位，不用 T-1 PE/10Y 重算当日温度；官方估值与收盘"
                     "同日才重算五因子；失败保留旧快照并按交易日/20:30 边界标 stale，不写 0"),
        "storage": [
            "backend/data/market/snapshot.json（多维温度快照）",
            "backend/data/market/close.json（收盘点位：close/close_as_of/close_source）",
            "backend/data/market/history.json / runs.json",
        ],
        "refresh": _refresh(
            "15:35 收盘点位快照 → 18:40 官方估值尝试（同日闸门）→ 19:30/20:30 红利钩子"
            "兜底；17:30 后启动补跑；手动 POST /api/market/refresh",
            "POST /api/market/refresh", True),
        "endpoints": [
            "/api/market/temperature",
            "/api/market/refresh",
            "/api/market/refresh/status",
        ],
        "open_key": None,
    },
    "research": {
        "group": "invest-research",
        "order": 20,
        "sources": [
            _src("本地巴菲特 skills（资产库）", "local"),
            _src("本地 Claude CLI", "local"),
            _src("本地公司缓存", "local"),
        ],
        "fallback": "技能/模型缺失时任务失败并保留日志，不伪造交付物",
        "storage": [
            "vault/research/个股研究/{市场}/{代码}-{日期}",
            "DB jobs",
            "backend/data/jobs",
        ],
        "refresh": _refresh("初稿 MD 出现时扫描一次研报索引；完成后再次扫描（幂等）",
                            "POST /api/research/jobs", False),
        "endpoints": [
            "/api/research/jobs",
            "/api/research/jobs/{job_id}/files/{name}",
        ],
        "open_key": "out_research",
    },
    "reports": {
        "group": "invest-research",
        "order": 30,
        "sources": [
            _src("资产库历史输出（本地）", "local"),
            _src("工坊个股研究（本地）", "local"),
        ],
        "fallback": "无 Markdown 的目录不入索引（skipped），不生成占位报告",
        "storage": [
            "DB reports / report_snapshots",
            "vault/research/个股研究",
            "vault/library/估值skills（持续更新）/巴菲特skills-改良版/输出",
        ],
        "refresh": _refresh("研究完成后自动扫描", "POST /api/reports/scan", False),
        "endpoints": [
            "/api/reports",
            "/api/reports/{report_id}",
            "/api/reports/{report_id}/files/{name}",
        ],
        "open_key": "out_research",
    },
    "tracking": {
        "group": "invest-research",
        "order": 40,
        "sources": [_src("自选公司、研究快照与人工复核记录", "local")],
        "fallback": "没有实测值时不计算误差，不自动确认假设",
        "storage": ["本机 SQLite · 跟踪、假设及复核记录"],
        "refresh": _refresh("研报入库后提示，手动复核", None, False),
        "endpoints": ["/api/tracking/summary"],
        "open_key": None,
    },
    "intel": {
        "group": "knowledge",
        "order": 100,
        "sources": [
            _src("AI Hot 官方 API（aihot.news）", "third_party"),
            _src("TrendRadar 官网 + newsnow 公开实例（热榜快照）", "third_party"),
        ],
        "fallback": ("pull 模型：AI Hot 直连官方 API；TrendRadar 为 newsnow 当前热榜快照"
                     "（无官方 AI 分析/RSS，缺平台按 partial，全失败不写假数据）；"
                     "失败保留旧快照/digest 并标 degraded/stale，缺失日如实标缺口"),
        "storage": [
            "DB news_digests / news_items / news_sync_runs / news_summaries",
            "backend/data/news/vault/{aihot,trendradar}（历史只读）",
            "backend/data/news/adapter/aihot（AI Hot 每日快照）",
            "backend/data/news/adapter/trendradar（newsnow 快照）",
            "backend/data/news/summary/YYYY-MM-DD.md（每日总结）",
            "backend/data/news/state.json",
        ],
        "refresh": _refresh(
            "每日 08:05 晨间采集 + 08:30 同步重试（按双源当日数据就绪）；"
            "15:05 合并主跑（AI Hot + newsnow）+ 15:35 重试（仅刷新资讯）；"
            "晚间二次主跑可选（默认关闭）；每日总结 09:00 + 09:30 重试"
            "（09:00–21:00 每 10 分钟看门狗补跑，21:00 无有效输入记 missed）；"
            "启动 >24h 补跑；历史回补 scripts/news_backfill.py",
            "POST /api/news/sync", True),
        "endpoints": [
            "/api/news/health",
            "/api/news/coverage",
            "/api/news/days",
            "/api/news/today",
            "/api/news/feed",
            "/api/news/digest/{source}/{date}",
            "/api/news/sync/status",
            "/api/news/summary/latest",
            "/api/news/summary/status",
            "/api/news/summary/{date}",
            "/api/news/summary/run (POST)",
        ],
        "open_key": None,
    },
    "leek": {
        "group": "invest-market",
        "order": 50,
        "sources": [
            _src("东财/腾讯/新浪/同花顺/财联社（akshare）", "third_party"),
        ],
        "fallback": "关键数据缺失时显式降级并在报告标注，不补 0",
        "storage": [
            "DB leek_days / leek_runs",
            "backend/data/cache/leek",
            "vault/research/韭菜指数/{date}-全天",
        ],
        "refresh": _refresh(
            "交易日 15:05 早版主跑；15:35/16:35/17:35 多档自动重试（18:30 截止，"
            "质量达标即停，单运行锁）；启动补跑",
            "POST /api/leek/run", True),
        "endpoints": [
            "/api/leek/days/{day}/html",
            "/api/leek/days/{day}/png",
        ],
        "open_key": "out_leek",
    },
    "volume": {
        "group": "invest-market",
        "order": 60,
        "sources": [
            _src("腾讯日线（主）", "third_party"),
            _src("东财（备用）", "third_party"),
            _src("交易所官方融资余额", "official"),
        ],
        "fallback": "主源失败切备用源；缺失不写 0",
        "storage": [
            "DB market_volume_daily / volume_refresh_runs",
            "DB market_margin_daily（融资余额）",
        ],
        "refresh": _refresh(
            "15:05 韭菜成功后钩子；收盘缺失时当日 17:30 补试一次；"
            "19:30 红利刷新后钩子兜底 + 启动补跑",
            "POST /api/volume/refresh", True),
        "endpoints": ["/api/volume/overview", "/api/margin/overview"],
        "open_key": None,
    },
    "macro": {
        "group": "invest-market",
        "order": 70,
        "sources": [
            _src("美财政部 / 美联储 / CBOE", "official"),
            _src("新浪 / akshare", "third_party"),
        ],
        "fallback": ("单序列失败保留旧值并标 stale；序列落后美市基准 ≥2 个交易日或"
                     "抓取报错才 stale，仅落后 1 日黄色提示；缺失不写 0"),
        "storage": [
            "DB macro_asset_daily / macro_rate_events / macro_refresh_runs",
            "backend/data/macro（state.json 运维排障）",
        ],
        "refresh": _refresh(
            "周二至周六 06:40 + 08:30 失败/落后重试；15:05 韭菜 / 19:30 红利后置钩子 + 启动补跑",
            "POST /api/macro/refresh", True),
        "endpoints": [
            "/api/macro/overview",
            "/api/macro/refresh",
            "/api/macro/refresh/status",
        ],
        "open_key": None,
    },
    "national_team": {
        "group": "invest-market",
        "order": 80,
        "sources": [
            _src("上交所 / 深交所份额", "official"),
            _src("东财 f84 兜底", "third_party"),
            _src("行情", "third_party"),
        ],
        "fallback": "缺基准/价格时对应口径为 null，不写 0；失败不覆盖上一份归档",
        "storage": [
            "DB national_team_runs",
            "backend/data/national_team",
            "vault/research/国家队持仓/{份额日}",
        ],
        "refresh": _refresh(
            "工作日 21:30 主跑 + 22:30 重试；16:00/18:30/20:00 轻量就绪探测"
            "（只读本地份额披露状态，不写终版、显示“待披露”）；启动补跑",
            "POST /api/national-team/run", True),
        "endpoints": [
            "/api/national-team/latest",
            "/api/national-team/latest/html",
            "/api/national-team/readiness",
        ],
        "open_key": "out_national_team",
    },
    "dividend": {
        "group": "invest-market",
        "order": 90,
        "sources": [
            _src("中证指数 / CICS", "official"),
            _src("新浪 / 腾讯", "third_party"),
            _src("本地红利工作簿", "local"),
        ],
        "fallback": "未映射权重不计入行业口径；缺失字段为 null",
        "storage": [
            "DB dividend_*",
            "backend/data/dividend/raw",
            "vault/library/红利专区",
        ],
        "refresh": _refresh(
            "工作日 19:30 主跑 + 20:30 重试 + 22:45 终版（紧跟国家队 22:30；"
            "当日已成功则去重跳过）；启动补跑",
            "POST /api/dividend/refresh", True),
        "endpoints": [
            "/api/dividend/framework",
            "/api/dividend/workbooks",
            "/api/dividend/files/{name}",
        ],
        "open_key": "dividend_dir",
    },
    "banks": {
        "group": "invest-market",
        "order": 95,
        "sources": [
            _src("腾讯 / 新浪 A/H 实时行情快照", "third_party"),
            _src("东方财富 财务指标（A股/港股主要指标）", "third_party"),
            _src("巨潮 / 东方财富 分红", "third_party"),
            _src("百度股市通 近五年 PB/PE 历史与港股市值", "third_party"),
            _src("CFETS 人民币外汇即期报价（HKD/CNY）", "official"),
        ],
        "fallback": ("行情/财务失败保留上次快照并标 stale（该行 stale_reason）；"
                     "缺失指标为 null 不写 0；A+H 拆行不合并；港股质量指标未获取；美股关闭"),
        "storage": [
            "DB bank_metrics / bank_pb_daily / bank_refresh_runs / bank_watchlist",
            "backend/data/banks/cache（财报/分红缓存 7 天）",
            "vault/research/银行估值（P2 深度报告：需 confirm，不覆盖，独立目录，不进研报索引）",
        ],
        "refresh": _refresh(
            "工作日 16:15 自动刷新（bank_refresh_enabled 默认开、可关；当日已有成功刷新则去重）+ "
            "手动 POST /api/banks/refresh；阶段 quotes → fundamentals → history；运行中再次触发返回 409",
            "POST /api/banks/refresh", True),
        "endpoints": [
            "/api/banks/overview",
            "/api/banks/{market}/{code}",
            "/api/banks/valuation",
            "/api/banks/refresh",
            "/api/banks/refresh/status",
            "/api/banks/schedule",
            "/api/banks/watchlist/{market}/{code}",
            "/api/banks/runs",
            "/api/banks/{market}/{code}/deep-report",
            "/api/banks/{market}/{code}/deep-reports",
        ],
        "open_key": None,
    },
    "settings": {
        "group": "settings",
        "order": 110,
        "sources": [_src("config.json + 各服务只读状态", "local")],
        "fallback": ("非法 cron 拒绝保存并回滚；NATIONAL_TEAM_* 环境变量覆盖字段只读；"
                     "配置解析失败不覆盖原文件"),
        "storage": [
            "backend/data/config.json",
            "backend/data/config.json.bak-YYYYmmdd-HHMMSS（迁移前备份）",
        ],
        "refresh": _refresh(
            "启动时按 config_version 迁移调度默认值（仅旧默认字段，保留用户自定义；"
            "当前 v4：韭菜主跑 15:05；资讯 08:05 采集 / 08:30 同步重试；"
            "总结 09:00 / 09:30 重试）",
            "PUT /api/settings", False),
        "endpoints": ["/api/settings"],
        "open_key": None,
    },
}

# 数据根（roots[]，按固定顺序输出）
ROOT_SPECS = (
    # key, 名称, 路径取值, 可打开, 含凭据, 说明
    ("vault_root", "Vault 资产根", lambda s: Path(s.vault_root), True, False,
     "用户研究资产总根（research/library/archive），本页只读统计"),
    ("out_root", "vault/research（研究产物）", lambda s: Path(s.out_root), True, False,
     "个股研究 / 韭菜指数 / 国家队持仓"),
    ("tato_root", "vault/library（研究资产）", lambda s: Path(s.tato_root), True, False,
     "skills、评分规范、红利资料"),
    ("data_dir", "后端内部数据", lambda s: Path(DATA_DIR), False, True,
     "含 secrets.json 等凭据，不提供打开或下载"),
)
OPENABLE_KEYS = frozenset({
    "vault_root", "out_root", "tato_root",
    "out_research", "out_leek", "out_national_team", "dividend_dir",
})

# vault/research 三个子目录统计键
SUBDIR_SPECS = (
    ("research", "个股研究", "个股研究"),
    ("leek", "韭菜指数", "韭菜指数"),
    ("national_team", "国家队持仓", "国家队持仓"),
)

# 本地文档白名单（只读 GET /api/system-map/doc/{key}；按实际存在性给出 exists）
DOC_SPECS = (
    ("buffett_skill", "巴菲特研究 SKILL（改良版）",
     lambda s: Path(s.buffett_skill_dir) / "SKILL.md"),
    ("leek_skill", "韭菜指数 SKILL",
     lambda s: Path(s.leek_spec_dir) / "SKILL.md"),
    ("leek_scoring", "韭菜评分规范 scoring-v4",
     lambda s: Path(s.leek_spec_dir) / "references" / "scoring-v4.md"),
    ("dividend_framework", "红利研究框架",
     lambda s: Path(s.dividend_dir) / "00-红利研究框架.md"),
    ("bank_skill", "银行估值 SKILL（bank-research-excel）",
     lambda s: Path(s.bank_skill_dir) / "SKILL.md"),
    ("tato_architecture", "资产库总架构说明",
     lambda s: Path(s.tato_root) / "00-总架构.md"),
)

# 索引规则（内部约定，写在这里避免散落）：
# - leek：leek_days 台账最近日期 ∪ 韭菜指数归档目录（排除 *_backup-*）最近日期；
#   仅归档未入台账时 online=false 且注明，不伪造可用链接。
# - national_team：national_team_runs 最近 50 条中第一份实际存在的 html_path；
#   仅有归档未入台账时只给目录路径与说明，不给在线链接。
# - reports：reports 表 is_latest=1，按报告日倒序取 5 篇，detail_url 用前端路由 /reports/{id}。
# - docs：DOC_SPECS 白名单，存在项才给 /api/system-map/doc/{key} 链接。

DB_TABLES = (
    "jobs", "reports", "leek_days", "leek_runs", "national_team_runs",
    "news_sources", "news_digests", "news_items", "news_sync_runs",
    "news_summaries",
    "dividend_refresh_runs",
    "market_volume_daily", "volume_refresh_runs",
    "market_margin_daily",
    "macro_asset_daily", "macro_rate_events", "macro_refresh_runs",
    "bank_metrics", "bank_pb_daily", "bank_refresh_runs", "bank_watchlist",
)

LEEK_ARCHIVE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-全天$")
DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _safe(fn, default, label: str):
    """分段兜底：任何异常只记日志并返回降级默认值，不拖垮整页。"""
    try:
        return fn()
    except Exception as exc:  # pragma: no cover - 防御性兜底
        log.warning("system_map %s 构建失败：%s", label, exc, exc_info=True)
        return default


def _db_ready() -> bool:
    try:
        return Path(db.DB_PATH).is_file()
    except OSError:
        return False


# ---------------------------------------------------------------------------
# 只读统计
# ---------------------------------------------------------------------------
def _scan_tree(root: Path) -> dict:
    """递归统计目录（不跟随符号链接；备份条目排除并单列）。

    返回 exists/file_count/bytes/backup_count/truncated/error；
    目录缺失或不可访问时 exists=false、计数为 null（不写 0）。
    """
    root = Path(root)
    base = {
        "exists": False,
        "file_count": None,
        "bytes": None,
        "backup_count": None,
        "truncated": False,
        "error": None,
    }
    try:
        if not root.is_dir():
            return base
    except OSError as exc:
        return {**base, "error": f"无法访问目录：{exc.__class__.__name__}"}

    file_count = 0
    total_bytes = 0
    backup_count = 0
    truncated = False
    errors: list[str] = []
    seen = 0
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = os.scandir(current)
        except OSError as exc:
            errors.append(f"{current.name}: {exc.__class__.__name__}")
            continue
        with entries:
            for entry in entries:
                seen += 1
                if seen > MAX_SCAN_ENTRIES:
                    truncated = True
                    stack.clear()
                    break
                name = entry.name
                try:
                    if entry.is_symlink():
                        continue  # 不跟随符号链接
                    if entry.is_dir(follow_symlinks=False):
                        if fnmatch.fnmatch(name, BACKUP_DIR_GLOB):
                            backup_count += 1  # 整个备份目录记 1 项，不进入
                            continue
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        if fnmatch.fnmatch(name, BACKUP_FILE_GLOB):
                            backup_count += 1
                            continue
                        file_count += 1
                        try:
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                        except OSError as exc:
                            errors.append(f"{name}: {exc.__class__.__name__}")
                except OSError as exc:
                    errors.append(f"{name}: {exc.__class__.__name__}")
        if truncated:
            break

    return {
        "exists": True,
        "file_count": file_count,
        "bytes": total_bytes,
        "backup_count": backup_count,
        "truncated": truncated,
        "error": ("；".join(errors[:3]) if errors else None),
    }


def _subdirs_stats(settings: Settings) -> list[dict]:
    out = []
    for key, name, rel in SUBDIR_SPECS:
        path = Path(settings.out_root) / rel
        result = _scan_tree(path)
        out.append({"key": key, "name": name, "path": str(path), **result})
    return out


def _db_stats() -> dict:
    path = Path(db.DB_PATH)
    empty = {
        "available": False,
        "path": str(path),
        "tables": {name: {"count": None, "error": "数据库文件不存在"} for name in DB_TABLES},
        "error": "数据库文件不存在",
    }
    if not _db_ready():
        return empty
    out = {"available": False, "path": str(path), "tables": {}, "error": None}
    try:
        with db.connect() as conn:
            ok_any = False
            for name in DB_TABLES:
                try:
                    row = conn.execute(
                        f'SELECT COUNT(*) AS c FROM "{name}"').fetchone()
                    out["tables"][name] = {"count": int(row["c"]), "error": None}
                    ok_any = True
                except Exception as exc:
                    out["tables"][name] = {"count": None, "error": str(exc)}
        out["available"] = ok_any
        if not ok_any:
            out["error"] = "无可用数据表"
    except Exception as exc:
        log.warning("system_map 数据库统计失败：%s", exc)
        out["error"] = f"数据库不可用：{exc}"
        out["tables"] = {name: {"count": None, "error": "数据库不可用"}
                         for name in DB_TABLES}
    return out


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------
def _leek_archive_dates(settings: Settings) -> list[str]:
    root = Path(settings.out_root) / "韭菜指数"
    dates: list[str] = []
    try:
        if not root.is_dir():
            return []
        for p in root.iterdir():
            if not p.is_dir():
                continue
            m = LEEK_ARCHIVE_RE.match(p.name)
            if m:  # 备份目录名不匹配 ^...-全天$，天然排除
                dates.append(m.group(1))
    except OSError:
        return []
    return dates


def _glob_exists(directory: Path, pattern: str) -> bool:
    try:
        return any(p.is_file() for p in directory.glob(pattern))
    except OSError:
        return False


def _leek_index(settings: Settings) -> dict:
    out = {
        "date": None,
        "status": None,
        "html_url": None,
        "png_url": None,
        "online": False,
        "in_ledger": False,
        "note": None,
    }
    ledger: dict | None = None
    ledger_err: str | None = None
    if _db_ready():
        try:
            with db.connect() as conn:
                row = conn.execute(
                    "SELECT date,status,dir_path FROM leek_days "
                    "ORDER BY date DESC LIMIT 1").fetchone()
                ledger = dict(row) if row else None
        except Exception as exc:
            ledger_err = str(exc)

    archive_dates = _leek_archive_dates(settings)
    ledger_date = ledger.get("date") if ledger else None
    candidates = list(archive_dates)
    if ledger_date:
        candidates.append(ledger_date)
    if not candidates:
        out["note"] = "尚未生成"
        return out

    date = max(candidates)
    out["date"] = date
    in_ledger = bool(ledger and ledger_date == date)
    out["in_ledger"] = in_ledger

    if in_ledger:
        out["status"] = ledger.get("status")
        dir_path = ledger.get("dir_path")
        d = Path(dir_path) if dir_path else None
        if d is None or not d.is_dir():
            out["note"] = "台账存在，但归档目录缺失"
            return out
        has_html = _glob_exists(d, "*.html")
        has_png = _glob_exists(d, "*.png")
        if has_html:
            out["html_url"] = f"/api/leek/days/{date}/html"
        if has_png:
            out["png_url"] = f"/api/leek/days/{date}/png"
        out["online"] = bool(has_html or has_png)
        if not out["online"]:
            out["note"] = "台账存在，但报告文件缺失"
        return out

    # 最新日期仅在归档、未入台账：不伪造可用链接
    out["status"] = "archived"
    out["note"] = "仅归档，未入台账" + ("（台账查询失败）" if ledger_err else "")
    return out


def _latest_nt_archive(settings: Settings) -> Path | None:
    root = Path(settings.out_root) / "国家队持仓"
    try:
        if not root.is_dir():
            return None
        date_dirs = sorted(
            (p for p in root.iterdir()
             if p.is_dir() and DATE_DIR_RE.match(p.name)),
            key=lambda p: p.name, reverse=True,
        )
        for d in date_dirs:
            if _glob_exists(d, "*.html"):
                return d
    except OSError:
        return None
    return None


def _national_team_index(settings: Settings) -> dict:
    out = {
        "available": False,
        "html_url": None,
        "run_id": None,
        "share_date": None,
        "status": None,
        "started_at": None,
        "archive_path": None,
        "note": None,
    }
    db_err: str | None = None
    if _db_ready():
        try:
            with db.connect() as conn:
                rows = conn.execute(
                    "SELECT id,status,share_date,started_at,html_path "
                    "FROM national_team_runs ORDER BY started_at DESC LIMIT 50"
                ).fetchall()
            for r in rows:
                hp = r["html_path"]
                if not hp:
                    continue
                try:
                    p = Path(hp)
                    if p.is_file():
                        out.update({
                            "available": True,
                            "html_url": "/api/national-team/latest/html",
                            "run_id": r["id"],
                            "share_date": r["share_date"],
                            "status": r["status"],
                            "started_at": r["started_at"],
                            "archive_path": str(p),
                        })
                        return out
                except OSError:
                    continue
        except Exception as exc:
            db_err = str(exc)

    latest = _latest_nt_archive(settings)
    if latest is not None:
        out["archive_path"] = str(latest)
        out["note"] = "有归档但未入台账，暂无在线链接"
    elif db_err:
        out["note"] = f"台账不可用：{db_err}"
    else:
        out["note"] = "尚未生成"
    return out


def _reports_index() -> dict:
    out: dict = {"latest": [], "total": None, "error": None}
    if not _db_ready():
        out["error"] = "数据库文件不存在"
        return out
    try:
        with db.connect() as conn:
            out["total"] = int(conn.execute(
                "SELECT COUNT(*) AS c FROM reports").fetchone()["c"])
            rows = conn.execute(
                "SELECT id,name,code,report_date,source FROM reports "
                "WHERE is_latest=1 ORDER BY report_date DESC, id LIMIT 5"
            ).fetchall()
        out["latest"] = [{
            "id": r["id"],
            "name": r["name"],
            "code": r["code"],
            "report_date": r["report_date"],
            "source": r["source"],
            "detail_url": f"/reports/{r['id']}",
        } for r in rows]
    except Exception as exc:
        out["error"] = f"研报索引不可用：{exc}"
    return out


def _docs_index(settings: Settings) -> list[dict]:
    items: list[dict] = []
    for key, title, getter in DOC_SPECS:
        path: Path | None = None
        exists = False
        try:
            path = getter(settings)
            exists = path.is_file()
        except Exception:
            exists = False
        items.append({
            "key": key,
            "name": title,
            "path": str(path) if path is not None else None,
            "exists": exists,
            "url": f"/api/system-map/doc/{key}" if exists else None,
        })
    return items


# ---------------------------------------------------------------------------
# 数据根 / 模块清单
# ---------------------------------------------------------------------------
def _roots(settings: Settings) -> list[dict]:
    roots = []
    for key, name, getter, openable, creds, note in ROOT_SPECS:
        try:
            path = getter(settings)
            exists = path.exists()
        except OSError:
            path = None
            exists = False
        roots.append({
            "key": key,
            "name": name,
            "path": str(path) if path is not None else None,
            "exists": exists,
            "open": openable,
            "contains_credentials": creds,
            "note": note,
        })
    return roots


def _modules() -> list[dict]:
    out = []
    for module in MODULES:
        meta = MODULE_META.get(module["id"], {})
        group, order = _module_group_order(module["id"])
        out.append({
            "id": module["id"],
            "name": module["name"],
            "seal": module.get("seal"),
            "path": module["path"],
            "desc": module["desc"],
            "group": group,
            "order": order,
            "sources": meta.get("sources", []),
            "fallback": meta.get("fallback"),
            "storage": meta.get("storage", []),
            "refresh": meta.get("refresh", _refresh(None, None, False)),
            "endpoints": meta.get("endpoints", []),
            "open_key": meta.get("open_key"),
        })
    return out


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
def build_payload(settings: Settings | None = None) -> dict:
    """系统地图完整 payload；恒成功（各段独立降级）。"""
    if settings is None:
        try:
            settings = get_settings()
        except Exception:
            settings = Settings()

    return {
        "version": MAP_VERSION,
        "generated_at": now_iso(),
        "notice": NOTICE,
        "roots": _safe(lambda: _roots(settings), [], "roots"),
        "modules": _safe(_modules, [], "modules"),
        "stats": {
            "subdirs": _safe(lambda: _subdirs_stats(settings), [], "stats.subdirs"),
            "db": _safe(_db_stats, {
                "available": False, "path": str(db.DB_PATH),
                "tables": {}, "error": "统计失败",
            }, "stats.db"),
        },
        "indexes": {
            "leek": _safe(lambda: _leek_index(settings), {
                "date": None, "status": None, "html_url": None, "png_url": None,
                "online": False, "in_ledger": False, "note": "索引构建失败",
            }, "indexes.leek"),
            "national_team": _safe(lambda: _national_team_index(settings), {
                "available": False, "html_url": None, "run_id": None,
                "share_date": None, "status": None, "started_at": None,
                "archive_path": None, "note": "索引构建失败",
            }, "indexes.national_team"),
            "reports": _safe(_reports_index, {
                "latest": [], "total": None, "error": "索引构建失败",
            }, "indexes.reports"),
            "docs": _safe(lambda: _docs_index(settings), [], "indexes.docs"),
        },
    }


def fallback_payload(error: str) -> dict:
    """build_payload 意外抛错时的最小降级 payload（路由层兜底，保证 200）。"""
    empty_leek = {
        "date": None, "status": None, "html_url": None, "png_url": None,
        "online": False, "in_ledger": False, "note": error,
    }
    empty_nt = {
        "available": False, "html_url": None, "run_id": None, "share_date": None,
        "status": None, "started_at": None, "archive_path": None, "note": error,
    }
    return {
        "version": MAP_VERSION,
        "generated_at": now_iso(),
        "notice": NOTICE,
        "error": error,
        "roots": [],
        "modules": _safe(_modules, [], "fallback.modules"),
        "stats": {
            "subdirs": [],
            "db": {"available": False, "path": None, "tables": {}, "error": error},
        },
        "indexes": {
            "leek": empty_leek,
            "national_team": empty_nt,
            "reports": {"latest": [], "total": None, "error": error},
            "docs": [],
        },
    }


# ---------------------------------------------------------------------------
# 本地链接：目录 reveal 白名单 + 文档白名单
# ---------------------------------------------------------------------------
def _open_targets(settings: Settings | None = None) -> dict[str, Path]:
    s = settings or get_settings()
    return {
        "vault_root": Path(s.vault_root),
        "out_root": Path(s.out_root),
        "tato_root": Path(s.tato_root),
        "out_research": Path(s.out_root) / "个股研究",
        "out_leek": Path(s.out_root) / "韭菜指数",
        "out_national_team": Path(s.out_root) / "国家队持仓",
        "dividend_dir": Path(s.dividend_dir),
        "data_dir": Path(DATA_DIR),
    }


def resolve_open_key(key, settings: Settings | None = None) -> Path | None:
    """白名单 key → 目录路径；未知 key 返回 None（不接受任意路径）。"""
    if not isinstance(key, str) or not key:
        return None
    try:
        return _open_targets(settings).get(key)
    except Exception:
        return None


def is_openable(key: str) -> bool:
    return key in OPENABLE_KEYS


def _default_opener(path: Path) -> bool:
    """Windows 用 explorer 打开目录（文件则定位选中）；其他平台尽力而为。"""
    path = Path(path)
    if not path.exists():
        return False
    if sys.platform == "win32":
        if path.is_dir():
            subprocess.Popen(["explorer.exe", str(path)])
        else:
            subprocess.Popen(["explorer.exe", "/select,", str(path)])
        return True
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
        return True
    return False


def open_path(path, *, opener=None) -> bool:
    """打开本地路径；opener 可注入，测试必须 monkeypatch 本函数，禁止真弹窗。"""
    fn = opener or _default_opener
    try:
        return bool(fn(Path(path)))
    except Exception:
        log.warning("打开本地路径失败：%s", path, exc_info=True)
        return False


def resolve_doc(key: str, settings: Settings | None = None) -> Path:
    """白名单 doc key → 校验后的文件路径。

    未知 key 抛 KeyError；不存在抛 FileNotFoundError；
    不在 vault_root 之下 / 非 md/txt / 超过 1MB 抛 PermissionError。
    """
    spec = next((x for x in DOC_SPECS if x[0] == key), None)
    if spec is None:
        raise KeyError(key)
    s = settings or get_settings()
    path = Path(spec[2](s))
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise FileNotFoundError(str(path)) from None
    if not resolved.is_file():
        raise FileNotFoundError(str(resolved))
    try:
        vault = Path(s.vault_root).resolve()
        resolved.relative_to(vault)
    except ValueError:
        raise PermissionError("文档不在资产根（vault_root）之下，已拒绝") from None
    except OSError:
        raise PermissionError("无法校验文档所在库根") from None
    if resolved.suffix.lower() not in DOC_SUFFIXES:
        raise PermissionError("仅允许查看 md/txt 文档")
    try:
        size = resolved.stat().st_size
    except OSError:
        raise PermissionError("无法读取文档大小") from None
    if size > DOC_MAX_BYTES:
        raise PermissionError("文档超过 1MB 上限")
    return resolved
