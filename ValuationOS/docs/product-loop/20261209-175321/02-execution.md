# 本轮执行记录（2026-12-09）

> 用户确认：全部 8 项；韭菜首跑 15:10；国家队 21:30（工作日）；国家队图表 React 摘要 + iframe 完整看板。
> 基线：大量未提交改动（上一轮 P0 等），本轮不提交、不推送、不回滚。

## A1 · 共享底座 + 韭菜运行台账 + 日历 API + 数据正确性（完成）

对照 PM 条目 1（后端）、2、6、8（后端）。执行代理 `exec-leek-ops`（a0fdf976c05d8f944）。

### 新增
- `backend/app/services/leek/runlog.py`：`leek_runs` 台账读写；写失败不影响报告。
- `backend/tests/test_leek_runs.py`、`test_leek_calendar_api.py`、`test_leek_quality_gates.py`。

### 修改
- `backend/app/db.py`：新增 `leek_runs` 表 + 索引（CREATE TABLE IF NOT EXISTS）。
- `backend/app/config.py`、`backend/data/config.json`：cron `10 15 * * 1-5`（15:10）。
- `backend/app/services/leek/pipeline.py`：
  - `run_leek(trigger=auto/manual/catch_up/retry/backfill)`，running→succeeded/degraded/failed、阶段更新、summary_json；
  - breadth 统计日不一致 → 不参与打分、中性/降级；
  - PNG 失败非致命（HTML/DB 保留，`png_error` 入 meta/summary）。
- `backend/app/services/leek/scheduler.py`：
  - 删除内存重试集合，重试以 `leek_runs` 判定（16:30 截止、每交易日最多一次 retry，主跑后 +10 分钟）；
  - catch-up：15:10 后无成功产出才补跑，degraded 不算完成；
  - 状态新增 `last_auto_run / last_manual_run / last_report / running_stage / running_since / active_run / retry_pending / retry_at / scheduler_running`；旧 `last_run` 保留但语义为最新报告日期。
- `backend/app/services/leek/fetch.py`：
  - `EmCircuitBreaker`（push2 限流立即熔断、连续断连≥2 熔断；每次 run 重置），熔断后走腾讯/新浪回退；
  - `fetch_pools` 返回 dt 状态（`dt_unavailable`），raw 增加 `dt`；
  - `assess_bundle_quality` 增加 breadth 日期不一致、dt 状态、ETF as_of 当日行检查；ETF 纳入 critical。
- `backend/app/services/leek/narrative.py`：统计日不一致的文案与展示、跌停“—（不可得）”、相关措辞。
- `backend/app/services/leek/narrative_llm.py`：统计日不一致时 up/down 置空、dt 不可得给 null。
- `backend/app/services/leek/render.py`：PNG 异常捕获，HTML 仍写盘。
- `backend/app/services/leek/calendar.py`：`cache_status()`、`load_calendar_cached_only()`。
- `backend/app/routers/leek.py`：`GET /leek/calendar`；`/leek/days` 合并仅归档条目（12-04 → archived/in_ledger=false）、`quality_present`；`/leek/run` 传 trigger。
- `backend/app/routers/system.py`：调度状态新字段。
- 测试更新：`test_scheduler_config.py`（15:10）、`test_leek_status.py`、`test_leek_reliability.py`、`test_leek_backfill.py`。

### 验证
- `pytest -q`：**98 passed**（1 个 Starlette 弃用警告）。
- 后端重启：PID **26220**；`/api/health` ok；`/api/system/leek-scheduler` cron=`10 15 * * 1-5`、next_run=`2026-12-10T15:10:00+08:00`、`last_auto_run=null`（诚实：无自动记录）、`retry_pending=false`。
- `/api/leek/calendar?year=2026&month=12`：12-09 有报告、12-10 未来交易日、12-12 周末；非法年份 422。
- `/api/leek/days`：9 条，12-04 为 only-archive；历史 quality=null → `quality_present=false`。
- 未触发 live 韭菜管线；未生成新报告；`leek_days` 仍 8 行未改；归档目录 mtime 未变。

### 遗留（后续批次处理）
- 前端 `Settings.tsx` 仍用旧 `running` 语义，C 批次改用 `scheduler_running`。
- 历史行 quality 为旧格式，不回写；新闸门从下一次运行起生效。
- PNG 缺失时 `/api/leek/days/{day}/png` 404，C 批次做占位。
- 明日 15:10 首次真实自动运行（含重试）待实盘观察。

## A2 · 韭菜数据源与内容补齐（完成）

对照 PM 条目 3、4、7（A2 部分）。执行代理 `exec-leek-content`（aea0d0b0321bf1f8f）。

### 改动
- `fetch.py`：
  - `fetch_sector_boards_ths`（THS 90 行业，含净流入/领涨股；失败回退新浪 49，`meta.sources.boards` + 质量说明）；
  - `fetch_news`（财联社 → 东财 → 财新，当日 09:00–16:00 关键词过滤，≤20 条，失败不阻塞）；
  - `fetch_minute_timeline`（Sina 5 分钟 K，8 个关键时点、指数/ETF 涨跌幅、尾盘 30 分钟占比；<6 点降级）；
  - 质量新增 boards/news/timeline；bundle/cache/归档增加 news、timeline。
- `narrative.py`：TOP10/深吃瓜使用净流入与领涨股、代表个股；`build_funds`（行业口径前 5 流入/流出）；`build_verify_next`/`build_verify`（预判/实际/判定，✗ 带归因）；L1-L5 `lv_estimated` 估算标识。
- `narrative_llm.py`：desc 55→70、ding 80→100；新闻标题独立 `{{NEWS}}` 注入，不进入数字白名单。
- `pipeline.py`：上一交易日 narrative 对答案；`meta/quality.llm` 持久化；归档 `news.json / timeline.json / funds.json / verify.json`。
- 模板 `leek_report.html.j2`、`head_prefix.html`：verify 降级说明、代表股/估算行、时间轴备注、消息面区块、估算徽标（无 CDN、含 390px）。
- 测试：`test_leek_sources.py`、`test_leek_content.py`（26 个新用例）。

### 验证
- `pytest -q`：**124 passed**；黄金 2026-10-29 仍为 42/30/52/66/14；固定 mock 全量渲染 2,857 字（预算 4,500），PNG 成功；旧 12-09 缓存干跑 2,348 字且三块按“无法对答案/不可得”诚实降级。
- 一次只读联网探测确认 THS 90 行、财联社 20 条、Sina 5 分钟字段可用。
- 未触发 live 报告生成；服务 PID 26220 仍加载旧代码，B/C 完成后统一重启。

### 供 C 批次字段
- `meta.boards={source,count,fetched_at}`、`meta.llm={used,applied,error}`、`meta.sources.boards/news/timeline`；
- `quality.boards/news/timeline/llm`；
- 归档 `_data/news.json / timeline.json / funds.json / verify.json`。

## B · 国家队持仓后端与定时（完成）

对照 PM 条目 5（后端）与第五章。执行代理 `exec-national-team`（a299afa55ca6a172b）。

### 搬迁与运行时
- 桌面 `国家队持仓查询\` → `ValuationOS\skills\national-team-etf\`（21 个文件，SHA-256 逐一校验一致后删除源目录；桌面 zip 保持不动）。
- 运行时数据 `backend\data\national_team\`：11 个种子文件 + template.html；刷新只写运行时目录，skill 种子不回写。
- 新增 `skills\national-team-etf\README.md`：来源/迁移日期/运行时目录/21:30 调度/六条红线。

### 脚本修复
- `refresh.py`：`NT_DATA_DIR` 支持；交易日改用本地日历缓存，范围 60 天（实测补 23 天，不再近 8 天）。
- `fetch_px_hist.py`：Sina 日线兜底；实测 EM 0/16 时 Sina 16/16，价格更新至 12-09。
- `fetch_szse_share.py`：首页 3 次重试、页数/目标代码校验、`szse_meta.json`（pages_ok/failed_pages/watch_hit/szse_missing）。
- `build_payload.py`：`asof_share/asof_price/share_stale/price_stale/stale/szse_stale/szse_missing/bridge/net16/net16_missing`；`hist.verified=false`；`est.model_ok`（RMSE≤100、样本≥60、覆盖≥10/11）；缺基准/价格时 null + 清单，不写 0。
- `template.html`：`?static=1` 关闭实时 fetch；模型门槛；缺失基准显示“待披露…不写 0”；状态条显示份额日/价格日；修复原 `prog` 未定义。

### 后端
- 新增 `backend/app/services/national_team/{runner,payload,archiver,scheduler}.py`、`routers/national_team.py`。
- DB `national_team_runs`；runner 子进程 600s、日志落盘、单 run 锁、失败回滚上一份 payload/HTML。
- 调度：工作日 21:30 + 22:30 一次重试、启动补跑、`max_instances=1/coalesce/misfire 1800`；config 默认 `national_team_enabled=true`、两个 cron、RMSE 门槛。
- API：`/api/national-team/status|run|runs|runs/{id}|latest|latest/html|latest/payload`；模块 id `national_team`。

### 验证
- `pytest -q`：**148 passed**（含 A1/A2 124 个）；skill 脚本 compile 通过；模板 JS `node --check` 通过；桌面引用扫描无命中。
- 后端重启：监听 PID **11368**；`/api/health` ok；`next_run=2026-12-09T21:30:00+08:00`、retry 22:30；韭菜 next_run 12-10 15:10 未受影响。
- 真实运行：`59058a94…`，155s，exit 0；份额日 12-08（SSE 12-09 未披露）、价格日 12-09；`share_stale/price_stale/szse_stale=true`；`net_wide=14.4`、`net_growth=15.0`、`net_sse=29.4`（12-08 份额口径）、`full_net=null`（5 只深市基准缺失）、`total_mv=11784.1` 亿、`model_rmse=89.7/model_ok=true`、`hist_verified=false`。
- 归档：`06_估值系统\国家队持仓\2026-12-08\`（HTML 92KB + payload + log，文件名含日期+run_id）；`/latest/html` 200；截图确认“份额日 12/08 · 价格日 12/09（不一致，金额按份额日口径）”“深市待披露，不写 0”。
- 运行后补的健壮性（stage 流式/深交所首页重试/szse_stale）从下次运行生效。

### 遗留
- 深市 5 只暂为 11-06 官方份额（stale 标注，不参与逐日序列）；21:30/22:30 会再试。
- 沪深300 东财失败沿用旧值（不参与金额口径）。
- RMSE 89.7 距门槛 100 较近；阈值可配。
- 后端为包装进程 9740 + 监听 11368，重启以监听 PID 为准。

## C · 前端日历/状态卡/国家队栏目（完成）

对照 PM 条目 1 UI、2 UI、5 UI（5.6）、8 UI。执行代理 `exec-frontend`（ad76e6000c2a67e1f）。

### 新增
- `frontend/src/components/MonthCalendar.tsx`：周一起始 6 行月历、年/月导航、未来/非交易日/日历缺失状态、报告状态圆点、快捷（最近交易日/上一交易日/最近报告）、完整键盘与 ARIA、44px、react-query 缓存。
- `frontend/src/components/LeekStatusCard.tsx`：compact/full；自动 15:10、下次、调度器在线（`scheduler_running`）、上次自动/手动、最近报告、运行阶段、重试、补跑、数据源 chips；`last_auto_run=null` 显示“无记录（台账自 12-09 启用）”；含“设置后续提供”说明。
- `frontend/src/pages/NationalTeam.tsx`：状态/调度卡、运行按钮（202/409、5s 轮询 stage）、KPI（总规模/沪市净申购/全口径待披露/累计/RMSE）、份额日-价格日不一致提示、深市 stale/missing、11+5=16 桥接、免责声明、静态 iframe（2600/3600px）、历史表（`{items}`）。

### 修改
- `Leek.tsx`：日历替换文本日期与硬编码 10-29；查看报告/重新生成/回补联动；顶部状态卡；历史“来源”列（`/api/leek/runs` 裸数组，按日期匹配，空则“台账启用前/未知”）；质量/归档标记；趋势图降级/回补空心灰点+虚线、汇总“近 8 期中 6 期降级/回补”。
- `LeekDay.tsx`：质量/来源徽标、quality 未记录灰色、PNG 404 占位、390px 不溢出。
- `DataQualityPanel.tsx`：`present=false` 灰色“数据质量未记录”，兼容新 quality 字段。
- `Home.tsx`：韭菜卡始终显示调度摘要，15:10。
- `Settings.tsx`：共享 full 状态卡、`scheduler_running` 语义、默认 cron 15:10（设置表单保留，未新增设置 UI）。
- `Sidebar.tsx`（模块 fallback“国家队持仓”）、`App.tsx`（`/national-team`）、`LeekCatchUpButton.tsx`（失效 runs/calendar 缓存）。

### 构建与验证
- `npm.cmd run build` 成功：`index-UJxnpX2l.js`（552.50 kB / gzip 181.68 kB）、`index-ByWBWdOo.css`（38.96 kB / gzip 8.09 kB）；后端静态服务已下发新资产。
- 截图（`%TEMP%\vos-c\`）：leek/home/settings/leek-day/national-team × 1440/390、national-team-dark-390、research/reports/dividend 回归。
- 390px scrollWidth 实测 375（innerWidth 390）；1440 为 1425。
- 自查：日历默认 2026-12、12-09 选中、12-10/12-12 禁用、10-29 查看报告、键盘导航；状态卡不把 null 写成成功；12-04 归档、quality 未记录、趋势降级样式；国家队 KPI 11,784.1 / +29.4 / 待披露 / 累计 6,915.9 / RMSE 89.7、份额日 12-08-价格日 12-09、iframe `static=1`；回归页面正常。
- 未点击真实运行按钮；未触发第二次国家队运行；未改后端/脚本/用户数据；未提交。

## 验收修复批次（完成，待独立复验）

测试经理首轮验收 FAIL（S1 调度星期语义 + P1/P2 + XSS 风险）。执行代理 `exec-fix-verify`（a237ef6da003ec856）修复：

### S1 APScheduler 星期语义（阻塞）
- 新增 `backend/app/services/cron_utils.py`：把 Unix 5 段 cron 的 day_of_week 转成 APScheduler 语义（0/7=周日→6，1=周一→0…6=周六→5），支持 *、单值、列表、范围、星期名；非法写法报错/明确回退 mon-fri。
- `leek/scheduler.py`、`national_team/scheduler.py` 全部改用 `cron_trigger()`；配置/API 仍展示 `...1-5`。
- 探针（Asia/Shanghai）：周一 2026-12-14 → 韭菜 15:10、国家队 21:30/22:30；周五 23:59 与周六 10:00 → 下一次均为周一；`0-4` 为周日至周四。
- 新增 `tests/test_cron_semantics.py`；更新调度/国家队测试覆盖周一/周五/周六。

### XSS
- `narrative.py` 报告数据边界 `_esc()`：news title/source/time、板块名、领涨股/涨停股名、验证点 q/a、ETF 行名、标题短语等；未全局 autoescape，规则稿受控 HTML 保留；LLM prompt 仍用原始新闻。
- 新增 `tests/test_leek_xss.py`：`<img onerror>`/`</script>` 被转义；正常中文不乱码；受控 `<b>/<em>` 保留。

### P1 Settings 只读
- `Settings.tsx` 移除调度启用/补跑复选框与 Cron 输入；调度区只读并注明“后续版本提供；当前修改需编辑 config.json 并重启”；“保存其他设置”不含调度字段；LLM 等其他设置仍可编辑。

### P2 国家队免责
- skills 与 runtime 模板 `.disc` 增加字面：“免责声明：本页数据为基于公开份额的推算，非官方披露，不构成投资建议。”
- 用现有 payload + 新模板重新注入 `site/index.html` 与追踪 HTML；归档 HTML 先备份 `.bak-20261209-202202` 再替换；payload/log 未改。

### 低风险
- 日历格最小 44×44（CDP 实测 44.14×44，无横向溢出）。
- `routers/leek.py` 过期 15:00 注释改 15:10。

### 验证
- `pytest -q`：**182 passed**（153 + 29）。
- `npm.cmd run build` 成功：`index-Bko0FAGZ.js` / `index-DLxSRjuq.css`。
- 后端重启：启动器 PID 22540，监听 PID **27532**；health ok；韭菜 next_run 12-10 15:10；国家队 next_run 12-09 21:30/retry 22:30；两调度器启动。
- 未触发 live 运行；重启早于今晚 21:30。
