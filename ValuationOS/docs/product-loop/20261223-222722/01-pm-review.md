# 01 · 产品经理评审：情报台数据补齐、总结优化与重大事件时间线（2026-12-23）

> 角色：产品经理（Explore 子代理，只读；未改文件/未重启/未写库）。
> 范围：情报台（知识库）数据全量补齐、数据库迁移评估、「搜索全量信息流」说明、当日总结与 AI 分析优化、新栏目「AI 重点主体重大事件时间线」。

## 0. 本轮结论（3–5 句）

1. 用户 5 组需求中，第 4 组「日期对齐」是最高优先级且是**代码缺陷而非上游滞后**：AI Hot 当日日报 08:00（北京）已发布，但 12-23 早间 08:05 主跑无记录、看门狗在 partial 下用跨日数据（AI Hot 12-22 × TrendRadar 12-23）出了 degraded 稿并视为完成，15:05 数据齐后不再升级。
2. 「日期步进只到 12-10」是 UI 只渲染最近 14 天快捷 chips（12-23 往前 13 天正好 12-10）造成的错觉，全量按月网格被折叠且默认关；本地已有 AI Hot 174 天（07-03→12-23）与 TrendRadar 166/174 天。
3. 历史补齐：AI Hot 官方 API 可回溯到 **04-22**（+72 天，无 token 成本）；TrendRadar 无历史 API，rawdb 最早只到 **07-03**（12 月可补 6 天，10-15、12-03 是真缺口，如实保留）。
4. 数据库**保持 SQLite（WAL）**即可：20.38 MiB、33 表、新闻 6 表约 8.1 MB、13k 行 LIKE 查询 3–4 ms；迁移 DuckDB/Postgres 收益为负，FTS5 作为将来阈值触发项。
5. 「搜索与全量信息流」就是全量 13,023 条核心条目的关键词/来源/日期检索（外加“只看公司线索”开关）；建议保留 + 改名「资讯检索（全量）」+ 前置搜索入口，不建议删除。
6. 总结需升级 prompt v3：固定 4–6 条在双源同日 166 天里有 **45 天**候选不足 4 条，必须动态条数（推荐 AI 3–8、世界 3–6、合计 ≤12、≤2400 字，what/why 更自然充实）；随后批量补生成约 172 天历史总结（~3 小时，可断点续跑）。
7. 新栏目「重大事件时间线」工作量最大（L）：需新增实体/事件表、LLM 抽取与证据校验、API、脚本与前端页面，排在回补与总结口径稳定之后；主体名单/事件标准/位置/起点待用户拍板（见 1.6 Q6）。

---

## 1. 需求理解复述与澄清

### 1.1 需求一：信息全量更新与补齐

- **我理解你要什么**：把 AI Hot 与 TrendRadar 历史数据按「从 AI Hot 最早一天开始」的标准全部补齐（缺口补上、以该日期为基准同步 TrendRadar），并让页面上的日期步进/日期选择覆盖完整历史范围，不再只看到 12-10。
- **当前系统实际怎样（证据）**
  - 「日期步进只到 12-10」是 UI 展示造成：日期步进条只渲染最近 14 天快捷 chips（`Intel.tsx:484` `slice(0,14)`、`711-739`），以 12-23 为起点正好显示到 12-10；全量按月日期网格在折叠区且默认折叠（`Intel.tsx:193, 747-753, 911-1026`）。数据并未止于 12-10。
  - 本地数据覆盖（只读 `/api/news/coverage` 与 DB）：AI Hot **174/174 天**（07-03 → 12-23，2,069 条；4 天 0 条：10-05、10-26、11-16、11-30）；TrendRadar **166/174**（10,954 条；缺 8 天：12-12/14/16/18/19/22 + 10-15、12-03）；daily_picks 归档 50 天（冻结，不计健康）。
  - AI Hot 官方 API 可回溯到 **2026-04-22**：只读探测 04-21 及更早 404、04-22 起 200（04-22 的 `generatedAt` 为 2026-05-05，上游 5 月初补过历史；05-01 有 27 条、05-02 14 条、06-01 4 条、07-02 21 条，不是空壳）；本地缺 **04-22 至 07-02 共 72 天**。是否即“项目创建第一天”无法仅凭 API 验证（未验证），建议按“最早可回溯日报日 04-22”处理。
  - TrendRadar **无公开历史日报 API**（`news_trendradar_api.py:1-14`），历史补录只能走 rawdb（`scripts/news_backfill.py:53-54`）：只读 HEAD 抽样 04-22/04-30/05-01/06-01/06-30/07-01/07-02 均 404、07-03 返回 200；12-12/14/16/18/19/22/23 返回 200；10-15、12-03 返回 404。故 **TrendRadar 最早只能到 07-03，无法与 AI Hot 04-22 对齐**；12 月缺的 6 天（12-12/14/16/18/19/22）可从 rawdb 补，10-15 与 12-03 是上游真缺口（12-10 回补台账已记录 404）。补后 TR 172/174，覆盖 0.989，缺 2 天如实标注。
  - `news_sync.py:36` 的 `MAX_GAP_FILL_DAYS = 7` 只自动补近 7 天缺口，不负责 72 天历史；历史补齐需运行现成脚本（幂等、0.8s/日限速、3 次退避、逐日 404 不中断，`scripts/news_backfill.py:352-440`）。AI Hot 官方 API 无需 key/token（`news_aihot.py:4-13`），“用 Token 补齐”实际**零 token 成本**；限流/ToS 未验证（未做 72 连发）。
- **需要你拍板**
  - 是否认可“AI Hot 补到 04-22（+72 天），但 TrendRadar 只能从 07-03 起”这一现实边界？
  - 是否批准执行层运行 `news_backfill.py --apply` 写库（AI Hot 72 天 + TrendRadar rawdb 6 天）；10-15、12-03 保持缺口？
  - “日期步进范围扩展”具体希望是：仍保留近 14 天快捷 chips，但把全量按月选择放进同一可见面板（推荐），还是直接把 chips 做成全量可滑动？

### 1.2 需求二：数据库迁移评估

- **我理解你要什么**：随着历史补齐与持续采集，评估当前 SQLite 是否够用、要不要迁移到别的本地数据库（DuckDB 等），选最合适的存储方案。
- **当前系统实际怎样（证据）**
  - `valuationos.db` 文件 21,372,928 字节（**20.38 MiB**），`journal_mode=wal`，页 4096 × 5,218 页，SQLite 3.53.1，Python 自带 FTS5 可用。
  - 33 张表。新闻相关 6 表：`news_digests` 390 行、`news_items` 13,268 行、`news_sources` 3、`news_summaries` 3、`news_summary_runs` 1、`news_sync_runs` 13。
  - 体量分布（`dbstat`）：`news_digests` 4.32 MB、`news_items` 3.77 MB，合计约 8.1 MB；更大的其实是 `macro_asset_daily` 3.44 MB、`report_snapshots` 1.82 MB、`dividend_index_daily` 1.27 MB。
  - 文本量：`news_digests.body_md` 合计 2.64M 字符；`news_items` title 346K + summary 355K + company_matches 182K 字符，平均 67 字符/条。
  - 查询模式：按日期/来源取条目（有索引 `idx_news_items_date`、`idx_news_items_source_date`）；Feed 关键词为 `LIKE '%q%'` 全表扫描（`news_store.py:1004-1007`），13,268 行上实测 `英伟达`/`Anthropic`/`美联储` 3.4–4.0 ms。
  - 增长估算：AI Hot 约 4.1 KB digest + ~12 条/日；TrendRadar newsnow 快照约 34 KB digest + ~255 条/日（历史官方日报约 8.8 KB / ~51 条/日）。按每天双源快照算，一年增量约 25–40 MB（含索引），3 年 ~100–150 MB。`news_digests` 占大头且可归档/裁剪；`news_items` 100k 行约 ~25–30 MB。
- **结论**：**保持 SQLite（WAL）**。单用户本地、读多写少、单进程写入、数据量 MB 级、查询 ms 级，SQLite 是最低成本方案；迁移 DuckDB（偏分析型、单写并发与频繁小事务不如 SQLite）或 Postgres（额外服务/运维）收益为负。唯一值得做的是：搜索若未来变慢或条目 >5 万，再新增 FTS5 虚拟表（Python sqlite 已支持）；以及定期备份/清理旧 `.bak`（当前 `backend/data/` 有 3 份 21 MB 的 `.bak` 与 1 份 `_removed_sources_20261210` 21 MB 备份）。此项不需要你拍板，除非未来要多设备/远程访问。

### 1.3 需求三：“搜索全量信息流”板块是什么

- **我理解你要什么**：页面底部/下方那个“搜索全量信息流/搜索与全量信息流”到底是干什么的、有没有价值、是否名实不符。
- **当前系统实际怎样（证据）**
  - 位置：`Intel.tsx:1030-1207`，折叠区标题「搜索与全量信息流」（默认折叠，仅 URL 带 `q` 时展开：`Intel.tsx:194`）。
  - 调用：`GET /api/news/feed`（`news.py:109-125` → `news_store.feed_payload:982-1057`），每页 20 条 + offset 分页（`Intel.tsx:270-288`）。
  - 数据来源：`news_items JOIN news_sources`（`news_store.py:1018-1031`），默认只含核心两源（aihot + trendradar），排除已冻结的 `daily_picks`（`news_store.py:1002-1010`）。实测 `total=13,023` = AI Hot 2,069 + TrendRadar 10,954，**就是全部核心条目**，所以叫“全量信息流”不算名实不符。
  - 能力：关键词（`title` / `summary` / 来源名 LIKE）、来源筛选（全部 / AI Hot / TrendRadar）、日期筛选（与上方日期步进联动）、「只看公司线索」开关（`company_matches` 非空，来源是研报库 37 篇 + 公司搜索缓存，`news_sync.py:93-113`，不是语义实体识别）；点击条目打开 `NewsReader`，另有“原文”外链；结果支持“加载更多”。
  - 价值：有。实测 `q=Anthropic` 命中 428 条（AI Hot 303 + TrendRadar 125）；可按公司/主题翻历史。局限：仅 LIKE 扫描标题/摘要/来源名，不搜正文；不搜 `daily_picks` 归档；公司线索名单受限于你的研报/缓存（不含 OpenAI/Anthropic 等未研究主体）。
- **建议**：**保留 + 改名 + 前置入口**。定位为“资讯检索（全量条目）”，在情报台页头/总结卡旁放一个常驻搜索框，保留高级筛选折叠区；文案写明“覆盖全部已采集条目，不含已冻结的每日精选；‘公司线索’指命中你的研报与公司缓存名单”。备选是只改名；不建议删除（它是全量条目唯一检索入口）。是否改名为「资讯检索（全量）」请拍板（Q7）。

### 1.4 需求四：当天总结与 AI 分析优化

- **我理解你要什么**
  - 数据补齐后，对每个有数据的日期都生成当日总结（历史也可补）。
  - “AI 公司动态”不能固定 6 条：按影响力排序，不同日期条数可多可少；两板块条数别都死卡 6 条；格式上标题红色加粗没问题，但“发生了什么”写得太僵硬；总结文字生硬，希望更自然、更有描述。
  - **最重要**：每日情报总结里两边必须是同一天；不能出现 AI Hot 日报 12-22 和 TrendRadar 12-23 比照。
- **当前系统实际怎样（证据）**
  - 模型/格式：`news_brief.py:49` `PROMPT_VERSION=news_daily_brief/v2`；常量 `MIN_ITEMS_PER_SECTION=4`、`MAX_ITEMS_PER_SECTION=6`（`59-60`），全篇 `MAX_BRIEF_HANZI=1500`（`58`）；prompt 文件第 8 行“恰好 4–6 条、按重要性从高到低”，第 15 行“标题 ≤30 字，what 一句话，why 一句话，全文 ≤1500 汉字”；校验在 `news_brief.py:1042-1044`（条数）、`1073-1076`（汉字数）。渲染固定为 `1. **标题**｜发生了什么：…｜说明：…（来源：…）`（`news_brief.py:926-930`）。前端把 `**…**` 交给 markdown-it 渲染成加粗（`NewsSummaryCard.tsx:374` → `NewsMarkdown.tsx:16`）；`index.css:1068-1119` 对 `strong` 没有单独红色规则（看到的红色应来自当前主题/强调色），标题样式不改。
  - 12-23 当前总结：`mode=llm, status=degraded, trigger=catch_up, generated_at=2026-12-23T11:10:27`，`duration_ms=63,942`，`readiness=partial`，`meta.data_dates={aihot: 2026-12-22, trendradar: 2026-12-23}`，两板块各 6 条；AI 板块实际用的是 12-22 的 10 条 AI Hot 输入，12-23 的 Kimi K3.2 Flash、Cursor 零点击 RCE、Anthropic 14 天等待期复盘、Grok Build PR 等 12-23 AI Hot 条目都没有进入总结。
  - 历史总结只有 3 篇：12-11（v1, llm, ok）、12-13（v1, fallback）、12-23（v2, llm, degraded）；`news_summary_runs` 目前仅 1 行（12-23 11:09 catch_up）。`history_payload` 与前端明确写“不补写 12-14–12-22 等未生成日期”（`news_brief.py:450-451`、`NewsSummaryCard.tsx:441-442, 525-527`）。
- **日期错位的代码根因（不是 AI Hot 滞后）**
  1. **AI Hot 日报 D 在 D 日 08:00（北京）发布**：只读探测 `report.generatedAt`：12-23 = `2026-12-23T00:00:00.445Z`；12-22 = `2026-12-22T00:00:00.429Z`；07-02 = `2026-07-02T00:00:00.413Z`。所以 08:05 晨间同步可以拿到当天日报，不存在“当天要次日才有”。
  2. **12-23 当天时序**：`news_sync_runs` 记录 01:25 `catch_up` succeeded（此时 12-23 日报未出，取到 AI Hot 12-22，`fetched_at=2026-12-23T01:25:08`；TrendRadar 快照日期按抓取日=12-23，`news_trendradar_api.py:216-228`，实际是凌晨热榜）、11:10 总结（catch_up/degraded）、15:05 `auto` succeeded（拉入 AI Hot 12-23 与刷新 TrendRadar 12-23，`fetched_at=15:05`）。**08:05 晨间主跑、09:00 总结、09:30 重试均无记录**（结合 `misfire_grace_time=1800`，`news_scheduler.py:572-577`；当时进程是否在 08:05 前运行——日志已轮转，未直接验证，但台账可证）。
  3. **启动补跑只看 24h**：`catch_up_decision`（`news_scheduler.py:334-352`）仅在“从未成功或上次成功 >24h”时返回 run=True；01:25 刚成功过，11:09 启动时返回 `recent_sync` 不补采；`catch_up()` 随后直接调用看门狗（`news_scheduler.py:474-491`）。
  4. **看门狗接受 partial 并允许跨日取数**：`load_inputs` 对每源取 `<= target` 的最新 digest（`news_brief.py:458-466, 659-663`）；`readiness` 只有双源当日=ready、仅一源=partial、都不是=none（`697-704`）；`generate` 只在 none 时等待（`1225-1241`），partial 照常生成并把 `status=degraded`（`1338-1341`）——于是 11:09 用 AI Hot 12-22 配 TrendRadar 12-23 出了稿。
  5. **degraded 不再升级**：看门狗判定 `_valid_summary_today` 把 `llm+ok` 与 `llm+degraded` 都算完成（`news_scheduler.py:269-271, 293-294`）；15:05 同步带回 AI Hot 12-23 后，15:10 之后的看门狗全部 `succeeded` 跳过；09:30 重试窗口（+30 分钟）早已过去，错配被固化。数据口径区虽然如实写了缺口（meta.gaps），但对用户就是“两边没对齐”。
- **数量与历史批量生成的可行性（关键证据）**
  - 本地 174 天 AI Hot 中 4 天为 0 条（10-05、10-26、11-16、11-30）；AI Hot 分区分桶：技巧与观点 516、行业动态 498、产品发布/更新 485、模型发布/更新 310、论文研究 260。用 `_select_aihot` 规则模拟：AI Hot 公司候选 ≥7 条的有 103 天、4–6 条 25 天、1–3 条 36 天、0 条 6 天；TrendRadar 世界候选每天 11–30 条（平均 20.8，全部 ≥4）。
  - 双源同在的 166 天里，按现状 v2 “每板块 4–6 条 + 每源至少 4 条候选”的口径，只有 **121 天**满足输入下限；其余 **45 天** AI Hot 公司候选只有 0–3 条（如 12-14=2、12-21=3、12-13=3、11-30=0、11-16=0）。**所以如果要补生成历史每日总结，“固定 4–6 条”必须改成动态条数，否则 45 天会校验失败/降级。** 这也印证了你的判断：条数要随当日内容多寡浮动。
  - 批生成成本：单次 12-23 生成耗时 63.9s（本地 CLI fast，无工具，180s 超时）；169 天串行约 3 小时（不含失败重试；token/订阅成本未验证，`model` 字段记录为 None）。本地 `news_summaries.body_md`/meta 均显示 v2 结构不变可兼容。
- **需要你拍板**：同日硬规则、条数区间、文案长度/标签、批生成范围与旧稿处理（见 1.6 的 Q1/Q3/Q4/Q5）。

### 1.5 需求五：新栏目「AI 重点主体重大事件时间线」

- **我理解你要什么**：数据补齐、每日总结做好后，在情报台/知识库新增一个栏目：基于已收集的重要信息，按“重要主体 + 时间序列”建立重大影响力事件的历史合集；弱化世界宏观，聚焦 AI 公司与重点研究机构；例：Anthropic、OpenAI、英伟达、Meta、谷歌从 7 月起每次有影响力的模型发布或重大新闻，按日期成时间线。
- **当前系统实际怎样（证据）**
  - 可用原始字段：`news_items` 有 `date/source/title/summary/section/platform/rank/url/company_matches`；`published_time` 对 AI Hot 全为空（`news_aihot.py:237-245`），所以时间线日期只能用“日报日期/快照抓取日”，不能伪造精确时刻。
  - 主体信号充足：AI Hot 标题提及 OpenAI 318 条、Anthropic 205、NVIDIA/英伟达 77+16、Google/谷歌 128+12、Meta 45、DeepSeek 33、Kimi 30、Qwen 35、xAI 22、Mistral 12；TrendRadar 标题提及 英伟达 316、OpenAI 132、Anthropic 125、DeepSeek 133、华为 164、Google+谷歌 104、Meta 43、Kimi 23、Qwen 26。AI Hot 的 `模型发布/更新` 310 条 + `产品发布/更新` 485 条 + `行业动态` 498 条是最佳事件源。
  - `company_matches` 只适合辅助：AI Hot 195/2,069、TrendRadar 1,086/10,954、daily_picks 106/245；命中名单以研报/缓存公司为主（英伟达 395、META 117、苹果 115、微软 76、Alphabet 13 等），**不含 OpenAI/Anthropic**，且含“机器人”“太阳能”等噪声。
  - 现有 `news_summaries` 只有 3 篇，不能作为时间线唯一来源；`daily_picks` 归档无原文链接且已冻结（`Intel.tsx:1234-1241`），不建议作为主来源。
  - 无现成实体表/事件表（33 表中没有）；路由只有 `/intel`（`App.tsx:39`），侧栏「知识库」下只有“情报台”一项（`nav.ts:70`、`system_map.py:52`）。要新增表、抽取服务、API、页面/路由与导航。
- **大致方案（供确认）**：新增 `news_timeline_events`（entity/entity_kind/date/event_type/importance 1–5/title/summary/source/source_date/evidence_item_ids/url/model/prompt_version）与 `news_timeline_entities`（主体名、别名、类别、启用）；实体系默认词表 + 配置可改；候选先按别名正则 + AI Hot 分区（模型/产品/行业动态）+ TrendRadar `company_matches`/标题过滤；LLM 批量抽取（严格校验 evidence 必须命中输入条目、日期在范围内、事件类型枚举、无投资建议、无外链），幂等去重；每日增量 + 历史批构建脚本；前端时间线页（按主体切换、按日期倒序、类型/重要度标签、点击打开对应日报）。
- **需要你拍板**：位置（情报台内页签 vs 侧栏知识库新模块）、主体默认名单、重大事件类型与重要度门槛、时间起点（04-22 还是 07-03）、默认展示“仅重要”还是全部（见 Q6）。

### 1.6 必须由你拍板的问题（尽量少而关键，均附推荐默认）

| # | 问题 | 推荐默认 | 备选 |
|---|---|---|---|
| Q1 | 自动总结是否执行“双源同日硬规则”：AI Hot 与 TrendRadar 数据日期都必须等于总结日；缺任一源 → 不生成（等待输入；21:00 记 missed） | **是（硬规则）**；手动指定历史日期可保留但须显式 `force` 并提示 | 允许 partial 但显著标注（当前行为，会跨日，不推荐） |
| Q2 | 是否批准执行层写库回补：AI Hot 2026-04-22 至 2026-07-02（72 天，官方 API、无 token）+ TrendRadar rawdb 2026-12-12 至 2026-12-22（补 6 天）；TrendRadar 起点只能 07-03；10-15、12-03 保持缺口 | **批准**（先 dry-run 后 apply，先备份 DB） | 只补 TrendRadar；或都不补 |
| Q3 | 总结条数与篇幅 | AI 公司动态 **3–8 条**、世界与宏观 **3–6 条**、合计 ≤12 条；按重要性降序；输入不足可少于 3（最少 1 条；无输入写“输入未覆盖”）；全文 ≤**2400 汉字** | 维持 4–6 条，仅放宽字数 |
| Q4 | 文案格式与长度 | 保留两板块编号、标题加粗、来源；每条 `**标题**｜发生了什么：<2 句，40–80 字>｜为什么重要：<1–2 句，25–60 字>（来源：…）`（“说明”改“为什么重要”）；禁套话（“值得关注/值得期待/反映…布局”等），要求具体主体+动作+关键数字+影响 | 保留“说明”标签，只改内容；或完全去标签改自然段 |
| Q5 | 历史每日总结批生成范围与旧稿 | 回补后对 **07-03 至 12-23 双源同日**的约 172 天（跳过 10-15、12-03 两真缺口日）批量生成；04-22 至 07-02 无 TrendRadar，不生成双源总结；统一升级 12-11（v1）与 12-13（fallback）为 v3；预计串行约 3 小时，建议夜间跑 | 只从 12 月开始补；04-22 至 07-02 另做“仅 AI Hot”单源变体（需明示标注） |
| Q6 | 时间线栏目：位置/主体/事件标准/起点 | 位置：情报台内新增页签「重大事件时间线」（`/intel/timeline`），侧栏知识库仍为“情报台”；主体默认：OpenAI、Anthropic、Google/DeepMind、Meta、xAI、Microsoft、英伟达/NVIDIA、AMD、苹果、亚马逊、DeepSeek、阿里通义 Qwen、字节豆包、月之暗面 Kimi、MiniMax、华为昇腾/腾讯混元（可配置增删）；事件类型：模型/重大更新、产品/功能/定价、融资并购 IPO、重大合作订单、监管诉讼/出口管制、重大人事、财报/资本开支、安全事件、研究机构重要论文/基准；门槛 importance≥3 默认展示；起点 07-03（若 Q2 批准则 04-22 只看 AI Hot） | 侧栏“知识库”新增独立模块；展示全部事件不设门槛；起点改为 04-22 |
| Q7 | 「搜索与全量信息流」去留 | **保留 + 改名「资讯检索（全量）」+ 页头前置搜索框**，文案写明覆盖 13,023 条核心条目、不含每日精选、公司线索基于研报/缓存 | 仅改名；隐藏；删除 |

---

## 2. 证据与核查（补充）

### 2.1 数据覆盖（DB 只读查询 + `/api/news/coverage`）

| 源 | 在库天数 | 首日 → 末日 | 条目 | 缺口 | 类型拆分 |
|---|---|---|---|---|---|
| AI Hot | 174/174（1.0） | 07-03 → 12-23 | 2,069（4 天为 0：10-05、10-26、11-16、11-30） | 0 | 官方旧稿 121（07-03 至 10-31）+ api_backfill 39（11-01 至 12-09）+ api_ok 14（12-10 至 12-23） |
| TrendRadar | 166/174（0.954） | 07-03 → 12-23 | 10,954 | 8 天 | 官方 154 + rawdb 5（08-28、12-01、12-02、12-09、12-10）+ newsnow 快照 7（12-11、13、15、17、20、21、23） |
| daily_picks（归档） | 50 | 10-17 → 12-08 | 245 | 3 天 | 冻结，不计健康 |

### 2.2 关键文件与行号（日期错位/步进/搜索）

- 日期步进近 14 天：`Intel.tsx:484`、`711-739`；折叠区默认关：`Intel.tsx:193, 747-753`；按月全量：`Intel.tsx:911-1026`；上/下一天基于全量 `dayItems`：`Intel.tsx:485-487, 669-693`。
- 总结输入取数：`news_brief.py:458-466, 649-760`；readiness：`697-704`；不等待 partial：`1215-1241, 1338-1341`；已有 llm+ok 才跳过：`1255-1265`。
- 调度：`news_scheduler.py:269-271, 293-294`（degraded 视作完成）；`334-352`（catch_up 仅 >24h）；`474-491`（catch_up 后直接看门狗）；`572-577`（misfire 1800s）。
- 「搜索与全量信息流」：`Intel.tsx:1030-1207`、`news.py:109-125`、`news_store.py:982-1057`（实测 total 13,023；`q=Anthropic` 428）。
- 数据源语义：`news_aihot.py:4-13, 88-92`（AI Hot 按日 API 无需 key）；`news_trendradar_api.py:1-14, 216-228, 349-357`（快照日期=抓取日、保护旧稿）；`scripts/news_backfill.py:52-58, 148-180, 320-346`。
- 提示词与校验：`backend/resources/prompts/news_daily_brief.md:8, 15`；`news_brief.py:51-61, 926-930, 1042-1044, 1073-1076, 1106-1146`。
- 前端渲染：`NewsSummaryCard.tsx:374`、`NewsMarkdown.tsx:16, 35-96`、`index.css:1068-1119`。

### 2.3 数据库与检索

`journal_mode=wal`、`page_size=4096`、`page_count=5218`；`dbstat`：news_digests 4.32 MB、news_items 3.77 MB、macro_asset_daily 3.44 MB、report_snapshots 1.82 MB；LIKE 全表 3.4–4.0 ms；FTS5 可用。`db.py:276-380` 建表均为 `CREATE TABLE IF NOT EXISTS`，新增时间线表可沿用同一初始化方式（`db.py:488-507`）。

### 2.4 未验证项（诚实标注）

- 12-23 08:05 未运行是因为进程未启动还是其他原因：日志已轮转，仅能由 `news_sync_runs` 无 08:05 记录 + `news_summary_runs` 11:09 catch_up 推断（未直接验证）。
- AI Hot API 连续 72 次请求的限流/稳定性（只验证了单次 200，未做压力/连发）。
- 历史批生成的真实 token 成本：仅知单次 63.9s、`model=None`（模型实际解析未验证）。
- TrendRadar rawdb 07-03 之前只抽样 7 个日期均 404，未逐日扫描全部 72 天；但官方 vault 首日也是 07-03。
- 时间线抽取的 LLM 成本/质量（未建表、未调用）。
- 前端本轮只读源码，未运行浏览器验证。

---

## 3. 改进清单（按收益/成本排序，Top 8）

### 1) P0｜修复“当日总结跨日错配”：双源同日硬规则 + 启动先补采 + 就绪后自动升级

- **用户影响**：今天（12-23）总结就是错配实例（AI Hot 12-22 × TrendRadar 12-23），漏掉 12-23 多条 AI 公司动态；这是你点名的“最重要”。
- **证据**：`news_brief.py:697-704, 1215-1241, 1338-1341`；`news_scheduler.py:269-271, 293-294, 334-352, 474-491`；`news_sync_runs` 12-23 只有 01:25 catch_up 与 15:05 auto，无 08:05；`news_summary_runs` 仅 11:09 catch_up degraded（data_dates aihot 12-22 / tr 12-23）；AI Hot 12-23 日报 `generatedAt=2026-12-23T00:00:00.445Z`（08:00 北京）证明不是上游滞后。
- **建议改动范围**：`backend/app/services/news_scheduler.py`（`catch_up_decision` 增加“当日 08:00 后且今日 AI Hot/TR 未就绪→先补采”；`summary_watchdog_decision` 自动生成要求 readiness=ready、`llm+degraded` 在 readiness 变为 ready 时允许升级一次；防抖用 `runs_today`/state）；`backend/app/services/news_brief.py`（`data_readiness`/`load_inputs` 对 `newsnow_snapshot` 增加“抓取时间 ≥ 当日主跑后（如 ≥08:00）”才算当日；自动路径遇 partial 写 waiting_inputs 而非 degraded；保留手动指定日期 + `force`；meta 中记录 `data_dates` 不变）；`backend/app/config.py` 可加 `news_summary_require_same_day=True` 便于回退；测试 `test_news_schedule.py`/`test_news_brief.py`/`test_news_api.py`。
- **工作量**：M。
- **风险与回退**：严格规则下，TrendRadar 真缺日（10-15、12-03）或断网日会“无总结”（状态写明 waiting_inputs/missed），这是诚实取舍；回退 = 关闭 `news_summary_require_same_day` 恢复 v4 partial 行为，或 git revert；不改旧 summary。
- **验收标准**：
  - Given 12-23 01:25 已采 AI Hot 12-22 + TR 凌晨快照且 08:05 错过，When 11:09 启动巡检，Then 先补采（AI Hot 12-23、TR 12-23 且 fetched_at ≥ 08:00），再生成；`news_summaries.status='ok'`，`meta.data_dates` 双源均为 2026-12-23。
  - Given 07:30 AI Hot 当日未发布，When 看门狗运行，Then 不写 `news_summaries`，状态 `waiting_inputs`。
  - Given 当日已是 degraded（跨日口径）且 15:05 同步后双源当日就绪，When 15:10 看门狗运行，Then 重生成一次并转 ok；之后巡检 `succeeded` 不再重复。
  - Given 21:00 仍缺任一源当日，When 看门狗运行，Then 只写 state=missed，不写当日稿，状态含缺失源与最新数据日。
  - Given 既有测试，Then 原 805 基线 + 新增 ≥5 个假时钟用例全部通过。
- **独立验证**：`pytest tests/test_news_schedule.py tests/test_news_brief.py tests/test_news_api.py`；只读 SQL `select date,status,mode,json_extract(meta_json,'$.data_dates') from news_summaries`；执行层可用现有双源 12-23 数据做一次 `POST /news/summary/run?date=2026-12-23&force=1` 作为即时补救/验收（AI Hot 12-23 与 TrendRadar 12-23 均已在库，应得到 `ok` 且两日期=12-23）。

### 2) P0｜让“日期步进”真正覆盖全量，不再看起来止于 12-10

- **用户影响**：直接消除“只到 12-10、缺口大”的误解；全量 174 天（回补后 246 天）可发现、可达。
- **证据**：`Intel.tsx:484`（slice 0,14）、`711-739`、`193`、`666`（副文案）、`747-753`（默认折叠）、`911-1026`（按月网格）；`/api/news/coverage` 174/174、`/news/days` 174 天。
- **建议改动范围**：`frontend/src/pages/Intel.tsx`（把月份选择器移入“日期步进”面板或让折叠区默认展开；chips 可扩展到近 30 天或提供“更早”按钮；副标题写明“全量 04-22 → 12-23，共 N 天”；上/下一天保持在全量 dayItems 上走）；必要时 `frontend/src/lib/news.ts` 提取 helper；更新相应 UI 测试。
- **工作量**：S。
- **风险与回退**：纯展示改动，低风险；回退即还原 UI 提交。
- **验收标准**：
  - Given 打开 `/intel`，When 连点“前一天”超过 14 次，Then 可继续走到 12-10 之前（如 12-09、12-03）且按钮不禁用。
  - Given 在日期步进面板内，When 点月份 11 月/7 月，Then 显示对应月份全量日期网格（含缺失日标注），无需先发现隐藏折叠区。
  - Given 回补后 AI Hot 首日 04-22，Then 日期步进/月份范围显示 04-22 → 12-23（跨度 246 天），且“缺 10-15、12-03”如实显示。
  - Given 375px 视口，Then 日期/月份控件不溢出、可操作。
- **独立验证**：`npm.cmd run build`（PATH 加 `C:\Users\Administrator\tools\node-v24.23.0-win-x64`）；浏览器手工或现有 UI 测试；源码对照 `Intel.tsx`。

### 3) P1｜补齐历史数据：AI Hot 04-22 至 07-02（72 天）+ TrendRadar rawdb 6 天

- **用户影响**：满足“从 AI Hot 最早一天开始”的升级要求，并把 TrendRadar 12 月缺口从 8 天缩到 2 天；为时间线与历史总结提供数据基础。
- **证据**：AI Hot 只读探测 04-21 及更早 404、04-22 起 200；本地 `first_date=2026-07-03`；rawdb HEAD：12-12/14/16/18/19/22/23 200、10-15/12-03 及 07-03 之前抽样全 404；`scripts/news_backfill.py:53-54, 148-180, 320-346`、`news_aihot.py:88-92`；历史回补记录：aihot 39 天 inserted、TR 98 official_present + 5 inserted + 2 missing 404。
- **建议改动范围**：不改业务代码，运行现成脚本（执行层、用户批准后；先备份 DB）：
  - `scripts/news_backfill.py --source aihot --from 2026-04-22 --to 2026-07-02 --dry-run` → 确认 72 天全部 would_apply → `--apply`（预期 inserted 72，无 token，约 1–3 分钟）。
  - `scripts/news_backfill.py --source trendradar --from 2026-12-12 --to 2026-12-22 --dry-run` → `--apply`（预期 inserted 6、official_present 5）。
  - 更新 `news_aihot.py:5` 注释（最早可回溯 2026-04-22，不是 05-01）与 README。
- **工作量**：S–M（脚本已存在，主要是执行与核验）。
- **风险与回退**：上游限流/个别失败（脚本 0.8s 限速 + 3 次退避，幂等可重跑）；只写缺失日，不改已有 174/166 天旧稿；回退 = 按日期范围删除新插入行与 `adapter/aihot/YYYY-MM-DD.md`、`vault/trendradar/*.md`，或恢复回补前备份。
- **验收标准**：
  - `GET /api/news/coverage` → AI Hot `first_date=2026-04-22, present_days=246, span_days=246, missing_count=0`；TrendRadar `present_days=172, span_days=174, missing_days=["2026-10-15","2026-12-03"], coverage≈0.989`。
  - `news_digests` 中 AI Hot 04-22 至 07-02 的 `upstream_status='api_backfill', is_adapter=1`；12 月 6 天 `upstream_status='rawdb_backfill'`。
  - 既有 174 天 AI Hot 与 166 天 TR 的 `body_hash`/`item_count` 前后一致（未被覆盖）。
  - `news_sync_runs` 两条 `trigger=backfill` 台账均为 `succeeded`，无 missing_upstream/failed。
  - `GET /api/news/feed?date=2026-05-01&source=aihot` 有条目；`/api/news/days?from=2026-04-22&to=2026-07-02` 每天显示 `partial（缺 trendradar）`，不造假。
- **独立验证**：回补前后只读 SQL 统计（行数/首末日/按日不重复）；`adapter/aihot` 文件数 53→125、`vault/trendradar` 159→165；抽样对比旧 `body_hash`；`curl /api/news/coverage`。

### 4) P1｜升级总结 prompt v3：动态条数 + 更自然充实的“发生了什么 / 为什么重要”

- **用户影响**：解决“固定 6 条不够/不均衡”“文字生硬”“句子太干”三件事，并让 45 个低候选日也能生成历史总结。
- **证据**：`news_brief.py:59-60, 1042-1044`（4–6 硬限制）、`58, 1073-1076`（1500 汉字）；prompt 第 8/15 行；`news_brief.py:926-930` 渲染模板；候选模拟（AI Hot 公司候选 0–3 条的有 45 个双源日；TR 世界候选 11–30 条/日）。
- **建议改动范围**：`backend/resources/prompts/news_daily_brief.md`（新 v3：AI 3–8、世界 3–6、合计 ≤12、按重要性降序；what 2 句 40–80 字、why 1–2 句 25–60 字；全文 ≤2400 汉字；禁套话、要求主体+动作+关键数字+影响；保留禁交易词/禁外链/禁外部事实）；`news_brief.py`（`PROMPT_VERSION`、分板块 min/max 常量与校验、`MAX_BRIEF_HANZI=2400`、`_render_item_line` 标签改“为什么重要”、fallback 同步适配）；前端无需结构改动（`NewsSummaryCard.tsx:374` 继续 markdown 渲染；标题样式不动）；测试快照/校验用例。
- **工作量**：M。
- **风险与回退**：输出变长可能增加时延/校验失败率（180s 超时不变，失败降级/保留旧稿）；旧 v2 总结仍可读；回退 = 保留 v2 prompt 副本/常量并切回 `PROMPT_VERSION`。
- **验收标准**：
  - Given 合法 JSON 含 AI 8 条、世界 6 条，Then 通过校验；AI 2 条在输入不足时允许（规则放行），输入充足时 2 条拒绝；AI 9 条/世界 7 条拒绝。
  - Given 12-23 真实输入重生成，Then `meta.prompt_version='news_daily_brief/v3'`、总汉字 ≤2400、`what` 平均 ≥30 汉字且为 2 句、无“值得关注/值得期待”类套话、无交易词/URL，双源日期均 2026-12-23（依赖第 1 项）。
  - Given LLM 不可用，Then 仍生成同结构确定性降级稿，不覆盖已有 llm 稿。
  - Given 既有 v2 样例输出，Then 新校验器仍接受（向后兼容）；原 805 基线 + 新增用例通过。
- **独立验证**：`pytest tests/test_news_brief.py`；用固定 fixture 走 `_parse_llm_output`；执行层重跑 12-23 后读 `GET /api/news/summary/2026-12-23` 对比字数/字段长度；检查 `body_md` 无禁用词/URL。

### 5) P1｜新增「历史每日总结」批量补生成工具（可断点续跑、只在双源同日时生成）

- **用户影响**：把 7 月–12 月约 172 天都变成可读的每日总结，而不是只有 3 篇；历史不再是“未生成”。
- **证据**：仅 3 篇（12-11 v1 ok、12-13 v1 fallback、12-23 v2 degraded）；`history_payload` 说明不补写 12-14 至 12-22（`news_brief.py:444-452`）；单日生成 63.9s；`generate` 支持显式 day 与 `force`，但无批量入口（`news_brief.py:1175-1408`、`news.py:198-208` 一次一天且 409）。
- **建议改动范围**：新增 `scripts/news_summary_backfill.py`（参数 `--from/--to/--dry-run/--apply/--force/--chunk`；启动先做模型预检，预检失败直接退出不写稿；逐日检查双源同日可用 → 跳过已有 llm+ok → 调 `news_brief.generate(day, trigger="backfill")`；记录成功/降级/失败清单与断点；避免与手动“立即生成”并发冲突的提示）；`news_brief.py` 允许 `trigger='backfill'` 入台账、`history` 上限放宽（当前接口 limit ≤100，需覆盖 246 天时改默认/上限或分页）；前端历史总结入口可选展示“已生成 N 天 / 未生成”；测试（fake LLM 批量）。
- **工作量**：M。
- **风险与回退**：约 3 小时串行占用本地 CLI；期间手动生成可能 409/等待；模型失败时不要静默写 169 篇 fallback（默认中止并报告；用户的 Q5 决策决定是否允许降级稿）；回退 = 删除 `trigger='backfill'` 生成的 `news_summaries` 行与 `backend/data/news/summary/*.md`（或恢复备份），原 3 篇不动（除非 force 升级）。
- **验收标准**：
  - Given 回补后 07-03 至 12-23，When `--dry-run`，Then 列出 172 个双源同日候选、2 个缺口日（10-15、12-03）标注跳过、已有 3 篇按策略标记。
  - Given `--apply`，Then 每个生成日 `meta.data_dates.aihot == date` 且 `trendradar == date`，`status in (ok, degraded)`，无跨日；无 `mode=fallback`（除非 Q5 允许）；重复运行全部 skipped（幂等）。
  - Given 12-11 与 12-13 旧稿，Then 按 Q5 策略统一升级为 v3（或保留，由决策决定），且 body/meta 写明。
  - Given 模型预检失败，Then 脚本在写任何总结前退出并给出错误码。
  - Given 生成完成，`GET /api/news/summary/history` 可列出全部生成日；抽样正文满足 v3 格式。
- **独立验证**：只读 SQL 统计 `count(*)` 与 `sum(meta.data_dates 与 date 不等)`=0；`/api/news/summary/history?limit=...` 计数；抽查 10 天正文；`news_summary_runs` 台账包含 trigger=backfill、无异常错误码；重启/重跑验证幂等。

### 6) P1｜新增「AI 重点主体重大事件时间线」栏目（后端 + 抽取 + 前端，建议拆 6A 数据/API、6B 页面两步）

- **用户影响**：把“新闻流”变成按主体可回溯的重大事件时间线（Anthropic、OpenAI、英伟达、Meta、谷歌等），这是本轮新增能力，也是你排在补齐/总结之后的目标。
- **证据**：AI Hot 分区（模型发布/更新 310、产品发布/更新 485、行业动态 498、论文研究 260）；标题主体提及量（OpenAI 318+132、Anthropic 205+125、英伟达 316+16、NVIDIA 77+28、Google 128+41、Meta 45+43、DeepSeek 33+133 等）；`company_matches` 仅 195/1086 且不含 OpenAI/Anthropic；无现成实体/事件表；路由仅 `/intel`（`App.tsx:39`），知识库仅情报台（`nav.ts:70`、`system_map.py:52`）。
- **建议改动范围**：
  - 6A 后端：`backend/app/db.py` 新增 `news_timeline_entities`、`news_timeline_events`（含 entity、entity_kind、date、event_type、importance 1–5、title、summary、source、source_date、evidence_item_ids JSON、url、model、prompt_version、created_at；索引 entity+date）；`backend/app/services/news_timeline.py`（别名实体词表、候选查询、LLM 批抽取、严格 JSON 校验：evidence 必须命中输入条目、日期在范围内、类型枚举、禁交易词/外链、重要度 1–5；幂等去重）；`backend/resources/prompts/news_timeline_event.md`；`routers/news.py` 只读接口 `GET /api/news/timeline/entities`、`GET /api/news/timeline/events?entity=&from=&to=&type=&min_importance=`；`scripts/news_timeline_build.py`（--dry-run/--apply，可指定实体与日期范围）；`scripts/news_timeline_backfill` 可用 fake LLM 的测试 `backend/tests/test_news_timeline.py`。
  - 6B 前端：`frontend/src/pages/IntelTimeline.tsx`（主体 chips、按日期时间线、类型/重要度标签、来源与日期、点击打开 `NewsReader`/对应日报、默认 importance≥3 开关、移动端）；`App.tsx` 路由 `/intel/timeline`；情报台顶部页签切换；若要独立侧栏项则改 `system_map.py`+`nav.ts`；`lib/news.ts` 类型。
- **工作量**：L（6A M + 6B M）。
- **风险与回退**：LLM 误归因/幻觉——用 evidence 必命中 + 日期校验 + 保留原文链接 + 抽检；LLM 成本未验证，先小批量（3 个实体）试跑再全量；回退 = 关闭路由/页签、保留表数据或删除 `news_timeline_*` 行，不影响现有资讯/总结。
- **验收标准**：
  - Given `--dry-run` 指定默认主体与 07-03 至 12-23，Then 输出各主体候选数与预计事件数；`--apply` 后每条事件必有 ≥1 个存在的 `news_items` 证据（可按 source+date+title 关联），无日期越界，无体育/娱乐/普通社会条目。
  - Given 默认主体中的 Anthropic、OpenAI、英伟达、Meta、Google，Then 每主体至少有若干条事件（例如 ≥5，按实际数据核对），抽检 10 条与原文一致（无外部事实、无编造数字）；重复运行幂等（无重复事件）。
  - Given 调用 `GET /api/news/timeline/events?entity=Anthropic&min_importance=3`，Then 按日期倒序、字段齐全、可过滤类型/时间范围；未知实体返回空而非 500。
  - Given 刷新浏览器 `/intel/timeline`，Then 主体切换、时间线渲染、标签/来源日期/重要度可读，点击能打开对应日报；375px 可用；`npm run build` 通过。
  - Given 新增一天同步数据，Then 增量构建只为该日产生新事件，不改历史。
- **独立验证**：pytest（含 fake LLM 解析/校验/去重/证据关联）；只读 SQL 校验证据 JOIN 命中率 100%、重复率 <2%；API 只读 GET；前端构建 + 手工点选；抽检记录写入测试报告。

### 7) P2｜把「搜索与全量信息流」改名、前置入口并说明用途

- **用户影响**：消除“这个板块是做什么的”的困惑；同时保住 13,023 条全量条目的检索能力。
- **证据**：`Intel.tsx:1030-1207`、`news_store.py:982-1057`、`news.py:109-125`；Feed total 13,023、`q=Anthropic` 428；`company_matches` 来自研报+缓存（`news_sync.py:93-113`）。
- **建议改动范围**：`frontend/src/pages/Intel.tsx`（标题改「资讯检索（全量）」、说明文案、在页头/总结卡附近放常驻搜索框跳转 `#news-feed`；保留高级筛选；`data-intel-feed` 选择器不变）；测试选择器/文案同步；后端不改。FTS5 仅记录为后续观察项。
- **工作量**：S。
- **风险与回退**：低；回退改回标题/位置。
- **验收标准**：
  - Given 打开 `/intel`，Then 页头可见“搜索全部资讯”入口；输入 Anthropic 回车后定位到结果区且总数 428、来源计数 303/125 与 API 一致。
  - Given 展开筛选区，Then 文案明确“覆盖 AI Hot + TrendRadar 全部 13,023 条；不含已冻结每日精选；公司线索=命中你的研报/公司缓存”。
  - Given 带 `q=英伟达&src=aihot&fdate=2026-12-01` 的 URL，Then 结果与后端一致、可清除筛选、可加载更多。
  - Given 375px 视口，Then 搜索框与结果行不溢出。
- **独立验证**：前端 build；对比 `curl /api/news/feed?q=...` 与页面计数；源码检查文案；点“原文”/“站内阅读”无回归。

### 8) P2｜数据库策略落档：保留 SQLite + WAL，FTS5 作为可选后续

- **用户影响**：明确回应“要不要迁移”，避免无谓改造；后续规模增长有明确触发条件。
- **证据**：20.38 MiB、33 表、news 表 ~8.1 MB、13k 行 LIKE 3–4ms、FTS5 可用、WAL 开启；年增约 25–40 MB 估算；`db.py:276-380, 488-507` 建表/迁移方式。
- **建议改动范围**：README（或 docs）补“数据增长与保持 SQLite 决策”段与备份/清理建议；可选 `scripts/db_size_report.py`（只读输出表大小）；可选 `PRAGMA optimize`/WAL checkpoint 维护任务；时间线表索引随第 6 项加。不迁移 DuckDB/Postgres。
- **工作量**：S。
- **风险与回退**：仅文档/只读脚本，无风险。
- **验收标准**：
  - Given 运行只读大小报告，Then 输出与本次测量一致（总 20.38 MiB、news_digests/news_items 等）；给出“FTS5 触发阈值（如 >50k 条或搜索 p95 >100ms）”文字。
  - Given 不改变任何运行时读写路径，Then 既有测试与功能无回归。
  - Given 后续新建时间线表，Then 使用 `CREATE TABLE IF NOT EXISTS` 且重复启动幂等。
- **独立验证**：对照本次 SQL 数据；`pytest` 基线；README diff 审阅。

---

## 4. 本轮不建议做（含原因）

1. **迁移到 DuckDB / Postgres / 向量库**：当前 20 MB、13k 行、3–4ms 查询，SQLite 完全够用；迁移会引入写并发/运维/备份复杂度，收益为负。
2. **用非公开来源/爬虫“补齐” TrendRadar 04-22 至 07-03 或 10-15、12-03**：上游 rawdb 已抽样 404；硬造数据会破坏来源可信度，缺口应如实保留。
3. **在 04-22 至 07-02 生成“双源”总结**：TrendRadar 不存在，会重演日期错位；如要，必须单独定义为“仅 AI Hot”单源变体并显著标注（待 Q5）。
4. **现在就把时间线全量 LLM 抽取跑一遍**：主体清单/重大事件标准/起点未拍板，且应先完成回补与 v3 总结；建议先 3 个主体试跑再全量。
5. **为搜索引入 Elasticsearch/外部向量库**：FTS5 已内置可用；当前 LIKE 足够快，等触发阈值再上 FTS5。
6. **删除 12-11（v1）或 12-13（fallback）旧总结**：历史可读性有价值，应保留或统一升级（Q5）。
7. **改标题样式（红色/加粗/标签颜色）**：你已确认没问题；代码中只有 markdown 加粗，未发现 strong 红色规则（红色应来自当前主题），无需动 CSS。
8. **修改 08:05/09:00 等既有调度时刻**：排期与 AI Hot 08:00 发布是对齐的；问题在“错过后的补采与降级升级”，不是时刻本身。
9. **让模型自己判断日期/来源归属**：日期必须由代码按本地 digest 日期决定，模型只做归纳（保持现有约束）。

---

## 5. 依赖与前置条件

- **用户确认**：Q1–Q7（尤其 Q2 写库回补、Q5 批量生成与旧稿策略、Q6 时间线主体/事件标准/位置）必须先确认，执行层才能动写操作。
- **网络**：`aihot.news` 公开 API 当前 200（已探测，无需 key/token）；`raw.githubusercontent.com` 当前 200/404 正常（已探测）；`newsnow.busiyi.world` 今日 15:05 快照成功。限流/长时间可用性未验证。
- **模型**：本机 Claude Code CLI（config `ai_provider=local`，`claude_cmd` 已配置）；12-23 11:10 成功生成过一次（63.9s），批量前必须 `preflight` 成功，否则不得写 fallback 稿。
- **数据写操作由执行层完成**：`scripts/news_backfill.py --apply`、`scripts/news_summary_backfill.py --apply`、`scripts/news_timeline_build.py --apply`、`db.py` 新表、重生成 12-23 的 `POST /news/summary/run?date=2026-12-23&force=1`；写前先备份 `valuationos.db`。PM 本轮未做任何写操作。
- **数据前置**：第 3 项（回补）是第 5 项（历史总结）与第 6 项（时间线）的前置；第 1 项（同日硬规则）是第 5 项的历史口径前提。
- **工程基线**：后端 venv Python 3.13.14、全量 pytest 基线 805 passed（本轮遵守只读未重跑）；前端 `npm.cmd run build` 需 PATH 加 `C:\Users\Administrator\tools\node-v24.23.0-win-x64`；仓库有 266 项未提交改动，绝不回滚。
- **时间/成本预估**：回补 ~80 次 HTTP 请求（几分钟）；历史总结 ~169 天 × 约 64s ≈ 3 小时串行（真实 token/订阅成本未验证，建议夜间）；时间线抽取调用次数/成本未验证，先小批试跑。
- **独立性**：执行完成后由独立测试按各条目验收标准与验证步骤验收；特别是“双源同日”需在真实数据与假时钟单测两方面都验证。

---

## 6. 推荐执行批次

- **批次 0（现在，只读→确认）**：用户拍板 Q1–Q7。确认前不改代码/不写库。
- **批次 1（P0，S+M，最高收益/成本）**：第 1 项“同日硬规则 + 启动先补采 + 就绪升级”+ 第 2 项“日期步进全量可见”；同时可做一次性补救：在现有双源 12-23 数据上 `force` 重生成 12-23（验证应从 degraded 变 ok）。独立测试。
- **批次 2（P1 数据，S）**：第 3 项回补（AI Hot 04-22 至 07-02 + TrendRadar rawdb 6 天；先 dry-run，后 apply，再验 coverage）。这是后续总结与时间线的数据前置。
- **批次 3（P1，M）**：第 4 项 prompt v3（动态条数/文案/校验），验收通过后跑第 5 项历史总结批量补生成（约 3 小时，可断点续跑；按 Q5 策略处理旧稿与单源日）。独立测试。
- **批次 4（P1，L，拆 6A/6B）**：第 6 项时间线——先 6A 后端（表/词表/抽取/API/脚本，先 3 主体试跑），验收后 6B 前端页签/页面与导航；独立测试（含 fake LLM 与抽检）。
- **批次 5（P2，S）**：第 7 项搜索改名/前置入口 + 第 8 项 DB 决策落档（可选 FTS5 留作后续阈值触发）。

**为什么这样排**：第 1 项直接修复最痛点且改动集中；第 2 项成本极低、打消“只到 12-10”的误解；回补不依赖代码、是历史总结与时间线的共同前置；prompt v3 必须先于批量生成（否则 45 天会失败/降级）；时间线是新增能力、工作量最大且需求细节最多，放在数据与总结口径稳定之后；搜索改名与 DB 文档不阻塞任何主链路。

---

## 文件路径索引（本文简称 → 绝对路径）

- 项目根：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS`
- `Intel.tsx` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\pages\Intel.tsx`
- `NewsSummaryCard.tsx` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\news\NewsSummaryCard.tsx`
- `NewsMarkdown.tsx` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\NewsMarkdown.tsx`
- `index.css` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\index.css`
- `App.tsx` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\App.tsx`
- `nav.ts` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\lib\nav.ts`
- `news_brief.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_brief.py`
- `news_scheduler.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_scheduler.py`
- `news_sync.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_sync.py`
- `news_aihot.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_aihot.py`
- `news_trendradar_api.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_trendradar_api.py`
- `news_store.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\news_store.py`
- `news.py`（路由） → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\routers\news.py`
- `scripts/news_backfill.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\scripts\news_backfill.py`
- `news_daily_brief.md` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\resources\prompts\news_daily_brief.md`
- `db.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\db.py`
- `system_map.py` → `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\system_map.py`
- 数据库：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\data\valuationos.db`（只读打开）
- 状态：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\data\news\state.json`
- 配置（已脱敏）：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\data\config.json`
