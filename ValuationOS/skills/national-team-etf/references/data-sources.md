# 数据源清单

所有接口均需带 `User-Agent`（伪装浏览器）；交易所接口还必须带对应 `Referer`。所有取数都要有重试与降级，**任何一个源失败都不允许中断整个流程**。

## 1. 上交所 ETF 日频份额（首选）

```
https://query.sse.com.cn/commonQuery.do
  ?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L
  &pageHelp.pageSize=1200
  &STAT_DATE=YYYY-MM-DD
```

- `Referer: https://www.sse.com.cn/`
- 返回 `result[]`，取 `SEC_CODE`（代码）与 `TOT_VOL`（总份额）
- **`TOT_VOL` 单位是万份**，除以 1e4 得亿份
- **可回溯任意历史交易日**——这是唯一能补齐历史份额的源，务必优先用
- 当日数据要等盘后清算交收完成才发布，通常 18:00~21:00 陆续更新；未披露时该日返回空

## 2. 深交所 ETF 份额（仅最新一期）

```
https://www.szse.cn/api/report/ShowReport/data
  ?SHOWTYPE=JSON&CATALOGID=1945&TABKEY=tab1&PAGENO=<页码>
```

- `Referer: https://www.szse.cn/`
- 字段 `dqgm` = 当前规模（万份），即当日份额；`syswh` 之类字段不要用
- 全表约 772 只、共 78 页，需翻页取全
- **只提供最新一期，不支持历史回溯**。因此深市 5 只没有日频历史序列，无法参与「逐日净申购」序列与排名

## 3. 东财实时快照（仅兜底）

```
https://push2.eastmoney.com/api/qt/stock/get
  ?secid=<1.沪市 / 0.深市>&fields=f84,f116
```

- `f84` = 总份额（份），`f116` = 总市值（元），`f116/f84` = 单位净值近似
- **`f84` 实测滞后 T-1**：白天拿到的仍是前一交易日的份额
- **禁止用 `f84` 覆盖交易所官方份额**。只在官方数据缺失时兜底
- 该接口有限流，连续请求会 `RemoteDisconnected`，需退避重试

## 4. 日频行情与成交额

```
https://push2his.eastmoney.com/api/qt/stock/kline/get
  ?secid=<1.沪市 / 0.深市>&fields1=f1,f2&fields2=f51,f53,f57&klt=101&fqt=0
  &beg=YYYYMMDD&end=YYYYMMDD
```

- `klt=101` 日线，`fqt=0` 不复权
- `fields2` 里 `f51`=日期、`f53`=收盘、`f57`=成交额（元）
- 沪深300 用 `secid=1.000300`
- 该接口限流较严，失败时用新浪兜底

**新浪兜底（只有成交量，没有成交额）**：

```
https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData
  ?symbol=sh510300&scale=240&ma=no&datalen=<N>
```

用 `volume × (H+L+C)/3` 估算成交额。实测与真实 VWAP 误差 < 0.5%（512100 于某日：估算 2.6527 vs 实际 2.6528），可接受。估算值要打标记，与精确值区分。

## 5. 基金单位净值序列

```
https://api.fund.eastmoney.com/f10/lsjz
  ?fundCode=<6位代码>&pageIndex=<n>&pageSize=20
```

- `Referer: https://fundf10.eastmoney.com/`
- 返回 `Data.LSJZList[]`，取 `FSRQ`（日期）与 `DWJZ`（单位净值）
- 需翻页；**`endDate` 参数绝不要硬编码成某个固定日期**，否则净值永远停在旧日期（曾因此把当日净申购算成 +0.0 亿）

## 6. 持有人结构（存量锚，半年/年度）

来自基金定期报告披露的持有人结构：

- **机构持有比例**、**个人持有比例**、**内部持有比例**、**报告期末总份额**
- 三档归因中的「存量」= `(机构% + 内部%) × 总份额`
- **内部持有也算非个人**，必须计入。例：某沪深300ETF 机构 61.65% + 内部 5.40% = 67.05% × 189.15 亿份 = 126.83 亿份
- 该数据一年只有两次（半年报 / 年报），`scripts/data/etf_holders.json` 已内置历史各期，**新报告期发布后需人工补录**

## 7. 缓存文件清单（`scripts/data/`）

| 文件 | 内容 | 是否增量 |
|---|---|---|
| `etf_rows.json` | 16 只清单 + 6 月末份额/机构份额/个人占比 + 当前份额与价格 | 每次覆盖当前值，基准字段不动 |
| `etf_holders.json` | 各报告期持有人结构 | 人工维护，半年一次 |
| `sse_daily.json` | 沪市 11 只日频份额 | **只增不改** |
| `szse_share.json` | 深市份额（按日期） | 只增不改 |
| `nav_series.json` | 沪市 11 只日频净值 | 只增不改 |
| `turnover.json` | 11 只日频成交额 | 只增不改 |
| `px_hist.json` | 16 只日频收盘价 | 只增不改 |
| `hs300.json` | 沪深300 日收盘 | 只增不改 |
| `nav630.json` / `nav2506.json` | 6/30 与上年 6/30 净值快照（同比环比基准） | 静态 |
| `template.html` | 页面模板，含 `__PAYLOAD__` 占位符 | 静态 |

**所有增量文件必须「以旧缓存为基底 + update 新增日期」，禁止 `out = {}` 全量覆盖。** 否则一次接口失败就丢掉全部历史，反推模型系数会从 0.71 崩到 3.13。

## 8. 限流与失败处理

- 统一用带退避的重试（3 次，间隔 0.8s / 1.6s）
- 单只 ETF 失败不影响其余：跳过 + 沿用旧值 + 打印警告
- 交易日历取不到时，退化为「近 8 个自然日逐个探测」
- 东财整体挂掉时仍能出页面：份额走交易所、价格走缓存、模型沿用旧系数

## 9. 数据单位换算表

| 原始字段 | 单位 | 换算 |
|---|---|---|
| 上交所 `TOT_VOL` | 万份 | ÷ 1e4 → 亿份 |
| 深交所 `dqgm` | 万份 | ÷ 1e4 → 亿份 |
| 东财 `f84` | 份 | ÷ 1e8 → 亿份 |
| 东财 `f116` | 元 | ÷ 1e8 → 亿元 |
| 成交额 `f57` | 元 | ÷ 1e8 → 亿元 |
