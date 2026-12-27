import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useLocation } from "react-router-dom";
import { api, type HealthInfo, type ModuleItem } from "../lib/api";
import { usePreferences, type ThemeMode } from "../lib/prefs";
import {
  buildNavModel,
  collapsibleGroupOf,
  getCollapsedGroups,
  resolveActiveModulePath,
  setCollapsedGroups,
  type CollapsibleGroup,
  type NavModule,
} from "../lib/nav";
import { Icon, type IconName } from "./ui/Icon";

const NAV_ICON: Record<string, IconName> = {
  home: "home",
  research: "book",
  reports: "archive",
  tracking: "check",
  intel: "news",
  leek: "activity",
  volume: "bar-chart",
  macro: "globe",
  national_team: "landmark",
  dividend: "percent",
  banks: "bank",
  settings: "settings",
};

function useModules() {
  return useQuery({
    queryKey: ["modules"],
    queryFn: () => api<{ items: ModuleItem[] }>("/modules"),
    staleTime: Infinity,
    retry: 0,
  });
}

function isPathActive(path: string, pathname: string): boolean {
  if (path === "/") return pathname === "/";
  return pathname === path || pathname.startsWith(`${path}/`);
}

/** 后端模块可能只给 path（无 id 映射）：按路径推断图标。 */
function pathToId(path: string): string {
  const map: Record<string, string> = {
    "/": "home",
    "/research": "research",
    "/reports": "reports",
    "/tracking": "tracking",
    "/intel": "intel",
    "/leek": "leek",
    "/volume": "volume",
    "/macro": "macro",
    "/national-team": "national_team",
    "/dividend": "dividend",
    "/banks": "banks",
    "/settings": "settings",
  };
  return map[path] ?? "";
}

type NavVariant = "desktop" | "drawer";

function navItemClass(isActive: boolean, isMica: boolean, variant: NavVariant): string {
  return `side-nav-item group relative z-10 flex w-full items-center gap-3 rounded-[var(--radius-control)] px-3 text-[13.5px] transition-colors ${
    variant === "drawer" ? "min-h-[44px] py-2.5" : "py-1"
  } ${
    isActive
      ? isMica
        ? "text-ink"
        : "text-ink-fixed"
      : isMica
        ? "text-ink-soft hover:bg-ink/[0.04] hover:text-ink"
        : "text-cream/75 hover:bg-white/5 hover:text-cream"
  }`;
}

function NavItemBody({
  module,
  active,
  isMica,
  showBar,
}: {
  module: NavModule;
  active: boolean;
  isMica: boolean;
  showBar: boolean;
}) {
  const iconName = NAV_ICON[module.id] ?? NAV_ICON[pathToId(module.path)] ?? "info";
  return (
    <>
      {active && showBar && (
        <span
          aria-hidden
          data-nav-active-bar
          className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full bg-gold"
        />
      )}
      {isMica ? (
        <span
          aria-hidden
          className={`grid h-7 w-7 shrink-0 place-items-center rounded-[8px] transition-colors ${
            active ? "bg-accent/10 text-accent" : "text-ink-soft"
          }`}
        >
          <Icon name={iconName} size={18} />
        </span>
      ) : (
        <span
          aria-hidden
          className={`grid h-7 w-7 shrink-0 place-items-center border font-display text-[12px] ${
            active ? "border-ink-fixed/30 text-ink-fixed" : "border-white/20 text-cream/70"
          }`}
        >
          {module.seal}
        </span>
      )}
      <span className="flex min-w-0 flex-col">
        <span className="leading-5">{module.name}</span>
        <span
          className={`truncate text-[11px] leading-4 ${
            active ? "text-ink-soft" : isMica ? "text-ink-soft/85" : "text-cream/50"
          }`}
        >
          {module.desc}
        </span>
      </span>
    </>
  );
}

/**
 * 侧栏导航项：普通路由用 NavLink（aria-current 自动生效）；
 * 详情页父级归属（如 /jobs/:id → 个股估值）NavLink 自身不会命中，
 * 改用 Link + aria-current="page"，同样一键直达父模块并保持高亮。
 */
function SideNavItem({
  module,
  isMica,
  activeOverride,
  variant,
  registerRef,
  onNavigate,
  ownBar = false,
}: {
  module: NavModule;
  isMica: boolean;
  activeOverride: boolean;
  variant: NavVariant;
  registerRef?: (el: HTMLAnchorElement | null) => void;
  onNavigate?: () => void;
  ownBar?: boolean;
}) {
  const showBar = ownBar || variant === "drawer";
  if (activeOverride) {
    return (
      <Link
        to={module.path}
        ref={registerRef}
        aria-current="page"
        data-nav-active="true"
        className={navItemClass(true, isMica, variant)}
        onClick={onNavigate}
      >
        <NavItemBody module={module} active isMica={isMica} showBar={showBar} />
      </Link>
    );
  }
  return (
    <NavLink
      to={module.path}
      end={module.path === "/"}
      ref={registerRef}
      className={({ isActive }) => navItemClass(isActive, isMica, variant)}
      onClick={onNavigate}
    >
      {({ isActive }) => <NavItemBody module={module} active={isActive} isMica={isMica} showBar={showBar} />}
    </NavLink>
  );
}

function NavSectionLabel({
  children,
  isMica,
  sub = false,
}: {
  children: ReactNode;
  isMica: boolean;
  sub?: boolean;
}) {
  return (
    <div
      className={`select-none px-3 ${
        sub
          ? "pb-0 pt-1 text-[10.5px] leading-4 tracking-[0.18em]"
          : "pb-0 pt-1 text-[11px] leading-4 font-semibold tracking-[0.16em]"
      } ${isMica ? "text-ink-soft/85" : "text-cream/45"}`}
    >
      {children}
    </div>
  );
}

/** 投研分组折叠按钮：真实 button + aria-expanded/aria-controls；当前分组有左侧竖条。 */
function InvestGroupToggle({
  open,
  active,
  isMica,
  controlsId,
  onToggle,
  variant,
}: {
  open: boolean;
  active: boolean;
  isMica: boolean;
  controlsId: string;
  onToggle: () => void;
  variant: NavVariant;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      aria-controls={controlsId}
      data-nav-collapse="invest"
      data-active={active ? "true" : undefined}
      className={`relative flex w-full items-center justify-between gap-2 rounded-[var(--radius-control)] px-3 text-left text-[11px] font-semibold tracking-[0.16em] transition-colors ${
        variant === "drawer" ? "min-h-[44px] py-2.5" : "py-1"
      } ${
        isMica
          ? "text-ink-soft hover:bg-ink/[0.04] hover:text-ink"
          : "text-cream/55 hover:bg-white/5 hover:text-cream"
      }`}
    >
      {active && (
        <span
          aria-hidden
          data-nav-group-active
          className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-full bg-gold"
        />
      )}
      <span>投研</span>
      <span className="flex items-center gap-1.5">
        {active && !open && (
          <span
            className={`rounded-full border px-1.5 py-0.5 text-[10px] font-normal leading-none tracking-[0.08em] ${
              isMica ? "border-line text-ink-soft" : "border-white/20 text-cream/70"
            }`}
          >
            当前
          </span>
        )}
        <Icon name={open ? "chevron-down" : "chevron-right"} size={13} />
      </span>
    </button>
  );
}

export function Sidebar() {
  const { data } = useModules();
  const model = useMemo(() => buildNavModel(data?.items?.length ? data.items : undefined), [data]);
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api<HealthInfo>("/health"),
    refetchInterval: 30000,
    retry: 0,
  });

  const prefs = usePreferences();
  const resolvedTheme = prefs.resolvedTheme;
  const isMica = prefs.style === "mica";
  const modeLabel =
    prefs.themeMode === "system" ? "跟随系统" : resolvedTheme === "dark" ? "夜账本" : "亮账本";

  const location = useLocation();
  const navRef = useRef<HTMLElement | null>(null);
  const itemRefs = useRef(new Map<string, HTMLAnchorElement>());
  const [indicator, setIndicator] = useState<{ top: number; height: number } | null>(null);

  const modulesKey = model.flat.map((m) => `${m.id}|${m.path}|${m.group}|${m.order}`).join(",");
  const activePath = useMemo(
    () => resolveActiveModulePath(location.pathname, model.flat.map((m) => m.path)),
    [location.pathname, model],
  );
  const activeModule = activePath ? model.flat.find((m) => m.path === activePath) ?? null : null;
  const activeCollapsible = activeModule ? collapsibleGroupOf(activeModule) : null;
  const investActive = activeCollapsible === "invest";

  // ---- 投研分组折叠：默认展开；localStorage 记忆；打开/切换到组内页面时自动展开 ----
  const [collapsed, setCollapsed] = useState<Set<CollapsibleGroup>>(
    () => new Set(getCollapsedGroups()),
  );
  useEffect(() => {
    setCollapsedGroups(collapsed);
  }, [collapsed]);
  const investOpen = !collapsed.has("invest");
  const toggleInvest = useCallback(() => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has("invest")) next.delete("invest");
      else next.add("invest");
      return next;
    });
  }, []);
  useEffect(() => {
    if (!activeCollapsible) return;
    setCollapsed((prev) => {
      if (!prev.has(activeCollapsible)) return prev;
      const next = new Set(prev);
      next.delete(activeCollapsible);
      return next;
    });
    // 仅在“当前项所在分组”变化 / 路由变化时自动展开；手动折叠当前页不被强行弹开
  }, [activeCollapsible, activeModule?.path, location.pathname]);

  // ---- 共享滑动 active 指示：测量当前导航项相对 nav 内容坐标的偏移与高度 ----
  useLayoutEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const measure = () => {
      const el = activeModule ? itemRefs.current.get(activeModule.path) : null;
      if (!el) {
        setIndicator(null);
        return;
      }
      // 用 rect 差 + scrollTop 得到“内容坐标”，避免 offsetTop 的 padding/静态定位偏差。
      const navRect = nav.getBoundingClientRect();
      const rect = el.getBoundingClientRect();
      if (rect.height === 0) {
        // 桌面隐藏（移动端）或分组已折叠：隐藏指示条，由分组标题的左侧竖条提示“当前”
        setIndicator(null);
        return;
      }
      const next = { top: rect.top - navRect.top + nav.scrollTop, height: rect.height };
      setIndicator((prev) =>
        prev && prev.top === next.top && prev.height === next.height ? prev : next,
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(nav);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
    // modulesKey 覆盖异步模块列表撑开高度后的重测；investOpen 覆盖折叠/展开后的重测。
  }, [location.pathname, activeModule?.path, activeModule?.id, modulesKey, prefs.style, prefs.density, investOpen]);

  // ---- 路由切换 / 展开分组后，把当前项滚入导航可见区域 ----
  useEffect(() => {
    if (!activeModule) return;
    const nav = navRef.current;
    const el = itemRefs.current.get(activeModule.path);
    if (!nav || !el) return;
    const navRect = nav.getBoundingClientRect();
    const rect = el.getBoundingClientRect();
    if (rect.height === 0) return;
    const pad = 8;
    if (rect.top < navRect.top + pad) {
      nav.scrollTop -= navRect.top + pad - rect.top;
    } else if (rect.bottom > navRect.bottom - pad) {
      nav.scrollTop += rect.bottom - (navRect.bottom - pad);
    }
  }, [location.pathname, activeModule?.path, activeModule?.id, modulesKey, investOpen]);

  // ---- 移动端抽屉（<900px）：分组结构同桌面；焦点困在抽屉内，Esc 关闭并归还焦点 ----
  const [drawerOpen, setDrawerOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);
  const drawerCloseRef = useRef<HTMLButtonElement | null>(null);
  const drawerOpenRef = useRef(false);
  drawerOpenRef.current = drawerOpen;

  const closeDrawer = useCallback(() => {
    setDrawerOpen(false);
    window.setTimeout(() => menuButtonRef.current?.focus(), 0);
  }, []);

  useEffect(() => {
    if (drawerOpenRef.current) closeDrawer();
  }, [location.pathname, location.search, location.hash, closeDrawer]);

  useEffect(() => {
    if (!drawerOpen) return;
    const drawer = drawerRef.current;
    if (!drawer) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const focusables = () =>
      Array.from(
        drawer.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((el) => el.getClientRects().length > 0);
    const timer = window.setTimeout(() => {
      const target = drawerCloseRef.current ?? focusables()[0];
      target?.focus();
    }, 0);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        closeDrawer();
        return;
      }
      if (event.key !== "Tab") return;
      const els = focusables();
      if (!els.length) {
        event.preventDefault();
        return;
      }
      const first = els[0];
      const last = els[els.length - 1];
      const current = document.activeElement as HTMLElement | null;
      if (!current || !drawer.contains(current)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }
      if (event.shiftKey && current === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && current === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKeyDown, true);
      document.body.style.overflow = previousOverflow;
    };
  }, [drawerOpen, closeDrawer]);

  // 视口回到桌面宽度时关闭抽屉，避免隐藏状态下锁滚动/困焦点
  useEffect(() => {
    if (!drawerOpen) return;
    let mq: MediaQueryList | null = null;
    try {
      mq = window.matchMedia("(min-width: 900px)");
    } catch {
      mq = null;
    }
    if (!mq) return;
    if (mq.matches) {
      closeDrawer();
      return;
    }
    const onChange = (event: MediaQueryListEvent) => {
      if (event.matches) closeDrawer();
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [drawerOpen, closeDrawer]);

  /** 桌面：快捷昼夜切换（写入显式 light/dark，覆盖跟随系统）。 */
  function toggleTheme() {
    prefs.setThemeMode(resolvedTheme === "dark" ? "light" : "dark");
  }

  /** 移动：三态循环 system → light → dark。 */
  function cycleTheme() {
    const order: ThemeMode[] = ["system", "light", "dark"];
    const index = order.indexOf(prefs.themeMode);
    prefs.setThemeMode(order[(index + 1) % order.length]);
  }

  const healthDot = (
    <span
      aria-hidden
      className={`h-1.5 w-1.5 rounded-full ${health.isSuccess ? "bg-[#3fae7a]" : "bg-bull"}`}
    />
  );

  const registerRef = (path: string) => (el: HTMLAnchorElement | null) => {
    if (el) itemRefs.current.set(path, el);
    else itemRefs.current.delete(path);
  };
  /** NavLink 自身不会命中的详情父级（/jobs/:id → /research）才用 Link 覆盖高亮。 */
  const isOverrideActive = (m: NavModule) =>
    activePath === m.path && !isPathActive(m.path, location.pathname);

  /** 门户 / 投研（研究 · 市场 · 其他）/ 知识库：桌面与抽屉共用同一结构。 */
  function renderNavSections(variant: NavVariant, onNavigate?: () => void) {
    const item = (m: NavModule) => (
      <SideNavItem
        key={`${variant}-${m.id}`}
        module={m}
        isMica={isMica}
        activeOverride={isOverrideActive(m)}
        variant={variant}
        registerRef={variant === "desktop" ? registerRef(m.path) : undefined}
        onNavigate={onNavigate}
      />
    );
    const regionId = `nav-invest-region-${variant}`;
    return (
      <>
        <div data-nav-group="portal" className="space-y-0.5">
          <NavSectionLabel isMica={isMica}>门户</NavSectionLabel>
          {model.portal.map(item)}
        </div>

        <div data-nav-group="invest" className="pt-1">
          <InvestGroupToggle
            open={investOpen}
            active={investActive}
            isMica={isMica}
            controlsId={regionId}
            onToggle={toggleInvest}
            variant={variant}
          />
          <div id={regionId} hidden={!investOpen} className="mt-0.5 space-y-0.5">
            <NavSectionLabel isMica={isMica} sub>
              研究
            </NavSectionLabel>
            <div className="space-y-0.5">{model.research.map(item)}</div>
            <NavSectionLabel isMica={isMica} sub>
              市场
            </NavSectionLabel>
            <div className="space-y-0.5">{model.market.map(item)}</div>
            {model.other.length > 0 && (
              <>
                <NavSectionLabel isMica={isMica} sub>
                  其他
                </NavSectionLabel>
                <div className="space-y-0.5">{model.other.map(item)}</div>
              </>
            )}
          </div>
        </div>

        <div data-nav-group="knowledge" className="space-y-0.5 pt-1">
          <NavSectionLabel isMica={isMica}>知识库</NavSectionLabel>
          {model.knowledge.map(item)}
        </div>
      </>
    );
  }

  const drawerThemeButton = (
    <button
      type="button"
      onClick={cycleTheme}
      aria-label={`切换主题（当前：${modeLabel}）`}
      title={`切换主题（当前：${modeLabel}）`}
      className={`flex min-h-[44px] w-full items-center justify-between rounded-[var(--radius-control)] px-3 text-[12px] transition-colors ${
        isMica
          ? "border border-line bg-card/60 text-ink-soft hover:border-ink/25 hover:text-ink"
          : "border border-white/15 text-cream/60 hover:border-white/35 hover:text-cream"
      }`}
    >
      <span className="flex items-center gap-2">
        {isMica ? (
          <Icon
            name={prefs.themeMode === "system" ? "monitor" : resolvedTheme === "dark" ? "moon" : "sun"}
            size={14}
            className="text-ink-soft"
          />
        ) : (
          <span aria-hidden className="font-display text-[11px] text-gold-fixed">
            {prefs.themeMode === "system" ? "自" : resolvedTheme === "dark" ? "夜" : "昼"}
          </span>
        )}
        {modeLabel}
      </span>
      <span aria-hidden className={`text-[11px] tracking-[0.14em] ${isMica ? "text-ink-soft/80" : "text-cream/40"}`}>
        切换
      </span>
    </button>
  );

  const footerLinks = (onNavigate?: () => void, touch = false) => (
    <>
      <div className="flex items-center gap-2">
        {healthDot}
        {health.isSuccess ? `工坊在线 · ${health.data?.version ?? ""}` : "后端未连接"}
      </div>
      <div className="mt-1">研究资料仅供个人学习，不构成投资建议。</div>
      <div className="mt-1">
        <Link
          to="/settings#settings-map"
          onClick={onNavigate}
          className={`inline-flex items-center gap-1 underline underline-offset-2 transition-colors ${
            touch ? "min-h-[44px]" : ""
          } ${
            isMica
              ? "text-ink-soft decoration-line hover:text-ink"
              : "text-cream/55 decoration-cream/25 hover:text-cream"
          }`}
        >
          系统地图
          <Icon name="arrow-up-right" size={12} />
        </Link>
      </div>
    </>
  );

  return (
    <>
      <aside
        data-sidebar
        data-style-active={prefs.style}
        className={`fixed inset-y-0 left-0 z-20 hidden w-[232px] flex-col min-[900px]:flex ${
          isMica ? "surface-chrome border-r border-line text-ink" : "bg-spine text-cream"
        }`}
      >
        <div
          className={`shrink-0 border-b px-5 pb-5 pt-6 ${isMica ? "border-line" : "border-white/10"}`}
        >
          <div className="flex items-center gap-3">
            <span
              aria-hidden
              className={`h-11 w-11 shrink-0 text-[13px] ${
                isMica
                  ? "seal-tile"
                  : "grid place-items-center border-2 border-gold-fixed font-display leading-none text-gold-fixed"
              }`}
            >
              估值
            </span>
            <div className="min-w-0">
              <div className="font-display text-[19px] tracking-[0.16em]">估值工坊</div>
              <div
                className={`mt-1 text-[11px] tracking-[0.18em] ${
                  isMica ? "text-ink-soft" : "text-cream/45"
                }`}
              >
                VALUATION WORKBENCH
              </div>
            </div>
          </div>
        </div>

        <nav
          ref={navRef}
          aria-label="模块导航"
          data-sidebar-nav
          className="side-nav thin-scroll relative min-h-0 flex-1 space-y-0.5 overflow-y-auto px-3 py-2"
        >
          {indicator && activeModule && (
            <span
              aria-hidden
              data-nav-indicator
              className={`nav-indicator pointer-events-none absolute inset-x-2 top-0 z-0 overflow-hidden ${
                isMica
                  ? "rounded-[var(--radius-control)] border border-line bg-card shadow-panel"
                  : "rounded-[2px] bg-cream"
              }`}
              style={{ transform: `translateY(${indicator.top}px)`, height: indicator.height }}
            >
              <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-full bg-gold" />
            </span>
          )}
          {renderNavSections("desktop")}
        </nav>

        {/* 设置：底部固定区（不随导航滚动），连同在线状态/主题切换/系统地图/免责声明 */}
        <div
          data-nav-group="settings"
          className={`shrink-0 px-3 pt-2 ${isMica ? "border-t border-line/70" : "border-t border-white/10"}`}
        >
          <div className="space-y-0.5">
            {model.settings.map((m) => (
              <SideNavItem
                key={`desktop-settings-${m.id}`}
                module={m}
                isMica={isMica}
                activeOverride={isOverrideActive(m)}
                variant="desktop"
                ownBar
              />
            ))}
          </div>
          <button
            onClick={toggleTheme}
            className={`mt-0.5 flex w-full items-center justify-between rounded-[var(--radius-control)] px-2.5 py-1 text-[11.5px] transition-colors ${
              isMica
                ? "border border-line bg-card/60 text-ink-soft hover:border-ink/25 hover:text-ink"
                : "border border-white/15 text-cream/60 hover:border-white/35 hover:text-cream"
            }`}
            aria-label={`切换到${resolvedTheme === "dark" ? "亮账本" : "夜账本"}（当前：${modeLabel}）`}
            title={`当前：${modeLabel}；点击切换${resolvedTheme === "dark" ? "亮账本" : "夜账本"}`}
          >
            <span className="flex items-center gap-2">
              {isMica ? (
                <Icon name={resolvedTheme === "dark" ? "moon" : "sun"} size={14} className="text-ink-soft" />
              ) : (
                <span
                  aria-hidden
                  className="grid h-5 w-5 place-items-center border border-gold-fixed/60 font-display text-[11px] text-gold-fixed"
                >
                  {resolvedTheme === "dark" ? "夜" : "昼"}
                </span>
              )}
              {resolvedTheme === "dark" ? "夜账本" : "亮账本"}
            </span>
            <span
              aria-hidden
              className={`text-[11px] tracking-[0.14em] ${isMica ? "text-ink-soft/80" : "text-cream/40"}`}
            >
              {prefs.themeMode === "system" ? "自动" : "切换"}
            </span>
          </button>
        </div>

        <footer
          className={`shrink-0 px-5 pb-2 pt-1.5 text-[11px] leading-5 ${
            isMica ? "text-ink-soft" : "text-cream/55"
          }`}
          style={{ paddingBottom: "max(10px, env(safe-area-inset-bottom))" }}
        >
          {footerLinks()}
        </footer>
      </aside>

      {/* 移动端顶栏（<900px）：品牌 + 主题/状态 + 菜单按钮；不再横排 11 个标签 */}
      <header
        className={`sticky top-0 z-20 border-b min-[900px]:hidden ${
          isMica ? "surface-chrome border-line text-ink" : "border-line bg-spine text-cream"
        }`}
        style={{ paddingTop: "env(safe-area-inset-top)" }}
      >
        <div className="flex items-center justify-between gap-2 px-4 py-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <span
              aria-hidden
              className={`h-9 w-9 shrink-0 text-[11px] ${
                isMica
                  ? "seal-tile"
                  : "grid place-items-center border-2 border-gold-fixed font-display leading-none text-gold-fixed"
              }`}
            >
              估值
            </span>
            <span className="font-display text-[15px] tracking-[0.16em]">估值工坊</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={cycleTheme}
              aria-label={`切换主题（当前：${modeLabel}）`}
              title={`切换主题（当前：${modeLabel}）`}
              className={`grid h-11 w-11 place-items-center ${
                isMica
                  ? "rounded-[var(--radius-control)] border border-line bg-card/70 text-ink-soft hover:text-ink"
                  : "border border-gold-fixed/60 font-display text-[11px] leading-none text-gold-fixed transition-colors hover:border-gold-fixed"
              }`}
            >
              {isMica ? (
                <Icon
                  name={
                    prefs.themeMode === "system"
                      ? "monitor"
                      : resolvedTheme === "dark"
                        ? "moon"
                        : "sun"
                  }
                  size={15}
                />
              ) : prefs.themeMode === "system" ? (
                "自"
              ) : resolvedTheme === "dark" ? (
                "夜"
              ) : (
                "昼"
              )}
            </button>
            <span
              className={`h-1.5 w-1.5 rounded-full ${health.isSuccess ? "bg-[#3fae7a]" : "bg-bull"}`}
              aria-label={health.isSuccess ? "后端在线" : "后端未连接"}
            />
            <button
              ref={menuButtonRef}
              type="button"
              onClick={() => setDrawerOpen(true)}
              aria-haspopup="dialog"
              aria-expanded={drawerOpen}
              aria-controls="mobile-nav-drawer"
              aria-label="打开模块菜单"
              data-mobile-menu
              className={`flex h-11 items-center gap-1.5 rounded-[var(--radius-control)] border px-3 text-[13px] transition-colors ${
                isMica
                  ? "border-line bg-card/70 text-ink hover:border-ink/25"
                  : "border-gold-fixed/60 text-gold-fixed hover:border-gold-fixed"
              }`}
            >
              <Icon name="menu" size={16} />
              菜单
            </button>
          </div>
        </div>
      </header>

      {drawerOpen && (
        <div className="fixed inset-0 z-40 min-[900px]:hidden" data-mobile-drawer-root>
          <div aria-hidden className="absolute inset-0 bg-black/45" onClick={closeDrawer} />
          <div
            id="mobile-nav-drawer"
            ref={drawerRef}
            role="dialog"
            aria-modal="true"
            aria-label="模块菜单"
            className={`absolute inset-y-0 left-0 flex w-[min(86vw,320px)] flex-col shadow-pop ${
              isMica ? "surface-chrome border-r border-line text-ink" : "bg-spine text-cream"
            }`}
            style={{ paddingTop: "env(safe-area-inset-top)", paddingBottom: "env(safe-area-inset-bottom)" }}
          >
            <div
              className={`flex shrink-0 items-center justify-between border-b px-4 py-2 ${
                isMica ? "border-line" : "border-white/10"
              }`}
            >
              <div className="flex items-center gap-2.5">
                <span
                  aria-hidden
                  className={`h-9 w-9 shrink-0 text-[11px] ${
                    isMica
                      ? "seal-tile"
                      : "grid place-items-center border-2 border-gold-fixed font-display leading-none text-gold-fixed"
                  }`}
                >
                  估值
                </span>
                <span className="font-display text-[16px] tracking-[0.16em]">估值工坊</span>
              </div>
              <button
                ref={drawerCloseRef}
                type="button"
                onClick={closeDrawer}
                aria-label="关闭菜单"
                className={`grid h-11 w-11 place-items-center rounded-[var(--radius-control)] border transition-colors ${
                  isMica
                    ? "border-line bg-card/70 text-ink-soft hover:text-ink"
                    : "border-white/15 text-cream/70 hover:text-cream"
                }`}
              >
                <Icon name="x" size={18} />
              </button>
            </div>

            <nav
              aria-label="模块导航（移动）"
              data-mobile-nav
              className="thin-scroll min-h-0 flex-1 space-y-1 overflow-y-auto px-3 py-3"
            >
              {renderNavSections("drawer", closeDrawer)}
              <div
                data-nav-group="settings"
                className={`mt-3 space-y-1 border-t pt-2 ${isMica ? "border-line/70" : "border-white/10"}`}
              >
                {model.settings.map((m) => (
                  <SideNavItem
                    key={`drawer-settings-${m.id}`}
                    module={m}
                    isMica={isMica}
                    activeOverride={isOverrideActive(m)}
                    variant="drawer"
                    onNavigate={closeDrawer}
                  />
                ))}
                {drawerThemeButton}
              </div>
            </nav>

            <footer
              className={`shrink-0 border-t px-4 py-3 text-[11px] leading-5 ${
                isMica ? "border-line/70 text-ink-soft" : "border-white/10 text-cream/55"
              }`}
            >
              {footerLinks(closeDrawer, true)}
            </footer>
          </div>
        </div>
      )}
    </>
  );
}
