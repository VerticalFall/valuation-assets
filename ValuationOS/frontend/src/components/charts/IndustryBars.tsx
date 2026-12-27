import { fmtNum } from "../../lib/tone";
import { CHART_DRAW_CLASS } from "./chartStyle";

export type IndustryRow = { label: string; weight: number | null | undefined };

/**
 * 行业占比条：权重是结构数据，不用状态色；统一用 accent 蓝。
 * scale 为满格权重（默认自动取最大值向上取整到 10）。
 */
export function IndustryBars({
  rows,
  scale,
  className = "",
}: {
  rows: IndustryRow[];
  scale?: number;
  className?: string;
}) {
  const maxWeight = Math.max(
    10,
    ...rows.map((r) => (r.weight != null && Number.isFinite(r.weight) ? r.weight : 0)),
  );
  const full = scale ?? Math.ceil(maxWeight / 10) * 10;
  return (
    <div className={`min-w-0 space-y-1.5 ${CHART_DRAW_CLASS} ${className}`}>
      {rows.map((row) => {
        const has = row.weight != null && Number.isFinite(row.weight);
        const w = has ? Math.min(100, (Math.max(0, row.weight as number) / full) * 100) : 0;
        return (
          <div
            key={row.label}
            className="grid grid-cols-[76px_minmax(0,1fr)_52px] items-center gap-2"
            title={`${row.label} ${has ? fmtNum(row.weight, 2) + "%" : "—"}`}
          >
            <span className="truncate text-[11px] text-ink-soft">{row.label}</span>
            <span className="relative block h-2 overflow-hidden rounded-full bg-panel-line/60">
              <span
                className="gain-fill absolute inset-y-0 left-0 rounded-full bg-[color:var(--color-accent)] opacity-70"
                style={{ width: `${w}%` }}
              />
            </span>
            <span className="num text-right text-[11px]">
              {has ? `${fmtNum(row.weight, 1)}%` : "—"}
            </span>
          </div>
        );
      })}
    </div>
  );
}
