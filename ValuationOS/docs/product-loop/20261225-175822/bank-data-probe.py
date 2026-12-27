# -*- coding: utf-8 -*-
"""银行数据源先导验证探针（只读；每个调用在独立子进程内运行并设置硬超时）。

用法：
  python bank-data-probe.py --one <probe_name>   # 子进程：执行单个探针并打印 JSON
  python bank-data-probe.py                      # 父进程：顺序跑全部探针，输出汇总 JSON 到同目录
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "bank-data-probe-output.json"

# (name, timeout_sec, filter_codes | None)
PROBES = [
    ("a_spot", 90, ["600036", "002142", "601169"]),
    ("a_fin_em_600036", 60, None),
    ("a_fin_em_002142", 60, None),
    ("a_fin_sina_600036", 60, None),
    ("a_fin_abstract_600036", 60, None),
    ("a_fin_ths_600036", 60, None),
    ("hk_spot", 90, ["00005", "03968", "01398"]),
    ("hk_fin_em_00005", 60, None),
    ("hk_fin_em_03968", 60, None),
    ("a_pb_baidu_600036", 60, None),
    ("hk_pb_baidu_00005", 60, None),
    ("a_dividend_600036", 60, None),
    ("hk_dividend_03968", 60, None),
    ("us_spot", 90, ["JPM"]),
    ("us_fin_em_JPM", 60, None),
    ("us_pb_baidu_JPM", 60, None),
]


def _clip(v, n=160):
    s = str(v)
    return s if len(s) <= n else s[:n] + "…"


def _rows(df, limit=3, max_cols=80):
    out = []
    for _, row in df.head(limit).iterrows():
        item = {}
        for i, (k, v) in enumerate(row.items()):
            if i >= max_cols:
                break
            item[str(k)] = _clip(v)
        out.append(item)
    return out


def run_one(name: str):
    import akshare as ak

    t0 = time.time()
    res = {"name": name, "ok": False}
    try:
        if name == "a_spot":
            df = ak.stock_zh_a_spot_em()
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            codes = ["600036", "002142", "601169", "002839"]
            code_col = "代码" if "代码" in df.columns else df.columns[1]
            sub = df[df[code_col].astype(str).str.zfill(6).isin(codes)]
            res["matched"] = _rows(sub, limit=6)
            res["sample_columns"] = _rows(sub.head(1), limit=1)
        elif name.startswith("a_fin_em_"):
            sym = name.split("_")[-1]
            df = ak.stock_financial_analysis_indicator_em(symbol=f"{sym}.SH", indicator="按报告期")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=2)
        elif name == "a_fin_sina_600036":
            df = ak.stock_financial_analysis_indicator(symbol="600036", start_year="2024")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=2)
        elif name == "a_fin_abstract_600036":
            df = ak.stock_financial_abstract(symbol="600036")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns[:20]]
            res["head"] = _rows(df, limit=3, max_cols=14)
        elif name == "a_fin_ths_600036":
            df = ak.stock_financial_key_indicator_ths(symbol="600036", indicator="按报告期")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=2)
        elif name == "hk_spot":
            df = ak.stock_hk_spot_em()
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            code_col = "代码" if "代码" in df.columns else df.columns[1]
            codes = ["00005", "03968", "01398"]
            sub = df[df[code_col].astype(str).str.zfill(5).isin(codes)]
            res["matched"] = _rows(sub, limit=6)
        elif name.startswith("hk_fin_em_"):
            sym = name.split("_")[-1]
            df = ak.stock_financial_hk_analysis_indicator_em(symbol=sym, indicator="年度")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=2)
        elif name == "a_pb_baidu_600036":
            df = ak.stock_zh_valuation_baidu(symbol="600036", indicator="市净率", period="近五年")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=3)
            res["tail"] = _rows(df.tail(2), limit=3) if len(df) else []
        elif name == "hk_pb_baidu_00005":
            df = ak.stock_hk_valuation_baidu(symbol="00005", indicator="市净率", period="近五年")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=3)
            res["tail"] = _rows(df.tail(2), limit=3) if len(df) else []
        elif name == "a_dividend_600036":
            df = ak.stock_history_dividend_detail(symbol="600036", indicator="分红")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=3)
        elif name == "hk_dividend_03968":
            df = ak.stock_hk_dividend_payout_em(symbol="03968")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=3)
        elif name == "us_spot":
            df = ak.stock_us_spot_em()
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            code_col = "代码" if "代码" in df.columns else df.columns[1]
            sub = df[df[code_col].astype(str).str.contains("JPM", na=False)]
            res["matched"] = _rows(sub, limit=4)
        elif name == "us_fin_em_JPM":
            df = ak.stock_financial_us_analysis_indicator_em(symbol="JPM", indicator="年报")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=2)
        elif name == "us_pb_baidu_JPM":
            df = ak.stock_us_valuation_baidu(symbol="JPM", indicator="市净率", period="近五年")
            res["rows"] = int(len(df))
            res["columns"] = [str(c) for c in df.columns]
            res["head"] = _rows(df, limit=3)
        else:
            res["error"] = "unknown probe"
        res["ok"] = True
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {_clip(exc, 300)}"
    res["elapsed"] = round(time.time() - t0, 2)
    return res


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--one":
        res = run_one(sys.argv[2])
        sys.stdout.buffer.write(json.dumps(res, ensure_ascii=False, default=str).encode("utf-8"))
        return
    results = []
    for name, timeout, _ in PROBES:
        t0 = time.time()
        try:
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--one", name],
                capture_output=True, timeout=timeout,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                res = json.loads(proc.stdout.decode("utf-8", errors="replace"))
            else:
                res = {"name": name, "ok": False,
                       "error": f"child rc={proc.returncode} stderr={proc.stderr[-300:]!r}",
                       "elapsed": round(time.time() - t0, 2)}
        except subprocess.TimeoutExpired:
            res = {"name": name, "ok": False, "error": f"timeout>{timeout}s",
                   "elapsed": round(time.time() - t0, 2)}
        results.append(res)
        print(f"[{res.get('ok')}] {name} {res.get('elapsed')}s {res.get('error', '')}",
              flush=True)
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    main()
