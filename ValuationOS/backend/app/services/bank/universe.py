# -*- coding: utf-8 -*-
"""银行标的全集（显式固化，可核验）。

- A 股 42 家：6 国有大行 + 9 股份行 + 17 城商行 + 10 农商行（含名称不含“银行”的张家港行 002839）；
  名单与 backend/data/cache/company_list.json（2026-12-25 akshare 缓存）核对一致。
- 港股核心池 19 家：14 只内银 H 股（与 A 股一一对应，存 a_code 与 dual_listed）+ 5 只香港本地/国际行。
  恒生银行 00011 已于 2026 年私有化退市（2026-12-25 验证：新浪港股快照无此码、东财三项财务 None、
  分红 0 行、百度 PB 末值 2026-01-27），不入池。
- 美股名单为空 + ``BANK_US_ENABLED=False``（首批不做，保留 market 字段与开关）。

A+H 同一发行人拆为两条（按市场分别计价），**不合并市值、不合并展示**。

美股实验池（P2）：开关由配置 ``bank_us_enabled`` 控制（默认 False；见 ``us_enabled()``）。
2026-12-25 晚复测：百度历史 PB/市值、新浪历史价可用，但 ROE/BPS 指标接口返回空、DPS 无源
（详见 docs/product-loop/20261225-175822/bank-data-validation.md「美股复测」），
关键字段不齐 → 名单保持为空，待数据源恢复后再填。
"""
from __future__ import annotations

# 历史常量（默认值，兼容旧引用）；实际开关以配置 bank_us_enabled 为准（us_enabled()）
BANK_US_ENABLED = False

A_CATEGORIES = ("国有大行", "股份行", "城商行", "农商行")
HK_CATEGORIES = ("内银H股", "香港本地及国际")
CATEGORY_ORDER = {
    "国有大行": 10, "股份行": 20, "城商行": 30, "农商行": 40,
    "内银H股": 50, "香港本地及国际": 60,
}

# (code, name, category)
_A_ROWS = (
    # --- 国有大行 6 ---
    ("601398", "工商银行", "国有大行"),
    ("601288", "农业银行", "国有大行"),
    ("601988", "中国银行", "国有大行"),
    ("601939", "建设银行", "国有大行"),
    ("601328", "交通银行", "国有大行"),
    ("601658", "邮储银行", "国有大行"),
    # --- 股份行 9 ---
    ("600000", "浦发银行", "股份行"),
    ("600015", "华夏银行", "股份行"),
    ("600016", "民生银行", "股份行"),
    ("600036", "招商银行", "股份行"),
    ("601166", "兴业银行", "股份行"),
    ("601818", "光大银行", "股份行"),
    ("601998", "中信银行", "股份行"),
    ("000001", "平安银行", "股份行"),
    ("601916", "浙商银行", "股份行"),
    # --- 城商行 17 ---
    ("601169", "北京银行", "城商行"),
    ("601229", "上海银行", "城商行"),
    ("600919", "江苏银行", "城商行"),
    ("600926", "杭州银行", "城商行"),
    ("601009", "南京银行", "城商行"),
    ("002142", "宁波银行", "城商行"),
    ("601838", "成都银行", "城商行"),
    ("601577", "长沙银行", "城商行"),
    ("002966", "苏州银行", "城商行"),
    ("002936", "郑州银行", "城商行"),
    ("002948", "青岛银行", "城商行"),
    ("600928", "西安银行", "城商行"),
    ("601187", "厦门银行", "城商行"),
    ("601963", "重庆银行", "城商行"),
    ("601997", "贵阳银行", "城商行"),
    ("601665", "齐鲁银行", "城商行"),
    ("001227", "兰州银行", "城商行"),
    # --- 农商行 10 ---
    ("601077", "渝农商行", "农商行"),
    ("601825", "沪农商行", "农商行"),
    ("601128", "常熟银行", "农商行"),
    ("601860", "紫金银行", "农商行"),
    ("600908", "无锡银行", "农商行"),
    ("002839", "张家港行", "农商行"),
    ("002807", "江阴银行", "农商行"),
    ("002958", "青农商行", "农商行"),
    ("601528", "瑞丰银行", "农商行"),
    ("603323", "苏农银行", "农商行"),
)

# (code, name, category, a_code | None)
_H_MAINLAND = (
    ("01398", "工商银行", "601398"),
    ("00939", "建设银行", "601939"),
    ("01288", "农业银行", "601288"),
    ("03988", "中国银行", "601988"),
    ("03328", "交通银行", "601328"),
    ("01658", "邮储银行", "601658"),
    ("03968", "招商银行", "600036"),
    ("00998", "中信银行", "601998"),
    ("01988", "民生银行", "600016"),
    ("06818", "中国光大银行", "601818"),
    ("02016", "浙商银行", "601916"),
    ("01963", "重庆银行", "601963"),
    ("03618", "重庆农村商业银行", "601077"),
    ("03866", "青岛银行", "002948"),
)
_HK_LOCAL = (
    ("00005", "汇丰控股"),
    ("02388", "中银香港"),
    ("02888", "渣打集团"),
    ("00023", "东亚银行"),
    ("02356", "大新银行集团"),
)


def _a_item(code: str, name: str, category: str) -> dict:
    return {"market": "CN", "code": code, "name": name, "category": category,
            "dual_listed": False, "a_code": None, "currency": "CNY"}


def _h_item(code: str, name: str, category: str, a_code: str | None) -> dict:
    return {"market": "HK", "code": code, "name": name, "category": category,
            "dual_listed": a_code is not None, "a_code": a_code, "currency": "HKD"}


A_SHARES: list[dict] = [_a_item(c, n, k) for c, n, k in _A_ROWS]
HK_CORE: list[dict] = (
    [_h_item(c, n, "内银H股", a) for c, n, a in _H_MAINLAND]
    + [_h_item(c, n, "香港本地及国际", None) for c, n in _HK_LOCAL]
)
US: list[dict] = []

ALL: list[dict] = [*A_SHARES, *HK_CORE, *US]
BY_KEY: dict[tuple[str, str], dict] = {(m["market"], m["code"]): m for m in ALL}
MARKETS = ("CN", "HK")
MARKET_LABELS = {"CN": "A股", "HK": "港股", "US": "美股"}


def us_enabled() -> bool:
    """美股实验池开关（读配置 bank_us_enabled；缺失/异常 → 默认关闭）。"""
    try:
        from ...config import get_settings
        return bool(getattr(get_settings(), "bank_us_enabled", False))
    except Exception:  # noqa: BLE001 - 配置不可用时保守关闭
        return False


def visible_items() -> list[dict]:
    """当前对外可见的标的：US 仅在 us_enabled() 时可见（默认关闭不暴露）。"""
    show_us = us_enabled()
    return [x for x in ALL if x["market"] != "US" or show_us]


def normalize_code(market: str, code: str) -> str:
    """规范化代码：CN 去空白/后缀取 6 位；HK 补零 5 位；US 大写。"""
    raw = str(code or "").strip()
    m = str(market or "").strip().upper()
    if m == "CN":
        for suffix in (".SH", ".SZ", ".BJ"):
            if raw.upper().endswith(suffix):
                raw = raw[: -len(suffix)]
        return raw.zfill(6) if raw.isdigit() else raw
    if m == "HK":
        if raw.upper().endswith(".HK"):
            raw = raw[:-3]
        return raw.zfill(5) if raw.isdigit() else raw
    return raw.upper()


def get(market: str, code: str) -> dict | None:
    m = str(market or "").strip().upper()
    if m == "US" and not us_enabled():
        return None
    return BY_KEY.get((m, normalize_code(m, code)))


def market_items(market: str) -> list[dict]:
    m = str(market or "").strip().upper()
    if m == "US" and not us_enabled():
        return []
    return [x for x in ALL if x["market"] == m]


def category_counts(market: str | None = None) -> dict[str, int]:
    """按市场（不传=全部可见）统计各分类数量（按固定分类顺序）。"""
    out: dict[str, int] = {}
    for item in visible_items():
        if market:
            if item["market"] != market:
                continue
        out[item["category"]] = out.get(item["category"], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: CATEGORY_ORDER.get(kv[0], 99)))


def market_counts() -> dict[str, int]:
    """各市场可见标的数量（US 关闭时为 0，不暴露名单规模）。"""
    counts = {"CN": 0, "HK": 0, "US": 0}
    for item in visible_items():
        counts[item["market"]] = counts.get(item["market"], 0) + 1
    return counts


def to_row(item: dict) -> dict:
    """API 输出用静态字段（不含指标）。"""
    return {
        "market": item["market"], "code": item["code"], "name": item["name"],
        "category": item["category"], "currency": item.get("currency"),
        "dual_listed": bool(item.get("dual_listed")),
        "a_code": item.get("a_code"),
    }
