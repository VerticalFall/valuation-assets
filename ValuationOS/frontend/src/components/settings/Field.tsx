import type { ReactNode } from "react";
import { Icon } from "../ui/Icon";

/** 设置页统一输入样式：hairline 边线 + token 圆角；移动端 16px 防 iOS 聚焦缩放。 */
export const INPUT_CLS =
  "block w-full min-w-0 rounded-[var(--radius-control)] border border-line bg-card px-3 py-2 text-[16px] leading-6 outline-none transition-colors focus:border-accent disabled:opacity-60 min-[900px]:text-[13.5px]";

export const SELECT_CLS = INPUT_CLS;

export const TEXTAREA_CLS = `${INPUT_CLS} resize-y`;

export function Field({
  id,
  label,
  hint,
  error,
  children,
  className,
  trailing,
}: {
  id?: string;
  label: string;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
  className?: string;
  trailing?: ReactNode;
}) {
  return (
    <div className={className ?? "min-w-0"}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        {id ? (
          <label htmlFor={id} className="block text-[13px] font-medium">
            {label}
          </label>
        ) : (
          <span className="block text-[13px] font-medium">{label}</span>
        )}
        {trailing}
      </div>
      <div className="mt-1.5">{children}</div>
      {error ? (
        <p className="mt-1 text-[11.5px] leading-5 text-bull" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">{hint}</p>
      ) : null}
    </div>
  );
}

/** 复选/单选式标签按钮（交付物、模式、外观预设）：hairline + token 圆角，选中用 accent 而非粗黑边。 */
export function ChoiceButton({
  active,
  onClick,
  children,
  className,
  disabled,
  title,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
  className?: string;
  disabled?: boolean;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      disabled={disabled}
      title={title}
      className={`rounded-[var(--radius-control)] border px-3 py-1.5 text-left text-[12.5px] leading-5 transition-colors ${
        active
          ? "border-accent/60 bg-accent/10 text-ink"
          : "border-line bg-card/50 text-ink-soft hover:border-ink/30 hover:text-ink"
      } disabled:cursor-not-allowed disabled:opacity-50 ${className ?? ""}`}
    >
      <span className="flex items-start gap-1.5">
        {active && <Icon name="check" size={14} className="mt-0.5 text-accent" />}
        <span className="min-w-0">{children}</span>
      </span>
    </button>
  );
}

export function CheckboxRow({
  checked,
  onChange,
  label,
  hint,
  id,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: ReactNode;
  hint?: ReactNode;
  id?: string;
}) {
  return (
    <div className="flex items-start gap-2.5">
      <input
        id={id}
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--color-accent)]"
      />
      <div className="min-w-0">
        <label htmlFor={id} className="block text-[13px] leading-5">
          {label}
        </label>
        {hint && <p className="mt-0.5 text-[11.5px] leading-5 text-ink-soft">{hint}</p>}
      </div>
    </div>
  );
}
