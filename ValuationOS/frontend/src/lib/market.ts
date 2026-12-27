import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

// ---- /api/market/temperature 契约（F1） ----

export type MarketZone = {
  key: string;
  label: string;
  range: string;
  state: string;
  state_token?: string;
  advice?: string;
};

export function zoneLabel(zone?: MarketZone | null) {
  const names: Record<string, string> = {
    diamond_bottom: "低位", infant_bottom: "偏低", neutral: "中性", warm: "偏高", earth_top: "高位",
  };
  return zone ? names[zone.key] ?? zone.label : "—";
}

export type MarketFactorKey = "pos" | "ma" | "mom" | "val" | "heat";

export type MarketMarker = {
  date: string;
  close: number | null;
  temp: number | null;
  kind: "top" | "bottom" | "view" | string;
  label: string;
};

export type MarketVane = {
  key: string;
  label: string;
  status: string;
  value: number | null;
  unit: string | null;
  direction: string | null;
  text: string;
  asof: string | null;
  source: string | null;
  note?: string | null;
  state?: string | null;
  percentile?: number | null;
  percentile_zone?: MarketZone | null;
};

export type MarketTemperature = {
  available: boolean;
  as_of?: string | null;
  updated_at?: string | null;
  /** 点位快照日（可能早于收盘，腾讯/新浪日线） */
  close_as_of?: string | null;
  close_source?: string | null;
  /** 估值（PE/温度）数据日；官方估值未出时落后点位 */
  valuation_as_of?: string | null;
  bond_yield_as_of?: string | null;
  pending_today?: boolean | null;
  pending_reason?: string | null;
  expected_valuation_as_of?: string | null;
  benchmark?: { code: string; name: string; publisher?: string } | null;
  close?: number | null;
  pe_ttm?: number | null;
  temp?: number | null;
  zone?: MarketZone | null;
  prev_temp?: number | null;
  temp_20d_ago?: number | null;
  factors?: Record<string, number | null> | null;
  weights?: Record<string, number> | null;
  contributions?: Record<string, number> | null;
  series?: { date: string; temp: number }[];
  full_series?: {
    dates: string[];
    close: (number | null)[];
    pe_ttm: (number | null)[];
    temp: (number | null)[];
    window_days: number;
  } | null;
  bond_yield?: number | null;
  bond?: { value: number | null; date: string | null; stale?: boolean | null; source?: string | null } | null;
  equity_bond_spread?: number | null;
  earnings_yield?: number | null;
  dividend_spreads?: Record<string, number> | null;
  history_markers?: MarketMarker[] | null;
  marker_stats?: { top_avg?: number; bottom_avg?: number; tops?: number; bottoms?: number } | null;
  marker_source?: string | null;
  marker_note?: string | null;
  reference?: { site_temp: number; site_date: string; url?: string; note?: string } | null;
  vanes?: MarketVane[] | null;
  notes?: string[] | null;
  source?: string | null;
  stale?: boolean | null;
  stale_reason?: string | null;
  disclaimer?: string | null;
};

export function useMarketTemperature(full = false) {
  return useQuery({
    queryKey: ["market-temperature", full ? "full" : "base"],
    queryFn: () =>
      api<MarketTemperature>(`/market/temperature${full ? "?full=1" : ""}`),
    retry: 0,
    staleTime: 60000,
  });
}

// ---- /api/national-team/latest/payload（只读 daily 序列） ----

export type NationalPayload = {
  daily?: {
    dates?: string[];
    net?: (number | null)[];
    cum?: (number | null)[];
    codes?: string[];
  } | null;
  asof?: string | null;
  asof_share?: string | null;
  bridge?: { total?: number; sse?: number; szse?: number } | null;
};

// ---- /api/dividend/index/{code}/series 契约（F1） ----

export type DividendSeries = {
  code: string;
  available: boolean;
  asof?: string | null;
  dates: string[];
  close: (number | null)[];
  pe_ttm: (number | null)[];
  total_return: (number | null)[];
  band?: {
    baseline: number | null;
    low: number | null;
    high: number | null;
    z?: number | null;
    source?: string | null;
  } | null;
  source?: string | null;
  notes?: string[] | null;
};
