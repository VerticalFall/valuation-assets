# 本轮执行记录（红利/研报库/定时/门户，2026-12-09）

> 用户确认：红利+研报库+定时+门户；核心 4 指数 + 4 ETF；定时可编辑+热应用；门户/研报库都做。
> 基线：93 项未提交；不提交、不推送、不回滚。

## E1 · 红利后端（完成）

执行代理 `exec-dividend-backend`（aaf79900608d36e46）。

### 数据与存储
- 新增 8 张表：`dividend_index`、`_daily`、`_snapshot`、`_weight_snapshot`、`_industry_snapshot`、`dividend_etf`、`dividend_etf_basket`、`dividend_refresh_runs`；原始缓存 `backend/data/dividend/raw/{run_id}/`。
- 新增 `services/dividend_data.py`（akshare/CICS/指标）、`dividend_store.py`、`dividend_refresh.py`、`dividend_scheduler.py`。
- 核心 4 指数：000922/H30269/930955/CSPSADRP；4 ETF：512890/563020/515100/562060。
- 真实刷新 succeeded（56s）：权重日 11-30，样本 100/50/100，权重和 100%；CICS 覆盖 000922 99.59%；PE/全收益/股息率/行业/ETF/PCF。
- H30269 `methodology_version` + `methodology_effective=2026-12-14`、`weight_asof=2026-11-30`，compare 有切换警告；S&P 仅手工 factsheet（2025-11-28）+ 562060 PCF，manual/stale。

### 指标与 API
- 三把尺子：5 年 ln 趋势带/z（000922 5447/5641/5843,z=-0.69）、PE 5/10 年分位（98.2/83.4）、手工盈利修正带（保留工作簿口径）。
- API：overview/compare/index/etf/search/refresh(+status)/runs；旧 framework/workbooks/files 保留；字段带 asof/source/manual/stale/coverage，不写 0。
- 搜索别名/拼音：“低波50”→H30269、“标普红利”→CSPSADRP/562060、“512890”。

### 定时热应用
- 红利 19:30 + 20:30 重试 + 启动补跑；`dividend_enabled/cron/retry_cron`。
- `GET /settings` 新增 `schedules`（韭菜/国家队/红利，时间、next_run/未来 3 次、env_overridden、editable）；PUT 接受 schedules 并热重排，校验/原子写/失败回滚；无需重启。
- config 保存改原子写；修复环境变量覆盖值误持久化缺陷。

### 验证
- 全量测试 **300 passed**（含 E2 55、E1 31）。
- 重启 PID **26792**；overview/compare/index/etf/search/refresh/status/runs/settings.schedules/旧 workbooks 全部 200；next_run 12-10 15:10/21:30/19:30；同值 PUT 热重排成功。
- 副作用：重启触发一次国家队 catch-up（23:49-23:51，degraded，份额日 12-09），按既有补跑逻辑；未删除/覆盖旧文件。

## E2 · 研报库清洗与 API（完成）

执行代理 `exec-reports-clean`（aa6f4101591a33265）。

- 扫描规范化：代码/市场/标题；A股/港股/美股/韩股；raw 字段保留；quality int/null；confidence 0-100 + label；同日同公司 version/is_latest；幂等。
- 37 行迁移（备份 `valuationos.db.bak-20261209-234202`）：3 份脏数据修复（600519.SH/A股、000333.SZ/A股、AAPL/美股）；宁德 2 条版本化；代码>12=0、市场白名单外=0；204 产物文件未动。
- API：`/reports` 支持 market/q/source/rating/sort/latest_only/all_versions/limit/offset + total/counts；详情加 `versions`；旧参数兼容。默认最新版 total=36，全部 37。
- 新增 `test_reports_normalize.py` 55 个测试；回归通过。
- 未重启；E1 的重启已加载新代码（E2 先完成）。

## E3 · 前端（进行中）

- 红利页（概览/对比/数据与来源）、门户三卡、研报库分组卡片/筛选/移动端、报告详情移动端、设置定时任务编辑 UI。

## E3 · 前端（完成）

执行代理 `exec-dividend-frontend`（ac0dc3167a553d922）。

### 新增
- `components/dividend/{common,DividendSearch,OverviewCards,ComparePanels,FrameworkData}.tsx`：API 类型/格式化、搜索、4 指数+4 ETF 卡、编制差异/行业占比/前十大/三把尺子/ETF 篮子、框架文档与数据来源。
- `components/MarkdownBody.tsx`：Markdown 表格自动横向容器。

### 修改
- `Dividend.tsx`：概览/对比/框架与数据三页签，`?tab=` 可分享；默认 000922+H30269，最多 4；搜索联动；手工盈利修正带仅 000922（5332–5420/6378–6483，2026-10-13，标注手工）；H30269 12-14 警告；S&P 手工说明；免责声明。
- `Home.tsx`：今日仪表盘三卡（韭菜五温度计/国家队规模+净申购+日期/红利 PE+DY+银行占比），独立降级；最近研报短 market。
- `Reports.tsx`：市场/来源/评级/排序/最新版-全部版本；分组台账/390 卡片；来源徽标/质量/置信度/版本；36/37 切换。
- `ReportDetail.tsx`：摘要头、版本切换、h2 目录、`?tab=` 深链、移动端产物折叠、PDF 70vh、回到顶部；390 表格滚动。
- `DailyTasksSection.tsx`：三卡可编辑（启用/主跑/重试/cron 只读/next_run 未来 3 次/上次状态/环境覆盖），PUT settings 同值保存+热应用；字段错误定位。
- `index.css`、`lib/api.ts`、`Settings.tsx` 说明。

### 验证
- 构建：`index-DuAgBGXQ.js` 666.75 kB / gzip 210.40；`index-B5HndjqX.css` 54.26 kB。
- CDP 390：docSw=390；/dividend、/、/reports、/reports/{id}（md/xlsx/pdf）、/settings、回归页面 0 exception/console/4xx。
- 红利：4 指数/4 ETF、三把尺子、行业条、前十大、搜索“低波50/512890/标普红利”、12-14 警告、S&P 手工。
- 研报：默认 36、全部 37、评级“便宜”3 份、来源/市场计数；390 卡片无横向滚动。
- 设置：同值保存成功，三任务时间未变、next_run 未变；未触发运行。
- 未重启后端、未触发红利刷新/研究/调度；未提交。

### 遗留
- 手工盈利修正带为前端静态常量，工作簿更新需手工同步。
- 12-14 后需真实刷新一次写入新编制权重。
- CSPSADRP 恒手工/滞后；历史股息率分位未做。
- 报告详情“数据截止”无 API 字段，显示“—”。
- 环境变量覆盖场景未实测（仅代码/接口逻辑）。
