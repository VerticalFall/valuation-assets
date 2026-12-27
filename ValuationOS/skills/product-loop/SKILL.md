---
name: valuationos-product-loop
description: 估值工坊产品迭代回路。当用户要求“产品评审 / 产品经理分析 / 系统改进清单 / 执行优化 / 测试验收 / 产品反馈 / 下一轮迭代”时使用：先用只读的产品经理子代理产出带证据的改进清单，用户确认后由执行子代理改代码，独立测试经理验收，最后输出产品反馈。适用于 ValuationOS。
---

# 估值工坊 · 三角色产品迭代回路

把一次系统改进拆成三个独立角色，**先评审、后执行、再独立验收**，避免既当运动员又当裁判。

- 产品经理（PM）：只读分析，产出可验收的改进清单。
- 执行 Agent：只做用户批准的条目，最小改动。
- 测试经理：独立验收，只报告不修复。
- 主代理：编排、落盘产物、向你确认，并在最后给出产品反馈。

项目根：`C:\Users\Administrator\Desktop\valuation-assets\ValuationOS`
Vault 根：`C:\Users\Administrator\Desktop\valuation-assets`
服务：http://127.0.0.1:8770（FastAPI + 构建后的前端）

## 使用前检查（主代理执行）

1. 读取上一次回路记录（若存在）：`ValuationOS\docs\product-loop\` 下最近的目录，带上未完成项，避免重复提方案。
2. 检查 `git status --short`：记录已有未提交改动，作为本轮基线；**绝不回滚用户已有改动**。
3. 检查服务：`GET /api/health`；不在线则记录，不擅自重启（除测试阶段确需，且事后说明）。
4. 与用户确认本轮范围：默认「整个系统」，也可限定模块（研究/韭菜/研报库/红利/设置/性能等）。
5. 建立本轮目录：`ValuationOS\docs\product-loop\YYYYMMDD-HHMMSS\`。

## 阶段 1：产品经理（只读）

用 Agent 工具启动 `subagent_type: "Explore"` 的子代理，并把
`references/pm-brief.md` 的全文 + 本轮范围 + 最近一次回路记录摘要 + 项目路径 + 已知环境信息
一起放进它的 prompt（子代理看不到当前对话，必须自包含）。

要求 PM 返回完整 Markdown 评审，主代理把它写入：
`<本轮目录>\01-pm-review.md`

然后把清单压缩成表格（P0/P1/P2、影响、工作量、风险、验收标准）向用户展示，并用 AskUserQuestion 让用户选择要执行的条目（可多选；默认建议 1–2 项，优先低风险高收益）。**用户确认前不得进入执行阶段。**

## 阶段 2：执行 Agent

对每个获批条目，用 Agent 工具启动 `subagent_type: "general-purpose"` 的子代理，prompt 包含：
- `references/executor-brief.md` 全文；
- PM 报告中该条目的完整内容（问题、证据、建议、验收标准、风险）；
- 项目路径、当前 git 状态基线、已知测试/构建命令；
- 明确约束：只改该条目相关代码，不做无关重构，不提交、不推送，不回滚用户改动。

执行完成后，主代理把变更摘要写入 `<本轮目录>\02-execution.md`，并运行 `git diff --stat` 记录真实改动。若有多个条目，串行执行，逐条记录。

## 阶段 3：测试经理（独立验收）

用 Agent 工具启动 `subagent_type: "verification"` 的子代理，prompt 包含：
- `references/tester-brief.md` 全文；
- PM 的验收标准 + 执行摘要 + `git diff` 范围；
- 项目路径与运行命令。

测试经理必须独立运行验证（后端 pytest、前端构建、API 冒烟、关键页面 headless 截图等），逐条给出 PASS / FAIL / PARTIAL 及证据，**不得修改代码**。主代理把报告写入 `<本轮目录>\03-test-report.md`。

## 阶段 4：产品反馈

按 `references/feedback-template.md` 生成本轮反馈并写入 `<本轮目录>\04-feedback.md`，在对话中给出精简版：

- 本轮做了什么、为什么做；
- 测试结论与证据（含失败项）；
- 用户体验/性能上的可感知变化；
- 未完成项、遗留风险、下一轮建议；
- 若 FAIL：不要自动回滚或掩盖，明确影响并询问用户“修复 / 回滚 / 暂留”。

## 硬性边界

- 永远先评审后执行，执行前必须有用户确认。
- PM 只读；测试经理不改代码；执行 Agent 不提交、不推送、不修改用户数据目录以外的内容。
- 不允许在报告中写入密钥、令牌、完整环境变量值；只写“已配置/未配置”。
- 测试若需要重启后端/重建前端，必须在本轮记录中说明；改动验证完成后恢复可用状态。
- 只针对 ValuationOS；不顺手改 repo 中不相关的研究资产。
