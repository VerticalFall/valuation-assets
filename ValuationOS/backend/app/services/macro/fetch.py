# -*- coding: utf-8 -*-
"""宏观/海外/商品抓取与解析（数据源均为公开官方/公开接口）。

数据源（PM 实测，2026-12）
- 美债 1/5/10/30 年：美国财政部官方 CSV（按年；2025+ 含 1.5 Month 列，
  必须按列名 ``1 Yr / 5 Yr / 10 Yr / 30 Yr`` 解析，不能按位置）；单位 %。
- 美联储目标利率事件：``monetarypolicy/openmarket.htm`` HTML 年份段表；
  解析 Date / Increase / Decrease / Level (%)，方向/幅度/目标区间自动推导。
- 标普/纳指：``ak.index_us_daily_sina(".INX"/".IXIC")``。
- 伦敦金/布伦特/COMEX 铜：``ak.futures_foreign_hist_sina("XAU"/"OIL"/"HG")``
  （美元/盎司、美元/桶、美分/磅）；丢弃 date == 北京今天的未收盘行。
- DXY：新浪外汇 DINIW 日 K JSONP；字段顺序实测为 O/L/H/C；丢弃当日未收盘。
- VIX：CBOE 官方 CSV（跟随 307 重定向）；丢弃当日未收盘行。

本模块不做 DB 写入；网络仅发生在刷新线程/手动 POST。
"""
from __future__ import annotations

import io
import logging
import re
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("valuationos.macro")
TZ = ZoneInfo("Asia/Shanghai")

TREASURY_YEARS_START = 2021
TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/"
                "interest-rates/daily-treasury-rates.csv/{year}/all"
                "?type=daily_treasury_yield_curve&field_tdr_date_value={year}"
                "&page&_format=csv")
FED_URL = "https://www.federalreserve.gov/monetarypolicy/openmarket.htm"
DXY_URL = ("https://vip.stock.finance.sina.com.cn/forex/api/jsonp.php/"
           "var%20_DINIW=/NewForexService.getDayKLine?symbol=DINIW")
VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"

HTTP_TIMEOUT_S = 30
FETCH_ATTEMPTS = 2
FETCH_RETRY_DELAY_S = 1.0

YIELD_COLUMNS = (
    ("1 Yr", "us_yield_1y"),
    ("5 Yr", "us_yield_5y"),
    ("10 Yr", "us_yield_10y"),
    ("30 Yr", "us_yield_30y"),
)
US_INDEX_SYMBOLS = ((".INX", "sp500"), (".IXIC", "nasdaq"))
FOREIGN_SYMBOLS = (("XAU", "xau_usd_oz"), ("OIL", "brent_usd_bbl"),
                   ("HG", "copper_cents_lb"))

SERIES_WHITELIST = (
    "us_yield_1y", "us_yield_5y", "us_yield_10y", "us_yield_30y",
    "sp500", "nasdaq", "xau_usd_oz", "brent_usd_bbl", "copper_cents_lb",
    "dxy", "vix",
)

_SOURCE_BY_SERIES = {
    "us_yield_1y": "treasury_csv",
    "us_yield_5y": "treasury_csv",
    "us_yield_10y": "treasury_csv",
    "us_yield_30y": "treasury_csv",
    "sp500": "sina_index_us",
    "nasdaq": "sina_index_us",
    "xau_usd_oz": "sina_foreign",
    "brent_usd_bbl": "sina_foreign",
    "copper_cents_lb": "sina_foreign",
    "dxy": "sina_forex_diniw",
    "vix": "cboe_vix_csv",
}

SOURCE_LABELS = {
    "treasury_csv": "美国财政部 daily_treasury_yield_curve CSV（官方）",
    "federalreserve_openmarket": "美联储官网 openmarket.htm（官方）",
    "sina_index_us": "新浪财经 index_us_daily_sina（.INX/.IXIC）",
    "sina_foreign": "新浪外盘 futures_foreign_hist_sina（XAU/OIL/HG）",
    "sina_forex_diniw": "新浪外汇 DINIW 日 K（DXY）",
    "cboe_vix_csv": "CBOE VIX_History.csv（官方）",
}


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def bj_today() -> date:
    return datetime.now(TZ).date()


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return f


def _positive(v) -> float | None:
    f = _num(v)
    if f is None or f <= 0:
        return None
    return f


def _iso_date(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    if len(s) >= 10 and s[4] in "-/":
        return s[:10].replace("/", "-")
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s[:10] if len(s) >= 10 else None


def _with_retry(fn, *, attempts: int = FETCH_ATTEMPTS,
                base_delay: float = FETCH_RETRY_DELAY_S, sleep=time.sleep):
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as err:  # noqa: BLE001
            last = err
            if i < attempts - 1:
                sleep(base_delay * (2 ** i))
    raise last  # type: ignore[misc]


def _get_text(url: str, *, timeout: float = HTTP_TIMEOUT_S) -> str:
    import requests

    resp = requests.get(url, timeout=timeout,
                        headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    return resp.text


def _ak_fn(*names: str):
    import akshare as ak

    for name in names:
        fn = getattr(ak, name, None)
        if callable(fn):
            return fn
    raise AttributeError(f"akshare 缺少接口：{' / '.join(names)}")


def _drop_today(map_: dict[str, float], today: str | None) -> dict[str, float]:
    if not today:
        return map_
    return {d: v for d, v in map_.items() if d < today}


# ---------------------------------------------------------------------------
# 美国财政部 CSV
# ---------------------------------------------------------------------------
def parse_treasury_csv(text: str) -> list[dict]:
    """解析年度 CSV（按列名取 1/5/10/30 Yr）→ 长表行。

    返回 [{series, date, value}]；无效行/非正值丢弃；不写 0。
    """
    import pandas as pd

    if not text or not text.strip():
        return []
    df = pd.read_csv(io.StringIO(text))
    cols = {str(c).strip(): c for c in df.columns}
    if "Date" not in cols:
        return []
    available = [(label, series) for label, series in YIELD_COLUMNS
                 if label in cols]
    if not available:
        return []
    rows: list[dict] = []
    for rec in df.to_dict("records"):
        try:
            iso = datetime.strptime(str(rec[cols["Date"]]).strip(),
                                    "%m/%d/%Y").date().isoformat()
        except (ValueError, TypeError):
            continue
        for label, series in available:
            val = _positive(rec.get(cols[label]))
            if val is None:
                continue
            rows.append({"series": series, "date": iso, "value": val})
    return rows


def fetch_treasury_year(year: int, *, get_text=None) -> tuple[list[dict], str | None]:
    """抓取单年 CSV；返回 (rows, error)。"""
    get_text = get_text or _get_text
    url = TREASURY_URL.format(year=year)
    try:
        text = _with_retry(lambda: get_text(url))
        rows = parse_treasury_csv(text)
        if not rows:
            return [], "CSV 解析为空"
        return rows, None
    except Exception as exc:  # noqa: BLE001
        log.warning("美国财政部 %s CSV 抓取失败：%s", year, exc)
        return [], f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# 美联储目标利率事件（官方 HTML）
# ---------------------------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate(
    ("January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"), start=1)}


def _parse_level(text: str) -> tuple[float | None, float | None]:
    s = (text or "").strip()
    if not s:
        return None, None
    m = re.match(r"^([\d.]+)\s*[-–—]\s*([\d.]+)$", s)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return (lo, hi) if lo <= hi else (hi, lo)
    m = re.match(r"^([\d.]+)$", s)
    if m:
        v = float(m.group(1))
        return v, v
    return None, None


def parse_fed_html(html: str) -> list[dict]:
    """解析美联储 openmarket.htm 年份段表 → 事件列表（升序）。

    事件：{date, direction(hike|cut), change_bp, target_low, target_high}
    """
    if not html:
        return []
    events: list[dict] = []
    blocks = re.findall(r"<h4>(\d{4})</h4>(.*?)(?=<h4>|\Z)", html, re.S)
    for year_text, block in blocks:
        try:
            year = int(year_text)
        except ValueError:
            continue
        for tr in re.findall(r"<tr>(.*?)</tr>", block, re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip()
                     for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) < 4:
                continue
            date_text, inc_text, dec_text, level_text = cells[:4]
            m = re.match(r"^([A-Za-z]+)\s+(\d{1,2})$", date_text)
            if not m or m.group(1) not in _MONTHS:
                continue
            try:
                day_iso = date(year, _MONTHS[m.group(1)],
                               int(m.group(2))).isoformat()
            except ValueError:
                continue
            inc = _num(inc_text) or 0.0
            dec = _num(dec_text) or 0.0
            change_bp = int(round(inc - dec))
            if change_bp == 0:
                continue
            low, high = _parse_level(level_text)
            if low is None or high is None:
                continue
            events.append({
                "date": day_iso,
                "direction": "hike" if change_bp > 0 else "cut",
                "change_bp": change_bp,
                "target_low": low,
                "target_high": high,
            })
    events.sort(key=lambda e: e["date"])
    return events


def fetch_fed_events(*, get_text=None) -> tuple[list[dict], str | None]:
    get_text = get_text or _get_text
    try:
        html = _with_retry(lambda: get_text(FED_URL))
        events = parse_fed_html(html)
        if not events:
            return [], "美联储页面解析为空"
        return events, None
    except Exception as exc:  # noqa: BLE001
        log.warning("美联储目标利率页面抓取失败：%s", exc)
        return [], f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# 新浪（美股指数 / 外盘期货）
# ---------------------------------------------------------------------------
def parse_sina_daily_frame(df, *, drop_today: str | None = None) -> dict[str, float]:
    out: dict[str, float] = {}
    if df is None:
        return out
    try:
        rows = df.to_dict("records")
    except AttributeError:
        rows = list(df or [])
    for row in rows:
        iso = _iso_date(row.get("date"))
        if not iso:
            continue
        close = _positive(row.get("close"))
        if close is None:
            continue
        out[iso] = close
    return _drop_today(out, drop_today)


def fetch_us_index(symbol: str, *, index_fn=None,
                   drop_today: str | None = None) -> dict[str, float]:
    index_fn = index_fn or _ak_fn("index_us_daily_sina")
    df = index_fn(symbol=symbol)
    return parse_sina_daily_frame(df, drop_today=drop_today)


def fetch_foreign_futures(symbol: str, *, foreign_fn=None,
                          drop_today: str | None = None) -> dict[str, float]:
    foreign_fn = foreign_fn or _ak_fn("futures_foreign_hist_sina")
    df = foreign_fn(symbol=symbol)
    return parse_sina_daily_frame(df, drop_today=drop_today)


# ---------------------------------------------------------------------------
# 新浪 DXY（字段顺序 O/L/H/C）
# ---------------------------------------------------------------------------
def parse_dxy_jsonp(text: str, *, drop_today: str | None = None) -> dict[str, float]:
    if not text:
        return {}
    m = re.search(r'=\(\s*"([^"]*)"\s*\)', text, re.S)
    if not m:
        return {}
    payload = m.group(1)
    out: dict[str, float] = {}
    for rec in payload.split("|"):
        rec = rec.strip()
        if not rec:
            continue
        parts = rec.split(",")
        if len(parts) < 5:
            continue
        iso = _iso_date(parts[0])
        if not iso:
            continue
        close = _positive(parts[4])
        if close is None:
            continue
        out[iso] = close
    return _drop_today(out, drop_today)


def fetch_dxy(*, get_text=None, drop_today: str | None = None) -> dict[str, float]:
    get_text = get_text or _get_text
    return parse_dxy_jsonp(_with_retry(lambda: get_text(DXY_URL)),
                           drop_today=drop_today)


# ---------------------------------------------------------------------------
# CBOE VIX
# ---------------------------------------------------------------------------
def parse_vix_csv(text: str, *, drop_today: str | None = None) -> dict[str, float]:
    import pandas as pd

    if not text or not text.strip():
        return {}
    df = pd.read_csv(io.StringIO(text))
    cols = {str(c).strip().upper(): c for c in df.columns}
    if "DATE" not in cols or "CLOSE" not in cols:
        return {}
    out: dict[str, float] = {}
    for rec in df.to_dict("records"):
        try:
            iso = datetime.strptime(str(rec[cols["DATE"]]).strip(),
                                    "%m/%d/%Y").date().isoformat()
        except (ValueError, TypeError):
            continue
        close = _positive(rec.get(cols["CLOSE"]))
        if close is None:
            continue
        out[iso] = close
    return _drop_today(out, drop_today)


def fetch_vix(*, get_text=None, drop_today: str | None = None) -> dict[str, float]:
    get_text = get_text or _get_text
    return parse_vix_csv(_with_retry(lambda: get_text(VIX_URL)),
                         drop_today=drop_today)


# ---------------------------------------------------------------------------
# 行构造（供 refresh 落库）
# ---------------------------------------------------------------------------
def series_rows(series: str, values: dict[str, float], *,
                fetched_at: str) -> list[dict]:
    source = _SOURCE_BY_SERIES.get(series, "unknown")
    return [{"series": series, "date": d, "value": v, "source": source,
             "fetched_at": fetched_at} for d, v in sorted(values.items())]


def treasury_rows(years: list[int], *, get_text=None) -> tuple[list[dict], list[dict]]:
    """按年抓取美债 CSV；返回 (长表行, errors)。单年失败不阻塞其他年份。"""
    fetched_at = now_iso()
    rows: list[dict] = []
    errors: list[dict] = []
    for year in years:
        part, err = fetch_treasury_year(year, get_text=get_text)
        if err:
            errors.append({"source": "treasury_csv", "year": year, "error": err})
        for r in part:
            rows.append({**r, "source": "treasury_csv",
                         "fetched_at": fetched_at})
    return rows, errors
