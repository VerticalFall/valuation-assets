# 01 · 产品经理评审：时间线每日自动更新、年月日滚轮日期选择、「最新内容」合并（2026-12-24）

> 角色：产品经理（只读评审；未改文件、未重启服务、未写库、未调用 LLM/写接口）。
> 项目根（绝对路径）：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS`；文中 `backend/...:行号`、`frontend/...:行号` 均为该根目录下文件的缩写。
> 证据来源：源码行号、只读 SQLite（`file:backend/data/valuationos.db?mode=ro`）、只读 GET（服务 127.0.0.1:8770，检查时点 2026-12-24 约 10:55–11:05）、上一轮 `docs/product-loop/20261223-222722/04-feedback.md:36`。
> 说明：12-24 增量规模未运行 `scripts/news_timeline_build.py --dry-run`（该脚本会先执行 `db.init_db()`，为严格只读不调用），改用「与 `news_timeline.query_candidates` 等价逻辑的只读复算」；真实 LLM 抽取耗时与事件质量标注「未验证」。

---

## 0. 本轮结论（3–5 句）

1. **用户①属实且是当前最大缺口**：调度器里只有采集（08:05/08:30/15:05/15:35）、每日总结（09:00/09:30 + 09:00–21:00 看门狗），**没有任何时间线 job**；今天 12-24 采集 267 条、09:01 总结已是 `ok`，但 `news_timeline_events` 最大日期仍是 **12-23（1,121 条）**、12-24 事件 **0 条**、窗口覆盖 12-24 为 **0**。
2. **增量方式在现有代码上天然安全、成本很低**：`_store_batch_result` 的删除条件是「该实体 + 本批日期区间」，单日窗口 `(D,D)` 与历史多天窗口键不同、候选哈希幂等、失败只记 failed 不动旧事件；已有 `nvidia` 的 12-23 单日窗口先例与专门单测。只读复算 **12-24 仅 22 条候选 / 8 个主体 / 8 批（8 次 LLM 调用）**，估算 **约 2–6 分钟**（未验证），不是全量 85 批 / 67 分钟。
3. **推荐自动化方案**：「每日总结完成（llm ok/degraded）」后由**时间线看门狗**（09:00–21:00 每 10 分钟 + 启动补跑一次）按只读计划判定「今日还有未建/失败的窗口」→ 用与脚本**同一个** `run_timeline(D, D)` 后台单飞构建；配套只读状态 API + 时间线页状态条。下午 15:05 刷新后是否再自动重建需用户拍板（推荐默认不重建）。
4. **用户②的诉求成立，且藏着一个 366 天定时炸弹**：当前是「近 30 天 chips + 按月网格 + 总结卡里最多 400 个历史总结 chips」三处长列表；更关键的是 `/api/news/days` 对 `from→to` 有 **366 天上限**（`backend/app/services/news_store.py:852-853`），而 `Intel.tsx:259-267` 拉的是 `firstDate→lastDate` 全量 —— 从 **2027-04-23** 起（04-22 起第 367 天）整页日期数据读取会 400 失败。推荐**顶部「年月日三列滚轮」+ 按月取数**，一次解决交互与上限隐患，零新依赖。
5. **用户③核实**：「最新内容」实际跟着**所选日期**走（不是永远最新），与同一日期的每日总结同屏重复、且“最新”之名误导；推荐**并入每日总结卡**为可折叠的「当日原始条目（最多 8 条）」（有总结默认折叠、无总结默认展开），保留来源筛选与“查看全部/搜索”，删除独立卡片。**搜索部分按用户意见不动。**

---

## 1. 需求理解复述与澄清

### 1.A 自动化：今日总结完成后，重大事件时间线是否自动更新并进入对应主体

**我理解你要什么**
- 每天「采集 → 每日总结 → 重大事件时间线增量」全自动：总结一完成，时间线当日事件自动抽取入库、自动归到各自主体（OpenAI / Anthropic / 英伟达…），不需要手动跑脚本；并且重复跑不浪费、失败会自己重试、状态看得见。

**当前系统实际怎样（证据）**
- 调度器的全部 job 在 `backend/app/services/news_scheduler.py:667-726`：`news_daily`、`news_retry`、`news_afternoon`、`news_afternoon_retry`、可选 `news_evening`、`news_summary`、`news_summary_retry`、`news_summary_watchdog`（CronTrigger `*/10`，`9-21`，见 `:125-128`、`:717-725`）；`_JOB_KWARGS` 为 `misfire_grace_time=1800 / coalesce / max_instances=1 / replace_existing`（`:729-734`）。**无任何时间线 job**，`scheduler_status()`（`:818-873`）也没有时间线字段。
- 时间线的唯一入口是手动脚本 `scripts/news_timeline_build.py`（`:155-163` 调 `tl.run_timeline`），文档注释自己就写了“每日增量”用法（`:23-24`），但没有人自动调用它。上一轮反馈也已把“接入每日调度”列为下一轮建议（`docs/product-loop/20261223-222722/04-feedback.md:36`）。
- 今日运行事实（只读 SQL/GET）：`news_sync_runs` 12-24 08:05→08:05:16 auto succeeded；`news_summary_runs` 12-24 09:00:00→09:01:04 auto `ok`（`mode=llm`，`readiness=ready`，duration 64,576ms）；`news_summaries` 共 173 行（ok 163），max date 2026-12-24；12-24 `news_items` 267 条（aihot 12 + trendradar 255）。
- 时间线现状：`news_timeline_events` 共 1,121 条，`MIN(date)=2026-04-22`、`MAX(date)=2026-12-23`；12-23 有 5 条（anthropic 2、nvidia 3），**12-24 为 0 条**。`news_timeline_windows` 90 条全部 `ok`，`MAX(window_to)=2026-12-23`，覆盖 12-24 的窗口 0 条。`/api/news/timeline/entities` 各主体 `latest_date` 最大为 12-23（anthropic、nvidia）。`/api/news/health` 字段里没有任何 timeline 项。

**增量可行性核查（关键代码语义，逐条确认）**
- **窗口替换语义**：`_store_batch_result`（`backend/app/services/news_timeline.py:912-945`）在同一事务内执行 `DELETE FROM news_timeline_events WHERE entity=? AND date>=? AND date<=?`（`:926-928`，区间为本批 `date_from/date_to`）后插入本批事件，再 upsert 窗口台账（键 `(entity, window_from, window_to)`，`:903-909`；窗口行查询 `:561-565`）。**删除范围不是“该实体全部”，只是本批日期区间** → 单日窗口 `(D,D)` 只动 D 当天、不碰历史。
- **批次切分**：`make_batches`（`:519-558`）同一日期不跨批；单日无论候选多少都只成 1 批（`:547-557` 先 flush 再追加）。所以对某实体每天最多 1 次 LLM 调用。
- **幂等**：`plan_entity` 的跳过条件 = 非 rebuild 且存在 `status=ok` 且 `candidate_hash` 相同的窗口（`:593-595`）；哈希含 `PROMPT_VERSION` 与候选 `[id, date, source, title]`（`:508-516`）→ 重复运行同命令 `skipped`、不调 LLM；**候选变化（如源条目被重写、id 变化）或 prompt 升级才重跑**。
- **单日窗口与历史窗口不冲突**：历史多天窗口（如 anthropic `2026-12-17→2026-12-23`、`2026-12-19→2026-12-23`）`window_to` 都 ≤12-23；单日 `(2026-12-24, 2026-12-24)` 是新键。窗口里已经真实存在一个单日窗口：`nvidia (2026-12-23→2026-12-23)`，`candidate_count=5, event_count=3, status=ok` —— 单日窗口不是纸上设计。单元测试 `backend/tests/test_news_timeline.py:775-819`（`test_run_timeline_incremental_single_day_keeps_history`）明确断言：单日增量只新增当日事件、历史事件 id 与其它实体不动、重复该日命中窗口 skipped。
- **`--rebuild` 语义**：忽略窗口台账强制重跑并在事务内替换窗口内事件（`:593-595`、`:769`、`:1094`）；可用于“只重建某主体某日”（`--apply --rebuild --from D --to D --entities X`），不波及别的实体/日期。
- **`--dry-run` 语义**：`run_timeline(..., apply=False)` 完全离线只读（`:1091-1096`），但 **CLI 入口会先 `db.init_db()`**（`scripts/news_timeline_build.py:116`）→ 调度器应直接调服务函数，不要再开子进程/脚本；这样也与手动脚本共用同一函数，无逻辑分叉。
- **失败语义**：`process_batch`（`:959-1009`）重试耗尽后只 `_mark_window_failed`（`:948-956`），**旧事件不动**；下次运行失败窗口不 skip 会重试（测试 `:822-869`）。`run_timeline` 非阻塞 `_RUN_LOCK`（`:190`、`:1098-1100`，进程内）、预检失败直接 `preflight_failed` 不写不调用（`:1102-1117`，测试 `:871`）、连续失败 `max_consecutive_failures` 默认 3 批即中止（`:1185-1190`）、仅 `status=succeeded` 才 exit 0（`:1201`）。
- **注意两个边角（不影响本轮方案，但要在状态/文档里说清）**：
  1. `upsert_digest` 对同一 `(source, date)` 是删后重插（`backend/app/services/news_store.py:253`），15:05 下午刷新会换掉 12-24 的当日条目（id 变化）→ 候选哈希变化 → 若在看门狗窗口内再巡检，会重跑受影响主体并替换 12-24 事件（**默认不做**，见 Q2）。
  2. 若日后跑全量 `--apply`（默认 `--from 04-22` 到最新），跨天批次可能把 12-24 并入一个多天窗口并整体替换该区间事件（不损坏数据，但会改写单日窗口已有事件、并留下旧的单日台账行）；调度器日常只跑 `(D,D)`，不会触发。跨进程并发（手动 CLI 与后端调度同时跑）时 `_RUN_LOCK` 不生效，属低概率单人场景，建议文档提示即可。

**12-24 单日增量规模（只读复算，等价 `query_candidates` 逻辑）**
- 12-24 候选 **22 条**，涉及 **8 个主体**（其余 9 个主体 0 候选 → 0 批 0 调用）：anthropic 8（aihot 1 / trendradar 7）、nvidia 5、openai 3、deepseek 2、meta 1、apple 1、qwen 1、hunyuan 1。
- 批次：每主体 1 批（同一天不跨批）→ **8 批 / 8 次 LLM 调用**；作为对照，上一轮全量 85 批约 67 分钟（≈47s/批，单批 ~45 条候选，`04-feedback.md:32`），12-24 单批只有 1–8 条候选、prompt 更小，预计 **约 2–6 分钟**（未验证；单批超时上限 180s，`news_timeline.py:61`；服务默认 `retries=1`，失败最坏显著拉长，建议调度用 `retries=1` 不要用脚本默认的 `--retries 2`，见 `scripts/news_timeline_build.py:96`）。
- 单批候选观察（供验收留意质量）：12-24 候选含噪声，如 apple 命中“猪肉大葱馅能不能算饺子界的苹果”、anthropic 命中“大肥鱼自称Claude拒绝干活”/“Anthropic宣布将对人类实施知识禁运”等 —— 能否被 prompt 过滤、产出哪些事件**未验证**；真实跑完需抽查，必要时只 `--rebuild` 单主体单日。
- 交付验收：8 个主体的 12-24 事件写入 `news_timeline_events` 且 `entity` 归属正确；未命中候选的 9 个主体不产生调用也不产生伪事件；`news_timeline_windows` 新增 `(entity, 2026-12-24, 2026-12-24, ok)` 至多 8 行。

**自动化方案对比（推荐 A）**

| 方案 | 做法 | 评价 |
|---|---|---|
| **A（推荐）总结后看门狗** | 新增 `news_timeline_watchdog` job：09:00–21:00 每 10 分钟 + 启动 `catch_up` 补跑一次。纯函数决策：今日已有 `news_summary`（llm ok/degraded）且非 sync/summary/时间线运行中 → 调只读 `plan_timeline(today, today)` 看 `planned_calls`：0=已完成跳过，>0=后台单飞线程调 `run_timeline(today, today, apply=True, retries=1, max_consecutive_failures=3)`。失败窗口下一轮只重试失败主体。 | 与现有 summary watchdog（`news_scheduler.py:348-455, 577-623`）同构；幂等、可重试、启动可补、不阻塞 scheduler、不改 `generate()`；延迟 ≤10 分钟；代码最少。 |
| B 总结回调立即触发 | `generate()` 成功末尾直接触发构建 | 延迟近 0，但把总结线程与 LLM 抽取耦合，进程重启/异常即丢，仍需看门狗兜底 → 最终变成“A+B”；单独 B 不推荐。 |
| C 固定 09:20 独立 job | 直接定时跑 `run_timeline` | 简单但处理不了“总结晚到/等待输入/重试升级/失败重跑/启动补跑”，易空跑或错过；不推荐。 |

- **主体归属**：无需额外逻辑。`run_timeline` 按实体循环（`:1141-1192`），`_store_batch_result` 按 `entity_key` 写入（`:935`），`events_payload` 支持 `entity` 过滤（`:1332-1358`）；`/api/news/timeline/entities` 的 `event_count/latest_date` 是实时 DB 聚合（`:297-311`），建完刷新页面即见各主体计数与最新事件日更新。
- **状态可见**：建议新增只读 `GET /api/news/timeline/status`（见条目 4），返回 `state: done/pending/running/waiting_summary/failed/disabled`、`planned_calls`、`entities_pending`、`events_today`、`last_built_at`、`last_error`、`next_watchdog_run`；前端时间线页顶部显示“今日时间线（12-24）：已自动更新 · N 条 / 待更新（每日总结完成后自动构建）/ 构建中 / 失败原因”。可选“立即更新今日时间线”按钮见 Q4。

**需要你拍板（Q1–Q4，默认推荐见 1.5 汇总）**
- Q1 触发逻辑：采用「总结完成后看门狗（09:00–21:00 每 10 分钟 + 启动补跑）」？门槛取「今日总结 llm ok/degraded」；21:00 后停止自动重试（次日/失败可手动）。
- Q2 下午 15:05 刷新会换掉当日条目（哈希变化）：**默认不**随之自动重建当日时间线（与 09:00 总结同口径，省约 8 次调用/天，事件 id 稳定）；若你要“最终版”，可开启 15:50 后看门狗再检一次（只重跑候选变化的实体）。
- Q3 失败重试策略：看门狗窗口内自动只重试未建/失败主体；单批 `retries=1`、连续失败 3 批中止；21:00 截止。是否接受？
- Q4 是否加「立即更新今日时间线」按钮 + `POST /api/news/timeline/run`（复用 `run_timeline`，202/409，P2 可选）？本轮默认可只做只读状态、不做按钮。

---

### 1.B 日期选择控件：放顶部、年月日滚轮、不要越积越长的选项

**我理解你要什么**
- 不要“一年 365 个按钮/选项”的逐日列表；在页面顶部用**年 / 月 / 日**选择（最好可滚轮操作）快速跳到任意日期；逻辑上也别再按天数线性增长。

**当前系统实际怎样（证据）**
- 日期面板在**页面中下部**（`frontend/src/pages/Intel.tsx:721-935`，`Panel id="intel-dates"`），位于总结卡、两源最新卡、最新内容卡**之后**。
- 三处长列表：
  1. 顶部“日期步进”的 action 行：前一天 / 当前日期 / 后一天 / 回到最新（`Intel.tsx:737-773`，`data-intel-prev-day` / `data-intel-next-day`）；
  2. **近 30 天 chips**（`Intel.tsx:776-810`，`recentDays = dayItems.slice(0, 30)` 见 `:504`，只覆盖近 30 天，`data-news-day-chip`）；
  3. **按月浏览（全量日期）**：月份 chips（`：838-859`，`data-news-month`）+ 当前月 28–31 个日期大按钮网格（`:861-919`，`data-news-day`，缺失日 `disabled` `:874`）。
  另加 `frontend/src/components/news/NewsSummaryCard.tsx:112-117` 以 `limit=400` 拉历史总结，`:478-536` 渲染最多 400 个历史总结日期 chips（`data-news-summary-history`）—— 这是比日期步进更长的潜在长列表（当前 173 个）。
- 交互步骤：要选 5 个月前的某天 = 先横向滚/点月份 chip（最多 9 个月）→ 再在 30 个日按钮里找并点 → 每次开关新月份后 DOM 换成另一组 30 个按钮；近 30 天之外不能在顶部直接选。
- URL/状态：`fdate` 是唯一事实源（`Intel.tsx:180-181`）；`chooseDate` 把“最新数据日”归一化为不带 `fdate` 并滚到 `#intel-summary`（`:424-429`）；`effectiveDate = dateFilter || latestDate`（`:502`）；feed 按 `dateFilter` 过滤（`:275-285`）；总结卡 `selectedDate`（`:675-684`）；「最新内容」`date=effectiveDate`（`:710-719`）。
- **潜在 366 天上限 bug（关键）**：`Intel.tsx:259-267` 用 `/news/days?from=firstDate&to=lastDate` 一次拉全量日汇总；`backend/app/routers/news.py:97` `limit=366`、`backend/app/services/news_store.py:852-853` 明确 `if (to_d - from_d).days + 1 > 366: raise ValueError("日期范围不能超过 366 天")`；`latestDate` 又由 `dayItems` 推导（`:269-271`）。当前 first `2026-04-22`、last `2026-12-24` = 247 天可用；**到 2027-04-23（367 天）该请求必 400**，`dayItems` 变空、`latestDate` 变为 null，日期步进/总结默认日/两源最新卡一起受影响。这正是“往后积累”必须改的逻辑层。
- 现有选择器钩子：`data-intel-prev-day`、`data-intel-next-day`、`data-news-day-chip`、`data-news-month`、`data-news-day`、`data-news-summary-history`、`#intel-dates`、`#intel-summary`（均在 `Intel.tsx`/`NewsSummaryCard.tsx`）；仓内未找到引用它们的测试脚本（`docs/product-loop/20261223-222722/03-test-report.md` 有提及），外部 Playwright 验收脚本是否引用 **未验证**。

**方案对比**

| 方案 | 说明 | 利弊 |
|---|---|---|
| **1（推荐）自建三列滚轮 popover + 顶部日期条** | 顶部常驻：`‹ 前一天｜2026-12-24 周四 ▾｜后一天 ›｜回到最新`；点日期打开年 / 月 / 日三列滚轮（`scroll-snap`，鼠标滚轮/拖拽/触屏/键盘 ↑↓/点击），日列只列当月天数（随年月与闰年变化），打开时定位当前选中日；每格标数据状态（齐全/部分缺源/缺失·置灰）；「回到最新」；`fdate` URL 不变。**零新依赖**（`frontend/package.json` 现只有 react/react-dom/react-router/react-query/markdown-it/dompurify/echarts）。 | 完全满足“顶部、年月日、滚轮、不随天数变长”；可标注缺失/部分日；与现有视觉 token 统一。成本 M。 |
| 2 原生 `<input type="date">` | 浏览器自带日历弹层/可键入 | 最省（S），但桌面不是滚轮、无法标注“缺哪源/缺失日”、样式主题不可控、与项目设计差异大；只满足“能选日期”。可作降级备选。 |
| 3 年/月/日三个 `<select>` + 跳转 | 下拉选择后应用 | 简单（S–M），稳定；但不算“滚轮”，三段下拉误触多、移动端体验一般。 |

**推荐**：方案 1，同时做**数据层改造**：不再一次拉 first→last 全量 `/news/days`；`latestDate` 改由 `/news/coverage` 的 `last_date`（现 2026-12-24，只读 GET 已核实）或 `/news/health` sources.latest_date 推导；滚轮打开某年某月时按 `from=YYYY-MM-01&to=YYYY-MM-末` 拉当月每日状态（≤31 天，完全在 366 限制内，无需改后端；也可顺手加轻量 `/news/days/calendar` 端点，二选一）；前一天/后一天在小型窗口里找最近有数据日。这样 2027-04-23 之后也不会坏。

**需要你拍板（Q6–Q8）**
- Q6 是否**移除**「近 30 天 chips」与「按月网格」的默认展示（推荐移除；若要保留覆盖率全景，可把只读月历搬进「历史与数据覆盖」折叠区）？
- Q7 「历史总结」长条 chips（最多 400/当前 173 个，`NewsSummaryCard.tsx:478-536`）是否一并收敛（推荐：删除长列表，保留“已生成 173 天”计数；日期选择统一走顶部日期条+滚轮）？
- Q8 滚轮里“无数据日”策略：推荐「部分日可选并标注缺哪源；缺失日（上游无数据，如 12-03）置灰不可选」——与现按月网格一致；若希望缺失日也可选并显示“当日无数据”，请说明。

---

### 1.C 内容合并：「最新内容」与上面的内容

**我理解你要什么**
- 上方已经有每日总结（针对所选日期），下面的「最新内容」如果只是同一天的原始条目罗列，就与总结重复，希望合并/精简，减少重复阅读。

**当前系统实际怎样（证据）**
- 「最新内容」= `frontend/src/components/news/IntelLatestPanel.tsx`（`Panel id="intel-latest"`，`:122-138`）：`date` prop 来自 `effectiveDate`（`Intel.tsx:711-719`，`effectiveDate = dateFilter || latestDate`，`:502`）；合并模式对 `GET /news/feed?date=<date>&source=aihot&limit=5` 与 `source=trendradar&limit=5` 两次请求、交错取 **最多 8 条**（`IntelLatestPanel.tsx:18-29, 90-102`）；按源筛选时取该源 `limit=8`（`:104-112`）。**所以它显示的是“所选日期”的原始条目，不是永远最新**；副标题写 `{date}（周X）{最新数据日?}`（`:127-131`）。
- 同一时刻上方 `NewsSummaryCard` 的 `displayDate = selectedDate ?? latestDataDate ?? …`（`NewsSummaryCard.tsx:122-142`）也是同一日期，正文 = v3 每日总结（AI 公司动态 + 世界与宏观）；下方 `IntelLatestPanel` 又是同一天的 8 条原始条目 → **同日期信息重复**；卡名“最新内容”与“其实是所选日期内容”不符。
- 位置顺序（`Intel.tsx`）：状态条（`:590-672`）→ 每日总结卡（`:674-684`）→ **两源最新卡 LatestSourceCard**（`:686-708`，始终显示各源**最新日**，不随所选日期变）→ 最新内容（`:710-719`）→ 日期步进（`:721-935`）→ 历史与数据覆盖（`:937-1102`）→ 资讯检索（全量）（`:1104-1295`）。
- 依赖/入口：两源最新卡的「最新内容 →」按钮会 `setParam("src", source)` 并 `scrollToId("intel-latest")`（`Intel.tsx:702-705`；`LatestSourceCard.tsx:118-120`）；`IntelLatestPanel` 的“查看全部 / 搜索”滚动到 `#news-feed`（`Intel.tsx:718`）；首页 `HomeIntelSection.tsx` 用的是 `/news/today`，不依赖本面板；全仓无其它 `IntelLatestPanel` 引用。

**合并方案对比**

| 方案 | 说明 |
|---|---|
| **a（推荐）并入每日总结卡** | 把「最新内容」的内容体收进 `NewsSummaryCard`，标题改「当日原始条目（最多 8 条 · 合并/AI-HOT/世界新闻）」可折叠区：**有总结默认折叠、无总结默认展开**；保留来源筛选 chips、点击站内阅读、“查看全部 / 搜索”→ `#news-feed`；删除独立卡片。 |
| b 改名保留独立卡 | 改名「当日条目」并移到总结卡紧邻/移动端紧随；改动最小但页面上仍是两块。 |
| c 仅无总结日显示 | 有总结时整块隐藏，只有无总结日（04-22–07-02、缺失日）显示原始条目；最省，但失去了“扫一眼当日 8 条”的入口。 |
| d 直接删除 | 完全依赖总结 + 底部检索；会丢失快速扫读与来源筛选，不推荐。 |

**推荐 a**。

**需要你拍板（Q9–Q10）**
- Q9 合并方式选 a / b / c？推荐 a。
- Q10 合并后命名用「当日原始条目」/「当日资讯条目」（去掉“最新内容”）；两源最新卡（LatestSourceCard）保留不动，仅把「最新内容 →」的滚动目标改到总结卡内该折叠区（或 `#intel-summary`）。是否认可？

### 1.D 信息检索

用户明确“问题不大”→ **本轮不改动**（页头搜索框、`#news-feed`、`fdate/src/company/q` 筛选、搜索测试全部保持）。

### 1.5 需要用户拍板汇总（推荐默认）

| 编号 | 问题 | 推荐默认 |
|---|---|---|
| Q1 | 时间线自动触发方式 | 总结 llm ok/degraded 后看门狗式增量（09:00–21:00 每 10 分钟 + 启动补跑），构建 `(today, today)` |
| Q2 | 下午 15:05 刷新后是否自动重建当日时间线 | 否（默认不重建；与 09:00 总结同口径；可手动/可后加开关） |
| Q3 | 失败重试策略 | 看门狗窗口内只重试未建/失败主体；`retries=1`、连续失败 3 批中止；21:00 截止；成功后哈希命中不重复调用 |
| Q4 | 是否加“立即更新今日时间线”按钮 + `POST /api/news/timeline/run` | P2 可选，本轮可只做只读状态条；按钮按你意见定 |
| Q5 | 是否批准用 12-24 真实数据跑一次增量验收（写库） | 批准（8 次调用、约 2–6 分钟；只新增 12-24 窗口/事件，先备份） |
| Q6 | 是否移除近 30 天 chips + 按月网格默认展示 | 移除；月历可作为只读概览搬入「历史与数据覆盖」折叠区 |
| Q7 | 是否收敛「历史总结」长条 chips（最多 400 个） | 删除长列表，保留“已生成 N 天”计数；统一用顶部日期条+滚轮 |
| Q8 | 滚轮里缺失/部分日策略 | 部分日可选并标注缺源；缺失日置灰不可选 |
| Q9 | 「最新内容」合并方式 | 方案 a：并入总结卡为可折叠「当日原始条目」 |
| Q10 | 命名与“最新内容→”落点 | 改名「当日原始条目」；按钮改为滚动到总结卡原始条目区 |

---

## 2. 改进清单（按 收益/成本，Top 5）

### 条目 1｜P0｜把重大事件时间线接入每日自动增量（后端调度，收益最高）

- **用户影响**：每天早晨总结之后，时间线自动多出当日事件并归到各主体；不再需要手动跑脚本、不再出现“总结更新了但时间线停在前一天”。
- **证据**：`news_scheduler.py:667-726`（无时间线 job）、`:577-623`（看门狗单飞模式可仿照）、`:626-648`（启动 catch_up）；`news_timeline.py:912-945`（窗口替换）、`:508-516`（哈希）、`:576-606`（skip 判定）、`:959-1009`（失败不改事件）、`:1055-1209`（`run_timeline` 主入口、`_RUN_LOCK` `:190`、预检 `:1102-1117`、连续失败中止 `:1185-1190`）；DB：12-24 事件 0、窗口覆盖 0、总结 09:01 ok；单测 `backend/tests/test_news_timeline.py:775-819`、`:822-869`、`:696-772`；12-24 只读复算 22 候选 / 8 主体 / 8 批（未验证耗时）。
- **建议改动范围（模块/文件级）**
  - `backend/app/services/news_timeline.py`：新增只读 `plan_day(day)` / `status_payload(day, now=None)`（基于 `plan_timeline(day, day)` 的 `planned_calls/entities`、当日 events 数、当日窗口 ok/failed、`latest_data_date`、当前 `_RUN_LOCK` 是否占用）；可选导出 `is_running()`。不新增表。
  - `backend/app/services/news_scheduler.py`：新增常量 `TIMELINE_WATCHDOG_START/END/MINUTES`（09:00–21:00/10 分钟）、纯函数 `timeline_watchdog_decision(now)`（disabled / before_window / sync_running / summary_running / timeline_running / summary_not_ready / done / pending）、runner `run_timeline_watchdog_scheduled(now=None)`（`_TIMELINE_LOCK` 单飞 + 后台 daemon 线程 `news-timeline` 调 `news_timeline.run_timeline(today, today, None, apply=True, retries=1, max_consecutive_failures=3)`；用 `progress` 只写日志）；`_job_specs` 注册 `news_timeline_watchdog`（`CronTrigger(minute="*/10", hour="9-21", timezone=TZ)`，随 `news_summary_enabled` 开关；如 Q4 要手动按钮另加 POST 路径）；`next_run_times`/`scheduler_status` 增 `timeline_watchdog_next_run`；`catch_up` 末尾加一次 `run_timeline_watchdog_scheduled()`（实现启动补建；建议目标日 = 今日若今日总结已 ok，否则最近一个总结已 ok 且时间线未完成的日期（限昨天），确保停机一天也能补）。
  - `backend/app/routers/news.py`：`/news/health` 增 `timeline_watchdog_next_run`；可选 `POST /news/timeline/run`（仿 `news_summary_start` `:246-276`）。
  - `backend/tests/test_news_schedule.py`、`test_news_timeline.py`、`test_news_api.py`：假时钟 + fake LLM 用例（决策状态、job 时段、catch_up、不重复调用、失败重试、12-24 模拟）。
  - 不动 `scripts/news_timeline_build.py`（保持手动同函数入口）。
- **工作量**：**L**（后端调度 + 服务状态函数 + 测试 + 真实数据验收；不含手动按钮）
- **风险与回退**
  - 风险：LLM 超时/本地 CLI 并发（单批 180s 上限；用 `retries=1` 并把构建放后台单飞线程，且 sync/summary 运行中跳过；09:10 起跑与 15:05 刷新相隔足够）；`news_items` 被 15:05 替换导致运行中证据 id 失效 → 该批 failed、下一轮重试（安全）；候选噪声可能产出低质量事件（12-24 候选含“饺子界的苹果”等误命中，需真实跑后抽查）；跨进程 `_RUN_LOCK` 不生效（文档提示手动脚本勿与自动同时跑）。
  - 回退：从 `_job_specs` 去掉 job 即停（重启/设置热应用即可）；不新增表、不改历史事件；若要撤回 12-24 数据：只删 `news_timeline_windows`/`news_timeline_events` 的 `2026-12-24` 行（或恢复运行前 DB 备份）。
- **验收标准（Given/When/Then）**
  1. Given 12-24 今日总结 09:01 已 `llm+ok` 且 12-24 窗口未建，When 看门狗在 09:10 巡检，Then 仅对 8 个有候选主体各调用 1 次 LLM，`news_timeline_events` 出现 `date=2026-12-24` 事件且 `entity` 属于对应主体，`news_timeline_windows` 新增 `(entity, 2026-12-24, 2026-12-24, status=ok)` 至多 8 行；12-23 及以前事件行数与内容不变。
  2. Given 12-24 已建完，When 下一次巡检或再次调用，Then `plan_timeline(12-24,12-24).totals.planned_calls == 0`，不新增任何 LLM 调用，12-24 事件 id 不变。
  3. Given 某主体批失败（模型/校验失败），Then 该主体窗口 `status=failed`、不产生新事件、旧事件不动；下一轮巡检只重试该主体（成功主体 skipped）；21:00 之后不再自动重试。
  4. Given 今日总结为 `waiting_inputs`/未生成，或 `news_sync`/`news_brief`/时间线正在运行，When 看门狗巡检，Then 不调用 LLM 且记录 skip 原因。
  5. Given 后端在 12:00 重启且今日总结 ok、时间线未建，When `catch_up` 执行，Then 10 分钟内（或启动即）补建 12-24；`GET /api/news/timeline/status` 返回 done 且含 `last_built_at`。
- **独立验证步骤**
  1. 注入 fake LLM/假时钟跑新增单测与全量 pytest（基线 854 passed 不得回退），确认 12-24 模拟数据下调用次数=8、重复运行=0、单主体失败后只重试 1 个。
  2. 用户批准后：备份 `valuationos.db` → 执行层用真实数据触发一次 12-24 单日增量（等同看门狗路径）→ 记录调用主体/耗时；只读 SQL：`SELECT entity, COUNT(*) FROM news_timeline_events WHERE date='2026-12-24' GROUP BY entity`、`SELECT * FROM news_timeline_windows WHERE window_to='2026-12-24'`、对比 12-23 之前 `COUNT(*)=1121` 与抽样行哈希不变；再跑一次确认 0 调用。
  3. `curl /api/news/timeline/events?from=2026-12-24&to=2026-12-24` 与 `/api/news/timeline/entities` 核对 12-24 事件与各主体 `latest_date/event_count`；时间线页抽查 12-24 事件与原文一致。
  4. 模拟失败：把一个 12-24 窗口改成 `failed`（测试库/临时库）→ 看门狗只重试该主体（`planned_calls==1`）。

### 条目 2｜P0｜顶部「年月日滚轮」日期选择器 + 按月取数（解除 366 天上限隐患）

- **用户影响**：从页面顶部 3–5 步跳到任意日期（如 2026-05-01、2026-11-11），滚轮/键盘/触屏可用；不再随积累变长；2027-04-23 之后页面也不会因 `/news/days` 超 366 天而坏。
- **证据**：`Intel.tsx:721-935`（日期面板位置与三处长列表）、`:504`、`:776-810`（30 天 chips）、`:838-859`、`:861-919`（月 chip + 日网格，缺失日 disabled `:874`）；`NewsSummaryCard.tsx:112-117, 478-536`（历史总结最多 400 chips）；`Intel.tsx:259-267, 269-271`（全量 `days` 依赖与 `latestDate` 来源）；`news_store.py:852-853`（366 天限制）、`routers/news.py:97`；URL/联动 `Intel.tsx:180-181, 424-429, 502, 275-285, 675-684, 710-719`；依赖清单 `frontend/package.json`（无日期库）。
- **建议改动范围（模块/文件级）**
  - 新增 `frontend/src/components/news/DateWheelPicker.tsx`：三列滚轮（年 / 月 / 日；日列按当月天数、闰年；当前选中居中；`scroll-snap` + 鼠标滚轮 + 触屏 + 键盘 ↑↓/Enter/Escape；点击外部关闭；aria listbox/option；`data-intel-date-wheel-*` 钩子）；格内标状态（齐全/部分缺源/缺失/是否已有总结，可选）；「回到最新」。
  - `frontend/src/pages/Intel.tsx`：顶部（建议在页头搜索下方、状态条上方或状态条内首行）新增日期条：`‹ 前一天｜YYYY-MM-DD 周X ▾（点开滚轮）｜后一天 ›｜回到最新`；`latestDate` 改由 `coverage.last_date`（或 `health.sources[].latest_date`）推导；删除 `days` 全量请求，改为按月请求（滚轮打开某月时 `GET /news/days?from=YYYY-MM-01&to=YYYY-MM-末`，按 `YYYY-MM` 缓存）；`olderDay/newerDay` 在 ≤31 天小窗口里找最近有数据日；移除 `#intel-dates` 面板中的 30 天 chips 与按月网格（按 Q6；月历可只读放进「历史与数据覆盖」折叠区）；保留 `fdate` 归一化与滚到 `#intel-summary`；更新 `IntelLatestPanel` 提示文案（`IntelLatestPanel.tsx:213` 提到“下方日期步进”）。
  - `frontend/src/components/news/NewsSummaryCard.tsx`：按 Q7 收敛历史总结 chips（删除/改“最近 7 天”）。
  - `frontend/src/lib/news.ts`：新增日期工具（当月天数、年月范围内、轮播定位），保留既有 `mmdd/weekdayCn` 等。
  - 后端可**不改**（按月 `days` 复用现接口，≤31 天）；如想更省一次请求可加轻量 `/news/days` 或 calendar 端点（可选）。
- **工作量**：**M**（新组件 ~250 行 + Intel 数据流改写 + 测试；无新依赖）
- **风险与回退**
  - 风险：破坏 `?fdate=` 深链/`fdate` 归一化逻辑；移除旧 DOM 钩子（`data-news-day-chip`/`data-news-day`/`data-news-month`/`data-news-summary-history`/`data-intel-prev-day`/`data-intel-next-day`/`#intel-dates`）导致外部验收脚本需要重写；`days` 拆分后“全量范围文案/有数据天数”需从 `/news/coverage` 取；移动端 375px 弹层溢出。
  - 回退：纯前端改动，回退组件与 `Intel.tsx`/`NewsSummaryCard.tsx` 即可（后端未改）；保留旧 `dist` 备份可快速恢复。
- **验收标准（Given/When/Then）**
  1. Given 打开 `/intel`，When 点顶部日期按钮，Then 弹出年/月/日三列滚轮；年列只含数据覆盖年份、月列 1–12、日列只列当月天数（2 月 28/29 随年切换），滚轮/拖拽/键盘 ↑↓/点击均可选并居中。
  2. Given 滚轮选择 2026-05-01，When 确认，Then URL 变为 `?fdate=2026-05-01`，总结卡显示 05-01“当日未生成总结”，下方当日条目显示 05-01 AI Hot 条目；全过程 ≤4 步、不出现 365 个按钮。
  3. Given 直接访问 `/intel?fdate=2026-11-11`，Then 顶部日期条与滚轮显示 2026-11-11、数据/内容按该日筛选；点「回到最新」清除 `fdate` 并回到最新数据日。
  4. Given 375px 视口，Then 日期条/滚轮不横向溢出、触控可滑动、无 console 报错；缺失日（如 12-03）按 Q8 标注/禁用，部分日标注缺哪源。
  5. Given 数据首末跨度 >366 天（用 fixture 或临时 mock 模拟 2027-04-23 以后），Then 页面仍可加载当月每日状态（不再请求 first→last 全量 `/news/days`），无 400 报错、`latestDate` 正确。
- **独立验证步骤**
  1. Playwright（或人工）在 375px 与桌面：滚轮到 2026-05-01 / 2026-11-11、深链 `?fdate=`、回到最新、前后一天、键盘操作；断言 URL、总结标题日期、当日条目条数、无 console/page error、无横向溢出。
  2. 网络面板/日志确认 `/api/news/days` 请求为“单月窗口”（≤31 天）而非 247 天全量；`latestDate` 来自 `coverage.last_date`。
  3. 用单元测试覆盖年月天数/闰年/范围夹取；`npm run build` 通过且 `package-lock.json` 无新增依赖；外部验收脚本更新钩子后复跑情报台回归、搜索不回归。
- **工作量**：**M**（新组件 ~250 行 + Intel 数据流改写 + 测试；无新依赖）

### 条目 3｜P1｜把「最新内容」并入每日总结卡为「当日原始条目」

- **用户影响**：同一天的总结与原始条目出现在同一张卡里，不再上下两块重复；需要细节时展开 8 条、可切来源、可进阅读器/全量检索。
- **证据**：`IntelLatestPanel.tsx:90-120`（按 `date` 取 feed，合并/单源）、`:18-29`（交错最多 8 条）；`Intel.tsx:710-719`（`date=effectiveDate`）、`:502`；`NewsSummaryCard.tsx:122-142`（同日期总结）；`Intel.tsx:702-705` + `LatestSourceCard.tsx:118-120`（「最新内容 →」滚动 `intel-latest`）；`HomeIntelSection.tsx:20-31`（首页用 `/news/today`，不依赖）；`IntelLatestPanel.tsx:211-222`（“查看全部与搜索 →”跳 `#news-feed`）。
- **建议改动范围（模块/文件级）**
  - `frontend/src/components/news/IntelLatestPanel.tsx`：导出可嵌入版本（去掉外层 `Panel`，保留内部子标题/来源 chips/列表/空态/“查看全部与搜索”，支持 `defaultOpen`；仍用 `id="intel-latest"` 作锚点或由父级提供锚点）。
  - `frontend/src/components/news/NewsSummaryCard.tsx`：新增可选 `dayItemsSlot?: ReactNode`（或直接内嵌），放在正文/数据口径下方；折叠标题「当日原始条目（N 条 · 最多 8 条）」；有总结默认折叠、无总结（含 05-01、12-03）默认展开；用 `<details open={...}>` 保持可访问；保留数据口径行不变。
  - `frontend/src/pages/Intel.tsx`：删除独立 `<IntelLatestPanel …/>`（`:710-719`），改为传入总结卡；`onViewLatest` 改滚到总结卡内条目区（必要时先展开）或 `#intel-summary`；保留 `src` 筛选与 `#news-feed` 逻辑。
  - `frontend/tests`（外部 Playwright）：更新对「最新内容」面板的断言。
- **工作量**：**S/M**（主要是一个组件的“可嵌入化”与总结卡插槽 + 文案/折叠逻辑）
- **风险与回退**
  - 风险：`#intel-latest` 锚点与 `onViewLatest` 失配；总结卡变长后首屏拥挤（用折叠+计数缓解）；旧测试按独立 Panel 标题「最新内容」定位失败。
  - 回退：恢复独立 `IntelLatestPanel` 渲染（组件保留 embed 能力即可），一行 JSX 切回。
- **验收标准（Given/When/Then）**
  1. Given 选中 12-23（有总结），Then 页面不再有独立「最新内容」Panel；总结卡内出现「当日原始条目（8 条）」折叠区，默认折叠；展开后为 AI-HOT/世界新闻交错的 8 条，可切 合并 / AI-HOT / 世界新闻，点条目打开 NewsReader，“查看全部 / 搜索”展开并滚动到 `#news-feed`。
  2. Given 选中 2026-05-01（无总结）或 12-03（缺失日），Then 原始条目区默认展开：05-01 显示 AI Hot 条目；12-03 显示“该日缺失/暂无条目”，不报错。
  3. Given 点击两源最新卡「最新内容 →」，Then 展开并滚动到总结卡内当日原始条目区（无死锚点），不出现 console 错误。
  4. Given 页头搜索输入关键词回车，Then 仍展开并滚动到 `#news-feed`，搜索结果与原先一致（搜索功能零回归）。
- **独立验证步骤**：Playwright 在 12-23、12-24、05-01、12-03 四个日期检查折叠默认态/条数/来源切换/阅读器打开/锚点滚动；断言页面仅一处 `[aria-label="最新内容"]` 文本残留（已改名）；375px 无溢出；截图核对。

### 条目 4｜P1（4a 状态可见）+ P2（4b 手动按钮，可选）｜让时间线自动更新状态可见

- **用户影响**：打开「重大事件时间线」页就知道“今日时间线是否已自动更新/构建中/失败原因/上次构建时间”；不再靠猜。可选按钮可在失败或下午刷新后手动重跑今日。
- **证据**：`routers/news.py:139-169` 仅 entities/events 两个只读接口，无 status；`routers/news.py:198-217` summary status 可作为返回字段风格参照；`news_scheduler.py:857-868` scheduler_status 仅 summary 字段；`IntelTimeline.tsx:191-210` 页头右侧仅主体数/事件数/阈值，无时间线构建状态；`DailyTasksSection.tsx:596-607` 设置页只描述资讯/总结排期；`db.py:420-433` 窗口表可派生状态（无需新表）。
- **建议改动范围（模块/文件级）**
  - 4a（P1）后端：`news_timeline.py` 增 `status_payload(day=None)`；`routers/news.py` 增 `GET /api/news/timeline/status`；`news_scheduler.py` 增 `timeline_watchdog_next_run` 并透出到 health；前端 `frontend/src/lib/news.ts` 增类型；`IntelTimeline.tsx` 顶部状态条（`refetchInterval` 运行/待更新时 15–30s，完成时 120s；构建完成后 `invalidateQueries(["news-timeline-entities"], ["news-timeline-events"])`）；`backend/tests/test_news_api.py`、`test_news_timeline.py` 用例。
  - 4b（P2 可选）：`POST /api/news/timeline/run`（202 + 后台线程；运行中 409；复用 `run_timeline`，`rebuild=0` 默认按哈希增量；只允许今天？建议 `date` 默认今日、历史日期需显式参数与提示）+ `IntelTimeline.tsx` 按钮「立即更新今日时间线」+ 测试。
- **工作量**：4a **S/M**；4b **S–M**（可选）
- **风险与回退**
  - 风险：状态派生若用 `plan_timeline` 需保证只读且耗时低（单日 267 条 × 17 实体，毫秒级）；GET 必须无写操作；轮询频率过高会增加 SQLite 读取（30s 可接受）；4b 手动接口与自动调度并发由 `_RUN_LOCK` 进程内防重、返回 409。
  - 回退：去掉路由/状态条即可；4b 移除 POST 路由不影响 4a。
- **验收标准（Given/When/Then）**
  1. Given 12-24 时间线尚未建，When `GET /api/news/timeline/status`，Then 返回 `state="pending"`（或 `waiting_summary`，视总结状态）、`planned_calls=8`、`events_today=0`，不产生任何写操作/LLM 调用。
  2. Given 12-24 自动构建完成，When 再取 status，Then `state="done"`、`events_today>0`、`last_built_at` 为 12-24 时间戳、`planned_calls=0`、`next_watchdog_run` 存在。
  3. Given 打开 `/intel/timeline`，Then 页头/顶部显示“今日时间线（12-24）：已自动更新 · N 条事件”（或 待更新/构建中/失败：摘要），构建完成后主体 chips 计数与“最新事件日 2026-12-24”自动刷新，无需手动整页刷新。
  4. （4b，若批准）Given 点击「立即更新今日时间线」，Then 返回 202 且按钮/状态显示构建中；重复点击或自动任务进行中返回 409；完成后事件不重复（`UNIQUE(entity,date,title)` 保证）。
- **独立验证步骤**：curl status 在未建/构建中/已完成三个时点核对字段；确认 `GET` 不写库（对比调用前后 DB 行数/`processed_at` 不变）；Playwright 打开时间线页查看状态条与轮询刷新；后端单测覆盖各 state 判定。

### 条目 5｜P2｜文档/设置文案收尾

- **用户影响**：README 与设置页不再出现“时间线 0 条（待构建）”等过期数字，用户能在设置页看到“时间线自动更新”的排期说明。
- **证据**：`README.md:226` 仍写 `news_timeline_events 0 条（待构建）`（现状 1,121 条、窗口 90）；`DailyTasksSection.tsx:596-607` 未提时间线；`scripts/news_timeline_build.py:23-24` 注释有每日增量命令但未提自动调度。
- **建议改动范围**：`README.md`（更新 DB 时点数字为实测值 + 新增“时间线每日自动更新”说明与手动回退命令）、`frontend/src/components/settings/DailyTasksSection.tsx`、`scripts/news_timeline_build.py` 文档字符串；无需改逻辑。
- **工作量**：**S**
- **风险与回退**：纯文案，无风险。
- **验收标准（Given/When/Then）**
  1. Given 读 README，Then 时间线事件数/窗口数与只读 SQL 一致，且写明“每日总结完成后自动增量、失败看门狗重试、手动 `--apply --from D --to D` 回退”。
  2. Given 打开设置页“资讯同步”任务卡，Then 能看到时间线自动更新说明（随每日总结完成后，09:00–21:00 每 10 分钟看门狗）。
  3. Given 运行 `python scripts/news_timeline_build.py --help`，Then 文档字符串含自动调度与手动补跑说明。
- **独立验证步骤**：只读 SQL 对比 README 数字；Playwright 截取设置页卡；`npm run build` 通过。

---

## 3. 本轮不建议做（含原因）

- **不把“15:05 下午刷新后自动重建当日时间线”作为默认**：会每天多约 8 次 LLM 调用、替换当日事件 id；且 09:00 总结本身也不随下午刷新重写，时间线与之同口径更一致（如需“最终版”可后续开关或手动按钮）。
- **不重跑全量 85 批 / 不改写历史 1,121 条事件**：窗口全部 `ok` 会 skip；只有 prompt 版本升级才值得 `--rebuild`。
- **不做时间线的编辑/审核后台、事件类型筛选器、`?entity=未知` 回退修复**：不在本轮反馈内；先把自动更新与可见性做稳（上轮遗留 backlog 保留）。
- **不改搜索**（用户明确没问题）、不改双源同日硬规则、不改每日总结生成逻辑、不补 04-22–07-02 单源日总结、不补 TrendRadar 10-15/12-03 缺口。
- **不引入第三方日期/UI 库**：自建滚轮 ~250 行零依赖即可，避免 bundle 与主题分裂；原生 `<input type="date">` 仅作降级备选。
- **不用“把 `/news/days` 上限放大到 3650 天”替代逻辑改造**：仍会拉全年数据且架构上继续线性增长；应按月取数。
- **不并行跑多主体 LLM 抽取**：本地 Claude CLI 串行更稳，8 批/天规模无需并发；不新增时间线表（状态从 `news_timeline_windows/events` 派生）。
- **不建议直接删除「最新内容」而不给替代**：会丢失快速扫读与来源筛选；方案 a 保留其价值。

---

## 4. 依赖与前置条件

- **用户拍板**：Q1–Q10（尤其 Q6/Q7/Q9 决定前端结构；Q1/Q2/Q4 决定自动化范围；Q5 决定是否写库验收）。
- **真实 12-24 增量验收（写操作）需另行批准**：预计 8 次 LLM 调用、约 2–6 分钟；仅新增 12-24 的 `news_timeline_windows/events`，不改 12-23 及以前；执行前备份 DB；模型预检 `news_brief.model_preflight()` 须通过。
- **服务重启**：新 job/状态接口/前端 dist 生效需要重启后端（当前 0.7.0 运行中；`news_summary_runs` 无 running）。**276 项未提交改动必须保留，不得回滚**。
- **测试/构建基线**：pytest 854 passed；前端 `PATH` 加 node 后 `npm.cmd run build`；外部 Playwright 验收脚本若引用旧日期钩子/「最新内容」面板需同步更新（仓内未找到脚本，**未验证**）。
- **数据事实前提**：`/api/news/coverage` 现 last_date=2026-12-24（aihot 247 天、trendradar 173/175，缺 10-15/12-03）；12-24 总结 ok；12-24 时间线 0；全量 `days` 当前 247 天未触发 366 上限，但应在本轮修掉（2027-04-23 起必坏）。
- **顺序依赖**：条目 1（后端）与条目 4a（状态 API/状态条）同批，验收“自动更新”必须依赖状态可见；条目 2 与条目 3 都改 `Intel.tsx`/`NewsSummaryCard.tsx`，必须串行；条目 2 的按月取数改造不依赖后端改动；条目 5 随最后一批。

---

## 5. 推荐执行批次（收益/成本排序）

| 批次 | 内容 | 理由 | 依赖/并行 |
|---|---|---|---|
| **批次 1（P0，后端自动化）** | 条目 1（时间线看门狗 job + 决策 + `catch_up` + 测试）+ 条目 4a（`GET /api/news/timeline/status` + health 字段） | 用户第一问是“是否已自动化”的信任问题；收益最高、代码集中在后端、可独立验收；12-24 只有 8 批/8 次调用，成本可控。 | 需用户批 Q1–Q3、Q5；完成后由执行层在用户批准下真实跑一次 12-24 增量并做 DB/API 验收；重启服务生效。 |
| **批次 2（P0，前端日期选择器）** | 条目 2（顶部日期条 + 年月日滚轮 + 按月取数解除 366 天隐患；按 Q6/Q7/Q8 移除长列表/收敛历史总结 chips） | 用户第二问，交互改善最直观，且顺手修复 2027-04-23 必现的 366 天故障；与批次 1 文件不重叠，可与批次 1 并行或紧随其后。 | 需 Q6–Q8；与条目 3 串行（都改 Intel.tsx）。 |
| **批次 3（P1/P2，内容合并与可见性收尾）** | 条目 3（合并「最新内容」进总结卡）+ 条目 4b（时间线页状态条；若 Q4 批准再加「立即更新」按钮/POST）+ 条目 5（README/设置页/脚本注释） | 收益明确但结构依赖批次 2 完成后的 `Intel.tsx` 形态；状态条让批次 1 的自动化“看得见”；文档收尾成本极小。 | 需 Q4、Q9、Q10；批次 2 之后做。 |

- 每批结束跑全量 pytest + 前端构建 + 独立验收（含 375px/键盘/深链/搜索回归）；真实写库（12-24 时间线）只在用户明确批准后由执行层执行，并先备份。
- 粗估总工作量：条目 1（L）+ 条目 2（M）+ 条目 3（S/M）+ 条目 4（S/M）+ 条目 5（S）≈ 2–3 个执行批；其中只有条目 1 涉及新调度与一次真实 LLM 验收，其余为纯前端/只读接口/文档。
- 拿不到或未验证项：12-24 真实增量耗时与事件质量（未调用 LLM/写库）；外部 Playwright 脚本是否引用旧钩子（仓内未找到脚本）；`plan_timeline` 12-24 只读复算与脚本 `--dry-run` 的逐项一致性（按源码等价逻辑复算，未直接运行脚本以避免 `db.init_db()` 写操作）。
