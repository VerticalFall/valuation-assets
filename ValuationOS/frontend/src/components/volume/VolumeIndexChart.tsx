import type { PointerEvent as ReactPointerEvent } from "react";
import { fmtNum } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
} from "../charts/chartStyle";

const CHART_H = "h-[96px] min-[900px]:h-[130px]";

function isNum(v: number | null | undefined): v is number {
  return v != null && Number.isFinite(v);
}

function xLabelIndices(n: number): number[] {
  if (n <= 1) return [0];
  return Array.from(
    new Set([0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1]),
  );
}

/**
 * 上证指数收盘副图：与成交额主图同一交易日 x 轴、独立 y 轴（不做双轴混画）。
 * 只作“指数对照”，颜色不用涨跌方向色。
 */
export function VolumeIndexChart({
  dates,
  closes,
  hoverIndex,
  onHoverIndex,
}: {
  dates: string[];
  closes: (number | null)[];
  hoverIndex: number | null;
  onHoverIndex: (i: number | null) => void;
}) {
  const n = dates.length;
  const vals = closes.filter(isNum);
  const min = vals.length ? Math.min(...vals) : 0;
  const max = vals.length ? Math.max(...vals) : 0;
  const pad = max > min ? (max - min) * 0.1 : 1;
  const yMin = min - pad;
  const yMax = max + pad;
  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) => 100 - ((v - yMin) / (yMax - yMin || 1)) * 100;

  const segs: string[] = [];
  let cur: string[] = [];
  closes.forEach((v, i) => {
    if (isNum(v)) {
      cur.push(`${xOf(i).toFixed(2)},${yOf(v).toFixed(2)}`);
    } else {
      if (cur.length > 1) segs.push(cur.join(" "));
      cur = [];
    }
  });
  if (cur.length > 1) segs.push(cur.join(" "));

  const hover = hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const focus = hover ?? (n > 0 ? n - 1 : null);
  const ticks = [
    { v: max, pos: yOf(max) },
    { v: (max + min) / 2, pos: yOf((max + min) / 2) },
    { v: min, pos: yOf(min) },
  ];

  function handlePointer(e: ReactPointerEvent<HTMLDivElement>) {
    if (n < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = (e.clientX - rect.left) / rect.width;
    onHoverIndex(Math.round(Math.min(1, Math.max(0, ratio)) * (n - 1)));
  }

  return (
    <div className="min-w-0" data-volume-index-chart>
      <div className="flex min-w-0 gap-1.5">
        <div className={`relative w-12 shrink-0 ${CHART_H}`} aria-hidden>
          {ticks.map((t, i) => (
            <span
              key={i}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${t.pos}%` }}
            >
              {fmtNum(t.v, 0)}
            </span>
          ))}
          <span className={`${CHART_TICK_CLASS} absolute left-0 top-0`}>点</span>
        </div>
        <div
          className={`relative min-w-0 flex-1 ${CHART_H} ${CHART_DRAW_CLASS}`}
          role="img"
          aria-label={`上证指数收盘对照走势${focus != null && dates[focus] ? `，${dates[focus]} 收于 ${fmtNum(closes[focus], 2)} 点` : ""}`}
        >
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="absolute inset-0 h-full w-full"
          >
            {ticks.map((t, i) => (
              <line
                key={i}
                x1="0"
                y1={t.pos}
                x2="100"
                y2={t.pos}
                stroke={CHART.grid}
                strokeWidth={CHART.gridWidth}
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {segs.map((seg, i) => (
              <polyline
                key={i}
                points={seg}
                fill="none"
                stroke={CHART.line}
                strokeWidth={CHART.lineWidth}
                strokeOpacity="0.9"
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
                strokeOpacity="0.45"
                strokeWidth="1"
                strokeDasharray="2 2"
                vectorEffect="non-scaling-stroke"
              />
            )}
          </svg>

          {focus != null && isNum(closes[focus]) && (
            <span
              aria-hidden
              className={CHART_DOT_CLASS}
              style={chartDotStyle(CHART.line, {
                left: `${xOf(focus)}%`,
                top: `${yOf(closes[focus])}%`,
              })}
            />
          )}

          <div
            className="absolute inset-0 cursor-crosshair"
            style={{ touchAction: "pan-y" }}
            onPointerMove={handlePointer}
            onPointerDown={handlePointer}
            onPointerLeave={() => onHoverIndex(null)}
          />

          <span className="pointer-events-none absolute right-0 top-0 flex flex-wrap items-baseline gap-x-1 rounded border border-panel-line/70 bg-panel/85 px-1.5 py-0.5 text-[11px] text-ink-soft">
            上证指数
            <b className="num text-[11px] text-ink">{fmtNum(focus != null ? closes[focus] : null, 2)}</b>
            {focus != null && <span className="num">{dates[focus]}</span>}
          </span>
        </div>
      </div>

      <div className={`ml-[54px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
        {xLabelIndices(n).map((i) => (
          <span key={i}>{dates[i]}</span>
        ))}
      </div>
    </div>
  );
}
