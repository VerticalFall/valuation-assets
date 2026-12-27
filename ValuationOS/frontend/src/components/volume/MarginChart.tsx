import { useEffect, useMemo, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { fmtNum, toneColor } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_LEGEND_CLASS,
  CHART_NOTE_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
} from "../charts/chartStyle";
import { pctTone } from "../../lib/volume";
import type { MarginLatest, MarginSeries } from "../../lib/margin";

const CHART_H = "h-[200px] min-[900px]:h-[280px]";

function isNum(v: number | null | undefined): v is number {
  return v != null && Number.isFinite(v);
}

function xLabelIndices(n: number): number[] {
  if (n <= 1) return [0];
  return Array.from(
    new Set([0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1]),
  );
}

type Seg = { segs: string[] };

/**
 * 两市融资余额图（原生 SVG，独立 y 轴，不与成交额叠加）：
 * - 合计 ink 粗线；沪市 accent / 深市 gold 细线（可关）；
 * - 悬停/点按：日期、合计、沪、深、分位（近似，最新点用精确 1 年分位）。
 * 不使用 A 股涨跌方向色；分位色只表示历史位置。
 */
export function MarginChart({
  series,
  latest,
  showComponents,
}: {
  series: MarginSeries;
  latest: MarginLatest | null;
  showComponents: boolean;
}) {
  const dates = series.dates;
  const n = dates.length;
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  useEffect(() => {
    setHoverIndex(null);
  }, [series]);

  const domain = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    const arrs = showComponents
      ? [series.total_yi, series.sse_yi, series.szse_yi]
      : [series.total_yi];
    for (const arr of arrs) {
      for (const v of arr) {
        if (!isNum(v)) continue;
        if (v < min) min = v;
        if (v > max) max = v;
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) {
      return { min: 0, max: 1 };
    }
    const pad = (max - min) * 0.08;
    return { min: Math.max(0, min - pad), max: max + pad };
  }, [series, showComponents]);

  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) => 100 - ((v - domain.min) / (domain.max - domain.min)) * 100;

  const buildSegments = (arr: (number | null)[]): Seg => {
    const segs: string[] = [];
    let cur: string[] = [];
    arr.forEach((v, i) => {
      if (isNum(v)) {
        cur.push(`${xOf(i).toFixed(2)},${yOf(v).toFixed(2)}`);
      } else if (cur.length > 1) {
        segs.push(cur.join(" "));
        cur = [];
      } else {
        cur = [];
      }
    });
    if (cur.length > 1) segs.push(cur.join(" "));
    return { segs };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  };

  const traces = useMemo(() => {
    const total = buildSegments(series.total_yi);
    const sse = showComponents ? buildSegments(series.sse_yi) : { segs: [] };
    const szse = showComponents ? buildSegments(series.szse_yi) : { segs: [] };
    return { total, sse, szse };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [series, showComponents, domain]);

  /** 分位近似：向前最多 250 个图内采样点（不含当日）；最新点用接口精确 1 年分位。 */
  const approx = useMemo(() => {
    return series.total_yi.map((v, i) => {
      if (!isNum(v)) return null;
      const start = Math.max(0, i - 250);
      const prev = series.total_yi.slice(start, i).filter(isNum);
      if (prev.length < 25) return null;
      let below = 0;
      for (const x of prev) if (x <= v) below += 1;
      return (below / prev.length) * 100;
    });
  }, [series.total_yi]);

  const hover = hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const isLatest = hover != null && hover === n - 1;
  const hoverTotal = hover != null ? series.total_yi[hover] : null;
  const hoverSse = hover != null ? series.sse_yi[hover] : null;
  const hoverSzse = hover != null ? series.szse_yi[hover] : null;
  const hoverPct =
    hover == null
      ? null
      : isLatest
        ? (latest?.pct_1y ?? approx[hover] ?? null)
        : (approx[hover] ?? null);

  const yTicks = useMemo(
    () => [
      domain.max,
      domain.min + (domain.max - domain.min) / 2,
      domain.min,
    ],
    [domain],
  );

  function handlePointer(e: ReactPointerEvent<HTMLDivElement>) {
    if (n < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = (e.clientX - rect.left) / rect.width;
    const i = Math.round(Math.min(1, Math.max(0, ratio)) * (n - 1));
    setHoverIndex(i);
  }

  const tipX = hover != null ? xOf(hover) : 50;
  const tipStyle =
    tipX < 35
      ? { left: 0 }
      : tipX > 65
        ? { right: 0 }
        : { left: `${tipX}%`, transform: "translateX(-50%)" };

  return (
    <div className="min-w-0" data-margin-chart>
      <div className="flex min-w-0 gap-1.5">
        <div className={`relative w-12 shrink-0 ${CHART_H}`} aria-hidden data-yaxis>
          {yTicks.map((t, i) => (
            <span
              key={i}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${yOf(t)}%` }}
            >
              {fmtNum(t, 0)}
            </span>
          ))}
          <span className={`${CHART_TICK_CLASS} absolute left-0 top-0`}>亿</span>
        </div>

        <div
          className={`relative min-w-0 flex-1 ${CHART_H} ${CHART_DRAW_CLASS}`}
          role="img"
          aria-label={`两市融资余额走势（合计${showComponents ? "、沪市与深市分项" : ""}，独立 y 轴，不与成交额叠加）`}
        >
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="absolute inset-0 h-full w-full"
          >
            {yTicks.map((t, i) => (
              <line
                key={i}
                x1="0"
                y1={yOf(t)}
                x2="100"
                y2={yOf(t)}
                stroke={CHART.grid}
                strokeWidth={CHART.gridWidth}
                vectorEffect="non-scaling-stroke"
              />
            ))}

            {showComponents &&
              traces.sse.segs.map((seg, i) => (
                <polyline
                  key={`sse-${i}`}
                  points={seg}
                  fill="none"
                  stroke="var(--color-accent)"
                  strokeWidth={CHART.secondaryLineWidth}
                  strokeOpacity="0.9"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              ))}
            {showComponents &&
              traces.szse.segs.map((seg, i) => (
                <polyline
                  key={`szse-${i}`}
                  points={seg}
                  fill="none"
                  stroke="var(--color-gold)"
                  strokeWidth={CHART.secondaryLineWidth}
                  strokeOpacity="0.95"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              ))}
            {traces.total.segs.map((seg, i) => (
              <polyline
                key={`total-${i}`}
                points={seg}
                fill="none"
                stroke="var(--color-ink)"
                strokeWidth={CHART.lineWidth}
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}

            {hover != null && (
              <line
                x1={xOf(hover)}
                y1="0"
                x2={xOf(hover)}
                y2="100"
                stroke="var(--color-ink-soft)"
                strokeOpacity="0.5"
                strokeWidth="1"
                strokeDasharray="2 2"
                vectorEffect="non-scaling-stroke"
              />
            )}
          </svg>

          {hover != null && isNum(hoverTotal) && (
            <span
              aria-hidden
              className={CHART_DOT_CLASS}
              style={chartDotStyle("var(--color-ink)", {
                left: `${xOf(hover)}%`,
                top: `${yOf(hoverTotal)}%`,
              })}
            />
          )}

          <div
            className="absolute inset-0 cursor-crosshair"
            style={{ touchAction: "pan-y" }}
            onPointerMove={handlePointer}
            onPointerDown={handlePointer}
            onPointerLeave={() => setHoverIndex(null)}
            data-margin-hover-surface
          />

          {hover != null && (
            <div
              className="pointer-events-none absolute top-1 z-10 w-[200px] max-w-[calc(100%-8px)] rounded-md border border-panel-line bg-panel p-2 text-[11px] leading-4 shadow-panel"
              style={tipStyle}
              data-margin-tip
            >
              <div className="num font-medium text-ink">{dates[hover]}</div>
              <div className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
                <span className="text-ink-soft">融资余额合计</span>
                <b className="num text-right text-ink">
                  {isNum(hoverTotal) ? `${fmtNum(hoverTotal, 1)} 亿` : "—"}
                </b>
                <span className="text-ink-soft">沪市</span>
                <span className="num text-right">{isNum(hoverSse) ? `${fmtNum(hoverSse, 1)} 亿` : "—"}</span>
                <span className="text-ink-soft">深市</span>
                <span className="num text-right">
                  {isNum(hoverSzse) ? `${fmtNum(hoverSzse, 1)} 亿` : "—"}
                </span>
                <span className="text-ink-soft">{isLatest ? "1 年分位" : "分位（近似）"}</span>
                <span
                  className="num text-right font-medium"
                  style={{ color: hoverPct != null ? toneColor(pctTone(hoverPct)) : undefined }}
                >
                  {hoverPct != null ? `${fmtNum(hoverPct, 1)}%` : "—"}
                </span>
              </div>
              {hoverPct != null && !isLatest && (
                <div className={`mt-0.5 ${CHART_NOTE_CLASS}`}>
                  分位按图内采样点向前近似；精确值见上方读数。
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className={`ml-[54px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
        {xLabelIndices(n).map((i) => (
          <span key={i}>{dates[i]}</span>
        ))}
      </div>

      <div className={`mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 ${CHART_LEGEND_CLASS}`}>
        <span className="inline-flex items-center gap-1">
          <span
            aria-hidden
            className="inline-block h-[2.5px] w-4 rounded-[1px]"
            style={{ backgroundColor: "var(--color-ink)" }}
          />
          合计
          <span className="num" style={{ color: "var(--color-ink)" }}>
            {fmtNum(latest?.total_yi, 1)}
          </span>
        </span>
        {showComponents && (
          <>
            <span className="inline-flex items-center gap-1">
              <span
                aria-hidden
                className="inline-block h-[1.5px] w-4"
                style={{ backgroundColor: "var(--color-accent)" }}
              />
              沪市
              <span className="num" style={{ color: "var(--color-accent)" }}>
                {fmtNum(latest?.sse_yi, 1)}
              </span>
            </span>
            <span className="inline-flex items-center gap-1">
              <span
                aria-hidden
                className="inline-block h-[1.5px] w-4"
                style={{ backgroundColor: "var(--color-gold)" }}
              />
              深市
              <span className="num" style={{ color: "var(--color-gold)" }}>
                {fmtNum(latest?.szse_yi, 1)}
              </span>
            </span>
          </>
        )}
        <span className="text-[11px]">单位：亿元 · 独立 y 轴，不与成交额叠加</span>
      </div>
    </div>
  );
}
