# 估值工坊 · 前端设计体系（frontend/DESIGN.md）

> 2026-12 · A1 基础层：设计 tokens、风格包（云母白/经典纸感）、预绘制偏好与外观设置。
> A2 组件/动效层：Panel/PageHeader/Sidebar chrome、按钮/输入/chips、空态/骨架、共享导航指示、数字 tween、关键页表格与排版。
> A3 图表层：16 个原生 SVG/HTML 图表组件（+页面内联小数条）统一 tick/线宽/圆点/网格/字号与首绘 600ms 动效（见 §7.1）；其中 `MacroSeriesChart` 为通用宏观单序列长图（商品五图 + 金油比）。

## 1. 设计原则

1. **研究级工具，数据可读优先**：内容卡保持不透明；只有 chrome 层（侧栏/吸顶/弹层，A2 应用）使用半透 + 模糊。
2. **只借原则，不搬素材**：借鉴 Apple 的材质分层、连续圆角（嵌套内径≈外径−padding）、克制动效；不打包 SF Pro / SF Symbols / 任何不可再分发素材，仅系统字体栈命名引用。
3. **语义色不可改义**：
   - 方向：A 股红涨绿跌（`--color-up/down`，辅 `--color-bull/bear`），必须带 +/− 或箭头；
   - 状态：`state-cold/cool/mid/warm/hot` 只用于温度、分位、区间；
   - 功能：`danger/success/warning/muted` 只用于错误/成功/警告/未验证；
   - 图表不引入买卖/预测语义，缺失不补 0。
4. **动效克制**：无循环动画、无视差、弹跳 < 1.03；`prefers-reduced-motion: reduce` 永远优先。
5. **可读性下限**：共享组件最小字号 11px；图表 tick 10.5px；数字 `tabular-nums`（`.num`）。

## 2. 设计 tokens（frontend/src/index.css）

### 2.1 语义色（运行时 `:root` = 云母白亮面）

| 分组 | Token | 亮面（mica / paper） | 暗面 |
|---|---|---|---|
| 底/卡 | `--color-paper` / `--color-panel` | `#f2f3f5` / `#fff`（mica）；`#f5f1e6` / `#fff`（paper） | `#141518` / `#1c1e22`（mica）；`#101b21` / `#16242c`（paper） |
| 文本 | `--color-ink` / `--color-ink-soft` / `--color-muted` | `#17191c` / `#565b62` / `#666b72`（mica）；`#17150f` / `#5d5749` / `#6b675f`（paper） | `#ededef` / `#a9adb4` / `#9aa1a9`（mica）；`#e9e2d0` / `#9aa5a0` / `#8c9a96`（paper） |
| 线 | `--color-line` / `--color-panel-line` | hairline 浅灰 / 暖灰 | 深灰 hairline |
| 印章金 | `--color-gold` | `#7a6318`（亮面文字安全金） | `#d3ab52` |
| 账脊固定 | `--color-gold-fixed` | `#d3ab52`（深底恒用） | 同左 |
| 方向 | `--color-up` / `--color-down` | `#b03a2e` / `#0a6b47` | `#ff8a80` / `#4fd1a1` |
| 功能 | `danger/success/warning` | `#a4262c` / `#1c6b43` / `#8a5a00` | `#ff8a80` / `#57c99a` / `#e5b94e` |

- 亮面 `gold` 已调整为文字安全深赭金（≥4.5:1）；深色账脊上的金印章改用 `--color-gold-fixed`。
- 暗面方向红/`bull` 统一 `#ff8a80`（在暗卡 ≥6.9:1）。

### 2.2 强调色（6 预设，仅覆盖 `--color-accent`）

| id | 名称 | 亮面 | 暗面 | 最小实测（亮/暗） |
|---|---|---|---|---|
| `ledger` | 账本蓝（默认） | `#1f4e79` | `#7fb3d8` | 7.80 / 7.43 |
| `pine` | 松绿 | `#2f6b4f` | `#6fbf98` | 5.67 / 7.62 |
| `cinnabar` | 朱砂 | `#a04b26` | `#e08a5f` | 5.36 / 6.33 |
| `graphite` | 石墨 | `#44576b` | `#9fb4c8` | 6.70 / 7.82 |
| `deepsea` | 深海青 | `#0e6a73` | `#5fc5cc` | 5.68 / 8.22 |
| `indigo` | 靛紫 | `#5a5fa8` | `#b2b6f0` | 5.20 / 8.62 |

对比度全表见 `docs/product-loop/20261211-000454/tools/contrast-report.txt`（82 项全 PASS）。

### 2.3 形状 / 字体 / 字号

- 圆角：`--radius-panel` 16px（mica）/ 6px（paper）、`--radius-control` 10/4、`--radius-chip` 999/4。
- 阴影三级：`--shadow-panel` / `--shadow-raised` / `--shadow-pop`（亮暗各自配平；卡片默认 panel）。
- 字体：`--font-display/body/num`。mica = 系统无衬线栈（SF Pro/ Segoe UI Variable / Noto Sans SC / 微软雅黑，不打包字体）；paper = Noto Serif SC 标题 + 原正文栈。
- 字号：`--text-display-xl 40 / display 28 / title 16 / body 14 / small 12.5 / caption 11 / tick 10.5`。
- 数字：`.num` / `.num-tabular` 使用 tabular-nums + `"tnum"`。

### 2.4 动效 / 密度 / chrome / 图表

- 动效：`--dur-fast/base/slow` = 120/220/320ms；灵动 = 150/280/400ms；路由 `--dur-route` = 280ms；`--ease-out = cubic-bezier(.32,.72,0,1)`；`--ease-spring` 仅供灵动档复用（弹跳 <1.03）。
- 密度：`data-density` 映射 `--space-panel / --space-section / --space-gap / --row-h`：舒适 20/24/12/36 · 标准 16/20/10/32 · 紧凑 12/16/8/28。
- chrome：`--surface-chrome`（半透）与 `--blur-chrome`（mica `blur(18px) saturate(1.4)`，paper 轻模糊）；工具类 `.surface-chrome` 自带 `@supports` 回退。
- 背景：`--bg-glow`（mica 随 accent 的微光渐变）+ `--bg-texture`（paper 无缝噪声纸纹）。
- 焦点：`--focus-ring: 2px solid var(--color-accent)`，`--focus-ring-offset: 2px`。
- 图表共享色：`--chart-grid / --chart-tick / --chart-line / --chart-dot`；`.chart-tick` 固定 10.5px；A3 由 `components/charts/chartStyle.ts` 与 `.chart-tick-label / .chart-legend-label / .chart-note-label / .chart-draw` 统一接线（见 §7.1）。

## 3. 风格包（style packs）

| | 云母白 `mica`（默认） | 经典纸感 `paper` |
|---|---|---|
| 背景 | 中性微光渐变，无噪声 | 原纸噪声纹（`--bg-texture`） |
| 标题 | 系统无衬线 600 | Noto Serif SC 宋体系 |
| 圆角 | 16 / 10 / 999 | 6 / 4 / 4 |
| chrome | 半透 + blur(18px) saturate(1.4) | 实纸色/轻 blur |
| 卡片 | 不透明白/深卡 + 三级阴影 | 原纸白卡 + 轻阴影 |

CSS 结构：

```css
:root { /* mica 亮面 = 默认值 */ }
html[data-theme="dark"] { /* mica 暗面 */ }
html[data-style="paper"] { /* 纸感亮面（回填旧值 + 圆角/字体） */ }
html[data-theme="dark"][data-style="paper"] { /* 纸感暗面 */ }
```

新增风格包只需增加一组 `html[data-style="..."]` 覆盖，不改组件；缺省（无 data-style）时 `:root` 即云母白，不会错乱。

## 4. 外观设置与持久化

| 设置项 | 选项（默认） | localStorage |
|---|---|---|
| 主题 | system / light / dark（system） | `vos-theme-mode`（迁移旧 `vos-theme`） |
| 风格预设 | 云母白（默认）/ 经典纸感 | `vos-style` |
| 强调色 | 6 预设（账本蓝） | `vos-accent` |
| 密度 | 舒适（默认）/ 标准 / 紧凑 | `vos-density` |
| 动效 | 标准（默认）/ 灵动 / 减少 | `vos-motion`（旧 `system`→`standard`、`reduce`→`reduce`） |

- **首帧预绘制**：`frontend/index.html` 的 inline 脚本在 `<head>`、任何样式/模块之前读取 localStorage 并写入 `data-theme/theme-mode/accent/style/density/motion`；CDP 实测 t≈10ms 首个属性变更即已是保存值。
- **`?theme=light|dark`** 仍可临时强制（不写入偏好）；用户主动切换主题时移除该参数。
- **跨标签同步**：`storage` 事件重读并 apply；同标签用 `vos:prefs` 自定义事件。
- **恢复默认** = 云母白 + 跟随系统 + 账本蓝 + 舒适 + 标准，并清除全部偏好键与 `?theme`。
- 异常容忍：localStorage 读写全部 try/catch；不可用时回退默认值。

## 5. 共享 UI 基础件（A1 + A2）

- `ui/Icon.tsx`：15 → 26 枚自绘 1.5px 线性图标（含导航语义 home/book/archive/news/activity/bar-chart/globe/landmark/percent/settings 与 chevron-left/arrow-right/plus），`currentColor`，16/18，默认 `aria-hidden`，传 `title` 时 `role="img"`。关键按钮/外链/折叠箭头使用 Icon，不再依赖字符符号。
- `ui/Badge.tsx`：tone = neutral/accent/success/warning/danger/outline；sm 11px / md 11.5px；token 圆角。Home/Intel/Leek/NationalTeam/Reports/Dividend 等主要页面的自定义状态徽章已统一替换（语义 tone 不变）。
- `ui/Segmented.tsx`：`role="group"` + 原生按钮 `aria-pressed`；CSS 滑块指示（reduce 时静止）；Tab/Enter/Space + ←/→/Home/End 键盘操作；`data-*-option` 钩子。研报库“最新版/全部版本”已接入。
- `ui/Panel.tsx`：`--radius-panel` + hairline + `--shadow-panel`；内边距 `--space-panel`；`interactive` 仅用于整卡可点击（`.lift` hover 抬升 1px + `--shadow-raised`）。
- `EmptyState.tsx`：柔和软底 + 圆形图标 + 可执行提示（无虚线“线框稿”）。
- `Skeleton.tsx`：无边框软底；`::after` 一次柔光扫过（1.2s、**非循环**）；reduce 时纯色静止。
- `ui/StateNumber.tsx`：600 字重、`-0.02em` 字距、tabular-nums；**仅 `data-motion=lively`** 且 OS 未 reduce 时做 400ms 数字 tween（结束回到真实格式化值）；standard/reduce 不动画。
- `settings/Field.tsx` / `SettingsCard.tsx`：hairline + token 圆角 + 全局焦点环；选中态 accent 浅底。
- 共享控件类（`index.css`，页面只加类名）：
  - `.control`（输入/选择/多行）：hairline、control 圆角、focus ring；`input/select/textarea:focus-visible` 全局兜底。
  - `.search-shell`：搜索外壳；`focus-within` 输出 2px accent + 2px offset（内部 input 不重复画环）。
  - `.btn` + `.btn-primary / .btn-outline / .btn-ghost / .btn-danger / .btn-sm`：control 圆角、100ms 过渡、按压 `scale(.985)`；替代 `border-2 border-ink` 粗黑边。
  - `.chip` + `aria-pressed`：筛选 chips，选中 accent 浅底（不用黑底/粗边）。
  - `.ledger-table`：表头/行高 `--row-h`，hairline 分隔，数字列 `text-right` + tabular-nums，行 hover 轻底；红利 ETF、宏观 Fed、量能窗口/极值、国家队历史、系统地图等已接入。
  - `.lift`：仅可点击卡片的 hover 抬升；`.seal-tile`：mica 柔和圆角 / paper 方印；`.header-rule`：页头 hairline → 渐隐。
  - `.surface-chrome`：mica 半透 blur(18px) saturate(1.4)；paper 回退实纸色/轻 blur，`@supports` 兜底。
- `Sidebar`：mica = 半透云母 chrome + 自绘导航图标 + 共享滑动 active 指示（ref 测量、绝对定位、transform 过渡）；paper = 深账脊 + 汉字印章。导航区独立滚动（细滚动条）、主题开关与页脚固定；≤880px 视口高度压缩行距，768 高度下“设置”完整可见。
- `PageHeader`：去掉 `border-b-2`，改 hairline → 渐隐 + 留白；标题 display token；右侧按钮统一 `.btn`。
- `App`：路由内容区 280ms 淡入上移（不阻断交互、reduce 无位移）+ 跳转主内容 skip link。

## 6. 动效与可访问性规则

- `prefers-reduced-motion: reduce` 全局将 animation/transition 降为 0.001ms、迭代 1 次、scroll-behavior auto；`html[data-motion="reduce"]` 等价，且 duration tokens 归 1ms。reduce 下卡片不抬升、按钮不缩放、导航指示瞬移、路由/骨架/图表容器无动画。
- 动效只做状态变化：路由 280ms 淡入上移；按钮 120ms（按压 100ms 内 scale .985）；可点击卡 hover 抬升 1px；下拉/折叠箭头旋转；骨架一次扫光；图表容器只淡入，图表内部首绘 600ms（A3，见 §7.1）。**无循环、无视差、弹跳 <1.03**；同 key 数据刷新不重播入场/首绘。
- 共享导航指示器由 `useLayoutEffect` 在路由/尺寸/风格变化时重测（rect 差 + scrollTop），CSS 只负责过渡；`data-motion=reduce` 下 transition:none。
- 所有交互元素键盘可达；skip link；选项使用 `aria-pressed`；图标装饰性隐藏；分段控件方向键移动焦点。
- 焦点环 2px accent + 2px offset：按钮/链接/选项实测 2px solid；搜索框由 `.search-shell:focus-within` 输出 2px 环（内部 input 轮廓关闭，避免双环）。
- 对比度门槛：ink/panel ≥7、ink-soft/muted/accent/方向红 ≥4.5（A1 82 项实测 PASS，A2 未改语义色）。
- 390 宽度实测 Home/Volume/Intel scrollWidth = 390（无页面级横向溢出）；宽表在自身容器内横向滑动。

## 7. A1 / A2 / A3 边界

**A1（已完成）**：tokens 与风格包；6 强调色；密度/动效 tokens 与数据属性；预绘制/持久化/迁移/跨标签；外观设置 UI；Icon/Badge/Segmented；Field/SettingsCard；DESIGN.md/README。

**A2（本轮已完成）**：Panel/PageHeader/Sidebar chrome/EmptyState/Skeleton/DetailsBlock；`ui/StateNumber` lively tween；按钮/输入/chips/表格共享类；关键页面粗黑边与自定义徽章扫尾；共享滑动导航指示；路由 280ms；图表容器淡入；关键页排版下限 11px（图表 tick 除外）；密度 `--space-panel` / `--row-h` 实测（舒适 20/36 → 紧凑 12/28）。

**A3（已完成）**：16 个图表组件（Gauge、Thermometer、TrendChart、Sparkline、PriceBandChart、CumulativeFlowChart、DailyNetBars、FactorBars、IndustryBars、PePercentileBar、YieldsChart、EquityCompareChart、VolumeChart、VolumeIndexChart、MarginChart、MacroSeriesChart）与页面内联的 Leek MiniThermos / Dividend 温度与回报条统一 `--chart-*`、tick 10.5px、主线 1.75、圆点 7px + 2px 面板描边、网格 hairline、柱形圆角与 ≥10.5px 图表字号；首绘一次 600ms 淡入/绘制；详见 §7.1。其中 `MacroSeriesChart` 在 Macro 页渲染商品五张长图（桌面 2 列、≤700px 单列）与全宽金油比；单序列独立 y 轴，hover 日期+值，空态不画假线。

### 7.1 图表视觉与首绘动效规范（A3）

- **共享工具**：`components/charts/chartStyle.ts` 导出 `CHART`（grid/tick/line/dot tokens、线宽 1.75 / 次级 1.25、圆点 7px + 2px、tick/图例字号）、类名常量与 `chartDotStyle()/chartHollowDotStyle()`；图表不新增颜色，系列色/状态色/方向色沿用语义 tokens。
- **字号**：tick（HTML 与 SVG）10.5px；图例与浮层 11px；图表脚注/说明 10.5px；全部数字 tabular-nums。已无 8.5/9/9.5/10px 图表字号；轴标签宽度按 10.5px 预留，1440/390 均不裁切。
- **线条与网格**：网格 `--chart-grid` hairline 1px（`vector-effect: non-scaling-stroke`）；时间序列主线 1.75；次级线（MA20/60、沪/深分项、降级连段）1.25–1.5；参考/基线虚线 1。无双轴；系列数据与颜色含义不变。
- **圆点**：统一 7px 直径 + 2px `--chart-dot`（面板色）描边；空心点（降级/回补）为 series 色 1.5px 描边 + 2px 面板外环；hover 点同规格。极端量能事件点保留状态色。
- **柱形/条**：DailyNetBars、Leek MiniThermos 等 HTML 柱圆角 2px；VolumeChart SVG 柱 `rx ≤ 0.4` 用户单位（约 2–3px）；横向温度/因子/行业/分位条保留既有形态，只统一字号与首绘。
- **背景与层级**：图表不另加底色，沿用卡片 hairline/圆角；参考带（Fed 目标区间、价格 ±1σ、极值事件带）仅用低透明度语义色，不遮挡网格；图例间距 `gap-x-3/4`、11px。
- **首绘**：挂载时一次性 600ms `.chart-draw` 淡入（不循环）；Gauge 600ms 弧线绘制、Thermometer 600ms 淡入、横向填充条 600ms scaleX；A2 `.chart-shell` 320ms 容器淡入保留。同 key 后台刷新数据不重播（CDP 实测 120s 国家队 payload 重取后动画 startTime 不变）；切换时间范围会因加载态重建图表 = 一次新挂载（允许）。
- **Hover/提示**：普通图表保留原生 `title`（日期/数值/口径）；Volume/Macro/融资面板既有的指针读数条与竖线为改造前已有能力，本轮保留。`MacroSeriesChart` 使用指针移动显示日期 + 单序列值（11px 浮层，含“不是买卖/预测信号”说明），竖直参考线 1px 虚线，不引入双轴。不加买卖/预测/胜率语义。
- **减少动效**：OS `prefers-reduced-motion: reduce` 与 `html[data-motion="reduce"]` 下 `.chart-draw / .gauge-arc / .thermo-fill / .gain-fill / .chart-shell` 均无动画（或 0.001ms）；CDP 实测 duration/transition = `1e-06s`，无运行中长动画。
- **实测（2026-12-11）**：6 页 × 明/暗 × 1440/390；tick 最小值 10.5、无 <10px；`scrollWidth == innerWidth`（1440/390）；圆点 0 违规；console/exceptions/4xx/5xx 全 0；数据与 API 一致。
