import { fmtNum } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
} from "./chartStyle";

export type PriceBand = {
  baseline: number | null;
  low: number | null;
  high: number | null;
  z?: number | null;
};

/**
 * 5 年价格走势 + 趋势带（基线 ±1σ）：
 * 收盘折线 + 区间底色 + 基线虚线 + 当前点；悬停抽样点显示日期/收盘。
 */
export function PriceBandChart({
  dates,
  close,
  band,
  height = 250,
  className = "",
}: {
  dates: string[];
  close: (number | null)[];
  band?: PriceBand | null;
  height?: number;
  className?: string;
}) {
  const pts = dates
    .map((d, i) => ({ d, v: close[i] }))
    .filter((p): p is { d: string; v: number } => p.v != null && Number.isFinite(p.v));
  const latest = pts[pts.length - 1];
  if (pts.length < 2) {
    return (
      <div className={`flex items-center justify-center text-[11px] text-ink-soft ${className}`} style={{ height }}>
        价格序列不足（不写 0）
      </div>
    );
  }
  const lo = band?.low != null && Number.isFinite(band.low) ? band.low : null;
  const hi = band?.high != null && Number.isFinite(band.high) ? band.high : null;
  const base = band?.baseline != null && Number.isFinite(band.baseline) ? band.baseline : null;
  let min = Math.min(...pts.map((p) => p.v));
  let max = Math.max(...pts.map((p) => p.v));
  if (lo != null) min = Math.min(min, lo);
  if (hi != null) max = Math.max(max, hi);
  const pad = (max - min) * 0.06 || 1;
  min -= pad;
  max += pad;
  const span = max - min || 1;
  const total = dates.length || pts.length;
  const xOf = (i: number) => (i / (total - 1)) * 100;
  const yOf = (v: number) => 100 - ((v - min) / span) * 100;
  const indexByDate = new Map(dates.map((d, i) => [d, i]));
  const line = pts
    .map((p) => `${xOf(indexByDate.get(p.d) ?? 0).toFixed(2)},${yOf(p.v).toFixed(2)}`)
    .join(" ");
  const area = `0,100 ${line} 100,100`;
  const hover = pts.filter((_, i) => i % Math.max(1, Math.floor(pts.length / 10)) === 0);
  const yLabels = [max - pad, (max + min) / 2, min + pad];
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="flex min-w-0 gap-1.5">
        <div className="relative w-12 shrink-0" style={{ height }} aria-hidden>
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
          aria-label="5 年价格走势与趋势带"
        >
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
            {lo != null && hi != null && (
              <rect
                x="0"
                y={yOf(hi)}
                width="100"
                height={Math.max(0, yOf(lo) - yOf(hi))}
                fill="var(--color-state-cool)"
                opacity="0.08"
              />
            )}
            {lo != null && (
              <line x1="0" y1={yOf(lo)} x2="100" y2={yOf(lo)} stroke="var(--color-state-cool)" strokeOpacity="0.55" strokeWidth="1" strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
            )}
            {hi != null && (
              <line x1="0" y1={yOf(hi)} x2="100" y2={yOf(hi)} stroke="var(--color-state-hot)" strokeOpacity="0.55" strokeWidth="1" strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
            )}
            {base != null && (
              <line x1="0" y1={yOf(base)} x2="100" y2={yOf(base)} stroke="var(--color-ink-soft)" strokeOpacity="0.6" strokeWidth="1" strokeDasharray="2 3" vectorEffect="non-scaling-stroke" />
            )}
            <polygon points={area} fill="var(--color-ink)" opacity="0.045" />
            <polyline
              points={line}
              fill="none"
              stroke="var(--color-ink)"
              strokeWidth={CHART.lineWidth}
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          {hover.map((p) => {
            const i = indexByDate.get(p.d) ?? 0;
            return (
              <span
                key={p.d}
                title={`${p.d} · 收盘 ${fmtNum(p.v, 2)}`}
                className={`${CHART_DOT_CLASS} cursor-help opacity-0 hover:opacity-100`}
                style={chartDotStyle("var(--color-ink)", {
                  left: `${xOf(i)}%`,
                  top: `${yOf(p.v)}%`,
                })}
              />
            );
          })}
          {latest && (
            <>
              <span
                aria-hidden
                className={CHART_DOT_CLASS}
                style={chartDotStyle(CHART.line, {
                  left: `${xOf(indexByDate.get(latest.d) ?? 0)}%`,
                  top: `${yOf(latest.v)}%`,
                })}
              />
              <span
                className="num absolute right-0 rounded border border-panel-line bg-panel px-1 text-[11px] font-medium"
                style={{
                  top: `${yOf(latest.v)}%`,
                  transform: "translateY(-130%)",
                  color: "var(--color-ink)",
                }}
              >
                {fmtNum(latest.v, 2)}
              </span>
            </>
          )}
        </div>
      </div>
      <div className={`ml-[54px] mt-1 flex justify-between ${CHART_TICK_CLASS}`}>
        <span>{dates[0]}</span>
        {base != null && (
          <span className="hidden min-[600px]:inline">基线 {fmtNum(base, 0)}</span>
        )}
        <span>{latest?.d}</span>
      </div>
    </div>
  );
}
