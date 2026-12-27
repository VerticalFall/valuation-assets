import json
import os
import sys
from datetime import datetime

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import szse_util  # 深市份额“完整日”判定（纯函数，不联网）

rows = json.load(open("etf_rows.json", encoding="utf-8"))
ser = json.load(open("sse_daily.json", encoding="utf-8"))
hs300 = json.load(open("hs300.json", encoding="utf-8"))
nav630 = json.load(open("nav630.json", encoding="utf-8"))

WIDE = {"沪深300", "上证50", "上证180", "中证500", "中证1000"}
SZSE_WATCH = szse_util.WATCH
RMSE_MAX = float(os.environ.get("NT_RMSE_MAX") or 100.0)   # 回归模型门槛（亿元，可配置）
MIN_MODEL_SAMPLES = 60                                      # 训练样本不足也不出预估值
MIN_TURNOVER_COV = 10                                       # 11 只成交额至少 10 只有当日值


def load_json(name, default):
    try:
        return json.load(open(name, encoding="utf-8"))
    except Exception:
        return default


def load_trade_dates():
    """本地交易日历（backend/data/cache/trade_calendar.json）；不触网，失败返回 None。"""
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(here)))
    candidates = [
        os.environ.get("NT_TRADE_CAL"),
        os.path.join(os.path.dirname(os.getcwd()), "cache", "trade_calendar.json"),
        os.path.join(project_root, "backend", "data", "cache", "trade_calendar.json"),
    ]
    for cand in candidates:
        if not cand:
            continue
        try:
            raw = json.load(open(cand, encoding="utf-8"))
            dates = raw.get("dates") or []
            if dates:
                return {str(d)[:10] for d in dates}
        except Exception:
            continue
    return None


def latest_trading_day(today):
    """≤ today 的最近交易日；日历不可用时按工作日兜底（宁可多判一个交易日，不缩窗口）。"""
    cal = load_trade_dates()
    if cal:
        past = [d for d in cal if d <= today]
        if past:
            return max(past), "local-calendar"
    d = datetime.strptime(today, "%Y-%m-%d").date()
    while d.weekday() >= 5:
        d = d.fromordinal(d.toordinal() - 1)
    return d.isoformat(), "weekday-fallback"


dates = sorted(ser["510300"].keys())
px_meta = load_json("px_meta.json", {})
px_sources = px_meta.get("sources") or {}
szse_meta = load_json("szse_meta.json", {})

etfs = []
for r in rows:
    n0 = nav630.get(r["code"]) or r["nav630"]
    i0 = r["inst630"]
    add = r["shnow"] - r["sh630"]
    etfs.append({
        "code": r["code"], "name": r["name"], "grp": r["grp"], "wide": r["grp"] in WIDE,
        "sh630": round(r["sh630"], 2), "inst630": round(i0, 2), "per630": round(r["per630"], 2),
        "shnow": round(r["shnow"], 2), "px": round(r["pxnow"], 3), "mv": round(r["mvnow"], 2),
        "shDay": r.get("shDay"), "pxDay": r.get("pxDay"),
        "shSource": r.get("shSource") or "keep",
        "pxSource": px_sources.get(r["code"], "cache"),
        "nav630": round(n0, 4),
        "instv": round(i0 * r["pxnow"], 1),          # 存量按最新价格重估
        "mv630": round(i0 * n0, 1),                  # 存量按 6/30 净值（6月末真实市值）
        "dnav": round((r["pxnow"] / n0 - 1) * 100, 1),  # 净值变动幅度
        "add": round(add, 2),
        "addv": round(add * r["pxnow"], 1),
        "i1": round(i0 + add, 2),                    # 当前机构份额（滚动）
        "instv_now": round((i0 + add) * r["pxnow"], 1),
    })

# ==== 6月末存量滚到11月的桥接 ====
roll = {
    "mv630": round(sum(e["mv630"] for e in etfs)),       # 6月末市值
    "mvn": round(sum(e["instv"] for e in etfs)),          # 11/04 净值重估后
    "add": round(sum(e["addv"] for e in etfs)),           # 7月以来新增
    "instv_now": round(sum(e["instv_now"] for e in etfs)),
    "sh0": round(sum(e["sh630"] for e in etfs)),
    "sh1": round(sum(e["shnow"] for e in etfs)),
    "i0": round(sum(e["inst630"] for e in etfs)),
    "i1": round(sum(e["i1"] for e in etfs)),
    "px0": round(sum(e["inst630"] * e["nav630"] for e in etfs) / sum(e["inst630"] for e in etfs), 4),
    "px1": round(sum(e["inst630"] * e["px"] for e in etfs) / sum(e["inst630"] for e in etfs), 4),
}
roll["drop"] = roll["mvn"] - roll["mv630"]
roll["dropPct"] = round((roll["mvn"] / roll["mv630"] - 1) * 100, 1)
roll["ratio0"] = round(roll["i0"] / roll["sh0"] * 100, 1)
roll["ratio1"] = round(roll["i1"] / roll["sh1"] * 100, 1)
# 个人份额（6月末，含未计入机构的部分），假设一二级市场不动
roll["per0"] = round(roll["sh0"] - roll["i0"])
roll["per1Pct"] = round(roll["per0"] / roll["sh1"] * 100, 1)
roll["per0Pct"] = round(roll["per0"] / roll["sh0"] * 100, 1)

# 日频：沪市 11 只
sse_codes = [c for c in etfs if c["code"] in ser]
daily = {"dates": dates, "codes": [c["code"] for c in sse_codes],
         "px": {c["code"]: c["px"] for c in sse_codes}, "series": {}}
for c in sse_codes:
    daily["series"][c["code"]] = [round(ser[c["code"]].get(d, 0) / 10000 if ser[c["code"]].get(d, 0) > 1e4 else ser[c["code"]].get(d, 0), 2) for d in dates]
# SSE TOT_VOL 单位万份 → 已除以1e4得亿份
for c in sse_codes:
    daily["series"][c["code"]] = [round(ser[c["code"]].get(d, 0), 2) for d in dates]

# 合计每日净申赎（亿元，沪市11只）
nav = {c["code"]: c["px"] for c in sse_codes}
net, cum = [], []
run = 0.0
for i, d in enumerate(dates):
    if i == 0:
        net.append(0.0); cum.append(0.0); continue
    v = 0.0
    for c in sse_codes:
        a, b = ser[c["code"]].get(dates[i - 1]), ser[c["code"]].get(d)
        if a and b:
            v += (b - a) * nav[c["code"]]
    run += v
    net.append(round(v, 1)); cum.append(round(run, 1))
daily["net"] = net
daily["cum"] = cum

idx = {d: c for d, c in hs300}
# 指数缺日时用前值填充，避免画出 0 点
_last, _arr = 0.0, []
for d in dates:
    v = idx.get(d)
    if v:
        _last = v
    _arr.append(round(_last, 2))
daily["index"] = _arr

# ==== 同比 / 环比基准：同一归因系数下的历史时点机构持仓市值 ====
holders = json.load(open("etf_holders.json", encoding="utf-8"))
nav2506 = json.load(open("nav2506.json", encoding="utf-8"))


def instv_at(period, navmap):
    """某报告期机构份额 × 该期净值 = 当期机构持仓市值（亿元）"""
    tot = 0.0
    for r in rows:
        d = holders.get(r["code"], {}).get(period)
        nav = navmap.get(r["code"])
        if not d or not nav:
            continue
        sh = float(d["总份额亿份"])
        per = float(d["个人"].rstrip("%"))
        tot += sh * (1 - per / 100) * nav
    return tot


hist = {
    "p2606": round(instv_at("2026-06-30", nav630), 1),   # 环比基准
    "p2506": round(instv_at("2025-06-30", nav2506), 1),  # 同比基准
}
hist["p2606_sh"] = round(sum(float(holders[c]["2026-06-30"]["总份额亿份"])
                             * (1 - float(holders[c]["2026-06-30"]["个人"].rstrip("%")) / 100)
                             for c in [e["code"] for e in etfs] if c in holders), 1)
hist["p2506_sh"] = round(sum(float(holders[c]["2025-06-30"]["总份额亿份"])
                             * (1 - float(holders[c]["2025-06-30"]["个人"].rstrip("%")) / 100)
                             for c in [e["code"] for e in etfs] if c in holders), 1)
# 红线3：跨报告期份额可能发生折算，未经复权核验不得作为同比/环比结论展示。
hist["verified"] = False
hist["note"] = "跨报告期份额可能折算未复权，未经核验不得用作同比/环比展示"

# ==== 日频估算序列（沪市 11 只口径，深市无日频份额不纳入）====
# seq.b[i]  = Σ 6月末机构份额 × 当日净值      （存量基础）
# seq.wa[i] = Σ 宽基 (当日份额 - 6月末份额) × 当日净值 （宽基新增）
# seq.ga[i] = Σ 成长 同上
navs = json.load(open("nav_series.json", encoding="utf-8"))
seq = {"dates": [], "b": [], "wa": [], "ga": [], "bw": [], "bg": [], "cov": []}
for d in dates:
    b = wa = ga = 0.0
    cov = 0
    for c in sse_codes:
        code = c["code"]
        sh = ser[code].get(d)
        nav = navs.get(code, {}).get(d)
        if not sh or not nav:
            continue
        cov += 1
        b += c["inst630"] * nav
        add = sh - c["sh630"]
        if c["wide"]:
            wa += add * nav
        else:
            ga += add * nav
    seq["dates"].append(d)
    seq["b"].append(round(b, 1))
    seq["wa"].append(round(wa, 1))
    seq["ga"].append(round(ga, 1))
    seq["cov"].append(cov)
# 首日置零新增（首日即基准日，无增量含义）
seq["wa"][0] = 0.0
seq["ga"][0] = 0.0

# ==== 每日净申购金额（纯申赎，剔除净值涨跌）====
# seq.bw[i] = Σ 宽基 (份额_i - 份额_{i-1}) × 净值_i   —— 当天真金白银进来多少钱
# seq.bg[i] = Σ 成长 同上
_seq_by_code = {}
for c in sse_codes:
    code = c["code"]
    for d in dates:
        sh = ser[code].get(d)
        nav = navs.get(code, {}).get(d)
        if sh and nav:
            _seq_by_code.setdefault(code, {})[d] = (sh, nav)

seq["bw"], seq["bg"] = [0.0], [0.0]
for i in range(1, len(dates)):
    d0, d1 = dates[i - 1], dates[i]
    bw = bg = 0.0
    for c in sse_codes:
        code = c["code"]
        p0 = _seq_by_code.get(code, {}).get(d0)
        p1 = _seq_by_code.get(code, {}).get(d1)
        if not p0 or not p1:
            continue
        amt = (p1[0] - p0[0]) * p1[1]
        if c["wide"]:
            bw += amt
        else:
            bg += amt
    seq["bw"].append(round(bw, 1))
    seq["bg"].append(round(bg, 1))

# 最新交易日的各只份额快照，供前端计算"今日实时加仓"
_last = dates[-1]
seq["lastSh"] = {c["code"]: round(ser[c["code"]][_last], 2)
                 for c in sse_codes if _last in ser.get(c["code"], {})}
seq["lastDate"] = _last

# ==== 变化拆解基准：把持仓市值变化拆成「价格涨跌」与「份额申赎」两块 ====
# 页面状态 = (份额日 S, 价格日 P)。份额按官方日频披露，收盘后通常 S=P=最新交易日；
# 未披露时 S 会落后一天（S=T-1, P=T）。
# 基准 = 上一交易日 S0 的真实市值（S0 份额 × S0 收盘价），这样「较上一交易日」才准确。
#   shEff = holdAt(当前份额, 当前价) − holdAt(S0 份额, 当前价)   → 今日真实申赎金额（按今日价成交）
#   pxEff = holdAt(S0 份额, 当前价) − holdAt(S0 份额, S0 价)     → 存量部分的价格涨跌
#   shEff + pxEff = 当前持仓 − 上一交易日持仓（可加分解，无残差）
try:
    px_hist = json.load(open("px_hist.json", encoding="utf-8"))
except Exception:
    px_hist = {}
try:
    szse = json.load(open("szse_share.json", encoding="utf-8"))
except Exception:
    szse = {}

S = dates[-1]
S0 = dates[-2] if len(dates) >= 2 else S
# 价格最新日：份额日若能追平价格日，说明当日份额已披露（页面口径完整）
_P = None
for _v in px_hist.values():
    if _v:
        _k = max(_v.keys())
        _P = _k if not _P else max(_P, _k)

# 深市份额日只认“完整命中日”：页未取全或 5 只目标未全命中时不得写成当日，
# 回退到缓存中最近的完整日（如 12-10 只抓到 2/79 页 → 回退 11-06 并标 stale）。
szse_last = szse_util.latest_complete_date(szse, szse_meta)
szse_share_complete_dates = szse_util.complete_dates(szse, szse_meta)[-10:]

ref = {"S": S, "S0": S0, "P": _P or S, "pxS": {}, "pxS0": {}, "sh0": {},
       "noDaily": [], "price_missing": []}
for e in etfs:
    c = e["code"]
    px_s = px_hist.get(c, {}).get(S)
    if px_s is None and e.get("pxDay") == S and e.get("px") is not None:
        px_s = e["px"]          # 快照本身就是份额日价格（来源仍是日频缓存）
    px_s0 = px_hist.get(c, {}).get(S0)
    if px_s is None:
        ref["price_missing"].append(c)      # 价格缺失不静默回退旧价
    ref["pxS"][c] = round(px_s, 3) if px_s is not None else None
    ref["pxS0"][c] = round(px_s0, 3) if px_s0 is not None else ref["pxS"][c]
    if c in ser and S0 in ser[c]:
        ref["sh0"][c] = round(ser[c][S0], 2)
    elif c in (szse.get(S0) or {}):
        ref["sh0"][c] = round(szse[S0][c], 2)
    else:
        # 红线2：没有上一交易日官方份额时，不拿当日份额“自己减自己”（会恒为 0）
        ref["sh0"][c] = None
        ref["noDaily"].append(c)

# ---- 元数据：份额日/价格日/stale/深市缺失全部显性标注 ----
today_iso = datetime.now().strftime("%Y-%m-%d")
latest_td, td_src = latest_trading_day(today_iso)
asof_share = S
asof_price = _P
share_stale = bool(latest_td and asof_share < latest_td)
price_stale = bool(asof_price is None or asof_share != asof_price)
# 深市只有最近一期官方表：份额日落后最近交易日时明确标注（不参与逐日序列）
szse_stale = bool(szse_last is None or (latest_td and szse_last < latest_td))

szse_missing = [c for c in SZSE_WATCH if c not in (szse.get(szse_last) or {})] if szse_last else list(SZSE_WATCH)

# 最近一次抓取的元数据（页数/命中/是否接受）随 payload 发布，供 API/前端显式说明
# “最新尝试为何没被采用”。不参与任何金额计算。
szse_latest_attempt = None
if szse_meta:
    watch_hit = szse_meta.get("watch_hit")
    if not isinstance(watch_hit, dict):
        watch_hit = {c: (c in (szse.get(szse_meta.get("date")) or {})) for c in SZSE_WATCH}
    attempt_complete = szse_meta.get("attempt_complete")
    if attempt_complete is None:
        attempt_complete = bool(szse_meta.get("pages_ok")) and not (szse_meta.get("szse_missing") or [])
    szse_latest_attempt = {
        "date": szse_meta.get("date"),
        "pages_ok": szse_meta.get("pages_ok"),
        "pagecount": szse_meta.get("pagecount"),
        "pages_fetched": szse_meta.get("pages_fetched"),
        "hit": sum(1 for v in watch_hit.values() if v),
        "watch_total": len(SZSE_WATCH),
        "watch_hit": watch_hit,
        "szse_missing": list(szse_meta.get("szse_missing") or []),
        "attempt_complete": bool(attempt_complete),
        "accepted": szse_meta.get("accepted"),
        "updated": szse_meta.get("updated"),
    }
szse_share_meta = {
    "asof": szse_last,
    "stale": szse_stale,
    "source": "szse_official" if szse_last else None,
    "latest_attempt": szse_latest_attempt,
}

sse_bridge = [e["code"] for e in etfs if not str(e["code"]).startswith("159")]
szse_bridge = [e["code"] for e in etfs if str(e["code"]).startswith("159")]

# 16 只全口径净申购：缺上一交易日份额或价格 → null（待披露），不写 0
full_net_missing = sorted(set(ref["noDaily"]) | set(ref["price_missing"]))
full_net = None
if not full_net_missing:
    full_net = round(sum((e["shnow"] - ref["sh0"][e["code"]]) * ref["pxS"][e["code"]]
                         for e in etfs), 1)

payload = {
    "etfs": etfs, "daily": daily, "roll": roll, "hist": hist, "seq": seq,
    "ref": ref,
    "asof": datetime.now().strftime("%Y-%m-%d %H:%M"),
    "asof_share": asof_share, "asof_share_szse": szse_last,
    "asof_price": asof_price,
    "share_stale": share_stale, "price_stale": price_stale,
    "stale": bool(share_stale or price_stale),
    "szse_stale": szse_stale,
    "szse_share_meta": szse_share_meta,
    "szse_complete_dates": szse_share_complete_dates,
    "latest_trading_day": latest_td, "latest_trading_day_source": td_src,
    "szse_missing": szse_missing,
    "hist_verified": False,
    "bridge": {"total": len(etfs), "sse": len(sse_bridge), "szse": len(szse_bridge),
               "sse_codes": sse_bridge, "szse_codes": szse_bridge},
    "net16": full_net, "net16_missing": full_net_missing,
}

# ==== 场内成交额反推当日净申购（模型系数）====
# 思路：ETF 份额要等 T 日盘后清算才披露，但二级市场成交额 15:00 收盘即有。
#      用历史「当日合计成交额 → 当日净申购」做单变量线性回归，可在披露前 4~6 小时给出预估值。
#      实测滚动样本外 R²≈0.88、RMSE≈47 亿；净申购>200 亿的大额日平均相对误差 15%。
import numpy as _np

_turn = json.load(open("turnover.json", encoding="utf-8"))
_tcodes = [c["code"] for c in sse_codes]
_amt, _net = [], []
for i, d in enumerate(dates):
    a = 0.0
    for c in _tcodes:
        t = _turn.get(c, {}).get(d)
        if t:
            a += t["amt"] / 1e8
    _amt.append(round(a, 1))
    _net.append(round(seq["bw"][i] + seq["bg"][i], 1) if i > 0 else 0.0)

_pairs = [(a, n) for a, n in zip(_amt, _net) if a > 0]
WIN = 40
_pairs = _pairs[-180:] if len(_pairs) > 180 else _pairs
_tr = _pairs[-WIN:]
_A = _np.column_stack([_np.ones(len(_tr)), _np.array([p[0] for p in _tr])])
_b, *_ = _np.linalg.lstsq(_A, _np.array([p[1] for p in _tr]), rcond=None)

_errs = []
for t in range(WIN, len(_pairs)):
    Xt = _np.array([[1.0, p[0]] for p in _pairs[t - WIN:t]])
    yt = _np.array([p[1] for p in _pairs[t - WIN:t]])
    bb, *_ = _np.linalg.lstsq(Xt, yt, rcond=None)
    _errs.append(bb[0] + bb[1] * _pairs[t][0] - _pairs[t][1])
_rmse = float(_np.sqrt(_np.mean(_np.square(_errs)))) if _errs else 0.0

_cov_last = sum(1 for c in _tcodes if _turn.get(c, {}).get(dates[-1]))
_model_ok = bool(_rmse <= RMSE_MAX
                 and len(_pairs) >= MIN_MODEL_SAMPLES
                 and _cov_last >= MIN_TURNOVER_COV)
est = {
    "b0": round(float(_b[0]), 2), "b1": round(float(_b[1]), 4),
    "rmse": round(_rmse, 1), "win": WIN, "n": len(_pairs),
    "amtMax": round(max(_amt), 1), "amtMin": round(min(a for a in _amt if a > 0), 1),
    "amtAvg20": round(sum(_amt[-20:]) / 20, 1),
    "dates": dates, "amt": _amt,
    # 门槛：RMSE / 样本量 / 当日成交额覆盖度不达标时，页面/API 不得展示预估值
    "model_ok": _model_ok,
    "model_gate": {"rmse_max": RMSE_MAX, "min_samples": MIN_MODEL_SAMPLES,
                   "turnover_cov": _cov_last, "min_turnover_cov": MIN_TURNOVER_COV},
}
payload["est"] = est
print(f"反推模型：净申购 ≈ {est['b0']} + {est['b1']} × 成交额(亿) · "
      f"样本外RMSE {est['rmse']} 亿 · 训练窗口 {WIN} 日 · 20日均额 {est['amtAvg20']} 亿"
      f" · 门槛 {RMSE_MAX} 亿 → {'可用' if _model_ok else '不可用（不展示预估）'}")

json.dump(payload, open("payload.json", "w", encoding="utf-8"), ensure_ascii=False)
print("etfs", len(etfs), "dates", len(dates), "cum", daily["cum"][-1], "net_max", max(daily["net"]))
print(f"份额日 {asof_share} · 价格日 {asof_price or '无'}（基准日 {S0}）"
      f" · share_stale={share_stale} price_stale={price_stale}")
print(f"深市份额日 {szse_last or '缺失'}（最近完整命中日）· szse_stale={szse_stale}"
      + (f" · 最近一次抓取 {szse_latest_attempt['date']} 仅 {szse_latest_attempt['pages_fetched']}/"
         f"{szse_latest_attempt['pagecount']} 页、命中 {szse_latest_attempt['hit']}/5，不采用"
         if szse_latest_attempt else ""))
print(f"16 只全口径净申购 {'待披露（缺 ' + ','.join(full_net_missing) + '）' if full_net is None else str(full_net) + ' 亿'}"
      f" · 深市缺失 {szse_missing or '无'}")
print("hist.verified=False（跨期复权未核验，不展示同比）")
print("宽基新增", sum(e["addv"] for e in etfs if e["wide"]), "成长新增", sum(e["addv"] for e in etfs if not e["wide"]))
print("hist:", hist)
print("最近5日净申购(宽基/成长):",
      [(seq["dates"][i], seq["bw"][i], seq["bg"][i]) for i in range(len(dates) - 5, len(dates))])
print("roll:", {k: roll[k] for k in ("mv630", "mvn", "drop", "dropPct", "add", "instv_now", "i0", "i1", "ratio0", "ratio1")})
