import type { ReactNode } from "react";

export function PageHeader({
  seal,
  title,
  sub,
  right,
}: {
  seal: string;
  title: string;
  sub?: string;
  right?: ReactNode;
}) {
  return (
    <header className="mb-8 border-b-2 border-ink pb-5">
      <div className="flex items-end justify-between gap-6">
        <div className="flex items-center gap-4">
          <span className="grid h-12 w-12 shrink-0 place-items-center border-2 border-ink font-display text-xl">
            {seal}
          </span>
          <div>
            <h1 className="font-display text-[28px] leading-tight tracking-wide">{title}</h1>
            {sub && <p className="mt-1 text-[13px] text-ink-soft">{sub}</p>}
          </div>
        </div>
        {right}
      </div>
    </header>
  );
}
