# 估值工坊 ValuationOS

个人本地投研工作台：**巴菲特框架个股研究**、**情报台（每日总结 + 重大事件时间线）**、**银行估值**、**每日韭菜指数**、红利专区、国家队持仓、两市量能、海外与商品等模块。  
技术栈：FastAPI + React/Vite + SQLite + APScheduler，单机运行于 `http://127.0.0.1:8770`。

> 所有研究分析仅供个人学习与研究归档，不构成任何投资建议。

## 仓库结构

```
valuation-assets/
├─ ValuationOS/                 应用源码、测试与文档
│  ├─ backend/                  FastAPI 后端（routers / services / tests / resources），Python 3.13+
│  ├─ frontend/                 React 19 + Vite 8 + Tailwind v4 前端（dist 不入库）
│  ├─ scripts/                  启停/构建/桌面窗口、迁移、回补、只读体检等脚本
│  ├─ skills/                   项目内技能（daily-intel-brief / national-team-etf / product-loop）
│  ├─ docs/product-loop/        各轮产品回路记录（PM 评审 / 执行 / 独立验收 / 产品反馈）
│  ├─ Windows-Desktop.cmd       桌面窗口验证版启动（隐藏后端 + Chrome/Edge --app 独立窗口）
│  └─ Windows-Desktop-Stop.cmd  停止后端
├─ ValuationOS/vault/           ★ 新资产根（2026-12-25 迁移；不入 git，见下）
├─ 06_估值系统/                  旧目录（冻结只读保留）
├─ 大土豆开源最新文件/           旧目录（冻结只读保留）
├─ jiucai-daily-workflow-v3 (1)/ 旧目录（历史 v3 工作流；冻结保留，不入 git）
└─ 银行估值系统技能包（…）/      旧目录（重复副本；冻结保留，不入 git）
```

`ValuationOS/vault/`（应用默认读取，被 `.gitignore` 忽略，不进 GitHub）：

- `research/` — 研究产物：`个股研究/{市场}/{代码}-{日期}/`（MD/XLSX/PDF/仪表盘）、`韭菜指数/{日期}-全天/`、`国家队持仓/{份额日}/`、`银行估值/{code}-{date}/`（11 表 Excel 深度报告）
- `library/` — 研究资产：`估值skills（持续更新）/`（巴菲特 skills 2.3.0 + 银行估值 skills + 煤炭模型）、`韭菜指数-v4（可直接跑）/`、`红利专区/`、`个股研究专区/`、`显卡估值skill/`、`00-总架构.*`、`参考方法论/luoge-value/`
- `archive/` — 归档：`legacy/jiucai-workflow-v3-code/`、`legacy/jiucai-workflow-v3-runs.zip`、`duplicates/…`
- `MIGRATION.md` — 旧→新路径映射、校验摘要与回滚步骤

旧顶层目录仍原样保留（只读冻结）；映射关系与回滚说明见 `ValuationOS/vault/MIGRATION.md`。旧 `大土豆` 内已被 git 跟踪的部分与当前仓库历史共同保留。

## 快速开始

环境：Windows 11 x64；Python 3.13+（建议 `backend/.venv`，依赖见 `ValuationOS/backend/requirements.txt`）；Node 24（构建前端：`C:\Users\Administrator\tools\node-v24.23.0-win-x64`）；Google Chrome（长图/仪表盘截图）；AI 供应商（设置页配置 Anthropic 兼容 API，如 DeepSeek；或本机 Claude Code CLI）。

```powershell
cd ValuationOS

# 开发：后端 8770 + 前端 5173（自动开浏览器）
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1

# 生产：构建前端后由后端 8770 托管
powershell -ExecutionPolicy Bypass -File scripts/build.ps1
powershell -ExecutionPolicy Bypass -File scripts/start.ps1

# 桌面窗口验证版（不打包；关窗不停后端，Stop 脚本才停）
Windows-Desktop.cmd
Windows-Desktop-Stop.cmd

# 后端测试（2026-12-25：1051 passed）
cd backend
.venv\Scripts\python.exe -m pytest -q
```

首次运行时自动生成 `backend/data/`（SQLite、缓存、日志、配置）与 `frontend/dist/`；`backend/data/config.json` 首次运行自动生成（`vault_root` 默认指向 `ValuationOS\vault`）。`vault/` 不随仓库分发，可从本机备份恢复（见 `vault/MIGRATION.md`）。

## 功能总览（侧栏 12 模块）

| 模块 | 路由 | 一句话说明 |
|---|---|---|
| 门户 | `/` | 研究工作台总览：待办/评级/最近任务与报告 |
| 个股估值 | `/research` | 巴菲特框架研究（完整/快速）：grilling 确认单 → 后台 agent → 结构化核验 → 研报交付（MD/Excel/仪表盘/PDF）；任务页 SSE 时间轴、取消/续跑 |
| 研报库 | `/reports` | 研究报告索引与四页签阅读器；独立投研复核、核验待办、重跑、标记无效 |
| 跟踪复盘 | `/tracking` | 自选公司、关键假设与到期验证 |
| 韭菜指数 | `/leek` | 每日市场情绪（scoring-v4 五温度计 + LLM 文案）；交易日 15:05 主跑 + 三档重试；历史回放/回补 |
| 两市量能 | `/volume` | 成交额与量能温度 |
| 海外与商品 | `/macro` | 美债、Fed、标普/纳指、黄金/布伦特/铜、DXY、VIX、金油比 |
| 国家队持仓 | `/national-team` | 国家队 ETF 份额与净申购看板（21:30 主跑 / 22:30 重试 / 就绪探测） |
| 红利专区 | `/dividend` | 红利框架/评分表/中证红利工作簿；19:30 主跑 + 20:30/22:45 终版 |
| 银行估值 | `/banks` | A 股 42 + 港股 19：监测看板 + 三锚估值卡（PB–ROE / RI / DDM）+ 关注/提示徽标 + 16:15 自动刷新 + 11 表 Excel 深度报告入口 |
| 情报台 | `/intel` | AI Hot + TrendRadar 资讯；每日总结 v3（双源同日硬规则）；`/intel/timeline` 重大事件时间线（17 主体） |
| 设置 | `/settings` | AI 供应商、每日任务日程（含银行 16:15 开关）、外观（mica/paper、亮暗、强调色）、系统地图 |

## 关键机制与数据口径

- **数据诚实**：缺失写 `null` / 「—」，不写 0、不编造；价格日、报告期、披露日、来源均留痕；stale/降级显式标注。
- **结构化核验（个股研究）**：prompt 要求产出 `research.json`（schema v1）→ `research_audit.py` 复算（价格日/前视/单位/股本/市值/情景/安全边际/评级）；发布前闸门（阻断/待复核/重跑/标记无效）；**独立投研复核**（`references/12-independent-review.md` + `independent_review.py` / `review_quant.py` / `review_evidence.py`，`scripts/review_report.py` 只读复核）。
- **双源同日硬规则（情报总结）**：AI Hot 与 TrendRadar 数据日期都必须等于总结日才自动生成；08:00 后未就绪先补采；partial 写等待输入；21:00 仍缺记 missed；数据齐后 degraded 自动升级一次；手动历史日期须 `force`。
- **重大事件时间线**：每日总结 `llm ok/degraded` 后，时间线看门狗（09:00–21:00 每 10 分钟 + 启动补跑）只对当日有候选且未建/失败的主体构建当日 `(D, D)`；`GET /api/news/timeline/status`。
- **银行估值**：A 股 42（含张家港行 002839）+ 港股 19（恒生银行 00011 已退市剔除；A+H 拆行不合并）；美股 `bank_us_enabled=false`。三锚并列不自动加权，`Ke≤g`/价值非正显示「不适用」；16:15 自动刷新（交易日守卫、默认开可关、启动补跑、幂等）；深度报告输出 `vault/research/银行估值/{code}-{date}/`，`check_bank_report.py` 校验 11 表结构。
- **共享估值内核**：`backend/app/services/valuation_core.py`（eps / bank / equity / fcff、IRR、反求、3×3 敏感性、门槛价 8%/10%/12%）+ `scripts/valuation_calc.py`（离线 `check / demo / calc`）；吸收洛格价值录精华，不调用外部模型。
- **数据库**：SQLite WAL 单文件 `backend/data/valuationos.db`（39 张表）；保持 SQLite 不迁移（见 `ValuationOS/README.md`「数据增长与保持 SQLite 决策」）；`scripts/db_size_report.py` 只读体检。
- **备份**：`backend/data/*.bak-*`（脚本不自动删除）；`backend/data/`、`frontend/dist/`、`node_modules/`、`.venv/` 均不入库。

## 常用脚本

- `scripts/dev.ps1` / `build.ps1` / `start.ps1` / `desktop.ps1` / `open_app.ps1` / `stop_app.ps1`
- `scripts/migrate_vault.py`（一次性 vault 迁移/校验）、`scripts/db_size_report.py`（只读体检）、`scripts/valuation_calc.py`（估值内核 CLI）
- `scripts/news_backfill.py` / `news_summary_backfill.py` / `news_timeline_build.py` / `backfill_leek.py`（历史回补，均支持 `--dry-run`）
- `scripts/review_report.py <报告.md|目录> [--json]`（独立复核只读输出）

## 文档

- `ValuationOS/README.md` — 详细模块说明、调度排期、API 端点、配置项、系统地图与安全边界
- `ValuationOS/docs/product-loop/` — 2026-12 起每轮产品迭代的评审、执行、独立验收与反馈记录
- 巴菲特框架 skill：`ValuationOS/vault/library/估值skills（持续更新）/巴菲特skills-改良版/skills/buffett/`（`SKILL.md` + `references/01–12`）
- 银行估值 skill：`ValuationOS/vault/library/估值skills（持续更新）/银行估值skills/bank-research-excel/`

## 远程仓库

- `origin`：`https://github.com/VerticalFall/valuation-assets.git`（主分支 `main`）
- 本仓库保存应用源码、文档与归档资产；用户研究资产根 `ValuationOS/vault/` 与运行时数据不入库。

---

仅供个人学习与研究归档，不构成投资建议。
