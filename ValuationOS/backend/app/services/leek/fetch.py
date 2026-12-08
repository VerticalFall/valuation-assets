# -*- coding: utf-8 -*-
"""韭菜指数数据采集层：多源、节流、缓存、降级。

产出与历史 raw.json 兼容的数据包：
    raw        = {idx, breadth, zt, zb, dt_tc, zt_hist, boards}
    etfs       = {code: {name, rows:[{date, close, amount, pct}]}}     # 16 只主对账 ETF
    stocks_key = {带前缀代码: {name, price, pct, high, low, amount(亿)}}
    boards_extra = {code: {name, pct, main, amt(亿)}}
    etf_spot   = {code: {name, price, pct, amount(元)}}               # 当日全市场 ETF 当行（含行业代理）

数据源（按优先级）
- 指数 30 日 K 线：ak.stock_zh_index_daily_em（主）→ ak.stock_zh_index_daily（新浪回退）
- 涨跌家数/跌停数：ak.stock_market_activity_legu（主，仅最新交易日）
- 涨停/炸板/跌停池：ak.stock_zt_pool_em / stock_zt_pool_zbgc_em / stock_zt_pool_dtgc_em
- 行业板块（49 个新浪行业）：ak.stock_sector_spot(indicator="新浪行业")
- ETF 行情：ak.fund_etf_category_sina（一次全表）；历史回填 ak.fund_etf_hist_sina
- 交易日历：calendar.py

工程约束
- host 级节流（同一数据源最小间隔 2.5s）+ 指数退避重试（3 次）；
- live 成功后落盘 data/cache/leek/{date}/；replay 只读本地缓存或库内历史（大土豆 data/{date}/），不触网；
- 任一数据集失败不中断整体采集，写入 meta.degraded，报告数据说明区必须展示。
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from ...config import DATA_DIR, get_settings
from . import calendar as trade_cal

CACHE_ROOT = DATA_DIR / "cache" / "leek"
ZT_LEDGER = DATA_DIR / "cache" / "zt_counts.json"

INDEX_SYMBOLS = {
    "上证指数": "sh000001",
    "深证成指": "sz399001",
    "创业板指": "sz399006",
    "科创50": "sh000688",
}

# 国家队 ETF 全网格对账（与历史报告一致的 16 只）
ETF_MAIN = [
    "159915", "588000", "512100", "510300", "510500", "510050", "518880", "588080",
    "512480", "512880", "159919", "510310", "510330", "512890", "512690", "512200",
]

# 风险偏好组：行业 ETF 代理（v4 允许组构成按当期声明替换）
ETF_GROUPS = {
    "attack": {"512000": "券商ETF", "512480": "半导体ETF", "512660": "军工ETF", "512400": "有色ETF"},
    "defense": {"512800": "银行ETF", "512690": "酒ETF", "159611": "电力ETF", "510880": "红利ETF"},
}

# 新浪行业（49 板块）关键词映射 —— ETF 代理不可得时的回退口径
SINA_SECTOR_GROUPS = {
    "attack": ["有色金属", "煤炭行业", "电子信息", "电子器件", "仪器仪表", "船舶制造", "飞机制造", "化工行业"],
    "defense": ["金融行业", "酿酒行业", "电力行业", "供水供气", "公路桥梁", "酒店旅游"],
}

ZT_HIST_BACKFILL_MAX = 10   # 首次运行时最多回补的历史涨停池个数（每次间隔 2.5s）


Progress = Callable[[str, str], None]


def _noop(stage: str, msg: str) -> None:  # pragma: no cover
    pass


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
        return None if f != f else f  # NaN
    except Exception:
        return None


def _int(v) -> int | None:
    f = _num(v)
    return None if f is None else int(f)


class HostThrottle:
    """数据源级节流：同一 host 两次请求间至少间隔 min_interval 秒。"""

    def __init__(self, min_interval: float = 2.5):
        self.min_interval = min_interval
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        now = time.monotonic()
        last = self._last.get(host, 0.0)
        if now - last < self.min_interval:
            time.sleep(self.min_interval - (now - last))
        self._last[host] = time.monotonic()


def with_retry(fn: Callable, attempts: int = 3, base_delay: float = 5.0):
    last_err: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as err:  # noqa: BLE001 - 需要兜底所有数据源异常
            last_err = err
            if i < attempts - 1:
                time.sleep(base_delay * (2 ** i))
    raise last_err  # type: ignore[misc]


# --------------------------------------------------------------------------
# 数据集级采集
# --------------------------------------------------------------------------
def fetch_indices(as_of: str, throttle: HostThrottle, degraded: list[dict]) -> dict:
    import akshare as ak

    out: dict[str, list[dict]] = {}
    for name, symbol in INDEX_SYMBOLS.items():
        source = "em"
        try:
            df = with_retry(lambda: (throttle.wait("em"), ak.stock_zh_index_daily_em(symbol=symbol))[1])
        except Exception:
            source = "sina"
            try:
                df = with_retry(lambda: (throttle.wait("sina"), ak.stock_zh_index_daily(symbol=symbol))[1])
            except Exception as err:
                raise RuntimeError(f"指数 {name} 采集失败（EM 与新浪均不可用）：{err}") from err
            degraded.append({"dataset": f"idx.{name}", "reason": "EM 失败，回退新浪（可能缺成交额）"})

        rows: list[dict] = []
        prev_close: float | None = None
        for r in df.itertuples(index=False):
            d = str(getattr(r, "date"))[:10]
            if d > as_of:
                continue
            close = _num(getattr(r, "close", None))
            amount = _num(getattr(r, "amount", None))
            pct = None
            if close is not None and prev_close:
                pct = round((close / prev_close - 1) * 100, 2)
            rows.append({
                "date": d,
                "open": _num(getattr(r, "open", None)),
                "close": close,
                "high": _num(getattr(r, "high", None)),
                "low": _num(getattr(r, "low", None)),
                "vol": _num(getattr(r, "volume", None)),
                "amount": amount,
                "pct": pct,
            })
            if close is not None:
                prev_close = close
        out[name] = rows[-30:]
    return out


def fetch_breadth(as_of: str, throttle: HostThrottle, degraded: list[dict]) -> dict:
    import akshare as ak

    df = with_retry(lambda: (throttle.wait("legu"), ak.stock_market_activity_legu())[1])
    kv = {str(getattr(r, "item", "")): getattr(r, "value", None) for r in df.itertuples(index=False)}
    stat_date = str(kv.get("统计日期", ""))[:10]
    if stat_date and stat_date != as_of:
        degraded.append({"dataset": "breadth", "reason": f"乐咕统计日期 {stat_date} 与目标 {as_of} 不一致"})
    up = int(_num(kv.get("上涨")) or 0)
    down = int(_num(kv.get("下跌")) or 0)
    flat = int(_num(kv.get("平盘")) or 0)
    halt = int(_num(kv.get("停牌")) or 0)
    limitdown = int(_num(kv.get("跌停")) or 0)
    if up + down == 0:
        raise RuntimeError("乐咕涨跌家数无效（全 0）")
    return {"up": up, "down": down, "flat": flat, "total": up + down + flat + halt, "limitdown": limitdown}


def _pool_records(df) -> list[dict]:
    pool: list[dict] = []
    for r in df.itertuples(index=False):
        code = str(getattr(r, "代码", "")).strip()
        market = 1 if code.startswith("6") else 0
        pool.append({
            "c": code,
            "m": market,
            "n": str(getattr(r, "名称", "")),
            "p": _num(getattr(r, "最新价", None)),
            "zdp": _num(getattr(r, "涨跌幅", None)),
            "amount": _num(getattr(r, "成交额", None)),
            "ltsz": _num(getattr(r, "流通市值", None)),
            "tshare": _num(getattr(r, "总市值", None)),
            "hs": _num(getattr(r, "换手率", None)),
            "lbc": _int(getattr(r, "连板数", None)),
            "fbt": str(getattr(r, "首次封板时间", "") or ""),
            "lbt": str(getattr(r, "最后封板时间", "") or ""),
            "fund": _num(getattr(r, "封板资金", None)),
            "zbc": _int(getattr(r, "炸板次数", None)) or 0,
            "hybk": str(getattr(r, "所属行业", "") or ""),
        })
    return pool


def fetch_pools(as_of: str, throttle: HostThrottle, degraded: list[dict]) -> tuple[dict, dict, int]:
    import akshare as ak

    date_arg = as_of.replace("-", "")

    zt_pool: list[dict] = []
    try:
        df = with_retry(lambda: (throttle.wait("em"), ak.stock_zt_pool_em(date=date_arg))[1])
        zt_pool = _pool_records(df)
    except Exception:
        degraded.append({"dataset": "zt", "reason": "涨停池采集失败"})

    zb_pool: list[dict] = []
    try:
        df = with_retry(lambda: (throttle.wait("em"), ak.stock_zt_pool_zbgc_em(date=date_arg))[1])
        zb_pool = _pool_records(df)
    except Exception:
        degraded.append({"dataset": "zb", "reason": "炸板池采集失败（恐贪将走降级口径）"})

    dt_tc = 0
    try:
        df = with_retry(lambda: (throttle.wait("em"), ak.stock_zt_pool_dtgc_em(date=date_arg))[1])
        dt_tc = len(df)
    except Exception:
        degraded.append({"dataset": "dt", "reason": "跌停池采集失败"})

    return {"tc": len(zt_pool), "pool": zt_pool}, {"tc": len(zb_pool), "pool": zb_pool}, dt_tc


def fetch_sector_boards(throttle: HostThrottle, degraded: list[dict]) -> dict:
    """新浪行业 49 板块 → boards_extra 形状（缺主力净流入，标记降级）。"""
    import akshare as ak

    try:
        df = with_retry(lambda: (throttle.wait("sina"), ak.stock_sector_spot(indicator="新浪行业"))[1])
    except Exception:
        degraded.append({"dataset": "boards", "reason": "新浪行业板块采集失败"})
        return {}
    out: dict[str, dict] = {}
    for r in df.itertuples(index=False):
        name = str(getattr(r, "板块", "") or "")
        if not name:
            continue
        amt = _num(getattr(r, "总成交额", None))
        out[f"SINA-{name}"] = {
            "name": name,
            "pct": _num(getattr(r, "涨跌幅", None)),
            "main": None,
            "amt": round(amt / 1e8, 2) if amt else None,
        }
    return out


def fetch_etf_spot(throttle: HostThrottle, degraded: list[dict]) -> dict:
    """新浪 ETF 全表一次拉取 → {code: {name, price, pct, amount}}（代码去 sh/sz 前缀）。"""
    import akshare as ak

    try:
        df = with_retry(lambda: (throttle.wait("sina"), ak.fund_etf_category_sina(symbol="ETF基金"))[1])
    except Exception:
        degraded.append({"dataset": "etf_spot", "reason": "ETF 全表采集失败"})
        return {}
    out: dict[str, dict] = {}
    for r in df.itertuples(index=False):
        raw_code = str(getattr(r, "代码", "") or "")
        code = raw_code[-6:] if len(raw_code) >= 8 else raw_code
        out[code] = {
            "name": str(getattr(r, "名称", "") or ""),
            "price": _num(getattr(r, "最新价", None)),
            "pct": _num(getattr(r, "涨跌幅", None)),
            "amount": _num(getattr(r, "成交额", None)),
        }
    return out


def _etf_code_cache_path(code: str) -> Path:
    return DATA_DIR / "cache" / "etf_hist" / f"{code}.json"


def _load_etf_hist(code: str) -> dict | None:
    p = _etf_code_cache_path(code)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_etf_hist(code: str, data: dict) -> None:
    p = _etf_code_cache_path(code)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def backfill_etf_hist(code: str, name: str, throttle: HostThrottle, degraded: list[dict], as_of: str) -> dict:
    """单只 ETF 历史回填（新浪日线，无成交额时用 close*volume 估算并标注）。"""
    import akshare as ak

    symbol = ("sh" if code.startswith(("5", "6")) else "sz") + code
    try:
        df = with_retry(lambda: (throttle.wait("sina"), ak.fund_etf_hist_sina(symbol=symbol))[1])
    except Exception:
        degraded.append({"dataset": f"etfs.{code}", "reason": "ETF 历史回填失败"})
        return {"name": name, "rows": []}
    rows: list[dict] = []
    prev_close: float | None = None
    for r in df.itertuples(index=False):
        d = str(getattr(r, "date"))[:10]
        if d > as_of:
            continue
        close = _num(getattr(r, "close", None))
        amount = _num(getattr(r, "amount", None))
        volume = _num(getattr(r, "volume", None))
        if amount is None and close is not None and volume is not None:
            amount = close * volume  # 粗估：份额 × 价格；报告侧标注来源为估算
        pct = round((close / prev_close - 1) * 100, 2) if (close is not None and prev_close) else None
        rows.append({"date": d, "close": close, "amount": amount, "pct": pct})
        if close is not None:
            prev_close = close
    data = {"name": name, "rows": rows[-30:]}
    _save_etf_hist(code, data)
    return data


def build_etfs(as_of: str, etf_spot: dict, throttle: HostThrottle, degraded: list[dict]) -> dict:
    """16 只主 ETF：本地历史 + 当日 spot 追加/更新。"""
    out: dict[str, dict] = {}
    for code in ETF_MAIN:
        hist = _load_etf_hist(code)
        if not hist or len(hist.get("rows", [])) < 20:
            spot = etf_spot.get(code)
            hist = backfill_etf_hist(code, (spot or {}).get("name", ""), throttle, degraded, as_of)
        spot = etf_spot.get(code)
        if spot and spot.get("pct") is not None:
            row = {"date": as_of, "close": spot.get("price"), "amount": spot.get("amount"), "pct": spot.get("pct")}
            rows = [r for r in hist.get("rows", []) if r.get("date") != as_of]
            rows.append(row)
            rows.sort(key=lambda x: x.get("date", ""))
            hist = {"name": spot.get("name") or hist.get("name", ""), "rows": rows[-30:]}
            _save_etf_hist(code, hist)
        out[code] = hist
    return out


def build_stocks_key(zt_pool: dict, zb_pool: dict) -> dict:
    """关键个股：涨停池 ∪ 炸板池按成交额取前 16（缺 high/low，报告侧不依赖）。"""
    merged: dict[str, dict] = {}
    for item in zt_pool.get("pool", []) + zb_pool.get("pool", []):
        code = str(item.get("c", ""))
        if not code:
            continue
        prefix = "sh" if code.startswith("6") else "sz"
        merged[prefix + code] = {
            "name": item.get("n", ""),
            "price": item.get("p"),
            "pct": item.get("zdp"),
            "high": None,
            "low": None,
            "amount": round((item.get("amount") or 0) / 1e8, 2),
        }
    top = sorted(merged.items(), key=lambda kv: kv[1]["amount"] or 0, reverse=True)[:16]
    return dict(top)


def update_zt_ledger(as_of: str, tc: int) -> None:
    ledger: dict[str, int] = {}
    if ZT_LEDGER.exists():
        try:
            ledger = json.loads(ZT_LEDGER.read_text(encoding="utf-8"))
        except Exception:
            ledger = {}
    ledger[as_of] = tc
    ZT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    ZT_LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def build_zt_hist(as_of: str, zt_tc: int, throttle: HostThrottle, degraded: list[dict]) -> list:
    """近 20 个交易日涨停家数：台账优先，缺日限量回补（≤ZT_HIST_BACKFILL_MAX），仍缺记 0。"""
    import akshare as ak

    ledger: dict[str, int] = {}
    if ZT_LEDGER.exists():
        try:
            ledger = json.loads(ZT_LEDGER.read_text(encoding="utf-8"))
        except Exception:
            ledger = {}
    ledger[as_of] = zt_tc

    days = trade_cal.recent_trading_days(20, as_of)
    missing = [d for d in days if d != as_of and d not in ledger]
    for d in missing[:ZT_HIST_BACKFILL_MAX]:
        try:
            df = with_retry(lambda dd=d: (throttle.wait("em"), ak.stock_zt_pool_em(date=dd.replace("-", "")))[1])
            ledger[d] = len(df) if df is not None else 0
        except Exception:
            degraded.append({"dataset": "zt_hist", "reason": f"{d} 涨停数回补失败，按 0 记录"})
            ledger[d] = 0
    if len(missing) > ZT_HIST_BACKFILL_MAX:
        degraded.append({"dataset": "zt_hist", "reason": f"历史涨停数缺口 {len(missing)} 天，超限量未回补"})

    ZT_LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return [[d, int(ledger.get(d, 0))] for d in days]


def risk_appetite_group_pct(bundle: dict) -> tuple[float | None, float | None, str]:
    """进攻组/防御组当日均涨幅（%）。优先级：ETF 代理 → 新浪行业关键词 → 不可得。"""
    etf_spot = bundle.get("etf_spot") or {}

    def _group_avg(group: dict[str, str]) -> tuple[float | None, int]:
        vals = [etf_spot[c]["pct"] for c in group if c in etf_spot and etf_spot[c].get("pct") is not None]
        return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)

    a_avg, a_n = _group_avg(ETF_GROUPS["attack"])
    d_avg, d_n = _group_avg(ETF_GROUPS["defense"])
    if a_n >= 2 and d_n >= 2:
        return a_avg, d_avg, "行业ETF代理"

    boards = bundle.get("boards_extra") or {}

    def _sector_avg(keywords: list[str]) -> tuple[float | None, int]:
        vals = [b["pct"] for b in boards.values()
                if b.get("pct") is not None and any(k in str(b.get("name", "")) for k in keywords)]
        return (sum(vals) / len(vals), len(vals)) if vals else (None, 0)

    a2, a2n = _sector_avg(SINA_SECTOR_GROUPS["attack"])
    d2, d2n = _sector_avg(SINA_SECTOR_GROUPS["defense"])
    if a2n >= 2 and d2n >= 2:
        return a2, d2, "新浪行业关键词组"
    return None, None, "组涨幅不可得"


# --------------------------------------------------------------------------
# Bundle 组装 / 缓存 / 重放
# --------------------------------------------------------------------------
def cache_dir_for(as_of: str) -> Path:
    return CACHE_ROOT / as_of


def save_bundle(as_of: str, bundle: dict) -> Path:
    d = cache_dir_for(as_of)
    d.mkdir(parents=True, exist_ok=True)
    (d / "raw.json").write_text(json.dumps(bundle["raw"], ensure_ascii=False), encoding="utf-8")
    (d / "etfs.json").write_text(json.dumps(bundle["etfs"], ensure_ascii=False), encoding="utf-8")
    (d / "stocks_key.json").write_text(json.dumps(bundle["stocks_key"], ensure_ascii=False), encoding="utf-8")
    (d / "boards_extra.json").write_text(json.dumps(bundle["boards_extra"], ensure_ascii=False), encoding="utf-8")
    (d / "etf_spot.json").write_text(json.dumps(bundle.get("etf_spot", {}), ensure_ascii=False), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps(bundle["meta"], ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def load_bundle(as_of: str) -> dict | None:
    """回放/复用：本地缓存优先，其次库内历史（大土豆 data/{date}/）。"""
    candidates = [cache_dir_for(as_of)]
    settings = get_settings()
    candidates.append(settings.leek_spec_dir / "data" / as_of)

    for d in candidates:
        raw_path = d / "raw.json"
        if not raw_path.exists():
            continue
        meta = {}
        meta_path = d / "meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        bundle = {
            "raw": json.loads(raw_path.read_text(encoding="utf-8")),
            "etfs": _read_json(d / "etfs.json", {}),
            "stocks_key": _read_json(d / "stocks_key.json", {}),
            "boards_extra": _read_json(d / "boards_extra.json", {}),
            "etf_spot": _read_json(d / "etf_spot.json", {}),
            "meta": {"mode": "replay", **meta, "as_of": as_of, "cache_hit": True, "source_dir": str(d)},
        }
        return bundle
    return None


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def collect(
    as_of: str,
    *,
    replay: bool = False,
    force: bool = False,
    progress: Progress | None = None,
) -> dict:
    """采集（或回放）某交易日完整数据包。replay=True 时绝不触网。"""
    progress = progress or _noop
    d = date.fromisoformat(as_of)
    if not trade_cal.is_trading_day(d):
        raise ValueError(f"{as_of} 不是交易日")

    if replay:
        bundle = load_bundle(as_of)
        if bundle is None:
            raise FileNotFoundError(f"{as_of} 无缓存/历史数据可回放；请先 live 采集或确认库内 data/{as_of}/ 存在")
        bundle["meta"]["mode"] = "replay"
        progress("load", f"回放数据：{bundle['meta'].get('source_dir', '')}")
        return bundle

    if not force:
        cached = load_bundle(as_of)
        if cached:
            progress("load", f"命中当日缓存：{cached['meta'].get('source_dir', '')}")
            return cached

    throttle = HostThrottle(2.5)
    degraded: list[dict] = []
    sources: dict[str, str] = {}

    progress("indices", "采集指数 30 日 K 线")
    idx = fetch_indices(as_of, throttle, degraded)
    sources["idx"] = "em"
    progress("breadth", "采集涨跌家数")
    breadth = fetch_breadth(as_of, throttle, degraded)
    sources["breadth"] = "legu"
    progress("pools", "采集涨停/炸板/跌停池")
    zt, zb, dt_tc = fetch_pools(as_of, throttle, degraded)
    sources["pools"] = "em"
    progress("sectors", "采集行业板块")
    boards_extra = fetch_sector_boards(throttle, degraded)
    sources["boards"] = "sina"
    progress("etf", "采集 ETF 全表并更新历史")
    etf_spot = fetch_etf_spot(throttle, degraded)
    etfs = build_etfs(as_of, etf_spot, throttle, degraded)
    sources["etfs"] = "sina"
    progress("zt_hist", "维护涨停家数台账")
    zt_hist = build_zt_hist(as_of, zt["tc"], throttle, degraded)
    update_zt_ledger(as_of, zt["tc"])

    raw = {
        "idx": idx,
        "breadth": breadth,
        "zt": zt,
        "zb": zb,
        "dt_tc": dt_tc,
        "zt_hist": zt_hist,
        "boards": [],
    }
    bundle = {
        "raw": raw,
        "etfs": etfs,
        "stocks_key": build_stocks_key(zt, zb),
        "boards_extra": boards_extra,
        "etf_spot": etf_spot,
        "meta": {
            "as_of": as_of,
            "mode": "live",
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "sources": sources,
            "degraded": degraded,
            "etf_groups": ETF_GROUPS,
        },
    }
    save_bundle(as_of, bundle)
    progress("done", f"数据包已落盘：{cache_dir_for(as_of)}")
    return bundle
