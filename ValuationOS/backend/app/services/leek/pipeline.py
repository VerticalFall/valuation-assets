# -*- coding: utf-8 -*-
"""韭菜指数全流程编排：collect → 打分 → 文案 → 渲染 → 归档 → DB。

用法（CLI）：
    python -m app.services.leek.pipeline --as-of 2026-10-29 --replay \
        --risk 进攻:-2.3 --risk 防御:-0.4
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from ...config import get_settings
from ... import db
from . import calendar as trade_cal
from . import fetch, narrative, narrative_llm, render, scoring
from .scoring import ScoreResult

Progress = fetch.Progress


def _neutral(key: str, name: str, note: str) -> ScoreResult:
    color, label = scoring.color_band(50)
    return ScoreResult(key=key, name=name, score=50, color=color, label=label,
                       inputs={}, degraded=True, note=note)


def compute_scores(
    bundle: dict,
    *,
    risk_override: tuple[float, float] | None = None,
    progress: Progress | None = None,
) -> tuple[dict[str, ScoreResult], list[str]]:
    """从数据包计算五支温度计。任一维度输入缺失 → 该维降级为中性分并记录原因。"""
    progress = progress or (lambda s, m: None)
    raw = bundle["raw"]
    degraded: list[str] = []
    scores: dict[str, ScoreResult] = {}

    idx_series: list[tuple[str, float]] = []
    sh = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("上证指数", []) if r.get("amount")}
    sz = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("深证成指", []) if r.get("amount")}
    for d in sorted(set(sh) & set(sz)):
        idx_series.append((d, sh[d] + sz[d]))

    breadth = raw.get("breadth") or {}
    up, down = breadth.get("up"), breadth.get("down")
    up_ratio = scoring.up_ratio_from_breadth(int(up), int(down)) if (up is not None and down) else None
    if up_ratio is None:
        degraded.append("涨跌家数缺失，市场热度/赚钱效应降级")

    max_board = max([int(s.get("lbc") or 0) for s in raw.get("zt", {}).get("pool", [])] or [0])

    if len(idx_series) >= 2 and up_ratio is not None:
        today, prev = idx_series[-1][1], idx_series[-2][1]
        base = [a for _, a in idx_series[-21:-1]]
        avg20 = sum(base) / len(base)
        scores["market_heat"] = scoring.market_heat(today, avg20, up_ratio)
        scores["discussion"] = scoring.discussion(today, prev)
    else:
        degraded.append("两市成交额缺失（指数回退源无成交额），市场热度/讨论热度降级为中性")
        scores["market_heat"] = _neutral("market_heat", "市场热度", "成交额缺失")
        scores["discussion"] = _neutral("discussion", "讨论热度", "成交额缺失")

    if up_ratio is not None:
        hist = [v for _, v in raw.get("zt_hist", []) if v]
        zt_mean = (sum(hist) / len(hist)) if hist else None
        scores["money_effect"] = scoring.money_effect(
            up_ratio, raw.get("zt", {}).get("tc", 0), zt_mean, max_board,
            degraded=zt_mean is None,
        )
    else:
        scores["money_effect"] = _neutral("money_effect", "赚钱效应", "涨跌家数缺失")

    scores["fear_greed"] = scoring.fear_greed(
        raw.get("zt", {}).get("tc", 0), raw.get("zb", {}).get("tc"), max_board)

    if risk_override:
        a_pct, d_pct = risk_override
        scores["risk_appetite"] = scoring.risk_appetite(a_pct, d_pct, note="组涨幅为复核口径")
    else:
        a_pct, d_pct, src = fetch.risk_appetite_group_pct(bundle)
        if a_pct is None or d_pct is None:
            degraded.append("风险偏好：进攻/防御组涨幅不可得，降级为中性 50")
            scores["risk_appetite"] = _neutral("risk_appetite", "风险偏好", "组涨幅不可得")
        else:
            scores["risk_appetite"] = scoring.risk_appetite(a_pct, d_pct, note=f"组口径：{src}")
    return scores, degraded


def archive_dir(as_of: str) -> Path:
    return get_settings().out_root / "韭菜指数" / f"{as_of}-全天"


def run_leek(
    as_of: str,
    *,
    replay: bool = True,
    force: bool = False,
    risk_override: tuple[float, float] | None = None,
    progress: Progress | None = None,
) -> dict:
    progress = progress or (lambda s, m: None)
    d = date.fromisoformat(as_of)
    if not trade_cal.is_trading_day(d):
        raise ValueError(f"{as_of} 不是交易日")
    prev = trade_cal.prev_trading_day(as_of)

    progress("collect", f"采集/回放 {as_of} 数据")
    bundle = fetch.collect(as_of, replay=replay, force=force, progress=progress)

    progress("score", "计算五支温度计")
    scores, degraded = compute_scores(bundle, risk_override=risk_override, progress=progress)

    # 上期分数（若库内存在）：用于温度计环比
    prev_scores: dict[str, int] = {}
    with db.connect() as conn:
        row = conn.execute("SELECT scores FROM leek_days WHERE date=?", (prev.isoformat(),)).fetchone()
        if row and row["scores"]:
            try:
                for item in json.loads(row["scores"]):
                    prev_scores[item["key"]] = item["score"]
            except Exception:
                prev_scores = {}

    progress("narrate", "生成文案上下文")
    report = narrative.build_report(bundle, scores, prev_scores=prev_scores or None)

    llm_info: dict = {"used": False, "error": "未启用"}
    if get_settings().leek_llm_enabled:
        progress("narrate_llm", "LLM 改写叙事（失败自动回退规则稿）")
        report, llm_info = narrative_llm.enrich(
            report, bundle, scores, timeout=get_settings().leek_llm_timeout_s
        )

    progress("render", "渲染 HTML 与长图")
    out_dir = archive_dir(as_of)
    result = render.render_report(report, out_dir)

    # 归档数据
    data_dir = out_dir / "_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in {
        "raw.json": bundle["raw"],
        "etfs.json": bundle.get("etfs", {}),
        "stocks_key.json": bundle.get("stocks_key", {}),
        "boards_extra.json": bundle.get("boards_extra", {}),
        "meta.json": bundle.get("meta", {}),
        "scores.json": [s.__dict__ for s in scores.values()],
        "narrative.json": report,
    }.items():
        (data_dir / name).write_text(json.dumps(payload, ensure_ascii=False, default=str, indent=1), encoding="utf-8")

    status = "degraded" if (degraded or bundle.get("meta", {}).get("degraded")) else "succeeded"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO leek_days(date,status,scores,dir_path,degraded,created_at)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(date) DO UPDATE SET status=excluded.status, scores=excluded.scores,
               dir_path=excluded.dir_path, degraded=excluded.degraded, created_at=excluded.created_at""",
            (as_of, status,
             json.dumps([s.__dict__ for s in scores.values()], ensure_ascii=False, default=str),
             str(out_dir),
             json.dumps(degraded + [d_.get("reason", "") for d_ in bundle.get("meta", {}).get("degraded", [])],
                        ensure_ascii=False),
             datetime.now().isoformat(timespec="seconds")),
        )

    summary = {
        "date": as_of,
        "status": status,
        "scores": {k: {"score": s.score, "label": s.label, "degraded": s.degraded} for k, s in scores.items()},
        "files": result,
        "degraded": degraded + [d_.get("reason", "") for d_ in bundle.get("meta", {}).get("degraded", [])],
        "archive_dir": str(out_dir),
        "mode": bundle.get("meta", {}).get("mode"),
        "llm": llm_info,
    }
    progress("done", f"完成：{out_dir}")
    return summary


def _main() -> None:  # pragma: no cover - CLI 入口
    parser = argparse.ArgumentParser(description="韭菜指数管线")
    parser.add_argument("--as-of", required=True, help="交易日 YYYY-MM-DD")
    parser.add_argument("--replay", action="store_true", help="回放模式（不触网）")
    parser.add_argument("--force", action="store_true", help="live 模式强制刷新缓存")
    parser.add_argument("--risk", nargs=2, metavar=("ATTACK", "DEFENSE"), help="风险偏好组涨幅覆盖（%%）")
    args = parser.parse_args()
    risk = tuple(float(x) for x in args.risk) if args.risk else None
    summary = run_leek(args.as_of, replay=args.replay, force=args.force, risk_override=risk,
                       progress=lambda s, m: print(f"[{s}] {m}"))
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":  # pragma: no cover
    _main()
