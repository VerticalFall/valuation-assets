import { useEffect, useMemo, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { fmtNum } from "../../lib/tone";
import {
  CHART,
  CHART_DRAW_CLASS,
  CHART_LEGEND_CLASS,
  CHART_NOTE_CLASS,
  CHART_TICK_CLASS,
} from "../charts/chartStyle";
import { normalizeToBase, type MacroEquities, type MacroRange } from "../../lib/macro";

const CHART_H = "h-[160px] min-[900px]:h-[240px]";

const EQ_DEFS = [
  { key: "sp500", name: "标普500", color: "var(--color-accent)" },
  { key: "nasdaq", name: "纳斯达克", color: "var(--color-gold)" },
] as const;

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
 * 美股归一化对比（窗口内各自首个有效收盘 = 100）：
 * 标普 accent / 纳指 gold；独立 y 轴；tooltip 同时给归一化值与原始点位。
 * 归一化不是价格，不与收益率同轴。
 */
export function EquityCompareChart({
  range,
  equities,
}: {
  range: MacroRange;
  equities: MacroEquities;
}) {
  const dates = equities.dates;
  const n = dates.length;
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const norm = useMemo(
    () => ({
      sp500: normalizeToBase(equities.sp500),
      nasdaq: normalizeToBase(equities.nasdaq),
    }),
    [equities],
  );
  const raw = useMemo(
    () => ({ sp500: equities.sp500, nasdaq: equities.nasdaq }),
    [equities],
  );

  useEffect(() => {
    setHoverIndex(null);
  }, [range, dates]);

  const domain = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    for (const def of EQ_DEFS) {
      for (const v of norm[def.key]) {
        if (!isNum(v)) continue;
        if (v < min) min = v;
        if (v > max) max = v;
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) {
      return { min: 0, max: 1 };
    }
    const pad = (max - min) * 0.08 || 1;
    min = Math.min(min, 100) - pad;
    max = Math.max(max, 100) + pad;
    return { min, max };
  }, [norm]);

  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) => 100 - ((v - domain.min) / (domain.max - domain.min)) * 100;

  const paths = useMemo(() => {
    return EQ_DEFS.map((def) => {
      const arr = norm[def.key];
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
      return { ...def, segs };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [norm, domain, n]);

  const hover = hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const yTicks = useMemo(
    () => [domain.max, domain.min + (domain.max - domain.min) / 2, domain.min],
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

  const baseDateSp =
    equities.base_dates?.sp500 ?? equities.base_dates?.nasdaq ?? null;
  const baseDateNq =
    equities.base_dates?.nasdaq ?? equities.base_dates?.sp500 ?? null;

  return (
    <div className="min-w-0" data-equity-chart>
      <div className="flex min-w-0 gap-1.5">
        <div className={`relative w-10 shrink-0 ${CHART_H}`} aria-hidden data-yaxis>
          {yTicks.map((t, i) => (
            <span
              key={i}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${yOf(t)}%` }}
            >
              {fmtNum(t, 0)}
            </span>
          ))}
          <span className={`${CHART_TICK_CLASS} absolute left-0 top-0`}>基准</span>
        </div>

        <div
          className={`relative min-w-0 flex-1 ${CHART_H} ${CHART_DRAW_CLASS}`}
          role="img"
          aria-label="标普500与纳斯达克归一化走势（窗口首个有效收盘=100）"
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
            <line
              x1="0"
              y1={yOf(100)}
              x2="100"
              y2={yOf(100)}
              stroke="var(--color-ink-soft)"
              strokeOpacity="0.5"
              strokeWidth="1"
              strokeDasharray="3 3"
              vectorEffect="non-scaling-stroke"
            />
            {paths.map((p) =>
              p.segs.map((seg, i) => (
                <polyline
                  key={`${p.key}-${i}`}
                  points={seg}
                  fill="none"
                  stroke={p.color}
                  strokeWidth={CHART.lineWidth}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              )),
            )}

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

          <span
            className={`${CHART_TICK_CLASS} pointer-events-none absolute left-1 z-[2]`}
            style={{
              top: `${Math.min(94, Math.max(2, yOf(100)))}%`,
              transform: yOf(100) < 6 ? "none" : "translateY(-100%)",
            }}
          >
            100 基准
          </span>

          <div
            className="absolute inset-0 cursor-crosshair"
            style={{ touchAction: "pan-y" }}
            onPointerMove={handlePointer}
            onPointerDown={handlePointer}
            onPointerLeave={() => setHoverIndex(null)}
            data-equity-hover-surface
          />

          {hover != null && (
            <div
              className="pointer-events-none absolute top-1 z-10 w-[214px] max-w-[calc(100%-8px)] rounded-md border border-panel-line bg-panel p-2 text-[11px] leading-4 shadow-panel"
              style={tipStyle}
              data-equity-tip
            >
              <div className="num font-medium text-ink">{dates[hover]}</div>
              <div className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
                {EQ_DEFS.map((def) => (
                  <span key={def.key} className="contents">
                    <span className="inline-flex items-center gap-1 text-ink-soft">
                      <span
                        aria-hidden
                        className="inline-block h-[2px] w-2.5"
                        style={{ backgroundColor: def.color }}
                      />
                      {def.name}
                    </span>
                    <span className="num text-right">
                      {isNum(norm[def.key][hover])
                        ? `${fmtNum(norm[def.key][hover], 1)}（${fmtNum(raw[def.key][hover], 2)} 点）`
                        : "—"}
                    </span>
                  </span>
                ))}
              </div>
              <div className={`mt-0.5 ${CHART_NOTE_CLASS}`}>
                括号内为原始点位；归一化值表示窗口内相对变化，不是价格。
              </div>
            </div>
          )}
        </div>
      </div>

      <div className={`ml-[46px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
        {xLabelIndices(n).map((i) => (
          <span key={i}>{dates[i]}</span>
        ))}
      </div>

      <div className={`mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 ${CHART_LEGEND_CLASS}`}>
        <span className="inline-flex items-center gap-1">
          <span
            aria-hidden
            className="inline-block h-[2px] w-4"
            style={{ backgroundColor: "var(--color-accent)" }}
          />
          标普500
          <span className="num text-ink">{fmtNum(equities.latest?.sp500, 2)}</span>
        </span>
        <span className="inline-flex items-center gap-1">
          <span
            aria-hidden
            className="inline-block h-[2px] w-4"
            style={{ backgroundColor: "var(--color-gold)" }}
          />
          纳斯达克
          <span className="num text-ink">{fmtNum(equities.latest?.nasdaq, 2)}</span>
        </span>
        <span>
          基准日：标普 <span className="num">{baseDateSp ?? "—"}</span> · 纳指{" "}
          <span className="num">{baseDateNq ?? "—"}</span> = 100
        </span>
        <span className="text-[11px]">原始点位为最新收盘；归一化不是价格。</span>
      </div>
    </div>
  );
}
