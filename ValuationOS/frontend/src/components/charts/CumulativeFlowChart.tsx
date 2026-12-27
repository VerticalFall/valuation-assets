import { fmtNum, fmtSigned } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
} from "./chartStyle";

/**
 * 累计净申购面积折线（110 点 → 0–max 亿）。
 * 末点数值直接标在图上；颜色按方向色（正=up 红，负=down 绿）。
 */
export function CumulativeFlowChart({
  dates,
  values,
  height = 230,
  unit = "亿",
  className = "",
}: {
  dates: string[];
  values: (number | null | undefined)[];
  height?: number;
  unit?: string;
  className?: string;
}) {
  const pts = dates
    .map((d, i) => ({ d, v: values[i] }))
    .filter((p): p is { d: string; v: number } => p.v != null && Number.isFinite(p.v));
  if (pts.length < 2) {
    return (
      <div className={`flex items-center justify-center text-[11px] text-ink-soft ${className}`} style={{ height }}>
        序列未就绪（不写 0）
      </div>
    );
  }
  const last = pts[pts.length - 1];
  const color = last.v >= 0 ? "var(--color-up)" : "var(--color-down)";
  let min = Math.min(0, ...pts.map((p) => p.v));
  let max = Math.max(...pts.map((p) => p.v));
  if (min === max) max = min + 1;
  const span = max - min || 1;
  const total = dates.length || pts.length;
  const xOf = (i: number) => (i / (total - 1)) * 100;
  const yOf = (v: number) => 100 - ((v - min) / span) * 100;
  const indexByDate = new Map(dates.map((d, i) => [d, i]));
  const line = pts
    .map((p) => `${xOf(indexByDate.get(p.d) ?? 0).toFixed(2)},${yOf(p.v).toFixed(2)}`)
    .join(" ");
  const area = `0,${yOf(min)} ${line} 100,${yOf(min)}`;
  const yLabels = [max, (max + min) / 2, 0];
  const hover = pts.filter((_, i) => i % Math.max(1, Math.floor(pts.length / 12)) === 0);
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="flex min-w-0 gap-1.5">
        <div className="relative w-11 shrink-0" style={{ height }} aria-hidden>
          {yLabels.map((v, i) => (
            <span
              key={i}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${yOf(v)}%` }}
            >
              {fmtNum(v, 0)}
            </span>
          ))}
        </div>
        <div
          className={`relative min-w-0 flex-1 ${CHART_DRAW_CLASS}`}
          style={{ height }}
          role="img"
          aria-label={`累计净申购面积线，末点 ${fmtSigned(last.v)} ${unit}`}
        >
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
            <line x1="0" y1={yOf(0)} x2="100" y2={yOf(0)} stroke={CHART.grid} strokeWidth={CHART.gridWidth} vectorEffect="non-scaling-stroke" />
            <polygon points={area} fill={color} opacity="0.12" />
            <polyline
              points={line}
              fill="none"
              stroke={color}
              strokeWidth={CHART.lineWidth}
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          {hover.map((p) => (
            <span
              key={p.d}
              title={`${p.d} · 累计 ${fmtSigned(p.v)} ${unit}`}
              className={`${CHART_DOT_CLASS} cursor-help opacity-0 hover:opacity-100`}
              style={chartDotStyle(color, {
                left: `${xOf(indexByDate.get(p.d) ?? 0)}%`,
                top: `${yOf(p.v)}%`,
              })}
            />
          ))}
          <span
            aria-hidden
            className={CHART_DOT_CLASS}
            style={chartDotStyle(color, {
              left: `${xOf(indexByDate.get(last.d) ?? 0)}%`,
              top: `${yOf(last.v)}%`,
            })}
          />
          <span
            className="num absolute -top-0.5 -translate-y-full rounded border border-panel-line bg-panel px-1.5 text-[11px] font-bold"
            style={{ right: 0, color }}
          >
            {fmtSigned(last.v)} {unit}
          </span>
        </div>
      </div>
      <div className={`ml-[50px] mt-1 flex justify-between ${CHART_TICK_CLASS}`}>
        <span>{dates[0]}</span>
        <span>共 {pts.length} 个交易日 · 份额日口径</span>
        <span>{last.d}</span>
      </div>
    </div>
  );
}
