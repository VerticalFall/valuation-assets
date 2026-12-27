import type { ReactNode } from "react";

/**
 * 统一徽章：tone 使用功能/强调语义（不改动方向色含义）。
 * neutral/accent/success/warning/danger/outline；尺寸 sm=11px / md=11.5px。
 */
export type BadgeTone = "neutral" | "accent" | "success" | "warning" | "danger" | "outline";

const TONE_CLS: Record<BadgeTone, string> = {
  neutral: "border-line bg-paper-deep/60 text-ink-soft",
  accent: "border-accent/35 bg-accent/10 text-accent",
  success: "border-success/35 bg-success/10 text-success",
  warning: "border-warning/35 bg-warning/10 text-warning",
  danger: "border-danger/35 bg-danger/10 text-danger",
  outline: "border-line bg-transparent text-ink-soft",
};

export function Badge({
  tone = "neutral",
  size = "md",
  children,
  className = "",
  title,
}: {
  tone?: BadgeTone;
  size?: "sm" | "md";
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  const sizeCls = size === "sm" ? "px-1.5 py-0.5 text-[11px]" : "px-2 py-0.5 text-[11.5px]";
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-chip)] border font-medium leading-4 ${TONE_CLS[tone]} ${sizeCls} ${className}`}
    >
      {children}
    </span>
  );
}
