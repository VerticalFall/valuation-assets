# -*- coding: utf-8 -*-
"""国家队 payload 读取、校验与摘要计算（不联网）。

红线校验（对应 SKILL.md 六条红线）
- 红线1：东财 f84 份额只允许在官方份额缺失时兜底，不得冒充官方份额日；
- 红线2：当日净申赎基准必须是上一交易日官方份额（S0 < S），禁止当日减当日；
- 红线3：跨期同比/环比未核验复权时 hist.verified=false，API 明确不展示；
- 红线4：16 只 / 沪市 11 只 / 深市 5 只口径固定并输出桥接关系；
- 红线5：缺份额/价格时金额字段为 null + 缺失清单，绝不写 0。

N3/N4/N5（2026-12-11 口径修正，只读推导，不写盘）
- 深市 asof/stale 以 5 只 ETF 实际 shDay 为事实源；页未取全或目标未全命中时
  回退最近完整命中日并显式 stale（当前为 2026-11-06）；
- holdings_estimate 按既有方法复算三档 7,498 / 8,536 / 10,870 亿，标记推算/非官方；
- metrics_meta 标注累计净申购/当日净申购/总规模的口径、起点、估值价与 as-of，
  11,896 亿是 16 只全体持有人总规模，不是国家队持仓。
"""
from __future__ import annotations

import json
from pathlib import Path

from ...config import DATA_DIR

NT_DATA_DIR = DATA_DIR / "national_team"
PAYLOAD_PATH = NT_DATA_DIR / "payload.json"

EXPECTED_TOTAL = 16
EXPECTED_SSE = 11
EXPECTED_SZSE = 5


class PayloadError(ValueError):
    """payload 结构/红线校验失败。"""


def load_raw(path: Path | str | None = None) -> dict:
    p = Path(path or PAYLOAD_PATH)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PayloadError(f"payload 不存在：{p}") from None
    except Exception as e:  # JSON 损坏 / 编码错误
        raise PayloadError(f"payload 读取失败：{type(e).__name__}: {e}") from None


def _load_szse_sidecar(payload_path: Path) -> dict | None:
    """读取 payload 同目录的 szse_meta.json（只读，缺失/损坏返回 None）。"""
    try:
        meta = json.loads((payload_path.parent / "szse_meta.json").read_text(encoding="utf-8"))
        return meta if isinstance(meta, dict) else None
    except Exception:
        return None


def load_payload(path: Path | str | None = None, *, rmse_max: float = 100.0) -> dict:
    p = Path(path or PAYLOAD_PATH)
    return validate_payload(load_raw(p), rmse_max=rmse_max,
                            szse_meta=_load_szse_sidecar(p))


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _day(v) -> str | None:
    s = str(v or "").strip()
    return s or None


def _derive_szse_freshness(etfs: list[dict], payload: dict, latest_td) -> dict:
    """深市份额日/新鲜度以 5 只 ETF 的实际 shDay 为事实源，防御性校正。

    背景：12-10 深交所 79 页只抓到 2 页、0/5 命中，旧构建仍写入
    asof_share_szse=12-10 且 szse_stale=false。这里不信任单一元数据字段：
    - 逐只 shDay 缺失 → asof=None、stale=true；
    - 声明的 asof 与 shDay 不一致 → 取较早值（保守），stale 以最近交易日重算；
    - 只有 5 只全部落在同一较新日期时才会判非 stale。
    """
    szse_etfs = [e for e in etfs if str(e.get("code") or "").startswith("159")]
    days = [d for d in (_day(e.get("shDay")) for e in szse_etfs) if d]
    claimed = _day(payload.get("asof_share_szse"))
    asof = min(days + ([claimed] if claimed else [])) if days else None
    derived_stale = bool(asof is None or (latest_td and asof < str(latest_td)))
    stale = bool(payload.get("szse_stale")) or derived_stale
    missing = [
        str(e.get("code")) for e in szse_etfs
        if _day(e.get("shDay")) is None or (_day(e.get("shDay")) or "") < (asof or "")
    ]
    f84_codes = [str(e.get("code")) for e in szse_etfs
                 if str(e.get("shSource") or "") == "f84"]
    return {
        "asof": asof,
        "claimed": claimed,
        "stale": stale,
        "missing": missing,
        "f84_codes": f84_codes,
        "fallback": bool(claimed and claimed != asof),
    }


def _latest_attempt(payload: dict, szse_meta: dict | None) -> dict | None:
    """最近一次深市抓取的页数/命中信息（payload 内嵌优先，其次同目录 szse_meta）。"""
    embedded = (payload.get("szse_share_meta") or {}).get("latest_attempt")
    if isinstance(embedded, dict) and embedded:
        return embedded
    if not isinstance(szse_meta, dict) or not szse_meta.get("date"):
        return None
    watch_hit = szse_meta.get("watch_hit")
    if not isinstance(watch_hit, dict):
        watch_hit = {}
    attempt_complete = szse_meta.get("attempt_complete")
    if attempt_complete is None:
        attempt_complete = bool(szse_meta.get("pages_ok")) and not (
            szse_meta.get("szse_missing") or [])
    return {
        "date": szse_meta.get("date"),
        "pages_ok": szse_meta.get("pages_ok"),
        "pagecount": szse_meta.get("pagecount"),
        "pages_fetched": szse_meta.get("pages_fetched"),
        "hit": sum(1 for v in watch_hit.values() if v) if watch_hit else None,
        "watch_total": EXPECTED_SZSE if watch_hit else None,
        "watch_hit": watch_hit or None,
        "szse_missing": list(szse_meta.get("szse_missing") or []),
        "attempt_complete": bool(attempt_complete),
        "accepted": szse_meta.get("accepted"),
        "updated": szse_meta.get("updated"),
    }


def _holdings_estimate(etfs: list[dict], *, price_date, share_date,
                       szse_asof, szse_stale) -> dict:
    """按既有方法复算国家队持仓三档估算（只读，不引入新方法/系数）。

    与归档值 7,498 / 8,536 / 10,870 亿一致：
      保守 = 存量 70% + 宽基新增；中性 = 存量 80% + 宽基新增 + 成长新增 30%；
      激进 = 全部计入（上界）。
    存量 = Σ instv（6/30 非个人份额 × 最新价）；新增 = Σ addv（份额净增 × 最新价）。
    11,896 亿是 16 只全体持有人总规模，不是这里的持仓估算。
    """
    stock = wide = growth = 0.0
    missing = []
    for e in etfs:
        instv = _num(e.get("instv"))
        addv = _num(e.get("addv"))
        if instv is None or addv is None or e.get("wide") is None:
            missing.append(str(e.get("code")))
            continue
        stock += instv
        if e.get("wide"):
            wide += addv
        else:
            growth += addv
    out = {
        "available": False,
        "estimated": True,
        "official": False,
        "as_of": price_date or share_date,
        "share_asof": {"sse": share_date, "szse": szse_asof},
        "szse_stale": bool(szse_stale),
        "unit": "亿元",
        "anchor": "2026-06-30 非个人存量按最新价重估 + 2026-07-01 以来份额净增按最新价归因",
        "assumptions": {
            "stock_conservative": 0.7,
            "stock_neutral": 0.8,
            "stock_aggressive": 1.0,
            "growth_add_conservative": 0.0,
            "growth_add_neutral": 0.3,
            "growth_add_aggressive": 1.0,
            "personal_share_frozen": True,
        },
        "conservative": None,
        "neutral": None,
        "aggressive": None,
        "range": None,
    }
    if missing:
        out["missing"] = missing
        out["note"] = "缺 instv/addv 组件，不估算、不写 0"
        return out
    # 档位按亿元整数展示（与归档 7,498 / 8,536 / 10,870 亿口径一致）
    conservative = float(round(stock * 0.7 + wide))
    neutral = float(round(stock * 0.8 + wide + growth * 0.3))
    aggressive = float(round(stock + wide + growth))
    deep = ""
    if szse_stale:
        deep = (f"深市 5 只份额日为 {szse_asof or '缺失'}（旧值），估算偏低；"
                if szse_asof else "深市 5 只份额日缺失，估算偏低；")
    out.update({
        "available": True,
        "conservative": conservative,
        "neutral": neutral,
        "aggressive": aggressive,
        "range": [conservative, aggressive],
        "components": {
            "stock_revalued": round(stock, 1),
            "wide_add": round(wide, 1),
            "growth_add": round(growth, 1),
        },
        "note": ("推算/非官方、非单值：保守=存量 70%+宽基新增；"
                 "中性=存量 80%+宽基新增+成长新增 30%；激进=全部计入（上界）。"
                 + deep + "不得当作官方持仓或单点精确值。"),
    })
    return out


def _metrics_meta(*, daily_dates, share_date, price_date, szse_asof,
                  szse_stale, net_sse, cum_net, full_net,
                  total_mv, roll_add, szse_mv_pct) -> dict:
    """核心指标的显性口径元数据（只加标签，不改数值）。"""
    start = str(daily_dates[0]) if daily_dates else None
    total_note = "份额×收盘价；16 只 ETF 全体持有人总规模，不是国家队持仓"
    if szse_stale:
        total_note += f"；深市 5 只份额日为 {szse_asof or '缺失'}（旧值，已标 stale）"
    if szse_mv_pct is not None:
        total_note += f"，约占 {szse_mv_pct}%"
    return {
        "cum_net": {
            "name": "沪市 11 只 ETF 累计净申购（推算）",
            "value": cum_net,
            "scope": "sse_11",
            "start": start,
            "asof": share_date,
            "price_asof": price_date or share_date,
            "valuation": "latest_price",
            "estimated": True,
            "official": False,
            "unit": "亿元",
            "note": "份额差×最新价逐日累加；推算/上界，非官方披露，也不是国家队专属买入",
        },
        "net_sse": {
            "name": "沪市 11 只最新份额日净申购（推算）",
            "value": net_sse,
            "scope": "sse_11",
            "start": None,
            "asof": share_date,
            "price_asof": price_date or share_date,
            "valuation": "latest_price",
            "estimated": True,
            "official": False,
            "unit": "亿元",
            "note": "宽基+成长申赎轧差（份额差×最新价），与累计口径同源",
        },
        "full_net": {
            "name": "16 只全口径最新份额日净申购（推算）",
            "value": full_net,
            "scope": "all_16",
            "start": None,
            "asof": share_date,
            "price_asof": price_date or share_date,
            "valuation": "latest_price",
            "estimated": True,
            "official": False,
            "unit": "亿元",
            "note": "深市无日频份额、且份额日与沪市不同；缺失时待披露，不写 0",
        },
        "total_mv": {
            "name": "16 只 ETF 全体持有人总规模",
            "value": total_mv,
            "scope": "all_16",
            "start": None,
            "asof": price_date or share_date,
            "valuation": "close_price",
            "estimated": False,
            "official": False,
            "is_holdings": False,
            "unit": "亿元",
            "share_asof": {"sse": share_date, "szse": szse_asof},
            "szse_stale": bool(szse_stale),
            "note": total_note,
        },
        "roll_add": {
            "name": "16 只 ETF 自 2026-07-01 新增份额市值（推算）",
            "value": roll_add,
            "scope": "all_16",
            "start": "2026-07-01",
            "base": "2026-06-30",
            "asof": price_date or share_date,
            "price_asof": price_date or share_date,
            "valuation": "latest_price",
            "estimated": True,
            "official": False,
            "unit": "亿元",
            "precision_note": "逐只 addv 合计后保留 1 位小数；roll.add 为整数舍入值（8,180）",
            "note": "16 只份额净增×最新价合计，不是国家队持仓；非官方口径"
                    + (f"；深市 5 只份额日为 {szse_asof}" if szse_asof else ""),
        },
    }


def validate_payload(payload: dict, *, rmse_max: float = 100.0,
                     szse_meta: dict | None = None) -> dict:
    """校验 payload 并返回 API 摘要；结构/红线违规抛 PayloadError。"""
    if not isinstance(payload, dict):
        raise PayloadError("payload 不是 JSON 对象")

    # ---- 结构 ----
    etfs = payload.get("etfs")
    if not isinstance(etfs, list) or len(etfs) != EXPECTED_TOTAL:
        raise PayloadError(f"etfs 必须为 {EXPECTED_TOTAL} 只，实际 {len(etfs) if isinstance(etfs, list) else '非数组'}")
    codes = [str(e.get("code") or "") for e in etfs]
    if len(set(codes)) != EXPECTED_TOTAL or any(not c for c in codes):
        raise PayloadError("etfs 代码缺失或重复")
    sse_codes = [c for c in codes if not c.startswith("159")]
    szse_codes = [c for c in codes if c.startswith("159")]
    if len(sse_codes) != EXPECTED_SSE or len(szse_codes) != EXPECTED_SZSE:
        raise PayloadError(
            f"口径桥接异常：沪市 {len(sse_codes)} 只 / 深市 {len(szse_codes)} 只，应为 11/5")

    seq = payload.get("seq")
    if not isinstance(seq, dict) or not seq.get("dates"):
        raise PayloadError("seq.dates 缺失")
    n = len(seq["dates"])
    for k in ("bw", "bg"):
        if not isinstance(seq.get(k), list) or len(seq[k]) != n:
            raise PayloadError(f"seq.{k} 与 seq.dates 长度不一致")

    ref = payload.get("ref")
    if not isinstance(ref, dict):
        raise PayloadError("ref 缺失")
    for k in ("S", "S0", "P", "sh0", "pxS"):
        if k not in ref:
            raise PayloadError(f"ref.{k} 缺失")
    if not isinstance(ref.get("sh0"), dict) or not isinstance(ref.get("pxS"), dict):
        raise PayloadError("ref.sh0 / ref.pxS 必须是对象")

    daily = payload.get("daily")
    if not isinstance(daily, dict) or not daily.get("dates") or not daily.get("cum"):
        raise PayloadError("daily.dates / daily.cum 缺失")

    if "asof_share" not in payload or "asof_price" not in payload:
        raise PayloadError("缺少 asof_share / asof_price 元数据")

    # ---- 红线2：基准必须是上一交易日 ----
    s_share, s0 = str(ref["S"]), str(ref["S0"])
    if not s_share or not s0:
        raise PayloadError("ref.S / ref.S0 为空")
    if s0 >= s_share:
        raise PayloadError(f"红线2：上一交易日基准 S0={s0} 必须早于份额日 S={s_share}")
    last_sh = seq.get("lastSh") or {}
    common = [c for c in sse_codes
              if c in last_sh and _num(ref["sh0"].get(c)) is not None]
    if common and len(common) == len(sse_codes):
        if all(abs(float(last_sh[c]) - float(ref["sh0"][c])) < 1e-6 for c in common):
            raise PayloadError("红线2：ref.sh0 与当日份额完全相同（疑似当日份额减当日份额）")

    # ---- 红线1：f84 兜底不得冒充官方份额日 ----
    f84_codes = []
    for e in etfs:
        src = str(e.get("shSource") or "unknown")
        if src == "f84":
            f84_codes.append(e["code"])
            if e.get("shDay") == payload.get("asof_share"):
                raise PayloadError(
                    f"红线1：{e['code']} 用东财 f84 兜底值冒充官方份额日 {e['shDay']}")

    # ---- 日期与 stale ----
    share_date = str(payload.get("asof_share") or ref["S"])
    price_date = payload.get("asof_price")
    latest_td = payload.get("latest_trading_day")
    share_stale = payload.get("share_stale")
    if share_stale is None:
        share_stale = bool(latest_td and share_date < str(latest_td))
    price_stale = payload.get("price_stale")
    if price_stale is None:
        price_stale = bool(price_date is None or share_date != str(price_date))
    stale = bool(share_stale or price_stale)

    # 深市只有最新一期官方表：以逐只 shDay 为事实源校正 asof/stale（N3）。
    # 12-10 只抓到 2/79 页、0/5 命中时，必须回退到最近完整命中日并显式 stale。
    szse_info = _derive_szse_freshness(etfs, payload, latest_td)
    szse_share_date = szse_info["asof"]
    szse_stale = bool(szse_info["stale"])

    # ---- 规模与净申购 ----
    mv_vals = [_num(e.get("mv")) for e in etfs]
    total_mv_missing = [e["code"] for e, v in zip(etfs, mv_vals) if v is None]
    total_mv = None if total_mv_missing else round(sum(v for v in mv_vals), 1)

    cov = seq.get("cov")
    cov_ok = True
    if isinstance(cov, list) and cov:
        try:
            cov_ok = int(cov[-1]) >= 10
        except (TypeError, ValueError):
            cov_ok = True
    net_wide = round(float(seq["bw"][-1]), 1) if cov_ok else None
    net_growth = round(float(seq["bg"][-1]), 1) if cov_ok else None
    net_sse = round(net_wide + net_growth, 1) if net_wide is not None and net_growth is not None else None
    cum_net = _num(daily["cum"][-1])
    if cum_net is not None:
        cum_net = round(cum_net, 1)

    # 16 只全口径：缺上一交易日份额/价格 → null + 缺失清单（不写 0）
    full_missing = []
    full_sum = 0.0
    for e in etfs:
        c = e["code"]
        sh0 = _num(ref["sh0"].get(c))
        px = _num(ref["pxS"].get(c))
        shnow = _num(e.get("shnow"))
        if sh0 is None or px is None or shnow is None:
            full_missing.append(c)
            continue
        full_sum += (shnow - sh0) * px
    full_net = None if full_missing else round(full_sum, 1)

    # ---- 模型门槛（配置阈值优先于 payload 自带标记）----
    est = payload.get("est") or {}
    model_rmse = _num(est.get("rmse"))
    try:
        min_samples = int((est.get("model_gate") or {}).get("min_samples") or 60)
    except (TypeError, ValueError):
        min_samples = 60
    n_samples = _num(est.get("n"))
    model_ok = bool(
        model_rmse is not None
        and model_rmse <= float(rmse_max)
        and (n_samples is None or n_samples >= min_samples)
    )
    if est.get("model_ok") is False:
        model_ok = False

    # ---- 深市目标缺失（以逐只 shDay 为准；最近一次抓取未命中见 szse_share.latest_attempt）----
    szse_missing = szse_info["missing"]
    latest_attempt = _latest_attempt(payload, szse_meta)

    # ---- 深市旧值占比：总规模中深市 5 只（份额可能为旧日）的市值权重 ----
    szse_mv = [v for e, v in zip(etfs, mv_vals)
               if str(e.get("code") or "").startswith("159") and v is not None]
    szse_mv_pct = (round(sum(szse_mv) / total_mv * 100, 1)
                   if total_mv and len(szse_mv) == EXPECTED_SZSE else None)

    # ---- 持仓估算三档（只读复算既有方法：roll 存量 + 新增归因）----
    holdings_estimate = _holdings_estimate(
        etfs, price_date=price_date, share_date=share_date,
        szse_asof=szse_share_date, szse_stale=szse_stale,
    )

    # ---- 指标口径元数据（N5：name/scope/start/valuation/asof/estimated，不改数值）----
    addv_vals = [_num(e.get("addv")) for e in etfs]
    roll_add = None if any(v is None for v in addv_vals) else round(sum(addv_vals), 1)
    metrics_meta = _metrics_meta(
        daily_dates=daily.get("dates") or [],
        share_date=share_date, price_date=price_date,
        szse_asof=szse_share_date, szse_stale=szse_stale,
        net_sse=net_sse, cum_net=cum_net, full_net=full_net,
        total_mv=total_mv, roll_add=roll_add, szse_mv_pct=szse_mv_pct,
    )

    # ---- 历史同比 ----
    hist_raw = payload.get("hist") or {}
    hist_verified = bool(hist_raw.get("verified")) and bool(payload.get("hist_verified"))

    # ---- 份额来源统计 ----
    source_counts: dict[str, int] = {}
    for e in etfs:
        src = str(e.get("shSource") or "unknown")
        source_counts[src] = source_counts.get(src, 0) + 1

    warnings: list[str] = []
    if f84_codes:
        warnings.append(f"红线1：{','.join(f84_codes)} 份额使用东财 f84 兜底（官方缺失时才允许）")
    if share_stale:
        warnings.append(f"份额日 {share_date} 落后最近交易日 {latest_td or '未知'}（待披露）")
    if price_stale:
        warnings.append(f"价格日 {price_date or '缺失'} 与份额日 {share_date} 不一致：金额按份额日价格口径")
    if szse_stale:
        if szse_share_date:
            warnings.append(
                f"深市份额日 {szse_share_date} 未更新至最近交易日 {latest_td or '未知'}"
                "（深市 5 只按最近一期官方值展示，不参与逐日序列；总规模含深市旧值）")
        else:
            warnings.append("深市份额缺失（待披露）")
    if full_missing:
        warnings.append(f"16 只全口径净申购待披露：缺上一交易日份额/价格 {','.join(full_missing)}")
    if not cov_ok:
        warnings.append("沪市 11 只当日净值覆盖不足，当日净申购待披露")
    if szse_missing:
        warnings.append(f"深市目标缺官方份额日：{','.join(szse_missing)}（待披露，不混入当前汇总）")
    attempt = latest_attempt or {}
    if (attempt and attempt.get("accepted") is not True
            and (attempt.get("pages_ok") is False
                 or attempt.get("attempt_complete") is False
                 or attempt.get("hit") == 0)):
        warnings.append(
            f"深市最近一次抓取（{attempt.get('date') or '未知'}）仅 "
            f"{attempt.get('pages_fetched')}/{attempt.get('pagecount')} 页、"
            f"命中 {attempt.get('hit') if attempt.get('hit') is not None else '?'}/"
            f"{attempt.get('watch_total') or EXPECTED_SZSE}；"
            f"未采用，沿用最近完整命中日 {szse_share_date or '无'}")
    if not hist_verified:
        warnings.append("跨期同比/环比未核验复权（hist.verified=false），不展示")
    if est and not model_ok:
        warnings.append(f"回归模型未达门槛（RMSE {model_rmse} 亿 > {rmse_max} 或有样本缺口），不展示预估值")

    return {
        "available": True,
        "asof": payload.get("asof"),
        "share_date": share_date,
        "price_date": price_date,
        "asof_share_szse": szse_share_date,
        "latest_trading_day": latest_td,
        "share_stale": bool(share_stale),
        "price_stale": bool(price_stale),
        "stale": stale,
        "szse_stale": szse_stale,
        "szse_share": {
            "asof": szse_share_date,
            "stale": szse_stale,
            "source": ("mixed_official_f84" if szse_info["f84_codes"]
                       else "szse_official" if szse_share_date else None),
            "f84_codes": szse_info["f84_codes"],
            "payload_claimed_asof": szse_info["claimed"],
            "fallback": bool(szse_info["fallback"]),
            "latest_attempt": latest_attempt,
        },
        "total_mv": total_mv,
        "total_mv_missing": total_mv_missing,
        "szse_mv_pct": szse_mv_pct,
        "holdings_estimate": holdings_estimate,
        "metrics_meta": metrics_meta,
        "net_wide": net_wide,
        "net_growth": net_growth,
        "net_sse": net_sse,
        "full_net": full_net,
        "full_net_missing": full_missing,
        "cum_net": cum_net,
        "roll_add": roll_add,
        "model_rmse": round(model_rmse, 1) if model_rmse is not None else None,
        "model_ok": model_ok,
        "szse_missing": szse_missing,
        "bridge": {
            "total": EXPECTED_TOTAL,
            "sse": EXPECTED_SSE,
            "szse": EXPECTED_SZSE,
            "sse_codes": sse_codes,
            "szse_codes": szse_codes,
        },
        "share_sources": source_counts,
        "f84_codes": f84_codes,
        "hist_verified": hist_verified,
        "warnings": warnings,
    }


def annotated_payload(path: Path | str | None = None, *, rmse_max: float = 100.0) -> dict:
    """原始 payload + N3 校正字段 + N4/N5 元数据（只读，不写盘）。

    除 asof_share_szse / szse_stale / szse_missing 的修复外，其余数值与归档 payload 一致。
    """
    p = Path(path or PAYLOAD_PATH)
    raw = load_raw(p)
    summary = validate_payload(raw, rmse_max=rmse_max,
                               szse_meta=_load_szse_sidecar(p))
    out = dict(raw)
    out["asof_share_szse"] = summary["asof_share_szse"]
    out["szse_stale"] = summary["szse_stale"]
    out["szse_missing"] = summary["szse_missing"]
    out["szse_share_meta"] = {
        "asof": summary["asof_share_szse"],
        "stale": summary["szse_stale"],
        "source": summary["szse_share"]["source"],
        "latest_attempt": summary["szse_share"]["latest_attempt"],
    }
    out["holdings_estimate"] = summary["holdings_estimate"]
    out["metrics_meta"] = summary["metrics_meta"]
    return out


def latest_summary(*, rmse_max: float = 100.0) -> dict | None:
    """读取运行时 payload 并返回摘要；不存在/无效时返回 None（状态 API 不因此失败）。"""
    try:
        return load_payload(PAYLOAD_PATH, rmse_max=rmse_max)
    except PayloadError:
        return None
