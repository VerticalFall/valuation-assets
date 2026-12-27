import type { ReactNode } from "react";
import { Icon } from "./Icon";

/**
 * 折叠口径块（A2）：token 圆角 + hairline；summary 保持 44px 触控高度，
 * 折叠箭头改用统一 Icon（aria-hidden，旋转过渡跟随 --dur-fast）。
 */
export function DetailsBlock({
  title,
  summary,
  children,
  defaultOpen = false,
  className = "",
}: {
  title: ReactNode;
  summary?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  className?: string;
}) {
  return (
    <details
      open={defaultOpen}
      className={`fold-block group min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft ${className}`}
    >
      <summary className="flex min-h-[44px] cursor-pointer select-none flex-wrap items-center gap-x-2 gap-y-0.5 px-3 py-2 text-[12px] text-ink-soft">
        <span className="font-medium text-ink">{title}</span>
        {summary != null && <span className="min-w-0 flex-1 text-[11.5px]">{summary}</span>}
        {summary == null && <span className="flex-1" />}
        <Icon name="chevron-down" size={14} className="fold-chevron shrink-0 text-ink-soft" />
      </summary>
      <div className="border-t border-panel-line/60 px-3 pb-3 pt-2.5 text-[12px] leading-5 text-ink-soft">
        {children}
      </div>
    </details>
  );
}
