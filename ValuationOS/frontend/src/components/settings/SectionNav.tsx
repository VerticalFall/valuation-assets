import { useEffect, useState } from "react";
import { prefersReducedMotion } from "../../lib/prefs";

export const SETTINGS_SECTIONS = [
  { id: "settings-ai", label: "AI 与模型" },
  { id: "settings-research", label: "研究默认值" },
  { id: "settings-tasks", label: "每日任务" },
  { id: "settings-appearance", label: "外观" },
  { id: "settings-data", label: "数据与安全" },
  { id: "settings-map", label: "系统地图" },
] as const;

/**
 * 设置目录：桌面为 sticky 竖向目录（高亮当前分节）；<900px 变为横向滚动 chips。
 */
export function SectionNav() {
  const [active, setActive] = useState<string>(SETTINGS_SECTIONS[0].id);

  useEffect(() => {
    // 以视口内参考线判定“当前分节”：最后一个越过参考线的分节即当前分节。
    let raf = 0;
    const compute = () => {
      raf = 0;
      const line = 160;
      let current: string = SETTINGS_SECTIONS[0].id;
      for (const s of SETTINGS_SECTIONS) {
        const el = document.getElementById(s.id);
        if (!el) continue;
        if (el.getBoundingClientRect().top - line <= 0) current = s.id;
        else break;
      }
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
        current = SETTINGS_SECTIONS[SETTINGS_SECTIONS.length - 1].id;
      }
      setActive(current);
    };
    const onScroll = () => {
      if (!raf) raf = window.requestAnimationFrame(compute);
    };
    compute();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, []);

  function goTo(id: string) {
    setActive(id);
    document
      .getElementById(id)
      ?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  }

  return (
    <>
      {/* 移动：横向滚动 chips */}
      <nav aria-label="设置分节目录" className="-mx-4 overflow-x-auto px-4 pb-1 min-[900px]:hidden">
        <div className="flex w-max gap-2">
          {SETTINGS_SECTIONS.map((s) => {
            const on = active === s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => goTo(s.id)}
                aria-current={on ? "true" : undefined}
                data-section-target={s.id}
                className={`chip ${on ? "is-active" : ""}`}
              >
                {s.label}
              </button>
            );
          })}
        </div>
      </nav>

      {/* 桌面：sticky 竖向目录 */}
      <nav
        aria-label="设置分节目录"
        className="hidden self-start min-[900px]:sticky min-[900px]:top-8 min-[900px]:block"
      >
        <div className="mb-2 px-3 font-display text-[11px] tracking-[0.22em] text-ink-soft">目录</div>
        <ul className="border-l border-line">
          {SETTINGS_SECTIONS.map((s) => {
            const on = active === s.id;
            return (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => goTo(s.id)}
                  aria-current={on ? "true" : undefined}
                  data-section-target={s.id}
                  className={`-ml-px block w-full border-l-2 py-2 pl-3 pr-2 text-left text-[12.5px] leading-5 transition-colors ${
                    on
                      ? "border-gold bg-paper-deep/60 font-medium text-ink"
                      : "border-transparent text-ink-soft hover:text-ink"
                  }`}
                >
                  {s.label}
                </button>
              </li>
            );
          })}
        </ul>
        <p className="mt-4 px-3 text-[11px] leading-5 text-ink-soft">
          服务端设置分节保存；
          <br />
          外观偏好即时生效。
        </p>
      </nav>
    </>
  );
}
