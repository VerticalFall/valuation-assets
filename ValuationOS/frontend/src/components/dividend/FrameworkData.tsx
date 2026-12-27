import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { renderPlainMarkdown } from "../../lib/markdown";
import { MarkdownBody } from "../MarkdownBody";
import type { DividendOverview, DividendRun, DividendStatus } from "./common";
import {
  DataTag,
  fmtDateTime,
  fmtNum,
  fmtPct,
  SectionBlock,
} from "./common";

type Doc = {
  title: string;
  name: string;
  exists: boolean;
  sheets?: string[];
  rel_path?: string | null;
  abs_path?: string | null;
};
type Grid = {
  file: string;
  sheet: string;
  rows: number;
  cols: number;
  grid: (string | number | boolean)[][];
  truncated: boolean;
  sheets: string[];
};

const RUN_STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  running: "运行中",
  failed: "失败",
  partial: "部分完成",
  degraded: "降级完成",
  canceled: "已取消",
};

export type WorkbookFocus = { name: string; sheet?: string; token: number } | null;

export function FrameworkData({
  overview,
  status,
  runs,
  focus,
}: {
  overview: DividendOverview | undefined;
  status: DividendStatus | undefined;
  runs: DividendRun[] | undefined;
  focus: WorkbookFocus;
}) {
  const [docName, setDocName] = useState<string | null>(null);
  const [bookName, setBookName] = useState<string | null>(null);
  const [sheet, setSheet] = useState<string | null>(null);

  useEffect(() => {
    if (!focus) return;
    setBookName(focus.name);
    setSheet(focus.sheet ?? null);
  }, [focus]);

  const docs = useQuery({
    queryKey: ["dividend-framework"],
    queryFn: () => api<{ items: Doc[] }>("/dividend/framework"),
  });
  const books = useQuery({
    queryKey: ["dividend-workbooks"],
    queryFn: () => api<{ items: Doc[] }>("/dividend/workbooks"),
  });

  const framework = useQuery({
    queryKey: ["dividend-framework-md", docName],
    queryFn: async () => {
      const res = await fetch(`/api/dividend/framework/${encodeURIComponent(docName!)}`);
      if (!res.ok) throw new Error(`读取失败：${res.status}`);
      return res.text();
    },
    enabled: Boolean(docName),
    retry: 0,
  });

  const isPdf = Boolean(bookName && bookName.toLowerCase().endsWith(".pdf"));
  const grid = useQuery({
    queryKey: ["dividend-grid", bookName, sheet],
    queryFn: () =>
      api<Grid>(
        `/dividend/workbooks/${encodeURIComponent(bookName!)}/xlsx?sheet=${encodeURIComponent(sheet!)}`,
      ),
    enabled: Boolean(bookName && sheet && !isPdf),
    retry: 0,
  });

  const html = useMemo(
    () => (framework.data ? renderPlainMarkdown(framework.data) : ""),
    [framework.data],
  );

  const selectedBook = books.data?.items.find((b) => b.name === bookName);
  const frameworkDoc = docs.data?.items?.[0];

  return (
    <div className="space-y-8">
      <SectionBlock
        title="数据来源与日期"
        desc="每个指数/ETF 的 as-of、权重日、行业覆盖率与刷新方式；缺失字段显示“—”，不写 0。"
      >
        <div className="space-y-4">
          <div className="border border-line bg-card/50 p-3.5">
            <h3 className="mb-2 font-display text-[14px]">指数快照</h3>
            <ul className="divide-y divide-line/50">
              {(overview?.indices ?? []).map((it) => {
                const coverage =
                  overview?.last_run?.summary?.indices?.[it.code]?.coverage ?? null;
                return (
                  <li key={it.code} className="grid gap-1 py-2 text-[11.5px] leading-5 min-[700px]:grid-cols-[180px_minmax(0,1fr)]">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <b className="text-[12.5px]">{it.name}</b>
                      <span className="num text-[11px] text-ink-soft">{it.code}</span>
                      {it.manual && <DataTag tone="gold">手工</DataTag>}
                      {it.stale && <DataTag tone="gold">滞后</DataTag>}
                    </div>
                    <div className="text-ink-soft">
                      数据日 <span className="num text-ink">{it.valuation_date ?? it.asof ?? "—"}</span> · 权重日{" "}
                      <span className="num text-ink">{it.weight_asof ?? "—"}</span> · 行业日{" "}
                      <span className="num text-ink">{it.industry_asof ?? "—"}</span>
                      {coverage != null && (
                        <>
                          {" "}
                          · 行业覆盖 <span className="num text-ink">{fmtNum(coverage * 100, 1)}%</span>
                        </>
                      )}
                      {it.key_industries?.bank != null && (
                        <>
                          {" "}
                          · 银行 <span className="num text-ink">{fmtNum(it.key_industries.bank, 1)}%</span>
                        </>
                      )}
                      <br />
                      来源：{it.source ?? "—"}
                      {it.stale_reason ? ` · 滞后原因：${it.stale_reason}` : ""}
                    </div>
                  </li>
                );
              })}
              {!overview && <li className="py-2 text-[11.5px] text-ink-soft">概览数据加载中…</li>}
            </ul>
          </div>

          <div className="border border-line bg-card/50 p-3.5">
            <h3 className="mb-2 font-display text-[14px]">ETF 快照</h3>
            <ul className="divide-y divide-line/50">
              {(overview?.etfs ?? []).map((e) => (
                <li key={e.code} className="grid gap-1 py-2 text-[11.5px] leading-5 min-[700px]:grid-cols-[180px_minmax(0,1fr)]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <b className="text-[12.5px]">{e.name}</b>
                    <span className="num text-[11px] text-ink-soft">{e.code}</span>
                    {e.stale && <DataTag tone="gold">滞后</DataTag>}
                  </div>
                  <div className="text-ink-soft">
                    价格日 <span className="num text-ink">{e.price_date ?? "—"}</span> · 份额日{" "}
                    <span className="num text-ink">{e.shares_date ?? "—"}</span> · PCF{" "}
                    <span className="num text-ink">{e.pcf_date ?? "—"}</span> · 费率{" "}
                    {e.fee_manage != null ? (
                      <span className="num text-ink">{fmtPct(e.fee_manage)} + {fmtPct(e.fee_custody)}</span>
                    ) : (
                      <span className="text-gold">待核</span>
                    )}
                    <br />
                    来源：{e.source ?? "—"}；规模=份额×收盘价（估算），不是基金净资产。
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </SectionBlock>

      <SectionBlock title="口径说明" desc="数据能力与限制如实标注，不虚构历史股息率/分位。">
        <ul className="list-disc space-y-1.5 pl-5 text-[12px] leading-6 text-ink-soft">
          <li>
            PE(TTM) 与 5/10 年分位来自中证指数日线滚动 PE；股息率 DY1 为 D/P1、DY2 为 D/P2 口径，历史股息率序列不可得，仅展示当前快照。
          </li>
          <li>
            ETF 规模 = 份额 × 收盘价（估算），不是基金净资产；PCF 篮子是申赎组合，不等于官方指数权重。
          </li>
          <li>
            标普中国 A 股红利机会（CSPSADRP）仅有手工 factsheet（2025-11-28）与 562060 PCF 篮子，不参与自动分位与趋势带，页面标注“手工”。
          </li>
          <li>
            H30269 新编制于 2026-12-14 生效；当前权重日 2026-11-30 为旧编制/旧样本，生效后需重新抓取。
          </li>
          <li>
            工作簿盈利修正带（底部 5,332–5,420 / 顶部 6,378–6,483）为 2026-10-13 手工快照，非自动刷新，仅对 000922 展示。
          </li>
        </ul>
      </SectionBlock>

      <SectionBlock
        title="刷新记录"
        desc={`最近运行（自动 19:30 / 重试 20:30，来自 /dividend/runs）。下次自动：${fmtDateTime(
          status?.next_run,
        )}。数据刷新请在设置 · 定时任务中启用/调整；不需重启后端。`}
      >
        {(runs ?? []).length === 0 ? (
          <p className="text-[12px] text-ink-soft">暂无刷新记录。</p>
        ) : (
          <ul className="divide-y divide-line/50 border-y border-line/60">
            {(runs ?? []).map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2 text-[11.5px]">
                <span className="num">{fmtDateTime(r.started_at)}</span>
                <span>
                  {(RUN_STATUS_CN[r.status ?? ""] ?? r.status ?? "—")}
                  {r.trigger ? `（${r.trigger === "manual" ? "手动" : r.trigger === "auto" ? "自动" : r.trigger === "retry" ? "重试" : r.trigger}）` : ""}
                  {r.duration_s != null ? ` · ${Math.round(r.duration_s)}s` : ""}
                </span>
                <span className="text-ink-soft">
                  {r.summary?.counts
                    ? `指数 ${r.summary.counts.indices_ok ?? "—"}/${r.summary.counts.indices_total ?? "—"} · ETF ${r.summary.counts.etfs_ok ?? "—"}/${r.summary.counts.etfs_total ?? "—"}`
                    : "—"}
                </span>
                {r.error && <span className="text-bull">{r.error.slice(0, 80)}</span>}
              </li>
            ))}
          </ul>
        )}
      </SectionBlock>

      <SectionBlock
        title="框架文档与工作簿（只读）"
        desc="原有红利研究框架、评分表与量化工作簿保留；工作簿为手工维护，公式不计算、只展示值。"
      >
        <h3 className="mb-2 font-display text-[14px]">框架文档</h3>
        <div className="flex flex-wrap gap-2">
          {(docs.data?.items ?? []).map((d) => (
            <button
              key={d.name}
              onClick={() => setDocName(docName === d.name ? null : d.name)}
              className={`border px-3 py-1.5 text-[12.5px] ${
                docName === d.name
                  ? "border-ink bg-ink text-paper"
                  : "border-line text-ink-soft hover:border-ink"
              } ${d.exists ? "" : "opacity-40"}`}
              disabled={!d.exists}
            >
              {d.title} {d.exists ? "" : "（缺失）"}
            </button>
          ))}
        </div>
        {frameworkDoc && (
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
            {frameworkDoc.rel_path && (
              <span className="text-ink-soft">
                当前路径：<span className="num">{frameworkDoc.rel_path}</span>
              </span>
            )}
            {frameworkDoc.abs_path && (
              <a
                href={`obsidian://open?path=${encodeURIComponent(frameworkDoc.abs_path)}`}
                className="text-accent hover:underline"
              >
                在 Obsidian 打开框架文档 →
              </a>
            )}
          </div>
        )}
        {framework.isLoading && <p className="mt-3 text-[13px] text-ink-soft">加载中…</p>}
        {framework.isError && (
          <p className="mt-3 text-[13px] text-bull">框架文档读取失败：{String(framework.error)}</p>
        )}
        {html && <MarkdownBody html={html} className="mt-5 border-t border-line pt-4" />}

        <h3 className="mb-2 mt-6 font-display text-[14px]">评分表与量化工作簿</h3>
        <div className="mb-3 flex flex-wrap gap-2">
          {(books.data?.items ?? []).map((b) => (
            <button
              key={b.name}
              onClick={() => {
                setBookName(bookName === b.name ? null : b.name);
                setSheet(null);
              }}
              disabled={!b.exists}
              className={`border px-3 py-1.5 text-[12.5px] ${
                bookName === b.name
                  ? "border-ink bg-ink text-paper"
                  : "border-line text-ink-soft hover:border-ink"
              } ${b.exists ? "" : "opacity-40"}`}
            >
              {b.title}
              {b.sheets?.length ? ` · ${b.sheets.length} 表` : ""}
            </button>
          ))}
        </div>

        {bookName && (
          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            {!isPdf &&
              (selectedBook?.sheets ?? []).map((s) => (
                <button
                  key={s}
                  onClick={() => setSheet(s)}
                  className={`border px-2.5 py-1 text-[12px] ${
                    sheet === s
                      ? "border-accent bg-accent text-paper"
                      : "border-line text-ink-soft hover:border-accent"
                  }`}
                >
                  {s}
                </button>
              ))}
            <a
              href={`/api/dividend/files/${encodeURIComponent(bookName)}`}
              className="ml-1 self-center text-[12px] text-accent hover:underline"
            >
              下载原文件 →
            </a>
            {selectedBook?.rel_path && (
              <span className="self-center text-[11.5px] text-ink-soft">
                路径：<span className="num">{selectedBook.rel_path}</span>
              </span>
            )}
            {selectedBook?.abs_path && (
              <a
                href={`obsidian://open?path=${encodeURIComponent(selectedBook.abs_path)}`}
                className="self-center text-[12px] text-accent hover:underline"
              >
                在 Obsidian 打开 →
              </a>
            )}
          </div>
        )}

        {isPdf && bookName && (
          <div>
            <iframe
              title="红利评分表 PDF"
              src={`/api/dividend/files/${encodeURIComponent(bookName)}`}
              className="h-[70vh] w-full border border-line bg-card"
            />
            <p className="mt-2 text-[11.5px] text-ink-soft">
              PDF 只读预览；完整文件可点上方“下载原文件”。
            </p>
          </div>
        )}

        {!isPdf && grid.isLoading && <p className="text-[13px] text-ink-soft">表格加载中…</p>}
        {!isPdf && grid.isError && (
          <p className="text-[13px] text-bull">表格读取失败：{String(grid.error)}</p>
        )}
        {!isPdf && grid.data && (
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
        {!isPdf && grid.data?.truncated && (
          <p className="mt-2 text-[12px] text-ink-soft">
            仅预览前 {grid.data.grid.length} 行 / 40 列，完整内容请下载原文件。
          </p>
        )}
      </SectionBlock>
    </div>
  );
}
