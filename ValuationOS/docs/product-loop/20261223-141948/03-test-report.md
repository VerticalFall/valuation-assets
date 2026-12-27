# 03 · 独立验收报告：侧栏 IA 四块 + 桌面窗口验证版（2026-12-23）

测试经理只读独立复验：重跑 pytest/前端构建、只读 API、Playwright 无头（连真实服务，仅 GET）、PowerShell 解析与 `-DryRun/-NoWindow`；未改源码、未重启服务、未真实开窗、未执行真实 `-Stop`。结论：**VERDICT: PASS**（1 项文档 PARTIAL 非阻塞）。

## 一、逐条验收

| # | 项 | 结果 | 证据 |
|---|---|---|---|
| 1 | 桌面四块/11 项/顺序/名称 | PASS | 1440 亮/暗 × mica/paper：门户 1；研究 3（个股估值/研报库/跟踪复盘）；市场 5（韭菜/量能/海外商品/国家队/红利）；知识库 1（情报台）；设置固定底；11 项各一次、href 不变、无 Hub、overflow 0 |
| 2 | 折叠/记忆/自动展开/active/父级 | PASS | 默认展开；折叠 `aria-expanded=false`+`region.hidden`+`vos-nav-collapsed=["invest"]`，刷新保持；直开 `/reports`、`/tracking`、`/jobs/:id`、`/dividend` 自动展开；`/reports/:id`→研报库、`/leek/:day`→韭菜、`/jobs/19b22ff37568`→个股估值（aria-current/data-nav-active/指示条）；1440×620 当前项滚入可见 |
| 3 | 375 抽屉 | PASS | 无横排标签、overflow 0；菜单 role=dialog aria-modal、15 可交互目标≥44px、Tab 首尾循环、Esc 关闭归还焦点、body 解锁；点链接关抽屉导航；断点 900/899；主题循环/设置可达 |
| 4 | 跟踪复盘/研报入口 | PASS | `/tracking` 副标题“自选公司、假设与到期验证…”；空态三步；`/reports/7881a15ef3e3` “从研报建立跟踪” `href=/tracking?report=...` 不破版；`/tracking?report=` 面板 |
| 5 | `/api/modules`/兜底/旧路由 | PASS | 11 项 5 旧字段+group/order；system-map 同步；旧 API 无 group/order/乱序→本地兜底顺序正确；未知/非法 group→other/9999 不丢；API 500/空→本地 11 项；损坏 localStorage 不报错；14 路由 ×3 配置 42 加载 overflow 0、无 console/pageerror/requestfailed/4xx；`/leek#temperature-review`、`/settings#settings-map`、查询参数回归正常 |
| 6 | 桌面脚本代码审查 | PASS | `desktop.ps1` 复用 `open_app.ps1 -NoOpen`（隐藏 uvicorn，不改数据路径）；Chrome/Edge 候选；`--app=http://127.0.0.1:8770 --user-data-dir=%LOCALAPPDATA%\ValuationOS\desktop-profile --no-first-run --no-default-browser-check --window-size=1440,900`；已有 `--app` 进程不重复开；关窗不停后端；`-Stop` 调 `stop_app.ps1 -Quiet`；`-DryRun/-NoWindow` 不弹窗；无浏览器报错；Windows-Desktop*.cmd 传参正确；无新增依赖/无 Tauri |
| 7 | `-DryRun/-NoWindow` 实测 | PASS | `backend=ok url=http://127.0.0.1:8770`、`browser=C:\Users\Administrator\AppData\Local\Google\Chrome\Application\chrome.exe`、`profile=...\ValuationOS\desktop-profile`、`existing_window=0`、`window_launch=dry-run/skipped`；AST 解析三脚本 0 错误；未创建 profile、服务 PID 不变 |
| 8 | 文档说明 | PARTIAL（非阻塞） | 验收时 README 未提 desktop scripts/验证版边界；主代理验收后已补 README「桌面窗口验证版（不打包）」章节（关窗不停后端、Stop 停、不是正式安装包、关机不跑调度、DryRun 说明）；文档变更不影响代码/功能 |
| 9 | 构建/测试/UI 回归 | PASS | 全量 pytest **805 passed, 1 warning**；`npm.cmd run build` 成功且 dist hash 与现网一致（`index-BOXB_XcQ.js` / `index-D2gJ2G5N.css`）；42 次页面加载 + 28 次复核无错误；旧功能回归（pending16/legacy20/blocked2、news 12-23 degraded、leek 12-10 3/5、companies/search、settings）正常 |
| 10 | 真实状态 | PASS | DB sha256/config sha256 测试前后一致；服务 PID 29324/子进程未变、health 200；vault 未改；git 266 项（新增 scripts/cmd/nav.ts 等未跟踪）；无遗留浏览器进程 |

## 二、失败项

无阻塞失败项。测试脚本自身曾报 29 条 FAIL，复核为测试口径错误（空态按钮文案/桌面滚动 nav 10 项+固定设置 1 项），修正后全部 PASS，非产品缺陷。

## 三、风险与遗漏（非阻塞）

- 真实 `--app` 窗口打开/关闭、单实例复用、无浏览器分支未实际启动（按要求只做 `-DryRun/-NoWindow` + 代码审查）；`AppActivate("ValuationOS")` 标题可能匹配不到中文窗口标题（有 try/catch，无害）。
- `-Stop` 与 `-DryRun/-NoWindow` 同用时 `-Stop` 优先（会真实停后端）；`-DryRun` 在后端未运行时也会经 `open_app.ps1 -NoOpen` 拉起后端（设计如此）。
- 1440×900 paper 暗色投研全展开时“情报台”需在滚动 nav 内滚动（当前项自动滚入可见，非缺陷）。
- 正式 Tauri 2 + sidecar 安装包、数据目录迁移、托盘/登录自启、自动更新/签名、首启依赖检查未做；桌面关闭/关机不调度仍成立；服务器常驻方案待议。
- README 后续可同步更新 config v4/情报台时间等历史文案（非本轮）。
