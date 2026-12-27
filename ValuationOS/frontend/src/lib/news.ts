/**
 * 情报台前端类型与展示辅助。
 * 数据契约见 backend/app/routers/news.py。
 *
 * 2026-12-10 源精简后的口径：
 * - 核心源仅 AI-HOT（aihot）与世界新闻（TrendRadar，内部 key=trendradar）；
 * - 每日精选（daily_picks）为上游 LLM 编辑摘要，已冻结导入并降为历史归档，
 *   读取需显式 archive=1，不计入来源健康/核心计数。
 * 2026-12-11 直连口径：
 * - AI Hot 官方 API 直连（api_ok / api_backfill）；
 * - 世界新闻为 TrendRadar 官网配置 + newsnow 公开实例的当前热榜快照
 *   （upstream_status=newsnow_snapshot，无官方 AI 分析/RSS）；
 * - 历史 rawdb 补录保留并逐日标注（rawdb_backfill）。
 * 运行时数据链路不依赖用户 GitHub 仓库（仅只读本地 SQLite 与官方/公开实例）。
 * 只读资讯，不做已读/收藏/推送。
 */

import { api } from "./api";

export type NewsSourceId = "aihot" | "trendradar" | "daily_picks";

/** 核心源（展示/筛选顺序）。 */
export const NEWS_CORE_ORDER: string[] = ["aihot", "trendradar"];

/** 信息流来源筛选：只允许两个核心源（归档在独立区块浏览）。 */
export const NEWS_SOURCE_ORDER: string[] = ["aihot", "trendradar"];

export const NEWS_SOURCE_LABEL: Record<string, string> = {
  aihot: "AI-HOT",
  trendradar: "世界新闻",
  daily_picks: "每日精选",
};

/** 窄屏/紧凑场景的短标签。 */
export const NEWS_SOURCE_SHORT: Record<string, string> = {
  aihot: "AI-HOT",
  trendradar: "世界新闻",
  daily_picks: "精选",
};

export function newsSourceShort(source: string): string {
  return NEWS_SOURCE_SHORT[source] ?? NEWS_SOURCE_LABEL[source] ?? source;
}

export function newsSourceLabel(source: string, sourceName?: string | null): string {
  return sourceName || NEWS_SOURCE_LABEL[source] || source;
}

export type CompanyMatch = {
  name: string;
  code?: string | null;
  market?: string | null;
  report_ids?: string[];
  has_report?: boolean;
};

export type NewsItem = {
  id: number | null;
  kind: "item" | "digest" | string;
  source: string;
  source_name: string | null;
  date: string;
  title: string;
  summary: string | null;
  url: string | null;
  section: string | null;
  platform: string | null;
  rank: number | null;
  published_time: string | null;
  company_matches: CompanyMatch[];
  digest_only: boolean;
  item_count: number | null;
  is_adapter: boolean;
  upstream_status: string | null;
  attribution: string | null;
};

export type NewsStatus =
  | "fresh"
  | "lagging"
  | "stale"
  | "retired"
  | "error"
  | string;

export type NewsSourceHealth = {
  source: string;
  name: string;
  latest_date: string | null;
  lag_days: number | null;
  status: NewsStatus;
  expected_lag_days: number;
  gaps: string[];
  upstream_status: string | null;
  parse_status: string | null;
  item_count: number;
  attribution: string | null;
  license_note: string | null;
  enabled: boolean;
};

/** 归档层（每日精选）：只说明存在，不参与来源健康。 */
export type NewsArchiveHealth = {
  source: string;
  name: string;
  kind: string;
  latest_date: string | null;
  digest_days: number;
  archive: boolean;
  derived: boolean;
  note: string | null;
};

export type NewsLastRun = {
  id?: string | null;
  trigger?: string | null;
  status?: string | null;
  stage?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  error?: string | null;
  summary?: unknown;
};

export type NewsHealthTrendRadar = {
  snapshot_status: string | null;
  snapshot_date: string | null;
  checked_at: string | null;
  last_ok_at: string | null;
  ok_platforms: number | null;
  failed_platforms: number | null;
  item_count: number | null;
  error: string | null;
  attribution: string | null;
};

export type NewsHealth = {
  available: boolean;
  sources: NewsSourceHealth[];
  archive: NewsArchiveHealth[];
  last_sync: NewsLastRun | null;
  last_success_at: string | null;
  ai_hot: {
    adapter_date: string | null;
    repo_latest: string | null;
    repo_note: string | null;
    direct?: boolean;
    api_url?: string | null;
    adapter_status: string | null;
    adapter_checked_at: string | null;
    adapter_error: string | null;
  } | null;
  trend_radar?: NewsHealthTrendRadar | null;
  notes: string[];
  sync_running: boolean;
  next_sync: string | null;
  retry_next_run: string | null;
  afternoon_next_run?: string | null;
  afternoon_retry_next_run?: string | null;
  evening_next_run?: string | null;
  summary_next_run?: string | null;
  summary_retry_next_run?: string | null;
  summary_watchdog_next_run?: string | null;
  summary_watchdog_enabled?: boolean | null;
  news_enabled: boolean | null;
  summary_enabled?: boolean | null;
};

/** 覆盖统计（/news/coverage）：每源首末日期、在库/跨度、缺日、覆盖率。 */
export type NewsCoverageSource = {
  source: string;
  name: string;
  kind: string | null;
  first_date: string | null;
  last_date: string | null;
  present_days: number;
  span_days: number | null;
  missing_days: string[];
  missing_count: number;
  coverage: number | null;
  item_count: number;
  archive: boolean;
  derived: boolean;
};

export type NewsCoverage = {
  available: boolean;
  as_of: string;
  sources: NewsCoverageSource[];
  archive: NewsCoverageSource[];
};

export type NewsToday = {
  available: boolean;
  date: string | null;
  total: number;
  items: NewsItem[];
};

export type NewsDayUpstream = {
  upstream_status?: string | null;
  parse_status?: string | null;
  is_adapter?: boolean;
};

export type NewsDaySummary = {
  date: string;
  counts: Record<string, number>;
  total: number;
  gaps: string[];
  present: string[];
  status: "missing" | "partial" | "complete" | string;
  /** 逐日来源状态：aihot → api_ok/api_backfill；trendradar → newsnow_snapshot/rawdb_backfill/ok。 */
  upstream?: Record<string, NewsDayUpstream>;
};

/** 每日总结（/news/summary/latest 与 /news/summary/{date}）。 */
export type NewsSummarySourceMeta = {
  date?: string | null;
  item_count?: number;
  digest_item_count?: number;
  upstream_status?: string | null;
  is_adapter?: boolean;
  attribution?: string | null;
  mode?: string | null;
  platforms_present?: string[];
  platforms_missing?: string[];
};

export type NewsSummaryMeta = {
  prompt_version?: string;
  data_dates?: Record<string, string | null>;
  gaps?: string[];
  sources?: Record<string, NewsSummarySourceMeta>;
  /** 双源同日硬规则与手动路径标注（notice=手动历史/跨日提示）。 */
  require_same_day?: boolean;
  manual?: boolean;
  notice?: string | null;
  missing_sources?: string[];
};

export type NewsSummaryInput = {
  aihot_items?: number;
  trendradar_items?: number;
  platforms_present?: string[];
  platforms_missing?: string[];
  chars?: number;
};

export type NewsSummary = {
  available: boolean;
  date: string | null;
  status: string | null;
  mode: string | null;
  model: string | null;
  trigger?: string | null;
  generated_at?: string | null;
  updated_at?: string | null;
  error?: string | null;
  body_md?: string | null;
  meta?: NewsSummaryMeta;
  input?: NewsSummaryInput;
  prompt_version?: string;
  next_run?: string | null;
  retry_next_run?: string | null;
  enabled?: boolean | null;
};

/** 总结运行台账（/news/summary/runs 与 status.last_attempt）。 */
export type NewsSummaryRun = {
  id: string;
  date: string | null;
  trigger: string | null;
  status: string | null;
  mode: string | null;
  reason?: string | null;
  error_code?: string | null;
  error?: string | null;
  data_dates?: Record<string, string | null> | null;
  readiness?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_ms?: number | null;
  model?: string | null;
  prompt_version?: string | null;
  preflight?: Record<string, unknown> | null;
};

/** 今日状态（/news/summary/status 的 today 字段）。 */
export type NewsSummaryToday = {
  date: string;
  has_summary: boolean;
  has_valid: boolean;
  has_llm_ok: boolean;
  mode?: string | null;
  status?: string | null;
  generated_at?: string | null;
  error?: string | null;
  readiness?: string | null;
  data_dates?: Record<string, string | null> | null;
  waiting_code?: string | null;
  waiting_label?: string | null;
  waiting_detail?: string | null;
  last_attempt?: NewsSummaryRun | null;
  next_retry_at?: string | null;
  next_watchdog_at?: string | null;
};

export type NewsSummaryPreflight = {
  ok?: boolean;
  code?: string | null;
  message?: string | null;
  provider_id?: string | null;
  provider_name?: string | null;
  model?: string | null;
};

export type NewsSummaryStatus = {
  running: boolean;
  sync_running?: boolean;
  enabled?: boolean | null;
  available: boolean;
  last?: NewsSummary | null;
  state?: Record<string, unknown> | null;
  preflight?: NewsSummaryPreflight | null;
  readiness?: {
    date?: string | null;
    aihot?: boolean;
    trendradar?: boolean;
    ready?: boolean;
    status?: string | null;
    data_dates?: Record<string, string | null>;
  } | null;
  today?: NewsSummaryToday | null;
  last_attempt?: NewsSummaryRun | null;
  last_runs?: NewsSummaryRun[];
  next_run?: string | null;
  retry_next_run?: string | null;
  watchdog_enabled?: boolean | null;
  watchdog_next_run?: string | null;
};

/** 历史总结轻量列表项（/news/summary/history；不含正文）。 */
export type NewsSummaryHistoryItem = {
  date: string;
  status: string | null;
  mode: string | null;
  model?: string | null;
  trigger?: string | null;
  generated_at?: string | null;
  updated_at?: string | null;
  error?: string | null;
  prompt_version?: string | null;
};

export type NewsSummaryHistory = {
  available: boolean;
  count: number;
  /** 已生成总结总天数（v3：与 limit 无关；历史补生成后约 172）。 */
  total?: number;
  items: NewsSummaryHistoryItem[];
  note?: string | null;
};

/** 总结模式：llm = 模型归纳；fallback = 确定性降级（仅摘录）。 */
export function summaryModeLabel(mode?: string | null): string {
  if (mode === "llm") return "LLM 模型归纳";
  if (mode === "fallback") return "确定性降级（仅摘录）";
  return mode || "未知";
}

export function summaryStatusLabel(status?: string | null): string {
  if (status === "ok") return "已生成";
  if (status === "degraded") return "部分来源缺失";
  if (status === "fallback") return "降级稿";
  return status || "未知";
}

/** ISO 时间（+08:00 北京时间）→ HH:MM。 */
export function fmtNewsHM(value?: string | null): string {
  return value && value.length >= 16 ? value.slice(11, 16) : "—";
}

/** 上游状态 → 短标签（直连/回补/快照/补录）。 */
export function upstreamLabel(status?: string | null): string {
  switch (status) {
    case "api_ok":
      return "官方直连";
    case "api_backfill":
      return "官方回补";
    case "newsnow_snapshot":
      return "newsnow 快照";
    case "rawdb_backfill":
      return "rawdb 补录";
    case "ok":
      return "历史日报";
    default:
      return status || "";
  }
}

export type NewsDays = {
  available: boolean;
  from: string;
  to: string;
  sources: string[];
  archive_included: boolean;
  items: NewsDaySummary[];
};

export type NewsFeed = {
  available: boolean;
  q: string;
  date: string | null;
  source: string | null;
  items: NewsItem[];
  total: number;
  counts: Record<string, number>;
  limit: number;
  offset: number;
  archive_included: boolean;
};

export type NewsDigestItem = {
  id: number;
  source: string;
  date: string;
  ord: number;
  section: string | null;
  title: string | null;
  summary: string | null;
  url: string | null;
  platform: string | null;
  rank: number | null;
  published_time: string | null;
  company_matches: CompanyMatch[];
};

export type NewsDigestMeta = {
  attribution: string | null;
  license_note: string | null;
  upstream_status: string | null;
  parse_status: string | null;
  is_adapter: boolean;
  item_count: number;
  fetched_at: string | null;
  file_path: string | null;
  remote_path: string | null;
  commit_sha: string | null;
  /** 归档源标记（每日精选）。 */
  archive?: boolean;
  derived?: boolean;
};

export type NewsDigest = {
  source: string;
  date: string;
  title: string;
  body_md: string;
  items: NewsDigestItem[];
  meta: NewsDigestMeta;
};

export type NewsSyncStatus = {
  running: boolean;
  active?: NewsLastRun | null;
  last_run?: NewsLastRun | null;
  last_success_at?: string | null;
  runs?: NewsLastRun[];
};

// ---- 状态/文案 ----

export const NEWS_STATUS_META: Record<
  string,
  { label: string; cls: string; dot: string }
> = {
  fresh: {
    label: "新鲜",
    cls: "border-success/50 bg-success/5 text-success",
    dot: "bg-success",
  },
  lagging: {
    label: "滞后",
    cls: "border-warning/50 bg-warning/5 text-warning",
    dot: "bg-warning",
  },
  stale: {
    label: "过期",
    cls: "border-danger/50 bg-danger/5 text-danger",
    dot: "bg-danger",
  },
  retired: {
    label: "退役",
    cls: "border-danger/50 bg-danger/5 text-danger",
    dot: "bg-danger",
  },
  error: {
    label: "错误",
    cls: "border-danger/50 bg-danger/5 text-danger",
    dot: "bg-danger",
  },
};

export function newsStatusMeta(status?: string | null) {
  return (
    NEWS_STATUS_META[status ?? ""] ?? {
      label: status || "未知",
      cls: "border-line text-ink-soft",
      dot: "bg-muted",
    }
  );
}

export const NEWS_RUN_STATUS_CN: Record<string, string> = {
  running: "运行中",
  succeeded: "成功",
  degraded: "降级完成",
  failed: "失败",
  canceled: "已取消",
};

export const NEWS_TRIGGER_CN: Record<string, string> = {
  auto: "自动",
  manual: "手动",
  retry: "自动重试",
  catch_up: "启动补跑",
  backfill: "回补（脚本）",
};

export const DAY_STATUS_CN: Record<string, string> = {
  complete: "齐全",
  partial: "部分",
  missing: "缺失",
};

/** 缺口列表 → 短文案（如 10-15、12-03）。 */
export function gapText(gaps?: string[] | null, max = 6): string {
  const arr = gaps ?? [];
  if (arr.length === 0) return "无缺口";
  if (arr.length <= max) return arr.map((g) => g.slice(5)).join("、");
  return `${arr.length} 天（${arr[0].slice(5)}–${arr[arr.length - 1].slice(5)}）`;
}

/** 某日缺失的核心源 → 人话（如「缺世界新闻」「仅 AI 热点」）。 */
export function missingSourcesText(gaps?: string[] | null): string {
  const arr = gaps ?? [];
  if (arr.length === 0) return "";
  const parts: string[] = [];
  if (arr.includes("trendradar")) {
    parts.push("缺世界新闻");
    if (arr.length === 1) parts.push("仅 AI 热点");
  }
  if (arr.includes("aihot")) {
    parts.push("缺 AI 热点");
    if (arr.length === 1) parts.push("仅世界新闻");
  }
  if (arr.includes("daily_picks")) parts.push("缺精选");
  return parts.length > 0 ? parts.join(" / ") : "部分来源缺失";
}

export function fmtDate(value?: string | null): string {
  return value ? value.slice(0, 10) : "—";
}

export function mmdd(value?: string | null): string {
  return value ? value.slice(5) : "—";
}

export function fmtNewsDT(value?: string | null): string {
  return value ? value.replace("T", " ").slice(0, 16) : "—";
}

/** 覆盖率小数 → 百分比文案（1 → 100%，0.9876 → 98.8%）。 */
export function coveragePct(value?: number | null): string {
  if (value == null || Number.isNaN(value)) return "—";
  const pct = value * 100;
  return `${pct >= 99.95 ? "100" : pct.toFixed(1)}%`;
}

const WEEKDAY_CN = ["日", "一", "二", "三", "四", "五", "六"];

/** 日期 → 星期几（本地时区按日期解析，不引入依赖）。 */
export function weekdayCn(date?: string | null): string {
  if (!date) return "";
  const d = new Date(`${date.slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? "" : WEEKDAY_CN[d.getDay()];
}

/** 枚举 YYYY-MM 月键（含首尾），如 2026-07..2026-12。 */
export function enumerateMonths(first?: string | null, last?: string | null): string[] {
  if (!first || !last) return [];
  const [fy, fm] = first.slice(0, 7).split("-").map(Number);
  const [ly, lm] = last.slice(0, 7).split("-").map(Number);
  if (!fy || !fm || !ly || !lm) return [];
  const out: string[] = [];
  let y = fy;
  let m = fm;
  // 月度线性增长很慢；上限放宽到 240 个月（20 年），避免数据积累后被 24 个月截断。
  while ((y < ly || (y === ly && m <= lm)) && out.length < 240) {
    out.push(`${y}-${String(m).padStart(2, "0")}`);
    m += 1;
    if (m > 12) {
      m = 1;
      y += 1;
    }
  }
  return out;
}

export function monthLabel(month: string): string {
  return `${Number(month.slice(5, 7))} 月`;
}

// ---- 日期工具（自建年/月/日滚轮与按月取数共用；零依赖） ----

export function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

export function isLeapYear(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

/** 某年某月的天数（month 为 1–12；2 月按闰年 28/29）。 */
export function daysInMonth(year: number, month: number): number {
  if (month === 2) return isLeapYear(year) ? 29 : 28;
  return month === 4 || month === 6 || month === 9 || month === 11 ? 30 : 31;
}

export function isValidIsoDate(date?: string | null): date is string {
  if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return false;
  const y = Number(date.slice(0, 4));
  const m = Number(date.slice(5, 7));
  const d = Number(date.slice(8, 10));
  return m >= 1 && m <= 12 && d >= 1 && d <= daysInMonth(y, m);
}

export function parseIsoDate(
  date?: string | null,
): { year: number; month: number; day: number } | null {
  if (!isValidIsoDate(date)) return null;
  return {
    year: Number(date.slice(0, 4)),
    month: Number(date.slice(5, 7)),
    day: Number(date.slice(8, 10)),
  };
}

export function makeIsoDate(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

/** ISO 日期加减天数（UTC 计算，避免本地时区/夏令时偏移）。 */
export function shiftIsoDate(date: string, deltaDays: number): string {
  const p = parseIsoDate(date);
  if (!p) return date;
  const d = new Date(Date.UTC(p.year, p.month - 1, p.day + deltaDays));
  return makeIsoDate(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate());
}

/** ISO 日期夹取到 [min, max]。 */
export function clampIsoDate(date: string, min?: string | null, max?: string | null): string {
  let out = date;
  if (min && out < min) out = min;
  if (max && out > max) out = max;
  return out;
}

/** YYYY-MM 加减月份。 */
export function shiftMonthKey(ym: string, deltaMonths: number): string {
  const y = Number(ym.slice(0, 4));
  const m = Number(ym.slice(5, 7));
  if (!y || !m) return ym;
  const total = y * 12 + (m - 1) + deltaMonths;
  const ny = Math.floor(total / 12);
  const nm = ((total % 12) + 12) % 12 + 1;
  return `${ny}-${pad2(nm)}`;
}

/** YYYY-MM 当月首末日（如 2026-02 → 2026-02-01..2026-02-28）。 */
export function monthRange(ym: string): { from: string; to: string } {
  const y = Number(ym.slice(0, 4));
  const m = Number(ym.slice(5, 7));
  if (!y || !m) return { from: ym, to: ym };
  return {
    from: makeIsoDate(y, m, 1),
    to: makeIsoDate(y, m, daysInMonth(y, m)),
  };
}

/** 覆盖数据的年份列表（含首尾，如 2026..2027）。 */
export function enumerateYears(first?: string | null, last?: string | null): number[] {
  const fy = first ? Number(first.slice(0, 4)) : NaN;
  const ly = last ? Number(last.slice(0, 4)) : NaN;
  if (!Number.isFinite(fy) || !Number.isFinite(ly) || fy > ly) return [];
  const out: number[] = [];
  for (let y = fy; y <= ly && out.length < 200; y += 1) out.push(y);
  return out;
}

/**
 * 按月取数：查询键 ["news-days", "month", YYYY-MM] 与请求函数。
 * 单次跨度 ≤31 天（远低于后端 366 天上限）；按 YYYY-MM 缓存，滚轮/月历/前后一天共用。
 */
export function newsMonthDaysQueryKey(ym: string) {
  return ["news-days", "month", ym] as const;
}

export function fetchNewsMonthDays(ym: string): Promise<NewsDays> {
  const { from, to } = monthRange(ym);
  return api<NewsDays>(
    `/news/days?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`,
  );
}

export type CoverageRangeSummary = {
  first: string | null;
  last: string | null;
  /** 首末跨度天数（含首尾）。 */
  span: number;
  /** 核心源并集中至少一源有数据的天数。 */
  present: number;
  /** 核心源并集仍无数据（所有源都缺失/不在各自区间）的日期。 */
  missing: string[];
};

/** 由 /news/coverage 的核心源推导全量范围与并集覆盖（不再依赖 /news/days 全量请求）。 */
export function coverageRangeSummary(sources: NewsCoverageSource[]): CoverageRangeSummary {
  const ranged = sources.filter(
    (s): s is NewsCoverageSource & { first_date: string; last_date: string } =>
      Boolean(s.first_date && s.last_date),
  );
  if (ranged.length === 0) {
    return { first: null, last: null, span: 0, present: 0, missing: [] };
  }
  const first = ranged.map((s) => s.first_date).sort()[0];
  const last = ranged.map((s) => s.last_date).sort().slice(-1)[0];
  const missingSets = ranged.map((s) => new Set(s.missing_days ?? []));
  const missing: string[] = [];
  let span = 0;
  for (let cur = first; cur <= last; cur = shiftIsoDate(cur, 1)) {
    span += 1;
    const covered = ranged.some(
      (s, i) => cur >= s.first_date && cur <= s.last_date && !missingSets[i].has(cur),
    );
    if (!covered) missing.push(cur);
    if (span > 50000) break; // 防御性上限（≈137 年）
  }
  return { first, last, span, present: span - missing.length, missing };
}

/** 全量日期范围摘要（首日/末日/跨度天数/有数据天数），用于“日期步进”副标题。 */
export function dayRangeSummary(items: NewsDaySummary[]): {
  first: string | null;
  last: string | null;
  span: number;
  present: number;
} {
  if (!items || items.length === 0) {
    return { first: null, last: null, span: 0, present: 0 };
  }
  const dates = items.map((d) => d.date).sort();
  return {
    first: dates[0],
    last: dates[dates.length - 1],
    span: items.length,
    present: items.filter((d) => d.present.length > 0).length,
  };
}

/** 只放行 http/https 外链，避免 javascript:/data: 注入。 */
export function isHttpUrl(url?: string | null): url is string {
  if (!url) return false;
  return /^https?:\/\//i.test(url.trim());
}

/** 情报台深链：digest 用 source+date；条目额外带 title 供阅读器定位高亮。 */
export function intelHref(item: Pick<NewsItem, "source" | "date" | "kind" | "title">): string {
  const params = new URLSearchParams({ source: item.source, date: item.date });
  if (item.kind === "item" && item.title) params.set("title", item.title);
  return `/intel?${params.toString()}`;
}

export function digestHref(source: string, date: string, title?: string | null): string {
  const params = new URLSearchParams({ source, date });
  if (title) params.set("title", title);
  return `/intel?${params.toString()}`;
}

/** 来源健康摘要：已启用源中新鲜的个数。 */
export function healthFreshCount(health?: NewsHealth | null): {
  fresh: number;
  total: number;
} {
  const enabled = (health?.sources ?? []).filter((s) => s.enabled);
  return {
    fresh: enabled.filter((s) => s.status === "fresh").length,
    total: enabled.length,
  };
}

// ---- 重大事件时间线（/api/news/timeline/*，PM 6A 后端） ----

export type TimelineEntity = {
  entity: string;
  key: string;
  display_name: string;
  category: string;
  aliases: string[];
  clues: string[];
  enabled: boolean;
  sort_order: number;
  event_count: number;
  latest_date: string | null;
};

export type TimelineEventType = {
  code: string;
  label: string;
};

export type TimelineEntities = {
  available: boolean;
  count: number;
  entities: TimelineEntity[];
  event_types: TimelineEventType[];
  min_display_importance: number;
};

export type TimelineEvent = {
  id: number;
  entity: string;
  display_name: string;
  entity_kind: string;
  date: string;
  event_type: string;
  event_type_label: string;
  importance: number;
  title: string;
  summary: string;
  source: string;
  source_date: string;
  evidence_item_ids: number[];
  url: string | null;
  model: string | null;
  prompt_version: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type TimelineEventFilters = {
  entity: string | null;
  display_name?: string | null;
  from: string | null;
  to: string | null;
  type: string[];
  min_importance: number;
};

export type TimelineEvents = {
  events: TimelineEvent[];
  count: number;
  total: number;
  limit: number;
  offset: number;
  filters: TimelineEventFilters;
  event_types: TimelineEventType[];
  unknown_entity: boolean;
};

/**
 * 时间线自动更新状态（GET /api/news/timeline/status；只读：不写库、不调用模型）。
 * state 枚举：done | pending | running | waiting_summary | failed | no_candidates |
 * disabled | before_window | after_window（未知值按字符串兜底展示）。
 */
export type TimelineStatusEntity = {
  entity: string;
  display_name: string | null;
  candidates: number;
  window_status: string | null;
  processed_at: string | null;
  events: number;
  pending: boolean;
  failed: boolean;
};

export type TimelineStatusSummary = {
  date: string;
  present: boolean;
  mode: string | null;
  status: string | null;
  generated_at: string | null;
  ready: boolean;
};

export type TimelineStatus = {
  available: boolean;
  day: string;
  state: string;
  enabled: boolean;
  running: boolean;
  prompt_version?: string | null;
  planned_calls: number;
  entities_pending: string[];
  entities_failed: string[];
  entities_done: string[];
  candidates_today: number;
  events_today: number;
  windows_ok: number;
  windows_failed: number;
  last_built_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  summary?: TimelineStatusSummary | null;
  entities?: TimelineStatusEntity[];
  next_watchdog_run?: string | null;
  scheduler_running?: boolean | null;
};
