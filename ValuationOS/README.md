# 估值工坊 ValuationOS

个人本地研究工作台：巴菲特框架个股研究（后台 agent 执行）+ 每日韭菜指数（确定性打分 + LLM 文案）+ 红利专区（只读工作簿）。

- 形态：本地网页应用（FastAPI + React/Vite，监听 127.0.0.1）
- 代码：`C:\Users\user\Documents\ValuationOS`（本目录）
- 产物：写入 Obsidian 库 `06_估值系统\`，随库备份
- 研究资产源：库内 `大土豆开源最新文件\`（巴菲特skill、韭菜指数规范、红利专区）

## 当前状态

| 里程碑 | 内容 | 状态 |
|---|---|---|
| M1 | 骨架：FastAPI/React/SQLite/模块注册/设计系统 | ✅ |
| M2 | 韭菜确定性管线：scoring-v4 纯函数（10-29 黄金回放 42/30/52/66/14）、Jinja2 模板、Chrome 长图、历史台账 | ✅ |
| M3 | 韭菜全自动：多源采集+节流+缓存、LLM 叙事层（数字白名单/HTML 白名单/字数硬校验，失败回退规则稿）、APScheduler 交易日 15:10、启动补跑 | ✅ |
| M4 | 巴菲特研究：grilling 确认单 + 公司搜索、任务编排（claude -p stream-json + SSE 时间轴 + 取消）、研报库索引（31 份历史）、四页签阅读器（MD/仪表盘/Excel/PDF） | ✅ |
| M5 | 红利专区：框架文档在线阅读、评分表/中证红利工作簿取表、设置页可编辑 | ✅（一期） |

后续可做：红利六维打分交互计算器、韭菜上午版、任务完成通知、银行/煤炭等更多 skill 模块。

## 运行

```powershell
# 开发（后端 8770 + 前端 5173，自动开浏览器）
powershell -ExecutionPolicy Bypass -File scripts/dev.ps1

# 生产（构建前端后由后端 8770 托管）
powershell -ExecutionPolicy Bypass -File scripts/build.ps1
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

依赖：Python 3.14（见 backend/requirements.txt）、Node 24、Google Chrome（长图/仪表盘截图）、Claude Code CLI（已登录，agent 任务使用）。

## 目录

```
backend/app/
  main.py                     FastAPI 装配、lifespan（调度器 + 孤儿任务清理）
  config.py                   Settings（路径、模型、调度；落盘 data/config.json）
  db.py                       SQLite：jobs / reports / leek_days / intake_sessions
  routers/                    system · research · reports · leek · dividend
  services/
    agent_cli.py              claude -p 一次性调用（stdin 传 prompt）
    agent_runner.py           研究任务执行器：stream-json → 事件流 → events.jsonl
    research_jobs.py          研究编排：prompt 模板、并发、产物验收、自动索引
    intake.py                 grilling 确认单：LLM 问题集 + 静态回退 + 答案解析
    company_search.py         A股代码/名称检索（本地缓存 + 后台刷新）
    reports_index.py          研报扫描/元数据解析/产物清单
    workbook.py               xlsx 只读预览
    dividend.py               红利文档与工作簿
    leek/                     fetch（多源+节流）· scoring（v4 纯函数）· narrative（规则）
                              narrative_llm（LLM 改写+白名单）· render（Jinja2+Chrome）
                              pipeline · calendar · scheduler
backend/resources/
  leek/                       head_prefix.html（模板 CSS 头）+ leek_report.html.j2
  prompts/                    buffett_research.md · leek_narrative.md · intake_questions.md
frontend/src/                 React 页面与设计系统（见 frontend/DESIGN.md）
scripts/                      dev / build / start
```

## 数据与产物

```
Obsidian Vault\06_估值系统\
├─ 个股研究\{市场}\{代码}-{日期}\    MD + XLSX + PDF + 仪表盘 PNG/SVG/HTML
└─ 韭菜指数\{日期}-全天\            HTML + 长图 PNG + _data\{raw,scores,narrative,meta}.json
```

- 研报库首次使用点「刷新索引」扫描：大土豆历史输出 + 06_估值系统 新报告。
- 韭菜指数：页面可「回放」（读缓存/库内历史，不触网）或「实时采集」；交易日 15:10 自动 live 运行（缓存命中优先），服务重启后自动补跑最近交易日。
- 风控口径：五温度计按 `scoring-v4.md` 锚点复算，输入缺失按 §六 降级并在报告数据说明与 degraded 字段标注；风险偏好段内插值为可配置线性锚点（10-29 黄金回放精确复现 14 度）。

## 测试

```powershell
cd backend
python -m pytest -q    # scoring-v4 黄金回放 / intake 回退 / 只读 API 冒烟（27 用例）
```

## 设置

`backend/data/config.json`（首次运行自动生成），关键项：

- `vault_root`：Obsidian 库根目录
- `claude_cmd` / `claude_model`：CLI 与模型别名（空 = 跟随本机配置）
- `max_concurrent_research` / `research_timeout_min`：研究并发与超时
- `leek_enabled` / `leek_cron` / `leek_catch_up` / `leek_llm_enabled`：韭菜调度与 LLM 开关

## 安全边界

- 仅监听 127.0.0.1，个人单机使用。
- 研究任务以 `--dangerously-skip-permissions` 运行且仅授权 `大土豆开源最新文件` 与 `06_估值系统` 两个目录；LLM 文案层仅纯文本调用（无工具授权）。
- LLM 改写的每个字段都过「数字白名单（只能引用事实 JSON/规则稿中的数字）+ HTML 白名单（b/em/br/strong/i）+ 字数上限」，不满足即回退规则稿。

仅供个人学习与研究归档，不构成投资建议。
