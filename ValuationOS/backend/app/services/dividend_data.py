# -*- coding: utf-8 -*-
"""红利数据适配层：akshare 取数、官方 CICS 行业映射、指标纯函数、搜索。

口径约定（与 PM 调研报告一致）：
- 核心指数：000922 / H30269 / 930955（中证）+ CSPSADRP（标普，仅手工 factsheet）；
- PE 分位使用 ``index_hist_csindex`` 的“滚动市盈率”，5/10 年窗口 = 365.25×N 天；
- 价格趋势带使用收盘价 ``ln(close)=a+b·t``，5 年窗口，±1σ；
- 总回报使用全收益指数（H00922/H20269/H20955），1/3/5 年窗口 = 365×N 天；
- 当前股息率/PE1/PE2 使用 ``index_value_csindex`` 的最新交易日（逐日积累）；
- 行业使用中证官方 CICS 分类 xlsx；未映射写“未映射”，不猜；
- 标普 CSPSADRP 无自动行情/估值：只有手工 factsheet（2025-11-28）+ 562060 PCF 篮子。

所有上游请求均可被测试 monkeypatch；原始数据由 refresh 层落盘到
``backend/data/dividend/raw/{run_id}/``。
"""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ..config import DATA_DIR

log = logging.getLogger("valuationos.dividend")
TZ = ZoneInfo("Asia/Shanghai")

DIVIDEND_DATA_DIR = DATA_DIR / "dividend"
RAW_DIR = DIVIDEND_DATA_DIR / "raw"
CICS_FILE = DIVIDEND_DATA_DIR / "cics_industry.xlsx"
CICS_URL = (
    "https://oss-ch.csindex.com.cn/notice%2F20220527191303-"
    "%E5%85%A8%E9%83%A8A%E8%82%A1%E4%B8%AD%E8%AF%81%E8%A1%8C%E4%B8%9A%E5%88%86%E7%B1%BB.xlsx"
)

MIN_SAMPLES = 750          # ≈3 年交易日；不足标 insufficient，不返回 0/100
WEIGHT_SUM_TOL = 0.5       # 权重和 100±0.5%
MIN_INDUSTRY_COVERAGE = 0.95
BASE_FETCH_START = "20100101"

SOURCE_CSI = "中证指数"
SOURCE_SINA = "新浪财经"
SOURCE_SSE = "上交所"
SOURCE_TX = "腾讯行情"
SOURCE_CICS = "中证指数·官方CICS行业分类"

# ---------------------------------------------------------------------------
# 静态元数据（PM 报告已核：代码/基日/发布日/样本/编制要点/来源 URL）
# ---------------------------------------------------------------------------
CORE_INDICES: dict[str, dict] = {
    "000922": {
        "name": "中证红利",
        "publisher": "中证指数有限公司",
        "base_date": "2004-12-31",
        "launch_date": "2008-05-26",
        "sample_size": 100,
        "methodology_summary": (
            "在沪深 A 股中按规模/流动性/连续分红过滤后，取过去 3 年平均股息率最高的"
            "100 只证券；采用股息率加权。"
        ),
        "weighting": "股息率加权",
        "rebalance": "每年 12 月第二个星期五的下一交易日调样",
        "constraints": "单样本≤10%；总市值<100 亿的单样本≤0.5%；缓冲区、单次调整一般≤20%",
        "methodology_version": "V1.3",
        "methodology_effective": None,
        "source_url": "https://www.csindex.com.cn/#/indices/family/detail?indexCode=000922",
        "tr_code": "H00922",
        "aliases": ["中证红利", "红利指数", "zzhl", "csi dividend"],
    },
    "H30269": {
        "name": "红利低波",
        "publisher": "中证指数有限公司",
        "base_date": "2005-12-30",
        "launch_date": "2013-12-19",
        "sample_size": 50,
        "methodology_summary": (
            "先按过去 3 年平均股息率取前 75 只，再按过去 1 年波动率取最低 50 只；"
            "采用股息率加权。"
        ),
        "weighting": "股息率加权",
        "rebalance": "每年 12 月第二个星期五的下一交易日调样",
        "constraints": (
            "2026-12-14 起单样本≤min(10%, 总市值占比×8, 近 3 月成交额占比×4)；"
            "此前单样本上限为 15%"
        ),
        "methodology_version": "2026 修订版（单样本权重上限收紧）",
        "methodology_effective": "2026-12-14",
        "source_url": "https://www.csindex.com.cn/#/indices/family/detail?indexCode=H30269",
        "tr_code": "H20269",
        "aliases": ["低波50", "红利低波", "红利低波50", "honglidibo", "dibo50"],
    },
    "930955": {
        "name": "红利低波100",
        "publisher": "中证指数有限公司",
        "base_date": "2005-12-30",
        "launch_date": "2017-05-26",
        "sample_size": 100,
        "methodology_summary": (
            "按股息率取前 300 只，再按波动率取前 100 只；采用股息率/波动率加权。"
        ),
        "weighting": "股息率/波动率加权",
        "rebalance": "每季度（3/6/9/12 月第二个星期五的下一交易日）调样",
        "constraints": "中证二级行业权重≤20%",
        "methodology_version": None,
        "methodology_effective": None,
        "source_url": "https://www.csindex.com.cn/#/indices/family/detail?indexCode=930955",
        "tr_code": "H20955",
        "aliases": ["红利低波100", "低波100", "honglidibo100"],
    },
    "CSPSADRP": {
        "name": "标普中国A股红利机会",
        "publisher": "S&P Dow Jones Indices",
        "base_date": "2004-06-21",
        "launch_date": "2008-09-11",
        "sample_size": 100,
        "methodology_summary": (
            "在盈利为正、3 年盈利增长、支付率<100%、连续 2 年分红的股票中，"
            "按 12 个月股息率取 100 只；股息率加权。"
        ),
        "weighting": "股息率加权",
        "rebalance": "每半年（1 月/7 月最后一个交易日）调样",
        "constraints": "单样本≤3%；GICS 一级行业权重≤33%",
        "methodology_version": None,
        "methodology_effective": None,
        "source_url": "https://www.spglobal.com/spdji/zh/indices/equity/"
                       "sp-china-a-share-dividend-opportunities-index/",
        "tr_code": None,
        "aliases": ["标普红利", "标普中国A股红利机会", "标普A股红利", "biaopuhongli", "sp红利"],
    },
}

CORE_ETFS: dict[str, dict] = {
    "512890": {
        "name": "红利低波ETF",
        "index_code": "H30269",
        "exchange": "SH",
        "fee_manage": 0.50,
        "fee_custody": 0.10,
        "fee_note": "已核（基金合同/产品资料概要）",
        "basket": True,
        "aliases": ["红利低波ETF", "honglidibodetf", "华泰柏瑞红利低波"],
    },
    "563020": {
        "name": "红利低波ETF易方达",
        "index_code": "H30269",
        "exchange": "SH",
        "fee_manage": 0.15,
        "fee_custody": 0.05,
        "fee_note": "已核（易方达公告/招募说明书）",
        "basket": False,
        "aliases": ["红利低波ETF易方达", "易方达红利低波"],
    },
    "515100": {
        "name": "红利低波100ETF",
        "index_code": "930955",
        "exchange": "SH",
        "fee_manage": None,
        "fee_custody": None,
        "fee_note": "待核（公开资料 0.50%+0.10%，需基金合同复核）",
        "basket": False,
        "aliases": ["红利低波100ETF", "景顺红利低波100"],
    },
    "562060": {
        "name": "标普A股红利ETF",
        "index_code": "CSPSADRP",
        "exchange": "SH",
        "fee_manage": 0.50,
        "fee_custody": 0.10,
        "fee_note": "已核（华宝基金产品资料）",
        "basket": True,
        "aliases": ["标普红利ETF", "标普A股红利ETF", "biaopuhonglietf", "华宝标普红利"],
    },
}

# 标普手工事实表（S&P factsheet 2025-11-28）：只作历史参考，不参与自动分位
SP_MANUAL = {
    "asof": "2025-11-28",
    "pe_ttm": 11.57,
    "dy": 4.85,
    "source": "S&P DJI factsheet（2025-11-28）",
    "url": "https://www.spglobal.com/spdji/kr/idsenhancedfactsheet/file.pdf"
           "?indexId=5625108",
    "note": "手工 factsheet，非当前自动数据；不参与自动分位与趋势带",
}

# 数据新鲜度容忍：数据日距今天超过该天数视为 stale（CSI 官网常滞后 1–2 个交易日）
STALE_DAYS = 5


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now(TZ).date().isoformat()


def _sleep(seconds: float = 0.4) -> None:
    """串行限速（测试可 monkeypatch 为空操作）。"""
    try:
        time.sleep(seconds)
    except Exception:
        pass


def _retry(fn, *, attempts: int = 2, delay: float = 1.5, label: str = "upstream"):
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - 上游异常统一重试一次
            last = exc
            log.warning("%s 请求失败（第 %s 次）：%s", label, i + 1, exc)
            if i + 1 < attempts:
                time.sleep(delay)
    raise last  # type: ignore[misc]


# ---------------------------------------------------------------------------
# CICS 行业分类（官方 xlsx，缓存；失败不猜）
# ---------------------------------------------------------------------------
def download_cics(path: Path | None = None) -> Path:
    path = path or CICS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    import urllib.request

    req = urllib.request.Request(CICS_URL, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=90).read()
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def load_cics_map(path: Path | None = None, *, allow_download: bool = True,
                  max_age_days: int = 180) -> tuple[dict, dict]:
    """返回 ({6位代码: {l1,l2}}, meta)；文件缺失且 allow_download=False 时抛错。"""
    import pandas as pd

    path = path or CICS_FILE
    stale = True
    if path.exists():
        try:
            age = (datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)).days
            stale = age > max_age_days
        except Exception:
            stale = True
    if (not path.exists() or stale) and allow_download:
        try:
            download_cics(path)
        except Exception:
            if not path.exists():
                raise
            log.warning("CICS 行业分类下载失败，沿用本地缓存：%s", path)
    if not path.exists():
        raise FileNotFoundError(f"CICS 行业分类文件不存在：{path}")

    df = pd.read_excel(path, sheet_name="A股")
    mapping: dict[str, dict] = {}
    for _, row in df.iterrows():
        code = str(row.get("证券代码", "")).strip()
        if code.endswith(".0"):
            code = code[:-2]
        code = code.zfill(6)
        l1 = row.get("中证一级简称")
        l2 = row.get("中证二级简称")
        if not isinstance(l1, str) or not isinstance(l2, str):
            continue
        mapping[code] = {"l1": l1.strip(), "l2": l2.strip()}
    meta = {
        "file": path.name,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(
            timespec="seconds"),
        "rows": len(mapping),
        "source": SOURCE_CICS,
    }
    return mapping, meta


# ---------------------------------------------------------------------------
# akshare 取数（薄包装，测试可替换）
# ---------------------------------------------------------------------------
def fetch_index_daily(code: str, start: str = BASE_FETCH_START,
                      end: str | None = None):
    import akshare as ak

    end = end or datetime.now(TZ).strftime("%Y%m%d")
    return ak.index_hist_csindex(symbol=code, start_date=start, end_date=end)


def fetch_index_value(code: str):
    import akshare as ak

    return ak.index_value_csindex(symbol=code)


def fetch_index_weights(code: str):
    import akshare as ak

    return ak.index_stock_cons_weight_csindex(symbol=code)


def fetch_index_all():
    import akshare as ak

    return ak.index_all_csindex()


def fetch_etf_history(symbol: str):
    import akshare as ak

    return ak.fund_etf_hist_sina(symbol=symbol)


def fetch_etf_scale(date_compact: str):
    import akshare as ak

    return ak.fund_etf_scale_sse(date=date_compact)


def fetch_etf_holdings(symbol: str):
    import akshare as ak

    return ak.fund_etf_holdings_tx(symbol=symbol)


def fetch_etf_pcf(symbol: str):
    import akshare as ak

    return ak.fund_etf_pcf(symbol=symbol)


# ---------------------------------------------------------------------------
# 原始数据落盘（backend/data/dividend/raw/{run_id}/）
# ---------------------------------------------------------------------------
def save_raw(run_id: str, name: str, data) -> str | None:
    try:
        d = RAW_DIR / str(run_id)
        d.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)
        try:
            import pandas as pd

            if isinstance(data, pd.DataFrame):
                p = d / f"{safe}.csv"
                data.to_csv(p, index=False, encoding="utf-8-sig")
                return str(p)
        except Exception:
            pass
        p = d / f"{safe}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=1),
                     encoding="utf-8")
        return str(p)
    except Exception:
        log.debug("原始数据落盘失败：%s %s", run_id, name, exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 解析：DataFrame → 纯 Python（列名按 2026-12 实测）
# ---------------------------------------------------------------------------
def _iso(v) -> str | None:
    if v is None:
        return None
    try:
        if isinstance(v, datetime):
            return v.date().isoformat()
        if isinstance(v, date):
            return v.isoformat()
        s = str(v).strip()
        if not s or s.lower() in ("nan", "nat", "none"):
            return None
        return s[:10]
    except Exception:
        return None


def _num(v) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def parse_daily(df) -> list[dict]:
    """index_hist_csindex → [{date, close, pe_ttm, amount}]（按日期升序）。

    成交金额优先取“成交金额”列；列缺失或值为空 → amount=None（明确降级，不伪造）。
    """
    if df is None or len(df) == 0:
        return []
    amount_col = None
    for col in df.columns:
        name = str(col)
        if "成交金额" in name or ("成交额" in name and "成交量" not in name):
            amount_col = col
            break
    out = []
    for _, row in df.iterrows():
        d = _iso(row.get("日期"))
        close = _num(row.get("收盘"))
        if not d or close is None:
            continue
        out.append({
            "date": d,
            "close": close,
            "pe_ttm": _num(row.get("滚动市盈率")),
            "amount": _num(row.get(amount_col)) if amount_col is not None else None,
        })
    out.sort(key=lambda r: r["date"])
    return out


def parse_value(df) -> dict | None:
    """index_value_csindex → 最新交易日 {date, pe1, pe2, dy1, dy2}。"""
    if df is None or len(df) == 0:
        return None
    rows = []
    for _, row in df.iterrows():
        d = _iso(row.get("日期"))
        if not d:
            continue
        rows.append({
            "date": d,
            "pe1": _num(row.get("市盈率1")),
            "pe2": _num(row.get("市盈率2")),
            "dy1": _num(row.get("股息率1")),
            "dy2": _num(row.get("股息率2")),
        })
    if not rows:
        return None
    rows.sort(key=lambda r: r["date"])
    return rows[-1]


def parse_weights(df) -> list[dict]:
    """index_stock_cons_weight_csindex → [{date, code, name, weight}]。"""
    if df is None or len(df) == 0:
        return []
    out = []
    for _, row in df.iterrows():
        code = str(row.get("成分券代码", "")).strip()
        if code.endswith(".0"):
            code = code[:-2]
        code = code.zfill(6)
        w = _num(row.get("权重"))
        if w is None:
            continue
        out.append({
            "date": _iso(row.get("日期")),
            "code": code,
            "name": str(row.get("成分券名称", "")).strip(),
            "weight": w,
        })
    return out


def parse_etf_history_last(df) -> dict | None:
    """fund_etf_hist_sina → 最后一行 {date, close}。"""
    if df is None or len(df) == 0:
        return None
    try:
        d = _iso(df.iloc[-1].get("date"))
        close = _num(df.iloc[-1].get("close"))
    except Exception:
        return None
    if not d or close is None:
        return None
    return {"date": d, "close": close}


def parse_etf_scale(df, code: str) -> dict | None:
    """fund_etf_scale_sse → 指定 ETF {shares, date, name}；未找到返回 None。"""
    if df is None or len(df) == 0:
        return None
    try:
        sub = df[df["基金代码"].astype(str).str.zfill(6) == str(code)]
    except Exception:
        return None
    if len(sub) == 0:
        return None
    row = sub.iloc[0]
    return {
        "shares": _num(row.get("基金份额")),
        "date": _iso(row.get("统计日期")),
        "name": str(row.get("基金简称", "")).strip() or None,
    }


def parse_holdings_basket(df) -> list[dict]:
    """fund_etf_holdings_tx → [{code, name, weight}]（市值占比，0–100）。"""
    if df is None or len(df) == 0:
        return []
    out = []
    for _, row in df.iterrows():
        code = str(row.get("证券代码", "")).strip()
        if code.endswith(".0"):
            code = code[:-2]
        code = code.zfill(6)
        w = _num(row.get("市值占比"))
        if w is None:
            continue
        out.append({
            "code": code,
            "name": str(row.get("证券简称", "")).strip(),
            "weight": w,
        })
    return out


def parse_pcf_date(df) -> str | None:
    if df is None or len(df) == 0:
        return None
    try:
        dates = [_iso(v) for v in df["交易日期"].tolist()]
    except Exception:
        return None
    dates = [d for d in dates if d]
    return max(dates) if dates else None


# ---------------------------------------------------------------------------
# 指标纯函数（单测覆盖）
# ---------------------------------------------------------------------------
def _day_diff(a: str, b: str) -> int:
    return (date.fromisoformat(a) - date.fromisoformat(b)).days


def pe_percentile(history: list[dict], asof: str, years: int) -> dict:
    """PE(TTM) 分位：窗口内严格小于当前值的比例（%）；样本不足返回 None。"""
    if not history:
        return {"pct": None, "samples": 0, "insufficient": True}
    cutoff = (date.fromisoformat(asof) - timedelta(days=int(365.25 * years))).isoformat()
    vals = [r["pe_ttm"] for r in history
            if r.get("pe_ttm") is not None and cutoff <= r["date"] <= asof]
    cur = next((r["pe_ttm"] for r in reversed(history)
                if r["date"] <= asof and r.get("pe_ttm") is not None), None)
    if cur is None or len(vals) < MIN_SAMPLES:
        return {"pct": None, "samples": len(vals), "insufficient": True}
    pct = sum(1 for v in vals if v < cur) / len(vals) * 100
    return {"pct": round(pct, 1), "samples": len(vals), "insufficient": False}


def price_trend_band(history: list[dict], asof: str, years: int = 5) -> dict:
    """5 年 ln(close)=a+b·t 趋势带：基线、±1σ 上下限、当前 z。"""
    empty = {"baseline": None, "low": None, "high": None, "z": None,
             "samples": 0, "insufficient": True}
    if not history:
        return empty
    cutoff = (date.fromisoformat(asof) - timedelta(days=int(365.25 * years))).isoformat()
    window = [r for r in history if cutoff <= r["date"] <= asof and r.get("close")]
    if len(window) < MIN_SAMPLES:
        return {**empty, "samples": len(window)}
    import numpy as np

    t0 = date.fromisoformat(window[0]["date"])
    t = np.array([(date.fromisoformat(r["date"]) - t0).days / 365.25 for r in window])
    y = np.log(np.array([r["close"] for r in window], dtype=float))
    b, a = np.polyfit(t, y, 1)
    fitted = a + b * t
    resid = y - fitted
    sigma = math.sqrt(float((resid ** 2).sum()) / max(1, len(y) - 2))
    base_ln = a + b * t[-1]
    if sigma <= 0:
        return {**empty, "samples": len(window)}
    return {
        "baseline": round(math.exp(base_ln), 2),
        "low": round(math.exp(base_ln - sigma), 2),
        "high": round(math.exp(base_ln + sigma), 2),
        "z": round(float((y[-1] - base_ln) / sigma), 2),
        "samples": len(window),
        "insufficient": False,
    }


def total_return(history: list[dict], asof: str, years: int) -> dict:
    """全收益指数的累计总回报（%）：窗口 = 365×N 天。"""
    empty = {"pct": None, "basis": None}
    series = [r for r in history
              if r.get("total_return") is not None and r["date"] <= asof]
    if not series:
        return empty
    latest = series[-1]
    target = (date.fromisoformat(asof) - timedelta(days=365 * years)).isoformat()
    base = [r for r in series if r["date"] <= target]
    if not base:
        return empty
    b = base[-1]
    if b["total_return"] <= 0:
        return empty
    pct = (latest["total_return"] / b["total_return"] - 1) * 100
    return {"pct": round(pct, 1), "basis": b["date"]}


def aggregate_industries(weight_rows: list[dict], cics_map: dict) -> dict:
    """按 CICS 一级/二级聚合权重；未映射进“未映射”，返回覆盖率。"""
    l1: dict[str, float] = {}
    l2: dict[str, float] = {}
    total = 0.0
    unmapped = 0.0
    for row in weight_rows:
        w = float(row.get("weight") or 0)
        if w <= 0:
            continue
        total += w
        info = cics_map.get(row.get("code"))
        if not info:
            unmapped += w
            continue
        l1[info["l1"]] = l1.get(info["l1"], 0.0) + w
        l2[info["l2"]] = l2.get(info["l2"], 0.0) + w
    coverage = round((total - unmapped) / total, 4) if total > 0 else 0.0
    return {
        "level1": [{"industry": k, "weight": round(v, 2)}
                   for k, v in sorted(l1.items(), key=lambda x: -x[1])],
        "level2": [{"industry": k, "weight": round(v, 2)}
                   for k, v in sorted(l2.items(), key=lambda x: -x[1])],
        "coverage": coverage,
        "unmapped_weight": round(unmapped, 2),
    }


def key_industries(level1: list[dict], level2: list[dict]) -> dict:
    """关键分类：银行 / 能源 / 大消费 / 交通运输 / 金融（缺失记 0）。"""
    if not level1 and not level2:
        return {"bank": None, "energy": None, "consumer": None,
                "transport": None, "finance": None}
    l1 = {x["industry"]: x["weight"] for x in level1 or []}
    l2 = {x["industry"]: x["weight"] for x in level2 or []}
    return {
        "bank": round(l2.get("银行", 0.0), 2),
        "energy": round(l1.get("能源", 0.0), 2),
        "consumer": round(l1.get("主要消费", 0.0) + l1.get("可选消费", 0.0), 2),
        "transport": round(l2.get("交通运输", 0.0), 2),
        "finance": round(l1.get("金融", 0.0), 2),
    }


def top_constituents(weight_rows: list[dict], cics_map: dict | None = None,
                     n: int = 10) -> list[dict]:
    rows = sorted(weight_rows, key=lambda r: -(r.get("weight") or 0))[:n]
    out = []
    for r in rows:
        info = (cics_map or {}).get(r.get("code")) or {}
        out.append({
            "code": r.get("code"),
            "name": r.get("name"),
            "weight": round(float(r.get("weight") or 0), 2),
            "industry_l1": info.get("l1") or "未映射",
            "industry_l2": info.get("l2") or "未映射",
        })
    return out


def build_daily_rows(price_rows: list[dict], tr_rows: list[dict]) -> list[dict]:
    """价格指数与全收益指数按日期对齐，写入 dividend_index_daily。"""
    tr_by_date = {r["date"]: r["close"] for r in (tr_rows or [])}
    out = []
    for r in price_rows or []:
        out.append({
            "date": r["date"],
            "close": r["close"],
            "pe_ttm": r.get("pe_ttm"),
            "amount": r.get("amount"),
            "total_return": tr_by_date.get(r["date"]),
        })
    return out


def build_snapshot_metrics(daily_rows: list[dict], valuation: dict | None,
                           weight_asof: str | None) -> dict:
    """刷新时计算：三把尺子 + 当前股息率/PE 口径 + 总回报。"""
    if not daily_rows:
        raise ValueError("无日线数据，无法计算指标")
    asof = daily_rows[-1]["date"]
    close = daily_rows[-1]["close"]
    pe_cur = next((r["pe_ttm"] for r in reversed(daily_rows)
                   if r.get("pe_ttm") is not None), None)
    pct5 = pe_percentile(daily_rows, asof, 5)
    pct10 = pe_percentile(daily_rows, asof, 10)
    trend = price_trend_band(daily_rows, asof, 5)
    tr1 = total_return(daily_rows, asof, 1)
    tr3 = total_return(daily_rows, asof, 3)
    tr5 = total_return(daily_rows, asof, 5)
    notes = {
        "pe_percentile": {
            "5y": {"pct": pct5["pct"], "samples": pct5["samples"],
                   "insufficient": pct5["insufficient"]},
            "10y": {"pct": pct10["pct"], "samples": pct10["samples"],
                    "insufficient": pct10["insufficient"]},
            "window": "365.25×N 天，严格小于当前值的比例",
        },
        "price_band": {"window": "5 年 ln(close)=a+b·t，±1σ",
                       "samples": trend["samples"],
                       "insufficient": trend["insufficient"]},
        "total_return": {"tr_1y_basis": tr1["basis"], "tr_3y_basis": tr3["basis"],
                         "tr_5y_basis": tr5["basis"], "window": "365×N 天（全收益指数）"},
        "valuation": {"note": "PE1/PE2、D/P1/D/P2 为中证 index_value_csindex 当日口径"},
        "weight_asof": weight_asof,
    }
    return {
        "asof": asof,
        "close": close,
        "pe_ttm": pe_cur,
        "pe_pct_5y": pct5["pct"],
        "pe_pct_10y": pct10["pct"],
        "price_baseline": trend["baseline"],
        "price_band_low": trend["low"],
        "price_band_high": trend["high"],
        "price_z": trend["z"],
        "dy1": valuation.get("dy1") if valuation else None,
        "dy2": valuation.get("dy2") if valuation else None,
        "pe1": valuation.get("pe1") if valuation else None,
        "pe2": valuation.get("pe2") if valuation else None,
        "valuation_date": valuation.get("date") if valuation else None,
        "tr_1y": tr1["pct"],
        "tr_3y": tr3["pct"],
        "tr_5y": tr5["pct"],
        "weight_asof": weight_asof,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def validate_weights(rows: list[dict], expected_sample: int) -> list[str]:
    errors = []
    if len(rows) != int(expected_sample):
        errors.append(f"样本数 {len(rows)} ≠ {expected_sample}")
    total = sum(float(r.get("weight") or 0) for r in rows)
    if not (100 - WEIGHT_SUM_TOL <= total <= 100 + WEIGHT_SUM_TOL):
        errors.append(f"权重和 {total:.2f} 超出 100±{WEIGHT_SUM_TOL}")
    dates = {r.get("date") for r in rows if r.get("date")}
    if len(dates) != 1:
        errors.append(f"权重日不唯一或缺失：{sorted(dates)}")
    return errors


def validate_industry(agg: dict) -> list[str]:
    errors = []
    coverage = agg.get("coverage")
    if coverage is None or coverage < MIN_INDUSTRY_COVERAGE:
        errors.append(f"行业覆盖率 {coverage} < {MIN_INDUSTRY_COVERAGE}")
    return errors


def validate_valuation(valuation: dict | None) -> list[str]:
    if not valuation:
        return ["估值/股息率数据缺失"]
    missing = [k for k in ("pe1", "dy1") if valuation.get(k) is None]
    return [f"估值字段缺失：{','.join(missing)}"] if missing else []


# ---------------------------------------------------------------------------
# 搜索：名称/代码/拼音/别名
# ---------------------------------------------------------------------------
_PINYIN_CACHE: dict[str, str] = {}


def _pinyin(text: str) -> str:
    if not text:
        return ""
    if text in _PINYIN_CACHE:
        return _PINYIN_CACHE[text]
    try:
        from pypinyin import lazy_pinyin

        val = "".join(lazy_pinyin(text)).lower()
    except Exception:
        val = ""
    _PINYIN_CACHE[text] = val
    return val


def entity_catalog() -> list[dict]:
    items: list[dict] = []
    for code, meta in CORE_INDICES.items():
        items.append({
            "type": "index",
            "code": code,
            "name": meta["name"],
            "extra": "指数",
            "aliases": list(meta.get("aliases") or []),
        })
    for code, meta in CORE_ETFS.items():
        items.append({
            "type": "etf",
            "code": code,
            "name": meta["name"],
            "extra": f"跟踪 {meta['index_code']}",
            "aliases": list(meta.get("aliases") or []),
        })
    return items


def search_entities(q: str, limit: int = 20) -> list[dict]:
    query = (q or "").strip().lower()
    if not query:
        return []
    compact = query.replace(" ", "")
    results: list[dict] = []
    for item in entity_catalog():
        matched = None
        hay_aliases = [a.lower() for a in item["aliases"]]
        if query in item["code"].lower() or compact in item["code"].lower():
            matched = "code"
        elif any(query in a or compact in a.replace(" ", "") for a in hay_aliases):
            matched = "alias"
        elif query in item["name"].lower():
            matched = "name"
        else:
            py = _pinyin(item["name"]) + "|" + "|".join(_pinyin(a) for a in item["aliases"])
            if compact and compact in py.replace("|", ""):
                matched = "pinyin"
        if matched:
            results.append({**item, "matched_on": matched})
        if len(results) >= limit:
            break
    return results


def etfs_for_index(index_code: str) -> list[str]:
    return [code for code, meta in CORE_ETFS.items() if meta["index_code"] == index_code]
