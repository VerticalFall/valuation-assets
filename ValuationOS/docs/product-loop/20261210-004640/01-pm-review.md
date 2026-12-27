# 估值工坊 ValuationOS · PM 定调报告

**日期**：2026-12-10（数据日 2026-12-09）  
**范围**：国家队持仓 / 韭菜指数 / 红利专区 / 门户 / 设计系统  
**方式**：只读调研；未修改项目文件、未重启服务、未写数据库、未触发 live 数据或调度。截图仅写入 `%TEMP%\vos-charts-review\`。  
**结论**：本轮不做“更漂亮的文字报告”，而做“白色报表卡上的图表工作台”。

---

## 0. 调研证据与路径索引

### 0.1 路径索引（下文 `XX:line` 均指此表绝对路径）

| 缩写 | 绝对路径 |
|---|---|
| VOS | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS` |
| NT_PAGE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\pages\NationalTeam.tsx` |
| LEEK_PAGE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\pages\Leek.tsx` |
| DIV_PAGE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\pages\Dividend.tsx` |
| HOME_PAGE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\pages\Home.tsx` |
| LEEK_STATUS | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\LeekStatusCard.tsx` |
| QUALITY | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\DataQualityPanel.tsx` |
| OVERVIEW_CARDS | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\dividend\OverviewCards.tsx` |
| COMPARE_PANELS | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\dividend\ComparePanels.tsx` |
| DIV_COMMON | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\components\dividend\common.tsx` |
| CSS | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\src\index.css` |
| NT_ROUTER | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\routers\national_team.py` |
| NT_PAYLOAD | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\national_team\payload.py` |
| DIV_ROUTER | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\routers\dividend.py` |
| DIV_STORE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\dividend_store.py` |
| DIV_DATA | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\dividend_data.py` |
| DIV_REFRESH | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\dividend_refresh.py` |
| DB | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\db.py` |
| LEEK_SCORE | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\services\leek\scoring.py` |
| MAIN | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\backend\app\main.py` |
| PKG | `C:\Users\Administrator\Desktop\valuation-assets\ValuationOS\frontend\package.json` |
| SCREEN | `C:\Users\Administrator\AppData\Local\Temp\vos-charts-review` |

### 0.2 运行与数据快照

| 模块 | 数据时间 | 关键读数 | 证据 |
|---|---|---|---|
| 服务 | 2026-12-10 00:5x | `http://127.0.0.1:8770` 返回 200；版本 0.6.0；PID 26792 | 用户提供 + `/api/health` |
| 国家队 | asof 2026-12-09 23:51；份额/价格日 12-09 | 16 只总规模 11,770.4 亿；沪市累计净申购 +6,902.2 亿；沪市昨日净申购 -13.5 亿；宽基 -57.9 / 成长 +44.4；全口径待披露（缺 5 只深市）；反推 RMSE 89.3；深市份额日 11-06 滞后 | `/api/national-team/latest` |
| 国家队序列 | 2026-07-01 → 2026-12-09 | 110 个交易日；`daily.cum` 从 0 → 6,902.2；`daily.net` 合计 6,901.8 | `/api/national-team/latest/payload` |
| 韭菜 | 2026-12-09 | 市场热度 42 偏冷 / 赚钱效应 30 偏冷 / 讨论热度 47 中性 / 恐贪情绪 82 温暖 / 风险偏好 53 中性；均值 50.8 | `/api/leek/days` |
| 韭菜台账 | 2026-01-30 → 2026-12-09 | 共 9 条；8 条入台账；走势图 8 期中 6 期含降级/回补 | `/api/leek/days` + 截图 |
| 红利 | 2026-12-09 | 000922：5507.42 / PE 9.10 / PE 5 年分位 98.2% / 10 年 83.4% / z -0.69 / DY1 4.46%；H30269：11293.16 / 8.65 / 98.3% / 78.8% / -0.84 / 4.56%；930955：11878.0 / 9.35 / 95.8% / 88.9% / -0.50 / 4.49%；CSPSADRP 手工快照 2025-11-28 | `/api/dividend/overview` |
| 红利日线 | 2010-01-01 → 2026-12-09 | 000922 / H30269 / 930955 各 4,114 行；表内只有 close / pe_ttm / total_return，没有成交额 | SQLite `valuationos.db` + `DB:134-144` |
| HS300 本地复算 | 2026-12-09 | 收盘 3995.85；PE 13.07；750 日价格位置 44.0；MA250 偏离 -12.69%；60 日 -12.35%；10 年 PE 分位 47.9%；成交热度 35.3；五因子温度 36.2 | akshare `index_hist_csindex("000300")`，5,328 行，2005-01-01 起 |
| 网站市场温度 | 2026-12-09 20:01 | 36.4，婴儿底区；分项 44.0 / 18.3 / 25.3 / 49.0 / 35.1；前一日 37.9；20 日前 37.7 | `https://jzzglod.site/api/market/position` |
| 网站大霄温度 | 2026-12-09 | 39.9；估值温度 53.3 / 情绪 38 / 资金 10；婴儿底区；低估值区·中性 | 渲染 `https://jzzglod.site/new.html`；`https://jzzglod.site/api/dash` |
| 10 年国债 | 2026-12-09 | 1.5368% | akshare `bond_zh_us_yield_em()` |
| 股债利差（本地） | 2026-12-09 | HS300：7.65% − 1.54% = 6.11 个百分点；中证红利：10.99% − 1.54% = 9.45 个百分点 | 本地复算 |

### 0.3 关键代码证据

| 问题 | 证据 |
|---|---|
| 国家队页“运行与调度”文字堆砌 | `NT_PAGE:272-366`（约 94 行运行/调度字段与说明）；`:497-508`（口径/免责声明）；`:523-634`（历史表） |
| 国家队页整段嵌 2600px iframe | `NT_PAGE:487-491`；`:490` 高度 2600/3600px；`CSS:24` 明确“iframe 恒为亮色” |
| 国家队 KPI 每卡带两行解释 | `NT_PAGE:142-149`、`:421-470` |
| 韭菜页运行/日历/说明占首屏 | `LEEK_PAGE:542`、`:558-576`、`:578-691`、`:752`、`:756-850`；`LEEK_STATUS:305-398`；`QUALITY:86-166` |
| 五温度计卡片小、说明多 | `LEEK_PAGE:713-744`；趋势图 `:113-251` 存在但只有 8 期、6 期降级，文字脚注长 |
| 红利页是 8 张数据卡墙、无主图 | `DIV_PAGE:194-246`；`OVERVIEW_CARDS:35-100`、`:117-161`；每卡 6 个 Metric + 来源脚注 |
| 红利对比页表格/结论文字压过图表 | `COMPARE_PANELS:96-186`（编制差异表）、`:477-522`（三把尺子 + 模板结论）；图表仅 `:192-216`、`:299-350`、`:352-411` |
| 面板一律 `bg-card/60`，白卡被纸色稀释成米黄 | `CSS:4-8`（`--color-card` 为 #ffffff，`--color-paper` #f5f1e6）；`NT_PAGE:142/272/490`；`LEEK_PAGE:141/578`；`OVERVIEW_CARDS:37/119`；`HOME_PAGE:91` |
| 红/绿语义混用 | `CSS:12-13` 的 `bull/bear` 同时被当“涨跌”和“错误/成功”；`NT_PAGE:565-573` 用 `text-bull` 表示失败、`text-bear` 表示成功 |
| 红利日线未存成交额 | `DB:134-144`；`DIV_DATA:393-405` 只解析 date/close/pe_ttm；`DIV_REFRESH:112-151` 只写这些字段 |
| 红利无历史序列 API | `DIV_ROUTER:22-51` 只有 overview/compare/index/etf/search/refresh；`DIV_STORE:451-520` 的 `index_payload` 不含 daily 序列 |
| 韭菜评分色阶固定五档 | `LEEK_SCORE:19-25`：85+ 红 / 70-84 橙 / 45-69 黄 / 30-44 青绿 / <30 绿 |
| 图表库现状 | `PKG` 已含 `echarts ^6.1.0`，但 `frontend/src` 中无任何 import；本轮不必新增依赖 |

### 0.4 页面审计（截图）

详见第 8 节截图索引。要点：
- 国家队 1440：运行与调度卡约 y=120–300，5 张 KPI 卡 y=335–430，iframe y=455–1865（2600px 高），历史表 y≈2100。390 宽度下右侧按钮、iframe 内容被裁切。
- 韭菜 1440：运行卡 y≈125–300，日历 y≈315–675，运行/报告 y≈730–860，五卡 y≈900–1035，数据完整性 y≈1045–1170，走势 y≈1180–1390。390 宽度下导航、右侧状态、按钮被裁切。
- 红利 1440：8 张卡 y≈250–930，整页无主图；对比页图表被编制差异表和长结论夹住。390 宽度下搜索框、徽标、卡片文字被裁切。
- 门户 1440：三卡以下大面积空白，无市场温度。
- 暗色：外层卡为深色，但国家队 iframe 仍是一整块白色，形成强反差与视疲劳。

---

## 1. 本轮定调

1. **视觉方向**：保留棕色纸面作为整体背景，把内容区改成“白色报表卡”（暗色主题用对应深色实心卡），不再用半透明 `bg-card/60` 把白卡染成米黄。
2. **信息层级**：每页首屏只回答一个问题，顺序固定为“一句结论 → 一个大数字 → 一张主图 → 折叠口径”；长文字全部下沉到 `<details>`，不再让运行日志、数据质量、来源说明抢占首屏。
3. **图表优先**：国家队用原生累计净申购主图替代 2600px iframe；韭菜用五支温度计/仪表 + 历史多线；红利用价格带、PE 分位、行业条、回报条。统一原生 SVG/CSS，不引入重型图表库。
4. **颜色语义**：分成两套并写进图例。**状态色**：绿=低/冷/便宜，黄=中性，红=高/热/贵；用于温度、分位、区间。**方向色**：红=涨/净流入/增持，绿=跌/净流出/减持；只用于带正负号或箭头的涨跌幅与资金流。错误红、成功绿单独定义为功能色，不再借用 `bull/bear`。
5. **指标选择**：只纳入可复算、可标注来源、可长期更新的李大霄框架指标：大霄市场位置温度（沪深300 五因子）、红利温度（同一把尺子）、股债利差、历史顶底/摘水果时间轴、国家队累计净申购；不复刻不可复现的“三因子大霄温度”。

---

## 2. 设计规范

### 2.1 背景、面板与层级

- **保留棕色背景**：沿用 `--color-paper #f5f1e6` / `--color-paper-deep #ece5d3` 以及暗色 `#101b21` / `#17262d`，不改侧栏账脊。
- **内容面板改为实心**：
  - 亮色：`--color-panel: #ffffff`；内嵌浅层 `#fbf8f1`。
  - 暗色：`--color-panel: #16242c`；内嵌浅层 `#1b2c34`。
  - 边框：`--color-panel-line: #e6ddca` / `#2c3e45`。
- 圆角只用于内容卡：面板 8px、内嵌条 6px、标签 4px；页头、表格、导航保持原有“账本”直角语言。
- 阴影只给白卡：`0 1px 2px rgba(25,22,16,.06), 0 8px 24px rgba(25,22,16,.04)`；图表内部不加阴影。
- 间距：页面左右 32px（移动端 16px）；卡片内边距 20px（移动端 16px）；栅格间距 16px（移动端 12px）；区块间距 24px（移动端 16px）。

### 2.2 两套颜色语义（必须写进图例）

#### 状态色：估值/温度

| Token | 亮色 | 暗色 | 语义 | 适用 |
|---|---|---|---|---|
| `--color-state-cold` | `#17663f` | `#63d6a5` | 深绿，低/冷/便宜 | 0–25 分/低估值区 |
| `--color-state-cool` | `#3b6b2f` | `#a6d97a` | 绿，偏冷/偏低 | 25–45 分 |
| `--color-state-mid` | `#8a5a00` | `#f0c75e` | 琥珀，中性 | 45–65 分 |
| `--color-state-warm` | `#b35a1f` | `#ffb27a` | 橙，偏热/偏贵 | 65–85 分；韭菜“温暖” |
| `--color-state-hot` | `#a93226` | `#ff8a7a` | 朱红，高/热/贵 | 85–100 分；PE 分位 >80 |

说明：不同指标分区可不同（韭菜用 30/45/70/85，市场温度用 25/45/65/85），但色相含义固定。**状态色只用于温度、分位、区间标签**，不用于普通数字。

#### 方向色：涨跌/资金流

| Token | 亮色 | 暗色 | 语义 | 规则 |
|---|---|---|---|---|
| `--color-up` | `#b03a2e` | `#ff8a7a` | 涨/净流入/增持 | 必须带 `+` 或 `↑` |
| `--color-down` | `#0a6b47` | `#4fd1a1` | 跌/净流出/减持 | 必须带 `-` 或 `↓` |

说明：这是 A 股习惯，不是“成功/失败”。国家队 `+6,902.2 亿` 用 up 红；昨日 `-13.5 亿` 用 down 绿；PE 分位 83.4% 用 state-hot 红，二者不得混用。

#### 功能色

| Token | 亮色 | 暗色 | 用途 |
|---|---|---|---|
| `--color-danger` | `#a4262c` | `#ff8a80` | 错误/失败，配 `!` 图标或底纹 |
| `--color-success` | `#1c6b43` | `#57c99a` | 成功/齐全，配 `✓` 文字 |
| `--color-warning` | `#8a5a00` | `#e5b94e` | 滞后/待披露/手工 |
| `--color-muted` | `#8a8272` | `#8c9a96` | 未验证/未接入/缺失，必须显示“—”或“未验证” |

**图例固定文案**：
> 绿=低/冷/便宜；黄=中性；红=高/热/贵。带 +/− 或箭头的涨跌、净申购用 A 股红涨绿跌。灰色=未验证/缺失。

### 2.3 CSS token 与 Tailwind 类建议

```css
@theme {
  --color-panel: #ffffff;
  --color-panel-soft: #fbf8f1;
  --color-panel-line: #e6ddca;
  --color-state-cold: #17663f;
  --color-state-cool: #3b6b2f;
  --color-state-mid: #8a5a00;
  --color-state-warm: #b35a1f;
  --color-state-hot: #a93226;
  --color-up: #b03a2e;
  --color-down: #0a6b47;
  --color-danger: #a4262c;
  --color-success: #1c6b43;
  --color-warning: #8a5a00;
  --color-muted: #8a8272;
  --shadow-panel: 0 1px 2px rgba(25, 22, 16, .06), 0 8px 24px rgba(25, 22, 16, .04);
}
html[data-theme="dark"] {
  --color-panel: #16242c;
  --color-panel-soft: #1b2c34;
  --color-panel-line: #2c3e45;
  --color-state-cold: #63d6a5;
  --color-state-cool: #a6d97a;
  --color-state-mid: #f0c75e;
  --color-state-warm: #ffb27a;
  --color-state-hot: #ff8a7a;
  --color-up: #ff8a7a;
  --color-down: #4fd1a1;
  --color-danger: #ff8a80;
  --color-success: #57c99a;
  --color-warning: #e5b94e;
  --color-muted: #8c9a96;
  --shadow-panel: 0 0 0 1px rgba(255, 255, 255, .02), 0 10px 28px rgba(0, 0, 0, .28);
}
```

Tailwind 用法：
- 白卡：`className="min-w-0 rounded-lg border border-panel-line bg-panel p-5 shadow-panel max-[700px]:p-4"`
- 内嵌浅条：`rounded-md border border-panel-line/70 bg-panel-soft p-3`
- 大数字：`num text-[34px] font-bold leading-none tracking-tight`；首屏主数字 40–64px。
- 状态数字：不要拼动态 Tailwind 类；用 `StateNumber` 组件按数值映射到 `var(--color-state-*)`。
- 方向数字：`text-up` / `text-down` 固定类，并强制显示 `+/-` 或箭头。
- 图例：`flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-soft`。
- 折叠：`group mt-4 border-t border-line/60 pt-3 text-[12px] text-ink-soft`，`summary` 使用 `cursor-pointer select-none`。

对比度已核：上述亮色状态色在白底为 5.9–7.0:1；暗色在 `#16242c` 上为 6.9–9.9:1；均高于 4.5:1。

### 2.4 图表、字体、动效与移动端

**图表类型（全部原生 SVG/CSS）**
- 温度：半圆仪表，0/25/65/100 刻度；移动端可退化为水平刻度条。
- 五温度计：五支垂直温度计（桌面）/水平条（移动），填充高度=分数，颜色=分档。
- 历史走势：多折线 + 50 中线 + 降级空心点；点数控制在 ≤260。
- 价格带：5 年收盘折线 + 基线 ±1σ 区间带 + 当前点。
- PE 分位：0–100 水平条 + 20/80 分区底色 + 当前游标。
- 行业/回报：水平条；每日资金：红正绿负柱状图；累计资金：面积折线。
- 历史顶底：价格线 + 事件散点 + 标签；不做饼图、3D、双轴超过两轴。

**字体**
- 标题：`font-display`（Noto Serif SC）28px；卡片标题 15–16px。
- 标签：11–12px，`text-ink-soft`；脚注 11px。
- 数字：`.num`，`font-variant-numeric: tabular-nums`；大数字用无衬线粗体，不用衬线。
- 单位：12px、`font-normal`、`text-ink-soft`，紧贴大数字。

**尺寸**
- 面板内边距 20/16px；图表高度 240/220px 桌面、180/160px 移动。
- 仪表 180×120 桌面、140×96 移动；温度计 72×160 桌面。
- 栅格：桌面 12 列，常用 7+5、8+4；移动单列；五温度计桌面 5 列、移动 2 列。

**动效**
- 温度计/仪表填充 600ms、柱子 500ms、折线 700ms，只播一次。
- 尊重 `prefers-reduced-motion` 和 `data-motion=reduce`；除运行状态外不做持续动画。
- 悬停 tooltip 120ms；移动端支持点按。

**移动端**
- 所有 flex/grid 子项加 `min-w-0`；页面不设固定最小宽度。
- 表格只允许自身 `overflow-x-auto`，不得撑破页面。
- 日历、运行历史、数据质量默认折叠；按钮触控高度 ≥44px。
- 390 宽度验收：`document.documentElement.scrollWidth <= window.innerWidth`。

### 2.5 信息层级与文案规则

每张白卡只回答一个问题，固定四层：
1. 问题标题（12–15px）；
2. 大数字 + 单位 + 数据日；
3. 一句结论（≤40 字，不含买卖建议）；
4. 主图；
5. `<details>` 口径与来源。

文案规则：
- 用“位置偏低/偏冷/偏低区域”，不用“买入/卖出/加仓/减仓”。
- 所有推断加“推算/参考/未验证”；缺失显示“—”或“未验证”，绝不写 0。
- 国家队必须写清“沪市 11 只 / 序列起点 / 份额日口径”；ETF 总规模不等于国家队持仓。
- 手工数据用“手工快照”琥珀标签；滞后用“待披露/滞后”琥珀标签。
- 每页固定免责声明：历史数据标注，不构成投资建议。

---

## 3. 页面方案（逐页线框与组件清单）

### 3.1 国家队持仓

**用户问题**：国家队投入了多少钱？资金在流入还是流出？  
**首屏结构**

```text
PageHeader：队 国家队持仓 | ETF 份额推算 · 每日 21:30
右侧：● 在线 · 下次 12-10 21:30 · [...] 菜单（运行/历史/归档）

Row 1（12 列）
┌ 左 8：国家队累计投入（白卡） ─────────────────────────────┐
│ 沪市 11 只累计净申购 · 2026-07-01 起 · 份额日口径          │
│ +6,902.2 亿元（up 红，40px）  较前一日 -13.5 亿（down 绿） │
│ 16 只 ETF 总规模 11,770.4 亿元（ink，34px）               │
│ [累计净申购面积折线 110 点；0–7000 亿；悬停显示日期/累计] │
│ 注：ETF 总规模不是国家队持仓；深市 5 只无日频份额         │
└──────────────────────────────────────────────────────────┘
┌ 右 4：昨日净申购（白卡） ────────────────────────────────┐
│ -13.5 亿元（down 绿，32px）                              │
│ 宽基 -57.9 / 成长 +44.4                                  │
│ [近 60 日每日净申购柱状图，红正绿负]                      │
│ 琥珀标：全口径待披露（缺 5 只深市）                      │
└──────────────────────────────────────────────────────────┘

Row 2：3 个 KPI 条
16 只总规模 11,770.4 亿（ink） | 沪市累计 +6,902.2 亿（up）
| 昨日 -13.5 亿（down） | 反推 RMSE 89.3 亿（muted，可折叠）

Row 3：一行口径桥接 + “打开归档完整看板 ↗”
Details：运行与调度 / 数据提示 / 历史记录 / 口径与来源
```

**组件清单**：`Panel`、`KpiNumber`、`CumulativeFlowChart`（SVG 面积线 + tooltip）、`DailyNetBars`（红正绿负）、`StatusPill`、`ColorLegend`、`DetailsBlock`、`ArchiveLink`。  
**大号数字与颜色**：累计净申购 up 红 40px；总规模 ink 34px；昨日净申购 down 绿 32px；“待披露”warning 琥珀 16px。  
**折叠文字**：运行与调度全部字段、日期/份额/价格提示、数据 warnings、口径桥接、历史记录表、免责声明。  
**不做**：不再嵌入 2600px iframe；`payload.daily.index` 末值重复且口径不明，本轮不画指数叠加线；`roll.instv_now=10,751` 与归档看板“7,424 亿”存在口径差，未核验前不展示；`8,081 亿` 仅放折叠说明并标“归档口径”。

### 3.2 韭菜指数

**用户问题**：今天市场情绪多冷/多热？五个维度哪里分歧？  
**首屏结构**

```text
PageHeader：韭 韭菜指数 | 每日市场情绪 · 五温度计
右侧：● 下次 12-10 15:10 | [查看 12-09 报告] | [...] 运行菜单

Row 1
┌ 左 4：大霄市场温度（共享组件） ──────────────────────────┐
│ 36.2 / 100 婴儿底区·偏低（state-cold 绿，56px）           │
│ 较前一日 ↓1.7 | 近 20 日 ↓1.5 | 沪深300 3995.85         │
│ 半圆仪表 + 0/25/65/100 刻度；[因子条折叠]                │
└──────────────────────────────────────────────────────────┘
┌ 右 8：五温度计 ─────────────────────────────────────────┐
│ 42 偏冷 | 30 偏冷 | 47 中性 | 82 温暖 | 53 中性          │
│ 五支温度计（36px 分数），均值 50.8（28px）               │
│ 颜色：42/30 绿、47/53 黄、82 橙                          │
└──────────────────────────────────────────────────────────┘

Row 2：五温度计走势（全宽）
8 期折线；0–100；50 中线；6 期降级空心点 + 虚线；
右上：近 8 期 6 期含降级/回补 · 样本少，趋势仅供参考

Row 3：日期条
[< 2026-12-09 >] [打开日历] [查看报告]
状态：成功 · 关键数据齐全（success 绿）
Details：运行与调度 / 数据完整性 / 历史台账
```

**组件清单**：`MarketTempGauge`（与门户/红利共用）、`Thermometer`（垂直/水平）、`ThermometerGrid`、`ScoreHistory`（多折线）、`DateStrip`、`StatusPill`、`QualityChip`、`DetailsBlock`。  
**大号数字与颜色**：五个分数 36px 状态色；均值 50.8 28px 中性色；市场温度 56px 状态色；降级标签 warning 琥珀。  
**折叠文字**：整块月日历、运行与报告卡、数据质量明细、历史台账、调度说明、LLM 文案说明。  
**保留但下沉**：数据质量不能删除；只在顶部保留一枚“关键数据齐全”或“含降级”状态；历史 6/8 降级必须在走势图旁明示。

### 3.3 红利专区

**用户问题**：红利现在贵不贵？贵在价格还是估值？哪个指数更贵？  
**首屏结构**

```text
PageHeader：息 红利专区 | 4 个指数 · 3 把尺子 · 1 个温度
右侧：数据日 2026-12-09 | 自动 19:30 | [搜索图标]

Row 0：红利温度（P1，P0 可先放 PE 分位条）
中证红利 60.1 | 红利低波 65.1 | 红利低波100 70.6 | 标普 未验证
参考：沪深300 36.2；同一五因子尺子；标普显示“手工/未验证”

Row 1：选中指数主卡（默认中证红利）
┌ 左 7：5 年价格走势 + 趋势带 ─────────────────────────────┐
│ 收盘线 + 基线 ±1σ 带 + 当前点；标下限/基线/上限          │
└──────────────────────────────────────────────────────────┘
┌ 右 5：估值与回报 ───────────────────────────────────────┐
│ 收盘 5507.42 | PE 9.10 | 股息率 4.46%                    │
│ PE 5 年 98.2%（state-hot 红） | 10 年 83.4%（红）        │
│ 1/3/5 年总回报：+5.0% / +28.7% / +38.6%（up 红）         │
│ 一句话：价格低于 5 年趋势带，但 PE 分位偏高，不能视为全面便宜 │
└──────────────────────────────────────────────────────────┘

Row 2：三把尺子（3 卡）
① 价格趋势带（大图） | ② PE 分位带（0–100 游标）
| ③ 工作簿手工带（仅 000922，琥珀“手工快照”；其他指数一行灰字）

Row 3：行业占比（银行/能源/大消费/交运/金融，10px 横条；全量折叠）

Row 4：ETF 紧凑表（4 只）
名称/代码 | 跟踪指数 | AUM 条 + 数值 | 综合费率 | PCF 日期/待核

Row 5：Details：编制差异 / 来源 / 手工说明 / 刷新状态
```

**组件清单**：`DividendTempStrip`、`IndexHeroPanel`、`PriceBandChart`、`PePercentileBar`、`ReturnBars`、`RulerCards`、`IndustryBars`、`EtfCompactTable`、`MethodologyDetails`。  
**大号数字与颜色**：温度 36px 状态色；收盘/PE/DY 28px ink；PE 分位 24px 状态色；回报 18px up/down（正红负绿）。  
**折叠文字**：编制差异表、指数来源、手工 factsheet 说明、PCF 篮子说明、费率待核说明、刷新运行状态、全量行业列表。  
**对比页**：先行业条 + 三把尺子图；编制差异表整体下沉到 `<details>`；保留一行模板结论，但不超过 40 字。

### 3.4 门户

**结构**

```text
Hero：先估一家公司，再看今天市场的体温（保留）
Row 0：大霄市场温度 Hero（新）
左：36.2 仪表 + 一句结论；右：沪深300 3995.85 / 10Y 1.54%
/ 股债利差 6.11pp + 近 3 年温度火花线
Row 1：今日仪表盘 3 卡（各加一张迷你图）
韭菜：五温度计迷你条 + 均值 50.8
国家队：总规模 11,770.4 亿 + 累计净申购火花线
红利：中证红利/红利低波 PE 分位条 + 温度迷你表
Row 2：最近研报 / 最近研究任务（保留）
Details：颜色说明 / 数据来源 / 免责声明
```

**组件清单**：`MarketTempHero`、`MiniLeekCard`、`MiniNationalCard`、`MiniDividendCard`、`Sparkline`、`ColorLegend`。  
**门户不是主战场**：只放“温度 + 三张迷你图”，不复制整页大图；首屏减少空白即可。

---

## 4. 大霄指标方案与可行性矩阵

### 4.1 选定指标（3–5 个）

| 指标 | 公式/区间 | 网站当前值（2026-12-09） | 本地数据/当前值 | 结论 |
|---|---|---|---|---|
| 大霄市场位置温度（沪深300 五因子） | `temp = 0.3*pos + 0.2*ma + 0.15*mom + 0.25*val + 0.1*heat`；0 钻石底 / 25 婴儿底 / 65 合理上沿 / 100 地球顶 | 36.4；分项 44.0/18.3/25.3/49.0/35.1；婴儿底区 | 本地复算 36.2；pos 44.0、ma 18.3、mom 25.3、val(10y) 47.9、heat 35.3 | **可本地复算，P0** |
| 红利温度（同一五因子尺子） | 同上；估值用 PE 10 年分位；成交热度用指数成交额 | 网站无 | 中证红利 60.1 / 红利低波 65.1 / 红利低波100 70.6；标普无自动序列 | **可本地复算，P1**；需补齐指数成交额 |
| 股债利差 | `1/PE(TTM)*100 - 10Y国债收益率` | 网站仅展示定义；10Y 12-08 为 1.5461% | HS300 6.11pp；中证红利 9.45pp；10Y 12-09 1.5368% | **可本地复算，P1**；需新增国债采集 |
| 历史顶底/摘水果时间轴 | HS300 日线 + 事件标注；2007-10-16 5877 (95.3)、2008-11-04 1628 (8.4)、2015-06-08 5354 (90.1)、2016-01-28 2854 (16.8)、2019-01-03 2965 (18.2)、2021-02-10 5808 (87.7)、2022-10-31 3509 (13.2)、2024-02-02 3180 (16.7)；顶部均值 91.0，底部均值 14.7 | 网站回测同上 | HS300 2005–2026 日线可得；事件日期可本地对齐校验 | **可本地复算/静态标注，P1** |
| 四大风向标（本地 2/4） | 汇金/国家队：累计净申购正=入场/增持；整体 PE：分位低=底、高=顶；增减持、社保 | 网站 `/api/dash`：增减持=增持、汇金=入场、社保=入场、PE 12.68/分位 53.3 | 国家队 +6,902.2 亿（入场/增持）；HS300 PE 13.07/10 年分位 47.9%（中性）；增减持/社保未接入 | **部分可本地复算，P1**；只展示 2 个有数据项 + 2 个灰色“未接入” |

**五因子精确定义（本地冻结口径）**
- `pos = (close - min750) / (max750 - min750) * 100`，权重 30%。本地复算 44.0，与网站完全一致。
- `ma = clamp(50 + 2.5 * (close/MA250 - 1) * 100, 0, 100)`，权重 20%。本地复算 18.3，与网站一致。
- `mom = clamp(50 + 2 * 60日涨跌幅%, 0, 100)`，权重 15%。本地复算 25.3，与网站一致。
- `val = 历史 PE(TTM) 中小于等于当前值的占比`，权重 25%。网站 49.0；本地 10 年 47.9，本地 2010 起 55.2；**展示 10 年口径并标注**。
- `heat = 5 日平滑（成交额/20 日均额）在近 750 日中的分位`，权重 10%。本地 35.3，网站 35.1。
- 合计本地 36.2，网站 36.4；差异来自 PE 窗口/来源，验收允许 ±0.5。

**阈值与文案**：
- 0–25 低估值区/钻石底区；25–45 婴儿底区/偏低；45–65 中性；65–100 高估值区/地球顶区。
- 只写“位置标注/研究参考”，不写买卖建议。

### 4.2 数据可行性矩阵

| 指标 | 数据源 | 可得性 | 频率 | 风险/处理 |
|---|---|---|---|---|
| HS300 日线/PE/成交额 | akshare `index_hist_csindex("000300")` | 已验证，2005-01-01 起 5,328 行 | 日频 | 上游可能滞后；用快照，不在 GET 触网 |
| HS300 750 日分位/MA250/60 日/热度 | 同上，纯函数 | 已验证 | 日频 | 窗口固定，写入 API 说明 |
| 红利指数 close/PE/全收益 | 本地 SQLite `dividend_index_daily` | 已验证，2010 起 4,114 行/指数 | 日频 | 无成交额，需补列 |
| 红利指数成交额 | `index_hist_csindex` 上游已有 | 上游可得，本地未存 | 日频 | 需加 `amount` 列并回填一次 |
| 10 年国债收益率 | akshare `bond_zh_us_yield_em`（旧名 `bond_zh_us_rate`） | 已验证，2026-12-09 1.5368% | 日频 | 东财限流；缓存、失败标“未验证” |
| 国家队累计净申购/总规模 | `/api/national-team/latest/payload` | 已验证，110 点 2026-07-01 起 | 日频（沪市） | 深市无日频；`daily.index` 末值重复，不使用 |
| 国家队更长历史 | 交易所份额历史/东财 | 未验证 | 日频/不定期 | 需新数据源；本轮不画“长期” |
| 历史顶底/大霄观点 | 网站 `api/market/top-bottom` + HS300 本地对齐 | 已验证日期/标签 | 静态 | 主观标注，需免责声明 |
| 上证 850 日中枢 | 需上证指数长历史 | 未验证（东财限流） | 日频 | P2，不臆造 |
| 3 因子大霄温度（估值+情绪+资金） | 网站 `/api/dash` 为定性状态 | 外部值 39.9，但映射未公开 | 日频 | 不复刻；仅作外部参考 |
| 婴儿底 PB、社保、增减持、新开户、融资余额、基金发行 | 无本地源 | 不可得 | — | 不做 |
| 汪汪队 ETF | 网站需登录 | 不可验证 | — | 不做；国家队 ETF 份额为本地等价物 |

### 4.3 不采用或未验证的指标

- **3 因子“大霄温度”39.9**：网站公式为 `0.5×估值分位 + 0.3×情绪 + 0.2×资金`，当前分项 53.3/38/10；但情绪、资金依赖定性状态与未公开映射，且 `/api/dash` 与 `/api/snapshot` 的 PE/分位互相矛盾（12.68/53.3 vs 11.5/18）。本地复刻会制造假精度，**不做主图**，只在说明中引用外部值与日期。
- **上证 850 日中枢**：网站 2026-12-09 读数 3635.07、MA850 偏离 +5.3%、近 10 年分位 86.4%；本地未验证上证长历史（东财限流），**P2/未验证**。
- **婴儿底/破净 PB 比例**：本地无 PB 历史，**不做**。
- **情绪四信号**（新开户、融资余额、基金发行、成交额）：只有成交额本地可得，其余无源，**不做**。
- **汪汪队 ETF**：站点详情需登录，**不做**；本地国家队 ETF 份额已是同类数据。
- **政策底强度/救市五步**：依赖资讯与 AI 主观判断，**不做**。

---

## 5. 执行清单与验收

工作量定义：S ≤0.5 天，M 0.5–1.5 天，L 1.5–3 天。

### P0-1 设计系统：白面板 + 两套颜色 + 图例

- **证据**：`CSS:4-8` 纸/卡 token；`NT_PAGE:142/272/490`、`LEEK_PAGE:141/578`、`OVERVIEW_CARDS:37/119`、`HOME_PAGE:91` 使用 `bg-card/60`；截图显示卡片为米黄而非白。
- **改动范围**：`CSS`；新增 `frontend/src/components/ui/Panel.tsx`、`StateNumber.tsx`、`ColorLegend.tsx`、`DetailsBlock.tsx`。
- **工作量**：M。
- **风险**：token 改动影响全站；暗色对比度；范围蔓延。
- **验收**：
  1. 亮色内容卡为实心 `#ffffff`；暗色为实心 `#16242c`；棕色 `--color-paper` 背景保留。
  2. 状态色/方向色/功能色分离；错误不再用 `text-bull`，成功不再用 `text-bear`。
  3. 有温度或资金数字的页面显示固定图例文案。
  4. 状态色在亮/暗卡上对比度 ≥4.5:1。
  5. 1440/390 亮暗截图无横向滚动。
- **独立验证**：截图；`grep -n "text-bull\|text-bear"` 仅剩方向/旧组件；用对比度脚本复核 token；检查 390 `scrollWidth <= innerWidth`。

### P0-2 国家队页：原生图表替代 iframe

- **证据**：`NT_PAGE:272-366` 运行调度文字；`:487-491` 2600px iframe；`:421-470` KPI 卡；payload `daily.cum` 110 点、`daily.net` 110 点；API 值 11,770.4 / 6,902.2 / -13.5。
- **改动范围**：`NT_PAGE` 重排；新增 `frontend/src/components/charts/CumulativeFlowChart.tsx`、`DailyNetBars.tsx`、`components/national-team/StatPill.tsx`。后端 P0 不改；P1 可加精简 chart 端点。
- **工作量**：L。
- **风险**：`cum` 仅沪市 11 只；`daily.net` 末点 -13.7 与摘要 -13.5 有 0.2 亿舍入差；删除 iframe 可能影响用户查看完整看板。
- **验收**：
  1. 首屏可见累计净申购 +6,902.2 亿、总规模 11,770.4 亿、昨日 -13.5 亿。
  2. 累计折线末点与 `/api/national-team/latest/payload` 的 `daily.cum[-1]` 一致（±0.3）。
  3. 明确标注“沪市 11 只 / 2026-07-01 起 / 份额日口径 / ETF 总规模不是国家队持仓”。
  4. 页面不再嵌 2600px iframe；“打开归档完整看板”链接可用。
  5. 390 宽度无横向溢出，KPI 与图表纵向堆叠。
- **独立验证**：`curl /api/national-team/latest/payload` 打印 `dates[-1] / cum[-1]`；截图 1440/390 亮暗；点击归档链接；用浏览器控制台检查 `scrollWidth`。

### P0-3 韭菜页：五温度计 + 市场温度 + 折叠

- **证据**：`LEEK_PAGE:542`、`:558-576`、`:578-691`、`:752`、`:756-850`；`LEEK_STATUS:305-398`；`QUALITY:86-166`；API 42/30/47/82/53；9 条记录、6/8 降级。
- **改动范围**：`LEEK_PAGE`；`LEEK_STATUS` 只保留紧凑状态；`QUALITY` 增加折叠模式；新增 `components/charts/Thermometer.tsx`、`ScoreHistory.tsx`、`DateStrip.tsx`。
- **工作量**：M。
- **风险**：历史样本少、降级多，图表可能被误解；日历折叠影响运行流程。
- **验收**：
  1. 首屏五温度计分数与 `/api/leek/days` 完全一致（42/30/47/82/53），均值 50.8。
  2. 五温度计颜色按 30/45/70/85 分档：42/30 绿、47/53 黄、82 橙。
  3. 走势图明确标注“近 8 期 6 期降级/回补、样本少”；降级点空心、虚线。
  4. 日历、运行/报告、数据质量、历史台账均在 `<details>` 内，一键可开。
  5. 390 无横向溢出；运行按钮仍可用（或明确跳设置）。
- **独立验证**：对比 `/api/leek/days`；截图；键盘 Tab 打开 details；检查 390 宽度。

### P0-4 红利页：主图 + 三把尺子 + 紧凑 ETF

- **证据**：`DIV_PAGE:194-246`；`OVERVIEW_CARDS:35-100`、`:117-161`；`COMPARE_PANELS:96-186`、`:477-522`；DB 4,114 行/指数；无 series 端点。
- **改动范围**：
  - 后端：`DIV_STORE` 新增 `daily_series(code, days, points)`；`DIV_ROUTER` 新增 `GET /api/dividend/index/{code}/series?days=1825&points=260`；只读 SQLite，无 schema 变更。
  - 前端：`DIV_PAGE`、`OVERVIEW_CARDS`、`COMPARE_PANELS`；新增 `PriceBandChart`、`PePercentileBar`、`ReturnBars`、`IndustryBars`、`EtfCompactTable`。
- **工作量**：L。
- **风险**：序列数据量/降采样；CSPSADRP 手工数据；卡墙改成主图后信息遗漏。
- **验收**：
  1. series 端点返回 ≤260 点，末点日期 2026-12-09、000922 收盘 5507.42、PE 9.10。
  2. 每个自动指数有价格带图 + PE 分位游标 + 1/3/5 年回报条；数值与 overview 一致。
  3. 000922 PE 10 年 83.4% 显示 state-hot 红；价格 z=-0.69 显示 state-cold 绿；并有一句“价格与估值背离”结论。
  4. CSPSADRP 显示“手工/未验证”，不画自动图、不写 0。
  5. 来源/编制/手工说明进入 details；首屏文字量明显下降。
  6. 390 无横向溢出。
- **独立验证**：`curl .../series?days=1825&points=260` 与 `/api/dividend/overview` 对比；SQLite 查询末行；截图对比页。

### P0-5 市场温度快照 API + 门户首屏

- **证据**：`MAIN:64` 路由注册；现有 3 个调度器；网站五因子公式与当前值；akshare 数据已验证；`PKG` 有未使用的 echarts。
- **改动范围**：
  - 后端：新增 `backend/app/services/market_temp.py`（纯函数 + HS300/国债取数 + 快照组装）、`market_store.py`（原子写 `backend/data/market/snapshot.json`）、`market_scheduler.py`（建议交易日 19:40，失败重试 20:40）；新增 `backend/app/routers/market.py`；`MAIN` 注册路由与启停调度；`config.py` 加 `market_cron` 默认值。
  - 前端：新增 `components/charts/Gauge.tsx`、`FactorBars.tsx`、`Sparkline.tsx`、`components/MarketTemperaturePanel.tsx`；`HOME_PAGE` 接入；P0-3 的韭菜页复用。
- **工作量**：L。
- **风险**：东财国债接口限流；CSI 数据更新时点；快照缺失时页面不能造假；PE 窗口口径。
- **验收**：
  1. `GET /api/market/temperature` 返回 `available:true`、`as_of:2026-12-09`、`temp` 36.2±0.5、五因子与权重 30/20/15/25/10。
  2. 因子贡献之和 = 温度（±0.1）；`pos` 44.0、`ma` 18.3、`mom` 25.3、`val` 47.9、`heat` 35.3。
  3. 页面显示“本地复算 36.2 / 网站参考 36.4”，来源与日期可见；浏览器不直接请求 jzzglod.site。
  4. GET 只读快照，不触网、不写库；快照缺失或过期时显示“待刷新/未验证”，不显示假值。
  5. 门户首屏有仪表 + 3 个 KPI + 火花线；390 无溢出。
- **独立验证**：用 venv 重新拉 HS300/国债并复算，与 API 对比；`curl` 快照；断网/改坏快照测试降级；截图。

### P1-1 红利温度：补成交额并回填

- **证据**：`DB:134-144` 无 amount；`DIV_DATA:393-405` 不解析 amount；`DIV_REFRESH:112-151` 只写 close/pe/tr；上游 `index_hist_csindex` 已有成交金额。
- **改动范围**：`DB`（`ALTER TABLE dividend_index_daily ADD COLUMN amount REAL`）；`DIV_DATA.parse_daily`/`build_daily_rows`；`DIV_STORE.write_daily`；`DIV_REFRESH`；执行一次红利刷新回填；前端 `DividendTempStrip`。
- **工作量**：M。
- **风险**：数据库迁移；回填期间成交热度缺失；红利温度与卡片 PE 10 年分位口径需解释。
- **验收**：
  1. 三个自动指数日线有 amount；最近一日非空。
  2. 红利温度 60.1/65.1/70.6（10 年 PE 口径）±0.3；四因子 + 热度构成可展开。
  3. amount 缺失时只显示四因子，不显示合成温度；标“成交热度未接入”。
  4. 标普显示“未验证”，不计算。
- **独立验证**：SQLite 查询 amount 行数；用同一 Python 脚本复算三个温度；对比页面。

### P1-2 历史顶底 + 摘水果时间轴 + 股债利差历史

- **证据**：网站 `api/market/top-bottom`；HS300 2005–2026；8 个回测点；股债利差定义；10Y 数据可得。
- **改动范围**：后端 `market_temp.py` 增加历史标注常量/接口字段；`market_store` 保存国债历史；前端新增 `HistoryTimeline.tsx`、`SpreadSpreadChart.tsx`；门户/韭菜/红利按需接入。
- **工作量**：M。
- **风险**：主观标注、指数混用；国债历史缺失；图表拥挤。
- **验收**：
  1. HS300 历史图显示 8 个顶底点，日期/收盘/温度与来源一致。
  2. 图例区分“极值顶/极值底/大霄观点”；“底部是区域不是点”可见。
  3. 股债利差图显示 HS300 与 10Y；当前 6.11pp；中证红利 9.45pp（如接入）。
  4. 上证点位只出现在文字时间轴，不与 HS300 曲线混画。
- **独立验证**：对齐事件日期到本地 HS300 收盘；对比网站 JSON；截图。

### P1-3 四大风向标 2/4

- **证据**：国家队累计 +6,902.2 亿；HS300 PE 13.07/分位 47.9%；网站 `/api/dash` 另有两项定性状态但非本地。
- **改动范围**：前端 `components/VaneStrip.tsx`，接入国家队/市场温度数据；不新增数据源。
- **工作量**：S。
- **风险**：用户误以为 4/4 齐全；需明显灰色“未接入”。
- **验收**：
  1. 四个格子：汇金/国家队（+6,902.2 亿，up 红，入场/增持）；整体 PE（13.07，分位 47.9%，state-mid 黄，中性）；增减持（灰，未接入）；社保（灰，未接入）。
  2. 每个状态有来源/日期/口径 tooltip。
  3. 不引用网站定性值冒充本地。
- **独立验证**：对比 `/api/national-team/latest` 与 `/api/market/temperature`；截图。

### P2（暂缓）

- 上证 850 日中枢：需验证 SSE 长历史源，当前东财限流，未验证。
- 3 因子大霄温度：仅外部参考，不做本地合成。
- PB/婴儿底、社保、增减持、新开户、融资余额、基金发行：需新数据源。
- 汪汪队 ETF：需登录，本地国家队为等价物。
- 交易信号/回测/收益承诺：不做。
- 移除未使用的 echarts 依赖：可在 P2 评估，减少包体。

---

## 6. 本轮不建议做

1. **不复刻网站全部指标**：大量指标依赖登录、定性状态或未公开映射，硬做会造假。
2. **不把网站 39.9 / 36.4 当成本站实时值**：本地主图只显示“本地复算 36.2”，网站值只作参考并标日期。
3. **不展示未核验的 7,424 / 10,751 / 8,081 亿**：payload 与归档看板口径不一致；先只展示 API 明确的 `cum_net=6,902.2` 与 `total_mv=11,770.4`。
4. **不把 110 天称为“长期”**：只写“2026-07-01 起、110 个交易日”；更长历史需新数据源。
5. **不引入重型图表库**：`echarts` 已在 package.json 但未使用；本轮继续原生 SVG，不新增依赖。
6. **不删除数据质量/降级说明**：只折叠，不隐藏；韭菜 6/8 降级必须可见。
7. **不重写框架与数据页、设置页、研报页**：不在用户本轮诉求内，避免范围蔓延。
8. **不做买卖建议/交易信号**：所有文案用“位置标注/参考”，保留免责声明。

---

## 7. 依赖与前置、推荐执行批次

### 前置
- 冻结 API 契约：
  - `GET /api/market/temperature`：`available / as_of / updated_at / source / benchmark / factors / series / bond / notes`。
  - `GET /api/dividend/index/{code}/series?days=1825&points=260`：`code / asof / dates / close / pe_ttm / total_return / band / source`。
- 冻结“PE 10 年分位”作为本地温度估值口径；所有页面统一标注。
- 执行层首次运行市场快照任务；PM 本轮不触发。
- 备份 `valuationos.db` 后再做 P1 amount 迁移；不碰现有 107 项未提交改动，不回滚 `b437670`。
- 设计 token 与图例组件先落地，三页并行改造。
- 验收需要：`http://127.0.0.1:8770` 在线、`CHROME_EXE`、1440/390 亮暗截图。

### 推荐批次

| 批次 | 内容 | 依赖 | 预估 |
|---|---|---|---|
| B0 | 冻结契约 + token + Panel/StateNumber/ColorLegend/Details + 图表原语 | 无 | 0.5–1 天 |
| B1 | 后端市场温度快照/API/调度；红利 series 端点 | B0 契约 | 1–1.5 天 |
| B2 | 国家队页原生图表化 | 无（可与 B1 并行） | 1.5–2 天 |
| B3 | 韭菜页图表化 + 市场温度接入 | B0/B1 | 1–1.5 天 |
| B4 | 红利概览/对比图表化 | B0/B1 series | 1.5–2 天 |
| B5 | 门户首屏 + 独立验收 + 截图 | B1/B3 | 0.5–1 天 |
| P1 批次 | 红利温度回填、历史顶底、股债利差历史、四大风向标 | B5 验收 | 2–3 天 |

P0 总工作量约 5–7 天；B1 与 B2 可并行。若时间不足，先保国家队、韭菜、红利三页，门户仅接仪表，不做完整重构。

---

## 8. 截图索引与页面审计

截图目录：`C:\Users\Administrator\AppData\Local\Temp\vos-charts-review\`

| 文件 | 视口/主题 | 观察 |
|---|---|---|
| `national-team-1440-light.png` | 1440 亮 | 运行调度 y≈120–300；KPI 5 卡 y≈335–430；2600px iframe y≈455–1865；历史表 y≈2100；整体文字重、图表仅存在于 iframe |
| `national-team-1440-dark.png` | 1440 暗 | 外层深色，iframe 全白且巨大，形成强反差；运行卡仍占首屏 |
| `national-team-390-light.png` | 390 亮 | 右侧“立即运行”、iframe 内容被横向裁切；页面明显可左右滑动 |
| `national-team-390-dark.png` | 390 暗 | 同上，白 iframe 仍刺眼 |
| `leek-1440-light.png` | 1440 亮 | 运行卡 y≈125–300；日历 y≈315–675；运行/报告 y≈730–860；五卡 y≈900–1035；质量 y≈1045–1170；走势 y≈1180–1390；文字块多、图表小 |
| `leek-1440-dark.png` | 1440 暗 | 走势图存在但点小、虚线多；数据质量 chip 仍占整块 |
| `leek-390-light.png` | 390 亮 | 顶部导航、右侧状态、按钮被裁切；日历和运行卡纵向过长 |
| `leek-390-dark.png` | 390 暗 | 同上 |
| `dividend-1440-light.png` | 1440 亮 | 8 张米黄数据卡，无主图；每卡 6 指标 + 来源脚注；首屏到 y≈930 全是文字卡 |
| `dividend-1440-dark.png` | 1440 暗 | 深色数据卡墙，无主图 |
| `dividend-compare-1440-light.png` | 1440 亮 | 中段有行业条/价格带/PE 分位，但被编制差异大表和长结论包围 |
| `dividend-390-light.png` | 390 亮 | 搜索框、手工徽标、来源文字横向裁切 |
| `dividend-390-dark.png` | 390 暗 | 同上 |
| `home-1440-light.png` | 1440 亮 | 三卡以下大面积空白；无市场温度；三卡为米黄 |
| `home-1440-dark.png` | 1440 暗 | 同结构，深色 |
| `home-390-light.png` | 390 亮 | 导航裁切；三卡纵向堆叠 |
| `home-390-dark.png` | 390 暗 | 同上 |

**页面审计结论**：
- “文字堆砌”集中在国家队运行调度/历史表、韭菜运行/日历/质量、红利 8 卡来源脚注和对比页编制表。
- “棕色面板”来自 `bg-card/60` 叠在纸色背景上，不是 token 本身；改实心 `bg-panel` 即可。
- “无图表”最明显是红利概览页；国家队有图表但被锁在 iframe 内；韭菜有走势图但太小且样本少。
- 390 宽度下三页均有不同程度横向裁切，必须在验收中作为硬指标。

---

## 9. 交付顺序

1. 本报告确认“定调 + P0 范围”。
2. 执行层按 B0–B5 完成；每批提交前附 1440/390 亮暗截图与数据复算结果。
3. 独立检查：对照本报告第 5 节验收项、第 8 节截图索引、颜色对比度与无溢出检查。
4. 产品反馈：重点看“首屏是否只剩一个结论 + 一个大数字 + 一张主图”，以及“颜色是否一眼能读出冷/热、贵/便宜、流入/流出”。

本轮定调结束。