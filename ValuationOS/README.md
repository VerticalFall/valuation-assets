# 估值工坊 ValuationOS

个人本地研究工作台：**巴菲特框架个股研究** + **情报台（每日总结 + 重大事件时间线）** + **银行估值** + 每日韭菜指数 + 红利专区 + 国家队持仓 + 两市量能 + 海外与商品。

- 形态：本地网页应用（FastAPI + React/Vite + SQLite，监听 127.0.0.1:8770）
- 代码：`valuation-assets/ValuationOS`（本目录）
- 资产根：`ValuationOS\vault\`（`research/` 研究产物、`library/` 研究资产、`archive/` 归档；2026-12-25 迁移自旧顶层目录；旧目录仅本地冻结保留，已从 GitHub 仓库移除）
- 产物：写入 `vault\research\`（个股研究 / 韭菜指数 / 国家队持仓 / 银行估值），随库备份
- 研究资产源：`vault\library\`（巴菲特 skills、韭菜指数规范、红利专区、银行估值 skills、参考方法论等）

## 当前状态

| 里程碑 | 内容 | 状态 |
|---|---|---|
| M1 | 骨架：FastAPI/React/SQLite/模块注册/设计系统 | ✅ |
| M2 | 韭菜确定性管线：scoring-v4 纯函数（10-29 黄金回放 42/30/52/66/14）、Jinja2 模板、Chrome 长图、历史台账 | ✅ |
| M3 | 韭菜全自动：多源采集+节流+缓存、LLM 叙事层（数字白名单/HTML 白名单/字数硬校验，失败回退规则稿）、APScheduler 交易日 15:05 早版 + 多档重试、启动补跑 | ✅ |
| M4 | 巴菲特研究：grilling 确认单 + 公司搜索、任务编排（agent stream-json + SSE 时间轴 + 取消）、研报库索引（31 份历史）、四页签阅读器（MD/仪表盘/Excel/PDF） | ✅ |
| M5 | 红利专区：框架文档在线阅读、评分表/中证红利工作簿取表、设置页可编辑 | ✅（一期） |
| M6 | 情报台：本地化+直连（AI Hot / TrendRadar）；每日总结 v2→v3（动态条数、为什么重要）；双源同日硬规则；数据回补（AI Hot 自 04-22、TrendRadar 自 07-03）；172+ 天历史总结；重大事件时间线（17 主体、1,100+ 事件）及每日自动增量看门狗 | ✅（2026-12-23~26） |
| M7 | 侧栏 IA 四块（门户/投研/知识库/设置）+ 桌面窗口验证版（`Windows-Desktop.cmd`，不打包） | ✅（2026-12-23） |
| M8 | Vault 整合与路径规范（`ValuationOS\vault\`、旧目录冻结、DB 路径/研报 id 级联迁移）；洛格价值录精华吸收（巴菲特参考 2.3.0 + `valuation_core.py` 共享估值内核/CLI/70 测试） | ✅（2026-12-25） |
| M9 | 银行估值：A 股 42 + 港股 19 看板与三锚估值卡、关注/提示徽标、16:15 自动刷新（默认开可关）、11 表 Excel 深度报告入口（真实试跑 10m15s、checker PASS） | ✅（2026-12-25） |
| M10 | 独立投研复核（`references/12-independent-review.md` + 复核量化/证据/闸门 + `scripts/review_report.py`）与数据质量面板 | ✅（2026-12-26） |

后续可做：组合/持仓层面视图、研究跟踪自动再验证（新财报触发复核）、提醒推送、服务器 24/7 常驻、正式 Tauri 安装包、美股银行数据源。

## 运行

```powershell
# 开发（后端 8770 + 前端 5173，自动开浏览器）
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1

# 生产（构建前端后由后端 8770 托管）
powershell -ExecutionPolicy Bypass -File scripts/build.ps1
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

依赖：Python 3.13+（本机 venv 3.13.14；见 `backend/requirements.txt`）、Node 24、Google Chrome（长图/仪表盘截图）、AI 供应商（设置页配置 Anthropic 兼容 API，如 DeepSeek；或本机 Claude Code CLI）。

### 桌面窗口验证版（不打包，2026-12-23）

- 双击 `Windows-Desktop.cmd`：后台隐藏启动或复用后端（127.0.0.1:8770），用 Chrome/Edge `--app` 打开独立窗口（无地址栏；独立 profile `%LOCALAPPDATA%\ValuationOS\desktop-profile`），已有 `--app` 窗口时不重复打开。
- **关闭窗口不会停止后端/调度**；要停止后端请用 `Windows-Desktop-Stop.cmd`（调用 `stop_app.ps1`）。
- 这是**窗口验证版，不是正式安装包**；电脑关机、休眠或软件未运行时不会执行定时任务（需要 24/7 请后续做服务器常驻）。正式 Tauri 2 + sidecar 安装包待窗口验证认可后另立项。
- `scripts/desktop.ps1 -DryRun`（或 `-NoWindow`）只校验后端/浏览器/配置路径，不弹窗；`-Stop` 直接停止后端。

## 新增能力（2026-12）

- **定时**：交易日 15:05 早版自动运行（cron `5 15 * * 1-5`，Asia/Shanghai），15:35/16:35/17:35 三档自动重试（18:30 截止，质量达标即停，应用级单运行锁）。旧配置在启动时按 `config_version` 迁移（写前备份 `config.json.bak-时间戳`，用户自定义 cron 保留）。
- **历史回补**：韭菜指数页模式选「历史回补」，或运行
  `backend\.venv\Scripts\python.exe scripts\backfill_leek.py --dates 2026-05-14,2026-10-08`。
  历史涨跌家数、涨停/炸板池、板块快照不可回补，报告与温度计会显式降级并标注。
- **模糊补全**：新建个股估值支持 A 股/港股/美股的公司名、代码、拼音首字母联想（如 `gzmt` → 贵州茅台）。
- **断点接续**：额度/限流中断的研究任务会标记为「额度中断」，在任务页点「继续研究」沿用原会话补完剩余交付物。
- **研究模式与交付预设**：新建研究可选「快速」（默认，45 回合 / 12 分钟硬上限，核心交付物优先、默认不含 PDF）或「完整」（默认全部交付物与严格自检），并提供三档交付预设：仅文字报告 / 核心交付 / 全套四件套。耗时口径只引用库内最近实测：quick 2.8–4.1 分钟（2 次）、full 25.2–29.0 分钟（2 次），实际取决于数据源与交付物；仅文字预设尚无真实样本（待实测）。切换模式会保留当前交付物勾选。
- **初稿早见（R1）**：完整模式 prompt 要求先写文字报告再做 Excel/仪表盘/PDF；任务运行期间后端检测到交付目录出现 MD 时，记录 `report_ready` 阶段事件、触发一次研报库扫描，并在任务详情 API/页面提供 `report_ready_at` 与初稿文件（任务页显示「文字报告已交付（初稿）」与打开链接）。后续数字修订须同步更新 MD 并注明修订时间/版本；最终完成仍做一次完整（幂等）扫描。

## 外观设置与视觉体系（2026-12）

设置页「外观」节（`/settings#settings-appearance`）即时生效、仅存本机 localStorage：

- **风格预设**：云母白 `mica`（默认，轻透中性、系统无衬线标题、微光背景、16px 连续圆角）／经典纸感 `paper`（噪声纸纹、深色账脊、宋体标题）。
- **强调色 6 预设**：账本蓝（默认）· 松绿 · 朱砂 · 石墨 · 深海青 · 靛紫；只覆盖 accent token，不动涨跌/状态语义色。
- **密度**：舒适（默认）/ 标准 / 紧凑；**动效**：标准（默认）/ 灵动 / 减少。系统「减少动效」始终优先。
- **触发**：`vos-theme-mode`、`vos-style`、`vos-accent`、`vos-density`、`vos-motion`；旧 `vos-motion=system` 自动迁移为 `standard`。
- **首帧预绘制**：`frontend/index.html` 在 head 中同步写入 `data-theme/style/accent/density/motion`，硬刷新不闪；`?theme=light|dark` 仍可临时强制，不写入偏好；跨标签 `storage` 同步；「恢复默认」= 云母白 + 跟随系统 + 账本蓝 + 舒适 + 标准。
- **视觉 tokens / 对比度 / 动效与可访问性规范**：见 `frontend/DESIGN.md`；A1 为基础层（tokens/风格包/外观设置/共享 Icon·Badge·Segmented）；A2 已统一 Panel/PageHeader/Sidebar 云母 chrome、按钮/输入/chips/表格、空态/骨架、共享导航指示与 280ms 路由过渡（图标、密度与 reduce-motion 全面接入）；A3 负责 10 张 SVG 图表内部。未新增任何前端依赖。

## 市场温度与每日排期（2026-12-11）

- **市场温度（沪深300 本地五因子，公式/权重不变）**：
  `temp = 0.30×pos + 0.20×ma + 0.15×mom + 0.25×val + 0.10×heat`
  - pos：收盘在近 750 日区间位置；ma：相对 MA250 偏离；mom：60 日涨跌幅；
    val：近 10 年 PE(TTM) 分位；heat：成交额/20 日均额在近 750 日的分位（5 日平滑）。
  - 数据源：中证 `index_hist_csindex(000300)` 官方日线/滚动PE/成交额 + akshare
    东财中国 10Y 国债（10Y 只用于股债利差，不进温度）；区间与文案仅为位置标注/研究参考。
- **分阶段收盘刷新（不使用 T-1 PE/10Y 重算当日温度）**：
  - **15:35 收盘点位快照**：腾讯/新浪沪深300日线，校验数据日=当日且本地时钟≥15:00；
    只写 `backend/data/market/close.json`（`close/close_as_of/close_source`）。
  - **18:40 官方估值尝试**：中证官方日线/PE + 10Y；只有官方估值日与收盘快照日同日
    才重算五因子；否则保留旧温度并标 `pending_today`（“待官方估值”）。
  - **19:30 / 20:30 红利钩子兜底**（既有）；次日启动在 17:30 后补跑缺失阶段；
    单运行锁 + 同日闸门，无新数据不覆盖；失败保留旧快照，绝不写 0。
  - stale：按交易日/20:30 边界（交易日 20:30 后官方估值仍未更新 → stale）与数据日
    超过 5 天双重判断；10Y 国债有独立 `bond_yield_as_of`，T-1 不冒充实时。
- **API 日期拆分**：`GET /api/market/temperature` 新增
  `close_as_of/close_source/valuation_as_of/pending_today/pending_reason/`
  `expected_valuation_as_of/bond_yield_as_of`；`GET /api/market/refresh/status`
  同步返回点位/估值/待披露状态与固定排期（15:35/18:40/19:30/20:30）。
- **排期总表（Asia/Shanghai，工作日；资讯另行维护）**：

| 任务 | 主跑 | 重试/补齐 | 说明 |
|---|---|---|---|
| 宏观（美股） | 06:40 Tue–Sat | 08:30 | 15:05 韭菜 / 19:30 红利钩子保留 |
| 韭菜 | 15:05 早版 | 15:35 / 16:35 / 17:35（窗口至 18:30） | 质量达标即停，单运行锁，degraded 可补跑 |
| 市场温度 | — | 15:35 点位快照；18:40 官方尝试；19:30/20:30 红利钩子兜底；17:30 后启动补跑 | 点位与温度日期分离；同日闸门 |
| 量能/融资 | 无独立任务 | 15:05 韭菜钩子；缺失时 17:30 补试一次 | 不新增 15:00 任务 |
| 国家队 | 21:30 | 22:30；16:00/18:30/20:00 就绪探测 | 16:00 无官方当日份额，探测不写终版 |
| 红利 | 19:30 | 20:30 + 22:45 终版 | 终版紧跟 22:30 国家队份额；已成功去重跳过 |
| 情报 | 08:05 晨间（AI Hot） | 08:30 同步重试 / 15:05 合并主跑 / 15:35；晚间可选默认关闭 | TrendRadar 为 newsnow 快照；总结 09:00/09:30 + 09:00–21:00 看门狗（双源同日硬规则）；时间线看门狗 09:00–21:00 每 10 分钟 |
| 银行估值 | 16:15（工作日） | 无自动重试；失败/缺失行标 stale，可手动刷新 | 行情+财务+历史 PB；`bank_refresh_enabled` 默认开可关；启动补跑；今日已成功则跳过 |

## 情报台（资讯）

- **本地化 + 全直连**：页面只读本地，不触网；同步改为直连官方/公开接口，无 webhook、不下载仓库 zip。
  数据存 `backend/data/valuationos.db` 的 `news_digests / news_items / news_sync_runs / news_summaries`
  与本地快照 `backend/data/news/adapter/{aihot,trendradar}/`、总结
  `backend/data/news/summary/YYYY-MM-DD.md`；状态在 `backend/data/news/state.json`。
- **核心源（2 个）**：
  - **AI Hot 官方**：`https://aihot.news/api/v1/dailies/latest` 与 `/dailies/{date}` 直连
    （官方公开、无需 key、gzip、08:00 发布，历史可回溯到 2026-04-22）；按日 API 用于近期缺日补齐，
    不重写已有旧稿。
  - **TrendRadar**：无官方公开日报 API；直连 [TrendRadar 官网](https://trendradar.sandev.cc)
    所依赖的 newsnow 当前热榜（`https://newsnow.busiyi.world/api/s?id=…&latest`，官方 config 的
    11 个平台），`upstream_status=newsnow_snapshot`，日期为抓取日；是热榜快照，不是官方日报，
    无 AI 分析/RSS。缺平台按 partial；全平台失败不写假数据并保留上次快照。
  - 历史 digest/vault（含历史官方日报与 rawdb 补录）只读保留：AI Hot 已由按日 API 回补至 2026-04-22
    （247/247 天，04-22 至 07-02 无 TrendRadar 数据），TrendRadar 最早 2026-07-03（173/175 天，
    12-12/14/16/18/19/22 由 rawdb 补录）；10-15、12-03 上游无历史，如实保留缺口，不补造。
    X-Tweets / FollowBuilders 已于 2026-12-10 删除；每日精选仅保留历史归档。
- **调度（v4）**：每日 08:05 晨间采集（AI Hot 最新）+ 08:30 同步重试（按 AI Hot/TrendRadar
  当日数据就绪判定）；15:05 合并主跑（AI Hot 最新 + TrendRadar newsnow 快照）+ 15:35 重试
  （仅刷新下午资讯，不驱动总结）；晚间二次主跑可选（`news_evening_cron`，
  默认空=关闭，不再默认 22:30/23:30）；启动时若最近一次可用同步超过 24 小时自动补跑
  （cron 默认 `5 8 * * *` / `30 8 * * *` / `5 15 * * *` / `35 15 * * *`，Asia/Shanghai）。
  手动 `POST /api/news/sync`（202/409）；运行锁防并发，重试按窗口台账判定不重复。
  失败保留旧快照并标 degraded/failed，离线可读。
- **每日总结（v3，2026-12-23/24）**：09:00 生成 + 09:30 重试 + 09:00–21:00 每 10 分钟看门狗 + 启动补跑；
  **双源同日硬规则**——仅当 AI Hot 与 TrendRadar 数据日期都等于总结日才自动生成（08:00 后未就绪先补采；
  partial 写「等待输入」、21:00 仍缺记 missed、不写跨日稿；数据齐后 `llm+degraded` 自动升级一次）；
  手动指定历史日期须 `force=1`。prompt v3：**AI 公司动态 3–8 条 / 世界与宏观 3–6 条（合计 ≤12 条）**、
  按重要性降序、全文 ≤2400 汉字、每条「**标题**｜发生了什么（2 句 40–80 字）｜为什么重要（1–2 句 25–60 字）」、
  禁套话/外链/交易词；输入不足时按实际条数放宽；保留 v2 prompt 副本。已回补并批量生成 **172+ 天**
  历史总结（07-03→今；10-15、12-03 上游缺口无总结）；`GET /api/news/summary/history?limit≤500`，
  前端显示「已生成 N 天」。调用模型前先做只读预检（`ai_providers.preflight`），失败归类 `auth_unavailable`、
  密钥不入日志/API/正文。来源与规则见 `skills/daily-intel-brief/SKILL.md`，提示词在
  `backend/resources/prompts/news_daily_brief.md`（v2 副本 `news_daily_brief.v2.md`）。
- **时间线每日自动更新**：每日总结生成（`llm` + `ok/degraded`）后，时间线看门狗
  （`news_timeline_watchdog`，09:00–21:00 每 10 分钟 + 启动补跑）只对当日有候选且未建/失败的主体
  调用 `run_timeline(D, D)` 单日增量（每主体 1 批；无候选主体不调用）；失败窗口下一轮只重试该主体；
  21:00 截止不再自动重试；15:05 下午刷新不自动重建已 ok 主体（候选哈希变化不计待建）。
  状态只读接口 `GET /api/news/timeline/status`（`state`：done / pending / running / waiting_summary /
  failed / disabled / before_window / after_window / no_candidates；时间线页顶部状态条据此展示）。
  手动补跑：`backend\.venv\Scripts\python.exe scripts\news_timeline_build.py --apply --from 2026-12-24 --to 2026-12-24`
  （`--rebuild` 单主体重建：`--apply --rebuild --from D --to D --entities X`）；勿与自动构建同时运行。
- **端点**：`GET /api/news/health`（仅两核心源，精选归档另列）、`GET /api/news/coverage`
  （首末日/在库天数/缺日/覆盖率）、`GET /api/news/days?from=&to=&sources=`（≤366 天，默认两核；
  每日含 `upstream` 状态）、`GET /api/news/today`、`GET /api/news/feed`（条目含 `upstream_status`）、
  `GET /api/news/digest/{source}/{date}`、`GET /api/news/sync/status`（含 trendradar 快照 state）；
  总结：`GET /api/news/summary/latest`、`GET /api/news/summary/{date}`、`GET /api/news/summary/status`、
  `POST /api/news/summary/run`（202/409，可选 `date`/`force`）；
  时间线：`GET /api/news/timeline/entities`、`GET /api/news/timeline/events`、
  `GET /api/news/timeline/status`（自动更新状态，只读，可选 `day=YYYY-MM-DD`）。
  已删源的 feed 返回 400、digest 返回 404。
- **历史回补**（真实数据、幂等；运行台账 trigger=backfill，不计常规重试/最近成功判定；
  仅作为历史修复工具，日常运行链路不再使用 rawdb）：

  ```powershell
  # AI Hot 官方按日 API（2026-11-01 ~ 2026-12-09）
  backend\.venv\Scripts\python.exe scripts\news_backfill.py --source aihot --from 2026-11-01 --to 2026-12-09 --apply
  # TrendRadar 历史 rawdb 补录（仅补本地缺失日；已有 digest 不覆盖）
  backend\.venv\Scripts\python.exe scripts\news_backfill.py --source trendradar --from 2026-08-28 --to 2026-12-10 --apply
  ```

  加 `--dry-run` 只探测不写库。仅个人本地阅读，内容版权归原作者。

## 银行估值（2026-12-25）

- **覆盖**：A 股 42 家（国有大行 6 / 股份行 9 / 城商行 17 / 农商行 10，含张家港行 002839）+ 港股 19 家（内银 H 股 14 + 香港本地及国际 5；恒生银行 00011 已退市剔除）；A+H 拆行不合并；美股 `bank_us_enabled=false`（`US=[]`，开关/门控已就绪，待数据源可用）。
- **数据（`backend/app/services/bank/`）**：`fetch.py`（A 股行情腾讯主源 / 东财备源；港股新浪 + 腾讯 A+H 备源；财务 `stock_financial_analysis_indicator_em` 含 ROE/EPS/BPS 及 不良率/拨备覆盖率/CET1/净息差；港股质量指标不可得 → null + flags；百度近 5 年 PB/PE 历史；`fx_spot_quote` 汇率）；`store.py`（`bank_metrics` / `bank_pb_daily` / `bank_refresh_runs` / `bank_watchlist`；`backend/data/banks/cache/` 7 天 TTL；缺失写 null 不写 0）；`refresh.py`（`quotes → fundamentals → history`，运行锁 409、单只失败保留旧快照标 stale）；`scheduler.py`（**工作日 16:15 自动刷新**，交易日守卫 + 启动补跑 + 幂等 `already_done`；`bank_refresh_enabled` 默认开、设置页可关）；`valuation.py`（三锚：PB–ROE / RI / DDM，PE 交叉、现价反求、0/10/20/30% 观察价、3×3 敏感网格、三情景；默认 Ke 10%、g 3%、ROE 预填报告值标「需可持续化」、支付率缺则 30%；三锚并列不自动加权；`Ke≤g`/价值非正显示「不适用」）；`deep_report.py`（11 表 Excel 深度报告：`POST /api/banks/{market}/{code}/deep-report` 须 `confirm` 严格 `true`；输出 `vault/research/银行估值/{code}-{date}/` 不覆盖；复用 `ProcessJob`/SSE；收尾跑 `check_bank_report.py` → succeeded/partial/failed；`GET .../deep-reports`）。
- **页面（`frontend/src/components/bank/`，路由 `/banks`、`/banks/:market/:code`）**：A 股/港股页签、概览条（中位 PB/股息率/ROE）、类别筛选/搜索/排序、A+H 徽标、缺失「—」；关注星标与「只看关注」；提示徽标（`pb_low_percentile` ≤ `bank_alert_pb_pct` 默认 0.20 且非 stale；`stale`/`missing_data`；样本不足仅 `alert_notes`）；手动刷新与 16:15 调度状态；个股估值卡（事实/假设/三锚/反求/观察价/3×3/三情景/免责声明）；深度报告确认弹窗、任务轮询、产物下载；设置页「银行估值」任务卡（仅 enabled 可改）。
- **端点**：`GET /api/banks/overview`、`GET /api/banks/{market}/{code}`、`POST /api/banks/valuation`、`POST /api/banks/refresh`、`GET /api/banks/refresh/status`、`GET /api/banks/runs`、`GET /api/banks/schedule`、`PUT/DELETE /api/banks/watchlist/{market}/{code}`、`POST /api/banks/{market}/{code}/deep-report`、`GET /api/banks/{market}/{code}/deep-reports`。
- **方法/技能**：`vault\library\估值skills（持续更新）\银行估值skills\bank-research-excel\`（SKILL + references + `check_bank_report.py`）；共享纯 Python 估值内核 `backend/app/services/valuation_core.py` 与离线 CLI `scripts/valuation_calc.py`（`check/demo/calc`，不调用外部模型）；洛格价值录参考抄本在 `vault\library\参考方法论\luoge-value\`。
- **真实试跑**（2026-12-25，DeepSeek 供应商）：招商银行 600036 完整版 11 表 Excel 约 10 分 15 秒，`check_bank_report.py` rc=0 PASS（745 公式 / 3 图表 / 0 错误），产物 `vault\research\银行估值\600036-2026-12-25\`。

## 独立投研复核（2026-12-26）

- 参考规范：`vault\library\估值skills（持续更新）\巴菲特skills-改良版\skills\buffett\references\12-independent-review.md`；`buffett_research.md` 要求写稿人只交 `research.json`（含可选 `review_inputs`），不得自签独立复核。
- 实现：`backend/app/services/independent_review.py`（规则与判定）、`review_evidence.py`（独立披露摘录，`backend/resources/review_evidence/`）、`review_quant.py`（分派/退出价 IRR、单年与持续冲击试算）；`research_audit.py` 把 `independent_review` 结论并入发布闸门；`POST /api/reports/{report_id}/independent-review`（按快照重跑独立复核）；`scripts/review_report.py <报告.md|目录> [--json]` 只读输出复核记录。
- 前端：研报库/任务页/门户的独立复核徽章与筛选（`IndependentReview.tsx` 等）；结果只作研究与复核提示，不生成替代评级。

## 海外与商品（宏观）

- **数据源（公开来源）**：美债 1/5/10/30 年 = 美国财政部 `daily_treasury_yield_curve` CSV（官方，按列名解析）；
  Fed 目标区间 = 美联储 `openmarket.htm` 已发生事件（不含概率/预测）；标普/纳指 = 新浪
  `index_us_daily_sina`；伦敦金 / 布伦特 / COMEX 铜 = 新浪外盘 `futures_foreign_hist_sina`
  （XAU/OIL/HG）；DXY = 新浪外汇 DINIW 日 K；VIX = CBOE `VIX_History.csv`（官方）。
- **口径**：美债单位 %；黄金美元/盎司、布伦特美元/桶、铜美分/磅、DXY/VIX 点。商品与美股使用
  上一完整交易日收盘，北京时间当日的未收盘行在抓取层丢弃；单源失败保留旧值。GET 只读本地 DB，不触网。
- **刷新**：周二至周六 06:40（Asia/Shanghai，美东前一交易日收盘后）自动刷新；08:30 仅在当天
  无成功 run、或最近成功 run 抓取报错/序列落后美市基准 ≥2 个交易日时重试一次。另保留 15:05
  韭菜成功 / 19:30 红利刷新后置钩子、启动补跑（周二至周六 07:00 后当天无成功 run 即补）与手动
  `POST /api/macro/refresh`；单运行锁（进程锁 + DB running 台账）。CN 节假日照常运行；美股休市
  无新数据不算错误。端点：`GET /api/macro/overview?range=1y|3y|5y`、
  `GET /api/macro/refresh/status`（next/最近 trigger/status/last_dates/errors）。
- **stale 语义**：美市基准 `us_anchor = max(sp500 末日, nasdaq 末日)`。周二至周六 08:00 后当天
  无成功刷新 → 页面级“今晨尚未刷新”；刷新后序列落后基准 ≥2 个交易日或抓取报错 → 该序列
  stale；仅落后 1 个交易日 → 黄色“数据日落后 1 日（可能休市）”提示，不静默。金油比任一腿
  stale 或两腿末日不一致 → ratio stale。
- **金油比**：`伦敦金（XAU，美元/盎司）÷ 布伦特（OIL，美元/桶）`，只取同日双值相除，不插值/不补
  0；页面提供全宽连续图（1/3/5Y），卡片保留最新值。商品五张长图（黄金/布伦特/铜/DXY/VIX）与
  金油比共用通用 `MacroSeriesChart`；窗口降采样 ≤520 点且保留首末、事件日与窗口最高/最低。

## 目录

```
backend/app/
  main.py                     FastAPI 装配、lifespan（各调度器启停 + 孤儿任务清理）
  config.py                   Settings（路径、模型、调度、银行/情报开关；落盘 data/config.json）
  db.py                       SQLite：jobs / reports / leek_days / news_* / bank_* / intake_sessions …
  routers/                    system · research · reports · tracking · leek · volume · macro · margin ·
                              national_team · dividend · bank · news · system_map · ai
  services/
    agent_cli.py / agent_runner.py   研究任务执行器：stream-json → 事件流（本机 CLI 或 Anthropic 兼容供应商）
    ai_providers.py           AI 供应商注册表（元数据/密钥分离、预检、模型解析）
    research_jobs.py          研究编排：prompt 模板、并发、产物验收、自动索引
    research_audit.py         结构化核验（价格/前视/单位/情景/安全边际/评级）
    research_delivery.py      交付物验收（MD/XLSX/PDF/仪表盘）
    independent_review.py / review_evidence.py / review_quant.py   独立投研复核（规则、证据、量化）
    intake.py · company_search.py · tracking.py · system_map.py · valuation_core.py · workbook.py
    reports_index.py          研报扫描/元数据解析/产物清单/快照
    dividend*.py              红利专区（文档/工作簿/刷新/调度/存储/指标）
    leek/                     fetch · scoring(v4) · narrative(_llm) · render · pipeline · calendar · scheduler · runlog
    macro/ · market*.py · margin/ · volume/ · national_team/    各市场数据与调度
    bank/                     universe · fetch · store · refresh · scheduler · valuation · deep_report
    news_aihot.py · news_trendradar_api.py · news_sync.py · news_store.py · news_scheduler.py
    news_brief.py             每日情报总结（v3、双源同日硬规则、预检、降级）
    news_timeline.py          重大事件时间线（实体词表/候选/抽取/窗口台账）
backend/resources/
  leek/                       head_prefix.html（模板 CSS 头）+ leek_report.html.j2
  prompts/                    buffett_research(.quick).md · bank_research.md · news_daily_brief.md(.v2) ·
                              news_timeline_event.md · leek_narrative.md · intake_questions.md
  review_evidence/            独立复核披露摘录（只读）
skills/                       daily-intel-brief · national-team-etf · product-loop
frontend/src/                 React 页面与设计系统（bank / news / settings / charts / ui 等组件；见 frontend/DESIGN.md）
docs/product-loop/            每轮产品迭代记录（01 PM 评审 / 02 执行 / 03 独立验收 / 04 产品反馈）
scripts/                      dev/build/start/desktop/stop_app/open_app · migrate_vault · db_size_report ·
                              valuation_calc · review_report · news_backfill/news_summary_backfill/news_timeline_build ·
                              backfill_leek · test_isolated/test_research_ui
```

## 数据与产物

```
ValuationOS\vault\
├─ research\                    研究产物（原 06_估值系统；内部子目录名不变）
│  ├─ 个股研究\{市场}\{代码}-{日期}\    MD + XLSX + PDF + 仪表盘 PNG/SVG/HTML
│  ├─ 韭菜指数\{日期}-全天\            HTML + 长图 PNG + _data\{raw,scores,narrative,meta}.json
│  ├─ 国家队持仓\{份额日}\             ETF 份额与净申购看板归档
│  └─ 银行估值\{code}-{date}\          11 表 Excel 深度报告（xlsx / summary.md / _result.json）
├─ library\                     研究资产（原 大土豆开源最新文件；内部相对路径不变）
│  ├─ 估值skills（持续更新）\       巴菲特skills-改良版 / 银行估值skills / 煤炭自由现金流估值模型
│  ├─ 韭菜指数-v4（可直接跑）\       规范、模板、历史回放数据
│  ├─ 红利专区\ / 个股研究专区\ / 显卡估值skill\ / 00-总架构.*
│  └─ 参考方法论\luoge-value\        洛格价值录参考抄本（仅离线 calc/check，不启用 ask）
└─ archive\                     归档（legacy/jiucai-workflow-v3-code、legacy/jiucai-workflow-v3-runs.zip、duplicates/…）
```

- 旧顶层目录 `06_估值系统\`、`大土豆开源最新文件\`、`jiucai-daily-workflow-v3 (1)\`、`银行估值系统技能包（2026年10月15日传播版）\` 在迁移后**仅本地冻结只读保留、未删除**，已从 GitHub 仓库当前版本移除（`.gitignore` 忽略；旧→新映射、校验摘要与回滚步骤见 `vault\MIGRATION.md`）。
- 研报库首次使用点「刷新索引」扫描：资产库历史输出（`vault\library\估值skills（持续更新）\巴菲特skills-改良版\输出`）+ 研究产物（`vault\research\个股研究`）。
- 韭菜指数：页面可「回放」（读缓存/库内历史，不触网）或「实时采集」；交易日 15:05 自动 live 早版（缓存命中优先），15:35/16:35/17:35 多档重试至 18:30（质量达标即停），服务重启后自动补跑最近交易日。
- 风控口径：五温度计按 `scoring-v4.md` 锚点复算，输入缺失按 §六 降级并在报告数据说明与 degraded 字段标注；风险偏好段内插值为可配置线性锚点（10-29 黄金回放精确复现 14 度）。

## 数据增长与保持 SQLite 决策（2026-12-24）

**结论：保持 SQLite（WAL）单文件，不迁移 DuckDB / Postgres；FTS5 仅作为未来阈值触发项。**

- **实测**（2026-12-24 11:32 只读测量；`scripts/db_size_report.py` + 只读 SQL）
  - DB 文件 `backend/data/valuationos.db` **24.95 MiB**（26,161,152 字节；WAL 3.83 MiB）；`journal_mode=wal`、`page_size=4096`、`page_count≈6387`、SQLite 3.53.1、FTS5 可用；**35 张表**。
  - 新闻相关（dbstat）：`news_digests` 5.48 MiB、`news_items` 4.89 MiB，主表 + 索引合计约 **11.80 MiB**；`news_summaries` 1.41 MiB、`news_timeline_events` 0.52 MiB；更大的是 `macro_asset_daily` 3.44 MiB、`report_snapshots` 1.82 MiB、`dividend_index_daily` 1.27 MiB。
  - 行数：`news_digests` 470（AI Hot 247 天 2026-04-22→12-24；TrendRadar 173 天 2026-07-03→12-24；每日精选归档 50 天）；`news_items` 16,198（核心 AI Hot 3,224 + TrendRadar 12,729 = **15,953**；归档 daily_picks 245）；`news_summaries` 173 篇（`news_summary_runs` 205 条台账）；`news_timeline_entities` 17 个、`news_timeline_events` **1,126 条**（2026-04-22→12-24，12-24 已由看门狗自动构建 5 条）、`news_timeline_windows` **98 行**。
  - 检索：Feed 关键词为 `news_items.title/summary` 的 `LIKE '%q%'` 全表扫描；16,198 行上实测（5 次 median）「英伟达」约 6.5 ms、「Anthropic」约 5.7 ms、「美联储」约 6.2 ms（min–max 5.4–6.8 ms）。
  - 年增粗估：按已有 247 天全期平均约 48.9 KiB/日（≈ 17.4 MiB/年，含历史较薄日）；按近期双源满量日（约 262.7 条/日、日报正文约 50.1 KiB/日）约 154.1 KiB/日（≈ 54.9 MiB/年，含索引）。实际取决于是否持续每日双源快照；3 年量级约 50–160 MiB。
- **为什么保持 SQLite**：单用户本地、读多写少、单进程写入、数据 MB 级、查询 ms 级；SQLite + WAL 是最低成本方案，零额外服务/运维/备份复杂度。DuckDB 偏分析型（小事务/并发写弱于 SQLite），Postgres 需额外服务，迁移收益为负。时间线新表沿用 `CREATE TABLE IF NOT EXISTS`（`backend/app/db.py`），重复启动幂等。
- **FTS5 触发阈值（未来观察项，当前不启用）**：`news_items` 行数 **> 50,000**，或 Feed 关键词搜索 **p95 > 100 ms**（当前 16,198 行、约 6–7 ms，**未触发**）。触发后再新增 `news_items` FTS5 虚拟表并保留 `LIKE` 回退；仍不必迁移 DuckDB/Postgres。Python 自带 SQLite 已编译 FTS5（`ENABLE_FTS5` 可用），现有 FTS 表：无。
- **备份 / 清理建议**：
  - 现状：`backend/data/` 下 `valuationos.db.bak-*` 共 8 份主备份，合计约 158.34 MiB（0.12–24.94 MiB/份，另有配套 `-wal/-shm`）。
  - 建议：写操作前先备份；**只保留近期 1–2 份**，旧备份由人工确认后清理；**系统/脚本不自动删除任何备份**。
  - 当前不建议裁剪 `news_digests.body_md` 或 `news_items`：体量小，保留全量可回溯；如未来 DB 超过约 500 MiB，再评估归档 1 年以前 digest 正文。
- **只读测量工具**：`backend\.venv\Scripts\python.exe scripts\db_size_report.py`（`--json` 输出 JSON、`--db` 指定其他文件、`--top/--terms/--runs` 可调；以 SQLite URI `mode=ro` + `PRAGMA query_only=ON` 只读打开，不写库、不删文件）。输出 DB/WAL 大小、journal_mode、表数量与各表行数、dbstat 空间 Top、新闻覆盖摘要、LIKE 耗时、FTS5 阈值提示、年增粗估与备份概况。

## 测试

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q          # 2026-12-25：1051 passed（全离线，网络 mock/临时库）
cd ..\frontend
npm.cmd run build                              # tsc --noEmit && vite build（需 Node 24 在 PATH）
```

- 覆盖：韭菜 scoring-v4 黄金回放、研究审计/闸门/续跑、独立复核、情报同步/总结/时间线、银行抓取/调度/估值/深度报告、红利/宏观/量能/国家队、设置/系统地图等。
- 只读体检：`backend\.venv\Scripts\python.exe scripts\db_size_report.py`；估值内核自检：`scripts\valuation_calc.py check`。

## 设置

`backend/data/config.json`（首次运行自动生成），关键项：

- `vault_root`：资产根目录（默认 `ValuationOS\vault`；派生 `out_root → vault\research`、`tato_root → vault\library`、`bank_skill_dir → vault\library\估值skills（持续更新）\银行估值skills\bank-research-excel`）
- `ai_provider`：AI 供应商 id（`local` = 跟随本机 Claude Code CLI；或 Anthropic 兼容供应商，如 DeepSeek）；`claude_cmd` / `claude_model`：本机 CLI 与模型别名
- `max_concurrent_research` / `research_timeout_min` / `default_research_mode`：研究并发、超时与默认模式（`quick`/`full`）
- `leek_enabled` / `leek_cron` / `leek_catch_up` / `leek_llm_enabled`：韭菜调度与 LLM 开关（`leek_cron` 默认 `5 15 * * 1-5`）
- `news_cron` / `news_retry_cron`：晨间主跑/重试（v4 默认 `5 8 * * *` / `30 8 * * *`）；`news_afternoon_cron` / `news_afternoon_retry_cron`（默认 `5 15 * * *` / `35 15 * * *`）；`news_evening_cron` 可选晚间主跑（默认空=关闭）
- `news_summary_enabled` / `news_summary_cron` / `news_summary_retry_cron`：每日总结（默认开；`0 9 * * *` / `30 9 * * *`）；`news_summary_require_same_day`：双源同日硬规则开关（默认 `true`）
- `bank_refresh_enabled`（默认 `true`，16:15 自动刷新可关）/ `bank_alert_pb_pct`（默认 `0.20`，PB 分位提示阈值）/ `bank_us_enabled`（默认 `false`）
- `config_version`：配置调度默认值版本（当前 `4` / 2026-12-23）；迁移写前备份 `backend/data/config.json.bak-YYYYmmdd-HHMMSS`；`NATIONAL_TEAM_*` / `NEWS_*` 环境变量覆盖字段不变

## 系统地图维护

- 后端唯一清单：`backend/app/services/system_map.py`（`MODULES` 模块列表 + `MODULE_META` 来源/存储/刷新 + 数据根/文档/索引规则）；`/api/modules` 与系统地图共用同一份 `MODULES`。
- 新增侧栏模块时必须同步补 `MODULES` 与 `MODULE_META`，否则 `backend/tests/test_system_map.py::test_system_map_covers_modules` 失败。
- `GET /api/system-map` 只读统计（缺失为 null，不写 0）；目录打开仅白名单 `POST /api/system-map/reveal`；文档查看仅白名单 `GET /api/system-map/doc/{key}`（md/txt、≤1MB、必须位于 vault_root 之下）。
- 数据根 key 保持 `vault_root`（`ValuationOS\vault`）/`out_root`（`vault\research`）/`tato_root`（`vault\library`）/`data_dir`；`/api/settings` 的 `derived` 另含 `vault_library_root` 与 `bank_skill_dir`（新增字段，旧字段名不变）。

## 安全边界

- 仅监听 127.0.0.1，个人单机使用。
- AI 供应商密钥独立存放 `backend/data/secrets.json`（`backend/data/` 不入库；API/日志/正文均不返回密钥）。
- 研究任务以 `--dangerously-skip-permissions` 运行且仅授权 `tato_root`（`vault\library`）与 `out_root`（`vault\research`）两个目录；LLM 文案层仅纯文本调用（无工具授权）。
- LLM 改写的每个字段都过「数字白名单（只能引用事实 JSON/规则稿中的数字）+ HTML 白名单（b/em/br/strong/i）+ 字数上限」，不满足即回退规则稿。

仅供个人学习与研究归档，不构成投资建议。
