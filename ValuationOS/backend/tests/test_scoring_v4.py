# -*- coding: utf-8 -*-
"""scoring-v4 黄金用例：用 2026-10-29 实测数据回放五支温度计。

当期报告：市场热度 42 / 赚钱效应 30 / 讨论热度 52 / 恐贪情绪 66 / 风险偏好 14。

- 前四维可从原始输入精确复算 → 断言精确值；
- 风险偏好：v4 未定义段内插值，本实现采用分段线性锚点
  精确复现 -1.9% -> 14°，并做单调性校验。
"""
import json
from pathlib import Path

import pytest

from app.services.leek import scoring

FIXTURE = Path(__file__).parent / "fixtures" / "leek" / "2026-10-29" / "raw.json"


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def amount_series(raw):
    sh = {r["date"]: r["amount"] for r in raw["idx"]["上证指数"]}
    sz = {r["date"]: r["amount"] for r in raw["idx"]["深证成指"]}
    dates = sorted(set(sh) & set(sz))
    return dates, [sh[d] + sz[d] for d in dates]


def test_market_heat_replay(raw):
    dates, amounts = amount_series(raw)
    today = amounts[-1]
    avg20 = sum(amounts[-21:-1]) / 20
    b = raw["breadth"]
    up_ratio = scoring.up_ratio_from_breadth(b["up"], b["down"])
    assert up_ratio == pytest.approx(756 / 5156, abs=1e-6)  # 涨/(涨+跌)
    res = scoring.market_heat(today, avg20, up_ratio)
    assert 80 <= today / avg20 * 100 < 100  # 量比落 80–100% 段 → 基础 50
    assert res.score == 42  # 50 + clamp(−14.1, ±8)


def test_money_effect_replay(raw):
    b = raw["breadth"]
    up_ratio = scoring.up_ratio_from_breadth(b["up"], b["down"])
    hist = [v for _, v in raw["zt_hist"] if v]
    zt_mean = sum(hist) / len(hist)  # 缺池日剔除 → 53.43
    max_board = max(s.get("lbc", 0) for s in raw["zt"]["pool"])
    assert max_board == 4
    res = scoring.money_effect(up_ratio, raw["zt"]["tc"], zt_mean, max_board)
    assert res.score == 30  # 25（上涨<30%）+ 0（涨停倍数0.73）+ 5（4板）


def test_discussion_replay(raw):
    dates, amounts = amount_series(raw)
    res = scoring.discussion(amounts[-1], amounts[-2])
    assert round((amounts[-1] / amounts[-2] - 1) * 100, 1) == -4.4
    assert res.score == 52  # 段内线性：−4.4% → 51.7 → 52


def test_fear_greed_replay(raw):
    zt, zb = raw["zt"]["tc"], raw["zb"]["tc"]
    assert scoring.seal_rate_pct(zt, zb) == pytest.approx(60.9, abs=0.1)
    res = scoring.fear_greed(zt, zb, max_board=4)
    assert res.score == 66  # 封板率 60.9% 线性 → 65.7 → 66；无修正


def test_risk_appetite_replay_band():
    # 当期报告 desc：进攻 -2.3% vs 防御 -0.4%；报告分 14
    res = scoring.risk_appetite(-2.3, -0.4)
    assert res.inputs["diff_pct"] == pytest.approx(-1.9, abs=0.01)
    assert res.score == 14  # 黄金锚点：-1.9% 段内线性 -> 13.8 -> 14
    # 单调性：进攻组相对越强，分数越高
    assert scoring.risk_appetite(1.0, -1.0).score > scoring.risk_appetite(-1.0, 1.0).score


@pytest.mark.parametrize(
    "ratio_pct, expected",
    [(160, 90), (150, 90), (130, 78), (110, 65), (90, 50), (70, 32)],
)
def test_market_heat_base_segments(ratio_pct, expected):
    res = scoring.market_heat(ratio_pct, 100, 0.5)  # up_ratio 50% → 修正 0
    assert res.score == expected


def test_market_heat_up_ratio_cap():
    lo = scoring.market_heat(100, 100, 0.0)   # 偏离 −50pct → −20 → 封顶 −8
    hi = scoring.market_heat(100, 100, 1.0)   # 封顶 +8
    assert lo.score == 57 and hi.score == 73


@pytest.mark.parametrize(
    "score, label",
    [(95, "过热"), (75, "温暖"), (55, "中性"), (35, "偏冷"), (10, "冰冷")],
)
def test_color_bands(score, label):
    _, got = scoring.color_band(score)
    assert got == label


def test_fear_greed_degraded_path():
    res = scoring.fear_greed(zt_count=39, zb_count=None, max_board=4)
    assert res.degraded is True
    assert 0 <= res.score <= 100
