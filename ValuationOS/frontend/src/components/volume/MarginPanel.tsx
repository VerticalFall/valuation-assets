import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { fmtNum, fmtSigned } from "../../lib/tone";
import { pctTone, VOLUME_RANGES, type VolumeRange } from "../../lib/volume";
import { MARGIN_DISCLAIMER, useMarginOverview } from "../../lib/margin";
import { Panel } from "../ui/Panel";
import { StateNumber } from "../ui/StateNumber";
import { Skeleton } from "../Skeleton";
import { MarginChart } from "./MarginChart";

function Cell({
  label,
  note,
  children,
}: {
  label: string;
  note?: string;
  children: ReactNode;
}) {
  return (
    <div className="min-w-0 bg-panel px-3 py-2.5">
      <div className="truncate text-[11px] leading-4 text-ink-soft">{label}</div>
      <div className="mt-0.5 flex min-w-0 flex-wrap items-baseline gap-x-1">{children}</div>
      {note && <div className="mt-0.5 truncate text-[11px] leading-3 text-ink-soft">{note}</div>}
    </div>
  );
}

/**
 * /volume 两市融资余额面板：成交额主图之后、极端事件之前。
 * 独立请求 /api/margin/overview（range 跟随页面），独立 y 轴，不与成交额叠加/双轴。
 */
export function MarginPanel({
  range,
  volumeAsOf,
  className = "",
}: {
  range: VolumeRange;
  volumeAsOf?: string | null;
  className?: string;
}) {
  const [showComponents, setShowComponents] = useState(true);
  const q = useMarginOverview(range);
  const d = q.data;
  const l = d?.latest ?? null;
  const series = d?.series;
  const hasSeries = Boolean(d?.available && series && series.dates.length >= 2);
  const rangeLabel = VOLUME_RANGES.find((r) => r.key === range)?.label ?? range;
  const datesDiffer = Boolean(volumeAsOf && d?.as_of && volumeAsOf !== d.as_of);

  const quality = d?.quality;
  const missing = quality?.missing_recent ?? [];

  const dateNote = datesDiffer
    ? `成交额数据日 ${volumeAsOf} · 融资数据日 ${d?.as_of}（T+1）—— 两者日期不同，图表与读数分别标注，不做同轴叠加或比值计算。`
    : d?.as_of
      ? `成交额与融资数据日均为 ${d.as_of}（融资为交易所 T+1 披露）。`
      : "融资数据日为交易所 T+1 披露口径。";

  return (
    <Panel
      className={className}
      title="两市融资余额（杠杆资金）"
      sub={
        <>
          数据日 <b className="num text-ink">{d?.as_of ?? "—"}</b> · 交易所 T+1 披露 ·{" "}
          {rangeLabel}窗口（跟随上方时间范围切换） · 沪/深分别披露
        </>
      }
      action={
        <span className="flex flex-wrap items-center justify-end gap-2 text-[11px]">
          {d?.stale && (
            <span
              className="border border-warning/50 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning"
              title={d.stale_reason ?? undefined}
            >
              stale
            </span>
          )}
          <Link
            to="/macro"
            data-margin-macro-link
            className="group inline-flex items-center gap-1 border border-panel-line px-2 py-0.5 text-[11px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            海外与商品
            <span aria-hidden className="inline-block transition-transform group-hover:translate-x-0.5">
              →
            </span>
          </Link>
        </span>
      }
      ariaLabel="两市融资余额面板"
    >
      {q.isLoading ? (
        <div className="space-y-3" aria-busy="true" data-margin-panel="loading">
          <Skeleton className="h-[64px] w-full" />
          <Skeleton className="h-[200px] w-full" />
        </div>
      ) : q.isError ? (
        <div data-margin-panel="error">
          <div className="rounded border border-warning/50 bg-warning/5 px-3 py-2.5 text-[12px] leading-5 text-warning">
            两市融资余额暂不可用（独立加载失败，不影响成交额主图与其它模块）。
          </div>
          <button
            type="button"
            onClick={() => q.refetch()}
            className="btn btn-outline btn-sm mt-2 min-h-[32px]"
          >
            重试
          </button>
        </div>
      ) : !d?.available ? (
        <div
          data-margin-panel="empty"
          className="rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 px-3 py-6 text-center text-[12px] leading-6 text-ink-soft"
        >
          融资余额数据尚未初始化；随量能刷新（腾讯 + 交易所）自动回补，不在前端显示假曲线。
        </div>
      ) : (
        <div data-margin-panel="ready">
          <div
            className="mb-3 grid grid-cols-6 gap-px overflow-hidden rounded-[var(--radius-panel)] border border-panel-line bg-panel-line/60 max-[1050px]:grid-cols-3 max-[560px]:grid-cols-2"
            data-margin-readout
          >
            <Cell
              label="融资余额合计"
              note={
                l?.total_yi != null
                  ? `沪 ${fmtNum(l?.sse_yi, 1)} + 深 ${fmtNum(l?.szse_yi, 1)} 亿`
                  : "沪/深分别披露"
              }
            >
              <StateNumber value={l?.total_yi} unit="亿" size="md" digits={1} />
            </Cell>
            <Cell
              label="1 年变化"
              note={l?.chg_1y_yi != null ? `${fmtSigned(l.chg_1y_yi, 1)} 亿` : "—"}
            >
              <StateNumber
                value={l?.chg_1y_pct}
                unit="%"
                size="sm"
                digits={1}
                signed
                tone="ink"
              />
            </Cell>
            <Cell label="1 年分位" note="历史位置，非涨跌方向">
              <StateNumber
                value={l?.pct_1y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_1y)}
              />
            </Cell>
            <Cell label="3 年分位" note="历史位置，非涨跌方向">
              <StateNumber
                value={l?.pct_3y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_3y)}
              />
            </Cell>
            <Cell label="5 年分位" note="历史位置，非涨跌方向">
              <StateNumber
                value={l?.pct_5y}
                unit="%"
                size="sm"
                digits={1}
                tone={pctTone(l?.pct_5y)}
              />
            </Cell>
            <Cell label="数据日（T+1）" note="交易所披露口径">
              <b className="num text-[16px] leading-none text-ink">{d?.as_of ?? "—"}</b>
              {d?.stale && (
                <span className="ml-1 border border-warning/50 bg-warning/5 px-1 py-0.5 text-[11px] text-warning">
                  stale
                </span>
              )}
            </Cell>
          </div>

          <div className="mb-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11.5px] text-ink-soft">
              <input
                type="checkbox"
                checked={showComponents}
                onChange={(e) => setShowComponents(e.target.checked)}
                data-margin-toggle-components
                className="h-3.5 w-3.5 accent-[color:var(--color-accent)]"
              />
              显示沪/深分项
            </label>
            <span className="text-[11px] text-ink-soft">
              合计 ink 粗线 · 沪 accent · 深 gold · 独立 y 轴（亿元）
            </span>
          </div>

          {hasSeries && series ? (
            <MarginChart series={series} latest={l} showComponents={showComponents} />
          ) : (
            <div className="rounded border border-dashed border-panel-line px-3 py-8 text-center text-[11.5px] text-ink-soft">
              序列不足 2 个交易日，暂不绘图。
            </div>
          )}

          <p className="mt-2 text-[11px] leading-4 text-ink-soft" data-margin-date-note>
            {dateNote}
          </p>
          {quality && (
            <p className="mt-1 text-[11px] leading-4 text-ink-soft">
              质量：双边同日 {quality.paired_days ?? "—"} 个交易日 · 近 60 日缺口{" "}
              {missing.length > 0 ? (
                <span className="num text-warning">{missing.join("、")}</span>
              ) : (
                "无"
              )}{" "}
              · 回补剩余 {quality.backfill_remaining ?? "—"} 天
              {quality.validation_note ? ` · ${quality.validation_note}` : ""}
            </p>
          )}
          <p className="mt-1 text-[11px] leading-4 text-ink-soft" data-margin-disclaimer>
            {MARGIN_DISCLAIMER}
            {d.source ? ` 来源：${d.source}。` : ""}
          </p>
          <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">
            说明：融资余额为存量（T+1），成交额为主图流量（当日）；日期可能不同，不做同轴叠加，也不计算二者比值。分位色只表示历史位置。
          </p>
        </div>
      )}
    </Panel>
  );
}
