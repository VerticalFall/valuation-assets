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

import html as html_lib
import math
from datetime import date

from .scoring import DIMENSIONS, ScoreResult

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

# 缺失统一占位：绝不把缺失写成 0 / 中性事实
MISSING = "—（缺）"


def _esc(value) -> str:
    """外部文本（快讯标题/来源、板块名、领涨股等）→ HTML 安全文本。

    模板使用 autoescape=False（规则稿需要渲染受控 HTML，如 <b>/<em>），
    因此外部字符串必须在写入报告数据时转义；受控 HTML 字段（*_html）不经过本函数。
    LLM prompt 使用 bundle 原始新闻，不受此处影响。
    """
    return html_lib.escape(str(value if value is not None else ""), quote=True)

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

def _emoji(name: str) -> str:
    for kw, e in EMOJI_KEYWORDS:
        if kw in str(name):
            return e
    return "📊"


def _yi(v: float | None) -> str:
    """元 → 中文金额（亿/万亿）；缺失显示 —（缺），不写 0。"""
    if v is None or v == 0:
        return MISSING
    if v >= 1e12:
        return f"{v / 1e12:.2f}万亿"
    return f"{v / 1e8:.0f}亿"


def _pct(v: float | None) -> str:
    return MISSING if v is None else f"{v:+.2f}%"


def _mult(v: float | None) -> str:
    return MISSING if v is None else f"{v:.2f}x"


def date_parts(as_of: str) -> tuple[str, str, str]:
    d = date.fromisoformat(as_of)
    return f"{d.month}月{d.day}号", f"{d.year}.{d.month}.{d.day}", WEEKDAYS[d.weekday()]


def _amount_series(raw: dict) -> list[tuple[str, float]]:
    sh = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("上证指数", []) if r.get("amount")}
    sz = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("深证成指", []) if r.get("amount")}
    dates = sorted(set(sh) & set(sz))
    return [(d, sh[d] + sz[d]) for d in dates]


_INDEX_SOURCE_LABELS = {
    "tx": "腾讯日K", "tx_snapshot": "腾讯收盘快照",
    "tx_close_only": "腾讯日K(仅收盘)", "sina_close_only": "新浪日线(仅收盘)",
    "sina": "新浪日线", "em": "东财指数", "none": None,
}
_NEWS_SOURCE_LABELS = {"cls": "财联社快讯", "em": "东财快讯", "cx": "财新快讯", "none": None}
_BOARD_SOURCE_LABELS = {"ths": "同花顺90行业", "sina": "新浪49行业", "none": None,
                        "unknown": None}


def _source_line(bundle: dict, *, has_news: bool) -> str:
    """按实际 meta.sources/数据情况动态生成来源行：无数据不得署名。"""
    meta = bundle.get("meta") or {}
    sources = meta.get("sources") or {}
    raw = bundle.get("raw") or {}
    parts: list[str] = []

    idx_labels: list[str] = []
    idx_missing = True
    for name, rows in (raw.get("idx") or {}).items():
        if rows:
            idx_missing = False
        label = _INDEX_SOURCE_LABELS.get(sources.get(f"idx.{name}"))
        if label is None and rows:
            label = "腾讯收盘快照" if rows[-1].get("snapshot") else "来源未标注"
        if label and label not in idx_labels:
            idx_labels.append(label)
    if idx_labels:
        parts.append("指数：" + "、".join(idx_labels))
    else:
        parts.append("指数：" + (MISSING if idx_missing else "来源未标注"))

    breadth = raw.get("breadth") or {}
    if breadth.get("up") is not None and breadth.get("down") is not None:
        parts.append("涨跌家数：乐咕")
    else:
        parts.append("涨跌家数：" + MISSING)

    zt = raw.get("zt") or {}
    dt = raw.get("dt") or {}
    if zt.get("unavailable") or zt.get("tc") is None:
        zt_label = MISSING
    elif zt.get("source") == "legu":
        zt_label = "乐咕涨停(兜底)"
    else:
        zt_label = "东财涨停池"
    dt_source = dt.get("source")
    dt_label = ("乐咕跌停" if dt_source == "legu"
                else "东财跌停池" if dt_source == "em" else MISSING)
    zb_label = "东财炸板池" if not (raw.get("zb") or {}).get("unavailable") else MISSING
    parts.append(f"涨停/炸板/跌停：{zt_label} / {zb_label} / {dt_label}")

    board_label = _BOARD_SOURCE_LABELS.get(sources.get("boards") or "none")
    parts.append("板块：" + (board_label or MISSING))

    if has_news:
        news_label = _NEWS_SOURCE_LABELS.get(sources.get("news") or "none")
        parts.append("快讯：" + (news_label or MISSING))
    else:
        parts.append("快讯：" + MISSING)

    if bundle.get("etfs"):
        parts.append("ETF：新浪日K")
    if bundle.get("timeline"):
        parts.append("分钟线：新浪5分钟K")
    return "数据来源：" + " + ".join(parts)


_BOARD_STOP_CHARS = "行业及与和板块制造设备服务概念"


def _board_core(name: str) -> str:
    """板块名归一：去掉“行业/及/与/板块”等虚词，便于同花顺/东财行业名匹配。"""
    return "".join(ch for ch in str(name or "") if ch not in _BOARD_STOP_CHARS).strip()


def _board_match(board_name: str, hybk: str) -> bool:
    b, h = str(board_name or "").strip(), str(hybk or "").strip()
    if not b or not h:
        return False
    if b in h or h in b:
        return True
    bc, hc = _board_core(b), _board_core(h)
    return bool(bc and hc and (bc in hc or hc in bc))


def _board_stocks(c: dict, zt_pool: list[dict]) -> list[dict]:
    """代表个股：同花顺领涨股 + 涨停池按板块匹配（成交额降序），最多 2 只。"""
    stocks: list[dict] = []
    lead = str(c.get("lead") or "").strip()
    if lead:
        stocks.append({"name": lead, "pct": c.get("lead_pct"), "src": "lead"})
    matched = [s for s in zt_pool if _board_match(c.get("name", ""), s.get("hybk", ""))]
    matched.sort(key=lambda s: (s.get("amount") or 0, s.get("lbc") or 0), reverse=True)
    for s in matched:
        nm = str(s.get("n") or "").strip()
        if not nm or any(x["name"] == nm for x in stocks):
            continue
        stocks.append({"name": nm, "pct": s.get("zdp"), "src": "zt"})
        if len(stocks) >= 2:
            break
    return stocks[:2]


def _stocks_display(stocks: list[dict]) -> str | None:
    if not stocks:
        return None
    parts = []
    for s in stocks:
        label = "领涨" if s.get("src") == "lead" else "涨停"
        pct = _pct(s.get("pct")) if s.get("pct") is not None else ""
        parts.append(f"{label} {s['name']}{(' ' + pct) if pct else ''}")
    return _esc("代表：" + " · ".join(parts))


def _board_candidates(bundle: dict) -> list[dict]:
    raw = bundle["raw"]
    as_of = (bundle.get("meta") or {}).get("as_of")
    zt_pool = raw.get("zt", {}).get("pool", [])
    boards = bundle.get("boards_extra") or {}
    items: list[dict] = []

    for code, b in boards.items():
        name = str(b.get("name", "")).strip()
        pct = b.get("pct")
        amt = b.get("amt")
        if not name or pct is None:
            continue
        zt_n = sum(1 for s in zt_pool if _board_match(name, s.get("hybk", "")))
        main = b.get("main")
        heat = abs(float(pct)) * 8 + math.log1p(float(amt or 0)) * 2 + zt_n * 4
        if main is not None:
            heat += math.log1p(abs(float(main))) * 1.5  # 净流入绝对值参与热度（行业口径）
        items.append({
            "name": name, "pct": float(pct), "amt": amt, "main": main,
            "lead": b.get("lead"), "lead_pct": b.get("lead_pct"),
            "up": b.get("up"), "down": b.get("down"),
            "zt_n": zt_n, "heat": heat, "source": "board",
        })

    if len(items) < 10:  # 数据不足时用“当日”指数补位（旧日数据不得冒充今日）
        for idx_name, rows in raw.get("idx", {}).items():
            last = rows[-1] if rows else None
            if last and last.get("pct") is not None and (not as_of or last.get("date") == as_of):
                items.append({"name": idx_name, "pct": float(last["pct"]),
                              "amt": (last.get("amount") / 1e8) if last.get("amount") else None,
                              "main": None, "lead": None, "lead_pct": None,
                              "up": None, "down": None,
                              "zt_n": 0, "heat": abs(float(last["pct"])) * 8 + 20, "source": "index"})
    items.sort(key=lambda x: x["heat"], reverse=True)
    for item in items:
        item["stocks"] = _board_stocks(item, zt_pool) if item.get("source") == "board" else []
    return items


def _max_board(zt_pool: list[dict]) -> int:
    return max([int(s.get("lbc") or 0) for s in zt_pool] or [0])


def _rank_deeps(candidates: list[dict], zt_pool: list[dict]) -> list[dict]:
    """深吃瓜卡片：只输出可验证的盘面/涨停/个股数据；L1-L5 无≥15样本 → 显示样本不足。"""
    deeps = []
    for i, c in enumerate(candidates[:6]):
        zt_hi = max([int(s.get("lbc") or 0) for s in zt_pool
                     if _board_match(c["name"], s.get("hybk", ""))] or [0])
        rows = [
            ["盘面", f"{_pct(c['pct'])}·成交{(c['amt'] or 0):.0f}亿" if c.get("amt") else _pct(c["pct"])],
            ["涨停", (f"{c['zt_n']}家·最高{zt_hi}板" if c["zt_n"] else "无涨停")
                     if zt_pool else MISSING],
        ]
        stk_txt = _stocks_display(c.get("stocks") or [])
        if stk_txt:
            rows.append(["个股", stk_txt])
        deeps.append({
            "cls": f"c{i + 1}", "name": _esc(f"{_emoji(c['name'])} {c['name']}"),
            "tag": f"{_emoji(c['name'])} {_pct(c['pct'])}",
            "big": _pct(c["pct"]), "unit": "当日涨跌", "color": "#c0392b" if c["pct"] > 0 else "#0a8f5b",
            "rows": rows, "lv": None, "lv_est": False,
            "ding": _esc("样本不足：L1-L5 需每板块≥15条股吧/雪球样本，本期不输出断症。"),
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
        return MISSING if m is None else f"{m:.2f}x"

    rows = []
    for s in stats:
        m = s["mult"]
        if m is None:
            note = "基线—（缺）"
        elif m >= 1.5 and s["pct"] is not None and s["pct"] < 0:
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
            "name": _esc(f"{s['code']} {ETF_SHORT.get(s['code'], s['name'])}"),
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

    mults = [s["mult"] for s in stats if s["mult"] is not None]
    max_mult = max(mults) if mults else None
    total_amt = sum(s["amount"] for s in stats)
    broad = [s for s in stats if s["code"] in ("510300", "159919", "510310", "510330")]
    broad_vals = [s["mult"] for s in broad if s["mult"] is not None]
    broad_avg = sum(broad_vals) / len(broad_vals) if broad_vals else None
    growth = [s for s in stats if s["code"] in ("159915", "588000", "588080")]
    growth_vals = [s["mult"] for s in growth if s["mult"] is not None]
    growth_avg = sum(growth_vals) / len(growth_vals) if growth_vals else None
    growth_pcts = [s["pct"] for s in growth if s["pct"] is not None]
    growth_pct = min(growth_pcts) if growth_pcts else None

    if max_mult is None:
        stamp_big, stamp_sub = "量能—（缺）", "14日基线不足"
    elif max_mult >= 5:
        stamp_big, stamp_sub = "爆量异动", "疑似托底资金"
    elif max_mult >= 2:
        stamp_big, stamp_sub = "局部放量", "个别ETF异动"
    elif max_mult >= 1.2:
        stamp_big, stamp_sub = "温和异动", "未见连续托底"
    else:
        stamp_big, stamp_sub = "未见国家队", "量能平淡"

    top3 = sorted([s for s in stats if s["mult"] is not None],
                  key=lambda x: x["mult"], reverse=True)[:2]
    top3_txt = "；".join(f"{ETF_SHORT.get(s['code'], s['code'])} {s['mult']:.2f}x" for s in top3)
    series = _amount_series(bundle["raw"])
    market_total = dict(series).get(as_of)  # 只认 as_of 当天
    share_txt = f"{(total_amt / market_total * 100):.1f}%" if market_total else MISSING
    why = (
        f"<b>① 头号放量：</b>{top3_txt or MISSING}，max {_mult(max_mult)}，距 5x 救市门槛"
        f"{'—（缺）' if max_mult is None else ('尚远' if max_mult < 5 else '已达')}<br>"
        f"<b>② 300 宽基合计：</b>平均 {_mult(broad_avg)}，"
        f"{'—（缺）' if broad_avg is None else ('未见同向共振' if broad_avg < 1.5 else '出现同向放量')}<br>"
        f"<b>③ 成长端：</b>创业板/科创合计平均 {_mult(growth_avg)}（跌 {_pct(growth_pct)}）<br>"
        f"<b>④ 量级：</b>16 只合计 {_yi(total_amt)}，占两市成交约 {share_txt}"
    )

    def verdict(tone_ok: bool | None, warn: bool = False) -> tuple[str, str]:
        if warn or tone_ok is None:
            return "⚠️ 缺失", "#b8860b"
        return ("✅ 符合", "#c0392b") if tone_ok else ("❌ 反向", "#0a8f5b")

    v1 = verdict(None if max_mult is None else max_mult >= 5)
    v2 = verdict(None if (broad_avg is None or growth_avg is None)
                 else (broad_avg >= 1.5 and growth_avg < broad_avg))
    v4 = verdict(None if max_mult is None else max_mult >= 5)
    tail30 = ((bundle.get("timeline") or {}).get("tail30") or {}).get("etf_pct")
    if tail30 is None:
        v3 = {"actual": "分钟线缺失，无法验证尾盘占比",
              "verdict": "⚠️ 缺失", "color": "#b8860b"}
    elif tail30 >= 20:
        v3 = {"actual": f"尾盘30分钟占全天 {tail30:.1f}%",
              "verdict": "⚠️ 疑有脉冲", "color": "#b8860b"}
    else:
        v3 = {"actual": f"尾盘30分钟占全天 {tail30:.1f}%",
              "verdict": "❌ 未见脉冲", "color": "#0a8f5b"}
    verify_rows = [
        {"dim": "① 载体", "sample": "300/50等权重宽基爆量",
         "actual": f"300四只{_mult(broad_avg)}·最大ETF {_mult(max_mult)}",
         "verdict": v1[0], "color": v1[1]},
        {"dim": "② 结构", "sample": "只买权重，中小盘躺平",
         "actual": f"300 {_mult(broad_avg)} vs 成长 {_mult(growth_avg)}",
         "verdict": v2[0], "color": v2[1]},
        {"dim": "③ 时点", "sample": "尾盘定点脉冲", "actual": v3["actual"], "verdict": v3["verdict"], "color": v3["color"]},
        {"dim": "④ 量级", "sample": "单日5x起步",
         "actual": f"最大 {_mult(max_mult)}，16只合计{_yi(total_amt)}",
         "verdict": v4[0], "color": v4[1]},
    ]
    if max_mult is None:
        det_verdict = (f"侦探结论：ETF 14日基线不足，最大放量 {MISSING}，"
                       f"300 宽基平均 {MISSING}、成长端 {MISSING}；本期不作国家队结论。")
    else:
        det_verdict = (f"侦探结论：16 只 ETF 最大放量 {max_mult:.2f}x（{'达' if max_mult >= 5 else '未达'}救市级门槛），"
                       f"300 宽基平均 {_mult(broad_avg)}、成长端 {_mult(growth_avg)}。"
                       + ("出现疑似托底量级，明日验证 ①宽基是否连续放量 ②50ETF 能否回 1.0x ③成长 ETF 是否连续放量。"
                          if max_mult >= 2 else
                          "未见连续托底证据——宽基缩量、局部放量更像结构性换手，不宜解读为国家队进场。"))

    return {
        "sec_title": f"答案：{stamp_big}——最大 {_mult(max_mult)}，300 宽基平均 {_mult(broad_avg)}",
        "stamp_big": stamp_big, "stamp_sub": stamp_sub, "why_html": why,
        "det_head_html": "<b>16只ETF放量倍数对账：宽基10只+行业6只</b>",
        "kicker": "今日成交 ÷ 昨日成交、今日成交 ÷ 近14个交易日日均成交（ETF 日K收盘口径，单位亿元）。",
        "rows": rows, "bars": bars,
        "verify_rows": verify_rows, "verify_title": "四维验证：今天是不是“国家队行情”",
        "det_verdict_html": det_verdict,
        "_max_mult": max_mult, "_broad_avg": broad_avg, "_total": total_amt,
    }


def build_funds(bundle: dict) -> dict | None:
    """行业口径主力净流入双栏（同花顺）：前 5 流入 / 前 5 流出，含涨跌幅与领涨股。

    明确标注“行业口径，不是个股/国家队”；无净流入字段（如新浪回退）→ None。
    """
    boards = bundle.get("boards_extra") or {}
    rows = [b for b in boards.values()
            if isinstance(b, dict) and b.get("name") and b.get("main") is not None]
    if not rows:
        return None
    inflow = sorted([b for b in rows if (b.get("main") or 0) > 0],
                    key=lambda b: b.get("main"), reverse=True)[:5]
    outflow = sorted([b for b in rows if (b.get("main") or 0) < 0],
                     key=lambda b: b.get("main"))[:5]
    if not inflow and not outflow:
        return None

    def _row(b: dict) -> dict:
        val = f"{_pct(b.get('pct'))} · 净流入 {b['main']:+.1f}亿"
        if b.get("lead"):
            lp = _pct(b.get("lead_pct")) if b.get("lead_pct") is not None else ""
            val += f" · 领涨 {b['lead']}{(' ' + lp) if lp else ''}"
        return {"name": _esc(f"{_emoji(b['name'])} {b['name']}"), "val": _esc(val)}

    return {
        "in_title": "资金流入方向（行业口径）",
        "out_title": "资金流出方向（行业口径）",
        "inflow": [_row(b) for b in inflow],
        "outflow": [_row(b) for b in outflow],
        "note_html": ("<b>口径提醒：</b>以上为同花顺行业主力净流入快照（行业口径，不是个股/国家队资金）；"
                      "净流入单位为亿元，仅作板块方向参考，不参与打分。"),
    }


def _strongest_board(bundle: dict) -> dict | None:
    boards = [b for b in (bundle.get("boards_extra") or {}).values()
              if isinstance(b, dict) and b.get("name") and b.get("pct") is not None]
    if not boards:
        return None
    return max(boards, key=lambda b: float(b["pct"]))


def build_verify_next(bundle: dict, scores: dict[str, ScoreResult]) -> dict:
    """生成本期可计算验证点（随 narrative.json 归档，下期对答案）。

    - 上涨占比：以本期上涨占比为门槛；缺失/统计日不一致 → 不生成该条（不写 50% 伪基准）；
    - 涨停家数：以本期涨停家数为门槛；缺失 → 不生成（不写 50 家伪基准）；
    - 最强板块延续：本期最强板块下期仍居热度前 10；无板块快照时退化为量能（≥20日均量）。
    """
    raw = bundle["raw"]
    as_of = bundle["meta"]["as_of"]
    breadth = raw.get("breadth") or {}
    stat_date = breadth.get("stat_date")
    mismatch = bool(stat_date and str(stat_date) != str(as_of))
    up, down = breadth.get("up"), breadth.get("down")
    up_pct = (up / (up + down) * 100) if (up is not None and down and not mismatch) else None
    zt = raw.get("zt") or {}
    zt_ok = not bool(zt.get("unavailable")) and zt.get("tc") is not None

    items: list[dict] = []
    if up_pct is not None:
        up_thr = round(up_pct)
        items.append({"key": "up_ratio", "label": "上涨占比",
                      "q": f"上涨占比≥{up_thr}%", "threshold": up_thr, "basis": "当日"})
    if zt_ok:
        zt_thr = int(zt.get("tc"))
        items.append({"key": "zt_count", "label": "涨停家数",
                      "q": f"涨停家数≥{zt_thr}家", "threshold": zt_thr, "basis": "当日"})
    strongest = _strongest_board(bundle)
    if strongest:
        items.append({"key": "top_board", "label": "最强板块延续",
                      "q": f"最强板块{strongest['name']}仍居前10", "name": strongest["name"]})
    elif _amount_ratio(bundle) is not None:
        items.append({"key": "amount_ratio", "label": "量能",
                      "q": "两市成交≥20日均量", "threshold": 100.0})
    return {"date": as_of, "items": items}


def _amount_ratio(bundle: dict) -> float | None:
    """两市成交额 ÷ 近20日均量（%），只认 as_of 当天。"""
    raw = bundle["raw"]
    as_of = bundle["meta"]["as_of"]
    series = _amount_series(raw)
    today = dict(series).get(as_of)
    prior = [a for d, a in series if d < as_of]
    if today is None or not prior:
        return None
    base = prior[-20:]
    avg = sum(base) / len(base)
    return round(today / avg * 100, 1) if avg else None


_VERDICT_STYLE = {
    "✓": ("✓", "#c0392b"),
    "✗": ("✗", "#0a8f5b"),
    "部分": ("部分", "#b8860b"),
    "—": ("—", "#8a8272"),
}


def _eval_verify_item(item: dict, bundle: dict) -> tuple[dict, str | None]:
    """计算单条验证点：返回 (表格行, 打脸/无法验证原因)。"""
    raw = bundle["raw"]
    as_of = bundle["meta"]["as_of"]
    key = item.get("key")
    verdict = "—"
    actual = MISSING
    reason: str | None = None

    if key == "up_ratio":
        breadth = raw.get("breadth") or {}
        stat_date = breadth.get("stat_date")
        mismatch = bool(stat_date and str(stat_date) != str(as_of))
        up, down = breadth.get("up"), breadth.get("down")
        thr = float(item.get("threshold") or 50)
        if up is not None and down and not mismatch:
            act = up / (up + down) * 100
            actual = f"上涨占比 {act:.1f}%"
            if act >= thr:
                verdict = "✓"
            elif act >= thr - 5:
                verdict = "部分"
            else:
                verdict = "✗"
                reason = f"上涨占比仅 {act:.1f}%，低于预判 {thr:.0f}%"
        else:
            reason = "涨跌家数" + MISSING + "，数据不足以验证"
    elif key == "zt_count":
        zt = raw.get("zt") or {}
        thr = int(item.get("threshold") or 50)
        if not zt.get("unavailable") and zt.get("tc") is not None:
            act = int(zt.get("tc"))
            actual = f"涨停 {act} 家"
            if act >= thr:
                verdict = "✓"
            elif act >= thr - 10:
                verdict = "部分"
            else:
                verdict = "✗"
                reason = f"涨停 {act} 家，低于预判 {thr} 家"
        else:
            reason = "涨停家数" + MISSING + "，数据不足以验证"
    elif key == "top_board":
        name = str(item.get("name") or "")
        boards = _board_candidates(bundle)
        names = [c["name"] for c in boards if c.get("source") == "board"]
        if not names:
            reason = "板块快照" + MISSING + "，数据不足以验证"
        elif name in names[:10]:
            rank = names.index(name) + 1
            actual = f"居板块热度第 {rank} 名"
            verdict = "✓"
        elif name in names[:30]:
            rank = names.index(name) + 1
            actual = f"居板块热度第 {rank} 名"
            verdict = "部分"
        else:
            actual = f"{name} 跌出前10"
            verdict = "✗"
            reason = f"最强板块 {_esc(name)} 跌出热度前10"
    elif key == "amount_ratio":
        ratio = _amount_ratio(bundle)
        if ratio is not None:
            actual = f"量比 {ratio:.0f}%"
            if ratio >= 100:
                verdict = "✓"
            elif ratio >= 90:
                verdict = "部分"
            else:
                verdict = "✗"
                reason = f"成交仅为20日均量的 {ratio:.0f}%"
        else:
            reason = "成交额" + MISSING + "，数据不足以验证"
    else:
        actual = "未知验证类型"

    text, color = _VERDICT_STYLE[verdict]
    q = str(item.get("q") or "")
    # q/actual 可能含上一期外部板块名 → 模板直接输出，需转义
    return ({"q": _esc(q[:30]), "a": _esc(actual[:30]), "verdict": text, "color": color}, reason)


def build_verify(bundle: dict, prev_report: dict | None) -> dict:
    """昨日三问对答案：读取上一期 narrative.json 的 verify_next，逐条给出 ✓/✗/部分。

    首期/回补无上一期时保留“无法对答案”说明，不编造；✗ 附一句归因（信息不足写“数据不足以……”）。
    """
    from . import calendar as trade_cal

    label = "昨日三问 · 对答案"
    if not prev_report:
        prev = trade_cal.prev_trading_day(bundle["meta"]["as_of"])
        return {
            "label": label, "rows": [],
            "note_html": (f"无法对答案：未找到上一交易日（{prev.year}.{prev.month}.{prev.day}）"
                          f"的 narrative.json 验证点（首期/回补），本期不编造对错。"),
        }
    verify_next = prev_report.get("verify_next") or {}
    items = verify_next.get("items") if isinstance(verify_next, dict) else verify_next
    items = [it for it in (items or []) if isinstance(it, dict)]
    if not items:
        return {
            "label": label, "rows": [],
            "note_html": "无法对答案：上一期报告未生成可计算验证点（旧版本/回补），本期不编造对错。",
        }
    rows: list[dict] = []
    reasons: list[str] = []
    for item in items[:3]:
        row, reason = _eval_verify_item(item, bundle)
        rows.append(row)
        if reason:
            reasons.append(reason)
    prev_date = verify_next.get("date") if isinstance(verify_next, dict) else None
    if prev_date:
        try:
            d = date.fromisoformat(str(prev_date))
            label = f"昨日三问 · 对答案（{d.month}/{d.day} 收盘复盘）"
        except ValueError:
            pass
    note = ("打脸与缺口归因：" + "；".join(reasons) + "。"
            if reasons else "三条均按预判方向验证；验证口径见 narrative.json。")
    return {"label": label, "rows": rows, "note_html": note}


def apply_llm_note(report: dict, llm_info: dict | None) -> None:
    """把 LLM 使用/回退状态写进数据说明（规则稿/LLM 稿必须可见，不得静默）。"""
    info = llm_info or {}
    if info.get("used"):
        applied = info.get("applied") or []
        note = f"LLM 改写（应用字段 {len(applied)} 项）"
        if info.get("error"):
            note += f"；部分回退：{str(info['error'])[:60]}"
    elif info.get("error") and info.get("error") != "未启用":
        note = f"LLM 失败回退规则稿：{str(info.get('error'))[:80]}"
    elif info.get("error") == "未启用":
        note = "规则引擎稿（LLM 未启用）"
    else:
        note = "规则引擎稿（LLM 启用时自动改写叙事字段）"
    report["disc"] = [("<b>📌 文案：</b>" + note) if "📌 文案" in line else line
                      for line in report.get("disc", [])]


def build_report(
    bundle: dict,
    scores: dict[str, ScoreResult],
    *,
    prev_scores: dict | None = None,
    prev_report: dict | None = None,
) -> dict:
    """规则引擎：bundle + 五温度计 → report 上下文。

    prev_report 为上一交易日归档的 narrative.json（含 verify_next），用于“昨日三问对答案”。
    """
    as_of = bundle["meta"]["as_of"]
    from . import calendar as trade_cal

    date_cn, date_dot, weekday = date_parts(as_of)
    prev_date = trade_cal.prev_trading_day(as_of)
    prev_date_dot = f"{prev_date.year}.{prev_date.month}.{prev_date.day}"

    raw = bundle["raw"]
    idx = raw.get("idx", {})
    date_amounts = _amount_series(raw)
    amount_map = dict(date_amounts)
    today_amt = amount_map.get(as_of)  # 只认 as_of 当天，不用上一日冒充
    prior_amounts = [(d, a) for d, a in date_amounts if d < as_of]
    prev_amt = prior_amounts[-1][1] if prior_amounts else None
    avg20 = (sum(a for _, a in prior_amounts[-20:]) / len(prior_amounts[-20:])
             if prior_amounts else None)

    breadth = raw.get("breadth", {})
    up, down = breadth.get("up"), breadth.get("down")
    breadth_stat_date = breadth.get("stat_date")
    breadth_mismatch = bool(breadth_stat_date and str(breadth_stat_date) != str(as_of))
    breadth_ok = (up is not None and down is not None and (up + down) > 0
                  and not breadth_mismatch)
    up_pct = up / (up + down) * 100 if breadth_ok else None
    if breadth_mismatch:
        # 统计日非当日：只展示统计日与状态，不把昨日涨跌家数写成今日事实
        breadth_txt = f"涨跌家数统计日 {breadth_stat_date}（非当日，未用于打分）"
    elif breadth_ok:
        breadth_txt = f"{up} 涨 / {down} 跌（{up_pct:.1f}%）"
    else:
        breadth_txt = "涨跌家数" + MISSING

    zt = raw.get("zt", {})
    zb = raw.get("zb", {})
    zt_pool = zt.get("pool", [])
    max_board = _max_board(zt_pool)
    zt_avail = not bool(zt.get("unavailable")) and zt.get("tc") is not None
    zb_avail = not bool(zb.get("unavailable")) and zb.get("tc") is not None
    flow_all_ok = zt_avail and zb_avail
    zt_tc = int(zt.get("tc")) if zt_avail else None
    zb_tc = int(zb.get("tc")) if zb_avail else None
    # 跌停缺失：显示 —（缺），绝不写 0
    dt_obj = raw.get("dt") or {}
    dt_unavailable = bool(dt_obj.get("unavailable"))
    dt_raw = raw.get("dt_tc", dt_obj.get("tc"))
    dt_tc = None if (dt_unavailable or dt_raw is None) else dt_raw
    dt_txt = MISSING if dt_tc is None else str(dt_tc)
    zt_txt = MISSING if zt_tc is None else str(zt_tc)
    zb_txt = MISSING if zb_tc is None else str(zb_tc)
    mode = (bundle.get("meta") or {}).get("mode")
    sources = (bundle.get("meta") or {}).get("sources") or {}

    # 指数收官行：日期不等于 as_of 的指数明确标注“未更新”，不冒充当天收盘
    idx_lines = []
    idx_all_fresh = bool(idx)
    for name, rows in idx.items():
        last = rows[-1] if rows else None
        src = sources.get(f"idx.{name}")
        if not last:
            idx_all_fresh = False
            idx_lines.append(f"{name} {MISSING}")
            continue
        if last.get("date") != as_of:
            idx_all_fresh = False
            idx_lines.append(f"{name} 数据未更新（最新 {last.get('date')}）")
        else:
            snap = "（收盘快照）" if (last.get("snapshot") or src == "tx_snapshot") else ""
            idx_lines.append(f"{name} {_pct(last.get('pct'))} 报 {last.get('close')}{snap}")

    # ---- badges ----
    candidates = _board_candidates(bundle)
    # 「最强/最弱」只从真实板块里选：指数仅用于 TOP10 补位，不参与强弱结论
    real_boards = [c for c in candidates if c.get("source") == "board"]
    top_board = max(real_boards, key=lambda x: x["pct"]) if real_boards else None
    worst_board = min(real_boards, key=lambda x: x["pct"]) if real_boards else None
    vol_chg = (today_amt / prev_amt - 1) * 100 if (today_amt and prev_amt) else None
    vol_diff_yi = ((today_amt - prev_amt) / 1e8
                   if (today_amt is not None and prev_amt) else None)
    vol_ratio = (today_amt / avg20 * 100) if (today_amt and avg20) else None

    etf = _etf_block(bundle, as_of)

    meta_all = bundle.get("meta") or {}
    boards_info = meta_all.get("boards") or {}
    boards_src = boards_info.get("source") or (meta_all.get("sources") or {}).get("boards") or "none"
    board_src_label = {"ths": "同花顺90行业", "sina": "新浪49行业(分类较旧)",
                       "none": "板块快照缺失"}.get(boards_src, "行业快照")
    timeline = bundle.get("timeline")
    funds = build_funds(bundle)
    verify = build_verify(bundle, prev_report)
    verify_next = build_verify_next(bundle, scores)
    news_items = []
    for n in (bundle.get("news") or [])[:6]:
        title = str(n.get("title") or "").strip()
        if not title:
            continue
        # 外部快讯：标题/来源/时间在报告数据边界转义（autoescape=False）
        news_items.append({
            "title": _esc(title[:48] + ("…" if len(title) > 48 else "")),
            "time": _esc(n.get("time") or ""),
            "source": _esc(n.get("source") or ""),
        })

    flow_badge = (f"涨停 {zt_txt} · 炸板 {zb_txt} · 跌停 {dt_txt}"
                  + (f" · 最高{max_board}板" if zt_pool else ""))
    vol_badge_text = (
        f"📊 量能 {MISSING}（指数成交额未更新）"
        if today_amt is None or vol_chg is None or vol_diff_yi is None
        else (f"📊 量能 {_yi(today_amt)} · 较昨{('缩' if vol_diff_yi < 0 else '放')}"
              f"{abs(vol_diff_yi):.0f}亿 · 为20日均量的 {vol_ratio:.1f}%")
        if vol_ratio is not None else
        (f"📊 量能 {_yi(today_amt)} · 较昨{('缩' if vol_diff_yi < 0 else '放')}"
         f"{abs(vol_diff_yi):.0f}亿 · 20日均量{MISSING}")
    )
    badges = [
        {"tone": "w", "text": "📉 " + " · ".join(idx_lines)},
        {"tone": "w", "text": vol_badge_text},
        {"tone": "w", "text": f"🌱 {breadth_txt} · {flow_badge}"},
    ]
    if top_board:
        badges.append({"tone": "hl-badge", "text": f"🔥 最强：{_emoji(top_board['name'])} {top_board['name']} {_pct(top_board['pct'])}"})
    if worst_board:
        badges.append({"tone": "g", "text": f"🧊 最弱：{_emoji(worst_board['name'])} {worst_board['name']} {_pct(worst_board['pct'])}"})
    if etf:
        badges.append({"tone": "g", "text": f"🏛 ETF：16只合计{_yi(etf['_total'])} · 最大放量 {_mult(etf['_max_mult'])}"})
    # 徽标为纯文本输出（含外部板块名）→ 统一转义一次
    badges = [{"tone": b["tone"], "text": _esc(b["text"])} for b in badges]

    # ---- 标题与导语 ----
    hs = scores["market_heat"].reading
    tone = ("热度缺失" if hs is None else "全面降温" if hs < 45 else "情绪回暖" if hs >= 70 else "多空拉锯")
    readings = {key: s.reading if s.reading is not None else "—" for key, s in scores.items()}
    readings_text = "/".join(str(readings[key]) for key in DIMENSIONS)
    strongest = f"{top_board['name']}{_pct(top_board['pct'])}" if top_board else MISSING
    weakest = f"{worst_board['name']}{_pct(worst_board['pct'])}" if worst_board else MISSING
    em_line = idx_lines[0] if idx_lines else "指数" + MISSING
    flow_h1 = f"涨停 {zt_txt} 家、跌停 {dt_txt}" + ("" if dt_tc is None else " 家")
    h1_html = (f"<em>{tone}</em>：{_esc(em_line)}，最强 {_esc(strongest)}、最弱 {_esc(weakest)}，"
               f"{flow_h1}——五支温度计读作 {readings_text}")
    title_phrase = (f"{tone}·涨停{zt_txt + '家' if zt_tc is not None else MISSING}"
                    f"·最强{top_board['name'] if top_board else MISSING}")

    vol_chg_txt = f"{vol_chg:+.1f}%" if vol_chg is not None else MISSING
    if breadth_ok and flow_all_ok:
        lead_mid = (f"上涨家数占比 {up_pct:.1f}%、涨停 {zt_tc} 家、封板率 "
                    f"{(zt_tc / max(1, zt_tc + zb_tc) * 100):.1f}%；")
    elif breadth_mismatch and flow_all_ok:
        lead_mid = (f"{breadth_txt}、涨停 {zt_tc} 家、封板率 "
                    f"{(zt_tc / max(1, zt_tc + zb_tc) * 100):.1f}%；")
    else:
        lead_mid = f"{breadth_txt}、涨停 {zt_txt} 家、封板率 {MISSING}；"
    lead_html = (f"<b>一句话看懂：</b>今日量能 {_yi(today_amt)}（环比{vol_chg_txt}），"
                 f"{lead_mid}"
                 f"板块端最强 {_esc(strongest)}、最弱 {_esc(weakest)}。整体读作「{tone}」，"
                 f"五温度计 {readings_text}。")

    # ---- 温度计 ----
    seal_rate = (None if (not flow_all_ok or zt_tc is None)
                 else zt_tc / max(1, zt_tc + zb_tc) * 100)
    seal_txt = MISSING if seal_rate is None else f"{seal_rate:.0f}%"
    rai = scores["risk_appetite"].inputs

    def _rai_txt(key: str) -> str:
        v = rai.get(key)
        return MISSING if v is None else f"{v:+.2f}%"

    descs = {
        "market_heat": (f"量比{vol_ratio:.0f}%·上涨" if vol_ratio is not None else f"量比{MISSING}·上涨")
                       + (f"{up_pct:.0f}%" if breadth_ok else MISSING),
        "money_effect": (f"{zt_txt}涨停·{max_board}板" if zt_pool else f"涨停/连板{MISSING}"),
        "discussion": f"成交额环比{vol_chg:+.1f}%" if vol_chg is not None else f"成交额环比{MISSING}",
        "fear_greed": f"封板率{seal_txt}·炸板{zb_txt + '家' if zb_tc is not None else MISSING}",
        "risk_appetite": f"进攻{_rai_txt('attack_avg_pct')} vs 防御{_rai_txt('defense_avg_pct')}",
    }
    thermos = []
    for key in DIMENSIONS:
        s = scores[key]
        prev = (prev_scores or {}).get(key) if s.reading is not None else None
        thermos.append({
            "name": s.name, "score": s.reading, "prev": prev,
            "desc": descs[key], "color": s.color, "degraded": bool(s.degraded),
            "up": (prev is None) or (s.score >= prev),
        })
    ups = sum(1 for t in thermos if t["prev"] is not None and t["score"] > t["prev"])
    downs = sum(1 for t in thermos if t["prev"] is not None and t["score"] < t["prev"])
    valid = sum(not t["degraded"] for t in thermos)
    thermo_note = f"有效 {valid}/5。讨论热度以成交额环比代替。"
    thermo_note += (f"可比项 {ups} 升 {downs} 降。" if any(t["prev"] is not None for t in thermos)
                    else "无可比读数，环比暂缺。")
    degraded_notes = [d.get("reason", "") for d in (bundle.get("meta", {}).get("degraded") or []) if d.get("reason")]
    thermo_note += (f"降级项：{'；'.join(degraded_notes[:3])}。" if degraded_notes else "")

    # ---- TOP10 / 深吃瓜 / 普查 ----
    has_boards = bool(real_boards)
    top10 = []
    for i, c in enumerate(candidates[:10]):
        amt_txt = f"成交{c['amt']:.0f}亿" if c.get("amt") is not None else f"成交{MISSING}"
        if c.get("source") == "board":
            flow_desc = f"涨停{c['zt_n']}家" if zt_pool else f"涨停{MISSING}"
            desc = f"{amt_txt}·{flow_desc}"
        else:
            desc = f"{amt_txt}·指数口径"
        top10.append({
            "name": _esc(f"{_emoji(c['name'])} {c['name']}"),
            "tag": f"{_pct(c['pct'])}",
            "desc": desc,
            "stk": _stocks_display(c.get("stocks") or []),
            "rank": i + 1,
            "color": "#c0392b" if c["pct"] > 0 else "#0a8f5b",
        })
    board_only = [c for c in candidates if c.get("source") == "board"]
    # 深吃瓜只针对真实板块：不足 6 个就少展示，不用指数冒充板块
    deep_pool = board_only
    deeps = _rank_deeps(deep_pool, zt_pool)
    # L1-L5：本期未采集每板块≥15条股吧/雪球样本 → 只显示“样本不足”，不输出百分比/断症/普查结论
    census_rows: list[dict] = []
    census_head = ("样本不足：L1-L5 需每板块≥15条股吧/雪球样本，本期不输出韭菜浓度占比。")
    census_kicker = ("核心发现：本期未采集软数据样本，L1-L5 分布与断症不适用；"
                     "不以固定模板或估算值代替样本。")
    census_verdict = "侦探结论：样本不足，本期不作韭菜浓度结论。"

    # ---- 资金/时间轴/验证点（有则展示，缺则说明，不编造）----
    quality_missing = (bundle.get("meta", {}).get("quality") or {}).get("missing") or []
    degraded_list = list(degraded_notes) + [m for m in quality_missing if m]
    if not verify.get("rows"):
        degraded_list.append("验证点对答案：无上一期可计算验证点，未对答案（不编造）")
    if timeline is None:
        degraded_list.append("尾盘时间轴：5分钟K线" + MISSING + "，未生成")
    if funds is None:
        degraded_list.append("主力资金双栏：行业净流入" + MISSING + "（新浪回退/接口失败）")
    degraded_list.append("L1-L5：样本不足（未采集每板块≥15条股吧/雪球样本），"
                         "不输出百分比/断症/普查结论")

    # ---- 矛盾与情景 ----
    sh_rows = idx.get("上证指数") or []
    sh_last = sh_rows[-1] if sh_rows else None
    sh_fresh = bool(sh_last and sh_last.get("date") == as_of)
    sh_pct_txt = _pct(sh_last.get("pct")) if sh_fresh else MISSING
    if not flow_all_ok or not breadth_ok:
        if breadth_mismatch:
            breadth_issue = f"涨跌家数统计日 {breadth_stat_date} 非当日，未用于打分"
        elif not breadth_ok:
            breadth_issue = "涨跌家数" + MISSING
        else:
            breadth_issue = "涨停/炸板数据不完整"
        conflicts = [
            f"🔴 <b>多头说：</b>量能环比 {vol_chg_txt}，风险偏好读数 {readings['risk_appetite']}；"
            f"{breadth_issue}，赚钱效应无法完整验证。",
            f"🟢 <b>空头说：</b>最强 {_esc(strongest)} 与最弱 {_esc(weakest)} 分化明显；"
            f"量能环比 {vol_chg_txt}，若不能持续则反弹易一日游。",
            "🔮 <b>关键变量：</b>①权重与题材的跷跷板方向 ②量能能否站稳均量 ③ETF 端是否连续放量 ④外围与政策催化。",
        ]
    else:
        conflicts = [
            f"🔴 <b>多头说：</b>涨停 {zt_tc} 家、封板率 {seal_rate:.0f}%，最强板块 {_esc(strongest)} 提供赚钱效应；"
            f"沪指 {sh_pct_txt}。",
            f"🟢 <b>空头说：</b>上涨占比仅 {up_pct:.1f}%、跌停 {dt_txt}，最弱板块 {_esc(weakest)}；"
            f"量能环比 {vol_chg_txt}，增量资金不足。",
            "🔮 <b>关键变量：</b>①权重与题材的跷跷板方向 ②涨停家数能否回升 ③ETF 端是否出现连续放量 ④外围与政策催化。",
        ]
    is_friday = date.fromisoformat(as_of).weekday() == 4
    label = "下周一预判 · 精简3情景" if is_friday else "明天预判 · 精简3情景"
    if not flow_all_ok or not breadth_ok:
        gate_note = ("历史回补：涨跌家数与涨停/炸板池" + MISSING if mode == "backfill"
                     else "数据缺失或统计日不一致：涨跌家数/涨停/炸板未完整用于打分")
        scenarios = [
            {"title": "情景A｜偏强延续", "prob": 35, "text": f"{gate_note}，仅依据量能与风险偏好外推。"},
            {"title": "情景B｜震荡分化", "prob": 40, "text": "结构行情延续；关注量能与板块相对强弱。<b>最可能</b>。"},
            {"title": "情景C｜回调", "prob": 25, "text": "量能回落、防御占优时注意回撤。"},
        ]
    elif (vol_chg or 0) < 0 and (up_pct or 0) < 50:
        scenarios = [
            {"title": "情景A｜超跌修复", "prob": 30, "text": f"{_esc(weakest)}止跌、涨停回升 50+，需量能回到均量上方。"},
            {"title": "情景B｜继续降温", "prob": 45, "text": f"量能继续收缩，{_esc(weakest)}方向扩散，跌停家数 20+。<b>最可能</b>。"},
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
    flow_parts: list[str] = []
    if breadth_mismatch:
        flow_parts.append(f"涨跌家数统计日 {breadth_stat_date}（非当日，未用于打分，相关温度计按缺失降级）")
    elif breadth_ok:
        flow_parts.append(f"涨跌家数 {up}/{down}（{up_pct:.1f}%）")
    else:
        flow_parts.append("涨跌家数" + MISSING)
    flow_parts.append(f"涨停 {zt_txt}/炸板 {zb_txt}/跌停 {dt_txt}")
    if seal_rate is not None:
        flow_parts.append(f"封板率 {seal_rate:.1f}%")
    if zt_pool:
        flow_parts.append(f"最高 {max_board} 板")
    if not zt_avail:
        flow_parts.append("涨停家数缺失（显示 —（缺），不写 0）")
    flow_disc = "、".join(flow_parts) + "。"
    tail30 = ((timeline or {}).get("tail30") or {}).get("etf_pct")
    etf_tail_txt = (f"尾盘30分钟占全天 {tail30:.1f}%（5分钟K线）。"
                    if tail30 is not None else "分钟级尾盘占比" + MISSING + "。")
    disc = [
        f"<b>📌 口径：</b>"
        + (f"指数为 {date_dot} 收盘：" if idx_all_fresh else "指数数据未更新（以下为最新可得，不冒充今日）：")
        + f"{'；'.join(_esc(x) for x in idx_lines)}；两市成交 "
        + (_yi(today_amt) if today_amt is not None else MISSING)
        + (f"，较上日 {vol_chg:+.1f}%" if vol_chg is not None else "（环比" + MISSING + "）")
        + "；" + flow_disc,
        "<b>📌 温度计：</b>按 scoring-v4 锚点复算，输入见 scores.json；"
        + "；".join(f"{k}={readings[k]}" for k in DIMENSIONS)
        + "；缺失输入按现有口径降级（标 degraded），未改写公式/权重。",
        "<b>📌 ETF口径：</b>今日成交 ÷ 近14日日均成交（ETF 日K口径）；" + etf_tail_txt
        + ("本例 ETF 当行为历史日线合成的收盘口径。" if mode == "backfill" else ""),
        "<b>📌 板块与资金：</b>板块来源" + board_src_label
        + "；主力净流入为行业口径（行业快照，非个股/国家队）。"
        + ("历史回补无板块快照。" if mode == "backfill" else ""),
        "<b>📌 L1-L5 与韭菜浓度：</b>本期未采集每板块≥15条股吧/雪球样本，L1-L5 显示“样本不足”，"
        "不输出百分比/断症/普查结论。"
        + ("历史回补无板块快照，相关板块排序不适用。" if mode == "backfill" else ""),
    ]
    if news_items:
        news_src_label = _NEWS_SOURCE_LABELS.get(sources.get("news") or "none") or "实际来源"
        disc.append(f"<b>📌 消息面：</b>快讯标题来自{news_src_label}，未逐条核对，不参与打分与数字文案，仅作线索。")
    disc += [
        "<b>📌 文案：</b>规则引擎稿（LLM 启用时自动改写叙事字段）。"
        + (" 本报告为历史回补的降级重建，缺失输入不作零值事实使用。" if mode == "backfill" else ""),
        "<b>📌 免责：</b>本报告为娱乐化的市场情绪观察，不构成任何投资建议；市场有风险，吃瓜需理性。",
    ]

    if not has_boards:
        deeps = []
        census_rows = []
        census_head = "无板块快照且 L1-L5 样本不足：浓度普查不适用"
        census_kicker = "核心发现：缺少行业板块与软数据样本，本期不输出分布/断症/普查结论。"
        census_verdict = "侦探结论：数据不足，本节留空。"

    source_line = _source_line(bundle, has_news=bool(news_items))

    board_facts = [
        {"name": c["name"], "pct": c["pct"], "amt": c.get("amt"), "main": c.get("main"),
         "zt_n": c.get("zt_n"), "lead": c.get("lead"), "lead_pct": c.get("lead_pct")}
        for c in candidates[:10] if c.get("source") == "board"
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
                source_line + "（v4.0 · 规则引擎版）"
                + ("；历史回补：涨停池/涨跌家数/板块快照" + MISSING + "，已降级" if mode == "backfill" else ""),
            ],
            "badges": badges, "lead_html": lead_html,
        },
        "thermos": thermos, "thermo_note_html": thermo_note,
        "verify": verify,
        "verify_next": verify_next,
        "top10_title": ("十张卡看懂：板块快照" + MISSING + "（仅当日指数可补位）" if not has_boards
                        else "十张卡看懂：今天什么热排什么（涨跌都有）"),
        "top10_desc": ("板块快照" + MISSING + "：TOP10 仅在有当日指数时补位，不展示旧日榜单。"
                       if not has_boards else "按板块热度排序：围绕最强与最弱主线组织全部叙事。"),
        "top10": top10,
        "deep_title": ("板块快照" + MISSING + "：深吃瓜不适用" if not has_boards
                       else "每张卡片：核心数据 + 样本说明（L1-L5 无≥15样本，不输出百分比/断症）"),
        "deeps": deeps,
        "lv_estimated": False,
        "lv_estimate_note": "L1-L5 样本不足 · 需每板块≥15条股吧/雪球样本",
        "census_title": "故事浓度与避险阵地的分野",
        "census_head_html": census_head, "census_kicker_html": census_kicker,
        "census_rows": census_rows, "census_verdict_html": census_verdict,
        "etf": etf,
        "timeline": timeline,
        "funds": funds,
        "news": news_items,
        "board_facts": board_facts,
        "conflicts": conflicts,
        "scenario_label": label,
        "scenarios": scenarios,
        "disc": disc,
        "degraded": degraded_list,
        "footer_source": source_line + " · ⚠️ 仅为散户情绪观察，不构成投资建议",
    }
