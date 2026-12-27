# 独立投研复核 · 验收与反馈

**2026-12-26　已在本机估值工坊启用。** [美的集团研报详情](http://127.0.0.1:8770/reports/e92b0620f174) 中，原内部核验通过，独立复核暂缓当前评级和安全边际。原稿内容可读。重新复核仍是快照 80，没有重复建档，也未代替用户签字。实测窗口内没有排队或运行中的任务，重启前已做 SQLite 备份，quick_check 通过，文件为 `backend/data/valuationos.db.bak-independent-20261226-130807`。

## 产品验收

|检查项|结果|
|---|---|
|对照样本|三情景每股 69.13、113.90、171.84 元均可复算。系统另外发现 2 项重要分歧、5 项待核对。详情列出原文行、依据、影响和处理建议。|
|事实与口径|在[2026 三季报](https://static.cninfo.com.cn/finalpage/2026-10-30/1225645132.PDF#page=4)中确认公司对公允价值变动与投资收益的解释不同。对照[2025 同季报表](https://static.cninfo.com.cn/finalpage/2025-10-30/1224767336.PDF#page=6)，四项应收同比 −6.35%，存货同比 +17.86%。[半年报附注](https://static.cninfo.com.cn/finalpage/2026-08-28/1225533135.PDF#page=166)可供受限资产估计参考。|
|临界评级与净金融资产|原评级最低边际为 15%，在其他参数固定时 WACC 约 8.092% 即跨档。2,100 亿元股权桥若减少 5%，每股约 112.49 元，已低于维持原评级所需的 112.59 元。折价为压力测试假设。|
|冲击持续期|单年下调 15%–20% 时约 113.02–113.24 元，后续全部年度和终值一并下调时约 96.73–101.02 元。原文直接写约 95–100 元，少了持续期说明。|
|更正与防误报|仅在临时副本更正第 183、392 行，状态从 hold 变为 review。保留其他疑点和原快照。不同代码、报告期、币种、未来披露均不能借用美的证据。另用合成证券和替换金额验证判断跟随数据。|
|任务与人工反馈|任务完成前出现重要分歧，部分完成并保留文件。续跑带入待处理问题。登记复核仅移出待办，原评级限制保留。重开、旧快照冲突、无效报告剔除及首次升级均通过。|
|真实环境|已验证健康接口、本机新版前端、筛选、单篇复核及再次执行的幂等性。UI 截图为临时数据库，快照号与真实库不同。关闭待办、修改副本、模拟任务等实验没有写入个人数据库。|

## 测试记录

- 在 ValuationOS 运行 `backend/.venv/Scripts/python.exe -B -X utf8 scripts/test_isolated.py`，末轮 **1,094 项通过**。有一条 Starlette 测试依赖弃用提示。首轮有一条既有红利测试在周六把周六当成日线交易日，已将该测试的模拟交易日与最后一个样本工作日对齐，未改红利生产逻辑。
- frontend 运行 `npm.cmd run build`，TypeScript 与生产构建通过。Vite 提示主脚本超过 500 kB。
- 在临时库执行 `backend/.venv/Scripts/python.exe -B -X utf8 scripts/test_research_ui.py`。末轮桌面与手机端共 12 次视口宽度检查均无横向溢出。另实测分歧筛选、定位原文、查看出处、关键试算、重跑、人工登记和刷新回读。[桌面复核面板](C:/Users/Administrator/.codex/visualizations/2026/12/16/01a27d85-cc85-72d3-901f-33a4a358ba84/独立复核验收/midea-review.png) · [手机复核面板](C:/Users/Administrator/.codex/visualizations/2026/12/16/01a27d85-cc85-72d3-901f-33a4a358ba84/独立复核验收/mobile-midea-review.png)。
- 美的研报与结构化底稿在测试前后逐一对照 SHA-256，未改变。未让付费模型重新生成研报，工作流的生成与续跑用模拟执行器和已归档产物验收。

## 边界与后续反馈

本版内置的独立披露样本覆盖美的集团 2026 年第三季度，通用试算与底稿检查可复用于其他报告。每次运行使用本地证据，不会联网自动搜集其他公司的公告。新公司需补充披露摘录或人工登记依据。原稿为自由文本时只识别明确的局部表述，定性判断不能由规则背书。后续应积累复核人确认、排除和保留的案例，分别跟踪误报、遗漏与异常复现情况。

[操作说明](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/docs/product-loop/20261226-independent-review/02-execution.md) · [完整复核结果](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/docs/product-loop/20261226-independent-review/03-midea-review.md)
