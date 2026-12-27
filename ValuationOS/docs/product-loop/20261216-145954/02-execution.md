# 02 · 执行记录：真实库迁移/启动 + 单位换算阻断（2026-12-16）

用户确认本轮执行：PM 第 3 项「真实库迁移演练与受控启动验收」（S）与第 1 项「单位换算阻断评级」（M）；P1 小修本轮不做。未提交 git、未改 vault 报告文件、未触发研究/手动刷新。

## 一、条目 3：真实库迁移演练 + 受控启动验收（执行 Agent A）

- **基线**：`git status` 242 项；`backend/data/valuationos.db` 21,372,928 B（mtime 14:26:36）；服务离线、8770 未监听；26 张表；`reports` 37 行 / 21 列（无 `audit_json`/`snapshot_id`）、`jobs` 6、`leek_days` 11。
- **备份**：`backend/data/valuationos.db.bak-20261216-165651`（21,372,928 B，sha256 前缀 `2cdab1b7f2a2a288`）；`integrity_check=ok`、26 表行数与源一致；未覆盖已有备份。
- **隔离副本演练**（`%TEMP%\valuationos_migration_test.db`，`db.DB_PATH` 指向临时路径）：
  - `init_db()`：26→31 表（+`report_snapshots`、`report_checks`、`tracking_watches`、`tracking_theses`、`tracking_reviews`）；`reports` 21→23 列（+`audit_json`、`snapshot_id`）；行数不变（`reports` 37、`jobs` 6、`leek_days` 11）。
  - `initialize_audits()`：`report_snapshots` 37、`report_checks` 0、tracking 0；37 行 audit_json 非空；audit 状态 blocked 2 / review 35。
  - 再次执行 `init_db()` + `initialize_audits()`：零变化、无报错（幂等）。
- **真实库迁移**：`init_db()` + `initialize_audits()` 成功；26→31 表、`reports` 21→23 列、`reports` 37 行、`report_snapshots` 37；既有表行数一致（仅 `sqlite_sequence` 3→4）；integrity ok。
- **受控启动**：16:57:28 启动 uvicorn（实际 PID 24744，16:57:29 `Application startup complete`）；16:57:31 `/api/health` 200 `{"status":"ok","version":"0.7.0"}`；`GET /api/reports?limit=3` 200；`GET /api/leek/status` 200。
- **启动自动行为**（未手动触发）：lifespan 自动执行 leek/volume/macro/national_team/dividend catch-up（leek_runs 16→17、volume_refresh_runs 33→34、macro_refresh_runs 26→27、national_team 10→11、dividend 15→16）；market before_window、news recent_sync 跳过；`jobs` 仍 6（未产生研究任务）；日志有 csindex/上交所融资余额超时 WARNING（网络）。
- **审计状态**：`300750-2026-12-09` v1 blocked（legacy review + **stale_price** blocked + static_summary review）；`300750-2026-12-09-2` v2 review（legacy review + **unit_conversion** review + static_summary review）——符合预期，待条目 1 修复。
- 旧 `server.err.log` 另存 `backend/server.err.log.prev-20261216-165728`；未改源码。

## 二、条目 1：单位换算阻断评级（执行 Agent B）

- **改动**：`backend/app/services/research_audit.py`（untracked 新文件，666 行）
  - `_check_units`：`unit_inputs`、`unit_conversion` 改为 `blocked=True`；消息保留来源/行号/字段名。
  - 新增 `_period_key`/`_header_before`/`_period_cells`/`_check_unit_sheets`：扫描工作簿所有 sheet，找 `销量（GWh）`、`单位收入（元/Wh）`、`营业收入（亿元）`，按期间对齐复算 `销量 × 单位收入 × 10 = 营业收入`；不符发 `unit_conversion` blocked，消息含 `sheet!单元格`、反推单价、疑似 10 倍。
  - `_check_workbook` 在摘要检查后调用 `_check_unit_sheets`。
  - 未改 CLI 协议、`reports_index.py`、前端、DB、vault。
- **测试**：`backend/tests/test_research_audit.py`（untracked，261 行）更新+新增 3 例（`test_unit_conversion_blocks_rating`、`test_workbook_unit_table_detects_tenfold`、`test_workbook_unit_table_clean_not_flagged`）；更新 `test_reprice_and_validate_cash_flows` 与 `test_legacy_units_and_weights`。
  - 目标测试：`pytest -q tests/test_research_audit.py` → **21 passed**。
  - 全量：`pytest -q` → **688 passed, 1 warning**（StarletteDeprecationWarning，既有）。
- **只读样例**：`audit_report()` on `300750-2026-12-09-2` → `status="blocked"`、`rating=None`、`margin=None`、`raw_rating="增持"`；issues 含正文第 168 行 + Excel 4 个期间（`生意与护城河!B7/C7/D7/E7`，对应 2024A/2025A/2026 9M/2026E）`unit_conversion` blocked；v1 仍 blocked（stale_price）。
- **旧稿影响面**：只读扫描显示仅 v2 命中单位换算问题；另一技能输出示例无 `单位收入（元/Wh）` 行，不触发。

## 三、主代理应用与重扫（17:02–17:03）

- 为加载新代码重启服务：停止 PID 26420/24744；旧日志另存 `server.out.log.prev-20261216-170300`/`server.err.log.prev-20261216-170300`；17:02:08 启动新 uvicorn（launcher PID 18012，子进程 19432）；`/api/health` 200 `0.7.0`。
- `POST /api/reports/scan` → `scanned 37, db_before 37, db_after 37, skipped 5`；audit 状态 **blocked 3 / review 34**（新增 blocked 即宁德 v2）。
- 只读 DB：`7881a15ef3e3` v2 audit `blocked`，`rating` 字段仍存原文“增持”、`display_rating` 为空；issues 含正文第 168 行与 Excel 四个期间 `unit_conversion` blocked；`10485b364906` v1 `blocked`。
- API 验证：`GET /api/reports/7881a15ef3e3` → `display_rating: null`、`audit.status: blocked`；`GET /api/reports?limit=100` 宁德列表 `[('2026-12-09','增持',None,'blocked'), ('2026-11-05','便宜','便宜','review')]`。
- 当前状态：服务运行（PID 18012/19432）；`git status` 245 项（新增旧日志另存 3 个文件；源码改动仅 research_audit.py/test_research_audit.py，均 untracked）；备份与旧日志保留；未提交。

## 四、约束与回退

- 未提交、未推送、未改 vault 报告文件；未手动触发研究/刷新（启动自动 catch-up 已记录）。
- 回退：备份 `valuationos.db.bak-20261216-165651` 可恢复迁移前库；代码回退 `research_audit.py` 的 blocked 改动（本文件 untracked，需先有副本/记录）；前端未改。
- 未验证项：前端 UI（测试经理）、首页/详情页实际渲染、旧归档 50、P1 项均未做。
