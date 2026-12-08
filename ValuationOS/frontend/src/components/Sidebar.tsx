import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { NavLink } from "react-router-dom";
import { api, type HealthInfo, type ModuleItem } from "../lib/api";

const FALLBACK_MODULES: ModuleItem[] = [
  { id: "home", name: "门户", seal: "堂", path: "/", desc: "研究工作台总览" },
  { id: "research", name: "个股估值", seal: "研", path: "/research", desc: "巴菲特框架公司研究" },
  { id: "reports", name: "研报库", seal: "档", path: "/reports", desc: "历史研究与交付物" },
  { id: "leek", name: "韭菜指数", seal: "韭", path: "/leek", desc: "每日市场情绪温度计" },
  { id: "dividend", name: "红利专区", seal: "息", path: "/dividend", desc: "红利评分与中证红利" },
  { id: "settings", name: "设置", seal: "设", path: "/settings", desc: "路径、模型与调度" },
];

function useModules() {
  return useQuery({
    queryKey: ["modules"],
    queryFn: () => api<{ items: ModuleItem[] }>("/modules"),
    staleTime: Infinity,
    retry: 0,
  });
}

export function Sidebar() {
  const { data } = useModules();
  const modules = data?.items?.length ? data.items : FALLBACK_MODULES;
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api<HealthInfo>("/health"),
    refetchInterval: 30000,
    retry: 0,
  });

  const [theme, setTheme] = useState<string>(
    () => document.documentElement.dataset.theme || "light",
  );
  function toggleTheme() {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("vos-theme", next);
    } catch {
      /* ignore */
    }
    setTheme(next);
  }

  return (
    <>
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[232px] flex-col bg-spine text-cream min-[900px]:flex">
        <div className="border-b border-white/10 px-6 pb-6 pt-7">
          <div className="flex items-center gap-3">
            <span className="grid h-11 w-11 place-items-center border-2 border-gold font-display text-[15px] leading-none text-gold">
              估值
            </span>
            <div>
              <div className="font-display text-[19px] tracking-[0.18em]">估值工坊</div>
              <div className="mt-1 text-[10px] tracking-[0.22em] text-cream/45">
                VALUATION WORKBENCH
              </div>
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          {modules.map((m) => (
            <NavLink
              key={m.id}
              to={m.path}
              end={m.path === "/"}
              className={({ isActive }) =>
                `group relative flex items-center gap-3 px-3 py-2.5 text-[13.5px] ${
                  isActive
                    ? "bg-cream text-ink-fixed"
                    : "text-cream/75 hover:bg-white/5 hover:text-cream"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && <span className="absolute left-0 top-0 h-full w-1 bg-gold" />}
                  <span
                    className={`grid h-7 w-7 shrink-0 place-items-center border font-display text-[12px] ${
                      isActive ? "border-ink-fixed/30 text-ink-fixed" : "border-white/20 text-cream/70"
                    }`}
                  >
                    {m.seal}
                  </span>
                  <span className="flex flex-col">
                    <span className="leading-5">{m.name}</span>
                    <span
                      className={`text-[10.5px] leading-4 ${
                        isActive ? "text-ink-soft" : "text-cream/40"
                      }`}
                    >
                      {m.desc}
                    </span>
                  </span>
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="px-3 pb-1 pt-3">
          <button
            onClick={toggleTheme}
            className="flex w-full items-center justify-between border border-white/15 px-2.5 py-1.5 text-[11px] text-cream/60 transition-colors hover:border-white/35 hover:text-cream"
            aria-label={theme === "dark" ? "切换到亮账本" : "切换到夜账本"}
          >
            <span className="flex items-center gap-2">
              <span className="grid h-5 w-5 place-items-center border border-gold/60 font-display text-[10px] text-gold">
                {theme === "dark" ? "夜" : "昼"}
              </span>
              {theme === "dark" ? "夜账本" : "亮账本"}
            </span>
            <span>{theme === "dark" ? "☀ 切亮" : "☾ 切夜"}</span>
          </button>
        </div>
        <footer className="border-t border-white/10 px-5 py-4 text-[11px] leading-5 text-cream/45">
          <div className="flex items-center gap-2">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                health.isSuccess ? "bg-[#3fae7a]" : "bg-bull"
              }`}
            />
            {health.isSuccess ? `工坊在线 · ${health.data?.version ?? ""}` : "后端未连接"}
          </div>
          <div className="mt-1.5">研究资料仅供个人学习，不构成投资建议。</div>
        </footer>
      </aside>

      <header className="sticky top-0 z-20 border-b border-line bg-spine text-cream min-[900px]:hidden">
        <div className="flex items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="grid h-8 w-8 place-items-center border-2 border-gold font-display text-[11px] text-gold">
              估值
            </span>
            <span className="font-display text-[15px] tracking-[0.18em]">估值工坊</span>
          </div>
          <span
            className={`h-1.5 w-1.5 rounded-full ${health.isSuccess ? "bg-[#3fae7a]" : "bg-bull"}`}
          />
        </div>
        <nav className="flex gap-4 overflow-x-auto px-4 pb-2 text-[12.5px] text-cream/75">
          {modules.map((m) => (
            <NavLink
              key={m.id}
              to={m.path}
              end={m.path === "/"}
              className={({ isActive }) =>
                isActive ? "whitespace-nowrap text-gold" : "whitespace-nowrap"
              }
            >
              {m.name}
            </NavLink>
          ))}
        </nav>
      </header>
    </>
  );
}
