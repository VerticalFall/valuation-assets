# 03 · 独立测试验收报告：Vault 整合 / 洛格吸收 / 银行估值模块（2026-12-25）

**测试经理独立复验**｜验证时点：2026-12-25 19:04–19:10（Asia/Shanghai）
**对象**：批次 1（Vault 迁移与路径规范）／批次 2（洛格精华吸收）／批次 3A（银行数据底座 + 后端）／批次 3B（银行估值前端）
**依据**：`01-pm-review.md`、`02-execution.md`、`bank-data-validation.md`、用户 D1–D10 决议
**约束遵守**：未修改任何项目文件、未提交 git、未调用 `POST /api/banks/refresh` / `POST /api/reports/scan` / LLM；唯一调用的 POST 为无状态计算接口 `POST /api/banks/valuation`（用户明确允许）。临时测试脚本已清理，仅保留截图。

## 总结论：**PASS**

- 全量后端测试 **1000 passed**（独立重跑，50.24s），与执行记录一致。
- 前端构建成功，产物 hash 与执行记录 **完全一致**（`index--WOOAF7w.js` / `index-BjdE_F9y.css`），服务端实际下发同二文件。
- 批次 1 目录/哈希/DB/API/备份/回滚文档逐项复验通过（清单抽样哈希 8/8 一致、旧源抽样 8/8 与清单一致、zip SHA256 与声明一致且抽样内容 6/6 与源一致）。
- 批次 2 文档关键词、公式示例、锁定的未改文件哈希（`buffett_research.md` `63d93411…698`）、共享内核黄金值与非法输入拒绝全部复验通过。
- 批次 3A 数据（61 / 55,742 / 1 run）与 API 逐项复验通过，独立手算与 API 数值一致，Ke≤g、非法参数、未知标的、并发请求均正确，DB 前后 hash 不变。
- 批次 3B Playwright(Chromium 159 headless) 独立执行 **145 项检查，144 项通过**；唯一 1 项「失败」经核对为测试脚本预期写错（见失败项/观察项 1），页面与 API 实际均正确；375/1280 亮暗、刷新按钮 mock 状态机、6 个旧页面回归、侧栏 12 项全部通过。
- 不含阻塞性失败项；发现若干非阻塞的文档数字偏差与数据源观察项。

---

## A. 批次 1：Vault 迁移与路径规范（PM 条目 1 验收 1–5）

### A1. 目录布局与文件数 → PASS
- `vault/research`: 516 files / 68,192,006 B（迁移时 507）；`vault/library`: 434 files / 59,988,968 B（迁移时 431）；`archive/legacy/jiucai-workflow-v3-code`: 30 files / 535,814 B；`archive/duplicates`: 10 files / 50,749 B；`vault` 合计 994 files / 386,365,669 B（386.4 MB ≈ 368.5 MiB）。
- 事后新增：research +9（国家队 catch-up 3 次 × 3 文件）、library +3（洛格参考抄本）。`vault/MIGRATION.md`、`README.md`、`migration-manifest.json` 均存在。
- 备注：与执行记录「约 371 MB / 982 文件」为 MB/MiB 口径与迁移时点差异（见观察项 3）。

### A2. 旧 4 目录冻结未动 → PASS
- 06_估值系统：507 files / 67,798,177 B / newest mtime 2026-12-25 17:13:54；大土豆：431 / 59,932,902 / 2026-12-11 12:50:49；jiucai v3：39,398 / 365,276,819 / 2026-12-25 13:18:09；银行技能包：10 / 50,749 / 2026-10-16 00:44:06。
- manifest 抽样旧源 8 个（research 4 + library 4）SHA256 **8/8 与清单一致**。
- 旧 `06_估值系统/韭菜指数` 33 目录 = 19 交易日 + 14 `_backup-*`；新 `vault/research/韭菜指数` 同样 33（D10 保留）。旧无 `国家队持仓/2026-12-24`；新 `vault/research/国家队持仓/2026-12-24/` 存在 9 文件（3 次 catch-up）→ 新写入落新根。

### A3. zip / 代码快照 / 重复副本 → PASS
- zip sha256 `12b813a8…2794` == 声明；size 257,351,665；entries 39,354；解压 364,478,520；CRC 抽样 200/200 无坏；抽样 6/6 与源一致；代码快照 30/30 哈希一致；重复副本 vs library 归一化 9/9 一致。

### A4. git 忽略与状态 → PASS
- `git check-ignore -v "ValuationOS/vault/README.md"` → `ValuationOS/.gitignore:10:vault/`；根 `.gitignore:16:ValuationOS/vault/`。
- `git status --short` 总数 **294**；vault 文件 0；已跟踪删除 0；`git ls-files ValuationOS/vault` 0。（build 前后一致）

### A5. 配置与派生路径 → PASS（含口径说明）
- `/api/settings`：`vault_root=...\ValuationOS\vault`；derived `out_root/tato_root/vault_library_root/buffett_skill_dir/leek_spec_dir/dividend_dir/bank_skill_dir` 均新路径且存在，`*_found` 全 True；`DEFAULT_VAULT=...\ValuationOS\vault`；`buffett_history_dir` 属性解析新路径且存在（`/api/settings.derived` 未暴露该键，属既有形状，见观察项 4）。

### A6. DB 只读核查 → PASS
- `reports 37`（latest 36；sources 31 history + 6 workshop）、`report_snapshots 75`、`jobs 7`、`leek_days 18`、`leek_runs 35`、`national_team_runs 27`（3 次重启 catch-up）、`bank_metrics 61`、`bank_pb_daily 55,742`、`bank_refresh_runs 1`。
- 全 39 表 7 种旧前缀变体扫描：**0 命中**；`reports bad_id=0`、id 唯一 37、无重复、orphan snapshots 0；`reports.dir_path` 37/37 存在；`jobs.output_dir` 7/7 存在；`leek_days.dir_path` 18/18 存在；`national_team_runs.payload/html` 各 21 存在；`leek_runs.summary_json` 23 行全为新路径。

### A7. 备份 → PASS
- `valuationos.db.bak-20261225-181922`（26,386,432 B）、`valuationos.db.bak-20261225-184648`（26,394,624 B）、`config.json.bak-20261225-181922`（1,350 B）。

### A8. 只读 API 抽查 → PASS
- `/api/reports` 200（total 36 latest；history 31 / workshop 5）、详情 2 条 200 + md/xlsx 可读（`PK`）；`/api/leek/days/2026-12-25` 200；`/api/national-team/latest` 200（share_date 2026-12-24）；`/api/dividend/overview` 200、framework 1 项 / workbooks 3 项均含新 `rel_path`/`abs_path`；`/api/system-map` 200（roots 新路径）；`doc/buffett_skill` 200（10,141 B）、`doc/bank_skill` 200（5,230 B）；首页引用 `assets/index--WOOAF7w.js`（200，1,098,035 B）/`assets/index-BjdE_F9y.css`（200，102,417 B）。

---

## B. 批次 2：洛格吸收（PM 条目 2 验收 1–4、条目 3 验收 1–4）

### B1. 文档关键词与公式 → PASS
- `10-valuation-and-industry.md`：命中 `8%/10%/12%`×2、`最高支付价`×2、`隐含`×6、`反求`×7、`3×3`×2、`ADR`×2、`VIE`×1、`预扣税`×1、`逐笔汇率`×1、`0%、10%、20%、30%`×1、`观察价`×3、`1.2857`×1、`12.86`×2、`不强制所有公司同一折价比例`×1；无“固定 20% 安全边际为通用规则”等禁止表述。
- `09-data-and-sources.md`：`20-F`×2、`6-K`×1、`存托协议`×2、`ADR`×2、`预扣税`、`逐笔汇率`、`VIE`、`存托费` 命中。
- `SKILL.md`：version `2.3.0`；2.3.0 变更记录注明「吸收洛格价值录（luoge-value v1.0）精华作补充，非替代…」；含「先写一句公司卖什么、谁付款、为何持续付款」「用下一次财报可验证的两个数字裁决」；流程/报告含门槛回报/反求/3×3 网格。示例：PB=(0.12−0.03)/(0.10−0.03)=1.2857、V0=12.86、安全边际 22.22%、观察价 12.86/11.57/10.29/9.00。

### B2. 未改动文件与参考抄本 → PASS
- `buffett_research.md` sha256 `63d93411…fb698`（mtime 2026-12-23 11:37，未动）；`research_audit.py` mtime 2026-12-23 11:57（未动）。
- 抄本 `vault/library/参考方法论/luoge-value/{SKILL.md,luoge.py}` 与桌面原件哈希一致；README 声明不启用 ask/DeepSeek、不参与运行流程。

### B3. 共享内核与 CLI → PASS
- `scripts/valuation_calc.py check` exit 0：「通过：四种模型、有限期残值、反求、现值回代、非法输入。离线自检未发起任何外部调用。」
- 内核/CLI grep `deepseek|DEEPSEEK|urllib|requests|socket|http` 0 命中；imports 仅 json/math/argparse/sys/pathlib。
- 黄金值：eps 基准 value 85.6616835084（差 1.6e-9）、exit 108.663916901（1.1e-9）、irr 0.0753864118、margin −0.1090139268、required_growth 0.0842614219；`grid["+0pp"]["1.0x"] == value`（差 0.0）；hurdle_values 8/10/12% 与 bands 0/10/20/30% 存在；bank 例 11.49659092 与手算一致、期末 BVPS 16.98850541；非法输入（payout>1、未知字段、NaN、price≤0、WACC≤g、shares≤0、负分派、Ke≤g、roe>3）全部 `ValueError`；CLI 非法输入 exit=1；`calc - --json` exit=0。

---

## C. 批次 3A：银行数据底座 + 后端（PM 条目 4 验收 1–5、条目 5 后端部分）

### C1. DB 数据与缺失统计 → PASS
- `bank_metrics` 61：CN 农商行 10/国有大行 6/城商行 17/股份行 9；HK 内银H股 14/香港本地及国际 5；US 0；stale 0；张家港行 002839 农商行。
- null：CN `cet1` 缺 4、`nim` 缺 17，其余 0；HK `npl/prov/cet1/nim/disclosure` 均 19 null（flags `quality_unavailable_hk` 19/19）。
- run `e4731663…` succeeded done 18:47:06→18:48:47；counts `{total:61, ok:61, stale:0, missing:0, CN:42/42, HK:19/19}`；`fx HKD/CNY 0.852365`。`bank_pb_daily` CN 38,376（2021-12-25..2026-12-25）+ HK 17,366；61 个 (market,code)。
- 600036：44.09 / 0.94 / PE 7.27(ttm) / 1,111,943,000,000 / BPS 46.87 / EPS 4.57（年度 5.70）/ ROE 0.1344 / DPS 2.016 / payout 0.3537 / dy 0.0457 / NPL 0.94 / 拨备 389.39 / CET1 14.39 / NIM 1.82 / report 2026-09-30 / disclosure 2026-10-31 / pb_pct_5y 0.4103。
- 00005：123.4（2026-12-24）/ BPS 77.148203 / eps_ttm 10.393908 / roe 0.110136 / eps_annual 8.504848 / dps 5.862314 / payout 0.6893 / pb 1.5995 / pe 11.8723 / mcap 2,110,146,000,000；03968 dual_listed True a_code 600036；002142 35.69 / 0.96 / 7.36 / 2356.82 亿 / ROE 0.1311 / BPS 37.12；601169 6.14 / 0.45 / 6.07 / 1298.18 亿 / ROE 0.0611 / NIM None。
- 与 `bank-data-probe-output.json` 原始值交叉核对一致（BPS/EPS/NONPERLOAN/BLDKBBL/HXYJBCZL/ROEJQ/ROE_AVG/BASIC_EPS）；sources_json 600036 标 `tencent:stock_zh_a_spot_tx`、`price_date_basis=fetch_date`、`pe_kind=ttm`。

### C2. `/api/banks/overview` 与详情 → PASS
- ALL 61 行（CN 42 / HK 19 / US 0）as_of 2026-12-25；CN summary `pb 0.56 / dy 4.085% / roe 9.475%`；HK as_of 2026-12-24（0.5864 / 4.42% / 8.9739%）。
- q=招商银行 → 600036；category 国有大行 6、内银H股 14；sort pb asc / dy desc 正确；latency p50 9.6ms **p95 29.8ms**；`market=US/XX`、`sort=zzz` → 422。
- detail CN/600036、HK/00005 200（defaults/sources/flags/history 齐全）；CN/999999、US/JPM → 404；refresh/status 200（last e4731663… succeeded，running false）、runs 200（1 条）。

### C3. `POST /api/banks/valuation` → PASS
- 默认 600036：pb_roe 69.9033（fair_pb 1.4914, margin 0.3693）、RI 54.0258、DDM 29.6653、PE 交叉 28.8013；primary pb_roe；bands 69.90/62.91/55.92/48.93；reverse implied_roe 9.58%、implied_g 不适用、exit PB 0.77/PE 8.72；grid 3×3（中心 69.90）；scenarios 52.38/69.90/93.27；assumptions_used 来源标签齐全。**独立手算全部一致**。
- 验收例（bps 10、roe 0.12、ke 0.10、g 0.03、payout 0.3、price 10、eps 1）：fair_pb 1.2857142857、value 12.857143、margin 0.222222、implied_roe 0.1、20% 观察价 10.285714、bands 12.86/11.57/10.29/9.00、grid 中心 12.86；无 NaN/Inf。
- Ke=g=10% → 200 `valuation_available=false`、三锚 reason「不适用：要求回报必须大于永续增长（Ke > g）」、bands null、grid 6 格 null、无 NaN/Inf/undefined；Ke<g、ROE≤g 行为正确（primary 转 ri）。
- 非法：ke=0 → 422 明确信息；payout=2、bps=-5、years=1.5、未知字段、US、空 code、ke="abc" → 422；未知 code → 404；极值有限。

### C4. 只读性与并发探针 → PASS
- 调用前后 `bank_*` 内容/行数 hash `aedc173fc462c6fd` 不变；12 并发 valuation 全 200、结果一致、max 139.7ms；12 并发 overview 全 200、0.20s；`bank_refresh_runs` 始终 1 条。

### C5. 模块/系统地图/验证文档 → PASS
- `/api/modules` 12 项：… dividend 90 → **banks 银行估值 银 /banks invest-market 95** → settings 110；`/api/system-map` 含 banks；`doc/bank_skill` 200（5,230 B）；`bank-data-validation.md`（23,661 B，18:49）与实现/DB 一致。

---

## D. 批次 3B：银行估值前端（PM 条目 5 验收 1–5）

### D1. 构建 → PASS
- `tsc --noEmit && vite build` 成功（197 modules）；产物 `index-BjdE_F9y.css` 102.41 kB、`index--WOOAF7w.js` 1,098.03 kB —— 与执行记录一致；服务端实际下发同二文件（200，字节数一致）。

### D2. Playwright 独立验证（Chromium 159 headless，只读；刷新仅 mock）→ PASS（144/145；1 条为测试预期错误）
- `/banks` 1280 亮：侧栏 12 项（…红利专区|银行估值|情报台|设置）；「银行估值」在红利之后（市场分组）；页签 `A股(42) / 港股(19)` 无美股；CN summary 0.56 / 4.09% / 9.48% / 42/42；类别 chips 42/6/9/17/10；行数 42；无 NaN/Infinity/undefined；搜索招商银行→600036；国有大行→6；排序（股息率 desc 华夏/上海/光大；PB asc 民生/郑州/贵阳）；点击行 → `/banks/CN/600036`。
- 600036 详情：事实区（44.09 / 0.94 / **PE（TTM）** 7.27 / 13.44% / 46.87 / 2.016 / 4.57% / 35.37% / 389.39% / 14.39% / 1.82% / 2026-09-30 / 2026-10-31）；三锚 69.9033 / 54.0258 / 29.6653 == API；PE 交叉 28.80；bands 69.90/62.91/55.92/48.93；reverse；3×3 9 格；三情景 52.38/69.90/93.27；免责声明；默认输入与来源标签。
- 改假设（ROE=12、BPS=10）→ fair PB 1.2857、value 12.857142857、POST 仅 `{roe:0.12,bps:10}`；bands 12.86/11.57/10.29/9.00；ke=9.5 → 13.846153846 + POST 含 `ke:0.095`；**Ke=g=10%** → 不适用 reason、bands 隐藏、无 NaN/Infinity/undefined、facts 不变；重置 → 69.9033 恢复。
- （1 条 FAIL 为脚本预期：页面现价 44.09 不可改，PB_obs=44.09/10=4.409 → 隐含 ROE 33.86% 正确；用 price=10 调 API 得 implied_roe=0.1、margin 22.22%、20% 观察价 10.29，见失败项/观察项 1。）
- HK 00005 详情：汇丰控股 00005 / 2026-12-24；123.40 / 1.60 / 11.87 TTM / 77.15 / 5.862 / 11.01%；质量 6 项全「— 未获取」+「不以 0 填充」提示；三锚 88.32/80.30/86.26。
- HK overview：19 行；A+H 徽标 14；summary 0.59 / 4.42% / 8.97% / 19/19；chips 内银H股 14 / 香港本地及国际 5。
- 刷新 mock（route 拦截，未触真实）：202 → 已触发提示，status done → 刷新完成提示（61 只/成功 61/stale 0/缺失 0）；仅 1 次 POST `{force_fundamentals:false, history:true}`；409 → 「刷新进行中…」；mock 后 `bank_refresh_runs` 仍 1。
- 375 亮/暗 + 1280 暗：`scrollWidth==innerWidth==375` 无横向溢出；42 移动卡片；移动抽屉含「银行估值」；详情三锚可见；无 console/pageerror。
- 回归（1280 亮）：`/`、`/dividend`、`/intel`、`/intel/timeline`、`/settings`、`/reports` 均加载、无溢出、侧栏 12 链接、无 console/pageerror。

### D3. 复核「隐含 ROE 33.86%」与验收例 → PASS
- price=44.09 时 pb_obs=4.409 → implied_roe 0.33863 == 手算；price=10 时 implied_roe 0.1 == PM 例。

---

## 回归检查

| 检查 | 结果 |
|---|---|
| 全量 pytest | **1000 passed**, 1 warning, 50.24s（test_valuation_core 70、test_bank_valuation 17、test_bank_fetch 20、test_bank_api 24、test_system_map 24、test_settings_api 12） |
| 前端构建 | 成功，hash 与执行记录一致 |
| 旧页面（/、/dividend、/intel、/intel/timeline、/settings、/reports） | 全部正常、无 console/pageerror、无溢出 |
| `/api/reports` 详情/文件 | 200；xlsx `PK` 魔数；新 vault 路径 |
| `/api/dividend/framework`+`workbooks` | 200；rel/abs 新路径 |
| `/api/system-map` + doc buffett_skill/bank_skill | 200；roots 新路径 |
| 旧 4 目录未修改 | 文件数/大小/mtime + manifest 抽样 8/8 |
| 无跟踪删除 / vault 不入 git | 294 项、vault 0、删除 0、git ls-files vault 0 |

## 失败项 / 观察项（均非阻塞）

1. Playwright 单条「FAIL」= 测试预期错误，非产品缺陷（price=44.09 时隐含 ROE 33.86% 正确；price=10 时 API implied_roe=0.1 精确匹配验收例 22.22%/10.00%/10.29）。
2. 执行记录单文件用例数偏差：`test_bank_fetch.py` 实测 20（写 18）、`test_bank_api.py` 实测 24（写 26）；四文件合计 131，银行测试合计 61 与执行记录一致，总数 1000 无误。
3. 执行记录「vault 约 371 MB / 982 文件」vs 实测 386.4 MB（≈368.5 MiB）/ 994 文件（+12：国家队 catch-up 9 + 洛格 3）——MB/MiB 口径 + 迁移后新写入。
4. `/api/settings.derived` 不含 `buffett_history_dir`（属性在 `config.py:268` 存在且新路径存在；`routers/system.py` 与测试从未暴露该键，既有形状）。
5. `/api/reports` total=36（latest）而 DB 37（含 1 条旧版宁德时代 workshop `54f4625e0afe`）——既有语义。
6. `national_team_runs=27`：3 次停止重启（18:20:38/18:46:56/18:50:56）各触发既有 catch-up（degraded）并写 3 文件到新 vault（共 9）——验证新写入落新根；每次重启重复补跑属既有行为。
7. 港股 `bank_pb_daily` 日期语义：19 只港股历史 PB 序列最新日为 2026-12-25（HK 休市）且约 2 天间隔（00005: 12-25/12-23/12-21/12-19）——来自百度「近五年」序列本身（fetch 只做字符串归一）；`price_date` 仍正确为新浪快照 2026-12-24。建议界面/文档注明「近 5 年 PB 分位来自百度序列，日期为非交易日对齐的近似序列」。
8. 「缺失显示 —」表格路径现网 61 行无 null（表格列均无缺）；已在港股 00005 详情质量指标验证「— 未获取」6/6；stale 徽标当前 stale=0 未现场观测（单测/mock 覆盖）。
9. 18:20–18:53 既有调度附加写入（dividend raw/state、company_list 等，由重启触发，非本轮代码）。

## 风险与遗漏

- 未验证（按指令不触发）：真实 `POST /api/banks/refresh`（仅验证既有 run + 浏览器 mock 状态机；mock 后 run 仍 1、running=false）；`POST /api/reports/scan`（间接验证）。
- 未覆盖 UI：375 仅测 A 股总览与 600036 详情（未测 375 港股详情/总览与移动端刷新按钮）；「价值非正」无真实样本（单测覆盖）；带参旧页面未测（按范围仅 6 页回归）。
- 数据源风险：东财 push2 限流→腾讯/新浪主源；腾讯 PE 为 TTM（`pe_kind=ttm`，若东财恢复将变 dynamic）；港股质量指标全 null；港股 PB/PE 自算与百度约 14% 差异；首次全量刷新 102.8s，缓存命中耗时未实测。
- 每次重启触发国家队 catch-up（degraded）产生重复归档/run——既有调度行为，建议下轮评估幂等。
- 旧目录「冻结」靠约定 + 文档声明（未改 NTFS 权限）；已通过 mtime/哈希抽样证明本窗口内未被写入。

## 测试对服务 / 构建的影响

- 未重启；uvicorn PID 仍 **28188 / 24036**（18:50:55 启动），`/api/health` 200（19:09:53）。
- 数据：仅 GET + 无状态 valuation；`bank_*` hash 前后一致（61/55,742/1 run）；`national_team_runs` 未新增；19:00 后 vault 无新文件；旧 4 目录未动；浏览器刷新用 route mock，未发真实 POST。
- 构建：`npm run build` 重生成 dist，hash 一致；git 前后 294 项。
- 临时脚本/JSON 已清理；仅保留 14 张截图（`%TEMP%\vos-verify-r3-*.png`）：banks-1280-light、banks-hk-1280-light、bank-600036-1280-light、bank-00005-1280-light、banks-1280-dark、bank-600036-1280-dark、banks-375-light/dark、bank-600036-375-light/dark、bank-refresh-done、bank-refresh-409、reg--1280-light、reg-dividend-1280-light。

## 与用户决策 D1–D10 对照

| 决策 | 结果 |
|---|---|
| D1 复制+旧目录冻结不删 | PASS — 旧 4 目录存在且未改；新 vault 校验通过；MIGRATION.md 含回滚 |
| D2 韭菜 v3 瘦身代码+zip | PASS — 30/30 哈希；zip 39,354 条 / 257,351,665 B / SHA256 匹配 / CRC 200 无坏 / 抽样 6/6 |
| D3 `ValuationOS\vault\{research,library,archive}` + gitignore | PASS |
| D4 A 42 + HK 19，A+H 拆行不合并，美股不做 | PASS（US 无行、market=US 422、`/api/banks/US` 404、页面无美股） |
| D5 v1 看板 + 三锚估值卡，不含 Excel/评分/画像/提醒 | PASS |
| D6 `/banks`，投研→市场 order 95「银行估值」印章「银」 | PASS |
| D7 仅手动刷新（无 16:15） | PASS |
| D8 洛格=文档+共享内核，不改 research.json/审计，不接 ask/DeepSeek | PASS |
| D9 Ke10%/g3%/ROE 报告值标可持续化/支付率缺则 30%/三锚并列/Ke≤g 不适用 | PASS |
| D10 不删旧备份/重复副本 | PASS |

**VERDICT: PASS**

---

# 第 3 部分 · P2 批次 4 独立验收（2026-12-25 22:0x）

**复验者**：独立测试经理（只读代码 + 运行测试/页面；未修改项目代码，未提交 git，未重启后端）
**服务**：uvicorn PID 25412，全程未变，health 200
**基线（复验开始时实测）**：`jobs=9`（research 5 succeeded + 2 failed；bank_research 1 succeeded `6a36623a53da` + 1 canceled `6b14f0152947`）、`reports=37`、`bank_refresh_runs=1`、`bank_watchlist=0`、`bank_metrics=61`、`bank_refresh_enabled=true / bank_alert_pb_pct=0.2 / bank_us_enabled=false`、git 298、旧 4 目录存在。

## 总结论：**PASS**（含 1 个低危 API 校验缺陷 F1 与 1 起复验过程事故披露）

PM 条目 6、7 验收标准 1–3 与用户决策全部经独立复验通过：全量 pytest **1051 passed**、前端 build hash 一致（`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`）、UI 90/91（唯一“失败”为 mock 4xx 触发的浏览器网络 console 条目，预期内）、真实产物经独立脚本与 openpyxl/zipfile 复核。

**复验过程事故披露（非执行方问题）**：测试经理在“非法 confirm”边界探针发送 `{"confirm":"yes"}`，因 Pydantic 宽松布尔转 True，**真实创建任务 `fd1076af1bcd`**（22:03:36），约 4 秒后取消（22:03:40，用户取消）。无 xlsx（仅 `_result.json` 443 B，会话做了 2 次 Read 后即终止）。未删除任何文件。最终 `jobs=10`（+1 canceled `fd1076af1bcd`）、新增 `vault/research/银行估值/600036-2026-12-25-3/` 与 `backend/data/jobs/fd1076af1bcd/`。

## A. P2-A：16:15 调度 + 关注/徽标 + 美股开关 → PASS

- **调度代码/决策**：`auto_refresh_decision` 顺序 `disabled → non_trading_day → before_time(<16:15) → running → already_done → scheduled`；`already_done` 认今日任意 trigger 的 succeeded；`catch_up`/`start_catch_up_thread` 在 lifespan；Cron `15 16 * * 1-5`；`schedules.banks` time/retry_time 修改被 400 拒绝（单测）；配置默认 true/0.20/false。
- **状态 API/重启幂等**：`/api/banks/refresh/status` 的 `schedule` = `{enabled:true, time:"16:15", cron:"15 16 * * 1-5", next_run:"2026-12-28T16:15:00+08:00", today_done:true, today_succeeded:{manual e4731663…}}`；`/api/banks/schedule` 同对象；`/api/settings.schedules.banks` editable_fields `["enabled"]`；`bank_refresh_runs=1`；日志 `银行启动补跑跳过：already_done（2026-12-25）`。
- **关注 CRUD**：PUT 600036 ×2 幂等（watched true/count 1）；`overview?watchlist=1` 仅 1 行；detail watched true；DELETE ×2 幂等（removed true/false）；未知 404、非法 market 422、US 422（美股关闭）、已退市 HK/00011 404；**结尾 watchlist 0 行**。
- **告警 14**：ALL `alerts_count=14`（CN 13 + HK 1），分位逐项核对一致（600016 0.1214、002936 0.0022、601997 0.1357、601818 0.1652、001227 0.0111、002958 0.0460、600928 0.0602、601860 0.0109、603323 0.1105、601528 0.1575、600908 0.0985、002839 0.0361、601128 0.0164；HK 02016 0.1696）；行字段 `watched/alerts/alert_notes` 完整；`derive_alerts` 规则（pb≤阈值且非 stale / stale 不出价格提示 / 样本不足 notes）单测覆盖；定向 51 passed。
- **美股**：`overview?market=US` 422、`/api/banks/US/JPM` 404、`PUT watchlist US` 422、ALL 仅 CN/HK；`bank-data-validation.md §6` 结论一致。

## B. P2-B：银行 11 表 Excel 深度入口 + 真实试跑产物 → PASS

- **代码/模板**：`bank_research.md` 占位符齐全、11 表顺序、自检要求；`deep_report.py` preflight→`_claim_out_dir`→INSERT 顺序（失败不建任务/目录），`_run` 复用 semaphore/`_running`/`_update`，`classify_bank_result`（无 xlsx failed / rc0 succeeded / 否则 partial），`_result.json`，不调 `reports_index.scan_all()`；`get_job` 对 bank 返回 delivery null + bank_result；`mark_orphans` 标 failed；路由/`extra=forbid`；20 新用例全过。
- **负向请求**：`{}`/`{"confirm":false}`/无 body → 400；`{"confirm":false,"foo":1}` → 422；unknown → 404；US/XX → 422；均未建任务（另见 F1）。
- **真实试跑产物（`6a36623a53da`）**：succeeded；11 表 = [一图流、投资者画像、投资结论、估值系统、估值敏感性、股息估值、财务十年、资产质量、同业比较、巴菲特框架、数据与来源]；独立运行 `check_bank_report.py` → **rc=0 / PASS / mode=full / 745 公式 / 3 图表 / cached_formula_errors [] / problems []**；xlsx 76,876 B、summary.md 1,669 B、_result.json 2,459 B 下载 200 且 sha 一致；抽查数据格命中（44.09、2026-09-30、2026-10-31、13.44%、46.87、2.016、0.94%、7.27、389.39、14.39、1.82）；「未获取」出现于 9 张表；summary 摘要（中枢 55.12 元、区间 41.44–55.12）为模型结论未核验正确性（结构/事实字段一致）。
- **不污染**：`reports` 37（无「银行估值」行）；`/api/reports` 36 latest 无银行；`jobs` 复验开始 9、结束 10（含复验事故 +1）。

## C. 事故披露核对（`6b14f0152947`）→ PASS（影响评估一致）

- job：canceled、created 21:55:26、finished 21:55:42、error 用户取消、template bank、model deepseek-flash；`600036-2026-12-25-2/` 仅 `_result.json`（444 B，xlsx null / sheets []）；`backend/data/jobs/6b14f0152947/` 存在（events/prompt/params/raw 744,685 B）；成功目录 `600036-2026-12-25/` 无改动（mtime/sha 一致）。
- 判定：未造成数据损坏/丢失/半成品覆盖；仅遗留 canceled 行 + 空壳目录 + job 数据目录（未删除，待用户决定清理）。另 `fd1076af1bcd`（复验方事故）同型。

## D. P2-C：前端 → PASS（90/91；1 条为 mock 4xx 网络 console，预期）

- **构建**：`tsc --noEmit && vite build` 成功；产物 `index-Q8d0E2ES.css` 103.24 kB、`index-BIg5nTaS.js` 1,128.37 kB，服务 `/` 引用同 hash。
- **/banks**：头部提示数 13 == 徽标 13 == API CN 13；600016「PB 低位 · 近5年分位 12.1%」；600036 无告警；调度状态「自动刷新：工作日 16:15 · 下次 12-28 16:15」；HK 19 行 / 提示 1 / 02016 17.0%；星标 600036 → watched true 不跳转 → 「只看关注」仅 600036 → 取消 → 0 行 → 恢复 42 行；无 console/pageerror。
- **600036 详情**：历史列表（2 canceled + 1 succeeded）「已取消/错误：用户取消/已完成」；点“查看产物”显示 succeeded（11 张/完整版/745/3/PASS、11 sheet chips）；xlsx 200 76,876 B、summary 200 1,669 B；确认弹窗文案齐全，取消→0 POST；mock 202→running→succeeded UI、400/409/503 文案正确（4 次 POST 全被拦截且 body 均 `{"confirm":true}`）；无真实泄漏。
- **/settings**：银行估值卡（16:15 只读、enabled 可编辑、下次 2026-12-28 16:15、cron）；保存 mock 验证 body 仅 `{"schedules":{"banks":{"enabled":false}}}`；真实 config 未变。
- **任务页**：`/jobs/6a36623a53da` 显示银行核验块/产物链接/无「继续研究」；`/jobs/19b22ff37568` Buffett 正常。
- **375 亮/暗 + 回归**：无溢出、无 console/pageerror；`/`、`/dividend`、`/intel/timeline`、`/settings` 正常。
- **最终状态**：watchlist 0、bank_refresh_runs 1、reports 37、jobs 10（含事故 +1）、config flags 未变（true/0.2/false）、PID 未变。

## E. 回归与状态

- 全量 pytest **1051 passed**（52.05s）；build hash 一致；health 200；git 298 全程不变；vault 未被 git 跟踪；旧 4 目录 4/4 存在；未写生产数据（watchlist 临时增删清空；复验事故除外）。

## 失败项（首轮）

### F1（低危 · API 校验一致性）：deep-report 的 `confirm` 宽松布尔
- 复现：`POST /api/banks/CN/600036/deep-report -d '{"confirm":"yes"}'` → 202 建任务（本次即 `fd1076af1bcd`，已取消）。
- 实际：Pydantic `confirm: bool` 把 `"yes"/"on"/1/"1"` 转 True；期望仅 JSON `true` 才创建（同仓库 settings 布尔为严格校验）。
- 建议：`StrictBool` 或 validator；不影响前端（固定发 true）与“不自动确认”语义，但属安全闸门输入校验缺口。

### F2（复验过程事故，非实现缺陷）
- 测试经理自拟边界探针 `{"confirm":"yes"}` 突破“不创建任务”约束，产生 canceled `fd1076af1bcd` + `-3` 空壳目录 + job 数据目录（raw 10,385 B、2 次 Read 后取消）。未删除；最终 jobs=10、bank_research=3、银行估值目录 3 个。建议由用户决定清理 `-2`/`-3` 与两条 canceled 记录及对应 `backend/data/jobs/*`。

## 风险与遗漏（观察项）

1. 历史列表仅对最近 2 条终态取详情（防 N+1）；条目多时内联摘要/链接弱化（点“查看产物”仍可）。
2. `already_done` 仅认 succeeded：16:15 自动刷新得 degraded 后当日不自动重试（单测固化；建议评估）。
3. `next_run` 不扣节假日（工作日 cron 预览；当日由交易日守卫跳过）。
4. 未实测（约束）：`bank_us_enabled=true` 的 UI（单测覆盖）、调度关闭态 UI mock、`schedules.banks.time` 真实 PUT 拒绝（单测覆盖）、真实刷新。
5. 产物内容（中枢 55.12 元、基准研究分 74.2 等）为单个成功样本且模型生成；仅核验结构与事实字段，未核验模型计算/叙事正确性。
6. 目录计数因事故为 3（成功 1 + 空壳 2）；DB 写入在 WAL 中。
7. 环境小差异：venv python 的 site-packages 解析到 workbuddy Python 3.13.12（不影响结果）。
8. 执行记录真实性：抽查全部一致，未发现数据造假或与记录不符（1051 passed、hash、alerts 14、checker 745/3、xlsx 76,876、summary 1,669、jobs 9（起始）、日志 already_done、git 298、旧目录 4/4）。

## 测试对服务/构建的影响

- 未重启；PID 25412 全程未变；除复验事故（`fd1076af1bcd`，3.5s 会话）+ watchlist 临时增删（清空）外无业务写入；`reports` 37、`bank_metrics` 61、`bank_refresh_runs` 1 未变；config 未变；`npm run build` 重跑 hash 一致；git 298 未变；临时脚本在 `%TEMP%\vosv\`，截图 15 张 `%TEMP%\vos-verify-p2-*.png`（banks-1280-light、banks-hk-1280-light、detail-1280-light、confirm-dialog、deep-mock-succeeded、settings-1280-light、job-bank-1280-light、job-buffett-1280-light、banks-375-light/dark、detail-375-light/dark、banks-1280-dark、detail-1280-dark、regression-settings-1280-light）。

**VERDICT: PASS**（P2 首轮；F1 为低危建议项，见下节修复复验）

---

## 第 4 部分 · F1（deep-report `confirm` 严格布尔）修复与独立复验（2026-12-25 22:10）

### 修复
- `backend/app/routers/bank.py`：`from pydantic import ... StrictBool`；`DeepReportIn.confirm: StrictBool | None = None`（仅接受 JSON `true`/`false`；`"yes"/"on"/1/"1"` → 422；缺失/`false` → 400）。
- `backend/tests/test_bank_deep_report.py`：`test_confirm_required_and_create` 增加 5 个非布尔值（`"yes","true","on",1,"1"`）→ 422 断言且 `_jobs_rows()==[]`、无 `银行估值` 目录。
- 全量 pytest **1051 passed**；重启服务（新 uvicorn PID **21648 / 23760**，health 200 v0.7.0，22:10:01）。

### 独立复验（测试经理，VERDICT: PASS）
- 源码/测试断言核实（`StrictBool`、`confirm is not True`、全 app 仅此一处 confirm 字段）；pytest 1051 passed（定向 20 passed）。
- 真实 API 负向探测（未发送任何单独 `{"confirm":true}`）：
  - `{"confirm":"yes"}`/`1`/`"on"`/`"true"` → **422 bool_type**；`{"confirm":false}` / `{}` / 无 body → **400**；`{"confirm":true,"extra":1}` → **422 extra_forbidden**；
  - 对抗补充：`null` → 400；`0`/`1.0`/`[true]`/`{"v":true}`/`"TRUE"`/`"false"` → 422；未知标的 `{"confirm":false}` → 400、`{"confirm":"yes"}` → 422；
  - 探测前后计数不变：`jobs=10`、`bank_research=3`（2 canceled + 1 succeeded）、`vault/research/银行估值/` 仍 3 个目录（无 `-4`）、`reports=37`、`bank_refresh_runs=1`、`bank_watchlist=0`。
- 状态：health 200；PID 21648/23760；flags `bank_refresh_enabled=true / bank_us_enabled=false / bank_alert_pb_pct=0.2` 未变；`/api/banks/CN/600036/deep-reports` 恰好 3 条（fd1076af1bcd canceled、6b14f0152947 canceled、6a36623a53da succeeded）。
- 无失败项；未发现其他路由存在同类宽松 `confirm` 问题。

**VERDICT: PASS**（P2 最终结论）
