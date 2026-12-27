# 04 · 产品反馈：时间线每日自动更新、年月日滚轮日期选择、「最新内容」合并（2026-12-24）

## 一句话结论

用户 3 组反馈全部落地并最终**独立验收 PASS**：① 时间线已接入**每日自动增量**（每天 09:00–21:00 每 10 分钟 + 启动补跑的看门狗；今日 12-24 总结 09:01 `ok` 后，11:14 启动补跑自动构建 → 5 条事件、8 个主体窗口 `ok`，11:20/11:30/11:40 三次 tick 幂等跳过）；② 日期选择改为**顶部日期条 + 年月日三列滚轮 + 按月取数**（顺手修掉 2027-04-23 起 `/news/days` 366 天必 400 的隐患）；③「最新内容」**并入每日总结卡**为可折叠「当日原始条目」（有总结折叠、无总结展开）；时间线页加只读状态条；搜索按用户意见未动。首轮验收仅 1 个 P1 前端折叠状态缺陷（F1），已最小修复并复验 PASS。

## 做了什么（对应 PM 条目）

1. **P0 时间线每日自动增量（条目 1）**：`news_scheduler.py` 新增 `news_timeline_watchdog`（Cron `*/10 9-21` + 启动 `catch_up`）；决策门槛=今日总结 `llm ok/degraded`；只对当日有候选且未建/失败的主体调用 `run_timeline(D,D)`（`rebuild=False`、`retries=1`、连续失败 3 批中止、21:00 截止、后台单飞线程）；**Q2：已 ok 主体即使 15:05 候选哈希变化不重建**（`plan_day` 按“无 ok 窗口”判定，不看哈希）；失败只重试失败主体。`news_timeline.py` 增只读 `plan_day/status_payload/is_running`。测试 +13 → 全量 **867 passed**。
2. **P0 日期选择器（条目 2）**：新增 `DateWheelPicker.tsx`（年/月/日三列滚轮，日列随当月天数/闰年；滚轮/拖拽/触屏/键盘/点击；部分日可选标缺源、缺失日与范围外置灰）；`Intel.tsx` 顶部日期条 `‹ 前一天｜YYYY-MM-DD 周X ▾｜后一天 ›｜回到最新`；删除 first→last 全量 `/news/days`，改为按 `YYYY-MM` 按月取数（≤31 天、缓存），`latestDate` 来自 `coverage.last_date`；移除 30 天 chips 与按月网格默认展示（只读月历移入「历史与数据覆盖」折叠区）；`NewsSummaryCard` 删除历史总结长条 chips（`limit=1`），保留「已生成 173 天」。
3. **P1 「最新内容」合并（条目 3）**：`IntelLatestPanel` 改为可嵌入；`NewsSummaryCard` 内新增可折叠「当日原始条目（最多 8 条 · 合并/AI-HOT/世界新闻）」，**有总结默认折叠、无总结默认展开**；删除独立卡；保留来源筛选/NewsReader/「查看全部 / 搜索」→ `#news-feed`；两源最新卡「最新内容 →」改为展开并滚到该区；命名「当日原始条目」。
4. **P1 时间线只读状态条（条目 4a）**：`GET /api/news/timeline/status`（只读；`state/planned_calls/entities_pending/events_today/windows_ok/last_built_at/last_error/next_watchdog_run/summary/...`）；`/api/news/health` 增 `timeline_watchdog_next_run`/`timeline_running`；时间线页顶部状态条（done/pending/running/waiting_summary/failed/no_candidates/disabled/before_window/after_window 文案；20s/120s 轮询；非 done→done 自动刷新主体与事件）；**无按钮/POST**（Q4）。
5. **P2 文案收尾（条目 5）**：README 数字更新至 2026-12-24 实测 + 新增「时间线每日自动更新」段 + 端点清单；设置页资讯卡补时间线自动增量说明；`news_timeline_build.py` docstring/`--help` 补自动调度与手动补跑说明。
6. **12-24 真实增量（Q5 批准）**：DB 备份 `valuationos.db.bak-20261224-111409*`；重启后 `catch_up` 看门狗自动触发：8 批约 43 秒全 ok → **5 条事件**（nvidia 2、anthropic 1、deepseek 1、openai 1），8 个窗口 `(entity, 2026-12-24, 2026-12-24, ok)`；12-23 及以前 1,121 事件/90 窗口与备份逐内容哈希一致；证据 100% 命中、日期=最早证据日、无噪声误入；11:20/11:30/11:40 tick 幂等无调用。
7. **F1 修复**：首轮验收发现「已展开→切日期到无总结日仍折叠」P1 缺陷；执行层仅改 `NewsSummaryCard.tsx` ~10 行（`dayItemsExpandedRef` 守卫 `onToggle`）→ 新产物 `index-CcKeFPip.js`；测试经理独立复验 PASS（87 断言 0 失败）。

## 验证结果

- **测试经理结论：PASS**（首轮 FAIL 仅 F1 → 修复 → 复现复验 PASS；详 `03-test-report.md` 两部分）。
- 全量 pytest **867 passed**（854 基线 +13）；前端构建成功，最终产物 **`index-CcKeFPip.js` / `index-DjhOjvBp.css`**（构建前/后/服务端 sha256 一致；旧 `index-kbZ6-fk0.js` 404）。
- 首轮通过项（均独立复验）：自动化/status/幂等/只读（6 张表 hash 前后一致）；滚轮结构/选 05-01 3 步/深链/前后一天跨月/范围外禁用/键盘；**435 天 mock 无 400、全部 `/news/days` 请求 30–31 天**；合并结构/折叠/来源/阅读器/搜索 580==API；时间线状态条 done；设置页/`--help`/README 数字；7 个旧页面回归无错无溢出。
- F1 复验：路径 A（12-24 展开→05-01 `open=true`→04-30 仍展开）、B（→12-03 展开）、C/D 对照、E（跨 11s 轮询状态持久）、F/G/H 回归、375px 无溢出、P1–P5 对抗探针（700ms 延迟命中中间折叠态后最终展开）全 PASS。
- **失败项**：无（F1 已修复并复验）。
- **观察项（非阻塞）**：慢网下切无总结日有约 0.6s 瞬态折叠（设计使然，最终态正确；可选优化）；`/api/news/timeline/status?day=历史日`（如 12-23）返回 `pending`（`plan_day` 只认单日窗口，供当日看门狗用；建议文档注明）；无总结日 summary 404 偶发 2 次（只读 GET、既有）；`daily_picks` 归档仍为固定 53 天跨度请求（默认折叠不请求、不增长）；README 备份总量/WAL 为时点值。

## 指标/变化

- 测试：854 → **867 passed**；构建：`index-BfMnNIvD.js` → 最终 **`index-CcKeFPip.js`**（CSS `index-DjhOjvBp.css`）。
- 时间线：events 1,121 → **1,126**（12-24 +5：nvidia 2、anthropic 1、deepseek 1、openai 1）；windows 90 → **98**；自动化：12-24 看门狗 8 批 / 43 秒 / 0 失败；11:20/11:30/11:40 tick 0 调用；entities：openai 255、anthropic 210、nvidia 110、deepseek 37（latest_date=2026-12-24）。
- 数据：`news_summaries` 173、`news_digests` 470、`news_items` 16,198；DB 24.95 MiB（+WAL 3.96 MiB）。
- 日期控件：`/intel` 首屏不再渲染 30 天 chips / 月网格 / 400 个历史 chips；任一年月日 ≤4 步直达；`/news/days` 最大请求跨度 31 天（原 247 天全量，2027-04-23 起必 400）。
- 合并：`/intel` 独立「最新内容」卡移除（可见「最新内容」仅两源卡 2 个按钮）；`q=Anthropic` 580（API 一致；较上轮 571 为 12-24 新数据）。

## 遗留与下一轮建议

- （小）可选优化：无总结日切换瞬间的 0.6s 折叠闪烁（loading 期间保持上次默认值即可消除）。
- （小）文档注明 `/api/news/timeline/status?day=<历史日>` 语义（只反映看门狗的“单日窗口”口径，不代表历史多天窗口构建完成度）。
- 时间线看门狗跟随 `news_summary_enabled`（不受 `news_summary_watchdog_enabled` 控制）；启动补跑目前只补“今日”（未做昨日兜底目标日）——若希望停机多日后自动补昨日可下轮加。
- 上轮遗留未动：事件类型筛选器、`?entity=未知` 回退首个主体的空态、04-22–07-02 单源总结（按决策不做）、TrendRadar 10-15/12-03 真缺口。
- 其它 backlog：服务器 24/7 常驻、微信/QQ 通知、Tauri 安装包。

## 风险与回退

- 无 FAIL（F1 已修并复验）；修复仅改 `NewsSummaryCard.tsx` 约 10 行（如需回退该修复会带回 F1，不建议）。
- 数据：仅新增用户批准的 12-24 事件 5 条 / 窗口 8 行；备份 `valuationos.db.bak-20261224-111409*`（如需撤回：恢复备份或删除 12-24 行：`DELETE FROM news_timeline_events WHERE date='2026-12-24'` 与对应 windows）。
- 自动化回退：从 `_job_specs` 去掉 `news_timeline_watchdog` 即停（重启/设置热应用）；不新增表。
- 未提交 git：**276 项**未提交（未提交、未推送、未回滚任何既有改动，待用户决定）。
