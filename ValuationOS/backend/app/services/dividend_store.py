# -*- coding: utf-8 -*-
"""红利快照存储：校验后的读写、最新指针、搜索、API 只读组装。

原则：
- GET 只读本地 SQLite，不触网；
- 快照按 (code, asof) 唯一，新日期只插入、不改历史；同一 asof 重跑可修正；
- 刷新失败不改写数据行，只把上一快照标记 stale（并保留 stale_reason）；
- 缺失字段一律 NULL，绝不写 0。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from .. import db
from . import dividend_data as data
from . import market_temp

CORE_INDEX_ORDER = ["000922", "H30269", "930955", "CSPSADRP"]
AUTO_INDEX_CODES = ["000922", "H30269", "930955"]


# ---------------------------------------------------------------------------
# 写：元数据 / 日线 / 权重 / 行业 / 快照 / ETF / 篮子
# ---------------------------------------------------------------------------
def upsert_index_meta(meta: dict) -> None:
    fields = (
        "code", "name", "publisher", "base_date", "launch_date", "sample_size",
        "methodology_summary", "weighting", "rebalance", "constraints",
        "methodology_version", "methodology_effective", "source_url", "updated_at",
    )
    values = [meta.get(f) for f in fields]
    with db.connect() as conn:
        conn.execute(
            f"INSERT INTO dividend_index({','.join(fields)}) "
            f"VALUES({','.join('?' for _ in fields)}) "
            "ON CONFLICT(code) DO UPDATE SET " +
            ",".join(f"{f}=excluded.{f}" for f in fields if f != "code"),
            values,
        )


def write_daily(code: str, rows: list[dict], source: str, fetched_at: str) -> int:
    if not rows:
        return 0
    with db.connect() as conn:
        conn.executemany(
            "INSERT INTO dividend_index_daily"
            "(code,date,close,pe_ttm,amount,total_return,source,fetched_at) "
            "VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code,date) DO UPDATE SET close=excluded.close, "
            "pe_ttm=excluded.pe_ttm, "
            "amount=COALESCE(excluded.amount, dividend_index_daily.amount), "
            "total_return=excluded.total_return, "
            "source=excluded.source, fetched_at=excluded.fetched_at",
            [(code, r["date"], r.get("close"), r.get("pe_ttm"), r.get("amount"),
              r.get("total_return"), source, fetched_at) for r in rows],
        )
    return len(rows)


def write_weights(index_code: str, asof: str, rows: list[dict],
                  source: str, fetched_at: str) -> int:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM dividend_weight_snapshot WHERE index_code=? AND asof=?",
            (index_code, asof),
        )
        conn.executemany(
            "INSERT INTO dividend_weight_snapshot"
            "(index_code,asof,constituent_code,constituent_name,weight,"
            "industry_l1,industry_l2,source,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)",
            [(index_code, asof, r.get("code"), r.get("name"), r.get("weight"),
              r.get("industry_l1") or "未映射", r.get("industry_l2") or "未映射",
              source, fetched_at) for r in rows],
        )
    return len(rows)


def write_industry(index_code: str, asof: str, agg: dict,
                   source: str, level: int) -> None:
    rows = agg.get("level1" if level == 1 else "level2") or []
    coverage = agg.get("coverage")
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM dividend_industry_snapshot WHERE index_code=? AND asof=? AND level=?",
            (index_code, asof, level),
        )
        conn.executemany(
            "INSERT INTO dividend_industry_snapshot"
            "(index_code,asof,level,industry,weight,coverage,source) VALUES(?,?,?,?,?,?,?)",
            [(index_code, asof, level, r["industry"], r["weight"], coverage, source)
             for r in rows],
        )


def write_snapshot(snap: dict) -> None:
    fields = (
        "code", "asof", "close", "pe_ttm", "pe_pct_5y", "pe_pct_10y",
        "price_baseline", "price_band_low", "price_band_high", "price_z",
        "dy1", "dy2", "tr_1y", "tr_3y", "tr_5y", "weight_asof", "source",
        "fetched_at", "pe1", "pe2", "valuation_date", "manual", "stale",
        "stale_reason", "notes_json",
    )
    values = []
    for f in fields:
        v = snap.get(f)
        if f == "notes_json" and v is not None and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False)
        values.append(v)
    with db.connect() as conn:
        conn.execute(
            f"INSERT OR REPLACE INTO dividend_index_snapshot({','.join(fields)}) "
            f"VALUES({','.join('?' for _ in fields)})",
            values,
        )


def mark_index_stale(code: str, reason: str) -> None:
    """刷新失败：保留上一快照数据，只标 stale（没有历史快照则什么也不写）。"""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT asof FROM dividend_index_snapshot WHERE code=? "
            "ORDER BY asof DESC LIMIT 1", (code,),
        ).fetchone()
        if row is None:
            return
        conn.execute(
            "UPDATE dividend_index_snapshot SET stale=1, stale_reason=? "
            "WHERE code=? AND asof=?",
            (reason, code, row["asof"]),
        )


def upsert_etf(etf: dict) -> None:
    fields = (
        "code", "name", "index_code", "exchange", "price", "price_date",
        "shares", "aum_est", "pcf_date", "fee_manage", "fee_custody",
        "fee_note", "source", "fetched_at", "shares_date", "stale", "stale_reason",
    )
    values = [etf.get(f) for f in fields]
    with db.connect() as conn:
        conn.execute(
            f"INSERT INTO dividend_etf({','.join(fields)}) "
            f"VALUES({','.join('?' for _ in fields)}) "
            "ON CONFLICT(code) DO UPDATE SET " +
            ",".join(f"{f}=excluded.{f}" for f in fields if f != "code"),
            values,
        )


def mark_etf_stale(code: str, reason: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE dividend_etf SET stale=1, stale_reason=? WHERE code=?",
            (reason, code),
        )


def write_basket(code: str, asof: str, rows: list[dict], source: str,
                 fetched_at: str) -> int:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM dividend_etf_basket WHERE code=? AND asof=?", (code, asof)
        )
        conn.executemany(
            "INSERT INTO dividend_etf_basket"
            "(code,asof,constituent_code,constituent_name,weight,"
            "industry_l1,industry_l2,source,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)",
            [(code, asof, r.get("code"), r.get("name"), r.get("weight"),
              r.get("industry_l1") or "未映射", r.get("industry_l2") or "未映射",
              source, fetched_at) for r in rows],
        )
    return len(rows)


# ---------------------------------------------------------------------------
# 读：最新指针
# ---------------------------------------------------------------------------
def _rows(rows) -> list[dict]:
    return [dict(r) for r in rows]


def index_meta(code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM dividend_index WHERE code=?", (code,)).fetchone()
    meta = dict(row) if row else None
    static = data.CORE_INDICES.get(code)
    if static is None:
        return meta
    merged = {k: v for k, v in static.items() if k not in ("tr_code", "aliases")}
    if meta:
        merged.update({k: v for k, v in meta.items() if v is not None})
    merged["code"] = code
    merged["aliases"] = static.get("aliases") or []
    return merged


def all_index_metas() -> list[dict]:
    return [m for m in (index_meta(c) for c in CORE_INDEX_ORDER) if m]


def latest_snapshot(code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM dividend_index_snapshot WHERE code=? "
            "ORDER BY asof DESC LIMIT 1", (code,),
        ).fetchone()
    return dict(row) if row else None


def latest_weights(index_code: str) -> tuple[str | None, list[dict]]:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(asof) AS asof FROM dividend_weight_snapshot WHERE index_code=?",
            (index_code,),
        ).fetchone()
        asof = row["asof"] if row and row["asof"] else None
        if not asof:
            return None, []
        rows = conn.execute(
            "SELECT * FROM dividend_weight_snapshot WHERE index_code=? AND asof=? "
            "ORDER BY weight DESC", (index_code, asof),
        ).fetchall()
    return asof, _rows(rows)


def latest_industry(index_code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(asof) AS asof FROM dividend_industry_snapshot WHERE index_code=?",
            (index_code,),
        ).fetchone()
        asof = row["asof"] if row and row["asof"] else None
        if not asof:
            return None
        rows = conn.execute(
            "SELECT * FROM dividend_industry_snapshot WHERE index_code=? AND asof=? "
            "ORDER BY level, weight DESC", (index_code, asof),
        ).fetchall()
    rows = _rows(rows)
    l1 = [{"industry": r["industry"], "weight": r["weight"]}
          for r in rows if r["level"] == 1]
    l2 = [{"industry": r["industry"], "weight": r["weight"]}
          for r in rows if r["level"] == 2]
    source = rows[0]["source"] if rows else None
    coverage = rows[0]["coverage"] if rows else None
    return {"asof": asof, "source": source, "coverage": coverage,
            "level1": l1, "level2": l2}


def etf_row(code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM dividend_etf WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def all_etf_rows() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM dividend_etf").fetchall()
    by_code = {r["code"]: dict(r) for r in rows}
    return [by_code[c] for c in data.CORE_ETFS if c in by_code]


def latest_basket(code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(asof) AS asof FROM dividend_etf_basket WHERE code=?", (code,),
        ).fetchone()
        asof = row["asof"] if row and row["asof"] else None
        if not asof:
            return None
        rows = conn.execute(
            "SELECT * FROM dividend_etf_basket WHERE code=? AND asof=? "
            "ORDER BY weight DESC", (code, asof),
        ).fetchall()
    rows = _rows(rows)
    return {"asof": asof, "rows": rows,
            "source": rows[0]["source"] if rows else None}


def latest_daily_date(code: str) -> str | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(date) AS d FROM dividend_index_daily WHERE code=?", (code,),
        ).fetchone()
    return row["d"] if row and row["d"] else None


def daily_history(code: str, limit: int | None = None) -> list[dict]:
    """本地日线（升序）；limit 表示取最近 N 行（仍按日期升序返回）。"""
    with db.connect() as conn:
        if limit:
            rows = conn.execute(
                "SELECT date, close, pe_ttm, amount, total_return "
                "FROM dividend_index_daily WHERE code=? ORDER BY date DESC LIMIT ?",
                (code, int(limit)),
            ).fetchall()
            rows = list(reversed(rows))
        else:
            rows = conn.execute(
                "SELECT date, close, pe_ttm, amount, total_return "
                "FROM dividend_index_daily WHERE code=? ORDER BY date ASC",
                (code,),
            ).fetchall()
    return _rows(rows)


# ---------------------------------------------------------------------------
# 红利温度（同一五因子尺子）+ 序列端点
# ---------------------------------------------------------------------------
def _temperature_weights() -> dict:
    return dict(market_temp.WEIGHTS_PCT)


def dividend_temperature(code: str, rows: list[dict] | None = None) -> dict:
    """单只红利指数的温度（val=10 年 PE 分位；heat=成交额 750 日分位）。

    - CSPSADRP：manual / unavailable（无自动日线，不计算）；
    - amount 缺失/不足：partial=true，temp=null，但保留其余四因子并标注；
    - 不写 0、不造假。
    """
    if code == "CSPSADRP":
        return {
            "status": "manual",
            "available": False,
            "temp": None,
            "zone": None,
            "factors": {k: None for k in market_temp.WEIGHTS},
            "weights": _temperature_weights(),
            "partial": True,
            "asof": None,
            "note": "标普指数无自动日线/成交额：手工 factsheet，不计算温度",
        }
    rows = rows if rows is not None else daily_history(code)
    if not rows:
        return {
            "status": "unavailable",
            "available": False,
            "temp": None,
            "zone": None,
            "factors": {k: None for k in market_temp.WEIGHTS},
            "weights": _temperature_weights(),
            "partial": True,
            "asof": None,
            "note": "尚无本地日线；请先执行红利刷新",
        }
    if len(rows) < market_temp.POS_WINDOW:
        return {
            "status": "unavailable",
            "available": False,
            "temp": None,
            "zone": None,
            "factors": {k: None for k in market_temp.WEIGHTS},
            "weights": _temperature_weights(),
            "partial": True,
            "asof": rows[-1].get("date"),
            "note": f"本地日线不足 {market_temp.POS_WINDOW} 日，五因子样本不足，不计算",
        }
    factors_raw = market_temp.compute_factors(rows)
    temp_raw = market_temp.compute_temperature(factors_raw)
    factors_public = {k: (round(v, 1) if v is not None else None)
                      for k, v in factors_raw.items()}
    partial = temp_raw is None
    notes = ["同一五因子尺子：pos/ma/mom 用收盘价，val=10 年 PE 分位，"
             "heat=成交额热度（750 日分位）"]
    if factors_raw.get("heat") is None:
        notes.append("成交热度未接入（成交额缺失或不足 750 日）：温度暂不合成，"
                     "其余四因子仅供参考")
    if factors_raw.get("val") is None:
        notes.append("10 年 PE 样本不足，估值因子不可得")
    notes.append("位置标注/研究参考，不构成买卖建议")
    return {
        "status": "partial" if partial else "ok",
        "available": temp_raw is not None,
        "temp": round(temp_raw, 1) if temp_raw is not None else None,
        "zone": market_temp.zone_for(temp_raw),
        "factors": factors_public,
        "weights": _temperature_weights(),
        "contributions": market_temp.contributions_of(factors_raw),
        "partial": partial,
        "asof": rows[-1].get("date"),
        "note": "；".join(notes),
    }


def daily_series(code: str, days: int = 1825, points: int = 260) -> dict:
    """GET /api/dividend/index/{code}/series 的只读组装（本地 SQLite）。"""
    if code == "CSPSADRP":
        return {
            "code": code,
            "available": False,
            "asof": None,
            "reason": "标普指数无自动日线：手工 factsheet，不提供序列（不编造）",
            "source": None,
            "notes": ["历史数据标注，不构成投资建议"],
        }
    rows = daily_history(code)
    if not rows:
        return {
            "code": code,
            "available": False,
            "asof": None,
            "reason": "尚无本地日线；请先执行红利刷新",
            "source": None,
            "notes": ["历史数据标注，不构成投资建议"],
        }
    asof = rows[-1]["date"]
    cutoff = (date.fromisoformat(asof) - timedelta(days=int(days))).isoformat()
    window = [r for r in rows if r["date"] >= cutoff]
    if not window:
        window = rows[-1:]
    closes = [r.get("close") for r in window]
    valid_closes = [(i, c) for i, c in enumerate(closes) if c is not None]
    priority = ()
    if valid_closes:
        imin = min(valid_closes, key=lambda x: x[1])[0]
        imax = max(valid_closes, key=lambda x: x[1])[0]
        priority = (imin, imax)
    idx = market_temp.downsample_indices(len(window), points, priority=priority)
    sampled = [window[i] for i in idx]

    snap = latest_snapshot(code)
    if snap and snap.get("price_baseline") is not None:
        band = {
            "baseline": snap.get("price_baseline"),
            "low": snap.get("price_band_low"),
            "high": snap.get("price_band_high"),
            "z": snap.get("price_z"),
            "source": "dividend_index_snapshot",
        }
    else:
        tb = data.price_trend_band(rows, asof, 5)
        band = {"baseline": tb["baseline"], "low": tb["low"], "high": tb["high"],
                "z": tb["z"], "source": "本地复算（5 年 ±1σ）"}
    return {
        "code": code,
        "available": True,
        "asof": asof,
        "dates": [r["date"] for r in sampled],
        "close": [r.get("close") for r in sampled],
        "pe_ttm": [r.get("pe_ttm") for r in sampled],
        "total_return": [r.get("total_return") for r in sampled],
        "band": band,
        "source": (snap or {}).get("source") or data.SOURCE_CSI,
        "notes": [
            "只读本地 dividend_index_daily（按日期升序）；points 降采样保留首尾与收盘极值",
            "价格为指数收盘（非全收益）；total_return 缺失处为 null，不写 0",
            "历史数据标注，不构成投资建议",
        ],
    }


# ---------------------------------------------------------------------------
# 新鲜度 / 展示辅助
# ---------------------------------------------------------------------------
def _age_days(asof: str | None) -> int | None:
    if not asof:
        return None
    try:
        return (date.today() - date.fromisoformat(asof)).days
    except Exception:
        return None


def freshness(asof: str | None, stored_stale, stored_reason: str | None,
              max_days: int = data.STALE_DAYS) -> dict:
    age = _age_days(asof)
    reasons = []
    if stored_reason:
        reasons.append(stored_reason)
    if age is not None and age > max_days:
        reasons.append(f"数据已 {age} 天未更新")
    stale = bool(stored_stale) or (age is not None and age > max_days)
    return {"stale": stale, "stale_reason": "；".join(reasons) or None, "age_days": age}


def _top10_from_rows(rows: list[dict], n: int = 10) -> list[dict]:
    out = []
    for r in sorted(rows, key=lambda x: -(x.get("weight") or 0))[:n]:
        out.append({
            "code": r.get("constituent_code"),
            "name": r.get("constituent_name"),
            "weight": round(float(r.get("weight") or 0), 2),
            "industry_l1": r.get("industry_l1") or "未映射",
            "industry_l2": r.get("industry_l2") or "未映射",
        })
    return out


def _industry_from_rows(rows: list[dict], key: str) -> dict:
    """ETF 篮子行（含行业列）→ 一级/二级行业占比 + 覆盖率。"""
    buckets: dict[str, float] = {}
    total = 0.0
    unmapped = 0.0
    for r in rows:
        w = float(r.get("weight") or 0)
        if w <= 0:
            continue
        total += w
        ind = r.get(key) or "未映射"
        if ind == "未映射":
            unmapped += w
            continue
        buckets[ind] = buckets.get(ind, 0.0) + w
    return {
        "items": [{"industry": k, "weight": round(v, 2)}
                  for k, v in sorted(buckets.items(), key=lambda x: -x[1])],
        "coverage": round((total - unmapped) / total, 4) if total else 0.0,
    }


def _snapshot_notes(snap: dict) -> dict | None:
    raw = snap.get("notes_json")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# API 组装（GET 只读）
# ---------------------------------------------------------------------------
def _metrics_block(snap: dict | None) -> dict | None:
    if snap is None:
        return None
    return {
        "asof": snap.get("asof"),
        "close": snap.get("close"),
        "pe_ttm": snap.get("pe_ttm"),
        "pe_pct_5y": snap.get("pe_pct_5y"),
        "pe_pct_10y": snap.get("pe_pct_10y"),
        "pe1": snap.get("pe1"),
        "pe2": snap.get("pe2"),
        "valuation_date": snap.get("valuation_date"),
        "dy1": snap.get("dy1"),
        "dy2": snap.get("dy2"),
        "price_baseline": snap.get("price_baseline"),
        "price_band_low": snap.get("price_band_low"),
        "price_band_high": snap.get("price_band_high"),
        "price_z": snap.get("price_z"),
        "tr_1y": snap.get("tr_1y"),
        "tr_3y": snap.get("tr_3y"),
        "tr_5y": snap.get("tr_5y"),
        "weight_asof": snap.get("weight_asof"),
        "source": snap.get("source"),
        "fetched_at": snap.get("fetched_at"),
        "manual": bool(snap.get("manual")),
        "notes": _snapshot_notes(snap),
    }


def _etf_public(row: dict | None, *, include_basket: bool = False) -> dict | None:
    if row is None:
        return None
    fresh = freshness(row.get("price_date"), row.get("stale"), row.get("stale_reason"))
    out = {
        "code": row.get("code"),
        "name": row.get("name"),
        "index_code": row.get("index_code"),
        "exchange": row.get("exchange"),
        "price": row.get("price"),
        "price_date": row.get("price_date"),
        "shares": row.get("shares"),
        "shares_date": row.get("shares_date"),
        "aum_est": row.get("aum_est"),
        "aum_note": "规模=份额×收盘价（估算），不是基金净资产",
        "pcf_date": row.get("pcf_date"),
        "fee_manage": row.get("fee_manage"),
        "fee_custody": row.get("fee_custody"),
        "fee_note": row.get("fee_note"),
        "source": row.get("source"),
        "fetched_at": row.get("fetched_at"),
        "stale": fresh["stale"],
        "stale_reason": fresh["stale_reason"],
    }
    if include_basket:
        basket = latest_basket(row.get("code"))
        if basket:
            l1 = _industry_from_rows(basket["rows"], "industry_l1")
            l2 = _industry_from_rows(basket["rows"], "industry_l2")
            out["basket"] = {
                "asof": basket["asof"],
                "source": basket["source"],
                "count": len(basket["rows"]),
                "weight_sum": round(sum(float(r.get("weight") or 0)
                                        for r in basket["rows"]), 2),
                "top10": _top10_from_rows(basket["rows"]),
                "industry_l1": l1["items"],
                "industry_l2": l2["items"],
                "coverage": l1["coverage"],
                "note": "申赎篮子（PCF）口径，不等于官方指数权重",
            }
        else:
            out["basket"] = None
    return out


def _methodology_block(meta: dict, snap: dict | None) -> dict:
    weight_asof = snap.get("weight_asof") if snap else None
    effective = meta.get("methodology_effective")
    warning = None
    if effective and weight_asof and weight_asof < effective:
        warning = (f"编制生效日 {effective} 晚于当前权重日 {weight_asof}："
                   "当前数据为旧编制/旧样本，12-14 后需重新抓取")
    return {
        "summary": meta.get("methodology_summary"),
        "weighting": meta.get("weighting"),
        "rebalance": meta.get("rebalance"),
        "constraints": meta.get("constraints"),
        "version": meta.get("methodology_version"),
        "effective": effective,
        "source_url": meta.get("source_url"),
        "warning": warning,
    }


def index_payload(code: str, now: datetime | None = None) -> dict | None:
    meta = index_meta(code)
    if meta is None:
        return None
    snap = latest_snapshot(code)
    weight_asof, weight_rows = latest_weights(code)
    industry = latest_industry(code)
    top10 = _top10_from_rows(weight_rows)
    top10_source = "中证指数·成分权重" if weight_rows else None

    if code == "CSPSADRP":
        basket = latest_basket("562060")
        if basket and not weight_rows:
            industry = {
                "asof": basket["asof"],
                "source": basket["source"],
                "coverage": _industry_from_rows(basket["rows"], "industry_l1")["coverage"],
                "level1": _industry_from_rows(basket["rows"], "industry_l1")["items"],
                "level2": _industry_from_rows(basket["rows"], "industry_l2")["items"],
            }
            top10 = _top10_from_rows(basket["rows"])
            top10_source = f"ETF PCF 篮子（562060，{basket['asof']}）"

    metrics = _metrics_block(snap)
    fresh = freshness(snap.get("asof") if snap else None,
                      snap.get("stale") if snap else None,
                      snap.get("stale_reason") if snap else None)
    manual = bool(snap.get("manual")) if snap else False
    key = data.key_industries(industry["level1"], industry["level2"]) if industry else \
        {"bank": None, "energy": None, "consumer": None, "transport": None, "finance": None}
    etfs = [row for row in (etf_row(c) for c in data.etfs_for_index(code)) if row]
    industry_payload = None
    if industry:
        industry_payload = {
            "asof": industry["asof"],
            "source": industry["source"],
            "coverage": industry["coverage"],
            "level1": industry["level1"],
            "level2": industry["level2"],
            "key": key,
        }
    if code == "CSPSADRP" and industry_payload:
        industry_payload["note"] = "行业占比来自 562060 申赎篮子（PCF），非标普官方指数权重"

    out = {
        "code": code,
        "name": meta.get("name"),
        "publisher": meta.get("publisher"),
        "base_date": meta.get("base_date"),
        "launch_date": meta.get("launch_date"),
        "sample_size": meta.get("sample_size"),
        "methodology": _methodology_block(meta, snap),
        "metrics": metrics,
        "asof": (metrics or {}).get("asof"),
        "stale": fresh["stale"],
        "stale_reason": fresh["stale_reason"],
        "manual": manual,
        "temperature": dividend_temperature(code),
        "industry": industry_payload,
        "top10": top10 or None,
        "top10_source": top10_source,
        "etfs": [_etf_public(r) for r in etfs],
    }
    if code == "CSPSADRP":
        out["note"] = (
            "标普指数无自动行情/估值源：PE/股息率为手工 factsheet（2025-11-28），"
            "仅供历史参考，不参与自动分位；行业/前十大来自 562060 申赎篮子。"
        )
    if snap is None:
        out["note"] = "尚无快照；请先执行刷新"
    return out


def overview_payload(now: datetime | None = None) -> dict:
    cards = []
    auto_codes = ["000922", "H30269", "930955"]
    auto_stale = False
    latest_asof = None
    for code in CORE_INDEX_ORDER:
        meta = index_meta(code)
        if meta is None:
            continue
        snap = latest_snapshot(code)
        metrics = _metrics_block(snap) or {}
        fresh = freshness(snap.get("asof") if snap else None,
                          snap.get("stale") if snap else None,
                          snap.get("stale_reason") if snap else None)
        industry = latest_industry(code)
        key = data.key_industries(industry["level1"], industry["level2"]) \
            if industry else {"bank": None, "energy": None, "consumer": None,
                              "transport": None, "finance": None}
        if code in auto_codes:
            auto_stale = auto_stale or fresh["stale"]
            if metrics.get("asof") and (latest_asof is None or metrics["asof"] > latest_asof):
                latest_asof = metrics["asof"]
        cards.append({
            "code": code,
            "name": meta.get("name"),
            "publisher": meta.get("publisher"),
            "asof": metrics.get("asof"),
            "close": metrics.get("close"),
            "pe_ttm": metrics.get("pe_ttm"),
            "pe_pct_5y": metrics.get("pe_pct_5y"),
            "pe_pct_10y": metrics.get("pe_pct_10y"),
            "dy1": metrics.get("dy1"),
            "dy2": metrics.get("dy2"),
            "price_baseline": metrics.get("price_baseline"),
            "price_band_low": metrics.get("price_band_low"),
            "price_band_high": metrics.get("price_band_high"),
            "price_z": metrics.get("price_z"),
            "tr_1y": metrics.get("tr_1y"),
            "tr_3y": metrics.get("tr_3y"),
            "tr_5y": metrics.get("tr_5y"),
            "weight_asof": metrics.get("weight_asof"),
            "valuation_date": metrics.get("valuation_date"),
            "methodology_version": meta.get("methodology_version"),
            "methodology_effective": meta.get("methodology_effective"),
            "industry_asof": industry.get("asof") if industry else None,
            "industry_source": industry.get("source") if industry else None,
            "key_industries": key,
            "manual": bool(snap.get("manual")) if snap else False,
            "stale": fresh["stale"],
            "stale_reason": fresh["stale_reason"],
            "source": (metrics.get("source") if snap else None),
            "fetched_at": metrics.get("fetched_at"),
            "temperature": dividend_temperature(code),
        })
    etfs = []
    for code, static in data.CORE_ETFS.items():
        row = etf_row(code)
        if row:
            pub = _etf_public(row)
        else:
            pub = {
                "code": code, "name": static["name"],
                "index_code": static["index_code"], "exchange": static["exchange"],
                "price": None, "price_date": None,
                "shares": None, "shares_date": None, "aum_est": None,
                "aum_note": "规模=份额×收盘价（估算），不是基金净资产",
                "pcf_date": None,
                "fee_manage": static.get("fee_manage"),
                "fee_custody": static.get("fee_custody"),
                "fee_note": static.get("fee_note"),
                "source": None, "fetched_at": None,
                "stale": True, "stale_reason": "尚无快照；请先执行刷新",
            }
        etfs.append(pub)
        auto_stale = auto_stale or pub["stale"]
    last_run = latest_run()
    return {
        "asof": latest_asof,
        "indices": cards,
        "etfs": etfs,
        "last_run": run_payload(last_run),
        "stale": auto_stale,
    }


def compare_payload(codes: list[str]) -> dict:
    items = []
    for code in codes:
        item = index_payload(code)
        if item is not None:
            items.append(item)
    asofs = [i.get("asof") for i in items if i.get("asof")]
    return {"codes": codes, "asof": max(asofs) if asofs else None, "items": items}


# ---------------------------------------------------------------------------
# 搜索
# ---------------------------------------------------------------------------
def search(q: str, limit: int = 20) -> list[dict]:
    items = data.search_entities(q, limit=limit)
    out = []
    for item in items:
        if item["type"] == "index":
            meta = index_meta(item["code"])
            snap = latest_snapshot(item["code"]) if meta else None
            out.append({**item, "subtitle": meta.get("publisher") if meta else None,
                        "has_data": snap is not None})
        else:
            row = etf_row(item["code"])
            meta = data.CORE_ETFS.get(item["code"], {})
            out.append({**item, "subtitle": f"跟踪 {meta.get('index_code')}",
                        "has_data": row is not None})
    return out


# ---------------------------------------------------------------------------
# 运行台账（dividend_refresh_runs）
# ---------------------------------------------------------------------------
def start_record(trigger: str, run_id: str, started_at: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO dividend_refresh_runs(id,trigger,status,stage,started_at) "
            "VALUES(?,?,?,?,?)",
            (run_id, trigger, "running", "start", started_at),
        )


def set_stage(run_id: str, stage: str) -> None:
    try:
        with db.connect() as conn:
            conn.execute("UPDATE dividend_refresh_runs SET stage=? WHERE id=?",
                         (stage, run_id))
    except Exception:
        pass


def finish_record(run_id: str, status: str, *, stage: str | None,
                  finished_at: str, error: str | None = None,
                  summary: dict | None = None) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE dividend_refresh_runs SET status=?, stage=?, finished_at=?, "
            "error=?, summary_json=? WHERE id=?",
            (status, stage, finished_at, error,
             json.dumps(summary, ensure_ascii=False) if summary is not None else None,
             run_id),
        )


def mark_interrupted(reason: str, finished_at: str) -> int:
    try:
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE dividend_refresh_runs SET status='failed', finished_at=?, "
                "error=? WHERE status='running'", (finished_at, reason),
            )
            return int(cur.rowcount or 0)
    except Exception:
        return 0


def get_run(run_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM dividend_refresh_runs WHERE id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def latest_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM dividend_refresh_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def list_runs(limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM dividend_refresh_runs ORDER BY started_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return _rows(rows)


def runs_today(day_iso: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM dividend_refresh_runs WHERE started_at LIKE ? "
            "ORDER BY started_at ASC", (f"{day_iso}%",),
        ).fetchall()
    return _rows(rows)


def running_run() -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM dividend_refresh_runs WHERE status='running' "
            "ORDER BY started_at DESC LIMIT 1",
        ).fetchone()
    return dict(row) if row else None


def duration_s(run: dict | None) -> float | None:
    if not run or not run.get("finished_at"):
        return None
    try:
        started = datetime.fromisoformat(run["started_at"])
        finished = datetime.fromisoformat(run["finished_at"])
        return round((finished - started).total_seconds(), 1)
    except Exception:
        return None


def run_payload(run: dict | None) -> dict | None:
    if not run:
        return None
    summary = None
    if run.get("summary_json"):
        try:
            summary = json.loads(run["summary_json"])
        except Exception:
            summary = None
    return {
        "id": run.get("id"),
        "trigger": run.get("trigger"),
        "status": run.get("status"),
        "stage": run.get("stage"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "duration_s": duration_s(run),
        "error": run.get("error"),
        "summary": summary,
    }
