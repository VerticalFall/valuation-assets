# -*- coding: utf-8 -*-
"""韭菜指数数据采集层：多源、节流、缓存、降级。

产出与历史 raw.json 兼容的数据包：
    raw        = {idx, breadth, zt, zb, dt_tc, dt, zt_hist, boards}
    etfs       = {code: {name, rows:[{date, close, amount, pct}]}}     # 16 只主对账 ETF
    stocks_key = {带前缀代码: {name, price, pct, high, low, amount(亿)}}
    boards_extra = {code: {name, pct, main(亿), amt(亿)[, up, down, lead, lead_pct]}}
    etf_spot   = {code: {name, price, pct, amount(元)}}               # 当日全市场 ETF 当行（含行业代理）
    news       = [{title, time, source}]                              # 当日 09:00–16:00 关键词快讯
    timeline   = {title, note, rows, tail30, ...} | None              # Sina 5 分钟 K 线尾盘时间轴

数据源（按优先级）
- 指数 30 日 K 线：index_zh_daily_tx（腾讯，含成交额，主）→ 腾讯行情快照 qt.gtimg.cn（校验日期=as_of、
  时间≥15:00，仅补齐当日行，标“收盘快照”）→ index_zh_daily_sina（新浪，仅收盘校验/close-only 兜底）
  → index_zh_daily_em（东财，移出主链、置最后，受指数域熔断器保护）
- 涨跌家数/涨停/跌停：ak.stock_market_activity_legu（主，仅最新交易日；涨停/真实涨停/跌停/真实跌停写入 raw）
- 涨停/炸板/跌停池：ak.stock_zt_pool_em / stock_zt_pool_zbgc_em / stock_zt_pool_dtgc_em
- 行业板块：同花顺 90 行业 ak.stock_board_industry_summary_ths（含净流入/领涨股，主）
  → 新浪 49 行业 ak.stock_sector_spot(indicator="新浪行业")（回退，分类较旧）
- 快讯：财联社 ak.stock_news_global_cls → 东财 ak.stock_news_global_em → 财新 ak.stock_news_main_cx
- 尾盘时间轴：Sina 5 分钟 K 线 ak.stock_zh_a_hist_min_sina（指数/ETF）
- ETF 行情：ak.fund_etf_category_sina（一次全表）；历史回填 ak.fund_etf_hist_sina
- 交易日历：calendar.py

数据可靠性（2026-12 硬化）
- 每条指数序列必须包含 as_of；无 as_of 不冒充当天，标记并降级，meta.sources["idx.<名称>"] 记录实际来源；
- 腾讯日K 当日行缺失/无成交额时，用腾讯行情快照补齐当日行：快照日期必须=as_of 且时间≥15:00，
  行内标 snapshot=True，来源记 tx_snapshot，报告标“收盘快照”，绝不冒充日线；
- 双源校验：close 差异≤0.1%、amount 差异≤0.5%；超差写 degraded 并记录在 meta.idx；
- 涨停台账只写可验证值：成功抓到池才写（含 0），失败/空池→null（missing），绝不写 0 污染均值；
- 涨停/跌停计数：东财池（push2ex）与乐咕双源对账；0 仅在双源一致时确认；池失败时乐咕家数兜底，
  报告标 degraded；跌停按乐咕“跌停”口径展示（东财池仅校验），缺失一律显示“—（缺）”；
- ETF 质量要求主 ETF 存在 as_of 当日行，缺失明确标 stale，不能只判断 bool(etfs)；
- 东财熔断按域隔离：push2his（指数）、push2ex（池/历史）、快讯各用独立 EmCircuitBreaker，
  指数失败不连坐池/新闻；池域熔断写跨 run 冷却文件（默认 10 分钟），冷却期内不重复触达；
- bundle.meta.quality 汇总关键数据集完整性（布尔/覆盖率/来源），关键缺失 → 报告不得 succeeded。

工程约束
- host 级节流（同一数据源最小间隔 2.5s）+ 指数退避重试（3 次）；
- live 成功后落盘 data/cache/leek/{date}/；replay 只读本地缓存或库内历史（library/韭菜指数-v4（可直接跑）/data/{date}/），不触网；
- 任一数据集失败不中断整体采集，写入 meta.degraded，报告数据说明区必须展示。
"""
from __future__ import annotations

import json
import re
import shutil
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from ...config import DATA_DIR, get_settings
from . import calendar as trade_cal

CACHE_ROOT = DATA_DIR / "cache" / "leek"
ZT_LEDGER = DATA_DIR / "cache" / "zt_counts.json"
POOL_COOLDOWN_FILE = DATA_DIR / "cache" / "leek" / "pool_cooldown.json"
POOL_COOLDOWN_S = 600.0  # 池域（push2ex）限流后的跨 run 冷却时间（秒）

TZ = ZoneInfo("Asia/Shanghai")

# 腾讯行情快照（收盘快照，非日线）：一次请求拿四个指数
TX_SNAPSHOT_URL = "https://qt.gtimg.cn/q="
TX_SNAPSHOT_MIN_TIME = "15:00:00"  # 快照时间早于 15:00 不得冒充收盘
CLOSE_DIFF_MAX_PCT = 0.1           # 双源收盘价允许差异（%）
AMOUNT_DIFF_MAX_PCT = 0.5          # 双源成交额允许差异（%）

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

ZT_HIST_WINDOW = 20          # 涨停均值窗口（交易日）
ZT_HIST_MIN_COVERAGE = 12    # 有效值覆盖下限，低于则赚钱效应降级
ZT_HIST_REPAIR_MAX = 20      # 单次运行最多尝试修复的历史日期数（每次间隔 2.5s）
INDEX_LOOKBACK_DAYS = 90     # 指数取数窗口（天）

# 财联社/东财/财新快讯：只保留当日盘中 09:00–16:00 的市场/行业关键词条目
NEWS_MAX_ITEMS = 20
NEWS_HOUR_WINDOW = ("09:00", "16:00")
NEWS_KEYWORDS = [
    "指数", "A股", "a股", "板块", "行业", "涨停", "跌停", "成交额", "两市",
    "央行", "政策", "证监会", "外资", "北向", "基金", "ETF", "券商", "银行",
    "科技", "半导体", "芯片", "新能源", "消费", "医药", "航天", "军工",
    "地产", "房地产", "汇率", "降准", "降息", "LPR", "国债", "港股", "美股",
    "旅游", "消费", "出口", "关税",
]

# 尾盘时间轴：Sina 5 分钟 K 线关键时点；少于 6 个点不生成（宁缺勿造）
TIMELINE_POINTS = ["09:35", "10:00", "10:30", "11:30", "13:05", "14:00", "14:30", "15:00"]
TIMELINE_MIN_POINTS = 6
TIMELINE_SYMBOLS = [("上证指数", "sh000001"), ("深证成指", "sz399001"), ("沪深300ETF", "sh510300")]
TIMELINE_TAIL_START = "14:30"   # 尾盘 30 分钟（14:30–15:00）成交占比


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


class EmCircuitBreaker:
    """东财（push2）熔断器：单次 collect run 内共享，run 结束即丢弃（绝不跨 run 保留）。

    - 捕获 Push2RateLimitError / 限流文案 → 立即熔断；
    - RemoteDisconnected / Connection aborted 连续失败 ≥2 次 → 熔断；
    - 其他偶发失败（普通网络错误）不熔断，保留逐日机会式修复能力；
    - 熔断后本次运行后续 EM 调用直接 allow()=False，由调用方走腾讯/新浪/其他回退。
    """

    def __init__(self, trip_after_disconnects: int = 2):
        self.trip_after_disconnects = trip_after_disconnects
        self.tripped = False
        self.reason = ""
        self.skipped = 0
        self.consecutive_failures = 0
        self.consecutive_disconnects = 0

    def allow(self) -> bool:
        if self.tripped:
            self.skipped += 1
            return False
        return True

    def success(self) -> None:
        self.consecutive_failures = 0
        self.consecutive_disconnects = 0

    def failure(self, err: Exception) -> bool:
        """记录一次 EM 失败；返回当前是否已熔断。"""
        self.consecutive_failures += 1
        msg = f"{type(err).__name__}: {err}"
        low = msg.lower()
        rate_limited = ("push2ratelimit" in low or "rate limit" in low
                        or "too many requests" in low or "限流" in msg)
        disconnected = ("remotedisconnected" in low or "connection aborted" in low
                        or "remote end closed" in low or "connection reset" in low)
        if disconnected:
            self.consecutive_disconnects += 1
        tripped_now = rate_limited or (
            disconnected and self.consecutive_disconnects >= self.trip_after_disconnects
        )
        if tripped_now and not self.tripped:
            self.tripped = True
            self.reason = msg
        return self.tripped

    def snapshot(self) -> dict:
        return {
            "tripped": self.tripped,
            "reason": self.reason,
            "skipped": self.skipped,
            "consecutive_failures": self.consecutive_failures,
            "consecutive_disconnects": self.consecutive_disconnects,
        }


class PoolBreaker(EmCircuitBreaker):
    """东财池域（push2ex：涨停/炸板/跌停池与涨停历史）熔断器。

    独立于指数（push2his）与快讯域：指数失败不连坐池。熔断（限流/连续断连）时写
    跨 run 冷却文件；冷却期内新的 run 直接跳过池抓取（不重复触达，避免放大限流）。
    冷却到期后允许重试；池调用成功则清除冷却。
    """

    def __init__(
        self,
        cooldown_path: Path | str | None = None,
        cooldown_s: float = POOL_COOLDOWN_S,
        clock: Callable[[], float] | None = None,
    ):
        super().__init__()
        self.cooldown_path = Path(cooldown_path) if cooldown_path is not None else POOL_COOLDOWN_FILE
        self.cooldown_s = float(cooldown_s)
        self.clock = clock or time.time
        self.cooldown_hit = False

    def _read_cooldown(self) -> tuple[float, str]:
        try:
            data = json.loads(self.cooldown_path.read_text(encoding="utf-8"))
            return float(data.get("ts") or 0), str(data.get("reason") or "")
        except Exception:
            return 0.0, ""

    def cooldown_remaining(self) -> float:
        ts, _ = self._read_cooldown()
        if not ts:
            return 0.0
        return max(0.0, ts + self.cooldown_s - float(self.clock()))

    def _write_cooldown(self, reason: str) -> None:
        try:
            self.cooldown_path.parent.mkdir(parents=True, exist_ok=True)
            self.cooldown_path.write_text(
                json.dumps({"ts": float(self.clock()), "reason": str(reason)[:200]},
                           ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001 - 冷却落盘失败不影响主流程
            pass

    def allow(self) -> bool:
        if not self.tripped:
            remain = self.cooldown_remaining()
            if remain > 0:
                self.tripped = True
                self.cooldown_hit = True
                ts, why = self._read_cooldown()
                self.reason = f"池域跨 run 冷却中（剩余 {int(remain)}s；{why[:60]}）"
        return super().allow()

    def failure(self, err: Exception) -> bool:
        was_tripped = self.tripped
        tripped = super().failure(err)
        if tripped and not was_tripped and not self.cooldown_hit:
            self._write_cooldown(f"{type(err).__name__}: {err}")
        return tripped

    def success(self) -> None:
        super().success()
        try:
            if self.cooldown_path.exists():
                self.cooldown_path.unlink()
        except OSError:
            pass


def _ak_attr(*names: str):
    """兼容 akshare 接口改名：按顺序取第一个存在的函数。"""
    import akshare as ak

    for name in names:
        fn = getattr(ak, name, None)
        if callable(fn):
            return fn
    raise AttributeError(f"akshare 缺少接口：{' / '.join(names)}")


def _ak_attr_optional(*names: str):
    try:
        return _ak_attr(*names)
    except AttributeError:
        return None


def _normalize_index_rows(df, as_of: str) -> list[dict]:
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
    return rows[-30:]


# --------------------------------------------------------------------------
# 腾讯行情快照（收盘快照）：仅用于补齐当日行/双源校验，不冒充日线
# --------------------------------------------------------------------------
def _today_iso() -> str:
    """Asia/Shanghai 的今天（可被测试替换）。快照只对“今天”有意义。"""
    return datetime.now(TZ).date().isoformat()


def _diff_pct(a, b) -> float | None:
    """相对 b 的差异百分比；任一缺失/0 → None（不伪造）。"""
    a_n, b_n = _num(a), _num(b)
    if a_n is None or b_n is None or b_n == 0:
        return None
    return abs(a_n - b_n) / abs(b_n) * 100


def _http_get_text(url: str, timeout: float = 8.0) -> str:
    import requests

    resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    resp.encoding = "gbk"
    return resp.text


def _parse_gtimg_quotes(payload: str) -> dict[str, dict]:
    """解析腾讯 qt.gtimg.cn 快照文本 → {symbol: {date,time,close,amount,...}}。"""
    out: dict[str, dict] = {}
    for line in str(payload or "").replace("\n", ";").split(";"):
        line = line.strip()
        if not line.startswith("v_") or "=" not in line:
            continue
        symbol = line[2:].split("=", 1)[0].strip()
        raw = line.split("=", 1)[1].strip().strip('"')
        fields = raw.split("~")
        if len(fields) < 38:
            continue
        ts = fields[30].strip()
        day = f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else ""
        clock = f"{ts[8:10]}:{ts[10:12]}:{ts[12:14]}" if len(ts) >= 14 else ""
        amount = None
        seg = fields[35].split("/") if len(fields) > 35 else []
        if len(seg) >= 3:
            amount = _num(seg[2])
        if amount is None:
            wan = _num(fields[37])
            amount = wan * 1e4 if wan is not None else None
        out[symbol] = {
            "name": str(fields[1] or "").strip(),
            "code": str(fields[2] or "").strip(),
            "close": _num(fields[3]),
            "prev_close": _num(fields[4]),
            "open": _num(fields[5]),
            "high": _num(fields[33]),
            "low": _num(fields[34]),
            "amount": amount,
            "pct": _num(fields[32]),
            "date": day,
            "time": clock,
        }
    return out


def fetch_tx_snapshot(
    as_of: str,
    throttle: HostThrottle,
    *,
    symbols: dict[str, str] | None = None,
    http_get: Callable[[str], str] | None = None,
) -> tuple[dict[str, dict], list[dict]]:
    """腾讯行情快照（一次请求四个指数），返回 (有效快照, 错误列表)。

    仅接受 日期=as_of 且 时间≥15:00 的快照；不满足的记录进 errors，由调用方决定
    是否降级（仅当需要快照兜底时降级；校验用途不降级）。
    """
    symbols = symbols or INDEX_SYMBOLS
    http_get = http_get or _http_get_text
    codes = ",".join(symbols.values())
    errors: list[dict] = []
    try:
        text = with_retry(
            lambda: (throttle.wait("tx_qt"), http_get(TX_SNAPSHOT_URL + codes))[1],
            attempts=2, base_delay=2.0,
        )
    except Exception as err:  # noqa: BLE001 - 快照失败由调用方决定是否降级
        return {}, [{"dataset": "idx.snapshot",
                     "reason": f"腾讯行情快照采集失败：{type(err).__name__}: {str(err)[:80]}"}]
    quotes = _parse_gtimg_quotes(text)
    valid: dict[str, dict] = {}
    for name, symbol in symbols.items():
        q = quotes.get(symbol)
        if not q or q.get("close") is None:
            errors.append({"dataset": "idx.snapshot", "reason": f"{name} 快照无有效收盘价"})
            continue
        if q.get("date") != as_of:
            errors.append({"dataset": "idx.snapshot",
                           "reason": f"{name} 快照日期 {q.get('date')} 与目标 {as_of} 不一致，不得冒充当日"})
            continue
        if not q.get("time") or q["time"] < TX_SNAPSHOT_MIN_TIME:
            errors.append({"dataset": "idx.snapshot",
                           "reason": f"{name} 快照时间 {q.get('time') or '缺失'} 早于 15:00，不得冒充收盘数据"})
            continue
        valid[name] = q
    return valid, errors


def _snapshot_row(q: dict, as_of: str) -> dict:
    close, prev = _num(q.get("close")), _num(q.get("prev_close"))
    pct = _num(q.get("pct"))
    if pct is None and close is not None and prev:
        pct = round((close / prev - 1) * 100, 2)
    return {
        "date": as_of, "open": q.get("open"), "close": close,
        "high": q.get("high"), "low": q.get("low"), "vol": None,
        "amount": q.get("amount"), "pct": pct,
        "snapshot": True, "snapshot_time": q.get("time"),
    }


# --------------------------------------------------------------------------
# 数据集级采集
# --------------------------------------------------------------------------
def _index_window(as_of: str) -> tuple[str, str]:
    start = (date.fromisoformat(as_of) - timedelta(days=INDEX_LOOKBACK_DAYS)).strftime("%Y%m%d")
    return start, as_of.replace("-", "")


def fetch_indices(
    as_of: str, throttle: HostThrottle, degraded: list[dict],
    *, breaker: EmCircuitBreaker | None = None,
    meta_out: dict | None = None,
    snapshot_fn: Callable[[str, HostThrottle], tuple[dict, list[dict]]] | None = None,
) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """指数当日链路：腾讯日K → 腾讯收盘快照 → 新浪（收盘校验/close-only）→ EM（置后）。

    - 腾讯日K 含成交额优先；当日行缺失/无成交额时，用腾讯行情快照补齐当日行
      （校验日期=as_of、时间≥15:00），行内标 snapshot=True，来源 tx_snapshot；
    - 新浪日线无 amount：仅用于收盘价交叉校验；主源全部缺当日行时作为 close-only 兜底并降级；
    - 双源校验：close 差异≤0.1%、amount 差异≤0.5%，超差写 degraded（meta_out 记录明细）；
    - EM 指数移至最后，仅前序均无当日行时尝试，且受指数域熔断器保护（不与池/新闻共用）；
    - 所有源都无 as_of 时保留最新序列但明确标记“不得冒充当天”。
    """
    start, end = _index_window(as_of)
    breaker = breaker or EmCircuitBreaker()
    snapshot_fn = snapshot_fn or fetch_tx_snapshot
    em_fn = _ak_attr_optional("index_zh_daily_em", "stock_zh_index_daily_em")
    tx_fn = _ak_attr_optional("index_zh_daily_tx")
    sina_fn = _ak_attr_optional("index_zh_daily_sina", "stock_zh_index_daily")

    out: dict[str, list[dict]] = {}
    sources: dict[str, str] = {}
    snap_quotes: dict[str, dict] = {}
    snap_errors: list[dict] = []
    snap_attempted = False
    is_today = as_of == _today_iso()

    def attempt(src: str, fn, kwargs: dict, host: str) -> list[dict]:
        rows_per_src = with_retry(
            lambda: (throttle.wait(host), fn(**kwargs))[1],
            attempts=2 if src in ("tx", "sina") else 3,
            base_delay=2.0 if src in ("tx", "sina") else 5.0,
        )
        return _normalize_index_rows(rows_per_src, as_of)

    def get_snapshot() -> None:
        nonlocal snap_quotes, snap_errors, snap_attempted
        if snap_attempted or not is_today:
            return
        snap_attempted = True
        snap_quotes, snap_errors = snapshot_fn(as_of, throttle)

    def _record(name: str, src: str, rows: list[dict], **extra) -> None:
        out[name], sources[name] = rows, src
        if meta_out is not None:
            last = rows[-1] if rows else {}
            meta_out[name] = {
                "source": src,
                "as_of": as_of,
                "last_date": last.get("date"),
                "close": last.get("close"),
                "amount": last.get("amount"),
                "pct": last.get("pct"),
                "snapshot": bool(last.get("snapshot")) or src == "tx_snapshot",
                "snapshot_time": last.get("snapshot_time"),
                **extra,
            }

    def _close_check(primary: dict | None, sina_today: dict | None) -> dict | None:
        if not primary or not sina_today:
            return None
        diff = _diff_pct(primary.get("close"), sina_today.get("close"))
        return {"pair": "tx_vs_sina", "close_diff_pct": None if diff is None else round(diff, 4),
                "ok": diff is not None and diff <= CLOSE_DIFF_MAX_PCT}

    def _snapshot_check(primary: dict | None, q: dict | None) -> dict | None:
        if not primary or not q:
            return None
        cdiff = _diff_pct(primary.get("close"), q.get("close"))
        adiff = _diff_pct(primary.get("amount"), q.get("amount"))
        close_ok = cdiff is not None and cdiff <= CLOSE_DIFF_MAX_PCT
        amount_ok = adiff is None or adiff <= AMOUNT_DIFF_MAX_PCT
        return {"pair": "tx_daily_vs_snapshot",
                "close_diff_pct": None if cdiff is None else round(cdiff, 4),
                "amount_diff_pct": None if adiff is None else round(adiff, 4),
                "ok": close_ok and amount_ok}

    for name, symbol in INDEX_SYMBOLS.items():
        rows_tx: list[dict] = []
        rows_sina: list[dict] = []
        if tx_fn:
            try:
                rows_tx = attempt("tx", tx_fn,
                                  {"symbol": symbol, "start_date": start, "end_date": end}, "tx")
            except Exception:
                rows_tx = []
        if sina_fn:
            try:
                rows_sina = attempt("sina", sina_fn, {"symbol": symbol}, "sina")
            except Exception:
                rows_sina = []
        sina_today = next((r for r in reversed(rows_sina) if r.get("date") == as_of), None)

        # 快照只在“今天”获取一次：既用于双源校验，也用于当日行兜底
        get_snapshot()

        src: str | None = None
        rows: list[dict] = []
        tx_today = rows_tx[-1] if (rows_tx and rows_tx[-1].get("date") == as_of) else None

        # 1) 腾讯日K 当日行 + 成交额：主源
        if tx_today and tx_today.get("amount") is not None:
            src, rows = "tx", list(rows_tx)
        else:
            # 2) 腾讯行情快照补齐当日行（仅今天且快照日期/时间校验通过）
            q = snap_quotes.get(name)
            if q:
                snap_row = _snapshot_row(q, as_of)
                rows = [r for r in rows_tx if r.get("date") != as_of]
                rows = [r for r in rows if r.get("date", "") < as_of]
                rows.append(snap_row)
                src = "tx_snapshot"
                if not tx_today:
                    degraded.append({"dataset": f"idx.{name}",
                                     "reason": f"腾讯日K无 {as_of} 当日行，已用腾讯行情收盘快照补齐"
                                               f"（{q.get('time')}，不冒充日线）"})
                else:
                    degraded.append({"dataset": f"idx.{name}",
                                     "reason": f"腾讯日K当日行缺成交额，已用腾讯行情收盘快照补齐"
                                               f"（{q.get('time')}，不冒充日线）"})
            elif tx_today:
                # 有当日行但无 amount，且快照不可用：保留日K当日行（close 可用、amount 缺失）
                src, rows = "tx_close_only", list(rows_tx)
                why = "；".join(e.get("reason", "") for e in snap_errors if name in e.get("reason", ""))
                degraded.append({"dataset": f"idx.{name}",
                                 "reason": "腾讯日K当日行缺成交额，快照不可用（" + (why or "未获取") +
                                           "），成交额按缺失处理"})

        if src:
            checks = []
            c1 = _close_check(rows[-1], sina_today)
            if c1:
                checks.append(c1)
            c2 = _snapshot_check(tx_today if src == "tx" else rows[-1], snap_quotes.get(name))
            if c2:
                checks.append(c2)
            bad = [c for c in checks if not c.get("ok")]
            if bad:
                parts = []
                for c in bad:
                    bits = [c["pair"]]
                    if c.get("close_diff_pct") is not None:
                        bits.append(f"close 差 {c['close_diff_pct']:.2f}%")
                    if c.get("amount_diff_pct") is not None:
                        bits.append(f"amount 差 {c['amount_diff_pct']:.2f}%")
                    parts.append("（" + "，".join(bits) + "）")
                degraded.append({"dataset": f"idx.{name}",
                                 "reason": "双源校验超差：" + "；".join(parts) +
                                           f"（阈值 close≤{CLOSE_DIFF_MAX_PCT}%/amount≤{AMOUNT_DIFF_MAX_PCT}%）"})
            _record(name, src, rows,
                    validation={"ok": not bad, "checks": checks} if checks else {"ok": None, "checks": []})
            continue

        # 3) 新浪日线：无成交额，仅 close-only 兜底（明确降级）
        if sina_today:
            src, rows = "sina_close_only", list(rows_sina)
            why = "；".join(e.get("reason", "") for e in snap_errors
                            if e.get("reason"))[:160] if snap_attempted else ""
            degraded.append({"dataset": f"idx.{name}",
                             "reason": "腾讯日K与快照均不可用（" + (why or "快照未获取") + "），"
                                       f"新浪日线仅提供 {as_of} 收盘价（无成交额），按 close-only 兜底"})
            _record(name, src, rows, validation={"ok": None, "checks": []})
            continue

        # 4) 东财指数：移出主链、置最后（指数域熔断器保护）
        if em_fn and breaker.allow():
            try:
                rows_em = attempt("em", em_fn,
                                  {"symbol": symbol, "start_date": start, "end_date": end}, "em")
                breaker.success()
                if rows_em and rows_em[-1]["date"] == as_of:
                    src, rows = "em", rows_em
                    degraded.append({"dataset": f"idx.{name}",
                                     "reason": "腾讯/新浪均无当日行，回退东财指数（置后源）"})
                    _record(name, src, rows, validation={"ok": None, "checks": []})
                    continue
            except Exception as err:  # 限流/网络失败：本次运行跳过 EM，避免加重限流
                breaker.failure(err)

        # 5) 全部失败：保留最新陈旧序列并明确标记，不得冒充当天
        candidates = []
        if rows_tx:
            candidates.append(("tx", rows_tx))
        if rows_sina:
            candidates.append(("sina", rows_sina))
        if not candidates:
            _record(name, "none", [])
            degraded.append({"dataset": f"idx.{name}", "reason": "所有指数源均不可用"})
            continue

        def _rank(item: tuple[str, list[dict]]):
            cand_src, cand_rows = item
            last = cand_rows[-1] if cand_rows else {}
            has_amount = 0 if last.get("amount") else 1
            priority = {"tx": 0, "sina": 1}.get(cand_src, 9)
            return (last.get("date") or "", -has_amount, -priority)

        src, rows = max(candidates, key=_rank)
        _record(name, src, rows, validation={"ok": None, "checks": []})
        last_date = rows[-1]["date"] if rows else None
        degraded.append({"dataset": f"idx.{name}",
                         "reason": f"指数无 {as_of} 当日数据（来源 {src}，最新 {last_date}），不得冒充当天"})

    # 仅当快照被用于兜底时才把快照错误写进 degraded（校验用途不降级）
    if snap_errors and any(sources.get(n) == "tx_snapshot" for n in INDEX_SYMBOLS):
        used = {e.get("reason", "") for e in snap_errors}
        degraded.extend({"dataset": "idx.snapshot", "reason": r} for r in sorted(used) if r)
    return out, sources


def fetch_indices_backfill(
    as_of: str, throttle: HostThrottle, degraded: list[dict],
    *, breaker: EmCircuitBreaker | None = None,
    meta_out: dict | None = None,
) -> tuple[dict[str, list[dict]], dict[str, str]]:
    """历史回补使用与 live 相同的 腾讯日K → 新浪校验 → 东财（置后）链路。"""
    return fetch_indices(as_of, throttle, degraded, breaker=breaker, meta_out=meta_out)


def fetch_breadth(as_of: str, throttle: HostThrottle, degraded: list[dict]) -> dict:
    """乐咕赚钱效应：涨跌家数 + 涨停/真实涨停/跌停/真实跌停计数。

    缺失字段一律 None（绝不 or 0）；用于池失败时的家数兜底与双源对账。
    """
    import akshare as ak

    df = with_retry(lambda: (throttle.wait("legu"), ak.stock_market_activity_legu())[1])
    kv = {str(getattr(r, "item", "")): getattr(r, "value", None) for r in df.itertuples(index=False)}
    stat_date = str(kv.get("统计日期", ""))[:10]
    if stat_date and stat_date != as_of:
        degraded.append({"dataset": "breadth", "reason": f"乐咕统计日期 {stat_date} 与目标 {as_of} 不一致"})

    def _count(key: str) -> int | None:
        v = _num(kv.get(key))
        return None if v is None else int(v)

    up, down = _count("上涨"), _count("下跌")
    flat, halt = _count("平盘"), _count("停牌")
    limitdown = _count("跌停")
    limitup = _count("涨停")
    real_limitup = _count("真实涨停")
    real_limitdown = _count("真实跌停")
    st_limitup = _count("st st*涨停")
    st_limitdown = _count("st st*跌停")
    if (up or 0) + (down or 0) == 0:
        raise RuntimeError("乐咕涨跌家数无效（全 0 或缺失）")
    known = [up, down, flat, halt]
    total = sum(v for v in known if v is not None) if all(v is not None for v in known) else None
    return {
        "up": up, "down": down, "flat": flat, "halt": halt, "total": total,
        "limitdown": limitdown, "limitup": limitup,
        "real_limitup": real_limitup, "real_limitdown": real_limitdown,
        "st_limitup": st_limitup, "st_limitdown": st_limitdown,
        "activity": kv.get("活跃度"),
        "stat_date": stat_date or None,
        "as_of_match": bool(stat_date and stat_date == as_of),
    }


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


def fetch_pools(
    as_of: str, throttle: HostThrottle, degraded: list[dict],
    *, breaker: EmCircuitBreaker | None = None,
) -> tuple[dict, dict, int | None, bool]:
    """涨停/炸板/跌停池；返回 (zt, zb, dt_tc, dt_unavailable)。

    跌停池失败时 dt_tc=None 且 dt_unavailable=True（报告写“—（缺）”，绝不写 0）。
    EM 熔断后本次运行剩余 EM 池调用直接跳过（均标 unavailable）。
    """
    import akshare as ak

    breaker = breaker or EmCircuitBreaker()
    date_arg = as_of.replace("-", "")

    def _em_call(label: str, fn, reason: str):
        if not breaker.allow():
            detail = breaker.reason or "限流保护"
            degraded.append({"dataset": label, "reason": f"东财池域熔断，本次运行跳过（{detail[:80]}）"})
            raise _EmSkipped(label)
        try:
            out = with_retry(lambda: (throttle.wait("em"), fn(date=date_arg))[1])
            breaker.success()
            return out
        except Exception as err:
            breaker.failure(err)
            degraded.append({"dataset": label, "reason": reason})
            raise

    zt_pool: list[dict] = []
    zt_unavailable = False
    try:
        df = _em_call("zt", ak.stock_zt_pool_em, "涨停池采集失败")
        zt_pool = _pool_records(df)
    except Exception:
        zt_unavailable = True

    zb_pool: list[dict] = []
    zb_unavailable = False
    try:
        df = _em_call("zb", ak.stock_zt_pool_zbgc_em, "炸板池采集失败（恐贪将走降级口径）")
        zb_pool = _pool_records(df)
    except Exception:
        zb_unavailable = True

    dt_tc: int | None = None
    dt_unavailable = False
    try:
        df = _em_call("dt", ak.stock_zt_pool_dtgc_em, "跌停池采集失败（跌停家数以乐咕兜底/显示—（缺），不写 0）")
        dt_tc = len(df)
    except Exception:
        dt_unavailable = True

    zt: dict = {"tc": len(zt_pool), "pool": zt_pool}
    zb: dict = {"tc": len(zb_pool), "pool": zb_pool}
    if zt_unavailable:
        zt["unavailable"] = True
    else:
        zt["source"] = "em"
    if zb_unavailable:
        zb["unavailable"] = True
    else:
        zb["source"] = "em"
    return zt, zb, dt_tc, dt_unavailable


def merge_limit_counts(
    zt: dict, dt_tc: int | None, dt_unavailable: bool, breadth: dict,
    degraded: list[dict],
) -> tuple[dict, int | None, bool, dict]:
    """涨停/跌停两源兜底与双源确认（东财池 push2ex + 乐咕）。

    - 涨停：东财池为主；池不可用时用乐咕“真实涨停”（缺失时用“涨停”）兜底，
      pool 为空、无连板高度，资金/情绪评分按降级口径；
    - 跌停：按乐咕“跌停”口径展示，东财 dt 池仅作校验；乐咕缺失时用东财池；
    - 0 仅在双源一致为 0 时确认；单源 0 / 空池不得当作真实 0；
    - 两源差异 >10% → degraded（仍展示主口径）。
    返回 (zt, dt_tc, dt_unavailable, meta)。
    """
    zt = dict(zt or {})
    legu_zt = breadth.get("real_limitup")
    if legu_zt is None:
        legu_zt = breadth.get("limitup")
    legu_dt = breadth.get("limitdown")
    if legu_dt is None:
        legu_dt = breadth.get("real_limitdown")
    em_dt = None if dt_unavailable else dt_tc
    meta: dict = {"legu_zt": legu_zt, "legu_dt": legu_dt, "em_dt": em_dt, "zt_source": None, "dt_source": None}

    # ---- 涨停 ----
    if zt.get("unavailable") or zt.get("tc") is None:
        if legu_zt is not None and int(legu_zt) > 0:
            zt = {"tc": int(legu_zt), "pool": [], "unavailable": False,
                  "source": "legu", "degraded": True,
                  "note": "东财涨停池不可用，按乐咕真实涨停家数兜底（无连板高度）"}
            degraded.append({"dataset": "zt", "reason": zt["note"]})
        elif legu_zt is not None and int(legu_zt) == 0:
            # 单源 0（池不可用）无法确认 → 按缺失处理（不写 0）
            zt["unavailable"] = True
            zt["tc"] = None
            zt["zero_unconfirmed"] = True
            degraded.append({"dataset": "zt", "reason": "涨停池不可用且仅乐咕单源为 0，0 未获双源确认，按缺失处理"})
    else:
        em_zt = int(zt.get("tc") or 0)
        if em_zt == 0 and legu_zt is None:
            zt["unavailable"] = True
            zt["tc"] = None
            zt["zero_unconfirmed"] = True
            degraded.append({"dataset": "zt", "reason": "涨停池返回空且乐咕无数据，0 未获双源确认，按缺失处理"})
        elif legu_zt is not None:
            legu_zt_i = int(legu_zt)
            if em_zt == 0 and legu_zt_i > 0:
                zt.update(tc=legu_zt_i, pool=[], source="legu", degraded=True,
                          note="东财涨停池为空但乐咕有涨停，按乐咕兜底")
                degraded.append({"dataset": "zt", "reason": zt["note"]})
            elif em_zt > 0 and legu_zt_i == 0:
                degraded.append({"dataset": "zt", "reason": "乐咕涨停为 0 与东财池不一致，按东财池口径展示"})
            elif em_zt and _diff_pct(em_zt, legu_zt_i) is not None and _diff_pct(em_zt, legu_zt_i) > 10:
                degraded.append({"dataset": "zt",
                                 "reason": f"涨停家数两源差异 {_diff_pct(em_zt, legu_zt_i):.1f}%"
                                           f"（东财池 {em_zt}/乐咕真实涨停 {legu_zt_i}），标 degraded"})
    meta["zt_source"] = zt.get("source") or ("none" if zt.get("unavailable") else "em")

    # ---- 跌停（乐咕为主口径）----
    if legu_dt is not None:
        dt_tc = int(legu_dt)
        dt_unavailable = dt_tc == 0 and em_dt is None  # 单源 0 未确认
        if dt_unavailable:
            dt_tc = None
            degraded.append({"dataset": "dt", "reason": "乐咕跌停为 0 且东财跌停池不可用，0 未获双源确认，按缺失处理"})
        else:
            meta["dt_source"] = "legu"
            if em_dt is not None:
                diff = _diff_pct(em_dt, dt_tc)
                if em_dt == 0 and dt_tc > 0:
                    degraded.append({"dataset": "dt",
                                     "reason": f"东财跌停池为 0 而乐咕为 {dt_tc}，按乐咕口径展示"})
                elif diff is not None and diff > 10:
                    degraded.append({"dataset": "dt",
                                     "reason": f"跌停家数两源差异 {diff:.1f}%"
                                               f"（东财池 {em_dt}/乐咕 {dt_tc}），按乐咕口径展示并标 degraded"})
    elif em_dt is not None:
        dt_tc = int(em_dt)
        dt_unavailable = False
        meta["dt_source"] = "em"
        if dt_tc == 0:
            # 东财单源 0、乐咕缺失：无法双源确认 → 按缺失处理
            dt_tc = None
            dt_unavailable = True
            meta["dt_source"] = None
            degraded.append({"dataset": "dt", "reason": "东财跌停池为 0 且乐咕无数据，0 未获双源确认，按缺失处理"})
    else:
        dt_tc = None
        dt_unavailable = True
        meta["dt_source"] = None
    return zt, dt_tc, dt_unavailable, meta


class _EmSkipped(RuntimeError):
    """内部标记：EM 已熔断，调用被跳过。"""


def fetch_sector_boards(throttle: HostThrottle, degraded: list[dict]) -> dict:
    """新浪行业 49 板块 → boards_extra 形状（无主力净流入/领涨股，分类较旧）。"""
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
            "up": None,
            "down": None,
            "lead": None,
            "lead_pct": None,
        }
    return out


def fetch_sector_boards_ths(
    throttle: HostThrottle | None = None, degraded: list[dict] | None = None,
) -> tuple[dict, dict]:
    """同花顺 90 行业快照 → boards_extra（含净流入/领涨股）；失败回退新浪 49。

    同花顺返回列：板块/涨跌幅/总成交额/净流入/上涨家数/下跌家数/领涨股/领涨股-涨跌幅；
    金额与净流入原始单位为亿元，直接沿用（新浪分支为元→亿换算）。
    返回 (boards_extra, info)，info = {source: ths|sina|none, count, fetched_at}，供 meta/quality。
    """
    throttle = throttle or HostThrottle(0)
    degraded = degraded if degraded is not None else []
    info = {"source": "none", "count": 0,
            "fetched_at": datetime.now().isoformat(timespec="seconds")}
    fn = _ak_attr_optional("stock_board_industry_summary_ths")
    if fn is not None:
        try:
            df = with_retry(
                lambda: (throttle.wait("ths"), fn())[1], attempts=2, base_delay=2.0)
            out: dict[str, dict] = {}
            for rec in df.to_dict("records"):
                name = str(rec.get("板块") or "").strip()
                pct = _num(rec.get("涨跌幅"))
                if not name or pct is None:
                    continue
                out[f"THS-{name}"] = {
                    "name": name,
                    "pct": pct,
                    "main": _num(rec.get("净流入")),
                    "amt": _num(rec.get("总成交额")),
                    "up": _int(rec.get("上涨家数")),
                    "down": _int(rec.get("下跌家数")),
                    "lead": str(rec.get("领涨股") or "").strip() or None,
                    "lead_pct": _num(rec.get("领涨股-涨跌幅")),
                }
            if out:
                info.update(source="ths", count=len(out))
                return out, info
            degraded.append({"dataset": "boards",
                             "reason": "同花顺行业快照为空，回退新浪 49 行业（分类较旧）"})
        except Exception:  # noqa: BLE001 - 数据源失败一律回退，不阻塞报告
            degraded.append({"dataset": "boards",
                             "reason": "同花顺行业快照失败，回退新浪 49 行业（分类较旧）"})
    else:
        degraded.append({"dataset": "boards",
                         "reason": "akshare 缺少同花顺行业接口，回退新浪 49 行业（分类较旧）"})

    boards = fetch_sector_boards(throttle, degraded)
    if boards:
        info.update(source="sina", count=len(boards))
        degraded.append({"dataset": "boards",
                         "reason": "板块来源为新浪 49 行业（分类较旧，无净流入/领涨股）"})
    return boards, info


def _news_time_parts(rec: dict) -> tuple[str | None, str | None]:
    """兼容财联社/东财/财新的列名，解析 (YYYY-MM-DD, HH:MM)。"""
    raw_dt = str(rec.get("发布时间") or rec.get("时间") or rec.get("日期时间") or "").strip()
    raw_date = str(rec.get("发布日期") or rec.get("日期") or "").strip()
    day: str | None = None
    hhmm: str | None = None
    m = re.search(r"(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2})", raw_dt)
    if m:
        day, hhmm = m.group(1), m.group(2)
    else:
        m2 = re.search(r"(\d{1,2}):(\d{2})", raw_dt)
        if m2:
            hhmm = f"{int(m2.group(1)):02d}:{m2.group(2)}"
    if not day and raw_date:
        m3 = re.search(r"\d{4}-\d{2}-\d{2}", raw_date)
        if m3:
            day = m3.group(0)
    return day, hhmm


def _news_title(rec: dict) -> str:
    for key in ("标题", "摘要", "内容"):
        val = str(rec.get(key) or "").strip()
        if val:
            return re.sub(r"\s+", " ", val)[:80]
    return ""


def fetch_news(
    as_of: str, throttle: HostThrottle | None = None, degraded: list[dict] | None = None,
    *, breaker: EmCircuitBreaker | None = None, max_items: int = NEWS_MAX_ITEMS,
) -> tuple[list[dict], str]:
    """当日 09:00–16:00 市场/行业关键词快讯（财联社 → 东财 → 财新）。

    只保留 {title, time(HH:MM), source}，用于“消息面”展示与 LLM 话题上下文；
    不参与打分，新闻中的数字不进入数字白名单之外的任何数值文案。
    失败不阻塞：返回 ([], "none") 并写 degraded。EM 熔断时跳过东财快讯。
    """
    throttle = throttle or HostThrottle(0)
    degraded = degraded if degraded is not None else []
    sources = (
        ("cls", "stock_news_global_cls", "财联社", "cls"),
        ("em", "stock_news_global_em", "东财", "em"),
        ("cx", "stock_news_main_cx", "财新", "cx"),
    )
    first_ok_source: str | None = None
    for src_id, fn_name, src_label, host in sources:
        if src_id == "em" and breaker is not None and not breaker.allow():
            continue  # EM 已熔断：不继续触达东财，避免放大限流
        fn = _ak_attr_optional(fn_name)
        if fn is None:
            continue
        try:
            df = with_retry(
                lambda: (throttle.wait(host), fn())[1], attempts=2, base_delay=2.0)
            if src_id == "em" and breaker is not None:
                breaker.success()
        except Exception as err:  # noqa: BLE001 - 快讯失败不阻塞报告
            if src_id == "em" and breaker is not None:
                breaker.failure(err)  # 快讯域独立熔断，不影响指数/池
            degraded.append({"dataset": "news",
                             "reason": f"{src_label}快讯采集失败，尝试下一来源"})
            continue
        first_ok_source = first_ok_source or src_id
        try:
            records = df.to_dict("records")
        except Exception:
            records = []
        items: list[dict] = []
        seen: set[str] = set()
        for rec in records:
            if not isinstance(rec, dict):
                continue
            day, hhmm = _news_time_parts(rec)
            if not day or day != as_of or not hhmm:
                continue
            if not (NEWS_HOUR_WINDOW[0] <= hhmm <= NEWS_HOUR_WINDOW[1]):
                continue
            title = _news_title(rec)
            if not title or title in seen:
                continue
            if not any(k in title for k in NEWS_KEYWORDS):
                continue
            seen.add(title)
            items.append({"title": title, "time": hhmm, "source": src_label})
        items.sort(key=lambda x: x["time"])
        if items:
            return items[:max_items], src_id
    if first_ok_source:
        degraded.append({"dataset": "news",
                         "reason": "快讯接口可用，但当日 09:00–16:00 无匹配关键词的条目"})
        return [], first_ok_source
    degraded.append({"dataset": "news", "reason": "财联社/东财/财新快讯均不可用"})
    return [], "none"


def fetch_minute_timeline(
    as_of: str, throttle: HostThrottle | None = None, degraded: list[dict] | None = None,
    *, min_points: int = TIMELINE_MIN_POINTS,
) -> dict | None:
    """Sina 5 分钟 K 线 → 尾盘时间轴（至少 6 个关键时点）。

    返回 {title, note, source, rows:[{time, market, etf, read, highlight}], tail30, close_pct}；
    market/etf 为相对昨收涨跌幅（5分钟收盘口径）；尾盘成交占比 = 14:30–15:00 ÷ 全天。
    失败/数据点不足 → None + degraded，绝不编造盘中事件。
    """
    throttle = throttle or HostThrottle(0)
    degraded = degraded if degraded is not None else []
    fn = _ak_attr_optional("stock_zh_a_hist_min_sina")
    if fn is None:
        degraded.append({"dataset": "timeline", "reason": "akshare 缺少 Sina 5 分钟K线接口"})
        return None

    by_label: dict[str, dict[str, list[dict]]] = {}
    for label, symbol in TIMELINE_SYMBOLS:
        try:
            df = with_retry(
                lambda: (throttle.wait("sina"), fn(symbol=symbol, period="5"))[1],
                attempts=2, base_delay=2.0)
        except Exception:  # noqa: BLE001 - 分钟数据失败不阻塞
            degraded.append({"dataset": "timeline", "reason": f"{label} 5分钟K线采集失败"})
            return None
        by_day: dict[str, list[dict]] = {}
        try:
            records = df.to_dict("records")
        except Exception:
            records = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            ts = str(rec.get("day") or "").strip()
            day, _, clock = ts.partition(" ")
            day = day[:10]
            if not day or day > as_of or not clock:
                continue
            hhmm = clock[:5]
            close = _num(rec.get("close"))
            amount = _num(rec.get("amount"))
            if not hhmm or close is None:
                continue
            by_day.setdefault(day, []).append({"t": hhmm, "close": close, "amount": amount})
        if as_of not in by_day:
            degraded.append({"dataset": "timeline", "reason": f"{label} 无 {as_of} 分钟数据"})
            return None
        for rows in by_day.values():
            rows.sort(key=lambda x: x["t"])
        by_label[label] = by_day

    def _pct(base: float | None, cur: float | None) -> float | None:
        if not base or cur is None:
            return None
        return round((cur / base - 1) * 100, 2)

    prep: dict[str, dict] = {}
    for label, by_day in by_label.items():
        days = sorted(by_day)
        idx = days.index(as_of)
        today = by_day[as_of]
        base = by_day[days[idx - 1]][-1]["close"] if idx > 0 else today[0]["close"]
        total_amt = sum(r["amount"] or 0 for r in today)
        tail_amt = sum(r["amount"] or 0 for r in today if r["t"] >= TIMELINE_TAIL_START)
        prep[label] = {
            "base": base,
            "today": today,
            "total_amt": total_amt,
            "tail30": round(tail_amt / total_amt * 100, 1) if total_amt else None,
            "close_pct": _pct(base, today[-1]["close"]),
        }

    sh, sz, etf = prep["上证指数"], prep["深证成指"], prep["沪深300ETF"]

    def _hm(s: str) -> int:
        try:
            h, m = s.split(":")[:2]
            return int(h) * 60 + int(m)
        except Exception:
            return -1

    def _at(rows: list[dict], t: str) -> dict | None:
        """取目标时点的 5 分钟 bar；缺失时不用更早的 bar 冒充（按可用数据裁剪）。"""
        target = _hm(t)
        return next((r for r in reversed(rows) if 0 <= target - _hm(r["t"]) <= 6), None)

    rows: list[dict] = []
    last_sh_pct: float | None = None
    for t in TIMELINE_POINTS:
        b_sh, b_sz, b_etf = _at(sh["today"], t), _at(sz["today"], t), _at(etf["today"], t)
        if b_sh is None or b_sz is None or b_etf is None:
            continue
        sh_pct = _pct(sh["base"], b_sh["close"])
        sz_pct = _pct(sz["base"], b_sz["close"])
        etf_pct = _pct(etf["base"], b_etf["close"])
        if sh_pct is None or sz_pct is None or etf_pct is None:
            continue
        cum_amt = sum(r["amount"] or 0 for r in etf["today"] if r["t"] <= t)
        if last_sh_pct is None:
            read = "开盘定调"
        else:
            delta = sh_pct - last_sh_pct
            read = ("较上点走强" if delta >= 0.2 else
                    "较上点走弱" if delta <= -0.2 else "窄幅拉锯")
        rows.append({
            "time": t,
            "market": f"沪 {sh_pct:+.2f}% / 深 {sz_pct:+.2f}%",
            "etf": f"300ETF {etf_pct:+.2f}% · 累计{cum_amt / 1e8:.0f}亿",
            "read": read,
            "highlight": t >= TIMELINE_TAIL_START,
        })
        last_sh_pct = sh_pct

    if len(rows) < min_points:
        degraded.append({"dataset": "timeline",
                         "reason": f"可用关键时点仅 {len(rows)} 个（<{min_points}），尾盘时间轴不生成"})
        return None

    if etf["tail30"] is not None and sh["tail30"] is not None:
        note = (f"尾盘30分钟（14:30–15:00）成交占全天：300ETF {etf['tail30']:.1f}%、"
                f"上证 {sh['tail30']:.1f}%。来源：新浪 5 分钟K线（指数/ETF 收盘口径）。")
    else:
        note = "来源：新浪 5 分钟K线（指数/ETF 收盘口径）。"
    return {
        "title": "尾盘节奏还原 · 5分钟K线关键时点",
        "note": note,
        "source": "sina:stock_zh_a_hist_min_sina",
        "rows": rows,
        "tail30": {"etf_pct": etf["tail30"], "index_pct": sh["tail30"]},
        "close_pct": {"上证指数": sh["close_pct"], "深证成指": sz["close_pct"],
                      "沪深300ETF": etf["close_pct"]},
    }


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


def _load_zt_ledger() -> dict:
    if not ZT_LEDGER.exists():
        return {}
    try:
        data = json.loads(ZT_LEDGER.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _backup_zt_ledger() -> Path | None:
    """修复前备份台账，返回备份路径（原文件不存在则跳过）。"""
    if not ZT_LEDGER.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = ZT_LEDGER.with_name(f"{ZT_LEDGER.name}.bak-{stamp}")
    i = 1
    while bak.exists():
        bak = ZT_LEDGER.with_name(f"{ZT_LEDGER.name}.bak-{stamp}-{i}")
        i += 1
    shutil.copy2(ZT_LEDGER, bak)
    return bak


def update_zt_ledger(as_of: str, tc: int | None) -> None:
    """兼容旧调用：未知（None）绝不写 0。"""
    if tc is None:
        return
    ledger = _load_zt_ledger()
    ledger[as_of] = int(tc)
    ZT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    ZT_LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def _zt_value(v) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v)


def build_zt_hist(
    as_of: str,
    zt_tc: int | None,
    throttle: HostThrottle,
    degraded: list[dict],
    *,
    breaker: EmCircuitBreaker | None = None,
) -> tuple[list, dict]:
    """近 20 个交易日涨停家数：只写可验证值。

    - 当日实际抓到池（含确认 0）才写 as_of；抓取失败传 None，不写。
    - 窗口内台账为 0/缺失的日期机会式重拉：非空池写真实家数；空池无法确认真实为 0 → null(missing)。
    - 修复前备份 zt_counts.json；均值由调用方只用非 null 有效值，并校验覆盖率。
    - EM 熔断后不再逐日重试（避免放大限流），剩余日期保持原台账不动。
    """
    import akshare as ak

    breaker = breaker or EmCircuitBreaker()
    ledger = _load_zt_ledger()
    original = dict(ledger)
    if zt_tc is not None:
        ledger[as_of] = int(zt_tc)

    days = trade_cal.recent_trading_days(ZT_HIST_WINDOW, as_of)
    candidates = [
        d for d in days
        if d != as_of and (d not in ledger or _zt_value(ledger.get(d)) in (None, 0))
    ]
    attempted = candidates[:ZT_HIST_REPAIR_MAX]
    repaired = 0
    for d in attempted:
        if not breaker.allow():
            degraded.append({"dataset": "zt_hist",
                             "reason": "东财熔断，涨停历史修复本次运行跳过（避免放大限流）"})
            break
        try:
            df = (throttle.wait("em"), ak.stock_zt_pool_em(date=d.replace("-", "")))[1]
            breaker.success()
        except Exception as err:
            breaker.failure(err)
            ledger[d] = None
            degraded.append({"dataset": "zt_hist",
                             "reason": f"{d} 涨停池抓取失败，标 missing（不写 0）"})
            continue
        try:
            n = len(df)
        except Exception:
            n = 0
        if n > 0:
            ledger[d] = int(n)
            repaired += 1
        else:
            # 空池可能代表超出保留期，无法确认真实为 0 → 宁可标 missing
            ledger[d] = None
            degraded.append({"dataset": "zt_hist",
                             "reason": f"{d} 涨停池返回空，无法确认真实为 0，标 missing"})
    if len(candidates) > len(attempted):
        degraded.append({"dataset": "zt_hist",
                         "reason": f"待修复日期 {len(candidates)} 天，超限量仅尝试 {len(attempted)} 天"})

    changed = ledger != original
    backup_path = None
    if changed:
        backup_path = _backup_zt_ledger()
        ZT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        ZT_LEDGER.write_text(
            json.dumps({k: _zt_value(v) for k, v in sorted(ledger.items())},
                       ensure_ascii=False),
            encoding="utf-8",
        )

    values: list[list] = [[d, _zt_value(ledger.get(d))] for d in days]
    valid = sum(1 for _, v in values if v)  # 0（无法区分失败写入）不计入有效覆盖
    coverage = {
        "valid": valid,
        "total": len(days),
        "min_required": ZT_HIST_MIN_COVERAGE,
        "repaired": repaired,
        "backup": str(backup_path) if backup_path else None,
    }
    if valid < ZT_HIST_MIN_COVERAGE:
        degraded.append({
            "dataset": "zt_hist_coverage",
            "reason": f"涨停历史有效值 {valid}/{len(days)} 天，低于 {ZT_HIST_MIN_COVERAGE} 天；均值仅用有效值",
        })
    return values, coverage


def assess_bundle_quality(bundle: dict) -> dict:
    """汇总关键数据集完整性（布尔/覆盖率/来源）——DB/API/UI 与状态判定共用。"""
    meta = bundle.get("meta") or {}
    raw = bundle.get("raw") or {}
    as_of = meta.get("as_of")
    sources = meta.get("sources") or {}

    per_index: dict[str, dict] = {}
    for name, rows in (raw.get("idx") or {}).items():
        rows = [r for r in (rows or []) if r.get("date")]
        last = rows[-1] if rows else None
        source = sources.get(f"idx.{name}") or "unknown"
        per_index[name] = {
            "source": source,
            "last_date": last.get("date") if last else None,
            "as_of_present": bool(last and as_of and last.get("date") == as_of),
            "has_amount": bool(
                last and as_of and last.get("date") == as_of and last.get("amount") is not None
            ),
            "snapshot": bool(last and last.get("snapshot")) or source == "tx_snapshot",
            "snapshot_time": (last or {}).get("snapshot_time"),
        }
    index_ok = bool(per_index) and all(v["as_of_present"] for v in per_index.values())
    amount_ok = all(per_index.get(n, {}).get("has_amount")
                    for n in ("上证指数", "深证成指"))

    breadth = raw.get("breadth") or {}
    up, down = breadth.get("up"), breadth.get("down")
    breadth_ok = up is not None and down is not None and (int(up) + int(down)) > 0
    stat_date = breadth.get("stat_date")
    breadth_mismatch = bool(stat_date and as_of and str(stat_date) != str(as_of))
    if breadth_mismatch:
        breadth_ok = False

    zt_obj = raw.get("zt") or {}
    zb_obj = raw.get("zb") or {}
    zt_ok = (bool(zt_obj) and not bool(zt_obj.get("unavailable"))
             and zt_obj.get("tc") is not None)
    zb_ok = bool(zb_obj) and not bool(zb_obj.get("unavailable"))

    # 跌停：失败/单源 0 未确认时 dt_tc=None + dt.unavailable=True；不写 0，也不作为 critical 项
    dt_obj = raw.get("dt") or {}
    dt_missing = bool(dt_obj.get("unavailable")) or (
        "dt_tc" in raw and raw.get("dt_tc") is None
    )
    dt_ok = not dt_missing

    hist_pairs = raw.get("zt_hist") or []
    valid = sum(1 for item in hist_pairs
                if isinstance(item, (list, tuple)) and len(item) >= 2 and item[1])
    total = len(hist_pairs) or ZT_HIST_WINDOW
    hist_ok = valid >= ZT_HIST_MIN_COVERAGE

    boards_extra = bundle.get("boards_extra") or {}
    boards_ok = bool(boards_extra)
    boards_meta = meta.get("boards") or {}
    news = bundle.get("news") or []
    timeline = bundle.get("timeline") or {}

    # ETF 新鲜度：要求 16 只主 ETF 都有 as_of 当日行；无当日行时明确 stale，不能只判断 bool(etfs)
    etfs = bundle.get("etfs") or {}
    etf_as_of_rows = 0
    etf_stale_codes: list[str] = []
    for code, data in etfs.items():
        rows = [x for x in (data or {}).get("rows", []) if x.get("date")]
        has_today = any(str(x.get("date")) == str(as_of) for x in rows) if as_of else bool(rows)
        if has_today:
            etf_as_of_rows += 1
        else:
            etf_stale_codes.append(code)
    etf_count = len(etfs)
    etfs_ok = etf_count > 0 and etf_as_of_rows == etf_count

    missing: list[str] = []
    stale = [n for n, v in per_index.items() if not v["as_of_present"]]
    if not index_ok:
        missing.append("指数当日数据缺失" + (f"（{'、'.join(stale)}）" if stale else ""))
    if not amount_ok:
        missing.append("两市成交额缺失（市场热度/讨论热度不可用）")
    if not breadth_ok:
        missing.append("涨跌家数统计日期不一致（非当日，未用于打分）"
                       if breadth_mismatch else "涨跌家数缺失")
    if not zt_ok:
        missing.append("涨停家数缺失（池不可用且乐咕无数据，显示 —（缺），不写 0）")
    if not zb_ok:
        missing.append("炸板池不可用（封板率降级）")
    if not dt_ok:
        missing.append("跌停家数缺失（显示 —（缺），不写 0）")
    if not hist_ok:
        missing.append(f"涨停历史覆盖不足（{valid}/{total}，需≥{ZT_HIST_MIN_COVERAGE}）")
    if not etfs_ok:
        if etf_count == 0:
            missing.append("ETF 数据缺失")
        else:
            missing.append(
                f"ETF 当日行缺失（{etf_as_of_rows}/{etf_count} 只有当日数据，"
                f"stale: {'、'.join(etf_stale_codes[:6])}{' 等' if len(etf_stale_codes) > 6 else ''}）"
            )
    critical_ok = (index_ok and amount_ok and breadth_ok and zt_ok and zb_ok
                   and hist_ok and etfs_ok)

    return {
        "as_of": as_of,
        "index_as_of": {"ok": index_ok, "per_index": per_index},
        "amount": {"ok": amount_ok},
        "breadth": {"ok": breadth_ok, "stat_date": stat_date, "mismatch": breadth_mismatch},
        "zt": {"ok": zt_ok, "source": zt_obj.get("source") or "none",
               "degraded": bool(zt_obj.get("degraded"))},
        "zb": {"ok": zb_ok, "source": zb_obj.get("source") or "none"},
        "dt": {"ok": dt_ok, "tc": raw.get("dt_tc"),
               "source": (raw.get("dt") or {}).get("source") or "none"},
        "zt_hist_coverage": {"ok": hist_ok, "valid": valid, "total": total,
                             "min_required": ZT_HIST_MIN_COVERAGE},
        "boards": {
            "ok": boards_ok,
            "source": boards_meta.get("source") or sources.get("boards") or "unknown",
            "count": boards_meta.get("count") if boards_meta.get("count") is not None
                     else len(boards_extra),
            "fetched_at": boards_meta.get("fetched_at"),
        },
        "news": {
            "ok": bool(news),
            "source": sources.get("news") or "none",
            "count": len(news),
        },
        "timeline": {
            "ok": bool(timeline),
            "points": len((timeline or {}).get("rows") or []),
        },
        "etfs": {"ok": etfs_ok, "count": etf_count, "as_of_rows": etf_as_of_rows,
                 "stale_codes": etf_stale_codes[:16]},
        "critical_ok": critical_ok,
        "missing": missing,
    }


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
    return None, None, "组涨幅—（缺）"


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
    (d / "news.json").write_text(json.dumps(bundle.get("news", []), ensure_ascii=False), encoding="utf-8")
    (d / "timeline.json").write_text(json.dumps(bundle.get("timeline"), ensure_ascii=False), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps(bundle["meta"], ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def load_bundle(as_of: str) -> dict | None:
    """回放/复用：本地缓存优先，其次库内历史（library/韭菜指数-v4（可直接跑）/data/{date}/）。"""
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
            "news": _read_json(d / "news.json", []),
            "timeline": _read_json(d / "timeline.json", None),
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
            # 用当前闸门重算质量：旧缓存的内嵌 quality 可能来自更宽松的旧版本
            old_q = cached["meta"].get("quality") or {}
            q = assess_bundle_quality(cached)
            q["zt_hist_coverage"].update({
                "repaired": (old_q.get("zt_hist_coverage") or {}).get("repaired", 0),
                "backup": (old_q.get("zt_hist_coverage") or {}).get("backup"),
            })
            cached["meta"]["quality"] = q
            if q.get("critical_ok", True):
                progress("load", f"命中当日缓存：{cached['meta'].get('source_dir', '')}")
                return cached
            progress("load", "命中缓存但关键数据不完整（"
                     + "；".join(q.get("missing") or []) + "），重新采集")

    throttle = HostThrottle(2.5)
    degraded: list[dict] = []
    sources: dict[str, str] = {}
    # 熔断按域隔离：push2his（指数）/ push2ex（池/历史）/ 快讯互不连坐
    idx_breaker = EmCircuitBreaker()
    pool_breaker = PoolBreaker()
    news_breaker = EmCircuitBreaker()
    idx_meta: dict = {}

    progress("indices", "采集指数（腾讯日K → 腾讯收盘快照 → 新浪校验；东财置后）")
    idx, idx_sources = fetch_indices(as_of, throttle, degraded, breaker=idx_breaker,
                                     meta_out=idx_meta)
    for name, src in idx_sources.items():
        sources[f"idx.{name}"] = src
    sources["idx"] = "per-index"
    progress("breadth", "采集涨跌家数（乐咕）")
    breadth = fetch_breadth(as_of, throttle, degraded)
    sources["breadth"] = "legu"
    progress("pools", "采集涨停/炸板/跌停池（池域独立熔断 + 乐咕兜底）")
    zt, zb, dt_tc, dt_unavailable = fetch_pools(as_of, throttle, degraded, breaker=pool_breaker)
    zt, dt_tc, dt_unavailable, limit_meta = merge_limit_counts(
        zt, dt_tc, dt_unavailable, breadth, degraded)
    zt_source = limit_meta.get("zt_source") or "none"
    dt_source = limit_meta.get("dt_source") or "none"
    if zt_source == "none" and dt_source == "none" and zb.get("unavailable"):
        sources["pools"] = "none"
    elif zt_source == "legu":
        sources["pools"] = "legu_fallback"
    elif zt_source == "em" and not zb.get("unavailable"):
        sources["pools"] = "em"
    else:
        sources["pools"] = "partial"
    sources["dt"] = dt_source
    progress("sectors", "采集同花顺 90 行业（失败回退新浪 49）")
    boards_extra, boards_info = fetch_sector_boards_ths(throttle, degraded)
    sources["boards"] = boards_info["source"]
    progress("etf", "采集 ETF 全表并更新历史")
    etf_spot = fetch_etf_spot(throttle, degraded)
    etfs = build_etfs(as_of, etf_spot, throttle, degraded)
    sources["etfs"] = "sina"
    progress("news", "采集当日快讯（财联社 → 东财 → 财新）")
    news, news_source = fetch_news(as_of, throttle, degraded, breaker=news_breaker)
    sources["news"] = news_source
    progress("timeline", "采集 5 分钟K线生成尾盘时间轴")
    timeline = fetch_minute_timeline(as_of, throttle, degraded)
    sources["timeline"] = "sina" if timeline else "none"
    progress("zt_hist", "维护涨停家数台账（仅写可验证值）")
    zt_hist, zt_coverage = build_zt_hist(
        as_of,
        None if zt.get("unavailable") else zt.get("tc"),
        throttle,
        degraded,
        breaker=pool_breaker,
    )
    sources["zt_hist"] = "em"

    domain_breakers = {"index": idx_breaker, "pool": pool_breaker, "news": news_breaker}
    for domain, br in domain_breakers.items():
        sources[f"em_{domain}"] = "circuit_open" if br.tripped else "ok"
        if br.tripped:
            degraded.append({
                "dataset": f"em.{domain}",
                "reason": f"东财{domain}域限流/断连熔断：{br.reason}；本次运行该域后续调用已跳过 "
                          f"{br.skipped} 次（其他域不受影响）",
            })
    sources["em"] = ("circuit_open"
                     if any(br.tripped for br in domain_breakers.values()) else "ok")

    raw = {
        "idx": idx,
        "breadth": breadth,
        "legu": {
            "zt": breadth.get("limitup"), "real_zt": breadth.get("real_limitup"),
            "dt": breadth.get("limitdown"), "real_dt": breadth.get("real_limitdown"),
            "stat_date": breadth.get("stat_date"),
        },
        "zt": zt,
        "zb": zb,
        "dt_tc": dt_tc,
        "dt": {"tc": dt_tc, "unavailable": dt_unavailable, "source": dt_source},
        "limit_meta": limit_meta,
        "zt_hist": zt_hist,
        "boards": [],
    }
    bundle = {
        "raw": raw,
        "etfs": etfs,
        "stocks_key": build_stocks_key(zt, zb),
        "boards_extra": boards_extra,
        "etf_spot": etf_spot,
        "news": news,
        "timeline": timeline,
        "meta": {
            "as_of": as_of,
            "mode": "live",
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "sources": sources,
            "boards": boards_info,
            "degraded": degraded,
            "etf_groups": ETF_GROUPS,
            "idx": idx_meta,
            "em_breakers": {k: v.snapshot() for k, v in domain_breakers.items()},
            "em_breaker": idx_breaker.snapshot(),
        },
    }
    quality = assess_bundle_quality(bundle)
    quality["zt_hist_coverage"].update({
        "repaired": zt_coverage.get("repaired", 0),
        "backup": zt_coverage.get("backup"),
    })
    bundle["meta"]["quality"] = quality
    save_bundle(as_of, bundle)
    progress("done", f"数据包已落盘：{cache_dir_for(as_of)}")
    return bundle


# --------------------------------------------------------------------------
# 历史回补（backfill）：只用可追溯的历史日线重建；不触达“仅最新”的数据集
# --------------------------------------------------------------------------
ETF_GROUP_NAMES: dict[str, str] = {**ETF_GROUPS["attack"], **ETF_GROUPS["defense"]}


def _etf_full_cache_path(code: str) -> Path:
    return DATA_DIR / "cache" / "etf_hist_full" / f"{code}.json"


def _load_etf_full(code: str) -> dict | None:
    p = _etf_full_cache_path(code)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_etf_full(code: str, data: dict) -> None:
    p = _etf_full_cache_path(code)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _fetch_etf_full(code: str, throttle: HostThrottle, degraded: list[dict], *, refresh: bool = False) -> dict:
    """ETF 全量日线（新浪），独立缓存；不写 live 的 etf_hist。"""
    if not refresh:
        cached = _load_etf_full(code)
        if cached and cached.get("rows"):
            return cached
    import akshare as ak

    symbol = ("sh" if code.startswith(("5", "6")) else "sz") + code
    try:
        df = with_retry(lambda: (throttle.wait("sina"), ak.fund_etf_hist_sina(symbol=symbol))[1],
                        attempts=2, base_delay=2.0)
    except Exception:
        degraded.append({"dataset": f"etfs.{code}", "reason": "ETF 历史回补失败"})
        return {"name": "", "rows": []}
    rows: list[dict] = []
    prev_close: float | None = None
    for r in df.itertuples(index=False):
        close = _num(getattr(r, "close", None))
        amount = _num(getattr(r, "amount", None))
        volume = _num(getattr(r, "volume", None))
        if amount is None and close is not None and volume is not None:
            amount = close * volume
        pct = round((close / prev_close - 1) * 100, 2) if (close is not None and prev_close) else None
        rows.append({"date": str(getattr(r, "date"))[:10], "close": close, "amount": amount, "pct": pct})
        if close is not None:
            prev_close = close
    data = {"name": "", "rows": rows[-400:]}
    _save_etf_full(code, data)
    return data


def _fetch_etf_names(throttle: HostThrottle) -> dict[str, str]:
    """ETF 名称表（只取名称，不取行情值；失败则用已知组名/代码兜底）。"""
    import akshare as ak

    try:
        df = with_retry(lambda: (throttle.wait("sina"), ak.fund_etf_category_sina(symbol="ETF基金"))[1],
                        attempts=1)
    except Exception:
        return {}
    out: dict[str, str] = {}
    for r in df.itertuples(index=False):
        raw = str(getattr(r, "代码", "") or "")
        code = raw[-6:] if len(raw) >= 8 else raw
        name = str(getattr(r, "名称", "") or "")
        if code and name:
            out[code] = name
    return out


def collect_backfill(as_of: str, *, progress: Progress | None = None) -> dict:
    """历史回补：指数用腾讯日线、ETF 用新浪日线；breadth/涨停池等仅最新数据集不参与。"""
    progress = progress or _noop
    d = date.fromisoformat(as_of)
    if not trade_cal.is_trading_day(d):
        raise ValueError(f"{as_of} 不是交易日")

    throttle = HostThrottle(2.5)
    degraded: list[dict] = [
        {"dataset": "breadth", "reason": "历史涨跌家数不可回补（免费源仅提供最新交易日）"},
        {"dataset": "zt", "reason": "历史涨停池不可回补（仅保留最近 2–3 周）"},
        {"dataset": "zb", "reason": "历史炸板池不可回补（仅保留最近 30 天）"},
        {"dataset": "boards", "reason": "历史行业板块快照不可回补"},
        {"dataset": "stocks_key", "reason": "无历史涨停/炸板池，关键个股缺失"},
        {"dataset": "news", "reason": "历史回补：当日快讯不可回补"},
        {"dataset": "timeline", "reason": "历史回补：分钟K线不可回补"},
    ]
    sources: dict[str, str] = {}
    breaker = EmCircuitBreaker()  # 每次 run 新建

    progress("indices", "回补指数日线（腾讯日K → 新浪校验 → 东财置后）")
    idx_meta: dict = {}
    idx, idx_sources = fetch_indices_backfill(as_of, throttle, degraded,
                                              breaker=breaker, meta_out=idx_meta)
    for name, src in idx_sources.items():
        sources[f"idx.{name}"] = src
    sources["idx"] = "per-index"
    sources["em"] = "circuit_open" if breaker.tripped else "ok"
    sources["em_index"] = sources["em"]
    if breaker.tripped:
        degraded.append({
            "dataset": "em.index",
            "reason": f"东财指数域限流/断连熔断：{breaker.reason}；本次运行后续指数 EM 调用已跳过",
        })

    progress("etf_names", "读取 ETF 名称表")
    names = _fetch_etf_names(throttle)
    codes = sorted(set(ETF_MAIN) | set(ETF_GROUPS["attack"]) | set(ETF_GROUPS["defense"]))
    full: dict[str, dict] = {}
    for i, code in enumerate(codes, 1):
        progress("etf", f"回补 ETF 日线 {i}/{len(codes)}")
        full[code] = _fetch_etf_full(code, throttle, degraded)
    sources["etfs"] = "sina:fund_etf_hist_sina"

    etfs: dict[str, dict] = {}
    for code in ETF_MAIN:
        rows = [r for r in full.get(code, {}).get("rows", []) if r.get("date", "") <= as_of][-30:]
        etfs[code] = {"name": names.get(code) or ETF_GROUP_NAMES.get(code, ""), "rows": rows}

    etf_spot: dict[str, dict] = {}
    for code in codes:
        row = next((r for r in reversed(full.get(code, {}).get("rows", [])) if r.get("date") == as_of), None)
        if not row or row.get("pct") is None:
            degraded.append({"dataset": f"etf_spot.{code}", "reason": f"{as_of} 无 ETF 日线可用"})
            continue
        etf_spot[code] = {
            "name": names.get(code) or ETF_GROUP_NAMES.get(code, ""),
            "price": row.get("close"),
            "pct": row.get("pct"),
            "amount": row.get("amount"),
        }
    degraded.append({"dataset": "etf_spot", "reason": "ETF 当行为日线合成（收盘价口径）"})

    raw = {
        "idx": idx,
        "breadth": {},
        "zt": {"tc": 0, "pool": [], "unavailable": True},
        "zb": {"tc": 0, "pool": [], "unavailable": True},
        "dt_tc": None,
        "dt": {"tc": None, "unavailable": True},
        "zt_hist": [],
        "boards": [],
    }
    sources["boards"] = "none"
    sources["news"] = "none"
    sources["timeline"] = "none"
    bundle = {
        "raw": raw,
        "etfs": etfs,
        "stocks_key": {},
        "boards_extra": {},
        "etf_spot": etf_spot,
        "news": [],
        "timeline": None,
        "meta": {
            "as_of": as_of,
            "mode": "backfill",
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "sources": sources,
            "boards": {"source": "none", "count": 0,
                       "fetched_at": datetime.now().isoformat(timespec="seconds")},
            "degraded": degraded,
            "etf_groups": ETF_GROUPS,
            "idx": idx_meta,
            "em_breakers": {"index": breaker.snapshot()},
            "em_breaker": breaker.snapshot(),
        },
    }
    bundle["meta"]["quality"] = assess_bundle_quality(bundle)
    save_bundle(as_of, bundle)
    progress("done", f"历史回补数据包已落盘：{cache_dir_for(as_of)}")
    return bundle
