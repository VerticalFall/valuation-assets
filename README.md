# 估值研究资产库（Obsidian 同步）

个人 Obsidian 库中「估值研究工作台」资产的 GitHub 镜像，含两个目录：

## 06_估值系统

估值工坊（ValuationOS，本地网页应用）的产出归档：

- `个股研究/{市场}/{代码}-{日期}/` — 巴菲特框架公司研究：MD 正文、估值模型 XLSX、PDF 归档、估值仪表盘（PNG/SVG/HTML）
- `韭菜指数/{日期}-全天/` — 每日市场情绪报告：HTML 与长图 PNG、`_data/` 原始数据（raw/scores/narrative/meta），五温度计按 scoring-v4 锚点公式复算

## 大土豆开源最新文件

研究资产源包（方法与技能），估值工坊的后端直接读取这些资产：

- `估值skills（持续更新）/巴菲特skills-改良版/` — 巴菲特框架完整研究 skill（SKILL.md + references 01–11）与历史输出（29+ 家公司）
- `韭菜指数-v4（可直接跑）/` — 生产规范、`scoring-v4.md` 锚点公式、HTML 模板、历史回放数据
- `红利专区/` — 红利研究框架、红利可持续性评分表、中证红利量化工作簿
- `个股研究专区/` — 公司研究过程资料
- 另有 `显卡估值skill/`、银行/煤炭估值 skill、`00-总架构.md` 等

## ValuationOS（估值工坊应用代码）

本地网页应用源码（FastAPI + React/Vite + SQLite + APScheduler），即产出 `06_估值系统` 归档的工坊本体：

- `ValuationOS/backend/` — FastAPI 后端：研究任务编排（`claude -p` stream-json + SSE 时间轴 + 取消）、grilling 确认单、韭菜指数管线（scoring-v4 纯函数 → Jinja2 模板 → Chrome 长图）、研报索引、交易日调度与启动补跑
- `ValuationOS/frontend/` — React 19 + Vite + Tailwind v4 前端：纸面账本设计系统、亮/暗双主题、五温度计走势、任务时间轴、报告四页签阅读器
- `ValuationOS/scripts/` — `dev.ps1`（开发 5173+8770）/ `build.ps1` + `start.ps1`（生产 8770）
- 运行时产物（`node_modules/`、`frontend/dist/`、`backend/data/` 的数据库与缓存/日志）不入库，首次运行自动生成

> 依赖：Python 3.14（见 `ValuationOS/backend/requirements.txt`）、Node 24、Google Chrome（截图）、Claude Code CLI（研究任务）。

> 数据与观点仅供个人学习与研究归档，不构成任何投资建议。
