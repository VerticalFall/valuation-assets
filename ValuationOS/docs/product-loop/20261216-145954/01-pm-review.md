# 01 · PM 评审：ChatGPT 研究可信度整改复核（2026-12-16）

只读评审：未修改项目文件/数据库/配置，未重启服务、未触发研究或刷新；服务当前离线（`/api/health` 返回 000，无 uvicorn 进程）。证据来自源码、只读 SQLite、`300750-2026-12-09` 两份报告、测试代码、`git status/diff`。本轮基线：242 项未提交改动，最近提交仍为 `b437670`。

## 一、本轮结论

ChatGPT 这一轮的方向是对的：把“投资观点”从“任务成功”里拆出来，用本地确定性复算（`research_audit.py`）而不是 LLM 自检，保留旧稿并做结构化协议。但**实现的完成度和验收条件是两回事**：最关键的“单位错十倍仍显示增持”只被标成 `review`、没有 `blocked`；真实库仍是旧 schema、服务停着、新表新列未迁移；错误旧报告仍没有“重新研究/标记无效”的元数据操作。当前系统不能宣称“研究可信度整改完成”，应先把真实库迁移和单位阻断两件事做完。

## 二、与 2026-12-11 记忆的差异

- 新增 `research_audit.py`：本地复算价格日/财报期/前视/股本/情景估值，解析旧稿，`battery_sales` 与正文“GWh × 元/Wh = 亿元”换算校验（`research_audit.py:105-150, 262-284, 430-527`）。
- 新增 `research_delivery.py`：按勾选交付物检查非空/格式/可读；任务状态与交付完成度分开。
- `research_jobs.py`：prompt 注入结构化核验 v1 与 `{{AUDIT_SCRIPT}}`；任务结果带 `delivery`/`audit`。
- `reports_index.py`：新增 `audit_json`/`snapshot_id`、`report_snapshots`/`report_checks`；评级/质量/置信度统一；列表只展示 `display_rating`（`reports_index.py:398-443, 500-540, 647-653`）。
- `scoring.py`：新增 `reading`/`observed_score`/`summarize_scores`；旧库 `degraded+50+空 inputs` 不再当观测；前端 `LeekCoverage.tsx` 显示“有效 x/5”，不全时隐藏均值。
- 新增 `tracking.py` + `/api/tracking` + `Tracking.tsx`（自选、假设、预测、复核）；新增 `market_validation.py` + `TemperatureReview.tsx`（历史检验）；新增 `ResearchAudit.tsx`。
- 前端在 14:54 重建：`index-CA3ax5Kv.js` / `index-qx8mm0sE.css`；新增测试 `test_research_audit.py`、`test_research_integration.py`、`test_leek_coverage.py`、`test_leek_quality_gates.py`、`test_market_validation.py`、`test_tracking.py` 等。
- **未变/回退的现状**：真实库 `backend/data/valuationos.db` 仍是旧 schema（无 `audit_json`/`snapshot_id`/`report_snapshots`/`report_checks`/tracking 表；`reports` 37 行、13 行评级为空）；服务离线；12-11 轮的 646 测试/build 基线被今天的新改动覆盖，尚无本轮全量测试证据。

## 三、四个用户问题逐项判定

| 用户问题 | 判定 | 证据 |
|---|---|---|
| 1. 旧价配新财报、错误报告保留且不能操作 | **部分修复** | 新审计能识别 `stale_price/wrong_close/future_price/lookahead` 并 `blocked`（`research_audit.py:105-150, 465-466`）；`300750-2026-12-09` 正文第 5 行价格日 2026-03-16，报告日 2026-12-09；新代码会判 blocked。但旧报告仍是 legacy，没有“重新研究（新目录）/标记无效”的 API/UI（`reports.py` 只有 scan/detail/checks/md/sheets/xlsx，无 rerun/invalidate）；v1 仍留在 `reports` 表，`is_latest=0`。 |
| 2. 单位性错误、Excel/Markdown/网页不一致 | **部分修复（关键未阻断）** | `_check_units` 已能算 `volume GWh × price 元/Wh × 10` 对收入；v2 正文“销量 1,000GWh × 6.32 元/Wh = 6,320 亿元”与 Excel“单位收入（元/Wh）6.41/6.32”存在 10 倍错标（正确应为 0.641 元/Wh 或 6.41 亿元/GWh）。测试 `test_research_audit.py:88-97` 期望 `unit_conversion`，但 `audit_report` 只在 `blocked` 时清空评级（`:523-526`），`unit_conversion` 是 `review`，所以 v2 在首页/研报库仍显示“增持”。Excel 只查摘要行，未查“生意与护城河”单位表。 |
| 3. 韭菜缺失直接显示、有效指标数 | **基本实现，待迁移/验收** | `scoring.py:70-110` 把 `degraded+50+空 inputs` 判为 missing；`summarize_scores` 返回 valid/partial/missing、全有效才算均值；`LeekCoverage.tsx` 显示“有效 x/5/估算/缺失”。只读 DB：2026-12-10 为 market_heat 73、discussion 75、risk_appetite 56 有效，money_effect/fear_greed 为 degraded 占位 → 有效 3/5、均值隐藏。旧归档详情/趋势是否仍显示 50 需验收（`LeekDay.tsx`/历史模板）。 |
| 4. 研报库评级空挂、利用率低 | **部分修复** | 新 `RATING_RE`/`parse_quality`/`parse_confidence`/旧稿提取/`audit_json`/筛选已写；但真实库未重建索引，当前 37 行中 13 行评级为空（AAPL 等旧稿“结论：观察”在旧库未提取）；新词表仍缺“偏贵/很贵/极度昂贵”；legacy 36 份待核验会变成首页告警噪声。 |

## 四、ChatGPT 的思路评价

**合理的部分**
- 本地确定性审计、离线可复算、不依赖 LLM/联网：方向正确，符合“研究可信度”与“数据诚实”。
- 旧稿兼容解析 + 保留原文 + 结构化 `research.json` 双轨：避免重写历史，符合系统约束。
- 交付物完整性与投资观点核验分离；`score_scheme` 区分质量分口径；置信度定性映射；`display_rating` 只在核验不足时隐藏。
- 韭菜统一 `observed_score`/`summarize_scores`，全站一个口径，不做 0 补值。

**过度/有风险的部分**
- 一天内铺开 P0–P2（研究审计、任务交付、研报库、跟踪、市场验证、韭菜、首页），改动 1.3 万行；真实库/服务未迁移，无法证明可用。
- `unit_conversion` 只到 `review` 不阻断，等于对“10 倍错标”仍然放行评级；这是用户最在意的信任问题。
- 用 legacy 占位识别旧稿，但把 36 份旧稿都算“待核验”；需要把 legacy 从待办口径剥离，否则告警疲劳。
- 市场验证依赖 `snapshot.json` 的 `_validation_daily`，当前不存在（`market_validation.py:83-84` 返回“旧快照只有图表抽样”）；现在做 UI 只会是空页面。
- 跟踪/预测复盘是新增 P1 范围，依赖新表迁移；在真实库未迁移前属于未验证的扩展。
- 不建议用 LLM/联网替代本地审计、不建议批量把旧稿自动标为已人工复核、不建议未备份直接启动迁移。

## 五、改进清单（Top 7）

### 1. 把单位换算不符升级为 blocked，并覆盖 Excel 单位表（P0）
- 影响：错误评级会被首页/研报库推荐；宁德 v2 10 倍“元/Wh”仍显示增持。
- 证据：`research_audit.py:262-284, 507, 523-526`；`test_research_audit.py:88-97`；`300750-2026-12-09-2` 正文 `单位收入 6.41/6.32 元/Wh` 与收入 4,237/6,320 亿元矛盾；`reports_index.py:652` 对 `review` 仍显示评级。
- 范围：`research_audit.py`（`unit_conversion` blocked、Excel 单位行、CLI 输出）、`test_research_audit.py`；重扫样例。
- 工作量：M；风险：旧稿可能批量变 blocked（需展示原因，不删文件，可回退为 review 策略）。
- 验收：300750-2026-12-09-2 重扫 `status=blocked`、无“增持”、issue 指向具体单位行/单元格；正常样例 `passed`。

### 2. 发布前核验闸门 + 旧报告“重新研究/标记无效”（P0–P1）
- 影响：错误报告只能留着，用户不能处置；新任务可能先以成功告警再补核验。
- 证据：`reports.py:17-123` 无 rerun/invalidate；`research_jobs.py` 的 `inspect_delivery`/`audit_version` 仅在 prompt/完成后；`300750-2026-12-09` 仍为 v1 行。
- 范围：`research_jobs.py`（完成前 audit 阻断/状态）、`reports.py`/`research.py`（新目录 rerun、元数据 invalid，不写历史文件）、前端按钮。
- 工作量：M–L；风险：自动重跑会消耗额度，必须用户确认；invalid 只写 DB 元数据。
- 验收：v1 可标无效/重新研究生成 -3 新目录；首页/列表不再用无效评级；原文件字节不变。

### 3. 真实库迁移演练与受控启动验收（P0，S）
- 影响：当前服务离线，真实库缺新列/新表；直接启动可能失败或部分迁移。
- 证据：`db.py:457-476` 迁移、`main.py:41-43` 启动调用；只读 DB 无 `report_snapshots/report_checks/audit_json/snapshot_id/tracking_*`；`reports` 37 行。
- 范围：备份 DB → 隔离副本演练 → 迁移幂等 → 真实服务启动；不碰 vault。
- 验收：备份存在；init_db + initialize_audits 前后行数/列对比；重复启动幂等；失败可恢复备份。

### 4. 评级词表补齐 + legacy 待办剥离（P0–P1，S–M）
- 影响：很多旧研报仍空评级；36 份 legacy 待核验变成首页噪声。
- 证据：`reports_index.py:33` 词表缺“偏贵/很贵/极度昂贵”；DB 13 行空评级；`reports_index.py:500-540` 全量 audit。
- 范围：`RATING_RE`、旧稿提取、`audit_status` 把 legacy 单列、首页待办口径、筛选计数；重扫旧库。
- 验收：苹果/茅台等可按“观察”检索；空评级降到真实剩余；旧稿提取不再计入待办；不补造评分/置信度。

### 5. 收紧 `research.json` 契约与 quick 模式最小核验（P1，S–M）
- 影响：诚实填 `confidence: null` 可能被判待复核；45 回合 quick 被完整 DCF schema 拖累，产生假失败。
- 证据：`research_jobs.py:272-316, 377`；`research_audit.py:389-407`；`buffett_research_quick.md`。
- 范围：prompt、`research_audit.py` 最小字段/评分可选、quick 验收；合成样本测试。
- 验收：quick 全字段缺失但价格/评级/基准正确时 `passed`；完整模式缺项才 `review/blocked`。

### 6. 红利看门狗 `too_late` 重复兜底（P1，S）
- 影响：20:30 重试窗口过后每 30 秒反复调用，日志噪声/无效尝试。
- 证据：`dividend_scheduler.py:235-268` 只看 `now >= retry_due`，不检查 `_retry_deadline`；`run_retry_scheduled` 内部 `retry_decision` 返回 `too_late`。
- 范围：`watchdog_actions` 增加时间窗/已过截止判断；测试补假时钟。
- 验收：21:00 后 `watchdog_actions` 返回空；20:35 仍能兜底一次；不重复。

### 7. 韭菜旧归档 50 占位的展示分层（P1–P2，S）
- 影响：新口径 12-10 显示 3/5，但旧归档详情/趋势可能仍把 50 当读数。
- 证据：`scoring.py:70-110`；`LeekCoverage.tsx`；`LeekDay.tsx`/历史模板未确认；DB 12-10 两个 degraded+50+空 inputs。
- 范围：旧日详情/趋势统一走 `summarize_scores`；缺失显示断线/“—”并注明原因；不重写归档。
- 验收：12-10 首页/日历/详情/趋势均显示有效 3/5、均值空；50 只作为原始归档保留。

## 六、本轮不建议做

1. 不建议用 LLM 评审或联网核验替代本地确定性审计（违背不联网/可复算约束）。
2. 暂不建议继续投入市场温度历史验证：`snapshot.json` 无 `_validation_daily`，当前只能返回空状态（`market_validation.py:83-84`）。
3. 不建议批量自动把 36 份旧稿标为“已人工复核”（伪造审计记录）；应把 legacy 从待办剥离。
4. 不建议未备份真实库就直接启动服务/迁移；也不建议未经用户授权触发新的 live 研究。
5. 不建议把跟踪/预测复盘继续扩功能，先完成真实库迁移与主链路验收。

## 七、依赖与前置条件

- 数据库备份 + 用户授权的受控启动（当前服务离线；不擅自重启）。
- 不重写历史产物：`300750-2026-12-09*`、`2026-12-10-全天` 只读验证；重跑走新目录/元数据。
- 不新增依赖；测试用临时 DB/Vault 副本；补旧 schema 迁移回归。
- 预填目标收盘日依赖本地交易日历；缺失时明示“待确认”，不猜日期。
- `research.json` 是 agent 输出；契约变更同时改 prompt 与 `research_audit.py`，先用合成样本验证；真实 quick/full 需单独授权。

## 八、推荐执行批次

**第一批（先做）**：第 3 项（真实库迁移演练与启动验收，S）→ 第 1 项（单位换算阻断评级，M）。
**第二批**：第 2 项（发布前核验闸门 + 重新研究/标记无效）、第 4 项（评级词表 + legacy 待办剥离）、第 5 项（research.json 契约 + quick 最小核验）。
**第三批**：第 6 项（红利看门狗 too_late）、第 7 项（韭菜旧归档 50 展示分层）；市场验证与跟踪继续扩展暂缓。

**总体验收口径**：只有在（1）真实库副本与真实服务迁移/回填完成且幂等；（2）`300750-2026-12-09-2` 重扫 `blocked`、首页/研报库/详情不再显示“增持”且 issue 指向单位行/单元格；（3）错误旧报告可通过元数据“重新研究/标记无效”且原文件零改动；（4）首页待办只反映实质问题、旧稿提取与旧 50 占位不再误读——四项同时成立，才可对外说“研究可信度整改完成”。
