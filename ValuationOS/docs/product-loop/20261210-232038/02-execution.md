# 02 · 执行报告：情报台信息源精简与历史回补（2026-12-10）

执行：执行层后端工程师（N1）+ 前端工程师（N2）；真实代码改动 + 真实数据操作；未提交 git；未新增依赖；全部数字来自实际执行。
范围：01-pm-review 的 P0。N1=后端数据/回补；N2=Intel 前端 IA 重做。

## 1. 代码改动

| 文件 | 改动 |
|---|---|
| `backend/app/services/news_parse.py` | `SOURCE_DIRS` 仅保留 AI-HOT/TrendRadar；删除 `parse_xtweets` / `parse_followbuilders` 及全部相关正则；`PARSERS` 移除 xtweets/followbuilders；`_每日精选` 移出 `SOURCE_DIRS`/`WHITELIST_DIRS`（冻结导入），保留 `parse_daily_picks` 仅用于归档解析 |
| `backend/app/services/news_store.py` | 新增 `CORE_SOURCE_KEYS=(aihot,trendradar)`、`ARCHIVE_SOURCE_KEYS=(daily_picks)`、`REMOVED_SOURCE_KEYS=(xtweets,followbuilders)`、`BACKFILL_TRIGGER=backfill`；`SOURCES` 仅两核心 + daily_picks 归档行（kind=editorial_picks_archive、cadence=frozen、enabled=0，ensure_sources 幂等修正且绝不复建已删源）；health 仅两核心源 + `archive` 另列（不再透出 `system_health`）；`today_payload` 仅核心源、取消“精选置顶”；`days_payload` 重写为 from/to/sources/archive（≤366 天，默认 366 天→7-03 可达）；新增 `coverage_payload`；feed 默认排除归档、`archive=1` 显式包含；`list_runs`/`runs_today`/`last_usable_finished_at` 全部排除 `trigger=backfill` |
| `backend/app/routers/news.py` | `/news/days` 增加 `from/to/sources/archive/limit`（默认 366，400 校验）；新增 `GET /news/coverage`；`/news/feed` 已删源→400、归档需 `archive=1`→否则 400；`/news/digest` 已删源→404、归档显式可读；`POST /news/sync` 行为不变 |
| `backend/app/services/news_aihot.py` | 新增 `fetch_date(day)`（复用 gzip/406/schema 逻辑）；`AihotError` 增加 `status` 属性（回补逐日识别 404） |
| `backend/app/services/news_sync.py` | `status_payload` 不再返回上游 `system_health`；其余同步流程不变（白名单自动只导入两核心源） |
| `backend/app/services/system_map.py` | intel 模块 desc/sources/storage/refresh/endpoints 更新（pull、22:30/23:30、回补脚本、health/coverage/digest/sync 端点） |
| `backend/app/db.py` | 表注释更新（核心/归档源、trigger=backfill） |
| `README.md` | 新增「情报台（资讯）」：本地化/pull、两源、调度、存储、端点、回补命令、已删源行为 |
| `scripts/news_prune_sources.py` | 新增：备份→dry-run 计数→事务删除→更新 state→审计 JSON；幂等 |
| `scripts/news_backfill.py` | 新增：`--source aihot|trendradar --from --to [--dry-run] [--apply] [--delay]`；限速 0.8s/日、指数退避、逐日记录、幂等、items 整日重建；AI-HOT 写 adapter 不改最新状态；TR rawdb 仅在本地无官方日报时补录；台账 trigger=backfill |

未改动前端（N2 范围）；未新增依赖；未提交 git。

## 2. 删除与备份（维护窗口）

- 顺序：先改代码（SOURCES/解析器/白名单）→ 停服 → 备份 → 删除 → 回补 → 重启；`ensure_sources` 已不含 X/FB，全程未重插。
- 删除（实际）：`news_digests` 296 行、`news_items` 0 行、`news_sources` 2 行；`vault/xtweets` 152 个 md、`vault/followbuilders` 144 个 md（共 296 个）。
- 备份位置：`backend/data/news/_removed_sources_20261210/`
  - `valuationos.db.backup-20261210-233100`（SQLite `.backup`，21,372,928 字节；回读确认含 296 条 X/FB + 50 条精选）
  - `state.json-20261210-233100`（删除前 state）
  - `vault/xtweets/`（152）、`vault/followbuilders/`（144）
  - `audit-20261210-233100.json`、`RETENTION.txt`
  - 保留 30 天：`delete_backup_after=2027-01-09`（审计 JSON 记录；不在 UI 暴露）
- `state.repo.files_by_source` 已移除 xtweets/followbuilders（保留 aihot/trendradar/daily_picks），并记录 `removed_sources`。
- 幂等验证：重复 `--apply` 返回 `already_clean`，删除 0 行、不新增备份。
- 每日精选：50 digests / 245 items 原样保留；`news_sources` 标记 `editorial_picks_archive / frozen / enabled=0`。

## 3. 回补逐日结果（真实执行）

### AI-HOT 39 天（2026-11-01 ~ 2026-12-09）— succeeded

- run_id `7ed8965529db43b7bae04490fe1959a5`，23:31:04→23:31:41；39/39 inserted，失败 0，404 0，新增 339 items。
- 逐日条数：11-01:5、11-02:3、11-03:6、11-04:10、11-05..07:12、11-08:1、11-09:1、11-10..14:12、11-15:5、**11-16:0**、11-17..21:12、11-22:6、11-23:3、11-24..26:12、11-27:9、11-28:3、11-29:1、**11-30:0**、12-01..05:12、12-06:3、12-07:7、12-08:12、12-09:12。
- 0 条两天是上游官方稿件原文“今日安静，无大事发生”（非失败/非缺数据），正文如实入库。
- 未改动 `state.aihot_adapter`（仍为 12-10 / checked_at 22:33:47）；旧日期写 `is_adapter=1`、`upstream_status=api_backfill`，不覆盖“最新日”。

### TrendRadar rawdb（2026-08-28 ~ 2026-12-10 范围内缺失日）— degraded

- run_id `b643f71a791a4c87b4c1ea931cb4d5bb`，23:31:44→23:33:31；区间 105 天中 98 天已有官方日报（official_present，未触网、未覆盖）。
- 5 天补录成功（upstream_status=`rawdb_backfill`，正文含醒目标注）：
  - 08-28：255 条（crawl 11-04）
  - 12-01：255 条（crawl 14-49）
  - 12-02：254 条（crawl 20-32）
  - 12-09：254 条（crawl 10-07）
  - 12-10：255 条（crawl 13-27）
- 2 天上游 404（如实缺口，未造数据）：10-15、12-03。
- 官方 md 后到覆盖：存储层同一 `(source,date)` 按 body_hash 更新；离线测试验证官方条目替换 rawdb 且 upstream_status 回到 ok。

## 4. 最终数据快照（执行后实测）

| 源 | digests | items | 首日 | 末日 | 缺口（首末区间内） | 覆盖率 |
|---|---|---|---|---|---|---|
| AI-HOT | 161 | 1,946 | 2026-07-03 | 2026-12-10 | 无 | 1.0（161/161） |
| 世界新闻（TrendRadar） | 159 | 9,175 | 2026-07-03 | 2026-12-10 | 10-15、12-03 | 0.9876（159/161） |
| 每日精选（归档） | 50 | 245 | 2026-10-17 | 2026-12-08 | 12-01、12-02、12-03（区间内） | 0.9434（50/53） |

- 合计 370 digests / 11,366 items；核心两源有数据日 161 天（07-03~12-10）。
- 12-01/12-09/12-10 由“空/缺”变为齐；12-03、10-15 明确显示 TrendRadar 缺口（AI-HOT 当日有数据，status=partial）。
- 文件：`adapter/aihot` 40 个（12-10 + 39 回补）、`vault/trendradar` 159 个、`vault/daily_picks` 50 个；X/FB 目录与 DB 行为 0。
- 台账：`news_sync_runs` 共 5 行 = 3 常规（auto 22:30 succeeded / manual / catch_up）+ 2 回补（backfill）；常规 `last_success_at` 仍为 `2026-12-10T22:33:47+08:00`。

## 5. API 冒烟（重启后实测）

- `GET /api/news/health` → 200：sources 仅 `aihot`（fresh，12-10，12 条，upstream ok）与 `trendradar`（fresh，12-10，255 条，upstream `rawdb_backfill`）；`archive=[daily_picks(12-08, 50 天, archive/derived)]`；无 `system_health`；`ai_hot.adapter_date=2026-12-10`、`repo_latest=2026-10-31`。
- `GET /api/news/days?from=2026-07-03&to=2026-12-10&sources=aihot,trendradar` → 200，161 条；12-01 `complete {aihot:12, trendradar:255}`；12-03 `partial {aihot:12}` gaps `[trendradar]`；10-15 同上；12-09 `complete {12,254}`；12-10 `complete {12,255}`。
- `GET /api/news/coverage` → 200：两核心源首末/在库/缺日/覆盖率如上；精选归档另列。
- `GET /api/news/today?limit=5` → 仅 aihot/trendradar，日期 12-10。
- `GET /api/news/feed?source=trendradar&date=2026-12-09&limit=2` → total 254，首条“22亿巨贪…”（今日头条 #1）。
- `GET /api/news/digest/aihot/2026-11-01` → 200，5 条，`api_backfill`、`is_adapter=true`。
- `GET /api/news/digest/trendradar/2026-12-09` → 200，254 条，`rawdb_backfill`，正文含醒目标注。
- `GET /api/news/digest/daily_picks/2026-12-08` → 200，5 条，meta `archive/derived=true`。
- 已删源：`/news/feed?source=xtweets` → 400；`/news/days?sources=followbuilders` → 400；`/news/digest/xtweets/2026-12-10`、`/news/digest/followbuilders/2026-12-10` → 404。
- `GET /api/news/sync/status` → last_run=auto succeeded，runs 仅 auto/manual/catch_up（回补不出现在常规列表）。

## 6. 测试

- 基线：511 passed。首次全量（代码改完后、数据操作前）：**528 passed, 1 warning**（26.57s）；数据操作与重启后再次全量：**528 passed, 1 warning**。
- 新增/更新：`test_news_parse`（已删源无 parser/目录、精选冻结）、`test_news_sync`（X/FB/精选 zip 文件被忽略、官方覆盖 rawdb）、`test_news_aihot`（dated URL、404 status）、`test_news_store`（两核心 health+归档、days from/to/sources/archive、coverage 与 DB 一致、回补台账隔离）、`test_news_api`（新契约/已删源 400/404/coverage/归档显式读取）、新增 `test_news_backfill`（幂等、最新状态不污染、官方覆盖、dry-run、台账）、新增 `test_news_prune`（备份/审计/幂等/保留精选）。
- 全部离线：外部请求均注入 mock；未新增测试依赖。

## 7. 维护窗口时序（避开 23:30 重试的证据）

- 22:30 自动同步 succeeded，完成 22:33:47（台账 + 日志）。
- 23:30:00 重试任务运行，日志“资讯 23:30 重试跳过：succeeded”；23:30 后台账无新行 → 确认无同步活动。
- 23:30:5x `stop_app.ps1 -Quiet` 停服（PID 26852），端口 8770 释放。
- 23:31:00 prune apply；23:31:04–23:31:41 AI-HOT 回补；23:31:44–23:33:31 TR 回补。
- 23:33:45 `open_app.ps1 -NoOpen` 重启，health ok；日志显示“资讯启动补跑跳过：recent_sync”，未手动触发任何常规同步。leek 启动补跑 2026-12-10 属预期，未干预。
- 23:35 为加载 feed 已删源兜底加固再次重启（23:35:33 启动，PID 21160）；资讯补跑仍跳过（recent_sync），最终全量测试 528 通过，服务保持运行。
- 全程未在 23:25–23:30 停服；停服发生在 23:30 重试完成之后，且次日 15:10 前无其他定时任务。

## 8. 与 spec 的偏差

1. TrendRadar rawdb 实际 schema：`news_items` 254/255 行 + `platforms` 映射；`crawl_records` 是 1 行批次表（不是 254 条）。解析按实际 schema 实现并跳过不可靠 schema。
2. AI-HOT 11-16、11-30 为上游“今日安静”空稿（0 条），如实入库并在本报告披露。
3. health 的归档精选放在顶层 `archive` 数组（不计 sources 健康）；`system_health` 从 health/status 响应中移除（上游“2/4 在线”失真信息）。
4. `/news/coverage` 无参数、覆盖全库首末区间；days/feed 的归档读取统一用 `archive=1` 显式参数。
5. 回补台账复用 `news_sync_runs` 表但 `trigger=backfill` 并在常规查询中过滤（等价分离，便于同库审计）。
6. TrendRadar 显示名改为“世界新闻（TrendRadar）”，内部 key 不变。

## 9. 风险

- rawdb 补录无官方 AI 分析/RSS，仅为原始榜单；已醒目标注 `rawdb_backfill`，官方 md 到达会自动覆盖。若上游长期不产出官方 12-09/12-10，页面将持续显示补录来源。
- AI-HOT 接口非文档化；39 天一次性成功不代表未来稳定，限速/退避/逐日失败记录已实现。
- 旧前端构建仍引用 X/FB 与 `system_health`，在 N2 重建前相关页签可能显示空或报错（后端已按契约拒绝）；N2 完成后恢复。
- 备份目录含 X/FB 完整正文，30 天内（至 2027-01-09）需保留且不要暴露；到期确认后可删除。
- 回补运行与常规运行同表：后续任何新查询必须继续使用 `list_runs`/`runs_today`/`last_usable_finished_at` 的过滤语义（已有测试守护）。
- 停服重启触发了 leek 启动补跑（预期）；若其他模块补跑失败属于既有逻辑，不在本轮范围。

## 10. 前端（N2）执行记录

- 改动：`frontend/src/pages/Intel.tsx`（整页重写）、`lib/news.ts`（类型/来源标签/coverage/days/archive，删除 X/FB 与 system_health）、`components/news/NewsCommon.tsx`（删 X/FB 徽标，新增 RawdbBadge）、`NewsReader.tsx`（rawdb/归档说明）、`HomeIntelSection.tsx`（本地化/两源文案）、`components/settings/DailyTasksSection.tsx`（资讯描述）、`Sidebar.tsx`（描述）。
- IA：状态条（本地存储 · pull · 22:30/23:30 · 上次成功/下次运行）→ AI-HOT + 世界新闻（TrendRadar）两卡（最新日/条数/覆盖/缺口/rawdb 徽标/打开整篇）→ 同步与覆盖率（07-03~12-10、161 天、逐源 100%/98.8%、缺 10-15/12-03、44px 手动同步）→ 按月+按日浏览（全量 161 天，12-03/10-15 partial，12-09/12-10 补录标识）→ 信息流（默认 20 + 加载更多；两源筛选；搜索）→ 每日精选折叠归档（LLM 摘要说明、50 天可读、不计健康、无外链）→ 页脚。
- 构建：`tsc --noEmit && vite build` 成功；`index-oQsB5Ee7.js` 887,999 B（gzip 265.34 kB）/ `index-BAKKHVDa.css` 72,760 B（gzip 13.24 kB）；无新依赖。
- 截图：`docs/product-loop/20261210-232038/shots/`（intel 1440 亮/暗、390、7 月、12-03、feed、归档、首页、系统地图）。
- 清理：前端源码 grep `xtweets|followbuilders|system_health` = 0；无 `limit=30`、无旧“今日速览”。
- 限制：未点击手动同步、未调用 POST；rawdb 日格“补录”徽标只针对最近两个世界新闻日，更早补录日在阅读器内标注；归档正文可能出现旧来源字样（上游数据内容）。
- 服务未重启（后端 N1 已重启并保持 PID 21160）；后端数据未因 N2 改变。
