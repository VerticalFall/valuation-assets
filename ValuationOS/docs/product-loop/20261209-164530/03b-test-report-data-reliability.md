# 独立验收报告：P0 韭菜数据采集可靠性与完整性

测试经理：verification 子代理 · 2026-12-09 17:27–17:35
结论：**PASS**（无阻塞项；两项观察不改变验收）

## 关键证据

### 测试与构建
- 后端 `pytest -q`：**77 passed**（上批 69 + 新增 reliability 8）。
- 前端 `npm.cmd run build`：成功（新 assets `index-CC6sGCwg.js` / `index-3wXpQrtb.css`），运行中服务已下发。
- 黄金回归：2026-10-29 = 42/52/30/66/14 不变；scoring.py 未改。

### 2026-12-09 重跑数据（live，17:30:41）
- 四指数均为 **2026-12-09**，来源全部 **腾讯 tx**：上证 amount≈6859.17 亿、深成≈7359.05 亿、创业板≈3209.70 亿、科创50≈997.50 亿。
- breadth：up 993/down 4140，统计日 2026-12-09。
- zt 53 / zb 21 / dt 7；`meta.quality.critical_ok=true`，missing=[]。
- 评分：market_heat 42 / discussion 47 / money_effect 30 / fear_greed 82 / risk_appetite 53（不再因缺成交额固定 50）。
- 台账：12-08=108（修复成功）；11-12～11-18 为 null（超源保留期，不写 0）；覆盖率 **15/20（≥12）**，机会式修复 9 天；修复前已备份 `zt_counts.json.bak-20261209-173041`。
- 归档：新报告 `2026-12-09-全天`（17:31）；旧报告备份 `2026-12-09-全天_backup-20261209-173100`；新 HTML 含 3635.07，无“数据未更新”。

### API / DB / meta 一致性
- `/api/leek/status`、`/api/leek/days`、`/api/leek/days/2026-12-09` 的 quality 与 meta、DB 完全一致。
- latest 2026-12-09 succeeded，stale=false；scheduler last_run=2026-12-09 succeeded，next_run=2026-12-10 15:00，catch_up=true。

### UI
- `/leek` 与 `/leek/2026-12-09`：DataQualityPanel 展示指数当天/成交额/涨跌家数/涨停池/炸板池/涨停历史 15/20/板块/ETF，逐只指数来源 tx；详情列出 5 个 null 日原因。
- `/jobs/d645988550bc`：显示“本机后台进程（无独立窗口）/ events.jsonl / 工作目录 / CC Haha 不出现会话”。
- 390px Home/Leek：scrollWidth=390，无溢出。
- 台账“数据不完整”徽标机制用受控 mock 验证有效；真实历史行 quality=null，暂无徽标（观察项）。

### 回归与边界
- 无新增研究任务（jobs 4）、无研究付费调用；补跑仅一次韭菜叙事小额调用。
- 未提交/推送、未迁移历史目录；DB 仅幂等新增 quality 列；服务重启后 PID 18672，health ok。

## 观察项（非阻塞）
1. 历史 7 行 quality=null，真实台账暂无“数据不完整”徽标；如需历史回填需单独处理。
2. 自动重试“同日一次”状态在内存，进程在 10 分钟窗口内重启会丢失该次重试。
3. 12-04 归档仍无对应 DB 记录（12-07 遗留，未涉及）。
4. 11-12～11-18 超数据源保留期，只能保留 null；覆盖率达标（15/20），报告状态 succeeded 但在降级清单中列出这 5 天。
