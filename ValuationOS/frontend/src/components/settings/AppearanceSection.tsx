import type { StyleId } from "../../lib/prefs";
import {
  ACCENT_PRESETS,
  DENSITY_OPTIONS,
  MOTION_OPTIONS,
  STYLE_PRESETS,
  THEME_OPTIONS,
  usePreferences,
} from "../../lib/prefs";
import { Icon } from "../ui/Icon";
import { Segmented } from "../ui/Segmented";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { Field, ChoiceButton } from "./Field";

/** 风格缩略预览：纯 CSS/内联色，独立于当前主题，直观看出版式与字体差异。 */
function StylePreview({ style }: { style: StyleId }) {
  if (style === "mica") {
    return (
      <div
        aria-hidden
        className="relative h-[96px] overflow-hidden rounded-[10px] border border-[#e4e6ea] bg-[#eef0f3] p-2.5"
      >
        <span className="pointer-events-none absolute -left-4 -top-8 h-20 w-32 rounded-full bg-[#1f4e79]/15 blur-xl" />
        <div className="relative rounded-[8px] border border-[#e4e6ea] bg-white p-2 shadow-[0_2px_10px_rgba(17,20,25,0.10)]">
          <div className="flex items-center justify-between">
            <span className="text-[9px] font-semibold tracking-wide text-[#17191c]">市场温度</span>
            <span className="num text-[8px] text-[#666b72]">12-10</span>
          </div>
          <div className="mt-1 flex items-end gap-1.5">
            <span className="num text-[16px] font-semibold leading-none tracking-tight text-[#17191c]">
              37.7
            </span>
            <span className="mb-0.5 rounded-full bg-[#1f4e79]/10 px-1.5 py-[1px] text-[7px] text-[#1f4e79]">
              偏低
            </span>
          </div>
          <div className="mt-1.5 h-1 w-full rounded-full bg-[#eef0f3]">
            <span className="block h-1 w-2/5 rounded-full bg-[#2f6b4f]" />
          </div>
        </div>
        <div className="relative mt-2 flex gap-1.5">
          <span className="h-[18px] w-14 rounded-[6px] border border-[#dfe2e6] bg-white/80" />
          <span className="h-[18px] w-10 rounded-[6px] border border-[#dfe2e6] bg-white/80" />
        </div>
      </div>
    );
  }
  return (
    <div
      aria-hidden
      className="relative h-[96px] overflow-hidden rounded-[4px] border border-[#d8d0bd] bg-[#f5f1e6] p-2.5"
    >
      <span
        className="pointer-events-none absolute inset-0 opacity-40"
        style={{
          backgroundImage:
            "radial-gradient(rgba(23,21,15,0.10) 0.5px, transparent 0.5px)",
          backgroundSize: "4px 4px",
        }}
      />
      <div className="relative border border-[#d8d0bd] bg-[#fffdf7] p-2 shadow-[1px_1px_0_rgba(23,21,15,0.08)]">
        <div className="flex items-center justify-between border-b border-[#d8d0bd] pb-1">
          <span
            className="text-[10px] font-semibold tracking-wide text-[#17150f]"
            style={{ fontFamily: '"Noto Serif SC", "Songti SC", SimSun, serif' }}
          >
            市场温度
          </span>
          <span className="border border-[#a04b26]/60 px-1 text-[7px] leading-3 text-[#a04b26]">估</span>
        </div>
        <div className="mt-1 flex items-end gap-1.5">
          <span
            className="num text-[16px] font-bold leading-none text-[#17150f]"
            style={{ fontFamily: '"Noto Serif SC", "Songti SC", SimSun, serif' }}
          >
            37.7
          </span>
          <span className="mb-0.5 h-[6px] w-10 bg-[#ece5d3]" />
        </div>
        <div className="mt-1.5 h-[2px] w-6 bg-[#7a6318]" />
      </div>
    </div>
  );
}

/** 外观偏好：即时预览、无保存按钮；只写 localStorage，不进入服务端保存。 */
export function AppearanceSection() {
  const prefs = usePreferences();

  return (
    <SettingsCard
      id="settings-appearance"
      title="外观"
      desc="即时预览，无保存按钮：这些偏好只保存在本机浏览器（localStorage），不会写入服务端设置。"
      headerRight={
        <button
          type="button"
          onClick={() => prefs.resetPreferences()}
          data-reset-prefs
          className="inline-flex min-h-8 items-center gap-1.5 rounded-[var(--radius-control)] border border-line bg-card px-3 py-1.5 text-[12px] text-ink-soft transition-colors hover:border-ink/30 hover:text-ink"
        >
          <Icon name="refresh" size={14} />
          恢复默认
        </button>
      }
    >
      <Field label="主题">
        <div className="grid gap-2 min-[640px]:grid-cols-3" role="group" aria-label="主题">
          {THEME_OPTIONS.map((opt) => (
            <ChoiceButton
              key={opt.id}
              active={prefs.themeMode === opt.id}
              onClick={() => prefs.setThemeMode(opt.id)}
              className="py-2.5"
            >
              <span className="block font-display text-[13px]">{opt.label}</span>
              <span className="mt-0.5 block text-[11px] leading-4 text-ink-soft">{opt.desc}</span>
            </ChoiceButton>
          ))}
        </div>
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">
          当前实际显示：{prefs.resolvedTheme === "dark" ? "夜账本" : "亮账本"}
          {prefs.themeMode === "system" ? "（跟随系统）" : "（手动）"}；仍有 URL 参数{" "}
          <span className="num">?theme=light|dark</span> 时会被临时强制。
        </p>
      </Field>

      <Field
        label="风格预设"
        hint="风格决定材质、圆角与标题字体；云母白为默认，经典纸感保留原纸纹与宋体标题。"
      >
        <div className="grid gap-2.5 min-[560px]:grid-cols-2" role="group" aria-label="风格预设">
          {STYLE_PRESETS.map((preset) => {
            const on = prefs.style === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                onClick={() => prefs.setStyle(preset.id)}
                aria-pressed={on}
                data-style-option={preset.id}
                className={`rounded-[var(--radius-panel)] border p-2.5 text-left transition-colors ${
                  on
                    ? "border-accent/60 bg-accent/10"
                    : "border-line bg-card/60 hover:border-ink/25"
                }`}
              >
                <StylePreview style={preset.id} />
                <span className="mt-2 flex items-start gap-1.5">
                  <Icon
                    name="check"
                    size={14}
                    className={`mt-0.5 ${on ? "text-accent" : "invisible"}`}
                  />
                  <span className="min-w-0">
                    <span className="block text-[13px] font-medium leading-5">
                      {preset.name}
                      {preset.id === "mica" && (
                        <span className="ml-1.5 text-[11px] font-normal text-ink-soft">默认</span>
                      )}
                    </span>
                    <span className="mt-0.5 block text-[11px] leading-4 text-ink-soft">
                      {preset.tagline}
                    </span>
                    <span className="mt-1 block text-[11px] leading-4 text-ink-soft">
                      {preset.desc}
                    </span>
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </Field>

      <Field
        label="强调色"
        hint="只替换强调色 token；亮/暗两套主题分别配平，不改变涨跌/状态等语义色。"
      >
        <div className="grid grid-cols-2 gap-2 min-[560px]:grid-cols-3" role="group" aria-label="强调色">
          {ACCENT_PRESETS.map((preset) => {
            const on = prefs.accent === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                onClick={() => prefs.setAccent(preset.id)}
                aria-pressed={on}
                data-accent-option={preset.id}
                className={`flex items-center gap-2 rounded-[var(--radius-control)] border px-2.5 py-2 text-left text-[12.5px] transition-colors ${
                  on
                    ? "border-accent/60 bg-accent/10 text-ink"
                    : "border-line bg-card/50 text-ink-soft hover:border-ink/30 hover:text-ink"
                }`}
              >
                <span
                  aria-hidden
                  className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-ink/15"
                  style={{
                    backgroundColor:
                      prefs.resolvedTheme === "dark" ? preset.swatchDark : preset.swatch,
                  }}
                >
                  {on && (
                    <Icon
                      name="check"
                      size={12}
                      strokeWidth={2}
                      className={prefs.resolvedTheme === "dark" ? "text-[#141518]" : "text-white"}
                    />
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block font-medium leading-5">{preset.name}</span>
                  <span className="block text-[11px] leading-4 text-ink-soft">
                    {preset.desc || "预设"}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </Field>

      <Field label="密度" hint="影响面板留白与行高；本轮 tokens 已就绪，A2 起在全局组件应用。">
        <Segmented
          ariaLabel="密度"
          optionDataAttr="density"
          options={DENSITY_OPTIONS.map((o) => ({ id: o.id, label: o.label, title: o.desc }))}
          value={prefs.density}
          onChange={prefs.setDensity}
          className="max-w-[380px]"
        />
      </Field>

      <Field
        label="动效强度"
        hint="系统「减少动效」始终优先：即使选择标准/灵动，操作系统开启减弱动效后页面也会静止。"
      >
        <Segmented
          ariaLabel="动效强度"
          optionDataAttr="motion"
          options={MOTION_OPTIONS.map((o) => ({ id: o.id, label: o.label, title: o.desc }))}
          value={prefs.motion}
          onChange={prefs.setMotion}
          className="max-w-[380px]"
        />
      </Field>

      <CardNotice tone="info">
        「恢复默认」= 云母白 + 跟随系统 + 账本蓝 + 舒适 + 标准动效，并移除 URL 的{" "}
        <span className="num">?theme</span> 强制参数。所有改动即时生效并保存到本机浏览器。
      </CardNotice>
    </SettingsCard>
  );
}
