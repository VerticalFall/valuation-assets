# 04 · 产品反馈：情报台每日总结排期/可靠性/格式（2026-12-23）

## 一句话结论

情报台 6 项改造已完成；首轮独立验收 FAIL（375px 降级稿卡片溢出、台账耗时恒 0、预检脱敏/旧稿口径三个问题），修复后复验 **PASS**。每日总结改为北京时间 **08:05 采集、08:30 复采、09:00 生成、09:30 重试**，带 09:00–21:00 看门狗补跑；当前服务已用新链路在 11:09 自动补生成今天（12-23）的编号双板块总结（LLM，因 AI Hot 数据日滞后为 degraded），证明“错过 9 点会自动补”。

## 做了什么（对应 PM 条目 1–6）

- **1 模型预检**：`ai_providers.preflight`（local/自定义 provider 的 not_configured/auth_unavailable/missing_model/cli_not_found）、错误归类/密钥脱敏、`/api/news/summary/status` 暴露预检；`generate` 预检失败不调模型、保留旧稿、错误明确。
- **2 排期/补跑**：config v4（news 08:05、retry 08:30、summary 09:00、retry 09:30；watchdog 开关）；下午 15:05/15:35 仅刷新资讯；看门狗启动时 + 09:00–21:00 每 10 分钟，21:00 后 miss 不造稿；早间同步重试按双源就绪；后端/文档清理 15:40/16:10。
- **3 数据就绪**：ready（双源当天）/partial（单源当天，另一源最新 digest + gaps + degraded）/none（waiting_inputs 不写稿）；`meta.gaps/data_dates/readiness`、口径含窗口/日期/抓取时间；09:30 新数据补齐升级 ok。
- **4 编号双板块格式**：prompt v2 + JSON（ai_companies/world），代码确定性渲染两板块各自 1..N 编号、标题/发生了什么/说明/来源；≤1500 汉字、无 URL/交易词、世界板块剔除体育娱乐；降级稿同结构、不覆盖旧 LLM 稿；旧 v1 五段稿保留可读。
- **5 台账/状态**：`news_summary_runs` 记录每次尝试（含 waiting_inputs/unavailable/skipped/预检失败/模型异常/成功/降级），脱敏去路径；`/api/news/summary/status` 今日状态/等待原因/下次重试/看门狗；卡片 10s 轮询、生成中/待重试/等待输入/未鉴权/失败原因 + “立即生成”。
- **6 历史入口/文案**：`/api/news/summary/history`（12-23/12-13/12-11 倒序） + 卡片历史 chips；12-14 显示“当日未生成”，不串日；排期文案全部动态取，前端无硬编码 15:40/16:10/08:20/15:05；有序列表样式恢复（桌面/375px）。

## 验证结果

- **最终 VERDICT: PASS**（首轮 FAIL → 修复 F1/F2/F3 → 复验 PASS）。
- 关键证据：全量 pytest **753 passed**；前端构建 `index-PKIApGqe.js` / `index-DwL845KX.css`；`/api/health` 200。
- 真实补跑：服务重启后 11:09 watchdog 自动生成 12-23 总结（`mode=llm, status=degraded, trigger=catch_up`，AI Hot 12-22 + TrendRadar 12-23 缺口，1262 汉字，两板块 6+6 编号，无 URL/体育）；台账 `started 11:09:23 → finished 11:10:27, duration_ms=63942`。
- 修复验证：375px `scrollWidth=375`、立即生成按钮可见；生产时钟 duration/generated_at 正确；preflight_json 脱敏无密钥/路径、保留旧稿 ledger `mode=null`、12-11 旧稿返回 v1、世界平台限定 6 个；UI 1440/375/暗色无溢出无错误；历史/空态正常。
- 说明：12-23 目前为 degraded（AI Hot 数据日 12-22 滞后；属真实数据就绪结果），双源当日齐全后 09:30/看门狗会升级 ok；12-14–12-22 不补写；12-13 旧 v1 降级稿正文仍含长 URL（历史原样保留）。

## 指标变化

- 后端测试：753 passed（本轮新增/更新约 65 例；含 config v4、预检、排期/看门狗、数据就绪、JSON 校验/降级、台账/状态/历史）。
- 前端构建：`index-PKIApGqe.js`（981.9 kB / gzip 294.6 kB） / `index-DwL845KX.css`（99.3 kB / gzip 17.6 kB）。
- 数据：`news_summaries` 3 行（12-11 ok/llm、12-13 fallback、12-23 degraded/llm）；`news_summary_runs` 1 行；`news_digests` AI Hot 12-22、TrendRadar 12-23。
- 定时：next 08:05/08:30、summary 09:00/09:30、watchdog 每个 10 分钟（9–21 时）。

## 遗留与下一轮建议

- 用户选的自定义 Anthropic 兼容 provider 尚未配置；当前服务进程继承宿主 `ANTHROPIC_*`，本地 CLI 可用（preflight ok）；换机器/服务器启动必须配置 provider 或登录 CLI，否则会显示未鉴权。
- 真实 09:00 定时未等到点；本次 11:09 补跑验证了 watchdog；建议观察下一个交易日 08:05/09:00/09:30 的真实运行。
- 12-23 总结 degraded（AI Hot 12-22 滞后）；09:30/看门狗在数据补齐后升级。
- 世界板块来源仍接受裸 `TrendRadar`（输入未覆盖占位）；12-13 旧 v1 降级稿 URL 原样保留；12-14–12-22 不补写。
- 微信/QQ 机器人联通继续作为 backlog；可复用本次 summary API / 通知模块。
- 上一轮未做 P1 项仍在：发布前核验闸门 + 重跑/标记无效、评级词表 + legacy 待办、研究 `research.json` 契约、红利看门狗 `too_late`、韭菜旧归档 50 展示。

## 风险与回退

- 备份：`backend/data/valuationos.db.bak-20261223-022700`；`backend/data/config.json.bak-20261223-022617`；旧日志另存 `server.*.log.prev-20261223-022700`。
- 回退：恢复 DB/config 备份（停服务后）；回退本轮代码；前端回退旧 dist（回退前 hash `index-C0dVy1T3.js`/`index-DwL845KX.css`，本轮修复后为 `index-PKIApGqe.js`）。
- 未提交 git（254 项改动保留）；服务运行 PID 6668/21688；未改 vault。
