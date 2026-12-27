import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../lib/api";
import { Link } from "react-router-dom";
import { Badge } from "./ui/Badge";
import { IndependentPanel, type IndependentReview } from "./IndependentReview";

export type ResearchAudit = {
  status: "passed" | "review" | "blocked";
  issues: { code: string; level: string; message: string }[];
  structured?: boolean;
  price_date?: string | null;
  price?: number | null;
  currency?: string | null;
  shares?: number | null;
  report_period?: string | null;
  disclosure_date?: string | null;
  adjustment?: string | null;
  method?: string | null;
  score_scheme?: string | null;
  base_value?: number | null;
  margin?: number | null;
  computed_scenarios?: Record<string, number>;
  confidence_mapped?: boolean;
  rating_origin?: string;
  sources?: string[];
  assumptions?: Record<string, unknown>;
  scenarios?: Record<string, unknown>;
  independent_review?: IndependentReview;
};

export const ratingPaused = (a?: ResearchAudit | null) =>
  a?.status === "blocked" || a?.independent_review?.status === "hold";

export type Snapshot = {
  id: number;
  report_id: string;
  report_date: string;
  version: number;
  captured_at: string;
  quality: number | null;
  rating: string | null;
  audit: ResearchAudit;
};

export function AuditBadge({ audit }: { audit?: ResearchAudit | null }) {
  if (!audit) return <Badge>待建索引</Badge>;
  const { status, issues } = audit;
  const legacyOnly = status === "review" && issues.length === 1 && issues[0]?.code === "legacy";
  const disputed = ["review", "hold"].includes(audit.independent_review?.status ?? "");
  return (
    <Badge size="sm" tone={legacyOnly || (status === "passed" && disputed) ? "neutral" : status === "passed" ? "success" : status === "blocked" ? "danger" : "warning"}
      title={legacyOnly ? "旧稿无 research.json，仅按正文提取，不计入待办" : issues.map(i => i.message).join("\n") || "本地数据一致性核验，未核实外部来源"}>
      {legacyOnly ? "旧稿提取" : status === "passed" ? "内部核验通过" : status === "blocked" ? "评级暂缓" : "待复核"}
    </Badge>
  );
}

const fmt = (v: number | null | undefined) =>
  v == null ? "—" : v.toLocaleString("zh-CN", { maximumFractionDigits: 4 });
const percent = (v: number | null | undefined) => v == null ? "—" : (v * 100).toFixed(1) + "%";
const describe = (s: Snapshot) => `${s.report_date} · 第 ${s.version} 版 · 快照 ${s.id}`;
const asText = (v: unknown) => v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v);
const pairs = (s: Snapshot): Record<string, string> => {
  const a = s.audit;
  const rows: Record<string, string> = {
    价格日: a.price_date ?? "—", 币种: a.currency ?? "—", 每股价格: fmt(a.price),
    "股本（亿股）": fmt(a.shares), 复权口径: a.adjustment ?? "—", 财报期末: a.report_period ?? "—",
    公告日: a.disclosure_date ?? "—", 方法: a.method ?? "—", 每股基准价值: fmt(a.base_value),
    安全边际: ratingPaused(a) ? "暂缓" : percent(a.margin), 评级: ratingPaused(a) ? "暂缓" : (s.rating ?? "—"),
    独立复核: a.independent_review?.summary ?? "未运行", 质量分: fmt(s.quality), 评分口径: a.score_scheme ?? "—",
  };
  Object.entries(a.assumptions ?? {}).forEach(([key, value]) => { rows["假设 · " + key] = asText(value); });
  Object.entries(a.scenarios ?? {}).forEach(([key, value]) => {
    const name = ({bear:"悲观", base:"基准", bull:"乐观"} as Record<string,string>)[key] || key;
    if (value && typeof value === "object") {
      for (const [field, v] of Object.entries(value)) rows[name + " · " + field] = asText(v);
    }
  });
  return rows;
};

function Compare({ current, options }: { current: Snapshot; options: Snapshot[] }) {
  const [id, setId] = useState(options[0].id);
  const other = options.find(s => s.id === id) ?? options[0];
  const before = pairs(other);
  const after = pairs(current);
  const a = current.audit, b = other.audit;
  const delta = a.base_value != null && b.base_value != null && a.currency && a.currency === b.currency
    ? a.base_value - b.base_value : null;
  return (
    <details className="mt-3 border-t border-line pt-3">
      <summary className="cursor-pointer font-medium text-accent">对比历史研究 · 另有 {options.length} 份快照</summary>
      <div className="my-3 flex flex-wrap items-center gap-2">
        <label htmlFor="compare-snapshot">参照版本</label>
        <select className="control max-w-full" id="compare-snapshot" value={other.id}
          onChange={e => setId(Number(e.target.value))}>
          {options.map(s => <option key={s.id} value={s.id}>{describe(s)}</option>)}
        </select>
        <a href={`/api/reports/${other.report_id}/snapshots/${other.id}`} target="_blank" rel="noreferrer" className="text-accent hover:underline">查看保存的原文 ↗</a>
      </div>
      <p className="text-ink-soft">当前版本 · {describe(current)}。高亮行表示字段发生变化。快照记录索引时的正文与核验数据。</p>
      <p className="my-1 font-medium">
        {delta === null ? "缺少同币种基准值，暂不计算差额。" : `每股基准价值较参照版 ${delta > 0 ? "+" : ""}${fmt(delta)} ${a.currency}。`}
        {(!a.method || a.method !== b.method) && "估值方法不同或未注明，差额不能直接归因于基本面变化。"}
        {(!a.score_scheme || a.score_scheme !== b.score_scheme) && "评分口径不同或不明，分数不可直接比较。"}
      </p>
      <table className="mt-3 w-full table-fixed break-words text-left">
        <thead><tr><th className="w-[27%] py-2">字段</th><th>参照版</th><th>当前版</th></tr></thead>
        <tbody>{Array.from(new Set([...Object.keys(before), ...Object.keys(after)])).map(key => (
          <tr key={key} className={`border-t border-line ${before[key] !== after[key] ? "bg-accent/5 text-accent" : ""}`}>
            <th className="py-1.5 pr-2 font-medium">{key}</th>
            <td className="pr-2">{before[key] ?? "—"}</td><td>{after[key] ?? "—"}</td>
          </tr>
        ))}</tbody>
      </table>
    </details>
  );
}

export type Check = {id: number; note: string; closed: boolean; checked_at: string; snapshot_id: number};

function ManualCheck({ id, snapshot, checked, history }: {
  id: string; snapshot: number; checked: boolean; history: Check[];
}) {
  const [note, setNote] = useState("");
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: () => api(`/reports/${id}/checks`, {
      method: "POST", body: JSON.stringify({snapshot_id: snapshot, note, closed: !checked}),
    }),
    onSuccess: async () => {
      setNote("");
      await qc.invalidateQueries({predicate: q => String(q.queryKey[0]).startsWith("report")});
    },
  });
  return (
    <details className="mt-3 border-t border-line pt-3">
      <summary className="cursor-pointer font-medium text-accent">
        {checked ? "已人工复核 · 查看记录或重新打开" : "登记人工复核"}{history.length ? ` · ${history.length} 条记录` : ""}
      </summary>
      <form className="mt-3" onSubmit={e => { e.preventDefault(); if (note.trim() && !save.isPending) save.mutate(); }}>
        <p className="mb-2 text-ink-soft">复核后本版移出首页待办，保留自动核验提示和评级限制。修订后的新快照需重新核查。</p>
        <textarea aria-label="复核依据" className="control min-h-20" value={note} onChange={e => setNote(e.target.value)}
          required maxLength={1200} placeholder={checked ? "重新打开的原因" : "已核对的证据、仍有的疑点与结论"} />
        <button type="submit" className="btn btn-outline mt-2" disabled={!note.trim() || save.isPending}>
          {checked ? "重新加入待办" : "保存复核记录"}
        </button>
        {save.isError && <span className="ml-3 text-danger">{apiErrorMessage(save.error)}</span>}
      </form>
      {history.map(h => <p key={h.id} className="mt-3 whitespace-pre-wrap break-words">
        <span className="text-ink-soft">{h.checked_at.replace("T"," ")} · 快照 {h.snapshot_id} · {h.closed ? "已复核" : "重新打开"}　</span>{h.note}
      </p>)}
    </details>
  );
}

export function AuditPanel({ report }: { report: {
  id: string; audit?: ResearchAudit | null; snapshot_id?: number; snapshots?: Snapshot[];
  checked?: boolean; checks?: Check[]; invalid?: boolean;
} }) {
  const a = report.audit;
  const snapshots = report.snapshots ?? [];
  const current = snapshots.find(s => s.id === report.snapshot_id);
  const idx = snapshots.findIndex(s => s.id === report.snapshot_id);
  const others = [...snapshots.slice(idx + 1), ...snapshots.slice(0, idx)];
  if (!a) return <p className="mb-4 text-sm text-ink-soft">尚未核验，请在研报库刷新索引。</p>;
  const cases = a.computed_scenarios;
  const review = a.independent_review;
  const needsCheck = a.status !== "passed" || review?.status === "hold" || review?.status === "review";
  const issues = [...a.issues].sort((x, y) => Number(x.code === "legacy") - Number(y.code === "legacy")
     || Number(y.level === "blocked") - Number(x.level === "blocked"));
  return (
    <section className="mb-5 rounded-[var(--radius-panel)] border border-line bg-panel p-4 text-[12px] leading-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-[15px] font-semibold">研究核验</h2>
        <AuditBadge audit={a} />
        <span className="text-ink-soft">{a.structured ? "结构化记录" : "旧稿提取"} · 以报告日为准</span>
        <Link className="btn btn-primary ml-auto" to={`/tracking?report=${report.id}`}>跟踪这家公司 →</Link>
      </div>
      <dl className="my-3 grid grid-cols-2 gap-3 min-[720px]:grid-cols-4">
        {[
          ["价格日", a.price_date], ["每股价格", fmt(a.price)], ["基准价值 / 股", fmt(a.base_value)],
          ["安全边际", report.invalid || ratingPaused(a) ? "暂缓" : percent(a.margin)],
          ["股本（亿股）", fmt(a.shares)], ["币种 / 复权", (a.currency ?? "—") + " · " + (a.adjustment ?? "—")],
          ["公告日", a.disclosure_date], ["估值方法", a.method],
        ].map(([label,value]) => <div key={label}><dt className="text-ink-soft">{label}</dt><dd className="num break-words font-medium">{value ?? "—"}</dd></div>)}
      </dl>
      {cases && Object.keys(cases).length > 0 && (
        <p className="mb-2">情景复算（每股）　悲观 {fmt(cases.bear)}　基准 {fmt(cases.base)}　乐观 {fmt(cases.bull)}</p>
      )}
      {issues.length > 0 && <div className="rounded-[var(--radius-control)] bg-paper-deep/60 p-3">
        <p className={a.status === "blocked" ? "font-medium text-danger" : "font-medium"}>{issues[0].message}</p>
        {issues.length > 1 && <details className="mt-1">
          <summary className="cursor-pointer text-accent">另有 {issues.length - 1} 项核查说明</summary>
          <ul className="ml-4 list-disc">{issues.slice(1).map((i, k) => <li key={k} className="break-words">{i.message}</li>)}</ul>
        </details>}
      </div>}
      {ratingPaused(a) && <p className="mt-2 text-danger">评级与安全边际已暂停展示。下方原始报告和附件保留出稿时的表述，仅供追溯。</p>}
      {a.structured && <details className="mt-2 break-words"><summary className="cursor-pointer text-accent">关键假设与引用来源</summary>
        {Object.entries(a.assumptions ?? {}).map(([k,v]) => <p key={k}>{k}　{asText(v)}</p>)}
        <ul className="ml-4 list-disc">{a.sources?.map((v,i) => <li key={i}>{v}</li>)}</ul>
      </details>}
      <p className="mt-2 text-[11px] text-ink-soft">内部核验仅检查归档内容的一致性。未联网验证原始披露，未在 Excel 中重算全表。缺少的数据以横线标示。</p>
      <IndependentPanel key={report.id} id={report.id} snapshot={report.snapshot_id} review={review} structured={a.structured} />
      {current && others.length > 0 && <Compare key={`compare-${current.id}`} current={current} options={others} />}
      {current && (needsCheck || !!report.checks?.length) && <ManualCheck key={`manual-${current.id}`}
        id={report.id} snapshot={current.id} history={report.checks ?? []} checked={!!report.checked} />}
    </section>
  );
}
