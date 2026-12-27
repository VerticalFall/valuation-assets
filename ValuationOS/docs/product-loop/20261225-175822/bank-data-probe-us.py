# -*- coding: utf-8 -*-
"""美股银行数据源复测探针（2026-12-25 晚，只读、限时）。

用法：python bank-data-probe-us.py <case>
每个 case 在独立子进程中运行（见 run_probes.py 或手工循环），
单项硬超时 15s；只读抓取，不写业务数据。
"""
from __future__ import annotations

import json
import sys
import time


def _df_info(df):
    if df is None:
        return {"rows": 0, "columns": [], "head": []}
    try:
        rows = int(len(df))
    except Exception:
        rows = None
    cols = [str(c) for c in getattr(df, "columns", [])]
    head = []
    try:
        head = json.loads(df.head(2).to_json(orient="records", force_ascii=False, date_format="iso"))
    except Exception:
        pass
    return {"rows": rows, "columns": cols, "head": head}


def main():
    case = sys.argv[1] if len(sys.argv) > 1 else ""
    t0 = time.time()
    out = {"case": case, "ok": False, "elapsed": None, "error": None, "data": None}
    try:
        import akshare as ak
        if case == "us_spot_em":
            out["data"] = _df_info(ak.stock_us_spot_em())
        elif case == "us_spot_sina":
            df = ak.stock_us_spot_sina()
            info = _df_info(df)
            try:
                mask = df["代码"].astype(str).str.upper().isin(["JPM", "BAC", "WFC", "C", "GS", "MS", "USB"])
                info["hits"] = json.loads(df[mask].head(10).to_json(orient="records", force_ascii=False))
            except Exception as exc:
                info["hits_error"] = str(exc)
            out["data"] = info
        elif case == "us_name_sina":
            df = ak.stock_us_name_sina()
            info = _df_info(df)
            try:
                mask = df.astype(str).apply(lambda col: col.str.upper().str.contains("JPM|BAC|WFC|GS|MS|USB", regex=True)).any(axis=1)
                info["hits"] = json.loads(df[mask].head(20).to_json(orient="records", force_ascii=False))
            except Exception as exc:
                info["hits_error"] = str(exc)
            out["data"] = info
        elif case.startswith("us_baidu_"):
            parts = case.split("_")  # us_baidu_<SYM>_<indicator>_<period>
            sym = parts[2]
            indicator = {"pb": "市净率", "pe": "市盈率(TTM)", "mc": "总市值"}[parts[3]]
            period = {"5y": "近五年", "1y": "近一年", "all": "全部"}[parts[4]]
            df = ak.stock_us_valuation_baidu(symbol=sym, indicator=indicator, period=period)
            info = _df_info(df)
            try:
                info["head"] = json.loads(df.head(2).to_json(orient="records", force_ascii=False, date_format="iso"))
                info["tail"] = json.loads(df.tail(2).to_json(orient="records", force_ascii=False, date_format="iso"))
            except Exception:
                pass
            out["data"] = info
        elif case == "us_fin_em_annual":
            out["data"] = _df_info(ak.stock_financial_us_analysis_indicator_em(symbol="JPM", indicator="年报"))
        elif case == "us_fin_em_quarter_sum":
            out["data"] = _df_info(ak.stock_financial_us_analysis_indicator_em(symbol="JPM", indicator="累计季报"))
        elif case == "us_fin_em_annual_bac":
            out["data"] = _df_info(ak.stock_financial_us_analysis_indicator_em(symbol="BAC", indicator="年报"))
        elif case == "us_report_em_income":
            out["data"] = _df_info(ak.stock_financial_us_report_em(symbol="JPM", indicator="利润表", period="年报"))
        elif case.startswith("us_hist_sina_"):
            sym = case.split("_")[-1].upper()
            df = ak.stock_us_hist_sina(symbol=sym)
            info = _df_info(df)
            try:
                info["tail"] = json.loads(df.tail(2).to_json(orient="records", force_ascii=False, date_format="iso"))
            except Exception:
                pass
            out["data"] = info
        elif case == "us_income_raw":
            import requests
            r = requests.get(
                "https://datacenter.eastmoney.com/securities/api/data/v1/get",
                params={
                    "reportName": "RPT_USF10_FN_INCOME",
                    "columns": "ALL",
                    "filter": '(SECUCODE="JPM.N")(DATE_TYPE_CODE="001")',
                    "pageNumber": "1", "pageSize": "2",
                    "sortTypes": "-1", "sortColumns": "REPORT_DATE",
                    "source": "SECURITIES", "client": "PC",
                }, timeout=12)
            out["data"] = {"status": r.status_code, "body": r.text[:1200]}
        elif case == "us_gmain_raw":
            import requests
            r = requests.get(
                "https://datacenter.eastmoney.com/securities/api/data/v1/get",
                params={
                    "reportName": "RPT_USF10_FN_GMAININDICATOR",
                    "columns": "ALL",
                    "filter": '(SECUCODE="JPM.N")(DATE_TYPE_CODE="001")',
                    "pageNumber": "1", "pageSize": "2",
                    "sortTypes": "-1", "sortColumns": "REPORT_DATE",
                    "source": "SECURITIES", "client": "PC",
                }, timeout=12)
            out["data"] = {"status": r.status_code, "body": r.text[:1500]}
        elif case == "us_report_em_balance":
            out["data"] = _df_info(ak.stock_financial_us_report_em(
                symbol="JPM", indicator="资产负债表", period="年报"))
        elif case == "us_report_em_income2":
            out["data"] = _df_info(ak.stock_financial_us_report_em(
                symbol="JPM", indicator="综合损益表", period="年报"))
        elif case == "us_orgprofile_jpm":
            import requests
            r = requests.get(
                "https://datacenter.eastmoney.com/securities/api/data/v1/get",
                params={
                    "reportName": "RPT_USF10_INFO_ORGPROFILE",
                    "columns": "SECUCODE,SECURITY_CODE,ORG_NAME",
                    "filter": '(SECURITY_CODE="JPM")',
                    "pageNumber": "1", "pageSize": "5",
                    "source": "SECURITIES", "client": "PC",
                }, timeout=12)
            out["data"] = {"status": r.status_code, "body": r.text[:600]}
        elif case == "us_basic_xq_jpm":
            out["data"] = _df_info(ak.stock_individual_basic_info_us_xq(symbol="JPM"))
        else:
            out["error"] = f"unknown case: {case}"
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    out["elapsed"] = round(time.time() - t0, 2)
    out["ok"] = True if out["error"] is None else False
    print(json.dumps(out, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
