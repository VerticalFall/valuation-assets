import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../lib/api";
import { Badge, type BadgeTone } from "./ui/Badge";
import { Icon } from "./ui/Icon";

type Finding = {
  code: string;
  level: "hold" | "review" | "info";
  title: string;
  evidence: string;
  impact: string;
  action: string;
  line?: number;
  sources?: { label: string; url: string }[];
};

export type IndependentReview = {
  version: string;
  status: "hold" | "review" | "clear" | "unavailable";
  summary: string;
  findings: Finding[];
  metrics: { label: string; value: string; note: string }[];
  coverage: { label: string; status: "checked" | "partial" | "missing"; note: string }[];
};

const outcomes: Record<IndependentReview["status"], [BadgeTone, string]> = {
  hold: ["danger", "独立复核 · 评级暂缓"],
  review: ["warning", "独立复核 · 有疑点"],
  clear: ["neutral", "已查项无分歧"],
  unavailable: ["neutral", "复核资料不足"],
};
const severity = {
  hold: ["danger", "重要分歧", 0],
  review: ["warning", "待核实", 1],
  info: ["neutral", "提示", 2],
} as const;
const coverageLabels = { checked: "已查", partial: "部分已查", missing: "未覆盖" };

export function IndependentBadge({ review }: { review?: IndependentReview }) {
  if (!review) return <Badge size="sm">尚未独立复核</Badge>;
  const [tone, label] = outcomes[review.status];
  return <Badge size="sm" tone={tone} title={review.summary}>{label}</Badge>;
}

// 引用复核当时的快照，避免原文件修订后行号错位。
function OriginalLine({ id, snapshot, line }: { id: string; snapshot: number; line: number }) {
  const [open, setOpen] = useState(false);
  const source = useQuery({
    queryKey: ["snapshot-lines", id, snapshot],
    queryFn: async () => {
      const res = await fetch(`/api/reports/${id}/snapshots/${snapshot}`);
      if (!res.ok) throw new Error("快照读取失败");
      return (await res.text()).split(/\r?\n/);
    },
    enabled: open,
    staleTime: Infinity,
    retry: false,
  });
  return (
    <div className="mt-1">
      <button type="button" className="inline-flex items-center gap-1 py-1 text-accent hover:underline"
        aria-expanded={open} onClick={() => setOpen(v => !v)}>
        原文第 {line} 行 <Icon name={open ? "chevron-up" : "chevron-down"} size={13} />
      </button>
      {open && <blockquote className="border-l-2 border-line pl-3 text-ink-soft">
        {source.isLoading ? "读取快照中…" : source.data?.[line - 1] || "未能定位该行，请查看完整快照。"}
        <a href={`/api/reports/${id}/snapshots/${snapshot}`} target="_blank" rel="noreferrer"
          className="ml-2 inline-block text-accent hover:underline">完整快照 ↗</a>
      </blockquote>}
    </div>
  );
}

function FindingRow({ id, snapshot, item, expand }: {
  id: string; snapshot?: number; item: Finding; expand: boolean;
}) {
  const [tone, label] = severity[item.level];
  return (
    <details data-finding={item.code} open={expand} className="border-t border-line">
      <summary className="cursor-pointer py-2.5 font-medium">
        <Badge size="sm" tone={tone} className="mr-2">{label}</Badge>
        {item.title}
      </summary>
      <dl className="grid gap-x-3 gap-y-1.5 pb-3 min-[520px]:grid-cols-[auto_1fr]">
        <dt className="text-ink-soft">核查依据</dt>
        <dd className="min-w-0">
          {item.evidence}
          {snapshot && item.line && item.line > 0
            ? <OriginalLine id={id} snapshot={snapshot} line={item.line} /> : null}
          {item.sources?.length ? (
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {item.sources.map((s, k) => /^https?:\/\//i.test(s.url)
                ? <a key={k} href={s.url} target="_blank" rel="noreferrer"
                    className="inline-flex min-w-0 items-center gap-1 text-accent hover:underline">
                    <span>{s.label}</span><Icon name="external" size={13} />
                  </a>
                : <span key={k}>{s.label}</span>)}
            </div>
          ) : null}
        </dd>
        <dt className="text-ink-soft">判断影响</dt><dd>{item.impact}</dd>
        <dt className="text-ink-soft">建议处理</dt><dd className="font-medium">{item.action}</dd>
      </dl>
    </details>
  );
}

export function IndependentPanel({ id, snapshot, review, structured }: {
  id: string; snapshot?: number; review?: IndependentReview; structured?: boolean;
}) {
  const qc = useQueryClient();
  const refresh = useMutation({
    mutationFn: () => api(`/reports/${id}/independent-review`, {
      method: "POST", body: JSON.stringify({ snapshot_id: snapshot }),
    }),
    onSuccess: () => qc.invalidateQueries({
      predicate: q => /^(report|job|tracking|research-jobs)/.test(String(q.queryKey[0])),
    }),
  });
  if (!structured && !review) {
    return <p className="mt-3 border-t border-line pt-3 text-ink-soft">
      旧稿尚未独立复核。补齐 research.json 后刷新索引，可核对估值依据。
    </p>;
  }
  const findings = [...(review?.findings ?? [])].sort((a, b) => severity[a.level][2] - severity[b.level][2]);
  const gaps = review?.coverage.filter(c => c.status !== "checked").length ?? 0;
  return (
    <section data-independent-review={review?.status ?? "pending"} aria-label="独立投研复核"
      className="mt-4 min-w-0 border-t border-line pt-4 [overflow-wrap:anywhere]">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-[15px] font-semibold">独立投研复核</h3>
        <IndependentBadge review={review} />
        <span className="text-[11px] text-ink-soft">
          {review && <>规则 {review.version} · </>}快照 {snapshot ?? "—"}
        </span>
        {snapshot && structured && (
          <button className="btn btn-outline ml-auto px-3 py-1 text-[12px]" type="button"
            data-report-action="independent-review" disabled={refresh.isPending}
            title="仅用本地资料重新复核，保留原报告" onClick={() => refresh.mutate()}>
            <Icon name="refresh" size={13} />
            {refresh.isPending ? "复核中…" : review ? "重新复核" : "运行独立复核"}
          </button>
        )}
      </header>
      {refresh.isError && <p className="mt-2 text-danger" role="alert">
        {apiErrorMessage(refresh.error, "独立复核失败")} 请刷新后核对当前版本。
      </p>}
      {refresh.isSuccess && <p className="mt-2 text-accent" role="status">独立复核已更新</p>}
      <p className="my-2.5 text-[13px] leading-6">
        {review?.summary || "尚无独立复核结果。请运行复核或刷新研报库索引。"}
      </p>
      {review && <>
        {findings.map((item, i) => (
          <FindingRow key={`${snapshot}-${item.code}-${i}`} id={id} snapshot={snapshot}
            item={item} expand={i === 0 && item.level !== "info"} />
        ))}
        {review.metrics.length > 0 && (
          <details data-review-metrics className="border-t border-line">
            <summary className="cursor-pointer py-2.5 font-medium text-accent">
              关键试算 · {review.metrics.length} 项
            </summary>
            <dl className="mb-3 grid gap-px overflow-hidden rounded-[var(--radius-control)] border border-line bg-line min-[680px]:grid-cols-2">
              {review.metrics.map((m, i) => (
                <div className="min-w-0 bg-card px-3 py-2.5 min-[680px]:[&:last-child:nth-child(odd)]:col-span-2" key={i}>
                  <dt className="text-ink-soft">{m.label}</dt>
                  <dd className="num my-0.5 text-[14px] font-medium">{m.value}</dd>
                  {m.note && <dd className="text-ink-soft">{m.note}</dd>}
                </div>
              ))}
            </dl>
          </details>
        )}
        <details data-review-coverage className="border-t border-line">
          <summary className="cursor-pointer py-2.5 font-medium text-accent">
            复核范围 · {review.coverage.length} 项{gaps > 0 && <span className="text-warning"> · {gaps} 项资料不全</span>}
          </summary>
          <ul className="space-y-2 pb-2">
            {review.coverage.map((c, i) => (
              <li key={i}>
                <Badge size="sm" tone={c.status === "checked" ? "accent" : "warning"}>{coverageLabels[c.status]}</Badge>
                <span className="mx-2 font-medium">{c.label}</span>
                <span className="text-ink-soft">{c.note}</span>
              </li>
            ))}
          </ul>
        </details>
        <p className="text-[11.5px] text-ink-soft">
          仅核对本地可用的披露摘录和估值输入。未覆盖项、因果解释及经营判断仍需人工查证。
        </p>
      </>}
    </section>
  );
}
