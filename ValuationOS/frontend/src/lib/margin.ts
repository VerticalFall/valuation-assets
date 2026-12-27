import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { VolumeRange } from "./volume";

// ---- /api/margin/overview 契约（M1） ----
// 所有数值可能为 null（available=false/缺日），绝不补 0；单位：亿元。

export type MarginLatest = {
  total_yi: number | null;
  sse_yi: number | null;
  szse_yi: number | null;
  chg_1y_pct: number | null;
  chg_5y_pct: number | null;
  chg_1y_yi: number | null;
  chg_5y_yi: number | null;
  pct_1y: number | null;
  pct_3y: number | null;
  pct_5y: number | null;
};

export type MarginSeries = {
  dates: string[];
  total_yi: (number | null)[];
  sse_yi: (number | null)[];
  szse_yi: (number | null)[];
};

export type MarginQuality = {
  last_date: string | null;
  sse_last_date: string | null;
  szse_last_date: string | null;
  missing_recent: string[] | null;
  backfill_remaining: number | null;
  source_sse: string | null;
  source_szse: string | null;
  validation_note: string | null;
  paired_days: number | null;
};

export type MarginOverview = {
  available: boolean;
  range: string;
  as_of: string | null;
  updated_at: string | null;
  stale: boolean;
  stale_reason: string | null;
  source: string | null;
  lag_note: string | null;
  latest: MarginLatest | null;
  series: MarginSeries;
  quality: MarginQuality | null;
  disclaimer: string | null;
};

export function useMarginOverview(range: VolumeRange) {
  return useQuery({
    queryKey: ["margin-overview", range],
    queryFn: () => api<MarginOverview>(`/margin/overview?range=${range}`),
    retry: 0,
    staleTime: 60000,
  });
}

/** 页面固定说明：存量 vs 流量分开展示，避免与成交额混读。 */
export const MARGIN_DISCLAIMER =
  "融资余额是交易所披露的杠杆资金存量（T+1），与成交额（流量）分开展示；不构成买卖信号。";

/** 融资数据为交易所 T+1 口径（页面固定提示）。 */
export const MARGIN_LAG_NOTE = "交易所 T+1 披露（当日收盘后/次一交易日更新）";
