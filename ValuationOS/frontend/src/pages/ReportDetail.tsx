import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { MarkdownBody } from "../components/MarkdownBody";
import { api, apiErrorMessage } from "../lib/api";
import { renderReportMarkdown } from "../lib/markdown";

import { AuditPanel, ratingPaused, type ResearchAudit, type Snapshot, type Check } from "../components/ResearchAudit";

type Artifact = { name: string; kind: string; size: number };
type Version = {
  id: string;
  version: number;
  display_rating: string | null;
  report_date: string;
  is_latest: boolean;
  invalid?: boolean;
};
type Detail = {
  audit?: ResearchAudit;
  snapshot_id?: number;
  snapshots?: Snapshot[];
  checked?: boolean;
  checks?: Check[];
  id: string;
  code: string;
  market: string;
  name: string;
  report_date: string;
  title: string;
  display_rating: string | null;
  quality: number | null;
  confidence: number | null;
  confidence_label: string | null;
  source: string;
  dir_path: string;
  artifacts: Artifact[];
  dashboard: string | null;
  version: number;
  is_latest: boolean;
  versions: Version[];
  invalid?: boolean;
  invalid_reason?: string | null;
  invalid_at?: string | null;
};
type RerunJob = { id: string; output_dir?: string; status?: string };
type SheetMeta = { name: string; rows: number; cols: number };
type Grid = {
  file: string;
  sheet: string;
  rows: number;
  cols: number;
  grid: (string | number | boolean)[][];
  truncated: boolean;
  sheets: string[];
};

const TABS = [
  { key: "md", label: "研究正文" },
  { key: "dash", label: "估值仪表盘" },
  { key: "xlsx", label: "Excel 模型" },
  { key: "pdf", label: "PDF" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

function fileUrl(id: string, name: string): string {
  return `/api/reports/${id}/files/${encodeURIComponent(name)}`;
}

function sourceLabel(source: string): string {
  return source === "history" ? "资产库历史" : "工坊产出";
}

function SummaryItem({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-ink-soft">{label}</dt>
      <dd className="mt-0.5 break-words text-[12px] leading-5">{value}</dd>
    </div>
  );
}

function SourceBadge({ source }: { source: string }) {
  const workshop = source !== "history";
  return (
    <span
      className={`inline-block border px-1.5 py-0.5 text-[11px] leading-4 ${
        workshop ? "border-accent/60 text-accent" : "border-gold/60 text-gold"
      }`}
    >
      {workshop ? "工坊" : "资产库历史"}
    </span>
  );
}

function TocList({
  toc,
  onJump,
}: {
  toc: { id: string; text: string }[];
  onJump?: () => void;
}) {
  if (toc.length === 0) {
    return <p className="text-[11.5px] text-ink-soft">正文无 h2 标题。</p>;
  }
  return (
    <ol className="space-y-1 border-l border-line">
      {toc.map((t, i) => (
        <li key={t.id}>
          <a
            href={`#${t.id}`}
            onClick={(e) => {
              e.preventDefault();
              document.getElementById(t.id)?.scrollIntoView({ behavior: "smooth", block: "start" });
              onJump?.();
            }}
            className="-ml-px block border-l-2 border-transparent py-0.5 pl-2.5 text-[11.5px] leading-5 text-ink-soft transition-colors hover:border-gold hover:text-ink"
          >
            <span className="num mr-1 text-[11px] text-ink-soft/70">{String(i + 1).padStart(2, "0")}</span>
            {t.text}
          </a>
        </li>
      ))}
    </ol>
  );
}

function ArtifactList({ id, artifacts }: { id: string; artifacts: Artifact[] }) {
  return (
    <ul className="border-t border-line text-[12px]">
      {artifacts.map((a) => (
        <li
          key={a.name}
          className="flex items-baseline justify-between gap-2 border-b border-line/60 py-1.5"
        >
          <a
            href={fileUrl(id, a.name)}
            target="_blank"
            rel="noreferrer"
            className="min-w-0 break-all text-accent hover:underline"
          >
            {a.name}
          </a>
          <span className="num shrink-0 whitespace-nowrap text-[11px] text-ink-soft">
            {Math.round(a.size / 1024)}K
          </span>
        </li>
      ))}
    </ul>
  );
}

export default function ReportDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get("tab");
  const normalizedTab: TabKey = rawTab === "dashboard" ? "dash" : (rawTab as TabKey);
  const tab: TabKey = TABS.some((t) => t.key === normalizedTab) ? normalizedTab : "md";
  const [sheet, setSheet] = useState<string | undefined>(undefined);
  const [showTop, setShowTop] = useState(false);
  const [invalidOpen, setInvalidOpen] = useState(false);
  const [invalidReason, setInvalidReason] = useState("");
  const [rerunOpen, setRerunOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    setSheet(undefined);
  }, [id]);

  useEffect(() => {
    const onScroll = () => setShowTop(window.scrollY > 400);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  function changeTab(key: TabKey) {
    const next = new URLSearchParams(searchParams);
    next.set("tab", key);
    setSearchParams(next, { replace: true });
  }

  const detail = useQuery({
    queryKey: ["report", id],
    queryFn: () => api<Detail>(`/reports/${id}`),
    enabled: Boolean(id),
    retry: 0,
  });

  const mdText = useQuery({
    queryKey: ["report-md", id],
    queryFn: async () => {
      const res = await fetch(`/api/reports/${id}/md`);
      if (!res.ok) throw new Error(`正文读取失败：${res.status}`);
      return res.text();
    },
    enabled: Boolean(id),
    retry: 0,
  });

  const sheets = useQuery({
    queryKey: ["report-sheets", id],
    queryFn: () => api<{ file: string; sheets: SheetMeta[] }>(`/reports/${id}/sheets`),
    enabled: Boolean(id) && tab === "xlsx",
    retry: 0,
  });

  useEffect(() => {
    if (!sheet && sheets.data?.sheets?.length) setSheet(sheets.data.sheets[0].name);
  }, [sheets.data, sheet]);

  const grid = useQuery({
    queryKey: ["report-xlsx", id, sheet],
    queryFn: () =>
      api<Grid>(`/reports/${id}/xlsx${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`),
    enabled: Boolean(id) && tab === "xlsx" && Boolean(sheet),
    retry: 0,
  });

  const invalidateReports = () =>
    qc.invalidateQueries({
      predicate: (q) => {
        const k = String(q.queryKey[0] ?? "");
        return k.startsWith("report") || k === "reports-home" || k === "reports";
      },
    });

  const markInvalid = useMutation({
    mutationFn: () =>
      api(`/reports/${id}/invalid`, {
        method: "POST",
        body: JSON.stringify({ reason: invalidReason.trim() }),
      }),
    onSuccess: () => {
      setInvalidOpen(false);
      setInvalidReason("");
      setNotice("已标记无效（只写入元数据，原文件与历史快照未改动）。");
      invalidateReports();
    },
  });

  const clearInvalid = useMutation({
    mutationFn: () => api(`/reports/${id}/invalid/clear`, { method: "POST" }),
    onSuccess: () => {
      setNotice("已撤销无效标记，评级与待办口径恢复。");
      invalidateReports();
    },
  });

  const rerun = useMutation({
    mutationFn: () =>
      api<RerunJob>(`/reports/${id}/rerun`, {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      }),
    onSuccess: (job) => {
      setRerunOpen(false);
      invalidateReports();
      if (job?.id) {
        navigate(`/jobs/${job.id}`);
      } else {
        setNotice("已创建重新研究任务。");
      }
    },
  });

  const rendered = useMemo(() => {
    if (!mdText.data || !id) return { html: "", toc: [] as { id: string; text: string }[] };
    const raw = renderReportMarkdown(mdText.data, id);
    const toc: { id: string; text: string }[] = [];
    let idx = 0;
    const html = raw.replace(
      /<h2([^>]*)>([\s\S]*?)<\/h2>/g,
      (whole, attrs: string, inner: string) => {
        const text = inner.replace(/<[^>]*>/g, "").trim();
        if (!text) return whole;
        const anchor = `sec-${idx++}`;
        toc.push({ id: anchor, text });
        return `<h2${attrs} id="${anchor}">${inner}</h2>`;
      },
    );
    return { html, toc };
  }, [mdText.data, id]);

  const canRerun = Boolean(detail.data?.name && detail.data?.code);
  const pdf = detail.data?.artifacts.find((a) => a.kind === "pdf");
  const dashIdx = detail.data?.artifacts.findIndex((a) => a.name === detail.data?.dashboard);
  const dashArtifact =
    dashIdx !== undefined && dashIdx >= 0 ? detail.data?.artifacts[dashIdx] : undefined;

  return (
    <div>
      <PageHeader
        seal="读"
        title={detail.data ? `${detail.data.name}（${detail.data.code}）` : "报告阅读"}
        sub={
          detail.data
            ? `${detail.data.report_date} · ${detail.data.market} · ${sourceLabel(detail.data.source)} · 第 ${detail.data.version} 版${
                detail.data.is_latest ? "（最新）" : "（旧版）"
              }`
            : undefined
        }
        right={
          <Link to="/reports" className="text-[12.5px] text-accent hover:underline">
            返回研报库 →
          </Link>
        }
      />

      {detail.isError && <EmptyState title="报告不存在" hint="请回到研报库重新建立索引。" />}
      {detail.isLoading && (
        <div className="space-y-3">
          <Skeleton className="h-6 w-2/5" />
          <Skeleton className="h-9 w-full" />
          <Skeleton className="h-[40vh] w-full" />
        </div>
      )}

      {detail.data && (
        <div>
          {/* 摘要头 */}
          <div className="mb-5 border border-line bg-card/60 p-3.5 min-[900px]:p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <h2 className="font-display text-[16px] leading-6">
                  {detail.data.name}{" "}
                  <span className="num text-[11.5px] font-normal text-ink-soft">{detail.data.code}</span>
                </h2>
                <p className="mt-0.5 break-words text-[12px] leading-5 text-ink-soft">{detail.data.title}</p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <SourceBadge source={detail.data.source} />
                {detail.data.invalid && (
                  <span
                    className="border border-bull px-1.5 py-0.5 text-[11px] text-bull"
                    title={detail.data.invalid_reason ?? "已标记无效"}
                  >
                    已标记无效
                  </span>
                )}
                {!detail.data.invalid && !ratingPaused(detail.data.audit) && detail.data.display_rating && (
                  <span className="rotate-[-1.5deg] border border-ink px-1.5 py-0.5 text-[11px]">
                    {detail.data.display_rating}
                  </span>
                )}
              </div>
            </div>

            {detail.data.invalid && (
              <div
                className="mt-3 border border-bull/40 bg-bull/5 px-3 py-2 text-[12px] leading-5 text-bull"
                data-invalid-banner
              >
                <b>已标记无效</b>：{detail.data.invalid_reason || "—"}
                {detail.data.invalid_at && (
                  <span className="num ml-2 text-ink-soft">
                    标记于 {detail.data.invalid_at.replace("T", " ")}
                  </span>
                )}
                <span className="ml-1 text-ink-soft">（仅元数据；原文件与历史快照未改动，评级暂缓）</span>
              </div>
            )}

            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 min-[700px]:grid-cols-4">
              <SummaryItem label="市场" value={detail.data.market} />
              <SummaryItem label="报告日" value={<span className="num">{detail.data.report_date}</span>} />
              <SummaryItem label="来源" value={sourceLabel(detail.data.source)} />
              <SummaryItem label="财报期末" value={detail.data.audit?.report_period ?? "—"} />
              <SummaryItem
                label="报告日评级"
                value={
                  detail.data.invalid
                    ? "暂缓（已标记无效）"
                    : ratingPaused(detail.data.audit) ? "暂缓" : detail.data.display_rating ?? "—"
                }
              />
              <SummaryItem
                label="质量分"
                value={detail.data.quality != null ? <span className="num">{detail.data.quality} · {detail.data.audit?.score_scheme || "口径未注明"}</span> : "—"}
              />
              <SummaryItem
                label="置信度"
                value={
                  detail.data.confidence_label != null || detail.data.confidence != null ? (
                    <span className="num">
                      {detail.data.confidence_label ?? "—"}
                      {detail.data.audit?.confidence_mapped ? " · 原文定性" : detail.data.confidence != null ? ` · ${detail.data.confidence}` : ""}
                    </span>
                  ) : (
                    "—"
                  )
                }
              />
              <SummaryItem
                label="版本"
                value={
                  <span className="num">
                    第 {detail.data.version} 版{detail.data.is_latest ? " · 最新" : " · 旧版"}
                  </span>
                }
              />
            </dl>

            {(detail.data.versions?.length ?? 0) > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-line/60 pt-2">
                <span className="text-[11px] text-ink-soft">同公司同报告日版本</span>
                <span className="border border-ink bg-ink px-2 py-0.5 text-[11px] text-paper">
                  第 {detail.data.version} 版（当前）
                </span>
                {detail.data.versions.map((v) => (
                  <Link
                    key={v.id}
                    to={{ pathname: `/reports/${v.id}`, search: searchParams.toString() }}
                    className="border border-line px-2 py-0.5 text-[11px] text-accent hover:border-accent"
                  >
                    第 {v.version} 版 · {v.invalid ? "已标记无效" : (v.display_rating ?? "—")}
                    {v.is_latest ? " · 最新" : ""}
                  </Link>
                ))}
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/60 pt-3">
              {detail.data.invalid ? (
                <>
                  <span className="text-[11.5px] text-bull">该报告已标记无效，评级暂缓、不计入待办。</span>
                  <button
                    type="button"
                    onClick={() => { setNotice(null); clearInvalid.mutate(); }}
                    disabled={clearInvalid.isPending}
                    className="btn btn-outline px-3 py-1 text-[12px]"
                    data-report-action="clear-invalid"
                  >
                    {clearInvalid.isPending ? "撤销中…" : "撤销无效"}
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => { setNotice(null); setRerunOpen(false); setInvalidOpen((v) => !v); }}
                  className="btn btn-outline border-bull/60 px-3 py-1 text-[12px] text-bull hover:border-bull"
                  data-report-action="mark-invalid"
                >
                  标记无效
                </button>
              )}
              <Link
                to={`/tracking?report=${encodeURIComponent(detail.data.id)}`}
                className="btn btn-outline px-3 py-1 text-[12px]"
                data-report-action="track-tracking"
                title="把这家公司加入跟踪复盘：记录投资假设、验证指标与失效条件，到期填实际值看偏差"
              >
                从研报建立跟踪
              </Link>
              <button
                type="button"
                onClick={() => { setNotice(null); setInvalidOpen(false); setRerunOpen((v) => !v); }}
                disabled={!canRerun}
                title={canRerun ? "按原报告参数新建研究任务（新目录，不覆盖历史）" : "缺少公司名称或代码，无法重新研究"}
                className="btn btn-outline px-3 py-1 text-[12px] disabled:opacity-50"
                data-report-action="rerun"
              >
                重新研究
              </button>
              {!canRerun && (
                <span className="text-[11.5px] text-ink-soft">缺少公司名称或代码，无法重新研究。</span>
              )}
              {clearInvalid.isError && (
                <span className="text-[12px] text-danger">{apiErrorMessage(clearInvalid.error)}</span>
              )}
            </div>
          </div>

          {notice && (
            <p className="mb-4 border border-accent/40 bg-accent/5 px-3 py-2 text-[12px] text-accent" role="status">
              {notice}
            </p>
          )}

          {invalidOpen && !detail.data.invalid && (
            <form
              className="mb-5 border border-line bg-card/70 p-3.5"
              onSubmit={(e) => {
                e.preventDefault();
                if (invalidReason.trim() && !markInvalid.isPending) markInvalid.mutate();
              }}
            >
              <h3 className="font-display text-[14px]">标记为无效报告</h3>
              <p className="mt-1 text-[12px] leading-5 text-ink-soft">
                只写入无效标记与原因（元数据），不修改或删除任何原文件。标记后该报告不展示评级、不计入待办；可随时撤销。
              </p>
              <textarea
                aria-label="无效原因"
                required
                maxLength={300}
                value={invalidReason}
                onChange={(e) => setInvalidReason(e.target.value)}
                placeholder="例如：旧稿价格过期、口径不明，已被新版替代"
                className="control mt-2 min-h-20"
              />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="submit"
                  className="btn btn-primary px-3 py-1 text-[12px]"
                  disabled={!invalidReason.trim() || markInvalid.isPending}
                >
                  {markInvalid.isPending ? "提交中…" : "确认标记无效"}
                </button>
                <button
                  type="button"
                  onClick={() => { setInvalidOpen(false); setInvalidReason(""); }}
                  className="btn btn-outline px-3 py-1 text-[12px]"
                >
                  取消
                </button>
                {markInvalid.isError && (
                  <span className="text-[12px] text-danger">{apiErrorMessage(markInvalid.error)}</span>
                )}
              </div>
            </form>
          )}

          {rerunOpen && (
            <div className="mb-5 border border-gold/50 bg-note/60 p-3.5 text-[12px] leading-5">
              <h3 className="font-display text-[14px]">确认重新研究？</h3>
              <p className="mt-1 text-ink-soft">
                将沿用该报告的原始研究参数（公司/代码/市场/重点/模式）新建独立产物目录并创建新的研究任务；
                不覆盖、不修改当前报告目录。研究会调用模型并消耗额度。
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => rerun.mutate()}
                  disabled={rerun.isPending || !canRerun}
                  className="btn btn-primary px-3 py-1 text-[12px]"
                >
                  {rerun.isPending ? "创建中…" : "确认并新建研究任务"}
                </button>
                <button
                  type="button"
                  onClick={() => setRerunOpen(false)}
                  className="btn btn-outline px-3 py-1 text-[12px]"
                >
                  取消
                </button>
                {rerun.isError && (
                  <span className="text-[12px] text-danger">{apiErrorMessage(rerun.error)}</span>
                )}
              </div>
            </div>
          )}

          <AuditPanel report={detail.data} />
          {/* 移动端：目录 + 产物折叠 */}
          <div className="mb-4 space-y-2 min-[900px]:hidden">
            <details className="border border-line bg-card/50">
              <summary className="cursor-pointer px-3 py-2 text-[12px] font-medium">
                目录（{rendered.toc.length} 节）
              </summary>
              <div className="border-t border-line/60 px-3 py-2">
                <TocList toc={rendered.toc} />
              </div>
            </details>
            <details className="border border-line bg-card/50">
              <summary className="cursor-pointer px-3 py-2 text-[12px] font-medium">
                产物（{detail.data.artifacts.length}）
              </summary>
              <div className="border-t border-line/60 px-3 py-1">
                <ArtifactList id={detail.data.id} artifacts={detail.data.artifacts} />
              </div>
            </details>
          </div>

          <div className="grid grid-cols-12 gap-8 max-[900px]:grid-cols-1">
            <div className="col-span-9 min-w-0 max-[900px]:col-span-1">
              <div className="mb-5 flex flex-wrap gap-1 border-b border-line">
                {TABS.map((t) => (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => changeTab(t.key)}
                    aria-selected={tab === t.key}
                    data-report-tab={t.key}
                    className={`relative px-4 py-2 text-[13px] ${
                      tab === t.key ? "bg-card font-medium text-ink" : "text-ink-soft hover:text-ink"
                    }`}
                  >
                    {t.label}
                    {tab === t.key && (
                      <span className="absolute inset-x-0 bottom-[-1px] h-[2px] bg-gold" />
                    )}
                  </button>
                ))}
              </div>

              {tab === "md" && (
                <>
                  {mdText.isLoading && <p className="text-[13px] text-ink-soft">正文加载中…</p>}
                  {mdText.isError && <EmptyState title="正文不可用" hint="该目录未找到 Markdown 文件。" />}
                  {rendered.html && ratingPaused(detail.data.audit) && (
                    <p className="mb-3 rounded-[var(--radius-control)] border border-danger/35 bg-danger/5 px-3 py-2 text-[12px] leading-5 text-danger">
                      原稿仅供追溯，文中的评级与安全边际已暂缓采用。
                    </p>
                  )}
                  {rendered.html && <MarkdownBody html={rendered.html} />}
                </>
              )}

              {tab === "dash" && (
                <>
                  {!dashArtifact && (
                    <EmptyState title="无仪表盘产物" hint="该报告目录下没有 HTML/SVG/PNG 仪表盘。" />
                  )}
                  {dashArtifact && (
                    <div>
                      {dashArtifact.kind === "html" ? (
                        <iframe
                          title="估值仪表盘"
                          src={fileUrl(detail.data.id, dashArtifact.name)}
                          sandbox="allow-scripts"
                          className="h-[70vh] w-full border border-line bg-card min-[900px]:h-[900px]"
                        />
                      ) : (
                        <img
                          src={fileUrl(detail.data.id, dashArtifact.name)}
                          alt="估值仪表盘"
                          className="max-w-full border border-line bg-card"
                        />
                      )}
                      <p className="mt-2 break-all text-[12px] text-ink-soft">
                        源文件：
                        {detail.data.artifacts
                          .filter((a) => ["html", "svg", "png"].includes(a.kind))
                          .map((a) => (
                            <a
                              key={a.name}
                              href={fileUrl(detail.data!.id, a.name)}
                              target="_blank"
                              rel="noreferrer"
                              className="ml-2 text-accent hover:underline"
                            >
                              {a.name}
                            </a>
                          ))}
                      </p>
                    </div>
                  )}
                </>
              )}

              {tab === "xlsx" && (
                <>
                  {sheets.isLoading && <p className="text-[13px] text-ink-soft">读取工作簿…</p>}
                  {sheets.isError && <EmptyState title="无 Excel 产物" hint="该报告目录下没有 xlsx 文件。" />}
                  {sheets.data && (
                    <div>
                      <div className="mb-3 flex flex-wrap gap-1">
                        {sheets.data.sheets.map((s) => (
                          <button
                            key={s.name}
                            onClick={() => setSheet(s.name)}
                            className={`border px-2.5 py-1 text-[12px] ${
                              sheet === s.name
                                ? "border-ink bg-ink text-paper"
                                : "border-line text-ink-soft hover:border-ink"
                            }`}
                          >
                            {s.name}
                          </button>
                        ))}
                        <a
                          href={fileUrl(detail.data.id, sheets.data.file)}
                          className="ml-2 self-center text-[12px] text-accent hover:underline"
                        >
                          下载原文件 →
                        </a>
                      </div>
                      {grid.isLoading && <p className="text-[13px] text-ink-soft">单元格加载中…</p>}
                      {grid.isError && (
                        <p className="text-[13px] text-bull">表格读取失败：{String(grid.error)}</p>
                      )}
                      {grid.data && (
                        <div className="overflow-x-auto border border-line bg-card">
                          <table className="min-w-full border-collapse text-[12px]">
                            <tbody>
                              {grid.data.grid.map((row, i) => (
                                <tr key={i} className={i === 0 ? "bg-paper-deep font-medium" : ""}>
                                  {row.map((cell, j) => (
                                    <td
                                      key={j}
                                      className="whitespace-nowrap border border-line/70 px-1.5 py-1"
                                    >
                                      {String(cell)}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                      {grid.data?.truncated && (
                        <p className="mt-2 text-[12px] text-ink-soft">
                          仅预览前 {grid.data.grid.length} 行 / 40 列，完整内容请下载原文件。
                        </p>
                      )}
                    </div>
                  )}
                </>
              )}

              {tab === "pdf" && (
                <>
                  {!pdf && <EmptyState title="无 PDF 产物" hint="该报告目录下没有 PDF 文件。" />}
                  {pdf && (
                    <div>
                      <iframe
                        title="PDF"
                        src={fileUrl(detail.data.id, pdf.name)}
                        className="h-[70vh] w-full border border-line bg-card"
                      />
                      <a
                        href={fileUrl(detail.data.id, pdf.name)}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-2 inline-block text-[12.5px] text-accent hover:underline"
                      >
                        新窗口打开 / 下载 →
                      </a>
                    </div>
                  )}
                </>
              )}
            </div>

            <aside className="col-span-3 hidden min-[900px]:col-span-3 min-[900px]:block">
              <div className="sticky top-8 max-h-[calc(100vh-4rem)] space-y-5 overflow-y-auto pr-1">
                <div>
                  <h2 className="mb-2 font-display text-[15px]">目录</h2>
                  <TocList toc={rendered.toc} />
                </div>
                <div>
                  <h2 className="mb-2 font-display text-[15px]">产物清单</h2>
                  <ArtifactList id={detail.data.id} artifacts={detail.data.artifacts} />
                  <p className="mt-3 break-all text-[11px] leading-5 text-ink-soft">
                    目录：{detail.data.dir_path}
                  </p>
                </div>
              </div>
            </aside>
          </div>
        </div>
      )}

      {showTop && (
        <button
          type="button"
          onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
          data-back-top
          className="btn btn-outline fixed bottom-6 right-5 z-20 bg-card/95 px-3 py-1.5 text-[12px] shadow-pop hover:text-accent"
        >
          回到顶部
        </button>
      )}
    </div>
  );
}
