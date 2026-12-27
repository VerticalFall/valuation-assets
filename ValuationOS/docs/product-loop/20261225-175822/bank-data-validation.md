# 银行数据源先导验证（批次 3 · 条目 4 Step 0）

- 验证时点：2026-12-25 18:31–18:39（Asia/Shanghai，周五；A 股已收盘；港股 12-24 半日市后 12-25 休市）
- 环境：`backend\.venv\Scripts\python.exe` + akshare **1.20.70**；仓库当前未改动 akshare。
- 方法：每个探针在独立子进程中运行并设硬超时（60–150s），只读抓取；未写任何业务数据。
  - 探针脚本：`docs/product-loop/20261225-175822/bank-data-probe.py`
  - 原始输出：`bank-data-probe-output.json`（主探针）、`bank-data-probe-hk.json`（港股池 20 码逐只核验）
- 采样：A 股 招商银行 600036、宁波银行 002142、北京银行 601169（+ 工商银行 601398、张家港行 002839 抽核）；港股 汇丰控股 00005、招商银行 03968（+ 港股核心池 20 码全量核验）；美股 JPM（仅探测）。

## 0. 结论摘要

| 项 | 结论 |
|---|---|
| A 股行情 | **东财 `stock_zh_a_spot_em` 当前被本机 IP 限流**（`Push2RateLimitError`，18:31 与 18:33 两次均为 0.1s 内失败）；**腾讯 `stock_zh_a_spot_tx` 可用**（4.0s，5585 行，含最新价/PB/PE_TTM/总市值），作为 A 股行情主源，东财为备源。 |
| A 股财务 | **东财 `stock_financial_analysis_indicator_em(symbol="600036.SH", indicator="按报告期")` 可用**，且**包含银行专项指标**：不良率 `NONPERLOAN`、拨备覆盖率 `BLDKBBL`、核心一级资本充足率 `HXYJBCZL`、净息差 `NET_INTEREST_MARGIN`（部分公司/报告期为 NaN）。 |
| A 股分红 | **巨潮 `stock_dividend_cninfo(symbol)` 可用**（1.2s，含 `报告时间` 如“2025年报/2025半年报”、`派息比例`（每 10 股）、`分红类型`），可按财年归集 DPS。 |
| 港股行情 | 东财 `stock_hk_spot_em` 同样被限流；**新浪 `stock_hk_spot_sina` 可用**（10–11s，2807 行，含最新价与 `日期时间`=2026-12-24 12:08）。`stock_zh_ah_spot_tx`（2s，220 行）可作 A+H 的 H 股价格备源。 |
| 港股财务 | **东财 `stock_financial_hk_analysis_indicator_em(symbol, indicator="报告期")` 可用**（0.2s/只，9 行：年报+季/中报），含 BPS、BASIC_EPS、EPS_TTM、ROE_AVG、CURRENCY；**无 NPL/拨备/CET1/净息差、无披露日**。 |
| 港股分红 | **`stock_hk_dividend_payout_em(symbol)` 可用**（0.1s/只），含 `财政年度`、`分配类型`、`分红方案`（文本可解析港元/人民币/美元每股派息与“相当于港币 X 元”）。 |
| 历史 PB/PE | **百度 `stock_zh_valuation_baidu` / `stock_hk_valuation_baidu`（indicator=市净率 / 市盈率(TTM) / 总市值，period=近五年/近一年）可用**：A 股 600036 市净率 914 行（最新 2026-12-25=0.94，与腾讯快照 PB 0.94 一致）、市盈率(TTM) 914 行（最新 7.27，与腾讯 pe_ttm 7.27 一致）；港股 00005 市净率 913 行（最新 2026-12-24=1.37）。首调约 8s（预热），其后 0.1–1s/次。 |
| 汇率 | **中国外汇交易中心 `fx_spot_quote()` 可用**（0.25s）：HKD/CNY 中价 ≈ 0.8524、USD/CNY ≈ 6.6812。用于港股价（HKD）与财报币种（CNY/HKD）换算。 |
| 港股标的核验 | 核心池 20 码中 **恒生银行 00011 已不可取**（新浪港股快照无此码、东财三项财务返回 None、分红 0 行、百度 PB 最后日期 2026-01-27 → 已私有化退市），**剔除后固化 19 家**（14 内银 H + 5 香港本地及国际）；其余 19 码在快照/财务/分红/历史均可得。 |
| 美股 | 东财 `stock_us_spot_em` 被限流；`stock_financial_us_analysis_indicator_em("JPM","年报")` 返回 `TypeError: 'NoneType' object is not subscriptable`；`stock_us_valuation_baidu("JPM","市净率")` 可返回 1254 行。**首批不纳入**，保留 `market` 字段与 `bank_us_enabled=false` 开关。 |
| 缺失/口径风险 | ① A 股行情无日期字段：`price_date` 取抓取日并标注；② 腾讯源为 `PE(TTM)`，东财源为 `市盈率-动态` → 落库 `pe` + `pe_kind` 区分，界面按实际来源标注；③ 港股国际大行（汇丰/渣打）东财指标 `CURRENCY` 行间在“美元/HKD”间跳变，但数值统一按**港元**列示（BPS 77.15、EPS_TTM 10.39 与 123.4 港元股价匹配），且百度 PB（1.37）与自算 股价/BPS（1.60）差约 14% → 港股 PB/PE 用 **自算（股价×汇率/BPS、EPS）**，百度仅用于历史序列与分位、总市值；④ 港股质量指标一律 null 并标“未获取”。 |

## 1. 调用耗时与限流表现

| 调用 | 采样 | 结果 | 耗时 | 限流/备注 |
|---|---|---|---:|---|
| `stock_zh_a_spot_em()` | 1 次（+1 次复测） | **失败** `Push2RateLimitError` | 0.14s | 东财 push2 行情 IP 限流（提示首次约 5 分钟、反复触发可 40 分钟+）；复测间隔仅 2 分钟，仍失败。**期间未再重复调用**。 |
| `stock_zh_a_spot_tx()` | 1 次 | 成功，5585 行 | 4.0s | 腾讯分页 200/页；不依赖东财。 |
| `stock_zh_ah_spot_tx()` | 2 次 | 成功，220 行 | 1.8–3.1s | A+H 的 H 股价备源。 |
| `stock_hk_spot_em()` | 1 次 | **失败** `Push2RateLimitError` | 0.11s | 同上。 |
| `stock_hk_spot_sina()` | 3 次 | 成功，2807 行 | 9.1–11.0s | 分页拉全量港股价；无 PB/PE。某次分组探针曾出现部分代码缺失（疑似当次返回不完整），全量复测 19/19 命中。 |
| `stock_financial_analysis_indicator_em()` | 600036/002142/601169/601398 + 复测 | 成功，84–103 行 | 0.1–0.8s/只 | 代码须带交易所后缀（`600036.SH` / `002142.SZ`），传错后缀报 `TypeError: 'NoneType' object is not subscriptable`。 |
| `stock_financial_analysis_indicator()`（新浪） | 600036 | 成功，11 行（2024 起） | 0.5s | 仅作交叉参考，未采用。 |
| `stock_financial_abstract()` | 600036 | 成功，80 指标×多期 | 0.6s | 无银行专项指标，未采用。 |
| `stock_financial_key_indicator_ths()` | 600036 | 成功，1200 行长表 | 0.2s | 指标名英文 key，未采用。 |
| `stock_financial_hk_analysis_indicator_em()` | 20 码 × 2（报告期/年度） | 19 成功、00011 失败 | 0.1–0.3s/只 | `indicator="报告期"` 同时含年报与季/中报（9 行）。 |
| `stock_hk_dividend_payout_em()` | 20 码 | 19 成功、00011 0 行 | 0.1–0.3s/只 | 文本方案需解析。 |
| `stock_dividend_cninfo()` | 600036 | 成功，27 行 | 1.2s | 全历史。 |
| `stock_history_dividend_detail()` | 600036 | 成功，28 行 | 0.3s | 不含报告期（财年归属难），未采用。 |
| `stock_zh_valuation_baidu()` | 600036 市净率 / 市盈率(TTM) / 总市值 | 成功 914 / 914 / 366 行 | 0.2s / 首调 7.8s / 1.1s | 首调预热慢；其后 0.1–1s。 |
| `stock_hk_valuation_baidu()` | 00005 市净率 / 市盈率(TTM) / 总市值 + 19 码市净率 | 成功 913 行 / 914 / 366；19/19 | 0.1–0.8s/次 | 稳定。 |
| `fx_spot_quote()` | 1 次 | 成功，25 对 | 0.25s | HKD/CNY 0.852/0.85278 → 中价 0.85239；USD/CNY 6.68123/6.68127。 |
| `stock_sgt_reference_exchange_rate_sse()` | 1 次 | 成功，2000 行 | 2.2s | 港股通参考汇率（买卖价差约 6%，未采用；用 CFETS 中间价）。 |
| `stock_us_spot_em()` | 1 次 | **失败** `Push2RateLimitError` | 0.11s | 美股首批不做。 |
| `stock_financial_us_analysis_indicator_em("JPM","年报")` | 1 次 | **失败** `TypeError` | 0.38s | 同上。 |
| `stock_us_valuation_baidu("JPM","市净率","近五年")` | 1 次 | 成功，1254 行 | 0.11s | 仅探测。 |

## 2. 指标 → 接口/字段映射（实现采用）

### 2.1 A 股（CN，42 家）

| 指标 | 接口（主 → 备） | 原始字段 | 口径/单位 | 备注 |
|---|---|---|---|---|
| 现价 `price` | `stock_zh_a_spot_tx` → `stock_zh_a_spot_em` | TX `zxj` / EM `最新价` | 元 | TX 4.0s 全市场；EM 当前限流。 |
| 价格日 `price_date` | 无日期字段 | — | 取抓取日（Asia/Shanghai） | `sources_json` 标注 `price_date_basis=fetch_date`；2026-12-25 抓取，百度当日 PB/PE 与快照一致。 |
| 市净率 `pb` | TX `pn` / EM `市净率` | — | 倍 | 600036: TX 0.94 == 百度 2026-12-25 0.94。 |
| PE `pe` + `pe_kind` | TX `pe_ttm`（`ttm`） / EM `市盈率-动态`（`dynamic`） | — | 倍 | 两个口径不同；落 `pe_kind`，不得混标。600036: 7.27（TTM，与百度一致）。 |
| 总市值 `market_cap` | TX `zsz`×1e8 / EM `总市值` | — | 元 | TX 单位为亿元；600036 11119.43 亿 == 百度 11119.43 亿。`market_cap_cny` 同值。 |
| 最新报告期 `report_period`/`disclosure_date` | `stock_financial_analysis_indicator_em(code.SH/SZ, "按报告期")` | `REPORT_DATE` / `NOTICE_DATE` | 日期 | 600036 最新 2026-09-30（三季报），披露 2026-10-31。 |
| BPS `bps` | 同上 | `BPS` | 元/股 | 最新报告期：600036 46.87；002142 37.12；601169 13.77。 |
| EPS `eps`（报告期累计） | 同上 | `EPSJB` | 元/股 | 2026Q3 累计：600036 4.57；002142 3.72；601169 1.00。 |
| 年报 EPS `eps_annual` | 同上（`REPORT_TYPE=年报`） | `EPSJB` | 元/股 | 2025 年报：600036 5.70；002142 4.29；601169 0.78。 |
| 加权 ROE `roe`（年报） | 同上（年报行） | `ROEJQ` ÷100 | 小数 | 2025 年报：600036 0.1344；002142 0.1311；601169 0.0611。**报告值**，默认假设预填时标“需可持续化”。 |
| 最新报告期 ROE `roe_latest` | 同上（最新行） | `ROEJQ` ÷100 | 小数 | 期间累计未年化：600036 0.101175（2026Q3）。 |
| 不良率 `npl_ratio` | 同上（最新行） | `NONPERLOAN` | % | **可得**：600036 0.94；002142 0.76；601169 1.29。 |
| 拨备覆盖率 `provision_coverage` | 同上 | `BLDKBBL` | % | **可得**：600036 389.39；002142 373.63；601169 200.59。 |
| 核心一级资本充足率 `cet1` | 同上 | `HXYJBCZL` | % | **可得**：600036 14.39（2026Q3）；002142 9.56；601169 9.20（与 EM 原始行核对一致）。 |
| 净息差 `nim` | 同上 | `NET_INTEREST_MARGIN` | % | **部分可得**：600036 1.82；002142 1.71；**601169 为 NaN**（2026Q3 与 2025 年报均缺）→ 缺失写 null；全量 42 家中 17 家缺失（见 §5）。 |
| 资本充足率/一级资本（附加） | 同上 | `NEWCAPITALADER`（资本充足率）/ `FIRST_ADEQUACY_RATIO`（一级资本充足率） | % | 600036 18.65 / 16.89；002142 14.51 / 11.18；601169 15.05 / 13.87；列为参考字段。 |
| DPS `dps` | `stock_dividend_cninfo(code)` | `派息比例` ÷10、`报告时间`、`分红类型` | 元/股 | 取**最新含“YYYY年报”的财年**，合并该财年全部派息（中期+年度）：600036 FY2025 = 10.13/10 + 10.03/10 = **2.016**。 |
| 支付率 `payout_ratio` | 计算 | `dps / eps_annual` | 小数 | 600036: 2.016 / 5.70 = 0.3537。 |
| 股息率 `dividend_yield` | 计算 | `dps / price` | 小数 | 600036: 2.016 / 44.09 = 0.0457。 |
| 历史 PB/PE/总市值 | `stock_zh_valuation_baidu(code, "市净率"/"市盈率(TTM)"/"总市值", "近五年"/"近一年")` | `date/value` | 倍 / 亿元 | 每只 1–2 次（历史 PB + PE）；近五年约 914 行。 |

### 2.2 港股（HK，19 家）

| 指标 | 接口 | 原始字段 | 口径/单位 | 备注 |
|---|---|---|---|---|
| 现价 `price` | `stock_hk_spot_sina()`（备：`stock_zh_ah_spot_tx()` 仅 A+H） | `代码`（补零 5 位）/`最新价`/`日期时间` | HKD | 19/19 命中；`price_date` 由 `日期时间` 取日期 → **2026-12-24**（12-25 港股休市）。 |
| 财报币种 `fin_currency` | `stock_financial_hk_analysis_indicator_em(code, "报告期")` | `CURRENCY` | 人民币→`CNY`；港元/美元→`HKD`* | *汇丰/渣打行间在“美元/HKD”跳变但数值按港元列示（见 §3）。 |
| 汇率 `fx_quote_to_fin` | `fx_spot_quote()` | 货币对 = `HKD/CNY` 买卖价中值 | 0.85239（2026-12-25） | `fin_currency=CNY` 时用 HKD/CNY；`HKD` 时 =1。 |
| 最新报告期 `report_period` | 同上（第 1 行） | `REPORT_DATE` | 日期 | 内银 H 最新 2026-09-30（Q3）；香港本地行 2026-06-30（中报）；汇丰/渣打 2026-09-30。 |
| BPS `bps` | 同上（最新行） | `BPS` | 财报/列示币种元/股 | 03968 46.87（CNY）；02388 29.60（HKD）；00005 77.15（HKD 列示）。 |
| EPS `eps` / `eps_ttm` / `eps_annual` | 同上 | `BASIC_EPS`（最新/年报）、`EPS_TTM`（最新行） | 同上 | 03968 最新 EPS 4.57、EPS_TTM 6.06、年报 EPS 5.70。 |
| ROE `roe`（年报） | 同上（`DATE_TYPE_CODE=001` 行） | `ROE_AVG` ÷100 | 小数 | **平均 ROE**（非加权）：03968 0.1202；01398 0.0897；00005 0.1101。`roe_basis` 标注“平均ROE·年报，报告值需可持续化”。 |
| ROE `roe_latest` | 同上（最新行） | `ROE_AVG` ÷100 | 小数 | 期间未年化：03968 0.0877（2026Q3）。 |
| 披露日 `disclosure_date` | — | 无字段 | — | **未获取**，写 null 并 flag。 |
| PB `pb` | **自算**：`price × fx_quote_to_fin / bps` | — | 倍 | 03968: 54.0×0.85239/46.87=0.982（百度 0.99 一致）；01398: 8.01×0.85239/11.239=0.607（百度 0.61 一致）；02388: 44.82/29.60=1.51（百度 1.32，口径差 14%）。 |
| PE `pe`（`pe_kind=ttm`） | **自算**：`price × fx_quote_to_fin / eps_ttm` | — | 倍 | 03968: 54×0.85239/6.062=7.59。 |
| 总市值 `market_cap` | `stock_hk_valuation_baidu(code, "总市值", "近一年")` 末行 | `value`×1e8 | HKD | 00005: 21101.46 亿 HKD = 123.4×171 亿股 ✓。`market_cap_cny = ×HKD/CNY`。 |
| DPS `dps`（HKD） | `stock_hk_dividend_payout_em(code)` | `财政年度`/`分配类型`/`分红方案` | HKD/股 | 取**最新含年度/四季度/末期分配的财年**，合并该财年全部派息；从文本解析港元金额（“每股派港币0.29元”/“相当于港币1.153271元”/“每股派港元0.783194元”）。03968 FY2025=1.153271+1.118595=2.271866 HKD；00005 FY2025=3.522942+0.777722+0.777678+0.783972=5.862314 HKD；02388 FY2025=1.255+0.29×3=2.125 HKD。 |
| 支付率/股息率 | 计算 | `dps / (eps_annual/fx)`、`dps / price` | 小数 | 03968: 2.2719/(5.70/0.85239)=0.3397；股息率 2.2719/54.0=0.0421。 |
| 质量指标 `npl_ratio/provision_coverage/cet1/nim` | — | 港股主要指标接口无此字段 | — | **未获取**，全部 null，`flags_json` 标 `quality_missing`。 |
| 历史 PB/PE | `stock_hk_valuation_baidu(code, "市净率"/"市盈率(TTM)", "近五年")` | `date/value` | 倍 | 19/19 可返回（约 900 行/只）。 |

### 2.3 数据源缺失汇总（先导抽样 4 只 A / 19 只 H；全量 42 A 实测见 §5）

| 指标 | A 股（抽样） | 港股（19 只） |
|---|---|---|
| price/pb/pe/market_cap | 4/4 可得（腾讯快照；EM 备源限流） | 19/19 可得（新浪价 + 自算 PB/PE + 百度市值） |
| BPS/EPS/年报 ROE | 4/4 | 19/19 |
| 披露日 | 4/4 | **0/19（未获取）** |
| 不良率 / 拨备覆盖率 / CET1 | 4/4（EM 指标字段） | **0/19（未获取）** |
| 净息差 | 3/4（601169 为 NaN） | **0/19（未获取）** |
| DPS（最新完整年度） | 4/4（巨潮） | 19/19（东财港股分红文本解析） |
| 5 年 PB/PE 历史 | 4/4（百度） | 19/19（百度） |

## 3. 口径与陷阱（已在实现中处理）

1. **PE 口径**：腾讯快照 `pe_ttm` 为 TTM，东财快照 `市盈率-动态` 为动态；DB 以 `pe` + `pe_kind` 区分并在 `sources_json` 记录 `quote_source`，不混标。
2. **A 股行情无日期**：`price_date` 取抓取日；`sources_json` 标 `price_date_basis: "fetch_date"`。港股 `price_date` 取新浪快照 `日期时间` 的日期（本次 2026-12-24，因 12-25 休市）。
3. **A 股 ROE 口径**：`ROEJQ` 为报告期加权 ROE；最新报告期（如 2026Q3）是**期间累计未年化**，年报行才是全年值。`roe` 落**年报**值（D9 默认假设预填来源），`roe_latest` 落最新报告期值并注明“期间累计”。
4. **A 股分红财年**：巨潮 `报告时间`（如“2025半年报/2025年报”）才能正确归集财年；`stock_history_dividend_detail` 无财年列，故不用。中期+年度必须合并（招行 FY2025 = 1.013 + 1.003 = 2.016 元）。
5. **港股国际大行币种**：`00005` 行 1（2026-09-30）CURRENCY=HKD、行 4（2025-12-31）CURRENCY=美元，但 BPS/EPS 数值同为港元列示（BPS 77.15、EPS_TTM 10.39；对应 USD BVPS ≈ $9.9/股）。实现：`fin_currency = "CNY" if "人民币" in CURRENCY else "HKD"`，并记录原始 CURRENCY 文本。
6. **港股 PB/PE 口径差异**：内地 H 股（CNY 财报）自算 PB 与百度一致；香港本地/国际行自算 PB 比百度高约 14%（中银香港 1.51 vs 1.32；汇丰 1.60 vs 1.37）。实现用自算（与 BPS/股价自洽，估值卡可复算），百度仅用于**历史序列与分位、总市值**。
7. **港股财年判定**：不同银行派息频率不同（汇丰“四季度分配”、中银香港“一季度/中期/三季度/年度分配+特别分配”、城商行仅“年度分配”）；规则：取**最新包含年度/四季度/末期/年终分配的财政年度**，合并该财年全部派息行，港元金额优先取“相当于港币/派港元/派港币”文本。
8. **港股不承诺披露日**：EM 港股指标无公告日，`disclosure_date` 写 null + flag。
9. **恒生银行 00011 已退市/私有化**：不进池；若未来池调整以核验脚本为准。
10. **A+H 拆行**：19 只港股中 14 只为 A+H（存 `dual_listed` 与 A 股对应代码），展示与市值各自独立，不合并。
11. **限流**：东财 push2 行情接口当前 IP 限流（A/H/US spot 同时失败），本实现不依赖它：A 股主用腾讯、港股主用新浪；东财仅用于财务指标（非 push2 的 datacenter 接口）与 A 股行情备源。刷新时逐只调用间设节流（默认 0.12–0.15s），每调用有超时+最多 2 次尝试。

## 4. 实现决策（相对 PM 条目 4 建议 schema 的增减）

- `bank_metrics` 在建议列之外新增：`market_cap_cny`、`pb_kind`、`pe_kind`、`fin_currency`、`fx_quote_to_fin`、`roe_latest`、`roe_latest_basis`、`eps_ttm`、`eps_annual`、`annual_report_period`、`annual_disclosure_date`、`pb_hist_median`、`pb_pct_5y`、`capital_adequacy`、`tier1`（后两列来自 EM 指标 `NEWCAPITALADER`/`FIRST_ADEQUACY_RATIO`，供质量参考）。原因：港股 FX/币种、PE 口径、年报/最新期 ROE 区分、分红财年与支付率可复算。
- `bank_pb_daily` 增加 `fetched_at`；`dividend_yield` 列保留但本轮写 null（无低成本历史股息率源，不造假）。
- `bank_metrics` 每行 `sources_json` 记录：quote_source、price_date_basis、financial 接口/报告期/年报期、dividend 接口/财年、history 来源、fx、fetched_at；`flags_json` 记录口径提示（`pe_ttm`/`quality_missing`/`hk_pb_computed`/`disclosure_missing`/`history_failed` 等）。
- 数据缓存目录：`backend/data/banks/cache/`（财报/分红按 `(market, code)` 缓存 7 天，`force_fundamentals` 可强制重抓）。行情与历史 PB/PE 每次刷新都重抓（历史为近五年窗口 UPSERT）。

## 5. 首次真实刷新实测（服务重启后，2026-12-25 18:47:06 → 18:48:47）

- 前置：停服 → `sqlite3.backup` 备份 `backend/data/valuationos.db.bak-20261225-184648`（26,394,624 字节）→ `desktop.ps1 -NoWindow` 重启（health 200；uvicorn PID 7192/10736）→ 新表 `bank_metrics / bank_pb_daily / bank_refresh_runs` 自动创建。
- 触发：`POST /api/banks/refresh {"force_fundamentals": true, "history": true}` → 202 `run_id=e4731663867e4e52a1992ddd1569607b`；并发再 POST → **409** `已有银行刷新在进行中`。
- 阶段耗时：quotes 0→18.2s，fundamentals 18.2→52.3s，history 52.3→102.8s；总耗时 **102.8s**（61 只全量首刷，含 61×2 次百度历史请求）。
- 结果：`status=succeeded`；`counts = {total:61, ok:61, stale:0, missing:0, cache_stale:0, CN:{42/42/0/0}, HK:{19/19/0/0}}`；history ok 61 / failed 0；warnings []；failed []；`quote_sources = {CN: tencent:stock_zh_a_spot_tx, HK: sina:stock_hk_spot_sina}`；FX = `HKD/CNY 0.852365, USD/CNY 6.68105`。
- 落库：`bank_metrics` 61 行、`bank_pb_daily` **55,742** 行（61 只 × 近五年）、`bank_refresh_runs` 1 行。
- 空值审计（`bank_metrics` 中 NULL 行数；缺失一律 null，不写 0）：
  - CN(42)：price/pb/pe/market_cap/bps/roe/eps_annual/dps/payout_ratio/dividend_yield 全 0 缺失；`npl_ratio` 0、`provision_coverage` 0、`cet1` **4**、`nim` **17**、`disclosure_date` 0。
  - HK(19)：price/pb/pe/market_cap/bps/roe/eps_annual/dps/payout_ratio/dividend_yield 全 0 缺失；`npl_ratio/provision_coverage/cet1/nim/disclosure_date` **19 全缺**（未获取 → null，flags 标 `quality_unavailable_hk`/`disclosure_missing`）。
- 源响应转存比对（重新抓原始快照与 `bank_metrics` 逐字段对比）：
  - A 股（腾讯 `stock_zh_a_spot_tx`，2026-12-25）：
    - 600036 招商银行 price 44.09 / pb 0.94 / pe 7.27 / market_cap 11119.43亿 → **MATCH**（4/4）
    - 002142 宁波银行 35.69 / 0.96 / 7.36 / 2356.82亿 → **MATCH**
    - 601169 北京银行 6.14 / 0.45 / 6.07 / 1298.18亿 → **MATCH**
    - 002839 张家港行 4.30 / 0.54 / 5.22 / 105.11亿 → **MATCH**
  - 港股（新浪 `stock_hk_spot_sina`，2026-12-24）价：00005 123.4 / 03968 54.0 / 01398 8.01 / 02388 44.82 → **MATCH**。
  - 00005 财务原值（EM 报告期首行）：BPS 77.148203、EPS_TTM 10.393908、CURRENCY=HKD → 与库一致；年报行 ROE_AVG 11.013627、BASIC_EPS 8.504848 → 库 `roe 0.110136`、`eps_annual 8.504848`。
  - 00005 FY2025 分红四行：3.522942 + 0.777722 + 0.777678 + 0.783972 = **5.862314** HKD → 库 `dps 5.862314`。
  - 601169 EM 原始首行：NONPERLOAN 1.29、BLDKBBL 200.59、HXYJBCZL 9.2、NEWCAPITALADER 15.05、FIRST_ADEQUACY_RATIO 13.87、NET_INTEREST_MARGIN NaN → 库一一对应（nim=None）。
- 抽查行示例：
  - 600036：pb 0.94、pe 7.27(ttm)、股息率 4.57%、roe 13.44%（2025 年报加权）、bps 46.87、dps 2.016、payout 35.37%、不良率 0.94%、拨备 389.39%、CET1 14.39%、NIM 1.82%、近 5 年 PB 中位 0.97 / 分位 41.03%（914 点）。
  - 03968（H）：price 54.0（2026-12-24）、pb 0.9821（自算，54×0.852365/46.87）、pe 7.59、股息率 4.21%、dps 2.271866 HKD、payout 33.97%。
  - 00005（H）：price 123.4、pb 1.5995（自算，HKD 计值 fx=1）、pe 11.87、dps 5.862314 HKD（payout 68.93%）、市值 21101.46 亿 HKD（人民币折算 17986 亿）。
- 概览：`GET /api/banks/overview?market=CN` → 42 行 / with_data 42 / stale 0 / as_of 2026-12-25；中位 PB 0.56、中位股息率 4.085%、中位 ROE 9.475%。HK → 19 行 / as_of 2026-12-24；中位 PB 0.5864、中位股息率 4.42%、中位 ROE 8.974%。
- 估值 API 实测（真实服务）：
  - 验收例（600036，BPS=10、ROE=12%、Ke=10%、g=3%、payout=30%、price=10、EPS=1）→ `fair_pb 1.285714`、`value 12.8571`、`margin 0.222222`、`implied_roe 0.10`、20% 观察价 `10.2857`、`primary_anchor=pb_roe`。
  - Ke=10%、g=10% → `valuation_available=false`，三锚 reason 均为「不适用：要求回报必须大于永续增长（Ke > g）」，`bands.watch_prices=null`，响应无 NaN/Infinity。
  - 600036 默认假设（ROE 13.44% 报告值 / Ke 10% / g 3% / payout 35.37% / BPS 46.87 / EPS 5.70 / price 44.09）：PB–ROE 69.90（margin 36.9%）、RI 54.03（18.4%）、DDM 29.67（-48.6%）、PE 交叉 28.80；三锚并列未加权；3×3 网格 ROE 11.4/13.4/15.4% × Ke 9/10/11%；三情景 PB–ROE 52.38 / 69.90 / 93.27。
- 备注：18:46 再次单次重试 `stock_zh_a_spot_em` 仍为 `Push2RateLimitError`（已停止重试）；刷新全程使用腾讯/新浪/CFETS/东财财务/巨潮/百度，未触碰 push2。

## 6. 美股复测（2026-12-25 晚）

- 时点：2026-12-25 21:2x–21:3x（Asia/Shanghai，周五夜；美股 12-24 收盘价为最新可得）；akshare **1.20.70** 未改。
- 方法：`docs/product-loop/20261225-175822/bank-data-probe-us.py`，每个探针在独立子进程运行并设硬超时 **≤15s**（只读，未写业务数据）；JPM/BAC 为主，名单 7 码（JPM/BAC/WFC/C/GS/MS/USB）的 PB 逐一探测。
- 结果总表：

| 调用 | 样本 | 结果 | 耗时 | 备注 |
|---|---|---|---:|---|
| `stock_us_spot_em()` | 1 次 | **失败** `Push2RateLimitError` | 1.1s | 东财 push2 行情仍限流（与 18:31 一致）；未重复重试 |
| `stock_us_spot_sina()` | 1 次 | **超时 >15s** | >15s | 全量美股列表 15s 内未返回（未再试） |
| `stock_us_name_sina()` | 1 次 | **超时 >15s** | >15s | 同上 |
| `stock_us_valuation_baidu("JPM","市净率","近五年")` | 1 次 | **成功**，1254 行 | 1.07s | 末值 2026-12-24 **2.35**（12-22 2.32）；`date/value` 两列 |
| 同上 BAC / WFC / GS / MS / C / USB | 各 1 次（USB 首调失败重试 1 次） | **成功**，各 1254 行 | 1.02–1.63s | 末值（12-24）：BAC 1.21、WFC 1.51、GS 2.15、MS 2.46、C 0.97、USB 1.40；USB 首调 `JSONDecodeError`（1.02s），重试成功（1.05s） |
| `stock_us_valuation_baidu("JPM","总市值","近一年")` | 1 次 | **成功**，251 行 | 1.06s | 末值 2026-12-24 **8272.22 亿**（12-23 8205.57）；C 1857.47 亿、USB 834.58 亿（同类调用 1.04s/1.02s） |
| `stock_us_hist_sina("JPM")` | 1 次 | **成功**，10276 行 | 1.26s | 列 `date/open/high/low/close/volume`；末行 2026-12-24 close **311.5** |
| 同上 BAC / WFC / USB | 各 1 次 | **成功**，9668–10056 行 | 1.20–2.32s | 末行 2026-12-24 close：BAC 47.45、WFC 79.84、USB 53.56 |
| `stock_financial_us_analysis_indicator_em("JPM","年报")` | 1 次 | **失败** `TypeError: 'NoneType' object is not subscriptable` | 1.3s | 与 18:31 一致；`累计季报` 同错（1.15s）、BAC 年报同错（1.15s） |
| 直连东财 `RPT_USF10_FN_GMAININDICATOR`（JPM.N, 001） | 1 次 | **返回数据为空** `{"result":null,"message":"返回数据为空","code":9201}` | 1.04s | 失败根因：主要指标报表无数据（不是代码映射；`RPT_USF10_INFO_ORGPROFILE` 直连可返回 `JPM.N`，1.02s） |
| `stock_financial_us_report_em("JPM", indicator="资产负债表", period="年报")` | 1 次 | **成功**，712 行 | 1.41s | 列：证券代码/股票代码/股票简称/报告期/报告类型/报告期名称/项目代码/**金额**/项目名称（长表，需按项目名/代码解析） |
| `stock_financial_us_report_em("JPM", indicator="综合损益表", period="年报")` | 1 次 | **成功**，813 行 | 1.60s | 含「摊薄每股收益-普通股」**20.02 USD**（2025 FY） |
| `stock_individual_basic_info_us_xq("JPM")` | 1 次 | **失败** `APIError`（需雪球 `xq_a_token`） | 1.58s | 匿名不可用，不采用 |
| 美股分红/DPS 接口 | — | **akshare 1.20.70 无美股分红函数**（`dir(ak)` 无 `stock_us_dividend*`） | — | **DPS 无源** |

- 结论（对照条目 7 复测门槛：价格、PB、市值、ROE/BPS/EPS、DPS）：
  - **可得**：价格（新浪 `stock_us_hist_sina` 历史日线 close，日更到 2026-12-24）、PB/PE/总市值与近五年序列（百度 `stock_us_valuation_baidu`，7 码 PB 全部可取）、EPS（东财三大报表「综合损益表」可解析，如 JPM 2025 FY 摊薄 EPS 20.02）。
  - **不可得/未验证**：东财美股主要指标（`RPT_USF10_FN_GMAININDICATOR`）返回空 → **ROE/BPS 不能直接取**（需从资产负债表/损益表长表自算，2025 FY 口径与银行股口径未逐项核验）；**DPS 无数据源**（akshare 无美股分红接口）；全市场行情快照不可用（push2 限流 / 新浪全量 >15s，只能逐只 `stock_us_hist_sina`）。
  - **决定**：关键字段不齐（ROE/BPS 需自算、DPS 无源、无全市场快照）→ **美股暂不可用，待数据源恢复**。`universe.US` 保持空列表，`bank_us_enabled` 默认 `false`；`us_enabled()` 已改为读配置，开关/列表接口已就绪（`/api/banks/overview?market=US` 关闭时仍 422、`/api/banks/US/JPM` 404、关注/刷新不接受 US）。待数据源补齐（或实现三大报表自算 + 分红替代源）后再把 7 家名单加入 `universe.US` 并开启开关。
