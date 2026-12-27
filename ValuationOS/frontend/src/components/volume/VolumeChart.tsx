import { useMemo } from "react";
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
import {
  extremeTone,
  fmtPeakAmount,
  volumeStatusTag,
  type VolumeExtreme,
  type VolumeLatest,
  type VolumeRange,
  type VolumeSeries,
} from "../../lib/volume";

const MA_DEFS = [
  { key: "ma20_yi", name: "MA20", color: "var(--color-gold)", dash: undefined },
  { key: "ma60_yi", name: "MA60", color: "var(--color-accent)", dash: undefined },
  { key: "ma250_yi", name: "MA250", color: "var(--color-ink-soft)", dash: "4 3" },
] as const;

const CHART_H = "h-[220px] min-[900px]:h-[300px]";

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
 * 两市成交额主图（原生 SVG，无图表库）：
 * - 1 年：柱状 + MA20/60/250；3/5 年：面积/细线 + MA；
 * - 极值事件：浅色区间带 + 峰值点（HTML 圆点，避免 viewBox 拉伸变形）；
 * - 悬停/点按：日期、成交额、分位/z（近似）、均线、上证收盘。
 * 颜色只表示量能温度，不使用涨跌方向色。
 */
export function VolumeChart({
  range,
  series,
  extremes,
  latest,
  showExtremes,
  showXLabels,
  hoverIndex,
  onHoverIndex,
}: {
  range: VolumeRange;
  series: VolumeSeries;
  extremes: VolumeExtreme[];
  latest: VolumeLatest | null;
  showExtremes: boolean;
  showXLabels: boolean;
  hoverIndex: number | null;
  onHoverIndex: (i: number | null) => void;
}) {
  const dates = series.dates;
  const totals = series.total_yi;
  const n = dates.length;

  const domain = useMemo(() => {
    let max = 0;
    for (const arr of [series.total_yi, series.ma20_yi, series.ma60_yi, series.ma250_yi]) {
      for (const v of arr) if (isNum(v)) max = Math.max(max, v);
    }
    return max > 0 ? max * 1.07 : 1;
  }, [series]);

  /** 悬停分位/z 近似：向前最多 250 个图内采样点（不含当日）。3/5 年为降采样点。 */
  const approx = useMemo(() => {
    return totals.map((v, i) => {
      if (!isNum(v)) return null;
      const start = Math.max(0, i - 250);
      const prev = totals.slice(start, i).filter(isNum);
      if (prev.length < 25) return null;
      let below = 0;
      let sum = 0;
      let sumSq = 0;
      for (const x of prev) {
        if (x <= v) below += 1;
        sum += x;
        sumSq += x * x;
      }
      const mean = sum / prev.length;
      const variance = Math.max(0, sumSq / prev.length - mean * mean);
      const sd = Math.sqrt(variance);
      return { pct: (below / prev.length) * 100, z: sd > 0 ? (v - mean) / sd : null };
    });
  }, [totals]);

  const xOf = (i: number) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const yOf = (v: number) => 100 - (v / domain) * 100;

  const bars = useMemo(() => {
    if (n < 2) return [];
    const step = 100 / (n - 1);
    const width = Math.max(0.16, Math.min(step * 0.62, 4));
    return totals
      .map((v, i) => (isNum(v) ? { i, v, x: xOf(i) - width / 2, width } : null))
      .filter((b): b is { i: number; v: number; x: number; width: number } => Boolean(b));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [totals, n]);

  const area = useMemo(() => {
    const pts: string[] = [];
    totals.forEach((v, i) => {
      if (isNum(v)) pts.push(`${xOf(i).toFixed(2)},${yOf(v).toFixed(2)}`);
    });
    if (pts.length < 2) return null;
    return {
      line: pts.join(" "),
      polygon: `${xOf(0).toFixed(2)},100 ${pts.join(" ")} ${xOf(n - 1).toFixed(2)},100`,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [totals, n, domain]);

  const maPaths = useMemo(
    () =>
      MA_DEFS.map((def) => {
        const arr = series[def.key];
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
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [series, domain],
  );

  const visibleEvents = useMemo(() => {
    if (!showExtremes || n < 2) return [];
    const first = dates[0];
    const last = dates[n - 1];
    return extremes
      .filter((e) => e.end >= first && e.start <= last)
      .map((e) => {
        const s = nearestIndex(dates, e.start);
        const en = nearestIndex(dates, e.end);
        const p = nearestIndex(dates, e.peak_date);
        const pv = p >= 0 ? totals[p] : null;
        return { e, s, en, p, pv };
      })
      .filter((x) => x.s >= 0 && x.en >= 0);
  }, [extremes, dates, totals, n, showExtremes]);

  const hover =
    hoverIndex != null && hoverIndex >= 0 && hoverIndex < n ? hoverIndex : null;
  const hoverTotal = hover != null ? totals[hover] : null;
  const hoverApprox = hover != null ? approx[hover] : null;
  const isLatest = hover != null && hover === n - 1;
  const hoverPct = isLatest ? (latest?.pct_1y ?? hoverApprox?.pct ?? null) : (hoverApprox?.pct ?? null);
  const hoverZ = isLatest ? (latest?.z_250 ?? hoverApprox?.z ?? null) : (hoverApprox?.z ?? null);
  const hoverStatus = volumeStatusTag(isLatest ? (latest?.pct_1y ?? null) : hoverPct);
  const hoverClose = hover != null ? series.sh_close[hover] : null;

  const yTicks = [0, domain / 2, domain];
  const maLatest = (def: (typeof MA_DEFS)[number]) => {
    if (def.key === "ma20_yi") return latest?.ma20_yi ?? null;
    if (def.key === "ma60_yi") return latest?.ma60_yi ?? null;
    return latest?.ma250_yi ?? null;
  };

  function handlePointer(e: ReactPointerEvent<HTMLDivElement>) {
    if (n < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = (e.clientX - rect.left) / rect.width;
    const i = Math.round(Math.min(1, Math.max(0, ratio)) * (n - 1));
    onHoverIndex(i);
  }

  const tipX = hover != null ? xOf(hover) : 50;
  const tipStyle =
    tipX < 35
      ? { left: 0 }
      : tipX > 65
        ? { right: 0 }
        : { left: `${tipX}%`, transform: "translateX(-50%)" };

  return (
    <div className="min-w-0" data-volume-chart data-volume-chart-range={range}>
      <div className="flex min-w-0 gap-1.5">
        <div className={`relative w-12 shrink-0 ${CHART_H}`} aria-hidden>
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
          aria-label={`两市成交额${range.toUpperCase()}走势与 MA20/60/250${showExtremes ? "，含极端量能事件标记" : ""}`}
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

            {visibleEvents.map(({ e, s, en }, idx) => {
              const x = xOf(s);
              const w = Math.max(xOf(en) - x, 0.35);
              return (
                <rect
                  key={`band-${e.start}-${e.end}-${idx}`}
                  x={x}
                  y="0"
                  width={w}
                  height="100"
                  fill={toneColor(extremeTone(e))}
                  opacity="0.11"
                />
              );
            })}

            {range === "1y"
              ? bars.map((b) => (
                  <rect
                    key={`bar-${b.i}`}
                    x={b.x}
                    y={yOf(b.v)}
                    width={b.width}
                    height={100 - yOf(b.v)}
                    rx={Math.min(0.4, b.width / 2)}
                    fill="var(--color-ink-soft)"
                    opacity="0.3"
                  />
                ))
              : area && (
                  <>
                    <polygon points={area.polygon} fill="var(--color-ink-soft)" opacity="0.12" />
                    <polyline
                      points={area.line}
                      fill="none"
                      stroke="var(--color-ink-soft)"
                      strokeWidth={CHART.lineWidth}
                      strokeOpacity="0.7"
                      strokeLinejoin="round"
                      vectorEffect="non-scaling-stroke"
                    />
                  </>
                )}

            {maPaths.map((ma) =>
              ma.segs.map((seg, i) => (
                <polyline
                  key={`${ma.key}-${i}`}
                  points={seg}
                  fill="none"
                  stroke={ma.color}
                  strokeWidth={ma.key === "ma250_yi" ? CHART.secondaryLineWidth : 1.5}
                  strokeOpacity={ma.key === "ma250_yi" ? "0.75" : "0.95"}
                  strokeDasharray={ma.dash}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              )),
            )}

            {hover != null && (
              <>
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
                {isNum(hoverTotal) && (
                  <line
                    x1="0"
                    y1={yOf(hoverTotal)}
                    x2="100"
                    y2={yOf(hoverTotal)}
                    stroke="var(--color-ink-soft)"
                    strokeOpacity="0.25"
                    strokeWidth="1"
                    vectorEffect="non-scaling-stroke"
                  />
                )}
              </>
            )}
          </svg>

          {showExtremes &&
            visibleEvents.map(({ e, p, pv }, idx) =>
              isNum(pv) ? (
                <span
                  key={`dot-${e.start}-${idx}`}
                  title={`${e.peak_date} · ${fmtPeakAmount(e.peak_yi)} · ${e.label}`}
                  className={CHART_DOT_CLASS}
                  style={chartDotStyle(toneColor(extremeTone(e)), {
                    left: `${xOf(p)}%`,
                    top: `${yOf(pv)}%`,
                  })}
                />
              ) : null,
            )}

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
            onPointerLeave={() => onHoverIndex(null)}
            data-volume-hover-surface
          />

          {hover != null && (
            <div
              className="pointer-events-none absolute top-1 z-10 w-[198px] max-w-[calc(100%-8px)] rounded-md border border-panel-line bg-panel p-2 text-[11px] leading-4 shadow-panel"
              style={tipStyle}
              data-volume-tip
            >
              <div className="flex flex-wrap items-center justify-between gap-x-2">
                <span className="num font-medium text-ink">{dates[hover]}</span>
                <span
                  className="border px-1 py-px text-[11px] font-medium"
                  style={{ color: toneColor(hoverStatus.tone), borderColor: toneColor(hoverStatus.tone) }}
                >
                  {hoverStatus.label}
                </span>
              </div>
              <div className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2">
                <span className="text-ink-soft">两市成交额</span>
                <b className="num text-right text-ink">
                  {isNum(hoverTotal) ? `${fmtNum(hoverTotal, 1)} 亿` : "—"}
                </b>
                <span className="text-ink-soft">{isLatest ? "1 年分位" : "分位(近似)"}</span>
                <span className="num text-right">{hoverPct != null ? `${fmtNum(hoverPct, 1)}%` : "—"}</span>
                <span className="text-ink-soft">z(250)</span>
                <span className="num text-right">{hoverZ != null ? fmtNum(hoverZ, 2) : "—"}</span>
                <span className="text-ink-soft">MA20 / 60 / 250</span>
                <span className="num text-right">
                  {fmtNum(series.ma20_yi[hover], 0)} / {fmtNum(series.ma60_yi[hover], 0)} /{" "}
                  {fmtNum(series.ma250_yi[hover], 0)}
                </span>
                <span className="text-ink-soft">上证收盘</span>
                <span className="num text-right">{fmtNum(hoverClose, 2)}</span>
              </div>
              {hoverPct != null && !isLatest && (
                <div className={`mt-0.5 ${CHART_NOTE_CLASS}`}>
                  分位/z 按图内采样点向前近似；精确值见上方读数。
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {showXLabels && (
        <div className={`ml-[54px] mt-1 flex justify-between gap-2 ${CHART_TICK_CLASS}`}>
          {xLabelIndices(n).map((i) => (
            <span key={i}>{dates[i]}</span>
          ))}
        </div>
      )}

      <div className={`mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 ${CHART_LEGEND_CLASS}`}>
        <span className="inline-flex items-center gap-1">
          <span
            aria-hidden
            className="inline-block h-1.5 w-4 rounded-[2px]"
            style={{ backgroundColor: "var(--color-ink-soft)", opacity: 0.45 }}
          />
          两市成交额
        </span>
        {MA_DEFS.map((ma) => (
          <span key={ma.key} className="inline-flex items-center gap-1">
            <span
              aria-hidden
              className="inline-block h-[2px] w-4"
              style={{
                backgroundColor: ma.color,
                opacity: ma.key === "ma250_yi" ? 0.75 : 1,
              }}
            />
            {ma.name}
            <span className="num" style={{ color: ma.color }}>
              {fmtNum(maLatest(ma), 0)}
            </span>
          </span>
        ))}
        {showExtremes && (
          <>
            <span className="inline-flex items-center gap-1">
              <span
                aria-hidden
                className="inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: toneColor("hot") }}
              />
              高位放量
            </span>
            <span className="inline-flex items-center gap-1">
              <span
                aria-hidden
                className="inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: toneColor("cold") }}
              />
              低位缩量
            </span>
          </>
        )}
      </div>
    </div>
  );
}
