# 03 · 独立测试验收报告：时间线自动更新 / 日期滚轮 / 「最新内容」合并（2026-12-24）

## 第 1 部分 · 首轮独立验收（VERDICT: FAIL — 仅 1 个 P1 前端状态缺陷）

> 角色：独立测试经理（只读代码 + 运行测试/页面验证；未编辑源码、未写业务数据、未提交 git、未调用任何写接口/LLM）。
> 验证时点：2026-12-24 11:37–11:46（Asia/Shanghai）。服务全程未重启（uvicorn PID 30228/6264，创建于 11:14:15，验证结束后不变）。
> 截图保存在 `C:\Users\Administrator\AppData\Local\Temp\vos-verify-r2-*.png`。

### 总结论

**FAIL（仅 1 个 P1 级前端状态缺陷，其余全部通过）**

- 条目 1（后端时间线自动增量 + 状态 API，P0）：全部 PASS，真实数据、备份对比、状态接口、幂等 tick、路由只读性均独立复核通过。
- 条目 2（顶部日期条 + 年月日滚轮 + 按月取数，P0）：全部 PASS（含 435 天 mock 验证 366 天上限隐患已修）。
- 条目 3（「最新内容」并入总结卡，P1）：**FAIL（仅 AC2「无总结默认展开」在“切换日期”路径下失效）**；条数/折叠/来源切换/阅读器/「查看全部」/「最新内容 →」/搜索/375px 均 PASS。
- 条目 4（时间线状态条，P1）：全部 PASS。
- 条目 5（README/设置/脚本帮助文案，P2）：PASS（脚本文件为未跟踪文件，git diff 无法提供基线，如实说明）。
- 回归：pytest **867 passed**；前端构建复现同一产物哈希；旧页面 7 个全部无报错/无溢出；DB 全程无变化；git 仍 276 项。

---

### 一、独立复验记录（逐项证据）

#### 后端全量测试 → PASS
- `cd backend && .venv/Scripts/python.exe -m pytest -q` → `867 passed, 1 warning in 51.23s`。

#### 新增用例存在性（13 个）→ PASS
- `test_news_schedule.py` +6（`test_timeline_watchdog_constants_next_run_and_job_specs`、`..._decision_states`、`..._runner_params_single_flight_and_retry`、`test_catch_up_triggers_timeline_watchdog_when_pending`、`..._skips_outside_window_done_or_no_summary`、`..._scheduler_status_includes_timeline_fields`）。
- `test_news_timeline.py` +5（`test_plan_day_pending_read_only_and_no_candidate_entities_ignored`、`..._failed_window_is_pending_with_error`、`..._ok_window_done_even_when_candidate_hash_changes_q2`、`test_plan_day_status_running_disabled_no_candidates_and_invalid`、`test_api_timeline_status_read_only_and_fields`）。
- `test_news_api.py` +2（`test_health_exposes_timeline_watchdog_fields`、`test_timeline_status_contract_read_only_and_invalid_day`）。

#### 调度器源码语义（条目 1）→ PASS
- `TIMELINE_WATCHDOG_START/END = news_timeline.WATCHDOG_START/END`（9:00/21:00），`TIMELINE_WATCHDOG_CRON = "*/10 9-21 * * *"`。
- `timeline_watchdog_decision` 顺序：`disabled → before_window → after_window(>=21:00) → sync_running → summary_running → timeline_running → summary_not_ready(mode=llm 且 status∈ok/degraded) → done(plan_day 无 pending) → pending`。
- `run_timeline_watchdog_scheduled`：`_TIMELINE_LOCK` 单飞 → daemon 线程 `news-timeline` → `run_timeline(day, day, entities, apply=True, rebuild=False, retries=1, max_consecutive_failures=3, progress=日志)`。
- `_job_specs`：`news_timeline_watchdog` 仅在 `news_summary_enabled` 下注册（不受 `news_summary_watchdog_enabled` 控制，与执行记录一致）。
- `catch_up` 末尾调用一次看门狗；`plan_day` 只读且不看候选哈希（Q2 语义）。

#### 12-24 真实增量数据 → PASS
- events 总 **1,126**；`date='2026-12-24'` **5 条**：nvidia 2（1185 英伟达2026年投资至少700亿美元；1186 SpaceX成英伟达最大客户）、openai 1（1183 联邦机构限制模型智能上限）、deepseek 1（1187 DeepSeek将向普通用户收费）、anthropic 1（1184 METR报告…数万智能体）；`date<='2026-12-23'` = 1,121。
- 逐条 evidence 存在且标题与证据一致；全库 1,126 条 `missing_evidence=0`、`date!=min(evidence_date)=0`；噪声词（饺子/知识禁运/大肥鱼/猪肉）在 12-24 事件中出现 = False。
- windows 总 **98** 全 ok；`window_to='2026-12-24'` 8 行：anthropic(8→1)、apple(1→0)、deepseek(2→1)、hunyuan(1→0)、meta(1→0)、nvidia(5→2)、openai(3→1)、qwen(1→0)。

#### 与备份对比（历史数据未被改写）→ PASS
- 备份 `valuationos.db.bak-20261224-111409*` 存在（integrity ok）；备份 events 1,121 / windows 90。
- `date<='2026-12-23'` events 1121/1121 hash equal；`window_to<='2026-12-23'` windows 90/90 hash equal；entities 17 行一致。

#### `GET /api/news/timeline/status` → PASS
- 默认：`state=done, planned_calls=0, events_today=5, windows_ok=8, last_built_at=2026-12-24T11:15:00+08:00, next_watchdog_run=2026-12-24T11:40:00+08:00, scheduler_running=true, summary={present:true, mode:llm, status:ok, ready:true}`。
- `?day=2026-12-23` → 200 `state=pending, planned_calls=11`（不 500；见风险 1）；`?day=bad` → 422；`?day=2026-12-25` → 200 `no_candidates`。

#### 只读性 + 接口计数 → PASS
- 6 张表连续 15 次 GET 前后整表 SHA-256 一致（`DB_SNAPSHOT_IDENTICAL`）。
- `/api/news/health` 含 `timeline_watchdog_next_run`、`timeline_running=false`；`/timeline/events?from=2026-12-24&to=2026-12-24` total 5；`/timeline/entities` 计数：openai 255、anthropic 210、nvidia 110、deepseek 37（latest_date 均 2026-12-24），google 129、microsoft 63、qwen 52、meta 50、xai 38、apple 37、doubao 29、kimi 29、hunyuan 26、ascend 20、amazon 18、minimax 16、amd 7。
- `POST /api/news/timeline/run` → 405（Q4 只读；无 POST 路由）。

#### 幂等（真实时钟 tick + 决策函数）→ PASS
- 服务日志：11:14:17 启动 catch_up 触发构建；8 批 11:14:22→11:15:00 全 ok（`events=5`）；**11:20、11:30、11:40 三次 tick 仅 executed successfully，无触发无写入**。
- 决策函数（真实数据副本）：08:30/08:59 → `before_window`；09:00/11:41/15:06/20:59 → `done, planned_calls=0`（15:06 也 done → Q2 不重建）；21:00/21:05/23:00 → `after_window`。

#### 前端构建 + 产物哈希 → PASS
- `tsc --noEmit && vite build` 成功；`index-DjhOjvBp.css` / `index-kbZ6-fk0.js`（首轮时点）；重跑 sha256 与构建前一致。

#### 源码审查（条目 2 / 3 / 4）→ PASS
- 见条目细节：`Intel.tsx` 已删全量 `/news/days`、`latestDate` 来自 coverage、顶部日期条、`#intel-dates`/30 天 chips 移除、只读月历折叠；`DateWheelPicker.tsx` 三列滚轮/闰年/Q8 语义；`NewsSummaryCard.tsx` `limit=1`、`<details id="intel-latest" open={dayItemsExpanded}>`、默认值 `!loading && !summary && !dateError && !latestQ.isError`、`data-news-summary-history-count`；`IntelLatestPanel.tsx` 可嵌入；`IntelTimeline.tsx` 状态条/invalidate/轮询；`lib/news.ts` TimelineStatus 类型。

#### Playwright `/intel` 桌面 → PASS（26/26）
- 旧钩子 0 命中；「已生成 173 天」；顶部日期条含 `2026-12-24 周四`；「最新内容」全文仅 2 个按钮；12-24 `#intel-latest` 默认折叠、展开 8 条、来源切换 `src` 同步、NewsReader、查看全部→`#news-feed`；「最新内容 →」展开+滚动；搜索 Anthropic 580 == API；深链 `?fdate=2026-11-11&src=aihot` 正常；暗色可读；`/api/news/days` 请求全部 30/31 天。

#### Playwright 日期滚轮与日期导航（条目 2）→ PASS
- 滚轮 `role=dialog`；年列 [2026]、月 12、12 月 31 日；打开定位居中 0.0px；12-03 partial、12-24 complete；2 月 28、4 月 30；04-01 out-of-range 禁用；04-22 前一天禁用、12-24 后一天禁用；12-01→11-30 跨月；选 05-01 3 步、`?fdate=2026-05-01`、`#intel-latest` 默认展开 5 条 AI-HOT + 缺世界新闻；深链 11-11 与回到最新；12-03 默认展开；键盘 ↑↓/Enter/Esc/Shift+Tab；鼠标滚动改变待选；点外部关闭。

#### 366 天隐患修复（435 天 mock）→ PASS
- `GET /api/news/days?from=2026-04-22&to=2027-06-30` → 400（原隐患确认）；mock `coverage.last_date=2027-06-30` 后页面正常、`latestDate=2027-06-30`、所有 `/news/days` 请求 30/31 天、无 4xx、年列 [2026, 2027]、缺失日置灰。

#### Playwright 375px → PARTIAL（触发条目 3 缺陷）
- 布局/滚动/滚轮弹层适配 PASS；但流程触发 F1（见失败项）。

#### Playwright `/intel/timeline` 状态条与交互（条目 4）→ PASS
- `data-timeline-status-state="done"`；文案含「已自动更新 · 5 条事件 · 11:15 更新」+「看门狗 09:00–21:00 每 10 分钟巡检；下次 11:50」；状态条内 button 数 0；全页无非 GET；切主体/全部事件/「查看当日日报」正常；暗色可读。

#### 设置页 + 脚本 --help + README 数字（条目 5）→ PASS
- `/settings` 含「时间线随每日总结完成后自动增量（09:00–21:00 每 10 分钟看门狗…）」；`--help` 含自动调度说明（无写库）；`db_size_report.py`（11:39）与 README（2026-12-24）一致：DB 24.95 MiB、WAL 3.96 MiB、35 表、news_items 16,198（核心 15,953）、news_digests 470、news_summaries 173、timeline events 1,126、windows 98、entities 17、aihot 247 天/trendradar 173 天；备份 8 份；WAL/备份总量时点差异见风险。

#### 旧页面回归 + 状态 → PASS
- `/`、`/research`、`/reports`、`/tracking`、`/leek`、`/dividend`、`/settings` 全 200、无溢出、无 pageerror/console error/失败请求；`/api/health` 200；uvicorn PID 30228/6264 不变；git 276；无遗留 headless 进程。

---

### 二、验收标准逐条（首轮）

| 编号 | 条目 | 结果 | 关键证据 |
|---|---|---|---|
| 条目 1（P0 后端自动增量） | AC1–AC5 | **PASS** | 867 passed；决策/单飞/参数/注册/catch_up 逐行核对；12-24 事件 5 条、8 窗口 ok、证据 100% 命中且 date=最早证据日；历史与备份 hash 相同；status done/events 5/11:15；三次 tick 无触发无写入；无 POST 路由（405） |
| 条目 2（P0 日期选择器） | AC1–AC5 | **PASS** | 滚轮结构/闰年/键盘/滚轮/外部点击；05-01 3 步；11-11 深链；前后一天跨月与首末禁用；12-03 partial 可选；375 无溢出；`/news/days` 仅 30/31 天，435 天 mock 无 400；旧钩子移除；搜索 580 == API |
| 条目 3（P1 合并） | AC1, AC3, AC4, 375, 文案 | **PASS** | 无独立 Panel；12-24 默认折叠/展开 8 条/来源切换/NewsReader/查看全部→`#news-feed`；「最新内容 →」展开+滚动；搜索 580 |
| 条目 3 | **AC2「无总结默认展开」** | **FAIL（部分路径）** | 直接加载/深链 PASS；**「已展开 → 切换/前后一天到无总结日」保持折叠**（见下） |
| 条目 4（P1 状态条） | AC1–AC3（4b 不做） | **PASS** | 1280/375 状态条 done 文案；无按钮、无非 GET；切主体/全部事件/查看当日日报通过；暗色可读 |
| 条目 5（P2 文案） | AC1–AC3 | **PASS** | README 数字与 `db_size_report.py` 一致；设置页文案；`--help` 含自动调度 |

### 三、失败项（首轮）

#### F1（P1 前端状态缺陷）：「当日原始条目」在“已展开→切换日期”后不再按无总结默认展开

- **最小复现步骤（桌面 1280；375 流程与独立桌面复现均验证两次）**
  1. 打开 `/intel`（12-24，有总结，`#intel-latest` 默认折叠）。
  2. 点击「当日原始条目」展开（`open=true`）。
  3. 点顶部日期条 → 滚轮选 5 月 → 日列点 1 日 → `/intel?fdate=2026-05-01`。
  4. 等页面加载完成（总结卡显示「当日未生成总结」）。
- **实际**：`#intel-latest` 仍折叠（`el.open === false`、`data-intel-latest-open="0"`）；5 条 AI-HOT 在 DOM 但不可见（截图 `vos-verify-r2-repro-collapse-0501.png`、`vos-verify-r2-intel-375-0501.png`）。
- **期望**：Q9/PM 条目 3 AC2「无总结日默认展开」。
- **同类变体**：深链 `?fdate=2026-05-01`（默认展开）→「前一天」→ 04-30 → 变折叠；12-24 展开 → 滚轮选 12-03 → 变折叠。对照组（未展开下选 05-01、深链直接打开 05-01）PASS。
- **可能原因（仅定位）**：`NewsSummaryCard.tsx` 受控 `<details open={dayItemsExpanded} onToggle={(e)=>setDayItemsOpen(e.currentTarget.open)}>`；切换日期加载瞬间 prop true→false 触发原生 toggle → `onToggle` 写成显式 `false` → 数据就绪后 `dayItemsOpen ?? dayItemsDefaultOpen` 仍 false。
- **影响**：仅影响无总结/缺失日原始条目默认展开体验；数据、条数、来源切换、阅读器、锚点、搜索不受影响；可手动点开绕过。

### 四、风险与观察（首轮，非失败）

1. `GET /api/news/timeline/status?day=<历史日>` 对 12-23 返回 `pending, planned_calls=11`（`plan_day` 只认单日窗口 `(D,D)`，历史多天窗口产物不算）——与看门狗仅当日设计一致；若当“任意历史日完成度”用会误读，建议文档注明。
2. `daily_picks` 归档仍为跨度请求（冻结 53 天、默认折叠不请求，不会触发 366 限制）。
3. `scripts/news_timeline_build.py` 为未跟踪文件，git diff 无法证明仅 docstring 变动；已通读全文。
4. README 备份总量为时点值（8 份/158.34 MiB 口径差异）；WAL 3.83→3.96 MiB 属运行期正常变化。
5. 当前数据无“完全缺失日”样本（AI Hot 247/247 全覆盖；12-03/10-15 为 partial）；`missing` 状态只在 366 mock 中出现。
6. 既有现象保留：无总结日 1 条 `summary/<date>` 404 resource console；Vite chunk 警告。
7. 真实失败重试仅单测覆盖；状态条 mock 全状态未逐一重放（文案映射/轮询/invalidate 已源码+单测+真实 done 核对）。

### 五、测试过程对服务/构建的影响（首轮）

- 后端未重启；PID 30228/6264 不变；唯一非 GET 为 `POST /api/news/timeline/run`（405）；11:40 tick 正常执行（无写入）。
- 6 张新闻表 hash 快照前后一致；pytest 用临时库。
- `npm.cmd run build` 重跑：产物与哈希与执行记录一致（首轮时点 `index-kbZ6-fk0.js` / `index-DjhOjvBp.css`）。
- 临时脚本/DB 副本/快照已清理；截图留 `%TEMP%`；无遗留 headless 进程。

### 六、截图路径清单（首轮，`C:\Users\Administrator\AppData\Local\Temp\`）

- `vos-verify-r2-intel-1280-default.png`、`-0501.png`、`-1111.png`、`-1203.png`、`-0422.png`、`-expanded-feed.png`、`-onviewlatest.png`、`-search-anthropic.png`、`-dark.png`、`-mock-2027.png`
- `vos-verify-r2-wheel-1280-open.png`、`vos-verify-r2-wheel-375-open.png`
- `vos-verify-r2-intel-375-default.png`、`-expanded.png`、`-0501.png`
- `vos-verify-r2-timeline-1280.png`、`-1280-dark.png`、`-375.png`
- `vos-verify-r2-settings-1280.png`、`-375.png`
- `vos-verify-r2-repro-collapse-0501.png`（F1 缺陷现场）

### 七、真实性核对（首轮）

- 执行摘要的命令与结果均可复现：867 passed、构建哈希、PID、11:15 构建 8 批/5 事件、备份、1,126 events/98 windows、q=Anthropic 580、entities 计数、status 字段、`--help`、README 数字（除备份总量口径小差异）。
- 未发现数据造假、越权写入或矛盾；唯一未完全兑现的产品行为是 F1（执行层 78/78 未覆盖“已展开→切日期”交叉路径，属覆盖遗漏）。

**VERDICT: FAIL**（首轮）

---

## 第 2 部分 · F1 修复独立复验（VERDICT: PASS）

> 复验时间：2026-12-24 11:49–11:54（北京时间）。测试经理独立编写 `%TEMP%\vos-verify-f1-indep.py`（Python Playwright 1.65.2 + 内置 Chromium headless 1255）重放全部路径 + 5 个对抗性探针，共 76 + 11 = **87 条断言，0 失败**。

### 总结论

**PASS** — F1 修复经源码审查、独立构建、独立 Playwright 全路径重放（含对抗性探针）与后端全量回归验证，全部通过；未发现回归。

### 修复内容（执行层声明，测试经理独立核实）

- 仅改 `frontend/src/components/news/NewsSummaryCard.tsx`（约 10 行）：新增 `dayItemsExpandedRef`（渲染期同步持有受控 `dayItemsExpanded`）；`onToggle` 中 `next = e.currentTarget.open` 与 ref 比较：相等则忽略（程序化 toggle），不等才 `setDayItemsOpen(next)`（用户操作）。`displayDate` 变化重置 `dayItemsOpen=null`、`expandDayItemsSignal` 强制展开、默认值逻辑不变。
- 新构建产物：**`index-CcKeFPip.js`** / `index-DjhOjvBp.css`（`index-kbZ6-fk0.js` 已被替换为 404；线上 `/` 引用新 hash；JS sha256 `e9a12492…` 构建前后与服务端一致）。

### 复验结果

| 路径 | 结果 | 证据摘要 |
|---|---|---|
| 源码审查 | PASS | ref 守卫成立（实时 DOM open 与受控值比较）；原根因路径被切断；既有行为保留；修改范围仅 NewsSummaryCard.tsx |
| 构建 | PASS | tsc+vite 成功；构建前/后/服务端哈希字节级一致；旧 hash 404 |
| A：12-24 展开 → 滚轮选 05-01 → 前一天 04-30 | PASS | 05-01 `open=true/attr=1`、5 条 AI-HOT、缺世界新闻、未生成总结提示；04-30 仍 `open=true` |
| B：12-24 展开 → 滚轮选 12-03 | PASS | `open=true/attr=1`、5 条 AI-HOT、无 pageerror |
| C：12-24 默认折叠；未展开下选 05-01 | PASS | 初始 `open=false`；切换后 `open=true/attr=1`、5 条 AI-HOT |
| D：深链 `/intel?fdate=2026-05-01` → 回到最新 | PASS | 深链默认展开；回到 12-24 `open=false`（有总结） |
| E：同日手动展开/收起/再展开（跨轮询 11s）→ 查看全部 | PASS | 收起态跨 ~10s 状态轮询持久；再展开持久；`#news-feed` 展开并滚动到顶（0px）、`#intel-latest` 保持展开 |
| F：两源卡「最新内容 →」 | PASS | 展开+滚动（top=16）、`src=aihot/trendradar` 同步、8 条对应源 |
| G：页头搜索 Anthropic | PASS | `#news-feed` total 580 == API 580（437+143） |
| H：回归 | PASS | 8 条交错/来源切换/NewsReader/合并恢复；`/intel/timeline` 状态条 done；`/settings` 正常 |
| 375px 路径 A | PASS | 05-01 `open=true`；`docW=375=winW` 无横向溢出；无 pageerror |
| P1 快速连点 | PASS | 40ms × 4 次点击 DOM/attr/label 一致 |
| P2 慢响应 1.5s | PASS | 延迟 summary 404 后最终 `open=true`、5 条 |
| P3 多轮循环 | PASS | 12-24 展开→05-01 展开→回到最新折叠；→12-03 展开→回到最新折叠 |
| P4 越界深链 `?fdate=2026-04-21` | PASS | 不崩溃、默认展开、显示“缺失 · 该日上游未产出”空态（既有边界） |
| P5 延迟 700ms 灵敏度探针 | PASS | 观测到中间折叠态（加载瞬间 true→false→true）后最终 `open=true`；随后用户手动收起/展开正常 → 证明命中原缺陷触发条件且修复有效 |
| 后端全量 pytest | PASS | **867 passed, 1 warning**（53.72s） |
| 状态/只读 | PASS | health 200 v0.7.0；PID 30228/6264 未变；git 276 前后一致；`news_timeline_events=1126`、`news_summaries=173`、`news_digests=470`、`news_items=16198` 前后一致；无 headless 残留 |

### 失败项

**无。**

### 风险与遗漏（复验观察项，均非 F1 缺陷）

1. 慢网下切到无总结日存在瞬态折叠窗口（约 0.6s，`dayItemsDefaultOpen = !loading && …` 设计使然；最终态正确）；如想消除闪烁可在 loading 期间保持上次默认值（可选优化）。
2. 无总结日 summary 的 404 在深链场景可能出现 2 次（只读 GET，既有行为）。
3. 越界深链 `?fdate=2026-04-21` 不崩溃、默认展开、0 条空态（既有边界）。
4. 守卫机制前提：如未来有代码绕过 React 直接改 `details.open` 会被误判为用户操作（当前无此路径）。
5. 首轮其余 PASS 项仅回归抽查（timeline done、滚轮选择、文案均正常），未全量重验。

### 对服务/构建的影响（复验）

- 未重启后端；仅只读 GET/Playwright；`npm.cmd run build` 复跑（产物 sha256 与构建前/执行层一致，tsc 通过）；未改源码/数据/git。

### 截图（`C:\Users\Administrator\AppData\Local\Temp\vos-verify-f1-*.png`，17 张）

A-12-24-default / A-12-24-expanded / A-05-01-open / A-04-30-open / B-12-03-open / D-0501-deeplink / D-back-latest / E-view-all / F-view-latest-aihot / F-view-latest-trendradar / G-search / H-reader / H-timeline / H-settings / 375-A-05-01-open / P2-slow-0501 / P5-latency-0501。

**VERDICT: PASS**（F1 修复复验通过；本轮最终结论 PASS；最终前端产物 `index-CcKeFPip.js` / `index-DjhOjvBp.css`）

