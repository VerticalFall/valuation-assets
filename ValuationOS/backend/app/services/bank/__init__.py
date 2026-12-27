# -*- coding: utf-8 -*-
"""银行估值模块（批次 3 · 条目 4 数据底座 + 条目 5 后端计算 API）。

子模块：
- ``universe``  标的全集（A 股 42 家 + 港股核心池 19 家；美股关闭）
- ``fetch``     akshare 薄包装（可注入/可 monkeypatch；超时+有限重试+退避）
- ``store``     只读 SQLite 组装 / 写入 / 缓存（backend/data/banks/cache）
- ``refresh``   手动刷新编排（quotes → fundamentals → history；后台线程 + 运行锁）
- ``valuation`` 纯计算三锚估值（PB–ROE / RI / DDM + 反求/敏感网格/观察价）
- ``scheduler`` 工作日 16:15 自动刷新决策/调度（P2）
- ``deep_report`` 银行 skill 11 表 Excel 深度报告任务（P2 · 条目 6；需 confirm；复用 research_jobs）

GET 接口只读 SQLite，绝不触网；银行深度任务是唯一会调用 LLM 的入口（显式 confirm 才创建）。
"""
