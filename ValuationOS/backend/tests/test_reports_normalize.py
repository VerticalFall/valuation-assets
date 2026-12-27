# -*- coding: utf-8 -*-
"""E2 研报库清洗：代码/市场/标题规范化、版本化、筛选 API 的离线测试。

全部使用临时 SQLite + tmp_path Markdown fixture，不联网、不触碰真实库。
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db
from app.routers import reports as reports_router
from app.services import reports_index as ri


# ---------------------------------------------------------------- fixtures

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "reports-test.db")
    db.init_db()
    return tmp_path / "reports-test.db"


@pytest.fixture()
def client(tmp_db):
    app = FastAPI()
    app.include_router(reports_router.router, prefix="/api")
    return TestClient(app)


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    history = tmp_path / "history"
    out = tmp_path / "out"
    monkeypatch.setattr(ri, "get_settings", lambda: SimpleNamespace(
        buffett_history_dir=history, out_root=out))
    return history, out


def _add(root: Path, market: str, dirname: str, md_name: str, title: str,
         body: str = "", mtime: float | None = None) -> Path:
    d = root / market / dirname
    d.mkdir(parents=True, exist_ok=True)
    md = d / md_name
    md.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
    if mtime is not None:
        os.utime(md, (mtime, mtime))
    return d


@pytest.fixture()
def scanned(vault, tmp_db):
    """10 份报告：宁德 2 版、3 份脏目录、港股/韩股、主题报告、长垃圾标识、未知市场。"""
    history, out = vault
    ws = out / "个股研究"
    # 同日同公司两版：history 早 → v1；workshop 晚 → v2（最新）
    _add(history, "A股", "300750.SZ-2026-12-09",
         "宁德时代-300750.SZ-巴菲特框架研究-2026-12-09.md",
         "宁德时代（300750.SZ）巴菲特框架研究",
         "**评级：** 中性｜**质量评分：** 82/100｜**置信度：** 0.68",
         mtime=1_700_000_000)
    _add(ws, "A股", "300750-2026-12-09-2",
         "宁德时代-300750-巴菲特框架研究-2026-12-09.md",
         "宁德时代（300750.SZ）巴菲特框架研究",
         "**评级：** 增持｜**质量评分：** 82/100｜**置信度：** 中高",
         mtime=1_700_001_000)
    # 3 份历史脏目录
    _add(ws, "A股_上交所", "600519.SH_上交所主板_A_股_人民币普通股-2026-12-08",
         "贵州茅台-600519.SH-巴菲特框架研究-2026-12-08.md",
         "贵州茅台（600519.SH）巴菲特框架研究",
         "**评级：** 观察\n**质量分：** 88/100\n**置信度：** 中高",
         mtime=1_700_002_000)
    _add(ws, "以_A_股_深交所_为主市场_H_股仅作可比与折价参考",
         "000333.SZ_人民币计价_A_股普通股-2026-12-08",
         "美的集团-000333-巴菲特框架研究-2026-12-08.md",
         "美的集团（000333.SZ）巴菲特框架研究",
         "| 置信度 | **中**（财报与价格可靠） |",
         mtime=1_700_002_100)
    _add(ws, "是_按美股_NASDAQ_研究_美元计价_US_GAAP_口径",
         "是_AAPL_纳斯达克_无类别歧义-2026-12-08",
         "苹果-AAPL-巴菲特框架研究-2026-12-08.md",
         "苹果（AAPL · NASDAQ）巴菲特框架研究",
         "| 质量分 | **88 / 100**\n| 置信度 | **80%**（10-K 数据）",
         mtime=1_700_002_200)
    # 港股 / 韩股
    _add(history, "港股", "0700.HK-2026-10-29",
         "腾讯控股-0700.HK-巴菲特框架研究-2026-10-29.md",
         "腾讯控股（0700.HK）巴菲特框架研究",
         "**结论：** 便宜（置信度：中）", mtime=1_700_000_100)
    _add(history, "韩股", "000660.KS-2026-10-29",
         "SK海力士-000660.KS-巴菲特框架研究-2026-10-29.md",
         "SK海力士（000660.KS）巴菲特框架研究",
         "**结论：** 略贵（置信度：中）", mtime=1_700_000_200)
    # 无法识别代码的主题报告（短标识保留）
    _add(history, "A股", "资源化工三杰-2026-11-05",
         "紫金洛钼万华估值对比-2026-11-05.md",
         "紫金矿业、洛阳钼业、万华化学：资源与化工估值对比（2026-11-05）",
         "", mtime=1_700_000_300)
    # 长垃圾 code → 空；未知市场
    _add(history, "其他市场",
         "这是一个特别长的无法识别标识符用来测试代码截断-2026-01-01",
         "某主题研究-2026-01-01.md", "某主题研究", "", mtime=1_700_000_400)
    _add(history, "未知板块", "专题甲-2026-01-02",
         "主题研究-2026-01-02.md", "主题研究乙", "", mtime=1_700_000_500)
    return ri.scan_all()


# ---------------------------------------------------------------- 纯函数

@pytest.mark.parametrize("raw_title,raw_code,hint,expected", [
    # 3 份脏数据的真实形态
    ("贵州茅台（600519.SH）巴菲特框架研究",
     "600519.SH_上交所主板_A_股_人民币普通股", "A股", "600519.SH"),
    ("美的集团（000333.SZ）巴菲特框架研究",
     "000333.SZ_人民币计价_A_股普通股", "A股", "000333.SZ"),
    ("苹果（AAPL · NASDAQ）巴菲特框架研究",
     "是_AAPL_纳斯达克_无类别歧义", "美股", "AAPL"),
    # 港股 5 位补零 / 韩股 / 美股带点
    ("腾讯控股（0700.HK）巴菲特框架研究", "0700.HK", "港股", "00700.HK"),
    ("SK海力士（000660.KS）巴菲特框架研究", "000660.KS", "韩股", "000660.KS"),
    ("伯克希尔（BRK.B）巴菲特框架研究", "BRK.B", "美股", "BRK.B"),
    # 裸 6 位结合市场/代码段
    ("宁德时代（300750.SZ）巴菲特框架研究", "300750", "A股", "300750.SZ"),
    ("无代码标题", "300750", "A股", "300750.SZ"),
    ("无代码标题", "600519", "A股", "600519.SH"),
    ("无代码标题", "000660", "韩股", "000660.KS"),
    # 旧目录重复后缀不污染 code
    ("苹果（AAPL）巴菲特框架研究", "AAPL-2", "美股", "AAPL"),
    # 无法识别：短标识保留，长句丢弃
    ("紫金矿业、洛阳钼业、万华化学：资源与化工估值对比（2026-11-05）",
     "资源化工三杰", "A股", "资源化工三杰"),
    ("某主题研究", "这是一个特别长的无法识别标识符用来测试截断", None, ""),
    # 括号里的日期/交易所缩写不能当代码
    ("某公司（2026-11-05）估值", "专题甲", None, "专题甲"),
    ("苹果（AAPL · NASDAQ）巴菲特框架研究", "AAPL", None, "AAPL"),
])
def test_extract_code_variants(raw_title, raw_code, hint, expected):
    assert ri.extract_code(raw_title, raw_code, "研究", hint) == expected


def test_extract_code_us_stoplist_not_used_alone():
    # 标题括号里只有 NASDAQ（无 ticker），不应把 NASDAQ 当代码
    assert ri.extract_code("苹果（NASDAQ）研究", "", "", None) == ""
    # 目录名里只有 US/GAAP 噪声 token 时同样不会产出美股代码
    code = ri.extract_code("某主题", "US_GAAP_口径", "", None)
    assert ri.market_from_code(code) is None
    assert len(code) <= 12


@pytest.mark.parametrize("raw_market,raw_title,code,expected", [
    ("A股_上交所", "", "600519.SH", "A股"),
    ("以_A_股_深交所_为主市场_H_股仅作可比与折价参考", "", "000333.SZ", "A股"),
    ("是_按美股_NASDAQ_研究_美元计价_US_GAAP_口径", "", "AAPL", "美股"),
    ("港股", "", "00700.HK", "港股"),
    ("韩股", "", "000660.KS", "韩股"),
    ("美股", "", "存储三巨头", "美股"),          # 短标识 + 关键词
    ("其他市场", "某主题研究", "", "未知"),      # 不强行猜 A股
    ("", "", "", "未知"),
])
def test_infer_market(raw_market, raw_title, code, expected):
    assert ri.infer_market(raw_market, raw_title, code) == expected


@pytest.mark.parametrize("title,expected", [
    ("是_苹果（AAPL）无类别歧义", "苹果（AAPL）巴菲特框架研究"),
    ("是" + "按" * 70 + "（AAPL）", "苹果（AAPL）巴菲特框架研究"),
    ("苹果（AAPL）巴菲特框架研究", "苹果（AAPL）巴菲特框架研究"),
    ("存储三巨头与 SK 海力士 ADR：周期位置与公允价值",
     "存储三巨头与 SK 海力士 ADR：周期位置与公允价值"),
])
def test_normalize_title(title, expected):
    code = "AAPL" if "AAPL" in title else "存储三巨头"
    assert ri.normalize_title(title, "苹果", code) == expected


def test_derive_name_from_dirty_prefix():
    assert ri.derive_name("是_苹果（AAPL）无类别歧义", "AAPL") == "苹果"
    assert ri.derive_name("贵州茅台（600519.SH）巴菲特框架研究", "600519.SH") == "贵州茅台"


@pytest.mark.parametrize("head,expected", [
    ("| 质量分 | **88 / 100**（生意 24/25）", (88, "88")),
    ("| 质量评分 | **82 / 100**（生意质量 34/40）", (82, "82")),
    ("**质量分：72.0/100**", (72, "72.0")),
    ("质量分：None", (None, None)),
    ("质量分：abc", (None, None)),
    ("无质量分", (None, None)),
])
def test_parse_quality(head, expected):
    assert ri.parse_quality(head) == expected


@pytest.mark.parametrize("head,value,label", [
    ("**置信度** | **0.68（中高）**——财报扎实", 68, "中高"),
    ("| 置信度 | **中**（财报与价格可靠）", 50, "中"),
    ("| 置信度 | **80%**（10-K 数据）", 80, "高"),
    ("**置信度：中高**", 70, "中高"),
    ("> **结论：** 合理（置信度：中）", 50, "中"),
    ("**置信度：低**", 15, "低"),
    ("**置信度：中低**", 35, "中低"),
    ("置信度：None", None, None),
    ("## 0. 结论与置信度\n\n正文无取值", None, None),
])
def test_parse_confidence(head, value, label):
    got_value, got_label, raw = ri.parse_confidence(head)
    assert (got_value, got_label) == (value, label)
    if value is None:
        assert raw is None


def test_confidence_label_bands():
    assert ri.confidence_label_for(85) == "高"
    assert ri.confidence_label_for(70) == "中高"
    assert ri.confidence_label_for(50) == "中"
    assert ri.confidence_label_for(35) == "中低"
    assert ri.confidence_label_for(15) == "低"


# ---------------------------------------------------------------- 扫描/版本

def _rows():
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM reports").fetchall()]


def test_scan_fixes_three_dirty_rows(scanned):
    rows = _rows()
    assert len(rows) == 10
    by_raw = {r["raw_code"]: r for r in rows}

    maotai = by_raw["600519.SH_上交所主板_A_股_人民币普通股"]
    assert maotai["code"] == "600519.SH" and maotai["market"] == "A股"
    assert maotai["raw_market"] == "A股_上交所"
    assert maotai["quality"] == "88"          # TEXT 亲和读回字符串，API 统一 int
    assert maotai["confidence"] == "70" and maotai["confidence_label"] == "中高"

    midea = by_raw["000333.SZ_人民币计价_A_股普通股"]
    assert midea["code"] == "000333.SZ" and midea["market"] == "A股"
    assert midea["raw_market"].startswith("以_A_股_深交所")
    assert midea["confidence"] == "50" and midea["confidence_label"] == "中"

    apple = by_raw["是_AAPL_纳斯达克_无类别歧义"]
    assert apple["code"] == "AAPL" and apple["market"] == "美股"
    assert apple["raw_market"].startswith("是_按美股")
    assert apple["quality"] == "88"
    assert apple["confidence"] == "80" and apple["confidence_label"] == "高"
    assert apple["raw_confidence"].startswith("80%")


def test_scan_raw_fields_and_short_identifiers(scanned):
    rows = _rows()
    assert all(r["raw_code"] is not None and r["raw_market"] is not None for r in rows)
    assert all(len(r["code"] or "") <= 12 for r in rows)
    thematic = [r for r in rows if r["code"] == "资源化工三杰"]
    assert thematic and thematic[0]["market"] == "A股"
    unknown = [r for r in rows if r["market"] == "未知"]
    assert len(unknown) == 2
    assert {r["code"] for r in unknown} == {"", "专题甲"}
    # quality/confidence 不出现 "None" 字符串
    assert all(r["quality"] != "None" and r["confidence"] != "None" for r in rows)


def test_same_day_versions_and_latest(scanned):
    rows = [r for r in _rows() if r["code"] == "300750.SZ" and r["report_date"] == "2026-12-09"]
    assert len(rows) == 2
    assert sorted(int(r["version"]) for r in rows) == [1, 2]
    latest = [r for r in rows if r["is_latest"] == 1]
    assert len(latest) == 1
    # workshop（mtime 较晚）是第 2 版
    assert latest[0]["version"] == 2 and latest[0]["source"] == "workshop"


def test_rescan_idempotent(scanned):
    before = {r["id"]: r for r in _rows()}
    result = ri.scan_all()
    after = {r["id"]: r for r in _rows()}
    assert result["db_before"] == result["db_after"] == len(before)
    assert set(after) == set(before)
    for rid, row in after.items():
        assert row["version"] == before[rid]["version"]
        assert row["is_latest"] == before[rid]["is_latest"]
        assert row["created_at"] == before[rid]["created_at"]
        assert row["raw_code"] == before[rid]["raw_code"]
    assert result["stats"]["duplicate_rows"] == 1
    assert result["stats"]["long_code"] == 0
    assert result["stats"]["unknown_market"] == 2


# ---------------------------------------------------------------- API

def test_list_default_latest_only(client, scanned):
    body = client.get("/api/reports").json()
    assert body["total"] == 9                      # 10 - 被隐藏的旧版本
    ningde = [it for it in body["items"] if it["code"] == "300750.SZ"]
    assert len(ningde) == 1
    assert ningde[0]["version"] == 2 and ningde[0]["is_latest"] is True
    assert body["counts_by_source"] == {"history": 5, "workshop": 4}
    assert body["counts_by_market"]["A股"] == 4
    assert body["counts_by_market"]["美股"] == 1
    assert body["counts_by_market"]["未知"] == 2
    assert body["counts_by_rating"]["增持"] == 1


def test_list_all_versions(client, scanned):
    body = client.get("/api/reports", params={"all_versions": 1}).json()
    assert body["total"] == 10
    ningde = [it for it in body["items"] if it["code"] == "300750.SZ"]
    assert sorted(it["version"] for it in ningde) == [1, 2]
    body2 = client.get("/api/reports", params={"latest_only": "false"}).json()
    assert body2["total"] == 10


def test_list_filters_source_rating_market_q(client, scanned):
    assert client.get("/api/reports", params={"source": "工坊"}).json()["total"] == 4
    assert client.get("/api/reports", params={"source": "workshop"}).json()["total"] == 4
    assert client.get("/api/reports", params={"source": "大土豆"}).json()["total"] == 5
    assert client.get("/api/reports", params={"source": "history"}).json()["total"] == 5
    assert client.get("/api/reports", params={"rating": "增持"}).json()["total"] == 1
    assert client.get("/api/reports", params={"market": "美股"}).json()["total"] == 1
    assert client.get("/api/reports",
                      params={"source": "工坊", "rating": "增持"}).json()["total"] == 1
    hit = client.get("/api/reports", params={"q": "茅台"}).json()
    assert hit["total"] == 1 and hit["items"][0]["code"] == "600519.SH"
    # 分面计数：来源筛选不折叠来源自身计数
    body = client.get("/api/reports", params={"source": "工坊"}).json()
    assert body["counts_by_source"] == {"history": 5, "workshop": 4}


def test_list_sort_and_pagination(client, scanned):
    body = client.get("/api/reports", params={"sort": "quality_desc"}).json()
    qualities = [it["quality"] for it in body["items"]]
    rated = [q for q in qualities if q is not None]
    assert rated == sorted(rated, reverse=True)
    assert body["items"][0]["quality"] == 88
    # 未知参数/非法排序不报错，回退默认
    assert client.get("/api/reports", params={"sort": "bogus", "foo": "bar"}).status_code == 200
    # limit/offset
    page1 = client.get("/api/reports", params={"limit": 3, "offset": 0}).json()
    page2 = client.get("/api/reports", params={"limit": 3, "offset": 3}).json()
    assert page1["total"] == page2["total"] == 9
    assert len(page1["items"]) == len(page2["items"]) == 3
    assert {it["id"] for it in page1["items"]}.isdisjoint({it["id"] for it in page2["items"]})


def test_list_field_contract(client, scanned):
    body = client.get("/api/reports", params={"q": "苹果"}).json()
    item = body["items"][0]
    for field in ("id", "code", "market", "name", "report_date", "title", "rating",
                  "quality", "confidence", "confidence_label", "source",
                  "version", "is_latest", "raw_code", "raw_market", "raw_title"):
        assert field in item
    assert item["code"] == "AAPL" and item["market"] == "美股"
    assert isinstance(item["quality"], int)
    assert isinstance(item["confidence"], int)
    assert item["confidence_label"] == "高"
    # 质量分统一为 int（文本 "82" 读回后由 API 转 int）
    ningde = [it for it in client.get("/api/reports").json()["items"]
              if it["code"] == "300750.SZ"][0]
    assert ningde["quality"] == 82
    # 无质量分报告必须返回 null 而不是 "None"
    no_quality = client.get("/api/reports", params={"q": "资源化工三杰"}).json()["items"][0]
    assert no_quality["quality"] is None


def test_detail_versions(client, scanned):
    items = client.get("/api/reports", params={"all_versions": 1}).json()["items"]
    ningde = {it["version"]: it for it in items if it["code"] == "300750.SZ"}
    d2 = client.get(f"/api/reports/{ningde[2]['id']}").json()
    assert d2["version"] == 2 and d2["is_latest"] is True
    assert isinstance(d2["artifacts"], list)
    assert [v["version"] for v in d2["versions"]] == [1]
    assert d2["versions"][0]["id"] == ningde[1]["id"]
    assert d2["versions"][0]["rating"] == "中性"
    # 最新版之外的版本打开时能看到第 2 版
    d1 = client.get(f"/api/reports/{ningde[1]['id']}").json()
    assert [v["version"] for v in d1["versions"]] == [2]


# ---------------------------------------------------------------- 评级词表 / legacy 待办分离

@pytest.mark.parametrize("body,expected", [
    ("**结论：** 偏贵（置信度：中）", "偏贵"),
    ("**结论：** 很贵（置信度：低）", "很贵"),
    ("**结论：** 极度昂贵（置信度：中低）", "极度昂贵"),
    ("评级：极贵", "极贵"),
    ("评级：非常贵", "非常贵"),
    ("评级：高估", "高估"),
    ("评级：合理偏贵", "合理偏贵"),
    ("评级：昂贵", "昂贵"),
    # 不误提取：“高估值”是描述词；多公司表格结论不是单一评级
    ("评级：高估值偏高", None),
    ("结论：三家里 SK 海力士最接近公允，美光/闪迪仍贵。", None),
    ("| 公司 | 结论 |\n|---|---|\n| 美光 | 昂贵；等 |\n| SK 海力士 | 合理偏低；等 |", None),
])
def test_rating_regex_vocabulary(body, expected):
    m = ri.RATING_RE.search(body)
    assert (m.group(1) if m else None) == expected


def test_rating_extraction_synonyms_and_multi_company_empty(vault, tmp_db):
    history, _out = vault
    _add(history, "A股", "300308.SZ-2026-10-29", "报告.md", "中际旭创（300308.SZ）",
         "**结论：** 1.6T 景气是真的；偏贵。\n\n> **结论：** 偏贵（置信度：中）｜不构成投资建议。")
    _add(history, "A股", "688825.SH-2026-10-29", "报告.md", "长鑫科技（688825.SH）",
         "**结论：** 峰值利润付了太高价格。\n\n> **结论：** 很贵（置信度：低）｜不构成投资建议。")
    _add(history, "美股", "LITE-2026-10-29", "报告.md", "Lumentum（LITE）",
         "**结论：** 现价是乐观 DCF 的 1.6 倍；极度昂贵。\n\n> **结论：** 极度昂贵（置信度：中低）｜不构成投资建议。")
    # 多公司表：每行结论不同，无单一评级，保持为空
    _add(history, "美股", "存储三巨头-2026-11-05", "报告.md", "存储三巨头与 SK 海力士 ADR",
         "**一句话结论：** 三家里 SK 海力士最接近公允，美光/闪迪仍贵。\n\n"
         "| 公司 | 代码 | 结论 |\n|---|---|---|\n| 美光 | MU | 昂贵；等 |\n"
         "| SK 海力士 | 000660.KS | 合理偏低；等更深折扣 |")
    ri.scan_all()
    with db.connect() as conn:
        rows = {r["code"]: dict(r) for r in conn.execute("SELECT code,rating FROM reports").fetchall()}
    assert rows["300308.SZ"]["rating"] == "偏贵"
    assert rows["688825.SH"]["rating"] == "很贵"
    assert rows["LITE"]["rating"] == "极度昂贵"
    assert rows["存储三巨头"]["rating"] is None


_LEGACY_ONLY_BODY = (
    "价格日：2026-12-09 收盘 10.00 元\n"
    "币种：人民币\n"
    "**评级：** 偏贵\n"
    "质量评分：80 / 100（生意 20/25、护城河 20/25、财务 20/25、治理 20/25）\n"
    "置信度：中高\n"
    "基准价值 8.00 元\n"
)


def test_legacy_only_not_pending_but_real_review_and_blocked_are(vault, tmp_db, client):
    history, _out = vault
    # 仅 legacy issue（旧稿提取）→ 不计入待办
    _add(history, "A股", "600000.SH-2026-12-09", "报告.md", "甲公司（600000.SH）",
         _LEGACY_ONLY_BODY)
    # legacy + 实质 review issue（安全边际不符）→ 计入待办
    _add(history, "A股", "600001.SH-2026-12-09", "报告.md", "乙公司（600001.SH）",
         _LEGACY_ONLY_BODY + "安全边际：20%\n")
    # legacy + blocked（价格过期）→ 计入待办
    _add(history, "A股", "600002.SH-2026-12-09", "报告.md", "丙公司（600002.SH）",
         _LEGACY_ONLY_BODY.replace("2026-12-09 收盘", "2026-03-16 收盘"))
    ri.scan_all()

    everything = client.get("/api/reports").json()
    assert everything["total"] == 3
    by_code = {it["code"]: it for it in everything["items"]}
    assert by_code["600000.SH"]["audit"]["status"] == "review"
    assert [i["code"] for i in by_code["600000.SH"]["audit"]["issues"]] == ["legacy"]
    assert by_code["600000.SH"]["legacy_only"] is True
    assert by_code["600001.SH"]["legacy_only"] is False
    assert by_code["600002.SH"]["legacy_only"] is False
    assert by_code["600000.SH"]["rating"] == "偏贵"
    # 旧稿不补造评分/置信度，仍可查看
    assert by_code["600000.SH"]["quality"] == 80
    assert by_code["600000.SH"]["confidence"] == 70

    pending = client.get("/api/reports?audit_status=pending").json()
    assert pending["total"] == 2
    assert {it["code"] for it in pending["items"]} == {"600001.SH", "600002.SH"}
    home_pending = client.get("/api/reports?limit=0&audit_status=pending").json()
    assert home_pending["total"] == 2 and home_pending["items"] == []

    legacy = client.get("/api/reports?audit_status=legacy").json()
    assert legacy["total"] == 1
    assert [it["code"] for it in legacy["items"]] == ["600000.SH"]
    # 不破坏现有 review / blocked 语义：review 仍包含 legacy-only 旧稿
    review = client.get("/api/reports?audit_status=review").json()
    assert review["total"] == 2
    assert {it["code"] for it in review["items"]} == {"600000.SH", "600001.SH"}
    blocked = client.get("/api/reports?audit_status=blocked").json()
    assert blocked["total"] == 1 and blocked["items"][0]["code"] == "600002.SH"
    assert client.get("/api/reports?audit_status=passed").json()["total"] == 0
    assert pending["counts_by_audit"] == {
        "pending": 2, "legacy": 1, "review": 2, "blocked": 1, "passed": 0, "checked": 0, "independent": 0,
    }
    assert legacy["counts_by_audit"] == pending["counts_by_audit"]
