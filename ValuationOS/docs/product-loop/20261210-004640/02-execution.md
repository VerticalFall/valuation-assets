# 本轮执行记录（图表化 + 大霄指标，2026-12-10）

> 用户流程：PM 定调 → 执行 → 检查。PM 定调已落盘 `01-pm-review.md`。
> 基线：107 项未提交；不提交、不推送、不回滚。

## F1 · 后端：市场温度/红利温度/序列（完成）

执行代理 `exec-charts-backend`（ae2f8aca6e44535cd）。

### 新增
- `services/market_temp.py`：HS300 000300 日线/PE/成交额 + 10Y 国债 + 五因子（pos30/ma20/mom15/val25/heat10）+ 区间/贡献/股债利差/历史顶底/四大风向标。
- `services/market_store.py`：`backend/data/market/snapshot.json`、history、runs 原子写。
- `services/market_refresh.py`：刷新编排（锁/202/状态），随红利刷新 19:30 后置 hook；国债降级。
- `routers/market.py`：`GET /api/market/temperature`、`?full=1`、`POST /api/market/refresh`、`GET /api/market/refresh/status`。
- 测试 `test_market_temp.py` 25、`test_dividend_temperature.py` 11 + fixtures。

### 修改
- `db.py`：`dividend_index_daily` 增 `amount REAL`（幂等）；`dividend_data.py` 解析成交额；`dividend_store.py` 写 amount/红利温度/`daily_series`；`dividend_refresh.py` post-run hook；`main.py` 注册；`routers/dividend.py` 新增 `GET /dividend/index/{code}/series`。
- overview/compare 的 index item 追加 `temperature`（CSPSADRP manual、amount 缺失 partial）。

### 实测
- 测试 **336 passed**（300+36）。
- HS300：3995.85、PE 13.07；pos 44.0 / ma 18.3 / mom 25.3 / val 47.9 / heat 35.3；**temp 36.2**；prev 38.1、20d 40.2；10Y 1.5368%；股债利差 6.11pp；红利利差 9.45/10.02/9.16。
- 红利温度：**000922 60.1 / H30269 65.1 / 930955 70.6**；CSPSADRP manual；amount 回填 4,114 行/指数。
- 历史顶底 8 点 + 1 view；网站参考 36.4 仅放 reference。
- 真实刷新 succeeded；后端重启父 19284/监听 **4264**；health ok；启动 catch-up 均 before_cutoff 跳过；国家队最近仍为 23:49 degraded。
- 冒烟：market/temperature、full=1、refresh/status、dividend series、overview/compare、旧接口全部 200；未知 404、points>260 422。
- 已知：ETF 份额上游列名变化 → 红利刷新整体 degraded、overview 顶层 stale；指数/温度不受影响，F2 应按 `indices[].stale` 显示。

## F2 · 前端：白面板/图表化三页/门户（完成）

执行代理 `exec-charts-frontend`（ab4c27d3fd4d1a7d2）。

### 新增
- `index.css` panel/state/up/down/danger/success/warning/muted token（亮暗）；`lib/tone.ts`、`lib/market.ts`。
- `components/ui/{Panel,StateNumber,ColorLegend,DetailsBlock}.tsx`。
- `components/charts/{Gauge,Thermometer,TrendChart,PriceBandChart,PePercentileBar,IndustryBars,CumulativeFlowChart,DailyNetBars,Sparkline,FactorBars}.tsx`。
- `components/market/{VaneStrip,HistoryMarkers}.tsx`。
- 重写 `NationalTeam.tsx`、`Leek.tsx`、`Dividend.tsx`、`Home.tsx`；配套状态/质量/日历/补跑组件改为功能色。

### 视觉
- 白面板/暗色实心卡，棕色背景保留；固定图例“绿=低/冷/便宜；黄=中性；红=高/热/贵；带 +/- 涨跌用红涨绿跌；灰=未验证”。
- 信息层级：结论 → 大数字 → 主图 → details。
- 国家队：累计净申购面积线（110 日，末点 6,902.2）、每日净申购红正绿负柱、总规模 11,770.4、昨日 -13.5、待披露；删除 iframe，保留归档链接；运行/历史下沉。
- 韭菜：市场温度 36.2 仪表（因子/prev/20d/HS300/参考 36.4）、五温度计 42/30/47/82/53、均值 50.8、历史 8 期 6 期降级；日历/状态/质量/台账 details。
- 红利：主卡价格带/PE 分位/回报/温度、温度条 60.1/65.1/70.6、三把尺子、行业条、ETF 紧凑表、H30269 警告、CSPSADRP 手工；对比页图表优先。
- 门户：市场温度 Hero + 三卡迷你图；历史顶底 8 点 + view 时间轴；四大风向标 2/4。
- 构建：`index-B4N80cRn.js` 721,548 B、`index-CALXRmLy.css` 62,703 B。
- CDP 26 次：0 console/exception/4xx；390=390；亮面板 #fff、暗 #16242c；颜色/数值命中；回归页面正常；未触发 live、未重启。

### 遗留
- payload daily.net 末点 -13.7 vs 摘要 -13.5（0.2 亿舍入）；主 KPI 用摘要。
- 市场温度火花线为周度抽样，末点 36.16 vs 顶层 36.2。
- 价格带为 5 年常数带宽，不是时变滚动带。
- 国家队 110 日不称“长期”。
- ETF 顶层 stale 仅展示“份额源待核”。
