// F2 颜色语义：
// 状态色（cold/cool/mid/warm/hot）只用于温度、分位、区间；
// 方向色 up/down 只用于带 +/- 或箭头的涨跌、净申购；
// 功能色 danger/success/warning/muted 用于错误/成功/警告/未验证。

export type Tone = "cold" | "cool" | "mid" | "warm" | "hot";

const TONES: Tone[] = ["cold", "cool", "mid", "warm", "hot"];

export function isTone(v: unknown): v is Tone {
  return typeof v === "string" && (TONES as string[]).includes(v);
}

/** 市场温度/估值区间：0-25 冷 / 25-45 偏冷 / 45-65 中性 / 65-85 偏热 / 85-100 热 */
export function toneFromScore(
  score: number | null | undefined,
  thresholds: [number, number, number, number] = [25, 45, 65, 85],
): Tone {
  if (score == null || !Number.isFinite(score)) return "mid";
  const [a, b, c, d] = thresholds;
  if (score < a) return "cold";
  if (score < b) return "cool";
  if (score < c) return "mid";
  if (score < d) return "warm";
  return "hot";
}

/** 韭菜五温度计分档：<30 冷 / 30-45 偏冷 / 45-70 中性 / 70-85 温暖 / 85+ 过热 */
export function toneFromLeekScore(score: number | null | undefined): Tone {
  return toneFromScore(score, [30, 45, 70, 85]);
}

/** PE 分位：>80 热（贵）/ <20 冷（便宜）/ 中间按 40/60 过渡 */
export function toneFromPercentile(pct: number | null | undefined): Tone {
  if (pct == null || !Number.isFinite(pct)) return "mid";
  if (pct >= 80) return "hot";
  if (pct >= 60) return "warm";
  if (pct >= 40) return "mid";
  if (pct >= 20) return "cool";
  return "cold";
}

/** 后端 zone.state ∈ cold|cool|mid|warm|hot；未知时按温度值兜底。 */
export function toneFromZone(
  state: string | null | undefined,
  fallbackScore?: number | null,
): Tone {
  if (isTone(state)) return state;
  return toneFromScore(fallbackScore);
}

export function toneColor(tone: Tone): string {
  return `var(--color-state-${tone})`;
}

export const TONE_TEXT: Record<Tone, string> = {
  cold: "低/冷/便宜",
  cool: "偏冷/偏低",
  mid: "中性",
  warm: "偏热/偏贵",
  hot: "高/热/贵",
};

/** 方向：A 股习惯红涨绿跌；必须配合 +/- 或箭头显示。 */
export function flowTone(v: number | null | undefined): "up" | "down" | "flat" {
  if (v == null || !Number.isFinite(v) || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}

export function flowColor(v: number | null | undefined): string {
  const t = flowTone(v);
  return t === "up" ? "var(--color-up)" : t === "down" ? "var(--color-down)" : "var(--color-ink-soft)";
}

export const fmtNum = (
  v: number | null | undefined,
  digits = 1,
  fallback = "—",
): string => {
  if (v == null || !Number.isFinite(Number(v))) return fallback;
  return Number(v).toLocaleString("zh-CN", {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  });
};

/** 带符号数字（方向色配套）：正数补 +，负数保留 -。 */
export const fmtSigned = (
  v: number | null | undefined,
  digits = 1,
  fallback = "—",
): string => {
  if (v == null || !Number.isFinite(Number(v))) return fallback;
  const n = Number(v);
  return `${n > 0 ? "+" : ""}${fmtNum(n, digits)}`;
};
