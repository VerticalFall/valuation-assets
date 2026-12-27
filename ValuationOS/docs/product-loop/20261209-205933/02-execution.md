# 本轮执行记录（设置升级，2026-12-09）

> 用户确认：批次 A+B（第 1-4 项）+ 两套只读调度；AI 仅 Anthropic 兼容 v1；UI 主题三态+强调色+减少动效。
> 基线：82 项未提交改动；不提交、不推送、不回滚。

## D1 · 后端：AI 供应商/设置校验/研究默认/并发（完成）

执行代理 `exec-settings-backend`（a7368df7b128f6bce）。

### 新增
- `backend/app/services/ai_providers.py`：provider 元数据 `data/ai_providers.json` 与密钥 `data/secrets.json` 分离；local 内置不可删除；DeepSeek/Kimi/Z.AI/自定义模板；掩码 `has_key/key_hint`；空 key 不覆盖、`clear_key` 清除；Windows `icacls` 尽力收紧。
- `backend/app/routers/ai.py`：GET/POST `/api/ai/providers`、DELETE、`POST /api/ai/test`（`claude -p --max-turns 1`，60s，错误分类 cli_not_found/unauthorized/not_found/timeout/network/unknown；不落盘/不回显 key）。
- `backend/tests/test_ai_providers.py`、`test_settings_api.py`（32 个新测试）。

### 修改
- `config.py`：`default_research_mode="quick"`、`default_deliverables=["文字报告","Excel 模型","图表仪表盘"]`、`ai_provider="local"`、`fast_model=""`。
- `routers/system.py`：PUT 字段级校验+原子写入；GET 增加默认值/ai_provider/fast_model/并发生效状态/只读 `national_team`（enabled/cron/retry_cron/env_overridden/editable=false）；旧字段兼容。
- `agent_cli.py`：`claude_env(provider)` 本地继承；自定义 provider 清洗 `ANTHROPIC_*` 与 `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`，按 auth_mode 只设一种鉴权；`run_claude_p(provider_id, model, purpose)`。
- `agent_runner.py`：ProcessJob 记录/使用 provider env 与模型。
- `research_jobs.py`：动态 `_ConcurrencyGate`、`rebuild_semaphore`、`semaphore_state`；任务 params 记录非敏感 ai_provider/ai_model；缺省模式/交付物沿用 settings。
- `intake.py`、`leek/narrative_llm.py`：确认单/叙事走快速模型（provider.fast_model → settings.fast_model → 研究模型）。
- `main.py`：注册 ai 路由。

### 验证
- `pytest -q`：**214 passed**（182+32）。
- 后端重启：父 24340、监听 PID **13744**；health ok。
- GET settings 新字段齐全；GET ai providers 仅 local、无密钥；PUT 非法值 400 且 config SHA-256 零写入；AI test 不存在 provider 404、本地关闭端口分类 timeout（60s），无 secrets 文件生成；两套调度 next_run 未变。
- 未使用宿主真实 key、未触发研究/韭菜/国家队运行；密钥未进 config/日志/GET。

### 遗留
- 关闭端口的测试连接会被 CLI 重试到 60s 归为 timeout（可操作但显示较慢）。
- 自定义 provider 成功路径未用真实 key 实测；需用户首次填 key 后验证。
- secrets ACL 为尽力而为。

## D2 · 前端：设置 IA/AI/外观/只读调度（完成）

执行代理 `exec-settings-frontend`（a6d13f5bf37cb6cf0）。

### 新增
- `components/settings/{SettingsCard,Field,SaveBar,SectionNav,AiModelsSection,ResearchDefaultsSection,DailyTasksSection,NationalTeamStatusCard,AppearanceSection,DataSecuritySection}.tsx`。
- `lib/prefs.ts`（主题三态/强调色/减少动效、迁移旧 `vos-theme`、跨标签、系统监听）、`lib/research.ts`（与后端一致的默认值/快速模式常量）。

### 修改
- `Settings.tsx`：五节（AI 与模型 / 研究默认值 / 每日任务只读 / 外观 / 数据与安全）；桌面 190px sticky 目录 + 820px 卡片；移动横向 chips；分节显式保存，本地偏好即时预览。
- `index.html`：首屏前应用 theme/accent/motion；`?theme=` 仅强制显示。
- `index.css`：accent 3 预设、`data-motion` 减少动效；暗色对比。
- `Sidebar.tsx`：桌面快捷切换与新偏好同步；移动顶栏三态循环入口。
- `ResearchNew.tsx`：未手动改过时套用 `default_research_mode/default_deliverables`，失败回退原逻辑。
- `lib/api.ts` 类型扩展。

### 验证
- `npm.cmd run build` 成功：`index-ZQEDcJoj.js` 592.87 kB / gzip 192.91、`index-DaCegQpV.css` 43.99 kB。
- CDP 390：6 张设置卡均 **358px**（修复前 103px），输入 16px，无溢出；1440 目录/820px 卡片正常。
- 主题 system 跟随、light/dark 持久化、`?theme=` 强制不持久、旧键迁移、跨标签；强调色对比 5.27–8.66；减少动效生效。
- AI：模板预填、掩码、留空不覆盖、测试中互斥、unauthorized 中文建议（Fetch mock，未真实测）；无明文 key。
- 研究默认值 full+PDF+121 保存/读取，`/research` 默认跟随；已恢复 quick/3 交付物/120，config SHA-256 与 mtime 恢复。
- 只读调度两卡，`#settings-tasks` 内 0 个 input/select/textarea/button；数据安全端口只读。
- 回归 6 页 1440/390 无 console/network 错误、无溢出；未触发研究/调度；未提交。

### 遗留
- 真实 provider 成功测试未做（无用户 key）；并发 pending 文案未用真实运行中任务验证。
- 未实现“全局未保存徽标/离开提示”（不在本轮清单）。
- `?theme=` 语义从“强制并持久化”改为“仅强制显示”。

### 备注
- 21:37 检查：国家队 21:30 自动任务已结束，next 12-10 21:30，last_status degraded，份额日 12-08/价格日 12-09；设置/研究/韭菜未受本轮前端改动影响。
