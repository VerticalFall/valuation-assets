import { type Tone, fmtNum, toneColor } from "../../lib/tone";
import { CHART_DRAW_CLASS } from "./chartStyle";

/**
 * 温度计：桌面垂直（72×160 级别的 SVG），移动退化为水平条。
 * 分数缺失时显示“—”并以灰色空管呈现，不写 0。
 */
export function Thermometer({
  name,
  value,
  tone,
  label,
  className = "",
}: {
  name: string;
  value: number | null | undefined;
  tone: Tone;
  label?: string | null;
  className?: string;
}) {
  const has = value != null && Number.isFinite(value);
  const v = has ? Math.max(0, Math.min(100, value as number)) : 0;
  const color = has ? toneColor(tone) : "var(--color-muted)";
  const text = has ? `${fmtNum(v, 0)}°` : "—";
  return (
    <div className={`flex min-w-0 flex-col items-center text-center ${CHART_DRAW_CLASS} ${className}`}>
      <div className="text-[11px] leading-4 text-ink-soft">{name}</div>
      <div className="num mt-0.5 text-[26px] font-bold leading-none" style={{ color }}>
        {has ? fmtNum(v, 0) : "—"}
        {has && <span className="text-[11px] font-normal text-ink-soft">°</span>}
      </div>
      <div className="mt-0.5 h-4 text-[10.5px]" style={{ color }}>
        {has ? (label ?? "") : "未验证"}
      </div>
      <svg
        viewBox="0 0 48 148"
        className="mt-1 hidden h-[128px] w-[46px] min-[700px]:block"
        role="img"
        aria-label={`${name} ${text}`}
      >
        <rect x="19" y="6" width="10" height="120" rx="5" fill="var(--color-panel-line)" opacity="0.55" />
        <rect
          x="19"
          y={6 + 120 * (1 - v / 100)}
          width="10"
          height={120 * (v / 100)}
          rx="5"
          fill={color}
        />
        <circle cx="24" cy="132" r="12" fill={color} />
        <circle cx="24" cy="132" r="5" fill="var(--color-panel)" opacity="0.18" />
        {[25, 50, 75].map((t) => (
          <line
            key={t}
            x1="9"
            y1={6 + 120 * (1 - t / 100)}
            x2="15"
            y2={6 + 120 * (1 - t / 100)}
            stroke="var(--chart-tick)"
            strokeOpacity="0.45"
            strokeWidth="1"
          />
        ))}
      </svg>
      <div className="mt-2 w-full min-[700px]:hidden">
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-panel-line/60">
          <div
            className="gain-fill h-full rounded-full"
            style={{ width: `${v}%`, backgroundColor: color }}
          />
        </div>
      </div>
    </div>
  );
}
