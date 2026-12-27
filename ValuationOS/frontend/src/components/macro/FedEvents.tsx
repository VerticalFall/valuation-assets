import { fedDirectionLabel, fmtFedBp, fmtFedRange, type FedEvent } from "../../lib/macro";

const MAX_ROWS = 12;

/**
 * 美联储已发生利率事件表（窗口内最近 8–12 条）：
 * 日期 / 方向 / 幅度 / 目标区间；中性 ink/gold 标签，不使用红绿。
 */
export function FedEvents({
  events,
  verifiedAt,
}: {
  events: FedEvent[];
  verifiedAt?: string | null;
}) {
  const sorted = [...events].sort((a, b) => b.date.localeCompare(a.date));
  const shown = sorted.slice(0, MAX_ROWS);

  return (
    <div className="mt-3 border-t border-panel-line/60 pt-2.5" data-fed-events>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="text-[12px] font-medium">美联储利率事件（已发生）</h3>
        <span className="text-[11px] text-ink-soft">
          窗口内最近 {Math.min(MAX_ROWS, sorted.length)} / {sorted.length} 条 · 来源：美联储官网
          {verifiedAt ? ` · 核验于 ${verifiedAt}` : ""}
        </span>
      </div>
      {sorted.length === 0 ? (
        <div className="mt-2 rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 px-3 py-4 text-center text-[11px] text-ink-soft">
          窗口内无利率变更事件。
        </div>
      ) : (
        <div className="mt-1.5 max-h-[240px] min-w-0 overflow-auto" data-fed-events-scroll>
          <table className="ledger-table min-w-[300px]">
            <caption className="sr-only">美联储目标利率变更事件，按生效日倒序</caption>
            <thead className="sticky top-0 bg-panel">
              <tr>
                <th>生效日</th>
                <th>方向</th>
                <th className="text-right">幅度</th>
                <th className="text-right">目标区间</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((e) => {
                const hike = e.direction === "hike";
                const color = hike ? "var(--color-ink)" : "var(--color-gold)";
                return (
                  <tr key={e.date} data-fed-event-row data-fed-event-date={e.date}>
                    <td className="num whitespace-nowrap">{e.date}</td>
                    <td className="whitespace-nowrap">
                      <span
                        className="inline-block rounded-[var(--radius-chip)] border px-1.5 py-0.5 text-[11px] leading-4"
                        style={{ color, borderColor: color }}
                      >
                        {fedDirectionLabel(e.direction)}
                      </span>
                    </td>
                    <td className="num whitespace-nowrap text-right" style={{ color }}>
                      {fmtFedBp(e)}
                    </td>
                    <td className="num whitespace-nowrap text-right">
                      {fmtFedRange(e.target_low, e.target_high)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
        只列已发生的目标区间变更；不含概率、预测或未公布路径。窄屏可在表内滑动/滚动。
      </p>
    </div>
  );
}
