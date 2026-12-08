import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { api } from "../lib/api";

type ReportItem = {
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
};

const MARKETS = ["全部", "A股", "港股", "美股", "韩股"];

const RATING_TONE: Record<string, string> = {
  便宜: "text-bear border-bear",
  合理偏低: "text-bear border-bear",
  合理: "text-accent border-accent",
  合理偏贵: "text-gold border-gold",
  昂贵: "text-bull border-bull",
  买入: "text-bear border-bear",
  增持: "text-bear border-bear",
  中性: "text-accent border-accent",
  减持: "text-bull border-bull",
  卖出: "text-bull border-bull",
};

export default function Reports() {
  const qc = useQueryClient();
  const [market, setMarket] = useState("全部");
  const [q, setQ] = useState("");

  const params = new URLSearchParams();
  if (market !== "全部") params.set("market", market);
  if (q.trim()) params.set("q", q.trim());

  const list = useQuery({
    queryKey: ["reports", market, q],
    queryFn: () => api<{ items: ReportItem[] }>(`/reports?${params.toString()}`),
  });

  const scan = useMutation({
    mutationFn: () =>
      api<{ scanned: number; db_after: number; skipped_count: number }>("/reports/scan", {
        method: "POST",
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["reports"] }),
  });

  return (
    <div>
      <PageHeader
        seal="档"
        title="研报库"
        sub="历史研究（大土豆 29 家）与工坊产出，统一索引。"
        right={
          <button
            onClick={() => scan.mutate()}
            disabled={scan.isPending}
            className="border-2 border-ink px-4 py-1.5 text-[12.5px] hover:bg-ink hover:text-paper disabled:opacity-50"
          >
            {scan.isPending ? "索引中…" : "刷新索引"}
          </button>
        }
      />

      {scan.isSuccess && (
        <p className="mb-4 text-[12.5px] text-bear">
          索引完成：共 {scan.data.scanned} 份报告入库（跳过 {scan.data.skipped_count} 个非标准目录）。
        </p>
      )}
      {scan.isError && (
        <p className="mb-4 border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
          索引失败：{String(scan.error)}
        </p>
      )}

      <div className="mb-5 flex flex-wrap items-center gap-2">
        {MARKETS.map((m) => (
          <button
            key={m}
            onClick={() => setMarket(m)}
            className={`border px-3 py-1 text-[12.5px] ${
              market === m
                ? "border-ink bg-ink text-paper"
                : "border-line text-ink-soft hover:border-ink"
            }`}
          >
            {m}
          </button>
        ))}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜索公司 / 代码"
          className="ml-auto w-56 border-2 border-ink bg-card px-3 py-1 text-[13px] outline-none"
        />
      </div>

      {list.isLoading && (
        <div className="space-y-2">
          {[...Array(8)].map((_, i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
      )}
      {list.isError && (
        <EmptyState title="索引未建立" hint="点击右上角「刷新索引」扫描库内报告目录。" />
      )}

      {list.data && list.data.items.length === 0 && (
        <EmptyState
          title="暂无报告"
          hint="点击「刷新索引」把大土豆历史输出与 06_估值系统 的研报收进台账。"
        />
      )}

      {list.data && list.data.items.length > 0 && (
        <table className="w-full border-t border-line text-[13px]">
          <thead>
            <tr className="border-b border-line text-left text-ink-soft">
              <th className="py-2">报告日</th>
              <th>公司</th>
              <th>代码</th>
              <th>市场</th>
              <th>评级</th>
              <th className="num">质量分</th>
              <th>置信度</th>
              <th>来源</th>
              <th className="text-right">阅读</th>
            </tr>
          </thead>
          <tbody>
            {list.data.items.map((r) => (
              <tr key={r.id} className="border-b border-line/60 transition-colors hover:bg-paper-deep/40">
                <td className="num py-2">{r.report_date}</td>
                <td className="font-medium">{r.name}</td>
                <td className="num text-ink-soft">{r.code}</td>
                <td>{r.market}</td>
                <td>
                  {r.rating ? (
                    <span
                      className={`inline-block border px-1.5 py-0.5 text-[11.5px] ${
                        RATING_TONE[r.rating] ?? "border-line text-ink-soft"
                      }`}
                    >
                      {r.rating}
                    </span>
                  ) : (
                    <span className="text-ink-soft/50">—</span>
                  )}
                </td>
                <td className="num">{r.quality ?? "—"}</td>
                <td>{r.confidence ?? "—"}</td>
                <td className="text-[12px] text-ink-soft">{r.source === "history" ? "大土豆" : "工坊"}</td>
                <td className="text-right">
                  <Link to={`/reports/${r.id}`} className="text-accent hover:underline">
                    阅读 →
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
