# 03 · 独立验收报告：情报台信息源精简 + 历史回补 + IA 重做（2026-12-10）

测试经理：verification 子代理（`verify-intel`，只读独立复验）
验收窗口：2026-12-10 23:40–23:55（Asia/Shanghai）
**最终结论：PASS**（16 项必验 + 对抗探针全部通过；无阻断）

## 一、环境与最终状态

- 服务 `http://127.0.0.1:8770`，uvicorn PID **21160** 全程运行；health ok。
- 前端：`index-oQsB5Ee7.js` 887,999 B / `index-BAKKHVDa.css` 72,760 B；`GET /` 与资源 200；package.json/lock 无改动，无新依赖。
- 后端测试：**528 passed**（基线 511 + 17 资讯相关新增），1 warning（环境内 starlette/httpx 弃用提示，非本轮引入）。
- 数据快照：370 digests / 11,366 items / 5 sync_runs，验证前后零漂移；未提交 git（HEAD 仍 `b437670`）。
- 浏览器：Chrome 137 headless + CDP；截图与原始证据存临时目录（本报告引用数字均来自独立复测，不采用执行层截图作结论）。

## 二、验收结果（16 项，全部 PASS）

### A. 数据完整性与诚实性
1. **A1 PASS**：独立只读 SQL 与 `/api/news/coverage` 完全一致：AI-HOT 161 digests / 1,946 items / 07-03~12-10 / 缺 0；TrendRadar 159 / 9,175 / 07-03~12-10 / 缺 10-15、12-03（98.76%）；每日精选归档 50 / 245（10-17~12-08，50/53）；合计 370 / 11,366。320 条核心 digest 的 `item_count` 与实际明细全部一致，mismatch=0；所有 `file_path` 存在。
2. **A2 PASS（回补真实性）**：AI-HOT 11-01 5 条真实新闻（Figma、Nvidia-Nscale、Wiz 等，带原文链接），`upstream_status=api_backfill`；11-16、11-30 为上游“今日安静”0 条空稿，正文如实、无伪造；TrendRadar rawdb 5 天 08-28=255、12-01=255、12-02=254、12-09=254、12-10=255（1,273 items），标题与正文醒目标注“原始热榜补录（rawdb_backfill），不含官方 AI 分析/RSS，官方日报到达后自动覆盖”；无“官方完整稿”伪装。状态分布：AIHOT ok 121 / api_backfill 39 / api_ok 1；TR ok 154 / rawdb_backfill 5。
3. **A3 PASS**：`/news/days` 161 天，最早 2026-07-03；12-03、10-15 为 partial（仅 AI-HOT 12 条，缺世界新闻）；12-01/02/09/10 complete（如 12-09：12+254）；UI 日期网格与 API 一致。
4. **A4 PASS**：每日精选 `news_sources` 为 `editorial_picks_archive / frozen / enabled=0`，digests 50 / items 245 保留无增；health 中归入 `archive`（archive/derived=true），不计核心健康；UI 折叠区说明“上游基于多源生成的 LLM 编辑摘要、约 5 条/日、无原文链接、2026-12-10 起停止导入、不计健康”；与 PM 前快照一致（22:30 旧同步仅更新既有 12-08 行 fetched_at，无新增）。
5. **A5 PASS（台账隔离）**：`runs_today` 仅 auto/manual/catch_up（3 条），不含 2 条 `trigger=backfill`；`last_usable_finished_at=2026-12-10T22:33:47+08:00`（22:30 那次）；`next_sync=2026-12-11T22:30`、retry 23:30；回补未改变调度判定。

### B. 删除彻底性（X-Tweets / Follow Builders）
6. **B6 PASS**：DB digests/items/sources 残留均 0；`vault/xtweets`、`vault/followbuilders` 不存在；vault 仅 aihot(121)/trendradar(159)/daily_picks(50)；state keys 无已删源。备份 `backend/data/news/_removed_sources_20261210/`：SQLite backup 21,372,928 B（`integrity_check=ok`，回读 296 条 X/FB）、两个 vault 目录（152+144 个 md）、state 副本、审计 JSON、RETENTION（保留至 2027-01-09）。
7. **B7 PASS**：`/feed?source=xtweets|followbuilders` → 400；`/days?sources=followbuilders` → 400；`/digest/...` → 404；health/today/days 默认仅两核；`news_prune_sources.py --dry-run` 返回 `already_clean`、0 行、精选保留（未执行 apply）。
8. **B8 PASS**：`frontend/src` 与 dist/线上 bundle 中 `xtweets|followbuilders|system_health` 均 0；来源筛选只有 全部/AI-HOT/世界新闻；页脚仅两核 + 归档说明。豁免：每日精选历史正文中偶现旧来源字样属上游数据内容。

### C. 前端 / IA
9. **C9 PASS**：状态条明确“内容已本地存储 / 定时拉取 22:30（23:30 重试）/ 上次成功 12-10 22:33 / 下次 12-11 22:30 / 页面只读本地快照”；两源卡与覆盖率面板数字与 API 一致；1440 亮/暗、390 亮均无页面级横向溢出（390：scrollWidth=375=clientWidth）；console/pageerror/log/networkFailed/HTTP≥400 全空；暗色背景 rgb(16,27,33)。
10. **C10 PASS**：月份选择 7–12 月；7 月 29 格含 07-03（complete，100 条）；点击后 feed 按日期过滤；10-15、12-03 显示 “12 条 · 缺世界新闻 / 仅 AI 热点”（partial）；12-09/12-10 带“补录”徽标；12-01 complete 267；UI 与 API 全量一致。
11. **C11 PASS**：feed 默认 20 → 加载更多 40 → 60；source 过滤仅两核；搜索“美联储”78 条且首屏命中；外链全部 `target=_blank rel="noopener noreferrer nofollow"`（阅读器 508 个外链全部合规）；精选归档默认折叠、展开 53 格（50 可用 + 3 缺失禁用）、12-06 如实 0 条、无外链；全程未点击手动同步。
12. **C12 PASS**：首页情报速览 2/2 源新鲜、12-10、5 条、本地化文案；设置 DailyTasks 文案改为“AI-HOT + 世界新闻（TrendRadar）· 本地只读情报”；系统地图 intel sources 已更新为 GitHub obsidian-vault（TrendRadar）+ AIHOT API，storage/refresh 含 vault 两目录、adapter/aihot、22:30/23:30、news_backfill.py；无已删源；其余 7 个页面回归 0 错误。
13. **C13 PASS**：`GET /` 引用新哈希；JS/CSS 200 且大小与磁盘一致；无新依赖。

### D. 工程/安全/回归
14. **D14 PASS**：全量 pytest **528 passed**；新闻 4 个测试文件 36 例，含回补幂等、官方覆盖 rawdb（逐行断言 upstream_status 回到 ok）、AI-HOT 最新状态不污染、台账隔离、coverage 与 DB 一致、已删源/归档契约；全部 mock，断网运行。
15. **D15 PASS**：验证窗口内 0 个 POST；`news_sync_runs` 仍 5 行；digests/items 计数不变；06 目录 23:00 后无变更；23:35 重启触发的 leek 启动补跑写 cache 属既有逻辑（degraded），非本轮测试。
16. **D16 PASS**：无 git 提交；无新依赖；备份目录/文件无法经 SPA 导出（返回首页 HTML），未暴露。

## 三、对抗性探针（独立）

- `/days from>to`、367/368 天、非法日期 → 400；`feed?limit=0/-1`、offset=-1 → 422；offset 超大 → 200 空列表；非法 digest 日期/来源 → 400/404；`days?sources=未知` → 400。
- 24 个混合 GET 并发全部 200、同路径字节级一致（0.20s）。
- 结果：PASS。

## 四、非阻断观察

1. `health.last_sync.summary` 与 `sync/status.runs[].summary` 中仍含删源前最后一次 22:30 同步的历史解析统计（键名出现 xtweets/followbuilders）；这是历史运行记录，来源/UI 均干净，下一次同步后自然消失。
2. `state.json` 内部保留上游 `system_health` 数据块与 `removed_sources` 删除台账；API 与前端已不返回/不展示 `system_health`。
3. 验证以只读方式打开备份 SQLite，SQLite 在备份目录生成 0 B WAL 与 32 KB SHM sidecar；备份 DB 本体未改（mtime 23:31，integrity ok）。
4. 主库 WAL mtime 被只读连接/checkpoint 触及，逻辑数据零变化。
5. 390 宽侧栏顶部导航 chips 在横向滚动容器内，属既有移动端设计，页面本体无溢出。
6. `/days` 无参数时按 366 天返回自然日（含无数据日），UI 使用 coverage 首末（07-03~12-10）查询；显式 from/to 符合需求。
7. 每日精选 12-06 为上游降级 0 条稿，归档如实显示 0 条、可点开；12-01/02/03 为禁用缺日。
8. pytest warning 来自环境内 fastapi/httpx，与本轮无关。

## 五、特别标注

- **官方 md 后到覆盖 rawdb 只有离线测试证据**：当前上游官方 md 12-09/12-10 仍 404；页面/接口以 `rawdb_backfill` 明确标注，未伪装官方完整稿；覆盖路径由 `test_trendradar_rawdb_official_present_and_overwrite` 断言（官方写入同 (source,date) → updated、status 回 ok、rawdb 正文清除）。
- **数据变化归因**：23:31–23:33 执行层删除 296 X/FB + 回补（AIHOT +339 items，TR +1,273 items）；22:30 旧代码常规同步仅更新既有精选行 fetched_at；23:35 重启触发 leek 启动补跑（cache，无 06 报告）；验证窗口自身只读、零逻辑写入。
- “更早历史”结论：本地与上游归档实际最早均为 2026-07-03；未发现用户所说“半年多以前”的更早本地副本（含 Desktop\valuation-assets.rar 与当前一致）。

## 六、结论

**PASS。** 两源精简、X/FB 删除与备份、AI-HOT/TrendRadar 回补真实性、缺口诚实、每日精选归档冻结、按日浏览全量、IA 与移动端、审计台账隔离、528 测试、零手动同步与零逻辑数据漂移均独立复验通过；剩余为历史 summary 文本、备份 sidecar 等非阻断观察。
