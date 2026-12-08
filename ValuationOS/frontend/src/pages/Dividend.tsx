import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { Stamp } from "../components/Stamp";
import { api } from "../lib/api";
import { renderPlainMarkdown } from "../lib/markdown";

type Doc = { title: string; name: string; exists: boolean; sheets?: string[] };
type Grid = {
  file: string;
  sheet: string;
  rows: number;
  cols: number;
  grid: (string | number | boolean)[][];
  truncated: boolean;
  sheets: string[];
};

export default function Dividend() {
  const [docName, setDocName] = useState<string | null>(null);
  const [bookName, setBookName] = useState<string | null>(null);
  const [sheet, setSheet] = useState<string | null>(null);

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

  const grid = useQuery({
    queryKey: ["dividend-grid", bookName, sheet],
    queryFn: () =>
      api<Grid>(
        `/dividend/workbooks/${encodeURIComponent(bookName!)}/xlsx?sheet=${encodeURIComponent(sheet!)}`,
      ),
    enabled: Boolean(bookName && sheet),
    retry: 0,
  });

  const html = useMemo(
    () => (framework.data ? renderPlainMarkdown(framework.data) : ""),
    [framework.data],
  );

  return (
    <div>
      <PageHeader
        seal="息"
        title="红利专区"
        sub="红利不是高股息率一个标签，而是可持续现金流 + 可比较总回报 + 可组合风险。"
        right={<Stamp text="M5 已接通" tone="gold" />}
      />

      <section className="mb-10">
        <h2 className="mb-3 font-display text-lg">框架文档</h2>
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
        <a
          href={`obsidian://open?vault=Obsidian%20Vault&file=${encodeURIComponent("大土豆开源最新文件/红利专区/00-红利研究框架.md")}`}
          className="mt-3 inline-block text-[12.5px] text-accent hover:underline"
        >
          在 Obsidian 打开框架文档 →
        </a>
        {framework.isLoading && <p className="mt-3 text-[13px] text-ink-soft">加载中…</p>}
        {framework.isError && (
          <p className="mt-3 text-[13px] text-bull">框架文档读取失败：{String(framework.error)}</p>
        )}
        {html && (
          <div className="report-md mt-5 border-t border-line pt-4" dangerouslySetInnerHTML={{ __html: html }} />
        )}
      </section>

      <section>
        <h2 className="mb-3 font-display text-lg">评分表与量化工作簿（只读）</h2>
        <div className="mb-4 flex flex-wrap gap-2">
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
          <div className="mb-3 flex flex-wrap gap-1">
            {(books.data?.items.find((b) => b.name === bookName)?.sheets ?? []).map((s) => (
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
              className="ml-2 self-center text-[12px] text-accent hover:underline"
            >
              下载原文件 →
            </a>
            <a
              href={`obsidian://open?vault=Obsidian%20Vault&file=${encodeURIComponent(`大土豆开源最新文件/红利专区/${bookName}`)}`}
              className="ml-2 self-center text-[12px] text-accent hover:underline"
            >
              在 Obsidian 打开 →
            </a>
          </div>
        )}

        {grid.isLoading && <p className="text-[13px] text-ink-soft">表格加载中…</p>}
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
      </section>
    </div>
  );
}
