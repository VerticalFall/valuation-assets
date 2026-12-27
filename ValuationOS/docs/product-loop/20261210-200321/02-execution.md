# 02 · 执行记录：系统地图与数据索引（2026-12-10）

执行层：general-purpose 子代理（E1 `exec-map-backend`、E2 `exec-map-frontend`）。
范围：按 01-pm-review，做“逻辑整合”——不移动任何数据，新增只读系统地图 API + 设置页「系统地图」；真实运行、构建与截图。

## 一、决策与边界

- **不物理搬迁**：保持 Vault `06_估值系统`、`大土豆开源最新文件`、`backend/data` 三处现状；避免历史绝对路径、`reports.id=sha1(dir_path)`、skills 路径与密钥安全问题。
- **位置**：设置页第 6 分节「系统地图」（`settings-map`），`/settings#settings-map` 深链；侧栏脚注小入口。不新增路由/侧栏常驻项。
- **只读**：所有检查与索引均为只读；唯一动作是 `reveal`（白名单 key → 资源管理器），未在测试中真实弹窗。
- 未提交 git；未改 DB 结构；未移动/删除用户数据；未新增依赖；未手动触发任何刷新/run/scan。

## 二、后端（E1）

### 新增/修改
- `backend/app/services/system_map.py`（新增，唯一清单）：
  - `MODULES`（10 个模块，与旧 `/api/modules` 字段一致）、`MODULE_META`（来源 official/third_party/local、兜底、存储、刷新、端点、open_key）、`ROOT_SPECS`（vault/out_root/tato/data_dir；data_dir `open=false`、`contains_credentials=true`）、`SUBDIR_SPECS`（06 三个子目录）、`DOC_SPECS`（5 个本地 md/txt 白名单）、索引与 DB 表规则。
  - `build_payload()` 分段兜底恒成功；统计用 `os.scandir` 递归、不跟符号链接；排除 `*_backup-*` 目录与 `*.bak-*` 文件并单列 `backup_count`；缺失目录 `exists=false`、计数 `null`；超 2 万条标 `truncated`；单段异常写 `error` 不拖垮整体。
  - 索引：韭菜（台账 + 归档目录；仅归档标注“未入台账”且 online=false）、国家队（台账中存在 HTML 的最近项）、研报（`is_latest=1` 最近 5，`detail_url=/reports/{id}`）、文档（存在性 + `/api/system-map/doc/{key}`）。
  - `resolve_open_key`/`is_openable`/`open_path`（Windows explorer；可注入 opener，测试打桩）、`resolve_doc`（vault 之下、md/txt、≤1MB）。
- `backend/app/routers/system_map.py`（新增）：`GET /api/system-map`（恒 200）；`POST /api/system-map/reveal`（JSON `{"key"}` + `X-VOS-Action: reveal`；未知/缺头 400、不可打开 403、路径不存在 404、打开失败 500）；`GET /api/system-map/doc/{key}`（白名单文本）。
- `backend/app/routers/system.py`：`MODULES` 改为从 service 导入，`/api/modules` 输出形状不变（10 条）。
- `backend/app/main.py`：注册新路由（/api 前缀）。
- `backend/tests/test_system_map.py`（新增 21 例）：模块覆盖强制机制、字段完整性、缺失目录诚实降级、备份排除/backup_count、截断、三索引、reveal 白名单/穿越/绝对路径/缺头/错误 Content-Type/不可打开/打开失败（opener 打桩，不弹窗）、secrets 金丝雀、doc 白名单/越界/1MB/只读。
- `README.md`：新增「系统地图维护」约定：新增模块必须补 `system_map.py` 并通过覆盖测试。

### 真实数据快照（执行时）
- 06 子目录（主计数已排除备份）：个股研究 30 文件 / 5,461,173 B / backup 0；韭菜指数 108 文件 / 13,938,200 B / backup 8（随后自动补跑增至 9）；国家队持仓 12 文件 / 503,538 B / backup 1。
- DB：reports 37、jobs 6、leek_days 9、national_team_runs 4、news_items 9,754、market_volume_daily 1,439 等（16 表）。
- 索引：韭菜 2026-12-10 degraded / online=true；国家队 2026-12-09；研报最近 5 篇与详情链接一致；docs 5 项全部存在。

### 测试与冒烟
- 全量后端测试：**504 passed**（既有 483 + 新增 21）。
- 服务重启加载新码（原进程无新路由，落到 SPA 兜底）：`stop_app.ps1 -Quiet` + `open_app.ps1 -NoOpen`；触发韭菜自动补跑（系统行为，未干预）；health ok，`/api/system-map`、`/api/modules`、`/api/settings` 200。
- reveal 冒烟只测非法请求：未知 key 400、缺头 400、错误 Content-Type 400、data_dir 403、绝对路径 400；全程未触发 Explorer。

## 三、前端（E2）

### 新增/修改
- `frontend/src/lib/systemMap.ts`（新增）：类型、`/api/system-map` 拉取、reveal（JSON + 自定义头）、文档文本、`copyPath`（失败可回退手动选中）、`formatBytes/formatCount`（缺失保持“—”）。
- `frontend/src/components/settings/SystemMapSection.tsx`（新增）：只读声明 → 数据根（路径/存在性/复制/open=false 说明）→ 实时统计（06 子目录 + 备份单列 + DB chips）→ 模块清单（seal/来源徽标/存储/刷新/入口/打开目录）→ 索引（韭菜 HTML/长图/历史、国家队归档、研报最近 5 篇、本地文档内联查看）→ 维护约定；骨架、错误+重试、按钮 loading、行内成功/失败提示、空态。
- `frontend/src/components/settings/SectionNav.tsx`：注册第 6 项「系统地图」。
- `frontend/src/pages/Settings.tsx`：挂载分节；`#settings-map` 哈希深链滚动（异步内容撑高后 60/400/1200ms 有限次重对齐，用户输入即取消）。
- `frontend/src/components/Sidebar.tsx`：脚注「系统地图 →」小链。
- 未改 `package.json`；无新增依赖。

### 构建与页面验证
- `tsc --noEmit && vite build` 成功：`index-DrybUWUF.js` 872.38 kB（gzip 261.39）/ `index-BRbg1Row.css` 71.04 kB（gzip 13.04）；`index.html` 引用新哈希，服务端 GET / 已返回新资源。
- 截图（`docs/product-loop/20261210-200321/shots/`）：`settings-map-light-1440.png`、`settings-map-dark-1440.png`、`settings-map-light-390.png`、`*-tail.png`、`settings-map-doc-viewer-1440.png`、`regression-home-1440.png`；附 `verify.json`、`settings-map.dom.txt`。
- 实测：1440/1440/390 文档宽度=视口，无横向溢出；深链距顶 32/32/112px；17 个按钮高 32px；外链 `target=_blank rel="noopener noreferrer"`；`a[href^="file:"]` 为 0；页面数值与 API 逐项一致；文档查看真实加载 3,395 字符；复制路径在无手势环境如实提示失败；设置页 6 个分节与导航完整，首页回归正常。
- 未真实点击“打开目录”（避免弹 Explorer）；缺失/禁用分支按代码路径验证（当前真实数据均存在）。

## 四、偏差与说明

1. 备份计数口径：每个 `*_backup-*` 目录/`*.bak-*` 文件记 1，不展开统计备份内容。
2. payload 附加字段：`roots[].contains_credentials`、`modules[].open_key/seal`、`leek.in_ledger`（增量）。
3. 研报索引严格 `is_latest=1`（按 PM spec；列表 API 的 NULL 兼容未沿用）。
4. 文档白名单未包含“红利工作簿说明”（本地无该 md/txt，按“不虚构”省略）；红利框架等 5 项已收录。
5. `version` 取地图自身版本 `"1.0"`。
6. 深链重对齐最多 1.2s，用户输入即取消。
7. Windows 真实 Explorer 打开未在本轮自动化中实际触发，由后端单测（opener 打桩）覆盖。

## 五、验收期补充：SPA 任意文件读取修复（O1）

独立验收发现历史遗留高危问题（非本轮引入）：`main.py` SPA fallback 未校验路径越界，URL 编码穿越可读取 dist 外任意文件。已在同一验收窗口内最小修复：

- `backend/app/main.py`：`spa_fallback` 对 `(FRONTEND_DIST.resolve() / full_path).resolve()` 强制 `relative_to(root)`，越界 404；dist 内静态文件与 SPA index 行为不变。
- 新增 `backend/tests/test_spa_static.py`（7 例）：dist 内文件、未知路由、`../`、绝对路径、三种编码穿越 HTTP 层不泄露。
- 全量 pytest：**511 passed**（504 + 7）；服务 20:24:53 重启加载修复。
- 独立复验：4 条必验 + 27 条编码/路径变体全部无文件泄露（25 条 404，2 条双重编码回 SPA index 无内容），合法页面/资源/API 无回归；详情见 03 第四节。
- 限制：真实 Explorer 弹窗未自动化；符号链接逃逸因环境无创建权限未实测（代码逻辑与 dist 无链接状态支持其被阻断）。

## 六、回退

移除新路由注册与设置分节即可；无 DB 迁移、无数据搬迁、无配置写入。用户数据零副作用。SPA 路径校验修复建议保留（独立于本功能）。
