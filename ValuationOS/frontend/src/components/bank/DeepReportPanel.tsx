import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiErrorMessage } from "../../lib/api";
import {
  bankJobStatusLabel,
  createDeepReport,
  fetchDeepReports,
  fetchResearchJob,
  fmtDateTime,
  isResearchJobTerminal,
  researchJobFileUrl,
  type BankDeepReportItem,
  type BankReportResult,
  type ResearchJob,
  type ResearchJobArtifact,
} from "../../lib/bank";
import { Badge, type BadgeTone } from "../ui/Badge";
import { Icon } from "../ui/Icon";
import { Panel } from "../ui/Panel";
import { InlineNotice } from "./common";

/**
 * 银行 11 表 Excel 深度报告入口（个股估值卡内）：
 * - 按钮 → 页内确认对话框（写明 11 表 / 输出目录不覆盖 / 约 10 分钟 / AI 供应商预检）→ 确认后才
 *   POST /api/banks/{market}/{code}/deep-report {confirm:true}；未确认不发请求；
 * - 202 → 任务态：每 5 秒轮询 GET /api/research/jobs/{job_id}，终态停止；展示状态徽标 / 错误 /
 *   bank_result（sheet 数、checker 摘要、problems）与产物链接（xlsx / summary.md，走 files 路由）；
 * - 400 / 409 / 503 → 可读错误提示（不白屏）；
 * - 最近深度报告列表（GET .../deep-reports），对最近 1–2 条终态任务取详情补产物链接。
 */

const EMPTY_ITEMS: BankDeepReportItem[] = [];

const DEEP_REPORT_TABLES = [
  "一图流",
  "投资者画像",
  "投资结论",
  "估值系统",
  "估值敏感性",
  "股息估值",
  "财务十年",
  "资产质量",
  "同业比较",
  "巴菲特框架",
  "数据与来源",
];

function todayIso(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function jobStatusTone(status: string | null | undefined): BadgeTone {
  if (status === "succeeded") return "success";
  if (status === "failed") return "danger";
  if (status === "partial" || status === "running" || status === "queued" || status === "paused") {
    return "warning";
  }
  return "neutral";
}

function artifactOf(job: ResearchJob | undefined, kind: string): ResearchJobArtifact | undefined {
  return job?.artifacts?.find((a) => a.kind === kind);
}

function xlsxNameOf(job: ResearchJob | undefined): string | null {
  if (!job) return null;
  const byKind = artifactOf(job, "xlsx");
  if (byKind) return byKind.name;
  const bySuffix = job.artifacts?.find((a) => a.name.toLowerCase().endsWith(".xlsx"));
  return bySuffix?.name ?? job.bank_result?.xlsx ?? null;
}

function mdNameOf(job: ResearchJob | undefined): string | null {
  if (!job) return null;
  const byKind = artifactOf(job, "md");
  if (byKind) return byKind.name;
  const bySuffix = job.artifacts?.find((a) => a.name.toLowerCase().endsWith(".md"));
  return bySuffix?.name ?? null;
}

function ArtifactLinks({
  job,
  variant,
}: {
  job: ResearchJob;
  variant: "active" | "history";
}) {
  const xlsx = xlsxNameOf(job);
  const md = mdNameOf(job);
  if (!xlsx && !md) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[12px]">
      {xlsx && (
        <a
          href={researchJobFileUrl(job.id, xlsx)}
          target="_blank"
          rel="noreferrer"
          data-bank-deep-xlsx={variant === "active" ? xlsx : undefined}
          data-bank-deep-history-xlsx={variant === "history" ? xlsx : undefined}
          className="inline-flex items-center gap-1 break-all text-accent hover:underline"
          title="在新窗口下载 11 表 Excel 深度报告"
        >
          <Icon name="folder" size={13} />
          下载 Excel：{xlsx}
        </a>
      )}
      {md && (
        <a
          href={researchJobFileUrl(job.id, md)}
          target="_blank"
          rel="noreferrer"
          data-bank-deep-md={variant === "active" ? md : undefined}
          data-bank-deep-history-md={variant === "history" ? md : undefined}
          className="inline-flex items-center gap-1 text-accent hover:underline"
          title="在新窗口查看 summary.md"
        >
          <Icon name="book" size={13} />
          summary.md
        </a>
      )}
    </div>
  );
}

/** 是否有可展示的 bank_result 摘要（取消/失败任务可能只有空壳 _result.json：sheets=[]、checker=null）。 */
function hasResultSummary(result: BankReportResult | null | undefined): result is BankReportResult {
  if (!result) return false;
  return (Array.isArray(result.sheets) && result.sheets.length > 0) || !!result.checker;
}

function BankResultSummary({ result }: { result: BankReportResult }) {
  const checker = result.checker;
  const sheets = Array.isArray(result.sheets) ? result.sheets : [];
  const problems = Array.isArray(checker?.problems) ? checker?.problems ?? [] : [];
  const ok = checker?.ok ?? checker?.rc === 0;
  const checkerLabel = checker?.status ?? (ok ? "PASS" : "FAIL");
  const cachedErrors = Array.isArray(checker?.cached_formula_errors)
    ? checker?.cached_formula_errors ?? []
    : [];
  return (
    <div className="mt-2 space-y-1.5 text-[12px] leading-5" data-bank-result>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span>
          工作表 <b className="num">{sheets.length}</b> 张
          {sheets.length === DEEP_REPORT_TABLES.length ? "（完整版 11 表）" : ""}
        </span>
        {checker && (
          <>
            <span>
              公式 <b className="num">{checker.formula_count ?? "—"}</b>
            </span>
            <span>
              图表 <b className="num">{checker.chart_count ?? "—"}</b>
            </span>
            <span
              className="inline-flex items-center gap-1"
              data-bank-checker-status={checkerLabel}
            >
              checker：
              <Badge tone={ok ? "success" : "warning"} size="sm">
                {checkerLabel}
              </Badge>
            </span>
          </>
        )}
      </div>
      {sheets.length > 0 && (
        <div className="flex flex-wrap gap-1" data-bank-sheets>
          {sheets.map((s) => (
            <span
              key={s}
              className="rounded-[var(--radius-chip)] border border-line bg-paper-deep/50 px-1.5 py-0.5 text-[11px] text-ink-soft"
            >
              {s}
            </span>
          ))}
        </div>
      )}
      {!checker && (
        <p className="text-[11.5px] text-ink-soft">
          未包含 checker 结果（可能为旧任务或 _result.json 未写入）。
        </p>
      )}
      {problems.length > 0 && (
        <div
          className="rounded-[var(--radius-control)] border border-warning/45 bg-warning/5 px-2.5 py-1.5 text-[11.5px] leading-5 text-ink-soft"
          data-bank-checker-problems
        >
          <b className="text-ink">checker 问题（{problems.length}）</b>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {problems.slice(0, 5).map((p, i) => (
              <li key={i} className="break-words">
                {String(p)}
              </li>
            ))}
          </ul>
        </div>
      )}
      {cachedErrors.length > 0 && (
        <p className="text-[11.5px] text-warning">
          缓存公式错误 {cachedErrors.length} 处（可重新打开 Excel 触发重算）。
        </p>
      )}
    </div>
  );
}

function HistoryRow({
  item,
  detailEnabled,
  onOpenJob,
}: {
  item: BankDeepReportItem;
  detailEnabled: boolean;
  onOpenJob: (jobId: string) => void;
}) {
  const terminal = isResearchJobTerminal(item.status);
  const detailQ = useQuery({
    queryKey: ["bank-deep-report-job", item.job_id],
    queryFn: () => fetchResearchJob(item.job_id),
    enabled: detailEnabled,
    retry: 0,
    staleTime: 30_000,
  });
  const detail = detailQ.data;
  return (
    <li
      data-bank-deep-report-item={item.job_id}
      data-status={item.status}
      className="min-w-0 rounded-[var(--radius-control)] border border-line bg-card/50 px-3 py-2.5"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Badge tone={jobStatusTone(item.status)} size="sm">
              {bankJobStatusLabel(item.status)}
            </Badge>
            <span className="break-words text-[12.5px] font-medium">
              {item.title || `银行深度报告 ${item.job_id}`}
            </span>
          </div>
          <div className="num mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink-soft">
            <span>{item.job_id}</span>
            <span>创建 {fmtDateTime(item.created_at)}</span>
            {item.finished_at && <span>完成 {fmtDateTime(item.finished_at)}</span>}
          </div>
          {item.error && (
            <p className="mt-1 break-words text-[11.5px] leading-5 text-warning">
              {item.status === "partial" ? "checker 未通过：" : "错误："}
              {item.error}
            </p>
          )}
          {detailQ.isLoading && detailEnabled && (
            <p className="mt-1 text-[11px] text-ink-soft">读取产物清单…</p>
          )}
          {detailQ.isError && detailEnabled && (
            <p className="mt-1 text-[11px] text-warning">
              产物清单读取失败（可在任务页查看）
            </p>
          )}
          {detail && (
            <>
              {hasResultSummary(detail.bank_result) && (
                <BankResultSummary result={detail.bank_result} />
              )}
              <ArtifactLinks job={detail} variant="history" />
            </>
          )}
        </div>
        <button
          type="button"
          onClick={() => onOpenJob(item.job_id)}
          data-bank-deep-open={item.job_id}
          className="btn btn-outline btn-sm shrink-0"
        >
          {terminal ? "查看产物" : "查看状态"}
        </button>
      </div>
    </li>
  );
}

function submitErrorInfo(err: unknown): { status: string | null; text: string; hint: string | null } {
  const raw = err instanceof Error ? err.message : "";
  const status = raw.match(/^API (\d+):/)?.[1] ?? null;
  const msg = apiErrorMessage(err, "创建深度报告任务失败");
  if (status === "503") {
    return {
      status,
      text: `模型预检未通过，未创建任务：${msg}`,
      hint: "请在「设置 → AI 与模型」检查供应商配置并完成测试后重试。",
    };
  }
  if (status === "409") {
    return {
      status,
      text: `当前无法创建：${msg}`,
      hint: "银行数据刷新完成后重试（通常 1–2 分钟）。",
    };
  }
  if (status === "400") {
    return {
      status,
      text: `请求被拒绝：${msg}`,
      hint: "需显式确认（confirm=true）才会创建任务。",
    };
  }
  return { status, text: `创建失败：${msg}`, hint: null };
}

export function BankDeepReportPanel({ market, code }: { market: string; code: string }) {
  const qc = useQueryClient();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<{
    status: string | null;
    text: string;
    hint: string | null;
  } | null>(null);
  const [createdNotice, setCreatedNotice] = useState<string | null>(null);

  // 切换标的：清空页内任务态 / 错误 / 确认框。
  useEffect(() => {
    setConfirmOpen(false);
    setSubmitError(null);
    setCreatedNotice(null);
    setActiveJobId(null);
  }, [market, code]);

  const reportsQ = useQuery({
    queryKey: ["bank-deep-reports", market, code],
    queryFn: () => fetchDeepReports(market, code),
    retry: 0,
    staleTime: 15_000,
  });

  const activeJobQ = useQuery({
    queryKey: ["research-job", activeJobId],
    queryFn: () => fetchResearchJob(activeJobId as string),
    enabled: Boolean(activeJobId),
    retry: 0,
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st && isResearchJobTerminal(st) ? false : 5000;
    },
  });

  const activeStatus = activeJobQ.data?.status;
  const activeTerminal = Boolean(activeStatus && isResearchJobTerminal(activeStatus));
  const activeRunning = Boolean(activeJobId) && !activeTerminal;

  // 历史里若有排队/生成中的任务（例如刷新页面后），自动接管轮询。
  useEffect(() => {
    if (activeJobId) return;
    const live = reportsQ.data?.items?.find(
      (it) => it.status === "queued" || it.status === "running",
    );
    if (live) setActiveJobId(live.job_id);
  }, [reportsQ.data, activeJobId]);

  // 终态时刷新历史列表与对应详情，保证产物链接出现。
  useEffect(() => {
    if (activeJobId && activeTerminal) {
      qc.invalidateQueries({ queryKey: ["bank-deep-reports", market, code] });
      qc.invalidateQueries({ queryKey: ["bank-deep-report-job", activeJobId] });
    }
  }, [activeJobId, activeTerminal, market, code, qc]);

  const createM = useMutation({
    mutationFn: () => createDeepReport(market, code),
    onSuccess: (res) => {
      setConfirmOpen(false);
      setSubmitError(null);
      setCreatedNotice(
        `已创建深度报告任务 ${res.job_id}（排队中；输出目录 ${res.out_dir ?? "—"}）。任务在后台运行，通常约 10 分钟。`,
      );
      setActiveJobId(res.job_id);
      qc.invalidateQueries({ queryKey: ["bank-deep-reports", market, code] });
    },
    onError: (err) => {
      setConfirmOpen(false);
      setSubmitError(submitErrorInfo(err));
    },
  });

  useEffect(() => {
    if (!confirmOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !createM.isPending) setConfirmOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmOpen, createM.isPending]);

  const items = reportsQ.data?.items ?? EMPTY_ITEMS;
  // 仅对最近 2 条终态历史任务取详情（补 artifacts / bank_result），避免列表 N+1 请求。
  let detailBudget = 2;
  const detailEnabled = items.map((it) => {
    if (detailBudget > 0 && isResearchJobTerminal(it.status)) {
      detailBudget -= 1;
      return true;
    }
    return false;
  });

  const activeJob = activeJobQ.data;
  const activeResult = activeJob?.bank_result ?? null;
  const outputExample = `vault/research/银行估值/${code}-${todayIso()}`;

  return (
    <Panel
      title="深度研究报告 · 11 表 Excel"
      sub="使用 bank-research-excel 完整版 skill 生成 11 表 Excel 深度报告（后台任务，约 10 分钟）；同日同代码自动加 -2/-3，不覆盖；仅作研究，不构成买卖建议。"
      action={
        <button
          type="button"
          data-bank-deep-report-btn
          onClick={() => {
            setSubmitError(null);
            setConfirmOpen(true);
          }}
          disabled={createM.isPending || activeRunning}
          title={
            activeRunning
              ? "当前深度报告任务仍在生成中，完成后可再次创建"
              : "先弹出确认说明；确认后才创建任务（不自动触发）"
          }
          className="btn btn-primary btn-sm"
        >
          <Icon name="folder" size={13} />
          生成 11 表 Excel 深度报告
        </button>
      }
    >
      {submitError && (
        <InlineNotice
          tone="error"
          attr={{
            "data-bank-deep-error": submitError.status ?? "unknown",
          }}
        >
          <span className="break-words">{submitError.text}</span>
          {submitError.hint && (
            <span className="mt-0.5 block text-[11.5px] text-ink-soft">{submitError.hint}</span>
          )}
        </InlineNotice>
      )}

      {createdNotice && !submitError && (
        <InlineNotice tone="ok" attr={{ "data-bank-deep-created": "true" }}>
          <span className="break-words">{createdNotice}</span>
        </InlineNotice>
      )}

      {activeJobId && (
        <div
          className="mt-3 rounded-[var(--radius-control)] border border-line bg-paper-deep/30 p-3"
          data-bank-deep-active-job={activeJobId}
        >
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-[12.5px] font-medium">当前任务</span>
            <span className="num text-[11.5px] text-ink-soft" data-bank-deep-job-id>
              {activeJobId}
            </span>
            <span data-bank-deep-status={activeJob ? activeJob.status : "queued"}>
              <Badge tone={jobStatusTone(activeJob?.status ?? "queued")} size="sm">
                {(activeRunning || !activeJob) && (
                  <span
                    aria-hidden
                    className="h-1.5 w-1.5 rounded-full bg-current motion-safe:animate-pulse"
                  />
                )}
                {bankJobStatusLabel(activeJob?.status ?? "queued")}
              </Badge>
            </span>
            {activeJob && (
              <span className="text-[11px] text-ink-soft">
                创建 {fmtDateTime(activeJob.created_at)}
                {activeJob.finished_at ? ` · 完成 ${fmtDateTime(activeJob.finished_at)}` : ""}
              </span>
            )}
            <span className="ml-auto flex flex-wrap items-center gap-2 text-[11.5px]">
              <Link
                to={`/jobs/${activeJobId}`}
                className="text-accent hover:underline"
                data-bank-deep-job-link
              >
                查看任务 →
              </Link>
              {activeTerminal && (
                <button
                  type="button"
                  className="text-ink-soft hover:text-ink"
                  onClick={() => setActiveJobId(null)}
                  data-bank-deep-dismiss
                >
                  收起
                </button>
              )}
            </span>
          </div>

          {activeJobQ.isError && !activeJob && (
            <InlineNotice tone="error" className="mt-2">
              读取任务状态失败：{apiErrorMessage(activeJobQ.error, "请求失败")}
              <button
                type="button"
                className="btn btn-outline btn-sm ml-2"
                onClick={() => activeJobQ.refetch()}
              >
                重试
              </button>
            </InlineNotice>
          )}

          {!activeTerminal && !activeJobQ.isError && (
            <p className="mt-2 text-[12px] leading-5 text-ink-soft">
              深度报告在后台生成中（每 5 秒自动刷新状态，完成后停止轮询）。可离开本页，稍后回到本页或「查看任务」查看进度。
            </p>
          )}

          {activeJob && activeTerminal && (
            <>
              {activeJob.status !== "succeeded" && (
                <InlineNotice
                  tone={activeJob.status === "partial" ? "warn" : "error"}
                  className="mt-2"
                  attr={{ "data-bank-deep-job-error": activeJob.status }}
                >
                  <b>
                    {activeJob.status === "partial"
                      ? "部分完成（checker 未通过）"
                      : activeJob.status === "failed"
                        ? "生成失败"
                        : activeJob.status === "canceled"
                          ? "已取消"
                          : bankJobStatusLabel(activeJob.status)}
                  </b>
                  ：
                  <span className="break-words">
                    {activeJob.error ||
                      activeResult?.error ||
                      "任务未产出可用的 Excel（详见任务页事件流）。"}
                  </span>
                </InlineNotice>
              )}

              {hasResultSummary(activeResult) ? (
                <BankResultSummary result={activeResult} />
              ) : activeJob.status === "succeeded" ? (
                <p className="mt-2 text-[11.5px] text-ink-soft">
                  任务已完成；bank_result 摘要尚未写入（以产物清单为准）。
                </p>
              ) : null}

              <ArtifactLinks job={activeJob} variant="active" />

              {!xlsxNameOf(activeJob) && activeJob.status === "succeeded" && (
                <p className="mt-1.5 text-[11.5px] text-warning">
                  未在产物清单中找到 .xlsx 文件；请打开「查看任务」核对。
                </p>
              )}
            </>
          )}
        </div>
      )}

      <div className="mt-4 border-t border-line/60 pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-display text-[14px]">最近深度报告</h3>
          <button
            type="button"
            className="text-[11.5px] text-accent hover:underline disabled:opacity-50"
            onClick={() => reportsQ.refetch()}
            disabled={reportsQ.isFetching}
            data-bank-deep-reports-refresh
          >
            {reportsQ.isFetching ? "刷新中…" : "刷新列表"}
          </button>
        </div>
        {reportsQ.isLoading && (
          <p className="mt-2 text-[12px] text-ink-soft">读取历史深度报告…</p>
        )}
        {reportsQ.isError && (
          <InlineNotice tone="warn" className="mt-2">
            读取历史失败：{apiErrorMessage(reportsQ.error, "请求失败")}
          </InlineNotice>
        )}
        {!reportsQ.isLoading && !reportsQ.isError && items.length === 0 && (
          <p className="mt-2 text-[12px] leading-5 text-ink-soft" data-bank-deep-reports-empty>
            该标的暂无深度报告记录；点击右上角「生成 11 表 Excel 深度报告」创建（需确认，约 10 分钟）。
          </p>
        )}
        {items.length > 0 && (
          <ul className="mt-2 space-y-2" data-bank-deep-reports>
            {items.map((item, i) => (
              <HistoryRow
                key={item.job_id}
                item={item}
                detailEnabled={detailEnabled[i]}
                onOpenJob={(id) => setActiveJobId(id)}
              />
            ))}
          </ul>
        )}
        <p className="mt-3 text-[11px] leading-4 text-ink-soft">
          深度报告输出到 <span className="num">vault/research/银行估值/{`{code}-{date}`}</span>
          （不覆盖已有目录）；任务详情与事件流复用 /api/research/jobs。生成依赖 AI 供应商预检与模型额度，需显式确认，不会自动触发。
        </p>
      </div>

      {confirmOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          data-bank-deep-confirm-overlay
          onClick={() => {
            if (!createM.isPending) setConfirmOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="bank-deep-confirm-title"
            data-bank-deep-confirm
            className="max-h-[90vh] w-full max-w-[540px] overflow-y-auto rounded-[var(--radius-panel)] border border-line bg-card p-4 shadow-pop"
            onClick={(e) => e.stopPropagation()}
          >
            <h3
              id="bank-deep-confirm-title"
              className="font-display text-[15.5px] font-semibold"
            >
              确认生成 11 表 Excel 深度报告
            </h3>
            <ul className="mt-2 list-disc space-y-1.5 pl-4 text-[12.5px] leading-5 text-ink-soft">
              <li>
                使用 <b className="text-ink">bank-research-excel</b> 完整版 11 表（
                {DEEP_REPORT_TABLES.join(" / ")}）。
              </li>
              <li>
                输出到 <code className="num break-all text-ink">{outputExample}</code>
                （不覆盖：同日同代码已存在时自动加 -2 / -3，旧目录保留）。
              </li>
              <li>预计约 10 分钟（后台任务，实际取决于模型与网络；期间可离开本页）。</li>
              <li>
                依赖 <b className="text-ink">AI 供应商预检</b>：未通过则不会创建任务（返回 503 提示）；
                银行数据刷新进行中会提示稍后重试（409）。
              </li>
              <li>仅用于研究，不构成买卖建议；确认后才会创建任务，取消不会发送请求。</li>
            </ul>
            <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                data-bank-deep-cancel
                onClick={() => setConfirmOpen(false)}
                disabled={createM.isPending}
                className="btn btn-outline btn-sm"
              >
                取消
              </button>
              <button
                type="button"
                data-bank-deep-confirm-ok
                onClick={() => createM.mutate()}
                disabled={createM.isPending}
                className="btn btn-primary btn-sm"
              >
                {createM.isPending ? "提交中…" : "确认生成（约 10 分钟）"}
              </button>
            </div>
          </div>
        </div>
      )}
    </Panel>
  );
}
