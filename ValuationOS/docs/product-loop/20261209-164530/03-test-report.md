# 独立测试报告（第 1 轮 FAIL → 第 2 轮 PASS）

测试经理：verification 子代理 · 2026-12-09
最终结论：**PASS**（第 1 轮发现两处 UI 缺陷，执行代理修复后第 2 轮独立复验全部通过）

## 通过项（证据摘要）

| 检查 | 结果 | 证据 |
|---|---|---|
| 后端全量测试 | PASS | 69 passed（旧 49 + 新增 20） |
| 原有 49 测试回归 | PASS | 49 passed |
| 前端生产构建 | PASS | 105 modules；仅 >500kB chunk 警告 |
| 输入规范化（41 项对抗断言） | PASS | 整句→AAPL/美股；静态→待核实/自动识别；deliverables 白名单；字段无整句泄漏 |
| 目录去冲突 | PASS | AAPL-2026-12-09 / -2 / -3，不覆盖已有内容 |
| DIR_RE 后缀解析 | PASS | AAPL、00700.HK、000660.KS、600519.SH-…-2、-99 均正确 |
| create_job API 直连二次校验 | PASS | 脏 code/market 清洗；目录不冲突；空公司拒绝 |
| 研报库索引不减少 | PASS | scan 35、db 35、total 35（3 条历史脏记录保留，PM 决定不迁移） |
| 公司联想回归 | PASS | gzmt → 贵州茅台 600519 |
| 后端重启加载新接口 | PASS | 新进程 16:54:54；/api/leek/status 返回 JSON；最终 health ok |
| /api/leek/status 一致性 | PASS | 补跑前 latest=2026-10-29、missing=29、stale=true；补跑后 latest=2026-12-09(degraded)、missing=0、stale=false；15:00 前口径单测通过 |
| scheduler 扩展 | PASS | next_run=2026-12-10 15:00；last_run=2026-12-09/degraded；catch_up=true；cron 正确 |
| 启动补跑真实执行 | PASS | 16:54:55 日志触发；16:57:45 落库；HTML/PNG/_data 归档；live 成功（降级部分为既有回退机制） |
| UI 过期警示/补跑按钮 | PASS | home-stale.png、leek-stale.png、home-after.png、settings*.png |
| 确认单不提交整句 | PASS | Playwright 捕获提交体：market=美股、code=AAPL；静态回退为空/自动识别 |
| 回归与越界 | PASS | 无新增研究任务；无研究付费调用；无提交/回滚/迁移；DB schema 未变 |

截图目录：`C:\Users\Administrator\AppData\Local\Temp\vos-verify\shots\`

## 失败项 1（必修）：确认单交付物按钮解析缺陷

- 现象：`Excel 模型` 按钮始终不显示选中、点击无效；取消其他交付物时会被静默丢弃。捕获提交体 `deliverables="文字报告"`。
- 根因：`frontend/src/pages/ResearchNew.tsx` 新增的 `parseDeliverableText` 以空白分割，「Excel 模型」被拆成「Excel」+「模型」，按白名单重建时丢失。
- 影响：冻结的交付物可能与用户认知不一致；服务端白名单仍兜底（不影响目录安全），但功能缺陷明确。
- 处置：已发回执行代理修复；需测试经理复验。

## 失败项 2（必修到验收口径）：首页 390px 横向溢出

- 现象：390px 下 `scrollWidth=436 > 390`；越界元素为最近研报行右侧 market/日期 meta span（`shrink-0`，宽 383/343），由 3 条历史脏记录的长 market 字符串驱动。干净数据下 390 通过。
- 影响：遗留数据下的移动端展示不达标；不影响桌面与核心逻辑。
- 处置：已要求执行代理在 Home 最近研报/任务行加 `min-w-0` + 市场名截断/换行；不迁移旧数据。需复验。

## 观察（非本批失败）
- SPA 回退会把未知 `/api/*` 路径返回 200 HTML；接口探测需校验 JSON。建议后续让未匹配 API 返回 404（不在本批）。
- 今日补跑为 degraded：EM 指数源失败回退新浪，成交额缺失导致市场/讨论热度固定 50；zt_hist 19 天缺口。状态已如实标记。15:00 稳定性守卫属第 2 项 M 部分，未实现。
- 历史污染标题/研报行仍显示（PM 决定不迁移）。

## 当前服务状态
- 后端 PID 1628，127.0.0.1:8770，health ok；scheduler 正常；韭菜最新 2026-12-09（degraded），missing=0。

---

# 第 2 轮独立复验（修复后）

结论：**PASS**。仅针对上轮两项 FAIL + 最小回归；后端未重启。

- 后端 pytest：69 passed；前端构建成功（dist `index-0WFowqqi.js` / `index-2tQvExie.css`，运行中服务已按请求下发新资源）。
- 确认单交付物（Playwright 四条流程，mock intake/answers，无真实任务/LLM）：
  - 初始 ✓：文字报告、Excel 模型、图表仪表盘；PDF 未选。
  - 取消 Excel 后提交串为“文字报告、图表仪表盘”；恢复后重新包含 Excel 模型；取消图表仪表盘时不再误删 Excel。
  - 提交体与 UI 状态一致；推荐整句未进入提交体（market=美股、code=AAPL）。
- 首页 390px/1440px（当前真实数据含 3 条历史脏记录，未 mock）：`scrollWidth=390/390`、`1440/1440`，无横向溢出；桌面样式无回归。截图：`C:\Users\Administrator\AppData\Local\Temp\vos-recheck\shots\`
- 服务健康；DB 计数无新增（jobs 4 / intake 5 / reports 35 / leek_days 8）；后端日志无 ERROR/Traceback/5xx；无新增付费调用。
- 变更边界：仅 `Home.tsx` 与 `ResearchNew.tsx` 修复；无新提交；后端逻辑/DB/历史目录未改。

**VERDICT: PASS**
