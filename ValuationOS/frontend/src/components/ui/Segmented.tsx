import { useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";

/**
 * 可访问分段控件：
 * - role="group" + 原生 button tab 序；每个按钮 aria-pressed 表示选中；
 * - 背景滑块指示（CSS transition；data-motion=reduce 或系统 reduce 时静止）；
 * - ←/→/Home/End 在选项间移动焦点（Enter/Space 原生触发选择）。
 */
export type SegmentedOption<T extends string> = {
  id: T;
  label: ReactNode;
  title?: string;
};

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  optionDataAttr,
  className = "",
}: {
  options: Array<SegmentedOption<T>>;
  value: T;
  onChange: (id: T) => void;
  ariaLabel: string;
  /** 如 "density" → 按钮输出 data-density-option="id"（测试钩子） */
  optionDataAttr?: string;
  className?: string;
}) {
  const buttonsRef = useRef<Array<HTMLButtonElement | null>>([]);
  const count = options.length;
  const index = Math.max(0, options.findIndex((o) => o.id === value));

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const cur = buttonsRef.current.findIndex((b) => b === document.activeElement);
    if (cur < 0) return;
    let next = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (cur + 1) % count;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (cur - 1 + count) % count;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = count - 1;
    if (next >= 0) {
      e.preventDefault();
      buttonsRef.current[next]?.focus();
    }
  }

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      data-segmented
      onKeyDown={onKeyDown}
      className={`relative grid min-w-0 gap-0 rounded-[var(--radius-chip)] border border-line bg-paper-deep/60 p-1 ${className}`}
      style={{ gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` }}
    >
      <span
        aria-hidden
        className="pointer-events-none absolute inset-y-1 left-1 rounded-[calc(var(--radius-chip)-2px)] bg-card shadow-[0_1px_2px_rgba(0,0,0,0.08),0_4px_10px_rgba(0,0,0,0.06)] transition-transform duration-[var(--dur-base)] ease-[var(--ease-out)]"
        style={{
          width: `calc((100% - 8px) / ${count})`,
          transform: `translateX(${index * 100}%)`,
        }}
      />
      {options.map((opt, i) => {
        const active = opt.id === value;
        return (
          <button
            key={opt.id}
            ref={(el) => {
              buttonsRef.current[i] = el;
            }}
            type="button"
            title={opt.title}
            aria-pressed={active}
            onClick={() => onChange(opt.id)}
            {...(optionDataAttr ? { [`data-${optionDataAttr}-option`]: opt.id } : {})}
            className={`relative z-10 min-h-8 min-w-0 rounded-[calc(var(--radius-chip)-2px)] px-2 py-1.5 text-[12px] font-medium leading-5 transition-colors ${
              active ? "text-ink" : "text-ink-soft hover:text-ink"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
