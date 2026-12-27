# -*- coding: utf-8 -*-
"""拉取 11 只沪市 ETF 的日频成交额与涨跌幅。

供"成交额反推净申购"模型训练使用。

数据源双通道：
- 主通道：东财 push2his kline（直接给成交额 amt，精确）
- 降级通道：新浪 getKLineData（只给成交量 volume）→ 用 volume × (H+L+C)/3 估算成交额。
  实测与真实成交额偏差 <0.5%（如 512100 于 11/06：估算 2.6527 vs 真实 VWAP 2.6528），
  对回归模型无实质影响。估算值标记 est=True。

重要：增量合并写入，绝不全量覆盖。
"""
import json
import os
import time
import urllib.request
from datetime import datetime

HDR = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
SINA_HDR = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
CODES = ["510300", "510310", "510330", "510050", "510500", "512100",
         "588000", "588080", "510180", "512500", "560010"]
BEG, END = "20260701", datetime.now().strftime("%Y%m%d")
CACHE = "turnover.json"


def get(url, headers, timeout=25):
    req = urllib.request.Request(url, headers=headers)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def from_eastmoney(c):
    """主通道：东财直接返回成交额（元）"""
    u = (f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.{c}"
         f"&fields1=f1,f2&fields2=f51,f53,f56,f57&klt=101&fqt=0&beg={BEG}&end={END}")
    d = get(u, HDR)["data"]
    rows = {}
    for line in d["klines"]:
        p = line.split(",")
        rows[p[0]] = {"close": float(p[1]),
                      "vol": float(p[2]),          # 手
                      "amt": float(p[3])}          # 元
    return rows


def from_sina(c):
    """降级通道：新浪只给成交量，用 (H+L+C)/3 作均价估算成交额"""
    u = (f"https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
         f"?symbol=sh{c}&scale=240&ma=no&datalen=140")
    arr = get(u, SINA_HDR)
    rows = {}
    for x in arr:
        day = x["day"]
        if day < "2026-07-01":
            continue
        close, high, low = float(x["close"]), float(x["high"]), float(x["low"])
        vol_shares = float(x["volume"])          # 股
        vwap = (high + low + close) / 3
        rows[day] = {"close": close,
                     "vol": vol_shares / 100,    # 折算成手，与主通道一致
                     "amt": vol_shares * vwap,
                     "est": True}
    return rows


# ---- 以已有缓存为基底，保证增量 ----
base = {}
if os.path.exists(CACHE):
    try:
        base = json.load(open(CACHE, encoding="utf-8"))
    except Exception as e:
        print("读取旧缓存失败（将重建）:", e)

out = {c: dict(base.get(c) or {}) for c in CODES}

ok, est_codes, fail = [], [], []
for c in CODES:
    rows = None
    for attempt in range(3):
        try:
            rows = from_eastmoney(c)
            break
        except Exception:
            time.sleep(0.6 * (attempt + 1))

    if not rows:
        try:
            rows = from_sina(c)
            est_codes.append(c)
        except Exception as e:
            print(f"  {c} 双通道均失败，保留旧数据（{len(out[c])} 天）: {e}")

    if rows:
        out[c].update(rows)
        ok.append(c)
    else:
        fail.append(c)
    time.sleep(0.2)

json.dump(out, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)

# ---- 汇总打印 ----
last = max((max(v) for v in out.values() if v), default="-")
tot = sum(out[c].get(last, {}).get("amt", 0) for c in CODES) / 1e8
cnt = {c: len(out[c]) for c in CODES}
bad = [c for c, n in cnt.items() if n < 80]
print(f"完成 {len(ok)}/{len(CODES)} 只 · 最新 {last} · 当日合计成交额 {tot:,.0f} 亿")
if est_codes:
    print(f"  成交额为估算值（新浪成交量×均价）: {est_codes}")
if fail:
    print(f"  警告：以下 ETF 本次未取到，沿用旧数据: {fail}")
if bad:
    print(f"  警告：以下 ETF 数据不足 80 天，模型可能失真: {bad}")
