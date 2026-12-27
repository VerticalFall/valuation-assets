import type { ReactNode } from "react";
import { Badge } from "../ui/Badge";

// ---- 红利数据 API 类型（E1 契约，字段单位：百分数即 4.46 = 4.46%，金额单位元） ----

/** F1：同一把五因子尺子的红利温度（CSPSADRP 为 manual、不可用）。 */
export type DividendTemperature = {
  status: string;
  available: boolean;
  temp: number | null;
  zone: {
    key: string;
    label: string;
    range: string;
    state: string;
    state_token?: string;
    advice?: string;
  } | null;
  factors: Record<string, number | null>;
  weights: Record<string, number>;
  contributions?: Record<string, number>;
  partial?: boolean;
  asof?: string | null;
  note?: string | null;
};

export type DividendIndex = {
  code: string;
  name: string;
  publisher: string;
  asof: string;
  temperature?: DividendTemperature | null;
  close: number | null;
  pe_ttm: number | null;
  pe_pct_5y: number | null;
  pe_pct_10y: number | null;
  dy1: number | null;
  dy2: number | null;
  price_baseline: number | null;
  price_band_low: number | null;
  price_band_high: number | null;
  price_z: number | null;
  tr_1y: number | null;
  tr_3y: number | null;
  tr_5y: number | null;
  weight_asof: string | null;
  valuation_date: string | null;
  methodology_version: string | null;
  methodology_effective: string | null;
  industry_asof: string | null;
  industry_source: string | null;
  key_industries: Partial<Record<KeyIndustry, number>> | null;
  manual: boolean;
  stale: boolean;
  stale_reason: string | null;
  source: string | null;
  fetched_at: string | null;
};

export type DividendEtf = {
  code: string;
  name: string;
  index_code: string;
  exchange: string;
  price: number | null;
  price_date: string | null;
  shares: number | null;
  shares_date: string | null;
  aum_est: number | null;
  aum_note: string | null;
  pcf_date: string | null;
  fee_manage: number | null;
  fee_custody: number | null;
  fee_note: string | null;
  source: string | null;
  fetched_at: string | null;
  stale: boolean;
  stale_reason: string | null;
};

export type DividendRun = {
  id: string;
  trigger: string | null;
  status: string | null;
  stage: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  error: string | null;
  summary: {
    counts?: { indices_ok?: number; indices_total?: number; etfs_ok?: number; etfs_total?: number };
    indices?: Record<
      string,
      { status?: string; asof?: string; coverage?: number | null; samples?: number }
    >;
    stale?: boolean;
    [key: string]: unknown;
  } | null;
};

export type DividendOverview = {
  asof: string;
  indices: DividendIndex[];
  etfs: DividendEtf[];
  last_run: DividendRun | null;
  stale: boolean;
};

export type DividendStatus = {
  enabled: boolean;
  cron: string | null;
  retry_cron: string | null;
  scheduler_running: boolean;
  next_run: string | null;
  retry_next_run: string | null;
  next_runs: string[];
  retry_next_runs: string[];
  running: boolean;
  active_run: DividendRun | null;
  last_run: DividendRun | null;
  stale: boolean;
  stale_indices: string[];
  stale_etfs: string[];
  latest_asof: string | null;
};

export type Methodology = {
  summary: string | null;
  weighting: string | null;
  rebalance: string | null;
  constraints: string | null;
  version: string | null;
  effective: string | null;
  source_url: string | null;
  warning: string | null;
};

export type CompareMetrics = {
  asof: string | null;
  close: number | null;
  pe_ttm: number | null;
  pe_pct_5y: number | null;
  pe_pct_10y: number | null;
  pe1: number | null;
  pe2: number | null;
  valuation_date: string | null;
  dy1: number | null;
  dy2: number | null;
  price_baseline: number | null;
  price_band_low: number | null;
  price_band_high: number | null;
  price_z: number | null;
  tr_1y: number | null;
  tr_3y: number | null;
  tr_5y: number | null;
  weight_asof: string | null;
  source: string | null;
  fetched_at: string | null;
  manual: boolean;
  notes: {
    manual?: boolean;
    note?: string;
    pe_percentile?: { insufficient?: boolean; reason?: string };
    [key: string]: unknown;
  } | null;
};

export type IndustryRow = { industry: string; weight: number };

export type KeyIndustry = "bank" | "energy" | "consumer" | "transport" | "finance";

export type CompareIndustry = {
  asof: string | null;
  source: string | null;
  coverage: number | null;
  level1: IndustryRow[];
  level2: IndustryRow[];
  key: Partial<Record<KeyIndustry, number>> | null;
  note?: string | null;
};

export type TopHolding = {
  code: string;
  name: string;
  weight: number;
  industry_l1: string | null;
  industry_l2: string | null;
};

export type CompareItem = {
  code: string;
  name: string;
  publisher: string;
  base_date: string | null;
  launch_date: string | null;
  sample_size: number | null;
  methodology: Methodology;
  metrics: CompareMetrics;
  temperature?: DividendTemperature | null;
  asof: string | null;
  stale: boolean;
  stale_reason: string | null;
  manual: boolean;
  industry: CompareIndustry | null;
  top10: TopHolding[] | null;
  top10_source: string | null;
  etfs: DividendEtf[];
};

export type CompareResponse = { codes: string[]; asof: string; items: CompareItem[] };

export type SearchItem = {
  type: "index" | "etf";
  code: string;
  name: string;
  extra: string | null;
  aliases: string[];
  matched_on: string | null;
  subtitle: string | null;
  has_data: boolean;
};

export type EtfBasket = {
  asof: string | null;
  source: string | null;
  count: number;
  weight_sum: number;
  top10: TopHolding[];
  industry_l1: IndustryRow[];
  industry_l2: IndustryRow[];
  coverage: number | null;
  note?: string | null;
};

export type EtfDetail = DividendEtf & { basket?: EtfBasket | null };

// ---- 静态手工快照：仅 000922，来自工作簿，不参与自动刷新 ----

export const MANUAL_BAND = {
  code: "000922",
  bottom: [5332, 5420] as [number, number],
  top: [6378, 6483] as [number, number],
  asof: "2026-10-13",
  source: "10.13中证红利2026量化更新.xlsx",
  note: "手工快照，非自动刷新；来源为工作簿“结论/10.13方法”页。",
};

export const KEY_INDUSTRIES: { key: KeyIndustry; label: string }[] = [
  { key: "bank", label: "银行" },
  { key: "energy", label: "能源" },
  { key: "consumer", label: "大消费" },
  { key: "transport", label: "交通运输" },
  { key: "finance", label: "金融" },
];

export const CORE_INDEX_ORDER = ["000922", "H30269", "930955", "CSPSADRP"];

// ---- 格式化 ----

export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return v.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function fmtPct(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${fmtNum(v, digits)}%`;
}

/** 金额（元）→ 亿元，用于 ETF 估算规模。 */
export function fmtYi(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v / 1e8).toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })} 亿`;
}

export function fmtSignedYi(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })} 亿`;
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  return iso.replace("T", " ").slice(0, 16);
}

export function fmtDateTimeShort(iso?: string | null): string {
  if (!iso) return "—";
  return iso.replace("T", " ").slice(5, 16);
}

export function keyIndustryRows(
  key: Partial<Record<KeyIndustry, number>> | null | undefined,
): { key: KeyIndustry; label: string; weight: number | null }[] {
  return KEY_INDUSTRIES.map(({ key: k, label }) => ({
    key: k,
    label,
    weight: typeof key?.[k] === "number" ? (key[k] as number) : null,
  }));
}

// ---- 小部件 ----

export function DataTag({
  children,
  tone,
  title,
}: {
  children: ReactNode;
  tone?: "gold" | "bear" | "soft" | "bull";
  title?: string;
}) {
  const badgeTone =
    tone === "gold" ? "warning" : tone === "bear" ? "success" : tone === "bull" ? "danger" : "neutral";
  return (
    <Badge tone={badgeTone} size="sm" title={title}>
      {children}
    </Badge>
  );
}

export function Metric({
  label,
  value,
  hint,
  title,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  title?: string;
}) {
  return (
    <div className="min-w-0" title={title}>
      <dt className="text-[11px] leading-4 text-ink-soft">{label}</dt>
      <dd className="num mt-0.5 text-[13.5px] font-medium leading-5">{value}</dd>
      {hint && <div className="mt-0.5 text-[11px] leading-4 text-ink-soft">{hint}</div>}
    </div>
  );
}

export function SectionBlock({
  title,
  desc,
  children,
  right,
}: {
  title: string;
  desc?: ReactNode;
  children: ReactNode;
  right?: ReactNode;
}) {
  return (
    <section className="min-w-0">
      <div className="flex flex-wrap items-end justify-between gap-2 border-b border-line pb-2">
        <div className="min-w-0">
          <h2 className="font-display text-[17px] leading-6">{title}</h2>
          {desc && <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">{desc}</p>}
        </div>
        {right}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** 模板化自动结论：只根据 API 字段生成，不含买卖建议。 */
export function generateConclusion(item: CompareItem): string {
  const m = item.metrics ?? ({} as CompareMetrics);
  const ind = item.industry?.key ?? null;
  if (item.manual || m.manual || (m.price_z == null && m.pe_pct_10y == null)) {
    return `自动估值序列不足：仅有手工 factsheet（${m.valuation_date ?? item.asof ?? "—"}）与 ETF 篮子，不能与自动指数同口径比较。`;
  }
  const bits: string[] = [];
  if (m.price_z != null) {
    const where =
      m.price_z <= -1
        ? "下沿之外"
        : m.price_z < 0
          ? "下沿区域"
          : m.price_z < 1
            ? "带内"
            : "上沿之外";
    bits.push(
      `价格 ${fmtNum(m.close)} 位于 5 年趋势带${where}（z=${fmtNum(m.price_z)}；带 ${fmtNum(
        m.price_band_low,
      )}–${fmtNum(m.price_band_high)}）`,
    );
  }
  if (m.pe_pct_10y != null) {
    bits.push(
      `PE(TTM) ${fmtNum(m.pe_ttm)}，处 10 年 ${fmtNum(m.pe_pct_10y, 1)}% 分位${
        m.pe_pct_5y != null ? `（5 年 ${fmtNum(m.pe_pct_5y, 1)}%）` : ""
      }`,
    );
  } else {
    bits.push("PE 分位样本不足");
  }
  let verdict = "";
  const z = m.price_z;
  const p10 = m.pe_pct_10y;
  if (z != null && p10 != null) {
    if (z < 0 && p10 >= 70) {
      verdict = "价格位置与估值位置背离，不能视为全面便宜；需结合盈利修正与行业结构。";
    } else if (z < 0 && p10 < 30) {
      verdict = "价格与估值同处偏低位置，仍需核对盈利质量与样本口径。";
    } else if (z >= 0 && p10 >= 70) {
      verdict = "价格与估值同处偏高位置。";
    } else if (z >= 0 && p10 < 30) {
      verdict = "价格在带内偏高、估值分位偏低，信号不一致。";
    } else {
      verdict = "价格与估值分位处于中性区间。";
    }
  }
  const structure =
    ind?.bank != null
      ? `银行权重 ${fmtNum(ind.bank, 1)}%${
          ind.energy != null ? `、能源 ${fmtNum(ind.energy, 1)}%` : ""
        }。`
      : "";
  return `${bits.join("；")}。${structure}${verdict}`;
}
