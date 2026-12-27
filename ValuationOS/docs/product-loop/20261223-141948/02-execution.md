# 02 · 执行记录：侧栏 IA 四块 + 桌面窗口验证版（2026-12-23）

用户决策：侧栏按推荐（视觉分组、保留研报库、投研短名、跟踪复盘补解释）；24/7 本地桌面优先、服务器后续再议；桌面端“窗口验证 → 正式 Tauri 2 + sidecar”。本轮执行一期侧栏 IA + 二期窗口验证版（不打包）；正式 Tauri 安装包留待窗口验证认可后另行立项。

## 一、一期：侧栏 IA 四块（Agent）

- `backend/app/services/system_map.py`：`MODULE_META` 每模块新增 `group`/`order`；新增 `SIDEBAR_GROUPS`/`module_items()`/回落 `other/9999`；`_modules()` 同步输出；旧字段保留。`routers/system.py` `/api/modules` 改 `module_items()`（原 5 字段 + group/order）。测试新增 group/order 与非法回落。
- `frontend/src/lib/nav.ts`（新）：四块分组模型（后端 group/order 优先→本地 11 项兜底→未知进“其他”）、`resolveActiveModulePath`（`/jobs/:id`→`/research`）、折叠记忆 `vos-nav-collapsed`。
- `frontend/src/components/Sidebar.tsx`：桌面四块（门户单入口；投研可折叠：研究 3 项 / 市场 5 项 / 其他；知识库仅情报台；设置+主题+状态/系统地图/免责声明固定底部）；滑动指示条兼容折叠/分组；当前分组左侧竖条+“当前”文字提示；路由切换滚入可见；`/jobs/:id` 父级高亮；<900px 菜单按钮+分组抽屉（焦点困住、Esc 归还、锁滚动、触摸目标≥44px）；移动端横排标签移除。
- `frontend/src/lib/api.ts` ModuleItem 可选 group/order；`ui/Icon.tsx` 增 menu 图标；`Tracking.tsx` 副标题“自选公司、假设与到期验证…”+空态三步引导；`ReportDetail.tsx` 加“从研报建立跟踪”（`/tracking?report=:id`）。
- 最终分组/顺序：portal(10) 门户；invest-research：个股估值 20/研报库 30/跟踪复盘 40；invest-market：韭菜 50/量能 60/海外商品 70/国家队 80/红利 90；knowledge(100) 情报台；settings(110) 设置。
- 测试：后端全量 **805 passed**（基线 802 + 3）；前端构建 `index-BOXB_XcQ.js` / `index-D2gJ2G5N.css`；无新增依赖。Agent 另用临时隔离后端+Playwright 跑 90+ UI 检查（0 失败；mica 亮/paper 暗/375 抽屉）。

## 二、二期：桌面窗口验证版（主代理直接实现，不打包）

- 新增 `scripts/desktop.ps1`（参数 `-NoWindow`/`-DryRun`/`-Stop`）：
  - 复用 `scripts/open_app.ps1 -NoOpen` 启动隐藏后端（uvicorn 8770）并等 `/api/health`；不改数据路径/DB。
  - 找 Chrome（`CHROME_EXE`/标准路径）或 Edge；用独立浏览器 profile `%LOCALAPPDATA%\ValuationOS\desktop-profile` 启动 `--app=http://127.0.0.1:8770 --no-first-run --no-default-browser-check --window-size=1440,900`，无地址栏/标签栏。
  - 单实例：已有 `--app=https?://127.0.0.1:8770` 的 chrome/msedge 进程则不再开新窗（尝试 AppActivate）；后端已在则复用，不重复启动。
  - 关窗不停后端（调度继续）；`-Stop`/`Windows-Desktop-Stop.cmd` 调现有 `stop_app.ps1 -Quiet` 才停止后端。
  - `-DryRun`/`-NoWindow` 只验证 backend/browser/profile/已有窗口，不弹窗（测试用）。
  - 无浏览器时 MessageBox 报错；失败不静默。
- 新增 `Windows-Desktop.cmd`（双击启动，PowerShell 隐藏）与 `Windows-Desktop-Stop.cmd`（停止后端）；ASCII 消息避免 PS5.1 编码问题；未新增依赖、未做安装包/Tauri。
- 验证：`desktop.ps1 -DryRun` → backend=ok、browser=Chrome、profile 路径、existing_window=0、window_launch=dry-run；未真实打开窗口、未停止服务。

## 三、主代理重启/冒烟（14:38）

- 重启：停止 PID 6796/19148；旧日志另存 `server.*.log.prev-20261223-143500`；14:38:27 启动新 uvicorn（launcher 29324）；`/api/health` 200。
- `/api/modules`：11 项均带 group/order（portal/invest-research/invest-market/knowledge/settings 顺序正确）。
- 前端 dist `index-BOXB_XcQ.js` / `index-D2gJ2G5N.css`；git status 266 未提交；无 DB 迁移/备份需要（仅代码/前端/脚本）。
- `desktop.ps1 -DryRun` 正常；未真实启动窗口/停止后端。

## 四、约束/未做/回退

- 未提交 git；未改真实 DB/vault/config；未触发研究/同步/总结；Tauri 2 + sidecar 正式安装包未做（待窗口验证认可）；tray/开机自启/自动更新/数据目录迁移未做；侧栏搜索未做（二期）。
- 回退：前端回退旧 dist；回退 Sidebar/nav/system_map 改动（保留前序）；删除新增 scripts/桌面 cmd（不影响数据）。服务运行中（PID 29324）。
- 未验证：测试经理（全量 pytest/构建/UI 截图/旧路由/抽屉/desktop 脚本 dry-run 等）。
