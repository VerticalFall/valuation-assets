# 02 · 执行记录：时间线每日自动更新、顶部年月日滚轮日期选择、「最新内容」合并（2026-12-24）

## 0. 用户决策（2026-12-24 11:0x 拍板）

- **自动化**：总结后看门狗增量（每日总结 `llm ok/degraded` 后，09:00–21:00 每 10 分钟 + 启动补跑；只建当日 `(D,D)`）；失败只重试未建/失败主体，`retries=1`、连续失败 3 批中止、21:00 截止；**下午 15:05 刷新后默认不自动重建**已 ok 主体（候选哈希变化也不重跑）。
- **可见性**：只做只读状态条（`GET /api/news/timeline/status` + 时间线页状态显示）；**不做**「立即更新」按钮 / `POST /api/news/timeline/run`。
- **12-24 真实验收**：批准写库跑一次 12-24 单日增量（先备份；只新增 12-24 窗口/事件）。
- **日期控件**：顶部日期条 + 自建年/月/日三列滚轮 + 按月取数（修 366 天上限）；移除 30 天 chips 与按月网格默认展示（只读月历折叠进覆盖率区）；删除历史总结长条 chips 仅留“已生成 N 天”；部分日可选标缺源、缺失日置灰不可选。
- **「最新内容」合并**：并入每日总结卡为可折叠「当日原始条目（最多 8 条）」（有总结默认折叠、无总结默认展开）；删除独立卡；两源最新卡保留、「最新内容 →」改滚到该区；命名「当日原始条目」。
- **搜索**：不动。执行范围：全部 3 批串行做完。

## 1. 批次 1（P0）：时间线每日自动增量 + 状态 API（执行代理 a0795f88cfd9aa279）

**代码**
- `backend/app/services/news_timeline.py`：新增只读 `is_running()`、`plan_day(day)`、`status_payload(day=None, now=None)`；`plan_day` 按 Q2 语义（当日有候选的主体，`(entity, day, day)` 窗口缺失或非 ok 即待建；不看候选哈希、不复用 `plan_timeline`）；不新增表、不改 `_store_batch_result`/`run_timeline`。
- `backend/app/services/news_scheduler.py`：新增常量 `TIMELINE_WATCHDOG_START/END`、`TIMELINE_WATCHDOG_MINUTES=10`、`TIMELINE_WATCHDOG_CRON="*/10 9-21 * * *"`、`_TIMELINE_LOCK`；`timeline_watchdog_next_run()`；纯函数 `timeline_watchdog_decision(now)`（disabled→before_window→after_window(>=21:00)→sync_running→summary_running→timeline_running→summary_not_ready→done→pending）；`run_timeline_watchdog_scheduled(now=None)`：单飞 + daemon 线程 `news-timeline` 调 `run_timeline(day, day, 待建主体列表, apply=True, rebuild=False, retries=1, max_consecutive_failures=3, progress=日志)`；`_job_specs` 注册 `news_timeline_watchdog`（`CronTrigger(minute="*/10", hour="9-21", timezone=TZ)`，随 `news_summary_enabled`）；`next_run_times`/`scheduler_status` 增 `timeline_running`/`timeline_watchdog_next_run`；`catch_up` 末尾调用一次看门狗（启动补跑，仅今日）。
- `backend/app/routers/news.py`：`GET /api/news/timeline/status?day=YYYY-MM-DD`（只读；非法 day 422；合并 `next_watchdog_run`/`scheduler_running`）；`/api/news/health` 增 `timeline_watchdog_next_run`、`timeline_running`。
- 测试：+13 用例（test_news_schedule +6、test_news_timeline +5、test_news_api +2，fake LLM/假时钟/临时库）→ 全量 **867 passed**（854 基线 +13）。

**12-24 真实增量（用户批准；自动路径）**
- DB 备份 `backend/data/valuationos.db.bak-20261224-111409*`（integrity ok）。
- 重启（`desktop.ps1 -Stop` → `-NoWindow`）：PID 35584/6208 → **30228/6264**；`catch_up` → 时间线看门狗触发（日志：`2026-12-24 待建主体=['openai','anthropic','meta','nvidia','apple','deepseek','qwen','hunyuan']（planned_calls=8，后台构建）`）。
- 构建 11:14:17→11:15:00（约 43s）：8 批全部 ok（openai 3 候选→1 事件、anthropic 8→1、meta 1→0、nvidia 5→2、apple 1→0、deepseek 2→1、qwen 1→0、hunyuan 1→0）；`status=succeeded processed=8 failed=0 events=5`。
- 结果：`news_timeline_events` **1,126**（+5，12-24：nvidia 2、anthropic 1、deepseek 1、openai 1）；`news_timeline_windows` **98**（+8 行 `(entity, 2026-12-24, 2026-12-24, ok)`）；12-23 及以前 events 1,121 与 windows 90 逐内容哈希与备份一致；证据 id 全部存在、事件日=最早证据日；噪声词 0 误入（“饺子界的苹果”候选被过滤为 0 事件）。
- 幂等：11:20 调度 tick 决策 `{run: False, reason: done, planned_calls: 0, events_today: 5}`（~110ms，无 LLM）；DB 不变。
- `GET /api/news/timeline/status` → `state=done, planned_calls=0, events_today=5, windows_ok=8, last_built_at=2026-12-24T11:15:00+08:00, next_watchdog_run=...`；`/entities`：openai 255、anthropic 210、nvidia 110、deepseek 37（latest_date=2026-12-24），其余不变。
- 全量 pytest 867 passed；最终 uvicorn PID 30228/6264。

## 2. 批次 2（P0）：顶部日期条 + 年月日三列滚轮 + 按月取数（执行代理 a448e0cf86da8e8fa）

- `frontend/src/lib/news.ts`：日期工具（`isLeapYear/daysInMonth/makeIsoDate/shiftIsoDate/clampIsoDate/shiftMonthKey/monthRange/enumerateYears/fetchNewsMonthDays` 等）；`coverageRangeSummary()` 由 `/news/coverage` 推导全量范围；`enumerateMonths` 上限 24→240。
- `frontend/src/components/news/DateWheelPicker.tsx`（新，~680 行）：三列滚轮 popover（年=覆盖年份、月 1–12、日=当月天数随闰年动态）；`scroll-snap` + 鼠标滚轮/拖拽/触屏/键盘 Tab↑↓Home/End/Enter/Esc/点击；打开定位选中日居中；按月取数标注 齐全 / 部分缺源 / 缺失（置灰）/ 范围外（置灰）；aria listbox/option；375px 弹层不溢出；`data-intel-date-wheel-*` 钩子。
- `frontend/src/index.css`：`.date-wheel-col` 样式。
- `frontend/src/pages/Intel.tsx`：**删除全量 `/news/days` 请求**，改为按月查询（当前月/相邻月/最新月/概览月，≤31 天、按 `YYYY-MM` 缓存）；`latestDate` 取自 `coverage.last_date`；新增顶部日期条 `‹ 前一天｜YYYY-MM-DD 周X ▾｜后一天 ›｜回到最新`（`data-intel-date-bar`/`data-intel-date-trigger`/`data-intel-back-latest`/`data-intel-range-summary`，保留 `data-intel-prev-day`/`data-intel-next-day`）；删除 `#intel-dates` Panel（30 天 chips/月份 chips/日网格默认展示）；只读月历移入 `#news-coverage` 折叠区（默认折叠，保留 `data-news-month`/`data-news-day`）；前后一天跨月按需查找有数据日（跳过缺失）；`fdate` 归一化与滚动行为保留；搜索不动。
- `frontend/src/components/news/NewsSummaryCard.tsx`：历史查询 `limit=400 → limit=1`；删除历史总结 chips 长列表（`data-news-summary-history`）与“最新”chip；保留「历史总结（按日，只读）· 已生成 N 天」（`total`=173；`data-news-summary-history-count`）。
- `frontend/src/components/news/IntelLatestPanel.tsx`：两处文案改“顶部日期条”（结构未动，本批）。
- 构建：`index-H07G2wxq.js` / `index-B7SzsNoX.css`。
- 验证（Playwright + msedge，只读）：`verify.py` **82/82 PASS**（桌面 1280+375：滚轮结构/选 05-01 3 步、选 11-11、回到最新、前后一天跨月、键盘/Esc/外部点击/滚轮/拖拽、折叠月历、搜索 `q=Anthropic` UI==API 580、深链、无溢出无报错、`/news/days` 请求跨度 ≤31 天）；`verify366.py` **13/13 PASS**（mock `coverage.last_date=2027-06-30`，跨度 435 天：页面正常、`latestDate=2027-06-30`、所有 `/news/days` 请求 30–31 天、无 400、缺失日置灰、前后一天跳过缺失日）；实测 `GET /api/news/days?from=2026-04-22&to=2027-06-30` → 400（确认原隐患）。
- 钩子变更：移除 `data-news-day-chip`、`#intel-dates`、`data-news-summary-history`、`data-news-summary-latest`；新增 `data-news-summary-history-count`、`data-news-overview`、日期条/滚轮若干 `data-intel-*`。

## 3. 批次 3（P1/P2）：最新内容并入总结卡 + 时间线状态条 + 文案收尾（执行代理 ac063d1d171c6a813）

- `frontend/src/components/news/IntelLatestPanel.tsx`：去掉外层 `Panel`，改为可嵌入（来源筛选/最多 8 条/空错态/阅读器/「查看全部 / 搜索」；`DAY_ITEMS_LIMIT=8`）；文案改「当日原始条目」。
- `frontend/src/components/news/NewsSummaryCard.tsx`：内嵌 `<details id="intel-latest" data-intel-latest>`「当日原始条目」（日期/周几/当日 N 条/最多 8 条/来源切换）；**有总结默认折叠、无总结默认展开**；支持 `expandDayItemsSignal` 强制展开；`displayDate` 与总结卡同日。
- `frontend/src/pages/Intel.tsx`：删除独立 `<IntelLatestPanel/>`；把 `source/onSourceChange/onOpenItem/onViewAll/expandDayItemsSignal` 传给总结卡；`LatestSourceCard`「最新内容 →」改为设 `src` → 展开 → 滚到 `#intel-latest`。
- `frontend/src/pages/IntelTimeline.tsx` + `lib/news.ts`：时间线页顶部只读状态条 `data-timeline-status`（`state` 枚举文案：done「今日时间线（2026-12-24）已自动更新 · 5 条事件 · 11:15 更新」/pending/running/waiting_summary/failed/no_candidates/disabled/before_window/after_window/unknown）；`refetchInterval` running/pending/waiting_summary→20s、其余 120s；非 done→done 时 invalidate `["news-timeline-entities"]`/`["news-timeline-events", ...]`；无按钮/POST。
- `frontend/src/components/settings/DailyTasksSection.tsx`：资讯卡文案补「时间线随每日总结完成后自动增量（09:00–21:00 每 10 分钟看门狗）」。
- `README.md`：「数据增长与保持 SQLite 决策」更新为 2026-12-24 11:32 实测（DB 24.95 MiB / WAL 3.83 MiB；`news_digests` 470、`news_items` 16,198（核心 15,953）、`news_summaries` 173、`news_timeline_events` 1,126、`news_timeline_windows` 98、实体 17；删「0 条（待构建）」）；新增「时间线每日自动更新」段；端点补 timeline 三接口；核心源覆盖改 247/247、173/175。
- `scripts/news_timeline_build.py`：docstring + argparse description 补自动调度/手动补跑说明（无逻辑改动）。
- 构建：**`index-kbZ6-fk0.js` / `index-DjhOjvBp.css`**。
- 验证（Playwright 只读，**78/78 PASS**）：`/intel` 12-24 无独立「最新内容」，总结卡内 `#intel-latest` 默认折叠；展开 8 条交错/来源切换/NewsReader/「查看全部」→`#news-feed`；05-01 默认展开（5 条 AI-HOT + 缺世界新闻）；12-03 默认展开（5 条 AI-HOT、标注缺世界新闻）；「最新内容 →」展开+滚动；页头搜索 Anthropic 580 == API；375px 无溢出；`/intel/timeline` 状态条 `done` 文案正确；mock pending/running/waiting_summary/failed/no_candidates/disabled/before_window/after_window/500 文案通过，pending→done 轮询 19.8s 翻转、entities 重新请求（invalidate 生效）；`/settings` 文案出现、无报错。

## 4. 当前状态

- 服务：uvicorn PID **30228 / 6264**（11:14 重启），`/api/health` 200 v0.7.0。
- 前端产物：`index-kbZ6-fk0.js` / `index-DjhOjvBp.css`（`index.html` 已引用）。
- 测试：全量 pytest **867 passed**（854 + 13）；本批前端三次构建（`index-BfMnNIvD` → `index-H07G2wxq` → `index-kbZ6-fk0`）。
- 数据（经用户批准）：DB 备份 `valuationos.db.bak-20261224-111409*`；`news_timeline_events` 1,121→**1,126**（12-24 +5）；`news_timeline_windows` 90→**98**；`news_summaries` 173（12-24 ok）；`news_digests` 470、`news_items` 16,198。
- git：**276 项**未提交（未提交、未回滚任何既有改动）。
- 约定：`q=Anthropic` 现 580 条（12-24 同步新增数据，非搜索改动）；无总结日仍会产生既有 1 条 404 resource console。

## 5. 已知取舍（交由独立验收复核）

- 时间线看门狗跟随 `news_summary_enabled`（不受 `news_summary_watchdog_enabled` 控制）；21:00–22:00 间 `next_watchdog_run` 显示下一 10 分钟槽但决策为 `after_window` 跳过（与 summary watchdog 同款）。
- 失败重试真实场景仅单测（fake LLM）覆盖；12-24 真实构建 0 失败。
- 启动补跑目前仅补“今日”（未实现昨日兜底目标日；PM 验收的今日场景已真实覆盖）。
- 12-24 有候选的 8 个主体中 meta/apple/qwen/hunyuan 模型判无重大事件 → 窗口 ok、event_count 0（属预期过滤）。
- 滚轮按月取数在快速滚动时每次跨月触发一次 ≤31 天请求（本地缓存）；`adjacentPresent` 最多扫描 62 天，若未来整月无数据前后一天按钮可能保持禁用（当前数据连续不触发）。
- 单源日「合并」模式原始条目显示 5 条（原组件每源 5 条交错上限，未改）；双源日 8 条。
- 未做：`POST /api/news/timeline/run` 手动按钮（Q4 只读）、事件类型筛选器、`?entity=未知` 回退修复（上轮遗留）。

## 6. F1 修复（首轮验收 FAIL 后追加）

- 首轮独立验收结论 **FAIL**（仅 1 个 P1 前端缺陷 F1）：`#intel-latest`「当日原始条目」在“已展开（或前一日默认展开）→ 切换/前后一天到无总结日”时仍折叠，未按无总结默认展开（受控 `<details>` 在切换加载瞬间 prop true→false 触发原生 toggle，把显式 `false` 写入 `dayItemsOpen`）。
- 修复（执行代理 aa2780aa2d7d25bad）：仅改 `frontend/src/components/news/NewsSummaryCard.tsx`（约 10 行）——`dayItemsExpandedRef` 持有受控值；`onToggle` 中 `next === dayItemsExpandedRef.current` 时忽略（程序化变更），不等才 `setDayItemsOpen(next)`（用户操作）。其余逻辑不变。
- 构建：`index-CcKeFPip.js` / `index-DjhOjvBp.css`（`index-kbZ6-fk0.js` 被替换；tsc+vite 成功；sha256 构建前后与服务端一致）。
- 执行层自查 Playwright 27/27 PASS；测试经理独立复验 **PASS**（87 断言 0 失败：路径 A–H、375px、P1–P5 对抗探针，含 700ms 延迟命中中间折叠态后最终展开；pytest **867 passed**；PID 30228/6264 未变；DB 计数不变）。详见 `03-test-report.md` 第 2 部分。
- 最终产物：`index-CcKeFPip.js` / `index-DjhOjvBp.css`。
