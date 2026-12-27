# 01 · 产品经理评审：洛格精华吸收、Vault 路径整合、银行估值系统板块

**评审时点**：2026-12-25 18:00（周五，只读评审）  
**基线**：ValuationOS v0.7.0（`/api/health` 200）；全量 pytest 基线 867 passed（环境给定，本次 PM 未重跑）；`ValuationOS` 只是大仓库 `C:\Users\Administrator\Desktop\valuation-assets` 的子目录，`git status` 当前 **278 项**（225 untracked + 53 modified）。  
**范围**：只读核查代码、DB、API、目录与文档；未修改任何文件、未重启服务、未调用 LLM/生成任务。未实际触发网络抓取与浏览器渲染的项目均标「未验证」。

---

## 1. 本轮结论

三项需求都值得做，但不应并行硬塞：**先做 Vault 规范化与迁移（需求②）**，因为当前 4 个目录共 589MB，DB 中 100 多处绝对路径和 `report_id` 依赖旧路径，银行 skill 与巴菲特 skill 的落点也在其中，路径不稳则后续两项都会被返工。  
**洛格价值录只吸收“规范精华”**：门槛回报/反求、共享可复算估值内核、跨市场口径、3×3 敏感性与安全边际分档；不引入 DeepSeek `ask`，不做第二套报告或第二套审计闸门。  
**银行模块第一版**建议定位为：A 股 42 家银行 + 港股核心池约 16–20 家的「监测看板 + 三锚估值卡（PB–ROE / RI / DDM）+ 可调假设 + 敏感性」，**首版不接 11 表 Excel 深度报告、四维评分、画像、提醒与美股**。  
最大不确定性在数据源：akshare 1.20.70 存在 A/H 实时行情、财务指标、百度估值历史接口，但港股/美股公司缓存当天刷新失败，银行专项指标（不良率/拨备覆盖率/CET1/净息差）字段可用性尚未验证；因此银行开发前必须插入 **0.5 天数据可行性验证**。  
推荐四批：**① Vault 迁移 → ② 洛格文档 + 计算内核 → ③ 银行数据底座 + 页面 → ④ 银行深度 Excel/提醒/美股实验**。

---

## 2. 需求理解复述与澄清

### 2.A 需求①：吸收洛格价值录精华，作为巴菲特框架与 ValuationOS 的补充

**我理解你要什么**：以现有巴菲特 skill、`buffett_research.md`、`research_audit.py` 为主干，只取洛格价值录中现有框架缺少或表达更锋利的少数精华；不是把洛格全文搬成第二套框架。

**当前系统实际怎样（证据）**

- 洛格原件在桌面：`C:\Users\Administrator\Desktop\SKILL.md`（144 行，luoge-value v1.0）与 `C:\Users\Administrator\Desktop\luoge.py`（429 行，零依赖、标准库）。能力包括：
  - 8%/10%/12% 门槛价、IRR、安全边际、0/10/20/30% 分档价：`luoge.py:81-104`；
  - EPS×PE、银行 BV-ROE、FCFF、equity 四模型，反求增长/PE/ROE/PB/期末 PE、3×3 网格：`luoge.py:107-185`；
  - `check` 离线自检：`luoge.py:343-388`；`ask` 调 DeepSeek：`luoge.py:333-340`（依赖 `DEEPSEEK_API_KEY`）。
- 现有巴菲特框架已覆盖较多重叠内容：
  - 银行 PB–ROE、剩余收益、DDM 公式：`C:\Users\Administrator\Desktop\valuation-assets\大土豆开源最新文件\估值skills（持续更新）\巴菲特skills-改良版\skills\buffett\references\10-valuation-and-industry.md:63`；
  - 三情景、敏感性、安全边际、条件观察价：同文件 `:9,30,75-85`；
  - A/H 多市场折价、股息税、流动性提示：同文件 `:67-73`；
  - 反证与监控“指标—当前值—触发条件—后续核查”：`...\skills\buffett\SKILL.md:62,65,70`；`09-data-and-sources.md:17,29-31` 已有 ADR/多类股份与分红口径基础，但没有 ADR 1:n 换算、VIE、预扣税与逐笔分红汇率重算。
  - 事实/计算/假设/判断分层已写入 skill、prompt、审计多处。
- 真正的缺口：
  1. **门槛回报与反求未落到可执行规则**：巴菲特参考中仅 `01-thinking-frameworks.md:160` 有一句 hurdle rate 引语；`10` 没有 8/10/12% 最高支付价、股东 IRR、隐含增长/退出倍数/ROE/PB 的公式；`buffett_research.md:34-46` 的 `research.json` schema v1 只有 `base_value`、`margin`、三情景 `value`，没有门槛价/反求字段；`research_audit.py:86-113` 只能复算「DCF + EPS×PE 加权」，**不支持银行 BV-ROE、股权分派、IRR、反求或 3×3 网格**（`:139-177,542-606` 同样只核验价格/日期/市值/情景/安全边际）。因此银行研究目前无法在 `research.json` 中直接复算 PB–ROE 模型。
  2. **3×3 网格与 0/10/20/30% 分档价**只有原则与“至少 ±1% 敏感性/条件观察价”，未模板化；现有任务没有统一表格要求。
  3. **跨市场细节**：`10` 有 H 股/股息税/汇率原则，但没有 ADR 1 份= n 股、VIE、存托费、投资者身份与预扣税、每次分红按汇率重算的明示；`09` 也仅覆盖多类股份与分红归属，未覆盖 20-F/6-K/存托协议。
  4. **“先写一句公司卖什么、谁付款、为何持续付款”和“用下一次财报两个数字裁决”**：现有 SKILL 已有一句话结论、反证、监控与可证伪指标，属于“部分覆盖”，只需微调，不应大改。
- 工程现状：`ValuationOS/skills/` 目前只有 `daily-intel-brief`、`national-team-etf`、`product-loop`，没有任何通用估值计算脚本；`scripts/` 22 个文件中也没有估值计算器。把 `luoge.py` 原样塞入会形成与 `research_audit.py` 并行的第二条计算链。

**哪里需要你拍板**：吸收深度是“仅 skill 参考 + 共享计算内核”（推荐），还是本轮就把门槛价/反求/网格写进 `research.json` 并强制审计？见决策 D8。  
**边界建议**：不吸收 `ask`/DeepSeek 调用、DeepSeek Harness 安装说明、整份 13 行业选择表与独立报告模板；不把洛格作为新的侧栏或新研究流程。

---

### 2.B 需求②：把 4 个 Vault 文件夹整合进 ValuationOS，并规范内部存放路径

**我理解你要什么**：把散落在 `valuation-assets` 根目录的 4 个目录收进 `ValuationOS` 内部一处规范资产根，保持所有页面/接口可用，不丢历史数据；同时明确“用户研究资产 / 运行数据 / 代码 / 产品文档”的边界。

**当前实际（证据）**

| 目录 | 大小 | 文件数 | 角色与判断（只读核查） |
|---|---:|---:|---|
| `06_估值系统/` | 66 MB | 507 | **当前应用活跃输出根**：`个股研究` 5.3MB、`国家队持仓` 2.5MB、`韭菜指数` 59MB（33 个日期目录，其中 14 个 `_backup-*` 占 28MB，实际交易日 19 个；最新 2026-12-25）。 |
| `jiucai-daily-workflow-v3 (1)/` | 465 MB | 39,398 | 独立 v3 日更包：`work/` 349MB + `work-cn/` 116MB 占绝大部分；仅 29 个 `.py`、27,507 个 `.gz`、11,828 个 `.json`（work/backfill/2026-12-24、work/runs/2026-12-11 等）。**后端/前端/scripts 对 `jiucai-daily`、`jiucai.py` 无任何运行引用**；现有韭菜是 `backend/app/services/leek/` 的 v4 管线，权威规范为 `大土豆\韭菜指数-v4（可直接跑）\references\scoring-v4.md`（`leek/scoring.py:4`）。结论：**历史工作流归档，不应接入运行或合并进 leek v4**。 |
| `大土豆开源最新文件/` | 59 MB | 431 | **当前应用活跃研究资产**：`巴菲特skills-改良版` 34MB（含 `_work` 11MB、`输出` 23MB；`git ls-files` 显示其中 294 个文件已被 git 跟踪）、`个股研究专区` 15MB、`韭菜指数-v4` 5.3MB、`红利专区` 4.0MB、`显卡估值skill` 72KB、`00-总架构.*`。`reports_index` 扫描 `buffett_history_dir`，研报库 37 条中 31 条 `source=history` 来自这里（只读 SQL：`reports` 按 source 统计 31 history / 6 workshop）。 |
| `银行估值系统技能包（2026年10月15日传播版）/` | 77 KB | 10 | 技能文件 9 个与 `大土豆\估值skills（持续更新）\银行估值skills\bank-research-excel` **统一换行/BOM 后逐字节一致（9/9）**，仅 `安装说明.txt` 不同。**纯重复副本**；`红利专区` 里还有同名 zip 第三份（36KB）。 |

**Vault 根现状与耦合**

- 实际 `vault_root`（`ValuationOS\backend\data\config.json`）为 `C:\Users\Administrator\Desktop\valuation-assets`；派生属性全部在 `ValuationOS\backend\app\config.py:246-269`：`out_root = vault_root/06_估值系统`、`tato_root = vault_root/大土豆开源最新文件`，以及 `buffett_skill_dir`、`buffett_history_dir`、`leek_spec_dir`、`dividend_dir`。`ensure_dirs()`（`:399-422`）还会自动创建 `06_估值系统/{个股研究,韭菜指数,国家队持仓}`。
- **DB 中旧绝对路径（只读 SQL 实测）**：
  - `jobs.output_dir` 7/7、`jobs.params` 7/7（JSON 内 `out_dir`）；
  - `reports.dir_path` 37/37；`report_snapshots` 75 行（payload/body 无旧路径文本）；
  - `leek_days.dir_path` 18/18；`leek_runs.summary_json` 23 行；
  - `national_team_runs.payload_path` 18/24、`html_path` 18/24（`log_path` 在 `ValuationOS\backend\data`，不变）；
  - `tracking_*` 当前 0 行（但 schema 含 `report_id`，迁移脚本应一并处理）。
  - **关键**：`reports.id = sha1(dir_path.lower())[:12]`（`reports_index.py:115-116`，抽查 5/5 匹配）。目录一改，再次扫描会生成新 id；若不迁移，旧研报 id、`report_snapshots.report_id`（75 行）、`report_invalidations`、追踪引用会断或产生重复。
- **前端硬编码**：`FrameworkData.tsx:245,301-303` 直接写死 `obsidian://open?vault=Obsidian%20Vault&file=大土豆开源最新文件/红利专区/...`；`JobDetail.tsx:437`、`ResearchNew.tsx:769`、`Reports.tsx:493`、`Home.tsx:837` 文案写旧路径；`ReportDetail.tsx:75,95`、`Reports.tsx:48,111` 用“大土豆”作为来源标签（功能不受影响，建议改词）。
- **脚本/测试硬编码**：`ValuationOS\scripts\test_isolated.py:18-25` 只复制 `大土豆开源最新文件` 并设置 `vault_root=root`；`scripts\test_research_ui.py:24,33` 用 `BASE.parent / "06_估值系统/..."`；`backend/tests/test_system_map.py:37,54,73`、`test_leek_calendar_api.py:115,123`、`test_reports_normalize.py:42`、`test_report_maintenance.py:45`、`test_research_gate.py:154`、`test_research_integration.py:20` 等构造临时 vault 路径；系统地图 `test_system_map_covers_modules` 要求新增模块同步 `MODULES`/`MODULE_META`。
- **git 现状（容易踩坑）**：仓库根不是 `ValuationOS`，而是 `valuation-assets`；`大土豆` 有 **419 个已跟踪文件**、`06_估值系统` 有 **26 个已跟踪文件**。`ValuationOS\.gitignore:1-7` 和根 `.gitignore:1-13` 目前**都不忽略 `ValuationOS/vault/`**（实测 `git check-ignore` 返回 NOT_IGNORED）。若先建目录后加忽略规则，或直接移动已跟踪文件，会让 589MB/数万文件进入 `git status`，甚至产生大量已跟踪删除。旧目录中还有 `vol1.json`、`.lnk`、根 README 等，不属于本次 4 个目录，不纳入迁移。
- 磁盘：C 盘剩余约 **184GB**（39% 已用），双份复制与归档空间充足；数据总大小 589MB。

**目标布局建议（详见改进清单条目 1）**

```text
ValuationOS/
  vault/                         ← 新 vault_root；必须在 .gitignore 中忽略
    research/                    ← 原 06_估值系统（保留内部子目录名）
      个股研究/ 韭菜指数/ 国家队持仓/
    library/                     ← 原 大土豆开源最新文件（保留内部相对结构）
      00-总架构.md/.svg/.png
      估值skills（持续更新）/巴菲特skills-改良版/
      估值skills（持续更新）/银行估值skills/bank-research-excel/   ← 银行技能唯一权威副本
      估值skills（持续更新）/煤炭自由现金流估值模型/
      韭菜指数-v4（可直接跑）/ 红利专区/ 个股研究专区/ 显卡估值skill/
      参考方法论/luoge-value/     ← 可选，只读参考，不启用 ask
    archive/
      legacy/jiucai-workflow-v3/            ← 瘦身代码快照（约 590KB）
      legacy/jiucai-workflow-v3-runs.zip    ← work/work-cn 全量压缩包（待拍板）
      duplicates/银行估值系统技能包（2026-10-15）/
```

**迁移策略对比与推荐**

| 方案 | 做法 | 优点 | 风险/成本 | 建议 |
|---|---|---|---|---|
| 全量移动 | 直接搬到新路径 | 最干净、省磁盘 | 活跃写入中易损；旧脚本/DB/人工链接全断；git 已跟踪文件显示删除；回退需反向搬运 589MB | 仅在已充分演练并停服时可选 |
| **复制 + 旧目录只读冻结（推荐）** | 停服 → 复制到新根 → 校验清单/哈希 → 改配置与 DB → 启动验证；旧 4 目录保留 7 天只读不动 | 任何失败可立即切回旧 `vault_root`；不触碰 git 已跟踪文件；风险最低 | 过渡期占双份磁盘（峰值约 1.2GB，空间足够）；需文档说明旧目录冻结、禁止写入 | **采用**；验证通过且用户签字后再归档/清理旧目录 |
| 移动 + 旧路径 fallback | 旧路径找不到时自动映射读取 | 表面上兼容旧链接 | 易产生“读旧写新”或写回旧目录的分裂；测试面大；长期技术债 | 不推荐作为主方案；最多做一次性只读映射，不做长期兼容层 |

**哪里需要你拍板**：迁移方式、旧目录去留、465MB 工作流是否全量搬入、根目录命名、重复副本与旧备份处理，见 D1/D2/D3/D10。

---

### 2.C 需求③：新增「银行估值系统」板块（监测 + 测算 A 股 / 港股 / 备选美股银行）

**我理解你要什么**：在 ValuationOS 内新增一个银行专板块，能持续看 A 股、港股（最好也有美股）银行板块的相对估值与关键经营指标，并对单家银行做可复算的估值测算。

**当前系统实际怎样（证据）**

- **完全从零**：`backend/app/routers/` 14 个路由中无银行；`frontend/src/pages/` 15 个页面中无银行；DB 36 张表无 `bank_*`；`frontend/src/lib/nav.ts` 的 11 项兜底清单与 `backend/app/services/system_map.py:47-58` 的 `MODULES` 均无银行；`README.md:20` 仅写了“后续可做：……银行/煤炭等更多 skill 模块”。没有历史包袱，也无现成页面可改。
- **已有可直接复用的资产**：
  - `银行估值系统技能包（2026年10月15日传播版）\...\bank-research-excel\SKILL.md` + 5 篇 references + `check_bank_report.py` + 2 页传播版样例 xlsx（`总榜与四类榜`、`三类投资者榜`，标题为“40家A股上市银行量化榜”，价格截至 2026-10-15）；
  - 方法论：六种主估值方法（RIM、PB–ROE、历史 PB、历史 PE、同业 ROE 调整 PB、两阶段 DDM）、ROE×Ke 敏感性、组合权重（ROE 内生 30% + 历史倍数 20% + 同业 20% + 分红 30%）、双安全边际、四项基础分与三类画像（`bank-research-methodology.md:89-168,170-195,197-218`）；数据时点/单位/口径/红旗清单（`data-and-period-rules.md:15-25,41-60,106-118`）；11 表 Excel 规范（`excel-workbook-spec.md`）。
  - 大土豆 `个股研究专区/{北京银行,宁波银行,平安银行}` 各有 9–10 页 Excel 样例（含“估值系统/估值敏感性/股息估值/资产质量/同业比较/数据与来源”等），可作参考案例，不是现行数据源。
- **可复用的产品与架构范式**：
  - 红利专区：`routers/dividend.py:22-164`（overview/refresh 202/status/runs/file 下载）、`services/dividend_store.py`、`dividend_refresh.py`、`dividend_scheduler.py`、`pages/Dividend.tsx`（顶部数据日、自动调度标签、分页签和本地缓存）；
  - 国家队/韭菜：后台跑批 + DB 台账 + 失败/降级/stale 标注 + `system_map` 元数据 + `main.py:47-94` 路由/调度注册；
  - 侧栏 IA：`invest-market` 组顺序目前为 leek 50 → volume 60 → macro 70 → national_team 80 → dividend 90（`system_map.py:103+` 的 `MODULE_META`；`nav.ts`）；新银行入口适合放在红利之后（order 95），归入“投研 → 市场”。
- **市场与标的核查**：
  - A 股：`backend/data/cache/company_list.json` 抓取于 2026-12-25 10:25（A 股来源 akshare 成功），按名称匹配“银行/农商行”得 41 家，加上名称不含“银行”的 **张家港行（002839）**，共 **42 家**；分类约为国有大行 6、股份行 9、城商行 17、农商行 10（分类映射待导入时固化核验）。这印证了“约 42 家”；2026-10-15 样例写 40 家，说明名单会随新上市变化，应维护显式 universe 文件。
  - 港股：同一缓存 `sources={'A股':'akshare','港股':'error:cache','美股':'error:cache'}`，**港股/美股 items 均为 0**，当前无法从缓存生成港股池；需维护核心静态池并在数据验证时核对代码/上市状态。建议代表标的（代码待核验）：内银 H 股 工商银行 01398、建设银行 00939、农业银行 01288、中国银行 03988、交通银行 03328、邮储银行 01658、招商银行 03968、中信银行 00998、民生银行 01988、光大银行 06818、浙商银行 02016、重庆银行 01963、重庆农村商业银行 03618、青岛银行 03866 等；港资/国际大行 汇丰控股 00005、恒生银行 00011、中银香港 02388、渣打集团 02888、东亚银行 00023、大新银行集团 02356。A+H 同一发行人必须拆为两条（按市场分别计价），**不合并市值**。
  - 美股：akshare 有 `stock_us_spot_em`、`stock_financial_us_analysis_indicator_em`、`stock_us_valuation_baidu`，但缓存当天刷新失败、0 条可用数据；推荐首批不做，作为 feature flag 实验池，JPM/BAC/WFC/C/GS/MS/USB 为候选。
- **数据源离线探查（akshare 1.20.70 实际安装，仅函数存在性/源码确认，未联网验证字段完整性）**：

| 指标 | 可用接口（已安装） | 离线判断 | 未验证/风险 |
|---|---|---|---|
| A 股实时行情 | `stock_zh_a_spot_em()` | 1 次全市场；源码含 `最新价`、`市盈率-动态`、`市净率`、`总市值`、`流通市值` | 无行情日期字段；需按交易日/抓取时间赋值；反爬/限流；PE 是“动态”不能标 TTM |
| 港股实时行情 | `stock_hk_spot_em()` | 源码含 `最新价`、`市盈率-动态`、`市净率`；与现有 `company_search.py:91` 同源 | 当日缓存刷新失败；是否有总市值/股本字段未确认；港币/人民币/美元币种需明确 |
| A 股财务指标 | `stock_financial_analysis_indicator_em(symbol, indicator)`、`stock_financial_analysis_indicator`、`stock_financial_abstract`、`stock_financial_key_indicator_ths` | 接口存在；可望取得 ROE、EPS、BPS 等 | 字段名、报告期口径、是否含不良率/拨备/CET1/净息差**未验证**；需逐家缓存 |
| 港股财务指标 | `stock_financial_hk_analysis_indicator_em(symbol, indicator)`、`stock_financial_hk_report_em` | 接口存在 | 同上，且港股无强制季报，报告期不齐 |
| 历史 PB/PE 序列 | `stock_zh_valuation_baidu(symbol, indicator="市净率", period="近五年"/"全部")`；港股/美股同名 `stock_*_valuation_baidu` | 返回 `date/value`；可用于 5 年 PB 分位自建 | 每只银行一次请求（A 42 + H 17）；百度源稳定性/反爬未验证；`stock_a_indicator_lg` 在该版本不存在 |
| 分红/DPS | `stock_history_dividend_detail`、`stock_dividend_cninfo`、`stock_hk_dividend_payout_em`、`stock_hk_fhpx_detail_ths` | 接口存在 | 分红口径（年度/中期/特别）、税前/税后、是否有 DPS 列未验证；不能把中期+年度重复计 |
| 美股 | `stock_us_spot_em`、`stock_us_valuation_baidu`、`stock_financial_us_analysis_indicator_em` | 接口存在 | 当日缓存失败，0 行；首批不承诺 |

- **现有 research_audit 不支持银行模型**（见 2.A）：`research_audit` 每次只认 `dcf_weight` + `eps × pe`；银行模块必须使用独立共享计算内核，不能为了复用审计而把银行硬塞进 DCF。

**哪里需要你拍板**：市场范围、v1 深度、页面入口、刷新调度、默认假设口径，见 D4/D5/D6/D7/D9；旧备份处理见 D10。

---

### 2.D 需要你拍板的 10 个决策点（推荐默认）

| # | 决策点 | 推荐默认（建议直接拍板） | 备选/说明 |
|---|---|---|---|
| D1 | Vault 迁移方式与旧目录去留 | **停服 → 复制到 `ValuationOS\vault\` → 校验哈希 — 切换配置/DB → 启动验证；旧 4 目录冻结只读保留至验收签字，之后再归档/删除** | 直接全量移动（快但风险高）；移动 + 长期兼容层（不推荐） |
| D2 | 465MB `jiucai-daily-workflow-v3` 怎样搬 | **瘦身代码快照（590KB：jiucai.py/engine/baseline/assets/README/命令脚本）+ `work/`+`work-cn/` 打成 1 个 zip 放 `vault\archive\legacy\`；原目录冻结验证后再清理** | 全量 465MB 原样搬入；或只搬代码、原运行数据留在外部冷归档 |
| D3 | 新根目录名与布局 | **`ValuationOS\vault\`，下分 `research/`（原 06）、`library/`（原大土豆）、`archive/`；加入 `.gitignore`；保持库内部子目录与相对路径不变** | `assets/`（易与前端资源混淆）；`data/`（易与 `backend/data` 运行时混淆） |
| D4 | 银行模块市场范围 | **A 股 42 家全量 + 港股核心池约 16–20 家（内银 H + 港资/国际大行）；美股首批不做，仅保留 market 字段与实验开关** | 首批含美股（数据未验证，不建议）；或港股只做国有大行+招行等 10 家 |
| D5 | 银行 v1 功能深度 | **监测看板 + 个股估值卡：PB–ROE / RI / DDM 三锚、可调假设、三情景、现价反求、3×3 敏感性、0/10/20/30% 观察价；不含 11 表 Excel、四维评分、画像、综合打分、提醒** | 首版直接接 Excel 深度报告（P2，工作量大）；只做静态榜不做计算（价值不足） |
| D6 | 页面入口与信息架构 | **路由 `/banks`（详情 `/banks/:market/:code`），侧栏“投研 → 市场”，排在红利专区之后（order 95），名称“银行估值”，印章“银”** | 放“投研 → 研究”（更偏研究，但总览属性弱）；名称“银行估值系统” |
| D7 | 刷新频率与调度 | **v1 手动刷新 + 页面显著显示数据日/stale；紧随其后加工作日 16:15 自动行情刷新（默认开、可关）；财报指标按报告期变化/手动强制刷新，历史 PB 一次性建立后每日增量** | v1 即内置 16:15 定时（多约 0.5–1 天）；永久仅手动 |
| D8 | 洛格精华吸收深度 | **本轮：skill 参考 10/09/SKILL 文档吸收 + 抽取共享纯 Python 计算内核（四模型子集/反求/IRR/门槛价/3×3）；不改 `research.json` 审计闸门、不接 `ask`** | 本轮即扩展 `research.json`（可选块或 v2）并强制审计（风险/工作量高，建议留待真实使用后） |
| D9 | 银行估值默认假设口径 | **Ke 默认 10%（可改，标注“默认假设”，参考区间 9.5–11.5%）；g 默认 3%；可持续 ROE 预填最新年报加权 ROE 但标“报告值→情景假设，需可持续化”；支付率取最新完整年度，缺失则 30% 并显著标注；三锚并列不自动加权；`Ke≤g`/价值非正显示“不适用”** | 默认做 Rf+β×ERP 推导（需更多数据/参数争议）；或按银行 skill 默认权重 30/20/20/30 合成单一中枢（首版不建议） |
| D10 | 旧备份与重复副本 | **迁移首轮不删除任何东西：06 里 14 个 `_backup-*`（28MB）、两处银行技能重复副本、旧顶层目录均冻结保留；只建立权威副本与清单，验收后再由你签字清理** | 迁移时顺便清理（省空间但不可回退，不建议） |

---

## 3. 改进清单（按收益/成本排序，7 项）

> 工作量口径沿用 PM 说明：S < 半天；M ≈ 1–2 天；L > 2 天（单人估算，未经执行层核价）。

### 条目 1｜P0｜先规范 `ValuationOS\vault\` 资产根并完成可回退迁移（需求②，所有后续工作的前置）

- **用户影响**：以后只在一处维护“用户研究资产”；迁移期间任何疏漏都会导致研报库打不开、历史任务找不到目录、韭菜/国家队归档断链、系统地图文档 403、红利下载失败。当前涉及 589MB、约 4 万个文件、DB 中 100+ 行绝对路径和 37 个按旧路径生成的研报 id。
- **证据**：见 2.B 的大小表、`config.py:246-269`、`reports_index.py:115-116`、`reports_index.py:632-633`、`system_map.py:363-395,947-972`、`FrameworkData.tsx:245,301-303`、DB 抽查（`jobs` 7/7、`reports` 37/37、`leek_days` 18/18、`national_team_runs` 18/24、`leek_runs.summary_json` 23）、`scripts/test_isolated.py:18-25`、`git check-ignore` 结果、根 `.gitignore` 与 `ValuationOS\.gitignore`。
- **建议改动范围（模块/文件级）**

  1. **先建忽略规则**：在根 `.gitignore` 增加 `ValuationOS/vault/`，并在 `ValuationOS\.gitignore` 增加 `vault/`（双保险）；在复制任何文件前验证 `git check-ignore -v` 命中。
  2. **执行一次性迁移脚本**（新增 `ValuationOS\scripts\migrate_vault.py`，只由执行阶段在停服窗口运行）：停服 → 备份 DB（SQLite backup API/一致性快照）与 `config.json` → 复制 4 类资产到上表目标 → 逐文件清单/大小/SHA256 校验 → 原子更新 `config.json` 的 `vault_root` 与 `DEFAULT_VAULT`（`config.py:39,211`）→ 重写 DB 绝对路径并重算、级联 `reports.id` → 写迁移清单 `vault\MIGRATION.md`（旧→新映射、校验摘要、回滚步骤）。
  3. **配置与派生属性**：`config.py:246-269` 的 `out_root → vault\research`、`tato_root → vault\library`；`buffett_skill_dir`、`buffett_history_dir`、`leek_spec_dir`、`dividend_dir` 相对结构不变；新增 `bank_skill_dir`（指向 `vault\library\估值skills（持续更新）\银行估值skills\bank-research-excel`）；新增可选 `vault_library_root` 别名但**不改现有 API 字段名**（避免 `/api/settings.derived` 破坏前端/测试）。`ensure_dirs()` 适配新 `out_root`。
  4. **全量代码引用更新**：
     - 后端：`research_jobs.py:306,368`（SKILL_DIR、输出目录）、`agent_runner.py:151-152`（--add-dir）、`reports_index.py:632-633,954-989`、`leek/pipeline.py:198`、`routers/leek.py:236-239`、`leek/fetch.py:1650-1654`、`national_team/archiver.py:23-25`、`dividend.py:25-64`、`routers/system.py:643-651`、`system_map.py:136-165,235,302,327,363-395,524,567,651,891-897,947-972`、`routers/system_map.py:82`。
     - 文案/链接：`frontend/src/components/dividend/FrameworkData.tsx:245,301-303` 的 `obsidian://` 硬编码改为不依赖 vault 名（推荐改为页内查看/下载 + 展示当前路径，或由后端返回相对路径），不要继续写死 `大土豆开源最新文件/...`；`JobDetail.tsx:437`、`ResearchNew.tsx:769`、`Reports.tsx:493`、`Home.tsx:837` 文案更新；`ReportDetail.tsx:75,95`、`Reports.tsx:48,111`“大土豆”来源标签可改为“资产库历史”。
     - 测试/脚本：`scripts/test_isolated.py:18-25`、`scripts/test_research_ui.py:24,33`、`backend/tests/test_system_map.py:37,54,73,221`、`test_leek_calendar_api.py:115,123`、`test_reports_normalize.py:42`、`test_report_maintenance.py:45,239`、`test_research_gate.py:154`、`test_research_integration.py:20`、`test_national_team.py:479`、`test_settings_api.py:51,59,71`、`test_api_smoke.py:49`。
     - 文档：根 `README.md` 与 `ValuationOS\README.md` 的目录/设置/系统地图说明；`docs\product-loop` 历史文档不改。
  5. **DB 迁移细则**：重写 `jobs.output_dir`、`jobs.params.out_dir`、`reports.dir_path`、`leek_days.dir_path`、`leek_runs.summary_json`（JSON 字符串内路径）、`national_team_runs.payload_path/html_path`；`tracking_theses/reviews.report_id` 若未来有数据也级联；**对 37 条 reports 重新计算 id = sha1(new_dir_path.lower())[:12]，同步更新 `report_snapshots.report_id`（75 行）、`report_invalidations.report_id`；`report_checks`/`reports.snapshot_id` 无需改**。迁移脚本不得删除旧文件夹；回滚脚本用备份 DB/config 并把 `vault_root` 指回旧根。
  6. **归档与去重**：`jiucai-workflow-v3` 按 D2；银行技能包按 D10（权威副本放 library，重复原件归档，不删）；`06_估值系统` 内部路径与 `_backup-*` 原样保留。
- **工作量**：**L（约 2–3 人日）**：0.5 天盘点/备份/清单；0.5–1 天代码/测试/文档；0.5–1 天 DB 迁移、联调与回滚演练。
- **风险与回退**：
  - 风险：迁移时仍有调度/任务写入 → 必须停服并确认无 running 任务；DB `report_id` 变化使旧收藏链接失效（可接受；若需保留可加 old→new 别名表，但首版不要求）；Windows/Obsidian/同步盘锁文件 → 复制前关闭相关程序，失败即重来；git 已跟踪文件 → 采用复制冻结策略，旧目录不动，避免跟踪删除；465MB/39k 文件复制慢 → 打包 zip 减少文件数。
  - 回退：停服 → 恢复 `backend/data/valuationos.db.bak-*` 与 `config.json.bak-*` → 旧目录仍原样 → 改回 `vault_root` → 启动验证；新 `vault` 可保留或删除（删除需用户确认）。
- **验收标准（Given/When/Then）**
  1. Given 新根目录与忽略规则，When 执行 `git check-ignore -v "ValuationOS/vault/README.md"` 并查 `git status --short | grep "ValuationOS/vault"`，Then 忽略规则命中且 `git status` 不出现任何 `vault` 新文件。
  2. Given 停服后完成复制/切换，When 对比迁移清单哈希与源文件，Then 所有纳入的资产逐文件哈希一致、无缺失；`vault` 总大小与 `6xx MB` 解释一致（按 D2 选择，最多约 590MB；瘦身方案另加 zip）。
  3. Given DB 迁移完成，When 只读查询：`reports` 仍为 37 行（36 latest）、`report_snapshots` 75 行、`leek_days` 18 行、`jobs` 7 行；所有 `dir_path/output_dir/payload_path/html_path` 均以新 `vault` 前缀开头且路径存在；每条 `reports.id == sha1(dir_path.lower())[:12]`；Then 无旧前缀残留、无重复 id。
  4. Given 服务重启，When GET `/api/settings`、`/api/system-map`、`/api/reports`、`/api/reports/{new_id}`、`/api/leek/days/2026-12-25`、`/api/national-team/latest`、`/api/dividend/overview`、`/api/system-map/doc/buffett_skill`，Then 全部 200；研报详情/文件可打开，系统地图显示新路径，红利框架/工作簿下载正常；`POST /api/reports/scan` 后 `reports` 仍为 37 行、无新增重复。
  5. Given 迁移后新运行一次任务（测试目录/临时 vault 测试即可），When 写入新产出，Then 落盘在 `ValuationOS\vault\research\...`，旧目录无新增文件；回退步骤演练可在旧根恢复上一版本页面。
- **独立验证步骤**：按验收 1–4 执行 `git check-ignore`、哈希校验清单、只读 SQL、逐个 GET（或浏览器打开研报库/韭菜日页/国家队/红利/设置-系统地图）；重跑 `backend\.venv\Scripts\python.exe -m pytest -q`（目标 ≥867 passed + 新增路径测试）与前端 `npm.cmd run build`。

---

### 条目 2｜P1｜把洛格价值录的规范精华补进巴菲特参考（需求①·文档层）

- **用户影响**：新发起的巴菲特研究（尤其银行/港股/美股 ADR）会自然产出“门槛回报—最高支付价—反求—敏感性网格—跨市场税/ADR 换算”这些更可执行的分析；不改变现有任务和接口，零运行风险。
- **证据**：`10-valuation-and-industry.md:7,9,30,53,63,67-73,75-85` 已有估值、银行三公式、安全边际、敏感性原则，但无门槛价、反求、3×3 矩阵、ADR/VIE/预扣税；`01-thinking-frameworks.md:160` 只有 hurdle 引语；`09-data-and-sources.md:17,29-31` 有 ADS/多类股份/分红口径，缺存托比率、存托费、20-F/6-K、预扣税；`SKILL.md:62,65,70` 有一句话结论/反证/监控，可微调“卖什么/谁付款/为什么持续/下一次财报两个数字裁决”；`buffett_research.md:34-46`、`research_audit.py:86-113,542-606` 目前无相关字段。
- **建议改动范围**：
  1. `vault\library\估值skills（持续更新）\巴菲特skills-改良版\skills\buffett\references\10-valuation-and-industry.md`：新增“要求回报与门槛价”小节（8%/10%/12% 三档、最高支付价、股东 IRR、期末价值/分派、安全边际与 0/10/20/30% 观察价）；“现价反求”小节（隐含统一增长、隐含退出 PE/ROE/PB，注明单变量反求、非预测）；“3×3 敏感性”小节（至少覆盖最敏感两驱动，含一次低增长/估值收缩）；在 A/H 节补 ADR 1:n、VIE、存托费、预扣税与跨币分红逐笔汇率重算。
  2. `09-data-and-sources.md`：补 20-F/6-K、存托协议、预扣税与投资者身份/渠道、ADR 换算、跨币分红汇率记录。
  3. `SKILL.md`：完整研究流程第 4 步与报告内容补充“门槛价/反求（适用时）”；两处措辞加“先写一句公司卖什么、谁付款、为何持续付款”“下一次财报用两个数字裁决”；元数据版本 `2.2.0 → 2.3.0`，写变更记录。同步在 `vault\library\参考方法论\luoge-value\` 存一份带来源说明的参考抄本（可选）。
  4. **不改** `buffett_research.md`、`research_audit.py`、`research.json` schema；`research_jobs.py:29-30,302-306` 每次任务直接读取磁盘 skill，无 prompt hash/版本校验机制，改动仅对下一次任务生效；在 SKILL.md 变更记录留痕即可。
- **工作量**：**S（约 0.5 人日）**。
- **风险与回退**：风险是把门槛率写成固定普适标准或与现有“不得机械 20% 折价”冲突 → 必须写成“个人要求回报情景/可调”，保留“Ke 独立估计、门槛率≠WACC、风险提示”；错别字/重复规则。回退 = 单文件 git diff 还原（先记录原文件哈希/备份），不影响任何测试。
- **验收标准**：
  1. Given 修改后的 `10`，When grep 关键词“8%/10%/12%|最高支付价|隐含|反向反求|3×3|ADR|VIE|预扣税|逐笔汇率|0%、10%、20%、30%”，Then 每项都有明确公式/口径且未新增“固定 20% 安全边际为通用规则”等禁止表述。
  2. Given 一个银行示例（如 BPS=10、ROE=12%、Ke=10%、g=3%），When 按文档公式手算，Then 文档示例给出 `PB=(0.12-0.03)/(0.10-0.03)=1.2857`、`价值=12.86`，口径无矛盾。
  3. Given `SKILL.md` 元数据与变更记录，When 检查，Then 版本号已递增且记录说明本次来源（洛格价值录精华，非替代）；`buffett_research.md` 哈希/内容未变。
  4. Given 运行全量 pytest，Then 867 基线不下降；文档改动无代码测试新增失败。
- **独立验证步骤**：`git diff` 审阅三份 md；用 grep 核对关键词；抽样重算文档中的公式示例；运行 pytest；不需要调用 LLM。

---

### 条目 3｜P1｜抽取洛格式共享可复算估值内核（需求①·计算层）

- **用户影响**：银行模块的 PB–ROE / 银行情景 / IRR / 反求 / 敏感性有唯一可测试实现；用户/执行层也能离线复算，不再靠 LLM 心算。后续若要把门槛价纳入研究审计，有一处可信核心可接。
- **证据**：`luoge.py` 已有完整实现与黄金自检：`prices()` 分档价 `:81-86`、`equity()` IRR/门槛价 `:89-104`、`eps_or_bank()` 增长/ROE/PE/PB 反求与 3×3 网格 `:107-148`、`enterprise()` FCFF 反求 `:151-185`、`check()` `:343-388`；`research_audit.py:86-113` 只支持 DCF+EPS×PE 加权，没有银行/股权/反求/IRR/网格；`scripts/` 无估值计算 CLI。
- **建议改动范围**：
  1. 新增 `ValuationOS\backend\app\services\valuation_core.py`（或 `services\valuation\models.py`）：仅标准库的纯函数库，移植/精简四模型（eps、bank、equity、fcff 的现有语义）和 `prices/bands`、`hurdle_values`（8/10/12%）、`irr`、反求（growth/roe/pe/pb/exit/next_flow）、3×3 `grid`、负价值/无根提示；不引入 `pandas`/网络/IO；输出字段保持清晰。
  2. 新增薄 CLI `ValuationOS\scripts\valuation_calc.py`：`check` / `calc` / `demo`，不包含 `ask`、不读取 `DEEPSEEK_API_KEY`、不调用任何模型 API。
  3. 新增 `backend/tests/test_valuation_core.py`：移植 `luoge.py:352-388` 黄金数值与非法输入拒绝用例，补充银行 PB–ROE 解析例（Ke≤g 拒绝/不适用、ROE≤g 处理、负价值 margin=None、无根返回 None）。
  4. 银行模块（条目 5）直接调用该库；**`research_audit.py` 本轮保持原样**，不把新内核接成强制审计闸门（避免 867 测试与既有 research.json 回归）。
- **工作量**：**M（约 1–1.5 人日）**（含单测；若只移植 bank/eps 可压到 0.5–1 天）。
- **风险与回退**：数值语义偏差（折现时点、默认 terminal_flow、数组长度、无解处理）→ 黄金用例 + 回代校验（PV+终值=价值、价格=价值时 margin=0、反求回代）；新文件独立，不影响主流程，回退=删除新文件与测试。禁止包含 `urllib` 模型调用逻辑。
- **验收标准**：
  1. Given 移植的 `luoge.py` 基准 eps 例（price 95，EPS 5.8、g 0.06、payout 0.7、PE 14、rate 0.10、years 5），When 调内核，Then value=85.66168351、exit_price=108.6639169、IRR≈7.538641%、margin≈-10.901393%、required_growth≈8.426142%（误差 ≤1e-7），且 `grid["+0pp"]["1.0x"] == value`。
  2. Given 银行例（BPS=12、ROE=12%、payout=40%、PB=0.9、rate=11%、years=5），When 调 bank 模型，Then 期末 BVPS=12×(1+0.12×0.6)^5、折现/反求/分档价与 `luoge.py check` 原实现一致；Given Ke≤g 或 ROE≤g，Then 返回明确不适用/拒绝，不产生 NaN/负目标价。
  3. Given 非法输入（未知字段、payout>1、WACC≤g、shares≤0、NaN），Then 全部抛出可读 `ValueError` / CLI 非零退出且打印原因；`valuation_calc.py check` 输出自检通过。
  4. Given 内核源码与依赖，Then 无 `urllib`/`requests`/DeepSeek/LLM 调用，无文件写入；全量 pytest 通过且新增测试 >= N。
- **独立验证步骤**：运行 `backend\.venv\Scripts\python.exe scripts\valuation_calc.py check` 与 `calc` 示例；pytest；`grep -R "deepseek\|DEEPSEEK\|urllib" backend/app/services/valuation_core.py scripts/valuation_calc.py` 应无命中。

---

### 条目 4｜P1｜打通银行数据底座与手动刷新（需求③·数据层）

- **用户影响**：没有可信数据就不该上页面。该条目决定“监测”是否可信：每只银行的价格/PB/PE/ROE/BPS/股息率要有来源、日期、报告期、缺失与 stale 标记；刷新失败不能拖垮整页。
- **证据**：DB 无 `bank_*` 表；`company_list.json` 显示 A 股 2026-12-25 可识别 42 家银行（41 个含银行/农商行 + 张家港行 002839），而港股/美股来源均为 `error:cache` 且 0 条；akshare 1.20.70 的 `stock_zh_a_spot_em`/`stock_hk_spot_em` 源码含最新价、市盈率-动态、市净率、总市值（A 股）；`stock_financial_*_analysis_indicator_em`、`stock_*_valuation_baidu`、`stock_hk_dividend_payout_em` 等接口存在；银行专项指标（NPL/拨备/CET1/NIM）无现成证据；`bank-research-methodology.md:15-56` 与 `data-and-period-rules.md:15-60,106-118` 定义了银行质量

指标与口径要求；但具体可用字段、更新频率与限流情况须先做数据源验证，不可在 PM 阶段假定。

- **建议改动范围（模块/文件级）**
  1. **先导验证（0.5 天，必须先做）**：用已安装 `backend\.venv`（akshare 1.20.70）对 3 家 A 股（如招商银行 600036、宁波银行 002142、北京银行 601169）+ 2 家港股（如汇丰控股 00005、招商银行 03968）+ 1 家美股（JPM，仅探测不纳入）各跑一次只读抓取，记录：原始返回列名、价格日口径、`市盈率-动态` 与 PB 定义、ROE/EPS/BPS 是否可得、NPL/拨备/CET1/净息差是否可得、DPS 口径、耗时与失败率、请求频率限制。产物写入本轮执行文档。若银行专项质量指标不可得，v1 只展示基础估值指标，质量指标显示“—”并标注未获取，不做半假数据。
  2. **标的全集**：新增 `backend/app/services/bank/universe.py`（或 `backend/resources/banks/universe.json`）固化 A 股 42 家名单与分类（6 国有大行 / 9 股份行 / 17 城商行 / 10 农商行），显式包含名称不含“银行”的张家港行 002839；港股核心池约 16–20 家（代码导入时逐一核验，标注 `dual_listed` 与 H/A 关系）；美股名单留空并由 `bank_us_enabled=false` 关闭。测试断言无重复 `(market, code)`、分类合计等于名单数。
  3. **数据层**：新增 `backend/app/services/bank/fetch.py`（akshare 薄包装，可 monkeypatch，失败限流重试/退避）、`store.py`、`refresh.py`。`backend/app/db.py` 增加：
     - `bank_metrics`：`market, code, name, category, currency, price, price_date, market_cap, pb, pe_dynamic, roe, roe_basis, bps, eps, dps, payout_ratio, dividend_yield, report_period, disclosure_date, npl_ratio, provision_coverage, cet1, nim, stale, stale_reason, sources_json, flags_json, fetched_at`（不适用列为 null，绝不写 0；质量指标列可空）；
     - `bank_pb_daily`：`market, code, date, pb, pe, dividend_yield, source`（用于 5 年分位，先建表，抓取失败可空）；
     - `bank_refresh_runs`：`id, trigger, status, stage, started_at, finished_at, error, summary_json`。
  4. **刷新编排**：分阶段 `quotes → fundamentals → history`；A 股行情一次全市场快照、港股行情一次快照；财务指标按 `(code, report_period)` 缓存，报告期未变且未超龄（如 7 天）不重抓，手动“强制刷新财报”可覆盖；历史 PB 首次逐只抓取并落 `bank_pb_daily`，之后按日追加；阶段失败不丢上次成功快照，整体 `succeeded/degraded/failed`，单只失败写入 `summary_json` 并在该行 `stale=1`/缺失说明。刷新使用后台线程 + 运行锁（参考 `dividend_refresh.start_run` 409 模式），**所有 GET API 只读 SQLite，不触网**。
  5. **接口**：新增 `backend/app/routers/bank.py` 并在 `main.py` 注册：`GET /api/banks/overview`（支持 `market/category/q/sort/order`，返回 `as_of/rows/数据日/stale/runs`）、`GET /api/banks/{market}/{code}`（单行 + 数据来源 + 默认计算输入）、`POST /api/banks/refresh`（202/409）、`GET /api/banks/refresh/status`、`GET /api/banks/runs`。v1 只做手动刷新；定时 16:15 留作紧随小批次（D7）。
- **工作量**：**M–L（约 2–3 人日）**：先导验证 S（0.5 天）；抓取/缓存/清洗与字段映射 M–L（1.5–2 天，取决于验证结果）；DB/API/store S–M（0.5–1 天）；单测 M。接口/刷新测试不应触网。
- **风险与回退**：数据源反爬/限流/超时 → 节流、缓存、单只降级、保留旧快照；财务与银行专项指标字段不稳定 → null + 明确标注、不编造；行情日期缺失 → 以交易日历/抓取日赋值并标注；A+H 总市值口径（总股本×各自价格）不能相加 → 标 `dual_listed` 与口径说明；PE 动态不等于 TTM → 字段名与界面都写“PE（动态）”；港股名单/代码失准 → 导入前逐一核验。回退：v1 是新模块、无旧数据依赖；可用 feature flag 隐藏路由/入口，停用刷新接口，保留表不影响旧功能；数据缓存位于 `backend/data/banks/` 可清理。
- **验收标准（Given/When/Then）**
  1. Given 数据源验证完成，When 查看验证记录，Then 列明每项指标的源接口、原始字段、日期口径、缺失率与限流表现；若质量指标不可得，文档与实现均显式标“未获取”，不存在臆造字段。
  2. Given 手动触发 `POST /api/banks/refresh`，When 成功完成，Then `bank_refresh_runs` 新增记录；`bank_metrics` 至少有 42 条 A 股记录（若个别停牌/接口失败则对应行 stale 并说明）及港股核心池记录；每条 `price/pb/pe_dynamic/market_cap` 与源快照一致（抽查招商、宁波、北京、汇丰 4 只与原始响应转存比对）；缺失指标为 null；`sources_json` 含源接口、抓取时间、价格日。
  3. Given 断开网络或模拟部分银行抓取失败，When 刷新，Then 运行结果为 `degraded` 或 `failed` 而非整页 500；上次成功快照不被清空，失败行标 stale；再次 GET 仍返回 200。
  4. Given 刷新运行中再次 POST，When 并发请求，Then 返回 409；Given 读取 `/api/banks/overview`，Then 不发起任何网络请求（可在测试中 monkeypatch 网络库断言）且本地 p95 响应 < 300ms（数据量 < 100 行）。
  5. Given 数据写入，Then 仅落在 `backend/data/banks/` 与 SQLite（及未来 `vault/research/银行估值/`），旧 vault 目录无新增；运行 pytest 通过。
- **独立验证步骤**：执行阶段先交数据源验证记录；启动后 `curl` 刷接口与状态；只读 SQL 抽查 `bank_metrics` 行数与 4 只样本值；用 monkeypatch/断网模拟部分失败；grep 确认 GET 路由无 fetch 调用；pytest。

---

### 条目 5｜P1｜上线「银行估值」总览与个股估值卡（需求③·产品/UI 层）

- **用户影响**：这是用户真正看到并每天使用的部分：一屏看全 A 股 42 家与港股核心池的 PB/PE/股息率/ROE/报告期/数据新鲜度；点开单家银行，能改假设并即时看到 PB–ROE/RI/DDM 三锚价值、安全边际、现价隐含 ROE/g、3×3 敏感性与 0/10/20/30% 观察价；不会把“低 PB”包装成无条件便宜。
- **证据**：侧栏与路由现状：`frontend/src/lib/nav.ts`（11 项兜底，`invest-market` 顺序 50/60/70/80/90）、`frontend/src/App.tsx:34-49`、`frontend/src/components/Sidebar.tsx:18-28`；后端模块注册必须同步 `system_map.py:47-58` 与 `MODULE_META`，否则 `test_system_map_covers_modules` 失败；可复用页面范式见 `Dividend.tsx:546-890`（数据日/自动状态标签/页签）与 `routers/dividend.py`；银行公式与默认权重见 `bank-research-methodology.md:89-168,170-180`；三锚公式见 `10-valuation-and-industry.md:63`。
- **建议改动范围（模块/文件级）**
  1. **后端纯计算 API**：`backend/app/routers/bank.py` 增 `POST /api/banks/valuation`（无状态、不写 DB、不调 LLM；输入 `market, code, assumptions{roe,ke,g,payout,bps,eps,dps,scenario...}`；返回 `pb_roe`（合理 PB、每股价值、适用性）、`ri`（5 年显式 + 终值，逐年的 BV/RI/现值）、`ddm`（D0/EPS、payout、5 年显式 + 终值）、`pe_crosscheck`（正常化 EPS×PE，仅辅助）、`reverse`（现价隐含 ROE = g + PB_obs×(Ke−g)；隐含 g = (ROE − PB_obs×Ke)/(1−PB_obs)，PB_obs≠1；或由内核根求解）、`bands`（价值>0 时的 0/10/20/30% 价与 margin）、`sensitivity_grid`（ROE × Ke 或 ROE × g，默认 3×3，标注不可用格）；由 `valuation_core` 统一计算，返回公式版本与“事实/计算/假设”字段标签。金额/百分比小数口径统一在 API 文档与响应中标注。
  2. **前端**：新增 `frontend/src/pages/BankValuation.tsx`（或 `Banks.tsx`），路由 `/banks` 与 `/banks/:market/:code`；`frontend/src/components/bank/*`（总览表、分类筛选、搜索、个股估值卡/抽屉、敏感性矩阵、方法说明）；`lib/api.ts` 增类型；`App.tsx` 增路由；`nav.ts` 兜底增 `banks`；`Sidebar.tsx` `NAV_ICON` 增图标；后端 `MODULES` 增 `{"id":"banks","name":"银行估值","seal":"银","path":"/banks","desc":"A股/港股银行估值监测与测算"}`，`MODULE_META` 增 `group:"invest-market", order:95`、sources/storage/refresh/endpoints/open_key（如需打开目录，新增 `out_bank` 与 `OPENABLE_KEYS`）；`system_map.py` `DOC_SPECS` 增 `bank_skill`（银行 SKILL.md）等。
  3. **总览页结构**：顶部标题 + 市场页签（A 股 42 / 港股核心 / 美股（暂未开放，不显示或禁用））+ 数据日/报告期/抓取时间/stale 标签 + 手动刷新按钮；概览条（中位 PB、中位股息率、中位 ROE、最便宜/最贵提示，缺失显示“—”）；筛选（全部/国有大行/股份行/城商行/农商行/香港本地及国际、仅看核心池、搜索）；表格列建议：名称/代码/类别/现价/PB/PE（动态）/股息率/报告期 ROE/BPS/近 5 年 PB 分位/基准锚价值/安全边际/数据日；支持排序；移动端改为卡片列表，不强制横向滚动；A+H 拆行并带“A+H”标记，不合并。
  4. **个股估值卡**：事实区（价格、市值、PB、PE（动态）、ROE 报告值与口径、BPS、DPS、支付率、质量指标可得则列；每项来源/日期）；假设区（可持续 ROE、Ke、g、支付率，默认按 D9，全部可改，带“假设”标签与重置）；结果区（三锚并列，不自动加权；默认主锚 PB–ROE；`Ke≤g`、价值≤0、数据缺失显示“不适用/暂不可估”及原因）；三情景（悲观/基准/乐观）与 3×3 敏感性；反求区；观察价阶梯；明确“仅供研究，不构成买卖指令”。空态：刷新前显示说明与刷新按钮；stale/部分缺失逐项标注。
  5. **衔接边界**：v1 不在页面自动调用 Buffett/银行 agent、不启动 LLM、不提供“一键生成 11 表 Excel”（P2 条目 6）；可提供“查看银行方法说明/技能文档”只读链接（走系统地图白名单或页面内展示）；首页门户卡片不在 v1 范围。
- **工作量**：**L（约 2.5–3.5 人日）**：后端估值 API/测试 S–M；前端页面/组件/响应式 L；导航/系统地图/测试 M；视觉验收另计。
- **风险与回退**：默认假设被误读为研究结论 → 强制“假设/可调/默认值说明”，不用单一“综合分”；公式/口径错误 → 后端纯函数 + 黄金用例 + API 返回中间量；页面过载/移动端溢出 → 表列精简、卡片列表、1280/375 双视口验收；新增模块影响旧导航 → `system_map` 覆盖测试 + 兜底清单；回退：隐藏侧栏/路由与 `/api/banks` 路由即可，旧模块零改动；无 DB 迁移。
- **验收标准（Given/When/Then）**
  1. Given 数据已刷新，When 打开 `/banks`，Then 侧栏“投研 → 市场”出现“银行估值”（红利之后），`/api/modules` 返回 `banks` group/order；A 股页签显示 42 条、港股核心池显示约定数量；筛选“国有大行/股份行/城商行/农商行”、搜索“招商银行”、按 PB/股息率排序正确；缺失指标显示“—”；`GET /api/banks/overview` 不触网。
  2. Given 选招商银行 600036，When 输入 BPS=10、可持续 ROE=12%、Ke=10%、g=3%，Then PB–ROE 合理 PB 显示 1.2857（=0.09/0.07）、每股价值 12.86、若现价 10 则安全边际 22.22%、现价隐含 ROE=10.00%、20% 折价观察价 10.29；API 与页面数值一致且标注“计算”。
  3. Given 输入 Ke=10%、g=10%（或 Ke<g），When 查看结果，Then 显示“不适用：要求回报必须大于永续增长”，不出现负数/NaN/∞；Given BPS/ROE 缺失，Then 估值区禁用并写明缺失项；Given 价值非正，Then 不显示分档价。
  4. Given 调整乐观/悲观假设或驱动，When 重新计算，Then 三情景、3×3 网格与观察价同步更新；切换情景不改变“事实区”原始数据；每项显示数据日/报告期/假设标识。
  5. Given 视口 1280×900 与 375×812、亮/暗主题，When 打开总览与个股卡，Then 无横向溢出、无关键遮挡、无 console error；A+H 同一发行人显示为两行且页面无“合并市值”数字。
- **独立验证步骤**：用只读 SQL 取一只样本数据，按公式独立手算核对 API 响应；执行 `POST /api/banks/valuation` 边界用例；前端 `npm.cmd run build` 后重启，用 headless/手工在 1280 与 375 亮暗四组合打开 `/banks` 与详情，检查 console 并截图；跑 `test_system_map` 与新增银行测试、全量 pytest。

---

### 条目 6｜P2｜接入银行 skill 的深度 Excel 报告入口（需求③·深度报告，依赖登录修复）

- **用户影响**：需要单家银行 11 表深度研究时，不必手工拼接 prompt；可从银行页或研究入口一键建立任务，生成可复核 Excel 并自动跑结构检查。v1 不做，避免首版过重。
- **证据**：`bank-research-excel/SKILL.md` 已定义传播版（2 页）与完整版（11 表）工作流、`references/excel-workbook-spec.md` 固定表序、`scripts/check_bank_report.py` 可自动识别模式；大土豆已有北京/宁波/平安 9–10 表样例；`research_jobs.py:299-325` 现只渲染 Buffett prompt；最新研究任务 `8447433bcf4e`（2026-12-25 11:21:30）因 `Not logged in · Please run /login` 失败，**LLM/agent 链路当前不可用**；`research_jobs` 目录/SSE/审计/索引链路可复用。
- **建议改动范围**：银行深度报告入口只作为**可选按钮**（默认不自动跑）；复用 `research_jobs` 的创建任务/SSE/产物目录/事件流，新增银行专用 prompt 模板（指向 `bank_skill_dir` 与 11 表规范、要求运行 `check_bank_report.py`、输出到 `vault\research\银行估值\{code}-{date}\`），新增 `research_jobs` 任务类型或参数；页面显示入口与前置条件（CLI 登录状态），不把银行任务混入巴菲特 37 条研报索引（或明确标记来源并让 `reports_index` 支持扫描 `vault\research\银行估值`）。传播版（2 页+PNG）可更晚。
- **工作量**：**L（约 2–3 人日）**（依赖登录与 real LLM 运行验证；仅做“复制提示词 + 检查脚本”可降为 S/M）。
- **风险与回退**：LLM 登录/额度/耗时长；Excel 公式缓存与图表 QA 成本高；生成失败不应写坏已有文件；输出目录权限。回退：入口为独立按钮/独立 prompt 模板，隐藏入口即回退；不影响现有 Buffett 研究。**前置：先修复 `claude` CLI 登录并做一次真实试跑。**
- **验收标准**：
  1. Given 从招商银行估值卡点击深度报告，When 确认创建任务，Then 在 `vault\research\银行估值\` 新建独立目录（不覆盖），任务页可见状态；不自动触发（需 confirm）。
  2. Given 任务完成，When 运行 `python check_bank_report.py <workbook>`，Then 结构检查通过（或明确列出失败项与缺失数据说明）；输出满足 `excel-workbook-spec.md` 的 11 表顺序（或传播版 2 表）。
  3. Given CLI 未登录，When 创建任务，Then 提前给出可理解的失败/预检提示，不产生半成品覆盖历史；现有 `/api/reports` 不因银行目录扫描产生重复/误分类（明确 source）。
- **独立验证步骤**：先 `claude` 登录并做最小任务；检查输出目录与 `check_bank_report.py` 退出码；确认 `reports` 数量与既有 37 条无重复；回归 `/api/reports`、`research_jobs`。

---

### 条目 7｜P2｜增加银行监测增强与美股实验池（需求③·后续）

- **用户影响**：让“监测”从“看一眼”升级为“持续跟踪”：关注池、变化徽标（如 PB 跌至近 5 年 20% 分位以下/数据 stale）、16:15 定时刷新（若 D7 未在 v1 做），以及小范围美股银行实验池（JPM/BAC/WFC/C/GS/MS/USB）。
- **证据**：v1 不做提醒是边界；akshare 美股接口存在但 `company_list.json` 2026-12-25 美股 `error:cache` 0 条；`dividend_scheduler.py`/`news_scheduler` 有可复用调度/看门狗模式；`bank_pb_daily` 表在条目 4 已建但分位数据需稳定积累才能用于提醒。
- **建议改动范围**：`bank_watchlist` 表或复用 tracking；概览增加“关注/自选”筛选与变化标签；`bank_scheduler.py` 默认工作日 16:15 行情刷新 + 启动补跑 + 运行锁/失败状态；提醒先做页面内徽标（不做系统通知/推送）；美股用同一 schema 以 `market=US` 接入，`bank_us_enabled` 默认关闭，数据源验证通过后再开；分位提醒需至少 1 年数据或明确“样本不足”。工作量 M–L（1–3 天，视 US 数据验证与通知范围）。
- **风险与回退**：提醒误报/数据缺失导致错误信号 → 仅在数据新鲜且分位样本充足时提示，阈值可配置，文案只作研究提示；调度与现有任务重叠 → 16:15 避开 15:05/19:30/21:30；美股退市/ADR 口径 → 延迟。回退：feature flag 关闭定时/关注/美股页签，保留 v1。
- **验收标准**：
  1. Given `bank_enabled=true`，When 交易日 16:15 到达（测试用注入时间），Then 只触发一次刷新；重复 tick 幂等；重启后按最近交易日补跑一次；失败保留旧快照并标 stale。
  2. Given 关注一只银行且 PB 跌破设定分位（测试数据构造），When 加载总览，Then 显示研究提示徽标；Given 分位样本不足或数据 stale，Then 不显示价格结论性提醒并说明原因。
  3. Given `bank_us_enabled=false`（默认），Then 页面与 `/api/modules` 不暴露美股入口；打开开关且数据验证通过后，JPM 等只按各自市场独立展示，不与 A/H 合并。
- **独立验证步骤**：注入时间/模拟数据测试调度幂等、补跑、失败降级；页面检查徽标与文案；开关开/关验证路由与模块；回归旧调度。

---

## 4. 本轮不建议做（含原因）

1. **不接入洛格 `ask` / DeepSeek API，不把洛格全文做成第二套 skill、第二套报告体系或第二套审计**：`luoge.py:333-340` 依赖 `DEEPSEEK_API_KEY`，与现有本地模型/Claude CLI 链路、费用与密钥边界重复；把洛格流程整体并入会产生与 `buffett_research.md`/`research_audit.py` 冲突的“双轨”。只保留参考抄本与共享计算内核。
2. **本轮不把门槛价/反求/网格设为 `research.json` 强制字段或修改 `schema_version`**：`research_audit.py:86-113,542-606` 只认现有 DCF+EPS×PE；强改会触碰 867 测试基线及 37 条历史报告。先用文档 + 独立内核验证价值，后续再评估可选块 v1.1。
3. **不将 `jiucai-daily-workflow-v3` 的 465MB/39k 文件接入运行、调度或与 `leek` v4 合并**：当前应用零引用；v4 管线与 scoring-v4 已是权威；只做归档/瘦身，不迁移为活跃数据。
4. **不在银行 v1 做 11 表 Excel 生成、四维评分、三类画像、非补偿性风险上限、综合打分、提醒、盘中监控、全量美股**：这些属于 `bank-research-excel` 技能与后续版本；首版聚焦数据可信 + 三锚可复算 + 监测看板。
5. **不在 v1 自动启动 LLM/agent、不把银行页与巴菲特研究入口自动绑定**：最新任务因未登录失败（`Not logged in · Please run /login`）；且银行权威方法是银行 skill，不是通用 Buffett prompt；应避免生成“看似银行估值实为通用 DCF/PE”的结果。
6. **不清理旧备份/重复副本/旧目录、不提交或回滚 278 项 git 变更、不做长期路径兼容层**：06 的 14 个 `_backup-*`（28MB）与重复银行技能副本先冻结保留；git 已跟踪的大土豆 419 文件、06 的 26 文件采用复制冻结避免产生跟踪删除；兼容层会制造写回旧目录的分裂风险。
7. **不合并 A+H 同一发行人为一行/不把两地显示市值相加；不把“PE 动态”写成 TTM；不对缺失的 NPL/拨备/CET1/净息差填 0 或猜测值；不把低 PB 包装成无条件便宜**。

---

## 5. 依赖与前置条件

1. **用户拍板**：D1–D10 必须先确认，尤其 D1/D2/D3（迁移与目录）、D4/D5（银行范围与深度）、D7（调度）。
2. **停服维护窗口**：当前服务运行于 `http://127.0.0.1:8770`（v0.7.0，health 200）；必须停止后端/调度（或确认无运行中任务/写入）后再复制与 DB 迁移。当前 `jobs` 7 条（5 succeeded / 2 failed），`national_team_runs`/`leek_runs` 有历史记录；避免 15:05、16:15、19:30、21:30 等调度时点。
3. **备份**：迁移前备份 `config.json` 与 `valuationos.db`（含 WAL 一致性快照）；旧 4 目录直到验收签字保持原样；写校验清单（文件数/大小/SHA256）与回滚脚本。
4. **磁盘与文件锁**：C 盘剩余约 184GB，空间足够双份（峰值约 1.2GB）；迁移前关闭 Obsidian/同步盘/杀毒扫描对目标目录的占用；465MB 工作流建议打包，避免 39k 小文件复制抖动。
5. **git 安全**：仓库根为 `valuation-assets`，278 项未提交（225 untracked + 53 modified）；不得提交/回滚；**必须先加 `ValuationOS/vault/` 忽略规则并验证**，再复制任何文件；旧已跟踪目录保留不删，避免产生跟踪删除。
6. **数据源可达性（未完全验证）**：akshare 1.20.70 已安装；`company_list.json` 2026-12-25 10:25 显示 A 股成功，港股/美股均为 `error:cache` 且 0 条；A/H 百度历史 PB、财务指标、分红接口需先导验证，关注限流与字段口径。若港股源持续不可用，v1 可先交付 A 股 42 家 + 港股“数据待恢复/空态”，但页面须诚实标注，不可造假。
7. **LLM/CLI 登录（仅 P2 深度报告需要）**：最新研究任务 `8447433bcf4e` 失败原因 `Not logged in · Please run /login`（2026-12-25 11:21:30）；条 6 开工前必须修复并真实试跑；条 4/5 的监测与确定性计算不依赖 LLM。
8. **测试与构建基线**：`backend\.venv\Scripts\python.exe -m pytest -q` 基线 867 passed；前端 `npm.cmd run build`（PATH 加 `C:\Users\Administrator\tools\node-v24.23.0-win-x64`）。路径迁移涉及的测试清单见条目 1；执行后必须重跑全量与构建。
9. **产品口径确认**：A 股 42 家名单（含张家港行）与分类、港股核心池代码逐一核验、Ke/g/ROE/派息率默认口径（D9）、三锚并列而非自动加权；这些确认后才可把数值称为“基准”。

---

## 6. 推荐执行批次（按收益/成本排序）

| 批次 | 内容 | 对应条目 | 预估工作量 | 为什么先/后做 |
|---|---|---|---|---|
| **批次 1（P0，先做）** | 规范 `ValuationOS\vault\`、`.gitignore`、复制校验与停服切换、DB 路径/报告 id 级联迁移、引用与测试更新、旧目录冻结与回滚演练 | 条目 1 | L ≈ 2–3 天 | 解除 589MB、39k 文件与 DB 绝对路径的前置风险；不做它，银行 skill、洛格参考和银行模块都会建在将被移动的路径上，返工成本最高 |
| **批次 2（P1，紧随）** | 洛格文档精华吸收（S）+ 共享纯函数估值内核与 CLI/黄金测试（M） | 条目 2 + 3 | S+M ≈ 1.5–2 天 | 成本低、确定性高；内核是银行估值卡的必要依赖；可先离线验收，不等数据源 |
| **批次 3（P1，银行 MVP）** | 数据源先导验证（0.5 天门槛）→ 银行数据底座 + 手动刷新 + 42 A/H 核心池 → `/banks` 总览 + 个股估值卡 + 导航/系统地图 + 测试 | 条目 4 + 5 | M–L + L ≈ 4–6 天 | 核心用户价值所在；先验证数据再做 UI，避免在未验证字段上堆页面；v1 不接 LLM/Excel/提醒 |
| **批次 4（P2，验证后再做）** | 银行深度 Excel 入口（先修 CLI 登录并试跑）+ 16:15 调度/关注徽标/美股实验池（feature flag） | 条目 6 + 7 | L + M ≈ 4–6 天 | 依赖批次 3 的真实数据、真实使用反馈与登录可用性；按需分批，可只先做调度或只先做 Excel |

**整体估算**：批次 1–3（不含 P2）约 **8–11 人日**；全部四项约 **12–17 人日**（单人粗估，执行层可拆分后复核）。  
**执行顺序结论**：**先迁移（批次 1）→ 再文档+内核（批次 2）→ 再银行数据与页面（批次 3）→ 最后深度报告/增强（批次 4）**。若时间只允许做两件：优先批次 1 + 批次 3 的数据先导验证，因为它们决定后续全部资产与数据可信度；洛格文档（条 2）可与批次 1 的复制作业并行准备，但落盘应等新路径生效之后。