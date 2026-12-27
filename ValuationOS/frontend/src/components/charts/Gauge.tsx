import { type Tone, toneColor } from "../../lib/tone";

/** 极坐标 → 画布坐标（角度：0°=右，90°=上，180°=左）。 */
function polar(cx: number, cy: number, r: number, deg: number) {
  const rad = (deg * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy - r * Math.sin(rad) };
}

const TICKS = [0, 25, 45, 65, 85, 100];

/**
 * 半圆仪表：0–100，刻度 0/25/45/65/85/100（市场温度五区）。
 * 颜色由 tone 决定（状态色），底轨用 panel-line。
 */
export function Gauge({
  value,
  tone,
  className = "",
  ariaLabel,
}: {
  value: number | null | undefined;
  tone: Tone;
  className?: string;
  ariaLabel?: string;
}) {
  const v = value == null || !Number.isFinite(value) ? null : Math.max(0, Math.min(100, value));
  const color = toneColor(tone);
  const cx = 120;
  const cy = 124;
  const r = 88;
  const start = polar(cx, cy, r, 180);
  const end = polar(cx, cy, r, 0);
  const track = `M ${start.x} ${start.y} A ${r} ${r} 0 0 1 ${end.x} ${end.y}`;
  const offset = v == null ? 100 : 100 - v;
  return (
    <div className={`relative min-w-0 ${className}`}>
      <svg
        viewBox="0 0 240 146"
        className="block h-auto w-full"
        role="img"
        aria-label={ariaLabel ?? `温度仪表 ${v == null ? "未验证" : v.toFixed(1)} / 100`}
      >
        <path
          d={track}
          fill="none"
          stroke="var(--color-panel-line)"
          strokeWidth="10"
          strokeLinecap="round"
        />
        {v != null && (
          <path
            className="gauge-arc"
            d={track}
            pathLength={100}
            fill="none"
            stroke={color}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray="100 100"
            strokeDashoffset={offset}
            style={{ strokeDashoffset: offset }}
          />
        )}
        {TICKS.map((tick) => {
          const deg = 180 - tick * 1.8;
          const a = polar(cx, cy, r - 9, deg);
          const b = polar(cx, cy, r + 4, deg);
          const label = polar(cx, cy, r + 17, deg);
          return (
            <g key={tick}>
              <line
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                stroke="var(--chart-tick)"
                strokeOpacity="0.55"
                strokeWidth="1"
              />
              <text
                x={label.x}
                y={label.y}
                textAnchor="middle"
                dominantBaseline="middle"
                className="chart-tick"
              >
                {tick}
              </text>
            </g>
          );
        })}
        {v == null && (
          <text x={cx} y={cy - 24} textAnchor="middle" className="chart-tick">
            未验证
          </text>
        )}
      </svg>
    </div>
  );
}
