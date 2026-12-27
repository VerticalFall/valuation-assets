# -*- coding: utf-8 -*-
"""共享估值内核的薄命令行入口（仅标准库，离线，无网络，不读环境变量）。

用法（在 ValuationOS 目录下）：
    backend\\.venv\\Scripts\\python.exe scripts\\valuation_calc.py check
    backend\\.venv\\Scripts\\python.exe scripts\\valuation_calc.py demo [--json]
    backend\\.venv\\Scripts\\python.exe scripts\\valuation_calc.py calc input.json [--json]
    backend\\.venv\\Scripts\\python.exe scripts\\valuation_calc.py calc - [--json]

子命令只有离线计算：check 为黄金自检，demo 为示例，calc 读对象或数组（- 为标准输入）。
输入 JSON 按 UTF-8（可带 BOM）读取，标准输出/错误按 UTF-8 写入。
不包含在线问答子命令，也不调用任何模型接口；非法输入以非零状态退出并打印原因。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services import valuation_core as core  # noqa: E402


def _reject_constant(token: str):
    raise ValueError(f"不支持非有限数值 {token}")


def _load(text: str):
    return json.loads(text, object_pairs_hook=core.unique, parse_constant=_reject_constant)


def _read(file: str) -> str:
    if file == "-":
        return sys.stdin.buffer.read().decode("utf-8-sig")
    return Path(file).read_text(encoding="utf-8-sig")


def _run(data, as_json: bool) -> str:
    if not isinstance(data, list):
        data = [data]
    if not data:
        raise ValueError("缺少估值输入")
    rows = [core.calc(item) for item in data]
    if as_json:
        return json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=False)
    return "\n\n".join(core.render(row) for row in rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="离线黄金自检")
    demo = sub.add_parser("demo", help="示例模型")
    demo.add_argument("--json", action="store_true", help="输出 JSON 数组")
    calc = sub.add_parser("calc", help="按 JSON 计算（对象或数组，- 为标准输入）")
    calc.add_argument("file", help="JSON 文件路径，或 - 表示标准输入")
    calc.add_argument("--json", action="store_true", help="输出 JSON 数组")
    args = parser.parse_args(argv)
    if args.command == "check":
        print(core.golden_check())
        return 0
    if args.command == "demo":
        print(_run(core.sample(), bool(args.json)))
        return 0
    data = _load(_read(args.file))
    print(_run(data, bool(args.json)))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, ArithmeticError, TypeError) as exc:
        sys.exit("未完成，请检查输入、数据或文件。" + str(exc))
