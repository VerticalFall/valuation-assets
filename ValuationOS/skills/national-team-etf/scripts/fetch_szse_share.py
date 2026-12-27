# -*- coding: utf-8 -*-
"""抓取深交所 ETF 当日份额（当前规模 dqgm）。

背景：深市 ETF 一直没有公开的日频份额接口，页面里深市 5 只只能靠东财实时 f84，
东财一限流就完全没数。深交所「ETF列表」报表（CATALOGID=1945）实际按日更新，
字段 dqgm（当前规模，单位万份）正是份额，可作官方日频来源。

用法：
  python fetch_szse_share.py                 # 抓最新一期
  python fetch_szse_share.py 2026-11-05      # 抓指定日期

输出：
  szse_share.json  {"2026-11-06": {"159919": 123.45, ...}}  单位：亿份
  szse_meta.json   {"date","pagecount","pages_ok","rows","watch_hit","szse_missing",...}

校验（2026-12 加固）：
- 翻页必须取全（pages_ok=False 说明有页失败）；
- 5 个目标代码逐个核对是否命中，未命中代码写入 szse_missing，不得混入当前汇总而不标注。
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import szse_util  # noqa: E402  纯函数：完整日判定/缓存合并

HDR = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.szse.cn/"}
BASE = ("https://www.szse.cn/api/report/ShowReport/data"
        "?SHOWTYPE=JSON&CATALOGID=1945&loading=first&TABKEY=tab1")
CACHE = "szse_share.json"
META = "szse_meta.json"
WATCH = szse_util.WATCH


def get(url, timeout=25):
    req = urllib.request.Request(url, headers=HDR)
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def fetch(date=None):
    """返回 (实际日期, {code: 亿份}, meta)"""
    q = f"&txtDate={date}" if date else ""
    first = None
    last_err = None
    for attempt in range(3):
        try:
            first = get(BASE + "&PAGENO=1" + q)
            break
        except Exception as e:
            last_err = e
            time.sleep(0.8 * (attempt + 1))
    if first is None:
        raise RuntimeError(f"深交所首页取数失败：{type(last_err).__name__}: {last_err}")
    meta = first[0]["metadata"]
    real_date = (meta.get("subname") or "").strip()
    try:
        pagecount = int(meta.get("pagecount") or 1)
    except (TypeError, ValueError):
        pagecount = 1

    out = {}
    pages = [first[0].get("data") or []]
    failed_pages = []
    for pg in range(2, pagecount + 1):
        ok = False
        for attempt in range(3):
            try:
                pages.append(get(BASE + f"&PAGENO={pg}" + q)[0]["data"])
                ok = True
                break
            except Exception:
                time.sleep(0.5 * (attempt + 1))
        if not ok:
            failed_pages.append(pg)
        time.sleep(0.05)

    for rows in pages:
        for r in rows:
            m = re.search(r"code=(\d+)", r.get("sys_key") or "")
            if not m:
                continue
            code = m.group(1)
            try:
                wan = float((r.get("dqgm") or "").replace(",", ""))
            except ValueError:
                continue
            out[code] = round(wan / 10000.0, 6)   # 万份 → 亿份

    watch_hit = {c: (c in out) for c in WATCH}
    szse_missing = [c for c in WATCH if not watch_hit[c]]
    info = {
        "date": real_date,
        "pagecount": pagecount,
        "pages_fetched": len(pages),
        "pages_ok": not failed_pages,
        "failed_pages": failed_pages,
        "rows": len(out),
        "watch_hit": watch_hit,
        "watch_hit_n": sum(1 for v in watch_hit.values() if v),
        # 本次抓取是否完整（页全 + 5 只目标全命中）；写入缓存还受 merge_day 保护
        "complete": bool(not failed_pages and not szse_missing),
        "szse_missing": szse_missing,
        "updated": datetime.now().isoformat(timespec="seconds"),
    }
    return real_date, out, info


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    d, data, info = fetch(arg)

    cache = {}
    if os.path.exists(CACHE):
        try:
            cache = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            pass
    # 完整性熔断：pages_ok=false 或 5 只目标未全部命中 → 不写当日 key。
    # 若缓存已有同日完整值则保留；残缺 key（旧 bug 产物）删除。旧完整日一律保留。
    accepted, _action = szse_util.merge_day(cache, d, data, info)
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(info, open(META, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    hit = {c: data.get(c) for c in WATCH}
    hit_n = info.get("watch_hit_n", sum(1 for v in hit.values() if v is not None))
    print(f"完成 深交所 {d} · 全表 {len(data)} 只 · 页数 {len(info['pages_fetched'])}/{info['pagecount']}"
          f"{'（部分页失败）' if not info['pages_ok'] else ''} · 目标 {hit_n}/{len(WATCH)}"
          f" · {'已接受' if accepted else '未写入当日份额日'}")
    print("  " + "  ".join(f"{c}={v if v is not None else '无'}" for c, v in hit.items()))
    if info["szse_missing"]:
        print(f"  szse_missing: {','.join(info['szse_missing'])}"
              f"（未命中目标不混入当前汇总，标记待披露）")
    if info.get("fallback_asof"):
        print(f"  最近完整命中日 {info['fallback_asof']}（使用该日深市份额，stale 由构建侧标注）")
    if info["failed_pages"]:
        print(f"  警告：以下页未取到：{info['failed_pages']}"
              f"（本次不写当日 key，沿用最近完整日）")
