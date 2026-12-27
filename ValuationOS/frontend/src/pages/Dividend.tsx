import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { api } from "../lib/api";
import { DividendSearch } from "../components/dividend/DividendSearch";
import { RefreshStatusPanel } from "../components/dividend/OverviewCards";
import { CompareView } from "../components/dividend/ComparePanels";
import {
  FrameworkData,
  type WorkbookFocus,
} from "../components/dividend/FrameworkData";
import type {
  CompareResponse,
  DividendEtf,
  DividendIndex,
  DividendOverview,
  DividendRun,
  DividendStatus,
} from "../components/dividend/common";
import {
  DataTag,
  MANUAL_BAND,
  Metric,
  fmtNum,
  fmtPct,
  fmtYi,
  keyIndustryRows,
} from "../components/dividend/common";
import {
  useMarketTemperature,
  type DividendSeries,
} from "../lib/market";
import {
  fmtNum as tNum,
  fmtSigned as tSigned,
  toneColor,
  toneFromPercentile,
  toneFromZone,
  type Tone,
} from "../lib/tone";
import { Panel } from "../components/ui/Panel";
import { StateNumber } from "../components/ui/StateNumber";
import { ColorLegend } from "../components/ui/ColorLegend";
import { DetailsBlock } from "../components/ui/DetailsBlock";
import { Icon } from "../components/ui/Icon";
import { PriceBandChart } from "../components/charts/PriceBandChart";
import { PePercentileBar } from "../components/charts/PePercentileBar";
import { IndustryBars } from "../components/charts/IndustryBars";

const TABS = [
  { key: "overview", label: "概览" },
  { key: "compare", label: "对比" },
  { key: "framework", label: "框架与数据" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

const INDEX_NAMES: Record<string, string> = {
  "000922": "中证红利",
  H30269: "红利低波",
  "930955": "红利低波100",
  CSPSADRP: "标普中国A股红利机会",
};

function cronTimeLabel(cron?: string | null): string {
  const parts = (cron ?? "").trim().split(/\s+/);
  if (parts.length === 5 && /^\d+$/.test(parts[0]) && /^\d+$/.test(parts[1])) {
    return `${parts[1].padStart(2, "0")}:${parts[0].padStart(2, "0")}`;
  }
  return "19:30";
}

function zTone(z: number | null | undefined): Tone {
  if (z == null || !Number.isFinite(z)) return "mid";
  if (z <= -1) return "cold";
  if (z < 0) return "cool";
  if (z <= 1) return "mid";
  if (z <= 2) return "warm";
  return "hot";
}

function conclusionOf(index: DividendIndex | undefined): string {
  if (!index) return "—";
  const z = index.price_z;
  const p = index.pe_pct_10y;
  if (z == null || p == null) return "自动估值序列不足，仅手工快照可读";
  if (z < 0 && p >= 70) return "价格低于 5 年带，但 PE 分位偏高，不能视为全面便宜";
  if (z < 0 && p < 30) return "价格与估值同处偏低位置，仍需核对盈利质量与口径";
  if (z >= 0 && p >= 70) return "价格与估值同处偏高位置，注意回报来源";
  if (z >= 0 && p < 30) return "价格在带内偏高、估值分位偏低，信号不一致";
  return "价格与估值分位处于中性区间";
}

function TempTile({
  index,
  selected,
  onSelect,
}: {
  index: DividendIndex;
  selected: boolean;
  onSelect: () => void;
}) {
  const t = index.temperature;
  const manual = index.manual || !t?.available || t?.temp == null;
  const tone = manual ? null : toneFromZone(t?.zone?.state, t?.temp);
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`min-w-0 rounded-[var(--radius-panel)] border bg-panel p-3 text-left shadow-panel transition-colors ${
        selected ? "border-accent ring-1 ring-accent/35" : "border-panel-line hover:border-ink/30"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-1 gap-y-0.5">
        <span className="min-w-0 text-[12px] font-medium">
          {index.name}
          <span className="num ml-1 text-[11px] font-normal text-ink-soft">{index.code}</span>
        </span>
        {selected && <span className="shrink-0 text-[11px] text-accent">主卡</span>}
      </div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-1.5">
        {manual ? (
          <span className="text-[20px] font-bold leading-none text-muted">—</span>
        ) : (
          <StateNumber value={t?.temp} size="md" tone={tone ?? "muted"} digits={1} />
        )}
        <span className="text-[11px] text-ink-soft">{manual ? "手工/未验证" : "温度"}</span>
        {!manual && <span className="text-[11px] text-ink-soft">· {t?.zone?.label ?? "—"}</span>}
      </div>
      {!manual && (
        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-panel-line/60">
          <div
            className="gain-fill h-full rounded-full"
            style={{
              width: `${Math.max(0, Math.min(100, t?.temp ?? 0))}%`,
              backgroundColor: toneColor(tone ?? "mid"),
            }}
          />
        </div>
      )}
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[11px] text-ink-soft">
        <span>
          PE 10y 分位{" "}
          <b className="num" style={{ color: index.pe_pct_10y == null ? undefined : toneColor(toneFromPercentile(index.pe_pct_10y)) }}>
            {fmtPct(index.pe_pct_10y, 1)}
          </b>
        </span>
        {index.code === "H30269" && index.methodology_effective ? (
          <span
            className="rounded border border-warning/50 bg-warning/5 px-1 text-[11px] text-warning"
            title={`${index.methodology_version ?? "新编制"} · ${index.methodology_effective} 生效；当前权重日 ${index.weight_asof ?? "—"} 仍为旧编制/旧样本`}
          >
            12-14 编制切换
          </span>
        ) : (
          <span className="num">{index.asof}</span>
        )}
      </div>
    </button>
  );
}

function ReturnBars({
  rows,
}: {
  rows: { label: string; value: number | null | undefined }[];
}) {
  const maxAbs = Math.max(
    1,
    ...rows.map((r) => (r.value != null && Number.isFinite(r.value) ? Math.abs(r.value) : 0)),
  );
  return (
    <div className="space-y-1.5">
      {rows.map((r) => {
        const has = r.value != null && Number.isFinite(r.value);
        const up = (r.value ?? 0) >= 0;
        const w = has ? (Math.abs(r.value as number) / maxAbs) * 100 : 0;
        const color = has ? (up ? "var(--color-up)" : "var(--color-down)") : "var(--color-muted)";
        return (
          <div key={r.label} className="grid grid-cols-[38px_minmax(0,1fr)_62px] items-center gap-2">
            <span className="text-[11px] text-ink-soft">{r.label}</span>
            <span className="relative block h-2 overflow-hidden rounded-full bg-panel-line/60">
              <span
                className="gain-fill absolute inset-y-0 left-0 rounded-full"
                style={{ width: `${w}%`, backgroundColor: color }}
              />
            </span>
            <span className="num text-right text-[11px] font-medium" style={{ color }}>
              {has ? `${up ? "+" : ""}${fmtNum(r.value, 1)}%` : "—"}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function PriceRulerCard({ index }: { index: DividendIndex }) {
  const z = index.price_z;
  const lo = index.price_band_low;
  const hi = index.price_band_high;
  const base = index.price_baseline;
  const close = index.close;
  const pos =
    lo != null && hi != null && hi > lo && close != null
      ? Math.max(0, Math.min(100, ((close - lo) / (hi - lo)) * 100))
      : null;
  const basePos =
    lo != null && hi != null && hi > lo && base != null
      ? Math.max(0, Math.min(100, ((base - lo) / (hi - lo)) * 100))
      : null;
  return (
    <div className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-4 shadow-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[13px] font-medium">① 价格趋势带（5 年）</h3>
        <span className="num text-[11px] text-ink-soft">{index.asof}</span>
      </div>
      {lo != null && hi != null ? (
        <>
          <div className="relative mt-3 h-3 overflow-hidden rounded-full border border-panel-line bg-panel-soft">
            <span className="absolute inset-y-0 left-0 w-full bg-[repeating-linear-gradient(90deg,transparent,transparent_23px,var(--color-panel-line)_23px,var(--color-panel-line)_24px)] opacity-70" />
            {basePos != null && (
              <span
                className="absolute -top-0.5 h-[calc(100%+4px)] w-px bg-ink-soft"
                style={{ left: `${basePos}%` }}
                title="5 年 log 趋势基线"
              />
            )}
            {pos != null && (
              <span
                className="absolute -top-0.5 h-[calc(100%+4px)] w-[3px] rounded-full"
                style={{ left: `calc(${pos}% - 1.5px)`, backgroundColor: "var(--color-accent)" }}
                title={`当前收盘 ${fmtNum(close)}`}
              />
            )}
          </div>
          <div className="mt-1.5 flex justify-between gap-2 text-[11px] text-ink-soft">
            <span>
              下限 <span className="num text-ink">{fmtNum(lo)}</span>
            </span>
            <span>
              基线 <span className="num text-ink">{fmtNum(base)}</span>
            </span>
            <span>
              上限 <span className="num text-ink">{fmtNum(hi)}</span>
            </span>
          </div>
          <p className="mt-1 text-[11px]">
            当前 <span className="num font-medium">{fmtNum(close)}</span> · z ={" "}
            <span className="num font-medium" style={{ color: toneColor(zTone(z)) }}>
              {fmtNum(z)}
            </span>{" "}
            <span className="text-ink-soft">{z == null ? "" : z < 0 ? "低于基线" : "高于基线"}</span>
          </p>
        </>
      ) : (
        <p className="mt-2 rounded border border-warning/50 bg-warning/5 px-2.5 py-2 text-[11.5px] leading-5 text-warning">
          无自动趋势带（手工 factsheet 或样本不足），不画自动尺子。
        </p>
      )}
    </div>
  );
}

function ManualBandCard({ close }: { close: number | null | undefined }) {
  const lo = 5200;
  const hi = 6600;
  const pos = (v: number) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
  const bottomStart = pos(MANUAL_BAND.bottom[0]);
  const bottomEnd = pos(MANUAL_BAND.bottom[1]);
  const topStart = pos(MANUAL_BAND.top[0]);
  const topEnd = pos(MANUAL_BAND.top[1]);
  return (
    <div className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-4 shadow-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[13px] font-medium">③ 工作簿手工盈利修正带</h3>
        <span className="rounded border border-warning/50 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning">
          手工快照 · 非自动刷新
        </span>
      </div>
      <div className="relative mt-3 h-3 overflow-hidden rounded-full border border-panel-line bg-panel-soft">
        <span
          className="absolute inset-y-0 bg-[color:var(--color-state-cool)] opacity-25"
          style={{ left: `${bottomStart}%`, width: `${bottomEnd - bottomStart}%` }}
          title="模型底部区间"
        />
        <span
          className="absolute inset-y-0 bg-[color:var(--color-state-hot)] opacity-20"
          style={{ left: `${topStart}%`, width: `${topEnd - topStart}%` }}
          title="模型顶部区间"
        />
        {close != null && (
          <span
            className="absolute -top-0.5 h-[calc(100%+4px)] w-[3px] rounded-full bg-ink"
            style={{ left: `calc(${pos(close)}% - 1.5px)` }}
            title={`当前收盘 ${fmtNum(close)}`}
          />
        )}
      </div>
      <div className="mt-1.5 grid grid-cols-2 gap-2 text-[11px] leading-5">
        <span>
          底部{" "}
          <span className="num font-medium">
            {MANUAL_BAND.bottom[0].toLocaleString("zh-CN")}–{MANUAL_BAND.bottom[1].toLocaleString("zh-CN")}
          </span>
        </span>
        <span className="text-right">
          顶部{" "}
          <span className="num font-medium">
            {MANUAL_BAND.top[0].toLocaleString("zh-CN")}–{MANUAL_BAND.top[1].toLocaleString("zh-CN")}
          </span>
        </span>
      </div>
      <p className="mt-1 text-[11px] leading-4 text-ink-soft">
        手工快照 {MANUAL_BAND.asof} · 来源 {MANUAL_BAND.source}；{MANUAL_BAND.note}
      </p>
    </div>
  );
}

function etfFee(etf: DividendEtf): { text: string; verified: boolean } {
  if (etf.fee_manage != null && etf.fee_custody != null) {
    return { text: `${fmtNum(etf.fee_manage)}% + ${fmtNum(etf.fee_custody)}%`, verified: true };
  }
  if (etf.fee_manage != null) {
    return { text: `${fmtNum(etf.fee_manage)}%`, verified: true };
  }
  return { text: "待核", verified: false };
}

function EtfCompactTable({
  etfs,
  indexNameByCode,
}: {
  etfs: DividendEtf[];
  indexNameByCode: Record<string, string>;
}) {
  const maxAum = Math.max(1, ...etfs.map((e) => (e.aum_est != null ? e.aum_est / 1e8 : 0)));
  return (
    <div className="overflow-x-auto">
      <table className="ledger-table w-full min-w-[720px]">
        <thead>
          <tr>
            <th>名称 / 代码</th>
            <th>跟踪指数</th>
            <th className="min-w-[190px] text-right">估算规模（份额×收盘价）</th>
            <th className="text-right">综合费率</th>
            <th className="text-right">PCF</th>
            <th>状态 / 说明</th>
          </tr>
        </thead>
        <tbody>
          {etfs.map((e) => {
            const fee = etfFee(e);
            const aumYi = e.aum_est != null ? e.aum_est / 1e8 : null;
            return (
              <tr key={e.code} id={`div-etf-${e.code}`}>
                <td>
                  <span className="font-medium">{e.name}</span>
                  <span className="num ml-1.5 text-[11px] text-ink-soft">{e.code}</span>
                </td>
                <td className="text-[11px] text-ink-soft">
                  {e.index_code}
                  {indexNameByCode[e.index_code] ? ` · ${indexNameByCode[e.index_code]}` : ""}
                </td>
                <td>
                  <div className="flex items-center justify-end gap-2">
                    <span className="relative block h-2 w-24 overflow-hidden rounded-full bg-panel-line/60">
                      <span
                        className="absolute inset-y-0 left-0 rounded-full bg-[color:var(--color-accent)] opacity-70"
                        style={{ width: `${aumYi != null ? (aumYi / maxAum) * 100 : 0}%` }}
                      />
                    </span>
                    <span className="num text-[11.5px]">{aumYi != null ? `${fmtNum(aumYi, 1)} 亿` : "—"}</span>
                  </div>
                </td>
                <td className="whitespace-nowrap text-right text-[11.5px]">
                  {fee.text}
                  {fee.verified && <span className="ml-1 text-[11px] text-success">已核</span>}
                </td>
                <td className="num text-right text-[11px]">{e.pcf_date ?? "待披露"}</td>
                <td className="text-[11px]">
                  {e.stale ? (
                    <span className="text-warning" title={e.stale_reason ?? undefined}>
                      份额源待核 · 沿用上一快照
                    </span>
                  ) : (
                    <span className="text-success">已核</span>
                  )}
                  {e.fee_note && <span className="block text-ink-soft">{e.fee_note}</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-[11px] leading-4 text-ink-soft">
        规模为份额 × 收盘价估算，不是基金净资产；ETF 份额源待核不影响指数价格/PE/温度（指数数据独立）。
      </p>
    </div>
  );
}

export default function Dividend() {
  const [params, setParams] = useSearchParams();
  const rawTab = params.get("tab");
  const tab: TabKey = TABS.some((t) => t.key === rawTab) ? (rawTab as TabKey) : "overview";

  const [compareCodes, setCompareCodes] = useState<string[]>(["000922", "H30269"]);
  const [notice, setNotice] = useState<string | null>(null);
  const [workbookFocus, setWorkbookFocus] = useState<WorkbookFocus>(null);
  const [selectedCode, setSelectedCode] = useState("000922");

  const overview = useQuery({
    queryKey: ["dividend-overview"],
    queryFn: () => api<DividendOverview>("/dividend/overview"),
    retry: 0,
  });
  const status = useQuery({
    queryKey: ["dividend-status"],
    queryFn: () => api<DividendStatus>("/dividend/refresh/status"),
    retry: 0,
    refetchInterval: 60000,
  });
  const compare = useQuery({
    queryKey: ["dividend-compare", compareCodes.join(",")],
    queryFn: () =>
      api<CompareResponse>(`/dividend/compare?codes=${encodeURIComponent(compareCodes.join(","))}`),
    enabled: tab === "compare" && compareCodes.length > 0,
    retry: 0,
  });
  const runs = useQuery({
    queryKey: ["dividend-runs"],
    queryFn: () => api<{ items: DividendRun[] }>("/dividend/runs?limit=8"),
    enabled: tab === "framework",
    retry: 0,
  });
  const market = useMarketTemperature();

  const indices = useMemo(() => {
    const order = ["000922", "H30269", "930955", "CSPSADRP"];
    return [...(overview.data?.indices ?? [])].sort(
      (a, b) => order.indexOf(a.code) - order.indexOf(b.code),
    );
  }, [overview.data]);

  const selectedIndex =
    indices.find((i) => i.code === selectedCode) ?? indices[0] ?? undefined;
  const isManualSelected = !!selectedIndex && (selectedIndex.manual || selectedCode === "CSPSADRP");

  const series = useQuery({
    queryKey: ["div-series", selectedIndex?.code],
    queryFn: () =>
      api<DividendSeries>(`/dividend/index/${selectedIndex!.code}/series?days=1825&points=260`),
    enabled: tab === "overview" && !!selectedIndex && !isManualSelected,
    retry: 0,
  });
  const singleCompare = useQuery({
    queryKey: ["dividend-compare-one", selectedIndex?.code],
    queryFn: () =>
      api<CompareResponse>(`/dividend/compare?codes=${encodeURIComponent(selectedIndex!.code)}`),
    enabled: tab === "overview" && !!selectedIndex,
    retry: 0,
  });

  const indexNameByCode = useMemo(() => {
    const map: Record<string, string> = { ...INDEX_NAMES };
    for (const it of overview.data?.indices ?? []) map[it.code] = it.name;
    return map;
  }, [overview.data]);

  const etfs = overview.data?.etfs ?? [];
  const compareItems = compare.data?.items ?? [];
  const etfStale = etfs.some((e) => e.stale);

  function setTab(next: TabKey) {
    const p = new URLSearchParams(params);
    p.set("tab", next);
    setParams(p, { replace: true });
  }

  function addCompare(code: string) {
    if (compareCodes.includes(code)) {
      setTab("compare");
      return;
    }
    if (compareCodes.length >= 4) {
      setNotice("对比最多同时选择 4 个指数，请先移除一个。");
      return;
    }
    setNotice(null);
    setCompareCodes((prev) => [...prev, code]);
    setTab("compare");
  }

  function toggleCompare(code: string) {
    setNotice(null);
    setCompareCodes((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : prev.length >= 4 ? prev : [...prev, code],
    );
    if (!compareCodes.includes(code) && compareCodes.length >= 4) {
      setNotice("对比最多同时选择 4 个指数，请先移除一个。");
    }
  }

  function pickEtf(code: string) {
    setTab("overview");
    window.setTimeout(() => {
      document.getElementById(`div-etf-${code}`)?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    }, 80);
  }

  function openManualBandWorkbook() {
    setWorkbookFocus({ name: MANUAL_BAND.source, sheet: "结论", token: Date.now() });
    setTab("framework");
  }

  const singleItem = singleCompare.data?.items?.[0];
  const industry = singleItem?.industry;
  const keyRows = keyIndustryRows(selectedIndex?.key_industries).map((r) => ({
    label: r.label,
    weight: r.weight,
  }));
  const level1 = [...(industry?.level1 ?? [])].sort((a, b) => b.weight - a.weight);

  const temp = selectedIndex?.temperature;
  const tempTone = toneFromZone(temp?.zone?.state, temp?.temp);
  const z = selectedIndex?.price_z;

  const close = selectedIndex?.close;
  const band = series.data?.band ?? {
    baseline: selectedIndex?.price_baseline ?? null,
    low: selectedIndex?.price_band_low ?? null,
    high: selectedIndex?.price_band_high ?? null,
    z: selectedIndex?.price_z ?? null,
  };

  return (
    <div>
      <PageHeader
        seal="息"
        title="红利专区"
        sub="4 个指数 · 三把尺子 · 1 个温度：价格带、PE 分位、手工带分开看。"
        right={
          <div className="flex flex-wrap items-center gap-2">
            <DataTag tone="soft">
              数据日 <span className="num">{overview.data?.asof ?? "—"}</span>
            </DataTag>
            <DataTag tone={status.data?.scheduler_running ? "bear" : "gold"}>
              自动 {cronTimeLabel(status.data?.cron)}
              {status.data?.running ? " · 刷新中" : ""}
            </DataTag>
            {etfStale && (
              <DataTag tone="gold" title="ETF 份额源问题；指数价格/PE/温度独立，不受影响">
                ETF 份额源待核
              </DataTag>
            )}
          </div>
        }
      />

      <div className="mb-4">
        <DividendSearch onPickIndex={addCompare} onPickEtf={pickEtf} selectedCodes={compareCodes} />
      </div>

      <div className="mb-4 flex flex-wrap gap-1 border-b border-line">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            aria-selected={tab === t.key}
            data-dividend-tab={t.key}
            className={`relative px-4 py-2 text-[13.5px] transition-colors ${
              tab === t.key ? "font-medium text-ink" : "text-ink-soft hover:text-ink"
            }`}
          >
            {t.label}
            {tab === t.key && <span className="absolute inset-x-0 bottom-[-1px] h-[2px] bg-gold" />}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="space-y-4">
          {overview.isError && (
            <div className="rounded border border-danger/40 bg-danger/5 px-3 py-2.5 text-[12.5px] text-danger">
              红利概览不可用：请确认后端在线并已完成数据刷新。
            </div>
          )}

          <section>
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                <h2 className="text-[13.5px] font-medium">红利温度</h2>
                <span className="text-[11px] text-ink-soft">
                  同一五因子尺子 · 参考 HS300 {tNum(market.data?.temp, 1)}（{market.data?.as_of ?? "—"}）
                </span>
              </div>
              <span className="text-[11px] text-ink-soft">点击切换下方主卡；标普为手工/未验证</span>
            </div>
            {overview.isLoading ? (
              <div className="grid grid-cols-4 gap-3 max-[900px]:grid-cols-2 max-[520px]:grid-cols-1">
                {[...Array(4)].map((_, i) => (
                  <Skeleton key={i} className="h-[96px]" />
                ))}
              </div>
            ) : (
              <div className="grid grid-cols-4 gap-3 max-[900px]:grid-cols-2 max-[520px]:grid-cols-1">
                {indices.map((it) => (
                  <TempTile
                    key={it.code}
                    index={it}
                    selected={selectedIndex?.code === it.code}
                    onSelect={() => setSelectedCode(it.code)}
                  />
                ))}
              </div>
            )}
            <ColorLegend className="mt-2" />
          </section>

          {overview.isLoading ? (
            <Skeleton className="h-[380px] w-full" />
          ) : selectedIndex ? (
            <>
              <div className="grid min-w-0 grid-cols-12 gap-4 max-[900px]:grid-cols-1">
                <Panel
                  className="col-span-7 flex flex-col max-[900px]:col-span-1"
                  title={
                    <span className="flex flex-wrap items-baseline gap-x-2">
                      {selectedIndex.name}
                      <span className="num text-[11px] font-normal text-ink-soft">{selectedIndex.code}</span>
                      {isManualSelected && <DataTag tone="gold">手工/未验证</DataTag>}
                    </span>
                  }
                  sub={`${selectedIndex.publisher ?? "—"} · 数据日 ${selectedIndex.asof ?? "—"}${
                    selectedIndex.weight_asof ? ` · 权重日 ${selectedIndex.weight_asof}` : ""
                  }`}
                  action={
                    <button
                      type="button"
                      onClick={() => addCompare(selectedIndex.code)}
                      className="btn btn-outline btn-sm inline-flex items-center gap-0.5 text-accent"
                    >
                      加入对比
                      <Icon name="chevron-right" size={12} />
                    </button>
                  }
                >
                  <div className="grid grid-cols-3 gap-x-3 gap-y-2">
                    <Metric
                      label="收盘"
                      value={
                        close != null ? (
                          <StateNumber value={close} size="md" tone="ink" digits={2} />
                        ) : (
                          <span className="text-muted">—</span>
                        )
                      }
                      hint={selectedIndex.asof ? `数据日 ${selectedIndex.asof}` : undefined}
                    />
                    <Metric
                      label="PE(TTM)"
                      value={<StateNumber value={selectedIndex.pe_ttm} size="md" tone="ink" digits={2} />}
                      hint={isManualSelected ? "手工 factsheet" : "中证指数滚动 PE"}
                    />
                    <Metric
                      label="股息率 DY1"
                      value={
                        <StateNumber
                          value={selectedIndex.dy1}
                          size="md"
                          tone="ink"
                          digits={2}
                          unit="%"
                        />
                      }
                      hint={selectedIndex.dy2 != null ? `DY2 ${fmtPct(selectedIndex.dy2)}` : undefined}
                    />
                  </div>
                  <div className="mt-2 min-w-0 flex-1">
                    {isManualSelected ? (
                      <div className="flex h-[210px] flex-col items-center justify-center gap-1 rounded-md border border-dashed border-warning/50 bg-warning/5 px-4 text-center text-[11.5px] leading-5 text-warning">
                        <span className="font-medium">手工 factsheet · 无自动价格序列</span>
                        <span className="text-ink-soft">
                          {selectedIndex.stale_reason ?? "不画自动图，不写 0"}
                        </span>
                      </div>
                    ) : series.isLoading ? (
                      <Skeleton className="h-[230px] w-full" />
                    ) : series.isError || !series.data?.available || (series.data?.close?.length ?? 0) < 2 ? (
                      <div className="flex h-[200px] flex-col items-center justify-center gap-1 rounded-md border border-dashed border-warning/50 bg-warning/5 px-4 text-center text-[11.5px] text-warning">
                        <span>价格序列暂不可用（待刷新/未验证）</span>
                        <span className="text-ink-soft">不画自动图，不写 0</span>
                      </div>
                    ) : (
                      <PriceBandChart
                        dates={series.data.dates}
                        close={series.data.close}
                        band={band}
                        height={238}
                        className="chart-shell"
                      />
                    )}
                  </div>
                  <p className="mt-2 border-t border-panel-line/60 pt-2 text-[11px] leading-4 text-ink-soft">
                    价格为指数收盘（非全收益）；趋势带为 5 年 log 基线 ±1σ 快照
                    {band?.baseline != null ? `（基线 ${fmtNum(band.baseline)}）` : ""}。历史数据标注，不构成投资建议。
                  </p>
                </Panel>

                <Panel
                  className="col-span-5 flex flex-col max-[900px]:col-span-1"
                  title="估值与回报"
                  sub={isManualSelected ? `手工快照 ${selectedIndex.valuation_date ?? "—"}` : `数据日 ${selectedIndex.asof}`}
                >
                  {isManualSelected ? (
                    <div className="space-y-2 text-[12px] leading-5">
                      <p className="rounded border border-warning/50 bg-warning/5 px-3 py-2 text-warning">
                        <b>手工 factsheet：</b>
                        来自 S&P factsheet（{selectedIndex.valuation_date ?? selectedIndex.asof ?? "—"}），非当前自动值；
                        无自动 PE 分位 / 趋势带 / 温度，不参与自动对比结论。
                      </p>
                      <div className="grid grid-cols-2 gap-2">
                        <Metric label="PE(TTM)" value={fmtNum(selectedIndex.pe_ttm)} hint="手工" />
                        <Metric label="股息率 DY1" value={fmtPct(selectedIndex.dy1)} hint="手工" />
                      </div>
                      <p className="text-[11px] text-ink-soft">{selectedIndex.stale_reason ?? ""}</p>
                    </div>
                  ) : (
                    <>
                      <div className="flex flex-wrap items-end justify-between gap-2">
                        <div className="flex items-baseline gap-1.5">
                          <StateNumber value={temp?.temp} size="md" tone={tempTone} digits={1} />
                          <span className="text-[11px] text-ink-soft">温度</span>
                          <span
                            className="rounded border px-1.5 py-0.5 text-[11px]"
                            style={{ color: toneColor(tempTone), borderColor: toneColor(tempTone) }}
                          >
                            {temp?.zone?.label ?? "—"}
                          </span>
                        </div>
                        <span className="text-[11px] text-ink-soft">同一五因子尺子（10 年 PE 分位）</span>
                      </div>
                      <div className="mt-2 space-y-2">
                        <PePercentileBar label="5 年" value={selectedIndex.pe_pct_5y} showScale />
                        <PePercentileBar label="10 年" value={selectedIndex.pe_pct_10y} />
                      </div>
                      <div className="mt-3 border-t border-panel-line/60 pt-2">
                        <div className="mb-1 flex items-center justify-between text-[11px] text-ink-soft">
                          <span>总回报（总收益指数口径）</span>
                          <span>1 / 3 / 5 年</span>
                        </div>
                        <ReturnBars
                          rows={[
                            { label: "1 年", value: selectedIndex.tr_1y },
                            { label: "3 年", value: selectedIndex.tr_3y },
                            { label: "5 年", value: selectedIndex.tr_5y },
                          ]}
                        />
                      </div>
                      <div className="mt-3 flex flex-wrap items-baseline justify-between gap-2 border-t border-panel-line/60 pt-2 text-[11.5px]">
                        <span className="text-ink-soft">
                          5 年价格 z{" "}
                          <b className="num" style={{ color: toneColor(zTone(z)) }}>
                            {fmtNum(z)}
                          </b>
                          <span className="ml-1 text-[11px]">
                            {z == null ? "" : z < 0 ? "低于基线" : "高于基线"}
                          </span>
                        </span>
                        <span className="text-ink-soft">
                          PE <b className="num text-ink">{fmtNum(selectedIndex.pe_ttm)}</b>
                        </span>
                      </div>
                      <p className="mt-2 border-l-2 border-gold bg-panel-soft px-2.5 py-1.5 text-[11.5px] leading-5">
                        {conclusionOf(selectedIndex)}
                        <span className="text-ink-soft">（仅依据字段生成，非投资建议）</span>
                      </p>
                    </>
                  )}
                </Panel>
              </div>

              {!isManualSelected && (
                <div className="grid gap-4 min-[900px]:grid-cols-3">
                  <PriceRulerCard index={selectedIndex} />
                  <div className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-4 shadow-panel">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <h3 className="text-[13px] font-medium">② PE 分位带</h3>
                      <span className="num text-[11px] text-ink-soft">
                        PE(TTM) {fmtNum(selectedIndex.pe_ttm)}
                      </span>
                    </div>
                    <div className="mt-3 space-y-2">
                      <PePercentileBar label="5 年" value={selectedIndex.pe_pct_5y} showScale />
                      <PePercentileBar label="10 年" value={selectedIndex.pe_pct_10y} />
                    </div>
                    <p className="mt-2 text-[11px] leading-4 text-ink-soft">
                      0–100 分位游标；20/80 分区底色。分位 &gt;80 标 hot 红。股息率 DY1{" "}
                      {fmtPct(selectedIndex.dy1)}（D/P1 口径）仅作快照，无历史分位。
                    </p>
                  </div>
                  {selectedIndex.code === MANUAL_BAND.code ? (
                    <ManualBandCard close={selectedIndex.close} />
                  ) : (
                    <div className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-4 shadow-panel">
                      <h3 className="text-[13px] font-medium text-ink-soft">③ 工作簿手工盈利修正带</h3>
                      <p className="mt-2 text-[11.5px] leading-5 text-ink-soft">
                        仅中证红利（000922）提供工作簿手工快照；其他指数不展示，避免伪装成自动估算。
                      </p>
                      <button
                        type="button"
                        onClick={openManualBandWorkbook}
                        className="btn btn-outline btn-sm mt-2 inline-flex items-center gap-0.5 text-accent"
                      >
                        打开工作簿（框架与数据）
                        <Icon name="chevron-right" size={12} />
                      </button>
                    </div>
                  )}
                </div>
              )}

              <Panel
                title="行业占比"
                  sub={`权重日 ${industry?.asof ?? selectedIndex.industry_asof ?? "—"} · 覆盖率 ${
                    industry?.coverage != null ? `${fmtNum(industry.coverage * 100, 1)}%` : "—"
                  } · 来源：${industry?.source ?? selectedIndex.industry_source ?? "—"}`}
                >
                  <IndustryBars rows={keyRows} className="chart-shell" />
                  {level1.length > 0 && (
                    <DetailsBlock title="展开全部一级行业" summary={`${level1.length} 个行业`} className="mt-3">
                      <IndustryBars
                        rows={level1.map((r) => ({ label: r.industry, weight: r.weight }))}
                        scale={Math.max(40, Math.ceil((level1[0]?.weight ?? 0) / 10) * 10)}
                      />
                    </DetailsBlock>
                  )}
                {isManualSelected && (
                  <p className="mt-2 text-[11px] leading-4 text-ink-soft">
                    标普行业来自交易所 PCF 篮子（腾讯行情估算市值占比），非官方 CICS。
                  </p>
                )}
              </Panel>

              <Panel
                title={`核心 ETF · ${etfs.length}`}
                sub="估算规模 = 份额 × 收盘价，不是基金净资产；ETF 份额源待核，指数温度不受影响"
              >
                <EtfCompactTable etfs={etfs} indexNameByCode={indexNameByCode} />
              </Panel>

              <DetailsBlock
                title="刷新状态与来源"
                summary={`数据日 ${overview.data?.asof ?? "—"} · 上次刷新 ${
                  status.data?.last_run?.status ?? overview.data?.last_run?.status ?? "—"
                }`}
              >
                <RefreshStatusPanel overview={overview.data} status={status.data} />
                <div className="mt-2 space-y-1 text-[11px] leading-4">
                  {indices.map((it) => (
                    <p key={it.code}>
                      <b className="text-ink">
                        {it.name}（{it.code}）
                      </b>
                      ：{it.source ?? "—"}
                      {it.manual ? " · 手工 factsheet，不参与自动分位/趋势带" : ""}
                      {it.stale_reason ? ` · ${it.stale_reason}` : ""}
                    </p>
                  ))}
                  <p>
                    ETF 顶层 stale 为 ETF 份额源问题（本次刷新未取得上交所份额，沿用上一快照）；指数价格/PE/温度按单指数
                    stale 标注，不受影响。
                  </p>
                  <p>所有数字随 API 快照标注数据日/来源；缺失显示“—/未验证”，不写 0。历史数据标注，不构成投资建议。</p>
                </div>
              </DetailsBlock>
            </>
          ) : null}

          <p className="border-t border-line pt-3 text-[11px] leading-5 text-ink-soft">
            手工数据不参与自动分位与趋势带；H30269 编制 2026-12-14 生效，权重日仍为旧编制/旧样本，对比时需留意。
          </p>
        </div>
      )}

      {tab === "compare" && (
        <div className="space-y-5">
          <div className="rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[12px] text-ink-soft">
                选择指数（最多 4 个，默认中证红利 + 红利低波）
              </span>
              <span className="text-[11px] text-ink-soft">{compareCodes.length}/4</span>
            </div>
            <div className="mt-2 flex flex-wrap gap-2">
              {["000922", "H30269", "930955", "CSPSADRP"].map((code) => {
                const on = compareCodes.includes(code);
                return (
                  <button
                    key={code}
                    type="button"
                    onClick={() => toggleCompare(code)}
                    aria-pressed={on}
                    className="chip"
                  >
                    {on && <Icon name="check" size={12} />}
                    {indexNameByCode[code] ?? code}
                    <span className="num chip-count ml-1 text-[11px]">{code}</span>
                  </button>
                );
              })}
            </div>
            {notice && <p className="mt-2 text-[11.5px] text-warning">{notice}</p>}
          </div>

          {compareCodes.length === 0 && (
            <EmptyState title="请选择至少一个指数" hint="从上方选择 1–4 个核心红利指数进行编制、行业与估值对比。" />
          )}
          {compare.isLoading && compareCodes.length > 0 && (
            <div className="space-y-3">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-[320px] w-full" />
              <Skeleton className="h-[220px] w-full" />
            </div>
          )}
          {compare.isError && (
            <div className="rounded border border-danger/40 bg-danger/5 px-3 py-2.5 text-[12.5px] text-danger">
              对比数据不可用：{String(compare.error)}
            </div>
          )}
          {compareItems.length > 0 && (
            <CompareView items={compareItems} onOpenWorkbook={openManualBandWorkbook} />
          )}
        </div>
      )}

      {tab === "framework" && (
        <FrameworkData
          overview={overview.data}
          status={status.data}
          runs={runs.data?.items}
          focus={workbookFocus}
        />
      )}
    </div>
  );
}
