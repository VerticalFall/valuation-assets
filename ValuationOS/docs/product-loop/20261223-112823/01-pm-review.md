# 01 · PM 评审（继承）：剩余 P1 研究可信度整改（2026-12-23）

本轮沿用 `docs/product-loop/20261216-145954/01-pm-review.md` 的未执行/未完成条目；用户 2026-12-23 选择「上一轮剩余 P1」继续。只读复核当前状态；未改代码/DB，服务在线（0.7.0）。

## 当前证据（复核）

- `reports` 37 行；audit `blocked 3 / review 34`；rating 为空 4 行：中际旭创（正文“结论：偏贵”）、长鑫科技（“很贵”）、Lumentum（“极度昂贵”）、存储三巨头（多公司表格，可保持空）。`RATING_RE` 仍缺“偏贵/很贵/极度昂贵”（`reports_index.py:33`）。
- `audit_status=pending` 总 36（review+blocked 全部）；37 行均带 `legacy` issue（无 research.json），首页待办 36 被 legacy 噪声占据；旧稿提取应从“待办”剥离、单列。
- 无 `rerun/重新研究/标记无效` API/UI（`grep` 无结果）；`300750-2026-12-09` v1 只能留在库里，不能处置。
- 红利看门狗仍每 30s 在 20:30 重试窗口过后调用 `retry`（`dividend_scheduler.py:255-268` 只判断 `now >= retry_due`，不判断 `_retry_deadline`）；`retry_decision` 内部返回 too_late，形成噪声。
- 韭菜 12-10：`/api/leek/days/2026-12-10` 已返回 `score_summary {valid:3,total:5,partial:0,mean:null}`；`LeekDay.tsx` 已用 `LeekCoverage` 并注明“历史原稿和长图可能用 50 表示缺失”；旧 50 展示项基本已由前序改动覆盖，本轮复核/补缺口即可。
- `research.json`/quick：`buffett_research_quick.md` 与 `research_audit.py` 已含结构化协议与复算；需复核 quick 最小核验（confidence 可空、快速模式不因完整 DCF 字段误判）是否仍有缺口。

## 本轮清单（来自 20261216-145954）

### 4. 评级词表补齐 + legacy 待办剥离（P0–P1，S–M）
- 范围：`RATING_RE` 增加 偏贵/很贵/极度昂贵 等；旧稿提取/重扫；`audit_status` 细分 legacy（旧稿提取）与真实 review/blocked；首页待办口径只计实质问题；筛选计数。
- 验收：中际旭创/长鑫/Lumentum 可提取评级并检索；存储三巨头（无单一评级）保持空可解释；旧稿提取不再计入待办；不补造评分/置信度；重扫真实库后首页待办显著下降（剩余真实 review/blocked）。

### 6. 红利看门狗 `too_late` 重复兜底（P1，S）
- 范围：`watchdog_actions` 加时间窗/截止判断（retry 仅在 retry_due..retry_deadline；final 仅在 final_due..FINAL_DEADLINE；21:00 后不再返回 retry）；测试假时钟。
- 验收：21:00 后 `watchdog_actions` 返回空；20:35 仍能兜底一次；已重试/已成功/运行中不重复。

### 7. 韭菜旧归档 50 展示分层（P1–P2，S）
- 复核 12-10 首页/日历/详情/趋势是否均走 `summarize_scores`；若已覆盖则记录无代码改动/仅补测试；若仍有 50 当读数，最小修展示层，不重写归档。
- 验收：12-10 显示有效 3/5、均值空；50 只作为原始归档保留。

### 5. 收紧 `research.json` 契约与 quick 模式最小核验（P1，S–M）
- 范围：`research_audit.py`/`research_jobs.py`/quick prompt；quick 场景允许 confidence 空、缺完整 DCF 字段不误判 review/blocked；完整模式缺项才按严格；合成样本测试。
- 验收：quick 仅价格/评级/基准正确、字段缺失时 `passed`；完整模式缺项仍 `review/blocked`；不放松价格/前视/单位门。

### 2. 发布前核验闸门 + 旧报告“重新研究/标记无效”（P0–P1，M–L）
- 范围：新任务完成前 audit 阻断/状态；`reports`/`research` 路由新增“重新研究（新目录，用户确认、不覆盖历史）”与“标记无效（DB 元数据，不改文件）”；前端研报库/详情按钮与状态；重跑需用户确认，不自动触发。
- 验收：v1 可标无效/重新研究生成 `-3` 新目录；首页/列表不再使用无效评级；原文件字节不变；新任务核验不足时不显示普通成功。

## 推荐执行批次

- 先做 **#4 + #6（+ #7 复核）**（低风险、直接消除首页噪声与日志噪声）；
- 再做 **#5**（契约/quick，中等）；
- 最后 **#2**（涉及新接口/前端/重跑确认，最大）。
