/**
 * 侧栏 IA 分组模型（2026-12-23 PM 评审 · 一期）：四块只做视觉分组，所有页面仍一键直达。
 *
 * 数据来源优先级：
 * 1. 后端 /api/modules 的 group/order（唯一来源见 backend/app/services/system_map.py 的 MODULE_META）；
 * 2. 旧 API / 缺字段时用本地兜底清单（12 项，含银行估值）按 id/path 补齐分组与排序，生成同一结构；
 * 3. 新增模块未声明分组（或声明了未知分组）→ “投研 → 其他”，绝不丢模块。
 *
 * 四个大块：门户（单入口）/ 投研（研究 + 市场 + 其他）/ 知识库（情报台）/ 设置（底部固定）。
 */
import type { ModuleItem } from "./api";

export type NavGroup =
  | "portal"
  | "invest-research"
  | "invest-market"
  | "knowledge"
  | "settings"
  | "other";

export type NavModule = ModuleItem & { group: NavGroup; order: number };

export const NAV_GROUPS: readonly NavGroup[] = [
  "portal",
  "invest-research",
  "invest-market",
  "knowledge",
  "settings",
  "other",
];

const DECLARABLE_GROUPS: readonly string[] = [
  "portal",
  "invest-research",
  "invest-market",
  "knowledge",
  "settings",
  "other",
];

export const OTHER_GROUP: NavGroup = "other";
export const DEFAULT_ORDER = 9999;

export const VOLUME_MODULE: NavModule = {
  id: "volume",
  name: "两市量能",
  seal: "量",
  path: "/volume",
  desc: "两市成交额与融资余额",
  group: "invest-market",
  order: 60,
};

export const MACRO_MODULE: NavModule = {
  id: "macro",
  name: "海外与商品",
  seal: "海",
  path: "/macro",
  desc: "美债·美股·商品·黄金原油",
  group: "invest-market",
  order: 70,
};

export const BANKS_MODULE: NavModule = {
  id: "banks",
  name: "银行估值",
  seal: "银",
  path: "/banks",
  desc: "A股/港股银行估值监测与测算",
  group: "invest-market",
  order: 95,
};

/** 本地兜底清单（12 项，与后端 MODULES/MODULE_META 同结构：id/name/seal/path/desc + group/order）。 */
export const FALLBACK_MODULES: NavModule[] = [
  { id: "home", name: "门户", seal: "堂", path: "/", desc: "研究工作台总览", group: "portal", order: 10 },
  { id: "research", name: "个股估值", seal: "研", path: "/research", desc: "巴菲特框架公司研究", group: "invest-research", order: 20 },
  { id: "reports", name: "研报库", seal: "档", path: "/reports", desc: "历史研究与交付物", group: "invest-research", order: 30 },
  { id: "tracking", name: "跟踪复盘", seal: "跟", path: "/tracking", desc: "自选公司、投资假设与预测偏差", group: "invest-research", order: 40 },
  { id: "intel", name: "情报台", seal: "讯", path: "/intel", desc: "AI 热点 × 世界新闻 · 本地存储", group: "knowledge", order: 100 },
  { id: "leek", name: "韭菜指数", seal: "韭", path: "/leek", desc: "每日市场情绪温度计", group: "invest-market", order: 50 },
  VOLUME_MODULE,
  MACRO_MODULE,
  { id: "national_team", name: "国家队持仓", seal: "队", path: "/national-team", desc: "ETF 份额与净申购追踪", group: "invest-market", order: 80 },
  { id: "dividend", name: "红利专区", seal: "息", path: "/dividend", desc: "红利评分与中证红利", group: "invest-market", order: 90 },
  BANKS_MODULE,
  { id: "settings", name: "设置", seal: "设", path: "/settings", desc: "路径、模型与调度", group: "settings", order: 110 },
];

const FALLBACK_BY_ID = new Map(FALLBACK_MODULES.map((m) => [m.id, m]));
const FALLBACK_BY_PATH = new Map(FALLBACK_MODULES.map((m) => [m.path, m]));

/**
 * 静态合并：后端 /api/modules 缺 volume / macro / banks 时补入口（韭菜指数之后、国家队之前；银行在红利之后），
 * 并按 id/path 去重，保证顺序 leek → volume → macro → national → dividend → banks，无死链。
 */
function mergeModules(items: ModuleItem[]): ModuleItem[] {
  const seen = new Set<string>();
  const out: ModuleItem[] = [];
  for (const item of items) {
    const key = item.path || item.id;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  const insertAfter = (mod: ModuleItem, after: (m: ModuleItem) => boolean) => {
    if (out.some((m) => m.path === mod.path || m.id === mod.id)) return;
    const idx = out.findIndex(after);
    if (idx >= 0) out.splice(idx + 1, 0, mod);
    else {
      const leekIdx = out.findIndex((m) => m.path === "/leek");
      out.splice(leekIdx >= 0 ? leekIdx + 1 : out.length, 0, mod);
    }
  };
  insertAfter(VOLUME_MODULE, (m) => m.path === "/leek" || m.id === "leek");
  insertAfter(MACRO_MODULE, (m) => m.path === "/volume" || m.id === "volume");
  insertAfter(BANKS_MODULE, (m) => m.path === "/dividend" || m.id === "dividend");
  return out;
}

/** 归一化单个模块：优先后端 group/order；缺失时按 id/path 查本地兜底；仍无分组 → other。 */
function resolveNavModule(item: ModuleItem): NavModule {
  const fallback = FALLBACK_BY_ID.get(item.id) ?? FALLBACK_BY_PATH.get(item.path);
  const declared = typeof item.group === "string" ? item.group : "";
  const group: NavGroup = DECLARABLE_GROUPS.includes(declared)
    ? (declared as NavGroup)
    : fallback?.group ?? OTHER_GROUP;
  const order =
    typeof item.order === "number" && Number.isFinite(item.order)
      ? item.order
      : fallback?.order ?? DEFAULT_ORDER;
  return { ...item, group, order };
}

export type NavModel = {
  portal: NavModule[];
  research: NavModule[];
  market: NavModule[];
  other: NavModule[];
  knowledge: NavModule[];
  settings: NavModule[];
  flat: NavModule[];
};

/** 由 /api/modules（或兜底清单）生成侧栏四块模型；每项只出现一次。 */
export function buildNavModel(items?: ModuleItem[] | null): NavModel {
  const base: ModuleItem[] = items && items.length ? mergeModules(items) : FALLBACK_MODULES;
  const resolved = base.map((item, index) => ({ item: resolveNavModule(item), index }));
  const pick = (...groups: NavGroup[]): NavModule[] =>
    resolved
      .filter(({ item }) => groups.includes(item.group))
      .sort((a, b) => a.item.order - b.item.order || a.index - b.index)
      .map(({ item }) => item);
  const model: NavModel = {
    portal: pick("portal"),
    research: pick("invest-research"),
    market: pick("invest-market"),
    other: pick("other"),
    knowledge: pick("knowledge"),
    settings: pick("settings"),
    flat: [],
  };
  model.flat = [
    ...model.portal,
    ...model.research,
    ...model.market,
    ...model.other,
    ...model.knowledge,
    ...model.settings,
  ];
  return model;
}

/** 详情页 → 侧栏父项归属（其余嵌套路径由模块 path 前缀匹配，如 /reports/:id、/leek/:day）。 */
const DETAIL_PARENT_RULES: Array<{ base: string; parent: string }> = [
  { base: "/jobs", parent: "/research" },
];

/** 当前路径对应的侧栏模块 path；无归属返回 null。 */
export function resolveActiveModulePath(pathname: string, modulePaths: string[]): string | null {
  let best: string | null = null;
  for (const path of modulePaths) {
    if (path === "/") {
      if (pathname === "/") return "/";
      continue;
    }
    if (pathname === path || pathname.startsWith(`${path}/`)) {
      if (!best || path.length > best.length) best = path;
    }
  }
  if (best) return best;
  for (const rule of DETAIL_PARENT_RULES) {
    if ((pathname === rule.base || pathname.startsWith(`${rule.base}/`)) && modulePaths.includes(rule.parent)) {
      return rule.parent;
    }
  }
  return null;
}

// ---- 投研分组折叠记忆（localStorage；默认展开） ----
export const NAV_COLLAPSED_KEY = "vos-nav-collapsed";
export const COLLAPSIBLE_GROUPS = ["invest"] as const;
export type CollapsibleGroup = (typeof COLLAPSIBLE_GROUPS)[number];

function isCollapsibleGroup(value: unknown): value is CollapsibleGroup {
  return typeof value === "string" && (COLLAPSIBLE_GROUPS as readonly string[]).includes(value);
}

export function getCollapsedGroups(): CollapsibleGroup[] {
  try {
    const raw = window.localStorage.getItem(NAV_COLLAPSED_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return COLLAPSIBLE_GROUPS.filter((g) => parsed.includes(g));
  } catch {
    return [];
  }
}

export function setCollapsedGroups(groups: Iterable<CollapsibleGroup>): void {
  try {
    const wanted = new Set<string>(groups);
    const list = COLLAPSIBLE_GROUPS.filter((g) => wanted.has(g));
    window.localStorage.setItem(NAV_COLLAPSED_KEY, JSON.stringify(list));
  } catch {
    /* localStorage 不可用时仅影响记忆，不阻塞交互 */
  }
}

/** 模块所属的可折叠分组：研究 / 市场 / 其他都归“投研”。 */
export function collapsibleGroupOf(module: Pick<NavModule, "group">): CollapsibleGroup | null {
  return module.group === "invest-research" || module.group === "invest-market" || module.group === "other"
    ? "invest"
    : null;
}
