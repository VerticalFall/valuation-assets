import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { api } from "../lib/api";
import { renderReportMarkdown } from "../lib/markdown";

type Artifact = { name: string; kind: string; size: number };
type Detail = {
  id: string;
  code: string;
  market: string;
  name: string;
  report_date: string;
  title: string;
  rating: string | null;
  quality: number | null;
  confidence: string | null;
  source: string;
  dir_path: string;
  artifacts: Artifact[];
  dashboard: string | null;
};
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

export default function ReportDetail() {
  const { id } = useParams();
  const [tab, setTab] = useState<TabKey>("md");
  const [sheet, setSheet] = useState<string | undefined>(undefined);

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
    enabled: Boolean(id) && tab === "md",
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
      api<Grid>(
        `/reports/${id}/xlsx${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`,
      ),
    enabled: Boolean(id) && tab === "xlsx" && Boolean(sheet),
    retry: 0,
  });

  const html = useMemo(
    () => (mdText.data && id ? renderReportMarkdown(mdText.data, id) : ""),
    [mdText.data, id],
  );

  const pdf = detail.data?.artifacts.find((a) => a.kind === "pdf");
  const dashIdx = detail.data?.artifacts.findIndex((a) => a.name === detail.data?.dashboard);
  const dashArtifact = dashIdx !== undefined && dashIdx >= 0 ? detail.data?.artifacts[dashIdx] : undefined;

  return (
    <div>
      <PageHeader
        seal="读"
        title={detail.data ? `${detail.data.name}（${detail.data.code}）` : "报告阅读"}
        sub={detail.data ? `${detail.data.report_date} · ${detail.data.market} · ${detail.data.source === "history" ? "大土豆历史" : "工坊产出"}` : undefined}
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
        <div className="grid grid-cols-12 gap-8 max-[900px]:grid-cols-1">
          <div className="col-span-9 max-[900px]:col-span-1">
            <div className="mb-4 flex flex-wrap items-center gap-2 text-[12.5px]">
              {detail.data.rating && (
                <span className="border border-ink px-2 py-0.5">评级：{detail.data.rating}</span>
              )}
              {detail.data.quality != null && (
                <span className="num border border-line px-2 py-0.5">质量分：{detail.data.quality}</span>
              )}
              {detail.data.confidence && (
                <span className="border border-line px-2 py-0.5">置信度：{detail.data.confidence}</span>
              )}
            </div>

            <div className="mb-5 flex gap-1 border-b border-line">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key)}
                  className={`relative px-4 py-2 text-[13px] ${
                    tab === t.key
                      ? "bg-card font-medium text-ink"
                      : "text-ink-soft hover:text-ink"
                  }`}
                >
                  {t.label}
                  {tab === t.key && <span className="absolute inset-x-0 bottom-[-1px] h-[2px] bg-gold" />}
                </button>
              ))}
            </div>

            {tab === "md" && (
              <>
                {mdText.isLoading && <p className="text-[13px] text-ink-soft">正文加载中…</p>}
                {mdText.isError && <EmptyState title="正文不可用" hint="该目录未找到 Markdown 文件。" />}
                {html && <div className="report-md" dangerouslySetInnerHTML={{ __html: html }} />}
              </>
            )}

            {tab === "dash" && (
              <>
                {!dashArtifact && <EmptyState title="无仪表盘产物" hint="该报告目录下没有 HTML/SVG/PNG 仪表盘。" />}
                {dashArtifact && (
                  <div>
                    {dashArtifact.kind === "html" ? (
                      <iframe
                        title="估值仪表盘"
                        src={fileUrl(detail.data.id, dashArtifact.name)}
                        sandbox="allow-scripts"
                        className="h-[900px] w-full border border-line bg-card"
                      />
                    ) : (
                      <img
                        src={fileUrl(detail.data.id, dashArtifact.name)}
                        alt="估值仪表盘"
                        className="w-full border border-line bg-card"
                      />
                    )}
                    <p className="mt-2 text-[12px] text-ink-soft">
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
                    {grid.isError && <p className="text-[13px] text-bull">表格读取失败：{String(grid.error)}</p>}
                    {grid.data && (
                      <div className="overflow-x-auto border border-line bg-card">
                        <table className="min-w-full border-collapse text-[12px]">
                          <tbody>
                            {grid.data.grid.map((row, i) => (
                              <tr key={i} className={i === 0 ? "bg-paper-deep font-medium" : ""}>
                                {row.map((cell, j) => (
                                  <td key={j} className="whitespace-nowrap border border-line/70 px-1.5 py-1">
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
                      className="h-[900px] w-full border border-line bg-card"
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

          <aside className="col-span-3 max-[900px]:col-span-1">
            <h2 className="mb-2 font-display text-[15px]">产物清单</h2>
            <ul className="border-t border-line text-[12.5px]">
              {detail.data.artifacts.map((a) => (
                <li key={a.name} className="flex items-baseline justify-between gap-2 border-b border-line/60 py-1.5">
                  <a
                    href={fileUrl(detail.data!.id, a.name)}
                    target="_blank"
                    rel="noreferrer"
                    className="break-all text-accent hover:underline"
                  >
                    {a.name}
                  </a>
                  <span className="num shrink-0 whitespace-nowrap text-ink-soft">{Math.round(a.size / 1024)}K</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 break-all text-[11.5px] leading-5 text-ink-soft">
              目录：{detail.data.dir_path}
            </p>
          </aside>
        </div>
      )}
    </div>
  );
}
