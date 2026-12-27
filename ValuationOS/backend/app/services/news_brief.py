# -*- coding: utf-8 -*-
"""每日情报总结（daily-intel-brief）：本地输入 → 快模型单次归纳 → 本地存储。

输入（只读本地 SQLite，不触网；HTML/URL 在进入 prompt 前清理）：
- 最新 AI Hot 官方 digest：公司相关条目（company_matches / 行业动态 / 模型与产品）
  优先，封顶 60 条；
- 最新 TrendRadar digest：只保留世界/宏观平台（华尔街见闻/财联社热门/澎湃新闻/
  凤凰网/今日头条/百度热搜），按关键词预筛并排除体育/娱乐/明星/普通社会，
  各平台前 5 条、跨平台标题去重、封顶 40 条。
输出（prompt v3；旧 v2 prompt 文本保留在同目录 news_daily_brief.v2.md 便于回退）：
- 模型只输出 JSON：``{"ai_companies":[{title,what,why,source}...],
  "world":[{title,what,why,source}...]}``（AI 3–8 条、世界 3–6 条、合计 ≤12 条；
  输入不足时放宽下限到最少 1 条；总汉字 ≤2400、无链接/无交易词）；
- 代码严格校验后确定性渲染 Markdown：AI 公司动态 / 世界与宏观大事两个编号板块
  （各从 1 连续编号，每条“**标题**｜发生了什么：…｜为什么重要：…（来源：…）”），
  末尾由代码追加“数据口径（自动）”，模型不得自行添加；
- 校验器向后兼容 v2 输出（同 schema、4–6 条在 v3 区间内）；旧总结正文不重写；
- 只允许引用输入，不引入外部事实；禁止买卖/目标价/加仓等交易指令。

运行约束：
- 快模型、单次 ``claude -p``、180s、无工具（``--tools ""``）；
- 失败/校验不通过生成同结构确定性降级版（仅摘录）；已有旧总结时不覆盖
  （升级 fallback→llm 除外）；历史 v1 五段稿原样保留可读；
- 不计入来源健康/覆盖率（独立 ``news_summaries`` 表 + ``news/summary/date.md``）。
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from collections import OrderedDict
from datetime import date as date_cls, datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import db
from ..config import BACKEND_DIR, DATA_DIR, get_settings
from . import ai_providers
from . import news_store as store
from .news_trendradar_api import PLATFORMS as TR_PLATFORMS

log = logging.getLogger("valuationos.news")
TZ = ZoneInfo("Asia/Shanghai")

PROMPT_FILE = BACKEND_DIR / "resources" / "prompts" / "news_daily_brief.md"
PROMPT_V2_FILE = BACKEND_DIR / "resources" / "prompts" / "news_daily_brief.v2.md"
PROMPT_VERSION = "news_daily_brief/v3"

MAX_AIHOT_ITEMS = 60
MAX_TR_ITEMS = 40
MAX_TR_PER_PLATFORM = 5
MAX_TITLE_CHARS = 200
MAX_SUMMARY_CHARS = 500
MAX_INPUT_CHARS = 20000
MAX_OUTPUT_CHARS = 12000
MAX_BRIEF_HANZI = 2400
# prompt v3：分板块动态条数（Q3）；输入不足时下限放宽到 1 条（不凑数/不编造）。
SECTION_MIN_ITEMS = {"ai_companies": 3, "world": 3}
SECTION_MAX_ITEMS = {"ai_companies": 8, "world": 6}
MAX_TOTAL_ITEMS = 12
# 兼容旧常量名（v2 的单一上下限；新代码请用分板块常量）
MIN_ITEMS_PER_SECTION = min(SECTION_MIN_ITEMS.values())
MAX_ITEMS_PER_SECTION = max(SECTION_MAX_ITEMS.values())
LLM_TIMEOUT_S = 180

AI_HEADING = "AI 公司动态（按重要性排序）"
WORLD_HEADING = "世界与宏观大事（按重要性排序）"
REQUIRED_HEADINGS = (AI_HEADING, WORLD_HEADING)
SECTION_KEYS = ("ai_companies", "world")
SECTION_LABELS = {"ai_companies": "AI 公司动态", "world": "世界与宏观大事"}
ITEM_FIELDS = ("title", "what", "why", "source")
FALLBACK_WHY = "降级·仅摘录，未做重要性排序"

# 双源同日硬规则（2026-12-23）：自动总结要求 AI Hot 与 TrendRadar 数据日均等于
# 总结日；TrendRadar newsnow 快照抓取时间须 ≥ 当日 08:00（AI Hot 日报发布/晨间主跑）
# 才算当日数据，避免凌晨快照被当作当日输入。历史官方日报/rawdb 补录不受此限。
SOURCE_LABELS = {"aihot": "AI Hot", "trendradar": "TrendRadar"}
TR_SNAPSHOT_READY_TIME = dtime(8, 0)

# AI Hot：公司相关分区（有 company_matches 的条目最优先）
AIHOT_COMPANY_SECTIONS = ("行业动态", "模型发布/更新", "产品发布/更新")
# TrendRadar：只取世界/宏观平台；混合平台需命中世界/宏观关键词
TR_WORLD_PLATFORMS = ("华尔街见闻", "财联社热门", "澎湃新闻", "凤凰网",
                      "今日头条", "百度热搜")
TR_STRICT_PLATFORMS = frozenset({"澎湃新闻", "凤凰网", "今日头条", "百度热搜"})
TR_PLATFORM_NAMES = tuple(p["name"] for p in TR_PLATFORMS)

FORBIDDEN_TERMS = (
    "买入", "卖出", "加仓", "减仓", "目标价", "抄底", "逃顶",
    "建议买入", "建议卖出", "强烈推荐", "仓位建议",
)

_HTML_TAG_RE = re.compile(r"<[^>]{0,300}>")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_HANZI_RE = re.compile(r"[\u4e00-\u9fff]")

# 体育 / 娱乐明星 / 普通社会（含 12-13 误入“世界与宏观”的体育热搜）
_SPORTS_WORDS = (
    "体育", "足球", "篮球", "排球", "乒乓", "乒协", "羽毛球", "网球", "田径",
    "游泳", "马拉松", "奥运", "亚运", "世界杯", "nba", "cba", "wcba", "中超",
    "英超", "西甲", "德甲", "意甲", "欧冠", "联赛", "球队", "球员", "主帅",
    "国足", "男足", "女足", "男单", "女单", "男双", "女双", "混双", "决赛",
    "半决赛", "夺冠", "冠军", "亚军", "金牌", "银牌", "锦标赛", "公开赛",
    "全运会", "亚锦赛", "运动员", "教练", "围棋", "电竞", "lpl", "kpl",
    "孙颖莎", "王楚钦", "樊振东", "马龙", "郑钦文", "全红婵", "苏炳添",
    "姚明", "武磊", "梅西", "詹姆斯", "库里",
)
_ENTERTAINMENT_WORDS = (
    "娱乐", "明星", "绯闻", "恋情", "婚礼", "结婚", "离婚", "综艺",
    "剧组", "影视", "电影", "电视剧", "票房", "首映", "红毯", "偶像", "女团",
    "男团", "粉丝", "出道", "新歌", "专辑", "演唱会", "演唱", "演员", "歌手",
    "影帝", "影后", "奥斯卡", "金鸡", "白玉兰", "选美", "模特", "走秀",
    "秀场", "造型", "出圈", "同框", "惊艳", "庆生", "生日歌", "网红",
    "短视频", "人设", "直播间", "直播", "主播", "甲亢哥",
    "刘德华", "王鸥", "霍启刚", "郭晶晶", "霍启山", "娜然", "李嘉欣",
    "何超琼", "许晋亨", "李泽楷",
)
_ORDINARY_SOCIAL_WORDS = (
    "网约车", "司机", "乘客", "外卖", "小哥", "阿姨", "大爷", "大妈",
    "老师", "学生", "婴儿", "宝妈", "新娘", "丈母娘", "婆婆", "男子",
    "女子", "市民", "网友", "理发", "菜地", "降温", "冬至", "养生", "误区",
    "习惯", "手机店", "充电宝", "景区", "游客", "宠物", "走失", "刑拘",
    "卖淫", "诈骗", "不实", "谣言", "研究发现", "医院", "医生", "健康",
    "睡眠", "减肥", "孩子", "女孩", "男孩", "夫妻", "妻子", "丈夫",
    "下药", "迷奸", "强奸", "猥亵", "杀害", "命案", "凶杀", "起火",
    "火灾", "烟花厂", "爆炸", "车祸", "交通事故", "直播带货", "打赏",
    "彩礼", "相亲", "订婚",
)
_EXCLUDED_TOPIC_WORDS = (
    _SPORTS_WORDS + _ENTERTAINMENT_WORDS + _ORDINARY_SOCIAL_WORDS)
# 世界/宏观/政策/市场关键词（混合平台候选预筛；小写匹配）
_WORLD_KEYWORDS = (
    # 地缘 / 国际
    "国际", "全球", "地缘", "外交", "制裁", "出口管制", "管制", "关税",
    "贸易", "冲突", "战争", "停火", "峰会", "会晤", "大选", "选举",
    "总统", "总理", "首相", "国会", "议会", "白宫", "欧盟", "北约",
    "联合国", "安理会", "美国", "美方", "中方", "中国", "日本", "韩国",
    "朝鲜", "俄罗斯", "乌克兰", "欧洲", "中东", "以色列", "伊朗",
    "巴勒斯坦", "加沙", "古巴", "委内瑞拉", "泰国", "印度", "英国",
    "法国", "德国", "加拿大", "澳大利亚", "塞尔维亚", "特朗普", "拜登",
    "泽连斯基", "普京", "马克龙", "外交部", "国防部", "军方", "反制",
    "签证", "导弹", "军事",
    # 宏观 / 政策 / 市场
    "宏观", "经济", "财政", "货币", "政策", "监管", "法案", "预算", "债务",
    "美联储", "央行", "利率", "降息", "加息", "通胀", "cpi", "ppi", "gdp",
    "pmi", "汇率", "油价", "原油", "黄金", "股市", "美股", "港股", "a股",
    "市场", "证监会", "国务院", "发改委", "财政部", "商务部", "工信部",
    "统计", "投资", "融资", "外资", "ipo", "并购", "上市", "财报", "营收",
    "楼市", "房地产", "房价", "社保", "养老金", "个税", "减税", "就业",
    "出口", "进口", "产能", "制造业", "消费", "科技", "人工智能", "大模型",
    "模型", "算力", "芯片", "半导体", "能源", "气候", "厄尔尼诺", "openai",
    "anthropic", "nvidia", "英伟达", "gpt", "claude",
)

_LOCK = threading.Lock()


class BriefError(Exception):
    pass


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def summary_dir() -> Path:
    return store.NEWS_DIR / "summary"


def is_running() -> bool:
    return _LOCK.locked()


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------
def _parse_json(raw, default):
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default


def _row_payload(row) -> dict:
    d = dict(row)
    d["meta"] = _parse_json(d.pop("meta_json", None), {})
    d["input"] = _parse_json(d.pop("input_json", None), {})
    return d


def get_summary(day: str) -> dict | None:
    try:
        datetime.fromisoformat(str(day))
    except ValueError:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM news_summaries WHERE date=?", (day,)).fetchone()
    return _row_payload(row) if row else None


def latest_summary() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM news_summaries ORDER BY date DESC LIMIT 1").fetchone()
    return _row_payload(row) if row else None


def _upsert_summary(record: dict) -> None:
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT date FROM news_summaries WHERE date=?",
            (record["date"],)).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO news_summaries"
                "(date,status,mode,model,trigger,generated_at,updated_at,error,"
                "body_md,meta_json,input_json) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (record["date"], record["status"], record["mode"],
                 record.get("model"), record.get("trigger"),
                 record["generated_at"], record["updated_at"],
                 record.get("error"), record["body_md"],
                 json.dumps(record.get("meta") or {}, ensure_ascii=False),
                 json.dumps(record.get("input") or {}, ensure_ascii=False)),
            )
        else:
            conn.execute(
                "UPDATE news_summaries SET status=?, mode=?, model=?, trigger=?, "
                "generated_at=?, updated_at=?, error=?, body_md=?, meta_json=?, "
                "input_json=? WHERE date=?",
                (record["status"], record["mode"], record.get("model"),
                 record.get("trigger"), record["generated_at"],
                 record["updated_at"], record.get("error"), record["body_md"],
                 json.dumps(record.get("meta") or {}, ensure_ascii=False),
                 json.dumps(record.get("input") or {}, ensure_ascii=False),
                 record["date"]),
            )


def _write_markdown(day: str, body: str) -> Path:
    dest = summary_dir()
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{day}.md"
    fd, tmp = tempfile.mkstemp(prefix=".brief-", suffix=".md", dir=str(dest))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(body)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass
    return path


def _update_state(**fields) -> dict:
    prev = store.load_state().get("news_summary")
    prev = prev if isinstance(prev, dict) else {}
    value = {**prev, **fields}
    store.update_state("news_summary", value)
    return value


# ---------------------------------------------------------------------------
# 运行台账（news_summary_runs，PM5）：每次尝试一条；不存密钥/堆栈/敏感路径
# ---------------------------------------------------------------------------
_RUN_ERROR_MAX = 300
_LOCAL_PATH_RE = re.compile(
    r"([A-Za-z]:\\[^\s'\"，。；;]+|/(?:Users|home|root|tmp|var|opt)/[^\s'\"，。；;]+)")


def _sanitize_run_text(text, limit: int = _RUN_ERROR_MAX) -> str | None:
    """运行台账/状态里的错误摘要：脱敏密钥、去本地路径、截断、单行。"""
    if not text:
        return None
    s = str(text)
    try:
        s = ai_providers.redact_secrets(s)
    except Exception:  # noqa: BLE001 - 脱敏失败不阻塞
        pass
    for marker in (str(BACKEND_DIR), str(DATA_DIR)):
        if marker:
            s = s.replace(marker, "<data>")
    s = _LOCAL_PATH_RE.sub("<path>", s)
    s = " ".join(s.split())
    return s[:limit]


def _compact_preflight(check) -> dict | None:
    if not isinstance(check, dict):
        return None
    out = {k: check.get(k) for k in (
        "ok", "code", "message", "provider_id", "provider_name", "model")}
    if out.get("message"):
        out["message"] = _sanitize_run_text(out["message"])
    return out


def _start_summary_run(trigger: str, day: str | None, *,
                       now: datetime | None = None) -> str | None:
    run_id = uuid.uuid4().hex
    started = (now or datetime.now(TZ)).isoformat(timespec="seconds")
    try:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO news_summary_runs"
                "(id,date,trigger,status,started_at,prompt_version) "
                "VALUES(?,?,?,?,?,?)",
                (run_id, day, trigger, "running", started, PROMPT_VERSION))
        return run_id
    except Exception:  # noqa: BLE001 - 台账写入失败不影响生成
        log.warning("写入总结运行台账失败", exc_info=True)
        return None


def _set_summary_run_date(run_id: str | None, day: str | None) -> None:
    """生成开始后尽早补目标日，便于“生成中”按今日查到 running 台账。"""
    if not run_id or not day:
        return
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE news_summary_runs SET date=? WHERE id=?",
                (day, run_id))
    except Exception:  # noqa: BLE001
        pass


def _finish_summary_run(run_id: str | None, *, status: str,
                        date: str | None = None, mode: str | None = None,
                        reason: str | None = None,
                        error_code: str | None = None,
                        error: str | None = None,
                        data_dates: dict | None = None,
                        readiness: str | None = None,
                        model: str | None = None,
                        preflight: dict | None = None,
                        started_dt: datetime | None = None,
                        now: datetime | None = None) -> None:
    if not run_id:
        return
    finished = now or datetime.now(TZ)
    duration_ms = None
    if started_dt is not None:
        try:
            duration_ms = max(0, int(
                (finished - started_dt).total_seconds() * 1000))
        except Exception:  # noqa: BLE001
            duration_ms = None
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE news_summary_runs SET date=COALESCE(?,date), "
                "status=?, mode=?, reason=?, error_code=?, error=?, "
                "data_dates_json=?, readiness=?, finished_at=?, "
                "duration_ms=?, model=?, preflight_json=? WHERE id=?",
                (date, status, mode, reason, error_code,
                 _sanitize_run_text(error),
                 json.dumps(data_dates or {}, ensure_ascii=False)
                 if data_dates is not None else None,
                 readiness, finished.isoformat(timespec="seconds"),
                 duration_ms, model,
                 json.dumps(_compact_preflight(preflight), ensure_ascii=False)
                 if preflight is not None else None,
                 run_id),
            )
    except Exception:  # noqa: BLE001
        log.warning("更新总结运行台账失败", exc_info=True)


def _run_payload(row) -> dict:
    d = dict(row)
    d["data_dates"] = _parse_json(d.pop("data_dates_json", None), None)
    d["preflight"] = _parse_json(d.pop("preflight_json", None), None)
    if isinstance(d.get("preflight"), dict) and d["preflight"].get("message"):
        d["preflight"]["message"] = _sanitize_run_text(
            d["preflight"]["message"])
    d["error"] = _sanitize_run_text(d.get("error"))
    return d


def list_summary_runs(limit: int = 20) -> list[dict]:
    """总结运行台账（只读）：最新在前。表缺失/DB 异常返回空列表。"""
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM news_summary_runs "
                "ORDER BY started_at DESC, rowid DESC LIMIT ?",
                (int(limit),)).fetchall()
    except Exception:  # noqa: BLE001 - 只读查询不抛错
        return []
    return [_run_payload(r) for r in rows]


def last_summary_run(day: str | None = None) -> dict | None:
    """最近一次总结尝试（可限定目标日）；无则 None。"""
    try:
        with db.connect() as conn:
            if day:
                row = conn.execute(
                    "SELECT * FROM news_summary_runs WHERE date=? "
                    "ORDER BY started_at DESC, rowid DESC LIMIT 1",
                    (day,)).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM news_summary_runs "
                    "ORDER BY started_at DESC, rowid DESC LIMIT 1").fetchone()
    except Exception:  # noqa: BLE001
        return None
    return _run_payload(row) if row else None


def mark_interrupted_summary_runs(
        error: str = "后端重启：总结生成中断") -> int:
    """后端重启时把遗留 running 台账行标记 failed（幂等）。"""
    try:
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE news_summary_runs SET status='failed', "
                "reason='interrupted', error=COALESCE(error, ?), "
                "finished_at=? WHERE status='running'",
                (_sanitize_run_text(error), now_iso()))
            return cur.rowcount or 0
    except Exception:  # noqa: BLE001
        return 0


def list_summaries(limit: int = 30) -> list[dict]:
    """历史总结轻量列表（按日期倒序，不含正文）；只读。"""
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT date,status,mode,model,trigger,generated_at,"
                "updated_at,error,meta_json FROM news_summaries "
                "ORDER BY date DESC LIMIT ?", (int(limit),)).fetchall()
    except Exception:  # noqa: BLE001
        return []
    out: list[dict] = []
    for row in rows:
        d = dict(row)
        meta = _parse_json(d.pop("meta_json", None), {})
        d["prompt_version"] = (meta.get("prompt_version")
                               if isinstance(meta, dict) else None)
        d["error"] = _sanitize_run_text(d.get("error"), 200)
        out.append(d)
    return out


def history_payload(limit: int = 30) -> dict:
    items = list_summaries(limit)
    try:
        with db.connect() as conn:
            total = int(conn.execute(
                "SELECT COUNT(*) FROM news_summaries").fetchone()[0])
    except Exception:  # noqa: BLE001 - 只读统计失败不阻塞列表
        total = len(items)
    return {
        "available": bool(items),
        "count": len(items),
        "total": total,
        "items": items,
        "note": ("历史总结只读，不触发生成；历史日期由批量补生成工具按双源同日"
                 "补齐（单源日与缺口日不生成总结）。"),
    }


# ---------------------------------------------------------------------------
# 输入
# ---------------------------------------------------------------------------
def _latest_digest_row(source: str, day: str | None = None):
    sql = "SELECT * FROM news_digests WHERE source=?"
    args: list = [source]
    if day:
        sql += " AND date<=?"
        args.append(day)
    sql += " ORDER BY date DESC LIMIT 1"
    with db.connect() as conn:
        return conn.execute(sql, args).fetchone()


def _digest_items(source: str, day: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM news_items WHERE source=? AND date=? "
            "ORDER BY (rank IS NULL), rank, ord", (source, day)).fetchall()
    return [dict(r) for r in rows]


def _clean_text(text) -> str:
    """清理输入/输出文本：去 HTML 标签、去 http(s) URL、解实体、合并空白。"""
    s = str(text or "")
    s = _HTML_TAG_RE.sub(" ", s)
    s = _URL_RE.sub(" ", s)
    s = html.unescape(s)
    return " ".join(s.split())


def _clip(text, limit: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _hanzi_count(text: str) -> int:
    return len(_HANZI_RE.findall(text or ""))


def _has_excluded_topic(text) -> bool:
    """体育/娱乐/明星/普通社会等非世界宏观题材。"""
    hay = str(text or "").lower()
    return any(word in hay for word in _EXCLUDED_TOPIC_WORDS)


def _has_world_keyword(text) -> bool:
    hay = str(text or "").lower()
    return any(word in hay for word in _WORLD_KEYWORDS)


def _is_world_candidate(item: dict, platform: str | None = None) -> bool:
    """TrendRadar 条目是否可进入“世界与宏观”候选：平台白名单 + 排除 + 关键词。"""
    plat = (platform if platform is not None
            else (item.get("platform") or item.get("section") or "")).strip()
    text = f"{item.get('title') or ''} {item.get('summary') or ''}"
    if _has_excluded_topic(text):
        return False
    if plat and plat not in TR_WORLD_PLATFORMS:
        return False
    if plat in TR_STRICT_PLATFORMS and not _has_world_keyword(text):
        return False
    return True


def _norm_title(title) -> str:
    return re.sub(r"\s+", "", str(title or "")).lower()


def _company_matches(item: dict) -> list:
    raw = item.get("company_matches")
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
        return value if isinstance(value, list) else []
    return []


def _aihot_priority(item: dict) -> int:
    """AI Hot 优先级：0=已匹配公司，1=公司/模型/产品/行业分区，2=其他。"""
    if _company_matches(item):
        return 0
    section = str(item.get("section") or "")
    if section in AIHOT_COMPANY_SECTIONS or any(
            key in section for key in ("行业", "模型", "产品")):
        return 1
    return 2


def _select_aihot(items: list[dict]) -> list[dict]:
    """只取 AI 公司相关条目（company_matches / 行业动态 / 模型 / 产品），
    公司匹配优先（稳定排序），清理 URL/HTML，封顶 60 条。"""
    indexed = [(idx, item) for idx, item in enumerate(items)
               if _aihot_priority(item) <= 1]
    indexed.sort(key=lambda pair: (_aihot_priority(pair[1]), pair[0]))
    out: list[dict] = []
    for _idx, item in indexed:
        title = _clip(_clean_text(item.get("title")), MAX_TITLE_CHARS)
        if not title:
            continue
        out.append({
            **item,
            "title": title,
            "summary": _clip(_clean_text(item.get("summary")),
                             MAX_SUMMARY_CHARS),
            "section": _clip(_clean_text(item.get("section")), 80),
        })
        if len(out) >= MAX_AIHOT_ITEMS:
            break
    return out


def _select_trendradar(items: list[dict]) -> tuple[list[dict], list[str]]:
    """TrendRadar 世界/宏观预筛：平台白名单 + 排除体育娱乐 + 关键词，各平台前 5。

    返回 (选中的世界候选条目, 原始快照出现的全部平台名)。
    平台名列用于“快照缺平台”缺口判定（仍按 11 个官方平台核对）。
    """
    buckets: "OrderedDict[str, list[dict]]" = OrderedDict()
    seen: set[str] = set()
    platforms_present: list[str] = []
    for item in items:
        platform = _clean_text(
            item.get("platform") or item.get("section")) or "未分平台"
        if platform not in platforms_present:
            platforms_present.append(platform)
        if not _is_world_candidate(item, platform):
            continue
        bucket = buckets.setdefault(platform, [])
        if len(bucket) >= MAX_TR_PER_PLATFORM:
            continue
        title = _clip(_clean_text(item.get("title")), MAX_TITLE_CHARS)
        key = _norm_title(title)
        if not key or key in seen:
            continue
        seen.add(key)
        bucket.append({
            **item,
            "title": title,
            "summary": _clip(_clean_text(item.get("summary")),
                             MAX_SUMMARY_CHARS),
            "platform": platform,
        })
    out: list[dict] = []
    for entries in buckets.values():
        out.extend(entries)
        if len(out) >= MAX_TR_ITEMS:
            out = out[:MAX_TR_ITEMS]
            break
    return out, platforms_present


def _md(day) -> str:
    """日期展示为 M-D（缺省显示“缺失”）；口径不伪造 24 小时精度。"""
    s = str(day or "")
    return s[5:] if len(s) >= 10 else (s or "缺失")


def require_same_day_enabled() -> bool:
    """双源同日硬规则开关（config.news_summary_require_same_day，默认 True）。"""
    try:
        return bool(getattr(get_settings(), "news_summary_require_same_day", True))
    except Exception:  # noqa: BLE001 - 配置读取失败时保持硬规则
        return True


def _parse_dt_value(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def _row_value(row, key):
    if row is None:
        return None
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return None


def trendradar_snapshot_is_same_day(row) -> bool:
    """TrendRadar 快照是否算“当日”：newsnow_snapshot 抓取时间须 ≥ 当日 08:00。

    历史官方日报 / rawdb 补录（非 newsnow_snapshot）不受此限；无 fetched_at 的
    快照不计为当日，避免凌晨抓取的跨日快照被当作当日数据。
    """
    if row is None:
        return False
    if (_row_value(row, "upstream_status") or "") != "newsnow_snapshot":
        return True
    fetched = _parse_dt_value(_row_value(row, "fetched_at"))
    day = str(_row_value(row, "date") or "")
    if fetched is None or not day:
        return False
    try:
        day_ready = datetime.combine(
            date_cls.fromisoformat(day[:10]), TR_SNAPSHOT_READY_TIME, tzinfo=TZ)
    except ValueError:
        return False
    return fetched >= day_ready


def _digest_usable(source: str, day: str) -> bool:
    """某源在指定日期是否有可用 digest（解析成功/部分成功且条目数 > 0；
    TrendRadar newsnow 快照还需抓取时间 ≥ 当日 08:00 才算当日）。"""
    meta = store.digest_meta(source, day)
    if not meta:
        return False
    if (meta.get("parse_status") or "") not in ("ok", "partial"):
        return False
    if int(meta.get("item_count") or 0) <= 0:
        return False
    if source == "trendradar" and not trendradar_snapshot_is_same_day(meta):
        return False
    return True


def data_readiness(day: str | None = None,
                   now: datetime | None = None) -> dict:
    """数据就绪判定（供 08:30 同步重试、看门狗与状态接口复用）。

    - ready：AI Hot 与 TrendRadar 目标日（默认北京今天）均有可用条目
      （TrendRadar newsnow 快照须抓取时间 ≥ 当日 08:00 才算当日）；
    - partial：仅一源目标日可用；
    - none：双源均非目标日（含缺失）。
    """
    now = now or datetime.now(TZ)
    target = day or now.date().isoformat()
    aihot_ok = _digest_usable("aihot", target)
    tr_ok = _digest_usable("trendradar", target)
    if aihot_ok and tr_ok:
        status = "ready"
    elif aihot_ok or tr_ok:
        status = "partial"
    else:
        status = "none"
    return {"date": target, "aihot": aihot_ok, "trendradar": tr_ok,
            "ready": status == "ready", "status": status}


def load_inputs(day: str | None = None, now: datetime | None = None) -> dict:
    """读取最新本地两源输入并做条数/字数封顶；不触网。

    - 给定 ``day``（自动任务传北京今天，或手动指定日期）：目标日=``day``，
      两源各取 ``<= day`` 的最新 digest，并记录数据日期/缺口/就绪状态；
    - ``day=None``（手动未指定日期，兼容旧行为）：目标日=两源最新数据日或今天。
    就绪：ready=双源均为目标日且有可用条目；partial=仅一源；none=双源均非目标日。
    TrendRadar newsnow 快照须抓取时间 ≥ 当日 08:00 才算当日；``missing_sources``/
    ``missing_detail`` 列出缺失源与最新数据日（供等待/错过状态说明）。"""
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    aihot_row = _latest_digest_row("aihot", day)
    tr_row = _latest_digest_row("trendradar", day)
    aihot_day = aihot_row["date"] if aihot_row else None
    tr_day = tr_row["date"] if tr_row else None
    target = day or max([d for d in (aihot_day, tr_day) if d] or [today])

    gaps: list[str] = []
    aihot_items: list[dict] = []
    tr_items: list[dict] = []
    tr_platforms: list[str] = []
    tr_missing: list[str] = []
    tr_snapshot_pre_morning = False

    if aihot_row:
        raw_items = _digest_items("aihot", aihot_day)
        aihot_items = _select_aihot(raw_items)
        if not aihot_items:
            gaps.append("AI Hot 当日 digest 无条目" if not raw_items
                        else "AI Hot 当日 digest 无公司相关条目")
        if aihot_day != target:
            gaps.append(f"AI Hot 数据日为 {aihot_day}（总结日 {target}）")
    else:
        gaps.append("AI Hot 本地无数据")

    if tr_row:
        raw_items = _digest_items("trendradar", tr_day)
        tr_items, tr_platforms = _select_trendradar(raw_items)
        if not tr_items:
            gaps.append("TrendRadar 当日 digest 无条目" if not raw_items
                        else "TrendRadar 当日无世界/宏观候选条目")
        if tr_day != target:
            gaps.append(f"TrendRadar 数据日为 {tr_day}（总结日 {target}）")
        elif not trendradar_snapshot_is_same_day(tr_row):
            tr_snapshot_pre_morning = True
            gaps.append(
                f"TrendRadar 当日快照抓取于 {tr_row['fetched_at'] or '未知'}"
                f"（早于 {TR_SNAPSHOT_READY_TIME.strftime('%H:%M')} 主跑），"
                "不计为当日数据")
        expected = [p["name"] for p in TR_PLATFORMS]
        tr_missing = [name for name in expected if name not in tr_platforms]
        if tr_missing and (tr_row["upstream_status"] or "") == "newsnow_snapshot":
            gaps.append("TrendRadar 快照缺平台：" + "、".join(tr_missing))
    else:
        gaps.append("TrendRadar 本地无数据")

    aihot_usable = bool(aihot_row and aihot_day == target and aihot_items)
    tr_usable = bool(tr_row and tr_day == target and tr_items
                     and trendradar_snapshot_is_same_day(tr_row))
    if aihot_usable and tr_usable:
        readiness = "ready"
    elif aihot_usable or tr_usable:
        readiness = "partial"
    else:
        readiness = "none"

    missing_sources = [key for key, ok in
                       (("aihot", aihot_usable), ("trendradar", tr_usable))
                       if not ok]
    missing_detail_parts: list[str] = []
    if not aihot_usable:
        if not aihot_row:
            missing_detail_parts.append("AI Hot 本地无数据")
        elif aihot_day != target:
            missing_detail_parts.append(f"AI Hot 最新数据日 {aihot_day}")
        else:
            missing_detail_parts.append("AI Hot 当日无可用条目")
    if not tr_usable:
        if not tr_row:
            missing_detail_parts.append("TrendRadar 本地无数据")
        elif tr_day != target:
            missing_detail_parts.append(f"TrendRadar 最新数据日 {tr_day}")
        elif tr_snapshot_pre_morning:
            missing_detail_parts.append(
                f"TrendRadar 当日快照抓取于 {tr_row['fetched_at'] or '未知'}，"
                f"早于 {TR_SNAPSHOT_READY_TIME.strftime('%H:%M')} 主跑")
        else:
            missing_detail_parts.append("TrendRadar 当日无可用条目")
    missing_detail = "；".join(missing_detail_parts)

    available = bool(aihot_items or tr_items)
    data_dates = {"aihot": aihot_day, "trendradar": tr_day}
    time_window = (f"过去一日：AI Hot 日报 {_md(aihot_day)} + "
                   f"TrendRadar {_md(tr_day)} 快照")
    return {
        "date": target,
        "available": available,
        "generated_for": today,
        "generated_at": now.isoformat(timespec="seconds"),
        "readiness": readiness,
        "data_dates": data_dates,
        "missing_sources": missing_sources,
        "missing_detail": missing_detail,
        "time_window": time_window,
        "sources": {
            "aihot": {
                "date": aihot_day,
                "item_count": len(aihot_items),
                "digest_item_count": int(aihot_row["item_count"] or 0)
                if aihot_row else 0,
                "upstream_status": aihot_row["upstream_status"]
                if aihot_row else None,
                "parse_status": aihot_row["parse_status"]
                if aihot_row else None,
                "fetched_at": aihot_row["fetched_at"]
                if aihot_row else None,
                "is_adapter": bool(aihot_row["is_adapter"]) if aihot_row else False,
                "is_target_day": aihot_day == target,
                "attribution": "AI Hot 官方（https://aihot.news）",
            },
            "trendradar": {
                "date": tr_day,
                "item_count": len(tr_items),
                "digest_item_count": int(tr_row["item_count"] or 0)
                if tr_row else 0,
                "upstream_status": tr_row["upstream_status"]
                if tr_row else None,
                "parse_status": tr_row["parse_status"]
                if tr_row else None,
                "fetched_at": tr_row["fetched_at"]
                if tr_row else None,
                "mode": ("newsnow_snapshot"
                         if tr_row and tr_row["upstream_status"] == "newsnow_snapshot"
                         else "historical_digest") if tr_row else None,
                "platforms_present": tr_platforms,
                "platforms_missing": tr_missing,
                "item_platforms": list(OrderedDict.fromkeys(
                    it["platform"] for it in tr_items if it.get("platform"))),
                "is_target_day": tr_day == target,
                "attribution": ("TrendRadar 官网 + newsnow 公开实例"
                                "（https://newsnow.busiyi.world）"),
            },
        },
        "gaps": gaps,
        "aihot_items": aihot_items,
        "trendradar_items": tr_items,
    }


def inputs_available(now: datetime | None = None) -> dict:
    """轻量判定（调度用）：北京今天的数据就绪与可用输入（区分 ready/partial/none）。"""
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    try:
        inputs = load_inputs(today, now)
    except Exception:
        log.warning("情报总结输入读取失败", exc_info=True)
        return {"available": False, "date": None, "target": today,
                "readiness": None, "reason": "input_error"}
    aihot_day = inputs["sources"]["aihot"]["date"]
    tr_day = inputs["sources"]["trendradar"]["date"]
    dates = [d for d in (aihot_day, tr_day) if d]
    available = bool(inputs.get("available"))
    return {
        "available": available,
        "date": max(dates) if dates else today,
        "target": today,
        "readiness": inputs.get("readiness") or "none",
        "data_dates": {"aihot": aihot_day, "trendradar": tr_day},
        "missing_sources": inputs.get("missing_sources") or [],
        "missing_detail": inputs.get("missing_detail") or "",
        "reason": None if available else "no_inputs",
    }


def _inputs_text(inputs: dict) -> str:
    parts: list[str] = []
    parts.append(
        f"【AI Hot 官方日报（AI 公司动态来源，公司相关优先） · "
        f"{inputs['sources']['aihot']['date'] or '缺失'}】")
    used = len(parts[-1])
    for idx, item in enumerate(inputs["aihot_items"], 1):
        title = _clip(_clean_text(item.get("title")), MAX_TITLE_CHARS)
        summary = _clip(_clean_text(item.get("summary")), MAX_SUMMARY_CHARS)
        section = _clip(_clean_text(item.get("section")), 80)
        line = f"{idx}. [{section}] {title}" + (f"：{summary}" if summary else "")
        if used + len(line) > MAX_INPUT_CHARS:
            parts.append("（后略：输入字数封顶）")
            break
        parts.append(line)
        used += len(line)
    parts.append("")
    parts.append(
        f"【TrendRadar 世界/宏观候选 · "
        f"{inputs['sources']['trendradar']['date'] or '缺失'}"
        f"（平台预筛；已排除体育/娱乐/明星/普通社会；各平台前 "
        f"{MAX_TR_PER_PLATFORM}，跨平台去重）】")
    tr_src = inputs["sources"]["trendradar"]
    platforms = tr_src.get("item_platforms") or tr_src["platforms_present"]
    for platform in platforms:
        lines = [
            f"- {_clip(_clean_text(it.get('title')), MAX_TITLE_CHARS)}"
            for it in inputs["trendradar_items"]
            if (it.get("platform") or it.get("section")) == platform
        ]
        if not lines:
            continue
        block = f"### {platform}\n" + "\n".join(lines)
        if used + len(block) > MAX_INPUT_CHARS:
            parts.append("（后略：输入字数封顶）")
            break
        parts.append(block)
        used += len(block)
    if inputs["gaps"]:
        parts.append("")
        parts.append("【已知缺口】" + "；".join(inputs["gaps"]))
    return "\n".join(parts).strip()


_URL_IN_PARENS_RE = re.compile(r"（https?://[^）]+）")


def _without_urls(text: str) -> str:
    """数据口径正文不出现 http(s) 链接（归属仍保留在 API meta 中）。"""
    return _URL_IN_PARENS_RE.sub("", text)


def _data_section(inputs: dict, mode: str, model: str | None,
                  error: str | None = None,
                  notice: str | None = None) -> str:
    src = inputs["sources"]
    aihot = src["aihot"]
    tr = src["trendradar"]
    window = inputs.get("time_window") or (
        f"过去一日：AI Hot 日报 {_md(aihot.get('date'))} + "
        f"TrendRadar {_md(tr.get('date'))} 快照")
    tr_used_platforms = tr.get("item_platforms") or []
    lines = [
        "## 数据口径（自动）",
        f"- 总结日期：{inputs['date']}（北京时间；就绪：{inputs.get('readiness') or '未知'}；"
        f"模式：{'模型归纳' if mode == 'llm' else '确定性降级·仅摘录'}）",
        f"- 统计窗口：{window}（按数据日期表述；上游无发布时间，不伪造 24 小时精度）",
        f"- AI Hot 官方：{aihot['date'] or '缺失'} · 选用 {aihot['item_count']} 条"
        f"（公司相关优先；digest {aihot['digest_item_count']} 条）"
        f" · 抓取 {aihot.get('fetched_at') or '未知'}",
        f"- TrendRadar：{tr['date'] or '缺失'} · 选用 {tr['item_count']} 条"
        f"（世界/宏观候选，来自 {len(tr_used_platforms)} 个平台，各平台前 "
        f"{MAX_TR_PER_PLATFORM} 去重；快照 {len(tr['platforms_present'])} 个平台）"
        f" · 口径 {tr['mode'] or '无'}"
        f" · 抓取 {tr.get('fetched_at') or '未知'}",
        f"- 生成时间：{inputs.get('generated_at') or '未知'}",
        f"- 来源与归属：{_without_urls(aihot['attribution'])}；"
        f"{_without_urls(tr['attribution'])}",
        f"- 缺口：{'；'.join(inputs['gaps']) if inputs['gaps'] else '无'}",
        f"- 生成方式：{mode or 'unknown'}" + (f" · 模型 {model}" if model else "")
        + f" · {PROMPT_VERSION}",
        "- 说明：本总结仅基于上述本地输入，未引入外部事实；不构成投资建议。",
    ]
    if notice:
        lines.append(f"- 提示：{_clip(_safe_reason(notice), 240)}")
    if error:
        lines.append(f"- 降级原因：{_clip(_safe_reason(error), 200)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 模型与降级
# ---------------------------------------------------------------------------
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
    except Exception:
        return ""


def _forbidden_hits(text: str) -> list[str]:
    return [term for term in FORBIDDEN_TERMS if term in (text or "")]


def _safe_reason(text: str | None) -> str:
    """降级原因里也不得出现交易指令词原文（避免污染总结正文）。"""
    s = str(text or "")
    for term in FORBIDDEN_TERMS:
        s = s.replace(term, "〔略〕")
    return s


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.IGNORECASE)


def _time_window(inputs: dict) -> str:
    if inputs.get("time_window"):
        return inputs["time_window"]
    src = inputs.get("sources") or {}
    return (f"过去一日：AI Hot 日报 {_md((src.get('aihot') or {}).get('date'))}"
            f" + TrendRadar {_md((src.get('trendradar') or {}).get('date'))} 快照")


def _uncovered_entry(key: str) -> dict:
    if key == "ai_companies":
        return {"title": "输入未覆盖", "what": "本地输入未覆盖 AI 公司动态",
                "why": "AI Hot 当日无公司相关条目", "source": "AI Hot"}
    return {"title": "输入未覆盖", "what": "本地输入未覆盖世界与宏观大事",
            "why": "TrendRadar 当日无可用的世界/宏观候选条目",
            "source": "TrendRadar"}


def _render_item_line(idx: int, entry: dict) -> str:
    return (f"{idx}. **{_clean_text(entry.get('title'))}**｜发生了什么："
            f"{_clean_text(entry.get('what'))}｜为什么重要："
            f"{_clean_text(entry.get('why'))}"
            f"（来源：{_clean_text(entry.get('source'))}）")


def _render_section_lines(key: str, entries: list[dict]) -> list[str]:
    if not entries:
        entries = [_uncovered_entry(key)]
    return [_render_item_line(i, e) for i, e in enumerate(entries, 1)]


def _render_brief(inputs: dict, ai_entries: list[dict],
                  world_entries: list[dict],
                  quote_lines: list[str] | None = None) -> str:
    """确定性渲染：标题 + 过去一日口径 + 两个各自从 1 连续编号的板块。"""
    day = inputs.get("date") or ""
    lines = [f"# 每日情报总结 · {day}（北京时间）", "",
             f"> {_time_window(inputs)}"]
    for note in quote_lines or []:
        lines.append(f"> {note}")
    lines += ["", f"## {AI_HEADING}"]
    lines += _render_section_lines("ai_companies", ai_entries)
    lines += ["", f"## {WORLD_HEADING}"]
    lines += _render_section_lines("world", world_entries)
    return "\n".join(lines)


def _extract_json_text(text: str) -> str:
    """容忍 ```json 围栏 / 前后空白 / 少量前后缀文字，取出 JSON 主体。"""
    body = (text or "").strip()
    if not body:
        return ""
    fenced = _FENCE_RE.search(body)
    if fenced:
        body = fenced.group(1).strip()
    if not body.startswith("{"):
        start = body.find("{")
        end = body.rfind("}")
        if start != -1 and end > start:
            body = body[start:end + 1]
    return body


def _norm_source(source) -> str:
    return re.sub(r"\s*·\s*", "·", " ".join(str(source or "").split()))


def _source_valid(key: str, source: str) -> bool:
    """AI 板块只允许 `AI Hot`；世界板块只允许 `TrendRadar` 或 `TrendRadar·平台`。"""
    s = _norm_source(source)
    if key == "ai_companies":
        return s == "AI Hot"
    if s == "TrendRadar":
        return True
    if not s.startswith("TrendRadar·"):
        return False
    return s.split("·", 1)[1] in TR_WORLD_PLATFORMS


def _is_uncovered_item(item) -> bool:
    if not isinstance(item, dict):
        return False
    text = " ".join(_clean_text(item.get(f)) for f in ("title", "what", "why"))
    return "输入未覆盖" in text


def _section_available(inputs: dict | None, key: str) -> int | None:
    """该板块的输入候选条数；inputs 未提供时返回 None（按正常下限校验）。"""
    if not inputs:
        return None
    field = "aihot_items" if key == "ai_companies" else "trendradar_items"
    items = inputs.get(field) or []
    try:
        return len(items)
    except TypeError:
        return None


def _parse_llm_output(text: str, inputs: dict | None = None,
                      ) -> tuple[dict | None, str | None]:
    """解析并严格校验 v3 JSON 输出；返回 (data, None) 或 (None, 失败原因)。

    v3 条数：AI 3–8、世界 3–6、合计 ≤12；若该板块输入候选不足下限（且 >0），
    下限放宽到 1 条（输入不足按实际条数，不凑数不编造）。v2 输出（同 schema、
    4–6 条）在区间内，向后兼容。"""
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
    extra = [str(k) for k in data if k not in SECTION_KEYS]
    if extra:
        return None, "模型输出 JSON 含多余字段：" + "、".join(extra)
    missing = [k for k in SECTION_KEYS if k not in data]
    if missing:
        return None, "模型输出 JSON 缺少字段：" + "、".join(missing)

    no_input = {
        "ai_companies": bool(inputs is not None
                             and not inputs.get("aihot_items")),
        "world": bool(inputs is not None
                      and not inputs.get("trendradar_items")),
    }
    cleaned: dict[str, list[dict]] = {}
    for key in SECTION_KEYS:
        label = SECTION_LABELS[key]
        items = data[key]
        if not isinstance(items, list):
            return None, f"模型输出字段 {key} 应为数组"
        if no_input[key]:
            if len(items) == 0:
                cleaned[key] = []
                continue
            if len(items) == 1 and _is_uncovered_item(items[0]):
                cleaned[key] = []
                continue
            return None, f"「{label}」输入未覆盖时不得输出条目"
        lo, hi = SECTION_MIN_ITEMS[key], SECTION_MAX_ITEMS[key]
        avail = _section_available(inputs, key)
        relaxed = avail is not None and 0 < avail < lo
        if relaxed:
            lo = 1
        if not (lo <= len(items) <= hi):
            if relaxed:
                need = f"{lo}–{hi}（输入不足，至少 {lo} 条，按实际可覆盖条数）"
            else:
                need = f"{lo}–{hi}"
            return None, (f"「{label}」需 {need} 条（当前 {len(items)} 条）")
        section_entries: list[dict] = []
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict):
                return None, f"「{label}」第 {idx} 条应为对象"
            extra_fields = [str(k) for k in item if k not in ITEM_FIELDS]
            if extra_fields:
                return None, (f"「{label}」第 {idx} 条含多余字段："
                              + "、".join(extra_fields))
            entry: dict[str, str] = {}
            for field in ITEM_FIELDS:
                value = item.get(field)
                if not isinstance(value, str) or not value.strip():
                    return None, f"「{label}」第 {idx} 条缺少字段：{field}"
                entry[field] = _clean_text(value)
            if not entry["title"] or not entry["what"] or not entry["why"]:
                return None, f"「{label}」第 {idx} 条字段为空"
            entry["source"] = _norm_source(entry["source"])
            if not _source_valid(key, entry["source"]):
                return None, (f"「{label}」第 {idx} 条来源不合规："
                              f"{entry['source'] or '空'}")
            if key == "world" and _has_excluded_topic(
                    f"{entry['title']} {entry['what']} {entry['why']}"):
                return None, "「世界与宏观大事」包含体育/娱乐/明星/普通社会条目"
            section_entries.append(entry)
        cleaned[key] = section_entries

    total_items = sum(len(cleaned[k]) for k in SECTION_KEYS)
    if total_items > MAX_TOTAL_ITEMS:
        return None, (f"两板块合计不能超过 {MAX_TOTAL_ITEMS} 条"
                      f"（当前 {total_items} 条）")

    rendered = _render_brief(inputs or {}, cleaned["ai_companies"],
                             cleaned["world"])
    total = _hanzi_count(rendered)
    if total > MAX_BRIEF_HANZI:
        return None, (f"模型输出总汉字数超过上限（{total} > "
                      f"{MAX_BRIEF_HANZI}）")
    return cleaned, None


def _validate_llm_output(text: str, inputs: dict | None = None) -> str | None:
    """校验 v3 JSON 输出；返回失败原因（None=通过）。"""
    _data, problem = _parse_llm_output(text, inputs)
    return problem


def _clean_item(item: dict) -> bool:
    text = f"{item.get('title') or ''} {item.get('summary') or ''}"
    return not _forbidden_hits(text)


def _fallback_entry(item: dict, source: str) -> dict | None:
    if not _clean_item(item):
        return None
    title = _clip(_clean_text(item.get("title")), 60)
    if not title:
        return None
    summary = _clip(_clean_text(item.get("summary")), 90)
    return {
        "title": title,
        "what": summary or "仅摘录标题，输入未提供摘要",
        "why": FALLBACK_WHY,
        "source": source,
    }


def build_fallback_markdown(inputs: dict, reason: str | None = None) -> str:
    """确定性降级（v3 结构）：同两板块编号/“为什么重要”标签，按输入原始顺序
    仅摘录（不排序/不归纳/无 URL）；条数上限 AI 8 / 世界 6，总汉字 ≤2400。"""
    ai_entries: list[dict] = []
    for item in inputs.get("aihot_items") or []:
        entry = _fallback_entry(item, "AI Hot")
        if entry:
            ai_entries.append(entry)
        if len(ai_entries) >= SECTION_MAX_ITEMS["ai_companies"]:
            break
    world_entries: list[dict] = []
    for item in inputs.get("trendradar_items") or []:
        platform = _clean_text(
            item.get("platform") or item.get("section")) or "未分平台"
        if not _is_world_candidate(item, platform):
            continue
        entry = _fallback_entry(item, f"TrendRadar·{platform}")
        if entry:
            world_entries.append(entry)
        if len(world_entries) >= SECTION_MAX_ITEMS["world"]:
            break
    notes = [
        "自动降级：模型生成不可用，以下按输入原始顺序摘录本地输入"
        f"（{FALLBACK_WHY}），不构成投资建议。",
    ]
    reason_line = (f"\n\n> 降级原因：{_clip(_safe_reason(reason), 200)}"
                   if reason else "")
    budget = max(MAX_BRIEF_HANZI - _hanzi_count(reason_line), 300)
    while True:
        body = _render_brief(inputs, ai_entries, world_entries,
                             quote_lines=notes)
        if _hanzi_count(body) <= budget:
            break
        if len(world_entries) >= len(ai_entries) and len(world_entries) > 1:
            world_entries = world_entries[:-1]
        elif len(ai_entries) > 1:
            ai_entries = ai_entries[:-1]
        elif len(world_entries) > 1:
            world_entries = world_entries[:-1]
        else:
            break
    return body + reason_line


# ---------------------------------------------------------------------------
# 生成
# ---------------------------------------------------------------------------
def _prompt_for(inputs: dict) -> str:
    try:
        template = PROMPT_FILE.read_text(encoding="utf-8")
    except OSError:
        template = (
            "你是估值工坊情报台每日编辑。仅根据下方本地输入，为 {{DAILY_DATE}} "
            "生成中文每日情报总结。\n"
            "只输出一个 JSON 对象（不要 Markdown 代码块/链接/多余文字），"
            "仅含 ai_companies 与 world 两个数组（AI 3–8 条、世界 3–6 条、"
            "合计不超过 12 条，按重要性降序；输入不足按实际条数、最少 1 条、"
            "该板块无输入输出空数组），每条仅含 title/what/why/source 四个非空"
            "字符串字段（why=为什么重要）：\n"
            "{\"ai_companies\":[{\"title\":\"\",\"what\":\"\",\"why\":\"\","
            "\"source\":\"AI Hot\"}],\"world\":[{\"title\":\"\",\"what\":\"\","
            "\"why\":\"\",\"source\":\"TrendRadar·平台\"}]}\n"
            "what 写 2 句约 40–80 字（主体+动作+关键数字+影响），why 写 1–2 句"
            "约 25–60 字；禁止“值得关注/值得期待/引发热议”等套话；"
            "AI 板块只取 AI 公司动态（来源 AI Hot）；世界板块只取地缘/宏观/"
            "政策/市场等重大新闻（来源 TrendRadar·平台），排除体育/娱乐/明星/"
            "普通社会；通俗白话、少术语；不得引入输入外事实或链接；"
            "禁止投资建议/买卖/目标价/加仓等交易指令词；全文不超过 2400 汉字；"
            "输入未覆盖写“输入未覆盖”；不要输出数据口径。\n\n"
            "{{INPUTS}}")
    return (template.replace("{{DAILY_DATE}}", inputs["date"])
            .replace("{{INPUTS}}", _inputs_text(inputs)))


def generate(day: str | None = None, *, trigger: str = "manual",
             force: bool = False, run_claude=None,
             now: datetime | None = None,
             preflight=None,
             allow_fallback: bool | None = None) -> dict:
    """生成并保存某日总结；并发保护；失败保留旧稿（无旧稿时写降级摘录）。

    ``trigger="backfill"``（历史批量补生成，scripts/news_summary_backfill.py）：
    - 仅当双源数据日均为 ``day``（且 TrendRadar 快照满足当日 08:00 规则）才生成，
      否则返回 ``skipped``（reason=cross_day_not_allowed）不写任何总结；
    - ``allow_fallback`` 缺省按 ``trigger != "backfill"`` 决定：backfill 默认
      不允许写降级稿（预检/模型失败 → failed 台账 + 不写 news_summaries/正文）。

    数据就绪（自动任务 ``day=None``，trigger auto/retry/catch_up，目标日=北京今天）：
    - 双源同日硬规则（``news_summary_require_same_day``，默认开）：
      ready（双源均为当日且快照抓取 ≥ 08:00）才自动生成（ok）；partial/none
      一律不生成、不写 news_summaries/正文，state 记 ``waiting_inputs``（含
      缺源与最新数据日），返回 ``waiting_inputs`` 供重试/看门狗继续等待；
    - 回退开关关闭时恢复旧行为：partial 允许生成 degraded，none 记 waiting_inputs。
    手动路径：
    - ``day=None``（立即生成）：按两源最新数据日/今天生成，就绪不足时如实标缺口
      并在 meta/数据口径写入提示；
    - ``day="YYYY-MM-DD"`` 且非今天（历史日期）：硬规则下须显式 ``force=True``，
      否则返回 ``needs_force`` 且不写任何总结；force 后按该日可用数据生成并提示。

    调用模型前先做只读预检（provider/base_url/model/key 或 local CLI 登录态）；
    预检不通过时不调用模型、不空转，state/summary 带 auth_unavailable 等错误码，
    正文为确定性降级稿；错误与正文不含密钥明文。
    """
    if not _LOCK.acquire(blocking=False):
        return {"status": "running", "date": day, "error": "总结已在生成"}
    run_id: str | None = None
    started_dt: datetime | None = None
    run_finalized = False
    explicit_now = now is not None
    try:
        now = now or datetime.now(TZ)
        started_dt = now

        def _finish_time() -> datetime:
            return now if explicit_now else datetime.now(TZ)

        today = now.date().isoformat()
        require_same_day = require_same_day_enabled()
        if allow_fallback is None:
            allow_fallback = trigger != "backfill"
        manual_historical = bool(
            day and trigger == "manual"
            and str(day)[:10] != today)
        if manual_historical and require_same_day and not force:
            message = ("手动生成历史日期需显式 force=1（将按该日可用数据生成，"
                       "可能跨日，并在 meta/数据口径中标注）；"
                       "自动总结仍严格执行双源同日硬规则")
            return {"status": "needs_force", "date": day, "error": message,
                    "notice": message}
        run_id = _start_summary_run(trigger, day, now=now)

        def _finish(**kwargs) -> None:
            nonlocal run_finalized
            run_finalized = True
            _finish_summary_run(run_id, started_dt=started_dt,
                                now=_finish_time(), **kwargs)

        auto_target = day is None and trigger in ("auto", "retry", "catch_up")
        inputs = load_inputs(today if auto_target else day, now)
        target = inputs["date"]
        _set_summary_run_date(run_id, target)
        existing = get_summary(target)
        readiness = inputs.get("readiness")
        data_dates = inputs.get("data_dates") or {
            "aihot": inputs["sources"]["aihot"]["date"],
            "trendradar": inputs["sources"]["trendradar"]["date"],
        }
        if trigger == "backfill":
            tr_row = _latest_digest_row("trendradar", target)
            same_day_tr = (data_dates.get("trendradar") == target
                           and trendradar_snapshot_is_same_day(tr_row))
            if data_dates.get("aihot") != target or not same_day_tr:
                message = (
                    f"历史批生成要求双源同日（目标日 {target}；AI Hot 数据日 "
                    f"{data_dates.get('aihot') or '缺失'}，TrendRadar 数据日 "
                    f"{data_dates.get('trendradar') or '缺失'}），不生成总结")
                _finish(status="skipped", date=target, mode=None,
                        reason="cross_day_not_allowed", error=message,
                        data_dates=data_dates, readiness=readiness)
                return {"status": "skipped", "date": target,
                        "reason": "cross_day_not_allowed", "error": message,
                        "data_dates": data_dates, "readiness": readiness,
                        "preserved": bool(existing)}
        if auto_target and require_same_day and readiness != "ready":
            missing = inputs.get("missing_sources") or [
                key for key in ("aihot", "trendradar")
                if (data_dates or {}).get(key) != target]
            labels = "、".join(
                SOURCE_LABELS.get(k, k) for k in missing) or "当日数据"
            detail = inputs.get("missing_detail") or "；".join(
                f"{SOURCE_LABELS.get(k, k)} 最新数据日 "
                f"{(data_dates or {}).get(k) or '缺失'}" for k in missing)
            message = (
                f"双源当日数据未就绪（{detail}）：双源同日硬规则要求 AI Hot 与 "
                f"TrendRadar 数据日均等于总结日 {target}，缺 {labels} 当日数据，"
                "不自动生成，等待当日数据就绪后重试")
            state = _update_state(
                last_attempt_at=now_iso(), last_status="waiting_inputs",
                last_error=message, date=target, readiness=readiness,
                data_dates=data_dates, missing_sources=missing,
                require_same_day=True)
            _finish(status="waiting_inputs", date=target, mode=None,
                    reason=("data_not_ready" if readiness == "none"
                            else "partial_data"),
                    error=message, data_dates=data_dates, readiness=readiness)
            return {"status": "waiting_inputs", "date": target,
                    "readiness": readiness, "data_dates": data_dates,
                    "missing_sources": missing,
                    "gaps": inputs.get("gaps") or [], "error": message,
                    "state": state, "preserved": bool(existing)}
        if auto_target and readiness == "none":
            message = (
                "双源当日数据均未就绪"
                f"（AI Hot 数据日 {data_dates.get('aihot') or '缺失'}，"
                f"TrendRadar 数据日 {data_dates.get('trendradar') or '缺失'}），"
                "等待数据就绪后重试")
            state = _update_state(
                last_attempt_at=now_iso(), last_status="waiting_inputs",
                last_error=message, date=target, readiness="none",
                data_dates=data_dates)
            _finish(status="waiting_inputs", date=target, mode=None,
                    reason="data_not_ready", error=message,
                    data_dates=data_dates, readiness="none")
            return {"status": "waiting_inputs", "date": target,
                    "readiness": "none", "data_dates": data_dates,
                    "gaps": inputs.get("gaps") or [], "error": message,
                    "state": state, "preserved": bool(existing)}
        if not inputs["available"]:
            state = _update_state(
                last_attempt_at=now_iso(), last_status="unavailable",
                last_error="无可用输入", date=target, readiness=readiness,
                data_dates=data_dates)
            _finish(status="unavailable", date=target, mode=None,
                    reason="no_inputs", error="本地无可用资讯输入",
                    data_dates=data_dates, readiness=readiness)
            return {"status": "unavailable", "date": target,
                    "error": "本地无可用资讯输入", "readiness": readiness,
                    "data_dates": data_dates, "state": state,
                    "preserved": bool(existing)}

        if (existing and existing.get("mode") == "llm"
                and existing.get("status") == "ok" and not force):
            state = _update_state(
                last_attempt_at=now_iso(), last_status="skipped",
                last_error=None, date=target, preserved=True)
            _finish(status="skipped", date=target, mode="llm",
                    reason="has_llm_ok", model=existing.get("model"),
                    data_dates=data_dates, readiness=readiness)
            return {"status": "skipped", "date": target,
                    "reason": "已有模型总结", "preserved": True,
                    "state": state}

        # 手动路径提示：历史日期须显式 force；就绪不足时如实记录/提示（自动路径不生成）
        manual_notice: str | None = None
        if trigger == "manual":
            if manual_historical:
                manual_notice = (
                    f"手动指定历史日期 {target}（force=1）：按该日可用数据生成，"
                    "不参与双源同日自动规则；数据日与总结日不一致时按缺口标注")
            elif readiness != "ready":
                manual_notice = (
                    f"手动生成：输入未满足双源同日（就绪 {readiness}），"
                    "按当前可用数据生成并如实标注缺口"
                    + ("；建议先同步当日数据后再生成" if require_same_day else ""))

        prompt = _prompt_for(inputs)
        body: str | None = None
        mode = "llm"
        error: str | None = None
        error_code: str | None = None
        model = _current_model() or None
        run_reason: str | None = None

        check = (preflight or ai_providers.preflight)()
        compact_check = _compact_preflight(check)
        if not (isinstance(check, dict) and check.get("ok")):
            check = check if isinstance(check, dict) else {}
            compact_check = _compact_preflight(check)
            error_code = str(check.get("code") or "auth_unavailable")
            message = str(check.get("message") or "模型未登录/未配置")
            error = ai_providers.redact_secrets(
                f"{error_code}: {message}")[:500]
            mode = "fallback"
            model = None
            run_reason = "preflight_failed"
            if existing is not None:
                state = _update_state(
                    last_attempt_at=now_iso(), last_status=error_code,
                    last_mode=existing.get("mode"), last_error=error,
                    date=existing.get("date"), preserved=True)
                log.warning("情报总结模型预检未通过，保留旧稿 %s：%s",
                            existing.get("date"), error)
                _finish(status="failed", date=target, mode=None,
                        reason=run_reason, error_code=error_code,
                        error=error, data_dates=data_dates,
                        readiness=readiness, preflight=compact_check)
                return {"status": "failed", "date": target, "mode": mode,
                        "error": error, "error_code": error_code,
                        "preserved": True, "state": state, "preflight": check}
            log.warning("情报总结模型预检未通过：%s", error)
            if not allow_fallback:
                state = _update_state(
                    last_attempt_at=now_iso(), last_status=error_code,
                    last_error=error, date=target, readiness=readiness,
                    data_dates=data_dates, preserved=False)
                _finish(status="failed", date=target, mode=None,
                        reason=run_reason, error_code=error_code,
                        error=error, data_dates=data_dates,
                        readiness=readiness, preflight=compact_check)
                return {"status": "failed", "date": target, "mode": mode,
                        "error": error, "error_code": error_code,
                        "preserved": False, "no_fallback": True,
                        "state": state, "preflight": check}
            body = build_fallback_markdown(inputs, error)
        else:
            try:
                raw = (run_claude or _default_run_claude)(prompt)
                data, problem = _parse_llm_output(raw, inputs)
                if problem:
                    raise BriefError(problem)
                body = _render_brief(inputs, data["ai_companies"],
                                     data["world"])
            except Exception as exc:   # noqa: BLE001 - 任何失败都降级
                mode = "fallback"
                model = None
                raw_error = ai_providers.redact_secrets(
                    f"{type(exc).__name__}: {exc}")[:500]
                error_code = ai_providers.classify_model_error(raw_error)
                error = (f"{error_code}: {raw_error}" if error_code
                         else raw_error)[:500]
                run_reason = "model_error"
                if existing is not None:
                    # 失败不覆盖旧总结（llm/fallback 均保留）
                    state = _update_state(
                        last_attempt_at=now_iso(),
                        last_status=(error_code or "failed"),
                        last_mode=existing.get("mode"), last_error=error,
                        date=existing.get("date"), preserved=True)
                    log.warning("情报总结失败，保留旧稿 %s：%s",
                                existing.get("date"), error)
                    _finish(status="failed", date=target, mode=None,
                            reason=run_reason, error_code=error_code,
                            error=error, data_dates=data_dates,
                            readiness=readiness, preflight=compact_check)
                    return {"status": "failed", "date": target, "mode": mode,
                            "error": error, "error_code": error_code,
                            "preserved": True, "state": state}
                if not allow_fallback:
                    state = _update_state(
                        last_attempt_at=now_iso(),
                        last_status=(error_code or "failed"),
                        last_error=error, date=target, readiness=readiness,
                        data_dates=data_dates, preserved=False)
                    log.warning("情报总结失败且不允许降级（%s）%s：%s",
                                trigger, target, error)
                    _finish(status="failed", date=target, mode=None,
                            reason=run_reason, error_code=error_code,
                            error=error, data_dates=data_dates,
                            readiness=readiness, preflight=compact_check)
                    return {"status": "failed", "date": target, "mode": mode,
                            "error": error, "error_code": error_code,
                            "preserved": False, "no_fallback": True,
                            "state": state}
                body = build_fallback_markdown(inputs, error)

        status = ("degraded" if (mode == "llm" and inputs["gaps"])
                  else ("fallback" if mode == "fallback" else "ok"))
        if mode == "llm" and status == "degraded":
            run_reason = "partial_data"
        generated_at = _finish_time().isoformat(timespec="seconds")
        full = body.rstrip() + "\n\n" + _data_section(
            inputs, mode, model, error, notice=manual_notice) + "\n"
        record = {
            "date": target,
            "status": status,
            "mode": mode,
            "model": model,
            "trigger": trigger,
            "generated_at": generated_at,
            "updated_at": generated_at,
            "error": error,
            "body_md": full,
            "meta": {
                "prompt_version": PROMPT_VERSION,
                "readiness": readiness,
                "time_window": inputs.get("time_window"),
                "data_dates": data_dates,
                "gaps": inputs["gaps"],
                "sources": inputs["sources"],
                "mode": mode,
                "status": status,
                "require_same_day": require_same_day,
                "manual": trigger == "manual",
                "trigger": trigger,
                "notice": manual_notice,
                "missing_sources": inputs.get("missing_sources") or [],
            },
            "input": {
                "aihot_items": inputs["sources"]["aihot"]["item_count"],
                "trendradar_items": inputs["sources"]["trendradar"]["item_count"],
                "platforms_present": inputs["sources"]["trendradar"][
                    "platforms_present"],
                "platforms_missing": inputs["sources"]["trendradar"][
                    "platforms_missing"],
                "data_dates": data_dates,
                "readiness": readiness,
                "chars": len(_inputs_text(inputs)),
            },
        }
        _upsert_summary(record)
        path = _write_markdown(target, full)
        if mode == "llm":
            state_status = "ok"
        elif error_code:
            state_status = error_code
        else:
            state_status = "fallback"
        ok_state = _update_state(
            last_attempt_at=now_iso(),
            last_status=state_status,
            last_mode=mode, last_error=error,
            date=target, readiness=readiness, data_dates=data_dates,
            missing_sources=inputs.get("missing_sources") or [],
            notice=manual_notice,
            last_ok_at=now_iso() if mode == "llm" else None,
            path=str(path))
        _finish(status=status, date=target, mode=mode, reason=run_reason,
                error_code=error_code, error=error, data_dates=data_dates,
                readiness=readiness, model=model, preflight=compact_check)
        out = {"status": status, "date": target, "mode": mode,
               "model": model, "error": error, "path": str(path),
               "readiness": readiness, "data_dates": data_dates,
               "missing_sources": inputs.get("missing_sources") or [],
               "notice": manual_notice,
               "preserved": False, "state": ok_state}
        if error_code:
            out["error_code"] = error_code
        return out
    finally:
        if run_id and not run_finalized:
            _finish_summary_run(
                run_id, status="failed", reason="unexpected_error",
                error="总结生成异常中断", started_dt=started_dt,
                now=(now if explicit_now else datetime.now(TZ)))
        _LOCK.release()


def record_skipped_run(trigger: str, *, reason: str,
                       error: str | None = None, day: str | None = None,
                       mode: str | None = None,
                       now: datetime | None = None) -> str | None:
    """记录一次未进入 generate 的调度跳过（如资讯同步运行中）到台账。"""
    now = now or datetime.now(TZ)
    run_id = _start_summary_run(trigger, day, now=now)
    _finish_summary_run(run_id, status="skipped", date=day, mode=mode,
                        reason=reason, error=error, now=now, started_dt=now)
    return run_id


def start_background_generate(trigger: str = "manual", day: str | None = None,
                              force: bool = False) -> None:
    def _target():
        try:
            generate(day, trigger=trigger, force=force)
        except Exception:
            log.exception("后台情报总结异常")
    threading.Thread(target=_target, name="news-brief", daemon=True).start()


# ---------------------------------------------------------------------------
# API 载荷
# ---------------------------------------------------------------------------
def summary_payload(row: dict | None, *, date: str | None = None) -> dict:
    if row is None:
        return {"available": False, "date": date, "status": None,
                "mode": None, "body_md": None, "meta": {}, "input": {}}
    return {
        "available": True,
        "date": row["date"],
        "status": row["status"],
        "mode": row["mode"],
        "model": row.get("model"),
        "trigger": row.get("trigger"),
        "generated_at": row.get("generated_at"),
        "updated_at": row.get("updated_at"),
        "error": row.get("error"),
        "body_md": row.get("body_md") or "",
        "meta": row.get("meta") or {},
        "input": row.get("input") or {},
        "prompt_version": (row.get("meta") or {}).get("prompt_version")
        or PROMPT_VERSION,
    }


def latest_payload() -> dict:
    return summary_payload(latest_summary())


def date_payload(day: str) -> dict | None:
    row = get_summary(day)
    return summary_payload(row, date=day) if row else None


def model_preflight() -> dict:
    """生成前模型预检（只读；供调度看门狗/状态 API 使用）。"""
    check = ai_providers.preflight()
    if isinstance(check, dict) and check.get("message"):
        check = {**check, "message": _sanitize_run_text(check["message"])}
    return check


def summary_state() -> dict | None:
    state = store.load_state().get("news_summary")
    return state if isinstance(state, dict) else None


def waiting_message(target: str, readiness: str | None,
                    data_dates: dict | None,
                    missing_sources: list[str] | None = None) -> str:
    """等待/错过状态文案：写明缺失源与最新数据日（便于状态 API/前端展示）。"""
    dd = data_dates or {}
    missing = (missing_sources if missing_sources is not None else [
        key for key in ("aihot", "trendradar") if dd.get(key) != target])
    parts = [f"{SOURCE_LABELS.get(key, key)}（最新数据日 "
             f"{dd.get(key) or '缺失'}）" for key in missing]
    return (f"双源当日数据未就绪（就绪 {readiness or 'none'}；"
            f"缺 {'、'.join(parts) or '当日数据'}）：双源同日硬规则要求 AI Hot 与 "
            f"TrendRadar 数据日均为 {target}，不自动生成，等待就绪后重试")


def manual_historical(day: str | None, now: datetime | None = None) -> bool:
    """手动指定的日期是否为历史日期（非北京今天）。"""
    if not day:
        return False
    now = now or datetime.now(TZ)
    return str(day)[:10] != now.date().isoformat()


def manual_force_required(day: str | None, force: bool,
                          now: datetime | None = None) -> bool:
    """双源同日硬规则下：手动指定历史日期必须显式 force=1。"""
    if not day or force:
        return False
    if not require_same_day_enabled():
        return False
    return manual_historical(day, now)


def mark_waiting(now: datetime | None = None, reason: str | None = None,
                 data_dates: dict | None = None,
                 readiness: str | None = None,
                 missing_sources: list[str] | None = None) -> dict:
    """等待当日双源同日数据：只更新 state=waiting_inputs，不写 summary/正文。"""
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    row = get_summary(today)
    if row and row.get("mode") == "llm" and row.get("status") in ("ok", "degraded"):
        return {"marked": False, "reason": "has_valid_summary"}
    if data_dates is None:
        data_dates = _latest_data_dates(today)
    if readiness is None or missing_sources is None:
        try:
            info = data_readiness(today, now)
        except Exception:  # noqa: BLE001 - 状态写入不因只读查询失败阻塞
            info = {}
        if readiness is None:
            readiness = info.get("status")
        if missing_sources is None:
            missing_sources = [key for key in ("aihot", "trendradar")
                               if not info.get(key)]
    prev = summary_state() or {}
    text = reason or waiting_message(
        today, readiness, data_dates, missing_sources)
    if (prev.get("last_status") == "waiting_inputs"
            and prev.get("date") == today
            and prev.get("last_error") == text
            and (prev.get("readiness") or None) == (readiness or None)
            and (prev.get("data_dates") or {}) == (data_dates or {})
            and (prev.get("missing_sources") or []) == (missing_sources or [])):
        return {"marked": False, "reason": "already_waiting", "state": prev}
    state = _update_state(
        last_attempt_at=now.isoformat(timespec="seconds"),
        last_status="waiting_inputs", last_error=text, date=today,
        readiness=readiness, data_dates=data_dates,
        missing_sources=missing_sources, require_same_day=True)
    return {"marked": True, "state": state}


def mark_missed(now: datetime | None = None, reason: str | None = None) -> dict:
    """21:00 截止仍无有效当日总结：只更新 state=missed，不写任何“今日稿”。

    state 记录缺失源、最新数据日与就绪状态（双源同日硬规则下用于如实说明）。
    """
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    row = get_summary(today)
    if row and row.get("mode") == "llm" and row.get("status") in ("ok", "degraded"):
        return {"marked": False, "reason": "has_valid_summary"}
    prev = summary_state() or {}
    if prev.get("last_status") == "missed" and prev.get("date") == today:
        return {"marked": False, "reason": "already_missed", "state": prev}
    data_dates = _latest_data_dates(today)
    try:
        info = data_readiness(today, now)
        readiness = info.get("status")
        missing_sources = [key for key in ("aihot", "trendradar")
                           if not info.get(key)]
    except Exception:  # noqa: BLE001 - 状态写入不因只读查询失败阻塞
        readiness, missing_sources = None, []
    state = _update_state(
        last_status="missed",
        last_error=reason or "21:00 截止仍无有效的当日情报总结",
        date=today,
        missed_at=now.isoformat(timespec="seconds"),
        data_dates=data_dates,
        missing_sources=missing_sources,
        readiness=readiness,
    )
    return {"marked": True, "state": state}


def _latest_data_dates(target: str) -> dict:
    """各源 `<= target` 的最新 digest 日期（只读，不触网）。"""
    try:
        aihot_row = _latest_digest_row("aihot", target)
        tr_row = _latest_digest_row("trendradar", target)
    except Exception:  # noqa: BLE001
        return {"aihot": None, "trendradar": None}
    return {"aihot": aihot_row["date"] if aihot_row else None,
            "trendradar": tr_row["date"] if tr_row else None}


_PREFLIGHT_LABELS = {
    "auth_unavailable": "未鉴权",
    "missing_model": "未配置模型",
    "not_configured": "未配置模型",
    "cli_not_found": "未找到模型 CLI",
}
_MODEL_READY_CODES = ("auth_unavailable", "missing_model", "not_configured",
                      "cli_not_found")


def _status_waiting(now: datetime, today_row: dict | None,
                    readiness: dict, preflight: dict | None, *,
                    running: bool, sync_running: bool,
                    enabled: bool | None, last_run: dict | None) -> dict:
    """等待/失败原因（未到点/采集中/生成中/等待输入/未鉴权/失败/待重试...）。"""
    today = now.date().isoformat()
    if enabled is None:
        try:
            from ..config import get_settings
            enabled = bool(getattr(get_settings(), "news_summary_enabled", True))
        except Exception:  # noqa: BLE001
            enabled = True
    if not enabled:
        return {"code": "disabled", "label": "已停用",
                "detail": "每日总结已停用（可在设置中启用）。"}
    if running:
        return {"code": "generating", "label": "生成中",
                "detail": "正在生成每日总结，完成后自动刷新。"}
    if (today_row and today_row.get("mode") == "llm"
            and today_row.get("status") in ("ok", "degraded")):
        if today_row.get("status") == "ok":
            return {"code": "done", "label": "已生成",
                    "detail": "今日已生成模型总结。"}
        return {"code": "done", "label": "已生成（部分缺口）",
                "detail": ("今日已生成模型总结（部分来源缺失）；"
                           "数据补齐后重试/看门狗会尝试升级为 ok。")}
    if sync_running:
        return {"code": "syncing", "label": "采集中",
                "detail": "资讯正在采集，完成后会自动生成总结。"}
    readiness_status = (readiness or {}).get("status")
    if readiness_status == "none" or (
            require_same_day_enabled() and readiness_status == "partial"):
        dd = (readiness or {}).get("data_dates") or {}
        missing = [key for key in ("aihot", "trendradar")
                   if not (readiness or {}).get(key)]
        if not missing:
            missing = [key for key in ("aihot", "trendradar")
                       if dd.get(key) != today]
        missing_text = "、".join(
            f"{SOURCE_LABELS.get(key, key)}（最新数据日 "
            f"{dd.get(key) or '缺失'}）" for key in missing)
        return {"code": "waiting_inputs", "label": "等待输入",
                "detail": (f"双源同日数据未就绪：缺 {missing_text}；"
                           "等待当日数据就绪后自动生成（双源同日硬规则）。")}
    pf = preflight if isinstance(preflight, dict) else {}
    if pf and not pf.get("ok"):
        code = str(pf.get("code") or "auth_unavailable")
        if code not in _MODEL_READY_CODES:
            code = "auth_unavailable"
        return {"code": code,
                "label": _PREFLIGHT_LABELS.get(code, "未鉴权"),
                "detail": str(pf.get("message") or "模型未登录/未配置")}
    if today_row and today_row.get("mode") == "fallback":
        err = _sanitize_run_text(today_row.get("error"), 200)
        return {"code": "failed", "label": "已降级",
                "detail": ("今日仅有降级稿（模型未成功）"
                           + (f"：{err}" if err else "")
                           + "；等待重试/看门狗补跑。")}
    if (last_run and last_run.get("date") == today
            and last_run.get("status") == "failed"):
        code = str(last_run.get("error_code") or "failed")
        label = "未鉴权" if code == "auth_unavailable" else "失败"
        err = last_run.get("error") or "生成失败"
        return {"code": "failed", "label": label,
                "detail": f"上次生成失败：{err}"}
    summary_hhmm = (9, 0)
    try:
        from ..config import get_settings
        from .cron_utils import cron_hhmm
        hhmm = cron_hhmm(getattr(get_settings(), "news_summary_cron", ""))
        if hhmm:
            summary_hhmm = hhmm
    except Exception:  # noqa: BLE001
        pass
    if now.time() < dtime(*summary_hhmm):
        return {"code": "before_window", "label": "未到点",
                "detail": (f"每日总结将在 {summary_hhmm[0]:02d}:"
                           f"{summary_hhmm[1]:02d}（北京时间）生成。")}
    if now.time() >= dtime(21, 0):
        return {"code": "missed", "label": "已错过",
                "detail": ("已过 21:00 自动补跑截止，今日尚未生成有效总结；"
                           "可点击“立即生成”手动生成。")}
    if (last_run and last_run.get("date") == today
            and last_run.get("status") == "waiting_inputs"):
        return {"code": "waiting_inputs", "label": "等待输入",
                "detail": (last_run.get("error")
                           or "双源当日数据未就绪，等待采集完成后重试。")}
    return {"code": "retry_pending", "label": "待重试",
            "detail": ("今日尚未生成模型总结；等待重试/看门狗补跑"
                       "（09:00–21:00 每 10 分钟巡检）。")}


def status_payload(now: datetime | None = None, *,
                   sync_running: bool | None = None,
                   enabled: bool | None = None) -> dict:
    """总结状态：今日是否已有 llm+ok/degraded、上次尝试、等待/失败原因、
    就绪与预检；不含密钥/完整堆栈/敏感路径。路由层再补下次重试/看门狗时间。"""
    now = now or datetime.now(TZ)
    today = now.date().isoformat()
    last = latest_summary()
    today_row = get_summary(today)
    try:
        readiness = data_readiness(today, now)
    except Exception:  # noqa: BLE001 - 状态接口只读，DB 异常不阻塞
        readiness = {"date": today, "aihot": False, "trendradar": False,
                     "ready": False, "status": "none", "error": True}
    readiness = {**readiness, "data_dates": _latest_data_dates(today)}
    last_attempt = last_summary_run()
    today_attempt = last_summary_run(today)
    preflight = model_preflight()
    running = is_running()
    state = summary_state()
    has_valid = bool(today_row and today_row.get("mode") == "llm"
                     and today_row.get("status") in ("ok", "degraded"))
    has_llm_ok = bool(today_row and today_row.get("mode") == "llm"
                      and today_row.get("status") == "ok")
    waiting = _status_waiting(
        now, today_row, readiness, preflight, running=running,
        sync_running=bool(sync_running), enabled=enabled,
        last_run=today_attempt or last_attempt)
    try:
        recent_runs = list_summary_runs(5)
    except Exception:  # noqa: BLE001
        recent_runs = []
    return {
        "running": running,
        "available": last is not None,
        "last": summary_payload(last) if last else None,
        "state": state,
        "preflight": preflight,
        "readiness": readiness,
        "today": {
            "date": today,
            "has_summary": today_row is not None,
            "has_valid": has_valid,
            "has_llm_ok": has_llm_ok,
            "mode": today_row.get("mode") if today_row else None,
            "status": today_row.get("status") if today_row else None,
            "generated_at": today_row.get("generated_at")
            if today_row else None,
            "error": _sanitize_run_text(today_row.get("error"), 200)
            if today_row else None,
            "readiness": readiness.get("status"),
            "data_dates": readiness.get("data_dates"),
            "missing_sources": [
                key for key in ("aihot", "trendradar")
                if not readiness.get(key)],
            "waiting_code": waiting["code"],
            "waiting_label": waiting["label"],
            "waiting_detail": waiting["detail"],
            "last_attempt": today_attempt,
        },
        "last_attempt": last_attempt,
        "last_runs": recent_runs,
        "require_same_day": require_same_day_enabled(),
    }
