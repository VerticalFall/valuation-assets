import type { ReactNode } from "react";

/**
 * 报表白卡（A2）：token 圆角 + hairline + --shadow-panel；内容卡保持不透明。
 * interactive=true 仅用于“整卡可点击”的场景：hover 抬升 1px + shadow-raised（reduce 静止）。
 */
export function Panel({
  title,
  sub,
  action,
  children,
  className = "",
  id,
  ariaLabel,
  interactive = false,
}: {
  title?: ReactNode;
  sub?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
  ariaLabel?: string;
  interactive?: boolean;
}) {
  return (
    <section
      id={id}
      aria-label={ariaLabel}
      data-panel
      className={`min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-[var(--space-panel)] shadow-panel max-[700px]:p-4 ${
        interactive ? "lift" : ""
      } ${className}`}
    >
      {(title || action) && (
        <header className="mb-3 flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <div className="min-w-0">
            {title && <h2 className="font-display text-[15.5px] font-semibold leading-6">{title}</h2>}
            {sub && <p className="mt-0.5 text-[12px] leading-5 text-ink-soft">{sub}</p>}
          </div>
          {action && <div className="min-w-0 max-w-full">{action}</div>}
        </header>
      )}
      {children}
    </section>
  );
}
