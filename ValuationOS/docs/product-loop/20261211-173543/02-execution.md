# 02 · 执行记录：门户数据/排期、韭菜止血、国家队口径、情报直连（2026-12-11）

执行层：general-purpose 子代理（exec-schedule、exec-leek、exec-national、exec-intel、exec-fe-home、exec-fe-intel）+ 主代理集成。用户确认：四组全做；排期“早版+终版”；TrendRadar 走 newsnow 快照；情报 AIhot 08:20 + 15:05 合并；不提交 git。

## 一、后端与配置

### 1. 配置迁移与排期（exec-schedule）
- `config.py`：`config_version` 1→2→3；只迁移仍等于旧默认且无环境覆盖的字段；用户自定义/环境覆盖保留；写前备份、原子写；真实 `backend/data/config.json` 已迁移（备份 `config.json.bak-20261211-180001`、`.bak-20261211-182226`）。最终 v3。
- 韭菜单：15:05 早版主跑；15:35/16:35/17:35 三档重试（窗口 18:30，质量达标停）；运行锁（手动并发 409，调度重复 skip）；重试持久化/重启恢复。
- 国家队：保留 21:30/22:30；新增 16:00/18:30/20:00 轻量就绪探测（读取本地官方运行状态，不写终版、不联网全量）；`GET /api/national-team/readiness`、status.readiness。
- 红利：保留 19:30/20:30；新增 22:45 终版（trigger=final），已有成功则去重。
- 量能：缺失时 17:30 补试一次；不新增 15:00 任务。
- 市场温度收盘：15:35 收盘点位快照（腾讯/新浪，校验日期/时间）、18:40 官方估值尝试、19:30/20:30 红利钩子兜底、17:30 后启动补跑、单运行锁+同日闸门；API 增 `close_as_of/close_source/valuation_as_of/bond_yield_as_of/pending_today/pending_reason`；stale 按交易日/20:30，**不改五因子公式/权重**。
- 测试：`test_config_migration.py`、`test_market_close.py`、`test_national_readiness.py`、`test_volume_close_retry.py`、`test_leek_run_lock.py` 等；更新旧 15:10/单次重试断言。执行时自测全绿（并行期间计数波动，最终以集成全量 640 为准）。
- 文档：system_map（market/leek/volume/national/dividend 刷新/端点）、README 五因子/分阶段刷新/排期表/迁移。

### 2. 韭菜止血（exec-leek，L1/L2/L3）
- 指数主链：腾讯日 K → 腾讯行情快照（校验日期/时间≥15:00，标 snapshot）→ 新浪日线仅收盘校验；东财指数移出主链；双源 close≤0.1%/amount≤0.5%。
- 熔断隔离：push2his 指数、push2ex 池/板块、快讯三域独立；池跨 run 冷却；乐咕涨停/真实涨停/跌停/真实跌停入 raw；池失败用乐咕兜底；0 仅双源一致确认；两源差异>10% degraded。
- 清理占位：`99-3i` 改为热度位次/删除；无≥15样本时 L1-L5 只显示“样本不足”，不输出伪百分比/断症；缺失统一“—（缺）”；来源行按真实 source 动态；修复“指数未更新 vs 涨跌幅”矛盾；评分公式/权重未改。
- 测试：新增 `test_leek_forensics.py` 15 例（12-11 重建 fixture）；10-29 金标准仍 42/30/52/66/14；全量绿。只读探测（17:57–18:12）：腾讯 4/4 快照、乐咕涨停 61/真实 57/跌停 12、东财池 57/最高 5 板；18:32 自动 catch_up 实际成功。
- 文档需求：README/system_map 的 leek 源/快照/熔断/占位口径（主代理与 exec-schedule/后续统一更新；exec-leek 未改共享文件）。

### 3. 国家队口径（exec-national，N3/N4/N5）
- N3：深交所份额仅在 `pages_ok=true` 且 5 只全命中写当日 key；否则回退最近完整日（当前 11-06）并 `szse_stale=true`；`/latest` 与 payload 响应只读校正，磁盘旧声明不改；`szse_meta`/latest_attempt 暴露 12-10 仅 2/79 页/0/5 命中。
- N4：`/latest` 新增 `holdings_estimate={conservative:7498,neutral:8536,aggressive:10870,range:[7498,10870],estimated:true,official:false,as_of:12-10,share_asof:{sse:12-10,szse:11-06},szse_stale:true,anchor,assumptions,components,note}`；不改方法/系数。
- N5：`metrics_meta` 标出 cum_net(6,985.4, sse_11, start 2026-07-01, estimated)、net_sse(36.3)、total_mv(11,896, all_16, is_holdings=false)、roll_add；不再把总规模当持仓。测试 37 national、全量绿。
- 文档需求（未编辑）：national 数据源/字段/README/system_map。

### 4. 情报直连与每日总结（exec-intel）
- AIhot 全直连官方 API（latest/dailies/{date}，08:00，gzip，无 key）；历史本地 121 天保留、不重写、旧稿保护；新同步只写缺失日；归属 AI Hot 官方。
- TrendRadar 运行时改 newsnow 公开实例 11 平台快照（browser UA；`upstream_status=newsnow_snapshot`；缺平台 partial；全失败不造假；历史官方日报/rawdb 只读保留；12-11 254 条）；移除运行链路 codeload/gh-proxy/VerticalFall zip/rawdb；历史 162 天可用；10-15、12-03 仍无、不补。
- 排期：08:20 主/09:00 重试（AIhot），15:05 合并/15:35 重试，总结 15:40/16:10，晚间默认关；config v3 迁移（旧 22:30/23:30→08:20/09:00，自定义/env 保留）；settings API 新字段/next/热应用；news_scheduler 双时段+总结 job；无并发/去重/窗口重试。
- 每日总结：`skills/daily-intel-brief/SKILL.md` + prompt + `news_brief.py` + additive `news_summaries` 表 + `data/news/summary/YYYY-MM-DD.md`；读当日 AIhot 全量+TrendRadar 各平台前5去重；五栏+数据口径；快模型/180s/无工具；禁用买卖/目标价；失败确定性降级且不覆盖旧稿；不计 health/coverage。API summary latest/status/{date}/run（202/409）。
- 测试：全量 640 passed；覆盖直连、无仓库请求、newsnow 11/partial/失败、旧稿保护、AIhot 日期/缺日、v3 迁移、双时段 cron、总结结构/降级/禁用词/失败不覆盖；历史不改写。

## 二、集成与真实数据（已授权操作）

- 18:31 全量后端 **640 passed**；18:32 一次重启加载全部后端/配置（配置 v3、API/调度生效）。
- 市场：启动后 15:35 收盘快照自动写入 **close 3989.75 @12-11（腾讯）**；18:40 官方估值自动尝试成功 → **temp 35.8、PE 13.02、中国10Y 1.5173%、valuation_as_of 12-11、pending=false**；量能 12-11 17,142 亿。用户主诉的“今天 3989/界面 4000”已修正，10Y 日期可见。
- 韭菜：重启触发 18:32:02→18:32:54 catch_up（非手动），新链路 **succeeded**：67/60/60/**87**/15、critical_ok、missing=[]；87 因炸板池可得（PM 的 68 为炸板不可得降级路径）；`99-3i`/伪 L1-L5 已移除；指数 4/4、成交额、涨停 57/炸板 15/跌停 12（乐咕）、板块 90、ETF 16/16、快讯 17。今天页面数据已修复。
- 情报：18:33 一次受控手动 sync（已批准）→ AIhot 12-11 12 条 + TrendRadar newsnow 12-11 254 条/11 平台；18:33 summary 12-11 生成 **status ok / mode llm**（五段+数据口径，无固定外链/买卖词）；`last_success_at=18:33:12`。
- 未触发：国家队/红利全量手动 run、10-15/12-03 补洞、研究任务、其他刷新；19:30 红利等按调度运行（如已运行，由验证归因）。

## 三、前端

### FE1（Home/NationalTeam/Settings/Volume 文案）
- Home：数据日 12-11；点位 3,989.75（12-11 收盘·腾讯）与温度（18:40 后 35.8·12-11；此前 pending 态已 CDP 验证）、PE 13.02、10Y 1.5173%（12-11）；主区不再把 12-09 静态参考与本地温度并列；外部参考降入折叠并标“不更新”。
- Home 国家队卡：改为“国家队 ETF 监测”；主数字累计净申购 +6,985.4 亿（推算，红↑）；16 只 ETF 总规模 11,896 亿为副信息（全体持有人、非持仓、深市 11-06）；量能 17,142 亿 @12-11；每日仪表盘统一“数据截至+状态”（韭菜 12-11 成功 67/60/60/87/15；红利/国家队 12-10）。
- NationalTeam：四卡（持仓估算区间 7,498–10,870 推算/非官方、累计净申购 6,985.4、最新份额日净申购 +36.3 红↑、总规模 11,896 非持仓）；方向正红↑/负绿↓；深市 asof 11-06/stale + 2/79 页说明；metrics_meta 口径。
- Settings：展示新排期（leek 15:05+15:35/16:35/17:35/18:30；national 21:30/22:30+16:00/18:30/20:00 探测；dividend 19:30/20:30/22:45；news 08:20/09:00、15:05/15:35、summary 15:40/16:10、evening 关闭）；新增时点只读展示，未改保存逻辑。
- 构建：`index-DGC73S6X.js` 925.16 kB（gzip 279.33）/ `index-DxCQoWKI.css` 96.90 kB（17.27）。

### FE2（Intel）
- 首屏：状态条（数据日 12-11、本地存储、AI Hot 08:20 官方直连、TrendRadar newsnow 15:05 快照、总结 15:40、上次/下次）→ 今日总结（12-11，LLM 五段+数据口径）→ 两源卡（AIhot 12/12、TR 254/11 平台、newsnow 快照无官方 AI/RSS、缺口 10-15/12-03）→ 最新 8 条（合并/按源）→ 日期步进/近14天 → 折叠“历史与数据覆盖/搜索/每日精选归档”。
- 安全 Markdown（html:false+DOMPurify），无 script/onerror/innerHTML；总结不计健康/覆盖；rawdb 历史日/快照徽标；旧 VerticalFall/22:30 文案 0 命中；全量 162 天可达。
- 构建（最终）：`index-B0QUN9jz.js` 940,809 B（gzip 280,521）/ `index-DCQiEEUq.css` 97,233 B（gzip 17,011）；线上已服务；无新依赖。
- 截图：`shots/after-fe-home/`、`shots/after-fe-intel/`。

## 四、已知限制/偏差

1. 国家队 16:00 官方份额不可得：只做 readiness 探测/“待披露”，不跑全量；真实性优先。
2. 红利 16:00 无官方估值；保留 19:30/20:30 + 22:45；不强制 16:00。
3. 韭菜 15:05 是早版；今天由自动 catch_up 修复为 succeeded（67/60/60/87/15）；L4（重跑治理/快讯并集/LLM 登录根治）与 L5（质量门槛/源尝试日志细化）未做；跌停两源差异可能触发 degraded 标签（若出现），不造假。
4. TrendRadar 官方无公开日报 API；当前 newsnow 快照无 AI 分析/RSS、无 SLA；10-15/12-03 无历史不可补；历史保留，不得用新 API 重写。
5. 每日总结今天为一次受控手动生成；定时 15:40/16:10 从明天开始；UI 总结卡只展示最新一份，历史总结浏览未做。
6. Settings 新时点为只读展示，保存/热应用路径未在 UI 实测（后端有 API/测试）；未修改用户自定义 schedule。
7. 阅读器当前测试样本：旧任务的历史 rawdb/官方/快照徽标逐日显示；覆盖 162 天。
8. 数据变化归因：18:32 restart/catch_up（leek）、18:32 market close snapshot、18:40 官方估值、18:33 情报手动 sync+summary；19:30 红利自动任务若运行属调度，不是测试；未触发其他刷新/研究。
9. 未提交 git；工作区仍有大量既有未提交改动；config 备份保留。

## 五、回退

- 配置：恢复 `config.json.bak-*` + 回退 config/scheduler 代码；备份保留。
- 韭菜/国家队/情报：回退对应源/展示代码；历史数据未重写，可保留。
- 市场：关闭 market scheduler/API 字段回退；无 DB 迁移。
- 前端：回退构建/组件；无数据副作用。

## 六、验收后修复与复验（20:36，最终 PASS）

- 独立验收发现 **19:30 红利定时未触发**（真实阻断）。已修复：
  - `dividend_scheduler.py` 新增独立 `dividend-watchdog` 线程：主跑/重试/终版时点 +5 分钟仍无对应 run 时兜底执行；`watchdog_actions()` 纯函数 + 6 项测试；status 增 `watchdog_alive`；随 scheduler 启停。
  - `news_brief.py` 数据口径正文去掉归属 URL；重生成 12-11 总结，body 无 http。
  - 19:43 重启加载；启动 catch_up 19:43:47–19:44:42 **degraded**（指数 12-11，ETF 份额 0/4、stale）；20:30 重试由 APScheduler 实际执行（日志/台账/状态三证，degraded 20:30:00–20:30:50，retry_next 推进 12-14）；看门狗 20:35 正确未重复。
  - 20:00 国家队就绪探测实际执行（pending，latest_share 12-10），未触发全量。
  - 全量 pytest **646 passed**；前端最终构建不变 `index-B0QUN9jz.js` / `index-DCQiEEUq.css`；服务健康；未提交 git。
- 最终验收 **VERDICT: PASS**（初始 FAIL 项已修复并复验）。遗留运营项：今日 ETF 份额未齐导致红利 19:43/20:30 degraded，22:45 final 待运行；19:30 漏触发原因未定位到具体线程异常，看门狗已兜底。
