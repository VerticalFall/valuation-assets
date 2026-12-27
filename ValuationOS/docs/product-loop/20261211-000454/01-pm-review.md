# 01 · PM 评审：Apple 风视觉升级与开放 UI 素材（2026-12-11）

产品经理：Explore 子代理（`pm-visual`，只读调研；未改文件/配置/DB，未启停服务、未触发刷新、未提交 git）。已核实 `frontend/src`、设置外观节、index.html 预绘制、10 个原生 SVG 图表与线上 health（0.6.0）。可用 WebSearch/WebFetch 调研开源库与授权。

## 0. 结论先行

1. **有开放 UI 库，但不建议换库**：继续 Tailwind v4 + 自有 token，**P0 零新增运行时依赖**；仅借鉴 shadcn/Origin 的交互与无障碍模式，图标自绘，字号/材质体系自建。P1 可选 Motion（MIT）。
2. **外观可扩展**：P0 增加「风格预设（云母白/经典纸感）、6 强调色、密度、动效强度」；表面/背景/圆角/字号独立项放 P1，避免设置过载。
3. **不模仿商标**：只借 Apple 的材质分层、连续圆角、克制动效原则；SF Pro/SF Symbols 不可再分发，仅在系统字体栈中引用，不打包、不复制图标。

## A. 视觉审计（“偏朴素”的具象原因）

1. **字体栈失配**：`index.css:38-39` 正文 `PingFang SC→Microsoft YaHei→Segoe UI`，Windows 上西文/数字实际落在雅黑拉丁字形，字形显旧，tabular 数字依赖字体支持；标题 `Noto Serif SC` 仅本机安装，换机退化宋体；无 webfont 保障。
2. **字号失控**：全站 995 处任意值 `text-[..]`；大量 9.5–11px 辅助字（图表刻度 9.5px、卡片脚注 9.5–10.5px），密度高但可读性低于专业金融产品基线；层级靠“更小更粗”而非留白。
3. **边线过重、半径分裂**：Panel 为 `rounded-lg` 细边框（`ui/Panel.tsx:28`），但设置输入 `border-2 border-ink`（`settings/Field.tsx:4-5`）、页头 `border-b-2`（`PageHeader.tsx:15`）、搜索框黑粗边；120 处 rounded 中 lg/md/full/1px 混用，方形按钮+圆卡不统一。
4. **材质单一**：唯一材质是 body 5% 噪声；侧栏恒为实心深墨青，与浅纸高反差；暗色 `#101b21/#16242c` 偏青，与暖纸不属同一家族；无玻璃/层次光。
5. **徽章散落**：1px 边+5% 底、9.5–10.5px，Home/Leek/NationalTeam/Intel 各写一套，圆角与间距不一，无统一 Badge。
6. **动效单薄**：仅路由 300ms、仪表 0.6s、ping、按压 1px；无 spring、无共享导航指示器、无数字过渡、无内容切换过渡；hover 仅换色（106 处），卡片无轻抬升；图表提示仅原生 `title`。
7. **图标不统一**：无图标库，动作符号靠字符（→ ↗ ▾ 夜/昼/自/✓，约 349 处），外部链接/折叠/箭头风格不一。
8. **空载态简陋**：骨架是带 1px 边的色块；EmptyState 虚线框接近线框稿；加载到内容无交叉淡化。
9. **对比度实测不达标**：`muted #8a8272` 在纸面 3.37:1（大量小字）、`gold #a8892e` 纸面 2.96:1（印章小字）均未过 AA；暗色方向红 `#e0604f` 在 `#16242c` 为 4.41 临界。ink-soft 6.36、账本蓝 8.66 达标。
10. **图表基础良好**：语义色分离、无双轴；但 tick 9.5px、线宽 1.5/2 混用、圆点/描边规则分散在 10 个组件，且无十字线/浮层。

## B. 开源 UI/素材调研（官方许可核对）

| 类别 | 候选（许可） | 结论 |
|---|---|---|
| 组件库 | shadcn/ui（MIT，Radix MIT，官方支持 TW4+React19）、Origin UI（MIT） | 代码复制式、可 DIY；但会带来 neutral SaaS 语言与数十组件维护面，仅借鉴其 a11y/交互容器 |
| 全量库 | HeroUI（MIT）、Mantine（MIT）、Chakra（MIT） | 自带主题/CSS 引擎，与自有 token 双轨；体积与迁移成本高，不采用 |
| 主题插件 | daisyUI（MIT）、Flowbite（MIT） | 预设主题化，易与账本语义/状态色冲突，不采用 |
| 营销动效 | Aceternity、Magic UI（均 MIT） | hero/光效导向，不适合数据密集金融台，不采用 |
| 无头原语 | Park UI/Ark UI（MIT） | P1 如需 Tooltip/Switch/Slider 再按需引入 |
| 动效 | Motion（MIT，React19，全量约 70KB gz）；AutoAnimate（MIT，极小）；GSAP（已免费但为 Webflow 专有许可，非 OSI） | P0 用 CSS/WAAPI；Motion/AutoAnimate 仅 P1；不建议 GSAP |
| 图标 | Lucide（ISC）、Phosphor/Iconoir/Tabler/Heroicons（MIT） | 自绘 12 枚 1.5px 线性图标为零依赖方案；P1 可换 Lucide |
| 字体 | Inter、Geist、Manrope、Noto Sans SC（均 OFL-1.1） | P0 用系统栈（Apple 端自然命中 SF，Windows 用 Segoe UI Variable + Noto Sans SC）；P1 可选自托管 Inter 拉丁子集 |

**决策：不换库。** 现有 token 已覆盖 90% 能力；金融数据可读性优先于动效炫技；换库会同时引入两套暗色/间距/圆角语言。样式“更 DIY、更多元”通过 **style pack（CSS 变量包）** 实现：新增气质只加一组 `html[data-style]` overrides，不碰组件。

## C. 设计方向

主方向 **「云母账本 Ledger Mica」**：轻、透、柔、准；保留账本语义与印章品牌，仅把“行政纸”升级为“研究级工具”。

- **表面**：chrome 层（侧栏/移动页头/设置目录/阅读器吸顶/弹层）用半透云母 `blur(18px) saturate(140%)`、透明度 .72–.82；**内容卡保持不透明**（读数据优先）。经典纸感保留噪声纸面与深色账脊。
- **层级/边线**：取消 2px 黑边；1px hairline + 三级阴影（panel/raised/pop）；焦点环 2px accent+2px offset。
- **圆角**：16/12/10/999；嵌套内径=外径−padding，近似 Apple 连续圆角。
- **字体**：mica 标题无衬线 600（Segoe UI Variable/SF 系统栈），正文 14/13px，行高 1.5；数字 `tabular-nums`+`tnum`，大字 600、字距 −0.02em；最小字号 11px（图表 tick 10.5px）。纸感预设保留 Noto Serif SC 标题。
- **强调色（仅 accent，不碰语义色）**：账本蓝 `#1F4E79`、松绿 `#2F6B4F`、朱砂 `#A04B26`（保留）+ 石墨 `#44576B/#9FB4C8`、深海青 `#0E6A73/#5FC5CC`、靛紫 `#5A5FA8/#B2B6F0`（明/暗，均已算 ≥5.7:1）；修复 muted→`#6B675F`（≥5.1）、gold 文字仅限深色底。
- **图标/滚动/选中**：自绘 12 枚 1.5px/16·18px 图标统一动作语义；导航 mica 用图标、纸感保留汉字印章；细滚动条 8px、选中 accent 18%、暗色红提亮至 `#FF8A80`（7.63:1）。
- **动效**：120/220/320ms，缓动 `cubic-bezier(0.32,0.72,0,1)`；按压 `scale(.985)`、卡片 hover 抬升 1px、按钮 100ms；路由 280ms 淡入上移；图表仅首绘 600ms；数字 400ms tween（仅灵动）；**无循环、无视差、无弹跳>1.03**；系统 reduce 与 app reduce 均强制静态。

## D. 外观设置扩展

| 设置项 | 选项（默认） | 阶段 |
|---|---|---|
| 主题 | system/light/dark（system） | P0 保留 |
| 风格预设 | 云母白（默认）/经典纸感 | P0（内含字体/表面/背景/圆角） |
| 强调色 | 6 预设（账本蓝） | P0；自定义 P1（须过 ≥4.5 校验） |
| 密度 | 舒适（默认）/标准/紧凑 | P0 |
| 动效强度 | 标准（默认）/灵动/减少 | P0（替换现两态；OS reduce 永远优先） |
| 表面 | 哑光/云母玻璃（随预设） | P1 |
| 背景 | 纯色/微光/纸感（随预设） | P1 |
| 圆角/字号 | 标准/柔和/克制；标准/大 | P1 |

持久化：`vos-style`、`vos-density`；`vos-motion` 迁移 `system→standard`、`reduce→reduce`；index.html 预绘制脚本与 `prefs.ts:applyDocumentPreferences` 同步写入 `data-style/density/motion`，首帧不闪；保留 `?theme=`，P1 加 `?style=`；恢复默认=云母白+系统+账本蓝+标准+舒适；跨标签 storage 同步；移动端选项两列。只改 localStorage，不新增后端模块；同步更新 `README.md`、`frontend/DESIGN.md` 与本轮 product-loop 文档；系统地图模块表不变。

## E. 执行级 Spec

**Tokens（index.css）**：保留全部语义色名；新增 `--radius-panel/control/chip`、`--shadow-panel/raised/pop`、`--font-display/body/num`、`--text-display/…`、`--dur-fast/base/slow`、`--ease-out/spring`、`--space-panel/section`、`--surface-chrome`、`--blur-chrome`、`--bg-glow`、`--chart-grid/tick/line/dot`、`--focus-ring`；`html[data-style="mica"]` 与 `[data-theme="dark"]` 成对覆盖，纸感包按现有值回填。

**文件**：`index.css`、`index.html`、`lib/prefs.ts`、`settings/AppearanceSection.tsx`（新增风格预览卡）、`Field.tsx`、`SettingsCard.tsx`、`Sidebar.tsx`、`PageHeader.tsx`、`ui/Panel.tsx`、`ui/StateNumber.tsx`、`EmptyState.tsx`、`Skeleton.tsx`；新增 `ui/Icon.tsx`、`Badge.tsx`、`Segmented.tsx`；图表 10 组件改用统一 `--chart-*` 与 10.5px tick；各页表格统一表头/行高/数字右对齐。

**图表**：语义、无双轴、缺失不补 0 不变；仅统一线宽 1.75、圆点 7px 带 2px 面板描边、网格 hairline、hover 保留 title（P1 加浮层/十字线）；首绘动画只在挂载时播一次，刷新数据不重播。

**验收（测试经理可独立执行）**：① 1440/390 × 明/暗 × 云母/纸感共 8 张对比截图；② 实测对比度：ink/panel≥7、ink-soft/muted≥4.5、6 强调色文本≥4.5、暗色方向色≥4.5；③ 硬刷新无主题闪烁、跨标签同步、恢复默认生效；④ OS reduce 下无位移/绘制动画；⑤ 390 无横向溢出、焦点环可见、`aria-pressed` 正确；⑥ `tsc --noEmit && vite build` 通过，P0 无新依赖，CSS+JS 增量 ≤15KB gz；⑦ 图表无买卖语义/预测文案。

**依赖决策**：P0 零新增。顺带清理已声明但 `src` 零引用、dist 无 echarts 的 `echarts`（仅安装体积，无运行时影响，可 P1 移除）。P1 准入 Motion：MIT、全量约 70KB gz，仅限共享导航指示/弹层 ≤3 处，封装 `Motion.tsx` 可一键退回 CSS；Lucide（ISC）可替换自绘图标但需附许可声明。退出策略均为“样式降级不伤功能”。

**风险**：玻璃大面积掉帧→仅 chrome 层，卡片不透明，`@supports` 与减少透明度时回退；暗色对比→云母单独验收；组合爆炸→预设封装+P0 控 5 项、24 个色彩组合自动比对；动效干扰→时长上限、无循环；图表可读性→tick 下限与首绘一次；跨浏览器→Chrome 137 为主，backdrop-filter/View Transitions 全部渐进增强（本轮不用 View Transitions）。

## Sources

- Apple HIG Materials: https://developer.apple.com/design/human-interface-guidelines/materials
- Apple HIG Motion: https://developer.apple.com/design/human-interface-guidelines/motion
- shadcn/ui Tailwind v4 & React 19: https://ui.shadcn.com/docs/tailwind-v4
- Motion（MIT）: https://github.com/motiondivision/motion
- Lucide License（ISC）: https://lucide.dev/license
