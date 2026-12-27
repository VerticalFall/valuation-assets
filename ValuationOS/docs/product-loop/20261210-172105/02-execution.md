# 海外与商品/融资余额执行记录（2026-12-10）

## M1 · 后端（完成）

执行代理 `exec-macro-backend`（affae26eda49804c9）。

### 新增
- `services/margin/{fetch,store}.py`、`services/macro/{fetch,store,stats,refresh}.py`、`routers/{margin,macro}.py`。
- 4 表：`market_margin_daily`、`macro_asset_daily`、`macro_rate_events`、`macro_refresh_runs`。
- 测试 47 个（+fixtures）。

### 修改
- `db.py` 建表；`main.py` 注册路由/hook/补跑；`system.py` MODULES 增 volume、macro；`volume/refresh.py` 加 margin 阶段；`config.py` 目录。

### 实测
- 融资：1,438 行（2021-01-04→2026-12-09），backfill_remaining=0；2026-12-09 沪 11,490.9/深 10,407.7/合计 **21,898.7 亿**；1 年 -11.9%。
- 宏观：47,800 行/11 series/5 年 ≥1,248 点；美债 4.70/4.78/4.92/5.31；标普 7,258.07；纳指 24,063.38；金 3,832.58；Brent 90.00；铜 568.95；DXY 104.5666；VIX 20.73；金油比 42.58；Fed 2026-12-10 +25bp→4.00–4.25。
- 测试 **483 passed**（436+47）。
- 重启：子进程 4832 监听；启动补跑中 volume/margin/macro 处理；未手动触发研究/国家队。
- API：`/api/margin/overview`、`/api/macro/overview|refresh|status`；`/api/modules` 增 volume/macro；GET 只读、stale/缺口/不写 0。
- 无新调度器/设置卡；挂接 leek/dividend/启动/手动。

## M2 · 前端（完成）

执行代理 `exec-macro-frontend`（a99e9b26743d57c47）。

### 新增
- `lib/margin.ts`、`lib/macro.ts`；`components/volume/{MarginChart,MarginPanel}.tsx`；`components/macro/{YieldsChart,FedEvents,EquityCompareChart,CommodityCards,MacroSummaryStrip}.tsx`；`pages/Macro.tsx`。
### 修改
- `App.tsx` `/macro`；`Sidebar.tsx` fallback macro（海）/顺序去重；`Home.tsx` 量能条后摘要带；`Volume.tsx` 融资面板 + 刷新文案。
### 验证
- 构建 `index-U0CuloXT.js` 850.96 kB / gzip 256.16；`index-tLx3u7U4.css` 68.93 kB；无新依赖。
- CDP 95/95：/volume 融资 21,898.7/沪 11,490.9/深 10,407.7/1 年 -11.9%/分位 4.8/60.3/76.2、T+1、独立 y、无双轴、390 无溢出；/macro 美债 4.70/4.78/4.92/5.31、Fed 2026-12-10 +25bp、美股归一化 base=100、5 商品/金油比 42.58、事件 1y=3/3y=8/5y=19、390/暗色；门户摘要 5 读数独立降级；导航 leek→volume→macro→national；回归 9 页 0 错误。
- 未点击刷新、未触发 live、未重启后端、未提交。
### 遗留
- DXY 显示 104.57（API 2 位）；移动端 Fed bp 文本隐藏（事件表保留）；刷新未实点；免责声明含否定式关键词（语义正确）。
