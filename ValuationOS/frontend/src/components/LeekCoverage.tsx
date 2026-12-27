import { fmtNum } from "../lib/tone";

export type LeekReading = {
  key: string;
  name: string;
  score: number | null;
  label: string;
  note: string;
  state: "ok" | "partial" | "missing";
};
export type ScoreSummary = {
  items: LeekReading[];
  valid: number;
  total: number;
  partial: number;
  mean: number | null;
};

export function readingTitle(s: LeekReading) {
  const text = s.score == null ? "缺失" : `${s.score}° ${s.state === "partial" ? "估算" : s.label}`;
  return [s.name, text, s.note].filter(Boolean).join(" · ");
}

/** 所有页面消费同一个后端汇总。原始 v4 scores 中的 50 可能是缺失占位。 */
export function LeekCoverage({ summary, compact }: { summary?: ScoreSummary; compact?: boolean }) {
  if (!summary) return <p className="text-xs text-ink-soft">未记录温度计覆盖情况</p>;
  const { valid, total, partial, mean, items } = summary;
  const missing = total - valid - partial;
  return (
    <div className="min-w-0 text-[11.5px] leading-5 text-ink-soft">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <span className="num font-medium text-ink">有效 {valid}/{total}</span>
        {partial > 0 && <span className="text-warning">估算 {partial} 项</span>}
        {missing > 0 && <span className="text-warning">缺失 {missing} 项</span>}
        {mean == null ? <span>数据不全，暂停计算均值</span> : (
          <span>五项均值 <b className="num text-[16px] text-ink">{fmtNum(mean, 1)}</b></span>
        )}
      </div>
      <p>讨论热度仅反映两市成交额环比变化。</p>
      {!compact && items.filter((s) => s.state !== "ok").map((s) => (
        <p key={s.key} className="text-warning">{s.name} · {s.state === "partial" ? "估算" : "缺失"} · {s.note}</p>
      ))}
    </div>
  );
}
