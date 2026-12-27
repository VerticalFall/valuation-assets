# -*- coding: utf-8 -*-
"""AI 重点主体重大事件时间线构建（PM 6A；离线计划 + LLM 批抽取 + 严格校验入库）。

用法（在 ValuationOS 目录下）：
    # 0) 查看实体词表（只读；含默认 17 个主体、别名/线索、事件类型枚举）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --list-entities

    # 1) 离线计划（--dry-run：不调用 LLM、不做模型预检、不写事件/台账；
    #    只确保新表存在并输出各实体候选数/批次数/预计调用次数/已存在事件数）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --dry-run --entities openai,anthropic,nvidia
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --dry-run --from 2026-11-01 --to 2026-11-30 --entities anthropic

    # 2) 小样本真实抽取（先模型预检；失败直接退出不写；按 实体+日期窗口 入库）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --apply --from 2026-12-01 --to 2026-12-23 --entities openai,anthropic,nvidia

    # 3) 全量历史构建（默认 2026-04-22 → 本地最新数据日；04-22→07-02 只有 AI Hot 证据）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --apply

    # 4) 重建指定范围（忽略已完成窗口台账，重跑并替换窗口内事件）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --apply --rebuild --entities anthropic --from 2026-11-01 --to 2026-11-30

    # 5) 每日增量（新增一天数据后只构建该日；不改历史）
    backend\\.venv\\Scripts\\python.exe scripts\\news_timeline_build.py --apply --from 2026-12-24 --to 2026-12-24

说明：
- 时间线日期只用日报/快照日期（news_items.date），不伪造精确时刻；每条事件必须
  引用 >=1 条候选 news_items（evidence_item_ids），代码层校验 100% 命中，不引用
  候选之外的 id；url 仅取证据条目原始 http(s) 链接，不透传模型输出。
- 批次按日期切分：同一日期不跨批；每批候选 <= --batch（默认 60）且日期跨度
  <= --max-window 天（默认 90）；单日候选超限时该日单独成批。
- 幂等/续跑：同一 (entity, window_from, window_to) 成功后记 news_timeline_windows
  （候选哈希含 prompt 版本）；重复运行相同命令时命中窗口直接 skipped；候选变化、
  prompt 版本升级或 --rebuild 时重跑，并在同一事务内替换该窗口事件。
- 失败不破坏已有事件：模型/校验/入库失败只记窗口 status=failed，下次运行重试；
  连续失败批次数达到 --max-consecutive-failures（默认 3；0=不中止）即中止。
- 模型预检：--apply 启动时调用与每日总结相同的 model_preflight()；不通过退出码 3，
  不调用模型、不写任何事件/台账。--dry-run 完全离线（不做预检、不调模型）。
- 退出码：0 成功（含全部 skipped）；1 有失败/中止；2 参数错误；3 模型预检失败。
- 自动调度：每天由新闻调度器 `news_timeline_watchdog` 在 09:00–21:00 每 10 分钟 + 启动补跑
  自动构建当日 (D, D) 增量（每日总结 llm ok/degraded 后，只对当日有候选且未建/失败的主体调用）；
  本脚本用于手动补跑/重建（失败主体下一轮看门狗只重试该主体；21:00 截止；勿与自动构建同时跑）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import db  # noqa: E402
from app.services import news_timeline as tl  # noqa: E402

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_PREFLIGHT = 3


def _parse_entities(raw: str | None) -> list[str] | None:
    if raw is None or not str(raw).strip():
        return None
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def _compact_preflight(check) -> dict | None:
    if not isinstance(check, dict):
        return None
    return {
        "ok": check.get("ok"),
        "code": check.get("code"),
        "model": check.get("model"),
        "message": check.get("message"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AI 重点主体重大事件时间线构建（离线计划 / LLM 批抽取 / 严格校验入库）。"
                    "自动调度：每天由新闻调度器 news_timeline_watchdog 在 09:00–21:00 每 10 分钟"
                    " + 启动补跑自动构建当日 (D, D)；本脚本用于手动补跑/重建"
                    "（--apply --from D --to D；--rebuild 可单主体重建；勿与自动构建同时运行）。")
    parser.add_argument("--dry-run", action="store_true",
                        help="离线计划：不调用 LLM、不做预检、不写事件/台账")
    parser.add_argument("--apply", action="store_true",
                        help="真实抽取并写库（先模型预检；可重复运行幂等/续跑）")
    parser.add_argument("--from", dest="from_date", default=tl.DEFAULT_FROM,
                        help=f"YYYY-MM-DD（默认 {tl.DEFAULT_FROM}）")
    parser.add_argument("--to", dest="to_date", default=None,
                        help="YYYY-MM-DD（默认本地最新有数据的日期）")
    parser.add_argument("--entities", default=None,
                        help="逗号分隔实体 key 或展示名/别名（默认全部启用实体）")
    parser.add_argument("--batch", type=int, default=tl.DEFAULT_BATCH_SIZE,
                        help=f"每批候选上限（默认 {tl.DEFAULT_BATCH_SIZE}；同一日期不跨批）")
    parser.add_argument("--max-window", type=int, default=tl.DEFAULT_MAX_WINDOW_DAYS,
                        help=f"每批日期跨度上限天数（默认 {tl.DEFAULT_MAX_WINDOW_DAYS}）")
    parser.add_argument("--rebuild", action="store_true",
                        help="忽略已处理窗口台账，重跑并替换窗口内事件")
    parser.add_argument("--retries", type=int, default=2,
                        help="单批失败后的重试次数（默认 2，即最多尝试 3 次）")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="重试/批次之间的等待秒数（默认 0）")
    parser.add_argument("--max-consecutive-failures", type=int, default=3,
                        help="连续失败批次数达到即中止（默认 3；0=不中止）")
    parser.add_argument("--list-entities", action="store_true",
                        help="只读列出实体词表（含禁用）后退出")
    args = parser.parse_args(argv)

    if args.apply and args.dry_run:
        print("--dry-run 与 --apply 不能同时使用", file=sys.stderr)
        return EXIT_USAGE
    if (args.batch < 1 or args.max_window < 1 or args.retries < 0
            or args.max_consecutive_failures < 0 or args.delay < 0):
        print("--batch/--max-window 需 >=1；--retries/--max-consecutive-failures/"
              "--delay 不能为负", file=sys.stderr)
        return EXIT_USAGE

    try:
        db.init_db()
    except Exception as exc:  # noqa: BLE001
        print(f"[failed] 初始化数据库失败：{type(exc).__name__}: {exc}",
              file=sys.stderr)
        return EXIT_FAILED
    if args.list_entities:
        print(json.dumps(tl.list_entities_payload(include_disabled=True),
                         ensure_ascii=False, indent=2))
        return EXIT_OK

    entity_keys = _parse_entities(args.entities)
    to_date = args.to_date or tl.latest_data_date()
    if not to_date:
        print("本地没有资讯数据（news_items 为空），无法确定 --to 默认值",
              file=sys.stderr)
        return EXIT_USAGE
    try:
        date_from, date_to = tl.parse_range(args.from_date, to_date)
        tl.select_entities(entity_keys)  # 提前校验实体
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE

    apply = bool(args.apply)
    print(json.dumps({
        "mode": "apply" if apply else "dry-run",
        "from": date_from,
        "to": date_to,
        "entities": entity_keys or "all_enabled",
        "batch": args.batch,
        "max_window": args.max_window,
        "rebuild": bool(args.rebuild),
        "prompt_version": tl.PROMPT_VERSION,
    }, ensure_ascii=False), flush=True)
    if apply:
        print("提示：--apply 会调用本地快模型逐批抽取并写入 news_timeline_events；"
              "可重复运行（按窗口幂等跳过/失败重试）；可用 --rebuild 强制重建。",
              file=sys.stderr, flush=True)
    try:
        out = tl.run_timeline(
            date_from, date_to, entity_keys,
            apply=apply, rebuild=bool(args.rebuild),
            batch_size=args.batch, max_window_days=args.max_window,
            retries=args.retries, delay=args.delay,
            max_consecutive_failures=args.max_consecutive_failures,
            progress=(lambda ev: print(json.dumps(ev, ensure_ascii=False),
                                       flush=True)) if apply else None,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[failed] {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_FAILED

    if not apply:
        print(json.dumps(tl.format_plan(out, rebuild=bool(args.rebuild)),
                         ensure_ascii=False, indent=2))
    else:
        summary = {
            k: out.get(k) for k in (
                "mode", "status", "from", "to", "prompt_version", "rebuild",
                "counts", "entities", "failed", "aborted", "aborted_at",
                "error", "finished_at")
        }
        summary["preflight"] = _compact_preflight(out.get("preflight"))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(out.get("exit_code", EXIT_OK))


if __name__ == "__main__":
    raise SystemExit(main())
