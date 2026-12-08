# -*- coding: utf-8 -*-
"""研报索引：扫描库内报告目录（工坊输出 + 大土豆历史），解析元数据并入库。"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

from .. import db
from ..config import get_settings

DIR_RE = re.compile(r"^(?P<code>.+?)-(?P<date>\d{4}-\d{2}-\d{2})$")
RATING_RE = re.compile(
    r"(?:评级|结论)\**\s*[：:|｜]\s*[|*\s]*(买入|增持|减持|卖出|中性|便宜|合理偏低|合理偏贵|合理|昂贵)"
)
QUALITY_RE = re.compile(r"质量分\**\s*[：:|｜]\s*[|*\s]*(\d{1,3}(?:\.\d+)?)")
CONF_RE = re.compile(r"置信度\**\s*[：:|｜]\s*[|*\s]*(中高|中低|高|中|低|0?\.\d+)")
TITLE_FM_RE = re.compile(r"^title:\s*(.+?)\s*$", re.M)
H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
DATE_FM_RE = re.compile(r"^date:\s*(\d{4}-\d{2}-\d{2})", re.M)
NAME_RE = re.compile(r"^(.+?)[（(]")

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


def scan_dir(dir_path: Path, market: str, code: str, report_date: str, source: str) -> dict | None:
    if not dir_path.exists():
        return None
    files = [p for p in dir_path.iterdir() if p.is_file()]
    md = _pick_md(files)
    if md is None:
        return None
    try:
        text = md.read_text(encoding="utf-8", errors="replace")
    except Exception:
        text = ""
    head = text[:20000]
    fm = _frontmatter(text)
    title_fm = TITLE_FM_RE.search(text)
    h1 = H1_RE.search(text)
    title = _strip_quotes(
        fm.get("title")
        or (title_fm.group(1) if title_fm else None)
        or (h1.group(1) if h1 else None)
        or md.stem
    ) or md.stem
    date_match = DATE_FM_RE.search(text)
    if date_match and not re.match(r"^\d{4}-\d{2}-\d{2}$", report_date):
        report_date = date_match.group(1)
    name_match = NAME_RE.match(title)
    name = name_match.group(1).strip() if name_match else code
    rating = RATING_RE.search(head)
    quality = QUALITY_RE.search(head)
    conf = CONF_RE.search(head)
    return {
        "id": _report_id(dir_path),
        "code": code,
        "market": market,
        "name": name,
        "report_date": report_date,
        "title": title,
        "rating": rating.group(1) if rating else None,
        "quality": int(round(float(quality.group(1)))) if quality else None,
        "confidence": conf.group(1) if conf else None,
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
            item = scan_dir(company_dir, market_dir.name, m.group("code"), m.group("date"), source)
            if item:
                items.append(item)
            else:
                skipped.append(str(company_dir))


def scan_all() -> dict:
    """扫描两个来源并入库（upsert）。返回统计。"""
    s = get_settings()
    items: list[dict] = []
    skipped: list[str] = []
    _scan_tree(s.buffett_history_dir, "history", items, skipped)
    _scan_tree(s.out_root / "个股研究", "workshop", items, skipped)

    now = datetime.now().isoformat(timespec="seconds")
    with db.connect() as conn:
        before = conn.execute("SELECT COUNT(*) AS c FROM reports").fetchone()["c"]
        for it in items:
            conn.execute(
                """INSERT INTO reports(id,code,market,name,report_date,title,rating,quality,confidence,dir_path,source,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     code=excluded.code, market=excluded.market, name=excluded.name,
                     report_date=excluded.report_date, title=excluded.title, rating=excluded.rating,
                     quality=excluded.quality, confidence=excluded.confidence,
                     dir_path=excluded.dir_path, source=excluded.source""",
                (it["id"], it["code"], it["market"], it["name"], it["report_date"], it["title"],
                 it["rating"], it["quality"], it["confidence"], it["dir_path"], it["source"], now),
            )
        after = conn.execute("SELECT COUNT(*) AS c FROM reports").fetchone()["c"]
    return {"scanned": len(items), "db_before": before, "db_after": after, "skipped": skipped[:20],
            "skipped_count": len(skipped)}


def list_reports(market: str | None = None, q: str | None = None, limit: int = 500) -> list[dict]:
    where, params = [], []
    if market:
        where.append("market = ?")
        params.append(market)
    if q:
        where.append("(name LIKE ? OR code LIKE ? OR title LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like]
    sql = "SELECT id,code,market,name,report_date,title,rating,quality,confidence,dir_path,source FROM reports"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY report_date DESC, market, code LIMIT {int(limit)}"
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_report(report_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        return dict(row) if row else None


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
