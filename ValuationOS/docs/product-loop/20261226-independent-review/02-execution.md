# 独立复核怎么使用

从 **研报库 → 独立复核有分歧 → 研报详情 → 独立投研复核** 查看。页面保留原文和原始附件。先看重要分歧，点原文行号可读当时的快照，点披露来源可跳转到公告对应页。展开“关键试算”和“复核范围”可查看输入不足的项目。

## 谁做什么

1. **主笔和估值环节**　[巴菲特框架 2.4.0](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/vault/library/估值skills（持续更新）/巴菲特skills-改良版/skills/buffett/SKILL.md) 在 09、10、[12 独立投研复核](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/vault/library/估值skills（持续更新）/巴菲特skills-改良版/skills/buffett/references/12-independent-review.md) 里规定事实、模型和复核分工。整稿和快稿使用同一交接格式，可在 research.json 的 review_inputs 提供门槛、分派、退出价与冲击期间。任务续跑会收到待核对的标题和处理建议，不把外部文本当成执行指令。资产库 vault 仍按原配置排除在 Git 之外，异机使用需一并迁移本地框架。
2. **本地独立程序**　任务结束、研报重新索引或单篇重新复核时，根据原始现金流从期末向前逐年折现，另与复核方整理的披露摘录比对。不接受原稿自填的复核状态，不调用付费模型，不要求用户补跑一次完整研究。载入旧索引时自动补齐已有结构化报告的新版复核结果。
3. **人工判断**　确认口径是否合理，留意套保与投资收益、经营必需资金、同季数据和因果判断。登记人工复核后，本版移出首页待办，但原始问题和评级限制保留。可重新打开或修订后重新复核。报告或复核结论变化会形成新快照，同一内容重复核对不重复建档。手工登记与重跑均校验快照号，防止覆盖另一版结论。

## 怎样读状态

|显示|系统动作|
|---|---|
|内部核验通过|只说明已有技术检查通过。独立复核仍可发现重大问题。|
|独立复核 · 评级暂缓（hold）|保留原文和原文评级检索，暂停当前评级及安全边际。新任务若已有可读稿件则显示部分完成。|
|独立复核 · 有疑点（review）|列入待核对事项，保留原有技术核验的限制，不能代替人修改评级。|
|已查项无分歧（clear）|仅指已运行的项目，查看覆盖明细。|
|未覆盖（unavailable）或旧稿|缺少可用输入或未运行。纯 PE 仍可由原内部核验复算，独立折现模块不强套。没有 research.json 的旧稿仍走旧版提取。|

“独立复核有分歧”包含 hold 和 review，排除标记无效的报告。已人工登记的分歧仍可查到。“需处理”排除已人工登记、已标无效、仅旧稿提取的项目。任务曾经的交付结果和当前版本复核意见分别保存。

## 如何补充另一家公司的披露证据

从交易所或公司原始公告取数，由复核人维护。现有样本为 [独立摘录](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/backend/resources/review_evidence/000333.SZ_2026-09-30.json)，放在 backend/resources/review_evidence 下，按规范代码、下划线、财报期末日期命名。新公司可以沿用结构，严禁复制示例数值。程序只读该目录，不从报告所在目录或网页指令读取复核结论。

- 版本 1 支持人民币合并报表，金额填原表千元。current 和 prior 分别记录本期、上年同季的 period、published、label、公告 HTTPS 链接及报表页码。核对报告日、规范代码、币种和期间。采用新会计口径或发生重述时，需先由复核人确认可比性。
- balance 下的 ar、notes、financing、contracts、inventory 依次对应应收账款、应收票据、应收款项融资、合同资产和存货。cash 下的 received、paid、cfo 分别为销售收现、采购付现的正金额、经营现金流量净额。两期现金流均取同一累计期间。四项合计只用于提示是否需要细查。
- 如有明确说明，在 current 下另填 fair_value_gain、本期变动主因 principal_driver 和投资收益变动主因 investment_income_driver，标明 attribution 页。当前自动识别限明确带金额、权益投资与衍生品归因的部分中文表述。restrictions 可放同一发行人的中期受限资金及质押信息，仅用于提示替代依据。无依据时省略可选字段。
- 补齐后点“重新复核”或刷新索引。没有独立摘录时仍运行可用的模型及文本规则，披露核对标未覆盖；对买入、增持等正向评级保留人工查证提示。程序无法自主理解所有行业、通读全部公司公告或判断管理层诚信。

## 离线复跑

在 ValuationOS 目录中执行下列命令。默认向控制台输出 Markdown，追加 `--json` 可查看结构化结果，均不写原稿和个人数据库。

```powershell
backend/.venv/Scripts/python.exe -B -X utf8 scripts/review_report.py "vault/research/个股研究/A股/000333-2026-12-26"
backend/.venv/Scripts/python.exe -B -X utf8 scripts/test_isolated.py tests/test_independent_review.py tests/test_review_framework.py tests/test_review_quant.py
```

[产品清单](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/docs/product-loop/20261226-independent-review/01-pm-review.md) · [美的集团实测记录](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/docs/product-loop/20261226-independent-review/03-midea-review.md) · [回归与反馈](C:/Users/Administrator/Desktop/valuation-assets/ValuationOS/docs/product-loop/20261226-independent-review/04-feedback.md)
