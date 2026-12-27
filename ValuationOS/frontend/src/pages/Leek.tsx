import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { LeekCatchUpButton } from "../components/LeekCatchUpButton";
import { LeekCoverage, readingTitle, type ScoreSummary } from "../components/LeekCoverage";
import {
  LeekStatusCard,
  LEEK_STATUS_CN,
  LEEK_TRIGGER_CN,
  cronHuman,
  fmtDT,
  type LeekScheduler,
} from "../components/LeekStatusCard";
import {
  MonthCalendar,
  useLeekCalendar,
  parseISODate,
} from "../components/MonthCalendar";
import { DataQualityPanel, type LeekQuality } from "../components/DataQualityPanel";
import { api } from "../lib/api";
import { useMarketTemperature, zoneLabel } from "../lib/market";
import { TemperatureReview } from "../components/market/TemperatureReview";
import { fmtNum, fmtSigned, toneColor, toneFromLeekScore, toneFromZone } from "../lib/tone";
import { Panel } from "../components/ui/Panel";
import { StateNumber } from "../components/ui/StateNumber";
import { ColorLegend } from "../components/ui/ColorLegend";
import { DetailsBlock } from "../components/ui/DetailsBlock";
import { Icon } from "../components/ui/Icon";
import { Gauge } from "../components/charts/Gauge";
import { Thermometer } from "../components/charts/Thermometer";
import { TrendChart, type TrendSeries } from "../components/charts/TrendChart";
import { FactorBars } from "../components/charts/FactorBars";
import { VaneStrip } from "../components/market/VaneStrip";
import { HistoryMarkers } from "../components/market/HistoryMarkers";
import { VolumeSummaryBar } from "../components/volume/VolumeSummaryBar";

type DayItem = {
  date: string;
  status: string;
  score_summary?: ScoreSummary;
  quality?: LeekQuality | null;
  quality_present?: boolean;
  in_ledger?: boolean;
  created_at?: string | null;
};
type RunItem = {
  id: string;
  date: string;
  trigger: string;
  status: string;
  stage?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
  error?: string | null;
  summary?: unknown;
};
type RunResult = {
  date: string;
  status: string;
  files?: { cjk?: number };
  degraded?: string[];
  quality?: LeekQuality | null;
};
type LeekStatus = {
  latest_date: string | null;
  latest_status: string | null;
  last_trading_day: string | null;
  missing_count: number;
  stale: boolean;
};

function MiniThermos({ item }: { item: DayItem }) {
  const summary = item.score_summary;
  if (!summary) return <span>未记录</span>;
  return (
    <span
      className="inline-flex items-end gap-[3px]"
      role="img"
      aria-label={summary.items.map(readingTitle).join("，")}
    >
      {summary.items.map((s) => {
        if (s.score == null) return <span key={s.key} title={readingTitle(s)} className="text-ink-soft">—</span>;
        const h = Math.max(4, Math.round(s.score * 0.22));
        return (
          <span
            key={s.key}
            title={readingTitle(s)}
            className="w-[7px] rounded-[2px]"
            style={{
              height: h,
              backgroundColor: toneColor(toneFromLeekScore(s.score)),
            }}
          />
        );
      })}
    </span>
  );
}

type TrendMark = "degraded" | "backfill" | null;

/** 台账状态文案：quality 未记录 / 含历史缺口时不写“成功”两字了事。 */
function LedgerStatus({ item }: { item: DayItem }) {
  const archived = item.status === "archived" || item.in_ledger === false;
  if (archived) {
    return (
      <span className="inline-block border border-line bg-paper-deep px-1.5 py-0.5 text-[11px] text-ink-soft">
        历史归档（未入台账）
      </span>
    );
  }
  const q = item.quality;
  const missingQuality = item.quality_present === false;
  const covGap = !!(
    q?.zt_hist_coverage &&
    q.zt_hist_coverage.valid != null &&
    q.zt_hist_coverage.total != null &&
    q.zt_hist_coverage.valid < q.zt_hist_coverage.total
  );
  const hasGap = missingQuality || q?.critical_ok === false || (q?.missing?.length ?? 0) > 0 || covGap || item.score_summary?.mean == null;
  const withGap = item.status === "succeeded" && hasGap;
  const text = withGap
    ? "成功（含历史缺口/降级说明）"
    : (LEEK_STATUS_CN[item.status] ?? item.status);
  const reasons = [
    missingQuality ? "数据质量未记录（旧版本或归档）" : null,
    q?.critical_ok === false ? "关键数据不完整" : null,
    ...(q?.missing ?? []),
    covGap ? `涨停历史覆盖 ${q?.zt_hist_coverage?.valid}/${q?.zt_hist_coverage?.total}` : null,
  ].filter((x): x is string => Boolean(x));
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      <span title={reasons.length ? reasons.join("；") : undefined}>{text}</span>
      {item.score_summary && <span className="num text-[11px] text-ink-soft">有效 {item.score_summary.valid}/{item.score_summary.total}</span>}
      {missingQuality && (
        <span className="border border-line bg-paper-deep px-1 py-0.5 text-[11px] text-ink-soft">
          数据质量未记录
        </span>
      )}
      {!missingQuality && q?.critical_ok === false && (
        <span
          className="border border-warning/50 bg-warning/5 px-1 py-0.5 text-[11px] text-warning"
          title={(q.missing ?? []).join("；")}
        >
          数据不完整
        </span>
      )}
    </span>
  );
}

function triggerTone(trigger: string): string {
  switch (trigger) {
    case "auto":
      return "border-success/50 text-success";
    case "manual":
      return "border-accent/50 text-accent";
    case "catch_up":
    case "retry":
    case "backfill":
      return "border-warning/50 text-warning";
    default:
      return "border-line text-ink-soft";
  }
}

const PILL = "inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] leading-4";

export default function Leek() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState("");
  const [riskA, setRiskA] = useState("");
  const [riskD, setRiskD] = useState("");
  const [manualDay, setManualDay] = useState("");
  const [manualError, setManualError] = useState<string | null>(null);

  const now = useMemo(() => new Date(), []);
  const [viewYear, setViewYear] = useState(now.getFullYear());
  const [viewMonth, setViewMonth] = useState(now.getMonth() + 1);

  const days = useQuery({
    queryKey: ["leek-days"],
    queryFn: () => api<{ items: DayItem[] }>("/leek/days"),
  });
  const status = useQuery({
    queryKey: ["leek-status"],
    queryFn: () => api<LeekStatus>("/leek/status"),
    retry: 0,
    refetchInterval: 60000,
  });
  const scheduler = useQuery({
    queryKey: ["leek-scheduler"],
    queryFn: () => api<LeekScheduler>("/system/leek-scheduler"),
    retry: 0,
    refetchInterval: (q) => (q.state.data?.running ? 5000 : 30000),
  });
  const runs = useQuery({
    queryKey: ["leek-runs", 50],
    queryFn: () => api<RunItem[]>("/leek/runs?limit=50"),
    retry: 0,
    refetchInterval: 30000,
  });
  const market = useMarketTemperature();
  const cal = useLeekCalendar(viewYear, viewMonth);

  const items = days.data?.items ?? [];
  const active = items.filter((d) => d.in_ledger !== false && d.status !== "archived");
  const latest = active[0];
  const latestReportDate = latest?.date ?? null;

  useEffect(() => {
    if (selected || !cal.data || !days.data) return;
    const { today, last_trading_day, days: calDays } = cal.data;
    const todayInfo = calDays.find((d) => d.date === today);
    // 默认展示最近一期已入台账的报告日；没有报告才退到今日/最近交易日。
    const pick =
      latestReportDate ??
      (todayInfo && todayInfo.trading === true
        ? today
        : (last_trading_day ?? calDays.find((d) => d.trading === true)?.date ?? ""));
    if (pick) setSelected(pick);
  }, [cal.data, days.data, selected, latestReportDate]);

  const runByDate = useMemo(() => {
    const map = new Map<string, RunItem>();
    for (const r of runs.data ?? []) {
      if (!map.has(r.date)) map.set(r.date, r);
    }
    return map;
  }, [runs.data]);

  const run = useMutation({
    mutationFn: (m: "live" | "replay" | "backfill") =>
      api<RunResult>("/leek/run", {
        method: "POST",
        body: JSON.stringify({
          date: selected,
          mode: m,
          risk_attack: riskA === "" ? null : Number(riskA),
          risk_defense: riskD === "" ? null : Number(riskD),
        }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leek-days"] });
      qc.invalidateQueries({ queryKey: ["leek-status"] });
      qc.invalidateQueries({ queryKey: ["leek-day"] });
      qc.invalidateQueries({ queryKey: ["leek-scheduler"] });
      qc.invalidateQueries({ queryKey: ["leek-runs"] });
      qc.invalidateQueries({ queryKey: ["leek-calendar"] });
    },
  });

  function selectDate(date: string) {
    const { y, m } = parseISODate(date);
    if (y !== viewYear || m !== viewMonth) {
      setViewYear(y);
      setViewMonth(m);
    }
    setSelected(date);
    setManualDay(date);
    setManualError(null);
  }

  const calDay = cal.data?.days.find((d) => d.date === selected);
  const ledgerItem = items.find((d) => d.date === selected);
  const archived = ledgerItem?.status === "archived" || ledgerItem?.in_ledger === false;
  const hasReport = calDay
    ? calDay.has_report
    : !!(ledgerItem && ledgerItem.in_ledger !== false && ledgerItem.status !== "archived");
  const today = cal.data?.today ?? "";
  const lastTradingDay = cal.data?.last_trading_day ?? status.data?.last_trading_day ?? "";
  const trading = cal.data ? (calDay?.trading ?? null) : null;
  const isFuture = !!today && !!selected && selected > today;
  const canRun = !!selected && !!calDay && !isFuture && trading === true;
  const runMode: "live" | "replay" | "backfill" = !selected
    ? "live"
    : hasReport
      ? selected === lastTradingDay
        ? "live"
        : "replay"
      : selected === lastTradingDay || selected === today
        ? "live"
        : "backfill";

  const selectionSummary = !selected
    ? "日历加载中…"
    : !calDay
      ? `已选 ${selected}（日历加载中…）`
      : `${selected} · ${
          trading === true ? "交易日" : trading === false ? "非交易日" : "交易日历不可用"
        } · ${
          hasReport
            ? `已有报告（${LEEK_STATUS_CN[calDay.status ?? ""] ?? calDay.status ?? "状态未知"}${
                calDay.quality_present ? "" : "，数据质量未记录"
              }）`
            : archived
              ? "历史归档（未入台账）"
              : "无报告"
        }`;

  const actionHint = !selected
    ? "请选择交易日。"
    : cal.isLoading || !calDay
      ? "日历加载中…"
      : isFuture
        ? "未来日期不可运行。"
        : trading === false
          ? "非交易日不可运行。"
          : trading === null
            ? "交易日历不可用，暂不能运行；已有报告仍可打开。"
            : archived
              ? "该日期存在历史归档目录但未入台账；回补会重新生成并写入台账。"
              : hasReport
                ? runMode === "live"
                  ? "最近交易日可重新实时采集（会覆盖当前报告，需确认）。"
                  : "历史日期重新生成使用回放（不触网，读缓存/库内历史）。"
                : runMode === "backfill"
                  ? "早于最近交易日的缺失日期将按历史数据回补，并标注降级。"
                  : "将实时采集收盘数据（约 1–2 分钟）。";

  const runLabel = run.isPending
    ? "运行中…"
    : hasReport
      ? runMode === "live"
        ? "重新生成（实时）"
        : "重新生成（回放）"
      : runMode === "backfill"
        ? "回补生成（降级）"
        : "运行（实时采集）";

  function handleRun() {
    if (!canRun) return;
    if (runMode === "live") {
      const ok = window.confirm(
        `将对 ${selected} 执行实时采集并重新生成报告（约 1–2 分钟，可能覆盖现有报告）。继续？`,
      );
      if (!ok) return;
    }
    run.mutate(runMode);
  }

  function applyManualDay() {
    const v = manualDay.trim();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) {
      setManualError("日期格式应为 YYYY-MM-DD。");
      return;
    }
    setManualError(null);
    selectDate(v);
  }

  // ---- 五温度计数据 ----
  const latestScores = latest?.score_summary?.items ?? [];
  const asc = [...active].slice(0, 20).reverse();
  const marks = new Map<string, TrendMark>();
  for (const d of asc) {
    const r = runByDate.get(d.date);
    let mark: TrendMark = null;
    if (d.status === "degraded" || d.score_summary?.mean == null) {
      mark = "degraded";
    } else if (r?.trigger === "backfill") {
      mark = "backfill";
    }
    marks.set(d.date, mark);
  }
  const degradedCount = asc.filter((d) => marks.get(d.date)).length;
  const markedByShort = Object.fromEntries(
    [...marks.entries()].map(([d, m]) => [d.slice(5), Boolean(m)]),
  );
  const trendSeries: TrendSeries[] = latestScores.map(({ key, name, score }) => {
    return {
      key,
      name,
      color: toneColor(toneFromLeekScore(score)),
      points: asc.map((d) => {
        const s = d.score_summary?.items.find((item) => item.key === key);
        const mark = marks.get(d.date);
        return {
          x: d.date.slice(5),
          y: s?.score ?? null,
          title: `${d.date} · ${s ? readingTitle(s) : name + " 缺失"}${
            mark ? ` · ${mark === "degraded" ? "降级" : "回补"}` : ""
          }`,
        };
      }),
    };
  });

  // ---- 市场温度 ----
  const mt = market.data;
  const mtZoneTone = toneFromZone(mt?.zone?.state, mt?.temp);
  const mtPrevDelta =
    mt?.temp != null && mt.prev_temp != null ? mt.temp - mt.prev_temp : null;
  const mt20Delta =
    mt?.temp != null && mt.temp_20d_ago != null ? mt.temp - mt.temp_20d_ago : null;
  const deltaClass = (v: number | null) =>
    v == null ? "text-ink-soft" : v < 0 ? "text-down" : v > 0 ? "text-up" : "text-ink-soft";
  const deltaText = (v: number | null) =>
    v == null ? "—" : v < 0 ? `↓ ${fmtNum(Math.abs(v), 1)}` : v > 0 ? `↑ +${fmtNum(v, 1)}` : "0.0";

  // ---- 日历前后选择 ----
  const itemIdx = items.findIndex((d) => d.date === selected);
  const olderDate = itemIdx >= 0 ? items[itemIdx + 1]?.date : undefined;
  const newerDate = itemIdx > 0 ? items[itemIdx - 1]?.date : undefined;
  const lastAutoMissing = !scheduler.data?.last_auto_run;

  const qualityChip = (() => {
    if (!latest) return null;
    if (latest.quality_present === false) {
      return <span className={`${PILL} border-warning/50 bg-warning/5 text-warning`}>数据质量未记录</span>;
    }
    if (latest.quality?.critical_ok === false || latest.score_summary?.mean == null) {
      return <span className={`${PILL} border-warning/50 bg-warning/5 text-warning`}>⚠ 含降级/缺口</span>;
    }
    if (latest.status === "degraded") {
      return <span className={`${PILL} border-warning/50 bg-warning/5 text-warning`}>⚠ 降级完成</span>;
    }
    return <span className={`${PILL} border-success/50 bg-success/5 text-success`}>✓ 关键数据齐全</span>;
  })();

  return (
    <div>
      <PageHeader
        seal="韭"
        title="韭菜指数"
        sub="每日市场情绪温度计：五支锚定公式打分，可复算、可回测。"
        right={
          <span className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-soft">
            <span
              className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                scheduler.data?.scheduler_running ? "bg-success" : "bg-danger"
              }`}
            />
            <span>
              自动 · {cronHuman(scheduler.data?.cron)}
              {scheduler.data?.next_run ? (
                <>
                  {" "}
                  · 下次 <span className="num">{fmtDT(scheduler.data.next_run)}</span>
                </>
              ) : null}
            </span>
            {scheduler.data?.running && (
              <span className="flex items-center gap-1.5 text-warning">
                <span className="relative flex h-1.5 w-1.5">
                  <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-warning" />
                </span>
                运行中{scheduler.data.running_stage ? ` · ${scheduler.data.running_stage}` : ""}
              </span>
            )}
          </span>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-x-2 gap-y-1.5">
        {qualityChip}
        {status.data?.stale && (
          <span className={`${PILL} border-warning/50 bg-warning/5 text-warning`}>
            过期：缺 {status.data.missing_count} 个交易日
          </span>
        )}
        {status.data?.stale && <LeekCatchUpButton date={status.data.last_trading_day} />}
        <VolumeSummaryBar variant="inline" />
        <span className="text-[11.5px] text-ink-soft">
          最近报告 <b className="num text-ink">{latest?.date ?? "—"}</b>
          {latest ? ` · ${LEEK_STATUS_CN[latest.status] ?? latest.status}` : ""}
        </span>
        {latest && (
          <Link to={`/leek/${latest.date}`} className="text-[11.5px] text-accent hover:underline">
            查看报告 →
          </Link>
        )}
      </div>

      <div className="grid min-w-0 grid-cols-12 gap-4 max-[900px]:grid-cols-1">
        <Panel
          className="col-span-5 flex flex-col max-[900px]:col-span-1"
          title="大霄市场温度"
          sub="沪深300 五因子 · 本地复算 · 0–100"
        >
          {market.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-2/3" />
              <Skeleton className="h-[120px] w-full" />
              <Skeleton className="h-5 w-full" />
            </div>
          ) : market.isError || !mt?.available || mt.temp == null ? (
            <div className="rounded border border-warning/50 bg-warning/5 px-3 py-2 text-[12px] leading-5 text-warning">
              市场温度暂不可用（待刷新/未验证），不显示假值。
              {market.isError && <div className="mt-1 text-[11px] text-ink-soft">{String(market.error)}</div>}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-end justify-between gap-x-3 gap-y-1">
                <StateNumber value={mt.temp} unit="/100" tone={mtZoneTone} size="xl" />
                <span
                  className="rounded border px-2 py-0.5 text-[11.5px] font-medium"
                  style={{
                    color: toneColor(mtZoneTone),
                    borderColor: toneColor(mtZoneTone),
                  }}
                >
                  {zoneLabel(mt.zone)}
                  {mt.zone?.range ? ` · ${mt.zone.range}` : ""}
                </span>
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[11.5px]">
                <span className="text-ink-soft">
                  较前一日{" "}
                  <span className={`num font-medium ${deltaClass(mtPrevDelta)}`}>{deltaText(mtPrevDelta)}</span>
                  <span className="num ml-0.5 text-[11px]">（{fmtNum(mt.prev_temp, 1)}）</span>
                </span>
                <span className="text-ink-soft">
                  近 20 日{" "}
                  <span className={`num font-medium ${deltaClass(mt20Delta)}`}>{deltaText(mt20Delta)}</span>
                  <span className="num ml-0.5 text-[11px]">（{fmtNum(mt.temp_20d_ago, 1)}）</span>
                </span>
                <span className="text-ink-soft">
                  沪深300 <b className="num text-ink">{fmtNum(mt.close, 2)}</b> · PE{" "}
                  <b className="num text-ink">{fmtNum(mt.pe_ttm, 2)}</b>
                </span>
              </div>
              <div className="mt-2 grid min-w-0 items-center gap-3 min-[1100px]:grid-cols-[170px_minmax(0,1fr)] max-[1100px]:grid-cols-1">
                <Gauge value={mt.temp} tone={mtZoneTone} className="chart-shell max-w-[210px]" />
                <FactorBars factors={mt.factors} weights={mt.weights} className="chart-shell" />
              </div>
              <p className="mt-1 text-[11px] leading-4 text-ink-soft">
                0–25 低位 · 25–45 偏低 · 45–65 中性 · 65–85 偏高 · 85–100 高位
              </p>
              <div className="mt-1 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 text-[11px] text-ink-soft">
                <span>
                  本地复算 <b className="num text-ink">{fmtNum(mt.temp, 1)}</b> · 网站参考{" "}
                  <b className="num">{fmtNum(mt.reference?.site_temp, 1)}</b>
                  {mt.reference?.site_date ? `（${mt.reference.site_date}）` : ""}
                </span>
                <span>参考值非本站实时，以本地五因子为准</span>
              </div>
              <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
                位置标注/研究参考，不构成买卖建议。{mt.disclaimer ?? "历史数据标注，不构成投资建议。"}
              </p>
              <DetailsBlock title="口径与来源" summary="五因子权重 30/20/15/25/10 · PE 10 年窗口" className="mt-2">
                <ul className="list-disc space-y-0.5 pl-4 text-[11px] leading-5">
                  {(mt.notes ?? []).map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
                <p className="mt-1">来源：{mt.source ?? "—"}</p>
                {mt.reference?.url && (
                  <p className="mt-1">
                    网站参考：{mt.reference.url}（{mt.reference.site_date}，仅参考）
                  </p>
                )}
                <p className="mt-1 text-[11px]">历史数据标注，不构成投资建议。</p>
                <HistoryMarkers
                  markers={mt.history_markers}
                  stats={mt.marker_stats}
                  note={mt.marker_note}
                  source={mt.marker_source}
                  className="mt-2 border-t border-panel-line/60 pt-2"
                />
              </DetailsBlock>
            </>
          )}
        </Panel>

        <Panel
          className="col-span-7 flex flex-col max-[900px]:col-span-1"
          title="五温度计"
          sub={latest ? `数据日 ${latest.date} · 五支锚定公式打分（0–100）` : "暂无数据"}
          action={
            latest && (
              <Link to={`/leek/${latest.date}`} className="text-[11.5px] text-accent hover:underline">
                查看报告 →
              </Link>
            )
          }
        >
          {days.isLoading ? (
            <div className="grid grid-cols-5 gap-2 max-[700px]:grid-cols-1">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-40" />
              ))}
            </div>
          ) : latest ? (
            <>
              <div className="grid min-w-0 grid-cols-5 gap-2 max-[700px]:grid-cols-1">
                {latestScores.map((s) => {
                  return (
                    <Thermometer
                      key={s.key}
                      name={s.name}
                      value={s.score}
                      label={s.state === "partial" ? "估算" : s.label}
                      tone={toneFromLeekScore(s.score)}
                      className="chart-shell rounded-[var(--radius-control)] border border-panel-line/60 bg-panel-soft px-1.5 py-2 max-[700px]:px-2.5 max-[700px]:py-2"
                    />
                  );
                })}
              </div>
              <div className="mt-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-t border-panel-line/60 pt-2">
                <LeekCoverage summary={latest.score_summary} />
                <ColorLegend />
              </div>
            </>
          ) : (
            <EmptyState
              title="还没有复盘记录"
              hint="在下方日历中选择最近交易日运行；首期建议先用最近交易日验证。"
            />
          )}
        </Panel>
      </div>

      <TemperatureReview updatedAt={mt?.updated_at} />

      {mt?.vanes && (
        <div className="mt-4">
          <Panel
            title="四大风向标"
            sub="本地 2/4 有数据；增减持/社保未接入，不引用外部定性值"
          >
            <VaneStrip vanes={mt.vanes} />
          </Panel>
        </div>
      )}

      {asc.length >= 2 && latest && (
        <div className="mt-4">
          <Panel
            title="五温度计历史走势"
            sub={`${asc[0].date} → ${asc[asc.length - 1].date} · 近 ${asc.length} 期中 ${degradedCount} 期含降级/回补 · 样本少，趋势仅供参考`}
          >
            <TrendChart
              series={trendSeries}
              marked={markedByShort}
              height={220}
              ariaLabel="五温度计历史走势"
              className="chart-shell"
            />
            <p className="mt-2 text-[11px] leading-4 text-ink-soft">
              50° 为中线，空心点和虚线连段表示降级或回补。缺失项断线，图例显示最新一期。历史归档期不计入。
            </p>
          </Panel>
        </div>
      )}

      <div className="mt-4">
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => olderDate && selectDate(olderDate)}
                disabled={!olderDate}
                className="btn btn-outline btn-sm min-h-[36px] gap-0.5"
              >
                <Icon name="chevron-left" size={12} />
                上一期
              </button>
              <span className="min-w-0 text-[12.5px]">
                <b className="num text-[14px]">{selected || "—"}</b>
                <span className="ml-2 text-[11.5px] text-ink-soft">{selectionSummary.replace(selected, "").replace(/^ · /, "")}</span>
              </span>
              <button
                type="button"
                onClick={() => newerDate && selectDate(newerDate)}
                disabled={!newerDate}
                className="btn btn-outline btn-sm min-h-[36px] gap-0.5"
              >
                下一期
                <Icon name="chevron-right" size={12} />
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {hasReport && selected && (
                <Link
                  to={`/leek/${selected}`}
                  className="btn btn-primary min-h-[40px] font-display tracking-[0.08em]"
                >
                  查看报告
                </Link>
              )}
              <a href="#leek-calendar" className="btn btn-outline min-h-[40px] text-[12px]">
                日历 / 运行
              </a>
            </div>
          </div>
        </Panel>
      </div>

      <div className="mt-4 space-y-2.5">
        <details
          id="leek-calendar"
          className="fold-block min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft"
        >
          <summary className="flex min-h-[44px] cursor-pointer select-none items-center justify-between gap-2 px-3 py-2 text-[12px]">
            <span className="font-medium text-ink">日历与运行</span>
            <span className="min-w-0 flex-1 truncate text-[11px] text-ink-soft">
              默认最近交易日；有报告可查看/回放，无报告可实时运行或降级回补
            </span>
            <Icon name="chevron-down" size={14} className="fold-chevron shrink-0 text-ink-soft" />
          </summary>
          <div className="space-y-4 border-t border-panel-line/60 px-3 pb-3 pt-3">
            <MonthCalendar
              year={viewYear}
              month={viewMonth}
              onMonthChange={(y, m) => {
                setViewYear(y);
                setViewMonth(m);
              }}
              selected={selected}
              onSelect={selectDate}
              latestReportDate={latestReportDate}
            />

            <div className="border-t border-panel-line/60 pt-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="text-[13.5px] font-medium">运行与报告</h3>
                  <p className="mt-1 text-[12px] leading-5 text-ink-soft">{selectionSummary}</p>
                  <p className="mt-1 text-[11px] leading-5 text-ink-soft/85">{actionHint}</p>
                </div>
                <button
                  type="button"
                  onClick={handleRun}
                  disabled={!canRun || run.isPending}
                  title={!canRun ? actionHint : runMode === "live" ? "最近交易日实时采集（会先确认）" : runMode === "backfill" ? "历史回补（降级标注）" : "回放（不触网）"}
                  className={`btn min-h-[44px] px-5 font-display tracking-[0.08em] ${
                    hasReport ? "btn-outline" : "btn-primary"
                  }`}
                >
                  {runLabel}
                </button>
              </div>
              {run.isPending && (
                <p className="mt-3 flex items-center gap-2 text-[12.5px] text-ink-soft">
                  <span className="relative flex h-2 w-2">
                      <span className="relative inline-flex h-2 w-2 rounded-full bg-warning" />
                  </span>
                  运行中：live 约 1–2 分钟，回放通常更快；完成后自动刷新。
                </p>
              )}
              {run.isError && (
                <p className="mt-3 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-[12.5px] text-danger">
                  运行失败：{String(run.error)}
                </p>
              )}
              {run.isSuccess && (
                <p className="mt-3 text-[12.5px] text-success" role="status">
                  已完成 {run.data.date}（{LEEK_STATUS_CN[run.data.status] ?? run.data.status}）· 可见中文{" "}
                  {run.data.files?.cjk ?? "—"} 字
                  {run.data.degraded?.length ? ` · 含降级/缺口 ${run.data.degraded.length} 条` : ""}
                </p>
              )}
              <details className="mt-3 border-t border-panel-line/60 pt-2 text-[12px] text-ink-soft">
                <summary className="cursor-pointer select-none text-[11.5px]">
                  高级选项 / 手动输入日期（回退）
                </summary>
                <div className="mt-2 flex flex-wrap items-end gap-3">
                  <label className="text-[12.5px]">
                    <span className="text-ink-soft">手动输入日期</span>
                    <input
                      value={manualDay}
                      onChange={(e) => setManualDay(e.target.value)}
                      className="num mt-1 block rounded-[var(--radius-control)] border border-line bg-card px-2.5 py-1.5 text-[13px]"
                      placeholder="YYYY-MM-DD"
                      aria-label="手动输入日期"
                    />
                  </label>
                  <button type="button" onClick={applyManualDay} className="btn btn-outline btn-sm">
                    应用日期
                  </button>
                  <label className="text-[12.5px]">
                    <span className="text-ink-soft">进攻组%（可选）</span>
                    <input
                      value={riskA}
                      onChange={(e) => setRiskA(e.target.value)}
                      className="num mt-1 block w-24 rounded-[var(--radius-control)] border border-line bg-card px-2.5 py-1.5 text-[13px]"
                      placeholder="-2.3"
                    />
                  </label>
                  <label className="text-[12.5px]">
                    <span className="text-ink-soft">防御组%（可选）</span>
                    <input
                      value={riskD}
                      onChange={(e) => setRiskD(e.target.value)}
                      className="num mt-1 block w-24 rounded-[var(--radius-control)] border border-line bg-card px-2.5 py-1.5 text-[13px]"
                      placeholder="-0.4"
                    />
                  </label>
                </div>
                {manualError && (
                  <p className="mt-2 text-[12px] text-danger" role="alert">
                    {manualError}
                  </p>
                )}
                <p className="mt-2 text-[11px] leading-5">
                  运行模式由日期与报告状态自动判定：最近交易日/今天用 live，历史报告用回放，
                  更早的缺失日期用历史回补（降级标注）。手输日期仅作日历不可用时的回退。
                </p>
              </details>
            </div>
          </div>
        </details>

        <DetailsBlock title="运行与调度" summary="自动 15:10 · 最近报告 · 补跑/重试">
          <LeekStatusCard variant="full" />
        </DetailsBlock>

        <DetailsBlock
          title="数据完整性"
          summary={
            latest
              ? latest.quality?.critical_ok && latest.score_summary?.mean != null
                ? "关键数据齐全（明细与来源）"
                : "含降级/缺口，点击查看明细"
              : "暂无记录"
          }
        >
          <DataQualityPanel quality={latest?.quality} present={latest?.quality_present} />
        </DetailsBlock>

        <DetailsBlock
          title="历史台账"
          summary={`${items.length} 条记录 · 来源取自运行台账（自 12-09 启用）`}
        >
          <div className="overflow-x-auto">
            <table className="ledger-table w-full min-[700px]:min-w-[720px]">
              <thead>
                <tr className="border-b border-panel-line text-left text-ink-soft">
                  <th className="py-2">日期</th>
                  <th>状态 / 数据质量</th>
                  <th>来源</th>
                  <th className="hidden min-[700px]:table-cell">
                    五温度计（热度 / 赚钱 / 讨论 / 恐贪 / 偏好）
                  </th>
                  <th className="text-right">报告</th>
                </tr>
              </thead>
              <tbody>
                {days.isLoading &&
                  [...Array(2)].map((_, i) => (
                    <tr key={i}>
                      <td colSpan={5} className="py-2">
                        <Skeleton className="h-7 w-full" />
                      </td>
                    </tr>
                  ))}
                {items.map((item) => {
                  const isArchived = item.status === "archived" || item.in_ledger === false;
                  const runRec = runByDate.get(item.date);
                  return (
                    <tr key={item.date} className="border-b border-panel-line/60 hover:bg-panel-soft">
                      <td className="num py-2">{item.date}</td>
                      <td className="pr-3">
                        <LedgerStatus item={item} />
                      </td>
                      <td className="pr-3">
                        {isArchived ? (
                          <span className="text-ink-soft">—</span>
                        ) : runRec ? (
                          <span
                            className={`inline-block border px-1.5 py-0.5 text-[11px] ${triggerTone(runRec.trigger)}`}
                            title={`run ${runRec.id} · ${runRec.status}`}
                          >
                            {LEEK_TRIGGER_CN[runRec.trigger] ?? runRec.trigger}
                          </span>
                        ) : (
                          <span className="text-[11px] text-ink-soft" title="运行台账自 2026-12-09 启用，更早记录没有 run 明细">
                            台账启用前/未知
                          </span>
                        )}
                      </td>
                      <td className="hidden py-1.5 min-[700px]:table-cell">
                        {isArchived ? (
                          <span className="text-[11.5px] text-ink-soft">未入台账（不展示分数）</span>
                        ) : (
                          <MiniThermos item={item} />
                        )}
                      </td>
                      <td className="text-right">
                        {isArchived ? (
                          <span className="text-[11.5px] text-ink-soft">未入台账</span>
                        ) : (
                          <Link to={`/leek/${item.date}`} className="text-accent hover:underline">
                            查看 →
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {!days.isLoading && !items.length && (
                  <tr>
                    <td colSpan={5} className="py-4 text-ink-soft">
                      暂无记录
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {scheduler.data && lastAutoMissing && (
            <p className="mt-2 text-[11px] leading-5">
              说明：当前尚未记录到自动运行（last_auto_run=null）；上方“最近报告”是报告日期，不等于自动任务成功。
            </p>
          )}
        </DetailsBlock>
      </div>
    </div>
  );
}
