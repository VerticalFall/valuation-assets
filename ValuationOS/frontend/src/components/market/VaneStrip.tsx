import { zoneLabel, type MarketVane } from "../../lib/market";
import { fmtNum, fmtSigned, toneColor, toneFromZone } from "../../lib/tone";

/**
 * 四大风向标：本地 2/4 有数据（汇金/国家队、整体 PE），其余灰显“未接入”。
 * 不引用外部定性值；方向色用于净申购，状态色用于 PE 分位。
 */
export function VaneStrip({ vanes }: { vanes: MarketVane[] | null | undefined }) {
  const list = vanes ?? [];
  if (list.length === 0) return null;
  return (
    <div className="grid min-w-0 grid-cols-2 gap-1.5 min-[900px]:grid-cols-4">
      {list.map((v) => {
        const unavailable = v.status !== "ok" || v.value == null;
        if (unavailable) {
          return (
            <div
              key={v.key}
              className="min-w-0 rounded-md border border-dashed border-panel-line bg-panel-soft px-2 py-1.5"
              title={v.note ?? v.text}
            >
              <div className="text-[11px] text-ink-soft">{v.label}</div>
              <div className="mt-0.5 text-[12px] text-muted">未接入</div>
              <div className="mt-0.5 text-[11px] leading-3.5 text-ink-soft">无本地数据源</div>
            </div>
          );
        }
        const flow = v.direction === "up" || (v.key === "huijin_national_team" && (v.value ?? 0) > 0);
        const pe = v.key === "market_pe";
        const color = pe
          ? toneColor(toneFromZone(v.state, v.percentile ?? undefined))
          : flow
            ? "var(--color-up)"
            : v.direction === "down"
              ? "var(--color-down)"
              : "var(--color-ink)";
        const display = pe
          ? `${fmtNum(v.value, 2)}${v.unit ? "" : ""}`
          : `${fmtSigned(v.value, 1)}`;
        return (
          <div
            key={v.key}
            className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-2 py-1.5"
            title={v.source ?? v.text}
          >
            <div className="text-[11px] text-ink-soft">{v.label}</div>
            <div className="num mt-0.5 truncate text-[15px] font-semibold leading-5" style={{ color }}>
              {display}
              {v.unit && <span className="ml-0.5 text-[11px] font-normal text-ink-soft">{v.unit}</span>}
              {pe && typeof v.percentile === "number" && (
                <span className="ml-1 text-[11px] font-normal text-ink-soft">分位 {fmtNum(v.percentile, 1)}%</span>
              )}
            </div>
            <div className="mt-0.5 line-clamp-2 text-[11px] leading-4 text-ink-soft">
              {pe ? zoneLabel(v.percentile_zone) : flow ? "流入/增持" : "参考"}
              <span className="block num">{v.asof ?? ""}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
