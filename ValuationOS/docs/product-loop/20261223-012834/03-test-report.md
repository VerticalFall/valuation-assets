# 03 · 独立验收报告：情报台每日总结（2026-12-23）

测试经理只读独立复验（隔离 DB/state 写入仅在 `%TEMP%`；真实 DB/config/vault 未由测试写入）。首轮结论 **FAIL**（核心功能全通过，375px 降级稿卡片溢出 + 台账耗时/预检脱敏两个小问题）；主代理修复后复验 **VERDICT: PASS**。

## 一、首轮 FAIL 摘要

- **F1（主）375px 横向溢出**：`/intel` 375×812 点 12-13 降级稿 chip，`scrollWidth=432 > 375`，操作行宽 399 超卡片 309，“立即生成”按钮右界 432 被裁。原因：`Panel.tsx:41` action 外层 `min-w-0 shrink-0` 不可收缩；`NewsSummaryCard` 操作行徽标/时间/按钮无法换行。
- **F2（次）台账耗时恒 0**：`news_brief.generate` 把起始 `now` 同时传给 `_finish`，真实模型调用 24s 但 `started_at=finished_at`、`duration_ms=0`，`generated_at` 取起始时刻。
- **F3（防御/轻微）**：ledger `preflight_json` 未脱敏、`cli_not_found` 路径可入台账；预检/模型失败保旧稿时 ledger `mode=fallback`（实际未写降级稿）；旧稿 `/api/news/summary/{date}` 固定返回 `prompt_version=v2`；世界板块来源接受全部 11 平台（含微博），未限定世界候选平台。

## 二、修复与复验

| 项 | 修复 | 复验结果 |
|---|---|---|
| F1 | `Panel.tsx:41` → `min-w-0 max-w-full`；`NewsSummaryCard.tsx:257` 操作行加 `max-w-full`；重建 dist | PASS：375px 今日（3 徽标+时间+按钮）、12-13 降级稿、12-11 均 `iw=sw=375`，按钮 right=342 可见；headerSW=headerCW=309；今日 2 个 `ol`、12 个 `li`，`list-style=decimal`、liRight=342 |
| F2 | `generate` 区分 explicit now 与生产时钟；生产完成时 `finished_at/generated_at=_finish_time()`（真实 `datetime.now(TZ)`），duration 从 start→finish；显式 now 测试保持确定性 | PASS：隔离 1.2s 假模型 → `duration_ms=1218, generated_at==finished_at`；真实服务 watchdog 2026-12-23：`started 11:09:23 → finished 11:10:27, duration_ms=63942` |
| F3 | `_compact_preflight`/`_run_payload`/`model_preflight` 对 preflight.message `_sanitize_run_text`；保留旧稿时 ledger `mode=None`；`summary_payload.prompt_version` 取 `meta.prompt_version`；`_source_valid` 世界平台限定 `TR_WORLD_PLATFORMS`（6 个） | PASS：注入密钥/路径的预检 message → raw DB `preflight_json` 无密钥/路径（`****`/`<path>`）；保留旧稿 ledger `mode=null`；`/api/news/summary/2026-12-11` 返回 v1、12-23 返回 v2；`TrendRadar·华尔街见闻/澎湃新闻` 通过，微博/抖音/不存在/AI Hot 拒绝 |

## 三、逐条验收（最终）

### 条目 1 模型预检 — PASS
- `preflight` 分类：无密钥→auth_unavailable、缺模型→missing_model、有密钥→ok、未知→not_configured、local 清空 host env→auth_unavailable、local host env→ok、cli_not_found；`Not logged in`/401 → auth_unavailable；`redact_secrets` 脱敏；`/api/ai/providers`、`/api/news/summary/status` 暴露 preflight 无密钥。
- `generate` 预检失败不调模型、错误带 auth_unavailable、旧稿保留、ledger 脱敏；隔离真实 local CLI E2E 成功（`mode=llm`）。

### 条目 2 排期/补跑 — PASS
- 配置 v4：v3 默认仅四字段迁移（08:05/08:30/09:00/09:30），自定义/env 保留，备份/幂等；真实 config v4、备份 `config.json.bak-20261223-022617`；`/api/settings.schedules.news` 与 `/api/news/health` 显示新时间 + watchdog 09:00；前端源码/dist 无 `15:40/16:10/08:20/15:05` 硬编码。
- 假时钟：`summary_retry_decision` 09:29/09:30/10:00 run、10:01 too_late；watchdog 08:59 before_window、09:00/20:50 run、21:00 missed（mark_missed）、次日 waiting_inputs；早间 retry 08:30/08:31 run、09:01 too_late；jobs 含 `news_summary_watchdog (*/10 9-21)`。
- 真实服务：启动后 watchdog 于 11:09 自动补生成 12-23 总结（见下）。

### 条目 3 数据就绪 — PASS
- 隔离：09:00 partial（AI Hot 12-22、TR 12-23）→ `degraded, mode=llm, readiness=partial, gaps=["AI Hot 数据日为 2026-12-22（总结日 2026-12-23）"]`；补 aihot 12-23 后 09:30 retry→`ok, readiness=ready, gaps=[]`；双源非当日→`waiting_inputs`，无 summary 行/无 md，ledger `data_not_ready/readiness=none`；`_data_section` 含窗口/日期/抓取时间；`status.today` readiness/data_dates 正确。
- 真实 12-23：`degraded/llm/partial`，meta.gaps 同上，data_dates{12-22,12-23}。

### 条目 4 编号双板块格式 — PASS
- 隔离真实模型 E2E（local CLI，临时 DB/state/claude 配置）：`status=degraded, date=2026-12-23, mode=llm`；正文 2373 字符/1161 汉字/0 URL/无体育；`AI 公司动态` 1..5、`世界与宏观大事` 1..5，条目“**标题**｜发生了什么：…｜说明：…（来源：…）”，末尾自动口径；`prompt_version=v2`；未需 fallback。
- 校验 16 组：合法/围栏 JSON 通过；3/7 条、缺/多字段、URL、交易词、孙颖莎（体育）、来源不合规、乱文、3801 汉字、无输入编造均拒绝；空数组通过；降级稿两板块编号、无 URL/孙颖莎/王楚钦/决赛、注“自动降级”；真实 12-11 v1 五段稿仍可读；375px `ol`/`li` 可见。
- 真实 12-23 已生成：两板块 6+6 编号，1262 汉字，无 URL/体育，v2。

### 条目 5 台账/状态 — PASS
- 真实 DB `news_summary_runs` 1 行（catch_up，degraded，llm，duration 63942，partial_data）；`/api/news/summary/runs` 正常；`/api/news/summary/status` 含 today（has_summary/has_valid/has_llm_ok/mode/status/readiness/data_dates/waiting_code/label/detail/last_attempt/next_retry_at/next_watchdog_at）/last_attempt/last_runs/preflight/watchdog。
- 隔离：waiting_inputs 1 条无稿；预检失败首次 fallback+auth_unavailable，二次 failed+preserved；并发 t1 degraded / t2 running（仅 1 条 ledger）；预置 llm+ok 后 retry skipped/preserved 无覆盖；错误/预检脱敏。
- 前端 10s 轮询 status（实测 0.2s/10.3s），仅 GET；显示未到点/生成中/等待/未鉴权/失败/“立即生成”（检查未点击真实 POST）。

### 条目 6 历史入口/文案 — PASS
- `/api/news/summary/history` 倒序 `[12-23,12-13,12-11]`、无 body、note 含“不补写 2026-12-14 至 12-22”；`/2026-12-11` 200、`/2026-12-14` 404、非法日期 400、runs limit 越界 422。
- UI chips `12-23 · LLM·缺源 / 12-13 · 降级 / 12-11 · LLM`；点 12-11 五段稿可读无“增持”；12-13 降级提示；`fdate=2026-12-14` → “当日未生成总结”不串日；无硬编码排期文案。

## 四、回归/构建/状态

- 后端全量：**753 passed, 1 warning**（35.75s）；前端构建成功 `index-PKIApGqe.js` / `index-DwL845KX.css`（同名同字节）。
- UI `/intel` 1440 光/暗、375；`/`、`/leek`、`/reports`、`/settings` 1440/375：无溢出、无 console/pageerror/requestfailed/非预期 4xx（12-14 预期 404 除外）；暗色正常。
- 真实状态：服务 PID 6668/21688，`/api/health` 200；DB `news_summaries` 3 行（12-11 ok/llm、12-13 fallback、12-23 degraded/llm/catch_up）、`news_summary_runs` 1 行；`backend/data/news/summary/2026-12-23.md` 5334B（11:10）；12-11/12-13 md 未变；vault 未触碰；git status 254 项未提交；备份 `valuationos.db.bak-20261223-022700`、`config.json.bak-20261223-022617`。
- 截图：`C:\Users\Administrator\AppData\Local\Temp\vos_reverify\shots\`（intel_375_today_card/1213_card/1211_card、intel_1440_light_card_today/1211/1213、intel_1440_dark、home/leek/reports/settings 1440/375 等）。

## 五、残余与风险（非阻塞）

- local preflight 依赖宿主 `ANTHROPIC_*` 环境；服务器/非宿主启动需配置自定义 provider 或登录 CLI，否则会显示 auth_unavailable（用户已选自定义 provider，尚未配置）。
- 真实 09:00/09:30 定时未等到；本次真实补跑发生在 11:09（机器休眠错过 09:00 后启动看门狗补生成），证明补跑链路；今天为 degraded（AI Hot 12-22 滞后，属真实缺口），双源当日齐全后应升级 ok。
- 世界板块仍接受裸 `TrendRadar` 来源（无输入“输入未覆盖”占位）；12-13 旧 v1 降级稿正文仍含长 URL（历史原样保留）；12-14–12-22 不补写。
- 未做微信/QQ 机器人（backlog）。
