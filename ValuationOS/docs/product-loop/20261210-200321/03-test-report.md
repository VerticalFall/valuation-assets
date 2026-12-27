# 03 · 独立验收报告：系统地图与数据索引（2026-12-10）

测试经理：verification 子代理（`verify-map`，只读独立复验）
验收窗口：2026-12-10 20:15–20:31（Asia/Shanghai）
**最终结论：PASS**（16 项验收全过；验收发现的历史高危问题 O1 已在本轮修复，修复后复验 PASS）

## 一、环境与最终状态

- 服务 `http://127.0.0.1:8770`：初始验收进程为 20:08 启动（master 23936 / worker 26988）；安全修复重启后为 20:24:53 启动（master 28396 / worker 26852），health 200。
- 前端构建：`index-DrybUWUF.js` 872,380 B / `index-BRbg1Row.css` 71,044 B；`GET /` 指向该哈希，资源 200；`package.json`/lock 无 diff，无新依赖。
- 后端测试：**511 passed**（483 基线 + 系统地图 21 + 安全修复 7）；`tests/test_system_map.py` 21 passed；`tests/test_spa_static.py` 7 passed。
- 数据只读核对：API `/api/system-map` 与文件系统、SQLite、归档文件 SHA 四方一致；无手动 run/refresh/scan；本轮 06/data 变化全部归因于重启后的系统自动补跑。
- git 未提交（仍为基线 `b437670` 等），06 目录无重命名/删除。

## 二、验收结果（16 项，全部 PASS）

### A. API 与数据真实性
1. **A1 PASS**：`GET /api/system-map` 200（11,183 B），顶层 7 字段齐全；10 个 MODULES（home/research/reports/intel/leek/volume/macro/national_team/dividend/settings）与 `/api/modules` 同序同 id/name/path；后者仍为 `{id,name,seal,path,desc}` 5 字段。
2. **A2 PASS**：独立 `os.scandir` 复算 06 三个子目录（排除 `*_backup-*` 与 `*.bak-*`）与 API 完全一致：research 30 文件/5,461,173 B/backup 0；leek 108 文件/13,979,434 B/backup 9（修复重启自动补跑后 13,936,640 B/backup 10，仍一致）；national_team 12 文件/503,538 B/backup 1。含备份的朴素计数 leek 226 文件/32,055,477 B 证明主计数确已排除。空 vault 探针：`exists=false`、file_count/bytes/backup_count 全 null（无假 0）。
3. **A3 PASS**：16 张表 SQLite 只读复算与 API 相同：jobs 6、reports 37、leek_days 9、leek_runs 9、national_team_runs 4、news_items 9,754、market_volume_daily 1,439、market_margin_daily 1,438、macro_asset_daily 47,800、macro_rate_events 47 等，16/16 一致。
4. **A4 PASS**：韭菜 2026-12-10 HTML/PNG 200 且 SHA 与磁盘归档一致（degraded/online=true/in_ledger=true）；国家队最新 HTML 200 且 SHA 与 `html_path` 归档一致（2026-12-09 degraded）；研报 latest 5 篇与 DB `is_latest=1` 一致、API 与 SPA 详情 200；docs 5 项均 200 text/markdown 且 SHA 与磁盘一致。
5. **A5 PASS**：空 vault/无 DB/注入段错误的探针显示：缺失为 null/“尚未生成”，单段失败隔离，payload 7 顶层键仍在、不 500；备份排除与截断按设计。

### B. 安全
6. **B6 PASS（本功能范围）**：响应无密钥内容（sk-/AKIA/api_key/password/token/Bearer/PRIVATE KEY 0 命中；`secrets` 仅出现在“含 secrets.json 等凭据”的说明文案）；data_dir `open=false/contains_credentials=true`；页面无 `file://` 链接；doc/reveal 无任意读取（`/doc/unknown`、`/doc/data_dir`、`/doc/../` 等均拒绝）。
7. **B7 PASS**：reveal 拒绝矩阵——未知 key、`../`、绝对路径/盘符/UNC、缺或错 `X-VOS-Action`、`text/plain`、非法 JSON、空 key → 400；data_dir → 403；Explorer 进程集合前后不变；服务日志无 reveal 2xx。按约束**未用合法 key 真实弹窗**，以代码/单测（opener 打桩、断言未调用）替代。
8. **B8 PASS**：新代码无任何写操作/INSERT/UPDATE/DELETE/迁移；SQL 仅 SELECT；验证窗口 DB 16 表计数 0 漂移。唯一 subprocess 是白名单校验后的 Explorer 打开器。

### C. 前端
9. **C9 PASS**：`index.html` 引用新哈希，JS/CSS 200 且与磁盘大小一致；无新依赖。
10. **C10 PASS**：`/settings#settings-map` 直达；6 个分节 id 齐全、导航高亮；侧栏脚注“系统地图 →”；10 个模块入口 href 正确且全部真实渲染（无错误条）。
11. **C11 PASS**：CDP 独立截图（1440 亮/暗、390 亮/暗）：docScrollWidth=1440/390，无横向溢出；17 个按钮均 32px；路径可换行；页面数值与 API 一致；暗色背景 rgb(16,27,33)；4 个场景 exceptions/console errors/log/netfails 均为空。
12. **C12 PASS**：“打开目录”均为 button（8 个），data_dir 无打开按钮并明示含凭据；`file://` 链接数 0；文档“查看”真实加载 3,395 字符且与 doc API 一致。
13. **C13 PASS**：CDP mock 拦截验证空态/错误态：缺失显示“未找到/—/尚未生成”、无假 0；500 时显示“系统地图加载失败：…”+重试，无异常。

### D. 工程/回归
14. **D14 PASS**：全量 pytest 504 passed（修复前）/ **511 passed（修复后）**；新测试真实断言模块覆盖、缺失降级、reveal 打桩、secrets 金丝雀、doc 白名单、SPA 穿越拒绝。
15. **D15 PASS**：无手动 refresh；20:08 与 20:24 重启触发的自动补跑（leek/dividend + volume/macro 钩子）是唯一数据变化源；20:10 后（初始验收窗口）06/data 无手工改动、DB 行数无漂移；最终验收后同样归因明确。
16. **D16 PASS**：未提交 git；06 无 R/D；构建哈希与线上一致；package.json 无改动。

## 三、非阻断观察

1. **O1（高危，历史遗留，非本轮引入，已在本轮修复）**：`main.py` SPA fallback 路径穿越可读任意文件（修复前实测 `/..%2F..%2Fbackend%2Fdata%2Fconfig.json`、`README.md`、`package.json` 均 200 返回真实内容）。**处置：本轮最小修复 + 7 个回归测试，修复后复验 PASS（见第四节）。**
2. **O2（低）**：`/api/system-map/doc/..%2Fsecrets` 等编码斜杠未命中 API 路由时返回 SPA index 200（内容为首页，无文件泄露）；JSON 404 语义不一致，可后续统一。
3. **O3（低）**：data_dir 文案提及“secrets.json”为保守通用说明，本机当前无该文件（AI 走本机 CLI），非数值造假。
4. **O4（低）**：root/module 路径不存在时“打开目录”按钮仍可点击，后端返回 404 行内提示；当前真实路径均存在，未呈现。
5. **O5（低）**：前端 `SystemMapDoc.path` 类型为 string，后端段内异常时理论可为 null；当前 5 项均存在。
6. **限制**：真实 Explorer 窗口打开未自动化验证（避免干扰桌面）；符号链接逃逸因当前环境无创建符号链接特权未能实测，代码 `resolve()+relative_to` 与 dist 无链接状态支持其被阻断。
7. **运行中统计瞬时差**：20:25 自动补跑期间抓取的快照与片刻后文件系统略有差异（备份 9→10），属正常运行中的扫描瞬时状态，非统计造假。

## 四、O1 修复与独立复验（补丁段）

### 修复内容
- `backend/app/main.py`：`spa_fallback` 对 `(FRONTEND_DIST.resolve() / full_path).resolve()` 做 `relative_to(root)` 校验；越界（`../`、绝对路径、盘符、UNC、编码变体、符号链接逃逸）→ **404**；dist 内文件与 SPA index 行为不变。
- 新增 `backend/tests/test_spa_static.py`（7 例）：dist 内静态文件、未知路由回 index、直接函数穿越/绝对路径拒绝、三种 URL 编码穿越 HTTP 层不泄露。
- 服务重启（20:24:53）加载修复；前端构建未变（`index-DrybUWUF.js`）。

### 修复后复验（verify-map 独立执行）
- **必验 4 条**（`curl.exe --path-as-is`）：`/..%2F..%2Fbackend%2Fdata%2Fconfig.json`、`/..%2F..%2FREADME.md`、`/..%5C..%5Cbackend%5Cdata%5Cconfig.json`、`/..%2Fpackage.json` → 全部 **404 application/json 22 B** `{"detail":"Not Found"}`，无任何真实内容。
- **扩展 27 条变体**：编码点/大小写 %2f/深路径/盘符/%2FC:/api 前缀/assets 前缀/明文 `..`/尾点尾空格/混合分隔符/`//`/`%00`/`%3F`/doc 内嵌穿越/设备路径等——25 条 404；2 条双重编码按字面文件名处理返回 SPA index 200（SHA 同首页，无内容）；`ALL_NO_LEAK=True`。HEAD 405；`/assets` 挂载穿越均 404。
- **合法回归**：`/`、`/index.html`、`/settings`、`/reports`、未知 SPA 路由均 200 首页；新 JS/CSS 200/正确大小；`/api/health`、`/api/system-map` 200 且模块/统计正常；`/assets/nonexistent.js` 404。
- **测试**：`test_spa_static.py` 7 passed；全量 **511 passed**。
- **结论：PASS**。限制：符号链接逃逸未实测（环境无权限），dist 当前无符号链接。

## 五、数据变化归因

- 20:08 与 20:24 两次服务重启均触发系统**自动**启动补跑：leek catch_up（degraded）、dividend catch_up（degraded）及 volume/macro 钩子；06 韭菜归档被重写并自动备份，backend/data 台账/缓存更新；无任何手动 run/refresh/scan 请求。最新 leek 备份数 10、`leek_runs` 10。
- 验收自身只读：最终窗口（20:26 之后）06/data 无写入、DB 行数无漂移。
- 今日 leek/dividend 为 degraded 属于既有数据源问题（涨停池、ETF 份额源列名等），与本功能无关。

## 六、结论

**PASS。** 系统地图的数据真实性、索引真实性、安全拒绝矩阵、前端 1440/390 亮暗渲染、深链与空/错态、模块覆盖与 511 项测试均独立复验通过；发现的历史 SPA 任意文件读取高危问题已修复并再次独立 PASS。剩余为真实 Explorer 弹窗未自动化、符号链接权限、`/api` 编码斜杠 404 语义与少量 UX 细节等非阻断项。
