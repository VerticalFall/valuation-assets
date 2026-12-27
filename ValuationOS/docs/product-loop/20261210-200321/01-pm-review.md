# 01 · PM 评审：数据整合与系统地图（2026-12-10）

产品经理：Explore 子代理（`pm-map`，只读调研）
范围：评估文件/数据整合必要性；设计“系统组成 + 数据源 + 索引 + 本地链接”界面；决定放置位置；给出执行级 spec。
本轮约束：不移动/删除用户数据、不改 DB 结构、不启停服务、不新增依赖、不提交。

## 0. 决策摘要

1. **不物理搬迁，做逻辑整合**：一份后端 registry + 一个只读 API + 设置页「系统地图」+ pytest 强制覆盖。用户要的“整合在一套文件”，落地为“一套清单/一个入口页”，不是“一个文件夹”。
2. **放设置**：新增第 6 分节「系统地图」（id=`settings-map`），不新增独立路由/侧栏常驻项；补 `/settings#settings-map` 深链和侧栏脚注小文字链，解决演示可发现性。理由：用户偏好；属参考资料而非日更入口；复用设置页现成分节导航与移动端 chips，维护面最小。独立页虽更可发现，但增加第 11 个侧栏项和一套路由维护，收益不足。
3. **本地链接**：浏览器不能从 http 页面打开 `file://`。查看类复用现有 HTTP 端点；目录类用白名单 `reveal` API 调 Explorer；复制路径兜底。

## 1. 数据整合评估

| 维度 | 物理整合（搬到一个根） | 逻辑整合（清单+索引页） |
|---|---|---|
| 收益 | 直观、单根备份 | 不碰数据即可统一查找/演示 |
| 风险 | 极高：`reports.id=sha1(dir_path)`（reports_index.py:108），搬目录即改研报 ID/链接；DB 的 `reports.dir_path`、`leek_days.dir_path`、`national_team_runs.html_path`、`jobs.output_dir/params` 均存绝对路径；旧归档、`--add-dir`、skills/工作簿路径都需重验 | 低：仅清单过期风险，用测试兜底 |
| 成本 | 停机+迁移脚本+全量回归 | 一个 service/router + 一个设置分节 |

补充证据：`backend/data` 168MB，含 `secrets.json`，且与 `06_估值系统`、`大土豆开源最新文件`（59MB）生命周期完全不同（内部状态、用户产物、上游输入）；Vault 根是 git 仓库，`06_估值系统` 已有 26 个文件入库，而 `backend/data` 被 gitignore。混入内部数据有泄密/误提交风险。**结论：有必要整合“说明与索引”，没有必要整合“物理目录”。**

**低风险“一套文件”操作**：新建 `VOS/backend/app/services/system_map.py` 作为唯一清单（10 个模块、数据根、文档链接、外部来源、索引规则）；`/api/modules` 的 `MODULES` 也迁到此文件导出，系统地图引用同一份；页面实时渲染；本轮只读、不写入 Vault；后续可选导出 `06_估值系统/系统说明/系统地图.md` 快照，但源永远是该 registry。

**未来物理迁移（不纳入本轮）**：P0 备份 DB/06、停调度；P1 复制到新根并双份校验；P2 全表重写路径、重建 `reports.id`、更新任务 params；P3 旧路径留 junction 观察两周；P4 清理。验收=归档全可打开、研报索引数与详情一致、pytest 全绿。仅在用户明确接受链接/索引重建时启动。

## 2. 系统组成清单（页面内容底稿）

| 模块/入口 | 数据源（官方/三方/本地） | 存储 | 刷新 |
|---|---|---|---|
| 门户 `/` | 聚合各模块只读 API | — | 跟随各模块 |
| 个股估值 `/research` | 本地巴菲特 skills + Claude CLI + 本地公司缓存 | `06/个股研究/{市场}/{代码}-{日期}`；DB `jobs`、`data/jobs` | 手动任务；成功后自动入研报索引 |
| 研报库 `/reports` | 本地两来源：大土豆历史输出 + 工坊个股研究 | DB `reports`；原文件留目录 | `POST /api/reports/scan`；研究完成自动 scan |
| 情报台 `/intel` | 三方：GitHub obsidian-vault、AI-HOT API | DB `news_*`、`data/news` | 每日 22:30，23:30 重试 |
| 韭菜指数 `/leek` | 三方：东财/腾讯/新浪/同花顺/财联社（akshare） | DB `leek_days/leek_runs`、`data/cache/leek`、`06/韭菜指数/{date}-全天` | 交易日 15:10，+10min 重试，启动补跑 |
| 两市量能 `/volume` | 三方：腾讯日线主、东财备用；融资=交易所官方（经 `/api/margin/overview`） | DB `market_volume_daily` 等 | 红利刷新后钩子+补跑；`POST /api/volume/refresh` |
| 海外与商品 `/macro` | 官方：美财政部/美联储/CBOE；三方：新浪、akshare | DB `macro_asset_daily` 等 | 红利刷新后钩子+补跑；`POST /api/macro/refresh` |
| 国家队 `/national-team` | 官方：上交所/深交所份额；三方：东财 f84 兜底、行情 | DB `national_team_runs`、`data/national_team`、`06/国家队持仓/{份额日}` | 工作日 21:30，22:30 重试，补跑 |
| 红利专区 `/dividend` | 官方：中证指数/CICS；三方：新浪/腾讯；本地红利工作簿 | DB `dividend_*`、`data/dividend/raw`、大土豆/红利专区 | 工作日 19:30，20:30 重试，补跑 |
| 设置 `/settings` | `config.json` + 各服务只读状态 | `data/config.json` | 手动保存、调度热应用 |

子面板：市场温度（红利数据+10Y 国债派生，红利后钩子）、融资余额（交易所官方+金十历史兜底，并入量能刷新），无独立侧栏。

诚实降级：全部缺失写 `null/—/待披露`，不写 0；多源失败标 `degraded/stale` 并保留旧快照。

可复用端点（不重复造）：`/api/leek/days/{day}/html|png`、`/api/national-team/latest/html`、`/api/reports/{id}` 与 `/files/{name}`、`/api/research/jobs/{id}/files/{name}`、`/api/dividend/framework|files|workbooks`。注意：韭菜端点依赖 DB 台账，仅归档未入台账的日期只能“打开目录”，页面需如实标注。

## 3. 页面设计

「系统地图与数据说明」分节，内容顺序：① 诚实声明（只读统计、缺失不写 0）；② 数据根（Vault/06/backend-data 说明/大土豆，路径、存在性、复制、打开目录；`data_dir` 标注含 secrets，不提供打开）；③ 实时统计（06 三个子目录文件数/字节、备份数量单列、DB 计数）；④ 模块清单（入口 Link、来源徽标、存储、刷新、打开目录）；⑤ 索引（最近韭菜 HTML/长图、国家队最新看板、研报库最近 5 篇、本地文档：巴菲特 SKILL、韭菜规范、红利框架、00-总架构）；⑥ 维护约定。空态用“尚未生成/未找到目录/索引为空”，不是 0。390 单列、路径 `break-all`、按钮≥32px；暗色沿用现有 token；不加依赖。

**打开本地资源**：`POST /api/system-map/reveal`，body 仅 `{"key":"leek_dir"}`，要求 `Content-Type: application/json` 且 `X-VOS-Action: reveal`（强制预检，降低跨站简单请求风险）；key 只查 registry 白名单；服务端 `relative_to` 校验后调 `explorer /select,`；错误：400 未知 key/缺头、403 不可打开（如 data_dir）、404 路径不存在、500 打开失败。查看文档另设 `GET /api/system-map/doc/{key}`，仅白名单 md/txt、≤1MB。复制路径用 `navigator.clipboard`，失败则显示可选中路径。

**维护机制**：registry 为唯一源；`test_system_map_covers_modules` 遍历 `MODULES`，缺条目即失败；Definition of Done 增加“新增模块必须补 registry + 测试 + README”，防止“只加页面不加地图”。

## 4. 执行 Spec

**后端（新增/修改）**
- 新增 `VOS/backend/app/services/system_map.py`：`MODULES`、`SYSTEM_MAP`、`build_payload()`、`resolve_open_key()`、`open_path()`（可注入，测试禁止真启动 Explorer）、文档白名单。
- 新增 `VOS/backend/app/routers/system_map.py`：`GET /api/system-map`、`POST /api/system-map/reveal`、`GET /api/system-map/doc/{key}`；在 `VOS/backend/app/main.py` 注册；`VOS/backend/app/routers/system.py` 改为从 service 导入 `MODULES`，`/api/modules` 输出保持不变。
- `GET /api/system-map` 恒 200，字段：`version, generated_at, notice, roots[], modules[], stats{subdirs[],db{}}, indexes{leek,national_team,reports,docs[]}`。`modules[]` 含 `id/name/path/desc/sources[{name,type:official|third_party|local}]/fallback/storage[]/refresh{auto,manual_api,catch_up}/endpoints[]`；`indexes.leek` 含 `date,status,html_url,png_url,online,note`；`reports.latest` 含 `id,name,code,report_date,source,detail_url`。
- 统计口径：递归统计 06 三个子目录；主统计排除 `*_backup-*` 目录与 `*.bak-*` 文件并单列 `backup_count`；目录缺失 `exists=false、file_count=null、bytes=null`；不跟随符号链接；超 2 万条目截断并标 `truncated`；段内异常写 `error`，不拖垮整页。
- 测试 `VOS/backend/tests/test_system_map.py`：模块覆盖 `/api/modules`、字段完整性、缺失目录诚实降级、备份排除、reveal 白名单/穿越/缺头拒绝（monkeypatch opener）、响应不含 `secrets`、doc 白名单、`/api/modules` 回归。

**前端（新增/修改）**
- 新增 `VOS/frontend/src/lib/systemMap.ts`（类型、`useSystemMap`、`revealPath`）、`VOS/frontend/src/components/settings/SystemMapSection.tsx`。
- 修改 `SectionNav.tsx` 注册 `{id:"settings-map",label:"系统地图"}`；`Settings.tsx` 挂载分节并处理 hash 深链滚动（`scroll-mt` 已有）；`Sidebar.tsx` 脚注加“系统地图 →”小链。
- 交互：加载骨架；整体/分块错误 `CardNotice` + 重试；行内“打开目录/复制路径/打开报告”；成功/失败提示；缺失链接禁用并说明原因；不渲染任何 `file://`。

**验收**
1. `/api/system-map` 200，10 个 MODULES 全部有条目且 name/path 一致。
2. 缺失目录显示“未找到/未生成”、计数为 `—` 而非 0；备份数量独占字段。
3. 最近韭菜/国家队/研报链接 200（有文件时）；无文件时给出可读降级且不伪造。
4. reveal 合法 key 能在本机打开 Explorer；`../`、绝对路径、未知 key、缺自定义头均被拒；测试不弹窗。
5. 响应无 `secrets`、无任意文件下载面。
6. `/settings#settings-map` 直接访问并定位；390 无横向滚动；亮/暗色可读；现有设置保存回归通过。
7. 全量 `pytest -q` 离线绿；06 与 backend/data 无任何写入；无新依赖。

## 5. 风险与回退

- 统计慢/权限错误：仅扫 3 个本地目录、限条目、段内报错降级。
- Explorer 启动失败或窗口在后台：返回 500 并提示复制路径，不重试轰炸。
- 本机恶意进程仍可直接调用本地 API（无登录是现状）；自定义头+JSON 只防浏览器跨站，不宣称是本机安全边界。
- registry 漂移：覆盖测试 + README 清单 + 分节维护说明。
- 回退：移除新路由注册与设置分节即可，零数据副作用；不涉及 DB 迁移。
