# 02 · 执行记录：研究耗时 / 巴菲特框架 / 宏观商品与图表（2026-12-11）

执行层：general-purpose 子代理（exec-macro、exec-research、exec-buffett）。用户确认范围：三大板块全部执行；研究仅 P0（R1/R2）；巴菲特 skill 增量修订（S1/S3/S4/S5）；宏观新增 06:40 晨间刷新 + 08:30 重试。未提交 git；未新增依赖；未回滚既有未提交改动。

## 一、宏观：M1–M4（exec-macro）

### 代码
- 新增 `backend/app/services/macro/scheduler.py`：宏观晨间 `40 6 * * 2-6` + 重试 `30 8 * * 2-6`（Asia/Shanghai），APScheduler 单例、`replace_existing`、`max_instances=1`，随 lifespan 启停。
- `backend/app/services/macro/refresh.py`：catch-up 改为周二至周六 07:00 后当天无成功 run 即补跑（`morning_missing`）；status 扩展 `next/next_retry/next_runs/scheduler/last_run/last_success/last_dates/errors/note`。
- `backend/app/services/macro/store.py`：`runs_finished_on/successful_run_on/latest_success_run`、retry trigger。
- `backend/app/services/macro/stats.py`：美市锚 `us_anchor=max(sp500,nasdaq)`；页面级/序列级 stale 与 1 日黄色提示；金油比腿 stale 继承；`available_from/lag_days/lag_note`；降采样改为保首末 + 全局极值 + 事件日 + 桶内极值。
- `backend/app/main.py`：启动/停止宏观调度；保留 15:10/19:30 钩子、启动补跑、手动刷新、单运行锁。
- 测试：`backend/tests/test_macro_scheduler.py`（新增，cron/重试/幂等/US 假日）、`test_macro_api.py`（stale/lag/ratio/降采样）。全量 **539 passed**。
- 文档：`system_map.py` macro 元数据（06:40/08:30、钩子、端点）、README“海外与商品”、DESIGN 图表清单。

### 前端
- 新增 `components/charts/MacroSeriesChart.tsx`、`components/macro/CommodityTrendPanel.tsx`；Macro 页商品区新增“商品与风险走势”：黄金/布伦特/铜/美元指数/VIX 五张独立 1/3/5Y 图 + 金油比全宽连续图；卡片保留摘要。
- 状态行/轮询：最近成功/下次 06:40/08:30、stale/lag 提示、公式与数据日；复用 `/api/macro/overview`，无新 series 端点；无双轴/插值/补 0；首绘一次、reduce 静止；桌面 2 列、390 单列。
- 构建：`index-C8EPyjAE.js` 907,848 B（gzip 274.66 kB）/ `index-C0KBgQFd.css` 96,494 B（gzip 17.23 kB）；截图 `shots/after-macro/`（mica 亮/暗、paper 亮、390、5Y、hover、reduce）。

### 真实数据更新（已批准的 1 次）
- 12:54:36 重启加载新调度；启动补跑自动执行（未手动 POST）：run `c5660f23…`，trigger=catch_up，succeeded，9.0s，写 43,858 行，errors 空；下次 2026-12-12 06:40/08:30。
- 11 条序列推进到 **2026-12-10**：1Y 4.70%/5Y 4.78%/10Y 4.93%/30Y 5.30%；SP500 7046.57、NASDAQ 23334.34；XAU 3682.70、Brent 89.56、Copper 550.40、DXY 105.68、VIX 26.23；金油比 41.12；overview stale=false、as_of.us=12-10。
- 其他模块自动补跑均跳过，无手动触发。

## 二、研究 P0：R1+R2（exec-research）

### R1 文字报告先行 + 早期可见
- `backend/resources/prompts/buffett_research.md`：先写 MD 到 OUT_DIR，再做 Excel/仪表盘/PDF；数字修订同步更新 MD 并记录修订时间；禁止把 MD 拖到最后；禁止临时 pip/npm 安装（提示词约束，非 R3 工具链改造）。
- `buffett_research_quick.md`：仅补充“交付物仅文字时跳过 Excel/仪表盘/PDF”的范围条件，业务深度未改。
- `backend/app/services/research_jobs.py`：运行时 daemon 每 5s 探测交付目录，首个 MD 出现 → 原子写 `report_ready.json`、emit `report_ready` 事件、触发一次 `reports_index.scan_all()`（失败吞掉）；任务结束/取消/失败 finally stop+join；完成后正常全量扫描（幂等）。
- API：job detail 新增 `report_ready_at/report_ready_files`（旧任务 null/[] 兼容）；事件流新增 `report_ready`。
- `JobDetail.tsx`：运行中显示“初稿已交付”徽标/横幅/时间/打开链接；完成后仅保留初稿时间。
- 测试：新增 `test_research_report_ready.py`（9 例）、`test_research_quick.py` 扩展；全量最终 **550 passed**。

### R2 耗时口径 + 三档预设
- `ResearchNew.tsx`：三档预设——仅文字（full+MD，标注“目标约 10–12 分钟 · 待实测”）、核心（quick）、全套（full）；删除无实测依据的“10 分钟 / 30 分钟以上 / 30–120 分钟”文案，改用库内实测：quick 2.8–4.1 分钟（2 次）、full 25.2–29.0 分钟（2 次），注明样本与取决于数据/交付物。
- 切换 quick/full 不再重置勾选，并提示会保留；预设同时设定模式+交付物；右侧“完成后你会得到”随勾选变化；仅文字不显示/承诺 Excel/PDF。
- 后端 `normalize_deliverables` 接受 full+仅文字（新增测试），未放宽数据/评级约束，API 兼容。
- 构建（最终）：`index-ChTwA6l0.js` 912.59 kB（gzip 276.20 kB）/ `index-DZ2s7f2g.css` 96.77 kB（gzip 17.26 kB）；截图 `shots/after-research/`（三档 1440 亮/暗、390、切换保留、JobDetail 完成态与初稿 mock）。

### 限制
- **未发起真实研究**；full 12 分钟 MD 的真实 A/B 验收未做，需用户另行批准；初稿探测仅临时目录/mock 验证。
- 仅文字预设无真实样本，UI 已标“待实测”；full 原 2 个样本。
- 后端重启两次（13:04:39、13:07:29）加载 prompt/代码，避开定时窗口；最终 health ok（PID 17124）。

## 三、巴菲特 skill 增量修订（exec-buffett）

- 备份：`V\大土豆开源最新文件\估值skills（持续更新）\巴菲特skills-改良版\skills\buffett_backup-20261211-124933`（完整原目录，diff 校验一致）。
- 修改 4 文件（+36/−1 行）：
  - `references/10-valuation-and-industry.md`：原 8 类行业表新增 6 行（券商、交易所、地产开发、地产REITs/持有型物业、创新药/18A、亏损/负现金流），补 A/H 口径（少数股东、永续债、H 股折价、ST/停牌、汇率）；新增 SBC 真实成本/稀释敏感性；新增 Ke/WACC 公式、Rf/ERP/β/Kd 来源与日期、币种匹配、g 上限、TV 占比>75% 降置信+±1% 敏感性/反转测试。
  - `references/06-valuation-capital.md`：首屏中英双语“历史资料，不作定价依据；固定倍数/固定折现率/固定折扣不再作为规则”。
  - `references/08-industry-playbooks.md`：科技/互联网补充 SBC 一致性一句。
  - `SKILL.md`：version 2.2.0 + 变更记录（S1/S3/S4/S5；S2/S6 未含，待下一批）。
- 静态检查：14 行行业表、WACC/SBC/TV 关键词、06 警示、必读 09/10/11 链路、无买卖指令/外链；未改 app prompt/代码/数据；未跑研究。
- 未做（等待下一批）：S2 quick 数据底线、S6 评级词表统一、05/07/08 固定阈值清理。

## 四、工程状态与偏差

- 测试：宏观后 539 → 研究后 **550 passed**（1 warning 为环境依赖弃用提示）。
- 构建：最终 `index-ChTwA6l0.js` / `index-DZ2s7f2g.css`，无新依赖；服务运行中（13:07 重启，PID 17124）。
- 未提交 git；未回滚工作区既有改动；未改 `backend/data` 业务内容（宏观 43,858 行更新为获批的每次刷新；研究 jobs 未新增）。
- 偏差：R1 prompt 增加了“禁止临时 pip/后台安装”的提示词约束（属 R3 的提示词层，未做工具链改造）；真实研究 A/B 未执行；宏观晨间 stale 日期窗口按 Tue–Sat；仅文字预设待实测。
- 回退：宏观移除新 scheduler 启停/恢复旧 catch-up，前端移除新 Panel；研究恢复 prompt/代码与旧 UI；skill 用备份目录覆盖恢复。均无 DB 迁移。
