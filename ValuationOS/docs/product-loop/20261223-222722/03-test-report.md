# 03 · 独立测试验收报告（2026-12-24 02:00 完成）

角色：独立测试经理。全程只读代码 + 只读 SQL（`mode=ro`）+ 运行既有测试/构建/GET 接口 + Playwright(headless msedge) 页面验证。未修改任何项目文件，未调用任何 LLM/生成/回填/构建任务，未重启服务。

## 总结论

**PASS** — 8 个条目 + 用户 Q1–Q8 决策逐条独立复验全部通过；执行记录（02-execution.md）中的关键数字、哈希、行数、台账在真实库与真实页面上均**可复现且完全一致**，未发现数据造假、越权修改或与记录不符之处。发现若干不影响验收的观察项（见「风险与遗漏」）。

---

## 验收标准逐条

### 条目 1 同日硬规则（P0）→ PASS

**Command run:**
```
backend\.venv\Scripts\python.exe -m pytest -q        （后台，53.74s）
curl http://127.0.0.1:8770/api/news/summary/status
GET /api/news/summary/2026-12-23 ; 只读 SQL 全表 172 行核对
POST /api/news/summary/run?date=2026-12-01  （历史日无 force，预期 400）
POST /api/news/summary/run?date=bad-date&force=1
```
**Output observed:**
- 全量 pytest：`854 passed, 2 warnings in 53.74s`。
- `status`：`require_same_day: true, running: false, last.date: 2026-12-23, last.status: ok`；`today` 含 `missing_sources`。
- `GET /api/news/summary/2026-12-23`：`status=ok, mode=llm, trigger=manual, generated_at=2026-12-23T23:11:07+08:00`，`meta.data_dates={aihot:2026-12-23, trendradar:2026-12-23}`，`meta.prompt_version=news_daily_brief/v3`，`readiness=ready`；正文含 `Kimi K3.2`、`Cursor`、`为什么重要`，不含 `值得关注/值得期待/http`。正文条目与 12-23 库内 AI Hot 公司分区条目一一对应（Kimi K3.2 Flash、GPT-6.2 Cyber、Muse Glimmer 1.5、Claude Opus 5.6、Cursor 零点击 RCE、芯片出口管制法案）。
- 只读 SQL 全表：`news_summaries` 172 行，`data_dates` 双源与 `date` 不一致 **0 行**。
- `POST run?date=2026-12-01` → `400 {"detail":"手动生成历史日期需显式 force=1…"}`；`date=bad-date&force=1` → `400 date 需为 YYYY-MM-DD`。之后 `running:false`，`news_summary_runs` 无新增、`news_summaries.max(updated_at)=2026-12-24T00:45` 未变（确认未产生副作用）。
- 代码审查：`news_brief.py`（`require_same_day_enabled`、`trendradar_snapshot_is_same_day` 08:00 规则、`manual_force_required`）、`news_scheduler.py`（`TODAY_DATA_READY_TIME=08:00`、`_auto_inputs_gate` 硬规则要求 `readiness==ready`、`catch_up_decision` 08:00 后今日未就绪→`today_data_not_ready`、`summary_watchdog_decision` 09:00 前 waiting_inputs / 21:00 后 missed 带 `missing_sources`+`data_dates` / degraded+ready 升级一次且 `_degraded_upgrade_attempted` 凭台账防抖）、`routers/news.py:246-276`（400/202+notice）均与决策一致。
- 单测：`test_news_schedule.py` 含 `test_catch_up_decision_pre_syncs_after_0800_when_today_not_ready`、`test_watchdog_0730_marks_waiting_without_writing_summary`、`test_watchdog_upgrades_degraded_once_when_ready`、`test_watchdog_missed_carries_missing_source_and_latest_date`；`test_news_brief.py` 含 `test_startup_catch_up_1109_syncs_then_generates_ok_same_day`、`test_watchdog_0730_hard_rule_waits_without_writing_summary`、`test_watchdog_1510_upgrades_degraded_once_to_ok`、`test_trendradar_snapshot_freshness_rule`、`test_manual_historical_force_cross_day_degraded_with_notice`；`test_news_api.py:671` 覆盖 400/202+notice/status。定向重跑 5 个 news 测试模块：`136 passed in 12.17s`。
- 真实页面（12-24 今日无数据）：`/intel` 总结卡显示“双源同日数据未就绪：缺 AI Hot（最新数据日 2026-12-23）、TrendRadar（最新 2026-12-23）…等待当日数据就绪后自动生成（双源同日硬规则）”，未写今日稿（截图 `vos-verify-intel-date-step.png`）。

**Result: PASS**

### 条目 2 日期步进全量（P0）→ PASS

**Command run:** Playwright 打开 `/intel`（1280、375），读取 `#intel-dates` 副标题、chips、月份按钮，连点 20 次「前一天」，点 7 月/10 月/12 月网格与具体日期。
**Output observed:**
- 副标题：`全量 2026-04-22 → 2026-12-23 · 共 246 天 · 有数据 246 天 · 世界新闻缺日 10-15、12-03（如实标注，不补假数据）`。
- 快捷 chips **30 个**（`2026-12-23` → `2026-11-24`）；源码 `recentDays = dayItems.slice(0, 30)`（`Intel.tsx:504`）。
- 连点「前一天」20 次走到 `2026-12-03`（URL `?fdate=2026-12-03`），按钮未禁用；上下一天基于全量 `dayItems`（`effectiveIdx±1`）。
- 「按月浏览（全量日期）」在日期步进面板内常显（无需展开折叠区），9 个月份按钮 4 月–12 月；7 月网格 31 天（`complete/partial`）；`10-15` → `partial`，文本“10-15 | 四 | 12 条 · 缺世界新闻 / 仅 AI 热点 | AI-HOT 12”；`12-03` → “partial · 缺世界新闻 · 回补”；点 `2026-07-03` 生效（`?fdate=2026-07-03`）。（无 `missing` 状态日，因 AI Hot 已覆盖 04-22→12-23 每一天，属数据事实。）
- 375px：`scrollWidth=375=innerWidth`，无横向溢出节点，截图正常。

**Result: PASS**

### 条目 3 回补（P1）→ PASS

**Command run:** `GET /api/news/coverage`、`/api/news/days?from=2026-04-22&to=2026-07-02`、`/api/news/feed?date=2026-05-01&source=aihot`；只读 SQL 统计；与 `%TEMP%\valos_backfill_baseline.json`（390 行）逐行比对。
**Output observed:**
- coverage：aihot `first_date=2026-04-22, present_days=246, span_days=246, missing=0, coverage=1.0, item_count=3212`；trendradar `first_date=2026-07-03, present_days=172, span_days=174, missing=["2026-10-15","2026-12-03"], coverage=0.9885, item_count=12474`；daily_picks 归档 50 天。
- SQL：`news_digests` 468（aihot 246 / trendradar 172 / daily_picks 50）；aihot 04-22→07-02 共 72 行全部 `upstream_status=api_backfill, is_adapter=1`；TR 12-12/14/16/18/19/22 六天 `rawdb_backfill, is_adapter=0`（全表 `rawdb_backfill` 共 11 = 旧 5 + 新 6）；`news_items` 15,931（aihot 3,212 / trendradar 12,474 / daily_picks 245）。
- 基线 390 行对比：`missing=0, changed=0`（旧 digest 的 body_hash/item_count 未被改动）。
- `news_sync_runs` 16 行：aihot backfill `succeeded` inserted=72；trendradar 区间 backfill `degraded`（inserted=5, official_present=5, failed=1 12-12 RemoteDisconnected）；trendradar 12-12 单日 `succeeded` inserted=1（中间失败如实留档）。
- `/api/news/days?from=04-22&to=07-02`：72 天全部 `status=partial, gaps=["trendradar"]`。
- `/api/news/feed?date=2026-05-01&source=aihot`：total 27，样本 `AntLingAGI开源Ling-2.6-1T模型…`。
- 文件：`backend/data/news/adapter/aihot` 125 个、`vault/trendradar` 165 个、`summary` 172 个。

**Result: PASS**

### 条目 4 prompt v3（P1）→ PASS

**Command run:** 读 `news_brief.py` 常量/校验/渲染与 prompt 文件；只读 SQL 解析全部 172 天正文 1,819 条逐条统计；`GET /api/news/summary/2026-12-14`、`/api/news/summary/history?limit=400`。
**Output observed:**
- 源码：`PROMPT_VERSION="news_daily_brief/v3"`、`SECTION_MIN_ITEMS={ai:3,world:3}`、`SECTION_MAX_ITEMS={ai:8,world:6}`、`MAX_TOTAL_ITEMS=12`、`MAX_BRIEF_HANZI=2400`；`_render_item_line` 标签「为什么重要」；`build_fallback_markdown` 同步 v3 结构；`_parse_llm_output` 在 `0<候选<3` 时下限放宽到 1、否则严格 3/8/6/12/2400；`test_prompt_v3_schema_and_scope_requirements`、`test_v3_dynamic_counts_and_insufficient_input_relaxation`、向后兼容 v2 样例测试均通过；`news_daily_brief.v2.md` 存在（测试断言含“4–6”“1500”）。prompt 文件含动态条数、2 句 what 40–80 字、why 25–60 字、禁套话清单、禁交易词/外链/外部事实。
- 全量正文：格式行 1,819/1,819 全部匹配 `**标题**｜发生了什么：…｜为什么重要：…（来源：…）`（0 行不匹配）；what 均长 **53.2 汉字**，86.2% 在 40–80，**99.1% 为 2 句**；why 均长 44.9，97.6% 在 25–60，1–2 句 100%。
- 条数：AI 分布 {1:26, 2:9, 3:11, 4:9, 5:7, 6:54, 7:52, 8:4}，世界 {4:5, 5:71, 6:96}；AI>8、世界>6、合计>12 均为 0；**所有 AI<3 的 35 天均满足候选数<3（或 10 天为 0 候选的“输入未覆盖”降级日）**，与校验放宽规则一一对应（`meta.sources.aihot.item_count` 交叉核对）。
- 总汉字 max **1,935**（≤2400，min 917）；172 天全部含「为什么重要」；URL 0 天；`值得关注/值得期待/引发热议/备受瞩目/具有重要意义/赋能/里程碑` 命中 0 次（扩展词“有望”8 处，多在转述新闻口径，非提示词禁用词）。
- API：`/api/news/summary/2026-12-14` 200（v3, ok, trigger=backfill）；`history?limit=400` → `len=172, total=172`（首 12-23 末 07-03）；`limit=501` → 422；`2026-10-15`（缺口日）→ 404。

**Result: PASS**

### 条目 5 历史总结批补（P1）→ PASS

**Command run:** 只读 SQL `news_summaries` / `news_summary_runs`；`scripts/news_summary_backfill.py` 静态审查 + `test_news_summary_backfill.py`（10 用例，pytest 已跑）；Playwright `/intel` 历史总结区。
**Output observed:**
- `news_summaries` **172 行**：`ok 162 / degraded 10`，`mode=llm 172`（无 fallback），`meta.prompt_version=v3 172`，`data_dates` 全对齐（0 例外）；日期 07-03→12-23，候选 174 天中仅缺 `2026-10-15, 2026-12-03`；`meta.trigger`：backfill 171 + manual 1。
- 12-11 / 12-13：均为 `status=ok, mode=llm, prompt_version=v3`，`data_dates` 双源当日（旧 v1/fallback 已升级）。
- 10 个 degraded 日：`08-10, 08-17, 09-07, 09-12, 10-05, 10-25, 10-26, 11-16, 11-29, 11-30`；核对 AI Hot 当日：4 天 0 条，6 天有 1–6 条但全在「技巧与观点/论文研究」分区且 `company_matches` 为 0 → 公司候选 0，`meta.sources.aihot.item_count=0`，AI 板块写“输入未覆盖｜…AI Hot 当日无公司相关条目”，`readiness=partial, missing_sources=["aihot"]`，与 Q3 规则一致。
- `news_summary_runs` **204 行**：ok/backfill 165、degraded/backfill 10、failed/backfill 26（重试/中断残留，已披露）、ok/manual 2、degraded/catch_up 1；**running 0 行**；最新写入 `2026-12-24T00:44:30`。
- 脚本 `--dry-run` 按文档“同样做模型预检”，依指示**未实际运行**；静态审查确认 dry-run 分支只读、不写库/正文/台账，`test_dry_run_plan_lists_upgrades_gaps_and_missing` 等 10 个用例覆盖计划（候选/缺口/升级/幂等/预检失败 exit/不写 fallback/断点中止）并全部通过。
- 前端：`NewsSummaryCard.tsx:112-113` `history?limit=400`；页面实测“历史总结（按日，只读）· 已生成 **172** 天”，`[data-news-summary-history]` 172 个（首 12-23 末 07-03，含“LLM·缺源”标记），点击 12-14 加载该日 v3 总结；未生成日文案已更新为“该日尚未生成总结：历史日期由批量补生成工具按‘双源同日’…补齐”（无旧“不补写 12-14–12-22”文案）。

**Result: PASS**

### 条目 6 时间线（P1，后端+前端）→ PASS

**Command run:** 只读 SQL `news_timeline_*`；GET `/api/news/timeline/entities`、`/events`（多组过滤/边界）；Playwright `/intel/timeline`（1280/375、亮/暗、切换/加载更多/跳转/空态）。
**Output observed:**
- DB：`news_timeline_events` **1,121**；17 实体计数与 02 记录逐项一致（openai 254、anthropic 209、google 129、nvidia 108、microsoft 63、qwen 52、meta 50、xai 38、apple 37、deepseek 36、doubao 29、kimi 29、hunyuan 26、ascend 20、amazon 18、minimax 16、amd 7，合计 1,121）；类型 product 283/model 208/research 157/regulation 126/partnership 113/security 80/earnings 58/funding 56/people 40；importance 4:493/3:469/5:159；source aihot 970/trendradar 151；范围 04-22→12-23；07-03 前 268 条且证据全为 aihot（298 个证据 id，非 aihot/缺失 0）；`evidence_item_ids` 共 1,442 个，**缺失 0**；`entity+date+title` 重复 0；**事件日期=最早证据日期 1,121/1,121**（证据晚于事件日 82 个为多证据补充，证据早于事件日 0）；`prompt_version=news_timeline_event/v1` 全部；`news_timeline_windows` 90 条全 ok；`news_timeline_entities` 17 个启用，与 Q6 名单一致。
- 抽检 10 条随机事件与证据条目对照：标题/摘要均为证据条目的如实归纳（如 OpenAI 矩阵乘法指数 9/4、英伟达与 Meta 扩大 Muse 合作投资 30 亿美元、Anthropic Claude Cowork 内置浏览器等），无编造/无体育娱乐噪声（5 个关键词命中均为“DeepMind 投资 A24 电影公司”“Qwen-Audio 夺冠”等正当科技新闻误匹配），交易词 0，URL 全为合法 https 且无外链空值，空摘要 0；04-22→07-02 样例均为 AI Hot 单源。
- API：`/entities` 17 实体 + 9 类 `event_types` + `min_display_importance=3`，含 `event_count/latest_date`；`/events?entity=Anthropic&min_importance=3` → total 209、`date DESC`、字段齐全（含 `event_type_label/display_name/source_date/evidence_item_ids/url`）；`min_importance=4` → 116；`min_importance=0` 同 209（全部事件均 ≥3）；`limit=5&offset=5` 分页正确；`type=product` 54、`type=product,model` 65 且类型过滤正确；`from/to` 7 月窗口 24 条且范围正确；未知实体 `NoSuchEntity` → 200 空 + `unknown_entity:true`；`英伟达`/`ANTHROPIC` 别名与大小写均可解析；非法值（min_importance 6/-1、limit 0/201、offset -1、type=bogus、from>to、bad 日期、include_disabled=2）均 422。
- UI（Playwright 实测）：页签 aria-current 正确（timeline 页为“重大事件时间线”）；默认主体 **OpenAI（254）**、默认重要度 `important`（`data-timeline-importance-option="important"` aria-pressed=true），切“全部事件”写 `min_importance=0`；渲染 100 条（59 个日期分组、日期倒序）、首卡含重要度徽章/类型标签/来源徽标/日期/标题/摘要/「查看当日日报」「原文」；切 Anthropic → 209（首条“Anthropic完成14天AI自我改进等待期试点”）、英伟达 → 108；全部主体 → 1,121，加载更多 → 200 条；点「查看当日日报」→ `/intel?source=aihot&date=2026-12-23` 且右侧日报抽屉打开（`AI HOT 日报 · 2026-12-23 · 12 条`，含 Kimi K3.2 条目）；页签切回情报台正常；侧栏「情报台」高亮（`aria-current=page`）；375px 两页 `scrollWidth=375` 无溢出；暗色（`?theme=dark`）data-theme=dark 且截图可读；**全程 0 console error / 0 pageerror / 0 HTTP≥400**。空态/错误态：代码审查确认 `EmptyState`（未知主体/未生成/无重要度事件）与 `CardNotice` 重试分支存在。
- 路由回归：`/intel`、`/intel/timeline`、`/api/news/summary/latest`（200，12-23 ok）、`/api/news/coverage`、`/api/news/feed`、`/api/news/digest/aihot/2026-04-22`（200，17 条）均无遮蔽；`digest/aihot/2026-04-21` 404 符合边界。

**Result: PASS**

### 条目 7 搜索改名前置（P2）→ PASS

**Command run:** Playwright `/intel`：读标题/说明、页头搜索 Anthropic 回车、深链 `?q=英伟达&src=trendradar&fdate=2026-12-01`、清除筛选；对照 `GET /api/news/feed?q=Anthropic`。
**Output observed:**
- 折叠区标题「资讯检索（全量）」（`Intel.tsx:1114`），说明文案：`覆盖 AI Hot + TrendRadar 全部核心条目（当前 15,686 条，随每日同步增长）；检索标题 / 摘要 / 来源名，不含日报正文；不含已冻结的每日精选归档…；「只看公司线索」= 命中你的研报与公司缓存名单（非语义实体识别）`；页头常驻搜索框（`data-intel-search`）+ 基础提示行。
- 输入 Anthropic 回车 → URL `/intel?q=Anthropic`，`#news-feed` 展开并定位，显示“已显示 20 / 共 **571** 条”，来源计数 `全部 571 / AI-HOT 435 / 世界新闻 136`，与 `GET /api/news/feed?q=Anthropic`（total 571，counts 435/136）**一致**；“加载更多（剩余 551 条）”存在。（PM 原文 428 为回补前基线，02 记录已说明回补后为 571。）
- 深链 `?q=英伟达&src=trendradar&fdate=2026-12-01` → 14/14（与 API `source=trendradar&date=2026-12-01` 的 14 条一致），来源筛选 chip 选中、日期 chip 显示；“清除筛选” → `/intel` → 15,686 条。
- 钩子保留：`data-intel-feed`、`data-news-search`、`data-news-filter-source`、`data-news-company-only`、`data-intel-search`；375px 无溢出；`/api/news/feed?q=Anthropic` 分页 offset=570/571 边界正确。

**Result: PASS**

### 条目 8 DB 决策落档（P2）→ PASS

**Command run:** `backend/.venv/Scripts/python.exe scripts/db_size_report.py`（只读运行）；读 README 第 219–235 行；pytest 回归。
**Output observed:**
- 脚本实测输出：主文件 **24.63 MiB (25,825,280 字节)**、WAL 3.98 MiB、`wal/page_size=4096/page_count=6346/freelist=0/FTS5 可用`、表 35 张（不含 sqlite_sequence，独立核对含 sqlite_sequence 共 36）、行数 news_items 15,931 / news_digests 468 / news_summaries 172 / news_timeline_events 1,121 / news_timeline_windows 90 / 台账 204；LIKE 中位数 6.0/6.6/6.7 ms；FTS5 阈值“>50,000 行或 p95>100ms，未触发”；7 份备份合计 129.43 MiB；脚本自述 `mode=ro + query_only=ON` 只读。**输出与当前 DB 完全一致**。
- README 含「数据增长与保持 SQLite 决策（2026-12-23）」：保持 SQLite+WAL 结论、不迁移 DuckDB/Postgres、FTS5 阈值、备份建议、只读工具说明、`CREATE TABLE IF NOT EXISTS` 幂等说明。
- 运行时读写路径无回归：全量 pytest 854 passed；`db.py` 新表幂等（重复启动不报错，接口正常）。

**Result: PASS**

### 条目 9 回归与当前状态 → PASS

**Command run:** 全量 pytest；`npm.cmd run build`（PATH 加 node v24.23.0）；Playwright 访问 `/`、`/research`、`/reports`、`/tracking`、`/leek`、`/dividend`、`/settings`；`/api/health`；进程检查。
**Output observed:**
- pytest：`854 passed, 2 warnings in 53.74s`（与 02 记录一致；collect-only 854；较 805 基线 +49 = 批次1 +12、批次3 +11、4A +26）。
- build：`tsc --noEmit && vite build` 成功，产物 `dist/assets/index-Btja4aN6.css (99.82 kB)`、`dist/assets/index-BfMnNIvD.js (1,015.85 kB)` — **与执行记录哈希完全一致**。
- 回归页面（1280）：`/` 研究工作台、`/research` 新建个股研究、`/reports` 研报库、`/tracking` 跟踪复盘、`/leek` 韭菜指数、`/dividend` 红利专区、`/settings` 设置 — 全部 **console error 0、pageerror 0、HTTP≥400 0、overflow 0**，主体文本非空。
- `/api/health` → `{"status":"ok","version":"0.7.0"}`；uvicorn 仍为 PID 35584 / 6208；git 未提交改动仍为 276 项（与 02 记录一致）。

**Result: PASS**

---

## 失败项

无（0 FAIL）。PM 验收标准 1–8 与用户 Q1–Q8 决策全部满足。

## 风险与遗漏（均为观察项，不影响通过）

1. **README 实测数字为时点值**：段落明示“2026-12-23 23:30 只读测量…`news_summaries` 等行数会继续增长”且写了 `news_timeline_events` 0 条（待构建）；而时间线全量构建（00:46→01:53）后当前 DB 为 **24.63 MiB / 1,121 事件 / 90 窗口**。`db_size_report.py` 实时输出已与现状一致；README 数字未回填，建议后续修订时更新（不是造假，文内已声明）。
2. **“有望” 8 处 / “建仓·仓位” 4 处**：均非 prompt 禁用词表成员，且 4 处交易相关词全部是第三方新闻事实描述（“Burry 加码做空…未覆盖具体仓位规模和建仓时间”/“伯克希尔新建仓软件股”），不是总结自身给出的投资建议；`买入/卖出/加仓/减仓/目标价/抄底/强烈推荐/仓位建议` 命中 0。
3. **时间线未知实体的 UI 空态不可达**：`?entity=<未知>` 时前端按设计回退到首个有事件主体（OpenAI）而非展示“未知主体”空态；后端的未知实体契约（200 + `unknown_entity:true`）已通过 API 验证，`IntelTimeline.tsx` 中“未知主体/尚未生成/无重要度事件”三分支代码存在但线上由 `?entity=` 无法触发（需无事件数据才可见）。
4. **无总结日触发浏览器 404 console 记录**：选择 12-03 时前端请求 `/api/news/summary/2026-12-03` 得 404（页面正确显示“该日尚未生成总结”），属该卡片既有 404→未生成设计；仅在切到缺口日时出现 1 条 resource 404。
5. **台账中间失败残留**：`news_summary_runs` 26 条 failed（重试/中断残留）与 `news_sync_runs` 1 条 degraded（12-12 TR 瞬时失败后单日重试成功）均如实留档，无 running、最终数据完整。
6. **时间线多证据晚于事件日**：82 个证据条目日期晚于事件日（事件日期取最早证据日 100% 满足）；属“同日/后续补充证据”的合理范围，事件日期不早于任何证据。
7. **`model` 字段为空**（总结与时间线事件）：本机 CLI 模式不记录模型名，执行记录已如实披露，不影响验收项。

## 测试过程对服务/前端构建的影响

- **未重启后端**；uvicorn 始终为 PID 35584 / 6208，`/api/health` 测试前后均 200 v0.7.0。
- **未写库/未触发 LLM**：所有 SQL 用 `sqlite3 file:...?mode=ro`；数据库写入时间戳（summaries 最大 00:45、summary_runs 00:44:30、sync_runs 22:58、timeline_windows）在我方操作（01:54 起）后无变化；唯一 POST 是两个必然被拒的请求（历史日无 force→400、非法日期→400），返回发生在 `start_background_generate` 之前，事后确认 `running=false`、台账无新增。
- 运行了 `npm.cmd run build`，产物哈希与执行记录一致（`index-BfMnNIvD.js` / `index-Btja4aN6.css`），`git status` 仍 276 项，`frontend/dist` 未产生 git 变更。
- `scripts/db_size_report.py` 以只读方式运行，未改任何文件。
- 临时脚本位于 `%TEMP%\vosverify\`，截图位于 `%TEMP%\vos-verify-*.png`（均不在仓库内）。

## 截图路径清单

- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-date-step.png`（/intel 1280：日期步进+历史总结 172 天+今日 waiting 硬规则文案）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-month-grid.png`（按月网格）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-search.png`（页头搜索 Anthropic，571 条）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-reader.png`（`/intel?source=aihot&date=2026-12-23` 站内阅读打开）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-375.png`（/intel 375px）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-intel-dark.png`（/intel 暗色）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-timeline-1280.png`（/intel/timeline 默认 OpenAI 254）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-timeline-all.png`（全部主体 1,121 条）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-timeline-to-reader.png`（点“查看当日日报”跳转并打开日报）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-timeline-empty.png`（`?entity=zzz` 实际回退到 OpenAI，见观察项 3）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-timeline-375.png`、`vos-verify-timeline-dark.png`（375px / 暗色）
- `C:\Users\Administrator\AppData\Local\Temp\vos-verify-reg-home.png`、`vos-verify-reg-reports.png`、`vos-verify-reg-settings.png`（回归页）

VERDICT: PASS
