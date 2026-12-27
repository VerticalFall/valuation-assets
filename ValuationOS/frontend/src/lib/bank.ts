/**
 * 银行估值（/api/banks/*）类型、请求封装与展示格式化。
 *
 * 口径（与 backend/app/services/bank 一致）：
 * - 比率为小数：0.12 = 12%（roe / roe_latest / payout_ratio / dividend_yield / pb_pct_5y / margin）；
 * - 质量指标为百分数数值：npl_ratio 0.94 = 0.94%、provision_coverage 389.39 = 389.39%、
 *   cet1 / nim / capital_adequacy / tier1 同理；
 * - price/bps/eps/dps 为每股、报价币种（A 股 CNY；港股 HKD）；market_cap 为元（CN，CNY）或
 *   港元（HK，另给 market_cap_cny 折算人民币）；
 * - 缺失一律 null（不写 0）→ 页面显示「—」/「未获取」。
 */
import { api } from "./api";

export type BankMarket = "CN" | "HK";

export const BANK_MARKETS: readonly BankMarket[] = ["CN", "HK"];
export const BANK_MARKET_LABELS: Record<BankMarket, string> = { CN: "A股", HK: "港股" };

/**
 * 研究提示（后端 derive_alerts 派生，仅作研究提示，不构成买卖建议）：
 * - pb_low_percentile：近 5 年 PB 分位 ≤ 阈值（value=分位小数，threshold=阈值小数，note=提示语）；
 * - stale：有快照但数据过期（reason=原因）；
 * - missing_data：尚无快照 / PB、ROE 缺失（label/fields）。
 */
export type BankAlert = {
  code: string;
  label?: string | null;
  value?: number | null;
  threshold?: number | null;
  reason?: string | null;
  fields?: string[] | null;
  note?: string | null;
};

export type BankRow = {
  market: BankMarket;
  code: string;
  name: string;
  category: string;
  currency: string;
  dual_listed: boolean;
  a_code: string | null;
  price: number | null;
  price_date: string | null;
  market_cap: number | null;
  market_cap_cny: number | null;
  pb: number | null;
  pb_kind: string | null;
  pe: number | null;
  pe_kind: string | null;
  roe: number | null;
  roe_basis: string | null;
  roe_latest: number | null;
  roe_latest_basis: string | null;
  bps: number | null;
  eps: number | null;
  eps_ttm: number | null;
  eps_annual: number | null;
  dps: number | null;
  payout_ratio: number | null;
  dividend_yield: number | null;
  report_period: string | null;
  disclosure_date: string | null;
  annual_report_period: string | null;
  annual_disclosure_date: string | null;
  npl_ratio: number | null;
  provision_coverage: number | null;
  cet1: number | null;
  nim: number | null;
  capital_adequacy: number | null;
  tier1: number | null;
  fin_currency: string | null;
  fx_quote_to_fin: number | null;
  pb_hist_median: number | null;
  pb_pct_5y: number | null;
  fetched_at: string | null;
  has_data: boolean;
  stale: boolean;
  stale_reason: string | null;
  /** 关注/自选（GET overview / detail 均下发） */
  watched?: boolean;
  /** 研究提示（PB 低位 / 数据过期 / 数据缺失） */
  alerts?: BankAlert[] | null;
  /** 提示附注（小字原样展示，如「近5年PB样本不足」） */
  alert_notes?: string[] | null;
};

export type BankRunSummary = {
  markets?: string[];
  warnings?: string[];
  failed?: unknown[];
  quote_sources?: Record<string, string>;
  history?: {
    enabled?: boolean;
    ok?: number;
    failed?: number;
    total?: number;
    failed_items?: unknown[];
  };
  counts?: {
    total?: number;
    ok?: number;
    stale?: number;
    missing?: number;
    cache_stale?: number;
    CN?: { total?: number; ok?: number; stale?: number; missing?: number };
    HK?: { total?: number; ok?: number; stale?: number; missing?: number };
    [k: string]: unknown;
  };
  fx?: Record<string, number>;
  status?: string;
  [k: string]: unknown;
};

export type BankRun = {
  id: string;
  trigger: string | null;
  /** running | succeeded | degraded | failed */
  status: string | null;
  stage: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  summary: BankRunSummary | null;
};

export type BankOverview = {
  market: string;
  as_of: string | null;
  generated_at: string | null;
  rows: BankRow[];
  counts: { rows: number; with_data: number; stale: number; missing: number };
  market_counts: Record<string, number>;
  category_counts: Record<string, number>;
  summary: {
    pb_median: number | null;
    dividend_yield_median: number | null;
    roe_median: number | null;
  };
  last_run: BankRun | null;
  bank_us_enabled: boolean;
  data_sources: string[];
  quality_note: string | null;
  /** 关注总数（全局 watchlist 表计数） */
  watched_count?: number;
  /** 当前筛选结果中带 alerts 的行数 */
  alerts_count?: number;
  /** PB 低分位提示阈值（小数，0.2 = 20%） */
  alert_pb_pct?: number | null;
};

/** 16:15 自动刷新调度状态（GET /api/banks/schedule 与 refresh/status.schedule 同对象）。 */
export type BankScheduleTodaySucceeded = {
  id: string | null;
  trigger: string | null;
  status: string | null;
  finished_at: string | null;
};

export type BankSchedule = {
  enabled: boolean;
  time: string;
  cron: string | null;
  scheduler_running: boolean;
  next_run: string | null;
  next_runs: string[];
  today_done: boolean;
  today_succeeded: BankScheduleTodaySucceeded | null;
  last_run: BankRun | null;
  note: string | null;
};

export type BankRefreshStatus = {
  running: boolean;
  active_run: BankRun | null;
  last_run: BankRun | null;
  stale_count: number;
  stale: { market: string; code: string; name: string | null; stale_reason: string | null }[];
  metrics_rows: number;
  /** 16:15 调度状态（旧后端可能缺省） */
  schedule?: BankSchedule | null;
};

export type BankRefreshStart = { run_id: string; status: string };

/** 关注/取消关注响应（PUT/DELETE /api/banks/watchlist/{market}/{code}，幂等）。 */
export type BankWatchResp = {
  watched: boolean;
  market: string;
  code: string;
  watched_count: number;
  removed?: boolean;
};

// ---- 银行 11 表 Excel 深度报告（POST/GET /api/banks/{market}/{code}/deep-report*） ----

export type BankDeepReportCreateResp = {
  job_id: string;
  status: string;
  title?: string | null;
  out_dir?: string | null;
  workdir?: string | null;
  market?: string | null;
  code?: string | null;
  company?: string | null;
  category?: string | null;
  report_date?: string | null;
  ai_provider?: string | null;
  ai_model?: string | null;
};

export type BankDeepReportItem = {
  job_id: string;
  status: string;
  title: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  out_dir: string | null;
  error: string | null;
};

export type BankDeepReportList = { items: BankDeepReportItem[] };

export type ResearchJobArtifact = { name: string; kind: string; size: number };

/** 银行深度任务的 _result.json（GET /api/research/jobs/{id}.bank_result）。 */
export type BankReportChecker = {
  rc?: number | null;
  ok?: boolean | null;
  status?: string | null;
  mode?: string | null;
  problems?: string[] | null;
  formula_count?: number | null;
  chart_count?: number | null;
  cached_formula_errors?: unknown[] | null;
  reason?: string | null;
  stdout?: string | null;
  stderr?: string | null;
  [k: string]: unknown;
};

export type BankReportResult = {
  job_id?: string;
  status?: string;
  company?: string | null;
  code?: string | null;
  market?: string | null;
  category?: string | null;
  report_date?: string | null;
  xlsx?: string | null;
  xlsx_path?: string | null;
  sheets?: string[] | null;
  checker?: BankReportChecker | null;
  error?: string | null;
  model_error?: string | null;
  ai_provider?: string | null;
  ai_model?: string | null;
  duration_s?: number | null;
  finished_at?: string | null;
  [k: string]: unknown;
};

/** 任务详情（GET /api/research/jobs/{job_id}；银行任务 type=bank_research、delivery=null）。 */
export type ResearchJob = {
  id: string;
  type?: string;
  status: string;
  title: string | null;
  error: string | null;
  output_dir?: string | null;
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  usage?: string | null;
  params?: Record<string, unknown> | null;
  artifacts?: ResearchJobArtifact[];
  delivery?: unknown | null;
  bank_result?: BankReportResult | null;
  report_ready_at?: string | null;
  report_ready_files?: ResearchJobArtifact[];
};

// ---- 详情（GET /api/banks/{market}/{code}） ----

export type BankSourceQuote = {
  source?: string;
  price_date?: string;
  price_date_basis?: string;
  pe_kind?: string;
  [k: string]: unknown;
};

export type BankSourceFinancial = {
  interface?: string;
  symbol?: string;
  indicator?: string;
  report_period?: string;
  annual_report_period?: string;
  currency_text?: string;
  [k: string]: unknown;
};

export type BankSourceDividend = {
  interface?: string;
  symbol?: string;
  fiscal_year?: number;
  [k: string]: unknown;
};

export type BankSourceCacheEntry = {
  cached?: boolean;
  stale_cache?: boolean;
  cache_fetched_at?: string | null;
};

export type BankSources = {
  quote?: BankSourceQuote | null;
  financial?: BankSourceFinancial | null;
  dividend?: BankSourceDividend | null;
  market_cap?: string | null;
  fx?: Record<string, number> | null;
  cache?: Record<string, BankSourceCacheEntry> | null;
  fetched_at?: string | null;
  [k: string]: unknown;
};

export type BankHistoryStats = {
  pb_hist_median: number | null;
  pb_pct_5y: number | null;
  pb_hist_last: number | null;
  pb_hist_last_date: string | null;
  pb_hist_n: number | null;
};

export type BankAssumptionEntry = {
  value: number | null;
  label?: string | null;
  source?: string | null;
};

export type BankDefaultInputs = {
  defaults: Record<string, BankAssumptionEntry>;
  missing: string[];
  formula_version: string | null;
  ke_reference_range: [number, number] | null;
};

export type BankDetail = BankRow & {
  sources: BankSources | null;
  flags: string[];
  history: BankHistoryStats | null;
  defaults: BankDefaultInputs | null;
};

// ---- 估值（POST /api/banks/valuation，无状态纯计算） ----

export type BankAnchorKey = "pb_roe" | "ri" | "ddm";

export type BankAnchor = {
  model: string;
  applicable: boolean;
  reason: string | null;
  formula?: string | null;
  inputs?: Record<string, unknown> | null;
  value: number | null;
  margin: number | null;
  upside?: number | null;
  watch_prices?: Record<string, number | null> | null;
  /** PB–ROE */
  fair_pb?: number | null;
  /** RI */
  bps?: number | null;
  pv_ri_total?: number | null;
  terminal_bv?: number | null;
  terminal_bv_pv?: number | null;
  terminal_weight?: number | null;
  /** DDM */
  eps0?: number | null;
  dps0?: number | null;
  pv_dividends?: number | null;
  terminal_dps?: number | null;
  terminal_value?: number | null;
  pv_terminal?: number | null;
  /** PE 交叉校验 */
  auxiliary?: boolean;
  fair_pe?: number | null;
  fair_pe_source?: string | null;
  schedule?: Array<Record<string, number>>;
  [k: string]: unknown;
};

export type BankBands = {
  source: string | null;
  value: number | null;
  margin: number | null;
  upside: number | null;
  watch_prices: Record<string, number | null> | null;
  reason: string | null;
  note: string | null;
};

export type BankReverseItem = {
  applicable: boolean;
  reason: string | null;
  value?: number | null;
  formula?: string | null;
  implied_exit_pb?: number | null;
  ri_terminal_bv?: number | null;
  implied_exit_pe?: number | null;
  implied_exit_pe_reason?: string | null;
  ddm_terminal_eps?: number | null;
  [k: string]: unknown;
};

export type BankReverse = {
  pb_observed?: number | null;
  pb_observed_source?: string | null;
  note?: string | null;
  implied_roe?: BankReverseItem;
  implied_g?: BankReverseItem;
  implied_exit?: BankReverseItem;
};

export type BankSensitivityCell = {
  value: number | null;
  applicable: boolean;
  reason: string | null;
};

export type BankSensitivity = {
  model: string;
  formula: string | null;
  base: { roe?: number | null; ke?: number | null; g?: number | null; bps?: number | null };
  rows: { roe: number | null; label: string }[];
  cols: { ke: number | null; label: string }[];
  cells: BankSensitivityCell[][];
};

export type BankScenarioAnchor = {
  applicable: boolean;
  reason: string | null;
  value: number | null;
  margin: number | null;
};

export type BankScenario = {
  label: string;
  source: string | null;
  assumptions: { roe?: number | null; ke?: number | null; g?: number | null; payout?: number | null };
  anchors: { pb_roe: BankScenarioAnchor; ri: BankScenarioAnchor; ddm: BankScenarioAnchor };
};

export type BankValuationResp = {
  market: string;
  code: string;
  name: string | null;
  category?: string | null;
  currency: string | null;
  price: number | null;
  price_date: string | null;
  formula_version: string;
  labels: { facts?: string; assumptions?: string; computed?: string };
  tags?: Record<string, string[]>;
  facts: Record<string, unknown>;
  assumptions_used: Record<string, BankAssumptionEntry>;
  anchors: {
    pb_roe: BankAnchor;
    ri: BankAnchor;
    ddm: BankAnchor;
    pe_crosscheck: BankAnchor;
  };
  primary_anchor: BankAnchorKey | null;
  bands: BankBands;
  reverse: BankReverse;
  sensitivity_grid: BankSensitivity;
  scenarios: Record<"conservative" | "base" | "optimistic", BankScenario>;
  valuation_available: boolean;
  missing: string[];
  notes: string[];
  disclaimer: string;
  ke_reference_range: [number, number] | null;
  defaults_note: string | null;
  dual_listed?: boolean;
  a_code?: string | null;
};

export type BankValuationOverrides = Partial<
  Record<"roe" | "ke" | "g" | "payout" | "bps" | "eps" | "dps", number>
>;

// ---- 请求封装（沿用 lib/api.ts 的 api()） ----

export function fetchBankOverview(market: BankMarket) {
  return api<BankOverview>(`/banks/overview?market=${encodeURIComponent(market)}`);
}

export function fetchBankDetail(market: string, code: string) {
  return api<BankDetail>(
    `/banks/${encodeURIComponent(market)}/${encodeURIComponent(code)}`,
  );
}

export function postBankValuation(
  market: string,
  code: string,
  assumptions?: BankValuationOverrides,
) {
  return api<BankValuationResp>("/banks/valuation", {
    method: "POST",
    body: JSON.stringify({ market, code, assumptions: assumptions ?? {} }),
  });
}

export function postBankRefresh() {
  return api<BankRefreshStart>("/banks/refresh", {
    method: "POST",
    body: JSON.stringify({ force_fundamentals: false, history: true }),
  });
}

export function fetchBankRefreshStatus() {
  return api<BankRefreshStatus>("/banks/refresh/status");
}

export function fetchBankRuns(limit = 10) {
  return api<{ items: BankRun[] }>(`/banks/runs?limit=${limit}`);
}

export function fetchBankSchedule() {
  return api<BankSchedule>("/banks/schedule");
}

export function addWatch(market: string, code: string) {
  return api<BankWatchResp>(
    `/banks/watchlist/${encodeURIComponent(market)}/${encodeURIComponent(code)}`,
    { method: "PUT" },
  );
}

export function removeWatch(market: string, code: string) {
  return api<BankWatchResp>(
    `/banks/watchlist/${encodeURIComponent(market)}/${encodeURIComponent(code)}`,
    { method: "DELETE" },
  );
}

/** 创建银行深度报告任务（必须显式确认；只应在用户确认后调用）。 */
export function createDeepReport(market: string, code: string) {
  return api<BankDeepReportCreateResp>(
    `/banks/${encodeURIComponent(market)}/${encodeURIComponent(code)}/deep-report`,
    { method: "POST", body: JSON.stringify({ confirm: true }) },
  );
}

export function fetchDeepReports(market: string, code: string, limit = 10) {
  return api<BankDeepReportList>(
    `/banks/${encodeURIComponent(market)}/${encodeURIComponent(code)}/deep-reports?limit=${limit}`,
  );
}

export function fetchResearchJob(jobId: string) {
  return api<ResearchJob>(`/research/jobs/${encodeURIComponent(jobId)}`);
}

/** 任务产物下载地址（新窗口打开；xlsx / summary.md 等）。 */
export function researchJobFileUrl(jobId: string, name: string): string {
  return `/api/research/jobs/${encodeURIComponent(jobId)}/files/${encodeURIComponent(name)}`;
}

// ---- 关注 / 告警 / 深度任务文案 ----

/** 告警徽标文案：pb_low_percentile →「PB 低位 · 近5年分位 12.1%」；stale →「数据过期」；missing_data →「数据缺失」。 */
export function bankAlertText(a: BankAlert): string {
  switch (a.code) {
    case "pb_low_percentile":
      return isNum(a.value) ? `PB 低位 · 近5年分位 ${fmtRatioPct(a.value, 1)}` : "PB 低位";
    case "stale":
      return "数据过期";
    case "missing_data":
      return "数据缺失";
    default:
      return a.label || a.code;
  }
}

/** 告警徽标 title（悬浮说明：完整口径 + 阈值 + 后端提示语）。 */
export function bankAlertTitle(a: BankAlert): string {
  const parts: string[] = [];
  if (a.code === "pb_low_percentile") {
    parts.push(a.label || "PB 处于近5年低位");
    const bits: string[] = [];
    if (isNum(a.value)) bits.push(`近5年分位 ${fmtRatioPct(a.value, 1)}`);
    if (isNum(a.threshold)) bits.push(`阈值 ${fmtRatioPct(a.threshold, 0)}`);
    if (bits.length) parts.push(bits.join(" · "));
  } else if (a.code === "stale") {
    parts.push(a.label || "数据已过期，需刷新");
    if (a.reason) parts.push(a.reason);
  } else if (a.code === "missing_data") {
    parts.push(a.label || "数据缺失");
    if (a.fields && a.fields.length) parts.push(`缺失字段：${a.fields.join("/")}`);
  } else if (a.label) {
    parts.push(a.label);
  }
  if (a.note) parts.push(a.note);
  return parts.join("；") || a.code;
}

/** 告警色调：PB 低位用 accent（强调但不诱导交易，不用红色）；stale/missing 用 warning。 */
export function bankAlertTone(code: string): "accent" | "warning" | "neutral" {
  if (code === "pb_low_percentile") return "accent";
  if (code === "stale" || code === "missing_data") return "warning";
  return "neutral";
}

/** 深度任务状态 → 中文文案。 */
export function bankJobStatusLabel(status: string | null | undefined): string {
  switch (status) {
    case "queued":
      return "排队中";
    case "running":
      return "生成中";
    case "succeeded":
      return "已完成";
    case "partial":
      return "部分完成";
    case "failed":
      return "失败";
    case "canceled":
      return "已取消";
    case "paused":
      return "已中断";
    default:
      return status || "—";
  }
}

/** 深度任务是否已到终态（终态停止轮询）。 */
export function isResearchJobTerminal(status: string | null | undefined): boolean {
  return (
    status === "succeeded" ||
    status === "partial" ||
    status === "failed" ||
    status === "canceled" ||
    status === "paused"
  );
}

// ---- 展示格式化（所有函数对 null/undefined/NaN/Infinity 一律返回 fallback，不输出 NaN） ----

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export function fmtNum(v: number | null | undefined, digits = 2, fallback = "—"): string {
  if (!isNum(v)) return fallback;
  return v.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** 小数比率 → 百分数文本（0.1344 → "13.44%"）。 */
export function fmtRatioPct(
  v: number | null | undefined,
  digits = 2,
  fallback = "—",
): string {
  if (!isNum(v)) return fallback;
  return `${(v * 100).toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}%`;
}

/** 小数比率 → 带符号百分数（margin / upside：0.268 → "+26.8%"）。 */
export function fmtSignedRatioPct(
  v: number | null | undefined,
  digits = 1,
  fallback = "—",
): string {
  if (!isNum(v)) return fallback;
  const n = v * 100;
  return `${n > 0 ? "+" : ""}${n.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}%`;
}

/** 已是百分数数值 → 文本（npl 0.94 → "0.94%"，cet1 14.39 → "14.39%"）。 */
export function fmtUnitPct(
  v: number | null | undefined,
  digits = 2,
  fallback = "—",
): string {
  if (!isNum(v)) return fallback;
  return `${fmtNum(v, digits, fallback)}%`;
}

/** 金额（元/港元）→ 亿元文本。 */
export function fmtYi(v: number | null | undefined, digits = 1, fallback = "—"): string {
  if (!isNum(v)) return fallback;
  return `${(v / 1e8).toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })} 亿`;
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  return String(iso).replace("T", " ").slice(0, 16);
}

export function fmtDateTimeShort(iso?: string | null): string {
  if (!iso) return "—";
  return String(iso).replace("T", " ").slice(5, 16);
}

export function fmtDay(iso?: string | null): string {
  if (!iso) return "—";
  return String(iso).slice(0, 10);
}

/** pe_kind → 界面标注（TTM / 动态）；未知口径不臆造。 */
export function peKindLabel(peKind: string | null | undefined): string {
  if (peKind === "ttm") return "TTM";
  if (peKind === "dynamic") return "动态";
  return "";
}

export const ANCHOR_LABELS: Record<string, string> = {
  pb_roe: "PB–ROE",
  ri: "剩余收益 RI",
  ddm: "股利折现 DDM",
  pe_crosscheck: "PE 交叉校验",
};

export const ANCHOR_SHORT: Record<string, string> = {
  pb_roe: "合理 PB=(ROE−g)/(Ke−g) · 每股价值=合理 PB×BPS",
  ri: "BV 按 ROE×留存累积；超额收益 RI 折现（退出 PB=1.0）",
  ddm: "股利按 g 增长、Ke 折现 + Gordon 终值",
  pe_crosscheck: "正常化 EPS × 合理 PE（辅助，不参与主锚/加权）",
};

export const ASSUMPTION_SOURCE_LABELS: Record<string, string> = {
  fact_default: "报告值默认",
  default: "默认假设",
  input: "用户输入",
  missing: "缺失",
};

export function assumptionSourceLabel(source: string | null | undefined): string {
  if (!source) return "—";
  return ASSUMPTION_SOURCE_LABELS[source] ?? source;
}

/** flags_json → 可读说明（未知 flag 原样显示）。 */
export const BANK_FLAG_LABELS: Record<string, string> = {
  pe_is_ttm: "PE 为 TTM 口径（非动态 PE）",
  pe_is_dynamic: "PE 为动态口径（不等于 TTM）",
  hk_pb_computed: "港股 PB 为自算（股价×汇率÷BPS）",
  disclosure_missing: "披露日未获取",
  quality_unavailable_hk: "港股质量指标未获取（不以 0 填充）",
  quality_partial: "质量指标部分缺失",
  payout_missing_default_30pct: "支付率缺失，默认按 30%",
  dividend_missing: "分红/DPS 未获取",
  dividend_includes_special: "分红含特别息",
  dividend_fy_missing: "分红财年未识别",
  market_cap_missing: "总市值未获取",
  stale_cache_used: "财报/分红改用过期缓存（已标 stale）",
  history_failed: "历史 PB 序列抓取失败（分位缺失）",
};

export function bankFlagLabel(flag: string): string {
  return BANK_FLAG_LABELS[flag] ?? flag;
}

/** 刷新运行状态 → 文案与徽章色调。 */
export function runStatusLabel(status: string | null | undefined): string {
  switch (status) {
    case "running":
      return "刷新中";
    case "succeeded":
      return "成功";
    case "degraded":
      return "部分降级";
    case "failed":
      return "失败";
    default:
      return status || "—";
  }
}

/** 刷新运行摘要 → 一行人话（counts / warnings）。 */
export function runSummaryLine(run: BankRun | null | undefined): string {
  if (!run) return "暂无运行记录";
  const bits: string[] = [];
  const c = run.summary?.counts;
  if (c) {
    if (c.total != null) bits.push(`共 ${c.total} 只`);
    if (c.ok != null) bits.push(`成功 ${c.ok}`);
    if (c.stale != null) bits.push(`stale ${c.stale}`);
    if (c.missing != null) bits.push(`缺失 ${c.missing}`);
  }
  if (run.finished_at && run.started_at) {
    const ms = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
    if (Number.isFinite(ms) && ms >= 0) bits.push(`耗时 ${Math.round(ms / 1000)}s`);
  }
  if (run.error) bits.push(`错误：${run.error}`);
  const warnings = run.summary?.warnings;
  if (Array.isArray(warnings) && warnings.length) bits.push(`警告：${warnings.join("；")}`);
  return bits.join(" · ") || "无摘要";
}
