import { useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader } from "../PageHeader";
import { EmptyState } from "../EmptyState";
import { Skeleton } from "../Skeleton";
import { DetailsBlock } from "../ui/DetailsBlock";
import { Icon } from "../ui/Icon";
import { Panel } from "../ui/Panel";
import { Badge, type BadgeTone } from "../ui/Badge";
import { apiErrorMessage } from "../../lib/api";
import {
  BANK_MARKETS,
  BANK_MARKET_LABELS,
  addWatch,
  fetchBankOverview,
  fetchBankRefreshStatus,
  fmtDateTime,
  fmtDateTimeShort,
  fmtDay,
  fmtNum,
  fmtRatioPct,
  postBankRefresh,
  removeWatch,
  runStatusLabel,
  runSummaryLine,
  type BankMarket,
  type BankOverview,
  type BankRow,
  type BankRun,
  type BankSchedule,
} from "../../lib/bank";
import { InlineNotice } from "./common";
import { BankOverviewTable } from "./OverviewTable";

/**
 * 银行估值总览（/banks）：
 * - 市场页签：A 股 / 港股（美股暂未开放，不暴露入口）；
 * - 顶部：数据日 / 报告期 / 上次刷新 / stale 计数 + 手动「刷新数据」（POST /api/banks/refresh；
 *   202 → 轮询 status；409 → 提示刷新进行中；失败不白屏）；
 * - 概览条：中位 PB / 中位股息率 / 中位 ROE / 覆盖与新鲜度（缺失显示「—」）；
 * - 筛选：类别 chips（计数来自接口 category_counts）+ 搜索（名称/代码/A 股对应代码）+ 排序（升/降）；
 * - 列表：桌面表格 / 移动卡片；点行（或名称/估值链接）进入 /banks/:market/:code。
 */

type SortKey = "pb" | "dividend_yield" | "roe" | "market_cap" | "pb_pct_5y" | "pe" | "price";

type SortState = { key: SortKey; order: "asc" | "desc" };

const SORT_OPTIONS: { value: string; key: SortKey; order: "asc" | "desc"; label: string }[] = [
  { value: "pb:asc", key: "pb", order: "asc", label: "PB 低 → 高" },
  { value: "pb:desc", key: "pb", order: "desc", label: "PB 高 → 低" },
  { value: "dividend_yield:desc", key: "dividend_yield", order: "desc", label: "股息率 高 → 低" },
  { value: "dividend_yield:asc", key: "dividend_yield", order: "asc", label: "股息率 低 → 高" },
  { value: "roe:desc", key: "roe", order: "desc", label: "ROE 高 → 低" },
  { value: "roe:asc", key: "roe", order: "asc", label: "ROE 低 → 高" },
  { value: "market_cap:desc", key: "market_cap", order: "desc", label: "总市值 高 → 低" },
  { value: "market_cap:asc", key: "market_cap", order: "asc", label: "总市值 低 → 高" },
  { value: "pb_pct_5y:asc", key: "pb_pct_5y", order: "asc", label: "5年PB分位 低 → 高" },
  { value: "pb_pct_5y:desc", key: "pb_pct_5y", order: "desc", label: "5年PB分位 高 → 低" },
  { value: "pe:asc", key: "pe", order: "asc", label: "PE 低 → 高" },
  { value: "pe:desc", key: "pe", order: "desc", label: "PE 高 → 低" },
  { value: "price:desc", key: "price", order: "desc", label: "现价 高 → 低" },
  { value: "price:asc", key: "price", order: "asc", label: "现价 低 → 高" },
];

const DEFAULT_SORT: SortState = { key: "pb", order: "asc" };

function runTone(status: string | null | undefined): BadgeTone {
  if (status === "succeeded") return "success";
  if (status === "degraded" || status === "running") return "warning";
  if (status === "failed") return "danger";
  return "neutral";
}

function SummaryTile({
  label,
  value,
  hint,
  attr,
}: {
  label: string;
  value: string;
  hint?: string;
  attr: string;
}) {
  return (
    <div
      className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3 shadow-panel"
      data-bank-summary={attr}
    >
      <div className="text-[11px] leading-4 text-ink-soft">{label}</div>
      <div className="num mt-1 text-[22px] font-semibold leading-7 tracking-[-0.02em]">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] leading-4 text-ink-soft">{hint}</div>}
    </div>
  );
}

function rowSortValue(r: BankRow, key: SortKey): number | null {
  const v = r[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function BankOverviewView() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const rawMarket = (params.get("market") ?? "").toUpperCase();
  const market: BankMarket = rawMarket === "HK" ? "HK" : "CN";

  const [q, setQ] = useState("");
  const [category, setCategory] = useState<string | null>(null);
  const [onlyWatched, setOnlyWatched] = useState(false);
  const [sort, setSort] = useState<SortState>(DEFAULT_SORT);
  const [watchPending, setWatchPending] = useState<string | null>(null);
  const [notice, setNotice] = useState<{
    tone: "ok" | "error" | "warn" | "info";
    text: string;
  } | null>(null);
  const [awaiting, setAwaiting] = useState<{ runId: string; since: number } | null>(null);

  useEffect(() => {
    setCategory(null);
  }, [market]);

  const overviewQ = useQuery({
    queryKey: ["bank-overview", market],
    queryFn: () => fetchBankOverview(market),
    retry: 0,
    placeholderData: keepPreviousData,
    staleTime: 15_000,
  });
  // 切换市场时若仍是上一个市场的占位数据，按加载中处理，避免错配。
  const data: BankOverview | undefined =
    overviewQ.data && overviewQ.data.market === market ? overviewQ.data : undefined;
  const loading = !data && !overviewQ.isError;

  const statusQ = useQuery({
    queryKey: ["bank-refresh-status"],
    queryFn: fetchBankRefreshStatus,
    retry: 0,
    refetchInterval: (query) => (query.state.data?.running || awaiting ? 2000 : false),
  });

  const startRefresh = useMutation({
    mutationFn: postBankRefresh,
    onSuccess: (res) => {
      setNotice({
        tone: "info",
        text: "已触发刷新：刷新中…（后台运行，通常约 1–2 分钟）；完成后自动刷新本页。",
      });
      setAwaiting({ runId: res.run_id, since: Date.now() });
      window.setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["bank-refresh-status"] });
      }, 700);
    },
    onError: (err) => {
      const msg = apiErrorMessage(err, "触发刷新失败");
      const raw = err instanceof Error ? err.message : "";
      if (raw.startsWith("API 409:")) {
        setNotice({ tone: "warn", text: `刷新进行中：${msg}；请等待当前刷新完成后再试。` });
        qc.invalidateQueries({ queryKey: ["bank-refresh-status"] });
      } else {
        setNotice({ tone: "error", text: `触发刷新失败：${msg}` });
      }
    },
  });

  // 关注/取消关注：乐观更新行 watched 与 watched_count，失败回滚并提示；成功用服务端计数回填。
  const toggleWatch = useMutation({
    mutationFn: ({ row, next }: { row: BankRow; next: boolean }) =>
      next ? addWatch(row.market, row.code) : removeWatch(row.market, row.code),
    onMutate: (vars) => {
      setWatchPending(`${vars.row.market}:${vars.row.code}`);
      const prev = qc.getQueryData<BankOverview>(["bank-overview", market]);
      if (prev) {
        const cur = prev.rows.find(
          (r) => r.market === vars.row.market && r.code === vars.row.code,
        );
        const was = !!cur?.watched;
        const delta = was === vars.next ? 0 : vars.next ? 1 : -1;
        qc.setQueryData<BankOverview>(["bank-overview", market], {
          ...prev,
          watched_count: Math.max(0, (prev.watched_count ?? 0) + delta),
          rows: prev.rows.map((r) =>
            r.market === vars.row.market && r.code === vars.row.code
              ? { ...r, watched: vars.next }
              : r,
          ),
        });
      }
      return { prev };
    },
    onSuccess: (res, vars) => {
      const cur = qc.getQueryData<BankOverview>(["bank-overview", market]);
      if (cur) {
        qc.setQueryData<BankOverview>(["bank-overview", market], {
          ...cur,
          watched_count: res.watched_count,
          rows: cur.rows.map((r) =>
            r.market === vars.row.market && r.code === vars.row.code
              ? { ...r, watched: !!res.watched }
              : r,
          ),
        });
      }
      qc.invalidateQueries({ queryKey: ["bank-detail", vars.row.market, vars.row.code] });
    },
    onError: (err, vars, ctx) => {
      if (ctx?.prev) {
        qc.setQueryData<BankOverview>(["bank-overview", market], ctx.prev);
      }
      setNotice({
        tone: "error",
        text: `${vars.next ? "关注" : "取消关注"}失败：${apiErrorMessage(err, "请求失败")}`,
      });
    },
    onSettled: () => setWatchPending(null),
  });

  function handleToggleWatch(row: BankRow) {
    if (watchPending) return;
    toggleWatch.mutate({ row, next: !row.watched });
  }

  // 202 后：等待一份“新于触发时刻”的 status；running=false 视为完成 → 刷新 overview。
  useEffect(() => {
    if (!awaiting) return;
    const st = statusQ.data;
    if (!st) return;
    if (statusQ.dataUpdatedAt < awaiting.since) return;
    if (st.running) return;
    setAwaiting(null);
    const run = st.last_run;
    if (run && run.id === awaiting.runId) {
      const line = runSummaryLine(run);
      if (run.status === "succeeded") {
        setNotice({
          tone: "ok",
          text: `刷新完成：${line}${run.finished_at ? `（${fmtDateTime(run.finished_at)}）` : ""}`,
        });
      } else if (run.status === "degraded") {
        setNotice({ tone: "warn", text: `刷新完成（部分降级）：${line}` });
      } else if (run.status === "failed") {
        setNotice({
          tone: "error",
          text: `刷新失败：${run.error ?? "见运行记录"}${line ? `（${line}）` : ""}`,
        });
      } else {
        setNotice({ tone: "info", text: `刷新状态：${runStatusLabel(run.status)}（${line}）` });
      }
    } else {
      setNotice({ tone: "info", text: "刷新已结束，正在重新读取概览…" });
    }
    qc.invalidateQueries({ queryKey: ["bank-overview"] });
    qc.invalidateQueries({ queryKey: ["bank-refresh-status"] });
  }, [awaiting, statusQ.data, statusQ.dataUpdatedAt, qc]);

  // 页面打开时若已有刷新在跑，由 running → false 自动回刷概览。
  const prevRunningRef = useRef(false);
  useEffect(() => {
    const running = !!statusQ.data?.running;
    if (prevRunningRef.current && !running && !awaiting) {
      qc.invalidateQueries({ queryKey: ["bank-overview"] });
    }
    prevRunningRef.current = running;
  }, [statusQ.data?.running, awaiting, qc]);

  function setMarket(next: BankMarket) {
    if (next === market) return;
    const p = new URLSearchParams(params);
    if (next === "CN") p.delete("market");
    else p.set("market", next);
    setParams(p, { replace: true });
  }

  function handleRefresh() {
    if (refreshing) return;
    setNotice(null);
    startRefresh.mutate();
  }

  const rowsAll = data?.rows ?? [];
  const categoryCounts = data?.category_counts ?? {};
  const activeCategory =
    category && Object.prototype.hasOwnProperty.call(categoryCounts, category) ? category : null;
  const marketCounts = overviewQ.data?.market_counts ?? {};
  const summary = data?.summary;
  const counts = data?.counts;
  const lastRun: BankRun | null = data?.last_run ?? statusQ.data?.last_run ?? null;
  const statusRunning = !!statusQ.data?.running;
  const refreshing = Boolean(awaiting) || statusRunning || startRefresh.isPending;
  const staleCount = counts?.stale ?? 0;
  const schedule: BankSchedule | null = statusQ.data?.schedule ?? null;
  const watchedCount = data?.watched_count ?? 0;
  const alertCount = data?.alerts_count ?? 0;

  const reportPeriod = useMemo(() => {
    const periods = rowsAll
      .map((r) => r.report_period)
      .filter((v): v is string => typeof v === "string" && v.length > 0)
      .sort();
    return periods.length ? periods[periods.length - 1] : null;
  }, [rowsAll]);

  const filtered = useMemo(() => {
    let list = rowsAll;
    if (onlyWatched) list = list.filter((r) => !!r.watched);
    if (activeCategory) list = list.filter((r) => r.category === activeCategory);
    const kw = q.trim().toLowerCase();
    if (kw) {
      list = list.filter(
        (r) =>
          r.name.toLowerCase().includes(kw) ||
          r.code.toLowerCase().includes(kw) ||
          (r.a_code ?? "").toLowerCase().includes(kw),
      );
    }
    const sorted = [...list].sort((a, b) => {
      const va = rowSortValue(a, sort.key);
      const vb = rowSortValue(b, sort.key);
      if (va == null && vb == null) return 0;
      if (va == null) return 1; // 缺失始终排末尾（不受升/降影响）
      if (vb == null) return -1;
      const cmp = va - vb;
      if (cmp !== 0) return sort.order === "desc" ? -cmp : cmp;
      return a.code.localeCompare(b.code);
    });
    return sorted;
  }, [rowsAll, onlyWatched, activeCategory, q, sort]);

  const hasFilter = Boolean(q.trim()) || activeCategory != null || onlyWatched;

  function clearFilters() {
    setQ("");
    setCategory(null);
    setOnlyWatched(false);
  }

  return (
    <div data-bank-overview>
      <PageHeader
        seal="银"
        title="银行估值"
        sub="A 股与港股银行监测看板：PB / PE / 股息率 / ROE / 近 5 年 PB 分位 + 三锚估值卡（PB–ROE · RI · DDM，并列展示不自动加权）。仅供研究，不构成买卖指令。"
        right={
          <>
            <Badge tone="neutral" size="sm" title="最新行情日（各市场取快照价格日最大值）">
              数据日 <span className="num ml-0.5">{fmtDay(data?.as_of)}</span>
            </Badge>
            <Badge tone="neutral" size="sm" title="最新财报报告期">
              报告期 <span className="num ml-0.5">{reportPeriod ?? "—"}</span>
            </Badge>
            {lastRun && (
              <Badge
                tone={runTone(lastRun.status)}
                size="sm"
                title={`上次刷新：${runSummaryLine(lastRun)}`}
              >
                上次刷新 {runStatusLabel(lastRun.status)} ·{" "}
                <span className="num ml-0.5">
                  {fmtDateTimeShort(lastRun.finished_at ?? lastRun.started_at)}
                </span>
              </Badge>
            )}
            {staleCount > 0 && (
              <Badge tone="warning" size="sm" title="stale 行沿用上一快照，点开个股查看原因">
                stale <span className="num ml-0.5">{staleCount}</span>
              </Badge>
            )}
            {data && alertCount > 0 && (
              <span data-bank-alert-count={alertCount} className="inline-flex">
                <Badge
                  tone="accent"
                  size="sm"
                  title={`当前列表 ${alertCount} 家命中研究提示（如 PB 近5年分位 ≤ ${fmtRatioPct(
                    data.alert_pb_pct,
                    0,
                  )}）；仅作研究提示，不构成买卖建议`}
                >
                  提示 <span className="num ml-0.5">{alertCount}</span>
                </Badge>
              </span>
            )}
            {schedule && (
              <span
                data-bank-schedule-state={schedule.enabled ? "on" : "off"}
                data-bank-schedule-next={schedule.next_run ?? ""}
                className="text-[11.5px] leading-4 text-ink-soft"
                title={
                  schedule.note ??
                  (schedule.enabled
                    ? `自动刷新 cron：${schedule.cron ?? "—"}`
                    : "可在设置 → 每日任务 → 银行估值 中开启")
                }
              >
                {schedule.enabled ? (
                  <>
                    自动刷新：工作日 {schedule.time} · 下次{" "}
                    <span className="num">
                      {schedule.next_run ? fmtDateTimeShort(schedule.next_run) : "—"}
                    </span>
                  </>
                ) : (
                  "自动刷新已关闭"
                )}
              </span>
            )}
            {refreshing && (
              <Badge tone="warning" size="sm">
                刷新中…
              </Badge>
            )}
            <button
              type="button"
              data-bank-refresh
              onClick={handleRefresh}
              disabled={refreshing}
              className="btn btn-outline btn-sm"
              title="手动触发真实刷新（后台运行，约 1–2 分钟）；不调用 LLM"
            >
              <Icon
                name="refresh"
                size={13}
                className={refreshing ? "motion-safe:animate-spin" : ""}
              />
              {refreshing ? "刷新中…" : "刷新数据"}
            </button>
          </>
        }
      />

      {notice && (
        <InlineNotice
          tone={notice.tone}
          className="mb-4"
          attr={{ "data-bank-refresh-notice": notice.tone }}
        >
          {notice.text}
        </InlineNotice>
      )}

      {/* 市场页签：A 股 / 港股（美股暂未开放，不暴露入口） */}
      <div
        role="tablist"
        aria-label="银行市场"
        className="mb-3 flex flex-wrap items-end justify-between gap-x-3 gap-y-1 border-b border-line"
      >
        <div className="flex flex-wrap gap-1">
          {BANK_MARKETS.map((m) => {
            const active = market === m;
            const count = marketCounts[m];
            return (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={active}
                data-bank-tab={m}
                onClick={() => setMarket(m)}
                className={`relative px-4 py-2 text-[13.5px] transition-colors ${
                  active ? "font-medium text-ink" : "text-ink-soft hover:text-ink"
                }`}
              >
                {BANK_MARKET_LABELS[m]}
                {count != null && (
                  <span className="num ml-1 text-[11px] font-normal text-ink-soft">({count})</span>
                )}
                {active && <span className="absolute inset-x-0 bottom-[-1px] h-[2px] bg-gold" />}
              </button>
            );
          })}
        </div>
        <span className="pb-2 text-[11px] text-ink-soft">
          A+H 同一发行人拆两行、分别计价（不合并市值）
        </span>
      </div>

      {overviewQ.isError && !data && (
        <InlineNotice tone="error" className="mb-4">
          银行概览不可用：{apiErrorMessage(overviewQ.error, "读取 /api/banks/overview 失败")}
          <button
            type="button"
            className="btn btn-outline btn-sm ml-2"
            onClick={() => overviewQ.refetch()}
          >
            重试
          </button>
        </InlineNotice>
      )}

      {/* 概览条 */}
      <div className="mb-3 grid grid-cols-4 gap-3 max-[700px]:grid-cols-2">
        <SummaryTile
          label="中位 PB"
          value={fmtNum(summary?.pb_median, 2)}
          hint={`${BANK_MARKET_LABELS[market]} 全市场 · 有数据 ${counts?.with_data ?? "—"} 家`}
          attr="pb"
        />
        <SummaryTile
          label="中位股息率"
          value={fmtRatioPct(summary?.dividend_yield_median, 2)}
          hint="最新完整年度 DPS ÷ 现价"
          attr="dy"
        />
        <SummaryTile
          label="中位 ROE"
          value={fmtRatioPct(summary?.roe_median, 2)}
          hint="最新年报报告值（需可持续化）"
          attr="roe"
        />
        <SummaryTile
          label="覆盖 / 新鲜度"
          value={
            data ? `${counts?.with_data ?? "—"} / ${counts?.rows ?? "—"}` : "—"
          }
          hint={`stale ${counts?.stale ?? "—"} · 缺失 ${counts?.missing ?? "—"}`}
          attr="cover"
        />
      </div>

      {/* 筛选条 */}
      <div className="mb-3 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-0.5 text-[11px] text-ink-soft">类别</span>
            <button
              type="button"
              className="chip"
              aria-pressed={activeCategory == null}
              data-bank-category="__all__"
              onClick={() => setCategory(null)}
            >
              全部
              <span className="num chip-count">{data ? rowsAll.length : "—"}</span>
            </button>
            {Object.entries(categoryCounts).map(([name, n]) => (
              <button
                key={name}
                type="button"
                className="chip"
                aria-pressed={activeCategory === name}
                data-bank-category={name}
                onClick={() => setCategory(activeCategory === name ? null : name)}
              >
                {name}
                <span className="num chip-count">{n}</span>
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              className="chip"
              aria-pressed={onlyWatched}
              data-bank-only-watched
              onClick={() => setOnlyWatched((v) => !v)}
              title="只显示已关注的银行（与市场/类别/搜索/排序可组合；关注保存在本地数据库）"
            >
              <span aria-hidden>★</span> 只看关注
              <span className="num chip-count">{data ? watchedCount : "—"}</span>
            </button>
          </div>
          <div className="ml-auto flex min-w-0 flex-wrap items-center gap-2 max-[700px]:ml-0 max-[700px]:w-full">
            <div className="relative min-w-[180px] flex-1">
              <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-soft">
                <Icon name="search" size={14} />
              </span>
              <input
                type="search"
                data-bank-search
                className="control"
                style={{ paddingLeft: 32 }}
                placeholder="搜索名称 / 代码"
                aria-label="搜索银行名称或代码"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
            <label className="flex items-center gap-1.5 text-[11.5px] text-ink-soft">
              <span>排序</span>
              <select
                data-bank-sort
                className="control"
                style={{ width: "auto", paddingTop: 6, paddingBottom: 6 }}
                aria-label="排序方式"
                value={`${sort.key}:${sort.order}`}
                onChange={(e) => {
                  const opt = SORT_OPTIONS.find((o) => o.value === e.target.value);
                  if (opt) setSort({ key: opt.key, order: opt.order });
                }}
              >
                {SORT_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink-soft">
          <span>
            显示 <b className="num text-ink">{filtered.length}</b> / {data ? rowsAll.length : "—"} 家
            {onlyWatched ? ` · 只看关注（全部市场共 ${watchedCount} 个）` : ""}
            {activeCategory ? ` · 类别：${activeCategory}` : ""}
            {q.trim() ? ` · 搜索：${q.trim()}` : ""}
          </span>
          {hasFilter && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={clearFilters}
              data-bank-clear-filters
            >
              清空筛选
            </button>
          )}
        </div>
      </div>

      {/* 列表 */}
      {loading ? (
        <Skeleton className="h-[420px] w-full" />
      ) : data ? (
        <Panel
          title={`银行列表 · ${BANK_MARKET_LABELS[market]}`}
          sub={`${filtered.length === data.rows.length ? data.rows.length : `${filtered.length} / ${data.rows.length}`} 家 · 数据日 ${fmtDay(data.as_of)} · 抓取 ${fmtDateTime(lastRun?.finished_at ?? statusQ.data?.last_run?.finished_at ?? data.generated_at)}`}
          action={
            <span className="text-[11px] text-ink-soft">
              缺失/未获取显示「—」，不写 0
            </span>
          }
        >
          {filtered.length === 0 ? (
            onlyWatched ? (
              <EmptyState
                icon="search"
                title="暂无关注的银行"
                hint={
                  watchedCount > 0
                    ? `当前市场/筛选下没有已关注标的（全部市场共 ${watchedCount} 个关注）；可切换市场或取消「只看关注」。`
                    : "点击列表中任意行首的 ☆ 即可关注（仅作研究自选）；关注后可在此快速筛选。"
                }
                action={
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    onClick={clearFilters}
                  >
                    取消只看关注
                  </button>
                }
              />
            ) : (
              <EmptyState
                icon="search"
                title="没有匹配的银行"
                hint="调整类别或搜索关键词；若整表为空，请点击右上角「刷新数据」。"
                action={
                  <button
                    type="button"
                    className="btn btn-outline btn-sm"
                    onClick={clearFilters}
                  >
                    清空筛选
                  </button>
                }
              />
            )
          ) : (
            <BankOverviewTable
              rows={filtered}
              onOpen={(r) => navigate(`/banks/${r.market}/${r.code}`)}
              onToggleWatch={handleToggleWatch}
              watchPending={watchPending}
            />
          )}
        </Panel>
      ) : null}

      {/* 数据来源 / 口径 / 刷新记录 */}
      <DetailsBlock
        className="mt-4"
        title="数据来源 · 口径 · 最近刷新"
        summary={`数据日 ${fmtDay(data?.as_of)} · 上次刷新 ${lastRun ? `${runStatusLabel(lastRun.status)} ${fmtDateTime(lastRun.finished_at ?? lastRun.started_at)}` : "—"}`}
      >
        {data?.quality_note && (
          <p className="mb-2 rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-2.5 py-2 text-[11.5px] leading-5">
            {data.quality_note}
          </p>
        )}
        {data?.data_sources && data.data_sources.length > 0 && (
          <ul className="mb-2 list-disc space-y-1 pl-4 text-[11.5px] leading-5">
            {data.data_sources.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        )}
        {lastRun && (
          <p className="mb-1 text-[11.5px] leading-5">
            <b className="text-ink">最近运行</b>
            <span className="num ml-1">{lastRun.id}</span> · {runStatusLabel(lastRun.status)}
            {lastRun.trigger ? ` · 触发 ${lastRun.trigger}` : ""}
            {lastRun.stage ? ` · 阶段 ${lastRun.stage}` : ""} · {runSummaryLine(lastRun)}
          </p>
        )}
        {statusQ.data && (
          <p className="mb-1 text-[11.5px] leading-5">
            <b className="text-ink">当前状态</b>：{statusRunning ? "刷新进行中…" : "空闲"} · 指标行数{" "}
            <span className="num">{statusQ.data.metrics_rows}</span> · 全局 stale 行{" "}
            <span className="num">{statusQ.data.stale_count}</span>
          </p>
        )}
        {schedule && (
          <p className="mb-1 text-[11.5px] leading-5" data-bank-schedule-detail>
            <b className="text-ink">自动刷新</b>：
            {schedule.enabled
              ? `工作日 ${schedule.time}（${schedule.cron ?? "—"}）· 下次 ${fmtDateTime(schedule.next_run)}`
              : "已关闭（可在设置 → 每日任务 → 银行估值 中开启）"}
            {" "}· 调度器{schedule.scheduler_running ? "在线" : "未在线"} · 今日
            {schedule.today_done ? "已有成功刷新（自动刷新去重跳过）" : "尚未成功刷新"}
            {schedule.today_succeeded?.finished_at
              ? `（最近成功 ${fmtDateTime(schedule.today_succeeded.finished_at)}）`
              : ""}
          </p>
        )}
        <p className="text-[11px] leading-4 text-ink-soft">
          GET /api/banks/overview 只读本地 SQLite、不触网；「刷新数据」为手动触发真实刷新（后台线程，约 1–2
          分钟；不调用 LLM）。估值为纯函数复算，仅供研究，不构成买卖指令。
        </p>
      </DetailsBlock>
    </div>
  );
}
