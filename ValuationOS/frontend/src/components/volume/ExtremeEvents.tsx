import { useMemo, useState } from "react";
import { fmtNum, toneColor } from "../../lib/tone";
import { extremeTone, extremeType, fmtPeakAmount, type VolumeExtreme } from "../../lib/volume";
import { Panel } from "../ui/Panel";

const DEFAULT_ROWS = 15;

/**
 * 极端量能事件表：250 日滚动分位识别，事件段合并后按时间倒序。
 * 只展示历史区间与数值，不展示胜率/概率/买卖信号。
 */
export function ExtremeEvents({ extremes }: { extremes: VolumeExtreme[] }) {
  const [expanded, setExpanded] = useState(false);

  const sorted = useMemo(
    () => [...extremes].sort((a, b) => b.start.localeCompare(a.start)),
    [extremes],
  );
  const shown = expanded ? sorted : sorted.slice(0, DEFAULT_ROWS);

  return (
    <Panel
      title="极端量能事件"
      sub="前 250 日分位 ≥95% 放量 / ≤5% 缩量，间隔 ≤5 个交易日合并 · 仅作历史参考"
      action={
        <span className="num text-[11px] text-ink-soft">
          共 {sorted.length} 段
          {sorted.length > DEFAULT_ROWS ? ` · 显示${expanded ? "全部" : `最近 ${DEFAULT_ROWS} 段`}` : ""}
        </span>
      }
      ariaLabel="极端量能事件表"
    >
      {sorted.length === 0 ? (
        <div className="rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 px-3 py-6 text-center text-[11.5px] text-ink-soft">
          样本不足（需至少 250 个交易日）或暂无极端量能事件。
        </div>
      ) : (
        <>
          <div className="min-w-0 overflow-x-auto" data-volume-events>
            <table className="ledger-table min-w-[570px]">
              <caption className="sr-only">两市成交额极端量能事件，按时间倒序</caption>
              <thead>
                <tr className="text-ink-soft">
                  <th className="py-1.5 pr-2 text-left font-medium">区间</th>
                  <th className="px-1.5 py-1.5 text-left font-medium">类型</th>
                  <th className="px-1.5 py-1.5 text-right font-medium">峰值日</th>
                  <th className="px-1.5 py-1.5 text-right font-medium">峰值成交额</th>
                  <th className="px-1.5 py-1.5 text-right font-medium">当时上证</th>
                  <th className="px-1.5 py-1.5 text-right font-medium">250日位置</th>
                  <th className="py-1.5 pl-1.5 text-right font-medium">持续</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((e, idx) => {
                  const tone = extremeTone(e);
                  return (
                    <tr
                      key={`${e.start}-${e.end}-${idx}`}
                      className="border-b border-panel-line/50 align-top"
                      data-volume-event-row
                      data-volume-event-kind={e.kind}
                    >
                      <td className="num whitespace-nowrap py-1.5 pr-2">
                        {e.start === e.end ? e.start : `${e.start} → ${e.end}`}
                      </td>
                      <td className="whitespace-nowrap px-1.5 py-1.5">
                        <span
                          className="inline-block rounded-[var(--radius-chip)] border px-1.5 py-0.5 text-[11px] leading-4"
                          style={{ color: toneColor(tone), borderColor: toneColor(tone) }}
                        >
                          {extremeType(e)}
                        </span>
                      </td>
                      <td className="num whitespace-nowrap px-1.5 py-1.5 text-right">{e.peak_date}</td>
                      <td className="num whitespace-nowrap px-1.5 py-1.5 text-right">
                        {fmtPeakAmount(e.peak_yi)}
                      </td>
                      <td className="num whitespace-nowrap px-1.5 py-1.5 text-right">
                        {fmtNum(e.sh_close, 2)}
                      </td>
                      <td className="num whitespace-nowrap px-1.5 py-1.5 text-right">
                        {e.position_pct != null ? `${fmtNum(e.position_pct, 1)}%` : "—"}
                      </td>
                      <td className="whitespace-nowrap py-1.5 pl-1.5 text-right">
                        {e.days <= 1 ? "1 日（脉冲）" : `${e.days} 日`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] leading-4 text-ink-soft">
              “高位/低位”指当时上证收盘在 250 日区间的位置，是参考区域，不是精确点位；窄屏可左右滑动表格。
            </span>
            {sorted.length > DEFAULT_ROWS && (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                aria-expanded={expanded}
                className="btn btn-outline btn-sm min-h-[32px] shrink-0"
                data-volume-events-more
              >
                {expanded ? "收起" : `展开全部 ${sorted.length} 段`}
              </button>
            )}
          </div>
        </>
      )}
    </Panel>
  );
}
