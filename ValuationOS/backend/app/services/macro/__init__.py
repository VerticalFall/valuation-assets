# -*- coding: utf-8 -*-
"""海外与商品（M1）：美债 / 美联储事件 / 美股 / 商品 / 金油比。

- fetch.py：官方 CSV / 美联储 HTML / 新浪 / CBOE 抓取与解析（失败隔离）；
- store.py：macro_asset_daily / macro_rate_events / 运行台账与只读读取；
- stats.py：GET /api/macro/overview 载荷（range 降采样 ≤520 点、事件保留）；
- refresh.py：手动刷新 + 韭菜/红利 post-run hooks + 启动补跑（无独立调度器）。
"""
