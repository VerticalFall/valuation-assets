/** 研究默认值与硬限制：与 ResearchNew 界面、后端 research_jobs.py 保持一致。 */
export const RESEARCH_MODES = ["quick", "full"] as const;
export type ResearchMode = (typeof RESEARCH_MODES)[number];

/** 交付物白名单（顺序即展示顺序；与后端 DELIVERABLE_WHITELIST 一致）。 */
export const DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘", "PDF"] as const;
export type Deliverable = (typeof DELIVERABLES)[number];

/** 快速模式默认交付物（与后端 QUICK_DELIVERABLES 一致）。 */
export const QUICK_DELIVERABLES: readonly Deliverable[] = ["文字报告", "Excel 模型", "图表仪表盘"];

/** 快速模式硬限制（后端 research_jobs.py：QUICK_MAX_TURNS / QUICK_TIMEOUT_MIN）。 */
export const QUICK_MAX_TURNS = 45;
export const QUICK_TIMEOUT_MIN = 12;

/** 把服务端的交付物数组收敛到白名单 + 规范顺序；始终保证“文字报告”基线。 */
export function sanitizeDeliverables(input: unknown): Deliverable[] {
  const set = new Set<string>();
  if (Array.isArray(input)) {
    for (const item of input) if (typeof item === "string") set.add(item);
  }
  set.add("文字报告");
  const picked = DELIVERABLES.filter((d) => set.has(d));
  return picked.length > 0 ? [...picked] : [...QUICK_DELIVERABLES];
}

/** 三档交付预设：映射到现有 mode + deliverables 组合（后端接受同样的白名单）。 */
export type DeliveryPresetId = "text" | "core" | "full";
export type DeliveryPreset = {
  id: DeliveryPresetId;
  label: string;
  mode: ResearchMode;
  deliverables: readonly Deliverable[];
  /** 展示用耗时口径；仅文字预设尚无真实样本，必须标注“待实测”。 */
  timeNote: string;
};

export const DELIVERY_PRESETS: readonly DeliveryPreset[] = [
  {
    id: "text",
    label: "仅文字报告",
    mode: "full",
    deliverables: ["文字报告"],
    timeNote: "目标约 10–12 分钟 · 待实测",
  },
  {
    id: "core",
    label: "核心交付",
    mode: "quick",
    deliverables: ["文字报告", "Excel 模型", "图表仪表盘"],
    timeNote: "近期 2 次实测 2.8–4.1 分钟",
  },
  {
    id: "full",
    label: "全套四件套",
    mode: "full",
    deliverables: ["文字报告", "Excel 模型", "图表仪表盘", "PDF"],
    timeNote: "近期 2 次实测 25.2–29.0 分钟",
  },
];

/** 耗时口径说明：只用库内最近实测样本，不虚构更多样本。 */
export const RESEARCH_TIME_NOTE =
  "耗时基于库内最近 2 次 quick / 2 次 full 运行，实际取决于数据源与交付物；仅文字预设尚无真实样本（待实测）。";

/** 当前 mode + 交付物精确命中的预设；手动增删后返回 null（自定义组合）。 */
export function activeDeliveryPreset(
  mode: ResearchMode,
  deliverables: readonly string[],
): DeliveryPreset | null {
  const sameSet = (a: readonly string[], b: readonly string[]) =>
    a.length === b.length && a.every((x) => b.includes(x));
  return (
    DELIVERY_PRESETS.find(
      (p) => p.mode === mode && sameSet(p.deliverables, deliverables),
    ) ?? null
  );
}
