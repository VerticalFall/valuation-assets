# -*- coding: utf-8 -*-
"""
抓取 16 只核心 ETF 收盘价历史。
用途：给页面提供「上一次快照」的价格基准，从而把持仓市值变化拆成
      「净值涨跌贡献」与「份额申赎贡献」两块。

双通道（2026-12 加固）：
- 主通道：东财 push2his kline（fqt=0 不复权）
- 兜底通道：新浪日线 getKLineData（scale=240），东财限流时补价格
- 所有写入都「以旧缓存为基底 + 只补缺失日期」；两通道都失败时保留旧值，
  并明确打印哪些代码的价格陈旧（落后于最新日期）。
"""
import json
import time
import urllib.request
from datetime import datetime, timedelta

HDR_EM = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
HDR_SINA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
CODES = [("1", "510300"), ("1", "510310"), ("1", "510330"), ("1", "510050"),
         ("1", "510180"), ("1", "510500"), ("1", "512500"), ("1", "512100"),
         ("1", "560010"), ("1", "588000"), ("1", "588080"),
         ("0", "159919"), ("0", "159845"), ("0", "159629"), ("0", "159915"),
         ("0", "159977")]
KEEP = 120        # 保留最近 120 个交易日，足够覆盖 60 天补缺窗口
SINA_URL = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
            "?symbol={sym}&scale=240&ma=no&datalen={n}")


def fetch_em(mkt, code):
    """主通道：东财日线，95 个自然日窗口，只取收盘价。"""
    end = datetime.now().strftime("%Y%m%d")
    beg = (datetime.now() - timedelta(days=95)).strftime("%Y%m%d")
    u = (f"https://push2his.eastmoney.com/api/qt/stock/kline/get"
         f"?secid={mkt}.{code}&fields1=f1,f2&fields2=f51,f53&klt=101&fqt=0"
         f"&beg={beg}&end={end}")
    req = urllib.request.Request(u, headers=HDR_EM)
    d = json.loads(urllib.request.urlopen(req, timeout=25).read())["data"]
    out = {}
    for line in d["klines"]:
        p = line.split(",")
        out[p[0][:10]] = float(p[1])
    return dict(sorted(out.items())[-KEEP:])


def fetch_sina(code):
    """兜底通道：新浪历史日线（按代码前缀 sh/sz 区分市场）。"""
    sym = ("sz" if code.startswith("159") else "sh") + code
    u = SINA_URL.format(sym=sym, n=KEEP)
    req = urllib.request.Request(u, headers=HDR_SINA)
    arr = json.loads(urllib.request.urlopen(req, timeout=25).read())
    out = {}
    for x in arr or []:
        day = str(x.get("day") or "")[:10]
        try:
            close = float(x.get("close"))
        except (TypeError, ValueError):
            continue
        if day and close > 0:
            out[day] = close
    if not out:
        raise ValueError("新浪返回空数据")
    return dict(sorted(out.items())[-KEEP:])


def main():
    try:
        old = json.load(open("px_hist.json", encoding="utf-8"))
    except Exception:
        old = {}

    res, sources = {}, {}
    ok_em = ok_sina = 0
    for mkt, code in CODES:
        fetched, src = None, None
        try:
            fetched, src = fetch_em(mkt, code), "em"
            ok_em += 1
        except Exception:
            try:
                fetched, src = fetch_sina(code), "sina"
                ok_sina += 1
            except Exception as e:
                print(f"  {code} 双通道均失败，保留旧值：{e}")
        merged = dict(old.get(code) or {})
        if fetched:
            for d, v in fetched.items():
                if d not in merged:          # 只补缺失日期，不覆盖已有历史
                    merged[d] = v
        res[code] = dict(sorted(merged.items())[-KEEP:])
        sources[code] = src or "keep"
        time.sleep(0.15)

    json.dump(res, open("px_hist.json", "w", encoding="utf-8"), ensure_ascii=False)

    latest_all = max((max(v) for v in res.values() if v), default=None)
    stale_codes = [c for c, v in res.items() if v and latest_all and max(v) < latest_all]
    no_data = [c for c, v in res.items() if not v]
    meta = {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "sources": sources,
        "latest": latest_all,
        "stale_codes": stale_codes,
        "no_data": no_data,
    }
    json.dump(meta, open("px_meta.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    msg = (f"完成 收盘价序列 {ok_em + ok_sina}/{len(CODES)} 只新取"
           f"（东财 {ok_em} · 新浪兜底 {ok_sina}）")
    keep_n = sum(1 for s in sources.values() if s == "keep")
    if keep_n:
        msg += f" · {keep_n} 只沿用缓存"
    msg += f" · 最新 {latest_all or '无'}"
    print(msg)
    if no_data:
        print(f"  警告：以下代码无任何价格数据：{no_data}")
    if stale_codes:
        detail = "、".join(f"{c}({max(res[c])})" for c in stale_codes)
        print(f"  警告：以下代码价格陈旧（落后 {latest_all}）：{detail}")


if __name__ == "__main__":
    main()
