"""只读复核工坊报告，输出 Markdown 或 JSON 至 stdout，不启动服务、不写个人台账。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services import reports_index as index


def render(item, md):
    audit = item["audit"]
    review = audit["independent_review"]
    internal = {"passed": "通过", "review": "待核实", "blocked": "暂缓"}[audit["status"]]
    lines = [f"# {item['name']} · 独立投研复核记录", "",
             f"报告日 {item['report_date']}　代码 {item['code']}　复核规则 {review['version']}",
             "", f"[研报原文]({md.as_posix()}) · [输入底稿]({(md.parent / 'research.json').as_posix()})",
             "", f"内部一致性检查**{internal}**。独立复核发现如下。", "",
             f"**{review['summary']}** 原稿评级为“{item['rating'] or '未给出'}”，仅供追溯。", ""]
    for issue in audit["issues"]:
        lines.append("- " + issue["message"])
    for i, issue in enumerate(review["findings"], 1):
        level = {"hold": "重要分歧", "review": "待核对", "info": "对照信息"}[issue["level"]]
        loc = f" · 原文第 {issue['line']} 行" if issue.get("line") else ""
        lines += ["", f"## {i}. {issue['title']}", "", f"**{level}**{loc}", "",
                  issue["evidence"], "", issue["impact"], "", "**建议处理**　" + issue["action"]]
        if issue.get("sources"):
            lines += ["", " · ".join(f"[{s['label']}]({s['url']})" for s in issue["sources"])]
    if review["metrics"]:
        lines += ["", "## 关键试算", "", "|项目|结果|条件与口径|", "|---|---|---|"]
        for metric in review["metrics"]:
            lines.append("|{label}|{value}|{note}|".format(**metric))
    lines += ["", "## 覆盖范围", ""]
    for scope in review["coverage"]:
        status = {"checked": "已查", "partial": "部分已查", "missing": "未覆盖"}[scope["status"]]
        lines.append(f"- **{scope['label']}（{status}）**　{scope['note']}")
    lines += ["", "本记录使用归档数据及复核方的本地披露摘录。程序没有自行联网，不代表全部披露均已核对。"
              "原始材料、人工结论与程序复核结果各自保留。未对个股给出新评级。"]
    return "\n".join(lines)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path, help="工坊研报的 .md 文件或其目录")
    cli.add_argument("--json", action="store_true", help="以 JSON 输出独立结果")
    args = cli.parse_args()
    target = args.file.resolve()
    folder = target if target.is_dir() else target.parent
    m = index.DIR_RE.match(folder.name)
    if not m or not folder.is_dir():
        cli.error("需要工坊目录，名称格式如 000333-2026-12-26")
    md = index._pick_md([p for p in folder.iterdir() if p.is_file()])
    if not md or (target != folder and target != md):
        cli.error("文件不是当前目录的主研报")
    item = index.scan_dir(folder, folder.parent.name, m["code"], m["date"], "workshop")
    if not item or not item["audit"].get("independent_review"):
        cli.error("缺少可用正文或 research.json，无法执行独立复核")
    if args.json:
        print(json.dumps(item["audit"]["independent_review"], indent=2, ensure_ascii=False, allow_nan=False))
    else:
        print(render(item, md))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
