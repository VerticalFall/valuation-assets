# 02 · 执行记录：情报台每日总结排期/可靠性/格式（2026-12-23）

用户确认本轮执行：PM 条目 1+2+3+4（P0）与 5+6（P1）；模型鉴权选择“自定义 Anthropic 兼容 provider”（当前尚未配置，本地 Claude CLI 在服务环境下可用）。串行执行：Agent A（1+2）→ Agent B1（3）→ Agent B2（4）→ Agent C（5+6）→ 主代理重启/迁移/冒烟。未提交 git、未改 vault、未触发 live 同步/总结；重启与配置/DB 迁移已按用户批准的本轮范围执行。

## 一、条目 1+2：模型鉴权预检 + 早间排期/补跑（Agent A）

- `config.py`：`CONFIG_VERSION=4`；默认 `news_cron=5 8 * * *`、`news_retry_cron=30 8 * * *`、`news_summary_cron=0 9 * * *`、`news_summary_retry_cron=30 9 * * *`；`news_summary_watchdog_enabled=True`（env 可覆盖）；v3→v4 仅迁移仍等于旧默认四字段，自定义/env 保留、写前备份、原子写。
- `ai_providers.py`：新增只读 `preflight()`（不调模型；local 检查 claude_cmd + 登录态/宿主 ANTHROPIC_*；自定义检查 provider/base_url/model/secret），`classify_model_error`、`redact_secrets`；`/api/ai/providers` 暴露 preflight（无密钥）。
- `news_brief.py`：`generate` 前预检；失败不调用模型，错误带 `auth_unavailable` 等并脱敏；保留旧稿；`mark_missed`；`generate` 仅跳过 `llm+ok`（允许 degraded 升级）；`trigger catch_up` 参与；`status_payload` 增加 preflight。
- `news_scheduler.py`：常量/标签改为 08:05/08:30/09:00/09:30；早间重试按双源当日就绪；`summary_retry_decision` 截止 10:00、仅 `llm+ok` 跳过；新增 `summary_watchdog_decision`/`run_summary_watchdog_scheduled`（09:00–21:00 每 10 分钟，启动 catch_up 后补一次；`_WATCHDOG_LOCK` + generate 锁；21:00 后仅写 missed 不造稿）；APScheduler job `news_summary_watchdog`；`catch_up` 同步后调用看门狗。
- `routers/system.py`、`news_store.py`、`system_map.py`、README、daily-intel-brief SKILL：时间/文案更新；设置页 schedules.news 增加 watchdog 开关/校验/热应用。
- 测试：`test_config_migration.py`、`test_news_schedule.py`、`test_news_brief.py`、`test_ai_providers.py`、`test_news_api.py`、`test_scheduler_config.py`、`test_leek_status.py` 等更新；全量 **720 passed**（A 完成时）。
- 意外与恢复：首次全量测试经 smoke 接口触发了真实 `config.json` v3→v4 迁移；A 从自动备份逐字节恢复（version 3、mtime 恢复、删除新增备份），新增 conftest 护栏（测试只读真实 config）；再次全量确认真实配置未被改。

## 二、条目 3：数据就绪/缺口规则（Agent B1）

- `news_brief.py`：新增 `data_readiness()`、`_digest_usable`；`load_inputs` 增加 `readiness/data_dates/time_window/generated_at`，sources 增加 `fetched_at/parse_status/is_target_day`，gaps 补齐；`inputs_available` 以北京今天为目标；`_data_section` 增加统计窗口/抓取时间/生成时间/就绪状态；`generate` 自动任务目标今天：ready→ok、partial→degraded+gaps、none→`waiting_inputs` 不写 DB/正文（state 写 waiting_inputs/readiness/data_dates/last_error）；手动指定日期仍可生成；meta/input 增加 readiness/time_window/data_dates。
- `news_scheduler.py`：`_morning_data_ready` 复用 `data_readiness`；`summary_retry_decision`/`summary_watchdog_decision` 识别 none→waiting_inputs、partial/ready 允许重试；21:00 missed 判定识别 readiness。
- 测试：`test_news_brief.py`、`test_news_schedule.py` 更新/新增 10 例；全量 **730 passed**。

## 三、条目 4：编号双板块通俗格式（Agent B2）

- `resources/prompts/news_daily_brief.md`：v2，要求模型只输出 JSON：`{"ai_companies":[{"title","what","why","source"}],"world":[...]}`；各 4–6 条；白话、术语解释；来源规范；排除体育/娱乐/明星/普通社会；≤1500 汉字；无外链/交易词。
- `news_brief.py`：`PROMPT_VERSION="news_daily_brief/v2"`；`REQUIRED_HEADINGS=("AI 公司动态（按重要性排序）","世界与宏观大事（按重要性排序）")`；`_select_aihot`（company_matches 优先/行业动态等）、`_select_trendradar`（世界/宏观 6 平台白名单 + 排除词 + 混合平台关键词预筛，platforms_present 仍按 11 平台）；`_clean_text` 去 HTML/URL/实体；JSON 解析（容忍围栏）/严格校验（字段/条数/来源/无外链/无交易词/无体育娱乐/汉字≤1500/无输入不得编造）；`_render_brief` 确定性渲染两板块编号 Markdown；`build_fallback_markdown` 同结构编号（≤1500 字、去 URL/体育娱乐、注明“降级·仅摘录，未做重要性排序”，不覆盖已有 LLM 稿）；旧 v1 五段稿保留可读。
- 测试：`test_news_brief.py` 旧五段断言更新 + 新增 10 例（fenced JSON、校验、体育过滤、URL/HTML、≤1500、输入未覆盖、公司优先、v1 旧稿可读）；全量 **740 passed**；临时 DB 只读核对 12-13 体育条目已排除。

## 四、条目 5+6：台账/状态 + 历史入口/文案（Agent C）

- `db.py`：新增 `news_summary_runs`（id/date/trigger/status/mode/reason/error_code/error/data_dates_json/readiness/started_at/finished_at/duration_ms/model/prompt_version/preflight_json）幂等建表。
- `news_brief.py`/`news_scheduler.py`：每次 auto/retry/catch_up/manual 尝试（含 waiting_inputs/unavailable/skipped/预检失败/模型异常/成功/降级）写台账；错误脱敏、去路径/堆栈；running 409 不记；sync 占用跳过记 skipped。
- `routers/news.py`：新增 `GET /api/news/summary/runs?limit=`、`GET /api/news/summary/history?limit=`；`GET /api/news/summary/status` 扩充 today（has_summary/has_valid/has_llm_ok/mode/status/readiness/data_dates/waiting_code/waiting_label/waiting_detail/last_attempt/next_retry_at/next_watchdog_at）、last_attempt、last_runs、readiness、watchdog 信息；`/api/news/health` 增 watchdog_next_run/enabled。
- 前端 `NewsSummaryCard.tsx`：10s 轮询 status；显示生成中/待重试/等待输入/未鉴权/失败原因与下次总结/重试/看门狗时间；新增“立即生成”（POST `/api/news/summary/run?force=1`，202 刷新、409 提示，不触发同步/研究）；历史总结 chips（12-11/12-13；12-14 显示“当日未生成”；按日 `GET /api/news/summary/{date}`）；Intel/Settings/DailyTasksSection 排期文案动态取 health/schedules；清除前端 `15:40/16:10/08:20/15:05` 硬编码；`index.css` 为 `.news-md.report-md ol/ul` 恢复 list-style/缩进/li::marker（条目 4 遗留）。
- 测试：`test_news_brief.py`/`test_news_api.py` 新增 13 例；全量 **753 passed**；前端构建成功 `index-C0dVy1T3.js` / `index-DwL845KX.css`。

## 五、主代理重启/迁移/冒烟（02:26–02:27）

- 备份：DB `backend/data/valuationos.db.bak-20261223-022700`（integrity ok，32 表；含已存在的空 `news_summary_runs`）；配置迁移自动备份 `backend/data/config.json.bak-20261223-022617`。
- 重启：停止 PID 20316/20224；旧日志另存 `server.out.log.prev-20261223-022700`/`server.err.log.prev-20261223-022700`；02:26:17 启动新 uvicorn（launcher PID 10632，子进程 18824）；`/api/health` 200（0.7.0）。
- 迁移结果：`config_version=4`；`news_cron=5 8 * * *`、`news_retry_cron=30 8 * * *`、`news_summary_cron=0 9 * * *`、`news_summary_retry_cron=30 9 * * *`、watchdog=True；DB 32 表；`news_summary_runs` 0 行；`news_summaries` 仍 12-11/12-13。
- API 冒烟：`/api/news/health` next 08:05/08:30、summary 09:00/09:30、watchdog 09:00；`/api/news/summary/status` `today.waiting_code=before_window`、readiness=partial、data_dates ai 12-22/tr 12-23、preflight ok（local）；`/api/news/summary/history` 返回 12-13/12-11；`/api/news/summary/runs` 空；启动日志 `资讯调度启动：晨间 5 8...；总结 0 9...（看门狗 09:00-21:00 每 10 分钟）`，catch-up 跳过 recent_sync。
- 说明：服务环境下本地 Claude CLI 经 `run_claude_p('只回复两个字：正常')` 实测返回“正常”（宿主 ANTHROPIC_* 环境可用），因此当前 preflight ok；用户选的自定义 provider 尚未配置。若服务从非宿主环境启动/服务器部署，需配置 provider 或登录 CLI，否则会显示 auth_unavailable。
- 当前状态：服务运行（PID 10632/18824）；git status 252 项未提交；前端 dist 新 hash；未提交。

## 六、约束与回退

- 未提交 git；未改 vault 报告文件；未触发 live 同步/总结/研究（启动仅自动调度；news catch_up 01:25 已 recent_sync 跳过）。
- 回退：DB 备份 `valuationos.db.bak-20261223-022700`；config 备份 `config.json.bak-20261223-022617`；代码回退本轮改动（需保留用户/ChatGPT既有改动）；前端回退旧 dist。
- 未验证：真实 9:00 定时出稿（需等到 09:00 或假时钟/隔离实跑）；真实 provider 未配置；前端 UI 由测试经理复验。
