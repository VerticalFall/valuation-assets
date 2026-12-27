import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { fmtNum, toneFromPercentile, type Tone } from "./tone";

// ---- /api/volume/overview 契约（V1） ----

export type VolumeRange = "1y" | "3y" | "5y";

export const VOLUME_RANGES: { key: VolumeRange; label: string }[] = [
  { key: "1y", label: "1 年" },
  { key: "3y", label: "3 年" },
  { key: "5y", label: "5 年" },
];

export type VolumeLatest = {
  total_yi: number | null;
  sh_yi: number | null;
  sz_yi: number | null;
  sh_close: number | null;
  pct_1y: number | null;
  pct_3y: number | null;
  pct_5y: number | null;
  z_250: number | null;
  ma20_yi: number | null;
  ma60_yi: number | null;
  ma250_yi: number | null;
  ratio20_pct: number | null;
  yoy_pct: number | null;
};

export type VolumeStatWindow = {
  mean_yi: number | null;
  median_yi: number | null;
  std_yi: number | null;
  p5_yi: number | null;
  p95_yi: number | null;
};

export type VolumeSeries = {
  dates: string[];
  total_yi: (number | null)[];
  ma20_yi: (number | null)[];
  ma60_yi: (number | null)[];
  ma250_yi: (number | null)[];
  sh_close: (number | null)[];
};

export type VolumeExtreme = {
  start: string;
  end: string;
  peak_date: string;
  peak_yi: number;
  /** high=放量 / low=缩量 */
  kind: "high" | "low" | string;
  label: string;
  position_pct: number | null;
  days: number;
  sh_close: number | null;
};

export type VolumeQuality = {
  last_date: string | null;
  row_count: number | null;
  missing_recent: string[] | null;
  source: string | null;
  validation_note: string | null;
};

export type VolumeOverview = {
  available: boolean;
  range: string;
  as_of: string | null;
  updated_at: string | null;
  stale: boolean;
  stale_reason: string | null;
  caliber: string | null;
  source: string | null;
  disclaimer: string | null;
  latest: VolumeLatest;
  stats: Record<string, VolumeStatWindow>;
  series: VolumeSeries;
  extremes: VolumeExtreme[];
  quality: VolumeQuality | null;
  related?: Record<string, unknown> | null;
  expected_date?: string | null;
};

export type VolumeRefreshRun = {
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

export type VolumeRefreshStatus = {
  running: boolean;
  active_run: VolumeRefreshRun | null;
  last_run: VolumeRefreshRun | null;
  runs?: VolumeRefreshRun[];
  next?: unknown;
};

export type VolumeRefreshStart = { run_id: string; status: string };

export function useVolumeOverview(range: VolumeRange) {
  return useQuery({
    queryKey: ["volume-overview", range],
    queryFn: () => api<VolumeOverview>(`/volume/overview?range=${range}`),
    retry: 0,
    staleTime: 60000,
  });
}

/** 只在手动刷新进行中启用轮询（1.5s），其余时间不发请求。 */
export function useVolumeRefreshStatus(enabled: boolean) {
  return useQuery({
    queryKey: ["volume-refresh-status"],
    queryFn: () => api<VolumeRefreshStatus>("/volume/refresh/status"),
    enabled,
    retry: 0,
    staleTime: 0,
    refetchInterval: enabled ? 1500 : false,
  });
}

export function startVolumeRefresh() {
  return api<VolumeRefreshStart>("/volume/refresh", { method: "POST" });
}

// ---- 展示辅助 ----

export type VolumeStatusTag = { label: "放量" | "缩量" | "中性"; tone: Tone };

/** 读数条状态标签：按 1 年（250 日）分位；≥80% 放量、≤20% 缩量，其余中性。 */
export function volumeStatusTag(pct1y: number | null | undefined): VolumeStatusTag {
  if (pct1y == null || !Number.isFinite(pct1y)) return { label: "中性", tone: "mid" };
  if (pct1y >= 80) return { label: "放量", tone: "hot" };
  if (pct1y <= 20) return { label: "缩量", tone: "cold" };
  return { label: "中性", tone: "mid" };
}

/** 分位 → 状态色（≥80 热、60–80 偏热、40–60 中性、20–40 偏冷、<20 冷）。 */
export function pctTone(pct: number | null | undefined): Tone {
  return toneFromPercentile(pct);
}

/** 事件温度色：高位放量=hot、放量=warm、低位缩量=cold、缩量=cool。 */
export function extremeTone(e: Pick<VolumeExtreme, "kind" | "label">): Tone {
  if (e.kind === "high") return e.label.includes("高位") ? "hot" : "warm";
  return e.label.includes("低位") ? "cold" : "cool";
}

/** 事件类型短名：去掉“（非高位）/（非低位）”尾巴，保留顶/底参考说明。 */
export function extremeType(e: Pick<VolumeExtreme, "kind" | "label">): string {
  if (e.label.includes("高位放量")) return "高位放量（顶部参考）";
  if (e.label.includes("低位缩量")) return "低位缩量（底部参考）";
  return e.kind === "high" ? "放量" : "缩量";
}

/** 峰值成交额：≥1 万亿显示两位万亿，否则整数亿元。 */
export function fmtPeakAmount(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (Math.abs(v) >= 10000) return `${fmtNum(v / 10000, 2)} 万亿`;
  return `${fmtNum(v, 0)} 亿`;
}

/** ISO 时间 → “YYYY-MM-DD HH:mm”。 */
export function fmtUpdatedAt(iso: string | null | undefined): string {
  if (!iso) return "—";
  return iso.replace("T", " ").slice(0, 16);
}

/** 页面统一免责声明（固定文案，不引用含“胜率/概率”字样的接口长文案）。 */
export const VOLUME_DISCLAIMER =
  "仅个人研究，不构成投资建议；顶部/底部是参考区域，不是精确点位/买卖信号；历史规律可能失效。";
