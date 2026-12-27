import { fmtNum, fmtSigned } from "../../lib/tone";
import { CHART, CHART_DRAW_CLASS, CHART_TICK_CLASS } from "./chartStyle";

/**
 * 每日净申购柱状图：红正绿负（A 股方向色），默认近 60 日；
 * 零轴居中，柱高按最大绝对值对称缩放。
 */
export function DailyNetBars({
  dates,
  values,
  maxBars = 60,
  height = 170,
  unit = "亿",
  className = "",
}: {
  dates: string[];
  values: (number | null | undefined)[];
  maxBars?: number;
  height?: number;
  unit?: string;
  className?: string;
}) {
  const pairs = dates
    .map((d, i) => ({ d, v: values[i] }))
    .filter((p): p is { d: string; v: number } => p.v != null && Number.isFinite(p.v))
    .slice(-maxBars);
  if (pairs.length < 2) {
    return (
      <div className={`flex items-center justify-center text-[11px] text-ink-soft ${className}`} style={{ height }}>
        序列未就绪
      </div>
    );
  }
  const maxAbs = Math.max(1, ...pairs.map((p) => Math.abs(p.v)));
  const n = pairs.length;
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="flex min-w-0 gap-1.5">
        <div className="relative w-11 shrink-0" style={{ height }} aria-hidden>
          <span className={`${CHART_TICK_CLASS} absolute right-0 top-0 -translate-y-1/2`}>
            +{fmtNum(maxAbs, 0)}
          </span>
          <span className={`${CHART_TICK_CLASS} absolute right-0 top-1/2 -translate-y-1/2`}>0</span>
          <span className={`${CHART_TICK_CLASS} absolute bottom-0 right-0 translate-y-1/2`}>
            -{fmtNum(maxAbs, 0)}
          </span>
        </div>
        <div
          className={`relative min-w-0 flex-1 ${CHART_DRAW_CLASS}`}
          style={{ height }}
          role="img"
          aria-label={`近 ${n} 日每日净申购，红正绿负`}
        >
          <div
            className="absolute inset-x-0 top-1/2 h-px"
            style={{ backgroundColor: CHART.grid }}
          />
          <div className="absolute inset-0 flex items-stretch">
            {pairs.map((p) => {
              const h = (Math.abs(p.v) / maxAbs) * 48;
              const up = p.v >= 0;
              return (
                <span
                  key={p.d}
                  title={`${p.d} · ${fmtSigned(p.v, 2)} ${unit}`}
                  className="relative min-w-0 flex-1"
                >
                  <span
                    className="absolute left-1/2 w-[68%] max-w-[10px] -translate-x-1/2 rounded-[2px]"
                    style={{
                      backgroundColor: up ? "var(--color-up)" : "var(--color-down)",
                      ...(up
                        ? { bottom: "50%", height: `${Math.max(1.5, h)}%` }
                        : { top: "50%", height: `${Math.max(1.5, h)}%` }),
                    }}
                  />
                </span>
              );
            })}
          </div>
        </div>
      </div>
      <div className={`ml-[50px] mt-1 flex justify-between ${CHART_TICK_CLASS}`}>
        <span>{pairs[0].d}</span>
        <span>近 {n} 日 · 红=净流入 / 绿=净流出</span>
        <span>{pairs[n - 1].d}</span>
      </div>
    </div>
  );
}
