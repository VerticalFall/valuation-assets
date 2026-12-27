# 02 · 执行记录：Apple 风视觉升级（2026-12-11）

执行层：A1 基础层（tokens/外观/预绘制）；A2 全局组件与动效；A3 图表统一（完成）。
约束：仅前端改动、零新增依赖、未提交 git、未触发同步/刷新/数据写入。

## A1：视觉基础 + 外观设置（完成）

### 改动
- `frontend/src/index.css`：新 tokens（radius/shadow/font/text/duration/ease/space/row/surface-chrome/blur/bg-glow/focus/chart），mica（默认）与 paper 风格包（亮/暗），6 强调色（ledger/pine/cinnabar/graphite/deepsea/indigo），密度 comfortable/standard/compact，动效 standard/lively/reduce；修复 muted 对比度（亮面 mica `#666b72` / paper `#6b675f`）、亮面金 `#7a6318` 与深色账脊 `--color-gold-fixed`、暗色方向红 `#ff8a80`。
- `frontend/index.html`：head 内预绘制脚本写入 `data-theme/theme-mode/accent/style/density/motion`，CSS/模块前执行；容错 localStorage；保留 `?theme=` 仅显示。
- `frontend/src/lib/prefs.ts`：新偏好模型与迁移（`vos-motion: system→standard，reduce→reduce`）、跨标签 storage 同步、恢复默认。
- `frontend/src/components/settings/AppearanceSection.tsx`：风格预览卡（云母白/经典纸感）、6 强调色、密度三档、动效三档、恢复默认；即时生效、键盘可达、aria-pressed。
- `settings/Field.tsx`、`settings/SettingsCard.tsx`：2px 粗边→hairline/token 圆角/焦点环/三级阴影。
- 新增 `ui/Icon.tsx`（15 枚 1.5px 线性图标）、`ui/Badge.tsx`、`ui/Segmented.tsx`。
- `Sidebar.tsx` 金色 token 配套修复。
- 文档：`frontend/DESIGN.md` 重写；`README.md` 增加「外观设置与视觉体系」；本轮截图/工具在 `docs/product-loop/20261211-000454/`。

### 预绘制 / 持久化
- 默认：mica、system、ledger、comfortable、standard；旧 `vos-motion` 迁移；`?theme=` 只强制显示不持久。
- 首帧探针 t≈10ms 即带保存属性（dark/paper/indigo/compact/lively），无“先亮后暗/先纸后 mica”闪烁；跨标签同步/恢复默认实测通过。

### 对比度（82 项全 PASS，详见 docs/tools/contrast-report.txt）
- mica 亮 ink/panel 17.61、paper 18.25；muted 4.84/4.99；亮面金 5.79；6 accent 亮最差 5.20、暗最差 6.33；暗色方向红 mica 7.31 / paper 6.95。

### 构建 / 验证
- `tsc --noEmit && vite build` 成功；`index-CgT_XW4j.js` 897,855 B（gzip 268.93 kB）/ `index-Cegg-uyl.css` 85,125 B（gzip 15.53 kB）；较前版 gzip +5.9 kB（≤15 kB 目标内）；无新依赖。
- 交互自检：6 色/2 风格/3 密度/3 动效、刷新保持、恢复默认、390 无溢出、焦点环 2px accent、Segmented 键盘、reduce 动画≈0；Home/Intel/Settings/Leek/Volume/Macro/Dividend 回归无 console/4xx/5xx。
- 截图：`shots/before/`（改动前 7 张）、`shots/after-a1/`（18 张：appearance mica/paper 亮暗 1440、390、焦点、Home/Intel 抽查）。
- 已知待 A2：Panel/PageHeader/Home 搜索框粗边、空态/骨架、其余设置区粗边、10 个图表的 tick/线宽/描边统一、侧栏底部裁切（改动前已有）、chrome 半透玻璃未上。

## A2-UI：全局组件、动效与页面润色（完成）

执行层：A2-UI。仅前端改动；未改后端/数据/DB；未重启服务；未新增依赖；未提交 git；未触发任何同步/刷新/外部原文；截图只读。

### 改动范围（文件）

- 外壳：`components/Sidebar.tsx`（mica 云母 chrome + 自绘导航图标 + 共享滑动 active 指示 + 导航区滚动/页脚固定 + ≤880px 高度压缩行距，768 下“设置”完整可见；paper 保留汉字印章）、`PageHeader.tsx`（去 `border-b-2`，hairline→渐隐 + 金色短划，标题 display token，移动端印章与标题顶对齐）、`App.tsx`（skip link + main 锚点；路由 280ms 淡入上移沿用 keyed 容器）。
- 共享组件：`ui/Panel.tsx`（token 圆角/hairline/`--shadow-panel`，可选 `interactive` 抬升）、`ui/Icon.tsx`（15→26 枚，含导航/箭头图标）、`ui/Badge.tsx` 接入各页、`ui/DetailsBlock.tsx`（Icon 折叠箭头）、`ui/StateNumber.tsx`（600 字重 + −0.02em + lively 400ms tween）、`EmptyState.tsx`、`Skeleton.tsx`、`settings/SectionNav.tsx`、`settings/SaveBar.tsx`、`AiModelsSection.tsx`、`DailyTasksSection.tsx`、`MonthCalendar.tsx`、`LeekCatchUpButton.tsx`、`LeekStatusCard.tsx`（DataTag→Badge）、`dividend/common.tsx`（DataTag→Badge）、`dividend/DividendSearch.tsx`、`dividend/ComparePanels.tsx`、`dividend/OverviewCards.tsx`、`macro/CommodityCards.tsx`、`macro/FedEvents.tsx`、`market/VaneStrip.tsx`、`volume/VolumeSummaryBar.tsx`、`volume/MarginPanel.tsx`、`volume/VolumeStats.tsx`、`volume/ExtremeEvents.tsx`、`news/NewsCommon.tsx`、`news/HomeIntelSection.tsx`、`news/NewsReader.tsx`、`settings/SystemMapSection.tsx`。
- 页面：`pages/Home.tsx`、`Intel.tsx`、`Leek.tsx`、`Volume.tsx`、`Macro.tsx`、`Dividend.tsx`、`NationalTeam.tsx`、`Reports.tsx`、`ResearchNew.tsx`、`JobDetail.tsx`、`ReportDetail.tsx`（样式类/组件封装为主，业务逻辑未改；`Settings.tsx` 仅沿用 PageHeader）。
- 样式：`src/index.css` 新增 `--dur-route:280ms` 与共享类 `.control/.search-shell/.btn·btn-*/.chip/.lift/.ledger-table/.nav-indicator/.chart-shell/.seal-tile/.header-rule/.thin-scroll`；骨架改为一次柔光扫过（非循环）；按压 `scale(.985)`；四类 reduce 规则保持优先；移动端 PageHeader 辅助字 ≥11px。
- 文档：`frontend/DESIGN.md` §5–§7 重写 A2 组件/动效规范；`README.md` 同步一句 A2 状态。

### 材质 / 动效实现

- mica 外壳：侧栏与移动页头用 `.surface-chrome`（`--surface-chrome` + `blur(18px) saturate(1.4)`），paper 侧栏保持 `--color-spine` 实色；logo/导航 mica 用 Icon、paper 用印章；导航 active 由单个绝对定位指示器（rect 差 + scrollTop 测量，`transform/height` 过渡）驱动，并在路由/尺寸/风格变化时重测。
- 材质层级：内容卡保持不透明；Panel/设置卡/页面容器统一 token 圆角 + hairline + 三级阴影；按钮/输入/chips 去 2px 黑边，统一 control 圆角与 2px accent 焦点环；搜索框由 `.search-shell:focus-within` 出环（内部 input 不重复画）。
- 动效：路由 280ms 淡入上移；按钮 120ms/按压 `scale(.985)`；可点击卡 hover 抬升 1px + `--shadow-raised`；图表所在容器只淡入（不移动）；骨架一次扫光；无循环/无视差。`data-motion=reduce` 与 OS reduce 下全部 animation/transition ≈ 1e-06s、卡片不抬升。
- 数字：仅 `data-motion=lively` 对 StateNumber 做 400ms tween 且结束回到真实值；standard/reduce 不动画。

### 密度 / 排版落地

- `--space-panel` 用于 Panel/Home 卡片/今日情报等内边距；`.ledger-table` 表头/行高使用 `--row-h`；实测舒适 → 紧凑：Panel padding 20px→12px，表头行高 36px→28px。
- 关键表格接入：红利 ETF、宏观 Fed 事件、量能窗口统计/极值事件、国家队历史、系统地图子目录；数字列右对齐 + tabular-nums，hairline 分隔。
- 共享组件与主要页面辅助字统一 ≥11px（图表内部 tick/tooltip 除外，归 A3）；标题统一 `--font-display`；Badge 替换 Home/Intel/Leek/NationalTeam/Reports/Dividend 等关键自定义徽章，语义 tone 不变。

### 构建（真实执行）

- `PATH` 加 `C:\Users\Administrator\tools\node-v24.23.0-win-x64`；`npm.cmd run build`（tsc --noEmit && vite build）通过（多轮，最终一次在全部改动后）。
- 最终产物：`dist/assets/index-Cks7IkRY.css` 95.70 kB（gzip 17.16 kB）；`dist/assets/index-B_0Awmgt.js` 897.74 kB（gzip 270.61 kB）；`index.html` 3.49 kB（gzip 1.36 kB）。
- 相比 A1：CSS gzip +1.63 kB、JS gzip +1.68 kB（合计 +3.31 kB，≤15 kB 目标内）；`package.json`/`package-lock.json` 未变，无新依赖。

### 截图与 CDP 验收（`docs/product-loop/20261211-000454/shots/after-a2-ui/`）

- 8 组合 Home：`home-{mica,paper}-{light,dark}-{1440,390}.png` 共 8 张（1440 为整页，390 为整页）。
- 代表页（mica 亮 1440）：`intel/leek/volume/macro/dividend/national-team/reports/settings-mica-light-1440.png`。
- 暗色（mica 1440）：`intel/leek/settings-mica-dark-1440.png`（+ `intel-mica-dark-1440-viewport.png`）；外观节暗色 `settings-appearance-mica-dark-1440.png`。
- 390（mica 亮）：`volume/intel-mica-light-390.png`、`settings-mica-light-390(.png/-viewport.png)`。
- 侧栏低高度：`sidebar-1440x768.png`（设置项完整可见，指示器对齐）；空态：`reports-empty-mica-light-1440.png`（搜索无结果触发，软底 + 图标，无线框稿感）。
- 骨架：尝试 `reports-skeleton-attempt-1440.png` 时本地接口已返回（未捕捉到加载帧）；骨架样式经 CSS/减少动效规则核验，未伪造截图。
- CDP 自动检查（`tools/a2-checks.mjs` → `checks-a2.json`，日志 `checks-a2.stderr.log`）：
  - 无横向溢出：1440 scrollWidth=1440；390 的 Home/Volume/Intel scrollWidth=390。
  - 导航指示：`indTop/activeTop = 296/296`、高度 52/52（1440×900）；768 高度设置项完整可见且 nav 无需滚动。
  - 动效：`.page-enter` 280ms；按钮 transition 120ms；导航指示 220ms；`.lift` hover transform `translateY(-1px)`、按钮按压 transform `scale(.985)` 且 `:active` 为真；侧栏路由点击后 `path=/` 且入场动画 280ms。
  - reduce（app 偏好=减少）：page-enter `animation none`，页面/卡片/按钮/导航指示 transition ≈ `1e-06s`，hover transform `none`。
  - OS reduce（app 偏好=标准 + 系统 reduce 模拟）：page-enter `animation none`、transition ≈ `1e-06s`、hover 不位移（系统优先于 app 标准档）。
  - 键盘焦点：Tab 依次落到搜索、按钮、快捷链接、折叠 summary，均 `:focus-visible` + 2px solid / 2px offset；搜索框环在外壳上（2px）。
  - console/exceptions/4xx/5xx：25 份页面截图日志全部为空。
  - 材质：移动页头 sticky + `blur(18px) saturate(1.4)` + 半透底实测。
- 回归：全部代表页 1440/390 布局正常；图表数据仍由各页 API 正常渲染（未改图表内部），语义色/红涨绿跌/状态色未改。

### 与 PM spec 的偏差 / 说明

- 卡片 hover 抬升只加在可点击卡（Home 三卡/量能/海外摘要）；数据阅读卡不做悬停位移，避免干扰读表。
- 骨架 shimmer 按硬约束“无循环”实现为单次扫光（非无限循环）；reduce 时纯色静止。
- 全局按钮过渡统一为 `button:not(:disabled)` 120ms（含 transform），个别页面原 150ms 类被覆盖，属 token 收敛。
- 空态/骨架未做“加载→内容交叉淡化”（A1/PM 原 P1 可选项），本轮保持简单替换。
- 未用 View Transitions；路由过渡为 CSS keyed 容器动画。

### A3 遗留

- 10 个 SVG 图表内部：统一 `--chart-*`、tick 10.5px、线宽 1.75、圆点 7px+2px 面板描边、首绘一次；图表 tooltip 字号（当前 8.5/10px）与内部样式仍归 A3。
- 部分非关键页面的字符箭头（→/↗/↓）未全量替换为 Icon（关键共享按钮/外链/折叠已替换）。

## A3-Charts：图表统一（完成）

执行层：A3-Charts。仅前端图表/图表容器样式与图表共享 CSS；未改数据/口径/接口/后端/DB；未重启服务（8770 现有后端直接托管新 dist）；无新增依赖；未提交 git；未触发同步/刷新/外部原文；截图只读。

### 范围（实际图表）

- 共享 charts 组件：`Gauge`、`Thermometer`、`TrendChart`、`Sparkline`、`PriceBandChart`、`CumulativeFlowChart`、`DailyNetBars`、`FactorBars`、`IndustryBars`、`PePercentileBar`。
- 模块内 SVG：`macro/YieldsChart`（美债 + Fed 区间带/事件）、`macro/EquityCompareChart`（美股归一化）、`volume/VolumeChart`（成交额主图 + 极值带/点）、`volume/VolumeIndexChart`（上证副图）、`volume/MarginChart`（融资余额）。
- 页面内联小数条：`Leek` MiniThermos（台账五温度）、`Dividend` 温度条 / ReturnBars。`VaneStrip` 为卡片读数，不是图表，未改形态。

### 统一样式做法

- 新增 `frontend/src/components/charts/chartStyle.ts`：`CHART`（grid/tick/line/dot tokens；主线 1.75 / 次级 1.25；圆点 7px + 2px；tick 10.5 / 图例 11）、`CHART_TICK_CLASS / CHART_LEGEND_CLASS / CHART_NOTE_CLASS / CHART_DRAW_CLASS / CHART_DOT_CLASS`、`chartDotStyle()/chartHollowDotStyle()`。
- `index.css` 新增 `.chart-tick-label`（10.5px、`--chart-tick`、tabular-nums）、`.chart-legend-label`（11px）、`.chart-note-label`（10.5px）与 `.chart-draw` 600ms 淡入（OS/app reduce 静止；`.chart-shell.chart-draw` 同元素时 600ms 优先于 320ms 容器淡入）。
- 网格全部改 `var(--chart-grid)` + 1px `non-scaling-stroke`；主线 1.75；次级/MA/分项/降级连段 1.25–1.5；tick 全部 10.5px（含 SVG `chart-tick`）。
- 圆点 7px + 2px `--chart-dot` 描边（hover 点同规格；空心点 series 色 1.5px 描边 + 2px 外环）；SVG 柱 `rx ≤ 0.4` 用户单位（≈2–3px），DailyNet/MiniThermos 2px。
- 删除了图表内 8.5/9/9.5/10px 字号；浮层脚注 10.5px、浮层/图例 11px、价格标签 11px；`EquityCompareChart` 的 100 基准由拉伸 SVG 文本改为 10.5px HTML 叠层，避免变形/裁切。
- 首绘：plot 容器 `.chart-draw` 600ms 淡入（仅挂载一次）；Gauge 600ms 弧线、Thermometer 600ms 淡入、横向条 600ms scaleX；A2 `.chart-shell` 淡入保留。Thermometer 原计划 SVG transform 填充动画在 headless 整页栅格化时丢失 fill，改为 HTML 容器淡入（真实全页截图验证通过）。
- 悬浮：未新增十字线/自定义浮层；原生 `title` 保留；Volume/Macro/融资既有 hover 读数条与竖线为本轮之前已有能力，原样保留（tooltip 字号统一 11px、脚注 10.5px）。

### 构建（真实执行）

- `PATH` 加 `C:\Users\Administrator\tools\node-v24.23.0-win-x64`；`cd VOS\frontend; npm.cmd run build`（tsc --noEmit && vite build）通过。
- 最终产物：`dist/assets/index-DFJX00HY.css` 96,204 B（vite gzip 17.20 kB）；`dist/assets/index-DhkGjvZm.js` 896,723 B（vite gzip 270.85 kB）；`index.html` 3.49 kB（gzip 1.36 kB）。
- 相比 A2：CSS gzip +0.04 kB、JS gzip +0.24 kB（合计 +0.28 kB，≤15 kB 目标内）；`package.json`/`package-lock.json` 未变，无新依赖。

### 截图（`shots/after-a3-charts/`）

- mica 亮 1440：`home/leek/volume/macro/dividend/national-team-mica-light-1440.png`（整页）。
- mica 暗 1440：`home/volume/macro-mica-dark-1440.png`。
- paper 亮 1440：`home-paper-light-1440.png`。
- 390：`volume/leek-mica-light-390.png`（整页）。
- 逐张 Read 检查：tick 明显增大且不裁切；主线/次级线/圆点/网格一致；轴标签与图例在 1440/390 不溢出；红涨绿跌/状态色语义不变；图表数值与 API 一致（Home 37.7、Volume 16,672.8/16.4%、Macro 4.70/4.78/4.92/5.31 & Fed 4.00–4.25、Dividend 5,518.56/83.0%、National +6,985.4/36.3、Leek 73/50/75/50/56）。

### CDP 验收（`tools/a3-checks.mjs` → `checks-a3.json`，stderr 日志同名）

- 9 个页面状态（6 页亮 1440 + Volume/Leek 390 + Volume 暗 1440）：console/exception/4xx/5xx 全 0；`scrollWidth == innerWidth`（1440/390）。
- tick：`.chart-tick-label` 与 SVG `.chart-tick` 最小值 10.5px，0 个 <10.4；图例 11px、脚注 10.5px。
- 圆点：0 违规（7±0.6px、2px 面板描边）。
- 线宽抽样：1.75 / 1.5 / 1.25 / 网格 1；无双轴。
- 首绘：Volume 数据就绪瞬间捕获 `chart-draw-in` running（duration 600、iterations 1），900ms 后 finished、无运行中；同 key 后台刷新（国家队 payload 120s 定时重取，实测 119,970ms 命中响应）节点复用、动画 startTime 不变、running 0；切换 Volume 时间范围会因加载态重建图表（一次新挂载，600ms 重播，属挂载定义内）。
- reduce：app reduce 与 OS reduce 下 `.chart-draw/.gauge-arc/.gain-fill/.chart-shell` duration/transition 均为 `1e-06s`，running 长动画 0。
- hover tooltip：Volume 11px（脚注 10.5px）、Macro 11px；内容含日期/多序列/区间，与 API 一致。
- 回归：Intel、Settings 1440 console/异常/4xx/5xx 0，scrollWidth=1440。

### 与 PM spec 的偏差 / 说明

- Thermometer 首绘由 SVG 填充动画改为整卡 600ms 淡入：SVG transform/opacity 动画在 headless 全页截图栅格化时丢 fill（视口截图正常）；淡入仍满足“首绘一次 600ms”。
- Volume/Macro/融资的 hover 读数条与竖线为历史能力，本轮保留未删（非新增 P1 十字线/自定义浮层）；普通图表仍用原生 title。
- 时间范围切换（查询键变化）会进入加载态并重建图表，首绘随挂载再播一次；同 key 后台刷新不重播。若要求“任何查询变化都不得重播”，需页面层 keepPreviousData，超出本轮仅图表样式范围。
- 390 下宽表（Volume 窗口统计、极值事件）仍在自身 `overflow-x-auto` 容器内横向滑动，页面级无横向溢出；这是表格而非图表。
