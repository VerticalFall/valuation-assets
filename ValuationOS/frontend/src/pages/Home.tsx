import { useState } from "react";
import type { FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api, type HealthInfo } from "../lib/api";
import { EmptyState } from "../components/EmptyState";
import { Stamp } from "../components/Stamp";
import { Skeleton } from "../components/Skeleton";

const today = new Date().toLocaleDateString("zh-CN", {
  year: "numeric",
  month: "long",
  day: "numeric",
  weekday: "long",
});

type Score = { key: string; name: string; score: number; label: string; color: string };
type DayItem = { date: string; status: string; scores: Score[] };
type ReportItem = {
  id: string;
  name: string;
  code: string;
  market: string;
  report_date: string;
  rating: string | null;
};
type JobItem = { id: string; status: string; title: string | null; created_at: string | null };

const ORDER = ["market_heat", "money_effect", "discussion", "fear_greed", "risk_appetite"];
const JOB_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "研究中",
  succeeded: "已完成",
  partial: "部分完成",
  failed: "失败",
  canceled: "已取消",
};
const JOB_TONE: Record<string, "accent" | "gold" | "bear" | "bull"> = {
  queued: "accent",
  running: "gold",
  succeeded: "bear",
  partial: "gold",
  failed: "bull",
  canceled: "bull",
};

export default function Home() {
  const [q, setQ] = useState("");
  const navigate = useNavigate();

  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api<HealthInfo>("/health"),
    retry: 0,
  });
  const leek = useQuery({
    queryKey: ["leek-days"],
    queryFn: () => api<{ items: DayItem[] }>("/leek/days"),
  });
  const reports = useQuery({
    queryKey: ["reports-home"],
    queryFn: () => api<{ items: ReportItem[] }>("/reports"),
  });
  const jobs = useQuery({
    queryKey: ["research-jobs-home"],
    queryFn: () => api<{ items: JobItem[] }>("/research/jobs"),
    refetchInterval: 15000,
  });

  const latestDay = leek.data?.items?.[0];
  const latestReports = (reports.data?.items ?? []).slice(0, 5);
  const recentJobs = (jobs.data?.items ?? []).slice(0, 5);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    navigate(`/research?q=${encodeURIComponent(q.trim())}`);
  }

  return (
    <div>
      <div className="flex items-center justify-between text-[12.5px] text-ink-soft">
        <span className="num">{today}</span>
        <span className="flex items-center gap-2">
          <span
            className={`h-1.5 w-1.5 rounded-full ${health.isSuccess ? "bg-bear" : "bg-bull"}`}
          />
          {health.isSuccess ? `工坊在线 · ${health.data?.version}` : "后端未连接"}
        </span>
      </div>

      <section className="mb-12 mt-10">
        <h1 className="font-display text-[42px] leading-[1.25] tracking-wide max-[900px]:text-[30px]">
          先估一家公司，
          <br />
          再看今天市场的体温。
        </h1>
        <p className="mt-4 max-w-xl text-[14px] leading-7 text-ink-soft">
          个股估值以巴菲特框架完整研究一家公司；韭菜指数把每日市场情绪量化成五支温度计。
          研究在后台运行，成品直接落进 Obsidian 库。
        </p>
        <form onSubmit={submit} className="mt-8 flex max-w-xl border-2 border-ink bg-card">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="输入公司名称或代码，例如：贵州茅台、600519、AAPL"
            className="min-w-0 flex-1 bg-transparent px-4 py-3 text-[14px] outline-none placeholder:text-ink-soft/60"
          />
          <button
            type="submit"
            className="shrink-0 border-l-2 border-ink bg-ink px-6 font-display text-[14px] tracking-[0.3em] text-paper transition-colors hover:bg-accent"
          >
            开 始
          </button>
        </form>
        <div className="mt-3 flex flex-wrap gap-2 text-[12px] text-ink-soft">
          <Link
            to="/leek"
            className="border border-line px-2.5 py-1 transition-colors hover:border-ink hover:text-ink"
          >
            回放 2026-10-29 韭菜指数 →
          </Link>
          <Link
            to="/reports"
            className="border border-line px-2.5 py-1 transition-colors hover:border-ink hover:text-ink"
          >
            研报库 · {reports.data?.items?.length ?? "—"} 份 →
          </Link>
          <Link
            to="/dividend"
            className="border border-line px-2.5 py-1 transition-colors hover:border-ink hover:text-ink"
          >
            红利框架 →
          </Link>
        </div>
      </section>

      <div className="grid grid-cols-12 gap-6 max-[900px]:grid-cols-1">
        <section className="col-span-6 border border-line bg-card/60 p-6">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg">韭菜指数</h2>
            {latestDay ? (
              <span className="num text-[12px] text-ink-soft">最近一期 {latestDay.date}</span>
            ) : (
              <Stamp text="待运行" tone="gold" />
            )}
          </div>
          {leek.isLoading ? (
            <div className="mt-4 grid grid-cols-5 gap-2 max-[900px]:grid-cols-3">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-[70px]" />
              ))}
            </div>
          ) : latestDay ? (
            <>
              <div className="mt-4 grid grid-cols-5 gap-2 max-[900px]:grid-cols-3">
                {ORDER.map((key) => {
                  const s = latestDay.scores?.find((x) => x.key === key);
                  return (
                    <div key={key} className="border border-line bg-card px-2 py-2 text-center">
                      <div className="text-[11px] text-ink-soft">{s?.name ?? key}</div>
                      <div className="num text-[20px] font-bold" style={{ color: s?.color }}>
                        {s?.score ?? "—"}
                        <span className="text-[10px] text-ink-soft">°</span>
                      </div>
                    </div>
                  );
                })}
              </div>
              <Link
                to="/leek"
                className="mt-4 inline-block border-b border-accent text-[13px] font-medium text-accent hover:border-b-2"
              >
                查看历史与回放 →
              </Link>
            </>
          ) : (
            <p className="mt-3 text-[13px] leading-6 text-ink-soft">
              每日 15:10 自动生产；也可以在韭菜指数页手动回放 2026-10-29。
            </p>
          )}
        </section>

        <section className="col-span-6 border border-line bg-card/60 p-6">
          <div className="flex items-center justify-between">
            <h2 className="font-display text-lg">最近研报</h2>
            <Link to="/reports" className="text-[12.5px] text-accent hover:underline">
              全部研报 →
            </Link>
          </div>
          {reports.isLoading ? (
            <div className="mt-3 space-y-2">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-7 w-full" />
              ))}
            </div>
          ) : latestReports.length > 0 ? (
            <ul className="mt-3 divide-y divide-line/60">
              {latestReports.map((r) => (
                <li key={r.id} className="flex items-baseline justify-between gap-3 py-2">
                  <Link
                    to={`/reports/${r.id}`}
                    className="min-w-0 text-[13.5px] hover:text-accent"
                  >
                    <span className="font-medium">{r.name}</span>
                    <span className="num ml-2 text-[11.5px] text-ink-soft">{r.code}</span>
                  </Link>
                  <span className="flex shrink-0 items-center gap-2 text-[11.5px] text-ink-soft">
                    <span>{r.market}</span>
                    <span className="num">{r.report_date}</span>
                    {r.rating && (
                      <span className="border border-line px-1.5 py-0.5">{r.rating}</span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="mt-4">
              <EmptyState
                title="研报库待建索引"
                hint="到研报库页点击「刷新索引」，把大土豆历史报告与工坊新产出收进台账。"
              />
            </div>
          )}
        </section>
      </div>

      <section className="mt-6 border border-line bg-card/60 p-6">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-lg">最近研究任务</h2>
          <Link to="/research" className="text-[12.5px] text-accent hover:underline">
            新建研究 →
          </Link>
        </div>
        {jobs.isLoading ? (
          <div className="mt-3 space-y-2">
            {[...Array(3)].map((_, i) => (
              <Skeleton key={i} className="h-7 w-full" />
            ))}
          </div>
        ) : recentJobs.length > 0 ? (
          <ul className="mt-3 divide-y divide-line/60">
            {recentJobs.map((j) => {
              const live = ["queued", "running"].includes(j.status);
              return (
                <li
                  key={j.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-2 text-[13px]"
                >
                  <Link
                    to={`/jobs/${j.id}`}
                    className="flex min-w-0 items-center gap-2.5 hover:text-accent"
                  >
                    <span className="flex shrink-0 items-center gap-1.5">
                      {live && (
                        <span className="relative flex h-1.5 w-1.5">
                          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-gold opacity-60 motion-reduce:animate-none" />
                          <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-gold" />
                        </span>
                      )}
                      <Stamp text={JOB_LABEL[j.status] ?? j.status} tone={JOB_TONE[j.status] ?? "gold"} />
                    </span>
                    <span className="truncate">{j.title ?? j.id}</span>
                  </Link>
                  <span className="num shrink-0 text-[11.5px] text-ink-soft">
                    {(j.created_at ?? "").replace("T", " ").slice(5, 16)}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <div className="mt-4">
            <EmptyState
              title="还没有研究任务"
              hint="从上方搜索框开始，或在个股估值页生成一张 grilling 确认单。"
            />
          </div>
        )}
      </section>
    </div>
  );
}
