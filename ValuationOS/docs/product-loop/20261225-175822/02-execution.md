# 02 · 执行记录：Vault 整合与路径规范、洛格精华吸收、银行估值模块（2026-12-25）

## 0. 用户决策（2026-12-25 18:0x–18:2x 拍板）

- **D1**：停服 → **复制到 `ValuationOS\vault\`** → 哈希校验 → 切 config/DB → 重启验证；**旧 4 个目录冻结只读保留、不删**（含备份/重复副本；验收签字后再清理）。
- **D2**：`jiucai-daily-workflow-v3`：瘦身代码快照（~590KB）放 `vault\archive\legacy\jiucai-workflow-v3-code\`；`work/`+`work-cn/` 打成 1 个 zip 放 `vault\archive\legacy\jiucai-workflow-v3-runs.zip`。
- **D3**：新根 `ValuationOS\vault\`：`research/`（原 `06_估值系统`）、`library/`（原 `大土豆开源最新文件`）、`archive/`；库内相对结构不变；加入 `.gitignore`。
- **D4**：银行模块 = A 股全量 42 家 + 港股核心池 16–20 家（A+H 拆行不合并）；美股首批不做（留 market 字段/开关）。
- **D5**：银行 v1 = 监测看板 + 个股估值卡（PB–ROE / RI / DDM 三锚、可调假设、三情景、现价反求、3×3 敏感性、0/10/20/30% 观察价）；**不含** 11 表 Excel、四维评分、画像、提醒。
- **D6**：路由 `/banks`（详情 `/banks/:market/:code`）；侧栏「投研 → 市场」红利之后（order 95），名「银行估值」，印章「银」。
- **D7**：v1 只做手动刷新（16:15 自动刷新随后再议/另批）。
- **D8**：洛格吸收 = 文档吸收 + 共享纯 Python 估值内核 + CLI + 黄金测试；不改 `research.json`/审计闸门；不接 `ask`/DeepSeek。
- **D9**：Ke 默认 10%（可改、标注默认假设）、g 默认 3%、可持续 ROE 预填最新年报加权 ROE 标「需可持续化」、支付率取最新完整年度（缺则 30% 标注）、三锚并列不自动加权、`Ke≤g`/价值非正/缺 BPS 显示「不适用」。
- **D10**：迁移首轮不删任何东西（旧备份/重复副本冻结保留）。
- **本轮执行范围**：先做批次 1–3（Vault 迁移 + 洛格吸收 + 银行数据/页面）；P2（16:15 调度、关注徽标、美股实验池、银行深度 Excel 入口）另议。
- 银行技能包「能否直接用」答复已给出：它是 Agent skill（Codex/Claude），可安装后让 Agent 直接出 Excel/榜单；无抓数/调度/页面；包内 xlsx 为 2026-10-15 快照仅作样例；本机 Claude CLI 未登录；与大土豆内 `银行估值skills` 同一份（9/9 字节一致），整合后保留一份权威副本。

## 1. 批次 1（P0）：Vault 迁移与路径规范（执行代理 a9f00b8cda57d416a）

**新增/修改**
- `scripts/migrate_vault.py`（新）：一次性迁移/校验脚本（`--dry-run` / `--apply` / `--verify`，幂等；停服保护；DB 一致性快照；事务迁移；生成 manifest/MIGRATION.md）。
- `.gitignore`：根 `.gitignore` 加 `ValuationOS/vault/`；`ValuationOS/.gitignore` 加 `vault/`；复制前用 `git check-ignore -v` 验证命中。
- `backend/app/config.py`：`DEFAULT_VAULT = PROJECT_DIR / "vault"`；`out_root → vault/research`、`tato_root → vault/library`；新增 `vault_library_root`（别名）、`bank_skill_dir`（`library\估值skills（持续更新）\银行估值skills\bank-research-excel`）；`ensure_dirs` 适配；`routers/system.py` derived 增 `vault_library_root`/`bank_skill_dir`/`bank_skill_found`（旧字段名不变）。
- 后端：`system_map.py`（显示名/路径/DOC 说明；keys 不变）、`national_team/archiver.py`（归档→`research`）、`dividend.py`（`framework_list`/`workbook_list` 增 `rel_path`/`abs_path`）、`reports_index.py`/`leek` 注释。
- 前端：`FrameworkData.tsx` 去掉 `obsidian://...大土豆开源最新文件/...` 硬编码（改 `rel_path` 展示 + `obsidian://open?path=<abs_path>`，页内查看/下载不动）；`JobDetail.tsx`/`ResearchNew.tsx`/`Reports.tsx`/`Home.tsx`/`ReportDetail.tsx` 文案（旧路径→`vault/research`/资产库历史；API source 值不变）。
- 测试/脚本：`test_system_map.py`、`test_leek_calendar_api.py`、`test_national_team.py`、`test_settings_api.py`（+2 新测试）、`scripts/test_isolated.py`、`scripts/test_research_ui.py` 等适配新路径；README（根+ValuationOS）加 vault 布局/冻结说明/回滚指引；`skills/` 两处旧路径文案。
- 新增 `vault\README.md`、`vault\MIGRATION.md`、`vault\migration-manifest.json`。

**迁移结果（源 = 目标逐文件大小+SHA256，missing=0 / mismatch=0）**

| 类别 | 目标 | 文件数 | 字节 |
|---|---|---:|---:|
| research（原 06_估值系统） | `vault\research` | 507 | 67,798,177 |
| library（原 大土豆开源最新文件） | `vault\library` | 431 | 59,932,902 |
| 韭菜 v3 代码快照 | `vault\archive\legacy\jiucai-workflow-v3-code` | 30 | 535,814（523.3 KB） |
| v3 运行数据 zip | `vault\archive\legacy\jiucai-workflow-v3-runs.zip` | 39,354 条目 | 解压 364,478,520 → zip 257,351,665 B（245.4 MB）；sha256 `12b813a8…2794`；CRC 通过 |
| 银行重复副本 | `vault\archive\duplicates\银行估值系统技能包（2026-10-15）` | 10 | 50,749 |

- `vault/` 总大小约 371 MB / 982 文件；zip 条目抽样校验 ≤ 不一致 0。
- 备份：DB `backend\data\valuationos.db.bak-20261225-181922`（SQLite backup API，integrity ok，26,386,432 B，sha256 `b2037afe…2349`）；`config.json.bak-20261225-181922`。
- 停服窗口 18:19:10–18:20:40（~90s）；`migrate_vault.py --apply` 29.6s verify PASS；二次 `--apply` 幂等（copied=0）；重启后 PID 8416（18:20:37），health 200。

**DB 迁移（迁移前→后→重启后现况）**
- `jobs` 7→7（output_dir 7 / params 7 改写）；`reports` 37→37（id 重算 37：`sha1(dir_path.lower())[:12]`，例 `fcbe5866d15b→dbe97f2ae16f` 平安银行、`10485b364906→54f4625e0afe` 宁德时代）；`report_snapshots` 75→75（report_id 级联 75）；`leek_days` 18→18（改写 18）；`leek_runs` 35（summary_json 23 行改写）；`national_team_runs` 24（payload/html 各 18 改写）→ 重启补跑后 25；`tracking_*` 0。
- 旧前缀残留 **0**（全库含 JSON 转义扫描）；每条 reports.id 匹配新路径（bad=0）、id 唯一 37；`report_snapshots` 未关联 0；路径存在。
- `POST /api/reports/scan`：200，scan=37、db_before=37、db_after=37、skipped=6；无重复。
- 重启后国家队 `catch_up` 真实归档写入 `vault\research\国家队持仓\2026-12-24\`（3 文件）——新写入落新根，旧 `06_估值系统` 无新增（mtime 未变）。

**代码/构建/测试**：全量 pytest **869 passed**（867+2）；前端 build 成功，新产物 `index-CvO-nJQp.js` / `index-DjhOjvBp.css`；git 278→283（无 `vault` 文件、无跟踪删除）；旧 4 目录原样保留。

## 2. 批次 2（P1）：洛格精华吸收（执行代理 aa5a8d06bcc1dcde5）

**文档（vault 内，gitignored）**
- `vault\library\估值skills（持续更新）\巴菲特skills-改良版\skills\buffett\references\10-valuation-and-industry.md`：新增「要求回报与门槛价」（8%/10%/12% 个人门槛情景可调、`V0(h)=ΣDt/(1+h)^t+PN/(1+h)^N`、股东 IRR 定义与限制、安全边际与 0%/10%/20%/30% 观察价、BPS=10/ROE=12%/Ke=10%/g=3% → PB=1.2857、价值 12.86 示例）；「现价反求（单变量）」（隐含增长/EPS、隐含退出 PE/PB、隐含 ROE、隐含永续首年 FCFF）；「3×3 敏感性网格」（EPS/银行 ±2pp × 0.8/1.0/1.2x；FCFF WACC ±1pp × g ±0.5pp；含收缩格）；A/H 节补 ADR 1:n、VIE、存托费、预扣税与投资者身份、跨币分红逐笔汇率。
- `references\09-data-and-sources.md`：「跨境上市与存托凭证」（20-F/6-K、存托协议、ADR 比率/存托费、VIE、预扣税、跨币分红汇率记录）。
- `skills\buffett\SKILL.md`：`version 2.2.0 → 2.3.0`；流程第 4 步/报告内容补门槛回报/现价反求/敏感性网格（适用时）；补「先写一句公司卖什么、谁付款、为何持续付款」「下一次财报用两个数字裁决」；变更记录注明来源（洛格精华补充、非替代）。
- 未动 `backend/resources/prompts/buffett_research.md`（哈希前后一致 `63d93411…698`）、`research_audit.py`、research.json schema。
- 参考抄本：`vault\library\参考方法论\luoge-value\{SKILL.md,luoge.py,README.md}`（前两者逐字节复制自桌面；README 说明仅离线 calc/check、不启用 ask/DeepSeek）。

**计算层（新）**
- `backend/app/services/valuation_core.py`（纯标准库，无网络/IO/env）：`prices`（band 0/10/20/30%）、`equity`（IRR/hurdle 8/10/12%）、`eps`/`bank`（路径、反求、3×3 grid）、`fcff`（永续/有限期、反求、grid）、`calc/sample/render/unique/golden_check`；另加 `pb_roe_value`/`implied_roe`/`implied_growth`。
- `scripts/valuation_calc.py`：`check`/`demo`/`calc <file|-> [--json]`；无 `ask`、不读 env、无网络。
- `backend/tests/test_valuation_core.py`：**70 用例**（luoge.py 黄金数值 1e-7、回代、非法输入、CLI 子进程）。
- `valuation_calc.py check` 通过；grep `deepseek|DEEPSEEK|urllib|requests|socket`（内核/CLI）0 命中；全量 pytest **939 passed**（869+70）。

## 3. 批次 3A（P1）：银行数据底座 + 后端 API（执行代理 a4b90fc5a1a21ef96）

**数据源先导验证**（`docs\product-loop\20261225-175822\bank-data-validation.md`；18:31–18:46）
- 东财 push2 行情（`stock_zh_a_spot_em`/`stock_hk_spot_em`/`stock_us_spot_em`）当前 IP 限流 → 不依赖。
- A 股行情：腾讯 `stock_zh_a_spot_tx` 可用（4.0s，5585 行：`zxj` 价 / `pn` PB / `pe_ttm` PE / `zsz` 亿元市值）；招商 600036 44.09 / 0.94 / 7.27 / 11119.43 亿与百度一致。
- A 股财务：`stock_financial_analysis_indicator_em("600036.SH","按报告期")` 0.1–0.8s/只，含 ROE/EPS/BPS/披露日；**银行专项可得**：`NONPERLOAN` 不良率、`BLDKBBL` 拨备覆盖率、`HXYJBCZL` CET1、`NET_INTEREST_MARGIN` 净息差（部分 NaN）。
- 港股行情：新浪 `stock_hk_spot_sina`（9–11s，2807 行，价+日期 2026-12-24）；港股财务/分红可用（0.1–0.3s/只）；**港股无 NPL/拨备/CET1/NIM/披露日 → null**。
- 历史/市值：百度 `stock_zh_valuation_baidu`/`stock_hk_valuation_baidu`（近五年 ~914 行）可用；汇率 `fx_spot_quote` HKD/CNY 中价 0.852365。
- 港股池核验：**恒生银行 00011 已退市**（快照无、财务 None、分红 0 行、百度 PB 末值 2026-01-27）→ 剔除，固化 **19 家**（内银 H 14 + 香港本地及国际 5）。美股：`stock_us_spot_em` 限流、`stock_financial_us_analysis_indicator_em("JPM","年报")` TypeError、`stock_zh_valuation_baidu` 可用 → 首批不纳入。

**代码**
- 新包 `backend/app/services/bank/`：`universe.py`（A 42：国有大行 6/股份行 9/城商行 17/农商行 10，含张家港行 002839；HK 19，带 `dual_listed`/`a_code`；US=[]，`BANK_US_ENABLED=False`）；`fetch.py`（akshare 延迟导入、线程超时、重试退避、节流；A 股行情腾讯主源/东财备源；HK 新浪+腾讯 A+H 备源；财务/分红/历史/汇率；缺失→None）；`store.py`（UPSERT/stale/flags；`backend/data/banks/cache/` 7 天 TTL；`bank_pb_daily` 分位；overview/detail 只读载荷）；`refresh.py`（`quotes→fundamentals→history`；后台线程+锁 409；单只失败保旧快照标 stale；`succeeded/degraded/failed` 入台账；`mark_interrupted()`）；`valuation.py`（纯函数：PB–ROE（复用 core）、RI（5 年+退出 PB=1.0，中间量）、DDM（两阶段）、PE 交叉、reverse、bands、3×3（ROE±2pp×Ke±1pp）、三情景、`assumptions_used`（value/label/source）、labels/tags、`formula_version="bank-valuation-v1"`、disclaimer；`Ke≤g` 三锚不适用）。
- `db.py`：`bank_metrics`（含 `pe_kind/pb_kind/roe_latest/eps_ttm/eps_annual/annual_*/fin_currency/fx_quote_to_fin/market_cap_cny/pb_hist_median/pb_pct_5y/capital_adequacy/tier1` 等）、`bank_pb_daily`、`bank_refresh_runs`。
- `routers/bank.py`：`GET /api/banks/overview`、`GET /api/banks/{market}/{code}`、`POST /api/banks/valuation`、`POST /api/banks/refresh`、`GET /api/banks/refresh/status`、`GET /api/banks/runs`；未知 404/422；`main.py` 注册 + `mark_interrupted`；`config.ensure_dirs` 增 banks 目录。
- `system_map.py`：MODULES 增 `banks`（银/`/banks`/desc）；MODULE_META `invest-market, order 95`；`DOC_SPECS` 增 `bank_skill`；`DB_TABLES` 增 3 表；`test_system_map.py` 更新（11→12 模块）。
- 新测试 61（`test_bank_valuation.py` 17、`test_bank_fetch.py` 18、`test_bank_api.py` 26；离线 fake）→ 全量 **1000 passed**。
- `docs\product-loop\20261225-175822\bank-data-validation.md`（+ `bank-data-probe.py`、`bank-data-probe-output.json`、`bank-data-probe-hk.json`）。

**真实刷新实测**（备份 `valuationos.db.bak-20261225-184648` → 重启 → `POST /api/banks/refresh {force_fundamentals:true, history:true}`）
- run `e4731663867e4e52a1992ddd1569607b`：202 启动；并发 POST → **409**；阶段 quotes 18.2s / fundamentals 34.1s / history 50.5s，**总 102.8s**；`status=succeeded`，counts `{total:61, ok:61, stale:0, missing:0, CN 42/42, HK 19/19}`；history 61 ok/0 failed；FX 0.852365。
- `bank_metrics` 61、`bank_pb_daily` 55,742、`bank_refresh_runs` 1；CN 缺 `cet1` 4/42、缺 `nim` 17/42，其余估值指标 0 缺失；HK 质量指标与披露日 19/19 null 带 flags。
- 源响应比对：600036/002142/601169/002839 的 price/pb/pe/market_cap 全 MATCH；HK 00005/03968/01398/02388 价 MATCH；00005 BPS 77.148203、EPS_TTM 10.393908、ROE_AVG 11.013627、FY2025 DPS 5.862314 HKD 一致；601169 质量字段一致（不良 1.29 / 拨备 200.59 / CET1 9.2 / NIM NaN→None）。
- 概览：CN 42 行 as_of 2026-12-25（中位 PB 0.56 / 股息率 4.085% / ROE 9.475%）；HK 19 行 as_of 2026-12-24；overview p50 6.7ms、**p95 25.2ms**；GET 不触网（monkeypatch 验证）。
- 估值 API 实测：验收例（BPS=10、ROE=12%、Ke=10%、g=3%…）→ `fair_pb 1.285714 / value 12.8571 / margin 0.222222 / implied_roe 0.10 / 20% 观察价 10.2857`；`ke=g=10%` → `valuation_available=false`、三锚 reason「不适用：要求回报必须大于永续增长（Ke > g）」、bands null、无 NaN/Infinity；600036 默认假设 → PB–ROE 69.90、RI 54.03、DDM 29.67、PE 交叉 28.80（三锚并列无加权）。
- 服务：18:50:58 重启加载最终代码 → 当前 PID **24036 / 28188**，health 200；`/api/modules` 12 项含 banks。

## 4. 批次 3B（P1）：银行估值前端（执行代理 a6f5d34a387ff16ae）

- 修改：`frontend/src/App.tsx`（`/banks`、`/banks/:market/:code`）、`lib/nav.ts`（`BANKS_MODULE`；`FALLBACK_MODULES` 11→12、order 95）、`components/Sidebar.tsx`（`NAV_ICON.banks="bank"`、`pathToId`）、`components/ui/Icon.tsx`（`bank` 线性图标）。
- 新增：`lib/bank.ts`（类型/API 封装/格式化：null/NaN/Infinity→「—」）；`pages/BankValuation.tsx`；`components/bank/{BankOverviewView,OverviewTable,FactsPanel,AssumptionsPanel,ResultsPanel,SensitivityGrid,ScenariosTable,BankDetailView,common}.tsx`。
- 页面：A股(42)/港股(19) 页签（无美股入口）；概览条（中位 PB 0.56 / 股息率 4.09% / ROE 9.48% / 42/42）；类别 chips（国有大行6/股份行9/城商行17/农商行10；港股 内银H股14/香港本地及国际5）；搜索/排序；桌面账本表 + 移动卡片（375 无溢出）；stale/缺失「—」/A+H 徽标（14 只，拆两行不合并）；手动刷新按钮（202→轮询 status→回刷；409 提示；mock 验证未触真实刷新）。
- 估值卡：事实区（价格/市值/PB/PE（按 `pe_kind` 标 TTM 或动态）/ROE+口径/报告期/披露日/BPS/EPS/DPS/派息率/股息率 + 质量指标可得则列、HK 标「— 未获取」）、sources/flags 折叠；假设区（7 项可改 + 来源徽标 + 重置 + 450ms 防抖，仅发送改动字段）；三锚并列（PB–ROE 主锚强调）+ PE 交叉 + 反求 + 0/10/20/30% 观察价 + 3×3 网格 + 三情景 + 免责声明；`Ke≤g` 三锚不适用、无 NaN。
- 构建：**`index--WOOAF7w.js` / `index-BjdE_F9y.css`**。Chromium CDP 验证 **90/90** 通过：/banks 42/19、筛选/搜索/排序、点击行→`/banks/CN/600036`；600036 三锚 69.90/54.03/29.67 == API、改假设（ROE=12、BPS=10）→ PB 1.2857/价值 12.86、Ke=9.5 生效、仅发送改动字段；Ke=g=10% → 不适用原因；深链 `/banks/HK/00005`（质量 6 项全「—」）；刷新 mock 202/409；375 亮/暗无溢出；回归 `/`、`/dividend`、`/intel/timeline`、`/settings` 正常；无 console/pageerror。
- 未触发真实刷新（后端 last run 仍 `e4731663…`）；未改后端。

## 5. 当前状态

- 服务：uvicorn PID **24036 / 28188**（18:50:55 启动），`/api/health` 200 v0.7.0（19:02 时点）。
- 前端产物：**`index--WOOAF7w.js` / `index-BjdE_F9y.css`**。
- 测试：全量 pytest **1000 passed**（939 + 银行 61；939 = 869 + valuation_core 70；869 = 867 + 路径 2）。
- 数据：`bank_metrics` 61、`bank_pb_daily` 55,742、`bank_refresh_runs` 1（succeeded 102.8s）；`backend/data/banks/cache/` 122 文件；`vault/` ~371MB / 982 文件；旧 4 目录仍在（冻结）。
- 备份：`valuationos.db.bak-20261225-181922`、`valuationos.db.bak-20261225-184648`、`config.json.bak-20261225-181922`。
- git：**294 项**未提交（批次 1 后 283 → 批次 2 +3 → 批次 3A 若干 → 3B +3；无 `vault/` 文件；无跟踪删除；未提交、未回滚）。

## 6. 已知取舍/风险（交由独立验收复核）

- 数据源：东财 push2 当前限流 → A 股主源腾讯 `stock_zh_a_spot_tx`（PE 为 `pe_ttm`，`pe_kind="ttm"`；东财为自动备源；若恢复可能显示 `dynamic`）；A 股 `price_date` 取抓取日（`sources.price_date_basis=fetch_date`）；港股行情新浪快照日（本次 2026-12-24，12-25 休市）。
- 港股：质量指标（NPL/拨备/CET1/NIM）与披露日不可得 → null + flags；港股 PB/PE 自算与百度本地/国际行有约 14% 差异（历史分位用百度序列）；恒生银行 00011 已退市剔除（19 家）。
- 首次全量刷新 102.8s（百度历史首调预热 ~8s）；缓存命中后预计 ~30–40s（未实测）。
- A 股 `nim` 缺 17/42、`cet1` 缺 4/42（源 NaN → null）。
- 总览表未放「合理价值/安全边际」列（改为估值卡内呈现与「估值 →」入口）；类别/搜索/排序在客户端对已拉取 42/19 行计算。
- 三情景仅展示（不支持编辑）；无 16:15 调度、无关注/提醒、无美股、无 Excel 入口（P2 按范围不做）。
- 旧目录冻结 = 未写入/未移动/未删除 + MIGRATION.md 声明（未改 NTFS 权限）。
- 前端改/增后 git 计数 294；文档改动在 vault（被忽略），不在 git diff。
- 未验证（执行层声明）：缓存命中后再次刷新耗时；页面「价值非正」真实样本（用 mock 同构验证）；`?entity` 等旧页面未动。

---

## 7. P2 批次 4（2026-12-25 晚，用户拍板“继续”后）

**用户决策**：全部 P2（条目 6+7）；16:15 自动刷新**默认开、可关**；做关注/自选 + 页面内提示徽标（PB 近 5 年分位 ≤ 阈值默认 20% 可配、stale/缺失提示；仅数据新鲜且样本充足时提示）；美股实验池默认关（先数据源复测）；旧 4 目录**继续冻结保留**。

### 7.1 P2-A（后端）：16:15 调度 + 关注/徽标 + 美股开关（执行代理 abcabce41da596f2d）

- 配置（`config.py`）：`bank_refresh_enabled: bool = True`、`bank_alert_pb_pct: float = 0.20`、`bank_us_enabled: bool = False`（config.json 可覆盖；`/api/settings` 校验并生效）。
- 新 `backend/app/services/bank/scheduler.py`：`auto_refresh_decision(now)` 顺序 `disabled → non_trading_day → before_time(<16:15) → running → already_done → scheduled`；`run_scheduled()` → `refresh.start_run(trigger="auto")`；`catch_up`/`start_catch_up_thread`（启动补跑，仅 after-16:15 且今日无成功刷新）；APScheduler `CronTrigger(day_of_week="mon-fri", hour=16, minute=15, TZ=Asia/Shanghai)`；交易日判断复用 `leek/calendar.is_trading_day`；`main.py` lifespan 启停；`refresh.py` docstring 更新。
- `already_done` = 今日 `bank_refresh_runs` 任意 trigger 的 `status='succeeded'`（manual 也算）→ 幂等；degraded 不拦截（可重试），degraded 后当日不会自动再试（见观察）。
- `db.py`：新表 `bank_watchlist(market, code, created_at, PK(market,code))`；`store.py`：watchlist helpers、`derive_alerts()`、`overview/detail` 加 `watched`、`alerts`、`alert_notes`、`watched_count`、`alerts_count`、`alert_pb_pct`；`routers/bank.py`：`PUT/DELETE /api/banks/watchlist/{market}/{code}`（幂等；未知 404、非法 422）、overview `watchlist=1`/`watched=1` 过滤、`GET /api/banks/schedule`、refresh/status 增 `schedule{enabled,time,cron,next_run,next_runs,today_done,today_succeeded,last_run,note}`；`routers/system.py`：`schedules.banks`（`editable_fields:["enabled"]`；time 固定 16:15 拒改、无 retry_time）；`system_map.py` DB_TABLES 增 bank_watchlist。
- 告警规则：`pb_low_percentile`（`pb_pct_5y != null && <= bank_alert_pb_pct && !stale`）、`stale`、`missing_data`；样本不足（pb_pct_5y null）→ `alert_notes:["近5年PB样本不足"]` 不出价格提示。
- 测试：`test_bank_scheduler.py` 23 + `test_bank_watchlist.py` 8；`test_dividend_schedule.py` 一处 schedules 键集合加 banks → 全量 **1031 passed**。
- 美股复测（`bank-data-validation.md` §6）：`stock_us_spot_em` 仍限流；新浪接口超时；`stock_us_valuation_baidu` 可用（PB/市值）；`stock_us_hist_sina` 可用；`stock_financial_us_analysis_indicator_em` 仍 TypeError；`stock_financial_us_report_em` 三大报表可用但 ROE/BPS 需自算、无 DPS 源 → **美股暂不可用**，`US=[]`、`bank_us_enabled=false`（开关/门控已就绪）。
- 重启验证（21:29:07）：PID **14604/13120**，health 200；`bank_refresh_runs` 仍 1（日志 `银行启动补跑跳过：already_done（2026-12-25）`）；`next_run=2026-12-28T16:15:00+08:00`；`schedules.banks` 存在；watchlist 实测加/删后清空；**真实概览 `alerts_count=14`**（CN 13：600016 民生 0.1214、002936 郑州 0.0022、601997 贵阳 0.1357、601818 光大 0.1652、001227 兰州 0.0111、002958 青农商 0.0460、600928 西安 0.0602、601860 紫金 0.0109、603323 苏农 0.1105、601528 瑞丰 0.1575、600908 无锡 0.0985、002839 张家港 0.0361、601128 常熟 0.0164；HK 1：02016 浙商 0.1696）；stale 0、notes 0；备份 `valuationos.db.bak-20261225-212855`；git 296。

### 7.2 P2-B（后端）：银行 11 表 Excel 深度报告入口 + 真实试跑（执行代理 a0d59151a38a38274）

- 新 `backend/resources/prompts/bank_research.md`：银行深度研究执行器 prompt（占位符 `BANK_SKILL_DIR/OUT_DIR/WORKDIR/COMPANY/CODE/MARKET/CATEGORY/REPORT_DATE/PYTHON/CHECK_SCRIPT/FACTS_JSON`；要求读 `bank-research-excel` SKILL + references，按完整版 11 表输出 xlsx 到 `OUT_DIR`、`summary.md`、自检 `check_bank_report.py`；缺失写「未获取」；不提问、不写交易指令）。
- 新 `backend/app/services/bank/deep_report.py`：`create_bank_deep_job(market, code)`（universe 校验；`ai_providers.preflight(purpose="research")` 失败则 503 且不建任务/目录；`refresh.is_running()` → 409；`_claim_out_dir` 原子占用 `vault/research/银行估值/{code}-{date}`（重名 `-2`/`-3`，不覆盖）；insert `jobs`（`type=bank_research`，params `template:"bank"`，无 audit_version）；线程复用 `ProcessJob` + `_semaphore()`）；收尾扫 `.xlsx` → 跑 `check_bank_report.py`（`PYTHONUTF8=1`）→ `rc==0` succeeded / `rc!=0` partial（error 带 problems 摘要）/ 无 xlsx failed；写 `_result.json`（job_id/xlsx/sheets/checker/duration）；`list_deep_jobs`。
- `research_jobs.py`：`get_job` 对 `template=="bank"` 返回 `delivery=None` + `bank_result`（读 `_result.json`）；`mark_orphans` 将遗留 bank_research 标 failed。
- `routers/bank.py`：`POST /api/banks/{market}/{code}/deep-report`（`DeepReportIn` `extra=forbid`；`confirm!=true` → 400；未知 404；预检失败 503；刷新中 409；成功 **202** `{job_id,status,out_dir,title}`）、`GET /api/banks/{market}/{code}/deep-reports`；`system_map` banks 元数据更新。
- 测试：新 `test_bank_deep_report.py` **20** 用例（确认必填、预检失败不建、目录不覆盖、prompt 占位、分类、不触 reports_index、扫描根不包含银行目录等）→ 全量 **1051 passed**。
- **真实试跑（唯一 1 次，用户批准）**：`POST /api/banks/CN/600036/deep-report {"confirm":true}` → 202，job `6a36623a53da`（provider `p-14ca0d63` DeepSeek，model `deepseek-flash`）；**21:35:36 → 21:45:51（614.5s ≈ 10m15s），status=succeeded**；产物 `vault/research/银行估值/600036-2026-12-25/`：`招商银行-600036-银行估值深度-2026-12-25.xlsx`（76,876 B）、`summary.md`（1,669 B）、`_result.json`。
  - xlsx 11 表（顺序符合规范）：一图流、投资者画像、投资结论、估值系统、估值敏感性、股息估值、财务十年、资产质量、同业比较、巴菲特框架、数据与来源。
  - `check_bank_report.py <xlsx>` → **rc=0，PASS，mode=full，formula_count=745，chart_count=3，cached_formula_errors=[]，problems=[]**（openpyxl/zipfile 复核表名一致）。
  - 数据：一图流/数据与来源含 股价 44.09（2026-12-25）、报告期 2026-09-30（披露 2026-10-31）、ROE 13.44%、BPS 46.87、PB 0.94、PE TTM 7.27、DPS 2.016、不良 0.94%、拨备 389.39%、CET1 14.39%、NIM 1.82%；快照不含的十年序列/分项不良/房地产敞口/RWA 标「未获取」；同业/历史来自本机 DB 只读；公式跨表联动。
  - 任务/研报库：`jobs` +1（bank_research succeeded）、`reports` 仍 **37**、`/api/reports` 200 无变化；`GET /api/research/jobs/6a36623a53da` 200（delivery null、bank_result、artifacts 3）。
  - 修复：`run_checker` 子进程输出 cp936 乱码 → 强制 UTF8 + raw 解码回退；对 `_result.json` 仅修复编码字段（注明 `encoding_repaired`），xlsx/summary 未动；重启后 PID **25412**。

### 7.3 P2-C（前端）：关注/徽标 + 调度状态 + 深度报告入口（执行代理 a6790006d88587258）

- `lib/bank.ts`：新增 watched/alerts/alert_notes/schedule/deep-report/job 类型与 API（`addWatch/removeWatch/fetchBankSchedule/createDeepReport/fetchDeepReports/fetchResearchJob/researchJobFileUrl`）、alert 文案/色调、job 状态 label；`lib/api.ts` `Schedules.banks?`。
- `components/bank/common.tsx`：`BankAlertBadges/BankAlertBar`（pb 低位 accent 非红色、stale/missing warning、notes 小字）；`OverviewTable.tsx`：行首/移动卡星标 `data-bank-watch` + 告警徽标 `data-bank-alert`；`BankOverviewView.tsx`：关注乐观更新/回滚、「只看关注（N）」、头部「提示 N」`data-bank-alert-count`、调度状态 `data-bank-schedule-state`（「自动刷新：工作日 16:15 · 下次 12-28 16:15」/「自动刷新已关闭」）。
- `BankDetailView.tsx`：关注按钮、告警条、`DeepReportPanel`；新 `DeepReportPanel.tsx`：按钮 `data-bank-deep-report-btn` → 页内确认弹窗（11 表、输出目录不覆盖、约 10 分钟、AI 预检）→ 确认才 POST `{confirm:true}`；202 → 5s 轮询终态；`bank_result`（sheet 数、checker 摘要、problems）、产物链接（xlsx、summary.md、查看任务）；400/409/503 可读错误；历史列表（最近 2 条终态取 detail 补链接）。
- `DailyTasksSection.tsx`：新增「银行估值」任务卡（`schedules.banks`；仅 enabled 可编辑；16:15/无重试只读；下次运行；说明）；保存走 `PUT /settings {schedules:{banks:{enabled}}}`。
- `JobDetail.tsx`：`bank_research` 最小兼容（银行 11 表核验块、失败横幅、隐藏「继续研究」/研报库链接、显示「查看银行估值 →」）；Buffett 任务不变。
- 构建：**`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`**。验证（Chromium CDP）：新脚本 **101/101 PASS** + 上轮银行回归 **90/90 PASS**：
  - 告警 DOM 13（CN）+ 1（HK）= API 14；600016 文案「PB 低位 · 近5年分位 12.1%」；600036 无告警。
  - 关注：mock 500 回滚；真实 600036 加 → watched_count 1 → `watchlist=1` 仅 1 行 → 取消 → 0（**最终 watchlist 为空**）。
  - 600036 真实历史：`6a36623a53da` succeeded 11 表/checker PASS/745 公式/3 图；xlsx 下载 200（76,876 B，spreadsheetml）、summary.md 200；确认弹窗取消 0 POST；mock 202→running→succeeded/partial/failed/503/409/400 状态与文案全对（6 次 mock POST 均 `{"confirm":true}`）。
  - 设置页银行卡：真实关闭→保存（仅 enabled）→config false→再开启→保存→还原 true / next_run 2026-12-28T16:15。
  - `/jobs/6a36623a53da` 正常显示银行核验块/产物链接；Buffett 任务页回归正常；375/1280 亮暗无溢出、无 console/pageerror（mock 预期除外）。

### 7.4 事故与披露（P2-C 验证脚本误触真实任务）

- P2-C 的验证脚本 bug（CDP mock 处理器被置空后重挂失败）导致 **1 笔真实 `POST /api/banks/CN/600036/deep-report {"confirm":true}`**：job `6b14f0152947` 于 21:55:26 创建，**16 秒内已 `POST /api/research/jobs/6b14f0152947/cancel` 取消**（21:55:42，status=canceled，error=用户取消）。
- 影响：无 xlsx（事件流仅到读 prompt/skill）；产物目录 `vault/research/银行估值/600036-2026-12-25-2/` 仅 `_result.json`（444B）；`backend/data/jobs/6b14f0152947/` 存在；`jobs` 表 +1 canceled 行；600036 深度报告列表多一条「已取消」。**未删除**（遵守不删用户数据约束；如实披露，待用户决定是否清理）。
- 验证脚本已修复并重跑（101/101 PASS；确认 0 笔非 mock deep-report POST 漏出）。

### 7.5 当前状态（P2 完成后，2026-12-25 22:02）

- 服务：uvicorn PID **25412**（health 200 v0.7.0）；前端产物 **`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`**。
- 测试：全量 pytest **1051 passed**（1031 + 20）。
- 数据：`jobs` 9（research 5 succeeded/2 failed + bank_research 1 succeeded `6a36623a53da` + 1 canceled `6b14f0152947`）；`reports` 37；`bank_refresh_runs` 1；`bank_watchlist` 0；`bank_refresh_enabled=true`、`bank_alert_pb_pct=0.2`、`bank_us_enabled=false`；`vault/research/银行估值/600036-2026-12-25/`（成功产物）+ `600036-2026-12-25-2/`（事故空壳 `_result.json`）。
- git：**298 项**未提交（未提交、未回滚）；旧 4 目录仍冻结保留。
- 已知取舍/观察：`today_done` 仅认 succeeded（degraded 后当日不自动重试）；`next_run` 按工作日 cron 不扣节假日（当日 job 被交易日守卫跳过）；美股数据源不齐（`US=[]`、默认关）；银行深度任务不支持续跑（重启遗留标 failed）；事故遗留 canceled 任务/空目录待用户决定是否清理；P2-C 设置页测试曾实际 PUT 但已还原 `bank_refresh_enabled=true`。
