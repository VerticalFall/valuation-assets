# 02 · 执行记录：剩余 P1 研究可信度整改（2026-12-23）

用户确认继续「上一轮剩余 P1」（PM 继承清单 20261216-145954 #4/#6/#7/#5/#2）。串行执行：A（#4+#6+#7）→ B（#5）→ C（#2）→ 主代理备份/重启/重扫/冒烟。未提交 git、未改 vault；重启/迁移为本轮批准范围；未触发真实 rerun/研究/模型。

## 一、P1-A：评级词表/legacy 待办 + 红利看门狗 + 韭菜旧 50 复核（Agent A）

- `reports_index.py`：`RATING_RE` 增加 偏贵/很贵/极度昂贵/极贵/非常贵/高估(?!值)；`research_audit._RATINGS` 同步；`_LEGACY_ONLY`（review 且仅 legacy issue）；`audit_status=pending` 排除 legacy-only，新增 `audit_status=legacy`；`counts_by_audit` 增加 pending/legacy/review/blocked/passed/checked；序列化 `legacy_only`；`review/blocked/passed/checked` 原语义不变。
- `Reports.tsx` 新增「旧稿提取」筛选/计数/空态与评级配色；`ResearchAudit.tsx` 仅 legacy 旧稿徽标「旧稿提取」；`Home.tsx` 待办文案「待处理的研报」，链接 `/reports?audit=pending`。
- `dividend_scheduler.py`：`watchdog_actions` retry 仅 `retry_due.._retry_deadline`、final 仅 `final_due..FINAL_DEADLINE`；21:00 后不再 retry；22:50 final 可兜底；测试假时钟 20:35/21:00/21:01/22:50/23:55/23:56。
- `Volume.tsx` 相关读数改消费 `score_summary.items`；12-10 API `score_summary {valid:3,total:5,mean:null}`；`Leek.tsx`/`LeekDay.tsx`/Home 已走 `score_summary`，50 仅原始归档保留。
- 测试：`test_dividend_watchdog.py`、`test_research_audit.py` 等新增/更新；全量 **770 passed**；前端 build `index-EGOXigMq.js`/`index-DwL845KX.css`（中间态）。

## 二、P1-B：research.json 契约 + quick 最小核验（Agent B）

- `research_audit.py`：`_mode` 显式 quick 才最小核验（缺省/full 严格）；`_structured`/`recalculate(data, mode)`/`audit_report(..., mode)`：quick 必填 schema_version=1/mode=quick/code/report_date/price_date/price/shares/market_cap/rating/base_value；其余可省略/null；`confidence: null`/`score_scheme: null` 全模式不判错；quick 缺 currency/market/adjustment/method/assumptions/sources 不记 issue（提供则校验）；quick 缺完整 DCF 不记 errors，PE-only 可复算；价格/前视/单位/股本/市值/评级/基准/正文交叉门禁仍生效。full 原严格保持；`quality: null` full review、quick 放行。
- `research_jobs.py`：prompt 注入 `{{MODE}}`；`buffett_research.md`/`buffett_research_quick.md` 明确 mode/quick 最小清单/confidence/score_scheme 可 null。
- 测试：`test_research_audit.py` +20、`test_research_quick.py`、`test_research_integration.py`；全量 **790 passed**。

## 三、P1-C：发布前核验闸门 + 重跑/标记无效（Agent C）

- `db.py`：新增 `report_invalidations(report_id PK, reason, created_at, source)`；`scan_all` 不清除无效标记。
- `reports_index.py`：`mark_invalid/clear_invalid`（只写元数据）；序列化/版本 `invalid/invalid_reason/invalid_at`；无效时 `display_rating=None`；pending/counts_by_rating/legacy/review/blocked/passed/checked 排除无效；新增 `audit_status=invalid`、`invalid_count`。
- `routers/reports.py`：`POST /api/reports/{id}/invalid`（reason 1-300，422/404）、`POST .../invalid/clear`、`POST .../rerun`（必须 `confirm is True`，否则 400；优先原 job params，否则报告信息+默认；调用 `research_jobs.create_job` 占新目录，返回 job+rerun_of；不覆盖旧目录）。
- `research_jobs._run`：audit_version 任务完成前 `reports_index.scan_dir` 本地审计：blocked→partial/failed + “核验阻断：…”；非 legacy review→partial + “待复核：…”；passed/仅 legacy review→succeeded；取消/额度/回合上限/交付不齐顺序不变；`get_job` 暴露 audit。
- 前端：`ReportDetail.tsx` 无效徽标/原因/标记无效/撤销/重新研究确认（跳任务页/禁用条件）；`Reports.tsx` 无效徽标/筛选/计数；`Home.tsx` 无效徽标；`JobDetail.tsx` 核验阻断/待复核横幅。
- 测试：`test_report_maintenance.py` 5、`test_research_gate.py` 5；`test_api_smoke.py` 改临时 DB 复制；全量 **800 passed**；前端 build `index-BWGqwp6P.js` / `index-NK29gkqb.css`。

## 四、主代理重启/迁移/重扫/冒烟（11:45）

- 备份：`backend/data/valuationos.db.bak-20261223-114500`（32 表）；旧日志另存 `server.*.log.prev-20261223-114500`。
- 重启：停止 PID 6668/21688；11:45:27 启动新 uvicorn（launcher 19764）；`/api/health` 200。
- 迁移：DB 32→33 表（新增 `report_invalidations`）；`POST /api/reports/scan`：scanned 37，skipped 5。
- 重扫结果：audit blocked 3 / review 34；rating 空 4→1（中际旭创=偏贵、长鑫科技=很贵、Lumentum=极度昂贵；存储三巨头保持空）；`audit_status=pending` 最新版 36→**16**，`all_versions=1` 37→**17**；`legacy` 20；`review` 34；`blocked` 最新版 2 / 全版本 3；`counts_by_audit {pending:16,legacy:20,review:34,blocked:2,passed:0,checked:0}`。
- API：`audit_status=invalid` total 0 / invalid_count 0；leek 12-10 `score_summary 3/5 mean null`；health 200；build `index-BWGqwp6P.js` / `index-NK29gkqb.css`；git status 258 未提交。
- 未对真实报告执行 invalid/rerun（防误操作/额度）；由测试经理在临时 DB 验证。

## 五、约束与回退

- 未提交 git；未改 vault；未触发真实研究/重跑/模型；备份保留。
- 回退：DB 备份 `valuationos.db.bak-20261223-114500`；config 已是 v4（上轮备份仍在）；代码回退本轮改动（保留前序改动）；前端回退旧 dist。
- 未验证：测试经理（全量 pytest/构建/API/UI/临时 DB 的 invalid/rerun/闸门）。
