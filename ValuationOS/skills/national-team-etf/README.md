# national-team-etf（国家队 ETF 持仓追踪）

本目录是「国家队 ETF 持仓推算」skill 的源规范与脚本（方法论文档见 `SKILL.md` 与 `references/`，本文件只记录迁移与部署信息，不改变方法论内容）。

## 迁移记录

- 来源：`C:\Users\Administrator\Desktop\国家队持仓查询\`（桌面独立包，含 SKILL.md、references、scripts、种子 data）
- 迁移日期：2026-12-09（复制 → 全量文件 sha256 校验一致 → 删除桌面原目录；桌面 `国家队持仓查询.zip` 作为用户备份保留、未改动）
- 迁移后桌面原路径不再被任何运行代码引用；`README.md` 中保留来源路径仅用于可回溯。

## 运行时数据

- 运行时数据目录：`ValuationOS\backend\data\national_team\`（由 `scripts\data\` 的种子 JSON 与 `template.html` 初始化）
- 后端运行 `refresh.py` 时通过环境变量 `NT_DATA_DIR` 指向该目录，`cwd` 也在该目录；刷新只写运行时目录，**不回写本 skill 目录**。
- 脚本中的相对路径（`etf_rows.json`、`sse_daily.json`、`payload.json`、`site/index.html` 等）在运行时均落在 `NT_DATA_DIR`。
- 运行日志：`backend\data\national_team\logs\{run_id}.log`。
- 归档：`<vault>\research\国家队持仓\{份额日}\`（`vault` 资产根 = `ValuationOS\vault`；HTML 文件名含日期与 run_id，避免缓存）。

## 调度

- 每个工作日 **21:30**（`30 21 * * 1-5`，Asia/Shanghai）由后端进程内 APScheduler 触发；原因：上交所日频份额通常 18:00~21:00 才披露。
- 若运行失败、或份额日落后于最近交易日（`share_stale`）、或价格日与份额日不一致（`price_stale`），当天 **22:30**（`30 22 * * 1-5`）自动重试一次；每个交易日最多一次。
- 后端启动补跑：已过 21:30 且当天没有成功 run 时补跑一次。
- 与韭菜指数 15:10 的任务共存、互不影响。

## 六条红线（摘要，全文见 SKILL.md「六条红线」）

1. **份额永不被实时行情字段覆盖**：东财 `f84` 滞后 T-1，只在官方份额缺失时兜底。
2. **当日净申赎基准取「上一交易日官方份额」**：用当日值减当日值恒为 0。
3. **跨报告期比较份额必须先复权**：未核验前不做同比展示（payload 中 `hist.verified=false`）。
4. **同一页面禁止出现两个未标口径的「净申购」**：沪市 11 只、16 只全口径、档位加权必须标口径并写桥接（11+5=16）。
5. **份额未披露时写「待披露」，绝不写 +0**；价格缺失同理，不静默用旧值。
6. **指标旁必须有一句人话结论**：只给数字外行读不懂。

## 单位口径

- 上交所 `TOT_VOL`：万份 → ÷1e4 → 亿份；深交所 `dqgm`：万份 → ÷1e4 → 亿份。
- 东财 `f84`：份 → ÷1e8 → 亿份；`f116`、成交额 `f57`：元 → ÷1e8 → 亿元。
