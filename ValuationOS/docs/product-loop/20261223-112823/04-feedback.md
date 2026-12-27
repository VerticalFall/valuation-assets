# 04 · 产品反馈：剩余 P1 研究可信度整改（2026-12-23）

## 一句话结论

上一轮剩余的 5 项 P1（评级词表 + legacy 待办、红利看门狗 too_late、韭菜旧 50、research.json/quick、发布前闸门 + 重跑/标记无效）全部完成；首轮独立验收仅 #5 quick 安全边际子门禁一处 FAIL，修复后复验 **PASS**。首页待办从 36 降到 16，旧评研报空评级从 4 降到 1（仅多公司表“存储三巨头”），看门狗不再整晚刷 too_late。

## 做了什么

- **#4 评级词表 + legacy 待办**：`RATING_RE`/`_RATINGS` 补 偏贵/很贵/极度昂贵/极贵/非常贵/高估（排除“高估值”）；`audit_status=pending` 排除 legacy-only，新增 `legacy`（旧稿提取）与 `counts_by_audit`；Reports 新“旧稿提取”筛选项与计数，Home 待办改“待处理的研报 16”；重扫真实库：rating 空 4→1、pending 36→16、legacy 20、review 34、blocked 3（最新版 2）。
- **#6 红利看门狗**：retry 仅 20:35–21:00 窗口，final 仅 22:50–23:55；21:00 后不再返回 retry / 无 too_late 噪声；33 例假时钟测试。
- **#7 韭菜旧 50**：12-10 `score_summary 3/5 mean null`；Leek 趋势/LeekDay/Volume 均走 `score_summary`，旧 50 只保留在原始归档；UI 显示缺失与提示语。
- **#5 research.json/quick**：quick 最小必填（schema_version/mode/code/report_date/price_date/price/shares/market_cap/rating/base_value）；confidence/score_scheme 可 null，完整 DCF/quality 可缺省不误判；价格/前视/单位/股本/市值/评级/基准/正文交叉门禁仍生效；full 严格保持。修复 quick 省略 margin 时正文安全边际漏检（现 review/export_conflict）与 quick 无 currency 正文误阻断。
- **#2 发布前闸门 + 重跑/标记无效**：新增 `report_invalidations` 表与 `POST /api/reports/{id}/invalid`（reason 1–300）、`/invalid/clear`；`POST /api/reports/{id}/rerun` 必须 `confirm=true`、新建同日 `-3` 目录、不改旧文件、不传旧评级；无效报告不显示评级、不计 pending/评级分面、重扫保留、可撤销；新任务完成前本地审计 blocked→partial/failed + “核验阻断”，非 legacy review→partial + “待复核”；前端详情/列表/任务页按钮、徽章、确认、核验横幅。
- 服务 11:45/11:58 重启加载代码；真实库备份 `valuationos.db.bak-20261223-114500`；`report_invalidations` 已建表（0 行）；重扫已执行；未对真实报告执行 invalid/rerun。

## 验证结果

- 首轮：**FAIL**（仅 #5 quick 省略 margin 时正文安全边际漏检；另 currency 过严风险）；其余 #4/#6/#7/#2 与回归/UI/构建全 PASS。
- 修复后复验：**VERDICT: PASS**；独立探针 27/27：quick 无 margin+正文 50% → review/export_conflict，正确 20% → passed；HTML 同样核对；quick 无 currency + 正文人民币/美元 → passed，currency=CNY+美元 → blocked，full 行为不回归。
- 回归：全量 pytest **802 passed**；前端构建 `index-BWGqwp6P.js` / `index-NK29gkqb.css`（hash 不变）；30 次 headless 加载 0 溢出/0 console/pageerror/0 非预期 4xx/0 非 GET；只读 API 正常。
- 临时 DB 副本验证 #2：invalid/clear/rerun/闸门/重扫保留/原文件 sha256 不变/旧评级不进入 rerun；真实 DB/vault 未写；git status 260 未提交。

## 指标变化

- 首页待办：36 → **16**；legacy（旧稿提取）：20；review 34；blocked 3（最新版 2）；rating 空 4→**1**（存储三巨头，保持空可解释）。
- 后端测试：753 → **802 passed**（本轮新增 49）；前端构建 `index-BWGqwp6P.js` / `index-NK29gkqb.css`。
- 服务：PID 6796/19148，`/api/health` 200；DB 33 表；备份 2 份（DB/config）。
- 12-10 韭菜：有效 3/5、均值空；旧 50 仅归档。

## 遗留与下一轮建议

- 非阻塞：quick JSON margin=null 时 export_conflict 文案可把“research.json 为 0.2”改“复算 0.2”；`audit_status=invalid` 默认 latest，非最新版需切“全部版本”。
- 真实 rerun 未触发（需用户确认并消耗模型额度）；真实 invalid 未标记（表 0 行）；旧稿提取 20 份不改写。
- 下一轮可选：服务器部署/本地同步（朋友服务器/云）与微信/QQ 机器人通知联通（需服务器信息/小Q文档）；情报台 2026-12-24 09:00 真实定时观察；市场温度历史验证/跟踪扩展仍暂缓。
- 上一轮已完成项：#1 单位阻断、#3 真实库迁移/启动、#4/#6/#7/#5/#2 本轮完成；研究可信度第一批/剩余 P1 均闭环。

## 风险与回退

- 备份：`backend/data/valuationos.db.bak-20261223-114500`；config v4 备份 `config.json.bak-20261223-022617`；旧日志 `server.*.log.prev-20261223-114500/115500`。
- 回退：停服务恢复 DB 备份；回退本轮代码（保留前序改动）；前端回退旧 dist；`report_invalidations` 为纯元数据表，回退不影响历史报告文件。
- 未提交 git（260 项保留）；未改 vault；服务运行中。
