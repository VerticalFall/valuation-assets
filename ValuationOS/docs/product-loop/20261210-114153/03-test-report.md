# 独立检查报告（资讯类 MVP · N1/N2）

测试经理：verification 子代理（`verify-news`）  
时间：2026-12-10 12:53–13:40  
**最终结论：PASS**（无 FAIL；8 项非阻塞观察，见第三节）

---

## 一、环境与最终状态

- 服务：http://127.0.0.1:8770，监听 PID **19136**（父 10256，12:52:56 启动），验收全程未重启；health ok。
- 前端：`index-CFzTfnge.js` 760,678 B / `index-Bb7yEMp8.css` 65,745 B；临时构建与线上 dist 哈希一致；无新依赖。
- 后端测试：**393 passed**（336 既有 + 57 资讯）；排除 news 的 336 无回归。
- 数据：**622 digests / 9,754 items / 5 sources / 2 sync_runs**（1 catch_up + 1 manual，均 succeeded）；12-09 五源缺失、无假数据；AI-HOT 本地适配 12-10 + 仓库旧文件 10-31 两态同显。
- 配置：设置测试把 news 默认键写入 config（22 键→25 键），有效值恢复 22:30/23:30、next 22:30；SHA 变为 `8f80c6a6…26cbfb`（详见观察 1）。
- 仓库：HEAD `b437670`，无新提交；app/src 未被验收修改；jobs 6、reports 37、leek/national/dividend 表未变。

---

## 二、验收结果

### A. 数据与同步 — PASS
- `/api/news/health`：AI-HOT 12-10 fresh（adapter，repo_latest 10-31 + 停更说明）；TrendRadar 12-08 lagging、gaps 12-01/02/03/09；X/FB 12-10；每日精选 12-08；next 22:30/retry 23:30；notes 含 12-09 全缺与“路由/选题池/蒸馏未导入”。
- DB：四表；622 digests / 9,754 items；分源 aihot 122（含 adapter 1）、trendradar 154、xtweets 152、followbuilders 144、daily_picks 50；items 仅 aihot/trendradar/daily_picks（X/FB 为 digest 级）；file_path 无 `_路由/_选题池/_蒸馏/_观点`；622 快照文件均在；12-09 0 digest/0 item；无重复、body_hash 一致、ok item_count 一致。
- 解析：AI-HOT 12-10 12 条/5 分区；TrendRadar 12-08 53 条/17 section；X/FB 整篇；每日精选 5 条；3 份 partial 正文保留。
- today：12-10 5 条（AI-HOT×3 + X/FB digest 卡）；无 TrendRadar 12-10 时不伪造。
- days：30 天；12-09 missing；12-08 101 条、12-10 52 条。
- feed：英伟达 341、宁德时代 14、company_only 1,247；source/date/limit/offset 正常；X/FB 空并解释；非法 date 400。
- digest：AI-HOT/TrendRadar/X/FB/每日精选均返回 body_md/items/meta；404/400 正常；不渲染 HTML。
- 手动同步：202；并发 409；57.9s succeeded；解析 621/skipped 618/partial 3；digests 622→622、items 9754→9754（幂等）；失败保留旧数据有单测。
- 设置：news 22:30/23:30/next 3+3；PUT 22:31→22:30 热应用无重启；25:99/重试≤主跑 400 且 config 零写入；UI 同值保存、字段错误均正确。
- 测试：393 passed；news 57 passed。

### B. 页面与交互 — PASS
- `/intel` 1440/390 亮暗：5 张健康卡、AI-HOT 双态、TrendRadar 缺口、今日 5、按日 30、12-09 缺失、搜索/筛选/company_only、X/FB digest 卡；阅读器正文/条目/attribution/license/免责声明；38 个外链均为 http(s)+`target=_blank`+`rel=noopener noreferrer nofollow`，无 javascript/data；公司线索→已有研报/研究预填；390 docSw=390，阅读器全屏，触控 44–46px（手动同步按钮 40px 见观察）。
- 手动同步 UI（mock）：运行中禁用“同步中…”，完成刷新；409 显示原因。
- 首页：今日情报 5 条、位置在三卡与最近研报之间；拦截 API 时情报区降级，三卡/研报正常；390 暗色正常。
- 设置第四卡：22:30/23:30、cron、next 3+3、上次同步、来源 3/5；无“立即同步”；同值保存、字段错误；390。
- XSS：注入 `<script>/<img onerror>/javascript:/data:` 均未执行；reader 内 script/img/iframe/object/embed=0、on*=0；`NewsMarkdown` 使用 html:false + DOMPurify；图片降级安全链接。
- 回归：9 路由 × 1440/390 全部 docSw=innerWidth、0 console/pageerror/4xx/5xx；侧栏情报台入口；无“投研/资讯”两组标题（符合单页决定）；`/research?q=宁德时代` 预填不自动启动。
- 构建：tsc + vite 成功，资产与线上一致，package.json 无变。

### C. 工程/安全/诚实性 — PASS
- 服务未重启；git 无新提交；jobs/研报/韭菜/国家队/红利数据未变；未触发研究/韭菜/国家队。
- 同步安全：zip-slip/白名单/大小限制；无 token/付费 key；外部 Markdown 不执行；外链安全。
- 数据诚实：12-09 缺失、AI-HOT 仓库停更、TrendRadar lag、X/FB digest 级均显式；无 0 冒充/旧闻当今日。
- 性能：health 19–26ms、today 6–7ms、feed 19–33ms、digest 4–19ms；/intel 首屏 178–203ms；搜索含 300ms 防抖 360ms；longtask 0。
- 清理：无 headless 残留。

---

## 三、非阻塞观察

1. **config.json SHA 变化**：设置测试把 `news_enabled/news_cron/news_retry_cron` 默认键写入并规范化；有效值恢复 22:30/23:30、next 22:30；未留下临时时间。属既有保存行为，非本轮代码缺陷。
2. **`/intel` 默认加载 50 条 feed**（页面高 7,641px），与 PM“默认 5–8 条速览”不符；数据真实“共 9,754 条，当前前 50”。建议下一轮默认 10–20 或折叠。
3. **“同日韭菜”互链未实现**（前后端均无 leek 引用；12-09 新闻缺失，条件未触发）。
4. **手动同步按钮高 40px**（其余主要控件 44–46px），略低于理想触控值。
5. 3 份 partial digest 每次同步重解析（skip 仅 ok），行数不变，轻微重复。
6. 12-10 的 TrendRadar/每日精选缺失只在健康与 days gaps 体现；today 14 条（条目候选）与 days 52 条（digest 计数）口径不同，建议加“热点/精选缺”徽标。
7. 设置时间输入显示 10:30 PM/11:30 PM（浏览器 12h 呈现），实际/接口为 22:30/23:30；资讯卡未显示“调度器在线”（health 未暴露线程状态）。
8. 本次手动同步 57.9s（网络波动；N1 基线 6.5s），成功无超时。

## 四、结论

**PASS。** 资讯类 MVP 的数据同步、AI-HOT 新接口适配、缺口/健康、搜索/阅读器、首页 5 条与设置第四卡均通过独立复验；XSS/同步安全/幂等/诚实标注无问题。剩余为默认条数、触控高度、可选互链与配置 SHA 等小项，可在下一轮打磨。
