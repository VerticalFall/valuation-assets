import { fmtNum, toneColor, toneFromScore } from "../../lib/tone";
import { CHART_DRAW_CLASS, CHART_TICK_CLASS } from "./chartStyle";

const FACTOR_LABEL: Record<string, string> = {
  pos: "价格位置",
  ma: "均线偏离",
  mom: "60 日动量",
  val: "PE 分位",
  heat: "成交热度",
};
const FACTOR_HINT: Record<string, string> = {
  pos: "750 日位置",
  ma: "MA250 偏离",
  mom: "60 日涨跌",
  val: "10 年 PE",
  heat: "成交额热度",
};

/** 五因子条：数值 0–100 用状态色；权重 30/20/15/25/10 明示。 */
export function FactorBars({
  factors,
  weights,
  className = "",
}: {
  factors: Record<string, number | null | undefined> | null | undefined;
  weights: Record<string, number> | null | undefined;
  className?: string;
}) {
  const order = ["pos", "ma", "mom", "val", "heat"];
  return (
    <div className={`min-w-0 space-y-1.5 ${CHART_DRAW_CLASS} ${className}`}>
      {order.map((key) => {
        const value = factors?.[key] ?? null;
        const weight = weights?.[key];
        const tone = toneFromScore(value);
        const color = value == null ? "var(--color-muted)" : toneColor(tone);
        return (
          <div
            key={key}
            className="grid grid-cols-[68px_minmax(0,1fr)_74px] items-center gap-2"
            title={`${FACTOR_LABEL[key]}（${FACTOR_HINT[key]}）${value == null ? "未验证" : fmtNum(value, 1)} · 权重 ${weight ?? "—"}%`}
          >
            <span className="truncate text-[11px] text-ink-soft">{FACTOR_LABEL[key]}</span>
            <span className="relative block h-2 overflow-hidden rounded-full bg-panel-line/60">
              <span
                className="gain-fill absolute inset-y-0 left-0 rounded-full"
                style={{ width: `${value == null ? 0 : Math.max(0, Math.min(100, value))}%`, backgroundColor: color }}
              />
            </span>
            <span className="num text-right text-[11px]">
              <span style={{ color }}>{value == null ? "—" : fmtNum(value, 1)}</span>
              <span className={`ml-1 ${CHART_TICK_CLASS}`}>×{weight ?? "—"}%</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}
