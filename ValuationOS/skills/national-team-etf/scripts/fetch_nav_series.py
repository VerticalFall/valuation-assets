# -*- coding: utf-8 -*-
"""拉沪市 11 只核心 ETF 的日频单位净值序列（与实时 f116/f84 同源，避免价格/净值混用）

要点（吃过教训）：
1. endDate 绝不能硬编码，否则永远拉不到最新一天的净值。
2. 增量合并写入，单只失败不会丢历史。
3. 东财 lsjz 接口每页强制 20 条，需翻页；某页失败要重试。
"""
import json
import os
import time
import urllib.request
from datetime import datetime

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36",
      "Referer": "https://fundf10.eastmoney.com/"}
CACHE = "nav_series.json"

rows = json.load(open("etf_rows.json", encoding="utf-8"))
codes = [r["code"] for r in rows if not r["code"].startswith("159")]
END = datetime.now().strftime("%Y-%m-%d")
START = "2026-06-25"
print("沪市标的", len(codes), "净值区间", START, "→", END)

base = {}
if os.path.exists(CACHE):
    try:
        base = json.load(open(CACHE, encoding="utf-8"))
    except Exception as e:
        print("读取旧缓存失败（将重建）:", e)
out = {c: dict(base.get(c) or {}) for c in codes}


def fetch_all(code):
    ser = {}
    for pi in range(1, 10):
        u = ("https://api.fund.eastmoney.com/f10/lsjz?fundCode=%s&pageIndex=%d&pageSize=20"
             "&startDate=%s&endDate=%s" % (code, pi, START, END))
        lst = None
        for attempt in range(3):
            try:
                r = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25)
                d = json.loads(r.read().decode("utf-8", "ignore"))
                lst = (d.get("Data") or {}).get("LSJZList") or []
                break
            except Exception as e:
                if attempt == 2:
                    print("  retry失败", code, pi, type(e).__name__)
                else:
                    time.sleep(2 * (attempt + 1))
        if lst is None:
            break
        for x in lst:
            if x.get("DWJZ"):
                ser[x["FSRQ"]] = float(x["DWJZ"])
        if len(lst) < 20:
            break
        time.sleep(0.35)
    return ser


fail = []
for c in codes:
    ser = fetch_all(c)
    if ser:
        out[c].update(ser)          # 合并，不覆盖其他日期
    else:
        fail.append(c)
    ds = sorted(out[c])
    print(f"{c} {len(out[c])} 天  {ds[0] if ds else '-'} → {ds[-1] if ds else '-'}")
    time.sleep(0.6)

json.dump(out, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
print("完成", {c: len(v) for c, v in out.items()})
if fail:
    print("  警告：以下 ETF 本次未取到新净值，沿用旧数据:", fail)
# 最新净值日一致性检查
lasts = {c: (max(v) if v else None) for c, v in out.items()}
diff = {c: d for c, d in lasts.items() if d != END}
if diff and len(diff) == len(codes):
    print(f"  提示：净值尚未更新至 {END}，最新为 {max(x for x in lasts.values() if x)}")
elif diff:
    print("  警告：净值日期不齐:", diff)
