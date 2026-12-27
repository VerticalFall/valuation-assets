import { fmtNum } from "../../lib/tone";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_LEGEND_CLASS,
  CHART_NOTE_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
  chartHollowDotStyle,
} from "./chartStyle";

export type TrendPoint = { x: string; y: number | null; title?: string };
export type TrendSeries = { key: string; name: string; color: string; points: TrendPoint[] };

/**
 * 多折线趋势图（原生 SVG）：
 * - 降级/回补期：空心点 + 相邻连段虚线；
 * - 50° 中线（可切换）；x 轴只标 3–5 个日期；
 * - 圆点用 HTML 绝对定位，避免 preserveAspectRatio=none 拉伸变形。
 */
export function TrendChart({
  series,
  min = 0,
  max = 100,
  yTicks = [0, 25, 50, 75, 100],
  midLine = 50,
  marked,
  height = 240,
  unit = "°",
  showLegend = true,
  className = "",
  ariaLabel = "多序列历史走势",
}: {
  series: TrendSeries[];
  min?: number;
  max?: number;
  yTicks?: number[];
  midLine?: number | null;
  marked?: Record<string, boolean> | null;
  height?: number;
  unit?: string;
  showLegend?: boolean;
  className?: string;
  ariaLabel?: string;
}) {
  const first = series[0];
  const count = first?.points.length ?? 0;
  if (!first || count < 2) {
    return (
      <div className={`flex items-center justify-center text-[11px] text-ink-soft ${className}`} style={{ height }}>
        样本不足，暂不绘制走势
      </div>
    );
  }
  const span = max - min || 1;
  const xOf = (i: number) => (i / (count - 1)) * 100;
  const yOf = (v: number) => 100 - ((v - min) / span) * 100;
  const xLabelIdx = Array.from(
    new Set([0, Math.round((count - 1) / 3), Math.round(((count - 1) * 2) / 3), count - 1]),
  ).filter((i) => i >= 0 && i < count);

  return (
    <div className={`min-w-0 ${className}`}>
      <div className="flex min-w-0 gap-1.5">
        <div className="relative w-7 shrink-0" style={{ height }} aria-hidden>
          {yTicks.map((t) => (
            <span
              key={t}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${yOf(t)}%` }}
            >
              {t}
            </span>
          ))}
        </div>
        <div
          className={`relative min-w-0 flex-1 ${CHART_DRAW_CLASS}`}
          style={{ height }}
          role="img"
          aria-label={ariaLabel}
        >
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="absolute inset-0 h-full w-full"
          >
            {yTicks.map((t) => (
              <line
                key={t}
                x1="0"
                y1={yOf(t)}
                x2="100"
                y2={yOf(t)}
                stroke={CHART.grid}
                strokeWidth={CHART.gridWidth}
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {midLine != null && (
              <line
                x1="0"
                y1={yOf(midLine)}
                x2="100"
                y2={yOf(midLine)}
                stroke="var(--color-ink-soft)"
                strokeOpacity="0.5"
                strokeWidth="1"
                strokeDasharray="3 3"
                vectorEffect="non-scaling-stroke"
              />
            )}
            {series.map((s) =>
              s.points.slice(1).map((p, i) => {
                const a = s.points[i];
                if (a.y == null || p.y == null) return null;
                const dashed = !!(marked?.[a.x] || marked?.[p.x]);
                return (
                  <line
                    key={`${s.key}-${p.x}-seg`}
                    x1={xOf(i)}
                    y1={yOf(a.y)}
                    x2={xOf(i + 1)}
                    y2={yOf(p.y)}
                    stroke={s.color}
                    strokeWidth={dashed ? CHART.secondaryLineWidth : CHART.lineWidth}
                    strokeOpacity={dashed ? 0.45 : 0.95}
                    strokeDasharray={dashed ? "3 3" : undefined}
                    strokeLinecap="round"
                    vectorEffect="non-scaling-stroke"
                  />
                );
              }),
            )}
          </svg>
          {series.map((s) =>
            s.points.map((p, i) => {
              if (p.y == null) return null;
              const hollow = !!marked?.[p.x];
              return (
                <span
                  key={`${s.key}-${p.x}-${i}`}
                  title={p.title ?? `${p.x} · ${s.name} ${fmtNum(p.y, 1)}${unit}`}
                  className={CHART_DOT_CLASS}
                  style={(hollow ? chartHollowDotStyle : chartDotStyle)(s.color, {
                    left: `${Math.min(99, Math.max(1, xOf(i)))}%`,
                    top: `${yOf(p.y)}%`,
                  })}
                />
              );
            }),
          )}
        </div>
      </div>
      <div className={`ml-[34px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
        {xLabelIdx.map((i) => (
          <span key={i}>{first.points[i]?.x}</span>
        ))}
      </div>
      {showLegend && (
        <div className={`mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 ${CHART_LEGEND_CLASS}`}>
          {series.map((s) => {
            const last = s.points[s.points.length - 1];
            return (
              <span key={s.key} className="inline-flex items-center gap-1">
                <span
                  aria-hidden
                  className="inline-block h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: s.color }}
                />
                {s.name}
                <span className="num" style={{ color: s.color }}>
                  {last?.y != null ? `${fmtNum(last.y, 1)}${unit}` : "—"}
                </span>
              </span>
            );
          })}
          <span className={CHART_NOTE_CLASS}>空心点/虚线段 = 降级/回补</span>
        </div>
      )}
    </div>
  );
}
