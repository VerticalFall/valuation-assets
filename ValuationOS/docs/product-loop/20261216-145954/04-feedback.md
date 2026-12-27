# 04 · 产品反馈：研究可信度整改第一批（2026-12-16）

## 一句话结论

本轮两项（真实库迁移/受控启动、单位换算阻断评级）已完成并**独立验收 PASS**。系统比开始时更可信：服务恢复在线，真实库完成增量迁移且数据不丢；宁德 v2 的 10 倍“元/Wh”错标被审计识别为 `blocked`，首页/研报库/详情页头不再显示“增持”，v1 旧价报告仍 blocked。其余 P1 项本轮未做；启动自动补跑受外部网络影响有超时失败（与本轮代码无关）。

## 做了什么

- **真实库迁移 + 启动验收（PM #3）**
  - 备份 `backend/data/valuationos.db.bak-20261216-165651`（integrity ok，迁移前 26 表/37 行）。
  - 隔离副本演练：26→31 表、`reports` 21→23 列、行数不变、重复执行幂等。
  - 真实库迁移：31 表、`report_snapshots` 38、`report_checks`/tracking 0、`reports` 37 行、`jobs` 6、`leek_days` 11；`integrity_check=ok`。
  - 16:57 首启、17:02 为新代码重启；`/api/health` 200（0.7.0），`/api/reports`、`/api/leek/status` 200。
- **单位换算阻断评级（PM #1）**
  - `research_audit.py`：`unit_conversion`/`unit_inputs` 改为 `blocked=True`；新增 `_check_unit_sheets` 扫描工作簿 `销量（GWh）`/`单位收入（元/Wh）`/`营业收入（亿元）`，按期间对齐复算并定位 `sheet!单元格`。
  - `test_research_audit.py`：新增/更新 5 个用例；目标测试 21 passed，全量 **688 passed**。
  - `POST /api/reports/scan` 重扫：audit blocked 3 / review 34；宁德 v2 `audit.status=blocked`、API `display_rating=null`（原文 `rating=增持` 保留追溯）；v1 仍 blocked（stale_price 2026-03-16 距报告日 268 天）。

## 验证结果

- 测试经理结论：**PASS**（无失败项）。
- 关键证据：全量 pytest 688 passed；前端 `npm.cmd run build` 266ms，dist hash 与构建前一致；9 个页面（门户/研报库/宁德详情/韭菜/新建研究/红利/任务页/暗色）全 200，console/pageerror/requestfailed/4xx+/横向溢出均为 0；截图在 `%TEMP%\vos_ui_verify_20261216\`。
- 宁德 v2 只读 audit：blocked，5 条 `unit_conversion` blocked（正文第 168 行 + Excel `生意与护城河!B7/C7/D7/E7`，对应 `财务与现金流!E6/F6/H6/G6`），DB audit 与 fresh audit 完全一致。
- 备份/幂等/无数据丢失全部通过；vault 10 文件 sha256 未变；`git status` 245 项与基线逐行一致（未提交）。
- 说明：详情页下方原始正文与折叠历史快照仍保留“增持”原文（页面注明“仅供追溯”）；页头摘要/徽章/印章/安全边际均为“暂缓”。

## 指标变化

- 后端测试：688 passed（本轮新增 3 个用例；上一轮 646 → 本轮 688 含今日 ChatGPT 新增）。
- 前端构建：`index-CA3ax5Kv.js` / `index-qx8mm0sE.css`，hash 不变。
- 数据一致性：`reports` 37 行、audit blocked 3 / review 34；`report_snapshots` 38（v2 审计从 review→blocked 追加 1 条快照，重复重扫稳定 38）。
- 服务：health 200；启动时自动补跑 leek 12-16 因 legulegu 超时/无缓存失败，dividend catch_up 仍 running（csindex/sse 超时），market/margin 超时；均为外部网络原因。

## 遗留与下一轮建议

- **未做（用户本轮未选）**：发布前核验闸门 + “重新研究/标记无效”（PM #2）；评级词表补齐 + legacy 待办剥离（PM #4）；`research.json` 契约 + quick 最小核验（PM #5）；红利看门狗 `too_late`（PM #6）；韭菜旧归档 50 展示分层（PM #7）；市场温度历史验证/跟踪扩展暂缓。
- **新发现/观察**：`report_snapshots` 因 audit 变化追加（38）；详情页原文仍含“增持”（设计保留）；单位检查覆盖面有限（特定文字/表格标签）；`with db.connect()` 未显式关闭连接（Windows 临时副本清理受影响，非本轮引入）。
- **推荐下一批**：先做 PM #4（评级词表 + legacy 待办剥离，S–M，直接回应“很多评级为空/36 份待核验噪声”），再做 PM #2（发布前闸门 + 重跑/标记无效，M–L，解决旧报告不能处置）；P1 看门狗/旧 50 可随批带上。
- **运维提醒**：服务运行中；启动自动补跑仍在进行，若不需要可等其结束；真实库已有备份，回退可用。

## 风险与回退

- 回退：恢复 `backend/data/valuationos.db.bak-20261216-165651`（需停服务并清理旧 `-wal/-shm`）；代码回退 `research_audit.py` 的 blocked/Excel 检查改动；前端未改。
- 未提交 git；工作区 245 项改动保留；旧日志另存 `backend/server.err.log.prev-20261216-165728`、`server.out.log.prev-20261216-170300`、`server.err.log.prev-20261216-170300`。
- 服务当前 PID 18012/19432；`/api/health` 200。
