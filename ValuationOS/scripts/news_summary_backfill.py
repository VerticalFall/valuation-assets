# -*- coding: utf-8 -*-
"""历史每日总结批量补生成（prompt v3；可断点续跑/幂等；只在双源同日生成）。

注意：本脚本是**历史修复/补生成工具**，不属于日常运行链路；日常总结仍由
服务端 09:00 排期 + 看门狗按“双源同日硬规则”生成。

用法（在 ValuationOS 目录下）：
    # 1) 先 dry-run（只读；不写库/文件/台账；仍做模型预检，预检失败直接退出）
    backend\\.venv\\Scripts\\python.exe scripts\\news_summary_backfill.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts\\news_summary_backfill.py --dry-run --from 2026-07-03 --to 2026-12-23

    # 2) 小样本真实生成（示例：只补 2026-12-14）
    backend\\.venv\\Scripts\\python.exe scripts\\news_summary_backfill.py --apply --from 2026-12-14 --to 2026-12-14

    # 3) 全量历史补生成（推荐夜间运行；约 172 天）
    backend\\.venv\\Scripts\\python.exe scripts\\news_summary_backfill.py --apply

默认范围：--from 2026-07-03 --to 2026-12-23（双源同日区间；04-22→07-02 只有
AI Hot、无 TrendRadar，不生成任何单源总结，按缺口日跳过）。

逐日判定：
- 双源同日可用 = AI Hot 与 TrendRadar 当日 digest 均存在、parse_status in
  (ok, partial)，且 TrendRadar newsnow 快照满足“抓取 ≥ 当日 08:00”规则；
  否则跳过并列入 gap_days（真缺口 2026-10-15、2026-12-03；以及 07-03 之前的单源日）；
  （AI Hot 当日 digest 存在但 0 条/无公司相关条目仍算双源同日可用：该板块按
   “输入未覆盖”渲染，结果 status=degraded，属如实标注。）
- 已有总结：prompt_version=v3 + mode=llm + status in (ok, degraded) 且
  meta.data_dates 双源均等于该日 → skipped（幂等，重复运行全部 skipped）；
  旧版本（v1/v2）或 mode=fallback 稿 → upgrade（force 重新生成并覆盖旧稿）；
  无总结 → generate。
- 预检：启动先调用 news_brief.model_preflight()；不通过直接退出（exit 3），
  不写任何总结/台账；--dry-run 同样预检。
- 默认不允许自动写 fallback 稿：模型预检/调用/校验失败 → news_summary_runs
  记 failed、不写 news_summaries/正文（旧稿保留）；--allow-fallback 可显式打开
  （默认关闭，不建议）。
- 失败重试有限：--retries 默认 1（最多尝试 2 次）；连续失败达
  --max-consecutive-failures（默认 3）即中止剩余日期并报告失败清单。
- 断点续跑：失败/中断后重复执行同一命令即可——已成功的 v3 日自动 skipped，
  失败日与未跑日再次尝试。
- 台账：每次真实生成尝试写 news_summary_runs（trigger=backfill、
  prompt_version=news_daily_brief/v3）；news_summaries.trigger 与 meta.trigger
  均记录 backfill。
- 并发提示：请避免与网页“立即生成”/服务端看门狗同时运行（建议夜间）。
- 退出码：0 成功（含全部 skipped）；1 有生成失败或中止；2 参数错误；
  3 模型预检失败（未写任何总结）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date as date_cls, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import news_brief as brief  # noqa: E402
from app.services import news_store as store  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_FROM = "2026-07-03"
DEFAULT_TO = "2026-12-23"
MAX_RANGE_DAYS = 400
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_PREFLIGHT = 3
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SOURCE_LABELS = {"aihot": "AI Hot", "trendradar": "TrendRadar"}


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def parse_range(from_str: str, to_str: str) -> list[str]:
    if not _DATE_RE.match(from_str or "") or not _DATE_RE.match(to_str or ""):
        raise ValueError("--from/--to 需为 YYYY-MM-DD")
    try:
        start = date_cls.fromisoformat(from_str)
        end = date_cls.fromisoformat(to_str)
    except ValueError as exc:
        raise ValueError(f"日期非法：{exc}") from None
    if start > end:
        raise ValueError("--from 不能晚于 --to")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"补生成范围不能超过 {MAX_RANGE_DAYS} 天")
    return [(start + timedelta(days=i)).isoformat()
            for i in range((end - start).days + 1)]


def _digest_problem(source: str, meta: dict | None) -> str | None:
    """某源在指定日期是否可用于双源同日补生成；可用返回 None，否则原因。"""
    label = _SOURCE_LABELS.get(source, source)
    if not meta:
        return f"{label} 无当日 digest"
    parse_status = (meta.get("parse_status") or "")
    if parse_status not in ("ok", "partial"):
        return f"{label} digest 解析状态不可用（parse_status={parse_status or '未知'}）"
    if source == "trendradar" and not brief.trendradar_snapshot_is_same_day(meta):
        return (f"TrendRadar 当日快照抓取于 {meta.get('fetched_at') or '未知'}"
                f"（早于 {brief.TR_SNAPSHOT_READY_TIME.strftime('%H:%M')} 主跑），"
                "不计为当日数据")
    return None


def _existing_brief(existing: dict | None) -> dict | None:
    if not existing:
        return None
    meta = existing.get("meta") if isinstance(existing.get("meta"), dict) else {}
    return {
        "status": existing.get("status"),
        "mode": existing.get("mode"),
        "prompt_version": meta.get("prompt_version"),
        "data_dates": meta.get("data_dates"),
        "trigger": existing.get("trigger"),
        "generated_at": existing.get("generated_at"),
    }


def plan_day(day: str) -> dict:
    """逐日计划（只读）：gap / skip_done / upgrade / generate。"""
    aihot = store.digest_meta("aihot", day)
    tr = store.digest_meta("trendradar", day)
    problems = [p for p in (_digest_problem("aihot", aihot),
                            _digest_problem("trendradar", tr)) if p]
    if problems:
        return {"date": day, "action": "gap", "reasons": problems}
    existing = brief.get_summary(day)
    info = _existing_brief(existing)
    if existing is not None and info is not None:
        meta = existing.get("meta") if isinstance(existing.get("meta"), dict) else {}
        dd = meta.get("data_dates") if isinstance(meta.get("data_dates"), dict) else {}
        same_day = dd.get("aihot") == day and dd.get("trendradar") == day
        if (existing.get("mode") == "llm"
                and existing.get("status") in ("ok", "degraded")
                and info.get("prompt_version") == brief.PROMPT_VERSION
                and same_day):
            return {"date": day, "action": "skip_done", "existing": info}
        return {"date": day, "action": "upgrade", "existing": info}
    return {"date": day, "action": "generate"}


def _enrich_plan(plan: dict) -> dict:
    """dry-run 展示信息：就绪状态与当日候选条数（只读）。"""
    try:
        inputs = brief.load_inputs(plan["date"])
    except Exception:  # noqa: BLE001 - 展示信息失败不影响计划
        return plan
    return {
        **plan,
        "readiness": inputs.get("readiness"),
        "aihot_candidates": len(inputs.get("aihot_items") or []),
        "trendradar_candidates": len(inputs.get("trendradar_items") or []),
    }


def _empty_counts() -> dict:
    return {
        "range_days": 0,
        "candidates": 0,
        "missing_days": 0,
        "generate": 0,
        "upgrade": 0,
        "skip_done": 0,
        "ok": 0,
        "degraded": 0,
        "fallback": 0,
        "failed": 0,
        "skipped": 0,
        "upgraded_done": 0,
    }


def run_backfill(days: list[str], *, apply: bool,
                 allow_fallback: bool = False,
                 retries: int = 1,
                 delay: float = 0.0,
                 max_consecutive_failures: int = 3,
                 run_generate=None,
                 preflight=None) -> dict:
    """批量补生成主流程；返回结构化汇总（含 exit_code）。

    ``run_generate(day) -> dict`` 可注入测试替身；默认调用
    ``brief.generate(day, trigger="backfill", force=True,
    allow_fallback=allow_fallback)``。``preflight() -> dict`` 默认
    ``brief.model_preflight()``。
    """
    check = preflight() if preflight is not None else brief.model_preflight()
    if not isinstance(check, dict):
        check = {"ok": False, "code": "preflight_error",
                 "message": "模型预检返回异常"}
    base = {
        "mode": "apply" if apply else "dry-run",
        "from": days[0] if days else None,
        "to": days[-1] if days else None,
    }
    counts = _empty_counts()
    counts["range_days"] = len(days)
    if not check.get("ok"):
        return {
            **base,
            "status": "preflight_failed",
            "exit_code": EXIT_PREFLIGHT,
            "error": "模型预检未通过，未生成任何总结（未写库/未写正文/未记台账）",
            "preflight": check,
            "counts": counts,
            "gap_days": [],
            "upgrades": [],
            "results": [],
            "failed": [],
            "finished_at": now_iso(),
        }

    plans = [plan_day(day) for day in days]
    gap_days = [{"date": p["date"], "reasons": p["reasons"]}
                for p in plans if p["action"] == "gap"]
    upgrades = [{"date": p["date"], "existing": p["existing"]}
                for p in plans if p["action"] == "upgrade"]

    if not apply:
        results = []
        for p in plans:
            if p["action"] == "gap":
                counts["missing_days"] += 1
                results.append({**p, "status": "gap_skipped"})
                continue
            counts["candidates"] += 1
            counts[p["action"]] += 1
            results.append({**_enrich_plan(p), "status": "planned"})
        return {
            **base,
            "status": "dry-run",
            "exit_code": EXIT_OK,
            "preflight": check,
            "counts": counts,
            "gap_days": gap_days,
            "upgrades": upgrades,
            "results": results,
            "failed": [],
            "finished_at": now_iso(),
        }

    results: list[dict] = []
    failed: list[dict] = []
    skipped: list[dict] = []
    consecutive = 0
    aborted = False
    aborted_at: str | None = None
    not_attempted_days = 0
    for idx, p in enumerate(plans):
        day = p["date"]
        if p["action"] == "gap":
            counts["missing_days"] += 1
            results.append({**p, "status": "gap_skipped"})
            continue
        counts["candidates"] += 1
        if p["action"] == "upgrade":
            counts["upgrade"] += 1
        elif p["action"] == "generate":
            counts["generate"] += 1
        if p["action"] == "skip_done":
            counts["skip_done"] += 1
            counts["skipped"] += 1
            skipped.append({"date": day, "reason": "v3_ok"})
            results.append({**p, "status": "skipped", "reason": "v3_ok",
                            "elapsed_s": 0.0})
            print(json.dumps({"date": day, "action": "skip_done",
                              "status": "skipped", "reason": "v3_ok"},
                             ensure_ascii=False), flush=True)
            continue

        started = time.monotonic()
        outcome: dict = {}
        attempts = 0
        errors: list[str] = []
        max_attempts = max(1, int(retries) + 1)
        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                if run_generate is not None:
                    out = run_generate(day)
                else:
                    out = brief.generate(
                        day, trigger="backfill", force=True,
                        allow_fallback=allow_fallback)
            except Exception as exc:   # noqa: BLE001 - 逐日记录并继续
                out = {"status": "failed",
                       "error": f"{type(exc).__name__}: {exc}"[:500]}
            outcome = out if isinstance(out, dict) else {
                "status": "failed", "error": "generate 返回异常"}
            st = outcome.get("status")
            ok_llm = (st in ("ok", "degraded")
                      and outcome.get("mode", "llm") == "llm")
            if ok_llm or (st == "fallback" and allow_fallback):
                break
            err_bits = [str(st or "failed")]
            if outcome.get("error"):
                err_bits.append(str(outcome.get("error"))[:300])
            elif outcome.get("reason"):
                err_bits.append(str(outcome.get("reason")))
            errors.append(": ".join(err_bits))
            if attempt < max_attempts and delay > 0:
                time.sleep(delay)
        elapsed = round(time.monotonic() - started, 2)
        st = outcome.get("status")
        ok_llm = (st in ("ok", "degraded")
                  and outcome.get("mode", "llm") == "llm")
        if ok_llm:
            counts[st] += 1
            if p["action"] == "upgrade":
                counts["upgraded_done"] += 1
            consecutive = 0
            results.append({
                **p, "status": st, "action_result": (
                    "upgraded" if p["action"] == "upgrade" else "generated"),
                "attempts": attempts, "elapsed_s": elapsed,
                "mode": outcome.get("mode"),
                "readiness": outcome.get("readiness"),
                "data_dates": outcome.get("data_dates"),
                "error": outcome.get("error"),
            })
            print(json.dumps({
                "date": day, "action": p["action"], "status": st,
                "attempts": attempts, "elapsed_s": elapsed,
                "readiness": outcome.get("readiness"),
                "data_dates": outcome.get("data_dates"),
            }, ensure_ascii=False), flush=True)
        elif st == "fallback":
            counts["fallback"] += 1
            consecutive = 0
            results.append({
                **p, "status": "fallback", "attempts": attempts,
                "elapsed_s": elapsed, "error": outcome.get("error"),
            })
            print(json.dumps({
                "date": day, "action": p["action"], "status": "fallback",
                "attempts": attempts, "elapsed_s": elapsed,
            }, ensure_ascii=False), flush=True)
        elif st == "skipped":
            # 生成入口守卫（如 cross_day_not_allowed）返回 skipped：未写总结
            counts["skipped"] += 1
            consecutive = 0
            skipped.append({"date": day,
                            "reason": outcome.get("reason") or "skipped"})
            results.append({
                **p, "status": "skipped",
                "reason": outcome.get("reason"), "attempts": attempts,
                "elapsed_s": elapsed,
                "error": outcome.get("error"),
            })
            print(json.dumps({
                "date": day, "action": p["action"], "status": "skipped",
                "reason": outcome.get("reason"), "attempts": attempts,
            }, ensure_ascii=False), flush=True)
        else:
            counts["failed"] += 1
            consecutive += 1
            err_text = (str(outcome.get("error") or "")
                        or "; ".join(errors))[:400]
            failed.append({"date": day, "attempts": attempts,
                           "error": err_text})
            results.append({
                **p, "status": "failed", "attempts": attempts,
                "elapsed_s": elapsed, "error": err_text,
            })
            print(json.dumps({
                "date": day, "action": p["action"], "status": "failed",
                "attempts": attempts, "elapsed_s": elapsed,
                "error": err_text,
            }, ensure_ascii=False), flush=True)
            if (max_consecutive_failures
                    and consecutive >= max_consecutive_failures):
                aborted = True
                aborted_at = day
                not_attempted_days = len(plans) - idx - 1
                results.append({
                    "date": None, "status": "aborted",
                    "reason": (f"连续 {consecutive} 天生成失败，已中止剩余日期"
                               "（可修复后重复运行同一命令断点续跑）"),
                })
                break
        if delay > 0 and idx < len(plans) - 1:
            time.sleep(delay)

    status = "aborted" if aborted else (
        "failed" if counts["failed"] and not (
            counts["ok"] + counts["degraded"] + counts["fallback"])
        else ("partial" if counts["failed"] or aborted else "succeeded"))
    exit_code = EXIT_OK if status == "succeeded" else EXIT_FAILED
    return {
        **base,
        "status": status,
        "exit_code": exit_code,
        "preflight": check,
        "counts": counts,
        "gap_days": gap_days,
        "upgrades": upgrades,
        "skipped": skipped,
        "failed": failed,
        "aborted": aborted,
        "aborted_at": aborted_at,
        "not_attempted_days": not_attempted_days,
        "results": results,
        "finished_at": now_iso(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="历史每日总结批量补生成（prompt v3；双源同日；可续跑/幂等）")
    parser.add_argument("--from", dest="from_date", default=DEFAULT_FROM,
                        help=f"YYYY-MM-DD（默认 {DEFAULT_FROM}）")
    parser.add_argument("--to", dest="to_date", default=DEFAULT_TO,
                        help=f"YYYY-MM-DD（默认 {DEFAULT_TO}）")
    parser.add_argument("--dry-run", action="store_true",
                        help="只读计划：不写库/文件/台账（仍做模型预检）")
    parser.add_argument("--apply", action="store_true",
                        help="真实生成并写库（幂等/可断点续跑）")
    parser.add_argument("--allow-fallback", action="store_true",
                        help="允许模型失败时写确定性降级稿（默认关闭，不推荐）")
    parser.add_argument("--retries", type=int, default=1,
                        help="单日失败后的重试次数（默认 1，即最多尝试 2 次）")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="重试/每日之间的等待秒数（默认 0）")
    parser.add_argument("--max-consecutive-failures", type=int, default=3,
                        help="连续失败达到该天数即中止（默认 3；0=不中止）")
    args = parser.parse_args(argv)
    if args.apply and args.dry_run:
        print("--dry-run 与 --apply 不能同时使用", file=sys.stderr)
        return EXIT_USAGE
    if args.retries < 0:
        print("--retries 不能为负数", file=sys.stderr)
        return EXIT_USAGE
    try:
        days = parse_range(args.from_date, args.to_date)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE
    apply = bool(args.apply)
    print(json.dumps({
        "mode": "apply" if apply else "dry-run",
        "from": days[0] if days else None,
        "to": days[-1] if days else None,
        "dates": len(days),
        "prompt_version": brief.PROMPT_VERSION,
        "allow_fallback": bool(args.allow_fallback),
        "retries": args.retries,
    }, ensure_ascii=False), flush=True)
    if apply:
        print("提示：历史补生成会调用本地模型并写库；请避免与网页“立即生成”/"
              "服务看门狗并发，建议夜间运行；可用同一命令断点续跑。",
              file=sys.stderr, flush=True)
    try:
        out = run_backfill(
            days, apply=apply, allow_fallback=bool(args.allow_fallback),
            retries=args.retries, delay=args.delay,
            max_consecutive_failures=args.max_consecutive_failures)
    except Exception as exc:   # noqa: BLE001
        print(f"[failed] {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILED
    summary = {
        "mode": out["mode"],
        "status": out["status"],
        "from": out["from"],
        "to": out["to"],
        "counts": out["counts"],
        "preflight": {
            "ok": out["preflight"].get("ok"),
            "code": out["preflight"].get("code"),
            "model": out["preflight"].get("model"),
        } if isinstance(out.get("preflight"), dict) else None,
        "gap_days": out["gap_days"],
        "upgrades": out["upgrades"],
        "failed": out["failed"],
        "aborted": out.get("aborted", False),
        "aborted_at": out.get("aborted_at"),
        "not_attempted_days": out.get("not_attempted_days", 0),
        "error": out.get("error"),
        "finished_at": out["finished_at"],
    }
    if not apply:
        summary["planned"] = [
            {k: r.get(k) for k in (
                "date", "action", "status", "readiness",
                "aihot_candidates", "trendradar_candidates", "existing",
                "reasons") if k in r}
            for r in out["results"]
        ]
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(out.get("exit_code", EXIT_OK))


if __name__ == "__main__":
    raise SystemExit(main())
