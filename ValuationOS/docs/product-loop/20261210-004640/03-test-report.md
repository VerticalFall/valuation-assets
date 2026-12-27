# 独立检查报告（白面板 + 图表优先 + 大霄指标）

测试经理：verification 子代理（`verify-charts`）  
时间：2026-12-10 01:12–01:24  
**最终结论：PASS**（核心验收全部通过；3 项轻微非阻塞偏差 + 若干已知上游限制）

---

## 一、环境与最终状态

- 服务：http://127.0.0.1:8770，PID **4264**（01:12:55 启动，检查全程未重启），health ok v0.6.0。
- 前端：`index-B4N80cRn.js` 721,548 B、`index-CALXRmLy.css` 62,703 B；临时构建与线上/项目 dist 哈希一致。
- 后端测试：**336 passed**（F1 声明一致；旧 300 无回归）；定向 market/dividend 36 passed。
- 数据：市场温度 36.2（2026-12-09）、红利温度 60.1/65.1/70.6、国家队累计 6,902.2、韭菜 42/30/47/82/53。
- 配置/DB/归档未被验收修改；git 无新提交；检查期间无 live 刷新/研究/韭菜/国家队新增。

---

## 二、验收结果

### A. 后端数据与 API — PASS
- `/api/market/temperature`：temp 36.2、zone 婴儿底/偏低、factors 44.0/18.3/25.3/47.9/35.3、权重 30/20/15/25/10、贡献和 36.16（与 temp 差 0.04）、prev 38.1/20d 40.2、HS300 3995.85/PE 13.07、10Y 1.5368%、股债利差 6.11pp；网站 36.4 仅在 `reference` 且带日期。
- `?full=1`：260 点 full_series，末点 2026-12-09、close 3995.85、temp 36.16，与默认一致。
- **独立复算**（fixtures，不调用服务端函数）：pos 44.02 / ma 18.28 / mom 25.31 / val 47.86 / heat 35.33 → temp 36.157（API 36.2）；000922 红利温度 60.143（API 60.1）。边界/clamp/样本不足/无 0 单测通过。
- `/api/dividend/overview`：三个自动指数温度 60.1/65.1/70.6；CSPSADRP manual/null；顶层 stale 仅 ETF 份额源问题，指数级 stale=false。
- `/api/dividend/index/000922/series`：260 点、末点 5507.42/PE 9.10、band 5447.26/5641.44/5842.54；DB 采样 16 点 0 差异；CSPSADRP available:false；未知 404、points 999/1 与 days=0 → 422。
- 刷新状态：market last_run succeeded；随红利刷新 hook（隔离测试通过），未新增设置卡。
- 历史顶底 9 条（3 顶 5 底 + 2012 view）、顶部/底部均值 91.0/14.7、来源/免责；四大风向标 2/4（国家队 up、PE mid、增减持/社保 unavailable）。

### B. 视觉与数值 — PASS
- **面板/背景**：1440 亮 paper `rgb(245,241,230)`、panel `#fff`；暗 paper `rgb(16,27,33)`、panel `#16242c`；四页 iframe=0；390 docSw=390；表格仅自身横向滚动。
- **图表**：国家队累计面积线（110 点）+每日净申购柱（60）；韭菜仪表+五温度计+历史多线；红利价格带（260 点）+PE 游标+回报+行业+温度；门户仪表+3 迷你图；运行/质量/历史/口径折叠（NT 4/Leek 6/Div 2/Home 1 个 details）。
- **数值**：国家队 +6,902.2/11,770.4/-13.5/宽基 -57.9/成长 +44.4/待披露缺 5；标注沪市 11 只、2026-07-01 起 110 个交易日、不称“长期”、ETF 总规模不是国家队持仓；韭菜 36.2/38.1/40.2/3995.85/13.07/42/30/47/82/53/50.8/6 期降级/参考 36.4；红利 5507.42/9.10/4.46%/98.2/83.4/z -0.69/60.1/65.1/70.6/ETF 285.1/126.9/45.8/27.3/H30269 12-14/标普手工；门户与各页一致；拦截韭菜 API 仅韭菜卡降级。
- **颜色**：亮状态色 #3b6b2f/#8a5a00/#b35a1f/#a93226；方向 up #b03a2e/down #0a6b47；暗对应 #ff8a7a/#4fd1a1；对比度状态色 4.77–6.98、暗 6.93–9.85；功能色 failed/success 用 danger/success；图例逐页可见。
- **历史/风向标**：Leek 口径与来源中显示 8 点+view、均值 91.0/14.7、免责；四风 2/4 灰色未接入。
- **可访问性**：details 键盘 Enter/Space/click 均开；图表 role=img 且有描述；主按钮 44px；颜色之外有 +/-/↑↓/标签；页面无买卖建议；免责声明保留。
- **回归**：/reports、/settings、/research、/jobs、/reports/{id}、/dividend compare/framework、/leek/{date} 0 console/exception/4xx；tsc/build 成功；package.json 无新依赖。

### C. 工程与安全 — PASS
- 服务 PID 4264 未重启；config/DB/归档 mtime 未变；git 无新提交、未回滚；无 live 新增。
- 无外部站点直连；唯一 `dangerouslySetInnerHTML` 为 DOMPurify 消毒后的 Markdown；新增图表 React 文本插值；边界 API 404/422 正常；缺失“—/未验证”不写 0；网站 36.4 仅 reference；价格带标常数快照；-13.7/-13.5 差异有提示；ETF stale 与指数级区分。

---

## 三、非阻塞偏差与风险

1. **390 次要控件 <44px**：全站主题切换 28×28；Leek 上一期/下一期 36px；Dividend 标签页 36px、加入对比 26×74、刷新（禁用）30px。主操作均达标。
2. **NT 390 KPI 迷你条为 2×2**（非严格单列），无溢出、可读。
3. **`bg-card/60` 残留**：MonthCalendar（展开后的日历）与红利 RefreshStatusPanel 仍为半透明米黄；主内容面板已全部实心白/深。
4. **功能色遗留**：DividendSearch 搜索失败、FrameworkData 读取失败及未重写的 Settings/JobDetail/LeekDay/Reports/Sidebar 仍有 bull/bear 借用；本轮指定范围已改。
5. **muted 对比度**：亮面板 #8a8272/白 = 3.81:1（用于 RMSE 22px 粗体/“—”占位；大字号阈值 3:1 通过）。
6. 已知上游：红利 ETF 份额源列名变化 → ETF 卡沿用上一快照/顶层 stale；市场火花线周度抽样 36.16→36.2；国家队仅沪市 110 日；价格带常数；echarts 未使用、bundle 721.5 kB 警告。

## 四、结论

**PASS。** 棕色背景 + 白色报表卡 + 图表优先 + 大霄温度/历史顶底/四大风向标均已落地，数值经独立复算一致，390/暗色无溢出。剩余为触控尺寸、两处米黄色次要面板和少量功能色遗留，可在下一轮小修。
