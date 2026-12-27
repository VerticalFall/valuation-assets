import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { toneColor, toneFromPercentile } from "../../lib/tone";
import { DetailsBlock } from "../ui/DetailsBlock";
import type { CompareItem, DividendEtf, EtfDetail } from "./common";
import {
  DataTag,
  MANUAL_BAND,
  fmtDateTime,
  fmtNum,
  fmtPct,
  fmtYi,
  generateConclusion,
  keyIndustryRows,
  SectionBlock,
} from "./common";

// ---------------------------------------------------------------------------
// 自动行业结论（仅根据字段生成）
// ---------------------------------------------------------------------------

function CompareHeadline({ items }: { items: CompareItem[] }) {
  const withBank = items.filter((i) => i.industry?.key?.bank != null);
  const withConsumer = items.filter((i) => i.industry?.key?.consumer != null);
  const sentences: string[] = [];
  if (withBank.length >= 2) {
    const sorted = [...withBank].sort(
      (a, b) => (b.industry?.key?.bank ?? 0) - (a.industry?.key?.bank ?? 0),
    );
    const hi = sorted[0];
    const lo = sorted[sorted.length - 1];
    const diff = (hi.industry?.key?.bank ?? 0) - (lo.industry?.key?.bank ?? 0);
    if (diff >= 5) {
      sentences.push(
        `${hi.name}（${hi.code}）银行占比 ${fmtNum(hi.industry?.key?.bank, 1)}%，${lo.name} 为 ${fmtNum(
          lo.industry?.key?.bank,
          1,
        )}%——“红利”指数的行业暴露并不相同。`,
      );
    }
  }
  if (withConsumer.length >= 2) {
    const sorted = [...withConsumer].sort(
      (a, b) => (b.industry?.key?.consumer ?? 0) - (a.industry?.key?.consumer ?? 0),
    );
    const hi = sorted[0];
    const lo = sorted[sorted.length - 1];
    const diff = (hi.industry?.key?.consumer ?? 0) - (lo.industry?.key?.consumer ?? 0);
    if (diff >= 8) {
      sentences.push(
        `大消费占比：${hi.name} ${fmtNum(hi.industry?.key?.consumer, 1)}%，${
          lo.name
        } ${fmtNum(lo.industry?.key?.consumer, 1)}%。`,
      );
    }
  }
  if (sentences.length === 0) return null;
  return (
    <div className="border border-line bg-note px-3 py-2.5 text-[12px] leading-6">
      <span className="mr-1 font-medium text-gold">行业结构提示</span>
      {sentences.join(" ")}
      <span className="ml-1 text-ink-soft">（仅依据 API 字段生成，非投资建议。）</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 编制差异
// ---------------------------------------------------------------------------

const METHOD_ROWS: {
  label: string;
  value: (it: CompareItem) => React.ReactNode;
  wide?: boolean;
}[] = [
  { label: "发布方", value: (it) => it.publisher || "—" },
  { label: "基日", value: (it) => it.base_date || "—" },
  { label: "发布日", value: (it) => it.launch_date || "—" },
  { label: "样本数", value: (it) => (it.sample_size != null ? `${it.sample_size} 只` : "—") },
  { label: "选样方法", value: (it) => it.methodology?.summary || "—", wide: true },
  { label: "加权方式", value: (it) => it.methodology?.weighting || "—" },
  { label: "行业/权重约束", value: (it) => it.methodology?.constraints || "—", wide: true },
  { label: "调样频率", value: (it) => it.methodology?.rebalance || "—" },
  {
    label: "编制版本",
    value: (it) => (
      <span className={it.methodology?.warning ? "text-warning" : undefined}>
        {it.methodology?.version || "—"}
        {it.methodology?.effective ? `（${it.methodology.effective} 生效）` : ""}
      </span>
    ),
  },
  { label: "权重日", value: (it) => it.metrics?.weight_asof || "—" },
  { label: "数据日", value: (it) => it.asof || it.metrics?.asof || "—" },
];

function MethodologySection({ items }: { items: CompareItem[] }) {
  const warnings = items.filter((it) => it.methodology?.warning);
  return (
    <div>
      {warnings.length > 0 && (
        <div className="mb-3 space-y-2">
          {warnings.map((it) => (
            <p
              key={it.code}
              className="border border-warning/50 bg-warning/5 px-3 py-2 text-[11.5px] leading-5 text-warning"
            >
              <b>{it.name}（{it.code}）编制切换警告：</b>
              {it.methodology.warning}
            </p>
          ))}
        </div>
      )}

      {/* 桌面：差异表 */}
      <div className="hidden overflow-x-auto rounded-[var(--radius-panel)] border border-panel-line bg-panel shadow-panel min-[900px]:block">
        <table className="ledger-table w-full min-w-[720px]">
          <thead>
            <tr className="bg-paper-deep/60 text-left">
              <th className="w-[118px] border-b border-line px-3 py-2 font-medium text-ink-soft">
                编制维度
              </th>
              {items.map((it) => (
                <th key={it.code} className="border-b border-line px-3 py-2">
                  <span className="font-display text-[13px]">{it.name}</span>
                  <span className="num ml-1.5 text-[11px] font-normal text-ink-soft">{it.code}</span>
                  {it.manual && (
                    <span className="ml-1.5 align-middle">
                      <DataTag tone="gold">手工</DataTag>
                    </span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {METHOD_ROWS.map((row) => (
              <tr key={row.label} className="border-b border-line/60 align-top last:border-b-0">
                <th className="bg-paper-deep/25 px-3 py-2 text-left font-medium text-ink-soft">
                  {row.label}
                </th>
                {items.map((it) => (
                  <td
                    key={it.code}
                    className={`px-3 py-2 leading-5 ${row.wide ? "min-w-[200px]" : ""}`}
                  >
                    {row.value(it)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 移动：按指数分卡 */}
      <div className="grid gap-3 min-[900px]:hidden">
        {items.map((it) => (
          <div key={it.code} className="rounded-[var(--radius-control)] border border-panel-line bg-panel p-3.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-display text-[14px]">
                {it.name} <span className="num text-[11px] text-ink-soft">{it.code}</span>
              </h3>
              {it.manual && <DataTag tone="gold">手工</DataTag>}
            </div>
            {it.methodology?.warning && (
              <p className="mt-2 border border-warning/50 bg-warning/5 px-2 py-1.5 text-[11px] leading-5 text-warning">
                {it.methodology.warning}
              </p>
            )}
            <dl className="mt-2 space-y-1.5 text-[12px] leading-5">
              {METHOD_ROWS.map((row) => (
                <div key={row.label} className="grid grid-cols-[86px_minmax(0,1fr)] gap-2">
                  <dt className="text-ink-soft">{row.label}</dt>
                  <dd className="min-w-0 break-words">{row.value(it)}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 行业占比
// ---------------------------------------------------------------------------

function IndustryBar({
  label,
  weight,
  scale,
}: {
  label: string;
  weight: number | null;
  scale: number;
}) {
  const w = weight != null ? Math.max(1, Math.min(100, (weight / scale) * 100)) : 0;
  return (
    <div className="grid grid-cols-[64px_minmax(0,1fr)_58px] items-center gap-2">
      <span className="text-[11.5px] text-ink-soft">{label}</span>
      <span className="relative block h-2 bg-paper-deep">
        <span
          className="absolute inset-y-0 left-0 bg-accent/75"
          style={{ width: `${w}%` }}
        />
      </span>
      <span className="num text-right text-[11.5px]">
        {weight != null ? `${fmtNum(weight, 1)}%` : "—"}
      </span>
    </div>
  );
}

function IndustrySection({ items }: { items: CompareItem[] }) {
  return (
    <SectionBlock
      title="行业占比"
      desc="关键行业（银行 / 能源 / 大消费 / 交通运输 / 金融）对比；可展开完整中证一级行业。权重单位为百分数。"
    >
      <div className="grid gap-4 min-[700px]:grid-cols-2">
        {items.map((it) => {
          const ind = it.industry;
          const keyRows = keyIndustryRows(ind?.key);
          const level1 = [...(ind?.level1 ?? [])].sort((a, b) => b.weight - a.weight);
          const level1Scale = Math.max(40, Math.ceil((level1[0]?.weight ?? 0) / 10) * 10);
          return (
            <div key={it.code} className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel p-3.5">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="font-display text-[14px]">
                  {it.name} <span className="num text-[11px] text-ink-soft">{it.code}</span>
                </h3>
                {it.manual ? (
                  <DataTag tone="gold">手工/篮子</DataTag>
                ) : (
                  <DataTag>官方 CICS</DataTag>
                )}
              </div>
              <div className="mt-2 space-y-1.5">
                {keyRows.map((row) => (
                  <IndustryBar key={row.key} label={row.label} weight={row.weight} scale={60} />
                ))}
              </div>
              <p className="mt-2 text-[11px] leading-4 text-ink-soft">
                权重日 {ind?.asof ?? "—"} · 覆盖率{" "}
                {ind?.coverage != null ? `${fmtNum(ind.coverage * 100, 1)}%` : "—"} · 来源：
                {ind?.source ?? "—"}
                {ind?.note ? ` · ${ind.note}` : ""}
              </p>
              {level1.length > 0 && (
                <details className="group mt-2 border-t border-line/60 pt-2">
                  <summary className="cursor-pointer select-none text-[11.5px] text-accent">
                    展开全部一级行业（{level1.length}）
                  </summary>
                  <div className="mt-2 space-y-1.5">
                    {level1.map((row) => (
                      <IndustryBar
                        key={row.industry}
                        label={row.industry}
                        weight={row.weight}
                        scale={level1Scale}
                      />
                    ))}
                  </div>
                </details>
              )}
            </div>
          );
        })}
      </div>
    </SectionBlock>
  );
}

// ---------------------------------------------------------------------------
// 三把尺子
// ---------------------------------------------------------------------------

function clampPct(v: number): number {
  return Math.max(0, Math.min(100, v));
}

function PriceRuler({ item }: { item: CompareItem }) {
  const m = item.metrics ?? ({} as CompareItem["metrics"]);
  const hasBand =
    m.price_band_low != null && m.price_band_high != null && m.price_band_high > m.price_band_low;
  const closePct =
    hasBand && m.close != null
      ? clampPct(((m.close - (m.price_band_low as number)) / ((m.price_band_high as number) - (m.price_band_low as number))) * 100)
      : null;
  const basePct =
    hasBand && m.price_baseline != null
      ? clampPct(((m.price_baseline - (m.price_band_low as number)) / ((m.price_band_high as number) - (m.price_band_low as number))) * 100)
      : null;

  return (
    <div className="rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-[13px] font-medium">① 价格趋势带（5 年）</h4>
        <span className="num text-[11px] text-ink-soft">
          {m.asof ? `数据日 ${m.asof}` : "—"}
        </span>
      </div>
      {hasBand ? (
        <>
          <div className="relative mt-3 h-3 border border-line bg-paper-deep" aria-label="价格趋势带">
            <span className="absolute inset-y-0 left-0 w-full bg-[repeating-linear-gradient(90deg,transparent,transparent_23px,var(--color-line)_23px,var(--color-line)_24px)] opacity-60" />
            {basePct != null && (
              <span
                className="absolute -top-1 h-5 w-px bg-ink-soft"
                style={{ left: `${basePct}%` }}
                title="5 年 log 趋势基线"
              />
            )}
            {closePct != null && (
              <span
                className="absolute -top-1.5 h-6 w-[3px] bg-accent"
                style={{ left: `calc(${closePct}% - 1.5px)` }}
                title={`当前收盘 ${fmtNum(m.close)}`}
              />
            )}
          </div>
          <div className="mt-1.5 flex justify-between gap-2 text-[11px] text-ink-soft">
            <span>
              下限 <span className="num text-ink">{fmtNum(m.price_band_low)}</span>
            </span>
            <span>
              基线 <span className="num text-ink">{fmtNum(m.price_baseline)}</span>
            </span>
            <span>
              上限 <span className="num text-ink">{fmtNum(m.price_band_high)}</span>
            </span>
          </div>
          <p className="mt-1.5 text-[11.5px]">
            当前 <span className="num font-medium">{fmtNum(m.close)}</span> · z ={" "}
            <span className="num font-medium">{fmtNum(m.price_z)}</span>
            <span className="ml-1 text-ink-soft">（{m.price_z == null ? "—" : m.price_z < 0 ? "低于基线" : "高于基线"}）</span>
          </p>
        </>
      ) : (
        <p className="mt-2 border border-warning/50 bg-warning/5 px-2.5 py-2 text-[11.5px] leading-5 text-warning">
          样本不足：无自动趋势带（{item.manual ? "手工 factsheet 未提供价格序列" : "历史序列不足"}）。
        </p>
      )}
    </div>
  );
}

function PeRuler({ item }: { item: CompareItem }) {
  const m = item.metrics ?? ({} as CompareItem["metrics"]);
  const insufficient = m.notes?.pe_percentile?.insufficient;
  const rows = [
    { label: "5 年", pct: m.pe_pct_5y },
    { label: "10 年", pct: m.pe_pct_10y },
  ];
  return (
    <div className="rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-[13px] font-medium">② PE 分位带</h4>
        <span className="text-[11px] text-ink-soft">
          PE(TTM) <span className="num font-medium text-ink">{fmtNum(m.pe_ttm)}</span>
        </span>
      </div>
      <div className="mt-3 space-y-2">
        {rows.map((row) => {
          const ok = row.pct != null;
          const pctValue = row.pct;
          const color =
            pctValue == null ? "var(--color-muted)" : toneColor(toneFromPercentile(pctValue));
          return (
            <div key={row.label} className="flex items-center gap-2">
              <span className="w-9 shrink-0 text-[11px] text-ink-soft">{row.label}</span>
              <span className="relative block h-2 flex-1 bg-paper-deep" aria-label={`PE ${row.label}分位`}>
                <span className="absolute inset-y-0 left-0 w-[20%] bg-[color:var(--color-state-cold)] opacity-[0.13]" />
                <span className="absolute inset-y-0 right-0 w-[20%] bg-[color:var(--color-state-hot)] opacity-[0.15]" />
                {ok && (
                  <span
                    className="absolute -top-1 h-4 w-[2px] bg-ink"
                    style={{ left: `calc(${clampPct(row.pct as number)}% - 1px)` }}
                  />
                )}
              </span>
              <span className="num w-14 shrink-0 text-right text-[11.5px]" style={{ color }}>
                {ok ? fmtPct(row.pct, 1) : "样本不足"}
              </span>
            </div>
          );
        })}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-ink-soft/80">
        <span>0%</span>
        <span>50%</span>
        <span>100%</span>
      </div>
      <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
        {insufficient
          ? m.notes?.pe_percentile?.reason || "无自动历史序列，样本不足。"
          : `滚动 PE 口径；分位由本地历史序列计算。股息率 DY1 ${fmtPct(m.dy1)}（D/P1 口径）仅作当前快照，无历史分位。`}
      </p>
    </div>
  );
}

function ManualBandRuler({ item, onOpenWorkbook }: { item: CompareItem; onOpenWorkbook: () => void }) {
  const close = item.metrics?.close;
  const lo = 5200;
  const hi = 6600;
  const pos = (v: number) => clampPct(((v - lo) / (hi - lo)) * 100);
  const bottomStart = pos(MANUAL_BAND.bottom[0]);
  const bottomEnd = pos(MANUAL_BAND.bottom[1]);
  const topStart = pos(MANUAL_BAND.top[0]);
  const topEnd = pos(MANUAL_BAND.top[1]);

  return (
    <div className="rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-[13px] font-medium">③ 工作簿手工盈利修正带</h4>
        <DataTag tone="gold">手工快照 · 非自动刷新</DataTag>
      </div>
      <div className="relative mt-3 h-3 border border-line bg-paper-deep" aria-label="手工盈利修正带">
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
            className="absolute -top-1.5 h-6 w-[3px] bg-ink"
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
        当前收盘 <span className="num">{fmtNum(close)}</span> · 手工快照 {MANUAL_BAND.asof} · 来源{" "}
        {MANUAL_BAND.source}；{MANUAL_BAND.note}
      </p>
      <button
        type="button"
        onClick={onOpenWorkbook}
        className="mt-2 border border-line px-2 py-0.5 text-[11px] text-accent transition-colors hover:border-accent"
      >
        打开工作簿（框架与数据）→
      </button>
    </div>
  );
}

function RulerSection({
  items,
  onOpenWorkbook,
}: {
  items: CompareItem[];
  onOpenWorkbook: () => void;
}) {
  return (
    <SectionBlock
      title="三把尺子"
      desc="价格趋势带（自动）、PE 分位带（自动）、工作簿盈利修正带（手工快照）分开看，不合成单一分数。"
    >
      <div className="space-y-5">
        {items.map((it) => (
          <div key={it.code} className="min-w-0">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-display text-[14.5px]">
                {it.name} <span className="num text-[11px] text-ink-soft">{it.code}</span>
              </h3>
              {it.manual && <DataTag tone="gold">手工 factsheet · 不参与自动带</DataTag>}
            </div>
            <div className="grid gap-3 min-[700px]:grid-cols-3">
              <PriceRuler item={it} />
              <PeRuler item={it} />
              {it.code === MANUAL_BAND.code ? (
                <ManualBandRuler item={it} onOpenWorkbook={onOpenWorkbook} />
              ) : (
                <div className="border border-line/60 bg-card/30 p-3.5">
                  <h4 className="text-[13px] font-medium text-ink-soft">③ 工作簿手工盈利修正带</h4>
                  <p className="mt-2 text-[11.5px] leading-5 text-ink-soft">
                    仅中证红利（000922）提供工作簿手工快照；其他指数暂不展示，避免伪装成自动估算。
                  </p>
                </div>
              )}
            </div>
            <p className="mt-2 border-l-2 border-gold bg-note/70 px-3 py-2 text-[11.5px] leading-5">
              <b className="text-gold">自动结论（模板）：</b>
              {generateConclusion(it)}
              <span className="text-ink-soft">（仅依据字段生成，非投资建议。）</span>
            </p>
          </div>
        ))}
      </div>
    </SectionBlock>
  );
}

// ---------------------------------------------------------------------------
// 前十大成分
// ---------------------------------------------------------------------------

function Top10Section({ items }: { items: CompareItem[] }) {
  return (
    <SectionBlock title="前十大成分" desc="按指数权重排序；行业为 API 提供的一级/二级分类。">
      <div className="grid gap-4 min-[700px]:grid-cols-2">
        {items.map((it) => (
          <div key={it.code} className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel p-3.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="font-display text-[14px]">
                {it.name} <span className="num text-[11px] text-ink-soft">{it.code}</span>
              </h3>
              <span className="text-[11px] text-ink-soft">来源：{it.top10_source ?? "—"}</span>
            </div>
            {(it.top10 ?? []).length === 0 ? (
              <p className="mt-2 text-[11.5px] text-ink-soft">无成分数据（待刷新或源未提供）。</p>
            ) : (
              <ol className="mt-1 divide-y divide-line/50">
                {(it.top10 ?? []).slice(0, 10).map((h, i) => (
                  <li key={`${h.code}-${i}`} className="flex items-center gap-2 py-1.5 text-[12px]">
                    <span className="num w-4 shrink-0 text-[11px] text-ink-soft">{i + 1}</span>
                    <span className="min-w-0 flex-1 truncate">
                      {h.name}
                      <span className="num ml-1.5 text-[11px] text-ink-soft">{h.code}</span>
                    </span>
                    <span className="shrink-0 border border-line px-1 py-0 text-[11px] text-ink-soft">
                      {h.industry_l2 ?? h.industry_l1 ?? "—"}
                    </span>
                    <span className="num w-12 shrink-0 text-right">{fmtNum(h.weight)}%</span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        ))}
      </div>
    </SectionBlock>
  );
}

// ---------------------------------------------------------------------------
// ETF 对比卡 + 篮子
// ---------------------------------------------------------------------------

function etfFeeText(etf: DividendEtf): string {
  if (etf.fee_manage != null && etf.fee_custody != null) {
    return `${fmtNum(etf.fee_manage)}% + ${fmtNum(etf.fee_custody)}%`;
  }
  if (etf.fee_manage != null) return `${fmtNum(etf.fee_manage)}%`;
  return "待核";
}

function EtfBasketInline({ code, open }: { code: string; open: boolean }) {
  const q = useQuery({
    queryKey: ["dividend-etf", code],
    queryFn: () => api<EtfDetail>(`/dividend/etf/${code}`),
    enabled: open,
    retry: 0,
  });
  if (!open) return null;
  if (q.isLoading) return <p className="mt-2 text-[11px] text-ink-soft">篮子读取中…</p>;
  if (q.isError) return <p className="mt-2 text-[11px] text-danger">篮子读取失败。</p>;
  const basket = q.data?.basket;
  if (!basket) {
    return <p className="mt-2 text-[11px] text-ink-soft">该 ETF 无 PCF 篮子快照（待披露）。</p>;
  }
  const level1 = [...(basket.industry_l1 ?? [])].sort((a, b) => b.weight - a.weight).slice(0, 8);
  const scale = Math.max(30, Math.ceil((level1[0]?.weight ?? 0) / 10) * 10);
  return (
    <div className="mt-2 border-t border-line/60 pt-2">
      <p className="text-[11px] leading-4 text-ink-soft">
        篮子 {basket.asof ?? "—"} · {basket.count} 只 · 权重和 {fmtNum(basket.weight_sum, 1)}% · 来源：
        {basket.source ?? "—"}
        {basket.coverage != null ? ` · 覆盖率 ${fmtNum(basket.coverage * 100, 1)}%` : ""}
      </p>
      <div className="mt-2 grid gap-3 min-[700px]:grid-cols-2">
        <ol className="divide-y divide-line/40">
          {(basket.top10 ?? []).map((h, i) => (
            <li key={`${h.code}-${i}`} className="flex items-center gap-1.5 py-1 text-[11px]">
              <span className="num w-3.5 shrink-0 text-[11px] text-ink-soft">{i + 1}</span>
              <span className="min-w-0 flex-1 truncate">{h.name}</span>
              <span className="num shrink-0 text-ink-soft">{fmtNum(h.weight)}%</span>
            </li>
          ))}
        </ol>
        <div className="space-y-1">
          {level1.map((row) => (
            <div key={row.industry} className="grid grid-cols-[62px_minmax(0,1fr)_46px] items-center gap-1.5">
              <span className="truncate text-[11px] text-ink-soft">{row.industry}</span>
              <span className="relative block h-1.5 bg-paper-deep">
                <span
                  className="absolute inset-y-0 left-0 bg-gold/70"
                  style={{ width: `${Math.min(100, (row.weight / scale) * 100)}%` }}
                />
              </span>
              <span className="num text-right text-[11px]">{fmtNum(row.weight, 1)}%</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function EtfCompareCard({ etf }: { etf: DividendEtf }) {
  const [open, setOpen] = useState(false);
  const verified = etf.fee_manage != null;
  return (
    <div className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-1.5">
            <span className="text-[12.5px] font-medium">{etf.name}</span>
            <span className="num text-[11px] text-ink-soft">{etf.code}</span>
          </div>
          <p className="mt-0.5 text-[11px] text-ink-soft">
            跟踪 {etf.index_code} · {etf.exchange}
          </p>
        </div>
        <DataTag tone={verified ? "soft" : "gold"}>{verified ? "费率已核" : "费率待核"}</DataTag>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
        <span className="text-ink-soft">
          规模 <span className="num text-ink">{fmtYi(etf.aum_est)}</span>
        </span>
        <span className="text-ink-soft">
          费率 <span className="num text-ink">{etfFeeText(etf)}</span>
        </span>
        <span className="text-ink-soft">
          PCF <span className="num text-ink">{etf.pcf_date ?? "—"}</span>
        </span>
        <span className="text-ink-soft">
          价格日 <span className="num text-ink">{etf.price_date ?? "—"}</span>
        </span>
      </div>
      <p className="mt-1 text-[11px] leading-4 text-ink-soft">
        {etf.aum_note ?? "规模为估算值，不是基金净资产。"}
        {etf.fee_note ? ` · ${etf.fee_note}` : ""}
      </p>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={!etf.pcf_date}
        className="mt-2 border border-line px-2 py-0.5 text-[11px] text-accent transition-colors hover:border-accent disabled:cursor-not-allowed disabled:text-ink-soft/50"
        title={etf.pcf_date ? "展开 PCF 篮子前十大与行业" : "无 PCF 篮子"}
      >
        {open ? "收起篮子" : etf.pcf_date ? "查看篮子 →" : "篮子待披露"}
      </button>
      <EtfBasketInline code={etf.code} open={open} />
    </div>
  );
}

function EtfSection({ items }: { items: CompareItem[] }) {
  return (
    <SectionBlock
      title="ETF 对比"
      desc="规模为份额 × 收盘价估算（不是净资产）；费率与 PCF 篮子入口见各卡。同指数多产品时对比费率与规模。"
    >
      <div className="space-y-4">
        {items.map((it) => {
          const etfs = it.etfs ?? [];
          const feeNotes =
            etfs.length >= 2
              ? `同跟踪 ${it.code} 不同费率：` +
                etfs
                  .map((e) => `${e.code} ${etfFeeText(e)}（${fmtYi(e.aum_est)}）`)
                  .join(" · ")
              : null;
          return (
            <div key={it.code} className="min-w-0">
              <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="font-display text-[13.5px]">
                  {it.name} <span className="num text-[11px] text-ink-soft">{it.code}</span>
                </h3>
                {feeNotes && <span className="text-[11px] text-gold">{feeNotes}</span>}
              </div>
              {etfs.length === 0 ? (
                <p className="border border-line/60 bg-card/30 px-3 py-2 text-[11.5px] text-ink-soft">
                  核心 ETF 列表中暂无跟踪该指数的产品。
                </p>
              ) : (
                <div className="grid gap-3 min-[600px]:grid-cols-2">
                  {etfs.map((e) => (
                    <EtfCompareCard key={e.code} etf={e} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </SectionBlock>
  );
}

// ---------------------------------------------------------------------------

export function CompareView({
  items,
  onOpenWorkbook,
}: {
  items: CompareItem[];
  onOpenWorkbook: () => void;
}) {
  return (
    <div className="space-y-6">
      <CompareHeadline items={items} />
      <IndustrySection items={items} />
      <RulerSection items={items} onOpenWorkbook={onOpenWorkbook} />
      <Top10Section items={items} />
      <EtfSection items={items} />
      <DetailsBlock
        title="编制差异"
        summary="先看规则再看数字：选样、加权与行业约束（默认折叠）"
      >
        <MethodologySection items={items} />
      </DetailsBlock>
      <p className="border-t border-line pt-3 text-[11px] leading-5 text-ink-soft">
        本页为研究框架展示，不构成投资建议。所有数字随 API 快照标注数据日/权重日；手工、滞后数据不参与自动分位与趋势带。
        最后刷新：{fmtDateTime(items[0]?.metrics?.fetched_at)}
      </p>
    </div>
  );
}
