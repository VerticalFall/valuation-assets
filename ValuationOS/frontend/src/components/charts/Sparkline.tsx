import { fmtNum } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_NOTE_CLASS,
  chartDotStyle,
} from "./chartStyle";

/**
 * 迷你火花线：自动量程折线 + 面积，末点圆点（HTML，避免 SVG 拉伸变形）。
 * 数据不足 2 点显示占位横线；缺失值跳过，不补 0。
 */
export function Sparkline({
  values,
  color = "var(--color-ink-soft)",
  height = 44,
  className = "",
  ariaLabel,
  showEndDot = true,
  unit = "",
  digits = 1,
}: {
  values: (number | null | undefined)[];
  color?: string;
  height?: number;
  className?: string;
  ariaLabel?: string;
  showEndDot?: boolean;
  unit?: string;
  digits?: number;
}) {
  const pts = values
    .map((v, i) => ({ v, i }))
    .filter((p): p is { v: number; i: number } => p.v != null && Number.isFinite(p.v));
  const n = values.length;
  if (pts.length < 2 || n < 2) {
    return (
      <div
        className={`flex items-center justify-center ${CHART_NOTE_CLASS} ${className}`}
        style={{ height }}
      >
        序列不足
      </div>
    );
  }
  let min = Math.min(...pts.map((p) => p.v));
  let max = Math.max(...pts.map((p) => p.v));
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const xOf = (i: number) => (i / (n - 1)) * 100;
  const yOf = (v: number) => 100 - ((v - min) / (max - min)) * 100;
  const line = pts
    .map((p) => `${xOf(p.i).toFixed(2)},${yOf(p.v).toFixed(2)}`)
    .join(" ");
  const area = `0,100 ${line} 100,100`;
  const last = pts[pts.length - 1];
  return (
    <div
      className={`relative min-w-0 ${CHART_DRAW_CLASS} ${className}`}
      style={{ height }}
      role="img"
      aria-label={ariaLabel}
    >
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        className="absolute inset-0 h-full w-full"
      >
        <polygon points={area} fill={color} opacity="0.1" />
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
      {showEndDot && (
        <span
          aria-hidden
          className={`${CHART_DOT_CLASS} pointer-events-auto`}
          style={chartDotStyle(color, {
            left: `${xOf(last.i)}%`,
            top: `${yOf(last.v)}%`,
          })}
          title={`${fmtNum(last.v, digits)}${unit}`}
        />
      )}
    </div>
  );
}
