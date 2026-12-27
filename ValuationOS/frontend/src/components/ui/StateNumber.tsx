import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { type Tone, fmtNum, isTone, toneColor } from "../../lib/tone";

export type NumberTone = Tone | "ink" | "up" | "down" | "muted" | "danger" | "success" | "warning";

const TONE_VAR: Record<Exclude<NumberTone, Tone>, string> = {
  ink: "var(--color-ink)",
  up: "var(--color-up)",
  down: "var(--color-down)",
  muted: "var(--color-muted)",
  danger: "var(--color-danger)",
  success: "var(--color-success)",
  warning: "var(--color-warning)",
};

export const numberToneColor = (tone: NumberTone): string =>
  isTone(tone) ? toneColor(tone) : TONE_VAR[tone];

const SIZE_CLASS = {
  hero: "text-[44px] max-[700px]:text-[36px] leading-none",
  xl: "text-[40px] max-[700px]:text-[32px] leading-none",
  lg: "text-[34px] max-[700px]:text-[28px] leading-none",
  md: "text-[28px] max-[700px]:text-[24px] leading-none",
  sm: "text-[22px] leading-none",
} as const;

/**
 * 数字 tween：仅 data-motion="lively" 时启用；标准/减少（app 或 OS）直接显示真实值。
 * 结束时 display 归零，渲染的始终是真实值本身（不会停在近似值）。
 */
function useLivelyNumber(target: number | null): number | null {
  const [display, setDisplay] = useState<number | null>(null);
  const shownRef = useRef<number | null>(target);
  const rafRef = useRef(0);

  useEffect(() => {
    cancelAnimationFrame(rafRef.current);
    if (target == null || !Number.isFinite(target)) {
      shownRef.current = target;
      setDisplay(null);
      return;
    }
    let lively = false;
    try {
      lively = document.documentElement.dataset.motion === "lively";
    } catch {
      lively = false;
    }
    let osReduce = false;
    try {
      osReduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch {
      osReduce = false;
    }
    const from = shownRef.current;
    shownRef.current = target;
    if (!lively || osReduce || from == null || from === target) {
      setDisplay(null);
      return;
    }
    const startedAt = performance.now();
    const duration = 400;
    setDisplay(from);
    const tick = (now: number) => {
      const p = Math.min(1, (now - startedAt) / duration);
      if (p >= 1) {
        setDisplay(null);
        return;
      }
      const eased = 1 - Math.pow(1 - p, 3);
      setDisplay(from + (target - from) * eased);
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafRef.current);
  }, [target]);

  return display;
}

/**
 * 状态数字：按数值/等级映射到 var(--color-state-*)；
 * 方向数字：固定 up/down，并强制显示 +/− 或由调用方补箭头。
 * 排版：tabular-nums + 600 字重 + −0.02em 字距。
 */
export function StateNumber({
  value,
  unit,
  tone = "ink",
  size = "lg",
  digits = 1,
  signed = false,
  fallback = "—",
  className = "",
  style,
  children,
}: {
  value: number | string | null | undefined;
  unit?: ReactNode;
  tone?: NumberTone;
  size?: keyof typeof SIZE_CLASS;
  digits?: number;
  signed?: boolean;
  fallback?: string;
  className?: string;
  style?: React.CSSProperties;
  children?: ReactNode;
}) {
  const numericTarget = typeof value === "number" && Number.isFinite(value) ? value : null;
  const tweened = useLivelyNumber(numericTarget);
  const missing = value == null || value === "";
  let text: string;
  if (missing) {
    text = fallback;
  } else if (tweened != null) {
    text = signed ? `${tweened > 0 ? "+" : ""}${fmtNum(tweened, digits)}` : fmtNum(tweened, digits);
  } else if (typeof value === "number") {
    text = signed
      ? `${value > 0 ? "+" : ""}${fmtNum(value, digits)}`
      : fmtNum(value, digits);
  } else {
    text = value;
  }
  const color = missing ? "var(--color-muted)" : numberToneColor(tone);
  return (
    <span
      className={`num inline-flex min-w-0 flex-wrap items-baseline gap-x-1 font-semibold tracking-[-0.02em] ${SIZE_CLASS[size]} ${className}`}
      style={{ color, ...style }}
    >
      <span>{text}</span>
      {unit != null && !missing && (
        <span className="text-[12px] font-normal tracking-normal text-ink-soft">{unit}</span>
      )}
      {children}
    </span>
  );
}
