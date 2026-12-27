# -*- coding: utf-8 -*-
"""韭菜指数全流程编排：collect → 打分 → 文案 → 渲染 → 归档 → DB。

用法（CLI）：
    python -m app.services.leek.pipeline --as-of 2026-10-29 --replay \
        --risk 进攻:-2.3 --risk 防御:-0.4
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ...config import get_settings
from ... import db
from . import calendar as trade_cal
from . import fetch, narrative, narrative_llm, render, runlog, scoring
from .scoring import ScoreResult

log = logging.getLogger("valuationos.leek")
TZ = ZoneInfo("Asia/Shanghai")
Progress = fetch.Progress

# 成功结束后的顺序/异步后置任务（如两市量能；main.lifespan 注册，
# 测试默认不注册 → 不触网）。hook 失败只记录，绝不影响报告与台账。
_POST_RUN_HOOKS: list = []


def register_post_run_hook(fn) -> None:
    if fn not in _POST_RUN_HOOKS:
        _POST_RUN_HOOKS.append(fn)


def _run_post_hooks(summary: dict) -> dict:
    outcomes: dict = {}
    for fn in list(_POST_RUN_HOOKS):
        name = getattr(fn, "__name__", "hook")
        try:
            outcomes[name] = fn(summary)
        except Exception as exc:  # noqa: BLE001 - hook 不得反噬主流程
            log.warning("韭菜后置任务 %s 失败：%s", name, exc, exc_info=True)
            outcomes[name] = {"status": "failed",
                              "error": f"{type(exc).__name__}: {exc}"}
    return outcomes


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
    meta = bundle.get("meta") or {}
    as_of = meta.get("as_of")
    degraded: list[str] = []
    scores: dict[str, ScoreResult] = {}

    # 两市成交额序列：只使用有效 amount；as_of 存在时必须精确包含当天，不得用上一日冒充
    sh = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("上证指数", []) if r.get("amount")}
    sz = {r["date"]: r.get("amount") for r in raw.get("idx", {}).get("深证成指", []) if r.get("amount")}
    idx_series: list[tuple[str, float]] = sorted(
        (d, sh[d] + sz[d]) for d in set(sh) & set(sz)
    )
    if as_of:
        idx_series = [(d, a) for d, a in idx_series if d <= as_of]
        has_as_of = bool(idx_series) and idx_series[-1][0] == as_of
    else:
        # 旧 bundle/回补测试未带 as_of：沿用“序列末行即当日”的历史语义
        has_as_of = True

    breadth = raw.get("breadth") or {}
    up, down = breadth.get("up"), breadth.get("down")
    # 日期闸门：stat_date 存在且与 as_of 不一致 → 该 breadth 不得用于打分（按缺失处理）
    stat_date = breadth.get("stat_date")
    breadth_mismatch = bool(stat_date and as_of and str(stat_date) != str(as_of))
    up_ratio = None
    if breadth_mismatch:
        degraded.append(
            f"涨跌家数统计日 {stat_date} 与目标日 {as_of} 不一致（非当日），未用于打分"
        )
    elif up is not None and down:
        up_ratio = scoring.up_ratio_from_breadth(int(up), int(down))
    if up_ratio is None and not breadth_mismatch:
        degraded.append("涨跌家数缺失，市场热度/赚钱效应降级")

    max_board = max([int(s.get("lbc") or 0) for s in raw.get("zt", {}).get("pool", [])] or [0])

    if has_as_of and len(idx_series) >= 2:
        today, prev = idx_series[-1][1], idx_series[-2][1]
        base = [a for _, a in idx_series[-21:-1]]
        avg20 = sum(base) / len(base)
        if up_ratio is not None:
            scores["market_heat"] = scoring.market_heat(today, avg20, up_ratio)
        else:
            note = (f"涨跌家数统计日 {stat_date} 非当日，仅按成交额口径（降级）"
                    if breadth_mismatch else "历史涨跌家数不可回补，仅按成交额口径（降级）")
            scores["market_heat"] = scoring.market_heat(today, avg20, None, note=note)
        scores["discussion"] = scoring.discussion(today, prev)
    else:
        degraded.append("指数数据未更新（无 as_of 当日成交额），市场热度和讨论热度缺失")
        latest = idx_series[-1][0] if idx_series else None
        note = (f"指数数据未更新（最新 {latest}），缺少可比成交额"
                if latest else "指数数据未更新，缺少可比成交额")
        scores["market_heat"] = _neutral("market_heat", "市场热度", note)
        scores["discussion"] = _neutral("discussion", "讨论热度", note)

    zt_obj = raw.get("zt") or {}
    zt_unavailable = bool(zt_obj.get("unavailable")) or zt_obj.get("tc") is None
    zb_unavailable = bool(raw.get("zb", {}).get("unavailable"))
    zt_tc = None if zt_unavailable else int(zt_obj.get("tc"))
    zt_source = zt_obj.get("source") or ("em" if not zt_unavailable else "none")
    has_pool = bool(zt_obj.get("pool"))
    hist_pairs = [
        (p[0], p[1]) for p in (raw.get("zt_hist") or [])
        if isinstance(p, (list, tuple)) and len(p) >= 2
    ]
    # 只用“已验证有涨停”的有效值；历史缺省/失败写入的 0 不参与均值（与黄金口径一致）
    valid_hist = [v for _, v in hist_pairs if v]
    hist_total = len(hist_pairs) or fetch.ZT_HIST_WINDOW
    if up_ratio is not None and not zt_unavailable:
        zt_mean = (sum(valid_hist) / len(valid_hist)) if valid_hist else None
        notes: list[str] = []
        coverage_short = (zt_mean is not None
                          and len(valid_hist) < fetch.ZT_HIST_MIN_COVERAGE)
        money_degraded = (zt_mean is None or not has_pool
                          or zt_source != "em" or coverage_short)
        if zt_source == "legu":
            notes.append("涨停池不可用：涨停家数按乐咕真实涨停兜底，连板高度按 0 处理（降级）")
        elif not has_pool:
            notes.append("涨停池为空：连板高度按 0 处理（降级）")
        if zt_mean is None:
            notes.append("涨停均值缺失，涨停倍数修正按 0 处理")
        elif coverage_short:
            notes.append(f"涨停历史覆盖率 {len(valid_hist)}/{hist_total} 不足 "
                         f"{fetch.ZT_HIST_MIN_COVERAGE} 天，均值仅用有效值")
        scores["money_effect"] = scoring.money_effect(
            up_ratio, zt_tc, zt_mean, max_board,
            degraded=money_degraded, note="；".join(notes),
        )
    else:
        if up_ratio is None:
            reason = (f"涨跌家数统计日 {stat_date} 非当日，未用于打分"
                      if breadth_mismatch else "历史涨跌家数缺失，赚钱效应不可回补")
        else:
            reason = "涨停家数缺失（池不可用且乐咕无数据），赚钱效应降级"
        scores["money_effect"] = _neutral("money_effect", "赚钱效应", reason)

    if zt_unavailable:
        scores["fear_greed"] = _neutral("fear_greed", "恐贪情绪",
                                        "涨停家数缺失，恐贪降级（不写 0）")
    else:
        fear_notes: list[str] = []
        if zb_unavailable:
            fear_notes.append("炸板池缺失：采用涨停家数+连板高度降级口径（封板率不可用）")
        if zt_source == "legu":
            fear_notes.append("涨停池不可用，涨停家数按乐咕兜底")
        elif not has_pool:
            fear_notes.append("涨停池为空，连板高度按 0 处理")
        scores["fear_greed"] = scoring.fear_greed(
            zt_tc, None if zb_unavailable else raw.get("zb", {}).get("tc"), max_board,
            degraded=zb_unavailable or zt_source != "em" or not has_pool,
            note="；".join(fear_notes),
        )

    if risk_override:
        a_pct, d_pct = risk_override
        scores["risk_appetite"] = scoring.risk_appetite(a_pct, d_pct, note="组涨幅为复核口径")
    else:
        a_pct, d_pct, src = fetch.risk_appetite_group_pct(bundle)
        if a_pct is None or d_pct is None:
            degraded.append("风险偏好：进攻/防御组涨幅—（缺），无有效读数")
            scores["risk_appetite"] = _neutral("risk_appetite", "风险偏好", "组涨幅—（缺）")
        else:
            scores["risk_appetite"] = scoring.risk_appetite(a_pct, d_pct, note=f"组口径：{src}")
    return scores, degraded


def final_status(degraded: list[str], quality: dict) -> str:
    """关键数据集缺失或任一维度降级 → degraded；绝不把关键缺失标为 succeeded。"""
    if degraded or not (quality or {}).get("critical_ok", True):
        return "degraded"
    return "succeeded"


def archive_dir(as_of: str) -> Path:
    return get_settings().out_root / "韭菜指数" / f"{as_of}-全天"


def _backup_existing_archive(as_of: str) -> Path | None:
    """已存在归档时先改名备份，绝不覆盖既有报告。"""
    out = archive_dir(as_of)
    if not out.exists():
        return None
    try:
        if not any(out.iterdir()):
            return None
    except Exception:
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = out.with_name(f"{out.name}_backup-{stamp}")
    i = 1
    while bak.exists():
        bak = out.with_name(f"{out.name}_backup-{stamp}-{i}")
        i += 1
    out.rename(bak)
    return bak


def _compact_quality(quality: dict | None) -> dict:
    """写入 leek_runs.summary_json 的质量摘要（不放全量 per-index 细节）。"""
    q = quality or {}
    return {
        "critical_ok": q.get("critical_ok"),
        "missing": q.get("missing") or [],
        "breadth": q.get("breadth"),
        "etfs": q.get("etfs"),
        "boards": q.get("boards"),
        "news": q.get("news"),
        "llm": q.get("llm"),
        "index_ok": (q.get("index_as_of") or {}).get("ok"),
        "amount_ok": (q.get("amount") or {}).get("ok"),
    }


def _load_prev_narrative(as_of: str) -> dict | None:
    """读取上一交易日归档的 _data/narrative.json（用于昨日三问对答案）。

    无归档/解析失败 → None（首期/回补时报告写“无法对答案”，不编造）。
    """
    try:
        prev = trade_cal.prev_trading_day(date.fromisoformat(as_of))
        path = archive_dir(prev.isoformat()) / "_data" / "narrative.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def run_leek(
    as_of: str,
    *,
    replay: bool = True,
    force: bool = False,
    backfill: bool = False,
    risk_override: tuple[float, float] | None = None,
    progress: Progress | None = None,
    trigger: str = "manual",
) -> dict:
    """执行韭菜指数全流程（collect → 打分 → 文案 → 渲染 → 归档 → DB），并写运行台账。

    trigger：auto（交易日 15:10 定时）/ manual（API 手动）/ catch_up（启动补跑）/
    retry（自动重试）/ backfill（历史回补）。
    台账（leek_runs）写入失败绝不影响报告产出；异常时先记 failed 再原样抛出。
    """
    if trigger not in runlog.TRIGGERS:
        raise ValueError(f"trigger 取值应为 {runlog.TRIGGERS}")
    started = datetime.now(TZ)
    base_progress = progress or (lambda s, m: None)
    run_id = runlog.start_run(as_of, trigger, stage="start")

    def progress(stage: str, msg: str) -> None:  # noqa: F811 - 包装原回调，同步台账阶段
        runlog.set_stage(run_id, stage)
        base_progress(stage, msg)

    try:
        d = date.fromisoformat(as_of)
        if not trade_cal.is_trading_day(d):
            raise ValueError(f"{as_of} 不是交易日")
        db.init_db()  # 幂等轻量迁移（补 quality 列、建 leek_runs 表），支持 CLI/脚本独立运行
        prev = trade_cal.prev_trading_day(as_of)

        if backfill:
            progress("collect", f"历史回补 {as_of} 数据")
            bundle = fetch.collect_backfill(as_of, progress=progress)
        else:
            progress("collect", f"采集/回放 {as_of} 数据")
            bundle = fetch.collect(as_of, replay=replay, force=force, progress=progress)

        # 关键数据完整性（live 已在 fetch 内评估；回放旧缓存时在此补算）
        quality = (bundle.get("meta") or {}).get("quality") or fetch.assess_bundle_quality(bundle)
        bundle.setdefault("meta", {})["quality"] = quality
        quality_missing = [m for m in (quality.get("missing") or []) if m]

        progress("score", "计算五支温度计")
        scores, degraded = compute_scores(bundle, risk_override=risk_override, progress=progress)

        # 上期分数（若库内存在）：用于温度计环比
        prev_scores: dict[str, int] = {}
        with db.connect() as conn:
            row = conn.execute("SELECT scores FROM leek_days WHERE date=?", (prev.isoformat(),)).fetchone()
            if row and row["scores"]:
                try:
                    for item in json.loads(row["scores"]):
                        if scoring.observed_score(item) is not None:
                            prev_scores[item["key"]] = item["score"]
                except Exception:
                    prev_scores = {}

        progress("narrate", "生成文案上下文")
        prev_narrative = _load_prev_narrative(as_of)
        report = narrative.build_report(
            bundle, scores, prev_scores=prev_scores or None, prev_report=prev_narrative
        )

        llm_info: dict = {"used": False, "error": "未启用"}
        if get_settings().leek_llm_enabled:
            progress("narrate_llm", "LLM 改写叙事（失败自动回退规则稿）")
            report, llm_info = narrative_llm.enrich(
                report, bundle, scores, timeout=get_settings().leek_llm_timeout_s
            )
        # LLM 状态持久化（meta + quality + 数据说明），失败回退必须可见，不得静默
        llm_quality = {
            "used": bool(llm_info.get("used")),
            "applied": llm_info.get("applied") or [],
            "error": llm_info.get("error"),
        }
        bundle.setdefault("meta", {})["llm"] = llm_info
        quality["llm"] = llm_quality
        narrative.apply_llm_note(report, llm_info)

        progress("render", "渲染 HTML 与长图")
        backup_path = _backup_existing_archive(as_of)
        if backup_path:
            progress("archive", f"已有归档已备份：{backup_path.name}")
        out_dir = archive_dir(as_of)
        result = render.render_report(report, out_dir)
        if result.get("png_error"):
            # PNG 失败非致命：HTML/DB 正常，meta 与 summary 记录原因
            bundle.setdefault("meta", {})["png_error"] = result["png_error"]

        # 归档数据
        data_dir = out_dir / "_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in {
            "raw.json": bundle["raw"],
            "etfs.json": bundle.get("etfs", {}),
            "stocks_key.json": bundle.get("stocks_key", {}),
            "boards_extra.json": bundle.get("boards_extra", {}),
            "news.json": bundle.get("news", []),
            "timeline.json": bundle.get("timeline"),
            "funds.json": report.get("funds"),
            "verify.json": {"verify": report.get("verify"),
                            "verify_next": report.get("verify_next")},
            "meta.json": bundle.get("meta", {}),
            "scores.json": [s.__dict__ for s in scores.values()],
            "narrative.json": report,
        }.items():
            (data_dir / name).write_text(json.dumps(payload, ensure_ascii=False, default=str, indent=1), encoding="utf-8")

        # 任何关键数据集缺失 → 不得 succeeded（降级并以 degraded 落库）
        critical_ok = bool(quality.get("critical_ok", True))
        status = final_status(degraded, quality)
        degraded_all = (degraded
                        + [d_.get("reason", "") for d_ in bundle.get("meta", {}).get("degraded", [])]
                        + quality_missing)
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO leek_days(date,status,scores,dir_path,degraded,quality,created_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(date) DO UPDATE SET status=excluded.status, scores=excluded.scores,
                   dir_path=excluded.dir_path, degraded=excluded.degraded,
                   quality=excluded.quality, created_at=excluded.created_at""",
                (as_of, status,
                 json.dumps([s.__dict__ for s in scores.values()], ensure_ascii=False, default=str),
                 str(out_dir),
                 json.dumps(degraded_all, ensure_ascii=False),
                 json.dumps(quality, ensure_ascii=False, default=str),
                 datetime.now().isoformat(timespec="seconds")),
            )

        duration_s = round((datetime.now(TZ) - started).total_seconds(), 1)
        summary = {
            "date": as_of,
            "status": status,
            "critical_ok": critical_ok,
            "quality": quality,
            "scores": {k: {"score": s.reading, "label": s.label if s.reading is not None else "缺失",
                           "degraded": s.degraded} for k, s in scores.items()},
            "files": result,
            "degraded": degraded_all,
            "archive_dir": str(out_dir),
            "archive_backup": str(backup_path) if backup_path else None,
            "mode": bundle.get("meta", {}).get("mode"),
            "llm": llm_info,
            "run_id": run_id,
            "trigger": trigger,
            "duration_s": duration_s,
        }
        runlog.finish_run(run_id, status, summary={
            "date": as_of,
            "status": status,
            "critical_ok": critical_ok,
            "scores": summary["scores"],
            "mode": summary["mode"],
            "llm": llm_info,
            "files": result,
            "duration_s": duration_s,
            "quality": _compact_quality(quality),
            "degraded_count": len(degraded_all),
        })
        progress("done", f"完成：{out_dir}")
        # 报告/归档/台账全部完成后才执行后置任务；失败不影响本 run 的返回
        summary["post_hooks"] = _run_post_hooks(summary)
        return summary
    except Exception as exc:
        runlog.finish_run(run_id, "failed", error=f"{type(exc).__name__}: {exc}")
        raise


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
