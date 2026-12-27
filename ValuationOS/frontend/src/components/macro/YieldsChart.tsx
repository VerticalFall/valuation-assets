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
import {
  fedBandAt,
  fedDirectionLabel,
  fmtFedBp,
  fmtFedRange,
  type FedBandPoint,
  type FedEvent,
  type MacroRange,
} from "../../lib/macro";

const CHART_H = "h-[200px] min-[900px]:h-[300px]";

const YIELD_DEFS = [
  { key: "us_1y", name: "1Y", color: "var(--color-accent)", width: CHART.secondaryLineWidth, dash: undefined },
  { key: "us_5y", name: "5Y", color: "var(--color-gold)", width: CHART.secondaryLineWidth, dash: undefined },
  { key: "us_10y", name: "10Y", color: "var(--color-ink)", width: CHART.lineWidth, dash: undefined },
  { key: "us_30y", name: "30Y", color: "var(--color-ink-soft)", width: CHART.secondaryLineWidth, dash: "4 3" },
] as const;

type YieldKey = (typeof YIELD_DEFS)[number]["key"];

function isNum(v: number | null | undefined): v is number {
  return v != null && Number.isFinite(v);
}

function nearestIndex(dates: string[], target: string): number {
  if (dates.length === 0) return -1;
  if (target <= dates[0]) return 0;
  if (target >= dates[dates.length - 1]) return dates.length - 1;
  let lo = 0;
  let hi = dates.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (dates[mid] < target) lo = mid + 1;
    else hi = mid;
  }
  const right = Math.min(lo, dates.length - 1);
  const left = Math.max(lo - 1, 0);
  const tt = Date.parse(target);
  const tl = Date.parse(dates[left]);
  const tr = Date.parse(dates[right]);
  if (!Number.isFinite(tt) || !Number.isFinite(tl) || !Number.isFinite(tr)) return right;
  return tt - tl <= tr - tt ? left : right;
}

function xLabelIndices(n: number): number[] {
  if (n <= 1) return [0];
  return Array.from(
    new Set([0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1]),
  );
}

/**
 * 美债收益率图（原生 SVG）：
 * - 四条线 1Y(accent) / 5Y(gold) / 10Y(ink 加粗锚线) / 30Y(ink-soft 虚线)，独立 y 轴（%）；
 * - 美联储目标利率区间浅金阶梯带（下限–上限）+ 已发生加息/降息三角标记（ink/gold，不用红绿）；
 * - 悬停/点按：日期、四档收益率、当日 Fed 目标区间。
 * 不与美股/商品同轴，不做双轴。
 */
export function YieldsChart({
  range,
  dates,
  us1y,
  us5y,
  us10y,
  us30y,
  band,
  events,
  unit,
}: {
  range: MacroRange;
  dates: string[];
  us1y: (number | null)[];
  us5y: (number | null)[];
  us10y: (number | null)[];
  us30y: (number | null)[];
  band: FedBandPoint[];
  events: FedEvent[];
  unit: string;
}) {
  const n = dates.length;
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const arrays: Record<YieldKey, (number | null)[]> = useMemo(
    () => ({ us_1y: us1y, us_5y: us5y, us_10y: us10y, us_30y: us30y }),
    [us1y, us5y, us10y, us30y],
  );

  useEffect(() => {
    setHoverIndex(null);
  }, [range, dates]);

  const domain = useMemo(() => {
    let min = Infinity;
    let max = -Infinity;
    for (const def of YIELD_DEFS) {
      for (const v of arrays[def.key]) {
        if (!isNum(v)) continue;
        if (v < min) min = v;
        if (v > max) max = v;
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) {
      return { min: 0, max: 1 };
    }
    const pad = (max - min) * 0.08;
    return { min: min - pad, max: max + pad };
  }, [arrays]);

  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) => 100 - ((v - domain.min) / (domain.max - domain.min)) * 100;

  const paths = useMemo(() => {
    return YIELD_DEFS.map((def) => {
      const arr = arrays[def.key];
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
  }, [arrays, domain, n]);

  /** Fed 目标区间阶梯带：窗口内按生效日切换；窗口起点前使用最近一次事件。 */
  const bandSegs = useMemo(() => {
    const out: { key: string; x0: number; x1: number; low: number; high: number }[] = [];
    if (!band?.length || n < 2) return out;
    const windowStart = dates[0];
    const windowEnd = dates[n - 1];
    for (let k = 0; k < band.length; k += 1) {
      const b = band[k];
      const start = b.date;
      const next = k + 1 < band.length ? band[k + 1].date : null;
      if (next != null && next <= windowStart) continue;
      if (start > windowEnd) break;
      if (b.low == null || b.high == null || !Number.isFinite(b.low) || !Number.isFinite(b.high)) {
        continue;
      }
      const x0 = start < windowStart ? 0 : xOf(nearestIndex(dates, start));
      const x1 = next == null || next > windowEnd ? 100 : xOf(nearestIndex(dates, next));
      if (x1 <= x0) continue;
      out.push({ key: `${start}-${k}`, x0, x1, low: b.low, high: b.high });
    }
    return out;
  }, [band, dates, n]);

  const markers = useMemo(() => {
    if (!events?.length || n < 2) return [];
    return events
      .filter((e) => e.date >= dates[0])
      .map((e) => {
        const idx = nearestIndex(dates, e.date);
        return { e, x: xOf(idx), idx };
      })
      .sort((a, b) => a.x - b.x);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, dates, n]);

  /** 标签防重叠：间距 ≥9% 才显示；始终保留最右一个事件标签。 */
  const labeled = useMemo(() => {
    const out: { x: number; e: FedEvent }[] = [];
    let lastX = -Infinity;
    markers.forEach((m, idx) => {
      const force = idx === markers.length - 1;
      if (force || m.x - lastX >= 9) {
        out.push({ x: m.x, e: m.e });
        lastX = m.x;
      }
    });
    return out;
  }, [markers]);

  const hover = hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const hoverDate = hover != null ? dates[hover] : null;
  const hoverBand = hoverDate ? fedBandAt(band, hoverDate) : null;
  const hoverEvent = hoverDate ? events.find((e) => e.date === hoverDate) : undefined;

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

  return (
    <div className="min-w-0" data-yields-chart>
      <div className="flex min-w-0 gap-1.5">
        <div className={`relative w-10 shrink-0 ${CHART_H}`} aria-hidden data-yaxis>
          {yTicks.map((t, i) => (
            <span
              key={i}
              className={`${CHART_TICK_CLASS} absolute right-0 -translate-y-1/2`}
              style={{ top: `${yOf(t)}%` }}
            >
              {fmtNum(t, 2)}
            </span>
          ))}
          <span className={`${CHART_TICK_CLASS} absolute left-0 top-0`}>{unit}</span>
        </div>

        <div
          className={`relative min-w-0 flex-1 ${CHART_H} ${CHART_DRAW_CLASS}`}
          role="img"
          aria-label="美债 1Y/5Y/10Y/30Y 收益率与美联储目标利率区间带、加息降息标记"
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

            <g data-fed-band>
              {bandSegs.map((b) => {
                const yHigh = Math.max(0, Math.min(100, yOf(b.high)));
                const yLow = Math.max(0, Math.min(100, yOf(b.low)));
                const d = `M ${b.x0.toFixed(2)} ${yHigh.toFixed(2)} L ${b.x1.toFixed(2)} ${yHigh.toFixed(2)} L ${b.x1.toFixed(2)} ${yLow.toFixed(2)} L ${b.x0.toFixed(2)} ${yLow.toFixed(2)} Z`;
                return (
                  <path
                    key={b.key}
                    d={d}
                    fill="var(--color-gold)"
                    fillOpacity="0.12"
                    stroke="var(--color-gold)"
                    strokeOpacity="0.55"
                    strokeWidth="1"
                    vectorEffect="non-scaling-stroke"
                  />
                );
              })}
            </g>

            {paths.map((p) =>
              p.segs.map((seg, i) => (
                <polyline
                  key={`${p.key}-${i}`}
                  points={seg}
                  fill="none"
                  stroke={p.color}
                  strokeWidth={p.width}
                  strokeDasharray={p.dash}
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

          {markers.map(({ e, x }) => {
            const hike = e.direction === "hike";
            return (
              <span
                key={`${e.date}-${e.change_bp}-${e.direction}`}
                className="pointer-events-none absolute top-[2px] z-[4] -translate-x-1/2"
                style={{ left: `${x}%` }}
                data-fed-event-marker
                data-fed-event-date={e.date}
                data-fed-event-direction={e.direction}
                title={`${e.date} ${fedDirectionLabel(e.direction)} ${fmtFedBp(e)} → ${fmtFedRange(e.target_low, e.target_high)}`}
              >
                <span
                  aria-hidden
                  className="block h-0 w-0 border-l-[4px] border-r-[4px] border-transparent"
                  style={
                    hike
                      ? { borderBottom: "6px solid var(--color-ink)" }
                      : { borderTop: "6px solid var(--color-gold)" }
                  }
                />
              </span>
            );
          })}
          {labeled.map(({ e, x }) =>
            e.change_bp == null ? null : (
              <span
                key={`label-${e.date}`}
                className={`${CHART_NOTE_CLASS} pointer-events-none absolute top-px z-[4] hidden whitespace-nowrap min-[700px]:inline`}
                style={
                  x > 72
                    ? { right: `${100 - x}%`, marginRight: "6px" }
                    : { left: `${x}%`, marginLeft: "6px" }
                }
                data-fed-event-label={e.date}
              >
                <span style={{ color: e.direction === "hike" ? "var(--color-ink)" : "var(--color-gold)" }}>
                  {fmtFedBp(e)}
                </span>
              </span>
            ),
          )}

          <div
            className="absolute inset-0 cursor-crosshair"
            style={{ touchAction: "pan-y" }}
            onPointerMove={handlePointer}
            onPointerDown={handlePointer}
            onPointerLeave={() => setHoverIndex(null)}
            data-yields-hover-surface
          />

          {hover != null && (
            <div
              className="pointer-events-none absolute top-1 z-10 w-[210px] max-w-[calc(100%-8px)] rounded-md border border-panel-line bg-panel p-2 text-[11px] leading-4 shadow-panel"
              style={tipStyle}
              data-yields-tip
            >
              <div className="num font-medium text-ink">{dates[hover]}</div>
              <div className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
                {YIELD_DEFS.map((def) => (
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
                      {isNum(arrays[def.key][hover]) ? `${fmtNum(arrays[def.key][hover], 2)}%` : "—"}
                    </span>
                  </span>
                ))}
                <span className="text-ink-soft">目标区间</span>
                <span className="num text-right">
                  {hoverBand ? fmtFedRange(hoverBand.low, hoverBand.high) : "—"}
                </span>
              </div>
              {hoverEvent && (
                <div className="mt-1 border-t border-panel-line/60 pt-1 text-[11px] leading-4">
                  <span className="text-ink-soft">当日事件：</span>
                  <span style={{ color: hoverEvent.direction === "hike" ? "var(--color-ink)" : "var(--color-gold)" }}>
                    {fedDirectionLabel(hoverEvent.direction)} {fmtFedBp(hoverEvent)} →{" "}
                    {fmtFedRange(hoverEvent.target_low, hoverEvent.target_high)}
                  </span>
                </div>
              )}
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
        {YIELD_DEFS.map((def) => (
          <span key={def.key} className="inline-flex items-center gap-1">
            <span
              aria-hidden
              className="inline-block w-4"
              style={{
                borderTop: `${def.width}px ${def.dash ? "dashed" : "solid"} ${def.color}`,
              }}
            />
            {def.name}
          </span>
        ))}
        <span className="inline-flex items-center gap-1">
          <span
            aria-hidden
            className="inline-block h-2.5 w-4 border border-gold/60"
            style={{ backgroundColor: "color-mix(in srgb, var(--color-gold) 18%, transparent)" }}
          />
          目标区间带（下限–上限）
        </span>
        <span className="inline-flex items-center gap-1">
          <span aria-hidden className="text-[11px] text-ink">▲</span>加息
          <span aria-hidden className="text-[11px] text-gold">▼</span>降息
          <span className="text-[11px]">中性色，不用红绿</span>
        </span>
      </div>
    </div>
  );
}
