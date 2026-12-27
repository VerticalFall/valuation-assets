# 估值工坊 ValuationOS · 设置页升级调研与产品方案

**日期**：2026-12-09 21:00（Asia/Shanghai）  
**角色**：产品经理（只读调研）  
**取证边界**：未修改任何项目文件、未重启服务、未写数据库、未触发研究任务或 live 数据采集。仅使用 GET API、只读 SQLite 连接、headless Chrome 截图（临时目录 `C:\Users\Administrator\AppData\Local\Temp\vos-settings-review\`）。环境变量只列出名称，未读取值；`config.json` 当前不含密钥。  
**项目根**：以下用 `VR = C:\Users\Administrator\Desktop\valuation-assets\ValuationOS`。当前 Git 仍有 82 项未提交改动，最近提交 `b437670`，本轮未回滚、未提交。

---

## 一、本轮结论

1. **设置页的问题不是“选项少”，而是承载结构已经到瓶颈**：`Settings.tsx` 约 250 行、单页 7 个控件、一个全局“保存其他设置”，没有分节导航；新增 AI、调度、外观后会变成更难用的长表单。390px 实测右栏只有 103px，路径检查和安全提示被挤成逐字换行。
2. **最关键的缺口是 AI 配置模型，而不是再加一个模型下拉框**：现在只有 `claude_model` 文本框和继承宿主进程的 Claude CLI 环境；没有供应商、base URL、密钥管理、连接测试，研究与叙事/确认单共用同一个模型，失败只能等任务报错（已有“未找到 Claude CLI”失败任务）。
3. **调度仍是只读，国家队调度在设置页完全不可见**：韭菜 cron 只能改 `config.json` + 重启；并发上限保存后并不真正即时生效；后端端口设置实际无效果。这些“假即时、假可配”比少一个功能更伤信任。
4. **建议本轮只承诺两个批次**：先做信息架构 + 外观偏好（S/M，风险低、立刻改善），再做 AI 供应商 v1 + 研究默认值（L/S，满足核心诉求）。调度编辑、诊断、数据备份不应与 AI 一起塞进同一批，因为调度误触发的代价是每个交易日自动任务。
5. **明确不做**：LiteLLM/本地模型/OpenAI 兼容直连、多供应商自动回退、温度参数、字号密度、全局涨跌色翻转、通知/自动续跑。理由见后。

---

## 二、调研发现与目标信息架构

### 2.1 A. 当前设置架构、生效语义与可扩展点

#### 2.1.1 页面与交互现状

| 维度 | 现状 | 证据 |
|---|---|---|
| 分组 | 研究引擎、韭菜调度（只读）、路径与端口、路径检查 + 安全提示；无 AI 供应商、外观、国家队调度、数据、诊断 | `VR\frontend\src\pages\Settings.tsx:131-248` |
| 字段 | 研究模型、Claude CLI 命令、并发上限、研究超时、LLM 叙事开关、Obsidian 库根、后端端口 | `Settings.tsx:21-39,133-223` |
| 保存 | 唯一按钮“保存其他设置”，一次 PUT `/settings`；无脏标记、无字段级校验、无分节保存 | `Settings.tsx:104-113,65-80` |
| 反馈 | 保存成功只显示一段总文案；失败显示 `String(save.error)`；无逐字段错误 | `Settings.tsx:120-129` |
| 调度 | 韭菜只显示 enabled/cron/catch-up；明确写“后续版本提供，修改需编辑 config.json 并重启” | `Settings.tsx:175-194` |
| 国家队 | API 已返回 `national_team_*`，前端 `SettingsPayload` 类型未包含，页面完全不显示 | `backend\app\routers\system.py:36-50`；`Settings.tsx:7-19` |
| 移动端 | 无横向滚动溢出，但 390px 下右侧 `col-span-5` 分节实测宽 103px，左侧 343px；路径检查与安全提示被挤成窄栏 | CDP 实测（见 2.1.5）；`Settings.tsx:131-132,226` |
| 主题 | 暗色正常、无破版；侧栏二态昼夜切换；移动端顶栏没有主题入口 | `Settings.tsx` 截图；`frontend\src\components\Sidebar.tsx:41-53,145-171` |
| UI 偏好 | 只有主题 localStorage；无字号、密度、动效、默认落地页、侧栏收起、日期格式、语言 | 全仓检索；`frontend\index.html:8-19`；`Sidebar.tsx:48` |

**截图证据**：
- 桌面亮色：`C:\Users\Administrator\AppData\Local\Temp\vos-settings-review\settings-1440-light.png`
- 桌面暗色：`...\settings-1440-dark.png`
- 真实 390px（CDP 设备模拟）：`...\settings-390-cdp.png`

桌面截图整体偏空：内容约 700px 高，下方大片空白；一旦加入 AI 供应商、调度、外观，单页会迅速变得很长。

#### 2.1.2 保存后到底什么生效（代码分析；本轮未调用 PUT）

| 配置字段 | 实际生效时机 | 证据 | 结论 |
|---|---|---|---|
| `claude_model` | 下一次研究/LLM 调用 | `VR\backend\app\services\agent_cli.py:50-54`；`agent_runner.py:152-154` | 即时（新任务） |
| `claude_cmd` | 下一次 `resolve_claude()` | `agent_cli.py:25-34` | 即时（新任务），不是必须重启 |
| `research_timeout_min` | 下一个研究任务启动时读取 | `research_jobs.py:256-257` | 即时（新任务） |
| `max_concurrent_research` | 只在首次 `_semaphore()` 时创建；保存不重建 | `research_jobs.py:44-53`；`config.py:109-116` 不重置 `_sem` | **不是即时生效**；首次研究后改并发需重启 |
| `leek_llm_enabled` / `leek_llm_timeout_s` | 下一次韭菜运行 | `backend\app\services\leek\pipeline.py:274-278` | 即时（下一次运行） |
| `vault_root` | 新任务的派生路径、新扫描 | `config.py:37-61`；`research_jobs.py:196-201` | 即时（新任务），不一定要重启 |
| `backend_port` | 不生效 | `config.py:35`；`main.py:47-57` CORS 硬编码 8770；`scripts\start.ps1:14` 硬编码 8770 | **无效设置**，应改为只读展示或移除 |
| `leek_cron` / `leek_catch_up` / `leek_enabled` | 进程启动时构造 APScheduler job | `backend\app\services\leek\scheduler.py:247-274`；`main.py:28-42` | 需重启 |
| `national_team_*` | 同上，且可被环境变量覆盖 | `national_team\scheduler.py:210-248`；`config.py:67-87` | 需重启；环境变量优先 |

当前页面文案“模型 / 超时 / 并发 / LLM 开关即时生效”至少对“并发”是不准确的（`Settings.tsx:120-124`）。这是设置页升级必须先修掉的信任问题。

#### 2.1.3 后端配置与 API

- **设置 API**：`GET/PUT /api/settings` 位于 `VR\backend\app\routers\system.py:53-61`。PUT 接收任意 `dict`，`save_settings` 只保留已知键，**没有 Pydantic 校验、没有范围校验、没有 cron 校验、没有并发/超时上下限**（`config.py:109-116`）。
- **配置持久化**：`backend\data\config.json` flat JSON；当前值包含 `vault_root`、`claude_cmd`、`claude_model`（空）、并发 1、超时 120、韭菜 15:10、LLM 开、端口 8770；**没有 national_team 字段，也没有任何密钥**。national 字段用 dataclass 默认值补齐。
- **环境变量覆盖**：只有 `NATIONAL_TEAM_ENABLED/CRON/RETRY_CRON/RMSE_MAX` 会被 `_env_override` 覆盖（`config.py:67-87`）。如果以后在 UI 编辑国家队调度，必须显示“被环境变量覆盖”，否则用户会认为保存无效。
- **API 安全**：FastAPI 监听 127.0.0.1（`scripts\start.ps1:14`），CORS 仅允许 localhost/127.0.0.1 的 5173/8770（`main.py:47-57`）；无登录、无 CSRF token。单用户本地可接受，但设置写操作应至少保证“只监听本机 + JSON Content-Type + 不返回密钥”。

#### 2.1.4 研究引擎、LLM 与环境变量

- `agent_cli.claude_env()` 直接复制 `os.environ`，只加 `CLAUDE_CONFIG_DIR=backend/data/claude`（`agent_cli.py:16-22`）。这意味着后端会继承宿主进程的全部 `ANTHROPIC_*` 变量。
- 环境变量名称已确认存在（未读取值）：`ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_MODEL`、`ANTHROPIC_DEFAULT_*`、`CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`。认证的确切来源（环境变量 / CLI 登录 / 凭据管理器）**未验证**。
- 研究任务 argv 包含 `--dangerously-skip-permissions`、`--add-dir`（vault 的两个根）、`--model`、`--max-turns`、`--effort`（`agent_runner.py:137-159`）。`--add-dir` 不是沙箱；`--dangerously-skip-permissions` 意味着无人值守权限确认。当前安全提示说“仅授权库内估值目录”，这句话容易被理解为强隔离，建议改成更诚实的表述。
- 研究与叙事/确认单共用模型：`run_claude_p()` 默认用 `settings.claude_model`（`agent_cli.py:50`）；`narrative_llm.py:297` 和 `intake.py:117` 都调用它，没有独立模型参数。
- 快速模式硬编码：45 回合、12 分钟（`research_jobs.py:31-33`）；完整模式超时用 `research_timeout_min`，无回合上限（`research_jobs.py:256-262`）。

#### 2.1.5 390px 响应式实测

用 CDP 设备模拟真实 390px（不是 Chrome `--window-size`，后者在 Windows 上会给出 478 CSS px 的布局宽度）：

- `innerWidth = 390`，`document.scrollWidth = 390`，**无横向溢出**；
- 但 `section.col-span-5.max-[900px]:col-span-1` 实测宽 **103px**，左侧 `col-span-7` 为 **343px**；路径检查每一行、安全提示也是 103px。
- 原因：父级 `grid-cols-12 ... max-[900px]:grid-cols-1` 只把显式列改成 1 列，子元素的 `col-span-5` 仍跨 5 个隐式网格轨道；左侧 `col-span-7` 没有 `max-[900px]:col-span-1`。
- 结论：移动端不是“溢出”，而是“比例坏掉”。新增设置项前必须修。

#### 2.1.6 运行数据与工程健康

- 研究任务共 4 条：美的快速 4 分钟；贵州茅台完整 28 分钟；苹果快速约 40 秒；另有一条失败任务 `5a72ff3e6a12` 原因为“未找到 Claude CLI”。说明“CLI/模型检查”是真实痛点。
- 韭菜：12-09 20:32:39 手动运行成功，24 秒，LLM 改写命中 16 个字段；`last_auto_run = null`（自动台账自 12-09 启用）；quality `critical_ok=true`，news/timeline 不可用，boards 为 sina。
- 国家队：19:44-19:46 手动运行 155 秒，`degraded`，份额日 12-08、价格日 12-09，`stale=true`，`retry_pending=true`（22:30），下一次 21:30；当前 21:00，21:30 自动首跑尚未发生，**未验证**。
- 数据体积：`jobs` 34MB、`cache` 2.2MB、`national_team` 583KB、DB 116KB。缓存/备份不是当前最痛，但可做只读可视化。
- 测试：settings 仅测 GET（`backend\tests\test_api_smoke.py:21-25`）；无 PUT 校验/错误路径测试。测试函数 155 个，上一轮 182 passed。
- 前端构建：上一轮 552.9 kB（gzip 约 181.7 kB），无新增依赖需求。

---

### 2.2 B. ajiang.me 指引 → 本系统设置页设计决策

调研到的相关页面：

- 站点首页与主题机制：[ajiang.me](https://ajiang.me/)
- 工具箱（AI 工具、Skills、模型榜单）：[ajiang.me/toolbox](https://ajiang.me/toolbox/)
- 《我收藏的 11 个 Vibe Coding UI 网站》：[/toolbox/vibe-coding-ui/](https://ajiang.me/toolbox/vibe-coding-ui/)
- design-taste-frontend 目录页：[/toolbox/design-taste-frontend/](https://ajiang.me/toolbox/design-taste-frontend/)
- UI UX Pro Max 目录页：[/toolbox/ui-ux-pro-max/](https://ajiang.me/toolbox/ui-ux-pro-max/)

说明：design-taste/UI UX Pro Max 的目录页本身没有展开技能规则；但这几个页面实际运行的“主题选择器”脚本可观察到一个成熟做法：Auto/Light/Dark 三态、localStorage、页面绘制前应用、跟随系统变化、跨标签同步、键盘/ARIA 可访问。下表的“指引”来自可观察行为与 Vibe Coding UI 文章正文。

| ajiang.me 指引 | 证据 | 本系统落地的设计决策 |
|---|---|---|
| 主题三态：自动/亮/暗，保存偏好并在首屏前应用；跟随系统变化与跨标签同步 | ajiang.me 主题脚本（站点页面可观察）；`frontend\index.html:8-19` 已有“URL > 已保存 > 系统”的雏形 | 外观设置提供“跟随系统/亮账本/夜账本”三态；新增 `matchMedia` 监听与 `storage` 事件；保留 `?theme=` 强制参数；把 `vos-theme` 迁移为 `vos-theme-mode` |
| 先定方向，再动效，最后细节；模板按“结构/字体/配色”分工参考，不要混搭 | Vibe Coding UI 文章 | 设置页结构参考 Cherry/Chatbox 的分组与渐进披露；视觉继续用现有 paper/ink/gold 纸面语言，不引入 SaaS 圆角卡片；只在分节切换/保存状态做一处动效 |
| 一个页面只放一个有意义动效，并支持 `prefers-reduced-motion` | 文章 + 站点主题交互 | 保留现有 `index.css:91-98,162-172` 的 reduced-motion；新增“减少动效”应用内开关只做减法，不新增复杂动画 |
| 主题要 token 化：颜色、间距、圆角、组件状态统一，避免零散 hex | 文章；`frontend\index.css:3-39` 已是 token 系统 | 外观设置只改 CSS 变量（accent 预设），不写内联 hex；不做自由颜色选择器 |
| 交付前用长文案、长路径、每个按钮/表单状态、真机 390 检查 | 文章 | 验收必须用长 Windows 路径、错误态、保存态、390 CDP 截图；当前 103px 栏宽就是“长表单 + 移动端”失败的实例 |
| 先把一个核心页面打磨成“本地模板”，其他页面复用规则 | 文章 | 先做统一 `SettingsCard`/`Field`/`SaveBar` 组件，再复制到各分节；不引入新 UI 依赖 |
| 高级能力放渐进披露，不把危险操作放首屏 | 站点工具箱/设置交互风格 | 自定义 base URL、原始 cron、最大回合数放在“高级”折叠；危险操作（清除密钥、导入配置）二次确认 |

---

### 2.3 C. 同类产品设置惯例

| 产品 | 设置信息架构 | 可借鉴的交互 | 对本系统的适配 |
|---|---|---|---|
| **Cherry Studio** | 左栏五组：模型 / 工具 / 偏好 / 效率 / 系统；模型服务、默认模型、外观、通知、数据、快捷键、关于 | 设置改动通常即时生效；修改服务商/模型前建议先备份数据；服务商支持 API 地址、密钥、多 Key、模型列表、健康检测；默认模型区分对话/快速/翻译 | 采用“AI 与模型 / 研究默认值 / 每日任务 / 外观 / 数据与安全 / 关于与诊断”分组；默认模型区分研究/叙事；密钥只写不回显；备份入口放数据分节 |
| **Chatbox** | 模型提供方、默认模型、外观、快捷键、数据与备份、关于与更新；默认模型按角色（聊天/标题/OCR/文档/知识库/Web/图像） | 服务商选择 + API Key + API Host，测试连接后保存；默认模型按任务分工；数据可导出/恢复；关于页显示版本/自动更新 | 研究/叙事/确认单按任务分工；连接测试放在供应商卡片；关于页只显示版本/诊断，不做自动更新（本地应用无发布通道） |
| **Open WebUI** | 管理设置：General、Connections、Models、Web Search、Documents、Interface、Audio、Pipelines、Database 等；大量 `ConfigVar` 持久化到数据库 | 环境变量与 UI 配置有明确优先级（`ENABLE_PERSISTENT_CONFIG`）；默认模型/默认参数可配置 | 本系统要明确“环境变量 > config.json > UI 保存”的优先级，并在界面显示“被环境变量覆盖”；不要出现 UI 看似可改、实际被 env 覆盖 |
| **Claude Code** | 四层设置文件：user / project / local / managed；环境变量与 settings 的优先级逐键决定；`--model` 覆盖 `ANTHROPIC_MODEL` | `ANTHROPIC_BASE_URL` 接网关；`ANTHROPIC_AUTH_TOKEN` Bearer；`ANTHROPIC_API_KEY` X-Api-Key；`API_TIMEOUT_MS`；`--max-turns` / `--effort` | AI 供应商 v1 只做 Anthropic Messages 兼容直连；每 run 构造干净 env；不要在 UI 暴露 CLI 不支持的 temperature |

**“常规投研/AI 工作台”应有选项清单及判断：**

| 类别 | 选项 | 本系统判断 |
|---|---|---|
| AI 服务商 | 服务商、base URL、API Key、模型、连接测试 | **做 v1**（仅 Anthropic 兼容直连） |
| 模型分工 | 研究模型、快速/叙事模型、默认模型 | **做 v1**：研究 + 叙事/确认单；嵌入/长文模型暂缓 |
| 模型回退 | 多供应商/多模型自动回退 | **暂缓 v2**：需要路由或重试编排 |
| 研究默认值 | 默认快速/完整、默认交付物、超时、并发、最大回合 | **做**（默认模式/交付物/并发修复；最大回合作为高级项） |
| 自动续跑/重试 | 额度中断自动继续 | **暂缓**：当前人工“继续研究”已可用，自动续跑有循环/成本风险 |
| 每日任务 | 韭菜/国家队启停、时间、补跑、重试、下次运行 | **下一批做**：可编辑 + 预览 + 热应用，但必须加护栏 |
| 数据源 | 数据源优先级/开关 | **不做**：fetch 回退链硬编码，暴露开关会破坏质量闸门；只展示来源状态 |
| 数据与存储 | 配置导出/导入、DB 备份、缓存清理、体积 | **P2**：先做导出/备份；不做自动清理 |
| 通知 | 浏览器桌面通知、声音、Webhook | **暂缓**：单用户本地，先做页面状态；README 已列为后续 |
| 外观 | 主题、强调色、字号、密度、动效、默认落地页、侧栏 | **做子集**：主题三态 + 强调色 + 减少动效；字号/密度/落地页/侧栏暂缓 |
| 快捷键 | 全局/应用内快捷键 | **不做**：Web 本地应用，无系统级快捷键体系 |
| 语言 | 中英切换 | **不做**：当前全部中文硬编码，无 i18n 基础 |
| 隐私/安全 | 密钥掩码、清除、本地说明、危险操作确认 | **做 v1**：与 AI 供应商同批 |
| 诊断/关于 | 版本、路径、CLI/模型检查、日志 | **P2**：关于 + 只读诊断；不做自动更新检查 |
| 账户/团队/云同步 | 登录、RBAC、WebDAV/S3 | **不做**：单用户本地 |
| MCP/WebSearch | MCP 服务器管理、联网开关 | **暂缓**：研究 agent 已用 CLI 工具；管理 UI 复杂 |
| 估值假设 | 折现率、永续增长率等 | **不做**：当前由 skill/prompt 决定，未参数化；不要做“看起来能配”的假参数 |

---

### 2.4 D. AI 工具接入的可行性与 v1 方案

#### 2.4.1 可行性矩阵

| 方案 | 现在可行 | 需要改造 | 结论 |
|---|---|---|---|
| Anthropic 官方 / 宿主 CLI | 是（当前路径） | 无需改造 | 保留“跟随本机 Claude CLI”默认，避免强制迁移 |
| DeepSeek Anthropic 兼容直连 | 是（CLI 支持 `ANTHROPIC_BASE_URL`） | 供应商配置、密钥存储、env 清洗、测试连接 | **v1 做** |
| Kimi/Moonshot Anthropic 兼容 | 是（官方文档支持 Claude Code） | 同上 | **v1 做** |
| 智谱/Z.AI GLM Anthropic 兼容 | 是（官方文档支持 Claude Code） | 同上 | **v1 做** |
| 自定义 Anthropic 兼容网关 | 是 | 自定义 base URL/鉴权方式 | **v1 做**（也是用户自行运行 LiteLLM/CCR 的入口） |
| OpenAI 兼容 / Ollama / LM Studio / vLLM | 否（CLI 说 Anthropic Messages） | 需要 LiteLLM/Claude Code Router 转换 | **暂不做 v1**；v2 再评估 |
| 多供应商自动回退 | 否 | 需要路由/重试链；CLI 的 `fallbackModel` 也未接入 | **暂缓 v2** |
| temperature/上下文参数 | 否 | Claude Code CLI 没有 temperature 参数 | **不暴露**，避免假配置 |
| 最大回合、effort、超时 | 是（现有 argv 已支持） | UI 暴露 + 校验 | **可做**（最大回合放高级） |
| 连接测试 | 是（一次 `claude -p`） | 测试端点、超时、错误分类 | **v1 做** |
| 密钥存储 | 是 | 独立 secrets 文件、掩码、清除 | **v1 做** |
| WebSearch | 研究 agent 已在用 CLI 工具 | 设置开关/审计 | **暂缓** |
| MCP 管理 | 需理解 CLI 配置目录 | 管理 UI/权限 | **暂缓** |
| 嵌入/向量模型 | 当前无场景 | 新引擎 | **不做** |

**官方配置参考**：
- DeepSeek：`https://api.deepseek.com/anthropic`，`ANTHROPIC_API_KEY` 或 `ANTHROPIC_AUTH_TOKEN`，模型示例 `deepseek-flash` / `deepseek-v4-pro`（[官方文档](https://api-docs.deepseek.com/guides/anthropic_api)）。
- Kimi：`https://api.moonshot.cn/anthropic`，`ANTHROPIC_AUTH_TOKEN`，模型示例 `kimi-k3[1m]`（[官方 Claude Code 指南](https://platform.kimi.com/docs/guide/claude-code-kimi)）。
- Z.AI/GLM：`https://api.z.ai/api/anthropic`，`ANTHROPIC_AUTH_TOKEN`，模型示例 `glm-5.x`（[官方文档](https://docs.z.ai/devpack/tool/claude)）。
- Claude Code 环境变量与优先级：[Settings](https://code.claude.com/docs/en/settings)、[Env vars](https://code.claude.com/docs/en/env-vars)。

**未验证**：以上端点是否能在本机网络直接连通、当前宿主是否允许 `--model` 覆盖 `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST` 的模型、一次连接测试的实际 token 成本。实施前必须用一条极小 prompt 验证。

#### 2.4.2 v1 最小范围（建议）

**做**：
1. “跟随本机 Claude CLI”仍是默认，不破坏当前可用路径。
2. 供应商配置： Anthropic 兼容直连；预置 DeepSeek/Kimi/Z.AI/自定义；字段 `name`、`base_url`、`auth_mode`（Bearer / X-Api-Key）、`model`、可选 `fast_model`。
3. 密钥只写：保存后 GET 只返回 `has_key` 和末四位提示，绝不返回明文。
4. **测试连接**：`POST /api/ai/test`，用草稿配置跑一次 CLI 小请求，60 秒超时，返回 ok/latency/error 分类；不落盘、不写日志明文。
5. 研究模型与叙事/确认单模型分开：研究用强模型；叙事/确认单默认继承研究，也可选快速模型。
6. 切换供应商只影响新任务；运行中的任务保持旧环境。
7. 一次只允许一个测试请求；UI 显示“测试会消耗少量额度”。

**不做（v1 边界）**：OpenAI 兼容/本地模型、LiteLLM 自动代理、多供应商自动回退、模型列表自动发现、temperature、用量成本仪表盘、MCP/WebSearch UI。

#### 2.4.3 密钥安全方案

- **不要写 `config.json`**：它会被导出、备份、日志排查、截屏；当前正好没有密钥，保持这个状态。
- 建议 `backend/data/secrets.json`（`backend/data/` 已在 `.gitignore`，`VR\.gitignore:3`），仅后端读写；Windows 下用 `icacls` 收紧到当前用户；文件中按 provider id 存 key。
- GET 返回 `has_key: true` + `key_hint: "****abcd"`；PUT 传空字符串表示“不修改”，`clear_key: true` 才清除；清除需二次确认。
- 测试草稿请求可以携带 key，但**不持久化、不打印、不回显**；错误日志只打 provider id 和错误类型。
- 不加密 `config.json`/`secrets.json` 做“假加密”：本地没有独立密钥保管时，加密只是把密钥换个地方放。v2 可评估 Windows DPAPI/keyring。
- 关键冲突：Kimi 官方明确警告不要同时保留 `ANTHROPIC_API_KEY` 与 `ANTHROPIC_AUTH_TOKEN`；当前宿主环境同时存在这两个名称。v1 必须为每次 run 构造干净 env：先移除所有 `ANTHROPIC_*` 与 `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`，再按所选 provider 设置唯一鉴权方式；`CLAUDE_CONFIG_DIR` 继续指向隔离目录。

#### 2.4.4 测试连接实现建议

- 走既有 `run_claude_p()`：`claude -p --output-format text --max-turns 1 --model <model>`，prompt 固定“只回复 OK，不要调用工具”；60 秒超时；不使用 `--dangerously-skip-permissions`。
- 错误分类：CLI 不存在、401/403 密钥、404/模型不存在、超时/网络、其他；前端显示可操作建议。
- 不自动测试；用户点击才测；每个 provider 最多一个并发测试。
- 成本：非零，但通常很小；UI 明示“会消耗少量额度”。**未实测**。

#### 2.4.5 模型分工

| 用途 | 当前 | v1 | 说明 |
|---|---|---|---|
| 研究任务 | `claude_model` / CLI 默认 | 供应商的研究模型或“跟随宿主” | 需要强模型 + 工具调用 |
| 韭菜叙事 | 同一个 `claude_model` | 可独立快速模型，默认继承研究 | 只需短文本改写，数字白名单不变 |
| 研究确认单 | 同一个 `claude_model` | 可独立快速模型，默认继承研究 | 一次轻量调用 |
| WebSearch/嵌入 | 无 | 不做 | 没有场景前不加 |

---

### 2.5 E. UI 设置清单与持久化

| 选项 | 现状 | 落地方案 | 持久化 | 判断 |
|---|---|---|---|---|
| 主题：亮/暗/跟随系统 | 只有二态切换；首次默认系统，之后保存显式值；移动端无入口 | 外观分节三态；预绘制脚本；`matchMedia` 监听；跨标签同步；保留 `?theme=` | localStorage（`vos-theme-mode` + 解析后的 `data-theme`） | **做 v1** |
| 强调色 | 固定账本蓝 | 2-3 个预设（账本蓝/松绿/朱砂），只覆盖 `--color-accent`；校验亮暗对比 | localStorage `data-accent` | **做 v1（可选）** |
| 减少动效 | 只跟随系统媒体查询 | 应用内三态（跟随系统/减少/正常），`html[data-motion]` | localStorage | **做 v1** |
| 纸面纹理 | 默认噪声纹理 | 开关，关闭后 `background-image:none` | localStorage | P2 |
| 字号 | 无 | 大量 `text-[13px]` 等硬编码 px；全局字号需要 token 化或 zoom，成本高、易破版 | 暂不做 | **暂缓** |
| 密度（宽松/紧凑） | 无 | 同样依赖 px 硬编码；需要间距 token 重构 | 暂不做 | **暂缓** |
| 红涨绿跌/绿涨红跌 | 固定 A 股红涨绿跌 | 不能简单交换 `bull/bear`：当前 `bull` 也用于错误/失败，`bear` 也用于成功/健康（如 `Settings.tsx:116,121-122`、`LeekStatusCard.tsx:346`、`DataQualityPanel.tsx:90`） | 需先拆“涨跌色”和“成功/危险色”两套语义 | **暂缓**，先拆 token |
| 默认落地页 | 固定 `/` | 设置后 `/` 重定向；价值低，可能让用户困惑 | localStorage | **暂缓** |
| 侧栏默认收起 | 桌面固定 232px | 需要布局状态与移动/桌面双导航 | localStorage | **暂缓** |
| 图表配色 | 无 React 图表（echarts 在依赖中但页面未用） | 先不做 | — | **不做** |
| 日期格式 | ISO/中文混用 | 全局格式化工具；价值低 | — | **暂缓** |
| 语言 | 全中文硬编码 | 无 i18n 框架 | — | **不做** |

**交互原则**：
- 外观偏好：**即时预览，无“保存”按钮**；提供“恢复默认（跟随系统/账本蓝/跟随系统动效）”。
- 服务端设置：**分节显式保存**，保存后显示“新任务生效 / 已重排调度 / 需重启”的真实语义；绝不把本地偏好混进服务端保存。
- 危险操作：清除密钥、导入配置、启停调度，二次确认。

---

### 2.6 F. 常规投研/工作台设置项判断

| 类别 | 判断 | 说明 |
|---|---|---|
| 研究默认值（模式/交付物/并发/超时） | **做** | 直接减少每次新建研究的重复操作；并发需修复“不即时”问题 |
| 每日任务调度 | **下一批做** | 高价值但高爆炸半径；必须预览 + 校验 + 热应用 + 可回退 |
| 数据源优先级/开关 | **不做** | 免费源回退链硬编码；暴露开关会破坏质量闸门和降级逻辑；只展示来源状态 |
| 缓存大小/清理 | **暂缓** | 34MB jobs、2.2MB cache，不紧迫；先做体积可视化 |
| DB 备份/配置导出导入 | **P2** | 低成本高信任；导出配置不得含密钥 |
| 完成通知（浏览器/声音/Webhook） | **暂缓** | 单用户本地；README 已列后续；需要全局任务监听 |
| 自动续跑 | **暂缓** | 当前人工“继续研究”可用；自动续跑可能导致循环和额度消耗 |
| 诊断/关于 | **P2** | 版本、CLI/路径检查、调度状态、复制诊断；不做自动更新 |
| 用量/成本统计 | **暂缓 P2** | jobs.usage 已有 token 数据，但没有聚合；不是设置页首屏需求 |
| 快捷键 | **不做** | Web 本地应用无全局快捷键体系 |
| 语言 | **不做** | 没有 i18n 基础设施 |
| 账户/团队/云同步 | **不做** | 单用户本地 |
| MCP/WebSearch 管理 | **暂缓** | 研究 agent 已有工具；管理 UI 复杂 |
| 时区 | **只读** | 全部数据源和交易日历按 Asia/Shanghai；不要做时区选择 |
| 估值假设（折现率/永续增长率） | **不做** | 当前由 skill/prompt 决定，未参数化；不要做假配置 |

---

### 2.7 目标设置页信息架构（本轮升级的“骨架”）

#### 桌面布局

- 保留 `PageHeader`。
- 内容区改为：**左侧 180-200px 设置目录（sticky） + 右侧 760-820px 分节内容**，不再使用 7/5 的两栏表单。
- 右侧每节用统一的“分节卡片”：标题、一句说明、字段、行内校验、保存条。
- 顶部显示“有未保存更改”徽标；离开页面时提示。

#### 移动布局（<900px）

- 目录变成 `PageHeader` 下方的横向滚动 chips（当前分节高亮）。
- 所有卡片单列、全宽；输入框 `font-size >= 16px` 防止 iOS 聚焦缩放。
- 不使用 `grid-cols-12` + `col-span-5` 的残留跨列；统一 `grid-cols-1` + `min-w-0`。
- 验收必须用真实 390px 设备模拟，不能只看 Chrome 最小窗口截图。

#### 分节与字段

| 分节 | 字段 | 默认值 | 校验 | 保存/生效 |
|---|---|---|---|---|
| **AI 与模型** | 当前供应商（跟随本机 CLI / 自定义）；供应商名称、协议（v1 仅 Anthropic 兼容）、base URL、鉴权方式、API Key（只写）、研究模型、快速模型（叙事/确认单）、测试连接 | 跟随本机 CLI；研究模型空（跟随 CLI）；快速模型继承研究 | base URL 必须 http(s)；非“跟随本机”时 key 必填；模型非空；测试超时 60s；URL 不可含用户名密码 | 显式保存；新任务生效；运行中任务不受影响；密钥不回显 |
| **研究默认值** | 默认模式（快速/完整）、默认交付物、并发上限、研究超时；快速模式 45 回合/12 分钟只读说明；高级：完整模式最大回合 | 快速；文字报告+Excel+仪表盘；并发 1；超时 120 | 并发 1-4；超时 10-600；最大回合 1-200；数字为正整数 | 显式保存；新任务生效；并发在“无运行中任务”时立即生效，否则显示“当前任务结束后生效” |
| **每日任务** | 韭菜启用、时间（HH:MM）、工作日/每日、启动补跑；国家队启用、主跑时间、重试时间；时区只读；下次运行预览 | 韭菜 15:10 工作日开启、补跑开；国家队 21:30、重试 22:30 | 时间 00:00-23:59；国家队重试必须晚于主跑且早于 23:00；韭菜主跑必须在 15:50 前以保证 16:30 重试窗口；非法/多次触发/环境变量覆盖要提示 | “保存并应用”：热重排，无需重启；不立即手动运行；失败时回滚配置并显示错误 |
| **外观** | 主题（跟随系统/亮/暗）、强调色（3 预设）、减少动效、纸面纹理（P2） | 跟随系统；账本蓝；跟随系统动效；纹理开 | 只接受枚举值；暗色对比度检查 | 即时预览，localStorage；恢复默认 |
| **数据与安全** | Obsidian 库根、数据目录只读、后端端口只读、导出配置、导入配置、DB 备份、密钥存储说明 | 当前库根；端口 8770 只读 | 路径存在；导出不含密钥；导入需版本+确认 | 显式保存；库根影响新任务/新扫描；导入前自动备份 |
| **关于与诊断** | 版本、健康、CLI 路径/版本、路径检查、调度状态、最近错误、复制诊断 | — | 只读；命令 5s 超时；不含密钥 | 不保存 |

#### 统一保存语义（必须写在 UI 上）

| 类型 | 例子 | 交互 | 生效 |
|---|---|---|---|
| 本地偏好 | 主题、强调色、减少动效、纹理 | 即时预览，无保存按钮；恢复默认 | 立即，localStorage |
| 服务端即时 | 模型、超时、LLM 开关、研究默认值 | 分节显式保存；行内成功/错误 | 新任务/下一次运行 |
| 服务端有条件 | 并发上限 | 分节显式保存 | 无运行中任务时立即；否则当前任务结束后 |
| 调度 | 韭菜/国家队启停、时间、补跑 | “保存并应用”+ 二次确认 + next_run 预览 | 热重排，无需重启；失败回滚 |
| 只读 | 后端端口、时区、快速模式硬限制 | 只展示 + 说明原因 | — |
| 密钥 | API Key | 只写；显示末四位；清除需确认 | 保存后新任务 |

**硬规则**：任何字段只要不能按文案所述生效，就不允许写“即时生效”。这是本轮设置页升级的信任底线。

---

## 三、改进清单（按收益/成本与执行依赖排序）

### 1. 重构设置页为分节导航与统一卡片，修复 390px 栏宽坏版（P0，M）

**用户影响**
- 每次改设置都会遇到：单页长表单、只有一个总保存按钮、没有分节；新增 AI/调度/外观后会更长。
- 移动端 390px 下右栏只有 103px，路径检查与安全提示逐字换行，基本不可读。发生频率：每次在手机上打开设置。
- 量化：右侧分节 103px vs 左侧 343px；桌面内容仅约 700px 高却占 2600px 截图，信息密度失衡。

**证据**
- `VR\frontend\src\pages\Settings.tsx:99-250` 单页结构；`:131-132` 12 列网格；`:226` 右侧 `col-span-5 max-[900px]:col-span-1`；左侧 `col-span-7` 缺少移动端 `col-span-1`。
- CDP 实测：390px 下 `section.col-span-5` 宽 103px；`docWidth=390`，无横向溢出但比例坏掉。
- 截图：`%TEMP%\vos-settings-review\settings-1440-light.png`、`settings-1440-dark.png`、`settings-390-cdp.png`。
- 保存语义问题：`Settings.tsx:104-124` 单一保存 + “即时生效”文案与后端实际不一致（见 2.1.2）。

**建议改动范围**
- `frontend/src/pages/Settings.tsx` 拆为 `SettingsLayout` + `SettingsNav` + 分节组件（AI、研究默认值、每日任务、外观、数据与安全、关于与诊断）。
- 新增 `frontend/src/components/settings/SettingsCard.tsx`、`Field.tsx`、`SaveBar.tsx`，统一标签/帮助文本/错误/脏状态。
- 桌面用 `lg:grid-cols-[200px_1fr]` 或明确 12 列 + 所有子项移动端 `col-span-1`；移动端 chips。
- 第一阶段不改后端 API；先承载现有字段 + 新分节占位（不要放空功能）。

**工作量**：M（约 1-1.5 天，含 390/1440 截图回归）。

**风险与回退**
- 风险：大段 JSX 重构导致字段丢失或保存 payload 变化；移动端导航与 PageHeader 叠层。
- 回退：保持原有字段名与 PUT payload；组件化可单独回退；不改 API。
- 不引入新 UI 依赖。

**验收标准**
- Given 390px 视口，When 打开设置，Then 每个分节宽度不小于 300px，路径检查/安全提示不再逐字换行，无横向滚动。
- Given 1440px，Then 左侧目录可见且当前分节高亮，右侧卡片不超过 820px。
- Given 修改任一现有字段并保存，Then PUT payload 字段与原实现一致，成功/失败提示出现在对应分节。
- Given 切换分节，Then 不丢失未保存字段（或明确提示未保存）。
- Given 构建，Then `npm.cmd run build` 通过，包体积无异常增长。

**独立验证步骤**
1. 备份 `backend\data\config.json` 后启动构建版前端。
2. 用 CDP 设备模拟 390px，执行 `document.documentElement.scrollWidth` 与各分节 `getBoundingClientRect().width`，确认右栏 >=300px。
3. 截 1440/390 亮暗四张图，检查目录、保存提示、错误态。
4. 在设置页改一个无害字段（如并发 1）保存，抓 PUT payload，确认字段完整；结束后恢复 config。
5. 运行 `npm.cmd run build` 与现有前端测试。

---

### 2. 外观与界面偏好 v1：主题三态、强调色、减少动效（P1，S/M）

**用户影响**
- 现在只有侧栏二态昼夜切换；移动端顶栏没有主题入口；一旦切换过，就失去“跟随系统”；没有强调色/动效偏好。用户明确要求“一些 UI 设置”。
- 频率：每次换环境/夜间使用；移动端用户无法在页面内切主题。

**证据**
- `frontend\index.html:8-19`：URL > `vos-theme` > 系统；保存值只能是 light/dark，没有 system。
- `Sidebar.tsx:41-53`：二态 toggle，写 `vos-theme`；`:145-171` 移动端顶栏没有主题按钮。
- `index.css:3-39` token 系统；`:91-98,162-172` 已有 `prefers-reduced-motion`。
- `frontend\DESIGN.md`“夜账本”明确三态意图；ajiang.me 主题选择器提供可参考的三态/系统监听/跨标签/ARIA 做法。

**建议改动范围**
- 新增 `frontend/src/lib/prefs.ts`（读取/写入/迁移/系统监听）与 `usePreferences` hook。
- `frontend/index.html` 预绘制脚本支持 `vos-theme-mode=system|light|dark`，解析为 `data-theme`；保留 `?theme=` 强制参数。
- `Settings.tsx` 外观分节：主题三态 radio、强调色 3 预设、减少动效三态、恢复默认。
- `Sidebar.tsx` 快捷切换保留，但与新偏好同步；移动端顶栏增加主题快捷入口。
- `index.css` 增加 `html[data-accent=...]` 与 `html[data-motion=reduce]` 覆盖；不新增依赖。

**工作量**：S/M（约 0.5-1 天）。

**风险与回退**
- 风险：首屏闪白/闪黑；暗色对比度；旧 `vos-theme` 迁移；系统变化监听重复绑定。
- 回退：清除 localStorage 即回默认；保留 URL 强制参数；CSS 覆盖可单独移除。
- 不做自由颜色选择器、字号、密度、涨跌色翻转。

**验收标准**
- Given 选择“跟随系统”，When 操作系统切换亮/暗，Then 页面无刷新跟随变化。
- Given 选择亮/暗，Then 立即生效，刷新后保持；`?theme=dark` 仍能强制。
- Given 移动端 390px，Then 外观分节可操作且无溢出。
- Given 点击“恢复默认”，Then 回到跟随系统 + 账本蓝 + 跟随系统动效。
- Given 暗色截图，Then 输入框、按钮、错误/成功提示对比度可读，无破版。

**独立验证步骤**
1. CDP `Emulation.setEmulatedMedia` 切换 `prefers-color-scheme`，观察 system 模式是否跟随。
2. 修改 localStorage 后刷新，确认无闪烁（截图首帧）。
3. 截 1440/390 亮暗图，检查输入框/按钮/错误提示。
4. 检查 `docs/DESIGN.md` 的 token 未被破坏；`npm.cmd run build` 通过。

---

### 3. AI 供应商配置 v1：Anthropic 兼容直连、密钥掩码、测试连接、研究/叙事模型分工（P0，L）

**用户影响**
- 现在只能填一个 `claude_model` 文本，实际使用哪个服务商取决于宿主环境变量；要换 DeepSeek/Kimi/GLM 只能改进程环境并重启；没有连接测试，错了只能等研究任务失败（已有“未找到 Claude CLI”失败任务）。
- 研究与叙事/确认单共用一个模型；无法用便宜模型做文案/确认单。
- 频率：每次换模型/服务商、每次额度/401/模型名错误；这是用户本轮点名的核心需求。

**证据**
- `Settings.tsx:133-150`：只有研究模型文本 + CLI 命令；无供应商/base URL/密钥/测试。
- `agent_cli.py:16-22`：继承整个 `os.environ`；`:37-70` 用 `claude_model`。`agent_runner.py:152-158` 只传 `--model`。
- `narrative_llm.py:297`、`intake.py:117` 共用 `run_claude_p`，没有快速模型参数。
- 当前 `config.json` 无密钥；环境变量同时存在 `ANTHROPIC_API_KEY` 与 `ANTHROPIC_AUTH_TOKEN`，Kimi 官方明确警告二者冲突；`CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST=1` 也可能影响模型覆盖，**未验证**。
- 失败任务 `5a72ff3e6a12`：`未找到 Claude CLI：claude`。
- 官方兼容性：DeepSeek、Kimi、Z.AI 均文档支持 Claude Code 的 Anthropic 端点。

**建议改动范围**
- 新增 `backend/app/services/ai_providers.py`：provider 元数据（不含 key）、`secrets.json` 读写、env 清洗与构造、模型解析。
- 新增 `backend/app/routers/ai.py`（或并入 system）：`GET /api/ai/providers`、`POST /api/ai/providers`、`DELETE /api/ai/providers/{id}`、`POST /api/ai/test`。
- `agent_cli.py`：`claude_env()` 支持按 provider 生成干净 env；剥离冲突的 `ANTHROPIC_*`/`CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`，只保留选中的鉴权方式。
- `agent_runner.py` / `research_jobs.py`：研究任务使用 provider 的研究模型；job params 记录非敏感 `ai_provider`/`ai_model` 便于审计。
- `narrative_llm.py` / `intake.py`：支持传入快速模型；默认继承研究模型。
- `Settings.tsx` AI 分节：供应商卡片、只写密钥、测试按钮、研究/快速模型、保存语义“新任务生效”。
- `frontend/src/lib/api.ts` 增加类型；不引入重型 UI 库。

**工作量**：L（约 2-3 天，含 env 冲突、测试、UI、回归测试）。

**风险与回退**
- 风险：宿主 env 与 provider env 冲突导致 401 或模型被覆盖；密钥泄漏到日志/GET；测试消耗额度；模型 ID 变化；Windows 文件权限。
- 回退：默认“跟随本机 CLI”保持旧路径；新增功能用 `ai_providers_enabled` 开关；删除 `secrets.json` 即清除；provider 配置独立于 `claude_cmd`。
- 不做 OpenAI 兼容/本地模型/自动回退，避免把风险叠加。

**验收标准**
- Given 保存一个 provider 并设置密钥，When GET `/api/ai/providers`，Then 不返回明文，只返回 `has_key=true` 与末四位。
- Given 点击测试连接，When provider 正常，Then 返回 ok + 延迟；When 401/404/超时，Then 返回可操作错误分类，且不写入 config/secrets。
- Given 选择 provider 启动研究，Then job params 记录 provider/model；事件流不出现密钥；研究使用对应 base URL/model。
- Given 研究模型与快速模型不同，Then 叙事/确认单走快速模型，研究走研究模型。
- Given 切回“跟随本机 CLI”，Then 原研究与叙事路径与当前行为一致。

**独立验证步骤**
1. GET providers，确认无 `sk-` 明文；`grep -R "sk-" backend/data backend/*.log` 只应看到测试占位，不应有真实 key。
2. 用“跟随本机 CLI”测一次，确认 ok；用本地关闭端口作为 base URL 测失败，确认超时/网络错误分类且无写入。
3. 用一个真实 provider key（用户授权，不写入报告）测成功；记录 latency 与模型；测试后清除 key。
4. 启动一个 mock/低成本研究任务，检查 job params 与事件流；确认 provider/model 标签正确。
5. 切回跟随本机，跑一次既有测试（不触发真实研究可用 mock）。

---

### 4. 研究默认值与“并发即时生效”修复（P1，S/M）

**用户影响**
- 新建研究永远默认快速 + 三个交付物；用户偏好在页面上无法保存，每次都要改。
- 并发上限保存后并不立即生效（首次研究后缓存 semaphore），与页面文案冲突；频率：每次调整并发/默认模式。

**证据**
- `ResearchNew.tsx:101-102`：`mode` 初始 `quick`，交付物初始 `QUICK_DELIVERABLES`。
- `research_jobs.py:44-53`：`_sem` 只初始化一次；`config.py:109-116` 保存时未重置。
- `Settings.tsx:120-124`：成功文案称并发即时生效。
- `research_jobs.py:31-33`：快速 45 回合/12 分钟硬编码；`:256-262` 完整模式无最大回合。

**建议改动范围**
- `config.py` 新增 `default_research_mode`、`default_deliverables`；`research_jobs.py` 增加并发重建函数（仅当无运行中任务；否则延迟到结束）。
- `system.py` 返回新字段；`ResearchNew.tsx` 从 GET settings 初始化（失败回退当前硬编码）。
- `Settings.tsx` 研究默认值分节；保存后显示“新任务生效”；并发显示“当前任务结束后生效”或“已生效”。
- 快速模式参数保持只读；完整模式最大回合作为高级项（可选 P2）。

**工作量**：S/M（约 0.5-1 天）。

**风险与回退**
- 风险：动态调整 semaphore 可能导致并发超限或旧任务阻塞；默认值影响用户预期。
- 回退：新字段默认值与当前硬编码一致；并发重建可关闭，退回“重启生效”文案。
- 不自动续跑、不发通知。

**验收标准**
- Given 设置默认完整 + PDF，When 打开新建研究，Then 默认选中完整模式与四个交付物。
- Given 首次研究后把并发 1 改为 2，When 无运行中任务，Then 下一次创建两个任务可并行；When 有运行中任务，Then UI 明确“结束后生效”。
- Given 修改默认值，Then GET settings 返回并持久化；刷新后仍生效。
- Given 不修改默认值，Then 新建研究行为与当前一致。

**独立验证步骤**
1. 备份 config，设置默认完整 + PDF，GET settings 与打开 `/research` 检查默认选中；恢复 config。
2. 用单元测试或 mock 验证 semaphore 重建逻辑；不要在验收中触发真实高成本研究。
3. 检查设置页文案与实际生效时机一致。

---

### 5. 每日任务调度可编辑：时间选择 + next_run 预览 + 热应用（P1，M）

**用户影响**
- 现在改韭菜时间要编辑 `config.json` + 重启；国家队调度在设置页完全不可见；用户要求“常规投研软件选项”，这是最直接的日常运维项。
- 频率低但 stakes 高：每个交易日自动任务；一次误配会影响当天报告。

**证据**
- `Settings.tsx:175-194` 只读；`SettingsPayload` 未包含 national 字段（`:7-19`）；API 实际返回（`system.py:36-50`）。
- `main.py:28-42` 调度只在启动时构造；`leek/scheduler.py:247-274`、`national_team/scheduler.py:210-248` 没有 reschedule 接口。
- `config.py:67-87` national 可被环境变量覆盖；`scripts/start.ps1:14` 硬编码端口与本项无关但说明启动配置分散。
- 上一轮明确“调度设置后续版本”（`docs/product-loop/20261209-175321/04-feedback.md:15,42`）。

**建议改动范围**
- UI：时间选择器（HH:MM）+ 工作日/每日；显示派生的 cron 与未来 3 次运行；高级折叠原始 cron；韭菜/国家队分开卡片。
- 后端：`PUT /api/settings` 增加白名单与范围校验；`POST /api/system/schedule/apply`（或保存时自动）调用 `leek_scheduler.reschedule()` / `national_team_scheduler.reschedule()`。
- 调度器增加 `reschedule_settings()`：已启用则替换 job trigger；禁用则 stop；启用但未运行则 start；保留 `max_instances=1`。
- 校验：时间格式、重试晚于主跑、韭菜主跑 <15:50 以保证 16:30 重试窗口、国家队重试 <23:00；环境变量覆盖时显示 badge 并禁止“假保存”。
- 不做“立即运行”按钮；不在本分节触发真实任务。

**工作量**：M（约 1-1.5 天）。

**风险与回退**
- 风险：误触发/重复触发；APScheduler 替换时与运行中任务竞争；环境变量覆盖导致 UI 保存无效；配置与调度器不一致。
- 回退：保留只读模式开关；保存前自动备份 config；reschedule 失败则回滚配置并显示“需重启”；不改交易日历/重试窗口常量。
- 不在本轮同时改重试机制。

**验收标准**
- Given 把韭菜时间 15:10 改为 15:20 并保存，Then `/api/system/leek-scheduler.next_run` 变为下一个工作日 15:20，无需重启。
- Given 关闭韭菜调度，Then 无 next_run 且不会触发；重新开启恢复。
- Given 输入 25:00 或重试早于主跑，Then 前端/后端均拒绝并显示字段错误。
- Given 设置 `NATIONAL_TEAM_CRON` 环境变量，Then 设置页显示“被环境变量覆盖”，保存提示不会假装生效。
- Given 390px，Then 调度分节可操作且无溢出。

**独立验证步骤**
1. 备份 config；通过 API 改时间，GET next_run；再改回；不等到触发。
2. 禁用/启用，查 `/api/system/leek-scheduler` 与 `/api/national-team/status`。
3. 尝试非法 cron/时间，检查 4xx 与字段错误。
4. 用环境变量启动一个临时进程（不重启主服务）验证覆盖 badge；或 mock `_env_override`。
5. 确认 `config.json` 持久化，调度器日志显示 reschedule。

---

### 6. 关于与诊断只读面板（P2，S）

**用户影响**
- 现在出现“CLI 找不到/模型错/路径不对”只能看任务错误或翻日志；路径检查只在设置右栏，CLI/模型/调度没有统一诊断。频率：升级、换机、失败排查。
- 旧 backlog 已列“引擎 doctor/成本耗时”（`04-feedback.md:42`）。

**证据**
- `Settings.tsx:226-241` 只有 4 项路径检查；`Sidebar.tsx:132-141` 只有 health/version。
- `system.py:26-28` health 有版本/时间；无 doctor/diagnostics。
- 失败任务与国家队 stale 说明需要可操作诊断。
- 数据/日志路径：`backend\server*.log`、`backend\data\*`。

**建议改动范围**
- `GET /api/system/diagnostics`（只读）：版本、health、Python/Node/Chrome/Claude 路径与 `--version`（5s 超时）、路径检查、调度器状态/next_run、最近任务错误摘要；不返回环境变量值/密钥。
- `Settings.tsx` 关于与诊断分节：状态表 + “复制诊断 JSON”按钮。
- 不做日志下载、自动更新检查、模型真实调用（模型测试放 AI 分节）。

**工作量**：S（约 0.5 天）。

**风险与回退**
- 风险：`claude --version` 卡住；诊断 JSON 泄露路径（可接受，单用户本地）；命令执行权限。
- 回退：只读端点可移除；命令超时降级为“未知”；不写文件。

**验收标准**
- Given 打开诊断，Then 显示版本、CLI 路径、路径检查、调度 next_run、最近错误摘要。
- Given CLI 不存在，Then 显示可操作错误，不阻塞其它检查。
- Given 复制诊断，Then JSON 不含 API Key/token/环境变量值。
- Given CLI 卡住，Then 5s 后返回超时状态，页面不挂起。

**独立验证步骤**
1. `curl /api/system/diagnostics`，检查字段与耗时。
2. 检查 JSON 中无 `sk-`/token/账号。
3. 临时用错误 `claude_cmd`（副本配置）验证错误分支；不要改主配置。
4. 页面截图 1440/390。

---

### 7. 数据与配置：导出/导入、数据库备份、体积可见（P2，M）

**用户影响**
- 更换 AI 供应商/批量改设置前没有备份；配置只能手改 JSON；DB/jobs 体积不可见。频率低，但恢复成本高。
- Cherry Studio 的惯例是“改核心配置前先备份”；当前没有入口。

**证据**
- `backend\data\config.json` 116KB DB、34MB jobs、2.2MB cache、583KB national_team；`backend/data/` 已 gitignore。
- 无 export/import/backup API；`system.py` 只有 settings GET/PUT。
- `save_settings` 无版本号/导入校验。

**建议改动范围**
- `GET /api/system/config/export`：导出 config（无密钥、无 provider secrets）。
- `POST /api/system/config/import`：预览 + 确认 + schema 校验 + 自动备份；导入不包含密钥。
- `GET /api/system/db/backup`：用 SQLite backup API 生成一致性副本（临时文件），返回下载；不直接复制 WAL 文件。
- 设置页显示数据目录体积（只读）；清理缓存/删除旧任务不做。
- 导入/备份按钮都要二次确认；不做自动定时备份/云同步。

**工作量**：M（约 1 天）。

**风险与回退**
- 风险：导入覆盖错误配置；DB 备份与运行中写入不一致；备份文件包含敏感路径。
- 回退：导入前自动备份原 config；非法导入拒绝；备份只读；不做删除。
- 不导出 secrets/key。

**验收标准**
- Given 导出配置，Then JSON 可解析、无密钥、字段与 GET settings 一致。
- Given 导入非法 JSON/未知字段，Then 4xx 拒绝，原配置不变。
- Given 导入合法配置，Then 先备份、再应用、返回新配置；调度器是否重排需明确。
- Given 下载 DB 备份，Then `sqlite3 integrity_check` 为 ok，且可打开。
- Given 查看数据分节，Then 展示的大小与实际 `du` 一致。

**独立验证步骤**
1. 下载导出 JSON，`jq` 解析，检索 `key/token` 无明文。
2. 用临时副本测试导入成功/失败；检查备份文件生成。
3. 下载 DB 备份，运行 `PRAGMA integrity_check`。
4. 对比 `du -sh` 与页面显示；不要删除任何数据。

---

## 四、本轮不建议做（含原因）

1. **LiteLLM / Claude Code Router 集成、OpenAI 兼容直连、Ollama/LM Studio 本地模型**：Claude Code 走 Anthropic Messages；这些需要代理转换。v1 若同时做，会把“供应商配置”变成“网关运维”，风险和测试面翻倍。v2 再评估；v1 的自定义 Anthropic base URL 已给高级用户留口。
2. **多供应商自动回退**：需要路由/重试链；当前 CLI 的 `fallbackModel` 也未接入。静默回退会掩盖额度/模型错误，与研究可信度冲突。
3. **temperature / 上下文窗口 / 嵌入参数**：CLI 没有 temperature 参数；暴露就是假配置。上下文窗口仅在有网关时才有意义。
4. **字号、密度、侧栏收起、默认落地页、日期格式**：当前大量 `text-[13px]` / px 硬编码，全局缩放需要 token 重构或 zoom，容易破版；收益低于成本。先做主题三态/强调色/减少动效。
5. **红涨绿跌/绿涨红跌全局翻转**：`bull` 当前既表示涨/好也用于错误，`bear` 既表示跌/好也用于成功/健康（`Settings.tsx:116,121-122`、`LeekStatusCard.tsx:346`、`DataQualityPanel.tsx:90`）。直接交换会把错误/成功语义一起反转；必须先拆“涨跌色”和“危险/成功色”两套 token。
6. **完成通知、自动续跑**：通知需要全局任务监听与浏览器权限；自动续跑可能在额度/限流时循环消耗。README 已列后续；当前人工“继续研究”足够。
7. **数据源优先级/开关 UI**：fetch 回退链和质量闸门是硬编码的；用户随手关闭 EM/新浪可能让报告降级或失败。只展示来源状态，不给开关。
8. **账户/登录/RBAC/云同步/WebDAV/S3**：单用户本地工作台，没有多用户需求；引入账户只会增加攻击面和维护成本。
9. **MCP/WebSearch 管理 UI**：研究 agent 已通过 Claude Code 使用工具；管理 MCP 需要理解隔离的 `CLAUDE_CONFIG_DIR` 和权限，复杂度高，收益暂不明确。
10. **自动更新检查**：本地构建应用，没有发布通道/版本源；“关于”显示版本即可。
11. **数据库备份定时化/缓存清理**：当前 34MB jobs、2.2MB cache，不紧迫；先做手动备份与体积可见，不做自动删除。
12. **全站移动端重构**：本轮只保证设置页 390px 可用；其它页面上一轮已验收。

---

## 五、依赖与前置条件

1. **Claude CLI 认证来源**：环境变量名称已确认存在（`ANTHROPIC_API_KEY`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`、`ANTHROPIC_MODEL` 等），但确切认证来源（env / CLI 登录 / 凭据管理器）**未验证**。AI 供应商 v1 必须先在当前机器验证“干净 env + 指定 base URL/model”能跑通。
2. **宿主环境冲突**：`CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST=1` 和同时存在的 `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` 可能覆盖或冲突；Kimi 官方明确警告不要同时保留两种鉴权。实现时必须逐 run 构造 env，不能直接继承。
3. **密钥存储权限**：`backend/data/` 已 gitignore，但 Windows ACL 需确认；`secrets.json` 不应被同步/备份到公开位置。无需数据库迁移。
4. **网络与额度**：DeepSeek/Kimi/Z.AI 端点是否可达、测试连接 token 成本、模型 ID 是否仍有效，均**未实测**；官方文档会变化，模型名应允许自由输入/预设更新。
5. **调度热重排**：APScheduler 3.x 进程内调度；无需重启即可替换 trigger，但要处理“运行中任务 + 禁用/启用 + 环境变量覆盖”。所有调度改动必须“保存并应用”可回退。
6. **构建与重启**：前端 `npm.cmd run build`；后端代码改动需用户重启 uvicorn。PM 本轮不重启；执行/验收阶段由执行层按用户授权重启。
7. **测试数据**：设置写操作会改 `config.json`；独立验收先备份，测完恢复。不要用真实研究任务验证并发/默认值，优先单元测试/mock。
8. **现有改动**：82 项未提交改动，涉及 Settings/System/调度等；执行时不要回滚，按文件分批提交（本轮不提交）。
9. **浏览器通知/权限**：若未来做通知，localhost 是安全上下文；本轮不做，无需前置。
10. **时区/交易日历**：固定 Asia/Shanghai；本轮不做时区设置，避免与数据源/交易日历冲突。

---

## 六、推荐执行批次

### 批次 A（本轮先做，约 1-1.5 天）
1. **改进项 1：设置页信息架构 + 390px 修复**
2. **改进项 2：外观与界面偏好 v1**

**为什么先做**
- 两者都是前端为主、无密钥/调度风险，收益/成本最高；先把页面骨架修好，后续 AI/调度卡片才有地方放。
- 390px 右栏 103px 是现网可见缺陷，先修能立刻提升信任。
- 外观偏好直接回应用户“UI 设置”诉求，且不引入新依赖。

### 批次 B（本轮第二批，约 2-3 天）
1. **改进项 3：AI 供应商 v1 + 测试连接 + 研究/叙事模型分工**
2. **改进项 4：研究默认值 + 并发即时生效修复**

**为什么**
- AI 是用户核心诉求，但依赖干净的 env/密钥/测试；单独一批便于独立验收。
- 研究默认值/并发修复成本低，和 AI 模型选择同属“研究引擎”，放一起减少来回。
- 验收只用一次极小测试调用或 mock，不触发真实高成本研究。

### 下一轮（不建议本轮夹带）
1. **改进项 5：调度可编辑 + 热应用**：爆炸半径是每个交易日自动任务，必须单独测试窗口和回滚方案。
2. **改进项 6：关于与诊断**：可在调度/AI 之后做，帮助排障。
3. **改进项 7：配置导出/DB 备份**：在 AI/调度写入更多状态后做更有价值。

**如果本轮只能做 1 项**：先做改进项 1（IA + 390px）。它半天到一天，立刻消除现网移动端坏版，并为所有后续设置项提供承载结构。
**如果能做 2 项**：改进项 1 + 2（IA + 外观）。AI v1 必须紧随其后作为批次 B，不能跳过 IA 直接往单页里堆 AI 表单。

---

## 七、证据索引与外部来源

### 7.1 代码与运行证据

| 主题 | 路径:行 / 值 |
|---|---|
| 设置页字段与保存 | `VR\frontend\src\pages\Settings.tsx:21-39,65-80,104-124,131-248` |
| 移动端栏宽 bug | `Settings.tsx:131-132,226`；CDP 实测右栏 103px |
| 主题预绘制 | `VR\frontend\index.html:8-19` |
| 侧栏主题/移动导航 | `VR\frontend\src\components\Sidebar.tsx:41-53,145-171` |
| 设计 token | `VR\frontend\src\index.css:3-39,91-98,162-172` |
| 设置 API | `VR\backend\app\routers\system.py:36-61,64-71` |
| 配置字段/保存/环境覆盖 | `VR\backend\app\config.py:19-35,67-87,90-116` |
| 调度启动/状态 | `VR\backend\app\services\leek\scheduler.py:247-274,291-350`；`national_team\scheduler.py:210-248,261-296` |
| 研究引擎 argv/env | `VR\backend\app\services\agent_cli.py:16-22,37-70`；`agent_runner.py:137-159,181` |
| 并发缓存 | `VR\backend\app\services\research_jobs.py:44-53,256-262` |
| 研究与 LLM 共用模型 | `agent_cli.py:50`；`narrative_llm.py:297`；`intake.py:117` |
| 快速模式硬编码 | `research_jobs.py:31-33` |
| 新建研究默认值 | `VR\frontend\src\pages\ResearchNew.tsx:101-102,532-573` |
| 端口无效果 | `config.py:35`；`main.py:47-57`；`scripts\start.ps1:14` |
| 设置测试覆盖 | `VR\backend\tests\test_api_smoke.py:21-25` |
| 上一轮调度只读决定 | `VR\docs\product-loop\20261209-175321\04-feedback.md:15,42`；`03-test-report.md:17-35` |

### 7.2 运行数据（21:00 只读）

- `/api/settings`：返回 national 字段；`claude_model` 空；`leek_cron=10 15 * * 1-5`；`backend_port=8770`；无密钥字段。
- `/api/system/leek-scheduler`：`scheduler_running=true`，next `2026-12-10T15:10+08:00`；`last_auto_run=null`；`last_manual_run` 12-09 20:32，24 秒，成功；quality `critical_ok=true`，LLM used 16 字段。
- `/api/national-team/status`：next `2026-12-09T21:30+08:00`，retry `22:30`，`retry_pending=true`；最近运行 19:44-19:46，155 秒，`degraded`，份额日 12-08、价格日 12-09，`stale=true`，`full_net=null`。
- `/api/research/jobs`：4 条；美的快速 4 分钟、茅台完整 28 分钟、苹果快速约 40 秒；失败任务因“未找到 Claude CLI”。
- 数据体积：`backend\data\jobs` 34MB、`cache` 2.2MB、`national_team` 583KB、`valuationos.db` 116KB。
- 截图：`C:\Users\Administrator\AppData\Local\Temp\vos-settings-review\settings-1440-light.png`、`settings-1440-dark.png`、`settings-390-cdp.png`。

### 7.3 外部来源

- [ajiang.me 首页](https://ajiang.me/)（主题三态/系统跟随/跨标签行为的可观察实现）
- [ajiang.me 工具箱](https://ajiang.me/toolbox/)
- [我收藏的 11 个 Vibe Coding UI 网站](https://ajiang.me/toolbox/vibe-coding-ui/)
- [design-taste-frontend 目录页](https://ajiang.me/toolbox/design-taste-frontend/)
- [UI UX Pro Max 目录页](https://ajiang.me/toolbox/ui-ux-pro-max/)
- [Cherry Studio 软件设置](https://docs.cherryai.com.cn/docs/zhong-wen-fan-ti/pre-basic/settings)
- [Chatbox 界面与设置](https://chatboxai.app/zh-TW/guide/getting-started/interface-overview)
- [Open WebUI 环境配置/ConfigVar](https://docs.openwebui.com/reference/env-configuration/)
- [Claude Code Settings](https://code.claude.com/docs/en/settings)
- [Claude Code Environment Variables](https://code.claude.com/docs/en/env-vars)
- [LiteLLM Proxy Configs](https://docs.litellm.ai/docs/proxy/configs)
- [DeepSeek Anthropic API](https://api-docs.deepseek.com/guides/anthropic_api)
- [Kimi Claude Code 指南](https://platform.kimi.com/docs/guide/claude-code-kimi)
- [Z.AI Claude Code 指南](https://docs.z.ai/devpack/tool/claude)

---

**一句话交付建议**：本轮先做“分节导航 + 移动端修复 + 外观三态”（批次 A），紧随其后做“AI 供应商 v1 + 研究默认值/并发修复”（批次 B）；调度编辑、诊断、数据备份留到下一轮，避免在自动任务和安全密钥两处同时引入高风险改动。