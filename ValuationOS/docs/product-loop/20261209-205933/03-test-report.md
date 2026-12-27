# 独立验收报告（设置界面升级 · 批次 A+B + 两套只读调度）

测试经理：verification 子代理（`verify-settings`）  
时间：2026-12-09 21:38–21:50  
**最终结论：PASS**（无 FAIL 项；两项按约定为 PARTIAL：真实 provider 成功连接需用户首次填 key、并发 pending 文案为单测级；三项观察项不影响验收）

---

## 一、范围与环境

- PM 报告：`docs/product-loop/20261209-205933/01-pm-review.md`（条目 1-5）。
- 执行记录：同目录 `02-execution.md`（D1 后端、D2 前端）。
- 服务：http://127.0.0.1:8770，监听 PID **13744**（父 24340），health ok v0.6.0；验收未重启。
- 前端构建：`npm.cmd run build` 成功；重建前后 dist **逐字节一致**；线上 assets 与 dist 哈希一致（`index-ZQEDcJoj.js` 592.87 kB / gzip 192.91，`index-DaCegQpV.css` 43.99 kB）。
- 数据基线：`config.json` 465 B、SHA-256 `53F3EC76…FDFD15`，测试后按字节并近似恢复 mtime；AI 测试产物已清理（`ai_providers.json`/`secrets.json` 不存在）；研究 jobs 仍 4 条。
- 调度：韭菜 next 2026-12-10 15:10；国家队 21:30 自动任务已在验收前发生（21:32 结束，degraded），next 2026-12-10 21:30，retry 待执行 22:30；验收未手动触发。

---

## 二、验收结果

### A. 设置页 IA 与 390px — PASS
- 390 设备模拟：6 张卡均 **358px**（≥300），`scrollWidth=390` 无横向溢出；旧 103px 窄栏消失；输入 computed font-size=16px。
- 移动 chips 容器 448>390 可横滚、5 个分节；点击切换正常，`aria-current` 正确。
- 1440：左侧 190px sticky 目录、当前分节高亮、右侧卡片 820px、无溢出。
- 分节保存：成功/失败提示均落在对应卡片；PUT 仅含该分节字段；主题/强调色/动效不进入服务端 payload；客户端范围校验（超时 9 → 保存禁用+行内错误）。

### B. 外观与偏好 — PASS
- 主题三态：system 下 CDP 切换 `prefers-color-scheme` 实时跟随且无刷新；light/dark 显式持久化、刷新保持。
- `?theme=` 仅强制显示、不写 localStorage；点击显式主题后移除参数；旧 `vos-theme` 迁移成功。
- 桌面侧栏切换、移动顶栏三态循环、跨标签 storage 同步均通过。
- 强调色 3 预设：亮/暗链接对比度 **5.81–8.45**（AA 正文）；token 生效。
- 减少动效：`data-motion=reduce` 下衔接/页面动画 ≈0；恢复默认回到 system/ledger/system。
- 首帧间接证据：head 内联脚本后首个 rAF 即为暗色纸面；截图 1440/390 亮/暗/强调色均无破版。

### C. AI 供应商 v1 — PASS（安全）/ PARTIAL（真实成功连接）
- GET 仅 local、无明文；DELETE local 拒绝。
- 独立 CRUD（假 key `sk-test-verify-1234`）：创建后仅 `has_key=true` + `****1234`；空 key 不覆盖；`clear_key` 清除；删除；`icacls` 实测仅当前用户；项目/日志/GET/DOM 中假 key 零命中。
- 非法输入：ftp/base_url 含用户名密码/缺 model/id=local/id=../evil/auth=basic → 400；不存在 provider 404。
- 测试连接错误分类（401/404/network/timeout/cli_not_found/互斥）由 12 个定向单测通过；未运行 60s 真实草稿。
- env 清洗（独立探针）：custom bearer 仅 `AUTH_TOKEN+BASE_URL+MODEL`，无 `API_KEY`、无 `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST`；custom x-api-key 仅 `API_KEY`；local 继承行为不变；key 不在 argv。
- UI（Fetch mock）：模板预填、密钥 type=password/掩码、缺少 key 时测试禁用、测试中全局互斥、unauthorized 中文建议、删除二次确认；无密钥进入 DOM/localStorage/截图。
- 切换 active：PUT settings 生效、切回 local；删除当前 provider 回退由单测覆盖。
- XSS：provider 名称注入 `<img onerror>` 未执行，文本化渲染。
- **PARTIAL**：真实 provider 成功连接未用真实 key（安全规则禁止），需用户首次填 key 后验证。

### D. 设置校验与研究默认 — PASS
- 非法值（并发 0/5、超时 9/601/小数、mode=xxx、非法交付物、未知 provider、fast_model=数字）均 400 字段错误；混合非法整体拒绝；`config.json` SHA 前后一致（零写入）；未知字段忽略。
- 合法全字段保存后 GET 一致；`concurrency_effective` 空闲立即为 2、pending=null；恢复后与基线 diff=NONE。
- 完整模式+PDF+121 保存后 `/research` 默认一致；恢复后 quick/三交付物；快速模式 45 回合/12 分钟与后端常量一致。
- 并发 pending → 结束生效为单测级（`test_concurrency_immediate_when_idle_and_pending_when_running` 通过），未用真实运行中任务验证（**PARTIAL**，约定内）。

### E. 每日任务只读 — PASS
- 韭菜 + 国家队两张卡：15:10/21:30、重试 22:30、next_run、上次运行、份额日/价格日、stale、启动补跑等齐全。
- `#settings-tasks` 内 **0 个 input/select/textarea/button**（链接除外）；编辑说明存在。
- 全量请求审计：仅 GET，无任何调度写请求；链接到 `/national-team` 正常。

### F. 数据与安全 — PASS
- 库根可保存/恢复；端口只读并说明由 `start.ps1` 决定；路径检查 4 项；安全提示改为“并非沙箱隔离、仅限本机”。
- 无导出/导入/备份/诊断入口（本轮不做）；GET/PUT/config/日志无密钥；路径校验与 XSS 回归通过；后端无 `shell=True/eval/exec` 新增。

### G. 回归与工程 — PASS
- 7 路由 × 1440/390：console/exception/4xx/5xx/overflow 全部为空（1440 scrollWidth 1425/1440，390 390/390）。
- `pytest -q`：**214 passed**（新增 32：AI 22 + 设置 10）；`test_ai_providers`/`test_settings_api` 全过。
- 构建一致、线上 assets 一致；服务未重启；git 仍 `b437670` 无新提交；工作区 91 项与验收开始一致。
- 21:30 国家队自动任务发生在验收前，未干预；验收未触发任何 live 研究/韭菜/国家队。

---

## 三、观察项（非阻塞）

1. **`save_settings` 仍为 `write_text`（非临时文件+rename）**：校验失败零写入已用 SHA 验证；但进程崩溃恰逢写入时理论上可截断 config；建议后续改原子替换。
2. **`PUT /api/settings {ai_provider}` 会同步/创建空 `ai_providers.json` 镜像**（即使为 local）；无害，测试产物已清理。
3. **API 允许 `default_deliverables` 不含“文字报告”的子集**（如仅 PDF）；前端 `sanitizeDeliverables` 会补回基线；可在 API 层收紧“文字报告必选”。
4. 首帧无闪烁为间接证据（head 脚本+首 rAF），未做像素级录像。
5. 执行期遗留的无头 Chrome（D2 profile，端口 9231）已在验收后由主代理清理（13 个进程）。
6. **PARTIAL 边界**：真实 provider 成功连接、并发 pending 的真实运行中验证，均需用户/后续实测。

## 四、最终状态

- 后端 PID 13744，health ok；config SHA `53F3EC76…FDFD15` 已恢复；providers 仅 local、无密钥文件；jobs 4；git 无新提交。
- 调度：韭菜 next 12-10 15:10；国家队 next 12-10 21:30、retry 22:30 待执行。
- **结论：PASS**，无阻塞项。
