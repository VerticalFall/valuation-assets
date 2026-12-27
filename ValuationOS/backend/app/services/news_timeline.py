# -*- coding: utf-8 -*-
"""AI 重点主体重大事件时间线（PM 6A 后端）：实体词表 / 候选查询 / LLM 批抽取与
严格校验 / 幂等入库 / 只读查询。

设计要点：
- 实体词表：稳定 key（news_timeline_entities.entity）+ 展示名 + 类别（company /
  research / other）+ 主体别名 aliases（强匹配）+ 产品/模型线索 clues（弱匹配，仅
  辅助候选召回，可配置）。默认 17 个主体在 db.init_db() 时以 INSERT OR IGNORE
  播种，可改表增删/禁用（enabled=0）或用 upsert_entity() 维护。
- 事件：日期只用“日报/快照日期”（news_items.date，不伪造精确时刻）；每条事件
  必须引用 >=1 条候选 news_items（evidence_item_ids，代码层强制校验 100% 命中）；
  url 仅取证据条目原始 http(s) 链接，不透传模型输出；同实体+同日+同标题唯一。
- 候选：AI Hot 仅取 模型发布/更新、产品发布/更新、行业动态、论文研究（排除技巧
  与观点）；TrendRadar 按别名/线索/company_matches 匹配并排除体育/娱乐/普通社会；
  覆盖 2026-04-22 起仅 AI Hot 的历史日期（07-03 之前无 TrendRadar，不伪造来源）。
- 批次：按实体 + 日期窗口切分（同一日期不跨批；每批候选数与日期跨度有上限）；
  LLM 只输出严格 JSON，代码校验 entity/date/event_type/importance/证据/长度/禁
  外链/禁交易词后再入库；成功后在同一事务内替换该窗口事件并记窗口台账
  （news_timeline_windows：候选哈希含 prompt 版本）。重复运行幂等跳过，候选或
  prompt 变化 / --rebuild 时重跑替换；失败只记 failed 不动已有事件。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from datetime import date as date_cls, datetime, time as dtime
from zoneinfo import ZoneInfo

from .. import db
from ..config import BACKEND_DIR, get_settings
from . import news_brief
from .news_brief import (
    _clean_text, _clip, _extract_json_text, _forbidden_hits,
    _has_excluded_topic,
)
from .news_parse import safe_url

log = logging.getLogger("valuationos.news")
TZ = ZoneInfo("Asia/Shanghai")

PROMPT_FILE = BACKEND_DIR / "resources" / "prompts" / "news_timeline_event.md"
PROMPT_VERSION = "news_timeline_event/v1"

DEFAULT_FROM = "2026-04-22"
# 默认批次：候选 ≤60 条且日期跨度 ≤90 天（同日不跨批）——全量 17 主体约 85 次调用；
# 可用 --batch / --max-window 调小做试跑。
DEFAULT_BATCH_SIZE = 60
DEFAULT_MAX_WINDOW_DAYS = 90
MAX_RANGE_DAYS = 400
MAX_OUTPUT_CHARS = 30000
MAX_EVENTS_PER_BATCH = 25
MAX_EVENT_TITLE_CHARS = 60
MIN_EVENT_SUMMARY_CHARS = 8
MAX_EVENT_SUMMARY_CHARS = 240
MAX_CANDIDATE_TITLE_CHARS = 120
MAX_CANDIDATE_SUMMARY_CHARS = 140
LLM_TIMEOUT_S = 180

MIN_DISPLAY_IMPORTANCE = 3

# 每日增量看门狗窗口（Asia/Shanghai；调度层 news_scheduler 复用同一常量）：
# 每日总结 llm+ok/degraded 后，09:00–21:00 每 10 分钟巡检 + 启动补跑。
WATCHDOG_START = dtime(9, 0)
WATCHDOG_END = dtime(21, 0)

# 事件类型枚举（code → 中文标签）
EVENT_TYPE_LABELS = {
    "model": "模型发布/重大更新",
    "product": "产品/功能/定价",
    "funding": "融资并购/IPO",
    "partnership": "重大合作/订单",
    "regulation": "监管诉讼/出口管制",
    "people": "重大人事",
    "earnings": "财报/资本开支",
    "security": "安全事件",
    "research": "重要论文/基准",
}
EVENT_TYPES = tuple(EVENT_TYPE_LABELS.keys())
EVENT_FIELDS = ("entity", "date", "event_type", "importance", "title",
                "summary", "evidence_item_ids")

ENTITY_CATEGORIES = ("company", "research", "other")

# AI Hot 可进入时间线候选的分区（排除“技巧与观点”）；分区优先级
AIHOT_TIMELINE_SECTIONS = ("模型发布/更新", "产品发布/更新", "行业动态", "论文研究")
AIHOT_SECTION_PRIORITY = {
    "模型发布/更新": 0,
    "产品发布/更新": 0,
    "行业动态": 1,
    "论文研究": 2,
}

# 默认主体词表（约 17 个；DeepMind/Google Research 并入 google 别名，
# OpenAI/Anthropic 的研究品牌并入各自实体；模型名放在 clues 仅作候选线索）。
# 全部默认主体都是公司（category=company）；research 类别留给未来配置添加的
# 纯研究机构（如高校实验室），不阻塞词表扩展。
DEFAULT_ENTITIES = (
    {
        "entity": "openai", "display_name": "OpenAI", "category": "company",
        "aliases": ["OpenAI", "Open AI", "OpenAI Labs", "开放人工智能"],
        "clues": ["ChatGPT", "GPT", "Codex", "Sora", "DALL·E", "DALL-E"],
    },
    {
        "entity": "anthropic", "display_name": "Anthropic", "category": "company",
        "aliases": ["Anthropic", "Anthropic AI"],
        "clues": ["Claude", "Claude Code", "Constitutional AI"],
    },
    {
        "entity": "google", "display_name": "Google / DeepMind", "category": "company",
        "aliases": ["Google", "谷歌", "Alphabet", "DeepMind", "Google DeepMind",
                    "Google Brain", "Google Research", "谷歌大脑"],
        "clues": ["Gemini", "Gemma", "Imagen", "Veo", "NotebookLM", "AlphaFold",
                  "AlphaGo", "TPU"],
    },
    {
        "entity": "meta", "display_name": "Meta", "category": "company",
        "aliases": ["Meta", "Meta AI", "Facebook", "脸书"],
        "clues": ["Llama", "LLaMA", "Meta Superintelligence"],
    },
    {
        "entity": "xai", "display_name": "xAI", "category": "company",
        "aliases": ["xAI", "x.ai", "XAI"],
        "clues": ["Grok", "Colossus"],
    },
    {
        "entity": "microsoft", "display_name": "Microsoft（微软）", "category": "company",
        "aliases": ["Microsoft", "微软", "MSFT"],
        "clues": ["Azure", "Copilot", "Phi", "Copilot+"],
    },
    {
        "entity": "nvidia", "display_name": "英伟达 / NVIDIA", "category": "company",
        "aliases": ["NVIDIA", "Nvidia", "英伟达", "NVDA"],
        "clues": ["GeForce", "CUDA", "Blackwell", "Hopper", "Rubin", "H100",
                  "H200", "B100", "B200", "GB200", "DGX"],
    },
    {
        "entity": "amd", "display_name": "AMD", "category": "company",
        "aliases": ["AMD", "超威半导体", "超微半导体"],
        "clues": ["Instinct", "MI300", "MI325", "MI350", "MI355", "MI400", "ROCm"],
    },
    {
        "entity": "apple", "display_name": "苹果 / Apple", "category": "company",
        "aliases": ["Apple", "苹果", "苹果公司", "AAPL"],
        "clues": ["Apple Intelligence", "Siri", "Apple Silicon"],
    },
    {
        "entity": "amazon", "display_name": "亚马逊 / Amazon", "category": "company",
        "aliases": ["Amazon", "亚马逊", "AMZN", "AWS"],
        "clues": ["Bedrock", "Alexa", "Trainium", "Inferentia", "Amazon Nova"],
    },
    {
        "entity": "deepseek", "display_name": "DeepSeek（深度求索）", "category": "company",
        "aliases": ["DeepSeek", "DeepSeek AI", "深度求索", "幻方"],
        "clues": ["DeepSeek-V", "DeepSeek-R", "DeepSeek Coder"],
    },
    {
        "entity": "qwen", "display_name": "阿里通义 Qwen", "category": "company",
        "aliases": ["Alibaba", "阿里巴巴", "阿里云", "阿里", "通义", "通义千问",
                    "Qwen", "千问"],
        "clues": ["Qwen3", "QwQ", "Qwen2.5", "Qwen-VL", "Qwen-Image"],
    },
    {
        "entity": "doubao", "display_name": "字节豆包", "category": "company",
        "aliases": ["字节跳动", "ByteDance", "字节", "豆包", "Doubao"],
        "clues": ["火山引擎", "即梦", "Jimeng", "Trae", "扣子", "Coze",
                  "Seedance", "Seedream", "ByteDance Seed"],
    },
    {
        "entity": "kimi", "display_name": "月之暗面 Kimi", "category": "company",
        "aliases": ["月之暗面", "Moonshot", "Moonshot AI", "Kimi", "Kimi AI"],
        "clues": ["Kimi K", "Kimi-VL", "Kimi Linear", "K2 Thinking"],
    },
    {
        "entity": "minimax", "display_name": "MiniMax", "category": "company",
        "aliases": ["MiniMax", "稀宇科技", "海螺AI", "海螺 AI", "Hailuo"],
        "clues": ["MiniMax-M", "MiniMax-VL", "MiniMax-Speech", "abab"],
    },
    {
        "entity": "ascend", "display_name": "华为昇腾", "category": "company",
        "aliases": ["华为", "Huawei", "昇腾", "Ascend", "华为云", "海思", "HiSilicon"],
        "clues": ["盘古", "Pangu", "昇思", "MindSpore", "CANN", "Atlas",
                  "CloudMatrix", "昇腾 910"],
    },
    {
        "entity": "hunyuan", "display_name": "腾讯混元", "category": "company",
        "aliases": ["腾讯", "Tencent", "混元", "Hunyuan", "腾讯云"],
        "clues": ["Hunyuan-T", "Hunyuan-Large", "Hunyuan-Vision", "腾讯元宝", "元宝"],
    },
)

_RUN_LOCK = threading.Lock()
_DATE_STR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ENTITY_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


class TimelineError(Exception):
    pass


def is_running() -> bool:
    """时间线构建是否正在本进程内运行（只读；供看门狗/状态接口判定）。"""
    return _RUN_LOCK.locked()


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _parse_json_list(raw) -> list:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
        return value if isinstance(value, list) else []
    return []


# ---------------------------------------------------------------------------
# 实体词表
# ---------------------------------------------------------------------------
def seed_default_entities(conn) -> int:
    """播种默认主体词表（幂等；INSERT OR IGNORE 不覆盖用户修改/enabled）。"""
    inserted = 0
    ts = now_iso()
    for idx, ent in enumerate(DEFAULT_ENTITIES):
        cur = conn.execute(
            "INSERT OR IGNORE INTO news_timeline_entities"
            "(entity, display_name, category, aliases, clues, enabled, sort_order, "
            " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (ent["entity"], ent["display_name"], ent.get("category") or "company",
             json.dumps(ent.get("aliases") or [], ensure_ascii=False),
             json.dumps(ent.get("clues") or [], ensure_ascii=False),
             1, (idx + 1) * 10, ts, ts))
        inserted += cur.rowcount or 0
    return inserted


def upsert_entity(entity: str, display_name: str, *, category: str = "company",
                  aliases: list[str] | None = None,
                  clues: list[str] | None = None,
                  enabled: bool = True,
                  sort_order: int | None = None) -> dict:
    """新增/更新单个主体（配置可改；供脚本/维护/测试使用）。"""
    key = str(entity or "").strip().lower()
    if not _ENTITY_KEY_RE.match(key):
        raise ValueError("entity key 需为小写字母/数字/下划线（2–40 字符，以字母开头）")
    name = str(display_name or "").strip()
    if not name:
        raise ValueError("display_name 不能为空")
    cat = str(category or "company").strip().lower()
    if cat not in ENTITY_CATEGORIES:
        raise ValueError("category 只能为 company / research / other")
    ts = now_iso()
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT sort_order FROM news_timeline_entities WHERE entity=?",
            (key,)).fetchone()
        if sort_order is None:
            if existing is not None:
                sort_order = int(existing["sort_order"] or 0)
            else:
                row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), 0) AS m FROM news_timeline_entities"
                ).fetchone()
                sort_order = int(row["m"] or 0) + 10
        conn.execute(
            "INSERT INTO news_timeline_entities"
            "(entity, display_name, category, aliases, clues, enabled, sort_order, "
            " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(entity) DO UPDATE SET display_name=excluded.display_name, "
            "category=excluded.category, aliases=excluded.aliases, clues=excluded.clues, "
            "enabled=excluded.enabled, sort_order=excluded.sort_order, "
            "updated_at=excluded.updated_at",
            (key, name, cat,
             json.dumps([str(a) for a in (aliases or []) if str(a).strip()],
                        ensure_ascii=False),
             json.dumps([str(c) for c in (clues or []) if str(c).strip()],
                        ensure_ascii=False),
             1 if enabled else 0, int(sort_order), ts, ts))
    return get_entity(key)


def _entity_row_payload(row, counts: dict | None = None) -> dict:
    entity = row["entity"]
    n, latest = (counts or {}).get(entity, (0, None))
    return {
        "entity": entity,
        "key": entity,
        "display_name": row["display_name"],
        "category": row["category"] or "company",
        "aliases": _parse_json_list(row["aliases"]),
        "clues": _parse_json_list(row["clues"]),
        "enabled": bool(row["enabled"]),
        "sort_order": int(row["sort_order"] or 0),
        "event_count": int(n or 0),
        "latest_date": latest,
    }


def list_entities(include_disabled: bool = False) -> list[dict]:
    """实体词表（按 sort_order, entity）；默认只返回启用的实体，带事件计数/最新日。"""
    sql = "SELECT * FROM news_timeline_entities"
    if not include_disabled:
        sql += " WHERE enabled=1"
    sql += " ORDER BY sort_order ASC, entity ASC"
    with db.connect() as conn:
        rows = conn.execute(sql).fetchall()
        counts = {
            r["entity"]: (int(r["c"] or 0), r["latest"])
            for r in conn.execute(
                "SELECT entity, COUNT(*) AS c, MAX(date) AS latest "
                "FROM news_timeline_events GROUP BY entity").fetchall()
        }
    return [_entity_row_payload(r, counts) for r in rows]


def get_entity(key: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM news_timeline_entities WHERE entity=?",
            (str(key or "").strip().lower(),)).fetchone()
        if row is None:
            return None
        counts = {}
        c = conn.execute(
            "SELECT COUNT(*) AS c, MAX(date) AS latest FROM news_timeline_events "
            "WHERE entity=?",
            (row["entity"],)).fetchone()
        if c is not None:
            counts[row["entity"]] = (int(c["c"] or 0), c["latest"])
    return _entity_row_payload(row, counts)


def resolve_entity(value: str | None) -> dict | None:
    """把 key / 展示名 / 别名 / 线索 解析为实体（大小写不敏感）；未知返回 None。"""
    if value in (None, ""):
        return None
    needle = str(value).strip().lower()
    if not needle:
        return None
    ents = list_entities(include_disabled=True)
    for e in ents:
        if needle == e["entity"].lower():
            return e
    for e in ents:
        names = [e["display_name"], e["entity"],
                 *e["aliases"], *e["clues"]]
        if any(needle == str(n).strip().lower() for n in names if n):
            return e
    return None


def select_entities(entity_keys: list[str] | None = None) -> list[dict]:
    """选择参与构建的实体：缺省全部启用实体；指定时按 key/展示名/别名解析并保序去重。"""
    if not entity_keys:
        return list_entities(include_disabled=False)
    out: list[dict] = []
    seen: set[str] = set()
    for raw in entity_keys:
        e = resolve_entity(raw)
        if e is None:
            raise ValueError(f"未知实体：{raw}（用 --list-entities 查看可用实体 key）")
        if e["entity"] not in seen:
            seen.add(e["entity"])
            out.append(e)
    return out


def list_entities_payload(include_disabled: bool = False) -> dict:
    """GET /api/news/timeline/entities 载荷：用户启用实体 + 事件类型枚举。"""
    ents = list_entities(include_disabled=include_disabled)
    return {
        "available": True,
        "count": len(ents),
        "entities": ents,
        "event_types": [
            {"code": code, "label": EVENT_TYPE_LABELS[code]}
            for code in EVENT_TYPES
        ],
        "min_display_importance": MIN_DISPLAY_IMPORTANCE,
    }


# ---------------------------------------------------------------------------
# 候选查询
# ---------------------------------------------------------------------------
def _term_regex(term: str):
    """把别名/线索转为匹配正则。

    - 纯 ASCII 且含字母：大小写不敏感，前后不得紧邻字母（允许紧邻数字，
      如 GPT4 / MI300X / Kimi K2）；避免 Meta 命中 metadata、Apple 命中 pineapple。
    - 含中文/非 ASCII（如“英伟达”“通义”“DALL·E”“海螺 AI”）：大小写不敏感子串。
    """
    t = str(term or "").strip()
    if not t:
        return None
    if t.isascii():
        esc = re.escape(t)
        if re.search(r"[A-Za-z]", t):
            return re.compile(rf"(?<![A-Za-z]){esc}(?![A-Za-z])", re.IGNORECASE)
        return re.compile(rf"(?<!\d){esc}(?!\d)")
    return re.compile(re.escape(t), re.IGNORECASE)


def _build_matchers(entity: dict) -> tuple[list, list]:
    strong = [rx for rx in (_term_regex(a) for a in (entity.get("aliases") or []))
              if rx is not None]
    weak = [rx for rx in (_term_regex(c) for c in (entity.get("clues") or []))
            if rx is not None]
    return strong, weak


def _entity_term_set(entity: dict) -> set[str]:
    terms = {entity.get("entity"), entity.get("display_name"),
             *(entity.get("aliases") or []), *(entity.get("clues") or [])}
    return {str(t).strip().lower() for t in terms if t}


def _company_match_names(raw) -> list[str]:
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
    if not isinstance(raw, list):
        return []
    names: list[str] = []
    for m in raw:
        if isinstance(m, dict) and m.get("name"):
            names.append(str(m["name"]).strip())
    return names


def query_candidates(entity: dict, date_from: str, date_to: str) -> list[dict]:
    """按实体 + 日期范围查询候选 news_items（只读）。

    - AI Hot：仅取 模型发布/更新、产品发布/更新、行业动态、论文研究 分区
      （排除“技巧与观点”与其他分区）；需命中别名/线索/company_matches。
      AI Hot 自身即 AI 公司/模型条目，不再套用世界/宏观的体育娱乐排除词，
      避免“健康/医生/直播”等词误伤公司事件（如医疗合作、发布会）。
    - TrendRadar：标题/摘要命中别名/线索，或 company_matches 名称命中实体；
      排除体育/娱乐/普通社会条目（复用 news_brief._has_excluded_topic）。
    - 覆盖 2026-04-22 起仅 AI Hot 的历史日期（不伪造 TrendRadar 来源）。
    - 同日期同标题去重（保留优先级更高者）；返回日报/快照日期 date。
    """
    entity_key = entity.get("entity") or ""
    if not entity_key:
        return []
    strong, weak = _build_matchers(entity)
    terms_lower = _entity_term_set(entity)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, source, date, ord, section, title, summary, url, "
            "platform, rank, company_matches FROM news_items "
            "WHERE source IN ('aihot','trendradar') AND date>=? AND date<=? "
            "ORDER BY date ASC, CASE source WHEN 'aihot' THEN 0 ELSE 1 END, "
            "ord ASC, id ASC",
            (date_from, date_to)).fetchall()
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        item = dict(row)
        source = item["source"]
        title = _clip(_clean_text(item.get("title")), MAX_CANDIDATE_TITLE_CHARS)
        if not title:
            continue
        summary = _clip(_clean_text(item.get("summary")), MAX_CANDIDATE_SUMMARY_CHARS)
        text = f"{title} {summary}"
        cm_names = _company_match_names(item.get("company_matches"))
        cm_hit = any(n.lower() in terms_lower for n in cm_names)
        alias_hit = any(rx.search(text) for rx in strong)
        clue_hit = any(rx.search(text) for rx in weak)
        if source == "aihot":
            section = _clean_text(item.get("section"))
            if section not in AIHOT_TIMELINE_SECTIONS:
                continue
            if not (alias_hit or clue_hit or cm_hit):
                continue
            priority = AIHOT_SECTION_PRIORITY.get(section, 2)
            label = section
        else:
            if not (alias_hit or clue_hit or cm_hit):
                continue
            if _has_excluded_topic(text):
                continue
            priority = 3 if (alias_hit or cm_hit) else 4
            label = _clean_text(item.get("platform") or item.get("section"))
        norm = re.sub(r"\s+", "", title).lower()
        dedupe_key = (item["date"], norm)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        out.append({
            "id": int(item["id"]),
            "date": item["date"],
            "source": source,
            "section": label,
            "title": title,
            "summary": summary,
            "url": safe_url(item.get("url")),
            "priority": priority,
            "matched": "strong" if (alias_hit or cm_hit) else "clue",
        })
    out.sort(key=lambda c: (c["date"], c["priority"], c["id"]))
    return out


# ---------------------------------------------------------------------------
# 批次计划
# ---------------------------------------------------------------------------
def _candidate_hash(candidates: list[dict]) -> str:
    """候选哈希（含 prompt 版本）：候选变化或 prompt 升级后窗口需重跑。"""
    payload = [
        [int(c["id"]), c["date"], c["source"], c["title"]]
        for c in sorted(candidates, key=lambda x: int(x["id"]))
    ]
    raw = json.dumps([PROMPT_VERSION, payload], ensure_ascii=False,
                     separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def make_batches(candidates: list[dict], *, batch_size: int = DEFAULT_BATCH_SIZE,
                 max_window_days: int = DEFAULT_MAX_WINDOW_DAYS) -> list[dict]:
    """按日期切分候选为批次：同一日期不跨批（单日超限时该日单独成批）；
    每批候选数 <= batch_size 且日期跨度 <= max_window_days 天。"""
    batch_size = max(1, int(batch_size or DEFAULT_BATCH_SIZE))
    max_window_days = max(1, int(max_window_days or DEFAULT_MAX_WINDOW_DAYS))
    by_date: dict[str, list[dict]] = {}
    for c in sorted(candidates, key=lambda x: (x["date"], x.get("priority", 9),
                                               int(x["id"]))):
        by_date.setdefault(c["date"], []).append(c)
    batches: list[dict] = []

    def _flush(days: list[str]) -> None:
        if not days:
            return
        items = [c for d in days for c in by_date[d]]
        batches.append({
            "date_from": days[0],
            "date_to": days[-1],
            "dates": list(days),
            "candidates": items,
            "candidate_ids": [int(c["id"]) for c in items],
            "candidate_hash": _candidate_hash(items),
            "count": len(items),
        })

    cur_days: list[str] = []
    cur_count = 0
    for day, items in by_date.items():
        if cur_days:
            span = (date_cls.fromisoformat(day)
                    - date_cls.fromisoformat(cur_days[0])).days
            if cur_count + len(items) > batch_size or span > max_window_days - 1:
                _flush(cur_days)
                cur_days = []
                cur_count = 0
        cur_days.append(day)
        cur_count += len(items)
    _flush(cur_days)
    return batches


def _window_row(conn, entity_key: str, date_from: str, date_to: str):
    return conn.execute(
        "SELECT * FROM news_timeline_windows WHERE entity=? AND window_from=? "
        "AND window_to=?",
        (entity_key, date_from, date_to)).fetchone()


def _count_events(conn, entity_key: str, date_from: str, date_to: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM news_timeline_events "
        "WHERE entity=? AND date>=? AND date<=?",
        (entity_key, date_from, date_to)).fetchone()
    return int(row["n"] if row else 0)


def plan_entity(entity: dict, date_from: str, date_to: str, *,
                batch_size: int = DEFAULT_BATCH_SIZE,
                max_window_days: int = DEFAULT_MAX_WINDOW_DAYS,
                rebuild: bool = False) -> dict:
    """单实体计划（只读）：候选、批次、窗口台账状态、预计调用次数。"""
    entity_key = entity["entity"]
    candidates = query_candidates(entity, date_from, date_to)
    batches = make_batches(candidates, batch_size=batch_size,
                           max_window_days=max_window_days)
    with db.connect() as conn:
        existing_total = _count_events(conn, entity_key, date_from, date_to)
        for b in batches:
            row = _window_row(conn, entity_key, b["date_from"], b["date_to"])
            b["existing_events"] = _count_events(
                conn, entity_key, b["date_from"], b["date_to"])
            b["window_status"] = row["status"] if row is not None else None
            b["processed_at"] = row["processed_at"] if row is not None else None
            b["skip"] = bool(
                not rebuild and row is not None and row["status"] == "ok"
                and row["candidate_hash"] == b["candidate_hash"])
    return {
        "entity": entity_key,
        "display_name": entity.get("display_name"),
        "category": entity.get("category"),
        "candidates": len(candidates),
        "batches": batches,
        "batch_count": len(batches),
        "existing_events": existing_total,
        "planned_calls": sum(1 for b in batches if not b["skip"]),
        "skipped_batches": sum(1 for b in batches if b["skip"]),
    }


def plan_timeline(date_from: str, date_to: str,
                  entity_keys: list[str] | None = None, *,
                  batch_size: int = DEFAULT_BATCH_SIZE,
                  max_window_days: int = DEFAULT_MAX_WINDOW_DAYS,
                  rebuild: bool = False) -> dict:
    """整体计划（只读）：逐实体候选/批次/窗口 + 汇总。"""
    entities = select_entities(entity_keys)
    plans = [plan_entity(e, date_from, date_to, batch_size=batch_size,
                         max_window_days=max_window_days, rebuild=rebuild)
             for e in entities]
    totals = {
        "entities": len(plans),
        "candidates": sum(p["candidates"] for p in plans),
        "batches": sum(p["batch_count"] for p in plans),
        "skipped_batches": sum(p["skipped_batches"] for p in plans),
        "planned_calls": sum(p["planned_calls"] for p in plans),
        "existing_events": sum(p["existing_events"] for p in plans),
    }
    return {
        "from": date_from,
        "to": date_to,
        "prompt_version": PROMPT_VERSION,
        "entities": plans,
        "totals": totals,
    }


# ---------------------------------------------------------------------------
# 每日增量计划与状态（只读：看门狗 / GET /api/news/timeline/status）
# ---------------------------------------------------------------------------
def plan_day(day: str) -> dict:
    """单日增量计划（只读，不写库/不调用模型）：哪些启用主体当日待建。

    判定口径（用户拍板 Q2）：当日有候选的每个主体都已有 ``(entity, day, day)``
    且 ``status=ok`` 的窗口即算完成——**不看候选哈希**。下午 15:05 刷新后候选
    id/哈希变化不会把已 ok 主体算作待建（与 ``plan_entity`` 的候选哈希 skip
    语义不同，故不复用 ``plan_timeline(day, day)``）。缺窗口或 failed 且当日
    有候选 → 待建（每主体单日 1 批）；无候选的主体不算待建、不调用模型。
    """
    d = _valid_date_str(day)
    if d is None:
        raise ValueError("day 需为 YYYY-MM-DD")
    entities = list_entities(include_disabled=False)
    with db.connect() as conn:
        windows = {
            r["entity"]: dict(r) for r in conn.execute(
                "SELECT * FROM news_timeline_windows "
                "WHERE window_from=? AND window_to=?", (d, d)).fetchall()
        }
        events_by_entity = {
            r["entity"]: int(r["c"] or 0) for r in conn.execute(
                "SELECT entity, COUNT(*) AS c FROM news_timeline_events "
                "WHERE date=? GROUP BY entity", (d,)).fetchall()
        }
        events_today = int(conn.execute(
            "SELECT COUNT(*) AS n FROM news_timeline_events WHERE date=?",
            (d,)).fetchone()["n"])
    rows: list[dict] = []
    pending: list[str] = []
    failed: list[str] = []
    done: list[str] = []
    no_candidates: list[str] = []
    planned_calls = 0
    total_candidates = 0
    for ent in entities:
        key = ent["entity"]
        candidates = query_candidates(ent, d, d)
        count = len(candidates)
        total_candidates += count
        win = windows.get(key)
        win_status = win["status"] if win else None
        processed_at = win["processed_at"] if win else None
        has_ok = win is not None and win_status == "ok"
        is_pending = count > 0 and not has_ok
        is_failed = is_pending and win_status == "failed"
        if count <= 0:
            no_candidates.append(key)
        elif is_pending:
            pending.append(key)
            if is_failed:
                failed.append(key)
            # 单日候选无论多少都只成 1 批（make_batches 同一日期不跨批）
            planned_calls += max(
                1, len(make_batches(candidates, max_window_days=1)))
        else:
            done.append(key)
        rows.append({
            "entity": key,
            "display_name": ent.get("display_name"),
            "candidates": count,
            "window_status": win_status,
            "processed_at": processed_at,
            "events": events_by_entity.get(key, 0),
            "pending": is_pending,
            "failed": is_failed,
        })
    ok_windows = sorted(
        (w for w in windows.values() if w.get("status") == "ok"),
        key=lambda w: str(w.get("processed_at") or ""))
    failed_windows = sorted(
        (w for w in windows.values() if w.get("status") == "failed"),
        key=lambda w: str(w.get("processed_at") or ""))
    all_windows = sorted(
        windows.values(), key=lambda w: str(w.get("processed_at") or ""))
    return {
        "day": d,
        "prompt_version": PROMPT_VERSION,
        "planned_calls": planned_calls,
        "entities_pending": pending,
        "entities_failed": failed,
        "entities_done": done,
        "entities_no_candidates": no_candidates,
        "candidates_today": total_candidates,
        "events_today": events_today,
        "windows_ok": len(ok_windows),
        "windows_failed": len(failed_windows),
        "last_built_at": ok_windows[-1].get("processed_at") if ok_windows else None,
        "last_attempt_at": (all_windows[-1].get("processed_at")
                            if all_windows else None),
        "last_error": (failed_windows[-1].get("error") or None)
        if failed_windows else None,
        "entities": rows,
    }


def status_payload(day: str | None = None,
                   now: datetime | None = None) -> dict:
    """时间线自动更新状态（只读：不写库、不调用模型）。

    ``state`` 枚举：
    - ``disabled``：资讯或每日总结开关关闭（时间线自动更新跟随 summary 开关）；
    - ``running``：时间线构建正在本进程内运行；
    - ``done``：当日有候选的主体都已有 ``(entity, day, day)`` 且 ``status=ok``
      的窗口（无待建主体；下午刷新导致候选哈希变化也仍算 done，Q2）；
    - ``no_candidates``：当日没有任何候选且尚无窗口/事件（无事可做）；
    - ``failed``：待建主体中存在 failed 窗口（``last_error`` 为最近失败原因）；
    - ``before_window`` / ``after_window``：今日 09:00 前 / 21:00 起不自动运行；
    - ``waiting_summary``：当日总结尚未 ``llm+ok/degraded``（等总结完成后自动构建）；
    - ``pending``：总结已就绪、窗口内、存在未建/失败主体（看门狗将自动构建）。
    """
    now = now or datetime.now(TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ)
    target = day if day not in (None, "") else now.date().isoformat()
    d = _valid_date_str(target)
    if d is None:
        raise ValueError("day 需为 YYYY-MM-DD")
    plan = plan_day(d)
    s = get_settings()
    enabled = bool(getattr(s, "news_enabled", True)) and bool(
        getattr(s, "news_summary_enabled", True))
    running = is_running()
    try:
        row = news_brief.get_summary(d)
    except Exception:  # noqa: BLE001 - 状态接口只读，DB 异常不阻塞
        row = None
    summary_ready = bool(row and row.get("mode") == "llm"
                         and row.get("status") in ("ok", "degraded"))
    is_today = d == now.date().isoformat()
    before_window = is_today and now.time() < WATCHDOG_START
    after_window = is_today and now.time() >= WATCHDOG_END
    if not enabled:
        state = "disabled"
    elif running:
        state = "running"
    elif plan["planned_calls"] == 0:
        if (plan["windows_ok"] > 0 or plan["events_today"] > 0
                or plan["entities_done"]):
            state = "done"
        else:
            state = "no_candidates"
    elif plan["entities_failed"]:
        state = "failed"
    elif before_window:
        state = "before_window"
    elif after_window:
        state = "after_window"
    elif not summary_ready:
        state = "waiting_summary"
    else:
        state = "pending"
    return {
        "available": True,
        "day": d,
        "state": state,
        "enabled": enabled,
        "running": running,
        "prompt_version": PROMPT_VERSION,
        "planned_calls": plan["planned_calls"],
        "entities_pending": plan["entities_pending"],
        "entities_failed": plan["entities_failed"],
        "entities_done": plan["entities_done"],
        "candidates_today": plan["candidates_today"],
        "events_today": plan["events_today"],
        "windows_ok": plan["windows_ok"],
        "windows_failed": plan["windows_failed"],
        "last_built_at": plan["last_built_at"],
        "last_attempt_at": plan["last_attempt_at"],
        "last_error": plan["last_error"],
        "summary": {
            "date": d,
            "present": row is not None,
            "mode": row.get("mode") if row else None,
            "status": row.get("status") if row else None,
            "generated_at": row.get("generated_at") if row else None,
            "ready": summary_ready,
        },
        "entities": plan["entities"],
    }


# ---------------------------------------------------------------------------
# 提示词与模型调用
# ---------------------------------------------------------------------------
def _event_types_text() -> str:
    return "；".join(f"{code}（{label}）" for code, label in EVENT_TYPE_LABELS.items())


def _format_candidates(candidates: list[dict]) -> str:
    lines: list[str] = []
    for c in candidates:
        parts = [f"- id={c['id']}", f"date={c['date']}", f"source={c['source']}"]
        if c.get("section"):
            parts.append(f"section={c['section']}")
        parts.append(f"title={c['title']}")
        if c.get("summary"):
            parts.append(f"summary={c['summary']}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _fallback_prompt() -> str:
    return (
        "你是估值工坊「情报台」的重大事件时间线编辑。只根据下方候选资讯条目，"
        "为 AI 重点主体 {{ENTITY_NAME}}（entity={{ENTITY_KEY}}，类别={{ENTITY_CATEGORY}}；"
        "别名：{{ENTITY_ALIASES}}；线索：{{ENTITY_CLUES}}）在 {{DATE_FROM}} 至 "
        "{{DATE_TO}} 范围内抽取重大事件。\n"
        "只输出一个 JSON 对象（不要 Markdown 围栏/链接/多余文字），格式：\n"
        "{\"events\":[{\"entity\":\"{{ENTITY_KEY}}\",\"date\":\"YYYY-MM-DD\","
        "\"event_type\":\"model\",\"importance\":4,\"title\":\"…\",\"summary\":\"…\","
        "\"evidence_item_ids\":[123]}]}\n"
        "每条只能含以上 7 个字段；date 必须等于所引用证据条目中最早的 date；"
        "evidence_item_ids 非空且只能引用候选行首的 id=…；event_type 只能取："
        "{{EVENT_TYPES}}；importance 取 1–5 整数且只输出 >=3 的事件；"
        "title ≤30 字、summary 1–2 句约 30–100 字；禁止套话/外链/交易指令词/"
        "体育娱乐普通社会内容；没有合格事件输出 {\"events\":[]}；最多 {{MAX_EVENTS}} 条。\n\n"
        "候选资讯条目：\n{{CANDIDATES}}"
    )


def build_prompt(entity: dict, batch: dict) -> str:
    """渲染提示词（实体 + 批次日期范围 + 候选条目）。"""
    try:
        template = PROMPT_FILE.read_text(encoding="utf-8")
    except OSError:
        template = _fallback_prompt()
    aliases = "、".join(str(a) for a in (entity.get("aliases") or [])) or "（无）"
    clues = "、".join(str(c) for c in (entity.get("clues") or [])) or "（无）"
    return (template
            .replace("{{ENTITY_KEY}}", str(entity.get("entity") or ""))
            .replace("{{ENTITY_NAME}}", str(entity.get("display_name") or ""))
            .replace("{{ENTITY_CATEGORY}}", str(entity.get("category") or "company"))
            .replace("{{ENTITY_ALIASES}}", aliases)
            .replace("{{ENTITY_CLUES}}", clues)
            .replace("{{DATE_FROM}}", str(batch.get("date_from") or ""))
            .replace("{{DATE_TO}}", str(batch.get("date_to") or ""))
            .replace("{{EVENT_TYPES}}", _event_types_text())
            .replace("{{MAX_EVENTS}}", str(MAX_EVENTS_PER_BATCH))
            .replace("{{CANDIDATES}}", _format_candidates(batch.get("candidates") or [])))


def _default_run_claude(prompt: str) -> str:
    from .agent_cli import run_claude_p
    return run_claude_p(
        prompt, timeout=LLM_TIMEOUT_S, purpose="fast",
        extra_args=["--tools", ""],
    )


def _current_model() -> str:
    try:
        from .agent_cli import resolve_task_model
        _provider, model = resolve_task_model(None, None, "fast")
        return model or ""
    except Exception:  # noqa: BLE001 - 仅记录用
        return ""


# ---------------------------------------------------------------------------
# 严格校验 / 解析
# ---------------------------------------------------------------------------
def _valid_date_str(value) -> str | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not _DATE_STR_RE.match(s):
        return None
    try:
        return date_cls.fromisoformat(s).isoformat()
    except ValueError:
        return None


def _norm_title_key(title: str) -> str:
    return re.sub(r"\s+", "", str(title or "")).lower()


def parse_llm_output(text: str, *, entity: dict, candidates: list[dict],
                     date_from: str, date_to: str,
                     ) -> tuple[list[dict] | None, str | None]:
    """解析并严格校验单批模型输出；返回 (events, None) 或 (None, 失败原因)。

    校验（不信任模型）：
    - 输出 ≤ MAX_OUTPUT_CHARS；无交易指令词；无 http(s) 外链；严格 JSON，顶层仅
      events 数组且条数 ≤ MAX_EVENTS_PER_BATCH；
    - 每条仅允许且必须含 7 个字段：entity/date/event_type/importance/title/
      summary/evidence_item_ids（不得输出 url/source 等）；
    - entity 必须等于输入实体 key；date 必须 YYYY-MM-DD、在 [date_from, date_to]
      内，且等于所引用证据条目中最早的 date（系统映射规则）；evidence_item_ids
      非空、为整数/数字字符串，且每个 id 必须存在于本批候选中；
    - event_type 在枚举内；importance 为 1–5 整数；title/summary 长度受限；
    - 同日期同标题去重（保留第一条）；source/source_date/url 由主证据自动推导
      （source ∈ aihot/trendradar；url 仅取主证据条目原始 http(s) 链接）。
    """
    raw = (text or "").strip()
    if not raw:
        return None, "模型输出为空"
    if len(raw) > MAX_OUTPUT_CHARS:
        return None, "模型输出超过长度上限"
    if _forbidden_hits(raw):
        return None, "模型输出包含交易指令词"
    if re.search(r"https?://", raw, re.IGNORECASE):
        return None, "模型输出包含外链（只允许引用本地输入）"
    body = _extract_json_text(raw)
    if not body:
        return None, "模型输出不是 JSON"
    try:
        data = json.loads(body)
    except (TypeError, json.JSONDecodeError) as exc:
        return None, f"模型输出 JSON 解析失败：{exc}"
    if not isinstance(data, dict):
        return None, "模型输出 JSON 顶层应为对象"
    extra = [str(k) for k in data if k != "events"]
    if extra:
        return None, "模型输出 JSON 含多余字段：" + "、".join(extra)
    if "events" not in data:
        return None, "模型输出 JSON 缺少字段：events"
    raw_events = data["events"]
    if not isinstance(raw_events, list):
        return None, "模型输出字段 events 应为数组"
    if len(raw_events) > MAX_EVENTS_PER_BATCH:
        return None, (f"单批事件数超过上限（{len(raw_events)} > "
                      f"{MAX_EVENTS_PER_BATCH}）")

    entity_key = str(entity.get("entity") or "")
    entity_kind = str(entity.get("category") or "company")
    d_from = _valid_date_str(date_from)
    d_to = _valid_date_str(date_to)
    if not entity_key or d_from is None or d_to is None or d_from > d_to:
        return None, "校验上下文非法（实体或日期范围）"
    cand_map = {int(c["id"]): c for c in candidates}

    events: list[dict] = []
    seen_titles: set[tuple[str, str]] = set()
    for idx, item in enumerate(raw_events, 1):
        if not isinstance(item, dict):
            return None, f"第 {idx} 条事件应为对象"
        extra_fields = [str(k) for k in item if k not in EVENT_FIELDS]
        if extra_fields:
            return None, (f"第 {idx} 条事件含多余字段："
                          + "、".join(extra_fields))
        missing = [k for k in EVENT_FIELDS if k not in item]
        if missing:
            return None, f"第 {idx} 条事件缺少字段：" + "、".join(missing)

        ent_value = item["entity"]
        if (not isinstance(ent_value, str)
                or ent_value.strip().lower() != entity_key.lower()):
            return None, (f"第 {idx} 条事件 entity 与输入实体不一致"
                          f"（应为 {entity_key}）")

        day = _valid_date_str(item["date"])
        if day is None:
            return None, f"第 {idx} 条事件 date 非法（需为 YYYY-MM-DD）"
        if not (d_from <= day <= d_to):
            return None, (f"第 {idx} 条事件 date 超出批次范围"
                          f"（{day} 不在 {d_from}~{d_to}）")

        etype_raw = item["event_type"]
        etype = (etype_raw.strip().lower()
                 if isinstance(etype_raw, str) else "")
        if etype not in EVENT_TYPE_LABELS:
            return None, f"第 {idx} 条事件 event_type 非法：{etype_raw!r}"

        imp = item["importance"]
        if isinstance(imp, bool) or not isinstance(imp, int) or not (1 <= imp <= 5):
            return None, f"第 {idx} 条事件 importance 需为 1–5 的整数"

        ev_raw = item["evidence_item_ids"]
        if not isinstance(ev_raw, list) or not ev_raw:
            return None, f"第 {idx} 条事件 evidence_item_ids 需为非空数组"
        ev_ids: list[int] = []
        for v in ev_raw:
            if isinstance(v, bool):
                return None, f"第 {idx} 条事件 evidence_item_ids 含非法 id"
            if isinstance(v, int):
                iv = v
            elif isinstance(v, str) and v.strip().isdigit():
                iv = int(v.strip())
            else:
                return None, f"第 {idx} 条事件 evidence_item_ids 含非法 id：{v!r}"
            if iv not in cand_map:
                return None, (f"第 {idx} 条事件引用了不在输入候选中的证据 id："
                              f"{iv}")
            if iv not in ev_ids:
                ev_ids.append(iv)
        evidence = [cand_map[i] for i in ev_ids]
        ev_dates = sorted({c["date"] for c in evidence})
        if day != ev_dates[0]:
            return None, (f"第 {idx} 条事件 date（{day}）与引用证据的最早日期"
                          f"（{ev_dates[0]}）不一致")

        t_raw = item["title"]
        if not isinstance(t_raw, str):
            return None, f"第 {idx} 条事件 title 应为字符串"
        title = _clean_text(t_raw)
        if not title:
            return None, f"第 {idx} 条事件 title 为空"
        if len(title) > MAX_EVENT_TITLE_CHARS:
            return None, (f"第 {idx} 条事件 title 超过长度上限"
                          f"（{len(title)} > {MAX_EVENT_TITLE_CHARS}）")

        s_raw = item["summary"]
        if not isinstance(s_raw, str):
            return None, f"第 {idx} 条事件 summary 应为字符串"
        summary = _clean_text(s_raw)
        if len(summary) < MIN_EVENT_SUMMARY_CHARS:
            return None, (f"第 {idx} 条事件 summary 过短"
                          f"（至少 {MIN_EVENT_SUMMARY_CHARS} 字）")
        if len(summary) > MAX_EVENT_SUMMARY_CHARS:
            return None, (f"第 {idx} 条事件 summary 超过长度上限"
                          f"（{len(summary)} > {MAX_EVENT_SUMMARY_CHARS}）")

        tkey = (day, _norm_title_key(title))
        if tkey in seen_titles:
            continue
        seen_titles.add(tkey)

        # 主证据：最早日期；同日优先 AI Hot，其次最小 id。
        # source/source_date/url 均由主证据推导（aihot / trendradar，不伪造来源）。
        primary = sorted(
            evidence,
            key=lambda c: (c["date"], 0 if c["source"] == "aihot" else 1,
                           int(c["id"])))[0]
        events.append({
            "entity": entity_key,
            "entity_kind": entity_kind,
            "date": day,
            "event_type": etype,
            "importance": int(imp),
            "title": title,
            "summary": summary,
            "evidence_item_ids": sorted(ev_ids),
            "source": primary["source"],
            "source_date": day,
            "url": safe_url(primary.get("url")),
        })
    return events, None


# ---------------------------------------------------------------------------
# 入库（幂等窗口替换）
# ---------------------------------------------------------------------------
_WINDOW_UPSERT_SQL = (
    "INSERT INTO news_timeline_windows"
    "(entity, window_from, window_to, candidate_hash, candidate_count, "
    " event_count, status, model, prompt_version, error, processed_at) "
    "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
    "ON CONFLICT(entity, window_from, window_to) DO UPDATE SET "
    "candidate_hash=excluded.candidate_hash, "
    "candidate_count=excluded.candidate_count, "
    "event_count=excluded.event_count, status=excluded.status, "
    "model=excluded.model, prompt_version=excluded.prompt_version, "
    "error=excluded.error, processed_at=excluded.processed_at"
)


def _store_batch_result(entity: dict, batch: dict, events: list[dict], *,
                        model: str | None = None) -> dict:
    """事务：替换该实体在该窗口日期内的事件 + 记窗口台账（status=ok）。"""
    entity_key = entity["entity"]
    ts = now_iso()
    with db.connect() as conn:
        ids = sorted({int(i) for e in events for i in e["evidence_item_ids"]})
        if ids:
            marks = ",".join("?" for _ in ids)
            found = {int(r["id"]) for r in conn.execute(
                f"SELECT id FROM news_items WHERE id IN ({marks})", ids).fetchall()}
            missing = [i for i in ids if i not in found]
            if missing:
                raise TimelineError(f"证据条目不存在于 news_items：{missing}")
        removed = conn.execute(
            "DELETE FROM news_timeline_events WHERE entity=? AND date>=? AND date<=?",
            (entity_key, batch["date_from"], batch["date_to"])).rowcount or 0
        for e in events:
            conn.execute(
                "INSERT INTO news_timeline_events"
                "(entity, entity_kind, date, event_type, importance, title, summary, "
                " source, source_date, evidence_item_ids, url, model, prompt_version, "
                " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (entity_key, e.get("entity_kind") or entity.get("category") or "company",
                 e["date"], e["event_type"], int(e["importance"]), e["title"],
                 e["summary"], e["source"], e["source_date"],
                 json.dumps(sorted(int(i) for i in e["evidence_item_ids"])),
                 e.get("url"), model, PROMPT_VERSION, ts, ts))
        conn.execute(
            _WINDOW_UPSERT_SQL,
            (entity_key, batch["date_from"], batch["date_to"],
             batch["candidate_hash"], int(batch.get("count") or 0), len(events),
             "ok", model, PROMPT_VERSION, None, ts))
    return {"inserted": len(events), "removed": int(removed)}


def _mark_window_failed(entity_key: str, batch: dict, *, error: str,
                        model: str | None = None) -> None:
    ts = now_iso()
    with db.connect() as conn:
        conn.execute(
            _WINDOW_UPSERT_SQL,
            (entity_key, batch["date_from"], batch["date_to"],
             batch["candidate_hash"], int(batch.get("count") or 0), 0,
             "failed", model, PROMPT_VERSION, str(error or "")[:500], ts))


def process_batch(entity: dict, batch: dict, *,
                  run_llm=None, model: str | None = None,
                  retries: int = 1, delay: float = 0.0) -> dict:
    """单批：调用模型 → 严格校验 → 事务替换入库；失败只记窗口 failed（不动已有事件）。"""
    runner = run_llm or _default_run_claude
    prompt = build_prompt(entity, batch)
    model_name = model if model is not None else _current_model()
    errors: list[str] = []
    attempts = 0
    max_attempts = max(1, int(retries) + 1)
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        try:
            raw = runner(prompt)
        except Exception as exc:  # noqa: BLE001 - 逐批记录并继续
            errors.append(f"模型调用失败：{type(exc).__name__}: {str(exc)[:200]}")
            if attempt < max_attempts and delay > 0:
                time.sleep(delay)
            continue
        events, problem = parse_llm_output(
            raw, entity=entity, candidates=batch["candidates"],
            date_from=batch["date_from"], date_to=batch["date_to"])
        if problem is None:
            try:
                stored = _store_batch_result(entity, batch, events or [],
                                             model=model_name)
            except Exception as exc:  # noqa: BLE001 - 入库失败记失败窗口
                errors.append(f"入库失败：{type(exc).__name__}: {str(exc)[:200]}")
                if attempt < max_attempts and delay > 0:
                    time.sleep(delay)
                continue
            return {
                "status": "ok", "entity": entity["entity"],
                "date_from": batch["date_from"], "date_to": batch["date_to"],
                "events": stored["inserted"], "removed": stored["removed"],
                "attempts": attempts, "error": None, "model": model_name,
            }
        errors.append(f"校验未通过：{problem}")
        if attempt < max_attempts and delay > 0:
            time.sleep(delay)
    err = "; ".join(errors)[:500]
    try:
        _mark_window_failed(entity["entity"], batch, error=err, model=model_name)
    except Exception:  # noqa: BLE001 - 台账写失败不影响错误返回
        log.warning("news_timeline: 记账失败窗口失败", exc_info=True)
    return {
        "status": "failed", "entity": entity["entity"],
        "date_from": batch["date_from"], "date_to": batch["date_to"],
        "events": 0, "removed": 0, "attempts": attempts, "error": err,
        "model": model_name,
    }


# ---------------------------------------------------------------------------
# 整体构建（dry-run 计划 / apply 抽取）
# ---------------------------------------------------------------------------
def _plan_window_view(batch: dict) -> dict:
    return {
        "from": batch["date_from"],
        "to": batch["date_to"],
        "dates": len(batch.get("dates") or []),
        "candidates": batch["count"],
        "existing_events": batch.get("existing_events", 0),
        "skip": bool(batch.get("skip")),
    }


def format_plan(plan: dict, *, rebuild: bool = False) -> dict:
    """把 run_timeline(dry-run) / plan_timeline 的结果转为 CLI 计划 JSON。"""
    ents = []
    for e in plan.get("entities") or []:
        ents.append({
            "entity": e["entity"],
            "display_name": e.get("display_name"),
            "category": e.get("category"),
            "candidates": e["candidates"],
            "batches": e["batch_count"],
            "planned_calls": e["planned_calls"],
            "skipped_batches": e["skipped_batches"],
            "existing_events": e["existing_events"],
            "windows": [_plan_window_view(b) for b in e["batches"]],
        })
    return {
        "mode": "dry-run",
        "status": "dry-run",
        "from": plan["from"],
        "to": plan["to"],
        "prompt_version": plan.get("prompt_version", PROMPT_VERSION),
        "rebuild": bool(rebuild),
        "totals": plan["totals"],
        "entities": ents,
        "note": ("离线计划：不调用模型、不做预检、不写事件；"
                 "--apply 才会模型预检并逐批调用本地快模型抽取入库。"),
    }


def run_timeline(date_from: str, date_to: str,
                 entity_keys: list[str] | None = None, *,
                 apply: bool = False, rebuild: bool = False,
                 batch_size: int = DEFAULT_BATCH_SIZE,
                 max_window_days: int = DEFAULT_MAX_WINDOW_DAYS,
                 run_llm=None, preflight=None,
                 retries: int = 1, delay: float = 0.0,
                 max_consecutive_failures: int = 3,
                 progress=None, model: str | None = None) -> dict:
    """重大事件时间线构建主入口（dry-run 只读计划；apply 预检后抽取入库）。

    - dry-run：完全离线（不调用 LLM、不做模型预检、不写事件/台账）。
    - apply：先模型预检（失败 exit_code=3 且不写任何事件/台账）；逐实体逐批
      LLM 抽取 → 严格校验 → 事务替换入库；已处理且候选哈希/prompt 版本一致的
      窗口跳过（--rebuild 强制重跑）；失败批记 failed 台账，不破坏已有事件；
      连续失败达上限中止（0=不中止）。``run_llm(prompt)->str`` 可注入测试替身。
    """
    try:
        d_from, d_to = parse_range(date_from, date_to)
        entities = select_entities(entity_keys)
    except ValueError as exc:
        return {
            "mode": "apply" if apply else "dry-run",
            "status": "usage_error",
            "exit_code": 2,
            "error": str(exc),
            "from": date_from, "to": date_to,
            "prompt_version": PROMPT_VERSION,
            "finished_at": now_iso(),
        }
    base = {
        "mode": "apply" if apply else "dry-run",
        "from": d_from, "to": d_to,
        "prompt_version": PROMPT_VERSION,
        "rebuild": bool(rebuild),
    }
    if not apply:
        plan = plan_timeline(d_from, d_to, entity_keys,
                             batch_size=batch_size,
                             max_window_days=max_window_days, rebuild=rebuild)
        return {**base, "status": "dry-run", "exit_code": 0,
                **plan, "finished_at": now_iso()}

    if not _RUN_LOCK.acquire(blocking=False):
        return {**base, "status": "running", "exit_code": 1,
                "error": "时间线构建已在运行", "finished_at": now_iso()}
    try:
        check = (preflight() if preflight is not None
                 else news_brief.model_preflight())
        if not isinstance(check, dict):
            check = {"ok": False, "code": "preflight_error",
                     "message": "模型预检返回异常"}
        empty_counts = {
            "entities": len(entities), "candidates": 0, "batches": 0,
            "skipped_batches": 0, "processed_batches": 0, "failed_batches": 0,
            "events": 0, "removed_events": 0,
        }
        if not check.get("ok"):
            return {**base, "status": "preflight_failed", "exit_code": 3,
                    "error": "模型预检未通过，未写入任何事件（未调用模型）",
                    "preflight": check, "counts": empty_counts,
                    "entities": [], "failed": [], "aborted": False,
                    "finished_at": now_iso()}

        model_name = model if model is not None else _current_model()
        plans = [plan_entity(e, d_from, d_to, batch_size=batch_size,
                             max_window_days=max_window_days, rebuild=rebuild)
                 for e in entities]
        counts = dict(empty_counts)
        counts["candidates"] = sum(p["candidates"] for p in plans)
        counts["batches"] = sum(p["batch_count"] for p in plans)
        entity_rows: list[dict] = []
        failed: list[dict] = []
        aborted = False
        aborted_at: dict | None = None
        consecutive = 0
        entities_by_key = {e["entity"]: e for e in entities}
        stop = False

        def _emit(ev: dict) -> None:
            if progress is not None:
                try:
                    progress(ev)
                except Exception:  # noqa: BLE001 - 进度输出失败不影响构建
                    pass

        for plan in plans:
            entity = entities_by_key[plan["entity"]]
            row = {
                "entity": plan["entity"], "display_name": plan.get("display_name"),
                "candidates": plan["candidates"], "batches": plan["batch_count"],
                "skipped": 0, "processed": 0, "failed": 0, "events": 0,
            }
            entity_rows.append(row)
            for b in plan["batches"]:
                if stop:
                    break
                if b["skip"]:
                    row["skipped"] += 1
                    counts["skipped_batches"] += 1
                    consecutive = 0
                    _emit({"stage": "batch", "status": "skipped",
                           "entity": plan["entity"], "from": b["date_from"],
                           "to": b["date_to"], "candidates": b["count"]})
                    continue
                out = process_batch(entity, b, run_llm=run_llm,
                                    model=model_name, retries=retries,
                                    delay=delay)
                if out["status"] == "ok":
                    row["processed"] += 1
                    row["events"] += out["events"]
                    counts["processed_batches"] += 1
                    counts["events"] += out["events"]
                    counts["removed_events"] += out.get("removed", 0)
                    consecutive = 0
                else:
                    row["failed"] += 1
                    counts["failed_batches"] += 1
                    consecutive += 1
                    failed.append({
                        "entity": plan["entity"], "from": b["date_from"],
                        "to": b["date_to"], "attempts": out.get("attempts"),
                        "error": out.get("error"),
                    })
                _emit({"stage": "batch", "status": out["status"],
                       "entity": plan["entity"], "from": b["date_from"],
                       "to": b["date_to"], "candidates": b["count"],
                       "events": out.get("events", 0),
                       "attempts": out.get("attempts"),
                       "error": out.get("error")})
                if (out["status"] != "ok" and max_consecutive_failures
                        and consecutive >= max_consecutive_failures):
                    aborted = True
                    aborted_at = {"entity": plan["entity"],
                                  "from": b["date_from"], "to": b["date_to"]}
                    stop = True
                if delay > 0:
                    time.sleep(delay)

        succeeded_any = (counts["processed_batches"] + counts["skipped_batches"]) > 0
        if aborted:
            status = "aborted" if not counts["processed_batches"] else "partial"
        elif counts["failed_batches"]:
            status = "partial" if succeeded_any else "failed"
        else:
            status = "succeeded"
        exit_code = 0 if status == "succeeded" else 1
        return {
            **base, "status": status, "exit_code": exit_code,
            "preflight": check, "counts": counts, "entities": entity_rows,
            "failed": failed, "aborted": aborted, "aborted_at": aborted_at,
            "finished_at": now_iso(),
        }
    finally:
        _RUN_LOCK.release()


# ---------------------------------------------------------------------------
# 只读查询（API）
# ---------------------------------------------------------------------------
def latest_data_date() -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(date) AS d FROM news_items "
            "WHERE source IN ('aihot','trendradar')").fetchone()
    return row["d"] if row is not None and row["d"] else None


def parse_range(from_str: str, to_str: str, *,
                max_days: int = MAX_RANGE_DAYS) -> tuple[str, str]:
    a = _valid_date_str(from_str)
    b = _valid_date_str(to_str)
    if a is None or b is None:
        raise ValueError("--from/--to 需为 YYYY-MM-DD")
    if a > b:
        raise ValueError("--from 不能晚于 --to")
    if (date_cls.fromisoformat(b) - date_cls.fromisoformat(a)).days + 1 > max_days:
        raise ValueError(f"日期范围不能超过 {max_days} 天")
    return a, b


def parse_event_types(value) -> list[str] | None:
    """解析事件类型过滤（单值或逗号分隔）；非法 code 抛 ValueError。"""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        parts = [str(v).strip().lower() for v in value]
    else:
        parts = [p.strip().lower() for p in str(value).split(",")]
    parts = [p for p in parts if p]
    if not parts:
        return None
    bad = [p for p in parts if p not in EVENT_TYPE_LABELS]
    if bad:
        raise ValueError(
            "未知事件类型：" + "、".join(bad) + "；可选："
            + ", ".join(EVENT_TYPES))
    out: list[str] = []
    for p in parts:
        if p not in out:
            out.append(p)
    return out


def _event_types_payload() -> list[dict]:
    return [{"code": code, "label": EVENT_TYPE_LABELS[code]} for code in EVENT_TYPES]


def _event_row_payload(row) -> dict:
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    etype = row["event_type"]
    ids_raw = _parse_json_list(row["evidence_item_ids"])
    ids: list[int] = []
    for v in ids_raw:
        try:
            ids.append(int(v))
        except (TypeError, ValueError):
            continue
    display = row["display_name"] if ("display_name" in keys
                                      and row["display_name"]) else row["entity"]
    return {
        "id": int(row["id"]),
        "entity": row["entity"],
        "display_name": display,
        "entity_kind": row["entity_kind"] or "company",
        "date": row["date"],
        "event_type": etype,
        "event_type_label": EVENT_TYPE_LABELS.get(etype, etype),
        "importance": int(row["importance"]),
        "title": row["title"],
        "summary": row["summary"],
        "source": row["source"],
        "source_date": row["source_date"],
        "evidence_item_ids": ids,
        "url": row["url"],
        "model": row["model"],
        "prompt_version": row["prompt_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def events_payload(*, entity: str | None = None,
                   date_from: str | None = None,
                   date_to: str | None = None,
                   event_type=None, min_importance: int = 0,
                   limit: int = 100, offset: int = 0) -> dict:
    """GET /api/news/timeline/events 载荷：按 date 倒序，支持 entity / from / to /
    type / min_importance 过滤；未知实体返回空（unknown_entity=true）。"""
    f = None
    if date_from not in (None, ""):
        f = _valid_date_str(date_from)
        if f is None:
            raise ValueError("from 需为 YYYY-MM-DD")
    t = None
    if date_to not in (None, ""):
        t = _valid_date_str(date_to)
        if t is None:
            raise ValueError("to 需为 YYYY-MM-DD")
    if f and t and f > t:
        raise ValueError("from 不能晚于 to")
    types = parse_event_types(event_type)
    try:
        min_importance = int(min_importance or 0)
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError):
        raise ValueError("min_importance/limit/offset 需为整数") from None
    if min_importance < 0 or min_importance > 5:
        raise ValueError("min_importance 需为 0–5 的整数")
    if limit < 1:
        limit = 1
    if limit > 200:
        limit = 200
    if offset < 0:
        offset = 0

    ent = None
    raw_entity = None
    if entity not in (None, ""):
        raw_entity = str(entity).strip()
        ent = resolve_entity(raw_entity)
        if ent is None:
            return {
                "events": [], "count": 0, "total": 0,
                "limit": limit, "offset": offset,
                "filters": {
                    "entity": raw_entity, "display_name": None,
                    "from": f, "to": t, "type": types or [],
                    "min_importance": min_importance,
                },
                "event_types": _event_types_payload(),
                "unknown_entity": True,
            }
    where: list[str] = []
    args: list = []
    if ent is not None:
        where.append("e.entity=?")
        args.append(ent["entity"])
    if f:
        where.append("e.date>=?")
        args.append(f)
    if t:
        where.append("e.date<=?")
        args.append(t)
    if types:
        where.append("e.event_type IN (" + ",".join("?" for _ in types) + ")")
        args.extend(types)
    if min_importance > 0:
        where.append("e.importance>=?")
        args.append(min_importance)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    with db.connect() as conn:
        total = int(conn.execute(
            "SELECT COUNT(*) AS n FROM news_timeline_events e" + where_sql,
            args).fetchone()["n"])
        rows = conn.execute(
            "SELECT e.*, COALESCE(ent.display_name, e.entity) AS display_name "
            "FROM news_timeline_events e LEFT JOIN news_timeline_entities ent "
            "ON ent.entity = e.entity" + where_sql
            + " ORDER BY e.date DESC, e.importance DESC, e.id DESC "
            "LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
    events = [_event_row_payload(r) for r in rows]
    return {
        "events": events,
        "count": len(events),
        "total": total,
        "limit": limit,
        "offset": offset,
        "filters": {
            "entity": ent["entity"] if ent is not None else None,
            "display_name": ent["display_name"] if ent is not None else None,
            "from": f, "to": t, "type": types or [],
            "min_importance": min_importance,
        },
        "event_types": _event_types_payload(),
        "unknown_entity": False,
    }
