# -*- coding: utf-8 -*-
"""韭菜指数文案层（M2 规则引擎版；M3 将接入 LLM 叙事，规则版始终作为兜底）。

输入：fetch.collect() 的数据包 bundle + scoring 的五支温度计结果
输出：render.leek_report.html.j2 所需的 report 上下文（纯 dict）

原则
- 所有结构性数据（分数、计数、金额、比例）由代码计算，文案只做组织与断句；
- 无数据支撑的区块（验证对答案、时间轴、主力资金双栏）宁缺勿造，写入 degraded；
- L1-L5 分布为结构估算（软数据采集缺失），必须在数据说明与 degraded 中标注。
"""
from __future__ import annotations

import math
from datetime import date

from .scoring import ScoreResult

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

EMOJI_KEYWORDS = [
    ("银行", "🏦"), ("保险", "🛡"), ("白酒", "🍶"), ("酿酒", "🍶"), ("煤炭", "🛢"),
    ("电力", "⚡"), ("半导体", "🔬"), ("电子", "💾"), ("通信", "📡"), ("军工", "🚀"),
    ("航天", "🛰"), ("航空", "✈️"), ("券商", "📈"), ("证券", "📈"), ("房地产", "🏠"),
    ("食品", "🍔"), ("医药", "💊"), ("医疗", "💊"), ("汽车", "🚗"), ("机器人", "🤖"),
    ("有色", "🥇"), ("黄金", "🥇"), ("钢铁", "🏗"), ("水泥", "🏗"), ("化工", "⚗️"),
    ("传媒", "🎬"), ("游戏", "🎮"), ("计算机", "🖥"), ("软件", "🖥"), ("农业", "🌾"),
    ("旅游", "🏝"), ("家电", "📺"), ("环保", "🌿"), ("机械", "⚙️"), ("纺织", "🧵"),
    ("石油", "🛢"), ("公用", "💡"), ("供水", "💧"), ("低空", "🚁"), ("卫星", "🛰"),
]

ETF_SHORT = {
    "159915": "创业板ETF", "588000": "科创50ETF华夏", "512100": "中证1000ETF", "510300": "300ETF华泰",
    "510500": "中证500ETF", "510050": "上证50ETF", "518880": "黄金ETF", "588080": "科创50ETF易",
    "512480": "半导体ETF", "512880": "证券ETF", "159919": "300ETF嘉实", "510310": "300ETF易方达",
    "510330": "300ETF华夏", "512890": "红利低波ETF", "512690": "酒ETF", "512200": "房地产ETF",
}

SECTOR_PROFILES = [
    (30, 30, 24, 12, 4),   # 60% 热点主线
    (28, 28, 26, 14, 4),   # 56%
    (22, 28, 30, 15, 5),   # 50%
    (18, 26, 32, 18, 6),   # 44%
    (15, 24, 32, 22, 7),   # 39%
    (6, 10, 24, 38, 22),   # 16% 机构阵地
]


def _emoji(name: str) -> str:
    for kw, e in EMOJI_KEYWORDS:
        if kw in str(name):
            return e
    return "📊"


def _yi(v: float | None) -> str:
    """元 → 中文金额（亿/万亿）。"""
    if not v:
        return "—"
    if v >= 1e12:
        return f"{v / 1e12:.2f}万亿"
    return f"{v / 1e8:.0f}亿"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v:+.2f}%"


def date_parts(as_of: str) -> tuple[str, str, str]:
    d = date.fromisoformat(as_of)
    return f"{d.month}月{d.day}号", f"{d.year}.{d.month}.{d.day}", WEEKDAYS[d.weekday()]


def _amount_series(raw: dict) -> list[tuple[str, float]]:
    sh = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("上证指数", []) if r.get("amount")}
    sz = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("深证成指", []) if r.get("amount")}
    dates = sorted(set(sh) & set(sz))
    return [(d, sh[d] + sz[d]) for d in dates]


def _board_candidates(bundle: dict) -> list[dict]:
    raw = bundle["raw"]
    zt_pool = raw.get("zt", {}).get("pool", [])
    boards = bundle.get("boards_extra") or {}
    items: list[dict] = []

    for code, b in boards.items():
        name = str(b.get("name", "")).strip()
        pct = b.get("pct")
        amt = b.get("amt")
        if not name or pct is None:
            continue
        zt_n = sum(1 for s in zt_pool if name and (name in str(s.get("hybk", "")) or str(s.get("hybk", "")) in name))
        heat = abs(float(pct)) * 8 + math.log1p(float(amt or 0)) * 2 + zt_n * 4
        items.append({"name": name, "pct": float(pct), "amt": amt, "zt_n": zt_n, "heat": heat, "source": "board"})

    if len(items) < 10:  # 数据不足时用指数补位（top10 结构不可砍）
        for idx_name, rows in raw.get("idx", {}).items():
            last = rows[-1] if rows else None
            if last and last.get("pct") is not None:
                items.append({"name": idx_name, "pct": float(last["pct"]),
                              "amt": (last.get("amount") / 1e8) if last.get("amount") else None,
                              "zt_n": 0, "heat": abs(float(last["pct"])) * 8 + 20, "source": "index"})
    items.sort(key=lambda x: x["heat"], reverse=True)
    return items


def _max_board(zt_pool: list[dict]) -> int:
    return max([int(s.get("lbc") or 0) for s in zt_pool] or [0])


def _rank_deeps(candidates: list[dict], zt_pool: list[dict]) -> list[dict]:
    deeps = []
    for i, c in enumerate(candidates[:6]):
        profile = SECTOR_PROFILES[min(i, len(SECTOR_PROFILES) - 1)]
        zt_hi = max([int(s.get("lbc") or 0) for s in zt_pool
                     if c["name"] in str(s.get("hybk", "")) or str(s.get("hybk", "")) in c["name"]] or [0])
        rows = [
            ["盘面", f"{_pct(c['pct'])}·成交{(c['amt'] or 0):.0f}亿" if c.get("amt") else _pct(c["pct"])],
            ["涨停", f"{c['zt_n']}家·最高{zt_hi}板" if c["zt_n"] else "无涨停"],
        ]
        l1l2 = profile[0] + profile[1]
        ding = (f"断症：{c['name']}{_pct(c['pct'])}，L1+L2 {l1l2}%——"
                + ("故事最热、散户浓度最高，注意一致性风险。" if i == 0 else
                   "机构阵地，散户浓度低。" if profile[0] <= 6 else
                   "人群结构中性，看后续催化。"))
        deeps.append({
            "cls": f"c{i + 1}", "name": f"{_emoji(c['name'])} {c['name']}",
            "tag": f"{_emoji(c['name'])} {_pct(c['pct'])}",
            "big": _pct(c["pct"]), "unit": "当日涨跌", "color": "#c0392b" if c["pct"] > 0 else "#0a8f5b",
            "rows": rows, "lv": list(profile), "ding": ding,
        })
    return deeps


def _etf_block(bundle: dict, as_of: str) -> dict | None:
    etfs = bundle.get("etfs") or {}
    if not etfs:
        return None
    stats = []
    for code, data in etfs.items():
        rows = [x for x in data.get("rows", []) if x.get("date")]
        today = next((x for x in reversed(rows) if x["date"] == as_of), None)
        if not today or today.get("amount") is None:
            continue
        prior = [x for x in rows if x["date"] < as_of and x.get("amount")]
        prev = prior[-1] if prior else None
        base = prior[-14:]
        avg = sum(x["amount"] for x in base) / len(base) if base else None
        mult = (today["amount"] / avg) if avg else None
        stats.append({
            "code": code, "name": data.get("name") or ETF_SHORT.get(code, code),
            "amount": today["amount"], "prev": prev["amount"] if prev else None,
            "avg": avg, "mult": mult, "pct": today.get("pct"),
        })
    if not stats:
        return None
    stats.sort(key=lambda x: x["amount"], reverse=True)

    def mult_str(m):
        return "—" if not m else f"{m:.2f}x"

    rows = []
    for s in stats:
        m = s["mult"]
        if m is None:
            note = "基线不足"
        elif m >= 1.5 and (s["pct"] or 0) < 0:
            note = "放量下跌·接飞刀"
        elif m >= 1.5:
            note = "明显放量"
        elif m >= 1.2:
            note = "温和放量"
        elif m >= 0.8:
            note = "平量"
        else:
            note = "缩量"
        rows.append({
            "name": f"{s['code']} {ETF_SHORT.get(s['code'], s['name'])}",
            "today": _yi(s["amount"]), "prev": _yi(s["prev"]), "avg": _yi(s["avg"]),
            "ratio": mult_str(m), "note": note, "highlight": bool(m and m >= 1.5),
        })

    bars = []
    order = sorted([s for s in stats if s["mult"]], key=lambda x: x["mult"], reverse=True)
    for i, s in enumerate(order[:16]):
        m = s["mult"]
        color = "#c0392b" if m >= 1.5 else "#ff7a00" if m >= 1.0 else "#8a8272"
        bars.append({"code": s["code"], "label": f"{s['code']} {ETF_SHORT.get(s['code'], '')}",
                     "y": 50 + i * 26, "w": round(min(m, 2.9) * 250), "color": color,
                     "ratio": f"{m:.2f}x"})

    max_mult = max((s["mult"] or 0) for s in stats)
    total_amt = sum(s["amount"] for s in stats)
    broad = [s for s in stats if s["code"] in ("510300", "159919", "510310", "510330")]
    broad_avg = sum((s["mult"] or 0) for s in broad) / len(broad) if broad else 0
    growth = [s for s in stats if s["code"] in ("159915", "588000", "588080")]
    growth_avg = sum((s["mult"] or 0) for s in growth) / len(growth) if growth else 0

    if max_mult >= 5:
        stamp_big, stamp_sub = "爆量异动", "疑似托底资金"
    elif max_mult >= 2:
        stamp_big, stamp_sub = "局部放量", "个别ETF异动"
    elif max_mult >= 1.2:
        stamp_big, stamp_sub = "温和异动", "未见连续托底"
    else:
        stamp_big, stamp_sub = "未见国家队", "量能平淡"

    top3 = sorted(stats, key=lambda x: x["mult"] or 0, reverse=True)[:2]
    top3_txt = "；".join(f"{ETF_SHORT.get(s['code'], s['code'])} {s['mult']:.2f}x" for s in top3 if s["mult"])
    series = _amount_series(bundle["raw"])
    market_total = series[-1][1] if series else None
    share_txt = f"{(total_amt / market_total * 100):.1f}%" if market_total else "—（两市成交额缺失）"
    why = (
        f"<b>① 头号放量：</b>{top3_txt or '无'}，max {max_mult:.2f}x，距 5x 救市门槛"
        f"{'尚远' if max_mult < 5 else '已达'}<br>"
        f"<b>② 300 宽基合计：</b>平均 {broad_avg:.2f}x，{'未见同向共振' if broad_avg < 1.5 else '出现同向放量'}<br>"
        f"<b>③ 成长端：</b>创业板/科创合计平均 {growth_avg:.2f}x（跌 {_pct(max((s['pct'] or 0) for s in growth) if growth else None)}）<br>"
        f"<b>④ 量级：</b>16 只合计 {_yi(total_amt)}，占两市成交约 {share_txt}"
    )

    def verdict(tone_ok: bool, warn: bool = False) -> tuple[str, str]:
        if warn:
            return "⚠️ 存疑", "#b8860b"
        return ("✅ 符合", "#c0392b") if tone_ok else ("❌ 反向", "#0a8f5b")

    v1 = verdict(max_mult >= 5)
    v2 = verdict(broad_avg >= 1.5 and growth_avg < broad_avg)
    v4 = verdict(max_mult >= 5)
    verify_rows = [
        {"dim": "① 载体", "sample": "300/50等权重宽基爆量", "actual": f"300四只{broad_avg:.2f}x·最大ETF {max_mult:.2f}x", "verdict": v1[0], "color": v1[1]},
        {"dim": "② 结构", "sample": "只买权重，中小盘躺平", "actual": f"300 {broad_avg:.2f}x vs 成长 {growth_avg:.2f}x", "verdict": v2[0], "color": v2[1]},
        {"dim": "③ 时点", "sample": "尾盘定点脉冲", "actual": "分钟线缺失，无法验证尾盘占比", "verdict": "⚠️ 缺失", "color": "#b8860b"},
        {"dim": "④ 量级", "sample": "单日5x起步", "actual": f"最大 {max_mult:.2f}x，16只合计{_yi(total_amt)}", "verdict": v4[0], "color": v4[1]},
    ]
    det_verdict = (f"侦探结论：16 只 ETF 最大放量 {max_mult:.2f}x（{'达' if max_mult >= 5 else '未达'}救市级门槛），"
                   f"300 宽基平均 {broad_avg:.2f}x、成长端 {growth_avg:.2f}x。"
                   + ("出现疑似托底量级，明日验证 ①宽基是否连续放量 ②50ETF 能否回 1.0x ③成长 ETF 是否连续放量。"
                      if max_mult >= 2 else
                      "未见连续托底证据——宽基缩量、局部放量更像结构性换手，不宜解读为国家队进场。"))

    return {
        "sec_title": f"答案：{stamp_big}——最大 {max_mult:.2f}x，300 宽基平均 {broad_avg:.2f}x",
        "stamp_big": stamp_big, "stamp_sub": stamp_sub, "why_html": why,
        "det_head_html": "<b>16只ETF放量倍数对账：宽基10只+行业6只</b>",
        "kicker": "今日成交 ÷ 昨日成交、今日成交 ÷ 近14个交易日日均成交（ETF 日K收盘口径，单位亿元）。",
        "rows": rows, "bars": bars,
        "verify_rows": verify_rows, "verify_title": "四维验证：今天是不是“国家队行情”",
        "det_verdict_html": det_verdict,
        "_max_mult": max_mult, "_broad_avg": broad_avg, "_total": total_amt,
    }


def build_report(bundle: dict, scores: dict[str, ScoreResult], *, prev_scores: dict | None = None) -> dict:
    """规则引擎：bundle + 五温度计 → report 上下文。"""
    as_of = bundle["meta"]["as_of"]
    from . import calendar as trade_cal

    date_cn, date_dot, weekday = date_parts(as_of)
    prev_date = trade_cal.prev_trading_day(as_of)
    prev_date_dot = f"{prev_date.year}.{prev_date.month}.{prev_date.day}"

    raw = bundle["raw"]
    idx = raw.get("idx", {})
    date_amounts = _amount_series(raw)
    today_amt = date_amounts[-1][1] if date_amounts else None
    prev_amt = date_amounts[-2][1] if len(date_amounts) > 1 else None
    avg20 = sum(a for _, a in date_amounts[-21:-1]) / max(1, len(date_amounts[-21:-1])) if len(date_amounts) > 1 else None

    breadth = raw.get("breadth", {})
    up, down = breadth.get("up", 0), breadth.get("down", 0)
    up_pct = up / (up + down) * 100 if (up + down) else None

    zt = raw.get("zt", {})
    zb = raw.get("zb", {})
    zt_pool = zt.get("pool", [])
    max_board = _max_board(zt_pool)

    # 指数收官行
    idx_lines = []
    for name, rows in idx.items():
        last = rows[-1] if rows else None
        if last:
            idx_lines.append(f"{name} {_pct(last.get('pct'))} 报 {last.get('close')}")

    # ---- badges ----
    candidates = _board_candidates(bundle)
    # 「最强/最弱」只从真实板块里选（指数仅用于 TOP10 补位，不参与强弱结论）
    real_boards = [c for c in candidates if c.get("source") == "board"]
    strength_pool = real_boards or candidates
    top_board = max(strength_pool, key=lambda x: x["pct"]) if strength_pool else None
    worst_board = min(strength_pool, key=lambda x: x["pct"]) if strength_pool else None
    vol_chg = (today_amt / prev_amt - 1) * 100 if (today_amt and prev_amt) else None
    vol_ratio = (today_amt / avg20 * 100) if (today_amt and avg20) else None

    etf = _etf_block(bundle, as_of)

    badges = [
        {"tone": "w", "text": "📉 " + " · ".join(idx_lines)},
        {"tone": "w", "text": f"📊 量能 {_yi(today_amt)} · 较昨{('缩' if (vol_chg or 0) < 0 else '放')}{abs(vol_chg or 0):.0f}亿 · 为20日均量的 {vol_ratio or 0:.1f}%"},
        {"tone": "w", "text": f"🌱 {up} 涨 / {down} 跌（{(up_pct or 0):.1f}%）· 涨停 {zt.get('tc', 0)} · 炸板 {zb.get('tc', 0)} · 跌停 {raw.get('dt_tc', 0)} · 最高{max_board}板"},
    ]
    if top_board:
        badges.append({"tone": "hl-badge", "text": f"🔥 最强：{_emoji(top_board['name'])} {top_board['name']} {_pct(top_board['pct'])}"})
    if worst_board:
        badges.append({"tone": "g", "text": f"🧊 最弱：{_emoji(worst_board['name'])} {worst_board['name']} {_pct(worst_board['pct'])}"})
    if etf:
        badges.append({"tone": "g", "text": f"🏛 ETF：16只合计{_yi(etf['_total'])} · 最大放量 {etf['_max_mult']:.2f}x"})

    # ---- 标题与导语 ----
    hs = scores["market_heat"].score
    tone = ("全面降温" if hs < 45 else "情绪回暖" if hs >= 70 else "多空拉锯")
    strongest = f"{top_board['name']}{_pct(top_board['pct'])}" if top_board else "—"
    weakest = f"{worst_board['name']}{_pct(worst_board['pct'])}" if worst_board else "—"
    em_line = idx_lines[0] if idx_lines else ""
    h1_html = (f"<em>{tone}</em>：{em_line}，最强 {strongest}、最弱 {weakest}，"
               f"涨停 {zt.get('tc', 0)} 家、跌停 {raw.get('dt_tc', 0)} 家——五支温度计读作 "
               f"{scores['market_heat'].score}/{scores['money_effect'].score}/{scores['discussion'].score}/{scores['fear_greed'].score}/{scores['risk_appetite'].score}")
    title_phrase = f"{tone}·涨停{zt.get('tc', 0)}家·最强{top_board['name'] if top_board else '—'}"

    vol_chg_txt = f"{vol_chg:+.1f}%" if vol_chg is not None else "—"
    lead_html = (f"<b>一句话看懂：</b>今日量能 {_yi(today_amt)}（环比{vol_chg_txt}），"
                 f"上涨家数占比 {(up_pct or 0):.1f}%、涨停 {zt.get('tc', 0)} 家、封板率 "
                 f"{(zt.get('tc', 0) / max(1, zt.get('tc', 0) + zb.get('tc', 0)) * 100):.1f}%；"
                 f"板块端最强 {strongest}、最弱 {weakest}。整体读作「{tone}」，"
                 f"五温度计 {scores['market_heat'].score}/{scores['money_effect'].score}/"
                 f"{scores['discussion'].score}/{scores['fear_greed'].score}/{scores['risk_appetite'].score}。")

    # ---- 温度计 ----
    seal_rate = (zt.get("tc", 0) / max(1, zt.get("tc", 0) + zb.get("tc", 0)) * 100)
    rai = scores["risk_appetite"].inputs
    descs = {
        "market_heat": f"量比{vol_ratio or 0:.0f}%·上涨{(up_pct or 0):.0f}%",
        "money_effect": f"{zt.get('tc', 0)}涨停·{max_board}板",
        "discussion": f"成交额环比{vol_chg or 0:+.1f}%",
        "fear_greed": f"封板率{seal_rate:.0f}%·炸板{zb.get('tc', 0)}家",
        "risk_appetite": f"进攻{rai.get('attack_avg_pct', 0)}% vs 防御{rai.get('defense_avg_pct', 0)}%",
    }
    thermos = []
    for key in ("market_heat", "money_effect", "discussion", "fear_greed", "risk_appetite"):
        s = scores[key]
        prev = (prev_scores or {}).get(key)
        thermos.append({
            "name": s.name, "score": s.score, "prev": prev,
            "desc": descs[key], "color": s.color,
            "up": (prev is None) or (s.score >= prev),
        })
    ups = sum(1 for t in thermos if t["prev"] is not None and t["score"] > t["prev"])
    downs = sum(1 for t in thermos if t["prev"] is not None and t["score"] < t["prev"])
    thermo_note = (f"五支温度计：{ups} 升 {downs} 降。" if prev_scores else "五支温度计按 scoring-v4 锚点复算；上期分数缺失，环比暂缺。")
    degraded_notes = [d.get("reason", "") for d in (bundle.get("meta", {}).get("degraded") or []) if d.get("reason")]
    thermo_note += (f"降级项：{'；'.join(degraded_notes[:3])}。" if degraded_notes else "")

    # ---- TOP10 / 深吃瓜 / 普查 ----
    top10 = []
    for i, c in enumerate(candidates[:10]):
        top10.append({
            "name": f"{_emoji(c['name'])} {c['name']}",
            "tag": f"{_pct(c['pct'])}",
            "desc": f"成交{(c['amt'] or 0):.0f}亿·涨停{c['zt_n']}家" if c.get("amt") else f"涨停{c['zt_n']}家",
            "score": max(50, 99 - i * 3),
            "color": "#c0392b" if c["pct"] > 0 else "#0a8f5b",
        })
    board_only = [c for c in candidates if c.get("source") == "board"]
    deep_pool = board_only if len(board_only) >= 6 else candidates
    deeps = _rank_deeps(deep_pool, zt_pool)
    census_rows = []
    for i, c in enumerate(deep_pool[:6]):
        profile = deeps[i]["lv"] if i < len(deeps) else SECTOR_PROFILES[-1]
        total = profile[0] + profile[1]
        census_rows.append({
            "name": f"{_emoji(c['name'])} {c['name']}", "lv": profile, "total": total,
            "total_color": "#c0392b" if total >= 50 else ("#0a6e44" if total <= 16 else "#1f4e79"),
        })
    census_rows.sort(key=lambda r: r["total"], reverse=True)
    census_head = (f"韭菜浓度普查：<b>{census_rows[0]['name']} {census_rows[0]['total']}% 最高、"
                   f"{census_rows[-1]['name']} {census_rows[-1]['total']}% 最低</b>") if census_rows else "数据不足"
    census_kicker = ("核心发现：按板块热度排序的结构估算分布；<b>软数据（股吧/雪球样本）采集缺失，L1-L5 为结构估算，按 v4.0 规则降级</b>。")
    census_verdict = ("侦探结论：浓度只描述人群，不预测涨跌——故事越新散户越浓，机构越集中越像阵地战。"
                      "（本期为估算分布，不作为情绪结论。）")

    # ---- 资金/时间轴（缺数据源）----
    degraded_list = list(degraded_notes)
    degraded_list.append("验证点对答案：首期无上一期结构化数据，未生成")
    degraded_list.append("尾盘时间轴：分钟级数据源缺失")
    degraded_list.append("主力资金双栏：板块资金流数据源缺失")
    degraded_list.append("L1-L5 分布：软数据采集缺失，为结构估算")

    # ---- 矛盾与情景 ----
    conflicts = [
        f"🔴 <b>多头说：</b>涨停 {zt.get('tc', 0)} 家、封板率 {seal_rate:.0f}%，最强板块 {strongest} 提供赚钱效应；"
        f"沪指 {idx.get('上证指数', [{}])[-1].get('pct', '—') if idx.get('上证指数') else '—'}%。",
        f"🟢 <b>空头说：</b>上涨占比仅 {(up_pct or 0):.1f}%、跌停 {raw.get('dt_tc', 0)} 家，最弱板块 {weakest}；"
        f"量能环比 {vol_chg_txt}，增量资金不足。",
        "🔮 <b>关键变量：</b>①权重与题材的跷跷板方向 ②涨停家数能否回升 ③ETF 端是否出现连续放量 ④外围与政策催化。",
    ]
    is_friday = date.fromisoformat(as_of).weekday() == 4
    label = "下周一预判 · 精简3情景" if is_friday else "明天预判 · 精简3情景"
    if (vol_chg or 0) < 0 and (up_pct or 0) < 50:
        scenarios = [
            {"title": "情景A｜超跌修复", "prob": 30, "text": f"{weakest}止跌、涨停回升 50+，需量能回到均量上方。"},
            {"title": "情景B｜继续降温", "prob": 45, "text": f"量能继续收缩，{weakest}方向扩散，跌停家数 20+。<b>最可能</b>。"},
            {"title": "情景C｜风格再平衡", "prob": 25, "text": f"权重歇脚、题材修复，沪指窄幅震荡等待新催化。"},
        ]
    elif (up_pct or 0) >= 60:
        scenarios = [
            {"title": "情景A｜延续反弹", "prob": 40, "text": "赚钱效应延续，涨停家数维持高位，量能温和放大。"},
            {"title": "情景B｜冲高回落", "prob": 35, "text": "早盘惯性冲高后分化，注意炸板率与封板率变化。"},
            {"title": "情景C｜缩量回调", "prob": 25, "text": "量能不足导致反弹一日游，回踩确认支撑。"},
        ]
    else:
        scenarios = [
            {"title": "情景A｜震荡偏强", "prob": 35, "text": "主线延续、权重稳定，指数窄幅上行。"},
            {"title": "情景B｜分化加剧", "prob": 40, "text": "结构行情延续，涨跌家数差距拉大。<b>最可能</b>。"},
            {"title": "情景C｜共振回调", "prob": 25, "text": "外围或情绪转弱，指数与题材同步降温。"},
        ]

    # ---- 数据说明 ----
    disc = [
        f"<b>📌 口径：</b>指数为 {date_dot} 收盘：{'；'.join(idx_lines)}；两市成交 {_yi(today_amt)}"
        + (f"，较上日 {vol_chg:+.1f}%" if vol_chg is not None else "（环比缺失）")
        + f"；涨跌家数 {up}/{down}（{(up_pct or 0):.1f}%）、涨停 {zt.get('tc', 0)}/炸板 {zb.get('tc', 0)}/跌停 {raw.get('dt_tc', 0)}、封板率 {seal_rate:.1f}%、最高 {max_board} 板。",
        "<b>📌 温度计：</b>按 scoring-v4 锚点复算，输入见 scores.json；"
        + "；".join(f"{k}={scores[k].score}" for k in ("market_heat", "money_effect", "discussion", "fear_greed", "risk_appetite"))
        + "。",
        "<b>📌 ETF口径：</b>今日成交 ÷ 近14日日均成交（ETF 日K口径）；分钟级尾盘占比缺失。",
        "<b>📌 L1-L5 与韭菜浓度：</b>本期未完成每板块≥15条股吧/雪球样本采集，分布为结构估算（按 v4.0 降级），不作为情绪结论；韭菜浓度=L1+L2。",
        "<b>📌 文案：</b>规则引擎稿（LLM 启用时自动改写叙事字段）。",
        "<b>📌 免责：</b>本报告为娱乐化的市场情绪观察，不构成任何投资建议；市场有风险，吃瓜需理性。",
    ]

    return {
        "date_cn": date_cn, "date_dot": date_dot, "prev_date_dot": prev_date_dot, "weekday": weekday,
        "title_phrase": title_phrase,
        "hero": {
            "type_tag": "韭菜指数",
            "kicker_tail": f"散户吃瓜指数 · Retail Watcher · {date_dot} 全天收盘（{weekday}）",
            "h1_html": h1_html,
            "meta_lines": [
                f"版本：韭菜指数 TOP10 · 全天收盘 15:00 · 环比参考：{prev_date_dot} 全天；温度计环比基准：上一期读数",
                "数据来源：新浪行情/东财涨停池/乐咕涨跌家数 + ETF日K + 公开讨论（v4.0 · 规则引擎版）",
            ],
            "badges": badges, "lead_html": lead_html,
        },
        "thermos": thermos, "thermo_note_html": thermo_note,
        "verify": None,
        "top10_title": "十张卡看懂：今天什么热排什么（涨跌都有）",
        "top10_desc": "按板块热度排序：围绕最强与最弱主线组织全部叙事。",
        "top10": top10,
        "deep_title": "每张卡片：核心数据 + 散户五级 + 一句话断症",
        "deeps": deeps,
        "census_title": "故事浓度与避险阵地的分野",
        "census_head_html": census_head, "census_kicker_html": census_kicker,
        "census_rows": census_rows, "census_verdict_html": census_verdict,
        "etf": etf,
        "timeline": None,
        "funds": None,
        "conflicts": conflicts,
        "scenario_label": label,
        "scenarios": scenarios,
        "disc": disc,
        "degraded": degraded_list,
        "footer_source": "数据来源：新浪行情 + 东财涨停池 + 乐咕涨跌家数 + ETF日K · ⚠️ 仅为散户情绪观察，不构成投资建议",
    }
