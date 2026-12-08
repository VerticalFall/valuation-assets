import type { ReactNode } from "react";

export function EmptyState({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}) {
  return (
    <div className="border border-dashed border-line px-8 py-12 text-center">
      <div className="font-display text-lg">{title}</div>
      {hint && <p className="mx-auto mt-2 max-w-md text-[13px] leading-6 text-ink-soft">{hint}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
