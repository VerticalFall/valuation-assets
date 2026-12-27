# 01 · PM 评审：情报台信息源精简与历史回补（2026-12-10）

产品经理：Explore 子代理（`pm-intel`，只读调研；未修改文件/DB/配置，未触发同步/删除；外网仅少量只读探测）
范围：确认本地/远程存储模型；精简为 AI 热点 + 世界新闻；删除 X-Tweets / Follow Builders；厘清每日精选；历史盘点与回补；按日浏览与 IA 优化；执行级 spec。

## 0. 先回答用户两个问题

1. **内容在本地，不在远程**：正文本地存于 SQLite（`news_digests` 622、`news_items` 9754、`news_sync_runs`）与 `backend/data/news/vault/<source>/YYYY-MM-DD.md`；页面只读本地，不触网；只有“原文”是远程链接。
2. **同步是拉取（pull），不是推送**：上游 GitHub Actions 产出后 push 仓库，本机每日 22:30 用 codeload 下载 zip（gh-proxy 兜底），AI-HOT 另拉 aihot.news；无 webhook、无消息推送。22:30 主跑 + 23:30 重试 + 启动超 24h 补跑 + 手动 `POST /news/sync`（202/409）。失败保留旧快照并标 failed/degraded，离线可读。
3. **“按日只到 11 月”是前端窗口**，不是数据缺失：`Intel.tsx:195-199` 固定 `/news/days?limit=30`，日期下拉只用这 30 天；后端支持 366 天，实际有数据 **159 天，最早 7-03**。本地最早约 5 个月，未发现“半年多以前”的更早内容。
4. **每日精选是什么**：不是独立信息源，而是上游用五源+路由日志生成的 **LLM 编辑摘要**（5 条/日 + 数字速览 + 领域速览 + “今天可写”）；与 AI-HOT/TrendRadar 标题精确重合 0，但引用 TrendRadar 143、X 39、FB 18、AI-HOT 36；条目无原文 URL。**本轮处置建议：保留既有数据、停止新增导入、移出核心源/健康计数，作为“精选归档”折叠展示；是否彻底删除或恢复导入，由用户确认。**

## 1. 数据与源现状

| 源 | 实际内容 | 本地覆盖 | 缺口 | 处置 |
|---|---|---|---|---|
| AI-HOT | 12-10 适配器 5 分区 12 条；仓库旧日报 7-03~10-31 共 121 篇 | 122 digests / 1,607 items | 11-01~12-09 共 39 天 | 保留，回补 |
| TrendRadar（=世界新闻） | 12-08 共 49 条/16 话题；含中国/特斯拉/东亚/北美/西欧/俄+RSS | 154 / 7,902，7-03~12-08 | 08-28、10-15、12-01、12-02、12-03、12-09、12-10 | 保留，显示名改“世界新闻（TrendRadar）”，内部 key 不变 |
| X-Tweets | 12-10 仅 2 博主 12 推文，无 items 明细 | 152 digests | 07-12、08-28、12-01、12-09 | **删除** |
| FollowBuilders | 12-10 11 位 builder、28 条，无 items 明细 | 144 digests | 08-28、12-01、12-09 | **删除** |
| 每日精选 | 上游 LLM 编辑摘要，5 条/日 + 速览 | 50 / 245，10-17~12-08 | 12-01~03、12-09、12-10；12-06 降级 0 条 | 保留数据、冻结导入、降为归档 |

## 2. 历史盘点与回补可行性

- **本地“下载数据”检索**：`Downloads`、`Documents`、`Desktop`、`D:\BaiduNetdiskDownload` 均未发现 obsidian-vault/TrendRadar/AI-HOT 等目录或 zip；仅见 `Desktop\valuation-assets.rar`（200MB，12-10 19:44，9,921 条目，含当前 DB/news/state；计数与现状一致），**没有额外历史可导入**。
- **AI-HOT**：`https://aihot.news/api/v1/dailies/YYYY-MM-DD` 实测 7-03/11-01/11-15/12-09 均 200 且日期一致（约 5-17 条/天），**可补全 39 天**；需限速、退避、逐日记录 404。
- **TrendRadar**：`raw.githubusercontent.com/VerticalFall/TrendRadar/master/output/news/YYYY-MM-DD.db` 在 08-28、12-01、12-02、12-09、12-10 存在（10-15、12-03 为 404）；db 为**原始榜单**（12-09/10 各有 254/255 条，crawl 10:07/13:27），无官方 AI 分析/RSS；官方 md 在 12-09/12-10 仍 404（仓库最后提交 12-08）。可补 5 天并标注“原始热榜补录”，官方 md 后续到达可覆盖；10-15、12-03 如实缺口。
- **每日精选**：无法从其他源重建；12-06 为降级稿。
- **补后预期**：12-01/12-09 不再全空；12-03（两源皆缺）与 TrendRadar 的 10-15 明确显示缺口。

## 3. 删除与精简方案

- **X/FB 范围**：代码（`news_parse` 的 `SOURCE_DIRS`/两个 parser、`news_store` 的 `SOURCE_PRIORITY`/`SOURCES`/ORDER、`routers/news.py`、前端 `lib/news.ts`/`NewsCommon`/`Intel` 的 digest 分支与筛选/页脚、相关测试）；DB（`news_digests` 296 行、`news_items` 0 行、`news_sources` 2 行）；文件（`vault/xtweets` 152 个/2.1MB、`vault/followbuilders` 144 个/3.1MB）；`state.files_by_source` 下轮自动刷新；`system_map.py` 与 README/docs。
- **顺序与安全**：必须先改代码再删库，否则 `ensure_sources()` 会重插五源。维护窗口停服；一次性备份（SQLite `.backup` + 两目录 + state + 审计 JSON），事务内 DELETE，dry-run 统计，重复执行 0 行；备份保留 30 天；回退=恢复备份+回退代码。
- **每日精选**：保留数据、冻结导入、降级为归档（不进来源健康/筛选/默认按日源）；不删除数据，等待用户确认。
- **保留后口径**：健康只展示 2 个核心源；每日=齐/部分/缺；空日期写“上游未产出/无归档”，不伪造；精选归档不计入源计数。

## 4. 信息架构/交互优化

- **现状问题**：5 源卡/筛选、首页速览混排整篇 digest 与条目、30 天窗口、feed 默认 50 无分页、无覆盖率面板、上游 `_系统健康` 仍报“2/4 源在线”且含已删 X/FB、手动同步按钮 40px。
- **本轮方案**：顶部固定“数据已本地化 · pull · 上次成功/下次运行”；核心区只留两栏（AI 热点 / 世界新闻）；“同步与覆盖率”面板（首日 7-03、在库/总天数、全部/部分/缺失、按月导航）；按日浏览“月选择 + 日期列表”全量可达；feed 默认 20 + 加载更多/按日分组；精选归档折叠独立；隐藏或改注上游健康；按钮 44px；390 单列、暗色沿用现有 token；无新增依赖。

## 5. 执行级 Spec

- **数据**：新增 `scripts/news_prune_sources.py --dry-run/--apply`；`scripts/news_backfill.py --source aihot|trendradar --from --to --dry-run`。回补记 `trigger=backfill`，不得计入 `runs_today` 重试判定与 `last_usable_finished_at`；AI-HOT 写 `adapter/aihot/`，不得用旧日期污染 `aihot_adapter` 最新状态；TR rawdb 写 `upstream_status=rawdb_backfill`，官方 md 后到覆盖；唯一 `(source,date)`、`body_hash` 幂等、items 整日重建；逐日记录失败并继续，末尾 degraded。
- **API**：`GET /news/days` 增 `from/to/sources`（≤366 天，默认两核）；新增 `GET /news/coverage`（首末、在库天数、缺日、覆盖率）；`GET /news/health` 过滤已删源并区分衍生层；`POST /news/sync` 不变；`POST /news/backfill` 可 P1；已删 source 的 feed/digest 返回 400/404。
- **前端**：`Intel.tsx`、`lib/news.ts`、`NewsCommon.tsx`、`NewsReader.tsx`、`HomeIntelSection.tsx`、`DailyTasksSection.tsx`；无新依赖。
- **测试**：删除彻底性（SOURCES/parser/UI/DB/文件无残留）；backfill 幂等、官方覆盖 rawdb、AI-HOT state 不被旧日期污染；来源过滤/已删源 400/404；缺日诚实；coverage 与 DB 一致；`/news/days` 全量；`POST /news/sync` 仅 202/409 mock，测试全程断网；CDP 390/暗色 mock，不触发真实同步。
- **维护**：更新 `system_map.py` 的 intel sources/storage/refresh/endpoints；README 记录本地化/pull、调度、回补命令；新增本轮 docs。
- **阶段**：P0=删 X/FB；AI-HOT 39 天回补；TR 5 天 rawdb 补录；按日全量+月导航+两源分区+覆盖率；system_map/README/测试。P1=回补 API/UI 按钮、近 30 天自动发现缺口、精选专题页、来源页。
- **验收**：health 仅 2 核（+精选归档）；UI 可达 7-03、159 天；12-01/12-09 不再空；12-03/10-15 明确缺；X/FB 零残留；测试断网全过；390/暗色无溢出。

## 6. 风险与回退

- AI-HOT 接口非文档化/限流；TR rawdb 无 AI 分析且 schema 可变；二次补录需标注来源；回补不得伪装为官方当日完整稿。
- 删除前必须备份；先改代码再删库；维护窗口停服，避免 22:30–23:45 同步窗口。
- 回退=恢复 DB/文件备份 + 回退代码；本轮未提交 git。
- 版权：内容仅本地个人研究使用，不对外分发。
