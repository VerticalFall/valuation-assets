import { fmtNum, toneColor, toneFromPercentile } from "../../lib/tone";
import { CHART_DRAW_CLASS, CHART_TICK_CLASS } from "./chartStyle";

/**
 * PE 分位条：0–100 水平条，20/80 分区底色，当前游标按分位状态色。
 * 分位 >80 = state-hot 红，<20 = cold 绿；缺失显示“样本不足”。
 */
export function PePercentileBar({
  label,
  value,
  digits = 1,
  showScale = false,
  className = "",
}: {
  label: string;
  value: number | null | undefined;
  digits?: number;
  showScale?: boolean;
  className?: string;
}) {
  const has = value != null && Number.isFinite(value);
  const pct = has ? Math.max(0, Math.min(100, value as number)) : 0;
  const tone = toneFromPercentile(has ? value : null);
  const color = has ? toneColor(tone) : "var(--color-muted)";
  return (
    <div className={`min-w-0 ${CHART_DRAW_CLASS} ${className}`}>
      <div className="flex items-center gap-2">
        <span className={`w-9 shrink-0 ${CHART_TICK_CLASS}`}>{label}</span>
        <span
          className="relative block h-2.5 min-w-0 flex-1 overflow-hidden rounded-full border border-panel-line/60 bg-panel-soft"
          role="img"
          aria-label={`${label} PE 分位 ${has ? fmtNum(value, digits) + "%" : "样本不足"}`}
        >
          <span className="absolute inset-y-0 left-0 w-[20%] bg-[color:var(--color-state-cold)] opacity-[0.13]" />
          <span className="absolute inset-y-0 right-0 w-[20%] bg-[color:var(--color-state-hot)] opacity-[0.15]" />
          {has && (
            <span
              className="absolute -top-0.5 h-[calc(100%+4px)] w-[2px] rounded-full"
              style={{ left: `calc(${pct}% - 1px)`, backgroundColor: color }}
            />
          )}
        </span>
        <span className="num w-14 shrink-0 text-right text-[11.5px] font-medium" style={{ color }}>
          {has ? `${fmtNum(value, digits)}%` : "样本不足"}
        </span>
      </div>
      {showScale && (
        <div className={`ml-11 mt-0.5 flex justify-between ${CHART_TICK_CLASS}`}>
          <span>0%</span>
          <span>50%</span>
          <span>100%</span>
        </div>
      )}
    </div>
  );
}
