import type { MarketMarker } from "../../lib/market";
import { fmtNum, fmtSigned } from "../../lib/tone";

const KIND_TONE: Record<string, string> = {
  top: "var(--color-state-hot)",
  bottom: "var(--color-state-cool)",
  view: "var(--color-muted)",
};
const KIND_LABEL: Record<string, string> = {
  top: "顶",
  bottom: "底",
  view: "观点",
};

/**
 * 历史顶底时间轴：只标日期/收盘/温度，close/temp 为 null 的 view 不画点。
 * 文案强制“历史参考，非买卖信号；底部是区域不是点”。
 */
export function HistoryMarkers({
  markers,
  stats,
  note,
  source,
  className = "",
}: {
  markers: MarketMarker[] | null | undefined;
  stats?: { top_avg?: number; bottom_avg?: number } | null;
  note?: string | null;
  source?: string | null;
  className?: string;
}) {
  const list = markers ?? [];
  if (list.length === 0) return null;
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1 text-[11px] text-ink-soft">
        <span>
          历史顶底 {list.filter((m) => m.kind !== "view").length} 点
          {stats?.top_avg != null && stats?.bottom_avg != null && (
            <>
              {" "}
              · 顶部均值 <span className="num text-state-hot">{fmtNum(stats.top_avg, 1)}</span>
              {" "}· 底部均值 <span className="num text-state-cool">{fmtNum(stats.bottom_avg, 1)}</span>
            </>
          )}
        </span>
        <span>历史参考，非买卖信号；底部是区域不是点</span>
      </div>
      <ol className="mt-1.5 flex flex-wrap gap-1.5">
        {list.map((m) => {
          const isView = m.kind === "view" || m.close == null;
          return (
            <li
              key={`${m.date}-${m.kind}`}
              title={m.label}
              className="min-w-0 rounded border px-1.5 py-0.5 text-[11px] leading-4"
              style={{
                borderColor: `${KIND_TONE[m.kind] ?? KIND_TONE.view}`,
                color: KIND_TONE[m.kind] ?? KIND_TONE.view,
                opacity: isView ? 0.85 : 1,
              }}
            >
              <span className="font-medium">{KIND_LABEL[m.kind] ?? m.kind}</span>{" "}
              <span className="num">{m.date.slice(0, 7)}</span>
              {!isView && (
                <>
                  {" "}
                  <span className="num">HS300 {fmtNum(m.close, 0)}</span>
                  {m.temp != null && <span className="num"> · {fmtSigned(m.temp, 1)}°</span>}
                </>
              )}
              {isView && <span className="ml-1">观点标注（无点位）</span>}
            </li>
          );
        })}
      </ol>
      {(note || source) && (
        <p className="mt-1 text-[11px] leading-3.5 text-ink-soft">
          {note}
          {source ? ` · 来源：${source}` : ""}
        </p>
      )}
    </div>
  );
}
