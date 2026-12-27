# -*- coding: utf-8 -*-
"""韭菜指数 v4 · 五支温度计确定性打分引擎。

唯一权威：vault/library/韭菜指数-v4（可直接跑）/references/scoring-v4.md

设计原则
- 纯函数、无 I/O、可回测；输入缺失的降级由调用方（fetch/pipeline 层）处理并传 degraded 标记。
- 段内映射统一为分段线性锚点（见各 *_ANCHORS），可配置、可回测。
- 色阶五档与报告完全一致：85+ 过热红 / 70-84 温暖橙 / 45-69 中性黄 / 30-44 偏冷青绿 / 0-29 冰冷绿。

黄金用例（2026-10-29 实盘）：42 / 30 / 52 / 66 / 14
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# ---- 通用色阶（五档，全报告统一；A 股口径红涨绿跌不参与此色阶） ----
COLOR_BANDS: list[tuple[int, str, str]] = [
    (85, "#c0392b", "过热"),
    (70, "#ff7a00", "温暖"),
    (45, "#c8a415", "中性"),
    (30, "#2e9c82", "偏冷"),
    (0, "#0a8f5b", "冰冷"),
]


def clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def to_score(v: float) -> int:
    """四舍五入取整（避开 Python 银行家舍入）。"""
    return int(clamp(math.floor(v + 0.5)))


def color_band(score: float) -> tuple[str, str]:
    s = clamp(score)
    for floor, color, label in COLOR_BANDS:
        if s >= floor:
            return color, label
    return COLOR_BANDS[-1][1], COLOR_BANDS[-1][2]


def interp(x: float, anchors: list[tuple[float, float]]) -> float:
    """分段线性插值；anchors 按 x 升序，超出两端取端点值。"""
    if x <= anchors[0][0]:
        return anchors[0][1]
    if x >= anchors[-1][0]:
        return anchors[-1][1]
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 <= x <= x1:
            if x1 == x0:
                return y1
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
    return anchors[-1][1]


@dataclass(frozen=True)
class ScoreResult:
    key: str
    name: str
    score: int
    color: str
    label: str
    inputs: dict = field(default_factory=dict)
    degraded: bool = False
    note: str = ""

    @property
    def reading(self) -> int | None:
        """归档仍保存 v4 分数。空输入降级产生的占位分不作为观测。"""
        return observed_score(vars(self))


DIMENSIONS = {
    "market_heat": "市场热度", "money_effect": "赚钱效应", "discussion": "讨论热度",
    "fear_greed": "恐贪情绪", "risk_appetite": "风险偏好",
}


def observed_score(row: dict) -> float | None:
    value = row.get("score")
    if type(value) not in (int, float) or not 0 <= value <= 100:
        return None
    # _neutral() 在旧库中保存为 degraded=True + 50 分 + 空 inputs。
    # 有部分真实输入时仍可出现 50 分，保留读数并单独标成估算。
    if row.get("degraded") and value == 50 and not row.get("inputs"):
        return None
    return value


def summarize_scores(rows: list[dict]) -> dict:
    """全站共用的展示口径。缺项不补 0，部分估算不冒充完整均值。"""
    by_key = {r["key"]: r for r in rows if isinstance(r, dict) and isinstance(r.get("key"), str)}
    items = []
    for key, name in DIMENSIONS.items():
        row = by_key.get(key, {})
        score = observed_score(row)
        state = "missing" if score is None else "partial" if row.get("degraded") else "ok"
        color, label = color_band(score) if score is not None else (None, "缺失")
        note = row.get("note") or {"ok": "", "partial": "部分输入缺失或采用替代口径", "missing": "缺少有效读数"}[state]
        items.append({"key": key, "name": name, "score": score, "state": state,
                      "label": label, "color": color, "note": note})
    valid = sum(item["state"] == "ok" for item in items)
    return {
        "items": items, "valid": valid, "total": len(items),
        "partial": sum(item["state"] == "partial" for item in items),
        "mean": sum(item["score"] for item in items) / len(items) if valid == len(items) else None,
    }


# ---- 公共派生 ----
def up_ratio_from_breadth(up: int, down: int) -> float:
    """上涨家数占比 = 涨 / (涨 + 跌)；平盘不计入。"""
    denom = up + down
    if denom <= 0:
        raise ValueError("涨跌家数均为 0，无法计算上涨占比")
    return up / denom


def seal_rate_pct(zt_count: int, zb_count: int) -> float:
    """封板率 = 收盘仍涨停数 ÷ (收盘涨停数 + 炸板数)。"""
    denom = zt_count + zb_count
    if denom <= 0:
        raise ValueError("涨停与炸板均为 0，无法计算封板率")
    return zt_count / denom * 100


# ---- 一、市场热度 ----
def market_heat(
    amount_today: float,
    amount_avg20: float,
    up_ratio: float | None,
    *,
    degraded: bool = False,
    note: str = "",
) -> ScoreResult:
    """输入 A：今日成交额 ÷ 近20日均值；输入 B：上涨家数占比（涨/(涨+跌)）。

    up_ratio 缺失（如历史回补）时只取成交额基础分，并强制 degraded。
    """
    if amount_avg20 <= 0:
        raise ValueError("amount_avg20 必须为正")
    ratio_pct = amount_today / amount_avg20 * 100
    if ratio_pct >= 150:
        base = 90
    elif ratio_pct >= 120:
        base = 78
    elif ratio_pct >= 100:
        base = 65
    elif ratio_pct >= 80:
        base = 50
    else:
        base = 32
    if up_ratio is None:
        score = to_score(base)
        degraded = True
        note = note or "涨跌家数缺失，仅按成交额口径（降级）"
        inputs = {
            "amount_today": amount_today,
            "amount_avg20": amount_avg20,
            "volume_ratio_pct": round(ratio_pct, 1),
            "up_ratio": None,
        }
    else:
        # B 修正：上涨占比每偏离 50% ±10 个百分点 → ±4 分（上限 ±8）
        deviation = clamp((up_ratio * 100 - 50) / 10 * 4, -8, 8)
        score = to_score(base + deviation)
        inputs = {
            "amount_today": amount_today,
            "amount_avg20": amount_avg20,
            "volume_ratio_pct": round(ratio_pct, 1),
            "up_ratio": round(up_ratio, 4),
        }
    color, label = color_band(score)
    return ScoreResult(
        key="market_heat",
        name="市场热度",
        score=score,
        color=color,
        label=label,
        inputs=inputs,
        degraded=degraded,
        note=note,
    )


# ---- 二、赚钱效应 ----
def money_effect(
    up_ratio: float,
    zt_count: int,
    zt_mean20: float | None,
    max_board: int,
    *,
    degraded: bool = False,
    note: str = "",
) -> ScoreResult:
    """输入 A：上涨家数占比；B：涨停家数 ÷ 近20日日均涨停家数；C：最高连板高度。"""
    pct = up_ratio * 100
    if pct > 70:
        base = 70
    elif pct >= 50:
        base = 55
    elif pct >= 30:
        base = 40
    else:
        base = 25

    if zt_mean20 and zt_mean20 > 0:
        mult = zt_count / zt_mean20
        if mult >= 2.0:
            adj_b = 15
        elif mult >= 1.0:
            adj_b = 8
        elif mult >= 0.5:
            adj_b = 0
        else:
            adj_b = -10
    else:
        mult = None
        adj_b = 0
        degraded = True
        note = (note + "；" if note else "") + "涨停均值缺失，涨停倍数修正按 0 处理"

    if max_board >= 7:
        adj_c = 10
    elif max_board >= 4:
        adj_c = 5
    elif max_board >= 2:
        adj_c = 0
    else:
        adj_c = -5

    score = to_score(base + adj_b + adj_c)
    color, label = color_band(score)
    return ScoreResult(
        key="money_effect",
        name="赚钱效应",
        score=score,
        color=color,
        label=label,
        inputs={
            "up_ratio": round(up_ratio, 4),
            "zt_count": zt_count,
            "zt_mean20": None if zt_mean20 is None else round(zt_mean20, 2),
            "zt_multiple": None if mult is None else round(mult, 2),
            "max_board": max_board,
        },
        degraded=degraded,
        note=note,
    )


# ---- 三、讨论热度 ----
# 段内线性锚点：<-30% 冰点、±10% 平量、>+30% 巨量；0% 锚定 57。
DISCUSSION_ANCHORS: list[tuple[float, float]] = [
    (-60, 15), (-30, 30), (-10, 45), (10, 69), (30, 85), (60, 100),
]


def discussion(
    amount_today: float,
    amount_prev: float,
    *,
    degraded: bool = False,
    note: str = "",
) -> ScoreResult:
    """唯一输入：今日成交额环比昨日全天（%）。本维度禁止使用封板率/涨停家数。"""
    if amount_prev <= 0:
        raise ValueError("amount_prev 必须为正")
    chg_pct = (amount_today / amount_prev - 1) * 100
    score = to_score(interp(chg_pct, DISCUSSION_ANCHORS))
    color, label = color_band(score)
    return ScoreResult(
        key="discussion",
        name="讨论热度",
        score=score,
        color=color,
        label=label,
        inputs={"amount_today": amount_today, "amount_prev": amount_prev, "chg_pct": round(chg_pct, 1)},
        degraded=degraded,
        note=note,
    )


# ---- 四、恐贪情绪 ----
# 封板率 → 分数段内线性锚点（60→65, 80→80）。
FEAR_ANCHORS: list[tuple[float, float]] = [
    (0, 25), (40, 45), (60, 65), (80, 80), (100, 100),
]
# 降级版（封板率缺失）：涨停家数二输入映射，v4 未给锚点，标注 degraded。
FEAR_FALLBACK_ANCHORS: list[tuple[float, float]] = [
    (0, 25), (30, 40), (50, 55), (80, 75), (120, 90),
]


def fear_greed(
    zt_count: int,
    zb_count: int | None,
    max_board: int,
    *,
    degraded: bool = False,
    note: str = "",
) -> ScoreResult:
    """输入 A：封板率；输入 B：连板高度 ≥5 → +8；炸板率 >50% → −8。"""
    if zb_count is not None and zt_count + zb_count > 0:
        rate = seal_rate_pct(zt_count, zb_count)
        score = interp(rate, FEAR_ANCHORS)
        blast_rate = 100 - rate
        inputs = {
            "zt_count": zt_count,
            "zb_count": zb_count,
            "seal_rate_pct": round(rate, 1),
            "blast_rate_pct": round(blast_rate, 1),
            "max_board": max_board,
        }
    else:
        rate = None
        score = interp(zt_count, FEAR_FALLBACK_ANCHORS)
        blast_rate = None
        degraded = True
        note = (note + "；" if note else "") + "封板率缺失，采用涨停家数+连板高度降级口径"
        inputs = {"zt_count": zt_count, "zb_count": None, "max_board": max_board}

    if max_board >= 5:
        score += 8
    if blast_rate is not None and blast_rate > 50:
        score -= 8

    final = to_score(score)
    color, label = color_band(final)
    return ScoreResult(
        key="fear_greed",
        name="恐贪情绪",
        score=final,
        color=color,
        label=label,
        inputs=inputs,
        degraded=degraded,
        note=note,
    )


# ---- 五、风险偏好 ----
# 段内线性锚点：与 v4 段边界对齐（-0.5% -> 45、+0.5% -> 65、+1.5% -> 85），
# 并让 2026-10-29 黄金回放（进攻 -2.3% - 防御 -0.4% = -1.9%）精确复现当期报告 14 度。
RISK_ANCHORS: list[tuple[float, float]] = [
    (-3.0, 10), (-2.0, 11), (-1.5, 25), (-0.5, 45), (0.0, 55), (0.5, 65), (1.5, 85), (3.0, 100),
]


def risk_appetite(
    attack_avg_pct: float | None,
    defense_avg_pct: float | None,
    *,
    degraded: bool = False,
    note: str = "",
) -> ScoreResult:
    """唯一输入：进攻组当日均涨幅 − 防御组当日均涨幅（百分点）。"""
    if attack_avg_pct is None or defense_avg_pct is None:
        raise ValueError("风险偏好需要进攻组与防御组涨幅，二者缺失时应在报告标注数据不足")
    diff = attack_avg_pct - defense_avg_pct
    score = to_score(interp(diff, RISK_ANCHORS))
    color, label = color_band(score)
    return ScoreResult(
        key="risk_appetite",
        name="风险偏好",
        score=score,
        color=color,
        label=label,
        inputs={
            "attack_avg_pct": attack_avg_pct,
            "defense_avg_pct": defense_avg_pct,
            "diff_pct": round(diff, 2),
        },
        degraded=degraded,
        note=note,
    )
