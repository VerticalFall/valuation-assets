# 估值工坊 ValuationOS · 产品评审报告（2026-12-09，只读）

> 评审对象：当前工作区（含未提交改动）与运行中的服务 http://127.0.0.1:8770（v0.6.0）。
> 取证：代码通读、SQLite 只读、events.jsonl 聚合、只读 API、headless Chrome 截图、git 状态与环境变量核验。未修改项目文件。
> 截图：`C:\Users\Administrator\AppData\Local\Temp\vos-review\`

## 一、本轮结论

1. 快速研究闭环已成立并被真实验证：美的 4 分 06 秒 / 34 回合 / $2.99；苹果跨断点 3 分 28 秒 + 39 秒 / 34+9 回合 / 约 $3。默认快速模式方向正确，不必再扩功能面。
2. 两条核心信任链失守：
   - 确认单把 LLM 推荐答案整句写入 code/market，进而污染任务标题与 Obsidian 目录，3/3 工坊报告受影响；
   - 韭菜每日闭环尚无一次可证实的 15:00 生产运行；首页把 41 天前的 2026-10-29 当“最近一期”，12-09 交易日已漏跑，且 `leek_catch_up=false`。
3. 完整模式真实成本被依赖安装与后台任务拖尾放大：28 分 58 秒中，主流程 23 分 06 秒，约 11 分钟用于 pip 安装，末尾 5 分 52 秒后台安装拖尾；85 次 Bash。
4. 下一轮优先做「数据与信任」和「每日习惯闭环」，不是加新功能。

## 二、事实核验（摘要）

| 项 | 结论 | 证据 |
|---|---|---|
| 快速模式参数 | 45 回合 / 12 分钟 / effort low / 默认不含 PDF；已有两次成功实测 | research_jobs.py:23-24,227-233；jobs 3ae9bab760e5、72985dfa5170 |
| 完整模式 28m58s / 120 回合 / 85 Bash | 成立；主段 23m06s / $12.5448，另有 1 回合尾段 | d645988550bc events |
| 港股/美股联想 | 失败（0 条），A 股 5583 条；每小时重试 | company_list.json sources |
| 认证 | 进程环境变量（DeepSeek 兼容），无独立凭证文件 | agent_cli.py:16-22；backend/data/claude 无 credentials |
| 回补 6 天 | 每天 3 维降级：市场热度（仅成交额）、赚钱效应与恐贪固定 50 | leek_days 查询 |
| 15:00 数据稳定 | 乐咕日期不一致仅降级仍打分；空涨停池当 0 参与计算 | fetch.py:200-215,243-279 |
| 测试 | 49 例（40 函数 + 参数化） | backend/tests |
| 韭菜新鲜度 | 最新 2026-10-29；10-30～12-09 共 29 个交易日无记录；12-09 漏跑 | /api/leek/days、scheduler next_run 12-10 15:00 |

未验证：CC Haha 会话列表隔离效果、港股/美股原始限流错误、15:00 实盘稳定性、`--effort` 在 DeepSeek 端生效度、CLI 成本与账单一致性、完整模式第二次 init 触发机制。

## 三、改进清单（Top 8，按收益/成本排序）

### 1. 研究输入结构化，堵住整句答案进目录/标题（P0，S/M）

- 影响：3/3 工坊任务与研报库记录被污染；目录如 `…是_按美股_NASDAQ_研究_美元计价_US_GAAP_口径\是_AAPL_纳斯达克_无类别歧义-2026-12-08`；标题被整句污染；390px 下横向溢出。
- 证据：`ResearchNew.tsx:132-140` 把 `q.recommend` 整句作为答案；`intake.py:18-24` 静态 recommend 是句子；`intake.py:99-125`、`research_jobs.py:152-184` 原样透传到目录/标题；DB `jobs.params.code="是，AAPL（纳斯达克），无类别歧义。"`。
- 改动：前端确认单 market 用枚举、code 仅接受合法代码/空（提示文案不提交）；服务端 `answers_to_params` 增加 market 白名单与 code 正则/提取；`create_job` 二次校验与截断；同代码同日产物目录加任务短 ID 或模式后缀，避免覆盖；旧目录不迁移。
- 验收：苹果默认答案启动后 `params.code=AAPL`、`market=美股`、目录 `美股/AAPL-日期`；静态回退也不得写入整句；同日快速+完整任务目录不冲突；研报库 workshop 记录 code/market 干净；390px 无横向溢出。

### 2. 韭菜每日闭环真正运转（P0，S（补跑/提示）+ M（稳定性守卫））

- 影响：最新记录 41 天前，29 个交易日缺失，今天漏跑；catch_up 关闭；无过期提示；15:00 若遇昨日/空池，可能以 succeeded 落库且当天不再跑。
- 证据：config.json `leek_catch_up=false`；`scheduler.py:53-76` 被配置关闭；`fetch.py:200-215,243-279`；`/api/system/leek-scheduler` next_run 12-10 15:00；首页截图。
- 改动：打开启动补跑（有 `_already_done` 保护）；首页/韭菜页显示“最近一期 X · 距今 N 天/缺 N 交易日”与「补跑今日」；15:10 复核重跑当首跑维度 degraded 或数据日期不一致；乐咕日期不符/池为空/指数日期落后时禁止 succeeded；调度暴露 last_run/next_run/last_status。
- 验收：交易日 16:30 启动且无记录时自动补跑；15:00 数据异常则 degraded 并 15:10 重跑；首页过期警示；设置页显示调度状态；完成后首页“最近一期”=当日。

### 3. 研报库以 `_run_summary.json` 为准并验收交付物（P1，S/M）

- 影响：茅台/苹果评级“观察”未索引、美的质量分 82 显示为空；任务仅凭存在任意 .md 即成功；历史与工坊评级体系混用未归一。
- 证据：`reports_index.py:13-18,73-114,117-130`；`research_jobs.py:211-212`；三份 `_run_summary.json` 已有结构化字段但未读取；截图 reports.png。
- 改动：索引优先 summary（回退 MD 正则）；补“观察”与两套评级归一；按勾选 deliverables 逐项验收，缺件则 partial 并明确缺失列表；增 metadata_source；Reports 增加“观察”样式。
- 验收：茅台 rating=观察、美的 quality=82；仅 MD 时任务 partial 且提示缺 Excel/仪表盘；历史大土豆报告仍可解析；苹果评级可展示。

### 4. 研究引擎可诊断 + 成本/耗时可见（P1，S/M）

- 影响：1/4 任务因缺 CLI 直接失败且错误文案重复；认证依赖进程环境，用户无从发现；完整任务 $12.70/28m58s 在任务页不可见；续跑后 started_at 重置，显示“已运行 40 秒”。
- 证据：`agent_cli.py:25-34`；失败任务 5a72ff3e6a12；`jobs.usage` 未保存 total_cost_usd/num_turns；`research_jobs.py:332-346,236`；`JobDetail.tsx:180-191`；`Settings.tsx:98-105`。
- 改动：新增 `/api/system/doctor`（CLI、认证变量存在性、Chrome、akshare、vault；只返回布尔）；新建研究前预检并允许“仍然启动”；任务详情从 events 汇总累计成本/回合/各段耗时/总墙钟；修正错误重复包裹；设置页显示诊断。
- 验收：缺认证/CLI 时设置页与新建页明确提示并可阻止；茅台任务显示总成本 $12.70、120 回合、28m58s；苹果续跑显示两段；错误不重复。

### 5. 时间预算硬约束：watchdog + 禁装依赖 + 禁后台任务（P1，M）

- 影响：完整模式 11 分钟用于 pip 安装（系统 Python 3.13，而非 venv），末尾 5m52s 后台拖尾并触发第二次 init；所谓 12 分钟硬超时在代码上并非硬约束（阻塞读后才检查）。
- 证据：`agent_runner.py:206-215`；events 39/49/173/196/257/258/260；完整 prompt 无禁装/禁后台约束。
- 改动：ProcessJob 看门狗线程到点 kill；完整 prompt 增加禁止 pip/npm、禁止后台任务、必须使用 `{{PYTHON}}`；预装所需库或取消全量公式重算；注入环境限制安装；完成后产物验收。
- 验收：静默无输出也能在 deadline±60s 内终止并 partial；prompt 含硬约束；完整任务墙钟与 result.duration 差 <120s；usage 汇总；取消 10s 内退出进程树。

### 6. 韭菜降级期诚实可视化（P2，S/M）

- 影响：7 期中 6 期 degraded，赚钱/恐贪固定 50，走势图仍按连续真实序列呈现。
- 证据：leek_days；`Leek.tsx:63-155,296-326,358-385`；leek.png。
- 改动：降级点空心/虚线/灰点，tooltip 标“降级/不可回补”；首页迷你条与台账加“重建”标记；顶部汇总“近 N 期中 M 期降级”。
- 验收：6 个降级日为空心/虚线且图例说明；固定 50 维度标“不可回补”；正常日 2026-10-29 样式不变。

### 7. 港股/美股联想失败显式降级（P2，S/M）

- 影响：搜索“腾讯/AAPL”返回空并显示“无匹配”，真实原因是数据源失败。
- 证据：company_list.json sources；`company_search.py:44-51,133-155,194-223`；research.png。
- 改动：新增 `/api/companies/search/status`；前端区分“该市场缓存暂不可用（重试于 HH:MM）”与“确实无匹配”，提示可手输。
- 验收：缓存失败时提示市场级原因与重试时间；恢复后返回 00700.HK/AAPL；A 股联想不回归。

### 8. 工程基线收口（P2，S）

- 影响：27 文件修改 +1262/−235 未提交；5 测试/回补脚本/skills 未跟踪；README 测试数量 27（实际 49）、路径过期；关键路径缺回归测试。
- 改动：按功能拆提交；修正 README；新增 watchdog、调度补跑、降级标记、summary 解析、目录冲突、SSE done 等最小回归测试；空库冒烟测试改 skip/临时 DB。
- 验收：功能按 ≥3 提交且工作区干净；pytest 49+ 通过；README 与实际一致；空库测试明确 skip。

## 四、本轮不建议做

1. 港股/美股源替换（外部限流不可控，先做状态透明）。
2. 红利六维交互计算器（低频、改动大）。
3. 历史污染目录自动改名迁移（研报 ID=sha1(dir_path)，破坏链接）。
4. 全站移动端重构（只修长字符串溢出）。
5. 公网/多用户/鉴权/通知（违背单机安全边界）。
6. 默认 PDF 与全量公式重算（与快速模式目标冲突）。
7. 单纯扩大测试数量（只补关键路径）。
8. 韭菜上午版/更多市场/组合回测（每日闭环未稳前不扩）。

## 五、依赖与前置

- 先提交现有工作，再做本轮改动。
- 后端调度/配置改动需重启；前端改动需 `npm.cmd run build`。
- 研究依赖后端进程的 `ANTHROPIC_*` 环境；`backend/data/claude` 无独立凭证。
- 一次快速研究约 4 分钟/$3，完整约 30 分钟/$12；量化验证需配额。
- Chrome 已配置；韭菜长图依赖 CHROME_EXE。

## 六、推荐执行批次

第一批：第 1 项 + 第 2 项的 S 部分（启动补跑、新鲜度警示、一键补跑）。
理由：第 1 项成本低、无外部依赖、直接消除每天可见的脏数据；第 2 项让核心每日闭环当天恢复；二者完成后再做第 3、4 项与 15:00 稳定性守卫。

## 附：证据索引

- 服务 v0.6.0；git 2 提交，27 文件改动 +1262/−235；jobs 4（failed 1/succeeded 3）、reports 35、leek_days 7（succeeded 1/degraded 6）、intake_sessions 5。
- 任务：完整 d645988550bc 28m58s/120 回合/85 Bash/$12.5448（主段）+1 回合尾段；快速 3ae9bab760e5 4m06s/34 回合/$2.9886；快速 72985dfa5170 3m28s+39s/34+9 回合。
- 截图目录：`C:\Users\Administrator\AppData\Local\Temp\vos-review\`（home/research/reports/leek/leekday/settings/dividend/jobdetail/reportdetail/mobile-*）。
- 关键代码：ResearchNew.tsx:132-140；intake.py:18-24,99-125；research_jobs.py:152-184,211-212,227-233；agent_runner.py:206-215；scheduler.py:53-76；fetch.py:200-215,243-279,563-567；reports_index.py:13-18,73-114；JobDetail.tsx:180-191；Leek.tsx:63-155；Settings.tsx:98-105。
