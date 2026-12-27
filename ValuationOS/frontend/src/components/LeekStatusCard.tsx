import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { LeekQuality } from "./DataQualityPanel";
import { Badge } from "./ui/Badge";

export type LeekRunBrief = {
  id?: string | null;
  date?: string | null;
  trigger?: string | null;
  status?: string | null;
  stage?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
};

export type LeekScheduler = {
  running: boolean;
  scheduler_running?: boolean;
  running_stage?: string | null;
  running_since?: string | null;
  active_run?: LeekRunBrief | null;
  next_run?: string | null;
  cron?: string | null;
  enabled?: boolean;
  catch_up?: boolean;
  last_auto_run?: LeekRunBrief | null;
  last_manual_run?: LeekRunBrief | null;
  last_report?: {
    date: string;
    status: string;
    quality_present?: boolean;
    critical_ok?: boolean | null;
    quality?: LeekQuality | null;
    created_at?: string | null;
  } | null;
  retry_pending?: boolean;
  retry_at?: string | null;
  retry_date?: string | null;
  last_run?: string | null;
  last_status?: string | null;
  jobs?: Array<{ id: string; next_run: string | null }>;
};

export const LEEK_STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  degraded: "降级完成",
  failed: "失败",
  canceled: "已取消",
  running: "运行中",
  archived: "历史归档",
};

export const LEEK_TRIGGER_CN: Record<string, string> = {
  auto: "自动",
  retry: "自动重试",
  catch_up: "启动补跑",
  manual: "手动",
  backfill: "历史回补",
};

export function fmtDT(iso?: string | null): string {
  return iso ? iso.replace("T", " ").slice(0, 16) : "—";
}

/** 把常见的 5 段 cron 说成人话；无法识别时如实显示 cron。 */
export function cronHuman(cron?: string | null, fallback = "每交易日 15:10"): string {
  const raw = (cron ?? "").trim();
  if (!raw) return `${fallback}（Asia/Shanghai）`;
  const parts = raw.split(/\s+/);
  if (parts.length === 5) {
    const [min, hour, dom, mon, dow] = parts;
    const num = (s: string) => /^\d+$/.test(s);
    if (num(min) && num(hour)) {
      const hm = `${hour.padStart(2, "0")}:${min.padStart(2, "0")}`;
      if (dom === "*" && mon === "*" && /^(1-5|mon-fri)$/i.test(dow)) {
        return `每交易日 ${hm}（Asia/Shanghai）`;
      }
      if (dom === "*" && mon === "*" && dow === "*") {
        return `每日 ${hm}（Asia/Shanghai）`;
      }
    }
  }
  return `cron ${raw}（Asia/Shanghai）`;
}

function runSummary(run?: LeekRunBrief | null): string {
  if (!run) return "无记录";
  const when = fmtDT(run.finished_at ?? run.started_at);
  const status = LEEK_STATUS_CN[run.status ?? ""] ?? run.status ?? "状态未知";
  const trigger = LEEK_TRIGGER_CN[run.trigger ?? ""] ?? run.trigger ?? "";
  return `${when} · ${status}${trigger ? `（${trigger}）` : ""}`;
}

function Field({
  label,
  children,
  tone,
}: {
  label: string;
  children: React.ReactNode;
  tone?: "gold" | "bear" | "soft";
}) {
  const color =
    tone === "gold" ? "text-warning" : tone === "bear" ? "text-success" : tone === "soft" ? "text-ink-soft" : "";
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-ink-soft">{label}</dt>
      <dd className={`mt-0.5 break-words text-[12.5px] leading-5 ${color}`}>{children}</dd>
    </div>
  );
}

function DataTag({
  children,
  tone,
  title,
}: {
  children: React.ReactNode;
  tone?: "gold" | "bear" | "soft";
  title?: string;
}) {
  return (
    <Badge
      tone={tone === "gold" ? "warning" : tone === "bear" ? "success" : "neutral"}
      size="sm"
      title={title}
    >
      {children}
    </Badge>
  );
}

function SourceChips({ quality }: { quality: LeekQuality }) {
  const idx = quality.index_as_of?.per_index ?? {};
  const idxSources = Array.from(
    new Set(
      Object.values(idx)
        .map((v) => v?.source)
        .filter((s): s is string => !!s && s !== "unknown"),
    ),
  );
  const cov = quality.zt_hist_coverage;
  const boards = quality.boards;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-[11px] text-ink-soft">数据源</span>
      {idxSources.length > 0 && (
        <DataTag title="四大指数当日数据来源">指数 {idxSources.join("/")}</DataTag>
      )}
      {quality.breadth && (
        <DataTag
          tone={quality.breadth.ok ? "soft" : "gold"}
          title="涨跌家数统计日；与报告日不一致时不参与打分"
        >
          涨跌家数 {quality.breadth.stat_date ?? "—"}
          {quality.breadth.ok ? "" : "（未更新）"}
        </DataTag>
      )}
      {quality.zt && (
        <DataTag tone={quality.zt.ok ? "soft" : "gold"}>涨停{quality.zt.ok ? "" : "（缺）"}</DataTag>
      )}
      {quality.zb && (
        <DataTag tone={quality.zb.ok ? "soft" : "gold"}>炸板{quality.zb.ok ? "" : "（缺）"}</DataTag>
      )}
      {quality.dt && (
        <DataTag tone={quality.dt.ok ? "soft" : "gold"}>
          跌停{quality.dt.ok ? (quality.dt.tc != null ? ` ${quality.dt.tc}` : "") : "（不可得）"}
        </DataTag>
      )}
      {cov && (
        <DataTag tone={cov.ok ? "soft" : "gold"}>
          涨停历史 {cov.valid ?? 0}/{cov.total ?? 0}
        </DataTag>
      )}
      {boards && (
        <DataTag
          tone={boards.ok ? "soft" : "gold"}
          title={`板块来源 ${boards.source ?? "unknown"} · ${boards.count ?? 0} 个`}
        >
          {boards.source === "ths"
            ? "板块 ths"
            : boards.source === "sina"
              ? "板块 sina（分类较旧）"
              : boards.ok
                ? "板块 ✓"
                : "板块（缺）"}
        </DataTag>
      )}
      {quality.etfs && (
        <DataTag tone={quality.etfs.ok ? "soft" : "gold"}>
          ETF 当日{quality.etfs.ok ? "✓" : "缺"}
        </DataTag>
      )}
      {quality.llm && (
        <DataTag
          tone={quality.llm.error ? "gold" : quality.llm.used ? "bear" : "soft"}
          title={quality.llm.error ?? undefined}
        >
          {quality.llm.used
            ? "LLM 改写"
            : quality.llm.error
              ? "LLM 失败 · 规则稿"
              : "规则稿"}
        </DataTag>
      )}
    </div>
  );
}

/**
 * 韭菜运行与调度状态卡（共享）：
 * - compact：Home 韭菜卡；
 * - full：Leek 顶栏 / Settings。
 * 语义要点：running=是否在运行；调度器存活用 scheduler_running；
 * last_auto_run=null 时显示“无记录”，绝不写成“最近自动运行成功”。
 */
export function LeekStatusCard({ variant = "full" }: { variant?: "full" | "compact" }) {
  const sched = useQuery({
    queryKey: ["leek-scheduler"],
    queryFn: () => api<LeekScheduler>("/system/leek-scheduler"),
    retry: 0,
    refetchInterval: (q) => (q.state.data?.running ? 5000 : 30000),
  });

  const s = sched.data;
  const reportDate = s?.last_report?.date ?? null;
  const dayDetail = useQuery({
    queryKey: ["leek-day", reportDate],
    queryFn: () =>
      api<{ quality?: LeekQuality | null; degraded?: string[]; quality_present?: boolean }>(
        `/leek/days/${reportDate}`,
      ),
    enabled: variant === "full" && !!reportDate,
    retry: 0,
    staleTime: 60000,
  });

  const quality = (dayDetail.data?.quality ?? s?.last_report?.quality ?? null) as LeekQuality | null;
  const degraded = dayDetail.data?.degraded ?? [];
  const schedulerRunning = !!s?.scheduler_running;
  const running = !!s?.running;
  const runningStage = s?.running_stage ?? s?.active_run?.stage ?? null;
  const schedulerError = sched.isError;

  if (variant === "compact") {
    return (
      <div className="mt-4 border-t border-line/60 pt-3 text-[12px] leading-6 text-ink-soft">
        {schedulerError ? (
          <div className="text-gold">调度状态不可用（请确认后端在线）。</div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="flex items-center gap-1.5">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${schedulerRunning ? "bg-success" : "bg-danger"}`}
                />
                自动 · {cronHuman(s?.cron)}
              </span>
              {running ? (
                <span className="flex items-center gap-1.5 text-gold">
                  <span className="relative flex h-1.5 w-1.5">
                    <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-gold" />
                  </span>
                  正在运行{runningStage ? `（${runningStage}）` : ""}
                </span>
              ) : (
                <span>
                  下次 <span className="num">{fmtDT(s?.next_run)}</span>
                  {s?.retry_pending ? (
                    <span className="ml-2 text-gold">自动重试待执行 {fmtDT(s.retry_at)}</span>
                  ) : null}
                </span>
              )}
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                上次自动：
                {s?.last_auto_run ? (
                  runSummary(s.last_auto_run)
                ) : (
                  <span className="text-ink-soft">无记录（运行台账自 12-09 启用）</span>
                )}
              </span>
              <span>
                最近报告：
                {s?.last_report ? (
                  <span>
                    <span className="num">{s.last_report.date}</span> ·{" "}
                    {LEEK_STATUS_CN[s.last_report.status] ?? s.last_report.status}
                  </span>
                ) : (
                  "—"
                )}
              </span>
            </div>
          </>
        )}
      </div>
    );
  }

  return (
    <section className="border border-panel-line bg-panel p-5" aria-label="韭菜运行与调度">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-[15px]">运行与调度</h2>
        <div className="flex flex-wrap items-center gap-3 text-[12px]">
          <span className="flex items-center gap-1.5 text-ink-soft">
            <span
              className={`h-1.5 w-1.5 rounded-full ${schedulerRunning ? "bg-success" : "bg-danger"}`}
              title={schedulerRunning ? "APScheduler 正在本进程运行" : "APScheduler 未运行"}
            />
            {schedulerError
              ? "调度状态不可用"
              : s
                ? schedulerRunning
                  ? "调度器在线"
                  : "调度器未在线"
                : "加载中…"}
          </span>
          {running && (
            <span className="flex items-center gap-1.5 text-gold">
              <span className="relative flex h-1.5 w-1.5">
                <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-gold" />
              </span>
              正在运行{runningStage ? ` · ${runningStage}` : ""}
            </span>
          )}
        </div>
      </div>

      {schedulerError && (
        <p className="mt-2 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] text-danger">
          调度状态不可用（请确认后端已重启并加载新接口）。
        </p>
      )}

      <dl className="mt-3 grid gap-x-6 gap-y-2.5 min-[900px]:grid-cols-3 max-[900px]:grid-cols-1">
        <Field label="自动运行">{cronHuman(s?.cron)}</Field>
        <Field label="下次运行">
          <span className="num">{fmtDT(s?.next_run)}</span>
        </Field>
        <Field label="调度器" tone={schedulerRunning ? "bear" : "gold"}>
          {s ? (schedulerRunning ? "在线" : "未在线") : "—"}
        </Field>
        <Field label="上次自动运行" tone={s?.last_auto_run ? undefined : "soft"}>
          {s?.last_auto_run ? (
            runSummary(s.last_auto_run)
          ) : (
            <span>无记录（运行台账自 12-09 启用）</span>
          )}
        </Field>
        <Field label="上次手动运行" tone={s?.last_manual_run ? undefined : "soft"}>
          {s?.last_manual_run ? runSummary(s.last_manual_run) : "无记录"}
        </Field>
        <Field label="最近报告">
          {s?.last_report ? (
            <>
              <span className="num">{s.last_report.date}</span> ·{" "}
              {LEEK_STATUS_CN[s.last_report.status] ?? s.last_report.status}
              {s.last_report.quality_present === false ? (
                <span className="text-ink-soft"> · 数据质量未记录</span>
              ) : null}
            </>
          ) : (
            "无"
          )}
        </Field>
        <Field label="正在运行" tone={running ? "gold" : "soft"}>
          {running
            ? `${runningStage ?? "…"} · 开始于 ${fmtDT(s?.running_since)}`
            : "未在运行"}
        </Field>
        <Field label="自动重试" tone={s?.retry_pending ? "gold" : "soft"}>
          {s?.retry_pending ? `待执行 · ${fmtDT(s?.retry_at)}` : "无"}
        </Field>
        <Field label="启动补跑" tone={s?.catch_up ? "bear" : "soft"}>
          {s ? (s.catch_up ? "开启" : "关闭") : "—"}
        </Field>
      </dl>

      {quality && <SourceChips quality={quality} />}
      {degraded.length > 0 && (
        <p className="mt-2 text-[11.5px] leading-5 text-gold">
          降级/缺口说明 {degraded.length} 条：{degraded[0]}
          {degraded.length > 1 ? " …" : ""}
          <span className="text-ink-soft">（详见报告“数据完整性”与降级清单）</span>
        </p>
      )}

      <p className="mt-3 border-t border-line/60 pt-2 text-[11.5px] leading-5 text-ink-soft">
        调度设置后续版本提供；当前修改需改配置并重启后端。
      </p>
    </section>
  );
}
