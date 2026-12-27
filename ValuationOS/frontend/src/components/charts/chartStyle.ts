import type { CSSProperties } from "react";

/**
 * A3：原生 SVG / HTML 图表统一视觉（与 A1 tokens 接线）。
 *
 * - 网格 / tick / 通用线 / 圆点描边：只用 A1 `--chart-*` tokens；
 * - 字号：tick 10.5px、图例/浮层 11px、图表脚注 ≥10.5px；
 * - 主线宽 1.75；圆点直径 7px + 2px 面板色描边；柱形圆角 2–3px；
 * - 语义色（状态色 / 方向色 / 系列色）保持不变，本文件不定义新颜色。
 * - 首绘只做一次 600ms 淡入（`chart-draw`），数据刷新不重播；reduce 时静止。
 */
export const CHART = {
  grid: "var(--chart-grid)",
  tick: "var(--chart-tick)",
  line: "var(--chart-line)",
  dotHalo: "var(--chart-dot)",
  lineWidth: 1.75,
  secondaryLineWidth: 1.25,
  gridWidth: 1,
  dotPx: 7,
  dotRingPx: 2,
  tickFontPx: 10.5,
  legendFontPx: 11,
} as const;

/** tick 文本：10.5px + --chart-tick + tabular-nums（在 index.css 定义）。 */
export const CHART_TICK_CLASS = "chart-tick-label";
/** 图例文本：11px + --chart-tick。 */
export const CHART_LEGEND_CLASS = "chart-legend-label";
/** 图表脚注/说明：10.5px + --chart-tick（不用更小的 8.5/9px）。 */
export const CHART_NOTE_CLASS = "chart-note-label";
/** 图表主体首绘淡入 600ms（仅挂载一次；reduce 静止）。 */
export const CHART_DRAW_CLASS = "chart-draw";

/** 图表内圆点的公共定位类（直径/描边由 chartDotStyle 统一给出）。 */
export const CHART_DOT_CLASS = "absolute -translate-x-1/2 -translate-y-1/2 rounded-full";

/**
 * 实心圆点：7px 直径，2px 面板描边（--chart-dot）。
 * 颜色由调用方传入语义色/系列色，不在此处改变含义。
 */
export function chartDotStyle(color: string, extra?: CSSProperties): CSSProperties {
  return {
    width: CHART.dotPx,
    height: CHART.dotPx,
    backgroundColor: color,
    boxShadow: `0 0 0 ${CHART.dotRingPx}px ${CHART.dotHalo}`,
    ...extra,
  };
}

/** 空心圆点（降级/回补）：面板色填充 + series 色描边 + 2px 面板外描边。 */
export function chartHollowDotStyle(color: string, extra?: CSSProperties): CSSProperties {
  return chartDotStyle(CHART.dotHalo, {
    border: `1.5px solid ${color}`,
    ...extra,
  });
}
