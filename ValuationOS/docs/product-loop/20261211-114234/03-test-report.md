# 03 · 独立验收报告：研究耗时 / 巴菲特框架 / 宏观商品与图表（2026-12-11）

测试经理（verification，只读）：独立复验，未修改源码/DB/配置，未提交 git，未触发研究/同步/手动刷新，未打开远程原文。验收窗口 13:10–13:18；服务 PID 17124（13:07:28 启动，非验收重启）；最终构建 `index-ChTwA6l0.js` / `index-DZ2s7f2g.css`，dist 与线上 md5 一致；基线提交 `b437670`，无新提交。

## 总结论：PASS（附 1 项文案精度瑕疵 + 3 项按约束未验证事项）

## A. 宏观（M1–M4）

### A1 调度 PASS
- `GET /api/macro/refresh/status`：`next=2026-12-12T06:40+08:00`、`next_retry=2026-12-12T08:30+08:00`、`scheduler.running=true`、jobs 仅 `macro_morning`/`macro_retry`；假时钟验证周六 06:40、周二恢复、周日/周一不触发；连续 start 两次仍 2 个 job，stop 后停止。
- 聚焦测试 77 passed，含 Tue–Sat cron、幂等、重试判定、US 假日不报错。

### A2 数据 PASS
- DB 只读：11 条序列最新全部 **2026-12-10**（10Y 4.93、XAU 3682.70、Brent 89.56、Copper 550.40、DXY 105.677、VIX 26.23、SP500 7046.5698、NASDAQ 23334.3398），fetched_at 12:54:36–45。
- API `stale=false`、`as_of.us=2026-12-10`、各序列 `lag_days=0`、`available_from` 与 DB 首日一致；金油比 **41.12 @12-10**，5Y 520 点逐点与 DB 同日 XAU/Brent 相除核对 mismatches=0（无插值）；5Y 极值保留（比值 14.89/80.01、VIX 52.33）。
- 台账：唯一最新 run `catch_up / succeeded / 12:54:36–45`，errors=[]；13:00 后无新增；13:07 重启日志 `宏观启动补跑跳过：already_current`；验收期间无任何 POST/refresh/sync。

### A3 图表 PASS
- 五张商品长图（xau/brent/copper/dxy/vix）+ 金油比图齐全；单 y 轴、无补 0/插值；1Y 与 5Y 点数和最新值与 API 一致；5Y 极值可见。
- tick 10.5px、线宽 1.75、圆点 7px + 2px 面板描边；hover 内容含日期/值/“非买卖预测”说明；首绘一次（重取后 startTime 不变）；1440/390、dark/mica/paper/reduce 正常；console、异常、4xx/5xx 全空。
- system_map/README/DESIGN 与实现一致（macro 06:40/08:30 + 钩子 + 端点 + 16 图表清单）；其他 8 路由回归正常。

## B. 研究 P0（R1+R2）

### B1 prompt PASS
- full 含 MD 先行、修订同步、禁止临时 pip/npm、按交付物清单生成、非买卖指令；quick+仅文字含跳过其他交付物条件；`normalize_deliverables(['文字报告'],'full')` 不回填 PDF/Excel。quick 10 分钟/45 回合为既有约束未改。
- 限制：quick prompt 为未跟踪文件，无法用 git 证明“只加一条”，但当前文本验证通过。

### B2 初稿探测 PASS
- 独立 harness（临时目录/mock/临时 jobs_root）：无 MD → 0 事件 0 scan；MD 出现 → 恰好 1 个 `report_ready` 事件 + 1 次 scan + marker；8 线程并发仍 events=1/scans=1；重启（marker 已存在）→ 0/0；仅 xlsx/pdf 不触发；`_run` 完成/取消/失败无线程残留，完成扫描幂等。
- 真实旧任务 API 兼容：`report_ready_at=null`、`report_ready_files=[]`；jobs=6，最新创建 2026-12-09T22:24:30，**无 12-11 新任务**。

### B3 UI PASS（附文案精度瑕疵）
- 初始核心（quick + MD/Excel/仪表盘）；仅文字（full + 仅 MD，显示“目标约 10–12 分钟…尚无真实样本/待实测”，右侧不承诺 Excel/PDF）；核心 2.8–4.1；全套 25.2–29.0。先全套后切 quick 四项勾选保留；取消 PDF 变为自定义，右侧同步。无“30 分钟以上”旧文案；390 dark 无溢出；console/HTTP 错误空。
- JobDetail mock 运行态出现初稿徽标/横幅/时间/打开链接（文件名标注 MOCK）；真实旧任务无初稿横幅；R3/R4/R5 未实现（无软预算/成本面板/工具链改造；JobDetail 既有 usage 为基线功能）。
- **文案精度瑕疵（非 FAIL）**：UI 写“近期 2 次实测”，库内实际有 3 个 quick 记录，其中 `72985…` 0.67 分钟为续跑核对（完整交付约 3.5 分钟），不是一次完整 quick 研究。2.8–4.1/25.2–29.0 与“2 次完整 quick、2 次 full”一致，建议文案改为“2 次完整 quick 运行（不含续跑核对）”。

### B4 测试/构建 PASS
- 全量 **550 passed, 1 warning**；聚焦 77 passed；`tsc --noEmit && vite build` 成功；最终产物与线上 md5 一致；新增测试真实覆盖探测/幂等/线程清理。
- 按约束**未发起真实研究**；完整 full 的“12 分钟内 MD 出现”与四件套数字一致性待用户批准后实测。

## C. 巴菲特 skill

- C1 PASS：备份 `…\skills\buffett_backup-20261211-124933` 存在，含 12 文件；与现目录差异恰为 4 文件（SKILL.md、06、08、10），其余哈希一致。
- C2 PASS：10 号行业表 14 行（原 8+新 6：券商/交易所/地产开发/REITs/创新药18A/亏损负现金流），A/H 口径（少数股东/永续债/H 股折价/ST 停牌/汇率）；Ke/WACC 公式、来源与日期、±1% 敏感性、TV>75% 降置信/反转测试；SBC 真实成本与稀释/回购抵消敏感性；06 首屏中英警示、旧内容降级；08 SBC 一致性；SKILL version 2.2.0 + 变更记录；09/10/11 必读链路完好；无外链、无具体证券推荐、买卖措辞仅在禁止语境。
- C3 PASS：6 类走查均条件化、无硬套，禁忌列完整。
- 未做（按批准边界）：S2 quick 数据底线、S6 评级词表、05/07/08 阈值清理；留待下一批。

## D. 工程/真实性

- D1 PASS：pytest 550、构建成功、dist/线上 md5 一致；package.json/requirements mtime 早于本轮，无新依赖；HEAD `b437670`，无提交。
- D2 PASS：验收窗口除已批准的宏观 catch_up（12:54）外无业务写入；macro run 13:00 后 0；jobs=6；reports=37；news/leek/dividend 停在 12-10；日志无 POST；重启后各自动补跑跳过。
- D3 PASS：settings/system-map 无密钥；源码/docs 无 `sk-`/API key 命中；8 页面 console/4xx/5xx 为零、无溢出。
- 回归提示：旧任务标题/params 有历史脏数据（整句答案进入 code/market），属本轮之前遗留，非本次改动；建议后续数据卫生清理。

## 未验证/限制

1. **真实研究 A/B 未做**：full 12 分钟 MD 先行、仅文字 10–12 分钟、四件套数字一致性，均待用户批准后真实运行验证；当前仅 prompt/机制/mock 证据。
2. JobDetail 初稿 UI 为 fetch mock（明确标注），非真实任务。
3. 宏观“08:00 后页面级 stale”按 Tue–Sat 窗口；15:10 定时任务尚未到达，验收未覆盖真实定时触发。
4. 文案“近期 2 次实测”应改为“2 次完整 quick（不含续跑核对）”，非阻断。

## 最终状态

- 服务 http://127.0.0.1:8770 health 200，PID 17124；线上 `index-ChTwA6l0.js` / `index-DZ2s7f2g.css` 与磁盘一致。
- 宏观最新 run `catch_up succeeded 12:54:36–45`；下次 2026-12-12 06:40/08:30；数据全部 12-10。
- 研究 jobs=6（最新 2026-12-09）、reports=37；未提交 git；源码/DB/配置未被验收改动。
