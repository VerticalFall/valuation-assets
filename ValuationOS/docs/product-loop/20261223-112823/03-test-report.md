# 03 · 独立验收报告：剩余 P1 研究可信度整改（2026-12-23）

测试经理只读独立复验；写操作仅在 `%TEMP%` DB 副本/临时进程；真实 DB/config/vault 未由测试写入；未重启服务。首轮结论 **FAIL**（#4/#6/#7/#2 及回归/UI 全 PASS；仅 #5 quick 子门禁一处漏检）；主代理修复后复验 **VERDICT: PASS**。

## 一、首轮 FAIL / 修复 / 复验

- **FAIL**：quick `research.json` 省略 `margin`（null）、正文写“安全边际：50.0%”（price 8/base 10 应为 20%）→ `audit_report` 返回 passed；原因 `_check_export` 在 `data["margin"] is None` 时跳过，而期望 margin 在 `_check_export` 之后才复算。另非阻塞风险：quick 省略 `currency` 而正文写“币种：人民币”→ 误 blocked。
- **修复**（`backend/app/services/research_audit.py`、`tests/test_research_audit.py`）：
  - `audit_report` 在 raw+quick 且 JSON margin=null、无价格问题时，以 `1 - price/base_value` 复算 `export_data = {**data, "margin": expected}`，正文/HTML 的 `_check_export` 均用 `export_data`；JSON margin 有值逻辑不变；正文省略仍允许。
  - `_check_export`：`quick and key=="currency" and data.get(key) is None` 跳过币种正文比对；quick 有 currency、full 仍校验。
  - 新增 `test_quick_omitted_margin_still_checks_body_margin`、`test_quick_omitted_currency_with_body_currency_not_conflict`；全量 pytest **802 passed**；服务 11:58:39 重启（PID 6796/19148，health 200）。
- **复验**（独立探针 27/27）：原最小复现 → `review` + `export_conflict`（“正文 margin 为 0.5，research.json 为 0.2”）；正确 20% → passed；正文省略 → passed；JSON margin 有值仍按原逻辑；HTML 同样核对；quick 无 currency + 正文人民币/美元 → passed；currency=CNY+美元 → blocked；full 完整通过/缺 currency 非 passed/margin=null review；quick 价格滞后/NaN 等门禁仍生效。

## 二、逐条验收（最终）

### #4 评级词表 + legacy 待办 — PASS
- `RATING_RE`/`research_audit._RATINGS`：偏贵/很贵/极度昂贵/极贵/非常贵/高估命中；`高估值` 不误提。
- 真实 API：中际旭创=偏贵、长鑫科技=很贵、Lumentum=极度昂贵、存储三巨头空；`rating=偏贵/很贵/极度昂贵` 各 total=1；`rating` 空 1 条。
- 计数：最新版 pending16/legacy20/review34/blocked2/passed0/checked0；all_versions pending17/blocked3；`pending` 无 legacy-only，`legacy` 20；300750 v1 pending（blocked/stale_price），未补造 quality/confidence；合成重扫 `高估值` 稿不误提。
- UI：Home 待办 16；Reports “需处理（16）/旧稿提取（20）/已标记无效（0）/评级暂缓（2）”；新评级渲染正常。

### #6 红利看门狗 — PASS
- 33 例假时钟：19:40 catch_up；20:34:59 空；20:35/20:40/21:00 边界 retry；21:01 后空；22:49:59 空；22:50（过期 retry 不阻塞 final）/23:55 final；23:55:01/23:56 空；已有 retry/final/成功/运行中/周末/关闭均空；无 too_late 噪声。

### #7 韭菜旧 50 展示 — PASS
- `/api/leek/days/2026-12-10`：score_summary valid=3/total=5/mean=null，money_effect/fear_greed missing/null；原始 scores 仍 50 仅归档。
- `Leek.tsx` 趋势、`LeekDay.tsx` 仅渲染 score_summary、`Volume.tsx` 消费 score_summary.market_heat；UI `/leek/2026-12-10` 显示 3/5、缺失、提示语；`/volume` 市场热度 58（非 50）。

### #5 research.json/quick — PASS（修复后）
- quick 最小样本 passed；显式 quick passed；无 mode/turbo/调用方 full → 非 passed；quick PE-only/DCF 缺 cash_flows passed；残缺情景不误报；full 完整 passed，逐项缺 target_date/report_period/adjustment/method/market/currency/assumptions/sources/shares/market_cap/base/margin/quality/三情景 → review/blocked；confidence/score_scheme null 不误判；quality null full review/quick 放行。
- quick 安全门：滞后/未来/缺价/非法日/目标日不符/前视/公告早于期/前复权/单位换算 → blocked；股本0/市值0/市值不符/野评级/基准缺/置信度越界 → review/blocked；正文价格冲突 blocked、基准/评级冲突 review/blocked、正文缺价/评级 review；NaN/非对象/目录/>1MB → blocked invalid_json；旧稿不迁移。
- 修复后 margin/currency 复验见上。

### #2 发布前闸门 + 重跑/标记无效 — PASS
- 临时 DB 副本：`POST /reports/{id}/invalid` 缺/空/301 字→422，不存在→404，300 字→200，8 线程并发仅 1 行，重复幂等；标记后 detail `invalid=true/display_rating=null`、原 rating/audit 未改、原文件 sha256/mtime 不变；all_versions pending 17→16、blocked 3→2、invalid_count 1；latest review（美的）标无效后 pending 16→15；invalid 筛选；clear 恢复；重扫保留。
- rerun：无 body/`{}`/confirm=false/"true"/1→400 不排队；confirm=true（mock 日期/假线程/临时 out/jobs）→200，新建 `300750-2026-12-09-3` queued，仅 1 次启动，旧目录不变，params/prompt 无旧评级；不存在→404；invalid 报告 rerun 不含评级。
- 闸门：blocked→partial/failed + “核验阻断：…”；非 legacy review→partial/failed + “待复核：…”；仅 legacy/passed/无 audit→succeeded；cancel/额度/回合上限/交付不齐不被覆盖。
- UI：详情 0 POST 直到确认；标记无效表单/撤销/计数联动；重新研究确认框/1 次 POST/跳转；JobDetail 核验横幅；375 无溢出。

## 三、回归 / 构建 / UI / 状态

- 后端全量：**802 passed, 1 warning**（53.72s）；前端构建 `index-BWGqwp6P.js` / `index-NK29gkqb.css`（与修复前一致）。
- headless Chrome：10 页 ×1440/375/暗 共 30 次加载（首轮 48 次）：0 横向溢出、0 pageerror/console error、0 非预期 4xx/5xx、0 非 GET；Home 待办 16、Reports 三项计数、v1 暂缓+按钮、LeekDay 3/5/50 提示；`/leek/2026-12-10` 的 `/png` ERR_ABORTED 为“先探活再 abort”设计。
- 只读 API 回归：reports/pending/legacy/invalid、leek 12-10/12-11、news 12-23 summary/status、settings、health、companies/search 正常。
- 真实状态：服务 PID 6796/19148（11:58 重启），health 200；DB 33 表、reports 37、report_invalidations 0、jobs 6；config sha256 未变；vault 未改；git status 260 未提交；DB 备份 `valuationos.db.bak-20261223-114500`、旧日志 `server.*.log.prev-20261223-114500`/`115500`。

## 四、失败项 / 风险与遗漏

- 失败项：无（首轮 FAIL 已修复复验）。
- 非阻塞观察：quick JSON margin=null 时 `export_conflict` 文案写“research.json 为 0.2”，实为复算值，措辞可改为“复算 0.2”；不影响判定。
- `audit_status=invalid` 默认只含最新版，非最新版（如 300750 v1）需切“全部版本”查看（与既有 latest 语义一致）。
- 真实 rerun 未触发（仅临时副本/确认校验）；真实 invalid 未标记（`report_invalidations` 0 行）；真实触发需用户确认并消耗模型额度。
- 旧稿提取 20 份仍可按 legacy 筛选；页面/归档保留原 50 提示；历史报告不改写。
