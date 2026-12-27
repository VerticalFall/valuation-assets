# -*- coding: utf-8 -*-
"""一键刷新：拉最新数据 → 官方日频校准 → 重建 payload → 输出可发布的 site/index.html

用法：python refresh.py

设计原则（吃过教训）：
1. 任何一个数据源都不允许让整个流程失败。东财会突发全局限流（RemoteDisconnected），
   所以每一步都要有兜底，宁可少更新一项，也不能停摆在半路。
2. 「官方日频」优先于「东财实时字段」。东财 f84 份额实测滞后 T-1，
   而上交所/深交所的日频份额才是披露口径的权威来源。
3. 所有缓存文件增量合并写入，绝不因为一次取数失败就全量覆盖（血案：成交额缓存被清空 7 只）。

步骤：
  [1/8] 东财实时快照（份额参考 + 实时价兜底）
  [2/8] 沪市 11 只日频份额（上交所，增量）
  [3/8] 深市 5 只日频份额（深交所，最新一期）
  [4/8] 沪深300 收盘
  [5/8] 沪市 11 只日频净值
  [6/8] 11 只日频成交额（供反推模型）
  [7/8] 16 只收盘价序列（供持仓变化拆解）
  [8/8] 官方份额校准快照 + 重建页面
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta

# 代码与数据分离：代码在 scripts/，所有缓存与产物默认在 scripts/data/
# 后端运行时通过 NT_DATA_DIR 指向 backend/data/national_team/，刷新只写运行时目录，
# 不回写 skill 目录里的种子数据。
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.environ.get("NT_DATA_DIR") or os.path.join(SCRIPT_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
os.chdir(DATA_DIR)          # 之后所有相对路径（json、template.html、site/）都指向 DATA_DIR

BACKFILL_MAX_DAYS = 60      # 补缺窗口上限（自然日）：配合本地交易日历，不再受 EM 单点限制


def script(name):
    """子脚本的绝对路径——cwd 已在 data/，不能用相对路径调脚本"""
    return os.path.join(SCRIPT_DIR, name)


if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import szse_util  # noqa: E402  深市份额“完整日”判定（纯函数）

HDR_Q = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
HDR_S = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.sse.com.cn/"}
TODAY = datetime.now().strftime("%Y%m%d")
TARGETS = ["510300", "510310", "510330", "510050", "510500", "512100",
           "588000", "588080", "510180", "512500", "560010"]


def get(url, hdr, timeout=25):
    req = urllib.request.Request(url, headers=hdr)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def get_retry(url, hdr, timeout=25, times=3):
    """带退避重试的取数，东财限流时自动重试"""
    last = None
    for i in range(times):
        try:
            return get(url, hdr, timeout)
        except Exception as e:
            last = e
            if i < times - 1:
                time.sleep(0.8 * (i + 1))
    raise last


def secid(code):
    return ("0." if code.startswith("159") else "1.") + code


# ---------------------------------------------------------------- 交易日历
def _calendar_candidates():
    """本地交易日历候选路径：优先 env，其次运行时目录上级的 cache/，最后项目 backend/data/cache。"""
    env = os.environ.get("NT_TRADE_CAL")
    if env:
        yield env
    yield os.path.join(os.path.dirname(DATA_DIR), "cache", "trade_calendar.json")
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
    yield os.path.join(project_root, "backend", "data", "cache", "trade_calendar.json")


def load_trade_dates():
    """读取本地交易日历（不触网）；返回 ISO 日期集合，失败返回 None。"""
    for cand in _calendar_candidates():
        try:
            raw = json.load(open(cand, encoding="utf-8"))
            dates = raw.get("dates") or []
            if dates:
                return {str(d)[:10] for d in dates}
        except Exception:
            continue
    return None


def probe_dates(start_iso, end_iso):
    """start~end（含端点）之间的交易日：本地日历 → EM kline（仅备用）→ 工作日兜底。

    EM 只是候选之一，失败时按本地日历/工作日列表逐日探测，不再退化成“近 8 天”。
    """
    cal = load_trade_dates()
    if cal is not None:
        out = sorted(d for d in cal if start_iso <= d <= end_iso)
        if out:
            return out, "local-calendar"
    try:
        u = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.510300"
             "&fields1=f1,f2&fields2=f51,f53&klt=101&fqt=0"
             f"&beg={start_iso.replace('-', '')}&end={end_iso.replace('-', '')}")
        dates = sorted(line.split(",")[0] for line in get_retry(u, HDR_Q)["data"]["klines"])
        if dates:
            return dates, "em-kline"
    except Exception:
        pass
    d0 = datetime.strptime(start_iso, "%Y-%m-%d").date()
    d1 = datetime.strptime(end_iso, "%Y-%m-%d").date()
    out, d = [], d0
    while d <= d1:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out, "weekday-fallback"


# ---------------------------------------------------------------- 1 快照
def step1_snapshot():
    """16 只 ETF 实时快照。东财 f84 份额滞后 T-1，仅作兜底，最终以官方日频为准。"""
    rows = json.load(open("etf_rows.json", encoding="utf-8"))
    done = 0
    for r in rows:
        try:
            d = get_retry(f"https://push2.eastmoney.com/api/qt/stock/get"
                          f"?secid={secid(r['code'])}&fields=f84,f116",
                          HDR_Q, times=2)["data"]
            if not d.get("f84") or not d.get("f116"):
                continue
            r["shnow"] = round(d["f84"] / 1e8, 6)
            r["pxnow"] = round(d["f116"] / d["f84"], 6)
            r["mvnow"] = round(d["f116"] / 1e8, 6)
            r["shSource"] = "f84"   # 仅兜底；第 8 步若官方日频存在会被覆盖回 sse/szse
            done += 1
        except Exception:
            pass
        time.sleep(0.05)
    json.dump(rows, open("etf_rows.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"[1/8] 东财实时快照 {done}/{len(rows)} 只"
          + ("" if done >= len(rows) * 0.7 else "（限流，改用官方日频兜底）"))


# ---------------------------------------------------------------- 2 沪市份额
def step2_daily():
    """沪市 11 只 ETF 日频总份额，只补缺失日期（幂等）。

    日期范围 = max(sse_daily 最新日期, 今天-60 自然日) → 今天；
    交易日来自本地 trade_calendar.json（EM kline 只作备用，失败也不缩回近 8 天）。
    """
    ser = json.load(open("sse_daily.json", encoding="utf-8"))
    have = set(ser["510300"].keys())
    today = datetime.now().date()
    window_start = (today - timedelta(days=BACKFILL_MAX_DAYS)).isoformat()
    latest_have = max(have) if have else None
    start = window_start
    if latest_have and latest_have > start:
        start = latest_have
    dates, cal_src = probe_dates(start, today.isoformat())
    miss = [d for d in dates if d not in have]
    if not miss:
        print(f"[2/8] 沪市份额已是 {len(have)} 个交易日，无需补（日历源 {cal_src}）")
        return

    note = ""
    if latest_have and latest_have < window_start:
        note = f"（种子最新 {latest_have} 早于 60 天窗口，仅补 {start} 起）"
    print(f"[2/8] 沪市需补 {len(miss)} 天：{miss[0]} → {miss[-1]}"
          f"（日历源 {cal_src}）{note}")
    got = 0
    for dt in miss:
        url = ("https://query.sse.com.cn/commonQuery.do"
               "?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"
               f"&pageHelp.pageSize=1200&STAT_DATE={dt}")
        try:
            d = get_retry(url, HDR_S)
            hit = 0
            for x in d["result"]:
                if x["SEC_CODE"] in ser:
                    ser[x["SEC_CODE"]][dt] = round(float(x["TOT_VOL"]) / 10000.0, 6)
                    hit += 1
            if hit:
                got += 1
            else:
                print("   ", dt, "无数据（可能尚未披露）")
        except Exception as e:
            print("   ", dt, "ERR", e)
        time.sleep(0.15)
    json.dump(ser, open("sse_daily.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"      补齐 {got}/{len(miss)} 天，累计 {len(ser['510300'])} 天")


# ---------------------------------------------------------------- 3 深市份额
def step_szse():
    """深市 5 只 ETF 日频份额（深交所官方报表，按日更新）"""
    r = subprocess.run([sys.executable, script("fetch_szse_share.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    lines = (r.stdout or "").splitlines()
    tail = [l for l in lines if l.startswith("完成")]
    if tail:
        print(f"[3/8] 深市份额 {tail[0]}")
    else:
        print(f"[3/8] 深市份额 失败（退出码 {r.returncode}，沿用已有缓存）")
    for m in [l for l in lines if "szse_missing" in l or "页数" in l or "警告" in l]:
        print("      " + m.strip())
    if not tail and (r.stderr or "").strip():
        print("      ", r.stderr.strip().splitlines()[-1])


# ---------------------------------------------------------------- 4 指数
def step3_index():
    """沪深300 收盘，补齐缺失日期"""
    hs = dict((d, c) for d, c in json.load(open("hs300.json", encoding="utf-8")))
    n0 = len(hs)
    try:
        u = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=1.000300"
             f"&fields1=f1,f2&fields2=f51,f53&klt=101&fqt=0&beg=20260701&end={TODAY}")
        for l in get_retry(u, HDR_Q)["data"]["klines"]:
            p = l.split(",")
            hs[p[0]] = float(p[1])
        json.dump(sorted(hs.items()), open("hs300.json", "w", encoding="utf-8"),
                  ensure_ascii=False)
        print(f"[4/8] 沪深300 {n0} → {len(hs)} 天")
    except Exception as e:
        print(f"[4/8] 沪深300 取数失败，沿用已有 {n0} 天：{type(e).__name__}")


# ---------------------------------------------------------------- 5 净值
def step4_nav():
    """沪市 11 只日频单位净值，供日环比/月环比与申赎金额计算"""
    r = subprocess.run([sys.executable, script("fetch_nav_series.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    tail = [l for l in (r.stdout or "").splitlines() if l.startswith("完成")]
    print(f"[5/8] 净值序列 {tail[0] if tail else '完成'}")


# ---------------------------------------------------------------- 6 成交额
def step5_turnover():
    """11 只日频成交额，供「成交额反推净申购」模型训练"""
    r = subprocess.run([sys.executable, script("fetch_turnover.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    tail = [l for l in (r.stdout or "").splitlines() if l.startswith("完成")]
    print(f"[6/8] 成交额 {tail[0] if tail else '完成'}")
    warn = [l for l in (r.stdout or "").splitlines() if "警告" in l]
    for w in warn:
        print("      " + w.strip())


# ---------------------------------------------------------------- 7 收盘价
def step6_px_hist():
    """16 只收盘价序列 → 提供「上一次快照」价格基准，用于持仓变化拆解"""
    r = subprocess.run([sys.executable, script("fetch_px_hist.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    lines = (r.stdout or "").splitlines()
    tail = [l for l in lines if l.startswith("完成")]
    print(f"[7/8] 收盘价序列 {tail[0] if tail else '完成'}")
    for m in [l for l in lines if "陈旧" in l or "警告" in l]:
        print("      " + m.strip())


# ---------------------------------------------------------------- 8 校准 + 构建
def step8_calibrate_and_build():
    """用官方日频份额校准快照，再重建页面（完全不依赖东财实时接口）"""
    rows = json.load(open("etf_rows.json", encoding="utf-8"))
    ser = json.load(open("sse_daily.json", encoding="utf-8"))
    try:
        sz = json.load(open("szse_share.json", encoding="utf-8"))
    except Exception:
        sz = {}
    try:
        szse_meta = json.load(open("szse_meta.json", encoding="utf-8"))
    except Exception:
        szse_meta = {}
    try:
        px = json.load(open("px_hist.json", encoding="utf-8"))
    except Exception:
        px = {}

    sse_last = max(ser["510300"].keys()) if ser else None
    # 只认 5 只目标全命中的完整日；页未取全/目标缺失的当日 key 不得参与官方校准
    szse_last = szse_util.latest_complete_date(sz, szse_meta)
    px_last = None
    for v in px.values():
        if v:
            k = max(v.keys())
            px_last = k if not px_last else max(px_last, k)

    sse_n = szse_n = px_n = 0
    for r in rows:
        c = r["code"]
        if c in ser and sse_last and sse_last in ser[c]:
            r["shnow"] = round(ser[c][sse_last], 6)
            r["shDay"] = sse_last
            r["shSource"] = "sse"      # 官方日频优先，红线1：绝不被 f84 覆盖
            sse_n += 1
        elif szse_last and c in sz.get(szse_last, {}):
            r["shnow"] = round(sz[szse_last][c], 6)
            r["shDay"] = szse_last
            r["shSource"] = "szse"
            szse_n += 1
        elif r.get("shSource") not in ("f84",):
            r["shSource"] = r.get("shSource") or "keep"
        if px_last and c in px and px_last in px[c]:
            r["pxnow"] = round(px[c][px_last], 6)
            r["pxDay"] = px_last
            px_n += 1
        if r.get("shnow") is not None and r.get("pxnow") is not None:
            r["mvnow"] = round(r["shnow"] * r["pxnow"], 6)

    json.dump(rows, open("etf_rows.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(f"[8/8] 官方校准 沪份额 {sse_n} 只（{sse_last}）· "
          f"深份额 {szse_n} 只（{szse_last}）· 收盘价 {px_n} 只（{px_last}）")

    r = subprocess.run([sys.executable, script("build_payload.py")], capture_output=True,
                       text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        tail = "\n".join((r.stderr or "").strip().splitlines()[-8:])
        print("      build_payload.py 失败：\n" + tail)
        raise SystemExit(f"build_payload.py 退出码 {r.returncode}")
    for line in (r.stdout or "").splitlines():
        print("      " + line)
    p = json.load(open("payload.json", encoding="utf-8"))
    p["asof"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    json.dump(p, open("payload.json", "w", encoding="utf-8"), ensure_ascii=False)

    tpl = open("template.html", encoding="utf-8").read()
    out = tpl.replace("__PAYLOAD__",
                      json.dumps(p, ensure_ascii=False, separators=(",", ":")))
    os.makedirs("site", exist_ok=True)
    open("site/index.html", "w", encoding="utf-8").write(out)
    open("国家队ETF持仓追踪.html", "w", encoding="utf-8").write(out)

    print(f"      已生成 site/index.html（{len(out.encode('utf-8'))//1024} KB，自包含单文件）")
    print(f"      份额末日 {p['daily']['dates'][-1]} · 累计净申购 {p['daily']['cum'][-1]:,.0f} 亿")
    tot = sum(e["mv"] for e in p["etfs"])
    sh = sum(e["shnow"] for e in p["etfs"])
    print(f"      16 只总规模 {tot:,.0f} 亿元 / {sh:,.0f} 亿份")
    if p.get("seq"):
        s = p["seq"]
        i = len(s["dates"]) - 1
        print(f"      环比序列 {len(s['dates'])} 天，末日 {s['dates'][-1]}"
              f" · 当日净申购 {s['bw'][i] + s['bg'][i]:+,.1f} 亿"
              f"（宽基 {s['bw'][i]:+.1f} / 成长 {s['bg'][i]:+.1f}）")
    if p.get("ref"):
        r = p["ref"]
        print(f"      拆解基准 份额 {r['S0']} → {r['S']} · 深市无日频 {len(r['noDaily'])} 只")
    if p.get("est"):
        e = p["est"]
        print(f"      反推模型 b0={e['b0']} b1={e['b1']} 样本外RMSE={e['rmse']} 亿 训练 {e['win']} 日")


if __name__ == "__main__":
    print(f"=== 刷新开始 {datetime.now():%Y-%m-%d %H:%M:%S} ===")
    step1_snapshot()
    step2_daily()
    step_szse()
    step3_index()
    step4_nav()
    step5_turnover()
    step6_px_hist()
    step8_calibrate_and_build()
    print("=== 完成。若需上线，再执行发布即可 ===")
