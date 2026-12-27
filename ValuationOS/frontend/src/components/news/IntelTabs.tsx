import { Link, useLocation } from "react-router-dom";

/**
 * 情报台 / 重大事件时间线 顶部页签（两页共用同一结构，2026-12-23 PM 6B）。
 * - 使用 Link 导航；aria-current="page" 标记当前页；
 * - /intel 精确为「情报台」；/intel/timeline 为「重大事件时间线」；
 * - 375px 下两个短标签放得下，必要时换行，不横向溢出。
 */
export function IntelTabs() {
  const { pathname } = useLocation();
  const onTimeline = pathname === "/intel/timeline" || pathname.startsWith("/intel/timeline/");
  const tabs = [
    { key: "intel", to: "/intel", label: "情报台", active: !onTimeline },
    { key: "timeline", to: "/intel/timeline", label: "重大事件时间线", active: onTimeline },
  ];
  return (
    <nav aria-label="情报台页签" data-intel-tabs className="mb-5 flex min-w-0 flex-wrap items-center gap-1.5">
      {tabs.map((t) => (
        <Link
          key={t.key}
          to={t.to}
          aria-current={t.active ? "page" : undefined}
          data-intel-tab={t.key}
          className={`inline-flex min-h-11 min-w-0 items-center rounded-[var(--radius-chip)] border px-3 text-[12.5px] transition-colors ${
            t.active
              ? "border-accent bg-accent/10 text-ink"
              : "border-line text-ink-soft hover:border-ink hover:text-ink"
          }`}
        >
          {t.label}
        </Link>
      ))}
    </nav>
  );
}
