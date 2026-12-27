# 02 · 执行记录：情报台数据补齐、日期对齐、总结 v3、历史总结、重大事件时间线（2026-12-23/24）

## 0. 用户决策（2026-12-23 22:4x 拍板）

- Q1 日期对齐：**双源同日硬规则**（AI Hot 与 TrendRadar 数据日期都必须等于总结日；缺任一源不自动生成；手动历史日期须显式 `force` 并提示；21:00 后仍缺记 missed）。
- Q2 批准写库回补：AI Hot 2026-04-22→07-02（+72 天，官方 API 无 token）+ TrendRadar rawdb 12-12→12-22（+6 天）；TrendRadar 起点只能 07-03；10-15、12-03 保持缺口；先备份、先 dry-run 后 apply。
- Q3/Q4 prompt v3：AI 公司动态 3–8 条、世界与宏观 3–6 条、合计 ≤12 条、按重要性降序；全文 ≤2400 汉字；每条 `**标题**｜发生了什么：<2 句 40–80 字>｜为什么重要：<1–2 句 25–60 字>（来源：…）`；禁套话；标题样式不动。
- Q5 历史每日总结：07-03→12-23 双源同日约 172 天批量补生成（跳过 10-15、12-03），统一升级 12-11（v1）与 12-13（fallback）为 v3；12-23 升级 v3；04-22–07-02 不生成单源总结。
- Q6 时间线栏目：情报台内新增页签「重大事件时间线」（`/intel/timeline`）；默认约 17 个主体（可配置）；9 类事件枚举；importance 1–5、默认展示 ≥3（可切全部）；起点 04-22（04-22–07-02 仅 AI Hot 入时间线、标注来源，不伪造 TrendRadar）；日期用日报/快照日期。
- Q7 搜索板块：保留 + 改名「资讯检索（全量）」+ 页头常驻搜索框 + 说明文案；保留高级筛选与既有钩子。
- 执行范围：**全部批次串行做完**（批次 1→5）。

## 1. 批次 1（P0）：同日硬规则 + 日期步进全量可见（执行代理 ad107e59338e73136）

**后端（条目 1）**
- `backend/app/config.py`：新增 `news_summary_require_same_day: bool = True`（回退开关 + `NEWS_SUMMARY_REQUIRE_SAME_DAY` 环境变量）；未提升 CONFIG_VERSION。
- `backend/app/services/news_store.py`：`upsert_digest(..., fetched_at=None)` 可选参数（测试构造凌晨快照）。
- `backend/app/services/news_brief.py`：`require_same_day_enabled()`、`trendradar_snapshot_is_same_day()`（`newsnow_snapshot` 的 `fetched_at` ≥ 当日 08:00 才算当日；官方/rawdb 日报不受限）；`data_readiness`/`load_inputs` 应用该规则并补充 `missing_sources`；`generate()` 自动路径（auto/retry/catch_up）硬规则下要求 `readiness=="ready"`，否则写 `waiting_inputs` 状态与台账、不写总结；手动历史日期无 `force` 返回 `needs_force`；`force` 后按可用数据生成并写 `meta.manual/notice/require_same_day/missing_sources`；关闭开关恢复旧 partial 行为；`mark_waiting()`/`waiting_message()`/`mark_missed()`/`_status_waiting()` 更新。
- `backend/app/services/news_scheduler.py`：`TODAY_DATA_READY_TIME=08:00`；`_auto_inputs_gate`；`catch_up_decision` 在 08:00 后今日未就绪 → `run=True, reason="today_data_not_ready"`（先补采）；`summary_retry_decision`/`summary_watchdog_decision` partial/none → waiting_inputs；`llm+degraded` 在 readiness 变 ready 时允许升级一次（`upgrade_degraded`，按 `news_summary_runs` 防抖）；21:00 后 missed 带 `missing_sources/data_dates`；`catch_up(now=None)` 支持假时钟。
- `backend/app/routers/news.py`：`POST /api/news/summary/run` 手动历史日期无 `force=1` → 400 提示；有 force → 202 + `notice`；`GET /api/news/summary/status` 增 `require_same_day`。
- 测试：新增 12 个假时钟/规则用例、8 个旧用例按已批准规则更新期望 → 全量 **817 passed**（805 基线 +12）。

**前端（条目 2 + 文案）**
- `frontend/src/lib/news.ts`：`dayRangeSummary()`；`NewsSummaryMeta` 增 `notice/manual/require_same_day/missing_sources`。
- `frontend/src/pages/Intel.tsx`：快捷 chips 14→30 天；「日期步进」面板副标题动态显示全量范围/天数/缺日；「按月浏览（全量日期）」移入日期步进面板常显（原折叠区仅留同步与数据覆盖）；375px 适配。
- `frontend/src/components/news/NewsSummaryCard.tsx`：展示 `meta.notice`（手动历史/跨日提示）；空态文案补硬规则说明。
- 构建：`index-BPP61_A2.js` / `index-C8goKRSL.css`。

**真实数据补救（用户批准）**：备份 `valuationos.db.bak-20261223-224735*`；重启服务；`POST /api/news/summary/run?date=2026-12-23&force=1` → 202，约 12.3s 完成 → `status=ok, mode=llm, trigger=manual, meta.readiness=ready, meta.data_dates={aihot:2026-12-23, trendradar:2026-12-23}, gaps=[]`；正文含 12-23 条目。

## 2. 批次 2（P1）：历史数据回补（执行代理 aec9b7bd746568408）

- 备份：`backend/data/valuationos.db.bak-20261223-225106*`。
- AI Hot：`scripts/news_backfill.py --source aihot --from 2026-04-22 --to 2026-07-02 --dry-run`（would_apply=72）→ `--apply` **inserted=72**（22:52:23→22:53:26，run `94bbd4072d334c69a84e02bc1c333a34` succeeded；06-21 上游 0 条如实入库）。
- TrendRadar：`--source trendradar --from 2026-12-12 --to 2026-12-22 --dry-run`（would_apply=6、official_present=5）→ `--apply` inserted=5；**12-12 首次 RemoteDisconnected 失败**（3 次重试后）→ 台账记 degraded(failed=1)（run `47d68033363848cabdbba9668da57836`）；单日重试 `--from 2026-12-12 --to 2026-12-12 --apply` → **succeeded inserted=1**（run `ba8c487655544981b6a92c5e7f01a208`）。
- 结果：`/api/news/coverage` → AI Hot `first_date=2026-04-22, present_days=246, span_days=246, missing_count=0, coverage=1.0, item_count=3212`；TrendRadar `present_days=172, span_days=174, missing_days=[10-15,12-03], coverage=0.9885, item_count=12474`。
- 校验：新 aihot 72 行 `upstream_status=api_backfill, is_adapter=1`；12 月 6 天 `rawdb_backfill`；旧 390 digest 全量对比 `missing=0, changed=0`；`news_sync_runs`：aihot backfill succeeded；TR 区间 backfill degraded + 12-12 单日 backfill succeeded（台账如实保留中间失败）；`/api/news/days?from=04-22&to=07-02` 72 天 `partial（缺 trendradar）`；`/api/news/feed?date=2026-05-01&source=aihot` 有条目。
- 文件：`news/adapter/aihot` 53→125（+72）；`news/vault/trendradar` 159→165（+6）。
- 代码/文档：`news_aihot.py:5` 注释（最早可回溯 04-22）；README 覆盖数据更新。pytest 仍 **817 passed**。未重启服务（API 即时读库）。

## 3. 批次 3（P1）：prompt v3 + 历史每日总结批生成（执行代理 acd71584a11977ece + 主代理运行 172 天）

**代码**
- `backend/resources/prompts/news_daily_brief.md` 改写为 v3；`news_daily_brief.v2.md` 保留旧版副本。
- `backend/app/services/news_brief.py`：`PROMPT_VERSION=news_daily_brief/v3`；`SECTION_MIN_ITEMS={ai:3,world:3}`、`SECTION_MAX_ITEMS={ai:8,world:6}`、`MAX_TOTAL_ITEMS=12`、`MAX_BRIEF_HANZI=2400`；输入不足时下限放宽（0<候选<3 允许 1 条起）；`_render_item_line` 标签「为什么重要」；fallback 同步；`generate(..., trigger="backfill", allow_fallback=None)`（backfill 缺省不写降级稿、跨日 skipped；`meta.trigger`）；`history_payload` 增 `total`。
- `backend/app/routers/news.py`：`GET /news/summary/history` limit 上限 100→500（默认 30）。
- `scripts/news_summary_backfill.py`（新）：`--from/--to/--dry-run/--apply/--allow-fallback/--retries/--delay/--max-consecutive-failures`；预检失败退出码 3 不写；双源同日判定；v3+llm+ok/degraded 跳过（幂等）；旧稿升级；默认不写 fallback；可断点续跑。
- 测试：`test_news_brief.py`/`test_news_api.py` 更新 + 新增 `test_news_summary_backfill.py`（10 用例）→ **828 passed**。
- 前端：`NewsSummaryCard.tsx` 历史 `limit=400`、显示“已生成 N 天”、更新“不补写 12-14–12-22”旧文案（改为“该日尚未生成 / 由批量补生成按双源同日补齐”）；`lib/news.ts` `total?`；构建 `index-D1owg5vd.js` / `index-BtcuwmfI.css`。

**小样本真实生成**（3 个日期，共 6 次真实调用；首轮后收紧 prompt 的 what 两句要求并对同 3 天各重生成 1 次）：
- 2026-12-23：6/6 条，1573 汉字，24.6s，v3 ok（最终由 manual force 触发，trigger=manual）。
- 2026-12-14（低候选）：AI 2 条（规则放行）/世界 6 条，1071 汉字，13.1s，v3 ok。
- 2026-08-15：AI 7 / 世界 5 条，1505 汉字，31.4s，v3 ok。
- 三天 `data_dates` 双源=当日；无 URL/交易词/套话；what 句数收紧后均 2.0。
- 备份：`valuationos.db.bak-batch3-20261223-2308`。

**全量批生成（主代理运行）**
- `backend\.venv\Scripts\python.exe scripts/news_summary_backfill.py --apply`（默认 07-03→12-23）。
- 首次运行 23:2x→00:30，被中断（工具调用被打断时后台进程被终止；已完成 07-03→12-01 共 150 天，残留 1 条 `running` 台账）；**断点续跑** 00:31→00:44 补齐 12-02→12-23；`2026-08-08` 两次因“模型输出包含交易指令词”校验失败，单日重试 `--from 2026-08-08 --to 2026-08-08 --apply` 成功（00:45）。
- 重启后端（00:45，`desktop.ps1 -Stop` → `-NoWindow`）：按既有设计清理遗留 `running` 台账（news_brief.py:424）；当前 uvicorn PID **35584 / 6208**，health ok。
- **最终结果**（只读 SQL）：`news_summaries` **172 行**（07-03→12-23 全部双源同日候选日，0 缺失；10-15、12-03 缺口无行）；status：**ok 162 / degraded 10**（10 天 AI Hot 当日公司候选为 0：08-10、08-17、09-07、09-12、10-05、10-25、10-26、11-16、11-29、11-30，AI 板块写“输入未覆盖”，属规则允许）；mode=llm 172；`meta.prompt_version=news_daily_brief/v3` 172；**`data_dates` 与 date 不一致 0**；trigger：backfill 171、manual 1（12-23）；12-11（原 v1 ok）→ v3 ok；12-13（原 v1 fallback）→ v3 ok。`news_summary_runs` 台账：backfill ok 165 / degraded 10 / failed 26（含重试与中断残留），manual ok 2，catch_up degraded 1；无 running。

## 4. 批次 4A（P1）：重大事件时间线后端（执行代理 acc18ef2e48e4af00）

- `backend/app/db.py`：新增 `news_timeline_entities`、`news_timeline_events`、`news_timeline_windows`（窗口台账）；`init_db()` 播种默认 17 实体（`INSERT OR IGNORE` 幂等）。表约束/索引：`UNIQUE(entity,date,title)`、importance CHECK 1–5、`(entity,date)`/`(date)`/`(event_type)` 索引、evidence_item_ids JSON 非空。
- `backend/app/services/news_timeline.py`（新，~1394 行）：实体词表/别名/线索（17 默认实体：openai、anthropic、google、meta、xai、microsoft、nvidia、amd、apple、amazon、deepseek、qwen、doubao、kimi、minimax、ascend、hunyuan）；候选查询（AI Hot 仅 模型/产品/行业/论文 分区；TrendRadar 标题/摘要/company_matches + 复用体育娱乐等排除；不含 daily_picks；覆盖 04-22 起 AI Hot-only）；LLM 批抽取 + **严格校验**（entity/date=最早证据日/event_type 枚举/importance 1–5/evidence 必须在本批候选且入库复查/禁 URL/禁交易词/长度/去重）；窗口替换入库 + 候选哈希幂等跳过/重建；只读查询载荷。
- `backend/resources/prompts/news_timeline_event.md`（新，`news_timeline_event/v1`）：严格 JSON、7 字段、importance 只输出 ≥3、9 类枚举、禁链接/交易词/体育娱乐。
- `backend/app/routers/news.py`：`GET /api/news/timeline/entities`、`GET /api/news/timeline/events?entity=&from=&to=&type=&min_importance=&limit=&offset=`（倒序；未知实体 200 空 + `unknown_entity:true`；非法参数 422）；无路由遮蔽。
- `scripts/news_timeline_build.py`（新）：`--dry-run/--apply/--from/--to/--entities/--batch/--max-window/--rebuild/--retries/--delay/--max-consecutive-failures/--list-entities`；dry-run 离线计划；apply 先预检（失败退出 3 不写）；逐批单行 JSON + 汇总。
- 测试：`backend/tests/test_news_timeline.py` 26 用例（fake LLM）→ 全量 **854 passed**。
- 离线 dry-run（真实库）：17 实体 / 3,873 候选 / 85 批（计划调用）。重启加载 API（23:24）；只读冒烟通过（entities 17、event_types 9、未知实体/非法参数行为正确）。

## 5. 批次 4B + 5（P1/P2）：时间线前端、搜索改名前置、DB 决策落档（执行代理 a3bd4a2aaaa06c455）

- `frontend/src/pages/IntelTimeline.tsx`（新）：实体 chips（全部主体 + 17 主体，横向滚动，默认取首个有事件主体否则 OpenAI）；重要度默认 `min_importance=3` 可切「全部事件」；`useInfiniteQuery` 分页 100；按日期倒序分组卡片（重要度徽章、event_type_label、来源徽标/日期、标题/摘要、≥4 强调）；点击标题/「查看当日日报」→ `/intel?source=…&date=…`（打开对应日报 NewsReader）；http(s) `url` → 「原文」新窗口 `rel="noopener noreferrer nofollow"`；加载/空态/错误重试；URL 参数 `entity`/`min_importance=0`；375px 无溢出、aria-pressed/aria-current。
- `frontend/src/components/news/IntelTabs.tsx`（新）：双页共用页签「情报台」/「重大事件时间线」。
- `frontend/src/App.tsx`：新增 `/intel/timeline` 路由；`lib/news.ts` 增 Timeline 类型。
- `frontend/src/pages/Intel.tsx`：页头 `IntelTabs` + 常驻搜索框（`data-intel-search`，回车设 `q`、展开/滚动 `#news-feed`）+ 说明行（动态核心条目数）；折叠区标题改「资讯检索（全量）」+ 说明（覆盖 AI Hot+TrendRadar、不含冻结每日精选、公司线索=研报/缓存）；保留全部既有钩子；`IntelLatestPanel.tsx` 仅改过期注释。
- `README.md`：新增「数据增长与保持 SQLite 决策（2026-12-23）」（实测数据、保持 SQLite+WAL 结论、FTS5 触发阈值 >50k 条或 p95 >100ms、备份建议）。
- `scripts/db_size_report.py`（新）：只读报告（`mode=ro` + `query_only=ON`；文本与 `--json`）。
- 构建：`index-BfMnNIvD.js` / `index-Btja4aN6.css`。Playwright/msedge headless 只读核验（mock 事件 + 空态）：/intel/timeline 空态 1280/375 无溢出无报错；/intel 搜索 Anthropic 总数 571（435/136）与 API 一致；加载更多、清除筛选、深链正常。未改 `nav.ts`/`system_map.py`（前缀匹配已让 `/intel/timeline` 高亮“情报台”）。

## 6. 时间线真实构建（主代理运行）

- **3 主体试跑**（23:37→23:41，`--apply --from 2026-12-01 --to 2026-12-23 --entities openai,anthropic,nvidia`）：72 events（openai 29、anthropic 24、nvidia 19），预检 ok、失败 0。
- **全量构建**（00:46→01:53，`--apply`，默认 04-22→12-23、全部 17 实体）：85 批全部 ok，exit 0，preflight ok，`failed: []`；日志 `%TEMP%\vos_timeline_full.log`。
- **最终 DB（只读核查）**：`news_timeline_events` **1,121** 条；按实体：openai 254、anthropic 209、google 129、nvidia 108、microsoft 63、qwen 52、meta 50、xai 38、apple 37、deepseek 36、doubao 29、kimi 29、hunyuan 26、ascend 20、amazon 18、minimax 16、amd 7；按类型：product 283、model 208、research 157、regulation 126、partnership 113、security 80、earnings 58、funding 56、people 40；importance：4→493、3→469、5→159（只产 ≥3）；source：aihot 970 / trendradar 151；日期范围 2026-04-22 → 2026-12-23（其中 07-03 前 268 条，仅 AI Hot 证据）；证据 id 合计 1,442 个，**缺失证据 0**；`entity+date+title` 重复 0；**事件日期 = 最早证据日期 1121/1121**。窗口台账 ok 全部。
- API 抽查：`/api/news/timeline/entities` 17 实体（含 event_count/latest_date）；`/events?entity=anthropic&min_importance=4` 字段齐全。

## 7. 当前状态

- 服务运行中：uvicorn PID **35584 / 6208**（00:45 重启，加载全部新代码）；`/api/health` 200 v0.7.0。
- 前端产物：`index-BfMnNIvD.js` / `index-Btja4aN6.css`（由 `index.html` 引用）。
- 测试：全量 pytest **854 passed**（805 基线 + 批次 1 +12、批次 3 +11、4A +26）。
- git：约 **276 项**未提交（本轮新增/修改见上；未提交、未回滚任何既有改动）。
- 数据变更（均经用户批准）：DB 备份 `valuationos.db.bak-20261223-224735*`、`-225106*`、`.bak-batch3-20261223-2308*`；`news_digests` 390→468（+78）；`news_items` 13,268→15,931（+2,663）；`news_summaries` 3→172；新增 `news_timeline_entities` 17、`news_timeline_events` 1,121、`news_timeline_windows` 约 85+；vault 新增 `news/adapter/aihot` 72 文件、`news/vault/trendradar` 6 文件。
- 说明：当前已跨日到 2026-12-24；当日（12-24）尚无数据，属正常；`state.news_summary.date` 停留在 12-22（既有设计，由下次看门狗更新）。

## 8. 已知取舍/风险（交由独立验收复核）

- 10 个 degraded 日（AI Hot 当日 0 条公司候选）按约定“输入未覆盖”降级；`news_summaries.status=degraded`。
- 08-08 首次两次失败（交易指令词校验）后单日重试成功；台账中保留 26 条 backfill failed（多为前次重试/中断残留），最终 172 天全部有成稿。
- 12-12 TrendRadar 首次 apply 瞬时失败，单日重试补齐；`news_sync_runs` 留 1 条 backfill degraded 中间记录。
- 06-21 AI Hot 上游 0 条，如实入库。
- 回补/批生成/时间线为一次性真实 LLM 调用：总结 172 天 + 小样本 6 次 + 时间线 85 批 + 试跑 ~5 批；真实 token/订阅成本未计量（`model` 字段为空）。
- 时间线 04-22→07-02 仅 AI Hot 证据，无 TrendRadar；TrendRadar 10-15、12-03 真缺口不乱补。
- 未做：事件类型筛选器（仅标签展示）；`system_map`/`nav` 未加独立侧栏项（用户选了页签方案）。
- 后端 00:45 重启后启动补跑/看门狗未触发新的同步（当日 12-24 无数据；09:00 之后调度属新一轮）。
