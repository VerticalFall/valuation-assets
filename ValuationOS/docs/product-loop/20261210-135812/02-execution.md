# 两市量能模块执行记录（2026-12-10）

> 用户确认：单开 /volume；沪市+深市股票成交额；分位+放量缩量+位置参考；挂接现有刷新流程。
> 基线：约 139 项未提交；不提交、不推送、不回滚。

## V1 · 后端：数据/统计/API/刷新（完成）

执行代理 `exec-volume-backend`（a2c5c9b46ec27d86d）。

### 新增
- `services/volume/{fetch,store,stats,refresh,overview}.py`、`routers/volume.py`。
- DB `market_volume_daily`、`volume_refresh_runs`；`backend/data/volume/`。
- 测试 3 文件 43 用例 + 腾讯真实 fixture（各 1438 行）。

### 修改
- `pipeline.py` 韭菜 post-run hook；`main.py` 注册路由/红利 hook/启动补跑/中断清理；`config.py` data/volume；`db.py` 建表。

### 实测
- 腾讯回补 **1438 行**（2021-01-04→2026-12-09），0 空/0 零/0 缺失，29.0s，manual succeeded。
- 锚点：2024-09-24 9,713.4、2024-10-08 34,519.4、2026-01-14 39,413.9、2026-06-22 37,372.0、2026-12-09 14,218.2 亿；与 leek 三处重叠 diff=0。
- 最新：1y 分位 2.4、3y 41.3、5y 64.8、z -1.49、MA20 16,391.1、MA60 16,745.7、MA250 23,206.4、量比 86.1%、同比 -25.3%。
- 事件 33 段；2026 五段高量（含 1/6–1/29 峰值 3.94 万亿、位置 96.3%）。
- 测试 **436 passed**（393+43）。
- 重启 PID **21224**；启动补跑 skipped already_current；overview 1y/3y/5y、refresh 202/status、旧接口正常。
- 未新增调度器/设置卡；15:10/19:30/启动/手动挂接；未触发 live 研究/韭菜/国家队。

### 遗留
- 15:10 hook 尚未实盘观测（今日 15:10 后看 auto run）。
- 东财备用 amount 单位未在线复核；腾讯主源正常。
- `/api/modules` 尚未加 volume（V2 加入口，避免死链）。

## V2 · 前端：两市量能页面与入口（完成）

执行代理 `exec-volume-frontend`（a39b58da7bd03cdcd）。

### 新增
- `pages/Volume.tsx`、`lib/volume.ts`；`components/volume/{VolumeChart,VolumeIndexChart,VolumeStats,ExtremeEvents,VolumeSummaryBar}.tsx`。
- 主图 1 年柱状/3、5 年面积 + MA20/60/250；事件区间/峰值点；上证副图独立 y；tooltip；范围/指数/极值开关；事件表 15/33；统计 1/3/5 年；口径/来源/免责；手动刷新（未点击）。

### 修改
- `App.tsx` `/volume`；`Sidebar.tsx` 静态合并“量/两市量能”到韭菜后、国家队前（后端 modules 仍 8，幂等）；`Home.tsx` 市场温度下摘要条；`Leek.tsx` 状态行量能入口。

### 验证
- 构建：`index-DK312mnG.js` 800,093 B / `index-9svf6H0o.css` 67,703 B；无新依赖。
- CDP 96/96：/volume 1440/390 亮暗 docSw=innerWidth；14,218.2/2.4/41.3/64.8/-25.3；MA 16,391.1/16,745.7/23,206.4；事件 1/14 3.94 万亿、6/22 3.74 万亿、2024-10-08 3.45 万亿；展开含 2024-08-07→09-18 低量段；首页摘要/韭菜入口；回归 8 页 0 错误；POST 刷新 0 次。
- 未点击手动刷新、未触发运行；未改后端/未提交。

### 遗留
- 历史图内分位/z 为近似（最新点用 API 精确值）；手动刷新仅代码审查未真机点击；`/api/modules` 仍无 volume（前端静态合并）。
