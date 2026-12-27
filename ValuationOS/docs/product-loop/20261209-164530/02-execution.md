# 执行记录 · 第 1+2 项（第 2 项 S 部分）

执行代理：general-purpose · 2026-12-09
范围：PM 评审第 1 项（研究输入结构化）+ 第 2 项 S 部分（韭菜每日闭环）。未做第 2 项 M 部分与第 3 项以后。

## 改动清单

### 研究输入结构化
- `backend/app/services/intake.py`
  - 新增 `MARKET_WHITELIST`、`extract_code`、`normalize_market`、`normalize_deliverables`、`clean_text`、`is_confirmation` 等规范化工具；覆盖 A 股/港股/美股/韩股代码格式与整句提取；裸 4–5 位数字按港股补 `.HK`。
  - `answers_to_params` 重写：code/market 从整句提取并归一；确认词按 grilling 协议落到推荐答案后清洗；deliverables 白名单且必含文字报告（支持“不含 PDF”）；focus/cutoff 限长并折叠换行。
- `backend/app/services/research_jobs.py`
  - `create_job` 对任何入口二次规范化；目录市场名限 16 字符、代码段限 24 字符。
  - 新增 `_claim_out_dir`：原子占用目录，同日同代码重复任务自动加 `-2`、`-3`…，不覆盖。
- `backend/app/services/reports_index.py`
  - `DIR_RE` 允许尾部 `-N` 后缀，索引仍能提取干净 code 与日期。
- `frontend/src/pages/ResearchNew.tsx`
  - 确认单 market 改枚举下拉；code 为合法代码输入（空=待核实）；deliverables 改白名单按钮组；focus/cutoff 留空采用推荐口径。
  - 新增 `extractCodeFromText` / `seedAnswers` / `cleanAnswers`，默认答案不再提交 recommend 整句。

### 韭菜每日闭环（S 部分）
- `backend/data/config.json`：`leek_catch_up=true`（cron 保持 `0 15 * * 1-5`）。
- `backend/app/routers/leek.py`
  - 新增 `GET /api/leek/status`：latest_date/latest_status、last_trading_day（15:00 前取上一交易日）、missing_count/missing_days、stale、checked_at、scheduler。
  - 缺失交易日按 trade_cal 计算；无记录时最多统计最近 60 个交易日。
- `backend/app/services/leek/scheduler.py`
  - `scheduler_status()` 扩展：next_run、last_run、last_status、last_created_at、catch_up、cron、enabled。
- 前端新增 `components/LeekCatchUpButton.tsx`：POST `/leek/run` live，运行中/成功/错误状态，成功后失效相关查询。
- `frontend/src/pages/Home.tsx`：显示缺失交易日数、过期警示与补跑按钮。
- `frontend/src/pages/Leek.tsx`：默认最近交易日 + live；页首过期警示与补跑按钮；保留回放/历史回补。
- `frontend/src/pages/Settings.tsx`：调度实况（next_run、last_run/status、catch_up 与配置一致性）。

### 新增测试
- `backend/tests/test_intake_normalize.py`（9 例）
- `backend/tests/test_job_dirs.py`（3 例）
- `backend/tests/test_leek_status.py`（8 例）

## 执行代理自报验证
- 后端：`pytest -q` → 69 passed（基线 49 + 新增 20）。
- 前端：`npm.cmd run build` 成功。
- 只读集成：`GET /api/leek/status`、`/api/system/leek-scheduler` 200；真实库 latest 2026-10-29、last_trading_day 2026-12-09、missing_count 29、stale=true。
- 未重启后端、未触发真实 live 采集、未生成研究任务、未提交/推送。

## 交付代理标注的风险/遗留
- 下次重启后端会触发 catch-up 的真实 live 采集（预期行为）。
- 当前 8770 进程仍为旧代码；前端对旧接口 404 做了优雅降级。
- DIR_RE 变宽松：形如 `<名称>-YYYY-MM-DD-<1-2位数字>` 的历史目录今后会被索引（现库中无此类目录）。
- 旧污染目录/DB 未迁移，老任务标题仍为旧整句。
- 15:00 前 `last_trading_day` 取上一交易日；未做 M 部分稳定性守卫。
- 未做 390px 截图复测；未验证重启后真实调度与补跑耗时。

## 待独立测试经理验收
- 后端/前端测试与构建
- 输入规范化与目录冲突
- 重启后的 catch-up、/api/leek/status、scheduler 扩展
- Home/Leek/Settings UI
- 回归：研报库 35 份、联想、既有测试
