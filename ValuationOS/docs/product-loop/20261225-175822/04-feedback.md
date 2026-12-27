# 04 · 产品反馈：Vault 整合与路径规范、洛格精华吸收、银行估值模块（2026-12-25）

## 一句话结论

本轮三项需求（批次 1–3，按你拍板的 D1–D10）全部落地，独立验收 **PASS**（全量 pytest **1000 passed**、构建 hash 一致、145 项页面检查 144 通过且唯一 FAIL 为测试预期写错）：① 4 个散落目录已**复制整合**进 `ValuationOS\vault\{research,library,archive}` 并完成 DB 路径/研报 id 级联迁移，旧目录原样冻结可回退；② 洛格价值录的精华写进巴菲特参考（2.3.0）+ 抽成共享纯 Python 估值内核与离线 CLI；③ 新增**「银行估值」**板块 `/banks`（A 股 42 + 港股 19，真实数据 61 家、55,742 条历史 PB，三锚估值卡、可调假设、反求、3×3 敏感性、现价反求、观察价）。P2（16:15 定时、关注提醒、美股实验池、银行 11 表 Excel 入口）按约定未做。

## 做了什么（对应 PM 条目）

1. **批次 1 · Vault 迁移与路径规范（P0，条目 1）**
   - 新根 `ValuationOS\vault\`：`research/`（原 06_估值系统 507 文件）、`library/`（原大土豆 431 文件）、`archive/legacy/jiucai-workflow-v3-code`（30 文件，523KB）+ `jiucai-workflow-v3-runs.zip`（39,354 条 → 245.4MB，sha256 `12b813a8…`）、`archive/duplicates/银行估值系统技能包（2026-10-15）`（10 文件）。逐文件 SHA256：**missing 0 / mismatch 0**。
   - `.gitignore` 先加 `vault/`（根 + ValuationOS 双保险，`git check-ignore` 命中；`vault` 不入 git，`git status` 无 vault 文件、无跟踪删除）。
   - 停服 ~90s → 备份（`valuationos.db.bak-20261225-181922`、`config.json.bak-20261225-181922`）→ 迁移 → 重启。DB：`jobs` 7、`reports` 37（id 按新路径重算并级联 `report_snapshots` 75、无重复）、`leek_days` 18、`leek_runs` 35、`national_team_runs` 24→27（重启 catch-up 写新根）；**全库旧前缀 0 残留**；`POST /api/reports/scan` 仍 37、无重复。
   - `config.py` 默认 vault 改项目内、新增 `vault_library_root`/`bank_skill_dir`（`/api/settings` derived 已含；旧字段名不变）；后端/前端/测试/文档旧路径引用全部更新（`FrameworkData.tsx` 去掉 `obsidian://...大土豆...` 硬编码，改 `rel_path` + `obsidian://open?path=<abs>`；文案“大土豆”来源标签→“资产库历史”，API source 值不变）。
   - 旧 4 目录**未删未改**（文件数/大小/mtime/抽样哈希一致），`vault\MIGRATION.md` 记录旧→新映射与回滚步骤。
2. **批次 2 · 洛格精华吸收（P1，条目 2+3）**
   - 巴菲特参考 `10-valuation-and-industry.md` 新增：要求回报与门槛价（8%/10%/12%、最高支付价、股东 IRR、0/10/20/30% 观察价）、现价反求（隐含增长/退出 PE/PB/ROE/永续首年 FCFF）、3×3 敏感性网格；A/H 节补 ADR 1:n、VIE、存托费、预扣税、逐笔汇率；`09-data-and-sources.md` 补 20-F/6-K、存托协议、预扣税、汇率记录；`SKILL.md` 升 **2.3.0** + 变更记录（注明洛格精华补充、非替代）。未改 `buffett_research.md`（哈希 `63d93411…698`）、`research_audit.py`、research.json schema。
   - 参考抄本：`vault\library\参考方法论\luoge-value\{SKILL.md,luoge.py,README.md}`（README 声明仅离线、不启用 ask/DeepSeek）。
   - 新 `backend/app/services/valuation_core.py`（纯标准库四模型：eps/bank/equity/fcff、prices/bands、IRR、hurdle 8/10/12%、反求、3×3 grid、`pb_roe_value`/`implied_roe`/`implied_growth`）；新 `scripts/valuation_calc.py`（`check`/`demo`/`calc`，无 `ask`、无网络）；新 `backend/tests/test_valuation_core.py` **70 用例**（luoge.py 黄金值 1e-7、回代、非法输入）。
3. **批次 3A · 银行数据底座 + 后端（P1，条目 4+条目 5 后端）**
   - 先导验证（`bank-data-validation.md`）：东财 push2 行情限流 → A 股主源腾讯 `stock_zh_a_spot_tx`（4s，5585 行）；A 股财务 `stock_financial_analysis_indicator_em` 含 **不良率/拨备覆盖率/CET1/净息差**；港股行情新浪 `stock_hk_spot_sina`（快照日 2026-12-24）、港股财务/分红可用但**无质量指标/披露日 → null**；百度历史 PB/PE 可用；汇率 `fx_spot_quote` HKD/CNY 0.852365；**恒生银行 00011 已退市 → 港股核心池固化为 19 家**；美股不做（`bank_us_enabled=false`）。
   - 新包 `backend/app/services/bank/{universe,fetch,store,refresh,valuation}.py`；`db.py` 新表 `bank_metrics`/`bank_pb_daily`/`bank_refresh_runs`；`routers/bank.py` 6 接口（`GET /api/banks/overview`、`GET /api/banks/{market}/{code}`、`POST /api/banks/valuation`、`POST /api/banks/refresh`、`GET /api/banks/refresh/status`、`GET /api/banks/runs`）；`system_map` 注册 `banks`（投研→市场 order 95）与 `bank_skill` 文档；`main.py` 注册 + 启动 `mark_interrupted`。
   - **真实刷新**：备份 `valuationos.db.bak-20261225-184648` → `POST /api/banks/refresh`（并发 409）→ 102.8s（quotes 18.2s / fundamentals 34.1s / history 50.5s）→ **succeeded，61/61（CN 42、HK 19）**；`bank_metrics` 61、`bank_pb_daily` 55,742；CN 缺 CET1 4/42、缺 NIM 17/42（null），HK 质量指标全 null 带 flags；源响应抽查（600036/002142/601169/002839/00005/03968/01398/02388）逐字段 MATCH。
   - 估值 API：默认 600036 → PB–ROE 69.90 / RI 54.03 / DDM 29.67 / PE 交叉 28.80（三锚并列无加权）；验收例（BPS=10/ROE=12%/Ke=10%/g=3%/现价 10）→ 合理 PB **1.2857**、价值 **12.86**、安全边际 **22.22%**、隐含 ROE **10.00%**、20% 观察价 **10.29**；`Ke≤g` → `valuation_available=false` + 不适用原因、无 NaN；非法参数 422、未知 404；GET 不触网、不写库（hash 前后一致）；overview p95 29.8ms。
   - 新测试 61 → 全量 **1000 passed**。
4. **批次 3B · 银行估值前端（P1，条目 5 前端）**
   - `frontend/src/pages/BankValuation.tsx` + `components/bank/*`（总览/事实/假设/三锚结果/反求/观察价/3×3 网格/三情景）+ `lib/bank.ts`；路由 `/banks`、`/banks/:market/:code`；`nav.ts` 兜底 11→12、`Sidebar` 图标、`Icon` 新增 `bank`。
   - 总览：A股(42)/港股(19) 页签（无美股入口）；概览条（中位 PB 0.56 / 股息率 4.09% / ROE 9.48%）；类别 chips（6/9/17/10；港股 14/5）、搜索、排序；桌面表 + 375 卡片；缺失「—」、stale、A+H 徽标（14 只，拆行不合并）；手动「刷新数据」按钮（202→轮询→回刷；409 提示；自测用 mock 未触真实刷新）。
   - 估值卡：事实区（含质量指标、来源、报告期/披露日；HK 质量 6 项「— 未获取/不以 0 填充」）；假设区 7 项可改 + 来源标签 + 重置 + 防抖（仅发送改动字段）；三锚并列（PB–ROE 主锚）+ PE 交叉 + 反求 + 0/10/20/30% 观察价 + 3×3 网格 + 三情景 + 免责声明；`Ke≤g` 显示不适用、无 NaN。
   - 构建 **`index--WOOAF7w.js` / `index-BjdE_F9y.css`**；Playwright 145 项检查 144 通过（1 项为测试预期写错）。

## 验证结果

- **测试经理：PASS**（`03-test-report.md`）。全量 pytest **1000 passed**（867 基线 → 批次1 +2=869 → 批次2 +70=939 → 批次3A +61=1000）；构建 hash 一致（`index--WOOAF7w.js` / `index-BjdE_F9y.css`）。
- 逐项复验：A 迁移（哈希 8/8、旧源 8/8、zip CRC 200 无坏、DB 旧前缀 0、reports.id 全匹配、备份 3 份、只读 API 200）；B 洛格（10/09/SKILL 关键词、2.3.0、`buffett_research.md` 哈希未变、内核黄金值 1e-9 级、无网络依赖）；C 银行后端（61/55,742/1 run、类别 6/9/17/10 + 14/5、dual 14、null 分布、overview/详情/valuation/边界/并发 12/只读 hash 一致）；D 前端（侧栏顺序、42/19、筛选/搜索/排序、600036/00005 三锚与 API 一致、改假设与 Ke=g、375/1280 亮暗、mock 刷新 202/409、6 页回归、无 console/pageerror）。
- **失败项**：无（Playwright 1 条“FAIL”经复核是测试脚本预期写错——页面现价 44.09 不可改，PB_obs=4.409 → 隐含 ROE 33.86% 正确；用 price=10 调 API 即得 10.00%）。
- **观察项（非阻塞）**：`02-execution.md` 个别人数/体积口径偏差（银行测试单文件数 20/24 而非 18/26，四文件合计 131 与银行合计 61、总数 1000 正确；vault 371 MB→实测 386.4MB/994 文件为 MB/MiB 及迁移后新写入）；`/api/settings.derived` 未含 `buffett_history_dir`（既有形状，属性存在）；`/api/reports` total 36（latest）vs DB 37（含 1 条旧版）；每次停服重启触发既有国家队 catch-up（degraded）重复归档；港股 `bank_pb_daily` 来自百度“近五年”序列（日期为非交易日对齐近似、HK 最新日 12-25 休市）；现网 61 行表格列无 null、stale=0 未现场观测（单测/mock 覆盖）；375 仅测 A 股总览与 600036 详情。

## 指标/变化

- 测试：867 → **1000 passed**（+133：路径 2、估值内核 70、银行 61）；前端产物 `index-CcKeFPip.js` → **`index--WOOAF7w.js` / `index-BjdE_F9y.css`**。
- 资产：vault `research` 507 文件 → library 431 → 迁移后 386.4 MB（含 245.4MB zip）/ 994 文件；旧 4 目录（约 590MB）冻结保留（总磁盘双份）。
- DB：`reports` 37、`snapshots` 75、`jobs` 7、`leek_days` 18、`national_team_runs` 27；新增 `bank_metrics` 61、`bank_pb_daily` 55,742、`bank_refresh_runs` 1。
- 银行数据：CN 42（中位 PB 0.56 / 股息率 4.085% / ROE 9.475%）、HK 19（as_of 12-24）；A 股质量指标覆盖：NPL/拨备 42/42、CET1 38/42、NIM 25/42。
- 性能：首次全量刷新 102.8s；overview p50 9.6ms / p95 29.8ms。
- git：294 项未提交（vault 不入 git、无跟踪删除）；备份 3 份（DB×2、config×1）。

## 遗留与下一轮建议

- **P2（按约定另议）**：① 16:15 工作日自动行情刷新（可关）；② 关注/自选 + 研究提示徽标；③ 美股银行实验池（`bank_us_enabled`，需数据源验证）；④ 银行 11 表 Excel 深度报告入口（复用 `bank-research-excel` skill；需先 `claude` 登录——当前 CLI 仍未登录）；⑤ 375 版港股详情/移动刷新按钮补齐测试。
- **小修**：文档统一 MB/MiB 口径并更新 vault 体积/文件数、测试单文件用例数；界面/文档注明「近 5 年 PB 分位来自百度序列（日期近似）」；评估国家队 catch-up 每次重启重复写 degraded 的幂等；旧 4 目录是否清理（待你签字；`vault\MIGRATION.md` 有清单与回滚）。
- 数据源提醒：东财 push2 限流时 A 股 PE 为腾讯 TTM（`pe_kind=ttm`）；东财恢复会切 dynamic；港股质量指标不可得（null+flags）。

## 风险与回退

- 无 FAIL。回退：停服 → 恢复 `valuationos.db.bak-20261225-181922` + `config.json.bak-20261225-181922` → `vault_root` 指回旧根 → 重启（旧 4 目录原样保留）；银行模块可隐藏路由/停用接口，表为新增无旧依赖；新 `vault\` 可保留或经你确认后删除。
- 未提交 git：**294 项**未提交（未提交、未推送、未回滚任何既有改动，待你决定）。

---

# 第 2 部分 · P2 批次 4 追加反馈（2026-12-25 晚，“继续”）

## 一句话结论

P2（PM 条目 6+7）按用户决策全部落地，独立验收 **PASS**（全量 pytest **1051 passed**、前端 90/91 + 101/101、真实产物 checker PASS）：① 银行数据 **工作日 16:15 自动刷新**（默认开、可关、启动补跑、幂等，下次 2026-12-28 16:15）；② **关注/自选 + 提示徽标**（真实命中 14 家 PB 近 5 年低分位；样本不足/stale 不出价格提示）；③ **美股实验池**复测仍不可用（`US=[]`、开关默认关）；④ **银行 11 表 Excel 深度报告入口**（确认弹窗 → 后台任务 → 轮询 → 产物下载；招商银行真实试跑 10 分 15 秒成功：11 表、745 公式、3 图表、`check_bank_report.py` rc=0 PASS）。首轮验收发现的低危缺陷 F1（`confirm` 宽松布尔 `"yes"` 可触发建任务）已修复（`StrictBool`）并独立复验 PASS。**另有两笔验证脚本误触取消的任务/空壳目录待你决定是否清理**（无数据损坏）。

## 做了什么（P2）

1. **P2-A 调度/关注/美股（后端）**
   - 配置：`bank_refresh_enabled=True`（可关）、`bank_alert_pb_pct=0.20`、`bank_us_enabled=False`；`/api/settings.schedules.banks`（仅 enabled 可编辑，16:15 固定只读）。
   - `services/bank/scheduler.py`：交易日 16:15（APScheduler + 交易日守卫）、决策 `disabled→non_trading_day→before_time→running→already_done→scheduled`、启动补跑、`already_done`=今日任一 succeeded（manual 也算）；`main.py` lifespan 启停。
   - 关注：`bank_watchlist` 表 + `PUT/DELETE /api/banks/watchlist/{market}/{code}`（幂等；未知 404/非法 422/US 422）；overview/detail 增 `watched/alerts/alert_notes`、`watchlist=1` 过滤、`watched_count/alerts_count/alert_pb_pct`。
   - 告警：`pb_low_percentile`（`pb_pct_5y ≤ 阈值 && !stale`）、`stale`、`missing_data`；样本不足→`alert_notes`。真实数据 `alerts_count=14`（CN 13 + HK 1）。
   - 状态：`/api/banks/refresh/status.schedule`、`/api/banks/schedule`、`/api/settings.schedules.banks`；重启后 `bank_refresh_runs` 仍 1（日志 `银行启动补跑跳过：already_done`）→ 幂等。测试 +31（`test_bank_scheduler.py` 23、`test_bank_watchlist.py` 8）→ 1031。
   - 美股复测（`bank-data-validation.md §6`）：行情源限流/超时、财务指标接口失败、无 DPS 源 → 不可用；保持 `US=[]`、默认关。
2. **P2-B 银行 11 表 Excel 深度入口（后端 + 真实试跑）**
   - 新 `backend/resources/prompts/bank_research.md`（占位符 + 11 表 + 自检 + 缺失「未获取」）；新 `services/bank/deep_report.py`（`create_bank_deep_job`：universe 校验→preflight（失败 503 不建任务/目录）→刷新中 409→`_claim_out_dir` 不覆盖→`jobs` `type=bank_research`→`ProcessJob`+semaphore→扫 xlsx→`check_bank_report.py`→succeeded/partial/failed→`_result.json`）。
   - `research_jobs.get_job` 对 bank 返回 `delivery=None` + `bank_result`；`mark_orphans` 标 failed；`POST /api/banks/{market}/{code}/deep-report`（`confirm` 必须严格 `true`）、`GET .../deep-reports`；`system_map` 更新；测试 +20 → 1051。
   - **真实试跑**（招商银行 600036，DeepSeek 供应商）：`6a36623a53da` 21:35:36→21:45:51（**614.5s ≈ 10m15s**）**succeeded**；产物 `vault/research/银行估值/600036-2026-12-25/`：`招商银行-600036-银行估值深度-2026-12-25.xlsx`（76,876 B）、`summary.md`（1,669 B）、`_result.json`；11 表按规范顺序；`check_bank_report.py` **rc=0 / PASS / full / 745 公式 / 3 图表 / 0 错误**；快照不含项标「未获取」；`reports` 仍 37（不污染研报库）。
3. **P2-C 前端**
   - 关注星标（行/移动卡/详情；乐观更新+回滚）、「只看关注（N）」、告警徽标（`PB 低位 · 近5年分位 12.1%`，accent 非红色）、头部「提示 N」、调度状态「自动刷新：工作日 16:15 · 下次 12-28 16:15」。
   - 详情页 **DeepReportPanel**：按钮 → 页内确认弹窗（含 11 表/输出目录不覆盖/约 10 分钟/预检说明，取消不发请求）→ 确认 POST → 202 轮询（5s）→ 终态展示 `bank_result`（sheet 数/checker/PASS/745/3）与产物链接（xlsx/summary/查看任务）；历史列表（含成功 + canceled）；400/409/503 可读错误。
   - 设置页「银行估值」任务卡（enabled 可改、16:15 只读、下次运行、保存 `PUT /settings {schedules:{banks:{enabled}}}`）；`JobDetail` 对 `bank_research` 最小兼容（银行核验块/产物链接/无「继续研究」）；Buffett 任务不变。
   - 构建：**`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`**；Playwright 101/101 + 回归 90/90；375 亮/暗、旧页面回归无问题；watchlist 最终清空；设置开关测试后还原 true。

## 验证结果

- **测试经理：PASS**（P2 首轮 + F1 复验；`03-test-report.md` 第 3–4 部分）。
  - 全量 pytest **1051 passed**；前端 build hash 一致（`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`）；health 200；git 298；旧 4 目录 4/4。
  - P2-A：调度决策/慢启动幂等/告警 14/关注 CRUD/US 关闭 均 PASS；P2-B：代码/负向请求/真实产物独立 checker PASS/不污染研报库 PASS；P2-C：UI 90/91（唯一“失败”为 mock 4xx 网络 console，预期）、真实历史/下载/确认弹窗/设置卡/任务页/375/回归 PASS。
  - F1 复验 PASS：`"yes"/1/"on"/"true"` → 422，`{}`/false → 400，探测前后 `jobs=10`/目录 3 个不变。
- **失败项**：首轮 F1（低危 API 校验，已修并复验 PASS）；无阻塞失败。
- **事故（如实披露）**：
  1. P2-C 执行层验证脚本 bug 误发 1 笔真实深度报告 POST → job `6b14f0152947` 于 16 秒内取消（无 xlsx；`600036-2026-12-25-2/_result.json` 空壳；`backend/data/jobs/6b14f0152947/`）。
  2. 测试经理边界探针 `{"confirm":"yes"}` 触发宽松布尔 → job `fd1076af1bcd` 于 4 秒内取消（无 xlsx；`600036-2026-12-25-3/_result.json` 空壳；`backend/data/jobs/fd1076af1bcd/`）。
  - 两次均无数据损坏/无半成品覆盖成功产物；`jobs` 最终 10（含 2 canceled）；**未删除任何文件**，待你决定是否清理。

## 指标/变化

- 测试：1000 → 1031（P2-A +31）→ **1051 passed**（P2-B +20；F1 修复只加断言不加数）。
- 前端产物：`index--WOOAF7w.js` → **`index-BIg5nTaS.js` / `index-Q8d0E2ES.css`**。
- 银行数据：`alerts_count=14`（CN 13 + HK 1，阈值 0.20，stale 0）；`bank_watchlist` 0；`bank_refresh_runs` 1；下次自动刷新 `2026-12-28T16:15:00+08:00`。
- 深度试跑：614.5s / 11 表 / 745 公式 / 3 图表 / checker PASS / xlsx 76,876 B / summary 1,669 B。
- 状态：uvicorn PID **21648 / 23760**（22:10:01，F1 修复后重启）；git **298 项**未提交。

## 遗留与下一轮建议

- **待你决定清理**：两笔 canceled 任务（`6b14f0152947`、`fd1076af1bcd`）与其空壳目录 `vault/research/银行估值/600036-2026-12-25-2/`、`-3/` 与 `backend/data/jobs/{6b14f0152947,fd1076af1bcd}/`（均无 xlsx；保留不影响功能，仅列表多两条「已取消」）。
- 观察/小改进：① `already_done` 仅认 succeeded → 16:15 刷新若 degraded 当日不自动重试（可评估加一次 retry）；② `next_run` 不扣节假日（当日由交易日守卫跳过）；③ 深度报告历史列表仅最近 2 条取详情（防 N+1）；④ 银行深度任务不支持续跑；⑤ 美股待行情/财务/DPS 数据源恢复再评估；⑥ 产物内容（中枢 55.12 元等）为模型生成，仅结构/事实字段核验；⑦ 旧 4 目录仍冻结保留（约 590MB）待签字；⑧ `venv` site-packages 指向 workbuddy Python 3.13.12（环境观察）。
- P2 之后 backlog：服务器 24/7 常驻、微信/QQ 通知、Tauri 安装包、桌面窗口实际使用等。

## 风险与回退

- 无 FAIL。回退：银行调度可在设置页/配置关闭（`bank_refresh_enabled=false`）；深度入口为独立路由/按钮（可隐藏）；银行新表均为新增；F1 修复为 `StrictBool` 单行（回退会重新引入宽松布尔，不建议）；两笔 canceled 任务/空壳目录可按你指示清理。
- 未提交 git：**298 项**未提交（未提交、未推送、未回滚任何既有改动）。
