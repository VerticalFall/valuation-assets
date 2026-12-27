import { useState } from "react";
import type { FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, type HealthInfo } from "../lib/api";
import { EmptyState } from "../components/EmptyState";
import { Stamp } from "../components/Stamp";
import { Skeleton } from "../components/Skeleton";
import { ratingPaused, type ResearchAudit } from "../components/ResearchAudit";
import { LEEK_STATUS_CN } from "../components/LeekStatusCard";
import { LeekCoverage, readingTitle, type ScoreSummary } from "../components/LeekCoverage";
import type { DividendOverview, DividendIndex } from "../components/dividend/common";
import { fmtNum as fmtDivNum, fmtPct } from "../components/dividend/common";
import { useMarketTemperature, zoneLabel, type NationalPayload } from "../lib/market";
import {
  fmtNum,
  fmtSigned,
  toneColor,
  toneFromLeekScore,
  toneFromPercentile,
  toneFromZone,
  type Tone,
} from "../lib/tone";
import { Panel } from "../components/ui/Panel";
import { StateNumber } from "../components/ui/StateNumber";
import { ColorLegend } from "../components/ui/ColorLegend";
import { DetailsBlock } from "../components/ui/DetailsBlock";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { Gauge } from "../components/charts/Gauge";
import { Sparkline } from "../components/charts/Sparkline";
import { HistoryMarkers } from "../components/market/HistoryMarkers";
import { HomeIntelSection } from "../components/news/HomeIntelSection";
import { VolumeSummaryBar } from "../components/volume/VolumeSummaryBar";
import { MacroSummaryStrip } from "../components/macro/MacroSummaryStrip";

const today = new Date().toLocaleDateString("zh-CN", {
  year: "numeric",
  month: "long",
  day: "numeric",
  weekday: "long",
});

type DayItem = { date: string; status: string; in_ledger?: boolean; score_summary?: ScoreSummary };
type ReportItem = {
  id: string;
  name: string;
  code: string;
  market: string;
  report_date: string;
  display_rating: string | null;
  checked?: boolean;
  audit?: ResearchAudit;
  invalid?: boolean;
  invalid_reason?: string | null;
};
type JobItem = { id: string; status: string; title: string | null; created_at: string | null };
type LeekStatus = {
  latest_date: string | null;
  latest_status: string | null;
  last_trading_day: string | null;
  missing_count: number;
  stale: boolean;
};
type NtLatest = {
  available?: boolean;
  asof?: string | null;
  share_date?: string | null;
  price_date?: string | null;
  asof_share_szse?: string | null;
  latest_trading_day?: string | null;
  share_stale?: boolean | null;
  stale?: boolean | null;
  szse_stale?: boolean | null;
  total_mv?: number | null;
  net_wide?: number | null;
  net_growth?: number | null;
  net_sse?: number | null;
  full_net?: number | null;
  full_net_missing?: string[];
  cum_net?: number | null;
  warnings?: string[];
  metrics_meta?: {
    cum_net?: { name?: string; asof?: string | null; note?: string | null } | null;
    net_sse?: { name?: string; asof?: string | null; note?: string | null } | null;
    total_mv?: {
      name?: string;
      asof?: string | null;
      is_holdings?: boolean;
      note?: string | null;
    } | null;
  } | null;
  holdings_estimate?: {
    conservative?: number | null;
    neutral?: number | null;
    aggressive?: number | null;
    range?: number[] | null;
    estimated?: boolean;
    note?: string | null;
  } | null;
};

const JOB_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "研究中",
  succeeded: "已完成",
  partial: "部分完成",
  paused: "额度中断",
  failed: "失败",
  canceled: "已取消",
};
const JOB_TONE: Record<string, "accent" | "gold" | "success" | "warning" | "danger"> = {
  queued: "accent",
  running: "gold",
  succeeded: "success",
  partial: "warning",
  paused: "warning",
  failed: "danger",
  canceled: "danger",
};

function CardShell({
  title,
  date,
  to,
  action,
  children,
  badge,
}: {
  title: string;
  date?: string | null;
  to: string;
  action: string;
  children: React.ReactNode;
  badge?: React.ReactNode;
}) {
  return (
    <Link
      to={to}
      className="group lift flex min-w-0 flex-col rounded-[var(--radius-panel)] border border-panel-line bg-panel p-[var(--space-panel)] shadow-panel max-[700px]:p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-display text-[15px] font-semibold">{title}</h3>
        <span className="flex flex-wrap items-center gap-1.5">
          {badge}
          <span className="num text-[11px] text-ink-soft">
            {date ? `数据截至 ${date}` : "数据截至 —"}
          </span>
        </span>
      </div>
      <div className="mt-3 flex-1">{children}</div>
      <div className="mt-3 flex items-center justify-between border-t border-panel-line/60 pt-2 text-[11px]">
        <span className="text-ink-soft">状态见徽章 · 日期以卡片为准</span>
        <span className="inline-flex items-center gap-0.5 text-accent">
          {action}
          <Icon
            name="chevron-right"
            size={12}
            className="transition-transform duration-200 group-hover:translate-x-0.5"
          />
        </span>
      </div>
    </Link>
  );
}

function MarketTempHero() {
  const market = useMarketTemperature();
  const mt = market.data;
  const tone = toneFromZone(mt?.zone?.state, mt?.temp);
  const seriesValues = (mt?.series ?? []).map((p) => p.temp);
  const firstDate = mt?.series?.[0]?.date;
  const lastDate = mt?.series?.[mt.series.length - 1]?.date;
  const closeSourceLabel = (s?: string | null): string => {
    if (!s) return "—";
    if (s.includes("腾讯")) return "腾讯";
    if (s.includes("新浪")) return "新浪";
    if (s.includes("中证")) return "中证指数";
    return s;
  };
  const valuationDate = mt?.valuation_as_of ?? mt?.as_of ?? null;
  const bondDate = mt?.bond_yield_as_of ?? mt?.bond?.date ?? null;
  const pending = !!mt?.pending_today;
  return (
    <Panel
      className="mb-5"
      ariaLabel="市场温度"
      title="大霄市场温度"
      sub="沪深300 五因子本地复算 · 0–100 · 位置标注/研究参考"
      action={
        <span className="flex flex-wrap items-center justify-end gap-1.5" data-market-asof>
          <span className="num text-[11px] text-ink-soft">
            点位 {mt?.close_as_of ?? "—"} · 估值 {valuationDate ?? "—"}
          </span>
          {pending ? (
            <Badge tone="warning" size="sm">
              温度待官方估值
            </Badge>
          ) : market.data?.stale ? (
            <Badge tone="warning" size="sm">
              快照待刷新
            </Badge>
          ) : (
            <Badge tone="success" size="sm">
              估值已更新
            </Badge>
          )}
        </span>
      }
    >
      {market.isLoading ? (
        <div className="grid gap-4 min-[900px]:grid-cols-12">
          <Skeleton className="h-44 min-[900px]:col-span-4" />
          <Skeleton className="h-44 min-[900px]:col-span-8" />
        </div>
      ) : market.isError || !mt?.available || mt.temp == null ? (
        <div className="rounded border border-warning/50 bg-warning/5 px-3 py-2.5 text-[12px] leading-5 text-warning">
          市场温度暂不可用（待刷新/未验证），不显示假值；可在设置或数据任务中刷新市场快照。
        </div>
      ) : (
        <div className="grid min-w-0 items-center gap-4 min-[900px]:grid-cols-12">
          <div className="min-w-0 min-[900px]:col-span-4">
            <div className="flex flex-wrap items-end gap-x-2 gap-y-1">
              <StateNumber value={mt.temp} unit="/100" tone={tone} size="hero" />
              <span
                className="mb-1 rounded-[var(--radius-chip)] border px-2 py-0.5 text-[11.5px] font-medium"
                style={{ color: toneColor(tone), borderColor: toneColor(tone) }}
              >
                {zoneLabel(mt.zone)}
                {mt.zone?.range ? ` · ${mt.zone.range}` : ""}
              </span>
            </div>
            <p className="mt-1 text-[12px] leading-5 text-ink-soft" data-market-valuation-date>
              温度估值截至 <b className="num text-ink">{valuationDate ?? "—"}</b>
              {pending ? "（待官方估值，不写“今日温度”）" : "（官方估值）"} · 仅作历史位置标注。
            </p>
            {pending && (
              <p
                className="mt-1 rounded border border-warning/40 bg-warning/5 px-2 py-1 text-[11px] leading-4 text-warning"
                data-market-pending
              >
                {mt.pending_reason ??
                  "官方估值尚未发布；待下一次官方尝试/红利钩子兜底后重算，暂不拿旧 PE 重算当日温度。"}
              </p>
            )}
            <div className="chart-shell">
              <Gauge value={mt.temp} tone={tone} className="mt-1 max-w-[250px]" />
            </div>
            <p className="text-[11px] leading-4 text-ink-soft" data-market-close-note>
              点位 <b className="num text-ink">{fmtNum(mt.close, 2)}</b>（
              {mt.close_as_of ?? "—"} 收盘 · {closeSourceLabel(mt.close_source)}）
              {pending
                ? " · 点位更新早于估值，温度/PE 待官方估值后复算。"
                : " · 点位与估值同日。"}
            </p>
          </div>
          <div className="min-w-0 min-[900px]:col-span-8">
            <div className="grid min-w-0 grid-cols-2 gap-2 min-[720px]:grid-cols-4">
              {[
                {
                  label: "沪深300（点位）",
                  value: fmtNum(mt.close, 2),
                  sub: `${mt.close_as_of ?? "—"} 收盘 · ${closeSourceLabel(mt.close_source)}`,
                },
                {
                  label: "PE(TTM)",
                  value: fmtNum(mt.pe_ttm, 2),
                  sub: pending ? `${valuationDate ?? "—"} 估值 · 待官方` : `${valuationDate ?? "—"} 估值`,
                },
                {
                  label: "中国 10Y",
                  value: mt.bond_yield != null ? `${fmtNum(mt.bond_yield, 4)}%` : "—",
                  sub: `${bondDate ?? "—"} · 中国国债`,
                },
                {
                  label: "股债利差",
                  value: mt.equity_bond_spread != null ? `${fmtNum(mt.equity_bond_spread, 2)}pp` : "—",
                  sub: "盈利收益率 − 10Y",
                },
              ].map((k) => (
                <div
                  key={k.label}
                  className="min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-2.5 py-1.5"
                >
                  <div className="truncate text-[11px] text-ink-soft">{k.label}</div>
                  <div className="num mt-0.5 truncate text-[17px] font-semibold leading-6 tracking-[-0.02em]">
                    {k.value}
                  </div>
                  <div className="num mt-0.5 truncate text-[10.5px] leading-4 text-ink-soft">{k.sub}</div>
                </div>
              ))}
            </div>
            <div className="chart-shell mt-2 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-2.5 pb-1 pt-2">
              <div className="flex items-center justify-between text-[11px] text-ink-soft">
                <span>近 5 年温度火花线</span>
                <span className="num">
                  {firstDate} → {lastDate}
                </span>
              </div>
              <Sparkline
                values={seriesValues}
                color={toneColor(tone)}
                height={46}
                ariaLabel="近 5 年市场温度走势"
                digits={1}
              />
              <div className="flex justify-between text-[11px] text-ink-soft">
                <span>0</span>
                <span>
                  周度抽样 · 最新 {fmtNum(mt.temp, 1)}（{valuationDate ?? "—"} 估值）
                </span>
                <span>100</span>
              </div>
            </div>
            <div className="mt-2">
              <ColorLegend />
              <Link to="/leek#temperature-review" className="text-[11.5px] text-accent hover:underline">
                查看各温度区间的后续表现 →
              </Link>
            </div>
            <DetailsBlock title="口径与来源" summary="五因子权重 30/20/15/25/10 · 点位/估值/10Y 三日期分列">
              <ul className="list-disc space-y-0.5 pl-4 text-[11px] leading-5">
                {(mt.notes ?? []).map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
              <p className="mt-1" data-market-dates>
                点位截至 <b className="num text-ink">{mt.close_as_of ?? "—"}</b> 收盘（
                {mt.close_source ?? "—"}）；温度/PE 截至{" "}
                <b className="num text-ink">{valuationDate ?? "—"}</b>
                {pending ? "（待官方估值）" : ""}；中国 10Y 截至{" "}
                <b className="num text-ink">{bondDate ?? "—"}</b>。
              </p>
              <p className="mt-1">来源：{mt.source ?? "—"}</p>
              {mt.reference && (
                <p className="mt-1" data-market-reference>
                  外部静态参考 {fmtNum(mt.reference.site_temp, 1)}（{mt.reference.site_date}{" "}
                  抓取，不更新、不参与本页计算；本页以本地五因子为准）。
                </p>
              )}
              <p className="mt-1">{mt.disclaimer ?? "历史数据标注，不构成投资建议。"}</p>
              <HistoryMarkers
                markers={mt.history_markers}
                stats={mt.marker_stats}
                note={mt.marker_note}
                source={mt.marker_source}
                className="mt-2 border-t border-panel-line/60 pt-2"
              />
            </DetailsBlock>
          </div>
        </div>
      )}
    </Panel>
  );
}

function LeekDashCard() {
  const leek = useQuery({
    queryKey: ["leek-days"],
    queryFn: () => api<{ items: DayItem[] }>("/leek/days"),
    retry: 0,
  });
  const leekStatus = useQuery({
    queryKey: ["leek-status"],
    queryFn: () => api<LeekStatus>("/leek/status"),
    retry: 0,
    refetchInterval: 60000,
  });
  const latest = leek.data?.items?.find((d) => d.in_ledger !== false && d.status !== "archived");

  return (
    <CardShell
      title="韭菜指数"
      date={latest?.date}
      to="/leek"
      action="查看回放"
      badge={
        <>
          {leekStatus.data?.stale && (
            <Badge tone="warning" size="sm">
              缺 {leekStatus.data.missing_count} 日
            </Badge>
          )}
          {latest && (
            <Badge
              tone={
                latest.status === "succeeded" && latest.score_summary?.mean == null
                  ? "warning"
                  : latest.status === "succeeded"
                  ? "success"
                  : latest.status === "degraded"
                    ? "warning"
                    : "danger"
              }
              size="sm"
            >
              {latest.status === "succeeded" && latest.score_summary?.mean == null
                ? "含数据缺口"
                : LEEK_STATUS_CN[latest.status] ?? latest.status}
            </Badge>
          )}
        </>
      }
    >
      {leek.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-[86px] w-full" />
          <Skeleton className="h-5 w-1/2" />
        </div>
      ) : leek.isError ? (
        <p className="text-[12px] text-ink-soft">韭菜数据不可用（请确认后端在线）。</p>
      ) : latest ? (
        <>
          <div className="grid grid-cols-5 gap-1.5">
            {latest.score_summary?.items.map((s) => {
              const color = toneColor(toneFromLeekScore(s.score));
              return (
                <div key={s.key} className="min-w-0 text-center" title={readingTitle(s)}>
                  <div className="truncate text-[11px] leading-4 text-ink-soft">{s.name}</div>
                  <div className="num mt-0.5 text-[15px] font-semibold leading-none" style={{ color }}>
                    {s?.score ?? "—"}
                  </div>
                  <div className="relative mx-auto mt-1 h-9 w-2.5 overflow-hidden rounded-full bg-panel-line/50">
                    <div
                      className="absolute bottom-0 w-full rounded-full"
                      style={{ height: `${s?.score ?? 0}%`, backgroundColor: color }}
                    />
                  </div>
                  <div className="mt-0.5 truncate text-[11px]" style={{ color }}>
                    {s.state === "partial" ? "估算" : s.label}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-2 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 border-t border-panel-line/60 pt-1.5">
            <LeekCoverage summary={latest.score_summary} compact />
          </div>
        </>
      ) : (
        <p className="text-[12px] text-ink-soft">尚无复盘记录；可在韭菜指数页选择交易日运行。</p>
      )}
    </CardShell>
  );
}

function NationalDashCard() {
  const q = useQuery({
    queryKey: ["national-team-latest-home"],
    queryFn: () => api<NtLatest>("/national-team/latest"),
    retry: 0,
  });
  const payload = useQuery({
    queryKey: ["nt-payload"],
    queryFn: () => api<NationalPayload>("/national-team/latest/payload"),
    retry: 0,
  });
  const d = q.data;
  const cum = payload.data?.daily?.cum ?? [];
  const dates = payload.data?.daily?.dates ?? [];
  const cumLast = cum.length ? (cum[cum.length - 1] as number | null) : (d?.cum_net ?? null);
  const cumMain = d?.cum_net ?? cumLast;
  const dirColor = (v?: number | null) =>
    v == null ? undefined : v > 0 ? "var(--color-up)" : v < 0 ? "var(--color-down)" : "var(--color-ink-soft)";
  const arrow = (v?: number | null) => (v == null || v === 0 ? "" : v > 0 ? "↑" : "↓");
  const cumColor = dirColor(cumMain);
  const szseDate = d?.asof_share_szse ?? "日期待核";
  return (
    <CardShell
      title="国家队 ETF 监测"
      date={d?.share_date ?? null}
      to="/national-team"
      action="查看看板"
      badge={
        <>
          {d?.available !== false && d?.share_date && !d.share_stale && !d.stale ? (
            <Badge tone="success" size="sm">
              份额日已更新
            </Badge>
          ) : (
            <Badge tone="warning" size="sm">
              份额待披露
            </Badge>
          )}
          {d?.szse_stale && (
            <Badge tone="warning" size="sm" title={`深市份额日 ${szseDate}（旧值）`}>
              深市 {szseDate}
            </Badge>
          )}
        </>
      }
    >
      {q.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-7 w-2/3" />
          <Skeleton className="h-5 w-full" />
          <Skeleton className="h-5 w-1/2" />
        </div>
      ) : q.isError || !d || d.available === false ? (
        <p className="text-[12px] text-ink-soft">国家队数据不可用（请确认后端在线）。</p>
      ) : (
        <>
          <div className="text-[11px] text-ink-soft">
            {d.metrics_meta?.cum_net?.name ?? "沪市 11 只 ETF 累计净申购（推算）"}
          </div>
          <div className="mt-0.5 flex flex-wrap items-baseline gap-x-1.5">
            <span
              className="num text-[24px] font-semibold leading-none tracking-[-0.02em]"
              style={{ color: cumColor }}
            >
              {cumMain == null ? "—" : fmtSigned(cumMain, 1)}
            </span>
            <span className="text-[14px] font-medium leading-none" style={{ color: cumColor }} aria-hidden>
              {arrow(cumMain)}
            </span>
            <span className="text-[11px] text-ink-soft">亿元 · 2026-07-01 起 · 推算</span>
          </div>
          <div className="chart-shell mt-2">
            {payload.isLoading ? (
              <Skeleton className="h-[44px] w-full" />
            ) : cum.length >= 2 ? (
              <Sparkline
                values={cum}
                color={cumColor}
                height={44}
                ariaLabel="沪市累计净申购走势（推算）"
                unit=" 亿"
                digits={0}
              />
            ) : (
              <div className="flex h-[44px] items-center justify-center rounded-[var(--radius-control)] border border-line/60 bg-panel-soft text-[11px] text-ink-soft">
                序列暂不可用
              </div>
            )}
            <div className="mt-0.5 flex justify-between text-[11px] text-ink-soft">
              <span className="num">{dates[0] ?? ""}</span>
              <span>沪市 11 只累计 · 份额日口径</span>
              <span className="num">{dates[dates.length - 1] ?? ""}</span>
            </div>
          </div>
          <div
            className="mt-1.5 rounded-[var(--radius-control)] border border-panel-line/60 bg-panel-soft px-2 py-1.5 text-[11px] leading-4 text-ink-soft"
            title={d.metrics_meta?.total_mv?.note ?? "16 只 ETF 全体持有人总规模，不是国家队持仓"}
          >
            16 只 ETF 总规模 <b className="num text-ink">{fmtNum(d.total_mv, 1)} 亿</b>
            （全体持有人规模，非国家队持仓；深市份额 {szseDate} 旧值）
          </div>
          <div className="mt-1.5 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 border-t border-panel-line/60 pt-1.5 text-[11px]">
            <span className="text-ink-soft">
              份额日 <b className="num text-ink">{d.share_date ?? "—"}</b>
            </span>
            <span className="text-ink-soft">
              最新净申购{" "}
              <b className="num" style={{ color: dirColor(d.net_sse) }}>
                {d.net_sse == null ? "—" : `${arrow(d.net_sse)} ${fmtSigned(d.net_sse, 1)} 亿`}
              </b>
            </span>
          </div>
        </>
      )}
    </CardShell>
  );
}

function DividendDashCard() {
  const q = useQuery({
    queryKey: ["dividend-overview-home"],
    queryFn: () => api<DividendOverview>("/dividend/overview"),
    retry: 0,
  });
  const pick = (code: string): DividendIndex | undefined =>
    q.data?.indices.find((i) => i.code === code);
  const rows = [
    { code: "000922", fallback: "中证红利" },
    { code: "H30269", fallback: "红利低波" },
  ];
  const shownStale = rows.some(({ code }) => pick(code)?.stale);
  return (
    <CardShell
      title="红利专区"
      date={q.data?.asof ?? null}
      to="/dividend"
      action="查看指数与对比"
      badge={
        <>
          {q.data && (
            <Badge tone={q.data.stale || shownStale ? "warning" : "success"} size="sm">
              {q.data.stale || shownStale ? "部分滞后" : "指数已更新"}
            </Badge>
          )}
          {q.data?.etfs?.some((e) => e.stale) && (
            <Badge tone="warning" size="sm">
              ETF 份额源待核
            </Badge>
          )}
        </>
      }
    >
      {q.isLoading ? (
        <div className="space-y-2">
          <Skeleton className="h-14 w-full" />
          <Skeleton className="h-14 w-full" />
        </div>
      ) : q.isError || !q.data ? (
        <p className="text-[12px] text-ink-soft">红利数据不可用（请确认后端在线）。</p>
      ) : (
        <div className="space-y-2">
          {rows.map(({ code, fallback }) => {
            const it = pick(code);
            const temp = it?.temperature;
            const tone = toneFromZone(temp?.zone?.state, temp?.temp);
            return (
              <div key={code} className="rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-2.5 py-1.5">
                <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
                  <span className="text-[11.5px] font-medium">
                    {it?.name ?? fallback}{" "}
                    <span className="num text-[11px] font-normal text-ink-soft">{code}</span>
                  </span>
                  <span className="flex items-baseline gap-1">
                    <span className="text-[11px] text-ink-soft">温度</span>
                    <span className="num text-[15px] font-semibold" style={{ color: toneColor(tone) }}>
                      {temp?.available && temp.temp != null ? fmtNum(temp.temp, 1) : "—"}
                    </span>
                    <span className="text-[11px] text-ink-soft">{temp?.zone?.label ?? ""}</span>
                  </span>
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="w-10 shrink-0 text-[11px] text-ink-soft">PE 10y</span>
                  <span className="relative h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-panel-line/60">
                    <span
                      className="absolute inset-y-0 left-0 w-[20%] bg-[color:var(--color-state-cold)] opacity-[0.13]"
                    />
                    <span className="absolute inset-y-0 right-0 w-[20%] bg-[color:var(--color-state-hot)] opacity-[0.15]" />
                    {it?.pe_pct_10y != null && (
                      <span
                        className="absolute -top-0.5 h-[calc(100%+4px)] w-[2px] rounded-full"
                        style={{
                          left: `${Math.max(0, Math.min(100, it.pe_pct_10y))}%`,
                          backgroundColor: toneColor(toneFromPercentile(it.pe_pct_10y)),
                        }}
                      />
                    )}
                  </span>
                  <span
                    className="num w-12 shrink-0 text-right text-[11px] font-medium"
                    style={{
                      color:
                        it?.pe_pct_10y != null
                          ? toneColor(toneFromPercentile(it.pe_pct_10y))
                          : undefined,
                    }}
                  >
                    {fmtPct(it?.pe_pct_10y, 1)}
                  </span>
                </div>
              </div>
            );
          })}
          <p className="text-[11px] text-ink-soft">
            数据截至 {q.data.asof} · PE(TTM) {fmtDivNum(pick("000922")?.pe_ttm)} / {fmtDivNum(pick("H30269")?.pe_ttm)}
          </p>
        </div>
      )}
    </CardShell>
  );
}

export default function Home() {
  const [q, setQ] = useState("");
  const navigate = useNavigate();

  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api<HealthInfo>("/health"),
    retry: 0,
  });
  const reports = useQuery({
    queryKey: ["reports-home"],
    queryFn: () => api<{ items: ReportItem[]; total?: number }>("/reports?limit=5"),
    refetchInterval: 60000,
  });
  const jobs = useQuery({
    queryKey: ["research-jobs-home"],
    queryFn: () => api<{ items: JobItem[] }>("/research/jobs"),
    refetchInterval: 15000,
  });

  const latestReports = (reports.data?.items ?? []).slice(0, 5);
  const tracking = useQuery({
    queryKey: ["tracking", "summary"],
    queryFn: () => api<{watch_count: number; due_count: number; update_count: number}>("/tracking/summary"),
    refetchInterval: 60000,
  });
  const pending = useQuery({
    queryKey: ["reports", "pending-total"],
    queryFn: () => api<{ total: number }>("/reports?limit=0&audit_status=pending"),
    refetchInterval: 60000,
  });
  const summary = [
    { label: "自选公司", value: tracking.data?.watch_count, to: "/tracking" },
    { label: "到期假设", value: tracking.data?.due_count, to: "/tracking?filter=due" },
    { label: "有新研报的公司", value: tracking.data?.update_count, to: "/tracking?filter=updates" },
    { label: "待处理的研报", value: pending.data?.total, to: "/reports?audit=pending" },
  ];
  const recentJobs = (jobs.data?.items ?? []).slice(0, 5);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    navigate(`/research?q=${encodeURIComponent(q.trim())}`);
  }

  return (
    <div>
      <div className="flex items-center justify-between text-[12.5px] text-ink-soft">
        <span className="num">{today}</span>
        <span className="flex items-center gap-2">
          <span
            className={`h-1.5 w-1.5 rounded-full ${health.isSuccess ? "bg-success" : "bg-danger"}`}
          />
          {health.isSuccess ? `工坊在线 · ${health.data?.version}` : "后端未连接"}
        </span>
      </div>

      <section className="my-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h1 className="font-display text-2xl font-semibold">研究工作台</h1>
          <form onSubmit={submit} className="search-shell w-full max-w-xl" role="search">
          <Icon name="search" size={17} className="ml-4 text-ink-soft" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="输入公司名称或代码，例如：贵州茅台、600519、AAPL"
            aria-label="搜索公司名称或代码"
            className="min-w-0 flex-1 bg-transparent px-3 py-3 text-[14px] outline-none placeholder:text-ink-soft/60"
          />
          <button
            type="submit"
            className="btn btn-primary m-1.5 shrink-0 px-5 py-2.5 font-display text-[13px] tracking-[0.24em]"
          >
            开始
          </button>
          </form>
        </div>
        <div className="grid grid-cols-2 gap-3 min-[700px]:grid-cols-4">
          {summary.map(item => (
            <Link key={item.to} to={item.to} className="lift rounded-[var(--radius-panel)] border border-panel-line bg-panel px-4 py-3 shadow-panel">
              <div className="flex items-center justify-between gap-1 text-[12px] text-ink-soft">
                {item.label}<Icon name="arrow-up-right" size={14} />
              </div>
              <div className="num mt-1 text-2xl font-medium">{item.value ?? "—"}</div>
            </Link>
          ))}
        </div>
      </section>

      <MarketTempHero />

      <VolumeSummaryBar className="mb-5" />

      <MacroSummaryStrip className="mb-5" />

      <section className="mb-8">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
          <h2 className="font-display text-lg font-semibold">每日仪表盘</h2>
          <span className="text-[11px] text-ink-soft">
            各数据源更新频率不同，请留意每项的截止日期。
          </span>
        </div>
        <div className="grid grid-cols-3 gap-4 max-[900px]:grid-cols-1">
          <LeekDashCard />
          <NationalDashCard />
          <DividendDashCard />
        </div>
      </section>

      <HomeIntelSection />

      <div className="grid grid-cols-12 gap-6 max-[900px]:grid-cols-1">
        <section className="col-span-6 min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-[var(--space-panel)] shadow-panel">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg font-semibold">最近研报</h2>
            <Link
              to="/reports"
              className="inline-flex items-center gap-0.5 text-[12.5px] text-accent hover:underline"
            >
              全部研报
              <Icon name="chevron-right" size={13} />
            </Link>
          </div>
          {reports.isLoading ? (
            <div className="mt-3 space-y-2">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-7 w-full" />
              ))}
            </div>
          ) : latestReports.length > 0 ? (
            <ul className="mt-3 divide-y divide-line/60">
              {latestReports.map((r) => (
                <li
                  key={r.id}
                  className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-2"
                >
                  <Link
                    to={`/reports/${r.id}`}
                    className="min-w-0 flex-1 pr-2 text-[13.5px] hover:text-accent"
                  >
                    <span className="font-medium">{r.name}</span>
                    <span className="num ml-2 text-[11.5px] text-ink-soft">{r.code}</span>
                  </Link>
                  <span className="flex min-w-0 flex-wrap items-baseline justify-end gap-x-2 gap-y-0.5 text-[11.5px] text-ink-soft">
                    <span>{r.market}</span>
                    <span className="num shrink-0">{r.report_date}</span>
                    {r.invalid ? (
                      <Badge
                        tone="warning"
                        size="sm"
                        className="shrink-0"
                        title={r.invalid_reason ?? "已标记无效"}
                      >
                        已标记无效
                      </Badge>
                    ) : ratingPaused(r.audit) ? (
                      <Badge tone="danger" size="sm" title={r.audit?.independent_review?.summary}>评级暂缓</Badge>
                    ) : r.audit?.independent_review?.status === "review" ? (
                      <Badge tone="warning" size="sm" title={r.audit.independent_review.summary}>独立复核有疑点</Badge>
                    ) : (
                      r.display_rating && (
                        <Badge tone="outline" size="sm" className="shrink-0">
                          {r.display_rating}
                        </Badge>
                      )
                    )}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="mt-4">
              <EmptyState
                title="研报库待建索引"
                hint="到研报库页点击「刷新索引」，把资产库历史报告与工坊新产出收进台账。"
              />
            </div>
          )}
        </section>

        <section className="col-span-6 min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-[var(--space-panel)] shadow-panel">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg font-semibold">最近研究任务</h2>
            <Link
              to="/research"
              className="inline-flex items-center gap-0.5 text-[12.5px] text-accent hover:underline"
            >
              新建研究
              <Icon name="chevron-right" size={13} />
            </Link>
          </div>
          {jobs.isLoading ? (
            <div className="mt-3 space-y-2">
              {[...Array(3)].map((_, i) => (
                <Skeleton key={i} className="h-7 w-full" />
              ))}
            </div>
          ) : recentJobs.length > 0 ? (
            <ul className="mt-3 divide-y divide-line/60">
              {recentJobs.map((j) => {
                const live = ["queued", "running"].includes(j.status);
                return (
                  <li
                    key={j.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-2 text-[13px]"
                  >
                    <Link
                      to={`/jobs/${j.id}`}
                      className="flex min-w-0 flex-1 items-center gap-2.5 hover:text-accent"
                    >
                      <span className="flex shrink-0 items-center gap-1.5">
                        {live && (
                          <span className="relative flex h-1.5 w-1.5">
                            <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-warning" />
                          </span>
                        )}
                        <Stamp text={JOB_LABEL[j.status] ?? j.status} tone={JOB_TONE[j.status] ?? "gold"} />
                      </span>
                      <span className="min-w-0 truncate">{j.title ?? j.id}</span>
                    </Link>
                    <span className="num shrink-0 text-[11.5px] text-ink-soft">
                      {(j.created_at ?? "").replace("T", " ").slice(5, 16)}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="mt-4">
              <EmptyState
                title="还没有研究任务"
                hint="从上方搜索框开始，或在个股估值页生成一张 grilling 确认单。"
              />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
