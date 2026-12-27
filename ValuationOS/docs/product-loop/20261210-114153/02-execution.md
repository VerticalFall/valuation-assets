# 资讯类 MVP 执行记录（2026-12-10）

> 用户确认：投研线索收件箱；公开 GitHub 同步；AI-HOT 本地直连新接口；首期单页情报台 + 首页 5 条。
> 基线：约 120 项未提交；不提交、不推送、不回滚。

## N1 · 后端：同步/解析/存储/AI-HOT/API（完成）

执行代理 `exec-news-backend`（ad4fc920ad93a5444）。

### 新增
- `services/news_parse.py`（五源 Markdown 解析 + `_系统健康`）、`news_aihot.py`（新接口 gzip/br/schema/attribution）、`news_match.py`（研报 37 行 + company_search 5583 条匹配）、`news_store.py`、`news_sync.py`（codeload→gh-proxy、zip-slip 防护、白名单、增量/缺口、锁）、`news_scheduler.py`（每日 22:30 + 23:30 重试 + 启动补跑）、`routers/news.py`。
- DB 四表 `news_sources/news_digests/news_items/news_sync_runs`；`backend/data/news/vault`、adapter、state。
- 测试 7 文件 + fixtures；57 新用例。

### 修改
- `config.py`（news_enabled/cron/retry）、`main.py`（注册/启动）、`routers/system.py`（schedules.news、modules 增 intel）、`db.py`。

### 实测
- 测试 **393 passed**。
- 真实同步 6.5s（codeload 直连）：解压 928/保留 769/忽略 159；入库 **622 digests / 9754 items**（AI-HOT 121、TrendRadar 154、X 152、FB 144、精选 50）。
- AI-HOT adapter 12-10 成功（12 条/5 分区/gzip/attribution）；仓库 AI-HOT 仍停 10-31，health 注明。
- 跨链 1247 条命中公司；12-09 五源全缺；TrendRadar 12-08/lag 2/gaps 12-01/02/03/09；X/FB 12-10 fresh。
- 二次同步幂等（skipped 618，行数不变）；POST 运行中 409。
- 后端重启（PID 10256）；健康/接口冒烟通过；未触发 live 研究/韭菜/国家队。

### 遗留
- venv 无 brotli；适配器优先 gzip，406 降级。
- commit_sha 为 null（未请求 GitHub API）。
- AI-HOT 14 天缺口为适配器上线前真实缺口，需结合 repo_note 展示。
- X/FB 仅 digest 级，feed 无条目；today 以 digest 卡片呈现。

## N2 · 前端：情报台/首页速览/设置第四卡（完成）

执行代理 `exec-news-frontend`（a5ceab2c5844d2fe8）。

### 新增
- `pages/Intel.tsx`：健康条（AI-HOT 适配 12-10/仓库 10-31、TrendRadar 12-08/缺口、X/FB 12-10、每日精选 12-08、12-09 缺失）、今日 5、按日 30 天、搜索/来源/日期/company_only、阅读器、手动同步（未点击）。
- `lib/news.ts`、`components/NewsMarkdown.tsx`（html:false + DOMPurify + 协议白名单 + 图片降级）、`components/news/{NewsCommon,NewsReader,HomeIntelSection}.tsx`。
- 阅读器桌面 560px 粘性右栏、<1200px 全屏浮层；公司线索→研报/研究、同日韭菜；免责声明/attribution/license。

### 修改
- `App.tsx` `/intel`；`Sidebar.tsx` fallback “情报台/讯”（扁平 7+1）；`Home.tsx` 三卡后“今日情报”5；`Settings/DailyTasksSection` 第四卡 22:30/23:30（无立即同步）；`lib/api.ts` Schedules.news；`index.css` news-md。

### 验证
- 构建：`index-CFzTfnge.js` 760,678 B / `index-Bb7yEMp8.css` 65,745 B；无新依赖。
- CDP 120/120：/intel 1440/390 亮暗 docSw=innerWidth；今日 5、30 日期格、12-09 缺失；搜索英伟达 341、宁德+company 14（已有研报/研究链接）；X/FB digest 卡；AI-HOT 阅读器 12-10 外链 rel 完整、javascript 0；XSS mock 无执行；首页 5 条与独立失败态；设置 4 卡、同值保存未点击；回归 5 页 0 错误。
- 未点击手动同步/未触发 live；POST /api/news/sync=0；未改后端/未提交。

### 遗留
- 手动同步 202/409 真机未点（代码/N1 API 覆盖）；设置保存未实际提交（同值未点）。
- AI-HOT 设置卡未显示调度器在线（health 未暴露线程状态）。
- 执行期遗留 headless Chrome 9333（PM session），待清理。
