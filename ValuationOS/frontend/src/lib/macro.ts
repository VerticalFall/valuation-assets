import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { fmtNum } from "./tone";

// ---- /api/macro/overview 契约（M1） ----

export type MacroRange = "1y" | "3y" | "5y";

export const MACRO_RANGES: { key: MacroRange; label: string }[] = [
  { key: "1y", label: "1 年" },
  { key: "3y", label: "3 年" },
  { key: "5y", label: "5 年" },
];

export type MacroYieldsLatest = {
  date: string | null;
  us_1y: number | null;
  us_5y: number | null;
  us_10y: number | null;
  us_30y: number | null;
};

export type MacroUsYields = {
  dates: string[];
  us_1y: (number | null)[];
  us_5y: (number | null)[];
  us_10y: (number | null)[];
  us_30y: (number | null)[];
  latest: MacroYieldsLatest | null;
  unit: string;
  stale?: boolean | null;
  stale_reason?: string | null;
  lag_days?: number | null;
  lag_note?: string | null;
};

export type FedEvent = {
  date: string;
  direction: "hike" | "cut" | string;
  change_bp: number | null;
  target_low: number | null;
  target_high: number | null;
  source?: string | null;
};

export type FedBandPoint = {
  date: string;
  low: number | null;
  high: number | null;
};

export type MacroFed = {
  current: { low: number | null; high: number | null; asof: string | null } | null;
  events: FedEvent[];
  band: FedBandPoint[];
  source?: string | null;
  verified_at?: string | null;
};

export type MacroEquities = {
  dates: string[];
  sp500: (number | null)[];
  nasdaq: (number | null)[];
  latest: { date: string | null; sp500: number | null; nasdaq: number | null } | null;
  base_note?: string | null;
  base_dates?: { sp500?: string | null; nasdaq?: string | null } | null;
  stale?: boolean | null;
  stale_reason?: string | null;
  lag_days?: number | null;
  lag_note?: string | null;
};

export type CommoditySeries = {
  label: string;
  unit: string;
  dates: string[];
  values: (number | null)[];
  latest: number | null;
  as_of: string | null;
  available_from?: string | null;
  source?: string | null;
  stale?: boolean | null;
  stale_reason?: string | null;
  lag_days?: number | null;
  lag_note?: string | null;
};

export type MacroCommodities = {
  xau: CommoditySeries;
  brent: CommoditySeries;
  copper: CommoditySeries;
  dxy: CommoditySeries;
  vix: CommoditySeries;
};

export type MacroRatio = {
  value: number | null;
  dates: string[];
  values: (number | null)[];
  formula?: string | null;
  as_of?: string | null;
  available_from?: string | null;
  stale?: boolean | null;
  stale_reason?: string | null;
  lag_days?: number | null;
  lag_note?: string | null;
};

export type MacroOverview = {
  available: boolean;
  range: string;
  updated_at: string | null;
  stale: boolean;
  stale_reason: string | null;
  as_of: { us: string | null; events_verified: string | null } | null;
  sources: {
    us_yields?: string | null;
    fed?: string | null;
    equities?: string | null;
    commodities?: {
      realtime_hist?: string | null;
      dxy?: string | null;
      vix?: string | null;
    } | null;
  } | null;
  us_yields: MacroUsYields;
  fed: MacroFed;
  equities: MacroEquities;
  commodities: MacroCommodities;
  ratios: { gold_oil?: MacroRatio | null } | null;
  refresh?: {
    morning_missing?: boolean | null;
    last_success?: MacroRefreshRun | null;
    last_run?: MacroRefreshRun | null;
  } | null;
  notes?: string[] | null;
  disclaimer?: string | null;
};

export type MacroRefreshRun = {
  id: string;
  trigger?: string;
  status?: string;
  stage?: string;
  started_at?: string;
  finished_at?: string | null;
  duration_s?: number | null;
  error?: string | null;
  summary?: unknown;
};

export type MacroRefreshStatus = {
  running: boolean;
  active_run: MacroRefreshRun | null;
  last_run: MacroRefreshRun | null;
  last_success?: MacroRefreshRun | null;
  runs?: MacroRefreshRun[];
  next?: string | null;
  next_retry?: string | null;
  next_runs?: string[];
  retry_next_runs?: string[];
  scheduler?: {
    running?: boolean;
    morning_cron?: string;
    retry_cron?: string;
    next?: string | null;
    next_retry?: string | null;
  } | null;
  last_dates?: Record<string, string | null>;
  errors?: unknown[];
  note?: string | null;
};

export type MacroRefreshStart = { run_id: string; status: string };

export function useMacroOverview(range: MacroRange) {
  return useQuery({
    queryKey: ["macro-overview", range],
    queryFn: () => api<MacroOverview>(`/macro/overview?range=${range}`),
    retry: 0,
    staleTime: 60000,
    // 页面可见时每 5 分钟重取（后台标签页不轮询）；手动刷新完成后立即 invalidate。
    refetchInterval: 300000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
}

/** 页面可见时每 5 分钟轮询刷新状态；手动刷新进行中加速到 1.5s。 */
export function useMacroRefreshStatus(refreshing: boolean) {
  return useQuery({
    queryKey: ["macro-refresh-status"],
    queryFn: () => api<MacroRefreshStatus>("/macro/refresh/status"),
    retry: 0,
    staleTime: 0,
    refetchInterval: refreshing ? 1500 : 300000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
}

export function startMacroRefresh() {
  return api<MacroRefreshStart>("/macro/refresh", { method: "POST" });
}

// ---- 展示辅助 ----

/** 固定免责声明（PM 3.5 定稿口径；只做观察参考）。 */
export const MACRO_DISCLAIMER =
  "仅作宏观与外围市场观察，不构成投资建议；不预测利率、指数或商品走势，不展示胜率/概率。";

/** 商品派生比值口径说明（铜金比本轮不做）。 */
export const COMMODITY_RATIO_NOTE =
  "现货与期货口径不同；金油比为派生比值，仅作相对变化参考。";

/** Fed 目标区间 → “4.00–4.25%”。 */
export function fmtFedRange(
  low: number | null | undefined,
  high: number | null | undefined,
  suffix = "%",
): string {
  if (low == null || high == null || !Number.isFinite(low) || !Number.isFinite(high)) return "—";
  return `${fmtNum(low, 2)}–${fmtNum(high, 2)}${suffix}`;
}

/** 事件幅度 → “+25bp / −25bp”（方向决定符号，中性色展示）。 */
export function fmtFedBp(e: Pick<FedEvent, "direction" | "change_bp">): string {
  if (e.change_bp == null || !Number.isFinite(e.change_bp)) return "—";
  const abs = Math.abs(e.change_bp);
  if (e.direction === "hike") return `+${abs}bp`;
  if (e.direction === "cut") return `−${abs}bp`;
  return e.change_bp > 0 ? `+${abs}bp` : `−${abs}bp`;
}

export function fedDirectionLabel(direction: string | null | undefined): string {
  if (direction === "hike") return "加息";
  if (direction === "cut") return "降息";
  return "调整";
}

/** 目标区间带在某日期的取值（窗口起点前最近事件已在 API band 中）。 */
export function fedBandAt(
  band: FedBandPoint[] | null | undefined,
  date: string,
): { low: number; high: number } | null {
  if (!band || band.length === 0 || !date) return null;
  let found: FedBandPoint | null = null;
  for (const b of band) {
    if (b.date <= date) found = b;
    else break;
  }
  if (!found || found.low == null || found.high == null) return null;
  if (!Number.isFinite(found.low) || !Number.isFinite(found.high)) return null;
  return { low: found.low, high: found.high };
}

/** 商品来源短名：卡片只放短标签，完整来源放 title。 */
export function commodityShortSource(key: string, source: string | null | undefined): string {
  if (key === "dxy") return "新浪外汇 DINIW";
  if (key === "vix") return "CBOE 官方";
  if (key === "xau" || key === "brent" || key === "copper") return "新浪外盘";
  return source ? source.split("（")[0].slice(0, 16) : "—";
}

/** 最近有效收盘基准（归一化用）：首个非空值为 100。 */
export function normalizeToBase(values: (number | null)[]): (number | null)[] {
  const base = values.find((v): v is number => v != null && Number.isFinite(v));
  if (base == null || base === 0) return values.map(() => null);
  return values.map((v) => (v != null && Number.isFinite(v) ? (v / base) * 100 : null));
}
