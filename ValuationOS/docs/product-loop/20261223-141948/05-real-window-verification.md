# 05 · 真实窗口实测与冷启动修复（2026-12-23，验收后）

上轮独立验收（03）只做了 `-DryRun/-NoWindow` + 代码审查；本轮按遗留项在真实桌面环境实际跑 `scripts/desktop.ps1`（含真实 Chrome `--app` 窗口、MessageBox、关窗、`-Stop`），发现并修复 1 个真实阻塞缺陷。**结论：修复后全程 PASS。**

## 一、发现的问题（后端未运行时挂起）

- 现象：后端未运行时执行 `desktop.ps1`（真实模式），脚本在拉起 `open_app.ps1 -NoOpen` 后永久挂起：新后端已起（15:09:16，health 200），但从未打开 Chrome 窗口；脚本进程（PID 4120）无子进程、无窗口。
- 根因：Windows PowerShell 5.1 的 `Start-Process -Wait` 会等待**子进程树**。`desktop.ps1` 用 `Start-Process ... -Wait -PassThru` 等 `open_app.ps1`，而 `open_app.ps1` 启动的 uvicorn（常驻）属于其后代 → `-Wait` 永不返回。
- 复现实验：内层 `Start-Process cmd "ping -n 6"; exit 7`，外层 `Start-Process -Wait` 耗时 **6.09s** 才返回（exit=7）；改 `-PassThru` + `$p.WaitForExit(30000)` 耗时 **0.25s** 返回（exit=7）。确认 `Process.WaitForExit` 只等直接进程。
- 影响：仅在后端未运行时触发——恰是双击 `Windows-Desktop.cmd` 的主要场景（重启电脑后 / `-Stop` 后）。上轮测试时后端都在运行（`-DryRun` 亦复用现有后端），未暴露。

## 二、修复

`scripts/desktop.ps1`（仅此文件）：
- `Start-Process ... -Wait -PassThru` → `Start-Process ... -PassThru` + `$started = $p.WaitForExit(90000)`，超时则 `Kill()`；
- 失败判断改为 `if (-not $started -or $p.ExitCode -ne 0 -or -not (Test-App))`；其余逻辑与提示不变。
- PowerShell AST 解析 0 错误；`-DryRun` 回归正常。

## 三、真实环境实测（修复后）

真实执行（非 dry-run）；测试窗口/对话框在桌面短暂出现，结束后已关闭。

| # | 场景 | 结果 | 证据 |
|---|---|---|---|
| 1 | 后端运行中启动 | PASS | Chrome `--app` PID 21136、窗口标题「估值工坊」、独立 profile 创建于 `%LOCALAPPDATA%\ValuationOS\desktop-profile`，参数 `--app=http://127.0.0.1:8770 --user-data-dir=... --no-first-run --no-default-browser-check --window-size=1440,900`；出现说明对话框（#32770\|ValuationOS）；stdout「ValuationOS window opened...」；关闭对话框后退出 |
| 2 | 单实例 | PASS | 窗口已存在时再运行：不新建窗口（仍 1 个 `--app` 进程、同一 PID），stdout「ValuationOS window already open.」，对话框后退出 |
| 3 | 关窗不停后端 | PASS | `CloseMainWindow()` 关窗 → `--app` 进程 0；后端 health 200、uvicorn PID 不变、调度 `next_run=15:35` 不变 |
| 4 | `-Stop` 停后端 | PASS | `desktop.ps1 -Stop`（`Windows-Desktop-Stop.cmd`）：exit 0，「估值工坊已关闭（PID 7024）」；随后 health DOWN、uvicorn 进程 0 |
| 5 | 冷启动（修复验证） | PASS | 后端停止后真实运行 `desktop.ps1`：约 10s 内新后端起来（PID 10216/28116，health 200）+ 窗口打开（Chrome PID 29948，标题「估值工坊」）+ 对话框 + stdout「opened」；不再挂起 |
| 6 | 冷启动后单实例/关窗 | PASS | 再运行 →「already open」、同 PID；关窗 → 后端保持（同 PID、health 200、调度 running） |
| 7 | `-DryRun` 回归 | PASS | `backend=ok url=...; browser=Chrome; profile=...; existing_window=0; window_launch=dry-run`，exit 0 |

## 四、当前状态与说明

- 服务：运行中（uvicorn PID 10216/28116，`/api/health` 200 v0.7.0，15:20 冷启动）；无 `--app` 窗口残留。
- 新增目录：`%LOCALAPPDATA%\ValuationOS\desktop-profile`（首启生成，Chrome profile 数据）。
- 重启副作用（既有设计）：每次后端启动触发韭菜当日补跑（catch_up）。15:05 auto、15:09/15:10/15:20 catch_up 均因 legulegu.com 超时失败（15:20 批 15:21:06 结束，随后 collect 回退亦因无缓存失败）；当前调度空闲（running=false），`retry_pending=true`，15:35 重试不变。DB/config/vault 未人为修改。
- 工具局限：stdout 重定向时 PS5.1 `Start-Process -PassThru` 的 `ExitCode` 读出为空；以对话框/stdout/状态为准。
- `AppActivate("ValuationOS")` 仍匹配不到「估值工坊」标题（无害；单实例提示不受影响），留待 Tauri 阶段按进程置前。
- git：仍 266 项未提交；本次仅改未跟踪的 `scripts/desktop.ps1`。
- 未开始：正式 Tauri 2 + sidecar 安装包立项（待用户决定）。
