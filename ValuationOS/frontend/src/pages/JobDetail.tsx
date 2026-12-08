import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { Stamp } from "../components/Stamp";
import { api } from "../lib/api";

type JobEvent = {
  seq: number;
  ts: string;
  kind: string;
  summary: string;
  payload?: Record<string, unknown>;
};
type Artifact = { name: string; kind: string; size: number };
type Job = {
  id: string;
  status: string;
  title: string | null;
  error: string | null;
  output_dir: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  usage?: string | null;
  artifacts: Artifact[];
};

const STATUS_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "研究中",
  succeeded: "已完成",
  partial: "部分完成",
  failed: "失败",
  canceled: "已取消",
};
const STATUS_TONE: Record<string, "accent" | "gold" | "bear" | "bull"> = {
  queued: "accent",
  running: "gold",
  succeeded: "bear",
  partial: "gold",
  failed: "bull",
  canceled: "bull",
};

const KIND_ICON: Record<string, string> = {
  status: "⚙️",
  init: "🚀",
  text: "📝",
  tool_call: "🛠",
  tool_result: "↩️",
  result: "✅",
  error: "❌",
  stderr: "⚠️",
  raw: "·",
};
const ART_ICON: Record<string, string> = {
  md: "📄",
  xlsx: "📊",
  pdf: "📕",
  png: "🖼",
  svg: "🖼",
  html: "🌐",
  json: "⧉",
  other: "·",
};

const FILTERS = [
  { id: "all", label: "全部", match: (_k: string) => true },
  { id: "tool", label: "工具", match: (k: string) => k === "tool_call" || k === "tool_result" },
  { id: "text", label: "文本", match: (k: string) => k === "text" || k === "raw" },
  {
    id: "state",
    label: "状态",
    match: (k: string) => k === "status" || k === "init" || k === "result",
  },
  { id: "err", label: "错误", match: (k: string) => k === "error" || k === "stderr" },
];

function fmtDuration(fromIso?: string | null, toIso?: string | null, now?: number): string {
  if (!fromIso) return "—";
  const start = new Date(fromIso).getTime();
  const end = toIso ? new Date(toIso).getTime() : now ?? Date.now();
  const s = Math.max(0, Math.floor((end - start) / 1000));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h} 时 ${m} 分`;
  if (m > 0) return `${m} 分 ${sec} 秒`;
  return `${sec} 秒`;
}

export default function JobDetail() {
  const { id } = useParams();
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [filter, setFilter] = useState<string>("all");
  const [follow, setFollow] = useState(true);
  const [now, setNow] = useState(Date.now());
  const boxRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () => api<Job>(`/research/jobs/${id}`),
    refetchInterval: 5000,
    retry: 0,
    enabled: Boolean(id),
  });

  useEffect(() => {
    if (!id) return;
    setEvents([]);
    const es = new EventSource(`/api/research/jobs/${id}/events`);
    es.onmessage = (ev) => {
      try {
        const e = JSON.parse(ev.data) as JobEvent;
        setEvents((prev) => [...prev.slice(-499), e]);
      } catch {
        /* ignore malformed */
      }
    };
    es.addEventListener("done", () => es.close());
    es.onerror = () => es.close();
    return () => es.close();
  }, [id]);

  const status = job.data?.status ?? "queued";
  const running = ["queued", "running"].includes(status);

  // 运行中每秒走表
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [running]);

  // 跟随最新事件；用户上滚时自动暂停
  useEffect(() => {
    if (follow) bottomRef.current?.scrollIntoView({ block: "end" });
  }, [events.length, follow]);

  function onScroll() {
    const el = boxRef.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    setFollow(atBottom);
  }

  const cancel = useMutation({
    mutationFn: () => api(`/research/jobs/${id}/cancel`, { method: "POST" }),
  });

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const f of FILTERS) c[f.id] = events.filter((e) => f.match(e.kind)).length;
    return c;
  }, [events]);

  const shown = useMemo(() => {
    const f = FILTERS.find((x) => x.id === filter) ?? FILTERS[0];
    return events.filter((e) => f.match(e.kind));
  }, [events, filter]);

  const usage = useMemo(() => {
    if (!job.data?.usage) return null;
    try {
      const u = JSON.parse(job.data.usage) as Record<string, unknown>;
      const cost = typeof u.total_cost_usd === "number" ? `$${u.total_cost_usd.toFixed(4)}` : null;
      const turns = typeof u.num_turns === "number" ? `${u.num_turns} 轮` : null;
      const parts = [cost, turns].filter(Boolean);
      return parts.length ? parts.join(" · ") : null;
    } catch {
      return null;
    }
  }, [job.data?.usage]);

  return (
    <div>
      <PageHeader
        seal="程"
        title="研究进度"
        sub={job.data?.title ?? `任务 ${id}`}
        right={
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-2">
              {running && (
                <span className="relative flex h-2 w-2">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-gold opacity-60 motion-reduce:animate-none" />
                  <span className="relative inline-flex h-2 w-2 rounded-full bg-gold" />
                </span>
              )}
              <Stamp text={STATUS_LABEL[status] ?? status} tone={STATUS_TONE[status] ?? "gold"} />
            </span>
            {running && (
              <button
                onClick={() => cancel.mutate()}
                className="border border-bull px-3 py-1 text-[12px] text-bull transition-colors hover:bg-bull hover:text-paper"
              >
                取消任务
              </button>
            )}
            <Link to="/reports" className="text-[12.5px] text-accent hover:underline">
              研报库 →
            </Link>
          </div>
        }
      />

      {job.isError && (
        <p className="mb-4 border border-bull/40 bg-bull/5 px-3 py-2 text-[13px] text-bull">
          任务不存在：{String(job.error)}
        </p>
      )}

      {job.data && (
        <div className="mb-5 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12.5px] text-ink-soft">
          <span className="num">创建 {job.data.created_at}</span>
          {job.data.started_at && (
            <span className="num" aria-live={running ? "off" : undefined}>
              已运行 {fmtDuration(job.data.started_at, job.data.finished_at, now)}
            </span>
          )}
          {job.data.finished_at && <span className="num">结束 {job.data.finished_at}</span>}
          {usage && <span className="num">本次消耗 {usage}</span>}
          {job.data.error && <span className="text-bull">错误：{job.data.error}</span>}
        </div>
      )}

      <div className="mb-6 border border-line bg-card/70">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2 text-[12.5px] text-ink-soft">
          <div className="flex flex-wrap items-center gap-1.5">
            {FILTERS.map((f) => (
              <button
                key={f.id}
                onClick={() => setFilter(f.id)}
                className={`border px-2.5 py-0.5 text-[11.5px] transition-colors ${
                  filter === f.id
                    ? "border-ink bg-ink text-paper"
                    : "border-line hover:border-ink hover:text-ink"
                }`}
              >
                {f.label}
                <span
                  className={`num ml-1 ${
                    filter === f.id ? "text-paper/60" : "text-ink-soft/70"
                  }`}
                >
                  {counts[f.id]}
                </span>
              </button>
            ))}
          </div>
          <span className="num">{shown.length} 条事件</span>
        </div>
        <div className="relative">
          <div
            ref={boxRef}
            onScroll={onScroll}
            className="h-[56vh] overflow-y-auto px-4 py-3 font-mono text-[12.5px] leading-6"
          >
            {shown.length === 0 && (
              <p className="text-ink-soft">{running ? "等待第一条事件…" : "该筛选下暂无事件"}</p>
            )}
            {shown.map((e, i) => (
              <div
                key={`${e.seq}-${i}`}
                className={`border-b border-line/40 py-1 ${
                  e.kind === "error" ? "text-bull" : ""
                }`}
              >
                <span className="mr-2 text-ink-soft/60">{e.ts?.slice(11)}</span>
                <span className="mr-2">{KIND_ICON[e.kind] ?? "·"}</span>
                <span
                  className={
                    e.kind === "result"
                      ? "font-medium text-bear"
                      : e.kind === "tool_call"
                        ? "text-accent"
                        : ""
                  }
                >
                  {e.summary || e.kind}
                </span>
              </div>
            ))}
            <div ref={bottomRef} />
          </div>
          {!follow && (
            <button
              onClick={() => {
                setFollow(true);
                bottomRef.current?.scrollIntoView({ block: "end" });
              }}
              className="absolute bottom-3 right-4 border border-gold bg-note px-3 py-1 text-[12px] text-gold transition-colors hover:bg-gold hover:text-paper"
            >
              回到最新 ↓
            </button>
          )}
        </div>
      </div>

      {job.data && job.data.artifacts.length > 0 && (
        <section className="border border-line bg-card/60 p-5">
          <h2 className="font-display text-[15px]">产物清单（已落库 06_估值系统）</h2>
          <ul className="mt-3 divide-y divide-line/60 text-[13px]">
            {job.data.artifacts.map((a) => (
              <li key={a.name} className="flex items-baseline justify-between gap-3 py-1.5">
                <a
                  href={`/api/research/jobs/${id}/files/${encodeURIComponent(a.name)}`}
                  target="_blank"
                  rel="noreferrer"
                  className="break-all text-accent hover:underline"
                >
                  <span className="mr-1.5">{ART_ICON[a.kind] ?? "·"}</span>
                  {a.name}
                </a>
                <span className="num shrink-0 whitespace-nowrap text-ink-soft">
                  {Math.round(a.size / 1024)}K
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[12.5px] text-ink-soft">
            已自动刷新研报库索引；前往{" "}
            <Link to="/reports" className="text-accent hover:underline">
              研报库
            </Link>{" "}
            阅读结构化报告。
          </p>
        </section>
      )}
    </div>
  );
}
