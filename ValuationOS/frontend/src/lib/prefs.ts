/**
 * 本地界面偏好（仅 localStorage，不写入服务端设置）：
 * - 主题三态 vos-theme-mode: system | light | dark（迁移旧 vos-theme）
 * - 强调色 vos-accent: ledger | pine | cinnabar | graphite | deepsea | indigo
 * - 风格预设 vos-style: mica（默认）| paper
 * - 密度 vos-density: comfortable（默认）| standard | compact
 * - 动效 vos-motion: standard（默认）| lively | reduce
 *   旧值迁移：system → standard、reduce → reduce。
 * `?theme=light|dark` 仍可强制单次主题（不写入偏好；用户主动切换后移除该参数）。
 */
import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";
export type AccentId = "ledger" | "pine" | "cinnabar" | "graphite" | "deepsea" | "indigo";
export type StyleId = "mica" | "paper";
export type DensityId = "comfortable" | "standard" | "compact";
export type MotionMode = "standard" | "lively" | "reduce";

export const THEME_KEY = "vos-theme-mode";
export const LEGACY_THEME_KEY = "vos-theme";
export const ACCENT_KEY = "vos-accent";
export const STYLE_KEY = "vos-style";
export const DENSITY_KEY = "vos-density";
export const MOTION_KEY = "vos-motion";
const PREFS_EVENT = "vos:prefs";

export const DEFAULTS = {
  themeMode: "system" as ThemeMode,
  accent: "ledger" as AccentId,
  style: "mica" as StyleId,
  density: "comfortable" as DensityId,
  motion: "standard" as MotionMode,
};

export const THEME_OPTIONS: Array<{ id: ThemeMode; label: string; desc: string }> = [
  { id: "system", label: "跟随系统", desc: "随操作系统亮/暗自动切换" },
  { id: "light", label: "亮账本", desc: "明亮白昼" },
  { id: "dark", label: "夜账本", desc: "深色夜间" },
];

export const ACCENT_PRESETS: Array<{
  id: AccentId;
  name: string;
  desc: string;
  swatch: string;
  swatchDark: string;
}> = [
  { id: "ledger", name: "账本蓝", desc: "默认", swatch: "#1f4e79", swatchDark: "#7fb3d8" },
  { id: "pine", name: "松绿", desc: "", swatch: "#2f6b4f", swatchDark: "#6fbf98" },
  { id: "cinnabar", name: "朱砂", desc: "", swatch: "#a04b26", swatchDark: "#e08a5f" },
  { id: "graphite", name: "石墨", desc: "", swatch: "#44576b", swatchDark: "#9fb4c8" },
  { id: "deepsea", name: "深海青", desc: "", swatch: "#0e6a73", swatchDark: "#5fc5cc" },
  { id: "indigo", name: "靛紫", desc: "", swatch: "#5a5fa8", swatchDark: "#b2b6f0" },
];

export const STYLE_PRESETS: Array<{
  id: StyleId;
  name: string;
  tagline: string;
  desc: string;
}> = [
  {
    id: "mica",
    name: "云母白",
    tagline: "轻透中性 · 系统无衬线",
    desc: "微光背景、半透 chrome、hairline 与连续圆角；内容卡保持不透明。",
  },
  {
    id: "paper",
    name: "经典纸感",
    tagline: "原纸纹 · 衬线标题",
    desc: "保留噪声纸面与深色账脊，标题使用宋体系，沿用经典账本气质。",
  },
];

export const DENSITY_OPTIONS: Array<{ id: DensityId; label: string; desc: string }> = [
  { id: "comfortable", label: "舒适", desc: "默认，留白优先" },
  { id: "standard", label: "标准", desc: "均衡" },
  { id: "compact", label: "紧凑", desc: "同屏更多行" },
];

export const MOTION_OPTIONS: Array<{ id: MotionMode; label: string; desc: string }> = [
  { id: "standard", label: "标准", desc: "克制的 120/220/320ms" },
  { id: "lively", label: "灵动", desc: "更长的缓动与弹簧感" },
  { id: "reduce", label: "减少", desc: "等同系统减弱动效" },
];

const ACCENT_IDS: AccentId[] = ["ledger", "pine", "cinnabar", "graphite", "deepsea", "indigo"];

function safeGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* localStorage 不可用时仅影响持久化，不阻塞交互 */
  }
}

function safeRemove(key: string): void {
  try {
    window.localStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}

export function getStoredThemeMode(): ThemeMode {
  const stored = safeGet(THEME_KEY);
  if (stored === "system" || stored === "light" || stored === "dark") return stored;
  const legacy = safeGet(LEGACY_THEME_KEY);
  if (legacy === "light" || legacy === "dark") {
    safeSet(THEME_KEY, legacy);
    safeRemove(LEGACY_THEME_KEY);
    return legacy;
  }
  return DEFAULTS.themeMode;
}

export function getStoredAccent(): AccentId {
  const stored = safeGet(ACCENT_KEY) as AccentId | null;
  return stored && ACCENT_IDS.includes(stored) ? stored : DEFAULTS.accent;
}

export function getStoredStyle(): StyleId {
  return safeGet(STYLE_KEY) === "paper" ? "paper" : "mica";
}

export function getStoredDensity(): DensityId {
  const stored = safeGet(DENSITY_KEY);
  return stored === "standard" || stored === "compact" ? stored : DEFAULTS.density;
}

export function getStoredMotion(): MotionMode {
  const stored = safeGet(MOTION_KEY);
  if (stored === "system") {
    // 旧两态的 system = 新标准
    safeSet(MOTION_KEY, "standard");
    return "standard";
  }
  return stored === "lively" || stored === "reduce" ? stored : DEFAULTS.motion;
}

export function getThemeOverride(): ResolvedTheme | null {
  try {
    const p = new URLSearchParams(window.location.search).get("theme");
    return p === "light" || p === "dark" ? p : null;
  } catch {
    return null;
  }
}

function systemPrefersDark(): boolean {
  try {
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  } catch {
    return false;
  }
}

export function resolveTheme(mode: ThemeMode, override: ResolvedTheme | null): ResolvedTheme {
  if (override) return override;
  if (mode === "system") return systemPrefersDark() ? "dark" : "light";
  return mode;
}

/** 系统或应用偏好是否要求减少动效（用于滚动等 JS 动画）。 */
export function prefersReducedMotion(): boolean {
  if (getStoredMotion() === "reduce") return true;
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/** 把偏好同步到 <html> 的 data 属性；幂等，可反复调用。 */
export function applyDocumentPreferences(): void {
  const root = document.documentElement;
  const mode = getStoredThemeMode();
  root.dataset.theme = resolveTheme(mode, getThemeOverride());
  root.dataset.themeMode = mode;
  root.dataset.accent = getStoredAccent();
  root.dataset.style = getStoredStyle();
  root.dataset.density = getStoredDensity();
  root.dataset.motion = getStoredMotion();
}

function emitPrefsChange(): void {
  try {
    window.dispatchEvent(new Event(PREFS_EVENT));
  } catch {
    /* ignore */
  }
}

function removeThemeOverrideFromUrl(): void {
  try {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("theme")) return;
    url.searchParams.delete("theme");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  } catch {
    /* ignore */
  }
}

export function setThemeMode(mode: ThemeMode): void {
  safeSet(THEME_KEY, mode);
  removeThemeOverrideFromUrl();
  applyDocumentPreferences();
  emitPrefsChange();
}

export function setAccent(accent: AccentId): void {
  safeSet(ACCENT_KEY, accent);
  applyDocumentPreferences();
  emitPrefsChange();
}

export function setStyle(style: StyleId): void {
  safeSet(STYLE_KEY, style);
  applyDocumentPreferences();
  emitPrefsChange();
}

export function setDensity(density: DensityId): void {
  safeSet(DENSITY_KEY, density);
  applyDocumentPreferences();
  emitPrefsChange();
}

export function setMotion(motion: MotionMode): void {
  safeSet(MOTION_KEY, motion);
  applyDocumentPreferences();
  emitPrefsChange();
}

/** 恢复默认 = 云母白 + 跟随系统 + 账本蓝 + 舒适 + 标准，并移除 ?theme 强制参数。 */
export function resetPreferences(): void {
  safeRemove(THEME_KEY);
  safeRemove(LEGACY_THEME_KEY);
  safeRemove(ACCENT_KEY);
  safeRemove(STYLE_KEY);
  safeRemove(DENSITY_KEY);
  safeRemove(MOTION_KEY);
  removeThemeOverrideFromUrl();
  applyDocumentPreferences();
  emitPrefsChange();
}

export type PreferencesSnapshot = {
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  accent: AccentId;
  style: StyleId;
  density: DensityId;
  motion: MotionMode;
};

function readSnapshot(): PreferencesSnapshot {
  const themeMode = getStoredThemeMode();
  return {
    themeMode,
    resolvedTheme: resolveTheme(themeMode, getThemeOverride()),
    accent: getStoredAccent(),
    style: getStoredStyle(),
    density: getStoredDensity(),
    motion: getStoredMotion(),
  };
}

const PREF_STORAGE_KEYS = new Set([
  THEME_KEY,
  LEGACY_THEME_KEY,
  ACCENT_KEY,
  STYLE_KEY,
  DENSITY_KEY,
  MOTION_KEY,
]);

/**
 * 读取并订阅本地偏好：同标签通过自定义事件同步，跨标签通过 storage 事件同步，
 * 系统亮暗变化通过 matchMedia 监听（system 模式或主题预览需要）。
 */
export function usePreferences() {
  const [snapshot, setSnapshot] = useState<PreferencesSnapshot>(readSnapshot);

  useEffect(() => {
    const sync = () => {
      applyDocumentPreferences();
      setSnapshot(readSnapshot());
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || PREF_STORAGE_KEYS.has(event.key)) sync();
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener(PREFS_EVENT, sync);

    let mq: MediaQueryList | null = null;
    const onMediaChange = () => {
      if (getThemeOverride() || getStoredThemeMode() === "system") sync();
    };
    try {
      mq = window.matchMedia("(prefers-color-scheme: dark)");
      mq.addEventListener("change", onMediaChange);
    } catch {
      mq = null;
    }

    // 首帧后确保 data 属性与 localStorage 一致（预绘制脚本已做一次）
    applyDocumentPreferences();

    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener(PREFS_EVENT, sync);
      if (mq) mq.removeEventListener("change", onMediaChange);
    };
  }, []);

  const updateThemeMode = useCallback((mode: ThemeMode) => setThemeMode(mode), []);
  const updateAccent = useCallback((accent: AccentId) => setAccent(accent), []);
  const updateStyle = useCallback((style: StyleId) => setStyle(style), []);
  const updateDensity = useCallback((density: DensityId) => setDensity(density), []);
  const updateMotion = useCallback((motion: MotionMode) => setMotion(motion), []);
  const reset = useCallback(() => resetPreferences(), []);

  return {
    ...snapshot,
    setThemeMode: updateThemeMode,
    setAccent: updateAccent,
    setStyle: updateStyle,
    setDensity: updateDensity,
    setMotion: updateMotion,
    resetPreferences: reset,
  };
}
