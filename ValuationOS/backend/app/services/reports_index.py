# -*- coding: utf-8 -*-
"""研报索引：扫描库内报告目录（工坊输出 + 资产库历史），解析元数据并入库。

E2 清洗规则（只规范化索引，不改原始目录/Markdown/Excel/PDF）：
- 代码：优先取标题括号中的合法代码，其次目录名、文件名；A股 6 位 + .SH/.SZ/.BJ，
  港股补足 5 位 + .HK，韩股 6 位 + .KS/.KQ，美股 1-6 位字母 ticker（允许 BRK.B）。
  无法识别时保留清洗后的短标识（≤12 字符），长句一律不进入 code。
- 市场：白名单 A股/港股/美股/韩股，无法判断为“未知”；原始值存 raw_market。
- 标题：确认单长句/下划线串等噪声标题重建为“{公司}（{代码}）巴菲特框架研究”。
- quality → int|null；confidence → 0-100 int|null；原始值分别存 raw_quality/raw_confidence。
- 同公司同报告日多目录 → version / is_latest（按来源、目录重复后缀、稳定标识排序）；
  不删除、不合并正文。重复扫描按稳定 id（目录路径 hash）幂等更新。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path

from .. import db
from ..config import get_settings
from .independent_review import VERSION as REVIEW_VERSION, held

_scan_lock = threading.Lock()
log = logging.getLogger(__name__)

# 目录名：<code>-<YYYY-MM-DD>，同日同代码重复任务允许追加 -2/-3… 后缀（后缀不计入 code）
DIR_RE = re.compile(r"^(?P<code>.+?)-(?P<date>\d{4}-\d{2}-\d{2})(?:-\d{1,2})?$")
RATING_RE = re.compile(
    r"(?:评级|结论)\**\s*[：:|｜]\s*[|*\s]*(买入|增持|观察|持有|回避|减持|卖出|中性|"
    r"便宜|合理偏低|合理偏贵|合理|略贵|极度昂贵|非常贵|很贵|偏贵|极贵|高估(?!值)|昂贵)"
)
QUALITY_RE = re.compile(r"质量(?:分|评分|得分)\**\s*[：:|｜]\s*[|*\s]*(\d{1,3}(?:\.\d+)?)")
CONF_MARK_RE = re.compile(r"置信度\**\s*[：:|｜]\s*([^\n]{0,80})")
TITLE_FM_RE = re.compile(r"^title:\s*(.+?)\s*$", re.M)
H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
DATE_FM_RE = re.compile(r"^date:\s*(\d{4}-\d{2}-\d{2})", re.M)
NAME_RE = re.compile(r"^(.+?)[（(]")

# ---- 代码/市场规范化 -------------------------------------------------------
MARKET_WHITELIST = ("A股", "港股", "美股", "韩股")
MARKET_UNKNOWN = "未知"

_A_SHARE_RE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$", re.I)
_HK_RE = re.compile(r"^(\d{1,5})\.HK$", re.I)
_KR_RE = re.compile(r"^(\d{6})\.(KS|KQ)$", re.I)
_US_RE = re.compile(r"^[A-Za-z]{1,6}(?:[.\-][A-Za-z]{1,3})?$")
_BARE_A_RE = re.compile(r"^\d{6}$")
_BARE_HK_RE = re.compile(r"^\d{1,5}$")
_DUP_SUFFIX_RE = re.compile(r"^(.+?)-\d{1,2}$")
_PAREN_RE = re.compile(r"[（(]([^（()）]{1,60})[）)]")
_TOKEN_SPLIT_RE = re.compile(r"[·•\s/,，、|｜;；:：]+")
_RAW_CODE_SPLIT_RE = re.compile(r"[_\s，,、|｜;；]+")

# 括号里常见但不是股票代码的大写缩写（例如“苹果（AAPL · NASDAQ）”里的 NASDAQ）
_US_TOKEN_STOP = frozenset({
    "NASDAQ", "NYSE", "AMEX", "US", "USA", "HK", "ADR", "GAAP", "IFRS",
    "RMB", "CNY", "USD", "HKD", "ETF", "A", "H", "AH",
})

# 标题噪声：确认单长句、目录式下划线串
_TITLE_NOISE = (
    "无类别歧义", "人民币普通股", "人民币计价", "US_GAAP", "纳斯达克",
    "按美股", "是_", "_A_股", "A_股", "H股仅作",
)

_CONF_LABEL_POINTS = {"高": 85, "中高": 70, "中": 50, "中低": 35, "低": 15}
_CONF_LABEL_RE = re.compile(r"中高|中低|高|中|低")
_CONF_PCT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_CONF_DEC_RE = re.compile(r"(?<![\d.])(0?\.\d+)(?![\d])")
_CONF_INT_RE = re.compile(r"(?<![\d.])(\d{1,3})(?![\d.])")

_DUP_DIR_RE = re.compile(r"-\d{4}-\d{2}-\d{2}-(\d{1,2})$")

SOURCE_ALIASES = {
    "history": "history", "大土豆": "history",
    "workshop": "workshop", "工坊": "workshop",
}
SORT_KEYS = ("report_date_desc", "quality_desc", "name_asc")

ARTIFACT_ORDER = ["md", "xlsx", "pdf", "png", "svg", "html", "json", "other"]
KIND_BY_SUFFIX = {
    ".md": "md", ".xlsx": "xlsx", ".pdf": "pdf", ".png": "png",
    ".svg": "svg", ".html": "html", ".json": "json",
}


def _strip_quotes(v: str | None) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        return v[1:-1].strip()
    return v


def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    block = text[3:end]
    meta = {}
    for line in block.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = _strip_quotes(v)
    return meta


def _report_id(dir_path: Path) -> str:
    return hashlib.sha1(str(dir_path).lower().encode("utf-8")).hexdigest()[:12]


def _pick_md(files: list[Path]) -> Path | None:
    mds = [p for p in files if p.suffix.lower() == ".md"]
    if not mds:
        return None
    pref = [p for p in mds if "巴菲特框架研究" in p.name or "研究" in p.name]
    pool = pref or mds
    return max(pool, key=lambda p: p.stat().st_size)


def _pick_artifact(files: list[Path], suffix: str) -> Path | None:
    matches = [p for p in files if p.suffix.lower() == suffix]
    return max(matches, key=lambda p: p.stat().st_size) if matches else None


# ---- 规范化纯函数（可离线测试） -------------------------------------------

def _valid_code(code: str | None) -> bool:
    if not code:
        return False
    return bool(
        _A_SHARE_RE.match(code)
        or _HK_RE.match(code)
        or _KR_RE.match(code)
        or (_US_RE.match(code) and code.upper() not in _US_TOKEN_STOP)
    )


def market_from_code(code: str | None) -> str | None:
    if not code:
        return None
    if _A_SHARE_RE.match(code):
        return "A股"
    if _HK_RE.match(code):
        return "港股"
    if _KR_RE.match(code):
        return "韩股"
    if _US_RE.match(code) and code.upper() not in _US_TOKEN_STOP:
        return "美股"
    return None


def market_from_text(raw_market: str | None, title: str | None) -> str | None:
    """从目录市场名/标题中提取白名单市场；无把握返回 None（调用方决定“未知”）。"""
    text = f"{raw_market or ''} {title or ''}".replace("_", "").replace(" ", "")
    if not text:
        return None
    upper = text.upper()
    if any(k in text for k in ("A股", "沪深", "上交所", "深交所", "北交所", "创业板", "科创板",
                               "人民币普通股", "人民币计价")):
        return "A股"
    if any(k in text for k in ("港股", "恒生", "港交所", "香港联交所", "联交所")):
        return "港股"
    if any(k in upper for k in ("美股", "NASDAQ", "NYSE", "AMEX", "标普500")) or "美元计价" in text:
        return "美股"
    if any(k in upper for k in ("韩股", "韩国", "KOSPI", "KOSDAQ", ".KS", ".KQ")):
        return "韩股"
    return None


def infer_market(raw_market: str | None, raw_title: str | None, code: str | None) -> str:
    """代码后缀最可靠，其次目录名/标题关键词，否则“未知”（不强行猜 A股）。"""
    return market_from_code(code) or market_from_text(raw_market, raw_title) or MARKET_UNKNOWN


def _strip_dup_suffix(token: str) -> str:
    """“AAPL-2”这类旧目录的重复后缀 → AAPL；不误伤 BRK-B。"""
    m = _DUP_SUFFIX_RE.match(token)
    if m and _valid_code(m.group(1)):
        return m.group(1)
    return token


def _code_from_token(token: str | None, market_hint: str | None = None) -> str | None:
    if not token:
        return None
    t = token.strip().strip("\"'*`[]【】()（）<>《》")
    if not t or len(t) > 16:
        return None
    t = _strip_dup_suffix(t)
    m = _A_SHARE_RE.match(t)
    if m:
        return f"{m.group(1)}.{m.group(2).upper()}"
    m = _HK_RE.match(t)
    if m:
        return f"{m.group(1).zfill(5)}.HK"
    m = _KR_RE.match(t)
    if m:
        return f"{m.group(1)}.{m.group(2).upper()}"
    if _BARE_A_RE.match(t):
        if market_hint == "韩股":
            return t + ".KS"
        if market_hint == "港股":
            return None  # 港股代码最多 5 位，6 位纯数字不猜
        # 裸 6 位 A 股：按代码段补交易所后缀
        if t[0] == "6":
            return t + ".SH"
        if t[0] in "03":
            return t + ".SZ"
        if t[0] in "489":
            return t + ".BJ"
        return None
    if market_hint == "港股" and _BARE_HK_RE.match(t):
        return t.zfill(5) + ".HK"
    if _US_RE.match(t) and t.upper() not in _US_TOKEN_STOP:
        return t.upper()
    return None


def _fallback_identifier(raw_code: str | None) -> str:
    """无法识别成股票代码时，保留清洗后的短标识；长句返回空串（原文仍在 raw_code）。"""
    cand = re.sub(r"[\s_]+", "", raw_code or "").strip("-_")
    if not cand or len(cand) > 12:
        return ""
    return cand


def extract_code(raw_title: str | None, raw_code: str | None, md_stem: str | None,
                 market_hint: str | None = None) -> str:
    """从标题括号、目录代码、文件名中提取第一个合法代码；失败时返回短标识或空串。"""
    for group in _PAREN_RE.findall(raw_title or ""):
        for tok in _TOKEN_SPLIT_RE.split(group):
            code = _code_from_token(tok, market_hint)
            if code:
                return code
    for tok in _RAW_CODE_SPLIT_RE.split(raw_code or ""):
        code = _code_from_token(tok, market_hint)
        if code:
            return code
    if md_stem:
        for tok in re.split(r"[-_]", md_stem):
            code = _code_from_token(tok, market_hint)
            if code and market_from_code(code) == "美股" and tok.upper() != tok:
                continue  # 文件名里的普通英文词（如 summary）不当作 ticker
            if code:
                return code
    return _fallback_identifier(raw_code)


def _clean_label(s: str | None) -> str:
    s = re.sub(r"^\s*是[\s_，,、:：]*", "", s or "")
    s = s.replace("_", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def derive_name(raw_title: str | None, code: str | None) -> str:
    m = NAME_RE.match(raw_title or "")
    if m:
        cand = _clean_label(m.group(1))
        if cand and len(cand) <= 40 and not _valid_code(cand) and not re.match(r"^\d{4}", cand):
            return cand
    if code:
        return code
    return _clean_label(raw_title)[:20]


def normalize_title(raw_title: str | None, name: str | None, code: str | None) -> str:
    title = _strip_quotes((raw_title or "").strip()) or ""
    title = re.sub(r"\s+", " ", title).strip()
    noisy = (not title) or len(title) > 60 or "_" in title or any(k in title for k in _TITLE_NOISE)
    if not noisy:
        return title
    if name and _valid_code(code):
        return f"{name}（{code}）巴菲特框架研究"
    if name:
        return f"{name}巴菲特框架研究"
    return re.sub(r"[_]+", " ", title).strip() or (code or "")


def parse_quality(head: str) -> tuple[int | None, str | None]:
    m = QUALITY_RE.search(head or "")
    if not m:
        return None, None
    raw = m.group(1)
    try:
        value = int(round(float(raw)))
    except (TypeError, ValueError):
        return None, raw
    if 0 <= value <= 100:
        return value, raw
    return None, raw


def confidence_label_for(value: int | float | None) -> str | None:
    if value is None:
        return None
    if value >= 80:
        return "高"
    if value >= 60:
        return "中高"
    if value >= 40:
        return "中"
    if value >= 20:
        return "中低"
    return "低"


def _conf_value_from_segment(segment: str) -> tuple[float | None, str | None]:
    seg = segment.lstrip("|* \t")
    m = _CONF_PCT_RE.search(seg)
    if m:
        value = float(m.group(1))
        if 0 <= value <= 100:
            return value, m.group(0)
    m = _CONF_DEC_RE.search(seg)
    if m:
        value = float(m.group(1)) * 100
        if 0 <= value <= 100:
            return value, m.group(1)
    m = _CONF_INT_RE.search(seg)
    if m:
        value = float(m.group(1))
        if 0 <= value <= 100:
            return value, m.group(1)
    m = _CONF_LABEL_RE.search(seg)
    if m:
        label = m.group(0)
        return float(_CONF_LABEL_POINTS[label]), label
    return None, None


def parse_confidence(head: str) -> tuple[int | None, str | None, str | None]:
    """返回 (0-100 整数 | None, 枚举标签 | None, 原始片段 | None)。"""
    for m in CONF_MARK_RE.finditer(head or ""):
        segment = m.group(1).strip()
        value, _ = _conf_value_from_segment(segment)
        if value is None:
            continue
        value = int(round(value))
        if not 0 <= value <= 100:
            continue
        raw = re.sub(r"\*+", "", segment).strip()[:60]
        return value, confidence_label_for(value), raw
    return None, None, None


def _dir_suffix(dir_name: str) -> int:
    m = _DUP_DIR_RE.search(dir_name)
    return int(m.group(1)) if m else 0


# ---- 扫描 -----------------------------------------------------------------

def scan_dir(dir_path: Path, market: str, code: str, report_date: str, source: str,
             dir_suffix: int = 0, mode: str | None = None) -> dict | None:
    from .research_audit import audit_report
    if not dir_path.exists():
        return None
    files = [p for p in dir_path.iterdir() if p.is_file()]
    md = _pick_md(files)
    if md is None:
        return None
    try:
        text = md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        log.warning("跳过暂时无法读取的报告 %s", md)
        return None
    if not text.strip():
        return None
    head = text[:20000]
    fm = _frontmatter(text)
    title_fm = TITLE_FM_RE.search(text)
    h1 = H1_RE.search(text)
    raw_title = _strip_quotes(
        fm.get("title")
        or (title_fm.group(1) if title_fm else None)
        or (h1.group(1) if h1 else None)
        or md.stem
    ) or md.stem
    date_match = DATE_FM_RE.search(text)
    if date_match and not re.match(r"^\d{4}-\d{2}-\d{2}$", report_date):
        report_date = date_match.group(1)

    raw_code = code or ""
    raw_market = market or ""
    market_hint = market_from_text(raw_market, raw_title)
    norm_code = extract_code(raw_title, raw_code, md.stem, market_hint)
    norm_market = infer_market(raw_market, raw_title, norm_code)
    name = derive_name(raw_title, norm_code)
    norm_title = normalize_title(raw_title, name, norm_code)

    rating = RATING_RE.search(head)
    quality, raw_quality = parse_quality(head)
    confidence, confidence_label, raw_confidence = parse_confidence(head)
    try:
        audit = audit_report(dir_path, text, report_date, norm_code, mode=mode)
        json.dumps(audit, allow_nan=False)
    except Exception:
        log.exception("报告核验异常 %s", md)
        audit = {"status": "blocked", "issues": [
            {"code": "audit_error", "level": "blocked", "message": "核验失败，请检查文件后重建索引。"}]}
    original = rating.group(1) if rating else None
    if audit.get("structured"):
        original = audit.get("raw_rating") or audit.get("rating") or original
        if audit.get("quality") is not None:
            quality = audit["quality"]
        if audit.get("confidence") is not None:
            confidence = audit["confidence"]
            confidence_label = confidence_label_for(confidence)
            raw_confidence = str(confidence)
    audit["confidence_mapped"] = bool(raw_confidence and not re.search(r"\d", raw_confidence))
    audit["rating_origin"] = ("已提取" if original else
                              "未识别" if re.search(r"评级\**\s*[：:|｜]", head) else "未提供")

    try:
        mtime = md.stat().st_mtime
    except OSError:
        mtime = None

    return {
        "id": _report_id(dir_path),
        "code": norm_code,
        "market": norm_market,
        "name": name,
        "report_date": report_date,
        "title": norm_title,
        "rating": original,
        "audit": audit,
        "body": text,
        "quality": quality,
        "confidence": confidence,
        "confidence_label": confidence_label,
        "raw_code": raw_code,
        "raw_market": raw_market,
        "raw_title": raw_title,
        "raw_quality": raw_quality,
        "raw_confidence": raw_confidence,
        "version": 1,
        "is_latest": 1,
        "file_mtime": mtime,
        "dir_suffix": dir_suffix,
        "dir_path": str(dir_path),
        "source": source,
    }


def _scan_tree(root: Path, source: str, items: list[dict], skipped: list[str]) -> None:
    if not root.exists():
        return
    for market_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for company_dir in sorted(p for p in market_dir.iterdir() if p.is_dir()):
            m = DIR_RE.match(company_dir.name)
            if not m:
                skipped.append(str(company_dir))
                continue
            item = scan_dir(company_dir, market_dir.name, m.group("code"), m.group("date"), source,
                            dir_suffix=_dir_suffix(company_dir.name))
            if item:
                items.append(item)
            else:
                skipped.append(str(company_dir))


_CLOSED = ("COALESCE((SELECT closed FROM report_checks WHERE report_checks.snapshot_id = reports.snapshot_id "
           "ORDER BY id DESC LIMIT 1), 0)")
# 仅含 legacy issue 的旧稿提取（无 research.json、其余核验均无问题）：单列展示，不计入待办。
_LEGACY_ONLY = (
    "(json_extract(audit_json, '$.status') = 'review' "
    "AND COALESCE(json_array_length(audit_json, '$.issues'), -1) = 1 "
    "AND json_extract(audit_json, '$.issues[0].code') = 'legacy')"
)
_NOT_PASSED = "(audit_json IS NULL OR json_extract(audit_json, '$.status') != 'passed')"
# 无效标记只存在 report_invalidations（元数据）；原文件与索引重扫均不受影响。
_INVALID_EXISTS = ("EXISTS (SELECT 1 FROM report_invalidations "
                   "WHERE report_invalidations.report_id = reports.id)")
_NOT_INVALID = ("NOT EXISTS (SELECT 1 FROM report_invalidations "
                "WHERE report_invalidations.report_id = reports.id)")
_DISPUTED = "COALESCE(json_extract(audit_json, '$.independent_review.status') IN ('hold','review'),0)"
_PENDING_SQL = (f"{_NOT_INVALID} AND ({_NOT_PASSED} OR {_DISPUTED}) AND {_CLOSED} = 0 "
                f"AND COALESCE({_LEGACY_ONLY}, 0) = 0")
_INVALID_FIELDS = (
    "(SELECT reason FROM report_invalidations "
    "WHERE report_invalidations.report_id = reports.id) AS invalid_reason,"
    "(SELECT created_at FROM report_invalidations "
    "WHERE report_invalidations.report_id = reports.id) AS invalid_at"
)
_VALID_GROUP_FIELDS = (
    "id,code,market,name,report_date,title,rating,quality,confidence,confidence_label,"
    "raw_code,raw_market,raw_title,raw_quality,raw_confidence,version,is_latest,file_mtime,"
    "dir_path,source,created_at,audit_json,snapshot_id," + _INVALID_FIELDS + ","
    + _CLOSED + " AS checked"
)
MAX_INVALID_REASON = 300


def _assign_versions(items: list[dict]) -> int:
    """同公司+同报告日分组编号；返回同组重复行数（version>1 的行数）。"""
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for it in items:
        key = (it["market"], it["code"] or it["name"], it["report_date"])
        groups.setdefault(key, []).append(it)
    duplicate_rows = 0
    for group in groups.values():
        group.sort(key=lambda x: (
            x["source"] == "workshop",
            x.get("dir_suffix") or 0,
            x["id"],
        ))
        for index, it in enumerate(group, 1):
            it["version"] = index
            it["is_latest"] = 1 if index == len(group) else 0
            if index > 1:
                duplicate_rows += 1
    return duplicate_rows


def initialize_audits() -> None:
    """旧库首次升级自动核验，本机无资产时保持原索引。"""
    with db.connect() as conn:
        if not conn.execute(
            "SELECT 1 FROM reports WHERE audit_json IS NULL OR "
            "(json_extract(audit_json, '$.structured') = 1 AND "
            "COALESCE(json_extract(audit_json, '$.independent_review.version'), '') <> ?) LIMIT 1",
            (REVIEW_VERSION,),
        ).fetchone():
            return
    try:
        scan_all()
    except Exception:
        log.exception("旧研报核验未完成，可在研报库刷新索引重试")


def _save_snapshot(conn, item: dict, now: str) -> int:
    payload = {k: item[k] for k in ("name", "source", "rating", "quality", "confidence", "audit")}
    content = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    digest = hashlib.sha256((content + "\0" + item["body"]).encode()).hexdigest()
    last = conn.execute("SELECT id,digest FROM report_snapshots WHERE report_id=? ORDER BY id DESC LIMIT 1",
                        (item["id"],)).fetchone()
    if last and last["digest"] == digest:
        return last["id"]
    cur = conn.execute(
        """INSERT INTO report_snapshots(report_id,code,market,report_date,version,captured_at,digest,payload,body)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (item["id"], item["code"], item["market"], item["report_date"], item["version"],
         now, digest, content, item["body"]))
    return cur.lastrowid


def snapshots_for(row: dict) -> list[dict]:
    # 无代码的专题只比较自身，避免串入其他主题。
    where, args = (("code=? AND market=?", (row["code"], row["market"])) if row.get("code")
                   else ("report_id=?", (row["id"],)))
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT id,report_id,report_date,version,captured_at,payload
                FROM report_snapshots WHERE {where} ORDER BY report_date DESC,version DESC,id DESC""",
            args).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item.update(json.loads(item.pop("payload")))
        if item["audit"]["status"] == "blocked" or held(item["audit"]):
            item["rating"] = None
            item["audit"].update(rating=None, margin=None)
        result.append(item)
    return result


def check_history(report_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT c.id,c.snapshot_id,c.note,c.checked_at,c.closed FROM report_checks c
               JOIN report_snapshots s ON s.id=c.snapshot_id WHERE s.report_id=? ORDER BY c.id DESC""",
            (report_id,)).fetchall()
    return [{**dict(r), "closed": bool(r["closed"])} for r in rows]


def record_check(report_id: str, snapshot_id: int, note: str, closed: bool) -> bool:
    # 只对当前快照登记。不得通过人工备注更改自动校验结果或解锁评级。
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO report_checks(snapshot_id,checked_at,note,closed)
               SELECT snapshot_id,?,?,? FROM reports WHERE id=? AND snapshot_id=?""",
            (datetime.now().isoformat(timespec="seconds"), note, int(closed), report_id, snapshot_id))
        return bool(cur.rowcount)


def mark_invalid(report_id: str, reason: str, source: str = "user") -> dict | None:
    """把报告标记为无效：只写元数据（幂等 upsert），不改文件/快照/索引。"""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("请填写标记无效的原因")
    if len(reason) > MAX_INVALID_REASON:
        raise ValueError(f"无效原因不能超过 {MAX_INVALID_REASON} 字")
    db.init_db()
    now = datetime.now().isoformat(timespec="seconds")
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM reports WHERE id=?", (report_id,)).fetchone():
            return None
        conn.execute(
            """INSERT INTO report_invalidations(report_id,reason,created_at,source)
               VALUES(?,?,?,?)
               ON CONFLICT(report_id) DO UPDATE SET
                 reason=excluded.reason, created_at=excluded.created_at, source=excluded.source""",
            (report_id, reason, now, source))
        row = conn.execute(
            "SELECT report_id,reason,created_at,source FROM report_invalidations WHERE report_id=?",
            (report_id,)).fetchone()
    return dict(row) if row else None


def clear_invalid(report_id: str) -> dict | None:
    """撤销无效标记（幂等）；报告不存在返回 None。"""
    db.init_db()
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM reports WHERE id=?", (report_id,)).fetchone():
            return None
        cur = conn.execute("DELETE FROM report_invalidations WHERE report_id=?", (report_id,))
        return {"cleared": bool(cur.rowcount)}


def _persist_report(conn, it: dict, now: str) -> int:
    snapshot_id = _save_snapshot(conn, it, now)
    conn.execute(
        """INSERT INTO reports(
               id,code,market,name,report_date,title,rating,quality,confidence,
               confidence_label,raw_code,raw_market,raw_title,raw_quality,raw_confidence,
               version,is_latest,file_mtime,dir_path,source,created_at,audit_json,snapshot_id)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             code=excluded.code, market=excluded.market, name=excluded.name,
             report_date=excluded.report_date, title=excluded.title, rating=excluded.rating,
             quality=excluded.quality, confidence=excluded.confidence,
             confidence_label=excluded.confidence_label,
             raw_code=excluded.raw_code, raw_market=excluded.raw_market,
             raw_title=excluded.raw_title, raw_quality=excluded.raw_quality,
             raw_confidence=excluded.raw_confidence, version=excluded.version,
             is_latest=excluded.is_latest, file_mtime=excluded.file_mtime,
             dir_path=excluded.dir_path, source=excluded.source,
             audit_json=excluded.audit_json, snapshot_id=excluded.snapshot_id""",
        (it["id"], it["code"], it["market"], it["name"], it["report_date"], it["title"],
         it["rating"], it["quality"], it["confidence"],
         it["confidence_label"], it["raw_code"], it["raw_market"], it["raw_title"],
         it["raw_quality"], it["raw_confidence"],
         it["version"], it["is_latest"], it["file_mtime"], it["dir_path"], it["source"], now,
         json.dumps(it["audit"], ensure_ascii=False, allow_nan=False), snapshot_id),
    )
    return snapshot_id


def rerun_independent(report_id: str, snapshot: int) -> dict:
    """重读当前目录，单篇幂等复核。失效快照不能覆盖新版本。"""
    with _scan_lock:
        row = get_report(report_id)
        if not row:
            raise FileNotFoundError("报告不存在")
        if row["snapshot_id"] != snapshot:
            raise ValueError("报告已修订，请刷新后核对")
        folder = Path(row["dir_path"])
        it = scan_dir(folder, row["raw_market"] or row["market"], row["raw_code"] or row["code"],
                      row["report_date"], row["source"], _dir_suffix(folder.name))
        if not it or it["id"] != report_id:
            raise FileNotFoundError("未找到可读取的原始研报，请刷新索引")
        if it["code"] != row["code"] or it["market"] != row["market"]:
            raise ValueError("标的已变化，请刷新研报索引")
        if not it["audit"].get("independent_review"):
            raise ValueError("该报告缺少有效 research.json，请补齐后刷新索引")
        it.update(version=row["version"], is_latest=row["is_latest"])
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM reports WHERE id=? AND snapshot_id=?",
                                (report_id, snapshot)).fetchone():
                raise ValueError("报告已修订，请刷新后核对")
            sid = _persist_report(conn, it, datetime.now().isoformat(timespec="seconds"))
        return {"snapshot_id": sid, "independent_review": it["audit"]["independent_review"]}


def scan_all() -> dict:
    with _scan_lock:
        return _scan_all()


def _scan_all() -> dict:
    """扫描两个来源并入库（按稳定 id upsert，幂等）。返回统计。"""
    s = get_settings()
    items: list[dict] = []
    skipped: list[str] = []
    _scan_tree(s.buffett_history_dir, "history", items, skipped)
    _scan_tree(s.out_root / "个股研究", "workshop", items, skipped)
    duplicate_rows = _assign_versions(items)

    db.init_db()  # 保证旧库已补齐 E2 增量列
    now = datetime.now().isoformat(timespec="seconds")
    with db.connect() as conn:
        before = conn.execute("SELECT COUNT(*) AS c FROM reports").fetchone()["c"]
        for it in items:
            _persist_report(conn, it, now)
        after = conn.execute("SELECT COUNT(*) AS c FROM reports").fetchone()["c"]
        stats = {
            "total": after,
            "unknown_market": conn.execute(
                "SELECT COUNT(*) AS c FROM reports WHERE market=?", (MARKET_UNKNOWN,)
            ).fetchone()["c"],
            "long_code": conn.execute(
                "SELECT COUNT(*) AS c FROM reports WHERE code IS NOT NULL AND LENGTH(code) > 12"
            ).fetchone()["c"],
            "duplicate_rows": duplicate_rows,
            "latest_rows": conn.execute(
                "SELECT COUNT(*) AS c FROM reports WHERE is_latest=1"
            ).fetchone()["c"],
            "normalized_rows": sum(
                1 for it in items
                if it["code"] != it["raw_code"] or it["market"] != it["raw_market"]
                or it["title"] != it["raw_title"]
            ),
        }
    return {
        "scanned": len(items), "db_before": before, "db_after": after,
        "skipped": skipped[:20], "skipped_count": len(skipped),
        "stats": stats,
    }


# ---- 查询 -----------------------------------------------------------------

def _to_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _is_legacy_only(audit) -> bool:
    if not isinstance(audit, dict) or audit.get("status") != "review":
        return False
    issues = audit.get("issues") or []
    return (isinstance(issues, list) and len(issues) == 1
            and isinstance(issues[0], dict) and issues[0].get("code") == "legacy")


def serialize_report(row: dict) -> dict:
    """DB 行 → API 输出：quality/confidence 统一为 int|null，is_latest 统一为 bool。"""
    d = dict(row)
    d["audit"] = json.loads(d.pop("audit_json", None) or "null")
    d["checked"] = bool(d.get("checked"))
    d["legacy_only"] = _is_legacy_only(d["audit"])
    d["invalid"] = d.get("invalid_at") is not None or d.get("invalid_reason") is not None
    d["invalid_reason"] = d.get("invalid_reason")
    d["invalid_at"] = d.get("invalid_at")
    # rating 保留原始文档索引的筛选语义，界面仅使用 display_rating。
    # 无效报告不参与评级展示；blocked 仍暂停展示。
    if held(d["audit"] or {}):
        d["audit"].update(rating=None, margin=None)
        d["display_rating"] = None
    elif d["invalid"]:
        d["display_rating"] = None
    else:
        d["display_rating"] = (d.get("rating")
                               if (d["audit"] or {}).get("status") in ("passed", "review")
                               else None)
    d["quality"] = _to_int(d.get("quality"))
    d["confidence"] = _to_int(d.get("confidence"))
    d["version"] = _to_int(d.get("version"))
    if d.get("is_latest") is None:
        d["is_latest"] = True  # 尚未扫描的旧行按最新版处理，避免前端整库消失
    else:
        d["is_latest"] = bool(d.get("is_latest"))
    return d


def _norm_source(source: str | None) -> str | None:
    if not source:
        return None
    value = source.strip()
    if value in ("", "全部", "all", "All", "ALL"):
        return None
    return SOURCE_ALIASES.get(value)  # 未知取值按“不过滤”处理


def _norm_market(market: str | None) -> str | None:
    if not market:
        return None
    value = market.strip()
    if value in ("", "全部", "all", "All", "ALL"):
        return None
    return value


def _norm_rating(rating: str | None) -> str | None:
    if not rating:
        return None
    value = rating.strip()
    if value in ("", "全部", "all", "All", "ALL"):
        return None
    return value


def _where(clauses: list[str], params: list, extra: list[str], extra_params: list) -> tuple[str, list]:
    all_clauses = list(clauses) + list(extra)
    sql = (" WHERE " + " AND ".join(all_clauses)) if all_clauses else ""
    return sql, list(params) + list(extra_params)


def list_reports(market: str | None = None, q: str | None = None, source: str | None = None,
                 rating: str | None = None, sort: str = "report_date_desc",
                 latest_only: bool = True, limit: int | None = None,
                 offset: int = 0, audit_status: str | None = None) -> dict:
    """筛选/排序/分页；保持 items 数组兼容旧前端，另返回 total 与分面计数。

    - pending=未通过且未人工复核的实质待办（排除仅含 legacy issue 的旧稿提取与无效报告）；
    - legacy=仅含 legacy issue 的旧稿提取（仍可按 review 检索，不改变 audit 判定）；
    - invalid=人工标记无效（仅元数据），不计入 pending/评级分面/其它核验分面；
    - counts_by_audit 为不受 audit_status 筛选影响的状态分面计数（仍受其它筛选约束）；
      invalid_count 为同范围的无效报告数（不改变既有 counts_by_audit 键集）。
    """
    scope_clauses: list[str] = []
    scope_params: list = []
    if latest_only:
        scope_clauses.append("(is_latest IS NULL OR is_latest = 1)")
    if q:
        like = f"%{q}%"
        scope_clauses.append("(name LIKE ? OR code LIKE ? OR title LIKE ?)")
        scope_params += [like, like, like]
    rating_f = _norm_rating(rating)
    if rating_f:
        scope_clauses.append(f"rating = ? AND {_NOT_INVALID}")
        scope_params.append(rating_f)
    market_f = _norm_market(market)
    source_f = _norm_source(source)

    status_clauses: list[str] = []
    status_params: list = []
    if audit_status in {"blocked", "review", "passed"}:
        status_clauses.append(f"{_NOT_INVALID} AND json_extract(audit_json, '$.status') = ?")
        status_params.append(audit_status)
    elif audit_status == "pending":
        status_clauses.append(_PENDING_SQL)
    elif audit_status == "independent":
        status_clauses.append(f"{_NOT_INVALID} AND {_DISPUTED}")
    elif audit_status == "legacy":
        status_clauses.append(f"{_NOT_INVALID} AND COALESCE({_LEGACY_ONLY}, 0) = 1")
    elif audit_status == "checked":
        status_clauses.append(f"{_NOT_INVALID} AND {_CLOSED} = 1")
    elif audit_status == "invalid":
        status_clauses.append(_INVALID_EXISTS)
    base_clauses = scope_clauses + status_clauses
    base_params = scope_params + status_params

    market_extra = (["source = ?"], [source_f]) if source_f else ([], [])
    source_extra = (["market = ?"], [market_f]) if market_f else ([], [])

    with db.connect() as conn:
        total_sql, total_params = _where(
            base_clauses, base_params,
            (["market = ?"] if market_f else []) + (["source = ?"] if source_f else []),
            ([market_f] if market_f else []) + ([source_f] if source_f else []),
        )
        total = conn.execute(f"SELECT COUNT(*) AS c FROM reports{total_sql}", total_params).fetchone()["c"]

        audit_sql, audit_params = _where(
            scope_clauses, scope_params,
            (["market = ?"] if market_f else []) + (["source = ?"] if source_f else []),
            ([market_f] if market_f else []) + ([source_f] if source_f else []),
        )
        audit_row = conn.execute(
            f"""SELECT
                COALESCE(SUM(CASE WHEN {_PENDING_SQL} THEN 1 ELSE 0 END), 0) AS pending,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND {_DISPUTED} THEN 1 ELSE 0 END), 0) AS independent,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND COALESCE({_LEGACY_ONLY}, 0) = 1 THEN 1 ELSE 0 END), 0) AS legacy,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND json_extract(audit_json, '$.status') = 'review' THEN 1 ELSE 0 END), 0) AS review,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND json_extract(audit_json, '$.status') = 'blocked' THEN 1 ELSE 0 END), 0) AS blocked,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND json_extract(audit_json, '$.status') = 'passed' THEN 1 ELSE 0 END), 0) AS passed,
                COALESCE(SUM(CASE WHEN {_NOT_INVALID} AND {_CLOSED} = 1 THEN 1 ELSE 0 END), 0) AS checked,
                COALESCE(SUM(CASE WHEN {_INVALID_EXISTS} THEN 1 ELSE 0 END), 0) AS invalid
              FROM reports{audit_sql}""", audit_params).fetchone()
        counts_by_audit = {k: int(audit_row[k]) for k in
                           ("pending", "legacy", "review", "blocked", "passed", "checked", "independent")}
        invalid_count = int(audit_row["invalid"])

        counts_by_market = {m: 0 for m in (*MARKET_WHITELIST, MARKET_UNKNOWN)}
        cm_sql, cm_params = _where(base_clauses, base_params, *market_extra)
        for row in conn.execute(
            f"SELECT COALESCE(NULLIF(market,''),'{MARKET_UNKNOWN}') AS k, COUNT(*) AS c "
            f"FROM reports{cm_sql} GROUP BY k", cm_params
        ).fetchall():
            counts_by_market[row["k"]] = row["c"]

        counts_by_source = {"history": 0, "workshop": 0}
        cs_sql, cs_params = _where(base_clauses, base_params, *source_extra)
        for row in conn.execute(
            f"SELECT source AS k, COUNT(*) AS c FROM reports{cs_sql} GROUP BY k", cs_params
        ).fetchall():
            if row["k"]:
                counts_by_source[row["k"]] = row["c"]

        rating_clauses = list(base_clauses)
        rating_params = list(base_params)
        if market_f:
            rating_clauses.append("market = ?")
            rating_params.append(market_f)
        if source_f:
            rating_clauses.append("source = ?")
            rating_params.append(source_f)
        rating_clauses += ["rating IS NOT NULL", "rating != ''", _NOT_INVALID]
        rating_sql, rating_sql_params = _where(rating_clauses, rating_params, [], [])
        counts_by_rating: dict[str, int] = {}
        for row in conn.execute(
            f"SELECT rating AS k, COUNT(*) AS c FROM reports{rating_sql} GROUP BY k",
            rating_sql_params,
        ).fetchall():
            counts_by_rating[row["k"]] = row["c"]

        item_sql, item_params = _where(
            base_clauses, base_params,
            (["market = ?"] if market_f else []) + (["source = ?"] if source_f else []),
            ([market_f] if market_f else []) + ([source_f] if source_f else []),
        )
        if sort == "quality_desc":
            item_sql += (" ORDER BY (quality IS NULL OR quality = '') ASC, "
                         "COALESCE(json_extract(audit_json, '$.score_scheme'), '') ASC, "
                         "CAST(quality AS INTEGER) DESC, report_date DESC, id")
        elif sort == "name_asc":
            item_sql += " ORDER BY name COLLATE NOCASE ASC, report_date DESC, id"
        else:
            item_sql += " ORDER BY report_date DESC, market, code, id"
        try:
            limit_i = 1000 if limit is None else max(0, min(int(limit), 1000))
        except (TypeError, ValueError):
            limit_i = 1000
        try:
            offset_i = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset_i = 0
        if limit_i is not None:
            item_sql += " LIMIT ?"
            item_params.append(limit_i)
        if offset_i:
            if limit_i is None:
                item_sql += " LIMIT -1"
            item_sql += " OFFSET ?"
            item_params.append(offset_i)

        rows = conn.execute(
            f"SELECT {_VALID_GROUP_FIELDS} FROM reports{item_sql}", item_params
        ).fetchall()
        items = [serialize_report(dict(r)) for r in rows]

    return {
        "items": items,
        "total": total,
        "counts_by_source": counts_by_source,
        "counts_by_market": counts_by_market,
        "counts_by_rating": counts_by_rating,
        "counts_by_audit": counts_by_audit,
        "invalid_count": invalid_count,
    }


def get_report(report_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(f"SELECT {_VALID_GROUP_FIELDS} FROM reports WHERE id=?", (report_id,)).fetchone()
        return dict(row) if row else None


def versions_for(row: dict) -> list[dict]:
    """同公司同报告日的其他版本（按 version 升序，不含当前 id）。"""
    key = row.get("code") or row.get("name") or ""
    if not key:
        return []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, version, rating, report_date, is_latest, "
            "CASE WHEN json_extract(audit_json,'$.status') IN ('review','passed') "
            "AND COALESCE(json_extract(audit_json,'$.independent_review.status'),'') <> 'hold' "
            "AND NOT EXISTS (SELECT 1 FROM report_invalidations v WHERE v.report_id = reports.id) "
            "THEN rating END AS display_rating, "
            "EXISTS (SELECT 1 FROM report_invalidations v WHERE v.report_id = reports.id) AS invalid "
            "FROM reports "
            "WHERE report_date=? AND COALESCE(NULLIF(code,''), name)=? AND id<>? AND market=? "
            "ORDER BY version, id",
            (row.get("report_date") or "", key, row.get("id"), row.get("market")),
        ).fetchall()
    return [
        {**dict(r), "version": _to_int(r["version"]),
         "is_latest": True if r["is_latest"] is None else bool(r["is_latest"]),
         "invalid": bool(r["invalid"])}
        for r in rows
    ]


def artifacts(dir_path: str) -> list[dict]:
    d = Path(dir_path)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.iterdir(), key=lambda x: x.name):
        if not p.is_file():
            continue
        kind = KIND_BY_SUFFIX.get(p.suffix.lower(), "other")
        out.append({"name": p.name, "kind": kind, "size": p.stat().st_size})
    out.sort(key=lambda x: (ARTIFACT_ORDER.index(x["kind"]) if x["kind"] in ARTIFACT_ORDER else 99, x["name"]))
    return out


def markdown_text(dir_path: str) -> str | None:
    d = Path(dir_path)
    if not d.exists():
        return None
    files = [p for p in d.iterdir() if p.is_file()]
    md = _pick_md(files)
    if md is None:
        return None
    return md.read_text(encoding="utf-8", errors="replace")


def primary_xlsx(dir_path: str) -> Path | None:
    d = Path(dir_path)
    if not d.exists():
        return None
    return _pick_artifact([p for p in d.iterdir() if p.is_file()], ".xlsx")


def primary_dashboard(dir_path: str) -> Path | None:
    d = Path(dir_path)
    if not d.exists():
        return None
    for suffix in (".html", ".svg", ".png"):
        found = _pick_artifact([p for p in d.iterdir() if p.is_file()], suffix)
        if found:
            return found
    return None
