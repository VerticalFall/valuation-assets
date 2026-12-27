# 估值工坊 ValuationOS · 产品评审报告（2026-12-09，第二轮，只读）

> 评审范围：韭菜指数每日闭环、原版 skill 对比、国家队持仓新栏目、页面与运行数据。
> 取证方式：代码通读、SQLite 只读查询、只读 API、后端日志、headless Chrome 截图、临时目录副本运行。未修改项目文件，未重启服务，未写数据库。
> 路径约定：项目根为 `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS`，下文代码路径均相对此根；临时截图与验证产物在 `%TEMP%\vos-review-2\`、`%TEMP%\nt-test\`。

---

## 一、本轮结论

1. 韭菜 2026-12-09 的报告最终是 `succeeded`，四指数为当天数据（tx，含成交额），评分 42/30/47/82/53，但这**不是 15:00 定时任务成功的证据**：现有日志与 DB 只能证明 16:54 启动补跑、17:31 手动重跑；当前 `last_run` 实际取的是“最新报告日期”，把手动结果展示成了“最近运行”。
2. “别人跑得好看、完整”并不是模板差异。本地复用了同一套纸面模板（`backend/resources/leek/head_prefix.html` 14.7KB + `leek_report.html.j2` 12.8KB），视觉约八成相同；真正的差距是原版由 agent 在 15:10 后以“通达信/财联社硬数据 + 新闻/讨论 + 手工编辑”填满七个区块，而本地是进程内 15:00 自动跑免费 API、用规则/受限 LLM 生成。原版 3417 个可见中文字符、7 个区块；本地 2225 字、6 个区块，缺“昨日三问对答案、尾盘时间轴、主力资金双栏”，TOP10 也没有代表个股。
3. 大部分内容差距可以用免费源补齐：同花顺 90 行业快照（含净流入、领涨股）、财联社/东财/财新快讯、Sina 5 分钟 K 线均已实测可用；通达信、L1-L5 真实样本、分钟级资金流、历史涨跌家数属于外部能力或不可恢复项，必须诚实降级，不能拿固定模板冒充样本。
4. 国家队持仓包可以集成，但**不能直接把 `refresh.py` 挂上定时器**：临时目录实测端到端 2分59秒成功，但 EM 限流导致日期回退只补 8 个自然日、收盘价停在 11-06、深市 5 只目标只命中 1 只、SSE 12-09 在 18:02 仍未披露；直接上线会产出“份额 12-08 + 价格 11-06”的混合数据。
5. 下一轮最值得做的是：日历控件、真实调度台账/状态卡、国家队端到端，以及用同花顺/财联社/Sina 分钟数据补齐原版结构；不是继续扩大功能面。

---

## 二、关键事实与证据

### 2.1 韭菜运行事实

| 项 | 当前事实 | 证据 |
|---|---|---|
| 服务 | PID 18672，health ok，v0.6.0 | `/api/health` |
| 调度配置 | cron `0 15 * * 1-5`，Asia/Shanghai，进程内 APScheduler | `backend/data/config.json`；`scheduler.py:122-140` |
| next_run | 2026-12-10 15:00 | `/api/system/leek-scheduler` |
| 最近报告 | 2026-12-09 succeeded，created_at 17:31:05 | DB `leek_days` |
| 12-09 实际运行 | 16:54:55 启动补跑，16:57:45 落库；17:30 重跑，17:31 落库；旧报告备份于 16:57 | `06_估值系统/韭菜指数/2026-12-09-全天_backup-20261209-173100/_data/meta.json`；上一轮测试报告 |
| 15:00 执行记录 | 无。当前 `server.err.log` 仅从 17:33:41 启动开始；DB 无 run 记录表；无 15:00 日志 | `backend/server.err.log`；`db.py:44-52` |
| 页面上的“最近运行” | Settings 显示“最近运行 2026-12-09 · succeeded”，但语义是“最新报告日期”，不是调度执行时间 | `Settings.tsx:251-257`；`scheduler.py:165-183` |
| 数据质量 | critical_ok=true，missing=[]；zt_hist 15/20，5 天为 null | `/api/leek/status`；`_data/meta.json` |
| 调度可见性 | 仅 Settings 有一个小“调度实况（只读）”；Home/Leek 无明确自动任务标识 | `Settings.tsx:238-265`；`Home.tsx:249-251`；`Leek.tsx:216-221` |

### 2.2 原版 vs 本地产物的量化对比

| 指标 | 本地 2026-12-09 | 原版 2026-10-29 | 原版 demo 10-16 |
|---|---:|---:|---:|
| HTML 体积 | 57,434 B | 64,860 B | 66,732 B |
| 可见中文字符 | 2,225 | 3,417 | 未统计 |
| `sec-title` 区块数 | 6 | 7 | 7 |
| 昨日三问对答案 | 无实际表格，仅降级说明 | 有 verify 表 | 无 |
| 尾盘时间轴 | 无，`timeline=None` | 有 timeline 表 | 有 |
| 主力资金双栏 | 无，`funds=None` | 有 10 行 fund-row | 有 10 行 |
| 16 只 ETF 对账表 | 有 | 有 | 有 |
| 四维验证 | 有 | 有 | 有 |
| 核心矛盾/三情景 | 有 | 有 | 有 |
| TOP10 代表个股 | 无（仅板块） | 有（天孚/工行/中国卫星等） | 有 |
| 深吃瓜 L1-L5 | 固定 6 套模板按名次套用 | 手工给分布（原版也标注估算） | 手工给分布 |
| 数据说明 | 较完整，明确列出缺项 | 较完整 | 较完整 |

关键证据：
- 本地 `narrative.py:521,534,535` 将 `verify/timeline/funds` 置为 `None`；模板本身已支持这些区块：`backend/resources/leek/leek_report.html.j2:51-62,185-210`。
- 本地 `narrative.py:422-428` 明确写入“验证点对答案未生成、尾盘时间轴分钟数据缺失、主力资金双栏数据缺失”。
- 本地深吃瓜卡片分布来自 `narrative.py:39-46` 的 `SECTOR_PROFILES`，按排名套用：`narrative.py:112-133`。截图中六个板块依次是 30/30/24/12/4、28/28/26/14/4、22/28/30/15/5……与板块自身无关。
- 原版 10-29 也不是“真实样本满分”：`输出/2026-10-29-全天-韭菜指数/build_report.py:436` 自己写明“未完成每板块≥15条样本，分布为盘面结构+关注度估算”。差别在于原版是手工按板块写论据，本地是固定模板按名次套用，所以读起来机械。
- 原版 TOP10 与资金行有具体个股和事件：`build_report.py:106-135,393-412`。原版数据来源说明包含“通达信 + 财联社/中国基金报/每经/腾讯 + 股吧/东财/雪球”：demo HTML 第 739 行；原版 SKILL 要求 15:10 后发布、七区块完整：`大土豆开源最新文件/韭菜指数-v4（可直接跑）/SKILL.md:13,16,80-86`。

### 2.3 数据源现状（12-09）

| 数据集 | 当前实现 | 12-09 状态 | 仍缺/风险 | 免费替代（已实测） |
|---|---|---|---|---|
| 四大指数 | EM → 腾讯（含成交额）→ 新浪 | 四指数均为 tx，含当日成交额 | EM 间歇限流 | 腾讯/新浪回退已有 |
| 涨跌家数 | 乐咕 `stock_market_activity_legu` | 993 涨 / 4140 跌，统计日 12-09 | 日期不一致时仍被用于打分/文案（见 2.4） | 无更稳免费替代 |
| 涨停/炸板/跌停池 | 东财 `stock_zt_pool_*` | zt 53 / zb 21 / dt 7 | EM 限流；dt 失败会写成 0（见 2.4） | 无稳定免费替代；需闸门/重试 |
| 行业板块 | 新浪 49 行业 `stock_sector_spot` | 可用，但分类陈旧 | 无净流入、无领涨股；“陶瓷/造纸/商业百货”等旧行业，错过当日旅游酒店、量子科技等热点 | 同花顺 90 行业 `stock_board_industry_summary_ths`：含涨跌幅、总成交额、净流入、领涨股 |
| ETF 全表/历史 | 新浪 `fund_etf_category_sina` / `fund_etf_hist_sina` | 16 只 ETF 块可生成 | 质量检查只判断 `bool(etfs)`，不判断是否有当日行 | 已有；需把“当日新鲜度”纳入 quality |
| 涨停历史 | 东财逐日池 + 本地台账 | 15/20，5 天 null | 11-12～11-18 超保留期，不可恢复 | 无；必须保持 null |
| 尾盘时间轴 | 无 | 缺 | 无分钟数据 | Sina 5 分钟 K 线 `stock_zh_a_hist_min_sina` 实测可用（sh000001、sh510300、sz159915，覆盖 10-13 至 12-09 15:00） |
| 新闻/催化 | 无 | 缺 | LLM 无当日新闻事实可写 | 财联社 `stock_news_global_cls` 20 条、东财 `stock_news_global_em` 200 条、财新 `stock_news_main_cx` 100 条，均实测可用 |
| L1-L5 样本 | 无 | 固定模板估算 | 不是当日样本，不应呈现为精确事实 | WebSearch 股吧/雪球 ≥15 条属外部能力；可做可选阶段 |
| 分钟级主力资金 | 无 | 缺 | 需 L2/付费或通达信 | 用行业净流入 + ETF 成交额做代理，明确标注 |

实测补充：
- 2026-12-09 17:57 左右，akshare 东财 push2 接口返回 `Push2RateLimitError`（提示当前 IP 被临时限流）；此前 17:30 重跑还能取到 EM 涨停池，说明是间歇性限流，不能把 EM 当稳定单源。
- 同花顺行业快照在 17:56 返回 90 行，列包含 `板块/涨跌幅/总成交额/净流入/上涨家数/下跌家数/领涨股/领涨股-涨跌幅`，例如“旅游及酒店 +1.72%”；这与财新 12-09 摘要“量子科技和旅游酒店维持上涨韧性”方向一致，而本地报告未覆盖这类热点。
- 财联社快讯 17:17 可获取，标题/内容/日期/时间齐全。

### 2.4 当前仍存在的正确性问题（重要）

1. **涨跌家数日期不一致仍参与打分**
   - `fetch.py:270-287` 会记录 `stat_date` 与 `as_of` 不一致并写 degraded；
   - 但 `pipeline.py:57-60` 直接使用 `breadth.up/down` 计算涨跌比；`narrative.py:273-277` 也直接展示。若乐咕返回昨日数据，报告会把昨日涨跌家数写成今日事实，虽然 quality 会判 critical=false、最终 degraded。
2. **跌停池失败被写成 0**
   - `fetch.py:338-343` 跌停池失败只追加 degraded，不设 `unavailable`；`narrative.py:286` 在 zt/zb 可用时会取 `dt_tc=0`，报告可能写“跌停 0 家”。
3. **ETF 当日行缺失仍显示质量正常**
   - `fetch.py:649-650` `etfs_ok = bool(bundle.get("etfs"))`，只要 16 只历史对象存在就为真；若新浪当日 ETF 表失败，`narrative._etf_block` 会因无当日行返回 None，但 DataQualityPanel 仍可能显示“ETF 正常”。
4. **重试状态只在内存**
   - `scheduler.py:27` `_retry_scheduled` 为进程内 set；`scheduler.py:48-63` 安排 10 分钟后的单次重试；进程重启会丢失。
5. **补跑把 degraded 当已完成**
   - `scheduler.py:67-75` `_already_done` 把 `degraded` 也算完成；启动补跑不会在数据后来稳定时自动改善当天降级报告，只能手动重跑。
6. **15:00 首跑时点偏早**
   - 原版明确 15:10 后发布（`SKILL.md:13`）；本地 15:00 首跑，关键数据未稳定时依赖 15:10 重试，但 EM 限流可能持续 5-40 分钟，10 分钟窗口不够。
7. **PNG 失败会拖垮整个报告**
   - `render.py:107-127` 先写 HTML 再调 Chrome；`render_png` 失败会抛异常，整个 `run_leek` 失败，虽然有 HTML 但不会落 DB。可考虑 HTML 成功即落库，PNG 标记 partial。

### 2.5 国家队包检查结论（详见第五章）

- 依赖：标准库 + `numpy`（`build_payload.py:227`），无 pandas；Python 3.13 语法检查通过；后端 venv numpy 2.5.5 可用；`refresh.py` 用 `sys.executable` 调子脚本。
- 网络端点：SSE `query.sse.com.cn`（TOT_VOL 万份，18:00-21:00 披露）、SZSE `ShowReport/data`（dqgm 万份，仅最新一期，约 79 页/772 只）、东财 push2/push2his、东财基金 lsjz、Sina 备用。
- 种子数据：`etf_rows.json` 当前值停在 2026-11-06；`sse_daily.json` 87 天到 11-06；`szse_share.json` 最新 11-06；距 12-09 有 23 个交易日缺口。
- 模板：`template.html` 63.6KB，注入 payload 后约 81-84KB，自包含 SVG/CSS/JS；无 CDN；仅可选实时层会 fetch 东财（`template.html:961` 等）。
- 六条红线在 `SKILL.md:78-87` 明确；披露时点 `references/data-sources.md:18` 明确。
- 临时目录实测：`build_payload.py` 离线成功；完整 `refresh.py` 2m59.8s、exit 0，但出现下述失败点（见第五章）。

---

## 三、改进清单（按收益/成本排序）

### 1. 把韭菜日期输入改成“年/月/日”日历控件（P0，S/M）

**用户影响**
- 每次手动运行、回放、回补都要面对一个纯文本 `YYYY-MM-DD` 输入框；没有未来日期禁用、非交易日提示、已有报告标记；默认最近交易日但用户仍需记忆/输入历史日期；错误日期只能提交后由后端报错。发生频率：每次手动运行。
- 现在的“预置：回放 10-29”是硬编码按钮（`Leek.tsx:294-304`），不是可扩展的历史入口。

**证据**
- `frontend/src/pages/Leek.tsx:174-177`：`day` 字符串 state；`:250-255` 普通 `<input>`；`:190-191` 默认最近交易日；`:294-304` 硬编码 10-29。
- `frontend/src/pages/Leek.tsx:193-209` 直接把 `date` 提交给 `/leek/run`；后端 `routers/leek.py:181-211` 只做格式/交易日校验，无前端提示。
- `/api/leek/days` 已返回 8 条历史日期及 status/quality，可用于标记；但没有“某月交易日/报告状态”的日历接口。
- 截图：`%TEMP%\vos-review-2\app-leek-v2.png` 显示文本输入；`app-leek-mobile-v2.png` 显示 390px 下页面右侧被裁切。

**建议改动**
- 新增 `frontend/src/components/MonthCalendar.tsx`（不引入 react-day-picker 等重型依赖，用 CSS Grid + 原生日期运算）。
- 交互：年/月选择器、上/下月、周一起始的 6 行日网格；未来日期禁用；非交易日禁用并提示“非交易日”；已有报告日期显示小圆点（成功绿/降级金/失败红），选中日高亮；今天描边；月份外日期弱化。
- 快捷入口：今天（若为交易日且已过 15:05）、最近交易日、上一交易日、最近已生成报告；删除/弱化硬编码 10-29。
- 选中日期与模式联动：有报告默认“查看报告”（replay 可重跑）；无报告且是最近交易日默认 live；更早无报告默认 backfill；`live` 仅允许最近交易日/今天，避免过去日期用 live 取到最新数据而冒充历史。
- 状态：`Leek.tsx` 保留 `selectedDay`，新增 `viewYear/viewMonth`；用 react-query 缓存 `/api/leek/calendar`。
- 后端新增只读 `GET /api/leek/calendar?year=YYYY&month=MM`：返回该月每一天 `{date, trading, has_report, status, critical_ok}`，以及 `today`、`last_trading_day`。数据来自 `trade_cal.load_calendar()` + `leek_days`，无需新依赖。
- 可访问性：`role="grid"`、`aria-selected`、`aria-disabled`，方向键移动、Enter 选择、PageUp/PageDown 换月；移动端内联展开，触控目标 ≥44px。

**工作量**：S/M（后端接口约 0.5 天，组件 + 集成约 1 天）。

**风险与回退**
- 风险：时区/日期格式偏移；交易日历缓存过期；移动端 390px 仍溢出。
- 回退：保留原文本输入作为隐藏输入或“手动输入日期”折叠项；组件出问题时可退回原控件。后端接口只读，无数据风险。

**验收标准**
- Given 2026-12-09 打开韭菜页，Then 日历默认 2026 年 12 月、选中 12-09，12-10 及以后禁用，12-12/13 周末禁用，12-09 有绿色报告点。
- Given 选择 2026-10-29，Then 显示报告标记与“查看报告”，点击可进入 `/leek/2026-10-29`。
- Given 选择非交易日或未来日期，Then 控件禁用且 toast/说明明确；不能提交运行。
- Given 390px 视口，Then 日历与页面无横向溢出，日期格可点选。
- Given 键盘方向键/Enter，Then 焦点和选中日期按预期移动；页面读屏能读出日期、交易日、报告状态。

**独立验证步骤**
1. `curl "http://127.0.0.1:8770/api/leek/calendar?year=2026&month=12"`，核对 12-09 `has_report=true`、12-10 `trading=true` 但为未来、12-12 `trading=false`。
2. 用 headless Chrome 打开 `/leek`，截 1440px 与 390px，检查无横向裁切。
3. 用测试工具点击 2026-10-29，确认“查看报告”链接正确；点击 12-10，确认不可运行。
4. 用键盘 Tab/方向键/Enter 操作一遍，确认按预期选中。
5. `npm.cmd run build` 通过，包体积无异常增长。

---

### 2. 补上“运行与调度”状态卡和真实运行台账（P0，M）

**用户影响**
- 用户无法知道 15:00 是否真的跑过、上次是自动还是手动、失败后是否重试、当前是否正在运行。今天最典型的困惑就是：报告显示 12-09 succeeded，但实际是 16:54 启动补跑 + 17:31 手动重跑，页面却把它当作“最近运行成功”。
- 发生频率：每个交易日；一旦用户想确认系统是否在自动工作，必然遇到。

**证据**
- `scheduler.py:154-185`：`last_run` 取 `leek_days` 最新日期，`last_status` 取该行状态；不是调度执行记录。
- `Settings.tsx:238-265`：只读调度框仅显示 running/next_run/last_run/last_status/catch_up；没有 trigger、duration、manual/auto、retry。
- `db.py:44-52`：`leek_days` 没有 trigger、run_id、started_at、finished_at、error 字段；没有运行记录表。
- `main.py:33-34`：调度器在 FastAPI lifespan 内启动，属于后端进程；进程不在运行就不会触发 15:00，只能靠启动补跑。
- `server.err.log` 从 17:33:41 启动开始；DB 12-09 created_at 17:31:05；无 15:00 执行记录。
- `Home.tsx:249-251` 只在空态说“每日 15:00 自动生产”；有数据时不显示调度信息。`Leek.tsx:216-221` 右上角还是“M2 已接通”这种开发标记，不是用户可理解的自动任务标识。

**建议改动**
- 新增 `leek_runs` 表（`CREATE TABLE IF NOT EXISTS`，无需迁移旧数据）：
  - `id`、`date`、`trigger`（auto/manual/catch_up/retry）、`status`（running/succeeded/degraded/failed/canceled）、`stage`、`started_at`、`finished_at`、`error`、`summary_json`。
- `pipeline.run_leek(..., trigger=...)`：开始/结束写 run 记录；异常也写 failed；保留 `_data/meta.json`。
- `scheduler.py`：自动触发传 `auto`；启动补跑传 `catch_up`；10 分钟重试传 `retry`；API 手动传 `manual`。
- `scheduler_status()` 语义拆开：
  - `next_run`、`cron`、`enabled`、`catch_up`；
  - `last_auto_run`（真实 auto/retry 记录）、`last_report`（最新 leek_days）、`last_manual_run`；
  - `running`、`running_stage`、`running_since`；
  - `retry_pending`、`retry_at`。
- 新增共享组件 `frontend/src/components/LeekStatusCard.tsx`：
  - 常驻 Leek 页顶部、Home 韭菜卡片下方；
  - 文案示例：“自动运行：每个交易日 15:00（Asia/Shanghai，遇节假日跳过）· 下次 2026-12-10 15:00 · 上次自动：无记录（当前报告为 16:54 补跑/17:31 手动）· 启动补跑：开 · 自动重试：无”；
  - 运行中显示阶段和开始时间；失败显示错误摘要和“补跑”按钮；
  - 数据源摘要：四指数来源、涨跌家数统计日、涨停/炸板、涨停历史覆盖、板块/ETF 来源、LLM 状态。
- 历史台账增加“来源”列（自动/手动/补跑/未知）；LeekDay 顶部显示 trigger 和 run_id。
- 将 PageHeader 右侧的“M2 已接通”替换为“自动 · 每交易日 15:00 / 下次 …”。
- Settings 保留只读状态，但改为引用同一组件；明确“调度设置后续版本提供，当前修改 cron/开关需重启后端”。

**工作量**：M（约 1-2 天；DB/管线/调度 0.5-1 天，组件/页面 0.5 天）。

**风险与回退**
- 风险：run 记录写入失败不影响报告产出（需 try/except 包裹）；旧行 trigger 未知；调度线程竞争。
- 回退：run 表只是附加信息，删除不影响 `leek_days`；状态卡可回退到现有 Settings 框。

**验收标准**
- Given 执行一次手动运行，Then `leek_runs` 出现 `trigger=manual` 记录，状态卡显示“手动”和起止时间；`last_auto_run` 不变。
- Given 15:10 自动运行，Then 记录 `trigger=auto`，状态卡显示真实自动时间；若此前只有手动，必须显示“上次自动：无记录”，不得写“成功”。
- Given 进程在运行中重启，Then 历史 run 记录仍在；若重试未完成，状态卡明确显示“重试丢失/待重跑”，不假装成功。
- Given 当前 12-09 数据，Then 状态卡显示“最近报告 12-09（补跑/手动）”，而不是“最近自动运行成功”。
- Given 关键数据缺失，Then run 状态为 degraded/failed，错误可见；报告不显示 succeeded。

**独立验证步骤**
1. 调用 `GET /api/system/leek-scheduler`，核对新增字段；手动触发一次 `/api/leek/run`，再查 DB `leek_runs`。
2. 重启后端，确认 run 记录仍在，状态卡 last_auto/last_manual 正确。
3. 在 Settings 与 Leek 页截图，确认两处状态一致。
4. 用受控 mock 让 pipeline 抛异常，确认 run 状态 failed 且页面显示错误。
5. 检查 Home 与 Leek 页不再出现“last_run=最新报告日期”的歧义。

---

### 3. 用同花顺 90 行业 + 财联社快讯替换陈旧的新浪 49 行业（P1，S/M）

**用户影响**
- 本地 TOP10/深吃瓜只覆盖新浪 49 个传统行业，今天出现“陶瓷行业、造纸行业、商业百货、纺织行业”等陈旧标签；同一天实际热点是旅游及酒店、电机等（同花顺快照），原版则写 CPO/光模块、商业航天、银行等。用户会觉得“数据不完整/不跟当天市场”，这是“不如别人”的最直接原因之一。
- 同时缺“主力资金双栏”所需的净流入数据；同花顺行业快照一次请求即带 90 个行业的涨跌幅、成交额、净流入、领涨股。

**证据**
- `fetch.py:354-375` 明确使用 `stock_sector_spot(indicator="新浪行业")`，将 `main` 写为 None；`narrative.py:81-105` 只按板块名称/涨幅/成交额/涨停数排序。
- 本地 12-09 HTML 与截图：`leek-local-1209-p1.png` 的 TOP10 是陶瓷/房地产/商业百货/造纸/纺织/农林牧渔/电子器件/飞机制造/供水供气/家电。
- 原版 10-29 的 TOP10/深吃瓜使用 CPO、银行、商业航天等，且资金行有具体净流出：`build_report.py:106-135,393-412`。
- 实测同花顺 `stock_board_industry_summary_ths` 返回 90 行，列含 `净流入`、`领涨股`；实测 `stock_news_global_cls`/`stock_news_global_em`/`stock_news_main_cx` 均可取 20/200/100 条。
- 财新 12-09 摘要提到“量子科技和旅游酒店维持上涨韧性”，与本地报告完全不同层级的热点覆盖。

**建议改动**
- `fetch.py` 新增 `fetch_sector_boards_ths()`：优先 `stock_board_industry_summary_ths()`，映射为 `boards_extra`：
  - `{name, pct, main: 净流入, amt: 总成交额, lead: 领涨股, lead_pct}`；
  - `meta.sources["boards"]="ths"`；失败回退现有新浪 49，并写明来源。
- 新增 `fetch_news()`：`stock_news_global_cls` 为主，`stock_news_global_em`/`stock_news_main_cx` 可选；过滤当日 09:00-16:00 市场/行业关键词，保留标题、时间、来源，最多 20 条，写入 bundle `news`。
- `narrative._board_candidates` 使用 `main` 与 `lead`；TOP10/深吃瓜增加“代表股/领涨股”；`build_facts` 注入新闻标题（数字仍需白名单校验）。
- 质量面板增加 `boards.source/count/fetched_at` 与 `news.count`；THS 失败时明确显示“板块回退新浪 49（分类较旧）”。

**工作量**：S/M（约 1 天）。

**风险与回退**
- 风险：同花顺接口结构变化/反爬；新闻含未核实数字，不能直接作为事实；行业“净流入”是行业口径，不是个股/国家队。
- 回退：保留新浪分支；新闻只作为 LLM 上下文并标注，不进数值计算；THS 失败不阻塞报告。

**验收标准**
- Given 12-09 收盘后运行，Then `meta.sources.boards="ths"`，TOP10 出现当日同花顺热点（如旅游及酒店）且卡片带领涨股。
- Given THS 不可用，Then 自动回退新浪 49，报告与 DataQualityPanel 标注来源；不失败。
- Given 新闻接口不可用，Then 报告不生成新闻段，降级说明可见；不得虚构新闻。
- Given LLM 使用新闻，Then 引用数字仍通过白名单；新闻只以标题/时间/来源展示，不把单条帖子当事实。
- Given 原有“四维验证/ETF 对账”数据不变，Then 这些区块不受板块源切换影响。

**独立验证步骤**
1. 在收盘后调用一次 `stock_board_industry_summary_ths` 与 `stock_news_global_cls`，记录可用性。
2. 重跑 12-09（或次日）live，检查 `_data/boards_extra.json` 与 `meta.sources`。
3. 对比截图：TOP10 是否出现当日热点；DataQualityPanel 显示板块来源。
4. 断网/超时模拟 THS 失败，确认回退新浪且报告仍生成。
5. 检查报告中没有新增数字来源不明的新闻数据。

---

### 4. 补齐原版三块：昨日三问对答案、尾盘时间轴、主力资金双栏（P1，M）

**用户影响**
- 本地报告与原文相比少了三块结构，用户看到的是“少了一段”的完整版；这三块恰好是原版“看起来专业、完整”的关键。
- 本地 TOP10 没有代表个股，深吃瓜没有板块内标的，阅读厚度不足。原版 3,417 字，本地 2,225 字，还有约 1,000 字空间（预算 4,500）。

**证据**
- 本地 `narrative.py:521,534,535` 置空；`narrative.py:422-428` 明确写缺失；模板 `leek_report.html.j2:51-62,185-210` 已支持。
- 原版区块要求见 `SKILL.md:16,34-40`；原版 10-29 的 verify/timeline/funds 可在 `build_report.py` 与 HTML 中看到。
- Sina 5 分钟 K 线实测可用；同花顺行业快照提供净流入；本地 `stocks_key` 已有关键个股（涨停/炸板前 16），可作为代表股来源。
- 本地上一次运行文字 2,225 字，原版 3,417 字；本地 HTML 57KB，原版 65KB。

**建议改动**
- 新增 `fetch.fetch_minute_timeline(as_of)`：
  - 用新浪 5 分钟 K 线取上证指数/创业板指/沪深300ETF 等；
  - 生成 09:35/10:00/10:30/11:30/13:05/14:00/14:30/15:00 的关键时点；
  - 计算指数涨跌幅、ETF 成交额尾盘占比；
  - 失败则 `timeline=None` 并降级，不得编造盘中事件。
- 新增 `narrative.build_funds(bundle)`：
  - 从 THS `净流入` 取前 5 流入/流出行业，带涨跌幅与领涨股；
  - 明确标注“行业口径，不是个股/国家队”；
  - 失败则 `funds=None`。
- 新增 `narrative.build_verify(bundle, prev_report)`：
  - 生成 3 条可计算的下期验证点（如上涨占比、涨停家数、成交额/20 日均量、最强板块延续）；
  - 下期运行时读取上一期 `_data/narrative.json` 的 `verify_next`，计算 ✓/✗/部分；
  - 首期/回补无上一期时，保留“无法对答案”的说明。
- 深吃瓜/TOP10 增加代表股：
  - 用 `stocks_key` + 涨停池按板块匹配，取成交额前 2；
  - 卡片中显示名称与涨跌幅，不只显示板块。
- 模板已支持 `timeline/funds/verify`，主要工作在 narrative/fetch；无需重写模板。

**工作量**：M（约 1.5-2 天；分钟数据/验证逻辑 1 天，文案与卡片 0.5-1 天）。

**风险与回退**
- 风险：Sina 分钟接口对指数/ETF 的字段差异；验证阈值过于武断；资金行业口径被误读成国家队。
- 回退：三块均条件渲染；失败时退回当前报告，不影响主报告；验证点阈值做成配置常量，可停用。

**验收标准**
- Given 12-09/次日 live 运行，Then 报告出现尾盘时间轴，至少 6 个时间点，且每个数字可在 `_data/timeline.json` 找到。
- Given 有上一期 narrative，Then 报告出现“预判/实际/判定”表，3 条验证点逐条有 ✓/✗/部分；无上一期时明确说明。
- Given THS 可用，Then 主力资金双栏显示前 5 流入/流出行业与领涨股，并标注“行业口径”。
- Given 任一数据源失败，Then 对应区块不显示或显示“数据不足”，不得编造。
- Given 12-09 报告，Then 可见中文字符在 2,800-4,500 之间，且不超预算。

**独立验证步骤**
1. 检查 `_data` 是否新增 timeline/funds/verify 数据；对照报告数字。
2. 用上一期 narrative 构造下一期运行，核对验证表的判定与实际数据。
3. 断开分钟/THS 源，确认区块降级而非失败。
4. 截图对比原版 10-29 对应区块，检查结构顺序与信息密度。
5. 检查没有新增数字不在 `_data` 中。

---

### 5. 国家队 ETF 持仓栏目端到端（P0，L）

**用户影响**
- 新增每日投研栏目：用户希望每天检查“国家队”在主要宽基 ETF 上的持仓推算、净申购、量价拆解和图表；这是一个新的每日习惯入口。
- 当前桌面包是独立脚本 + 单文件 HTML，没有系统状态、历史、错误处理；用户要求“剪切进系统”。

**证据**
- 包结构、SKILL、references、scripts 详见第五章。
- 临时目录实测 `refresh.py` 2m59.8s 成功，但出现 4 个必须修复的失败点（EM 限流、日期回退、深市覆盖、价格陈旧）。
- 模板自包含、无 CDN；注入 payload 后 81-84KB，图表/表格完整；`nt-refresh-preview.png` 可对照。
- 种子数据截至 11-06，与 12-09 相差 23 个交易日；`refresh.py:104-112` 在 EM 失败时只探测近 8 个自然日。

**建议改动**：见第五章专项方案（文件搬迁、后端、调度、前端、图表、DB、风险、验收）。本项工作量 L，但可与日历/状态卡并行。

**工作量**：L（约 2-3 天，含首次运行/修复/验收）。

**风险与回退**
- 风险：交易所接口限流/页面结构变化、EM 限流、种子陈旧、深市无历史、模板实时层 CORS、首次运行较慢。
- 回退：保留原桌面包备份；新栏目独立路由/API，失败不影响韭菜；首版嵌入原始 HTML，后续可切原生。

**验收标准**
- Given 迁移完成，Then 桌面原路径不再被引用；`skills/national-team-etf/SKILL.md` 与 references 存在；运行时数据在 `backend/data/national_team/`。
- Given 手动运行，Then 3-10 分钟内完成，DB 有 run 记录，归档 HTML 可打开；状态显示份额日/价格日。
- Given 21:30 定时运行，Then next_run 正确；若份额未披露，显示“待披露”且不写 0，不宣称今日已更新。
- Given 页面展示，Then 关键数字与 payload 一致；16 只/沪市 11 只/深市 5 只口径有桥接说明；“推算/非官方”免责声明存在。
- Given 任一网络失败，Then 保留上一份成功页面并显示 stale/error；不得用旧价格冒充今日价格。

**独立验证步骤**：见第五章验收与验证。

---

### 6. 首跑时点改到 15:10，并修正三个数据正确性缺口（P1，M）

**用户影响**
- 15:00 时部分数据未稳定；原版明确 15:10 后发布。当前 15:00 首跑 + 15:10 重试，在 EM 限流时仍会失败；用户可能看到降级或空数据。
- 更严重的是数据可能“看起来成功但事实错误”：涨跌家数日期不一致仍被打分/展示；跌停池失败被写成 0；ETF 当日缺失仍显示质量正常。发生频率：数据源每次抖动。

**证据**
- `scheduler.py:23-24,78-92`：15:00 首跑，关键缺失后 10 分钟重试，16:30 截止；重试状态在内存。
- 原版 `SKILL.md:13`：全天版 15:10 后发布。
- `fetch.py:270-287` 与 `pipeline.py:57-60`：breadth 的 `as_of_match` 未参与打分；`narrative.py:273-277` 仍展示。
- `fetch.py:338-343` 与 `narrative.py:286`：dt 失败写成 0。
- `fetch.py:649-650`：ETF 质量只看 bool。
- 实测：17:57 EM push2 限流；16:57 备份报告四指数 EM 失败回退新浪、market/discussion 固定 50；说明 15:00 附近数据/限流风险真实存在。

**建议改动**
- 将默认 cron 改为 `10 15 * * 1-5`（或配置项生效），重试改为 +10 分钟一次、仍 16:30 截止；同步更新 Settings 文案。
- 引入“数据就绪闸门”：
  - breadth 的 `stat_date != as_of` 时，评分按缺失处理（中性/降级），文案显示“涨跌家数未更新”；
  - dt 池失败设 `dt_unavailable`，文案显示“—（不可得）”，不能写 0；
  - ETF 块质量检查要求当日行存在；无当日行则 `etfs.ok=false`，风险偏好回退行业或中性；
  - EM 首次限流后熔断本次剩余 EM 调用，直接回退腾讯/新浪/THS，避免 20 次历史修复放大限流；
  - 允许“当日先 degraded、数据稳定后自动再跑一次”（16:30 前，且同日只一次），或至少启动补跑对 degraded 也重试；
  - 重试状态写入 DB/run 表，不只内存；
  - PNG 失败不阻断 HTML/DB（可选：status=partial，PNG missing）。
- 数据说明/质量面板明确“5 天历史缺口不可回补”，成功状态可写“成功（含历史缺口）”。

**工作量**：M（约 1-1.5 天）。

**风险与回退**
- 风险：15:10 与用户预期“收盘即出”冲突；重试逻辑变化可能重复生成报告；熔断可能导致某些数据更少。
- 回退：cron 可改回 15:00；熔断/闸门是附加判断，可关闭；旧报告不迁移。

**验收标准**
- Given 交易日 15:10，Then 调度触发一次；16:30 前仅在关键/降级必要时重试一次，状态卡可见。
- Given breadth 统计日为昨日，Then 报告不把昨日涨跌家数写成今日，相关维度中性/降级，质量面板标“统计日不一致”。
- Given dt 池失败，Then 报告显示“跌停 —（不可得）”，不能出现 0。
- Given ETF 当日表失败，Then quality.etfs=false，风险偏好回退/中性，报告说明原因。
- Given EM 限流，Then 本次运行快速降级并记录，不连续重试 EM；状态不是 succeeded。

**独立验证步骤**
1. 用 mock/受控数据构造 breadth 日期不一致、dt 失败、ETF 当日缺失，逐一检查报告与 API。
2. 在 15:10 后触发一次 live，记录 run 时长与阶段。
3. 模拟 EM 限流，确认熔断与降级路径。
4. 重启服务，确认重试状态不会“静默丢失”。
5. 检查 next_run 与 cron 配置一致。

---

### 7. LLM 叙事透明化，并停止把固定模板的 L1-L5 呈现为样本（P1/P2，S/M；可选采样 L）

**用户影响**
- 本地 LLM 实际参与了改写（文案与规则稿格式明显不同），但 DB/API/UI 没有记录 `llm_info`，用户无法知道今天是 LLM 稿还是回退规则稿；若 CLI 失败，页面不会提示。
- 深吃瓜的 L1-L5 是 6 套固定 profile 按排名套用，换一天同排名会得到同一组百分比；虽然数据说明写了“结构估算”，但卡片呈现得像精确样本，容易损害信任。

**证据**
- `narrative_llm.py:26-41` 字段/字数限制；`:191-219` 只改 top10/deep ding；`pipeline.py:207-211,267` 仅把 llm_info 放进返回 summary，不落 DB/meta。
- 本地 12-09 `narrative.json` 的 deep ding 为“陶瓷：lv 30/30/24/12/4...”，而规则稿格式是“断症：陶瓷行业+2.96%，L1+L2 60%...”；说明 LLM 改写了（只有 narrative_llm 会改 deep ding），但无持久化证据。
- `narrative.py:39-46` 六套 profiles；`:112-133` 按排名套用；`:418` 写明“结构估算”。
- 原版也并非每期都有真实样本：`build_report.py:436` 自认未完成 ≥15 条样本；但原版是按板块手工给论据，本地是固定模板套用。

**建议改动**
- `pipeline` 将 `llm_info` 写入 `_data/meta.json` 或 `leek_days` 新字段/quality；API 返回 `llm.used/applied/error`；DataQualityPanel 显示“文案：LLM 改写/规则稿/失败原因”。
- 将新闻标题、板块领涨股、代表性个股写入 `build_facts`/prompt；在不超 4,500 字前提下适度放宽字段字数限制（例如 top10 desc 55→70、deep ding 80→100），让 LLM 写出更接近原版的厚度；数字白名单保持不变。
- L1-L5：
  - 在规则模式明确加“估算/无当日样本”徽标，并在卡片中降低精确感（或改为高/中/低区间）；
  - 可选阶段：用 Claude CLI WebSearch 对前 6 板块各取 ≥15 条股吧/雪球样本，计算真实 L1-L5，标注样本数与来源；该阶段需时间/成本，默认关闭；
  - 不完成采样时，不能把固定 profile 写成“今日分布”。
- 增加 prompt 约束：不得引入事实 JSON/新闻之外的因果与数字；新闻中的数字也需进入白名单。

**工作量**：S/M（透明化与文案约 0.5-1 天；真实采样阶段 L，另立专项）。

**风险与回退**
- 风险：放宽字数导致超预算；LLM 引入未核实内容；采样成本/时延。
- 回退：任何 LLM 失败回退规则稿；字数仍有 4,500 总闸门；采样阶段独立开关，可关闭。

**验收标准**
- Given LLM 成功，Then `/api/leek/days/{day}` 或 quality 含 `llm.used=true` 与应用字段；页面显示“LLM 改写”。
- Given CLI 失败/超时，Then 报告仍生成规则稿，页面显示“LLM 失败回退”，不静默。
- Given 规则稿模式，Then L1-L5 卡片有“估算/无样本”标识，不能声称是当日样本。
- Given 启用采样阶段，Then 每个板块有样本数、平台、日期；样本 <15 显示“数据不足”，不下结论。
- Given 全文可见中文字符，Then 不超过 4,500。

**独立验证步骤**
1. 用 CLI 成功/失败两种路径运行，检查 meta/API/UI 的 llm 字段。
2. 检查 narrative.json 与规则稿差异，确认 LLM 应用字段列表。
3. 在规则模式下检查 L1-L5 标识；在采样模式下检查样本计数。
4. 统计 report `_字数.txt`。
5. 检查数字白名单未放宽（构造一个不在 facts 的数字，确认被拒）。

---

### 8. 历史数据卫生与降级可视化（P2，S/M）

**用户影响**
- 12-04 归档目录存在但 DB 无记录，历史台账与文件不一致；7 条历史行 quality 为 null，数据质量面板不显示“未知”；趋势图里 6 期回补的固定 50 分与真实分数混在一起，点样式不区分，容易过度解读。
- 频率：每次查看历史趋势/台账。

**证据**
- `06_估值系统/韭菜指数/2026-12-04-全天/` 存在；DB `leek_days` 无 12-04 行（上一轮测试报告也提到“12-04 归档仍无对应 DB 记录”）。
- DB 7 条历史行 quality 为 null；`DataQualityPanel` 仅在 quality 存在时渲染。
- `Leek.tsx:78-170` 趋势图所有点同色/同形；回补日的固定 50 分（如 discussion）没有降级标记。
- 12-09 5 个 null 日仍以 succeeded 展示，降级清单里有说明，但台账状态是“成功”。

**建议改动**
- 对 12-04 手工归档做对账：要么导入为 `status=archived/degraded`、quality 说明“历史手工归档”，要么在页面明确“未入台账”；不得伪造成功。
- 历史 quality 为 null 时显示“未记录/未知”，不要用绿色“关键数据齐全”。
- 趋势图：降级点空心/虚线/灰点，tooltip 标“降级/回补”，顶部汇总“近 8 期中 N 期降级”；正常日样式不变。
- 台账状态：`succeeded` 但含历史缺口时显示“成功（含历史缺口）”；`degraded` 与失败分色。
- 补最小回归测试：日历 API、run 台账、breadth 日期不一致、dt 不可得、ETF 当日缺失、national payload 红线、THS 回退。

**工作量**：S/M（约 1 天）。

**风险与回退**
- 风险：历史数据回填可能改变用户看到的旧记录；不要删除任何旧归档。
- 回退：只加展示/补充记录，不改旧文件；样式改动可回退。

**验收标准**
- Given 查看历史台账，Then 12-04 有明确“历史手工归档/未入台账”状态，不再静默缺失。
- Given 7 条 quality=null 记录，Then 显示“数据质量未记录”，不是绿色。
- Given 趋势图中的降级日，Then 点样式为空心/虚线，tooltip 有“降级/回补”；正常日不变。
- Given 12-09 报告，Then 台账显示“成功（含历史缺口）”，与降级说明一致。
- Given 新增测试，Then 不依赖真实网络，全部通过。

**独立验证步骤**
1. 查询 `/api/leek/days`，核对历史状态/quality。
2. 截图趋势图，检查降级点样式与 tooltip。
3. 检查 12-04 的展示与 DB 对账结果。
4. 运行新增测试（mock 数据）。
5. 确认未删除/改名旧归档。

---

## 四、15:00 收盘任务的真实运行流程（可直接转告用户）

### 4.1 先理解“定时任务在哪里”

- 它不是一个 Windows 计划任务，也不是独立服务，而是**后端 FastAPI 进程内的 APScheduler**：`backend/app/main.py:33-34` 在服务启动时创建；进程退出，调度就停止。
- 当前配置：`backend/data/config.json` 的 `leek_cron = "0 15 * * 1-5"`，时区 Asia/Shanghai；周一至周五触发，节假日由本地交易日历再判断一次。
- 如果 15:00 时后端没在运行，不会触发；下次启动时若已过 15:00 且当天无记录，会执行一次“启动补跑”（`scheduler.py:95-119`）。
- 当前 Settings 页能看到 next_run/last_run，但 last_run 实际是“最新报告日期”，不是“调度执行时间”，这就是用户困惑的来源。

### 4.2 触发后的完整链路

```
15:00 APScheduler 触发 run_scheduled
  -> 读取配置，检查 leek_enabled
  -> 用交易日历判断今天是否交易日；非交易日直接跳过
  -> pipeline.run_leek(today, replay=False)
     1. 采集/复用数据包：
        - 四大指数：EM -> 腾讯（含成交额）-> 新浪，逐只校验是否包含当天
        - 涨跌家数：乐咕（记录统计日期，不一致标 degraded）
        - 涨停池/炸板池/跌停池：东财
        - 行业板块：当前新浪 49；建议改同花顺 90（含净流入/领涨股）
        - ETF 全表：新浪；16 只 ETF 历史：新浪日线；当日行情追加
        - 涨停历史：东财逐日池 + 本地台账；只写可验证值，失败/空池写 null，不写 0
     2. 质量闸门：
        - 指数是否含 as_of 当天、两市成交额是否可用
        - 涨跌家数统计日是否一致
        - 涨停/炸板池是否可用
        - 涨停历史覆盖率是否 >= 12/20
        - 任一关键项失败 -> critical_ok=false，报告不得 succeeded
     3. 五温度计打分：按 scoring-v4 锚点复算；输入缺失的维度中性/降级
     4. 文案：规则引擎生成全部结构；若 leek_llm_enabled=true，调用 claude -p 改写叙事字段，
        失败自动回退规则稿（当前 llm 状态未持久化）
     5. 渲染：Jinja2 -> HTML；Chrome headless -> PNG 长图；统计可见中文字符
     6. 归档：若同一天已有目录，先重命名备份；写 _data/raw/meta/scores/narrative 等
     7. 写 DB：leek_days upsert（status 由 degraded/critical_ok 决定）
     8. 若首跑关键数据缺失且未过 16:30：10 分钟后强制重试一次（仅一次，状态在内存）
  -> 结束；失败只写日志，不阻塞次日
```

### 4.3 15:00 时哪些数据可能不稳定

- 指数收盘数据通常 15:00-15:01 才有最终 bar；
- 乐咕涨跌家数通常收盘后才更新；
- 东财涨停/炸板池通常 15:05-15:10 才稳定；
- 新浪 ETF 当日行情和新闻也会滞后；
- EM 在收盘后集中抓取容易限流，实测 17:57 仍可能返回 Push2RateLimitError，且可能持续 5-40 分钟。

原版 SKILL 把全天版发布时点定为 **15:10 后**（`SKILL.md:13`），原因正是这些；本地当前 15:00 首跑 + 15:10 重试，建议改为 15:10 主跑、必要时 15:20 重试。

### 4.4 12-09 实际发生了什么

- 16:54:55 触发启动补跑（不是 15:00 定时任务）；
- 16:57:45 落库第一版，备份目录时间 16:57；
- 17:30 手动重跑（P0 修复后），17:31:05 落库最终版；
- 当前服务 17:33:41 才重启，`server.err.log` 只从这时开始；因此没有 15:00 执行记录；
- next_run 为 2026-12-10 15:00。

**给用户的结论**：系统确实能自动跑，但前提是后端进程在 15:00 活着；今天没有证据表明 15:00 自动任务成功，页面上的“最近运行成功”是“最新报告日期”的误读。要真正标识清楚，需要运行台账 + 自动/手动/补跑标签（改进项 2）。

---

## 五、国家队持仓新栏目专项方案

### 5.1 文件检查结论

包路径：`C:\Users\Administrator\Desktop\国家队持仓查询\`

- `SKILL.md`：100 行；方法、工作流、六条红线。
- `references/method.md`：124 行；不可观测、净额、三档归因、复权、量价拆解。
- `references/data-sources.md`：118 行；SSE/SZSE/EM/基金净值/持有人结构/单位换算。
- `references/checklist.md`：60 行；出数前后检查、常见误判。
- `scripts/refresh.py`：289 行，8 步；`os.chdir(DATA_DIR)`；缓存增量。
- `scripts/build_payload.py`：273 行；`numpy` 回归；payload 结构。
- `scripts/fetch_szse_share.py`：81 行；SZSE 79 页、dqgm 万份。
- `scripts/fetch_px_hist.py`：60 行；仅东财，无 Sina 回退。
- `scripts/fetch_nav_series.py`：83 行；东财 lsjz，endDate 动态。
- `scripts/fetch_turnover.py`：114 行；东财主通道 + Sina 估算。
- `scripts/data/`：种子 JSON + `template.html`（63.6KB）。

关键结论：
- 依赖：标准库 + numpy；Python 3.13 语法检查通过；后端 venv numpy 2.5.5；无需 pandas。
- 端点：SSE `query.sse.com.cn/commonQuery.do`（TOT_VOL 万份，18:00-21:00 披露）、SZSE `ShowReport/data`（dqgm 万份，仅最新一期，79 页/772 只）、东财 push2/push2his、基金 lsjz、Sina 备用。
- 模板：自包含单文件，无 CDN；仅可选实时层 fetch 东财（`template.html:961`），在 iframe/本地 http 下可能被 CORS 拦截，但会降级显示“行情基准日不可用”。
- 种子：`etf_rows`/`sse_daily`/`szse_share`/`px_hist` 均停在 2026-11-06；距 12-09 有 23 个交易日缺口。
- 六条红线：实时份额不覆盖官方、上一交易日基准、跨期复权、口径桥接、缺失写“待披露”不写 0、指标旁有人话结论。
- 离线可跑：`build_payload.py` 在临时目录成功生成 payload 与页面；但 `refresh.py` 首次运行依赖网络。

### 5.2 临时目录端到端实测（只写临时目录）

在 `%TEMP%\nt-test\scripts` 复制一份脚本与种子数据后运行：

```
python refresh.py
real 2m59.8s, exit 0
[1/8] 东财实时快照 0/16（限流，改用官方日频兜底）
[2/8] 交易日历取数失败（RemoteDisconnected），改用近 8 个自然日
      补齐 5/8 天，累计 92 天；12-05/06/09 无数据
[3/8] 深交所份额 完成（12-09，660/772 只；5 个目标中只命中 159629）
[4/8] 沪深300 取数失败，沿用已有 87 天（11-06）
[5/8] 净值序列 完成
[6/8] 成交额 完成
[7/8] 收盘价序列 16/16“新取”，但最新仍为 11-06
[8/8] 官方校准：沪份额 11 只（12-08）· 深份额 1 只（12-09）· 收盘价 16 只（11-06）
      生成 site/index.html 81KB
      份额末日 12-08；累计净申购 6,873 亿；16 只总规模 11,799 亿/4,324 亿份
      反推模型 b0=-109.71, b1=0.7386, 样本外 RMSE=267.5 亿
```

必须修复的失败点：
1. **日期列表依赖 EM**：EM 失败时只探测近 8 个自然日，而从种子 11-06 到 12-09 有 23 个交易日，导致 11-09～12-01 的缺口；必须改用本地交易日历或 45-60 天兜底。
2. **价格陈旧**：`fetch_px_hist.py` 只有东财通道，EM 限流时价格停在 11-06；页面份额日 12-08、价格日 11-06，净申购金额口径混合。必须加 Sina 历史日线兜底，或在价格未更新时禁止给出金额、标“待价格披露”。
3. **深市目标覆盖不全**：本次只命中 5 个目标中的 1 个（159629），文件 660/772 只；疑似翻页失败或报表结构变化。必须校验每个目标代码是否命中、页数是否齐全；未命中写“待披露/沿用旧值”，不能混入当前汇总。
4. **SSE 12-09 在 18:02 仍未披露**：符合 18:00-21:00 窗口；因此不能 15:00 或 18:00 跑，建议 21:30。
5. **回归模型不可靠时仍可能展示**：RMSE 267.5 亿（健康种子时 56 亿）；必须设置 RMSE/数据缺口门槛，不达标不出预估值。
6. **同比 hist 可疑**：payload `hist.p2506=15,076`、`p2606=3,591`，跨期份额折算未复权，当前模板未引用；在验证前不要展示任何同比。

### 5.3 文件搬迁设计

建议目标：
- 代码/规范：`ValuationOS\skills\national-team-etf\`（移动 `SKILL.md`、`references/`、`scripts/`，保留种子 `scripts/data/`）。
- 运行时数据：`ValuationOS\backend\data\national_team\`（首次初始化复制种子 JSON 与模板；之后增量写入）。
- 归档：`vault\06_估值系统\国家队持仓\{share_date}\`，保存 HTML、payload、运行日志。
- 不用桌面路径的原因：桌面路径不在项目/仓库内，无法被测试稳定引用；用户移动/清理会导致运行失败；版本管理、备份、迁移都不可控。移动后在 `skills/national-team-etf/README.md` 写明来源路径与迁移日期，保留可回溯来源。

技术细节：
- `refresh.py:34` 当前硬编码 `DATA_DIR = SCRIPT_DIR/data`；改为 `DATA_DIR = os.environ.get("NT_DATA_DIR") or SCRIPT_DIR/data`，其他子脚本保持相对路径；后端运行子进程时设置 `NT_DATA_DIR=backend/data/national_team` 并 `cwd` 到该目录，复制 `template.html` 到运行时。
- 不用复制两份脚本；技能只保留一份源规范，运行时数据独立，升级时只同步模板/脚本，不覆盖缓存。
- 若文件被占用导致移动失败，先用备份 zip/复制到目标并校验，再删除桌面原目录；不要同时保留两个“活”的运行副本。

### 5.4 后端设计

新增 `backend/app/services/national_team/`：
- `runner.py`：子进程执行 `refresh.py`，超时 600s，设置 `NT_DATA_DIR`、`PYTHONUTF8=1`；捕获 stdout/stderr 到 `logs/{run_id}.log`；解析 `[1/8]...[8/8]` 更新 stage；失败不覆盖上一份 payload。
- `payload.py`：读取 `payload.json`，校验：
  - 16 只 ETF、`seq.dates`、`ref.S/S0/P`、`ref.sh0`、`daily`、`est` 存在；
  - `ref.sh0` 必须是上一交易日；份额日/价格日分别记录；
  - 目标深市 5 只是否在最新深交所表中；缺失标记；
  - 计算 summary：`total_mv`、`net_wide`、`net_growth`、`cum`、`share_date`、`price_date`、`model_rmse`、`model_ok`。
- `archiver.py`：把 `site/index.html`、`payload.json`、日志复制到 vault 日期目录，文件名带日期；数据库保存路径。
- `scheduler.py`：独立 APScheduler job，21:30 工作日；失败/份额未到再试 22:30 一次；启动补跑；与韭菜 15:00 任务共存。
- `routers/national_team.py`：
  - `GET /api/national-team/status`：调度、运行中、last run、latest summary、stale；
  - `POST /api/national-team/run`：手动触发，202 返回 run_id；运行中 409；
  - `GET /api/national-team/runs?limit=20`；
  - `GET /api/national-team/runs/{id}`；
  - `GET /api/national-team/latest`：摘要；
  - `GET /api/national-team/latest/html`：FileResponse 归档页面；
  - 可选 `GET /api/national-team/series`：给原生图表提供 seq/daily 简化数组。
- DB `national_team_runs`：
  ```
  id TEXT PK, trigger TEXT, status TEXT, stage TEXT,
  started_at TEXT, finished_at TEXT, share_date TEXT, price_date TEXT,
  total_mv REAL, net_wide REAL, net_growth REAL, model_ok INTEGER,
  payload_path TEXT, html_path TEXT, log_path TEXT, error TEXT
  ```
  `CREATE TABLE IF NOT EXISTS`，不需要迁移旧数据。

### 5.5 调度设计

- 每个交易日 **21:30**（Asia/Shanghai）触发，原因：SSE 日频份额通常 18:00-21:00 披露；SZSE 只提供最新一期；21:30 命中率更高。
- 若 `share_date != 最近交易日` 或 `ref.P` 落后：标记“待披露”，当晚 22:30 重试一次；仍失败则保留上一份成功页面并显示 stale，不写 0。
- 启动补跑：若当前已过 21:30 且最近交易日无成功 run，启动后补一次。
- 与韭菜 15:00 共用 BackgroundScheduler 也可以，建议单独 job id、`max_instances=1`、`misfire_grace_time=1800`、`coalesce=True`。
- 设置项本轮不做；先在 config 写默认值 `national_team_enabled=true`、`national_team_cron="30 21 * * 1-5"`，设置页只读展示。

### 5.6 前端与图表方案

- Sidebar 新增“国家队持仓”，seal 建议“队”，desc“ETF 份额与净申购追踪”；`system.py:15-22` 与 `Sidebar.tsx:6-13` 同步；`App.tsx` 新增 `/national-team`。
- 页面结构：
  1. PageHeader：标题、份额日/价格日、自动运行标识；
  2. 状态卡：21:30、next_run、last run、stale/待披露、运行按钮；
  3. KPI 卡：三档估算持仓、沪市 11 只当日净申购、16 只全口径净申购、累计净申购、HS300 对照；
  4. 图表：优先嵌入自包含 HTML（完整 SVG 图表、tabs、表格）；上方用 React 做摘要；
  5. 历史记录表：run_id/日期/份额日/净申购/规模/状态/打开；
  6. 免责声明：推算、非官方、不构成投资建议。
- 图表实现对比：

| 方案 | 成本 | 视觉/交互 | 一致性 | 维护 | 结论 |
|---|---|---|---|---|---|
| iframe 嵌入模板 HTML | S | 高（模板已有 SVG/tabs） | 中 | 低（技能侧维护） | 推荐 v1 |
| React + SVG 重绘 | M/L | 中（需自己实现） | 高 | 高（双套逻辑） | 不建议首版 |
| 后端截图 | S | 高但静态 | 中 | 中 | 不建议（无交互） |

- 推荐：**iframe + 原生摘要卡**，同时提供“打开完整看板”全屏链接；模板加 `?static=1` 或去掉实时 fetch，避免 iframe 下 CORS 导致状态条显示“行情基准日不可用”。后续若要原生图表，只重绘净申购/份额序列，不复制整套。
- iframe 高度建议桌面 2200-2600px、移动端 3200px，内部可滚动；或用 `postMessage` 自适应（后续）。

### 5.7 数据口径与红线

- 页面必须同时显示“份额日”和“价格日”；两者不一致时：
  - 净申购金额不能静默使用旧价格；要么拉 Sina 价格兜底，要么标“价格未更新，金额待确认”；
  - 不能只写“行情基准日不可用，不影响份额数据”——本次实测证明它会影响净申购金额。
- 净申购基准必须是上一交易日官方份额；不得用当日份额自己减自己。
- 份额未披露写“待披露”，绝不写 +0；深市 5 只没有日频历史，明确“无日频，不计入逐日序列”。
- 16 只全口径 / 沪市 11 只 / 三档份额效应必须标口径并写桥接关系（11+5=16）。
- 跨报告期比较必须先复权；当前 `hist.p2506/p2606` 不要展示，待核验。
- 持仓是“推算”，不是“披露”；“国家队”身份不可直接观测，页面与简报都要写清楚。
- 模型预估值只在成交额/样本满足条件时展示；RMSE 267 亿的本次运行不出预估值。

### 5.8 风险

- SSE/SZSE 限流、页面结构变化；SZSE 79 页可能部分失败；必须做页数/目标代码校验。
- EM 限流导致价格/快照陈旧；必须加 Sina 兜底与日期校验。
- 种子数据陈旧（11-06，23 个交易日缺口）；首次运行必须用交易日历补齐或明确缺口。
- 模板实时层 CORS/缓存；用静态模式或后端生成。
- 首次运行 2-5 分钟；页面要显示运行中/阶段。
- 日任务失败、服务器未启动；依靠 catch-up + stale 显示。
- 历史同比复权问题。
- 磁盘增长：每次归档 HTML/payload，建议按日期保留，旧文件不删。
- 文件移动可能被占用；备份后再移动。

### 5.9 验收标准与独立验证

**验收标准**
- Given 服务启动，Then `/api/national-team/status` 返回 next_run=下一交易日 21:30、latest.share_date、latest.price_date、stale。
- Given 手动运行，Then 3-10 分钟内完成；DB 有 run 记录；归档 HTML 可打开；页面数字与 payload 一致。
- Given 份额未披露，Then 页面/API 显示“待披露”，不写 0，不显示“今日已更新”。
- Given 深市 5 只无日频，Then 页面显示“深市无日频”，不进入逐日序列；16 只/11 只口径桥接可见。
- Given 网络失败，Then 保留上一份成功页面并显示 stale/error，不覆盖。
- Given 定时器，Then next_run 正确；重启后 catch-up 生效；不占用 15:00。
- Given 模板页面，Then 无 CDN；核心图表可离线显示；可选的实时层失败有降级文案。

**独立验证步骤**
1. `curl /api/national-team/status`、`/latest`、`/runs`，核对字段与 payload。
2. 手动触发 `POST /run`，轮询 run 状态；检查 DB、归档 HTML、页面数字（至少 3 个数字与 payload 一致）。
3. 截图对照 `%TEMP%\nt-test\nt-refresh-preview.png` 与归档 HTML；检查 16 只表、三档、净申购序列、HS300 对照。
4. 模拟份额未披露（mock payload share_date 落后），确认“待披露”且无 0。
5. 模拟网络失败，确认 last good 保留。
6. 校验 11+5=16 桥接、沪市/全口径标签、复权提示、免责声明。
7. 检查 `grep -r "Desktop.*国家队" backend frontend` 无结果；确认已迁移。

---

## 六、本轮不建议做

1. **不要把国家队图表在 React 里全部重画**：首版 iframe 复用模板 SVG 成本最低、视觉最完整；重画是双套维护，收益低。
2. **不要做定时任务设置 UI**：用户明确以后再做；本轮只做状态展示与运行台账。
3. **不要恢复通达信/付费源作为前置条件**：未安装、认证不可控；先用免费 THS/财联社/Sina 补齐，保留降级。
4. **不要把 L1-L5 固定模板包装成“样本数据”**：没有真实样本就明确估算；WebSearch 采样作为可选后续，不放进首批。
5. **不要回补历史涨跌家数/涨停池**：免费源保留期外不可恢复；保持 null 与说明，不写 0。
6. **不要迁移历史脏目录/标题**：上一轮已决定不迁移；不要破坏研报链接。
7. **不要扩韭菜上午版/周报/更多市场/组合回测**：每日闭环和内容可信度未收口前不扩。
8. **不要在 15:00 或 18:00 跑国家队**：SSE 披露窗口 18:00-21:00；21:30 更稳。
9. **不要在 EM 限流时批量重试**：会延长封禁；加熔断/回退。
10. **不要做全站移动端重构**：只保证日历、状态卡、国家队页 390px 不失衡。

---

## 七、依赖与前置条件

- 后端改动需重启 uvicorn；前端改动需 `npm.cmd run build`；DB 新增表用 `CREATE TABLE IF NOT EXISTS`，无需迁移旧数据。
- 韭菜 LLM 需要后端进程的 Claude CLI 认证；失败必须回退规则稿并可见；LLM 成本/可用性未验证为稳定前置。
- Chrome 已配置 `CHROME_EXE`；PNG 依赖 Chrome；建议 PNG 失败不阻断 HTML/DB。
- 韭菜数据依赖网络：腾讯/新浪/乐咕/东财/同花顺/财联社；EM 限流是已知风险，需熔断/回退。
- 国家队依赖 SSE/SZSE/EM/基金净值；SSE 份额 18:00-21:00 披露；SZSE 仅最新一期；首次运行需要网络且可能 2-5 分钟。
- 国家队运行需要 numpy（后端 venv 已有 2.5.5）；Python 3.13 兼容；标准库 + numpy，无 pandas。
- 文件移动需用户确认、关闭占用文件的程序、先备份；迁移后不直接引用桌面路径。
- 当前工作区有 30+ 未提交改动和新增文件；执行前不要回滚/覆盖，建议按功能分批提交（本轮报告不涉及提交）。
- 时间：交易日历缓存当前可用；跨年/跨节假日前确认 `backend/data/cache/trade_calendar.json` 会刷新。

---

## 八、推荐执行批次

用户要求整批做完；以下给出内部顺序与并行建议。

**第一批（串行，先做，约 1.5-2 天）**
1. 共享底座：`db.py` 新增 `leek_runs`、`national_team_runs`；`config.py` 增加 national 默认配置；`main.py` 注册路由/调度；`system.py`/`Sidebar` 注册模块。
2. 改进项 1 日历：先加 `/api/leek/calendar`，再做 `MonthCalendar` 与 Leek 页集成。
3. 改进项 2 台账/状态卡：pipeline trigger、run 记录、状态卡、Home/Settings/历史标签。
4. 重启后端 + 前端构建，完成第一轮截图验收。

**第二批（可与第一批 UI 并行，约 1-2 天）**
1. 改进项 5 国家队后端：移动文件、`NT_DATA_DIR`、seed、runner/payload/archiver、DB、API、21:30 调度。
2. 修复实测的 4 个失败点：交易日历不依赖 EM、价格 Sina 兜底、SZSE 目标覆盖校验、RMSE/预估值门槛。
3. 夜间 21:30 做第一次真实运行；次日验收页面/归档/DB。

**第三批（依赖第二批后端接口，约 1 天）**
1. 国家队前端页面：Sidebar/路由/摘要卡/iframe/历史/运行按钮/免责声明。
2. 与第一批的日历/状态卡统一视觉；390px 截图。

**第四批（可与第二批并行，约 1.5-2 天）**
1. 改进项 3 数据源：THS 90 行业 + 财联社快讯；质量面板来源。
2. 改进项 4 三块内容：Sina 分钟时间轴、THS 净流入双栏、验证对答案、代表股。
3. 改进项 7 LLM 透明 + L1-L5 标识；先不做 WebSearch 采样。

**第五批（收尾，串行）**
1. 改进项 6 数据正确性：15:10、breadth 日期闸门、dt 不可得、ETF 新鲜度、EM 熔断、重试持久化。
2. 改进项 8 历史卫生 + 新增测试。
3. 全量截图、独立测试、文档与验收；在下一个交易日 15:10 观察自动运行，在 21:30 观察国家队运行。

**必须串行**
- DB schema -> run 台账/状态卡 -> UI 语义；
- fetch 数据/质量接口 -> narrative -> render；
- 国家队文件移动/env patch -> service -> scheduler -> 前端；
- 同一天 15:10 前完成 reliability 改动，否则不要改 15:00 行为。

**可并行**
- 日历 UI 与国家队后端（不同文件）。
- THS/新闻抓取与国家队脚本改造（不同文件）。
- 国家队前端与韭菜内容改造（不同页面）。

**如果只能先做 1-2 项**：先做日历控件 + 调度台账/状态卡。原因：都是用户本轮直接提出的、成本低、立刻消除每天可见的困惑；国家队后端可在同日并行启动，但首个真实运行应安排在 21:30。

---

## 九、证据索引

### 9.1 代码证据

- 韭菜调度：`backend/app/services/leek/scheduler.py:23-24,48-63,67-75,78-92,95-119,122-140,154-185`。
- 韭菜管线：`backend/app/services/leek/pipeline.py:57-60,131-135,162-270`。
- 数据采集/质量：`backend/app/services/leek/fetch.py:267-287,315-351,338-343,354-375,378-397,450-467,530-605,608-681,768-862,942-1020`。
- 文案/缺失区块/固定 profiles：`backend/app/services/leek/narrative.py:39-46,81-105,112-133,273-277,286,389-398,422-428,501-503,521,534-535`。
- LLM：`backend/app/services/leek/narrative_llm.py:26-41,191-219,261-289`；`backend/app/services/agent_cli.py:37-67`。
- 渲染：`backend/app/services/leek/render.py:42-48,107-127`；模板 `backend/resources/leek/leek_report.html.j2:51-62,185-210`。
- API/DB/入口：`backend/app/routers/leek.py:97-131,139-152,181-211`；`backend/app/db.py:44-52`；`backend/app/main.py:27-38`；`backend/app/routers/system.py:15-22,63-65`。
- 前端：`frontend/src/pages/Leek.tsx:174-177,190-191,193-209,216-221,223-235,246-305,294-304`；`LeekDay.tsx:69-77`；`Settings.tsx:238-265`；`Home.tsx:66-75,179-201,249-251`；`Sidebar.tsx:6-13,65-104`；`App.tsx:21-31`；`DataQualityPanel.tsx:53-82`。
- 原版：`大土豆开源最新文件/韭菜指数-v4（可直接跑）/SKILL.md:13,16,80-86,118`；`references/scoring-v4.md:17`；`输出/2026-10-29-全天-韭菜指数/build_report.py:106-135,139-169,393-412,436`。
- 国家队：`C:\Users\Administrator\Desktop\国家队持仓查询\SKILL.md:32-55,78-87`；`references/data-sources.md:5-31,90-101`；`references/checklist.md:7-13`；`scripts/refresh.py:34-36,44-48,99-141,145-153,204-260`；`scripts/build_payload.py:183-221,223-266`；`scripts/fetch_szse_share.py:22-62`；`scripts/fetch_px_hist.py:19-31`；`scripts/data/template.html:140,208-214,323,961`。

### 9.2 运行数据与 API

- `/api/health`：ok，v0.6.0。
- `/api/system/leek-scheduler`：next_run 2026-12-10T15:00:00+08:00；last_run 2026-12-09；last_status succeeded；catch_up=true。
- `/api/leek/status`：latest 12-09 succeeded，missing_count 0，stale=false；latest_quality critical_ok=true，zt_hist 15/20。
- `/api/leek/days`：8 条记录（12-09、10-29、10-08、06-30、06-29、06-22、05-14、01-30）。
- DB `leek_days`：12-09 created_at 17:31:05；12-09 备份目录 16:57；12-04 目录存在但无 DB 行。
- `server.err.log`：17:33:41 调度启动；无 15:00 记录。
- API 延迟：health/leek-days/leek-status/leek-html 均约 2-4ms；HTML 57,434