# 03 · 独立验收报告：门户/排期/韭菜/国家队/情报（2026-12-11）

测试经理（verification，只读）：独立复验；未修改源码/数据/配置；未触发手动同步/刷新/研究；未重启服务（验收者）。初始窗口 19:10–19:39；服务 PID 8632（18:32 启动）；最终构建 `index-B0QUN9jz.js` 940,809 B / `index-DCQiEEUq.css` 97,233 B。

## 一、初始结论：FAIL（1 项阻断 + 2 项轻量 + 1 项时序 PARTIAL）

### 通过项（摘要）
- **市场温度/行情**：API `close=3989.75 @12-11`、`temp=35.8 / PE 13.02 / 中国10Y 1.5173% @12-11`、`pending=false`；五因子权重不变；Home 主区无 12-09 误导（静态参考降入折叠）；1440/390、亮暗、mica/paper 截图核对一致。
- **排期配置**：leek 15:05 + 15:35/16:35/17:35（窗口 18:30）；national 21:30/22:30 + 16:00/18:30/20:00 就绪探测；dividend 19:30/20:30/22:45；news 08:20/09:00、15:05/15:35、summary 15:40/16:10、evening 关；macro 06:40/08:30。config v3、备份存在、自定义迁移保留。
- **韭菜**：12-11 succeeded，67/60/60/87/15、critical_ok；指数 4/4、成交额、涨停 57/炸板 15/跌停 12（乐咕）、板块 90、ETF 16/16；无 99-3i/固定 L1-L5/fake 0；跌停两源差异如实标 degraded；公式/权重未改，10-29 金标准保留。
- **国家队**：11,896=16只ETF全体持有人总规模、非持仓；cum_net=6,985.4（沪市11只/2026-07-01）、net_sse=36.3、持仓估算 7,498–10,870；深市 asof=11-06、stale；Home/详情标签/方向（正红↑/负绿↓）正确。
- **情报**：AIhot 12-11 12 条官方直连；TrendRadar 12-11 254 条 newsnow 快照/11 平台；summary 12-11 ok/llm；历史 162 天、缺口 10-15/12-03；技能文件存在；运行链路无 VerticalFall/codeload/gh-proxy；前端旧 22:30 文案清空。
- **前端**：Home/National/Settings/Intel × 1440/390 × 亮暗 × mica/paper 共 32 组合：console/pageerror/4xx/5xx/横向溢出均为 0；XSS 测试通过；SPA 路径穿越 404；数据与 API 一致。
- **工程**：pytest 640 passed（初始）；build 与线上 hash 一致；无新 git commit；配置 v3/备份；无研究任务/测试触发 POST；写入均可归因。

### 失败/部分项
1. **【阻断】红利 19:30 定时未执行**：截至 19:41，`next_run` 仍停在 19:30，今日 `dividend_refresh_runs` 0 行，日志无 “Running job”/红利完成记录；20:30/22:45 亦存在不触发风险。影响：今日红利数据停在 12-10，排期验收失败。
2. **【轻量】总结 body 含 URL**：`/api/news/summary/latest` 的 `body_md` 自动数据口径段含两个 https 归属链接（UI 已剥离，但 API body 不满足“无 http”实现要求）。
3. **【轻量】requirements.txt 显示新增 pypinyin>=0.53**：包在 12-08 已安装且已在用，非本轮新安装；相对 HEAD 的清单差异属于既有未提交改动，验收标 FAIL 属口径问题。
4. **【时序 PARTIAL】国家队 16:00/18:30 就绪探测未执行**：服务 18:32 才启动，两次探测时点已过；20:00 尚未到；16:00 无官方全量 run 符合设计。

## 二、后验收修复（19:42–19:45，待 20:30 复验）

1. **红利调度看门狗**
   - `backend/app/services/dividend_scheduler.py` 新增独立 `dividend-watchdog` 线程与纯函数 `watchdog_actions()`：主跑/重试/终版时点 +5 分钟仍无对应 run（或 APScheduler 漏触发）时，由独立线程兜底执行；已存在 run/成功/运行中则跳过。看门狗随 scheduler 启停；status 新增 `watchdog_alive`。
   - 新增 `backend/tests/test_dividend_watchdog.py`（6 例：主跑漏触发、5 分钟宽限前后、失败后等重试、重试已试、终版、成功/运行中/周末）。全量 pytest **646 passed**。
   - 19:43:47 重启加载修复；启动 catch_up 实际运行（19:43:47→19:44:32，**degraded**，今日份额仍未齐）——今日数据链路已恢复；`watchdog_alive=true`；`next_run=12-14 19:30`、retry 20:30、final 22:45。
2. **总结 URL**：`news_brief.py` 自动数据口径段去掉归属 URL；19:44 重新生成 12-11 总结，`status=ok/mode=llm`，`body_md` 中 `https?://` 计数 **0**；UI 无需变化。
3. **国家队 20:00 探测**：新服务已启动，20:00 就绪探测应执行；待复验。
4. **pypinyin**：无需修改；属既有未提交依赖声明，实际未新安装。
5. 前端构建未变（最终 hash 同上）；未提交 git。

## 三、待复验（已授权后台进行）

- 20:30 红利重试：检查 APScheduler 日志/台账或 20:35 看门狗日志，至少一个实际执行证据（retry 或兜底）；若两者均无，仍 FAIL。
- 20:00 国家队 readiness 探测：`/api/national-team/readiness` 历史/probe_at 应出现 20:00。
- 复跑 pytest（646）与 build hash、确认总结 body 无 http 且不计 health/coverage、确认此前 PASS 项未回退。
- 最终 VERDICT 以复验结果更新；在此之前本轮不宣称 PASS。

## 四、数据/写入归因（初始窗口）
- 18:32 重启及启动补跑：市场 close 快照 3989.75、18:40 官方估值成功（35.8/12-11）、leek catch_up succeeded（67/60/60/87/15）、volume/macro 钩子（12-11）。
- 18:33 受控手动 news sync（AIhot+newsnow 12-11）+ summary；19:28 company 缓存预热（启动线程，旧缓存 error）；19:43 重启、19:43–44 红利 catch_up degraded、19:44 summary 重生成。
- 无研究任务、无测试触发 POST；19:30 红利任务未触发（已修复中）；19:30–19:41 无其他业务写入。

## 五、复验更新（20:36，最终结论）— **VERDICT: PASS**

针对上一节的阻断/轻量/时序项，测试经理在同一运行上只读复验，结果：

1. **红利看门狗**：代码/6 项单测/线程存活均通过；`watchdog_actions()` 在 20:34 返回空、20:35 在“仅 catch_up degraded”场景返回 `["retry"]`；有 retry running/succeeded 时不重复。`watchdog_alive=true`。
2. **19:43 catch_up**：台账存在 `trigger=catch_up / degraded / 19:43:47–19:44:42`；指数 3/3 为 12-11，ETF 0/4（份额表获取失败）→ stale；next/retry/final 正确推进。
3. **20:30 重试实际执行 PASS**：日志 20:30:00 “Running job run_retry_scheduled”；台账新增 `trigger=retry / degraded / 20:30:00–20:30:50`；20:31 后 `retry_next_run` 推进至 12-14；20:35 看门狗正确未重复。degraded 原因是 ETF 份额未齐（数据源时序），**不是调度漏触发**。22:45 final 尚未到点。
4. **20:00 国家队就绪探测 PASS**：日志 20:00:00 Running job run_readiness_probe；`/api/national-team/readiness` `probe_at=20:00`、`status=pending`、`latest_share=12-10`；未触发全量 national run。
5. **总结修复 PASS**：`body_md` http 计数 0；12-11/ok/llm（19:44 重生成）；summary 不在 health/coverage。
6. **工程 PASS**：pytest **646 passed**；构建 `index-B0QUN9jz.js` 940,809 B / `index-DCQiEEUq.css` 97,233 B，线上一致；复验未重启/未修改/未手动触发；服务 20:36:38 health ok。
7. 初始的 pypinyin 清单项为既有未提交声明（12-08 已安装使用），非本轮新安装；不阻断。
8. 剩余运营观察：19:43/20:30 红利为 **degraded（ETF 份额未齐）**，22:45 final 将在今日晚些重试；这是数据源可用性，不是调度。看门狗已提供主跑/重试/终版漏触发兜底。
