import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../lib/api";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { Skeleton } from "../components/Skeleton";
import { Badge } from "../components/ui/Badge";
import { Panel } from "../components/ui/Panel";
import { Icon } from "../components/ui/Icon";
import { Segmented } from "../components/ui/Segmented";

type Report = { id: string; code: string; report_date: string; version: number; snapshot_id: number | null };
type Source = Report & { name: string; audit?: { assumptions?: Record<string, unknown>; status?: string } };
type Suggestion = { metric: string; invalidation: string };
type RecordBase = {
  id: number; created_at: string; evidence: string; next_date: string | null;
  report_id: string | null; snapshot_id: number | null;
};
type Review = RecordBase & {
  sequence: number; verdict: string; reason: string;
  actual: number | null; delta: number | null; delta_pct: number | null;
};
type Thesis = RecordBase & {
  thesis: string; invalidation: string; metric: string; period: string; unit: string;
  forecast: number | null; due: boolean; archived: boolean; reviews: Review[];
};
type Watch = {
  id: number; code: string; name: string; archived: boolean;
  reports: Report[]; has_update: boolean; due_count: number; theses: Thesis[];
};
type Board = {
  today: string; watch_count: number; due_count: number; update_count: number; items: Watch[];
};
type Filter = "active" | "due" | "updates" | "archived";
const formGrid = "grid gap-x-3 gap-y-3 sm:grid-cols-2";
const note = "text-[12px] leading-5 text-ink-soft";
const textBox = "control min-h-[74px] resize-y";

function reportRef(report: Report) {
  return { report_id: report.id, snapshot_id: report.snapshot_id };
}

function useWrite() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body, method = "POST" }: { path: string; body: object; method?: string }) =>
      api<{ id: number }>(`/tracking/${path}`, { method, body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["tracking"] }),
  });
}

function ErrorText({ error }: { error: unknown }) {
  return error ? <p role="alert" className="my-2 text-[13px] text-danger">{apiErrorMessage(error, "保存失败，请核对输入或刷新重试")}</p> : null;
}

function Field({ title, children }: { title: string; children: ReactNode }) {
  return <label className="block min-w-0 text-[12px] leading-6 text-ink-soft">
    {title}{children}
  </label>;
}

function SourceLink({ item }: { item: RecordBase }) {
  if (!item.report_id) return null;
  return <span className="text-[12px] text-accent">
    <Link className="hover:underline" to={`/reports/${item.report_id}`}>来源研报</Link>
    {item.snapshot_id != null && <a className="ml-2 hover:underline" target="_blank" rel="noreferrer"
      href={`/api/reports/${item.report_id}/snapshots/${item.snapshot_id}`}>建档快照 #{item.snapshot_id} ↗</a>}
  </span>;
}

function amount(n: number | null, unit: string, signed = false) {
  if (n == null) return "—";
  return `${signed && n > 0 ? "+" : ""}${n.toLocaleString("zh-CN", { maximumSignificantDigits: 8 })}${unit}`;
}

function AddWatch({ report, onAdd, onClose }: {
  report?: Source; onAdd: (id: number) => void; onClose: () => void;
}) {
  const save = useWrite();
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const body = report ? { report: reportRef(report) } : Object.fromEntries(new FormData(e.currentTarget));
    save.mutate({ path: "watches", body }, { onSuccess: ({ id }) => onAdd(id) });
  }
  return <Panel title={report ? "从研报建立跟踪" : "添加自选"} className="mb-5">
    <form onSubmit={submit}>
      {!report && (
        <ol className="mb-3 grid gap-1 rounded-[var(--radius-control)] bg-paper-deep/40 px-3 py-2 text-[12px] leading-5 text-ink-soft sm:grid-cols-3">
          <li>① 从研报或上方手动添加自选，建立关注公司</li>
          <li>② 记录投资假设、验证指标与失效条件</li>
          <li>③ 到期填入实际值，对比预测看偏差</li>
        </ol>
      )}
      {report ? <div className="mb-3">
        <b>{report.name}</b> · {report.code}
        <Link to={`/reports/${report.id}`} className="ml-3 text-[13px] text-accent">
          {report.report_date} 第 {report.version} 版
        </Link>
        <p className={note}>确认关注后可引用这份研报，记录验证指标与失效条件。</p>
      </div> : <div className={formGrid}>
        <Field title="证券代码"><input className="control" name="code" required maxLength={16} placeholder="600519.SH、00700.HK、AAPL" /></Field>
        <Field title="公司名称"><input className="control" name="name" required maxLength={80} placeholder="输入公司简称" /></Field>
      </div>}
      <ErrorText error={save.error} />
      <div className="mt-3 flex gap-2">
        <button className="btn btn-primary" disabled={save.isPending}>确认关注</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>取消</button>
      </div>
    </form>
  </Panel>;
}

function AssumptionForm({ watch, item, source, onClose }: {
  watch: Watch; item?: Thesis; source?: Source; onClose: () => void;
}) {
  const save = useWrite();
  const [thesis, setThesis] = useState("");
  const [numeric, setNumeric] = useState(false);
  const [expectedReviews] = useState(item?.reviews.length);
  const [draft, setDraft] = useState<Suggestion>({ metric: "", invalidation: "" });
  const [ref, setRef] = useState(source && !item ? JSON.stringify(reportRef(source)) : "");
  const selected = watch.reports.find(r => JSON.stringify(reportRef(r)) === ref);
  const suggestions = useQuery({
    queryKey: ["tracking", "suggestions", ref],
    enabled: !item && selected?.snapshot_id != null,
    queryFn: () => api<{ items: Suggestion[] }>(`/tracking/reports/${selected!.id}/suggestions?snapshot_id=${selected!.snapshot_id}`),
  });
  const choices = Object.entries(source?.audit?.assumptions ?? {}).filter(([, v]) =>
    typeof v === "string" || typeof v === "number"
  ).slice(0, 8);
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    const report = ref ? JSON.parse(ref) : null;
    const body = item
      ? { ...fields, report, actual: fields.actual ? Number(fields.actual) : null,
          next_date: fields.next_date || null, expected_reviews: expectedReviews }
      : { ...fields, report, forecast: fields.forecast ? Number(fields.forecast) : null };
    save.mutate({
      path: item ? `theses/${item.id}/reviews` : `watches/${watch.id}/theses`,
      body,
    }, { onSuccess: onClose });
  }
  return <form onSubmit={submit} className="mt-4 space-y-3 rounded-[var(--radius-control)] border border-line bg-paper-deep/30 p-4">
    <h3 className="font-medium">{item ? "追加复核" : "记录待验证假设"}</h3>
    {watch.reports.length > 0 && <Field title="关联研报（可选）">
      <select className="control" value={ref} onChange={e => setRef(e.target.value)}>
        <option value="">不关联</option>
        {ref && !selected && <option value={ref}>原研报已更新，请重新核对</option>}
        {watch.reports.map(r => <option key={r.id} value={JSON.stringify(reportRef(r))}>
          {r.report_date} · 第 {r.version} 版{r.snapshot_id != null && ` · #${r.snapshot_id}`}
        </option>)}
      </select>
    </Field>}
    {item ? <>
      <div className={formGrid}>
        <Field title="证据对假设的影响">
          <select className="control" name="verdict" defaultValue="暂不确定">
            {["支持", "反驳", "暂不确定", "无关"].map(v => <option key={v}>{v}</option>)}
          </select>
        </Field>
        {item.unit && <Field title={`实际值（${item.period} ${item.unit}，未披露可留空）`}>
          <input className="control" name="actual" type="number" step="any" placeholder={item.metric} />
        </Field>}
      </div>
      <Field title="核查证据"><textarea className={textBox} name="evidence" maxLength={1500} required placeholder="财报页码、公告日期、数据出处或原文链接" /></Field>
      <Field title="偏差原因与判断修订"><textarea className={textBox} name="reason" maxLength={1500} required placeholder="哪些判断需要修订？若维持原判断，请记下依据。" /></Field>
      <Field title="下次核查日（留空暂停提醒）"><input className="control" name="next_date" type="date" /></Field>
    </> : <>
      {source && selected?.id === source.id && choices.length > 0 && <div className="flex flex-wrap gap-2">
        <p className={`w-full ${note}`}>从研报假设中选择并自行核实</p>
        {choices.map(([k, v]) => <button type="button" key={k} className="btn btn-sm btn-outline !whitespace-normal"
          onClick={() => setThesis(`${k} ${v}`.slice(0, 1500))}>{k} {String(v).slice(0, 45)}</button>)}
      </div>}
      {!!suggestions.data?.items.length && <Field title="从关联研报提取监控项（选择后替换指标和失效条件，请核实原文）">
        <select className="control" value="" onChange={e => setDraft(suggestions.data.items[Number(e.target.value)])}>
          <option value="" disabled>选择一条监控项</option>
          {suggestions.data.items.map((s, i) => <option key={i} value={i}>{s.metric} · {s.invalidation}</option>)}
        </select>
      </Field>}
      <Field title="投资逻辑 / 假设"><textarea className={textBox} name="thesis" required maxLength={1500} value={thesis}
        onChange={e => setThesis(e.target.value)} placeholder="写下一个可以验证的判断，如原料降价预计带动毛利率回升" /></Field>
      <Field title="失效条件"><input className="control" name="invalidation" required maxLength={1000}
        value={draft.invalidation} onChange={e => setDraft({ ...draft, invalidation: e.target.value })} placeholder="什么变化会推翻你的判断？" /></Field>
      <div className={formGrid}>
        <Field title="核查指标"><input className="control" name="metric" maxLength={100} required
          value={draft.metric} onChange={e => setDraft({ ...draft, metric: e.target.value })} placeholder="如毛利率" /></Field>
        <Field title="首次核查日"><input className="control" name="due_date" type="date" required /></Field>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field title="预测期间"><input className="control" name="period" required={numeric} maxLength={64} placeholder="如 2027Q1" /></Field>
        <Field title="原始预测值"><input className="control" name="forecast" type="number" step="any"
          onChange={e => setNumeric(e.target.value !== "")} placeholder="定性判断留空" /></Field>
        <Field title="指标单位"><input className="control" name="unit" required={numeric} maxLength={24} placeholder="如 %、亿元" /></Field>
      </div>
      <p className={note}>数值预测需同时填期间和单位。预测保存后保留原值，后续可追加复核或另建假设。</p>
      <Field title="初始证据（可选）"><input className="control" name="evidence" maxLength={1500} placeholder="报告章节、历史数据、公告链接" /></Field>
    </>}
    <ErrorText error={save.error} />
    <div className="flex flex-wrap gap-2">
      <button className="btn btn-primary" disabled={save.isPending}>{item ? "保存复核" : "保存假设"}</button>
      <button className="btn btn-ghost" type="button" onClick={onClose}>取消</button>
    </div>
  </form>;
}

function ReviewTimeline({ item }: { item: Thesis }) {
  if (!item.reviews.length) return null;
  return <details className="mt-3 border-t border-line/60 pt-3">
    <summary className="cursor-pointer text-[13px] text-accent">复盘记录 · {item.reviews.length} 次</summary>
    <ol className="mt-3 space-y-4 border-l border-line pl-4 text-[13px]">
      {item.reviews.slice().reverse().map(r => <li key={r.id}>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={r.verdict === "支持" ? "success" : r.verdict === "反驳" ? "warning" : "neutral"}>{r.verdict}</Badge>
          <span className={note}>第 {r.sequence} 次 · {r.created_at.slice(0, 16).replace("T", " ")} · {r.next_date ? `约定 ${r.next_date} 核查` : "暂停提醒"}</span>
        </div>
        {item.unit && <p className="num my-1">实际 {amount(r.actual, item.unit)}　偏差 {amount(r.delta, item.unit === "%" ? " 个百分点" : item.unit, true)}　相对偏差 {amount(r.delta_pct, "%", true)}</p>}
        <p className="mt-1 whitespace-pre-wrap"><span className="text-ink-soft">证据　</span>{r.evidence}</p>
        <p className="whitespace-pre-wrap"><span className="text-ink-soft">判断　</span>{r.reason}</p>
        <SourceLink item={r} />
      </li>)}
    </ol>
    {item.forecast != null && <p className={`mt-3 ${note}`}>偏差 = 实际值 − 原始预测值。相对偏差以预测绝对值为分母，零预测或未披露时不计算。</p>}
  </details>;
}

function ThesisCard({ item, watch }: { item: Thesis; watch: Watch }) {
  const [reviewing, setReviewing] = useState(false);
  const save = useWrite();
  const last = item.reviews.at(-1);
  return <Panel className="mt-3 text-sm">
    <div className="flex flex-wrap items-center gap-2">
      {item.archived ? <Badge>假设已归档</Badge> : <>
        <Badge tone={item.due ? "warning" : "neutral"}>
          {item.next_date ? `${item.due ? "到期" : "下次核查"} ${item.next_date}` : "提醒已暂停"}
        </Badge>
        <Badge tone="outline">{last?.verdict ?? "未复核"}</Badge>
      </>}
      <span className={note}>{item.created_at.slice(0, 10)} 建立</span>
      <SourceLink item={item} />
    </div>
    <h3 className="my-3 whitespace-pre-wrap font-display text-[16px] font-semibold">{item.thesis}</h3>
    <p><span className="text-ink-soft">失效条件　</span>{item.invalidation}</p>
    {item.evidence && <p className="mt-1"><span className="text-ink-soft">初始证据　</span>{item.evidence}</p>}
    <div className="mt-3 grid grid-cols-2 gap-3 rounded-[var(--radius-control)] bg-paper-deep/60 p-3 sm:grid-cols-4">
      <div className="text-[13px]">{item.metric}<p className={note}>{item.period}</p></div>
      <div><p className={note}>原始预测</p><b className="num">{amount(item.forecast, item.unit)}</b></div>
      <div><p className={note}>本次实际</p><b className="num">{amount(last?.actual ?? null, item.unit)}</b></div>
      <div><p className={note}>偏差</p><b className="num">{amount(last?.delta ?? null, item.unit === "%" ? " 个百分点" : item.unit, true)}</b></div>
    </div>
    {last && <p className="mt-3 line-clamp-2 text-[13px]"><span className="text-ink-soft">最新判断　</span>{last.reason}</p>}
    <ReviewTimeline item={item} />
    <ErrorText error={save.error} />
    {!watch.archived && !reviewing && <div className="mt-3 flex items-center justify-between">
      {!item.archived && <button className="btn btn-sm btn-outline" onClick={() => setReviewing(true)}>追加复核</button>}
      <button className="btn btn-sm btn-ghost" disabled={save.isPending}
        onClick={() => save.mutate({ path: `theses/${item.id}`, method: "PATCH", body: { archived: !item.archived } })}>
        {item.archived ? "恢复假设" : "归档假设"}
      </button>
    </div>}
    {reviewing && !watch.archived && !item.archived &&
      <AssumptionForm watch={watch} item={item} onClose={() => setReviewing(false)} />}
  </Panel>;
}

function Company({ watch, source, clearSource }: {
  watch: Watch; source?: Source; clearSource: () => void;
}) {
  const [adding, setAdding] = useState(!!source);
  const save = useWrite();
  const latest = watch.reports[0];
  const active = watch.theses.filter(t => !t.archived)
    .sort((a, b) => (a.next_date || "9999").localeCompare(b.next_date || "9999"));
  const old = watch.theses.filter(t => t.archived);
  const q = encodeURIComponent(watch.name);
  return <section className="min-w-0 [overflow-wrap:anywhere]">
    <Panel title={<span className="text-[19px]">{watch.name}</span>} sub={watch.code}
      action={<div className="flex flex-wrap gap-2">
        {watch.archived ? <Badge>已归档</Badge> :
          !adding && <button className="btn btn-primary btn-sm" onClick={() => setAdding(true)}><Icon name="plus" />记录假设</button>}
        <button className="btn btn-sm btn-ghost" disabled={save.isPending}
          onClick={() => save.mutate({ path: `watches/${watch.id}`, method: "PATCH", body: { archived: !watch.archived } })}>
          {watch.archived ? "恢复关注" : "归档公司"}
        </button>
      </div>}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px] text-accent">
        {latest && <Link to={`/reports/${latest.id}`}>最新研报 · {latest.report_date} 第 {latest.version} 版</Link>}
        <Link to={`/intel?q=${q}`}>相关情报</Link>
        <Link to={`/research?q=${q}`}>发起研究</Link>
      </div>
      {watch.has_update && !watch.archived && <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] bg-warning/10 px-3 py-2 text-[13px]">
        研报有更新，请核对原假设是否仍成立。
        <button className="btn btn-sm btn-outline" disabled={save.isPending}
          onClick={() => save.mutate({ path: `watches/${watch.id}/seen`, body: reportRef(latest) })}>标为已读</button>
      </div>}
      <ErrorText error={save.error} />
      {adding && !watch.archived && <AssumptionForm watch={watch} source={source}
        onClose={() => { setAdding(false); if (source) clearSource(); }} />}
      {!active.length && !adding && !watch.archived &&
        <p className={`mt-4 ${note}`}>尚无待验证假设。先记下影响判断的一项指标和失效条件，再设置核查日。</p>}
    </Panel>
    {active.map(item => <ThesisCard key={item.id} item={item} watch={watch} />)}
    {!!old.length && <details className="mt-4">
      <summary className="cursor-pointer text-[13px] text-ink-soft">已归档假设 · {old.length}</summary>
      {old.map(item => <ThesisCard key={item.id} item={item} watch={watch} />)}
    </details>}
  </section>;
}

export default function Tracking() {
  const [params, setParams] = useSearchParams();
  const reportId = params.get("report");
  const [adding, setAdding] = useState<boolean | null>(null);
  const [search, setSearch] = useState("");
  const rawFilter = params.get("filter");
  const filter: Filter = rawFilter === "due" || rawFilter === "updates" || rawFilter === "archived" ? rawFilter : "active";
  const board = useQuery({
    queryKey: ["tracking", "watches"], queryFn: () => api<Board>("/tracking/watches"),
    refetchInterval: 60000,
  });
  const report = useQuery({
    queryKey: ["tracking", "report", reportId], enabled: !!reportId,
    queryFn: () => api<Source>(`/reports/${encodeURIComponent(reportId!)}`),
  });
  const source = report.data;
  const data = board.data;
  const associated = source && data?.items.find(w => w.code === source.code && !w.archived);
  const items = (data?.items || []).filter(w => {
    if (w.archived !== (filter === "archived")) return false;
    if (filter === "due" && !w.due_count) return false;
    if (filter === "updates" && !w.has_update) return false;
    return `${w.code} ${w.name}`.toLowerCase().includes(search.toLowerCase().trim());
  });
  const selected = associated || items.find(w => String(w.id) === params.get("id")) || items[0];
  const showAdd = !reportId && (adding ?? data?.items.length === 0);
  function select(id: number) {
    setAdding(false);
    setParams({ id: String(id), filter });
  }
  return <>
    <PageHeader seal="跟" title="跟踪复盘"
      sub="自选公司、假设与到期验证：记录投资假设、验证指标与失效条件，到期填实际值看偏差。"
      right={<>
        <Link to="/reports" className="btn btn-outline">从研报选择</Link>
        <button className="btn btn-primary" onClick={() => { setParams({}); setAdding(true); }}>
          <Icon name="plus" />添加自选
        </button>
      </>} />
    <ErrorText error={board.error || report.error} />
    {report.isError && <button className="btn btn-sm btn-outline mb-4" onClick={() => setParams({})}>返回自选</button>}
    {(board.isLoading || report.isLoading) && <Skeleton className="h-[180px] w-full" />}
    {data && !report.isLoading && <>
      {(showAdd || (source && !associated)) &&
        <AddWatch key={reportId ?? "manual"} report={source} onAdd={id => {
          setAdding(false);
          setSearch("");
          setParams(reportId ? { report: reportId, id: String(id) } : { id: String(id) });
        }} onClose={() => { setParams({}); setAdding(false); }} />}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Segmented<Filter> ariaLabel="跟踪范围" value={filter}
          className="w-full sm:w-auto"
          onChange={id => { setSearch(""); setParams({ filter: id }); }}
          options={[
            { id: "active", label: `自选 ${data.watch_count}` },
            { id: "due", label: `到期 ${data.due_count}`, title: "已到核查日的假设数" },
            { id: "updates", label: `新研报 ${data.update_count}` },
            { id: "archived", label: "已归档" },
          ]} />
        <p className={note}>核查日按北京时间 · {data.today}</p>
      </div>
      {!data.items.length && !showAdd && !source && <EmptyState title="还没有关注公司" icon="check"
        hint="三步开始：① 从研报或手动添加自选建立关注；② 记录投资假设、验证指标和失效条件；③ 到期填入实际值，对比预测看偏差。保存后，到期事项会出现在首页。" />}
      {!!data.items.length && <div className="grid min-w-0 items-start gap-4 min-[1050px]:grid-cols-[245px_minmax(0,1fr)]">
        <Panel title="关注公司" action={<Badge>{items.length} 家</Badge>}>
          <input className="control mb-3" type="search" value={search} placeholder="搜索名称或代码" aria-label="搜索名称或代码"
            onChange={e => { setSearch(e.target.value); if (reportId) setParams({ filter }); }} />
          <div className="max-h-[55vh] space-y-1 overflow-y-auto max-[1049px]:max-h-[220px]">
            {items.map(w => <button key={w.id} type="button" onClick={() => select(w.id)}
              aria-pressed={selected?.id === w.id}
              className="block w-full rounded-[var(--radius-control)] border border-transparent px-3 py-2.5 text-left hover:bg-paper-deep aria-pressed:border-accent/20 aria-pressed:bg-accent/10">
              <span className="block truncate text-[14px] font-medium">{w.name}</span>
              <span className="num text-[12px] text-ink-soft">{w.code}</span>
              {!w.archived && !!(w.has_update || w.due_count) && <span className="mt-1 flex flex-wrap gap-1">
                {!!w.due_count && <Badge tone="warning" size="sm">{w.due_count} 项到期</Badge>}
                {w.has_update && <Badge tone="accent" size="sm">新研报</Badge>}
              </span>}
            </button>)}
          </div>
        </Panel>
        {selected ? <Company key={`${selected.id}-${reportId ?? ""}`} watch={selected}
          source={associated ? source : undefined} clearSource={() => select(selected.id)} /> :
          <EmptyState title={search ? "没有匹配的公司" : "该分组暂无记录"} hint="切换回自选，查看所有关注公司。" />}
      </div>}
    </>}
  </>;
}
