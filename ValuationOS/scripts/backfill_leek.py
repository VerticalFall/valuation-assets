# -*- coding: utf-8 -*-
"""韭菜指数历史回补（降级重建）。

默认回补 2026 年的关键日期；所有日期会归一到 ≤ 该日的最近交易日。
用法（在 ValuationOS 目录下）：
    backend\\.venv\\Scripts\\python.exe scripts\\backfill_leek.py
    backend\\.venv\\Scripts\\python.exe scripts\\backfill_leek.py --dry-run
    backend\\.venv\\Scripts\\python.exe scripts\\backfill_leek.py --dates 2026-10-08,2026-06-30
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.leek import calendar as trade_cal  # noqa: E402
from app.services.leek import fetch, pipeline  # noqa: E402

DEFAULT_DATES = [
    "2026-01-31",  # 用户说的 1 月底（周六 → 回溯到 01-30）
    "2026-05-14",
    "2026-06-22",
    "2026-06-29",
    "2026-06-30",
    "2026-10-08",
]


def normalize(raw: str, seen: set[str]) -> str | None:
    try:
        day = trade_cal.last_trading_day(raw).isoformat()
    except Exception as err:  # noqa: BLE001
        print(f"[skip] {raw}: {err}")
        return None
    if day in seen:
        print(f"[skip] {raw} → {day}（重复）")
        return None
    seen.add(day)
    return day


def main() -> int:
    parser = argparse.ArgumentParser(description="韭菜指数历史回补")
    parser.add_argument("--dates", help="逗号分隔的日期，默认内置 2026 年关键日期")
    parser.add_argument("--dry-run", action="store_true", help="只采集+打分，不渲染、不写库（仍会写缓存）")
    args = parser.parse_args()

    raw_dates = [d.strip() for d in args.dates.split(",")] if args.dates else DEFAULT_DATES
    seen: set[str] = set()
    dates = [d for d in (normalize(raw, seen) for raw in raw_dates) if d]
    print(f"目标日期：{', '.join(dates)}")

    failures = 0
    for day in dates:
        print(f"\n===== {day} =====", flush=True)
        try:
            if args.dry_run:
                bundle = fetch.collect_backfill(day)
                scores, degraded = pipeline.compute_scores(bundle)
                print(json.dumps({
                    "mode": bundle["meta"]["mode"],
                    "scores": {k: {"score": s.score, "label": s.label, "degraded": s.degraded}
                               for k, s in scores.items()},
                    "degraded": degraded + [d.get("reason", "") for d in bundle["meta"].get("degraded", [])],
                }, ensure_ascii=False, indent=2))
            else:
                summary = pipeline.run_leek(day, backfill=True,
                                            progress=lambda stage, msg: print(f"  [{stage}] {msg}", flush=True))
                print(json.dumps({
                    "status": summary["status"],
                    "scores": summary["scores"],
                    "archive": summary["archive_dir"],
                    "degraded": summary["degraded"],
                }, ensure_ascii=False, indent=2))
        except Exception as err:  # noqa: BLE001
            failures += 1
            print(f"[failed] {day}: {type(err).__name__}: {err}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
