# -*- coding: utf-8 -*-
"""akshare 薄包装（银行数据源）：每个调用都有超时 + 有限重试 + 退避。

- akshare 仅在调用时延迟导入（不在模块导入期触网/加载），测试可 monkeypatch 本模块函数；
- 所有函数返回纯 Python 字典/列表（已做数值/日期清洗：NaN/空 → None，不写 0）；
- 失败抛 ``FetchError``，由刷新编排层捕获并降级为 stale/缺失，不拖垮整页。

数据源（详见 docs/product-loop/20261225-175822/bank-data-validation.md）：
- A 股行情：腾讯 `stock_zh_a_spot_tx`（主，含最新价/PB/PE_TTM/总市值）→ 东财 `stock_zh_a_spot_em`（备）
- 港股行情：新浪 `stock_hk_spot_sina`（含日期时间）；A+H 备源 `stock_zh_ah_spot_tx`
- A 股财务：东财 `stock_financial_analysis_indicator_em(按报告期)`（含不良率/拨备/CET1/净息差）
- A 股分红：巨潮 `stock_dividend_cninfo`（按 `报告时间` 财年归集）
- 港股财务：东财 `stock_financial_hk_analysis_indicator_em(报告期)`
- 港股分红：东财 `stock_hk_dividend_payout_em`（文本解析港元每股派息）
- 历史 PB/PE、港股总市值：百度 `stock_zh_valuation_baidu` / `stock_hk_valuation_baidu`
- 汇率：中国外汇交易中心 `fx_spot_quote`（HKD/CNY 中价）
"""
from __future__ import annotations

import math
import re
import threading
import time
from datetime import date, datetime

CALL_TIMEOUT = 40.0        # 单次 akshare 调用默认硬超时（秒）
CALL_RETRIES = 2           # 默认总尝试次数（1 次重试）
BACKOFF_SECONDS = 0.8      # 重试前退避基数（线性）
THROTTLE_SECONDS = 0.15    # 逐只调用之间的节流（刷新层调用前 sleep；测试置 0）

_sleep = time.sleep


class FetchError(RuntimeError):
    """单个数据源调用失败（已用尽重试/超时/空结果）。"""


def _ak():
    import akshare as ak  # 延迟导入：避免 import 期耗时，测试可完全离线
    return ak


# ---------------------------------------------------------------------------
# 超时 + 重试
# ---------------------------------------------------------------------------
def _run_with_timeout(fn, args: tuple, kwargs: dict, timeout: float):
    box: dict = {}

    def _target() -> None:
        try:
            box["value"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - 透传给调用线程
            box["error"] = exc

    worker = threading.Thread(target=_target, daemon=True, name="bank-ak-call")
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError(f"超过 {timeout:g}s 未返回")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _call(fn, *args, label: str = "akshare", timeout: float | None = None,
          retries: int | None = None, **kwargs):
    """调用 fn(*args, **kwargs)，带超时与有限重试；失败抛 FetchError。"""
    timeout = CALL_TIMEOUT if timeout is None else float(timeout)
    retries = CALL_RETRIES if retries is None else max(1, int(retries))
    last: BaseException | None = None
    for attempt in range(1, retries + 1):
        try:
            return _run_with_timeout(fn, args, kwargs, timeout)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                _sleep(BACKOFF_SECONDS * attempt)
    raise FetchError(f"{label} 失败（尝试 {retries} 次）：{type(last).__name__}: {last}")


# ---------------------------------------------------------------------------
# 清洗工具
# ---------------------------------------------------------------------------
def _num(v) -> float | None:
    """转有限 float；None/NaN/inf/'-'/''/非数值 → None（绝不返回 0 兜底）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        if s in ("", "-", "--", "nan", "None", "null", "NaN"):
            return None
        v = s
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _text(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if s in ("", "-", "--", "nan", "None", "null", "NaT"):
        return None
    return s


def _date10(v) -> str | None:
    """归一为 YYYY-MM-DD；无法识别 → None。"""
    if v is None:
        return None
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if not m:
        return None
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _pct(v) -> float | None:
    """百分比数值（如 13.44）→ 小数（0.1344）；缺失 → None。"""
    n = _num(v)
    return None if n is None else n / 100.0


def _round(v, nd: int = 6):
    return None if v is None else round(float(v), nd)


def _records(df) -> list[dict]:
    if df is None:
        return []
    try:
        if len(df) == 0:
            return []
        return df.to_dict("records")
    except Exception:  # noqa: BLE001 - 非 DataFrame 形状
        return []


# ---------------------------------------------------------------------------
# A 股行情快照
# ---------------------------------------------------------------------------
def _a_spot_tx() -> dict:
    ak = _ak()
    df = _call(ak.stock_zh_a_spot_tx, label="腾讯 A 股快照", retries=1, timeout=60)
    out: dict[str, dict] = {}
    for rec in _records(df):
        raw = str(rec.get("code") or "").strip().lower()
        code = raw[2:] if raw[:2] in ("sh", "sz", "bj") else raw
        if not code:
            continue
        mcap = _num(rec.get("zsz"))
        out[code] = {
            "code": code, "name": _text(rec.get("name")),
            "price": _num(rec.get("zxj")), "pb": _num(rec.get("pn")),
            "pe": _num(rec.get("pe_ttm")), "pe_kind": "ttm",
            "market_cap": None if mcap is None else mcap * 1e8,  # 亿元 → 元
            "pb_kind": "vendor",
        }
    if not out:
        raise FetchError("腾讯 A 股快照为空")
    return out


def _a_spot_em() -> dict:
    ak = _ak()
    df = _call(ak.stock_zh_a_spot_em, label="东财 A 股快照", retries=1, timeout=60)
    out: dict[str, dict] = {}
    for rec in _records(df):
        code = str(rec.get("代码") or "").strip()
        if not code:
            continue
        out[code.zfill(6) if code.isdigit() else code] = {
            "code": code, "name": _text(rec.get("名称")),
            "price": _num(rec.get("最新价")), "pb": _num(rec.get("市净率")),
            "pe": _num(rec.get("市盈率-动态")), "pe_kind": "dynamic",
            "market_cap": _num(rec.get("总市值")),
            "pb_kind": "vendor",
        }
    if not out:
        raise FetchError("东财 A 股快照为空")
    return out


def fetch_a_spot() -> dict:
    """A 股全市场快照 → {"source": "tencent"|"eastmoney", "rows": {code: {...}}}。

    主源腾讯（当前可用、含 PE_TTM）；备源东财（当前 IP 被 push2 限流，失败即降级不重试）。
    """
    errors: list[str] = []
    for source, fn in (("tencent", _a_spot_tx), ("eastmoney", _a_spot_em)):
        try:
            rows = fn()
            if rows:
                return {"source": source, "rows": rows}
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}: {exc}")
    raise FetchError("A 股行情快照失败：" + "；".join(errors))


# ---------------------------------------------------------------------------
# 港股行情快照
# ---------------------------------------------------------------------------
def _norm_hk_code(v) -> str:
    s = str(v or "").strip()
    if s.upper().endswith(".HK"):
        s = s[:-3]
    return s.zfill(5) if s.isdigit() else s


def _parse_sina_ts(ts) -> str | None:
    m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})", str(ts or "").strip())
    if not m:
        return None
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def fetch_hk_spot() -> dict:
    """港股全市场快照（新浪）→ {code: {name, price, price_date}}。"""
    ak = _ak()
    df = _call(ak.stock_hk_spot_sina, label="新浪港股快照", retries=1, timeout=60)
    out: dict[str, dict] = {}
    for rec in _records(df):
        code = _norm_hk_code(rec.get("代码"))
        price = _num(rec.get("最新价"))
        if not code or price is None or price <= 0:
            continue
        out[code] = {
            "code": code, "name": _text(rec.get("中文名称")),
            "price": price, "price_date": _parse_sina_ts(rec.get("日期时间")),
        }
    if not out:
        raise FetchError("新浪港股快照为空")
    return out


def fetch_hk_ah_spot() -> dict:
    """腾讯 A+H 的 H 股价格（备源，仅 A+H 标的；无日期字段）→ {code: {name, price}}。"""
    ak = _ak()
    df = _call(ak.stock_zh_ah_spot_tx, label="腾讯 A+H 快照", retries=1, timeout=60)
    out: dict[str, dict] = {}
    for rec in _records(df):
        code = _norm_hk_code(rec.get("代码"))
        price = _num(rec.get("最新价"))
        if not code or price is None or price <= 0:
            continue
        out[code] = {"code": code, "name": _text(rec.get("名称")), "price": price}
    if not out:
        raise FetchError("腾讯 A+H 快照为空")
    return out


# ---------------------------------------------------------------------------
# 汇率（CFETS）
# ---------------------------------------------------------------------------
def fetch_fx() -> dict:
    """CFETS 人民币外汇即期报价 → {"HKD/CNY": mid, "USD/CNY": mid}；缺 HKD/CNY 抛错。"""
    ak = _ak()
    df = _call(ak.fx_spot_quote, label="CFETS 即期报价", retries=1, timeout=30)
    out: dict[str, float] = {}
    for rec in _records(df):
        pair = str(rec.get("货币对") or "").strip().upper()
        if pair not in ("HKD/CNY", "USD/CNY"):
            continue
        bid, ask = _num(rec.get("买报价")), _num(rec.get("卖报价"))
        if bid and ask and bid > 0 and ask > 0:
            out[pair] = (bid + ask) / 2.0
    if "HKD/CNY" not in out:
        raise FetchError("CFETS 未返回 HKD/CNY 报价")
    return out


# ---------------------------------------------------------------------------
# A 股财务指标（东财，按报告期）
# ---------------------------------------------------------------------------
def _a_symbol(code: str) -> str:
    c = str(code).zfill(6)
    return f"{c}.SH" if c[0] in ("6", "9") else (f"{c}.BJ" if c[0] in ("4", "8") else f"{c}.SZ")


def _report_year(period: str | None) -> str:
    return (period or "")[:4]


def fetch_a_financial(code: str) -> dict:
    """A 股财务指标（最新报告期 + 最新年报）→ 纯字典；含银行专项质量指标。"""
    ak = _ak()
    symbol = _a_symbol(code)
    df = _call(ak.stock_financial_analysis_indicator_em, symbol=symbol, indicator="按报告期",
               label=f"{code} A股财务指标", retries=2, timeout=45)
    records = [r for r in _records(df) if _date10(r.get("REPORT_DATE"))]
    if not records:
        raise FetchError(f"{code} A 股财务指标为空（symbol={symbol}）")
    records.sort(key=lambda r: _date10(r.get("REPORT_DATE")) or "", reverse=True)
    latest = records[0]
    annual = next((r for r in records
                   if (_text(r.get("REPORT_TYPE")) or "") == "年报"
                   or (_date10(r.get("REPORT_DATE")) or "")[5:] == "12-31"), None)

    rp = _date10(latest.get("REPORT_DATE"))
    ap = _date10(annual.get("REPORT_DATE")) if annual else None
    roe = _pct(annual.get("ROEJQ")) if annual else None
    roe_latest = _pct(latest.get("ROEJQ"))
    label_latest = _text(latest.get("REPORT_DATE_NAME")) or rp or ""
    return {
        "name": _text(latest.get("SECURITY_NAME_ABBR")),
        "fin_currency": "CNY",
        "report_period": rp,
        "disclosure_date": _date10(latest.get("NOTICE_DATE")),
        "annual_report_period": ap,
        "annual_disclosure_date": _date10(annual.get("NOTICE_DATE")) if annual else None,
        "bps": _num(latest.get("BPS")),
        "eps": _num(latest.get("EPSJB")),
        "eps_ttm": None,  # 东财 A 股指标接口无 TTM EPS 字段（不推算）
        "eps_annual": _num(annual.get("EPSJB")) if annual else None,
        "roe": _round(roe),
        "roe_basis": (f"加权ROE·{_report_year(ap)}年报（ROEJQ，报告值，需可持续化）"
                      if roe is not None else None),
        "roe_latest": _round(roe_latest),
        "roe_latest_basis": (f"加权ROE·{label_latest}（期间累计，未年化）"
                             if roe_latest is not None else None),
        # 银行专项质量指标（最新报告期）：缺失 → None（不写 0）
        "npl_ratio": _num(latest.get("NONPERLOAN")),
        "provision_coverage": _num(latest.get("BLDKBBL")),
        "cet1": _num(latest.get("HXYJBCZL")),
        "nim": _num(latest.get("NET_INTEREST_MARGIN")),
        "capital_adequacy": _num(latest.get("NEWCAPITALADER")),
        "tier1": _num(latest.get("FIRST_ADEQUACY_RATIO")),
        "quality_period": rp,
        "source": {
            "interface": "stock_financial_analysis_indicator_em",
            "symbol": symbol, "indicator": "按报告期",
            "report_period": rp, "annual_report_period": ap,
        },
    }


# ---------------------------------------------------------------------------
# A 股分红（巨潮，按报告时间归集财年）
# ---------------------------------------------------------------------------
def fetch_a_dividend(code: str) -> dict:
    """最新完整年度 DPS（元/股）= 该财年全部派息（中期+年度）之和。

    `stock_dividend_cninfo` 的 `报告时间` 如“2025年报/2025半年报”；`派息比例` 为每 10 股。
    """
    ak = _ak()
    df = _call(ak.stock_dividend_cninfo, symbol=code, label=f"{code} 分红（巨潮）",
               retries=2, timeout=45)
    comps: list[dict] = []
    for rec in _records(df):
        report = _text(rec.get("报告时间")) or ""
        m = re.match(r"^(\d{4})", report)
        if not m:
            continue
        kind = _text(rec.get("分红类型")) or ""
        if "股改" in kind:
            continue
        per10 = _num(rec.get("派息比例"))
        if per10 is None or per10 <= 0:
            continue
        comps.append({"fy": int(m.group(1)), "report": report, "type": kind,
                      "dps": round(per10 / 10.0, 6)})
    annual_fys = {c["fy"] for c in comps
                  if "年报" in c["report"] and "半年" not in c["report"]}
    out = {"fiscal_year": None, "dps": None, "components": [],
           "source": {"interface": "stock_dividend_cninfo", "symbol": code}}
    if not annual_fys:
        return out
    fy = max(annual_fys)
    rows = [c for c in comps if c["fy"] == fy]
    out.update(fiscal_year=fy, dps=round(sum(c["dps"] for c in rows), 6),
               components=rows)
    out["source"]["fiscal_year"] = fy
    return out


# ---------------------------------------------------------------------------
# 港股财务指标（东财，报告期）
# ---------------------------------------------------------------------------
def _hk_value_currency(text: str | None) -> str:
    """EM 港股指标计值币种：人民币财报按 CNY 列示，其余（港元/美元行）数值均按 HKD 列示。"""
    return "CNY" if (text and "人民币" in text) else "HKD"


def fetch_hk_financial(code: str) -> dict:
    """港股主要财务指标（最新报告期 + 最新年报）→ 纯字典（无质量指标/披露日）。"""
    ak = _ak()
    df = _call(ak.stock_financial_hk_analysis_indicator_em, symbol=code, indicator="报告期",
               label=f"{code} 港股财务指标", retries=2, timeout=45)
    records = [r for r in _records(df) if _date10(r.get("REPORT_DATE"))]
    if not records:
        raise FetchError(f"{code} 港股财务指标为空")
    records.sort(key=lambda r: _date10(r.get("REPORT_DATE")) or "", reverse=True)
    latest = records[0]
    annual = next((r for r in records
                   if str(r.get("DATE_TYPE_CODE") or "").strip() == "001"
                   or (_date10(r.get("REPORT_DATE")) or "")[5:] == "12-31"), None)

    rp = _date10(latest.get("REPORT_DATE"))
    ap = _date10(annual.get("REPORT_DATE")) if annual else None
    cur_text = _text(latest.get("CURRENCY")) or (_text(annual.get("CURRENCY")) if annual else None)
    annual_cur_text = _text(annual.get("CURRENCY")) if annual else None
    fin_currency = _hk_value_currency(cur_text or annual_cur_text)
    roe = _pct(annual.get("ROE_AVG")) if annual else None
    roe_latest = _pct(latest.get("ROE_AVG"))
    return {
        "name": _text(latest.get("SECURITY_NAME_ABBR")),
        "fin_currency": fin_currency,
        "currency_text": cur_text,
        "annual_currency_text": annual_cur_text,
        "report_period": rp,
        "disclosure_date": None,  # EM 港股主要指标无公告日（未获取，不推测）
        "annual_report_period": ap,
        "annual_disclosure_date": None,
        "bps": _num(latest.get("BPS")),
        "eps": _num(latest.get("BASIC_EPS")),
        "eps_ttm": _num(latest.get("EPS_TTM")),
        "eps_annual": _num(annual.get("BASIC_EPS")) if annual else None,
        "roe": _round(roe),
        "roe_basis": (f"平均ROE·{_report_year(ap)}年报（ROE_AVG，报告值，需可持续化）"
                      if roe is not None else None),
        "roe_latest": _round(roe_latest),
        "roe_latest_basis": (f"平均ROE·{rp}（期间未年化）"
                             if roe_latest is not None else None),
        # 港股主要指标接口无不良率/拨备覆盖率/CET1/净息差 → 未获取（None，不猜）
        "npl_ratio": None, "provision_coverage": None, "cet1": None, "nim": None,
        "capital_adequacy": None, "tier1": None,
        "quality_period": None,
        "source": {
            "interface": "stock_financial_hk_analysis_indicator_em",
            "symbol": code, "indicator": "报告期",
            "report_period": rp, "annual_report_period": ap,
            "currency_text": cur_text,
        },
    }


# ---------------------------------------------------------------------------
# 港股分红（东财，文本解析港元每股派息）
# ---------------------------------------------------------------------------
_HKD_RE = re.compile(r"港[元币]\s*([0-9]+(?:\.[0-9]+)?)\s*元")
_FINAL_TYPES = ("年度", "四季度", "末期", "年终")


def parse_hkd_amount(plan: str | None) -> float | None:
    """从分红方案文本取港元每股派息；无港元金额 → None。"""
    m = _HKD_RE.search(plan or "")
    return float(m.group(1)) if m else None


def fetch_hk_dividend(code: str) -> dict:
    """最新完整年度 DPS（HKD/股）= 最新含‘年度/四季度/末期/年终’分配财年的全部派息（港元）之和。"""
    ak = _ak()
    df = _call(ak.stock_hk_dividend_payout_em, symbol=code, label=f"{code} 港股分红",
               retries=2, timeout=45)
    comps: list[dict] = []
    for rec in _records(df):
        fy_n = _num(rec.get("财政年度"))
        if fy_n is None:
            continue
        plan = _text(rec.get("分红方案")) or ""
        comps.append({
            "fy": int(fy_n), "type": _text(rec.get("分配类型")) or "",
            "plan": plan, "dps": parse_hkd_amount(plan),
            "ex_date": _date10(rec.get("除净日")),
        })
    final_fys = sorted({c["fy"] for c in comps
                        if any(k in c["type"] for k in _FINAL_TYPES)})
    out = {"fiscal_year": None, "dps": None, "components": [], "note": None,
           "has_special": False,
           "source": {"interface": "stock_hk_dividend_payout_em", "symbol": code}}
    for fy in reversed(final_fys):
        rows = [c for c in comps if c["fy"] == fy]
        if rows and all(c["dps"] is not None for c in rows):
            out.update(fiscal_year=fy,
                       dps=round(sum(c["dps"] for c in rows), 6),
                       components=rows,
                       has_special=any("特别" in c["type"] for c in rows))
            out["source"]["fiscal_year"] = fy
            return out
        out["note"] = f"财年 {fy} 存在无法解析港元金额的派息行，回退上一年度"
    if final_fys:
        out["note"] = "无完整可解析的年度派息记录"
    return out


# ---------------------------------------------------------------------------
# 历史 PB / PE（百度股市通）与港股总市值
# ---------------------------------------------------------------------------
def fetch_valuation_history(market: str, code: str) -> list[dict]:
    """近五年市净率 + 市盈率(TTM) 日序列 → [{date, pb, pe}]（按日期升序，NaN 丢弃）。"""
    ak = _ak()
    if market == "CN":
        pb_df = _call(lambda: ak.stock_zh_valuation_baidu(
            symbol=code, indicator="市净率", period="近五年"),
            label=f"{code} 历史PB", retries=2, timeout=40)
        pe_df = _call(lambda: ak.stock_zh_valuation_baidu(
            symbol=code, indicator="市盈率(TTM)", period="近五年"),
            label=f"{code} 历史PE", retries=2, timeout=40)
    elif market == "HK":
        pb_df = _call(lambda: ak.stock_hk_valuation_baidu(
            symbol=code, indicator="市净率", period="近五年"),
            label=f"{code} 历史PB", retries=2, timeout=40)
        pe_df = _call(lambda: ak.stock_hk_valuation_baidu(
            symbol=code, indicator="市盈率(TTM)", period="近五年"),
            label=f"{code} 历史PE", retries=2, timeout=40)
    else:
        raise FetchError(f"历史估值仅支持 CN/HK：{market}")
    series: dict[str, dict] = {}
    for rec in _records(pb_df):
        d = _date10(rec.get("date"))
        v = _num(rec.get("value"))
        if d and v is not None and v > 0:
            series.setdefault(d, {"date": d, "pb": None, "pe": None})["pb"] = v
    for rec in _records(pe_df):
        d = _date10(rec.get("date"))
        v = _num(rec.get("value"))
        if d and v is not None:
            series.setdefault(d, {"date": d, "pb": None, "pe": None})["pe"] = v
    rows = [series[d] for d in sorted(series)]
    if not rows:
        raise FetchError(f"{code} 历史估值为空")
    return rows


def fetch_hk_market_cap(code: str) -> dict:
    """港股总市值（百度，近一年末行，单位：亿 HKD → 转为 HKD 元）。"""
    ak = _ak()
    df = _call(lambda: ak.stock_hk_valuation_baidu(
        symbol=code, indicator="总市值", period="近一年"),
        label=f"{code} 港股总市值", retries=2, timeout=40)
    last = None
    for rec in _records(df):
        d = _date10(rec.get("date"))
        v = _num(rec.get("value"))
        if d and v is not None and v > 0:
            last = (d, v)
    if last is None:
        raise FetchError(f"{code} 港股总市值为空")
    return {"market_cap": last[1] * 1e8, "date": last[0]}
