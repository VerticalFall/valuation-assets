import type { ReactNode } from "react";

export type NoticeTone = "ok" | "error" | "info" | "warn";

const NOTICE_CLS: Record<NoticeTone, string> = {
  ok: "border-bear/40 bg-bear/5 text-bear",
  error: "border-bull/40 bg-bull/5 text-bull",
  info: "border-line bg-paper-deep/50 text-ink-soft",
  warn: "border-gold/50 bg-note text-ink-soft",
};

export function CardNotice({
  tone = "info",
  children,
  className,
}: {
  tone?: NoticeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`rounded-[var(--radius-control)] border px-3 py-2 text-[12px] leading-5 ${NOTICE_CLS[tone]} ${className ?? ""}`}
    >
      {children}
    </div>
  );
}

/** 设置页分节卡片：标题 + 一句说明 + 内容 + 可选保存条（hairline + token 圆角/阴影）。 */
export function SettingsCard({
  id,
  title,
  desc,
  children,
  footer,
  headerRight,
}: {
  id?: string;
  title: string;
  desc?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  headerRight?: ReactNode;
}) {
  return (
    <section
      id={id}
      data-settings-card
      className="min-w-0 scroll-mt-28 rounded-[var(--radius-panel)] border border-line bg-card shadow-panel min-[900px]:scroll-mt-8"
    >
      <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line/80 px-4 py-4 min-[600px]:px-5">
        <div className="min-w-0">
          <h2 className="font-display text-[16px] leading-6">{title}</h2>
          {desc && <p className="mt-1 text-[12px] leading-5 text-ink-soft">{desc}</p>}
        </div>
        {headerRight}
      </header>
      <div className="space-y-4 px-4 py-4 min-[600px]:px-5 min-[600px]:py-5">{children}</div>
      {footer && <div className="border-t border-line/80 px-4 py-3 min-[600px]:px-5">{footer}</div>}
    </section>
  );
}
