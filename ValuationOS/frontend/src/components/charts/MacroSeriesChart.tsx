import { useEffect, useMemo, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { fmtNum } from "../../lib/tone";
import { Badge } from "../ui/Badge";
import {
  CHART,
  CHART_DOT_CLASS,
  CHART_DRAW_CLASS,
  CHART_NOTE_CLASS,
  CHART_TICK_CLASS,
  chartDotStyle,
} from "./chartStyle";

function isNum(v: number | null | undefined): v is number {
  return v != null && Number.isFinite(v);
}

function xLabelIndices(n: number): number[] {
  if (n <= 1) return [0];
  return Array.from(
    new Set([0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1]),
  );
}

export type MacroSeriesChartProps = {
  title: string;
  subtitle?: string;
  dates: string[];
  values: (number | null)[];
  unit: string;
  color?: string;
  digits?: number;
  asOf?: string | null;
  availableFrom?: string | null;
  source?: string | null;
  stale?: boolean | null;
  staleReason?: string | null;
  lagNote?: string | null;
  rangeLabel?: string;
  height?: number;
  dataKey?: string;
  ariaLabel?: string;
  framed?: boolean;
  className?: string;
};

/**
 * 通用宏观单序列长图（原生 SVG，复用 chartStyle tokens）。
 *
 * - 单 y 轴、无插值、缺失跳过（不补 0）；空态显示说明，不画假线；
 * - hover/点按显示日期 + 数值；圆点 7px + 2px 面板描边，主线 1.75，tick 10.5；
 * - 首绘一次性 600ms 淡入（`.chart-draw`，reduce 静止），数据刷新不重播；
 * - 元信息行固定展示单位/数据日/可用窗口/来源；stale 与“落后 1 日”显式提示。
 */
export function MacroSeriesChart({
  title,
  subtitle,
  dates,
  values,
  unit,
  color = "var(--color-accent)",
  digits = 2,
  asOf = null,
  availableFrom = null,
  source = null,
  stale = false,
  staleReason = null,
  lagNote = null,
  rangeLabel,
  height = 180,
  dataKey,
  ariaLabel,
  framed = true,
  className = "",
}: MacroSeriesChartProps) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const n = dates.length;
  const valid = useMemo(
    () => values.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => isNum(p.v)),
    [values],
  );
  const latest = valid.length ? valid[valid.length - 1].v : null;

  useEffect(() => {
    setHoverIndex(null);
  }, [dates, values]);

  const domain = useMemo(() => {
    if (!valid.length) return { min: 0, max: 1 };
    let min = Infinity;
    let max = -Infinity;
    for (const p of valid) {
      if (p.v < min) min = p.v;
      if (p.v > max) max = p.v;
    }
    if (!Number.isFinite(min) || !Number.isFinite(max)) return { min: 0, max: 1 };
    if (min === max) {
      const pad = Math.max(Math.abs(min) * 0.02, 1);
      return { min: min - pad, max: max + pad };
    }
    const pad = (max - min) * 0.08;
    return { min: min - pad, max: max + pad };
  }, [valid]);

  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) =>
    100 - ((v - domain.min) / (domain.max - domain.min || 1)) * 100;

  const segments = useMemo(() => {
    const out: string[] = [];
    let cur: string[] = [];
    for (let i = 0; i < n; i += 1) {
      const v = values[i];
      if (isNum(v)) {
        cur.push(`${xOf(i).toFixed(2)},${yOf(v).toFixed(2)}`);
      } else if (cur.length > 1) {
        out.push(cur.join(" "));
        cur = [];
      } else {
        cur = [];
      }
    }
    if (cur.length > 1) out.push(cur.join(" "));
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values, n, domain]);

  const yTicks = useMemo(
    () => [domain.max, (domain.max + domain.min) / 2, domain.min],
    [domain],
  );
  const tickDigits = Math.max(
    0,
    Math.min(2, Math.abs(domain.max) >= 1000 ? 0 : Math.abs(domain.max) >= 100 ? 1 : 2),
  );

  function handlePointer(e: ReactPointerEvent<HTMLDivElement>) {
    if (n < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = (e.clientX - rect.left) / rect.width;
    setHoverIndex(Math.round(Math.min(1, Math.max(0, ratio)) * (n - 1)));
  }

  const hover = hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const hoverValue = hover != null ? values[hover] : null;
  const tipX = hover != null ? xOf(hover) : 50;
  const tipStyle =
    tipX < 35
      ? { left: 0 }
      : tipX > 65
        ? { right: 0 }
        : { left: `${tipX}%`, transform: "translateX(-50%)" };

  const last = valid.length ? valid[valid.length - 1] : null;

  const body = (
    <div className="min-w-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="text-[12.5px] font-medium text-ink">{title}</span>
            <b className="num text-[18px] font-semibold leading-none text-ink">
              {fmtNum(latest, digits)}
            </b>
            <span className="text-[11px] text-ink-soft">{unit}</span>
          </div>
          {subtitle && (
            <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">{subtitle}</p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {rangeLabel && <span className="text-[11px] text-ink-soft">{rangeLabel}</span>}
          {stale && (
            <Badge tone="warning" size="sm" title={staleReason ?? "序列 stale"}>
              stale
            </Badge>
          )}
        </div>
      </div>

      {n < 2 || valid.length < 2 ? (
        <div
          className="mt-2 flex items-center justify-center rounded-[var(--radius-control)] border border-dashed border-line/60 bg-panel-soft/40 px-3 text-center text-[11px] text-ink-soft"
          style={{ height }}
          data-macro-chart-empty={dataKey}
        >
          窗口内有效点不足 2 个，暂不绘制走势（不补 0、不插值）
        </div>
      ) : (
        <>
          <div className="mt-2 flex min-w-0 gap-1.5">
            <div className="relative w-11 shrink-0" style={{ height }} aria-hidden data-macro-chart-yaxis>
              {yTicks.map((t, i) => (
                <span
                  key={i}
                  className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
                  style={{ top: `${yOf(t)}%` }}
                >
                  {fmtNum(t, tickDigits)}
                </span>
              ))}
            </div>

            <div
              className={`relative min-w-0 flex-1 ${CHART_DRAW_CLASS}`}
              style={{ height }}
              role="img"
              aria-label={ariaLabel ?? `${title}走势（单序列，单位：${unit}）`}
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
                {segments.map((seg, i) => (
                  <polyline
                    key={i}
                    points={seg}
                    fill="none"
                    stroke={color}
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

              {last && (
                <span
                  aria-hidden
                  className={CHART_DOT_CLASS}
                  data-macro-chart-end-dot={dataKey}
                  style={chartDotStyle(color, {
                    left: `${Math.min(99, Math.max(1, xOf(last.i)))}%`,
                    top: `${yOf(last.v)}%`,
                  })}
                />
              )}
              {hover != null && isNum(hoverValue) && hover !== last?.i && (
                <span
                  aria-hidden
                  className={CHART_DOT_CLASS}
                  style={chartDotStyle(color, {
                    left: `${Math.min(99, Math.max(1, xOf(hover)))}%`,
                    top: `${yOf(hoverValue)}%`,
                  })}
                />
              )}

              <div
                className="absolute inset-0 cursor-crosshair"
                style={{ touchAction: "pan-y" }}
                onPointerMove={handlePointer}
                onPointerDown={handlePointer}
                onPointerLeave={() => setHoverIndex(null)}
                data-macro-chart-hover-surface={dataKey}
              />

              {hover != null && (
                <div
                  className="pointer-events-none absolute top-1 z-10 w-[196px] max-w-[calc(100%-8px)] rounded-md border border-panel-line bg-panel p-2 text-[11px] leading-4 shadow-panel"
                  style={tipStyle}
                  data-macro-chart-tip={dataKey}
                >
                  <div className="num font-medium text-ink">{dates[hover]}</div>
                  <div className="mt-0.5 flex items-baseline justify-between gap-2">
                    <span className="text-ink-soft">{title}</span>
                    <span className="num text-ink">
                      {isNum(hoverValue) ? `${fmtNum(hoverValue, digits)} ${unit}` : "—"}
                    </span>
                  </div>
                  <div className={`mt-0.5 ${CHART_NOTE_CLASS}`}>
                    单序列读数，不是买卖/预测信号
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className={`ml-[50px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
            {xLabelIndices(n).map((i) => (
              <span key={i}>{dates[i]}</span>
            ))}
          </div>
        </>
      )}

      <div className={`mt-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[11px] leading-4 text-ink-soft`}>
        <span className="num">数据日 {asOf ?? "—"}</span>
        <span className="num">
          可用窗口 {availableFrom ?? "—"} → {asOf ?? "—"}
        </span>
        <span className="min-w-0 truncate" title={source ?? undefined}>
          来源 {source ?? "—"}
        </span>
      </div>
      {stale && staleReason && (
        <p className="mt-1 text-[11px] leading-4 text-warning" data-macro-chart-stale={dataKey}>
          stale：{staleReason}
        </p>
      )}
      {!stale && lagNote && (
        <p className="mt-1 text-[11px] leading-4 text-warning" data-macro-chart-lag={dataKey}>
          {lagNote}
        </p>
      )}
    </div>
  );

  if (!framed) {
    return (
      <div className={`min-w-0 ${className}`} data-macro-series-chart={dataKey}>
        {body}
      </div>
    );
  }
  return (
    <article
      className={`min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-3 py-2.5 ${className}`}
      data-macro-series-chart={dataKey}
    >
      {body}
    </article>
  );
}
