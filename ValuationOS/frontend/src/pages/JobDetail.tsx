import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { Stamp } from "../components/Stamp";
import { Badge } from "../components/ui/Badge";
import { api } from "../lib/api";
import { AuditBadge, type ResearchAudit } from "../components/ResearchAudit";
import { IndependentBadge } from "../components/IndependentReview";
import { bankJobStatusLabel, type BankReportResult } from "../lib/bank";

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
  type?: string;
  status: string;
  title: string | null;
  error: string | null;
  output_dir: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  usage?: string | null;
  params?: {
    mode?: string;
    deliverables?: string[];
    workdir?: string;
    out_dir?: string;
    template?: string;
    market?: string;
    code?: string;
    company?: string;
    [k: string]: unknown;
  };
  artifacts: Artifact[];
  delivery?: { complete: boolean; checks: { label: string; file: string | null; error: string | null }[] };
  audit?: ResearchAudit;
  report_id?: string;
  /** 银行深度报告（type=bank_research）的结果摘要；Buffett 任务为 null/缺省。 */
  bank_result?: BankReportResult | null;
  /** 运行中初稿 MD 首次出现的时间与文件（后端 report_ready.* 提供）。 */
  report_ready_at?: string | null;
  report_ready_files?: Artifact[];
};

const STATUS_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "研究中",
  succeeded: "已完成",
  partial: "部分完成",
  paused: "额度中断",
  failed: "失败",
  canceled: "已取消",
};
const STATUS_TONE: Record<string, "accent" | "gold" | "bear" | "bull"> = {
  queued: "accent",
  running: "gold",
  succeeded: "bear",
  partial: "gold",
  paused: "gold",
  failed: "bull",
  canceled: "bull",
};
const RESUMABLE = new Set(["paused", "failed", "canceled", "partial"]);

const KIND_ICON: Record<string, string> = {
  status: "⚙️",
  init: "🚀",
  text: "📝",
  tool_call: "🛠",
  tool_result: "↩️",
  result: "✅",
  report_ready: "📄",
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
    match: (k: string) =>
      k === "status" || k === "init" || k === "result" || k === "report_ready",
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
  const qc = useQueryClient();
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [filter, setFilter] = useState<string>("all");
  const [follow, setFollow] = useState(true);
  const [now, setNow] = useState(Date.now());
  const [generation, setGeneration] = useState(0);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () => api<Job>(`/research/jobs/${id}`),
    refetchInterval: (query) => !query.state.data || ["running", "queued"].includes(query.state.data.status) ? 5000 : false,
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
  }, [id, generation]);

  const status = job.data?.status ?? "queued";
  const running = ["queued", "running"].includes(status);

  // 初稿早见：后端 report_ready_files 为准；标记缺失时退回实时产物中的 MD（任务未结束时）。
  const liveMd = useMemo(
    () => job.data?.artifacts.filter((a) => a.kind === "md") ?? [],
    [job.data?.artifacts],
  );
  const draftFiles = job.data?.report_ready_files?.length
    ? job.data.report_ready_files
    : running
      ? liveMd
      : [];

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

  const resume = useMutation({
    mutationFn: () => api(`/research/jobs/${id}/resume`, { method: "POST" }),
    onSuccess: () => {
      setEvents([]);
      setGeneration((g) => g + 1);
      qc.invalidateQueries({ queryKey: ["job", id] });
      qc.invalidateQueries({ queryKey: ["research-jobs-home"] });
    },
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

  // 发布前核验闸门：后端把 blocked/实质 review 记为 partial 并在 error 写明原因。
  const isBankJob =
    job.data?.type === "bank_research" || job.data?.params?.template === "bank";
  const gateError =
    !isBankJob && !running && job.data && job.data.status !== "succeeded"
      ? (job.data.error ?? "")
      : "";
  const gateKind = gateError.includes("核验阻断") ? "核验阻断" : gateError.includes("待复核") ? "待复核" : null;

  // 银行深度任务（bank_research）：不走巴菲特交付/审计/研报库；最小兼容展示 bank_result 与错误。
  const bankResult = job.data?.bank_result ?? null;
  const bankChecker = bankResult?.checker ?? null;
  const bankSheets = Array.isArray(bankResult?.sheets) ? bankResult.sheets : [];
  const bankProblems = Array.isArray(bankChecker?.problems) ? bankChecker.problems : [];
  const bankCheckerOk = bankChecker?.ok ?? bankChecker?.rc === 0;
  const bankCheckerLabel = bankChecker?.status ?? (bankChecker ? (bankCheckerOk ? "PASS" : "FAIL") : "—");
  const bankDetailHref =
    typeof job.data?.params?.market === "string" && typeof job.data?.params?.code === "string"
      ? `/banks/${job.data.params.market}/${job.data.params.code}`
      : null;

  return (
    <div>
      <PageHeader
        seal="程"
        title="研究进度"
        sub={job.data?.title ?? `任务 ${id}`}
        right={
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-2">
              {running && <span aria-hidden className="h-2 w-2 rounded-full bg-gold" />}
              <Stamp text={STATUS_LABEL[status] ?? status} tone={STATUS_TONE[status] ?? "gold"} />
              {running && draftFiles.length > 0 && (
                <Badge tone="warning" size="sm" title="文字报告初稿已写入交付目录">
                  初稿已交付
                </Badge>
              )}
            </span>
            {running && (
              <button
                onClick={() => cancel.mutate()}
                className="border border-bull px-3 py-1 text-[12px] text-bull transition-colors hover:bg-bull hover:text-paper"
              >
                取消任务
              </button>
            )}
            {!isBankJob && RESUMABLE.has(status) && (
              <button
                onClick={() => resume.mutate()}
                disabled={resume.isPending}
                className="btn btn-outline border-gold/60 px-3 py-1 text-[12px] text-gold hover:border-gold hover:bg-gold hover:text-paper"
                title="沿用同一会话继续完成剩余交付物"
              >
                {resume.isPending ? "启动中…" : "继续研究"}
              </button>
            )}
            {isBankJob && bankDetailHref ? (
              <Link
                to={bankDetailHref}
                className="text-[12.5px] text-accent hover:underline"
                data-job-bank-link
              >
                查看银行估值 →
              </Link>
            ) : (
              <Link to="/reports" className="text-[12.5px] text-accent hover:underline">
                研报库 →
              </Link>
            )}
          </div>
        }
      />

      {job.isError && (
        <p className="mb-4 border border-bull/40 bg-bull/5 px-3 py-2 text-[13px] text-bull">
          任务不存在：{String(job.error)}
        </p>
      )}

      {job.data && (
        <div className="mb-5 border border-line bg-note/50 px-4 py-3 text-[12px] leading-6 text-ink-soft">
          <div>
            <b className="text-ink">运行位置：</b>
            研究任务以本机后台进程运行（无独立窗口），实时事件来自 events.jsonl（本页进度）。
            CC Haha 中不会出现研究会话。
          </div>
          <div className="num mt-1 break-all">
            <b className="text-ink">工作目录：</b>
            {job.data.params?.workdir ?? "—"}
          </div>
        </div>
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
          {!running && job.data.report_ready_at && (
            <span className="num" title="运行期间检测到文字报告初稿的时间">
              文字报告初稿 {job.data.report_ready_at} 交付
            </span>
          )}
          <span>
            {isBankJob
              ? "银行深度报告 · 11 表 Excel"
              : job.data.params?.mode === "quick"
                ? "快速模式"
                : "完整模式"}
          </span>
          {usage && <span className="num">本次消耗 {usage}</span>}
          {job.data.error && <span className="text-bull">错误：{job.data.error}</span>}
        </div>
      )}

      {isBankJob && !running && job.data && job.data.status !== "succeeded" && (
        <section
          role="alert"
          data-job-bank-failure={job.data.status}
          className={`mb-5 border px-4 py-3 text-[12.5px] leading-6 ${
            job.data.status === "partial"
              ? "border-gold/60 bg-note/60 text-gold"
              : "border-bull/50 bg-bull/5 text-bull"
          }`}
        >
          <b>
            {job.data.status === "partial"
              ? "部分完成（checker 未通过）"
              : job.data.status === "failed"
                ? "生成失败"
                : bankJobStatusLabel(job.data.status)}
          </b>
          ：
          <span className="break-words">
            {job.data.error || bankResult?.error || "银行深度任务未成功完成（详见事件流）。"}
          </span>
        </section>
      )}

      {isBankJob && bankResult && (
        <section
          data-job-bank-result
          className="mb-5 rounded-[var(--radius-panel)] border border-line bg-card p-4 text-[13px]"
        >
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-semibold">银行 11 表 Excel 核验</h2>
            <Badge tone={bankCheckerOk ? "success" : "warning"} size="sm">
              checker {bankCheckerLabel}
            </Badge>
            <span className="num text-[12px] text-ink-soft">
              工作表 {bankSheets.length} 张
            </span>
            {bankChecker && (
              <span className="num text-[12px] text-ink-soft">
                公式 {bankChecker.formula_count ?? "—"} · 图表 {bankChecker.chart_count ?? "—"}
              </span>
            )}
            {bankResult.xlsx && (
              <a
                href={`/api/research/jobs/${job.data?.id}/files/${encodeURIComponent(bankResult.xlsx)}`}
                target="_blank"
                rel="noreferrer"
                className="ml-auto break-all text-[12px] text-accent hover:underline"
              >
                下载 Excel：{bankResult.xlsx}
              </a>
            )}
          </div>
          {bankSheets.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {bankSheets.map((s) => (
                <span
                  key={s}
                  className="rounded-[var(--radius-chip)] border border-line bg-paper-deep/50 px-1.5 py-0.5 text-[11px] text-ink-soft"
                >
                  {s}
                </span>
              ))}
            </div>
          )}
          {bankProblems.length > 0 && (
            <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[12px] leading-5 text-warning">
              {bankProblems.slice(0, 5).map((p, i) => (
                <li key={i} className="break-words">
                  {String(p)}
                </li>
              ))}
            </ul>
          )}
          {bankResult.error && (
            <p className="mt-2 break-words text-[12px] leading-5 text-warning">
              结果说明：{bankResult.error}
            </p>
          )}
        </section>
      )}

      {gateKind && (
        <section
          className={`mb-5 border px-4 py-3 text-[12.5px] leading-6 ${
            gateKind === "核验阻断"
              ? "border-bull/50 bg-bull/5 text-bull"
              : "border-gold/60 bg-note/60 text-gold"
          }`}
          role="alert"
          data-audit-gate={gateKind}
        >
          <b>{gateKind}</b>：研究产物未通过发布前本地核验，任务未计为普通完成（可修正后继续研究或重新研究）。
          <span className="ml-1 break-words">{gateError}</span>
        </section>
      )}

      {job.data?.delivery && !running && (
        <section className="mb-5 rounded-[var(--radius-panel)] border border-line bg-card p-4 text-[13px]">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="font-semibold">交付验收</h2>
            <Badge tone={job.data.delivery.complete ? "success" : "warning"}>
              {job.data.delivery.complete ? "文件齐备" : "交付待补齐"}
            </Badge>
            <AuditBadge audit={job.data.audit} />
            {(job.data.audit?.structured || job.data.audit?.independent_review) &&
              <IndependentBadge review={job.data.audit.independent_review} />}
            {job.data.report_id && <Link className="ml-auto text-accent hover:underline" to={`/reports/${job.data.report_id}`}>查看研报与核验明细 →</Link>}
          </div>
          <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[12px]">
            {job.data.delivery.checks.map(c => <li key={c.label} title={c.file ?? undefined} className={c.error ? "text-danger" : "text-ink-soft"}>
              {c.error ? "×" : "✓"} {c.label} {c.error}
            </li>)}
          </ul>
          <p className="mt-2 text-[12px] text-ink-soft">{job.data.audit?.issues[0]?.message ?? "文件结构检查与研究数据核验分别记录。PDF 仅检查文件头尾。"}</p>
          {job.data.audit?.independent_review && <p className="mt-2 text-[12px] leading-5 [overflow-wrap:anywhere]">
            {job.data.audit.independent_review.summary}
          </p>}
        </section>
      )}

      {job.data && running && draftFiles.length > 0 && (
        <div className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-2 border border-gold/50 bg-note/60 px-4 py-3 text-[12.5px] leading-6 text-ink-soft">
          <Badge tone="warning" title="运行中检测到文字报告初稿">
            文字报告已交付（初稿）
          </Badge>
          <span className="num">
            {job.data.report_ready_at
              ? `初稿于 ${job.data.report_ready_at} 写入交付目录`
              : "初稿已写入交付目录"}
            {job.data.started_at && job.data.report_ready_at
              ? `（任务开始后 ${fmtDuration(job.data.started_at, job.data.report_ready_at)}）`
              : ""}
          </span>
          {draftFiles.map((f) => (
            <a
              key={f.name}
              href={`/api/research/jobs/${id}/files/${encodeURIComponent(f.name)}`}
              target="_blank"
              rel="noreferrer"
              className="break-all text-accent hover:underline"
            >
              {ART_ICON.md} 打开初稿：{f.name}
            </a>
          ))}
          <span>任务仍在运行，后续数字可能修订；以最终产物为准。</span>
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
          <h2 className="font-display text-[15px]">产物清单（已落库 vault/research）</h2>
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
            {isBankJob ? (
              <>
                银行深度报告不进入研报库索引；可在{" "}
                {bankDetailHref ? (
                  <Link to={bankDetailHref} className="text-accent hover:underline">
                    银行估值页
                  </Link>
                ) : (
                  "银行估值页"
                )}{" "}
                查看该标的估值与最近深度报告。
              </>
            ) : (
              <>
                已自动刷新研报库索引；前往{" "}
                <Link to="/reports" className="text-accent hover:underline">
                  研报库
                </Link>{" "}
                阅读结构化报告。
              </>
            )}
          </p>
        </section>
      )}
    </div>
  );
}
