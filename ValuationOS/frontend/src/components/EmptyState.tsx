import type { ReactNode } from "react";
import { Icon, type IconName } from "./ui/Icon";

/**
 * 空态（A2）：去掉虚线线框稿感，改为柔和软底 + 图标 + 一句可执行提示。
 * 不展示任何假数据。
 */
export function EmptyState({
  title,
  hint,
  action,
  icon = "folder",
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
  icon?: IconName;
}) {
  return (
    <div className="rounded-[var(--radius-panel)] border border-line/60 bg-panel-soft/55 px-6 py-10 text-center">
      <div className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-full bg-paper-deep/80 text-ink-soft">
        <Icon name={icon} size={18} />
      </div>
      <div className="font-display text-[16px] leading-6">{title}</div>
      {hint && <p className="mx-auto mt-1.5 max-w-md text-[12.5px] leading-6 text-ink-soft">{hint}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
