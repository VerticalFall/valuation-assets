import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { SETTINGS_SECTIONS, SectionNav } from "../components/settings/SectionNav";
import { AiModelsSection } from "../components/settings/AiModelsSection";
import { ResearchDefaultsSection } from "../components/settings/ResearchDefaultsSection";
import { DailyTasksSection } from "../components/settings/DailyTasksSection";
import { AppearanceSection } from "../components/settings/AppearanceSection";
import { DataSecuritySection } from "../components/settings/DataSecuritySection";
import { SystemMapSection } from "../components/settings/SystemMapSection";
import { api, type AppSettings } from "../lib/api";

export default function Settings() {
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
  });
  const location = useLocation();

  // 哈希深链：/settings#settings-map 直达并滚动定位（含同页 hash 变化）。
  // 上方分节的数据异步撑开高度后会再次校准（有限次、用户手动滚动即取消）。
  useEffect(() => {
    const id = location.hash.replace(/^#/, "");
    if (!id || !SETTINGS_SECTIONS.some((s) => s.id === id)) return;
    let cancelled = false;
    const align = () => {
      if (cancelled) return;
      document.getElementById(id)?.scrollIntoView({ behavior: "auto", block: "start" });
    };
    const timers = [
      window.setTimeout(align, 60),
      window.setTimeout(align, 400),
      window.setTimeout(align, 1200),
    ];
    const cancel = () => {
      cancelled = true;
    };
    window.addEventListener("wheel", cancel, { passive: true, once: true });
    window.addEventListener("touchstart", cancel, { passive: true, once: true });
    window.addEventListener("keydown", cancel, { once: true });
    return () => {
      cancelled = true;
      for (const t of timers) window.clearTimeout(t);
      window.removeEventListener("wheel", cancel);
      window.removeEventListener("touchstart", cancel);
      window.removeEventListener("keydown", cancel);
    };
  }, [location.hash]);

  return (
    <div>
      <PageHeader
        seal="设"
        title="设置"
        sub="AI 与模型、研究默认值、每日任务（可编辑热应用）、外观、数据安全与系统地图。服务端设置分节保存；外观偏好即时生效。"
      />
      {settingsQ.isError && (
        <p className="mb-6 border border-bull/40 bg-bull/5 px-4 py-3 text-[13px] text-bull">
          后端未连接，无法读取配置。请先确认 uvicorn 已启动（端口 8770）。
        </p>
      )}

      <div className="grid min-w-0 grid-cols-1 gap-6 min-[900px]:grid-cols-[190px_minmax(0,820px)] min-[900px]:gap-10">
        <SectionNav />
        <div className="min-w-0 space-y-6">
          <AiModelsSection />
          <ResearchDefaultsSection />
          <DailyTasksSection />
          <AppearanceSection />
          <DataSecuritySection />
          <SystemMapSection />
        </div>
      </div>
    </div>
  );
}
