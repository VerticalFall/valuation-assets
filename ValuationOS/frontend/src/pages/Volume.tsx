import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Panel } from "../components/ui/Panel";
import { StateNumber } from "../components/ui/StateNumber";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { Skeleton } from "../components/Skeleton";
import { VolumeChart } from "../components/volume/VolumeChart";
import { VolumeIndexChart } from "../components/volume/VolumeIndexChart";
import { VolumeStats } from "../components/volume/VolumeStats";
import { ExtremeEvents } from "../components/volume/ExtremeEvents";
import { MarginPanel } from "../components/volume/MarginPanel";
import { api, apiErrorMessage } from "../lib/api";
import { useMarketTemperature } from "../lib/market";
import { fmtNum, toneColor, toneFromLeekScore } from "../lib/tone";
import type { ScoreSummary } from "../components/LeekCoverage";
import {
  VOLUME_DISCLAIMER,
  VOLUME_RANGES,
  fmtUpdatedAt,
  pctTone,
  startVolumeRefresh,
  useVolumeOverview,
  useVolumeRefreshStatus,
  volumeStatusTag,
  type VolumeLatest,
  type VolumeRange,
} from "../lib/volume";

type LeekDayLite = {
  date: string;
  scores?: { key: string; name: string; score: number; label: string }[];
  score_summary?: ScoreSummary;
};

function ReadoutCell({
  label,
  note,
  children,
  className = "",
}: {
  label: string;
  note?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`min-w-0 bg-panel px-3 py-2.5 ${className}`}>
      <div className="truncate text-[11px] leading-4 text-ink-soft">{label}</div>
      <div className="mt-0.5 flex min-w-0 flex-wrap items-baseline gap-x-1">{children}</div>
      {note && <div className="mt-0.5 truncate text-[11px] leading-3 text-ink-soft">{note}</div>}
    </div>
  );
}

function KpiCell({
  label,
  note,
  children,
}: {
  label: string;
  note: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel px-3 py-2.5 shadow-panel">
      <div className="truncate text-[11px] leading-4 text-ink-soft">{label}</div>
      <div className="mt-1 flex min-w-0 flex-wrap items-baseline">{children}</div>
      <div className="mt-0.5 truncate text-[11px] leading-3 text-ink-soft">{note}</div>
    </div>
  );
}

function ratioVs(total: number | null | undefined, ma: number | null | undefined): string {
  if (total == null || ma == null || !Number.isFinite(total) || !Number.isFinite(ma) || ma === 0) {
    return "—";
  }
  return `${fmtNum(total / ma, 2)}×`;
}

function Tag({
  label,
  color,
  title,
}: {
  label: string;
  color: string;
  title?: string;
}) {
  return (
    <span
      className="inline-flex items-center border px-2 py-0.5 text-[11.5px] font-medium leading-4"
      style={{ color, borderColor: color }}
      title={title}
    >
      {label}
    </span>
  );
}

function RelatedReadings() {
  const leek = useQuery({
    queryKey: ["leek-days"],
    queryFn: () => api<{ items: LeekDayLite[] }>("/leek/days"),
    retry: 0,
    staleTime: 60000,
  });
  const market = useMarketTemperature();
  // 统一消费 score_summary：旧归档原始 scores 中的 50 可能是缺失占位，不能当读数。
  const heat = leek.data?.items?.[0]?.score_summary?.items?.find((s) => s.key === "market_heat");
  const temp = market.data?.temp;

  return (
    <Panel
      className="mt-4"
      title="相关读数"
      sub="各页独立加载；市场温度的 heat 为沪深300 成分股成交额口径，与本页两市成交额不同"
      ariaLabel="相关读数"
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[12px]">
        <Link
          to="/leek"
          data-volume-related="leek"
          className="group inline-flex items-baseline gap-1.5 text-ink-soft transition-colors hover:text-ink"
        >
          韭菜市场热度
          <b className="num text-[18px]" style={{ color: toneColor(toneFromLeekScore(heat?.score)) }}>
            {heat?.score ?? "—"}
          </b>
          <span>{heat?.label ?? "（独立加载）"}</span>
          <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
            →
          </span>
        </Link>
        <Link
          to="/"
          data-volume-related="market"
          className="group inline-flex items-baseline gap-1.5 text-ink-soft transition-colors hover:text-ink"
        >
          大霄市场温度
          <b className="num text-[18px] text-ink">{fmtNum(temp, 1)}</b>
          <span>/100</span>
          <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
            →
          </span>
        </Link>
      </div>
    </Panel>
  );
}

export default function Volume() {
  const [range, setRange] = useState<VolumeRange>("1y");
  const [showIndex, setShowIndex] = useState(true);
  const [showExtremes, setShowExtremes] = useState(true);
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshMsg, setRefreshMsg] = useState<string | null>(null);
  const refreshSince = useRef(0);
  const qc = useQueryClient();

  const overview = useVolumeOverview(range);
  const d = overview.data;
  const latest: VolumeLatest | null = d?.latest ?? null;
  const l = latest;
  const series = d?.series;
  const hasSeries = Boolean(d?.available && series && series.dates.length >= 2);
  const statusTag = volumeStatusTag(l?.pct_1y);
  const rangeLabel = VOLUME_RANGES.find((r) => r.key === range)?.label ?? range;

  const statusQ = useVolumeRefreshStatus(refreshing);

  useEffect(() => {
    setHoverIndex(null);
  }, [range]);

  useEffect(() => {
    if (!refreshing) return;
    const s = statusQ.data;
    if (!s || s.running) return;
    // 只用“启动之后获取”的状态，避免读到上一次的旧缓存。
    if (statusQ.dataUpdatedAt < refreshSince.current) return;
    setRefreshing(false);
    qc.invalidateQueries({ queryKey: ["volume-overview"] });
    const run = s.last_run;
    if (run?.status === "succeeded") {
      setRefreshMsg("刷新完成，读数与序列已更新。");
    } else if (run?.status === "degraded") {
      setRefreshMsg("刷新完成（部分降级）：数据源可能不完整，旧数据已保留。");
    } else if (run?.status === "failed") {
      setRefreshMsg(`刷新失败：${(run.error ?? "数据源不可用").slice(0, 120)}`);
    } else {
      setRefreshMsg("刷新结束。");
    }
  }, [refreshing, statusQ.data, statusQ.dataUpdatedAt, qc]);

  async function handleRefresh() {
    if (refreshing) return;
    const confirmed = window.confirm(
      "刷新两市量能 + 融资余额？将抓取腾讯证券最近约 60 天日线，并补最近约 60 天交易所融资余额（通常约 10 秒；首次/回补时更久），不会触发研究/韭菜/国家队任务。",
    );
    if (!confirmed) return;
    setRefreshMsg(null);
    try {
      await startVolumeRefresh();
      refreshSince.current = Date.now();
      setRefreshing(true);
      setRefreshMsg("刷新已启动，正在抓取…");
    } catch (err) {
      const msg = apiErrorMessage(err, "刷新启动失败");
      setRefreshMsg(
        /409/.test(err instanceof Error ? err.message : String(err))
          ? `已有刷新任务在运行：${msg}`
          : `刷新未启动：${msg}`,
      );
    }
  }

  const headerRight = (
    <div className="flex max-w-full flex-col items-end gap-1.5 text-[11.5px] text-ink-soft max-[700px]:items-start">
      <div className="flex flex-wrap items-center justify-end gap-x-2.5 gap-y-1 max-[700px]:justify-start">
        <span>
          数据日 <b className="num text-[13px] text-ink">{d?.as_of ?? "—"}</b>
        </span>
        {d?.updated_at && (
          <span>
            更新 <span className="num">{fmtUpdatedAt(d.updated_at)}</span>
          </span>
        )}
        {d?.stale && (
          <Badge tone="warning" size="sm" title={d.stale_reason ?? undefined}>
            stale{d.stale_reason ? " · 待刷新" : ""}
          </Badge>
        )}
      </div>
      <button
        type="button"
        onClick={handleRefresh}
        disabled={refreshing}
        data-volume-refresh
        title="抓取腾讯证券最近约 60 天日线 + 交易所融资余额（通常约 10 秒）；不触发研究/韭菜/国家队"
        className="btn btn-outline btn-sm"
      >
        <Icon name="refresh" size={13} />
        {refreshing ? "刷新中…" : "手动刷新"}
      </button>
    </div>
  );

  return (
    <div data-volume-page>
      <PageHeader
        seal="量"
        title="两市量能"
        sub="A股每日成交额（俗称成交量）· 沪市+深市股票成交额，含 B 股，不含北交所/基金/债券"
        right={headerRight}
      />

      {refreshMsg && (
        <div
          role="status"
          data-volume-refresh-msg
          className="mb-3 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-3 py-2 text-[11.5px] leading-5 text-ink-soft"
        >
          {refreshMsg}
        </div>
      )}

      {overview.isLoading ? (
        <div className="space-y-4" aria-busy="true">
          <Skeleton className="h-[86px] w-full" />
          <div className="grid grid-cols-3 gap-3 max-[900px]:grid-cols-2">
            {[...Array(6)].map((_, i) => (
              <Skeleton key={i} className="h-[72px] w-full" />
            ))}
          </div>
          <Skeleton className="h-[400px] w-full" />
        </div>
      ) : overview.isError ? (
        <Panel title="量能数据" sub="独立加载失败，不影响其他页面与模块">
          <div className="rounded border border-warning/50 bg-warning/5 px-3 py-2.5 text-[12px] leading-5 text-warning">
            两市量能暂不可用：{apiErrorMessage(overview.error, "接口待确认")}。
          </div>
          <button
            type="button"
            onClick={() => overview.refetch()}
            className="btn btn-outline btn-sm mt-2 min-h-[32px]"
          >
            重试
          </button>
        </Panel>
      ) : !d?.available ? (
        <Panel title="量能数据尚未初始化">
          <div className="rounded border border-dashed border-panel-line px-3 py-6 text-center text-[12px] leading-6 text-ink-soft">
            量能数据尚未初始化；点击右上「手动刷新」回补最近约 5 年日线（约 5 秒）。
            <br />
            初始化完成后自动计算分位、均线与极值事件；不显示假曲线。
          </div>
        </Panel>
      ) : (
        <>
          <div
            className="mb-4 grid grid-cols-6 gap-px overflow-hidden rounded-[var(--radius-panel)] border border-panel-line bg-panel-line/60 shadow-panel max-[1050px]:grid-cols-3 max-[560px]:grid-cols-2"
            data-volume-readout
          >
            <ReadoutCell label="最新成交额" note={`沪 ${fmtNum(l?.sh_yi, 1)} + 深 ${fmtNum(l?.sz_yi, 1)} 亿`}>
              <StateNumber value={l?.total_yi} unit="亿" size="md" digits={1} />
            </ReadoutCell>
            <ReadoutCell label="1 年分位" note="近 250 个交易日">
              <StateNumber
                value={l?.pct_1y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_1y)}
              />
            </ReadoutCell>
            <ReadoutCell label="3 年分位" note="近 750 个交易日">
              <StateNumber
                value={l?.pct_3y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_3y)}
              />
            </ReadoutCell>
            <ReadoutCell label="5 年分位" note="近 1250 个交易日">
              <StateNumber
                value={l?.pct_5y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_5y)}
              />
            </ReadoutCell>
            <ReadoutCell label="同比" note="较去年同交易日">
              <StateNumber
                value={l?.yoy_pct}
                unit="%"
                size="sm"
                digits={1}
                signed
                tone="ink"
              />
            </ReadoutCell>
            <ReadoutCell label="量能状态" note="按 1 年分位；颜色只表示温度">
              <Tag
                label={statusTag.label}
                color={toneColor(statusTag.tone)}
                title="≥80% 放量、≤20% 缩量；不表示涨跌方向"
              />
              {d?.stale && (
                <span className="ml-1 border border-warning/50 bg-warning/5 px-1 py-0.5 text-[11px] text-warning">
                  stale
                </span>
              )}
            </ReadoutCell>
          </div>

          <div
            className="mb-4 grid grid-cols-3 gap-3 max-[900px]:grid-cols-2"
            data-volume-kpi
          >
            <KpiCell label="最新成交额" note={`沪 ${fmtNum(l?.sh_yi, 1)} + 深 ${fmtNum(l?.sz_yi, 1)} 亿`}>
              <StateNumber value={l?.total_yi} unit="亿" size="sm" digits={1} />
            </KpiCell>
            <KpiCell label="量比（前 20 日均值）" note="最新 ÷ 前 20 日均值（不含当日）">
              <StateNumber value={l?.ratio20_pct} unit="%" size="sm" digits={1} />
            </KpiCell>
            <KpiCell label="z (250 日)" note="相对前 250 日均值/标准差">
              <StateNumber value={l?.z_250} size="sm" digits={2} signed />
            </KpiCell>
            <KpiCell label="MA20" note={`最新 ${ratioVs(l?.total_yi, l?.ma20_yi)}`}>
              <StateNumber value={l?.ma20_yi} unit="亿" size="sm" digits={1} />
            </KpiCell>
            <KpiCell label="MA60" note={`最新 ${ratioVs(l?.total_yi, l?.ma60_yi)}`}>
              <StateNumber value={l?.ma60_yi} unit="亿" size="sm" digits={1} />
            </KpiCell>
            <KpiCell label="MA250" note={`最新 ${ratioVs(l?.total_yi, l?.ma250_yi)}`}>
              <StateNumber value={l?.ma250_yi} unit="亿" size="sm" digits={1} />
            </KpiCell>
          </div>

          <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            <div
              role="group"
              aria-label="时间范围"
              className="inline-flex flex-wrap gap-1 rounded-[var(--radius-chip)] border border-line bg-paper-deep/60 p-1"
            >
              {VOLUME_RANGES.map((r) => (
                <button
                  key={r.key}
                  type="button"
                  data-volume-range={r.key}
                  aria-pressed={range === r.key}
                  onClick={() => setRange(r.key)}
                  className="chip min-h-[30px] border-transparent bg-transparent"
                >
                  {r.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-ink-soft">
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={showIndex}
                  onChange={(e) => setShowIndex(e.target.checked)}
                  data-volume-toggle-index
                  className="h-3.5 w-3.5 accent-[color:var(--color-accent)]"
                />
                显示上证指数对照
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={showExtremes}
                  onChange={(e) => setShowExtremes(e.target.checked)}
                  data-volume-toggle-extremes
                  className="h-3.5 w-3.5 accent-[color:var(--color-accent)]"
                />
                显示极值事件
              </label>
            </div>
          </div>

          <Panel
            title={`两市成交额 · ${rangeLabel}`}
            sub={
              hasSeries && series
                ? `${series.dates[0]} → ${series.dates[series.dates.length - 1]} · ${series.dates.length} 个交易日点${
                    range === "1y" ? "" : "（降采样 ≤520 点）"
                  } · 均线在全序列计算后截取`
                : "序列不足"
            }
            action={<span className="text-[11px] text-ink-soft">单位：亿元 / 点</span>}
            ariaLabel="两市成交额主图与上证指数副图"
          >
            {hasSeries && series ? (
              <>
                <div className="chart-shell">
                  <VolumeChart
                    range={range}
                    series={series}
                    extremes={d.extremes ?? []}
                    latest={latest}
                    showExtremes={showExtremes}
                    showXLabels={!showIndex}
                    hoverIndex={hoverIndex}
                    onHoverIndex={setHoverIndex}
                  />
                </div>
                {showIndex && series.sh_close.some((v) => v != null) && (
                  <div className="chart-shell mt-1 border-t border-panel-line/60 pt-1.5">
                    <VolumeIndexChart
                      dates={series.dates}
                      closes={series.sh_close}
                      hoverIndex={hoverIndex}
                      onHoverIndex={setHoverIndex}
                    />
                  </div>
                )}
                <p className="mt-2 text-[11px] leading-4 text-ink-soft">
                  颜色只表示量能温度，不表示涨跌；红橙=活跃/放量，青绿=清淡/缩量。悬停或点按图表查看日期、成交额、分位（近似）、z、MA20/60/250 与上证收盘；3/5
                  年图为降采样，分位/z 为图内近似，精确分位以读数条为准。
                </p>
                <p className="mt-1 text-[11px] leading-4 text-ink-soft">
                  {VOLUME_DISCLAIMER}
                </p>
              </>
            ) : (
              <div className="rounded border border-dashed border-panel-line px-3 py-10 text-center text-[11.5px] text-ink-soft">
                序列不足 2 个交易日，暂不绘图；可稍后手动刷新。
              </div>
            )}
          </Panel>

          <MarginPanel
            range={range}
            volumeAsOf={d.as_of ?? null}
            className="mt-4"
          />

          <div className="mt-4 grid grid-cols-12 gap-4 max-[900px]:grid-cols-1">
            <div className="col-span-7 min-w-0 max-[900px]:col-span-1">
              <ExtremeEvents extremes={d.extremes ?? []} />
            </div>
            <div className="col-span-5 min-w-0 max-[900px]:col-span-1">
              <VolumeStats
                stats={d.stats}
                latest={latest}
                range={range}
                caliber={d.caliber}
                source={d.source}
                disclaimer={VOLUME_DISCLAIMER}
                quality={d.quality}
                stale={Boolean(d.stale)}
                staleReason={d.stale_reason}
                asOf={d.as_of}
                updatedAt={d.updated_at}
              />
            </div>
          </div>

          <RelatedReadings />
        </>
      )}
    </div>
  );
}
