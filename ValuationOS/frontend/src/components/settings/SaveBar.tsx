import { CardNotice } from "./SettingsCard";

/**
 * 分节保存条：显式保存服务端字段；成功/失败文案显示在对应卡片内。
 * 本地外观偏好不使用该组件（即时预览、无保存按钮）。
 */
export function SaveBar({
  dirty,
  saving,
  onSave,
  saved,
  savedMessage,
  error,
  disabled,
  disabledReason,
  saveLabel = "保存",
  dataSave,
}: {
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  saved?: boolean;
  savedMessage?: string;
  error?: string | null;
  disabled?: boolean;
  disabledReason?: string;
  saveLabel?: string;
  dataSave?: string;
}) {
  const showSaved = !!saved && !!savedMessage && !dirty && !error;
  return (
    <div className="space-y-2">
      {error && <CardNotice tone="error">保存失败：{error}</CardNotice>}
      {showSaved && <CardNotice tone="ok">{savedMessage}</CardNotice>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-[11.5px] leading-5 text-ink-soft">
          {error
            ? "修改未保存，请修正后重试。"
            : dirty
              ? "有未保存更改。"
              : disabled && disabledReason
                ? disabledReason
                : "修改后需显式保存。"}
        </span>
        <button
          type="button"
          onClick={onSave}
          disabled={!dirty || saving || disabled}
          data-save={dataSave}
          className="btn btn-primary"
        >
          {saving ? "保存中…" : saveLabel}
        </button>
      </div>
    </div>
  );
}
