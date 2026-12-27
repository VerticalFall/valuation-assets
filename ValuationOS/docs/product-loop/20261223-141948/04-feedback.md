# 04 · 产品反馈：侧栏 IA 四块 + 桌面窗口验证版（2026-12-23）

## 一句话结论

按决策层拍板：侧栏 IA 按推荐方案（四块视觉分组、保留“研报库”、“投研”短名、跟踪复盘补解释）已上线；桌面端完成**窗口验证版（不打包）**——双击启动隐藏后端 + 独立 Chrome/Edge `--app` 窗口，关窗不停调度、Stop 才停后端。独立验收 **PASS**（1 项文档 PARTIAL 已补 README）。正式 Tauri 2 + sidecar 安装包、托盘/自启/更新/数据迁移留待窗口验证认可后另立项；24/7 关机也要跑仍需服务器常驻。

## 做了什么

- **PM 分析**：`docs/product-loop/20261223-141948/01-pm-review.md`（侧栏 IA 方案/替代方案/桌面 4 方案对比/分期/决策点/证据）。
- **一期侧栏 IA**：
  - 后端 `system_map.MODULE_META` 增 `group`/`order`，`/api/modules` 旧 5 字段 + 新字段；`SIDEBAR_GROUPS`/回落 `other`。
  - 前端 `nav.ts` 四块模型（后端优先→本地 11 项兜底→未知进“其他”）；`Sidebar.tsx` 门户/投研（研究 3 + 市场 5）/知识库（情报台）/设置固定底；折叠记忆、自动展开、当前组提示、`/jobs/:id` 父级高亮；<900px 菜单+分组抽屉；`Tracking.tsx` 解释与空态三步；`ReportDetail` “从研报建立跟踪”；无新增依赖。
- **二期窗口验证版**：`scripts/desktop.ps1`（复用 `open_app.ps1 -NoOpen`、Chrome/Edge `--app`、独立 profile、单实例检测、关窗不停后端、`-Stop` 调 `stop_app.ps1 -Quiet`、`-DryRun/-NoWindow`）；`Windows-Desktop.cmd`/`Windows-Desktop-Stop.cmd`；README 补桌面窗口验证版章节（关窗/Stop/非安装包/关机不调度）。

## 验证结果

- 独立测试经理：**VERDICT: PASS**；全量 pytest **805 passed**；前端构建 `index-BOXB_XcQ.js` / `index-D2gJ2G5N.css`（与现网 hash 一致）。
- UI：1440/375 × 亮/暗 × mica/paper 65 截图；42 次页面加载 0 overflow/0 console/pageerror/requestfailed/4xx；四块/11 项/折叠/自动展开/父级高亮/移动抽屉/焦点/Esc/44px 全 PASS；旧 API 缺字段/异常兜底、未知模块“其他” PASS。
- 桌面脚本：AST 0 错误；`-DryRun`/`-NoWindow` 输出 backend=ok/browser=Chrome/profile/existing_window/window_launch；未真实开窗/未停服务；代码审查单实例/关窗/Stop 逻辑 PASS。
- 真实状态：服务 PID 29324/子进程未变、health 200；DB/config/vault 未改；git 266 未提交。文档 PARTIAL（README 缺说明）已在验收后补齐（仅文档）。

## 指标/变化

- 后端测试 802 → **805 passed**；前端 `index-BOXB_XcQ.js` / `index-D2gJ2G5N.css`（无新依赖）。
- `/api/modules` 11 项带 group/order；侧栏 11 项各一次、顺序：门户→研究 3→市场 5→情报台→设置。
- 新增文件：`scripts/desktop.ps1`、`Windows-Desktop.cmd`、`Windows-Desktop-Stop.cmd`、`frontend/src/lib/nav.ts`；README 桌面章节。
- 未做 Tauri 安装包/托盘/自启/更新/数据目录迁移；桌面关闭/关机不调度；服务器 24/7 方案待议。

## 遗留与下一轮建议

- 用户实际点一次 `Windows-Desktop.cmd` 验证真实窗口/单实例/关窗后调度继续；`Windows-Desktop-Stop.cmd` 停止后端；如需可继续修 `AppActivate` 标题或托盘（Tauri 阶段）。
- 正式桌面安装包（Tauri 2 + sidecar）立项前置：明确数据目录迁移（`%LOCALAPPDATA%\ValuationOS`）、Claude/Chrome 首启检查、单实例/崩溃守护、签名/更新策略、Windows 11 x64 范围；预计包体较大（Python 依赖）。
- 24/7 调度：若要求关机也跑，先做服务器常驻（朋友服务器/云）+ 本地/远程模式认证；否则本地用登录自启/托盘常驻（待 Tauri）。
- 历史遗留：微信/QQ 机器人通知联通；服务器部署/本地同步；README 部分旧配置文案（v3/旧时间）可顺带清理；market validation/tracking 扩展暂缓。

## 风险与回退

- 回退：前端回退旧 dist（`index-BWGqwp6P.js`/`index-NK29gkqb.css`）与 Sidebar/nav/system_map 改动；删除 `scripts/desktop.ps1`/`Windows-Desktop*.cmd`；保留前序改动与数据。
- 未提交 git（266 项）；未改 DB/vault；服务运行中（PID 29324，14:38 重启加载 group/order）。
- 真实 `--app` 窗口/单实例/Stop 行为仅代码审查与 dry-run，未实际开窗；`AppActivate` 标题匹配可能无效（无害）。
- 验收后补充（2026-12-23 15:20）：已做真实窗口实测，发现并修复**后端未运行时的冷启动挂起**缺陷（PS5.1 `Start-Process -Wait` 等待后代进程）；修复后真实开窗/单实例/关窗/Stop/冷启动全部 PASS，详见 `05-real-window-verification.md`。
