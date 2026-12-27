# 03 · 独立验收报告：Apple 风视觉升级（2026-12-11）

测试经理：verification 子代理（`verify-visual`，只读独立复验；构建在临时 outDir、截图/脚本在临时目录）
验收范围：A1 tokens/外观设置 + A2-UI 全局组件/动效 + A3-Charts 图表统一
**最终结论：PASS**（PM 必验项与另验项全部通过；客观项达标，审美最终由用户判断）

## 一、环境与最终状态

- 服务 `http://127.0.0.1:8770`，uvicorn PID **21160**；`GET /` 引用 `assets/index-DhkGjvZm.js` 与 `assets/index-DFJX00HY.css`，与磁盘 SHA-256 完全一致（JS 896,723 B / CSS 96,204 B，均 200）。
- 构建可复现：临时 outDir 重跑 `tsc --noEmit`（退出 0）与 `vite build`（173 modules），产物文件名/字节与线上完全一致；`package.json`/lock 无 diff，无新依赖。
- 后端全量 pytest：**528 passed**（1 warning 为环境 starlette/httpx 弃用提示，既有）。
- 未提交 git（HEAD 仍 `b437670`）；无后端/数据/DB 改动；验证期间 0 POST/PUT、无同步触发、DB 表内无 2026-12-11 时间戳；06 与 data 无逻辑写入（缓存/DB mtime 变化来自读路径/checkpoint，见观察）。
- 素材合规：dist 仅 html/css/js，无字体/图片；仅以系统字体名引用 SF Pro，无 @font-face/woff/ttf；无 SF Symbols/Apple 素材。

## 二、验收结果（必验 + 另验，全部 PASS）

### A. 外观设置与持久化
1. **逐项生效 PASS**：主题 3 / 风格 2（mica/paper）/ 强调色 6 / 密度 3 / 动效 3 真实点击后 `data-*`、localStorage、`aria-pressed` 全部正确；硬刷新保持；跨标签同步实测；恢复默认清除 5-6 个键并回到 mica+system+ledger+comfortable+standard。
2. **迁移 PASS**：`vos-motion=system→standard` 且写回；`reduce` 保持；旧 `vos-theme→vos-theme-mode` 迁移；`?theme=` 只强制显示不改存储；system 模式随 OS 明暗切换。
3. **预绘制无闪烁 PASS**：inline 脚本位于 head、CSS/模块之前；CDP 首帧探针 t=19.9ms 首次属性即最终保存值（dark/paper/indigo/compact/lively），screencast 硬刷新无“先亮/先 mica”帧；首帧 body 背景已是目标暗/纸色。
4. **8 组合截图 PASS**：1440/390 × 明/暗 × mica/paper 独立生成并逐张读取；背景、圆角、字体、纹理两风格客观可辨；数据/图表正常、无溢出。
5. **390/键盘 PASS**：外观节 sw=390、控件完整；18 个控件键盘可达，焦点环 2px accent/2px offset；Enter/Space/方向键可操作；密度实测 Panel padding 20→16→12、表头行高 36→32→28；动效 token 0.12/0.22/0.32（lively 0.15/0.28/0.4，reduce 1ms）。

### B. 对比度 / 可访问性
6. **独立 68 组对比度 PASS**：ink/panel 12.29–18.25（≥7）；ink-soft 最低 6.16；muted 最低 4.84；6 强调色跨 4 组合最低 5.77；暗色方向红 mica 7.31 / paper 6.95；亮面金 5.13–5.79；焦点环 token 正确。
7. **reduce PASS**：app reduce 与 OS reduce 下 page-enter/chart-draw/骨架/悬停位移全部 `none/≈1e-06s`，无长动画；状态信息不依赖颜色（温度/方向/图例有文字与符号）。

### C. 视觉/组件/图表
8. **侧栏/外壳 PASS**：mica 侧栏 `rgba(246,247,249,.8)+blur(18px) saturate(1.4)`，滑动指示与 active 项 top/height 完全对齐（1440×900、路由切换、1440×768 均实测）；768 高度设置项完整可见；paper 侧栏实色账脊+印章+衬线；移动页头半透 sticky、390 导航可滚动。
9. **图表 PASS**：6 页全部图表 tick 最小 10.5px（<10.4 计数 0）、主线 1.75/次级 1.25–1.5/网格 1px、圆点 7px+2px 面板描边；首绘 600ms 一次（animationstart 计数与元素数一致，无重复）；NationalTeam 132s 内 4 次同 key 取数，动画 startTime 不变、无重播；reduce 静止；title 无买入/卖出/预测/目标价/forecast；无第二 y 轴；数据抽查（Home 37.7、Volume 16,672.8、Macro 4.70/4.78/4.92/5.31+4.00–4.25、Dividend 5,518.56、National 6,985.4、Leek 73/75/50/50/56）与 API 一致。
10. **空态/骨架 PASS**：真实搜索无结果触发软底空态（非虚线）；CDP 暂停 API 真实展示 8 个骨架（单次扫光，reduce 静态），恢复后正常。
11. **40 组合回归 PASS**：10 路由 × 1440/390 × 明/暗，40/40 无 console/exception/4xx/5xx/failed、页面无横向溢出、无错误横幅。
12. **语义 PASS**：亮面红涨 `#b03a2e`/绿跌 `#0a6b47`，暗面 `#ff8a80`/`#4fd1a1`；方向与状态/功能色分离，未改含义。

### D. 工程/边界
13. **构建/体积 PASS**：tsc+vite 通过；相对升级前（887,999/72,760 B）gzip 增量合计 **+9.47 kB**（JS +5.51、CSS +3.96，≤15 kB）；零新增依赖。
14. **测试/数据 PASS**：pytest 528 passed；无 git 提交；验证期间无写入/同步；备份、缓存与 DB 均未暴露。
15. **文档 PASS**：README 外观体系小节、`frontend/DESIGN.md`（tokens/组件/动效/图表规范）已更新。

## 三、非阻断观察

1. **密度对 tbody 行高未生效**：`--row-h` 目前只改变表头行高（36→32→28）与 Panel padding；tbody 行高恒 46px（td 的 `min-height` 无效、padding 固定）。若希望正文行密度也变化，需后续小改（如 td height/padding）。
2. **图表首/末 tick 定位盒超出 chart-shell 约 8px**：`translateY(-50%)` 导致，但完整可见于卡片内，无裁切/溢出。
3. **Reports 评级筛选存在“买入/卖出”分类（计数 0）**：既有研报元数据，不在图表内；图表与 title 无买卖/预测语义。Macro “预测”仅出现在“不含概率、预测…”免责声明。
4. 外观设置预览卡内 7–9px 文本为 aria-hidden 装饰件，不属于正文/tick 规范。
5. `company_list.json` mtime 01:04、DB 00:41、WAL 大小 4,120,032 B 未变，均为缓存/读路径/checkpoint 活动，表内无 2026-12-11 时间戳；Leek 显示“降级完成”为 12-10 后端历史状态。
6. 主观审美非硬性判定：两风格在材质/字体/圆角/背景上客观可辨；是否“够 Apple/够高级”最终由用户拍板。

## 四、结论

**PASS。** tokens/外观设置、预绘制与迁移、对比度与 reduce、云母/纸感材质、组件与动效、图表统一、空/骨架、40 组合回归、构建体积与数据零副作用均独立复验通过。剩余为密度 tbody、图表边缘 tick 定位、评级分类与装饰小字等非阻断项；用户可基于永久截图与设置页实际体验做审美取舍。
