# 03 · 独立验收报告：真实库迁移/启动 + 单位换算阻断（2026-12-16）

测试经理只读独立复验；未修改源码/真实 DB/vault；未触发 POST/live 研究/手工扫描；服务未重启（PID 18012/19432，`/api/health` 200，version 0.7.0）。最终结论：**VERDICT: PASS**。

## 一、条目 3：真实库迁移 + 受控启动

| 验收项 | 结果 | 证据 |
|---|---|---|
| 备份存在/完整 | PASS | `backend/data/valuationos.db.bak-20261216-165651`；sha256 `2cdab1b7f2a2a288e64bf3a669976e18404296142405443c78684a8acb647155`；21,372,928 B；`integrity_check=ok`；26 表、`reports` 21 列、37/6/11 行（迁移前结构） |
| 真实库新增表/列、行数不丢 | PASS | 31 表（+`report_snapshots`、`report_checks`、`tracking_watches`、`tracking_theses`、`tracking_reviews`）；`reports` 23 列（+`audit_json`/`snapshot_id`）；`reports 37`、`jobs 6`、`leek_days 11`；`audit_json`/`snapshot_id` 无 NULL、无断链；integrity ok |
| 迁移幂等 | PASS | 临时副本 A（迁移前备份）：`init_db` ×2 无变化；`initialize_audits` → blocked 3/review 34、快照 37；再次执行零变化。临时副本 B（当前库副本）：重复 `init_db`+`initialize_audits` 与 `scan_all` ×2，行数稳定、快照稳定 38、无异常 |
| 服务 health/API | PASS | `/api/health` 200；`/api/reports?limit=3` 200（36 条最新版）；`/api/leek/status` 200；无缺列报错 |
| 启动自动补跑记录 | PASS | 17:02 启动注册所有调度器；leek 12-16 catch_up 因 legulegu 超时/无缓存失败；volume/macro/market/news 跳过；national_team/dividend 有中断标记与 catch_up；均为网络/正常调度行为，未手动触发 |

**备注**：`report_snapshots` 为 **38**（非 37）：17:02:11 重扫时 v2 audit 由 review→blocked，快照 payload/digest 含 audit，按设计追加快照 38，旧快照 33 保留；重复重扫稳定 38，不继续增行。

## 二、条目 1：单位换算阻断评级

| 验收项 | 结果 | 证据 |
|---|---|---|
| `audit_report` 阻断语义 | PASS | `pytest -q tests/test_research_audit.py` → **21 passed**；边界探针：正确 0.632→passed；1% 容差内→passed；超容差 0.639→blocked（rating/margin=None，保留 raw_rating，含来源/行号/单元格）；10 倍/收入 10 倍/缺失/0 负值→blocked；正文第 8 行错标→blocked；正确正文不误报 |
| 宁德 v2/v1 只读 audit | PASS | v2：`status=blocked, rating=None, margin=None, raw_rating=增持`；5 条 `unit_conversion` blocked（正文第 168 行；`生意与护城河!B7/C7/D7/E7` 对应 2024A/2025A/2026 9M/2026E，匹配 `财务与现金流!E6/F6/H6/G6` 收入）；DB audit 与 fresh audit 完全一致。v1：blocked（legacy review + stale_price blocked + static_summary review；2026-03-16 距报告日 268 天） |
| 真实库重扫状态 | PASS | v2 `7881a15ef3e3`：`rating=增持`（原文保留）、`audit.status=blocked`、`audit.rating=None`、`margin=None`、`raw_rating=增持`、version 2、is_latest 1、snapshot_id 38；v1 blocked；全库 blocked 3 / review 34，audit_json 无 NULL |
| API 展示 | PASS | `/api/reports/7881a15ef3e3`：`display_rating=null`、`audit.status=blocked`、5 条 unit_conversion、snapshots 38(blocked)/33(review)/32(v1 blocked)/5(history)；`/api/reports?limit=100` 宁德最新行 `display_rating=null`；`audit_status=blocked` 最新版 total 2（含 v2），`all_versions=1` total 3（含 v1）；`review` total 34；`passed` 0；v1 详情 `display_rating=null` |
| 未改 vault/前端 | PASS | 300750 两目录 10 文件前后 sha256 全 OK、mtime 仍 2026-12-09；16:50 后源码仅 `research_audit.py`、`test_research_audit.py` 修改；前端源码未改 |

**覆盖面限制（非验收项）**：正文规则仅匹配“销量 X GWh × 单位收入 Y 元/Wh = Z 亿元”特定写法；Excel 扫描前 200 行×前 20 列、标签需精确匹配、表头前 10 行至少 2 个可识别期间；其他排版可能漏检。

## 三、构建、UI 与回归

- **后端全量**：`pytest -q` → **688 passed, 1 warning**（33.65s；StarletteDeprecationWarning 既有）。
- **前端构建**：`npm.cmd run build` → 182 modules，`✓ built in 266ms`；dist 三文件 hash 与构建前完全一致（`index-CA3ax5Kv.js` / `index-qx8mm0sE.css`）；`git status` 245 项与基线逐行一致。
- **UI（Playwright + 本机 Chrome headless，1440×1000，9 次加载全部 200，console/pageerror/requestfailed/4xx+/横向溢出均为 0）**：
  - `/` 门户正常；`/reports` 36 条，宁德行显示“评级暂缓”，无评级印章/无增持；`/reports/7881a15ef3e3` 摘要“报告日评级 = 暂缓”、徽章“评级暂缓”、提示“评级与安全边际已暂停展示…”，首条 issue 显示“正文第 168 行 换算不符…”；
  - `/leek`、`/research`、`/dividend`、`/jobs/19b22ff37568`、暗色 `/reports?theme=dark` 与详情暗色均正常。
  - 截图目录：`C:\Users\Administrator\AppData\Local\Temp\vos_ui_verify_20261216\`（home/reports/report_detail_v2/leek/research/dividend/job_detail/dark 等）。
  - **说明**：详情页下方原始 Markdown 正文仍含“增持”原文（页面注明“仅供追溯”），折叠历史快照 33 评级为增持；页头摘要/徽章/印章/安全边际均为“暂缓”。若验收口径是“页面任何位置不出现增持”，则现状不满足；本次按“保留原文+暂停展示评级”的既有设计判 PASS。
- **回归**：`/api/research/jobs`、`/api/leek/runs`、`/api/settings`、`/api/market/temperature`、`/api/dividend/overview`、`/api/system-map`、`/api/tracking/summary`、`/api/companies/search`（gzmt/300750/贵州）、`/api/reports/.../sheets`/`xlsx`/`md` 均 200；针对性回归 `tests/test_cron_semantics.py test_leek_backfill.py test_research_resume.py test_company_search.py test_research_integration.py test_tracking.py test_scheduler_config.py` → **59 passed**。

## 四、失败项 / 风险与遗漏

- **失败项**：无。
- 风险 1：`report_snapshots` 38（audit 变化导致追加，设计行为）；若要求重扫不增快照，需讨论 digest 是否排除 audit。
- 风险 2：启动自动补跑 leek 12-16 因外部网络（legulegu 超时、无缓存回放）失败；dividend catch_up 仍 running 且 csindex/sse 超时；market/margin 也有超时；均为本机外网可达性，非本轮代码改动。服务保持可用。
- 风险 3：单位检查覆盖面有限（见上）。
- 风险 4：详情页原文/历史快照仍显示“增持”（追溯用）；页头已暂缓。
- 观察：`with db.connect()` 不显式关闭连接，Windows 临时副本清理前被占用，进程退出后可删（非本轮引入）。

## 五、最终状态

服务运行（PID 18012/19432，health 200）；真实库 31 表、`reports` 37 行、audit blocked 3/review 34、快照 38；备份与旧日志保留；`git status` 245 项未提交；测试经理未改源码/真实 DB/vault。
