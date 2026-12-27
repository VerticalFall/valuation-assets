import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Skeleton } from "../components/Skeleton";
import { CardNotice } from "../components/settings/SettingsCard";
import {
  CompanyClues,
  NewsnowBadge,
  NewsSourceBadge,
  RawdbBadge,
  SafeExtLink,
  UpstreamBadge,
} from "../components/news/NewsCommon";
import { NewsReader } from "../components/news/NewsReader";
import { NewsSummaryCard } from "../components/news/NewsSummaryCard";
import { LatestSourceCard } from "../components/news/LatestSourceCard";
import { IntelTabs } from "../components/news/IntelTabs";
import { DateWheelPicker } from "../components/news/DateWheelPicker";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import {
  DAY_STATUS_CN,
  NEWS_RUN_STATUS_CN,
  NEWS_SOURCE_LABEL,
  NEWS_SOURCE_ORDER,
  NEWS_TRIGGER_CN,
  coveragePct,
  coverageRangeSummary,
  enumerateMonths,
  fetchNewsMonthDays,
  fmtNewsDT,
  fmtNewsHM,
  gapText,
  healthFreshCount,
  missingSourcesText,
  mmdd,
  monthLabel,
  newsMonthDaysQueryKey,
  newsSourceShort,
  shiftIsoDate,
  shiftMonthKey,
  weekdayCn,
  type NewsArchiveHealth,
  type NewsCoverage,
  type NewsCoverageSource,
  type NewsDaySummary,
  type NewsDays,
  type NewsFeed,
  type NewsHealth,
  type NewsItem,
  type NewsSyncStatus,
} from "../lib/news";
import { prefersReducedMotion } from "../lib/prefs";
import { api, apiErrorMessage } from "../lib/api";

type SyncNotice = { tone: "ok" | "warn" | "error"; text: string };

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function isIsoDate(v: string | null): v is string {
  return Boolean(v && ISO_DATE_RE.test(v));
}

/** 按月取数（≤31 天 / 次），按 YYYY-MM 缓存；滚轮、月历概览、前后一天共用。 */
function useNewsMonthDays(ym: string | null, enabled = true) {
  return useQuery({
    queryKey: newsMonthDaysQueryKey(ym ?? ""),
    queryFn: () => fetchNewsMonthDays(ym as string),
    enabled: Boolean(ym) && enabled,
    retry: 0,
  });
}

/** YYYY-MM 是否落在全量覆盖月份区间内。 */
function ymInRange(ym: string, first?: string | null, last?: string | null): boolean {
  return (!first || ym >= first.slice(0, 7)) && (!last || ym <= last.slice(0, 7));
}

function scrollToId(id: string) {
  const el = document.getElementById(id);
  el?.scrollIntoView({ block: "start", behavior: prefersReducedMotion() ? "auto" : "smooth" });
}

function pickTone(partial: boolean) {
  return partial
    ? "border-dashed border-warning/60 bg-note/40 hover:border-ink"
    : "border-line hover:border-ink";
}

/** 逐日来源徽标：rawdb 补录 / newsnow 快照 / 官方回补。 */
function DayUpstreamTags({ day }: { day: NewsDaySummary }) {
  const ahUp = day.upstream?.aihot?.upstream_status;
  const trUp = day.upstream?.trendradar?.upstream_status;
  return (
    <>
      {ahUp === "api_backfill" && (
        <span
          className="border border-line px-1 text-[10px] leading-3 text-ink-soft"
          title="AI Hot 官方 API 历史回补（官方稿）"
        >
          回补
        </span>
      )}
      {trUp === "rawdb_backfill" && (
        <span
          className="border border-gold/70 px-1 text-[10px] leading-3 text-gold"
          title="历史 rawdb 原始榜单补录（无 AI 分析/RSS）"
        >
          rawdb
        </span>
      )}
      {trUp === "newsnow_snapshot" && (
        <span
          className="border border-accent/40 px-1 text-[10px] leading-3 text-accent"
          title="newsnow 公开实例热榜快照（无官方 AI 分析/RSS）"
        >
          快照
        </span>
      )}
      {trUp === "ok" && (
        <span
          className="border border-line px-1 text-[10px] leading-3 text-ink-soft"
          title="历史日报快照（只读保留）"
        >
          日报
        </span>
      )}
    </>
  );
}

/** 信息流条目：可点击打开所在日报并定位该条；原文仅 http/https 外链。 */
function FeedRow({
  item,
  onOpen,
}: {
  item: NewsItem;
  onOpen: (item: NewsItem) => void;
}) {
  return (
    <li
      data-news-feed-item
      data-source={item.source}
      className="border-b border-panel-line/60 py-3 last:border-b-0"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <NewsSourceBadge source={item.source} sourceName={item.source_name} />
        <span className="num text-[11px] text-ink-soft">{item.date}</span>
        <span className="min-w-0 break-words text-[11px] leading-4 text-ink-soft">
          {[item.section, item.platform, item.rank != null ? `#${item.rank}` : null]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {item.upstream_status === "rawdb_backfill" && <RawdbBadge compact />}
        {item.upstream_status === "newsnow_snapshot" && <NewsnowBadge compact />}
      </div>
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="mt-1 block min-h-[44px] w-full min-w-0 text-left"
        title="打开所在整篇日报并定位该条"
      >
        <span className="block break-words text-[13.5px] leading-6 hover:text-accent">{item.title}</span>
        {item.summary && (
          <span className="mt-0.5 line-clamp-2 block text-[11.5px] leading-5 text-ink-soft">
            {item.summary}
          </span>
        )}
      </button>
      <div className="mt-1 flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <CompanyClues matches={item.company_matches} max={3} />
        <span className="flex shrink-0 items-center gap-2">
          {item.url && <SafeExtLink url={item.url} className="text-[11px]">原文 ↗</SafeExtLink>}
          <button
            type="button"
            onClick={() => onOpen(item)}
            className="min-h-11 border border-line px-2.5 text-[11px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            站内阅读
          </button>
        </span>
      </div>
    </li>
  );
}

export default function Intel() {
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();

  const qParam = params.get("q") ?? "";
  const rawSrc = params.get("src") ?? "";
  const srcFilter: "" | "aihot" | "trendradar" = NEWS_SOURCE_ORDER.includes(rawSrc)
    ? (rawSrc as "aihot" | "trendradar")
    : "";
  const rawFdate = params.get("fdate") ?? "";
  const dateFilter = isIsoDate(rawFdate) ? rawFdate : "";
  const companyOnly = params.get("company") === "1";
  const openSource = params.get("source") ?? "";
  const openDate = params.get("date") ?? "";
  const highlightTitle = params.get("title") ?? "";
  const readerOpen = Boolean(openSource && openDate);

  const [searchInput, setSearchInput] = useState(qParam);
  const [fallbackItem, setFallbackItem] = useState<NewsItem | null>(null);
  const [syncStarted, setSyncStarted] = useState(false);
  const [syncNotice, setSyncNotice] = useState<SyncNotice | null>(null);
  const syncStartRef = useRef(0);
  const [month, setMonth] = useState("");
  const [wheelOpen, setWheelOpen] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [archiveDate, setArchiveDate] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);
  const [feedOpen, setFeedOpen] = useState(qParam !== "");
  // 递增信号：两源最新卡「最新内容 →」→ 展开总结卡内「当日原始条目」折叠区（#intel-latest）并滚动。
  const [dayItemsExpandSignal, setDayItemsExpandSignal] = useState(0);

  useEffect(() => {
    setSearchInput(qParam);
  }, [qParam]);

  // 输入防抖 300ms 写入 URL；URL 是筛选的唯一事实源（可分享/回退）。
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          const trimmed = searchInput.trim();
          const current = next.get("q") ?? "";
          if (trimmed === current) return prev;
          if (trimmed) next.set("q", trimmed);
          else next.delete("q");
          return next;
        },
        { replace: true },
      );
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput, setParams]);

  // ---- 基础数据：health / coverage（首末日期与全量范围由 coverage 推导；不再拉 first→last 全量 days） ----

  const health = useQuery({
    queryKey: ["news-health"],
    queryFn: () => api<NewsHealth>("/news/health"),
    retry: 0,
    refetchInterval: 60_000,
  });

  const coverage = useQuery({
    queryKey: ["news-coverage"],
    queryFn: () => api<NewsCoverage>("/news/coverage"),
    retry: 0,
    refetchInterval: 120_000,
  });

  const coreCoverage = coverage.data?.sources ?? [];
  const archiveCoverage: NewsArchiveHealth | null = health.data?.archive?.[0] ?? null;
  const picksCoverage: NewsCoverageSource | undefined = coverage.data?.archive?.[0];
  // 核心两源全量条目数（AI Hot + TrendRadar；不含已冻结的每日精选归档），随同步增长动态取。
  const coreItemCount = coreCoverage.reduce((sum, c) => sum + (c.item_count || 0), 0);

  const { firstDate, lastDate } = useMemo(() => {
    const firsts = coreCoverage
      .map((s) => s.first_date)
      .filter((d): d is string => Boolean(d))
      .sort();
    const lasts = coreCoverage
      .map((s) => s.last_date)
      .filter((d): d is string => Boolean(d))
      .sort();
    return {
      firstDate: firsts[0] ?? null,
      lastDate: lasts[lasts.length - 1] ?? null,
    };
  }, [coreCoverage]);

  // 最新数据日：优先 coverage 的 last_date；coverage 未就绪时回退 health.sources[].latest_date。
  const healthLatestDate = useMemo(() => {
    const lasts = (health.data?.sources ?? [])
      .map((s) => s.latest_date)
      .filter((d): d is string => Boolean(d))
      .sort();
    return lasts[lasts.length - 1] ?? null;
  }, [health.data]);
  const latestDate = lastDate ?? healthLatestDate;

  // ---- 按月取数：当前选中月 + 相邻月 + 最新月（各 ≤31 天，按 YYYY-MM 缓存；滚轮共用同一查询键） ----
  const effectiveDate = dateFilter || latestDate;
  const effectiveMonth = effectiveDate ? effectiveDate.slice(0, 7) : null;
  const olderMonthKey =
    effectiveMonth && firstDate && shiftMonthKey(effectiveMonth, -1) >= firstDate.slice(0, 7)
      ? shiftMonthKey(effectiveMonth, -1)
      : null;
  const newerMonthKey =
    effectiveMonth && lastDate && shiftMonthKey(effectiveMonth, 1) <= lastDate.slice(0, 7)
      ? shiftMonthKey(effectiveMonth, 1)
      : null;
  const latestMonthKey = latestDate ? latestDate.slice(0, 7) : null;

  const effectiveMonthQ = useNewsMonthDays(effectiveMonth, Boolean(effectiveMonth));
  const olderMonthQ = useNewsMonthDays(olderMonthKey, Boolean(olderMonthKey));
  const newerMonthQ = useNewsMonthDays(newerMonthKey, Boolean(newerMonthKey));
  const latestMonthQ = useNewsMonthDays(latestMonthKey, Boolean(latestMonthKey));

  const effectiveMonthItems = effectiveMonthQ.data?.items ?? [];
  const latestMonthItems = latestMonthQ.data?.items ?? [];
  const activeDay = effectiveDate
    ? effectiveMonthItems.find((d) => d.date === effectiveDate)
    : undefined;

  /** 某月（YYYY-MM）的日汇总；null = 尚未加载（用于相邻月按需查找）。 */
  function monthItemsFor(ym: string): NewsDaySummary[] | null {
    if (ym === effectiveMonth) return effectiveMonthQ.data?.items ?? null;
    if (ym === olderMonthKey) return olderMonthQ.data?.items ?? null;
    if (ym === newerMonthKey) return newerMonthQ.data?.items ?? null;
    if (ym === latestMonthKey) return latestMonthQ.data?.items ?? null;
    return null;
  }

  // ---- 折叠区「按月覆盖概览（只读）」：默认折叠，展开后才按月取数（与滚轮共用缓存） ----
  const months = useMemo(() => enumerateMonths(firstDate, lastDate), [firstDate, lastDate]);
  const defaultOverviewMonth = useMemo(() => {
    if (effectiveMonth && months.includes(effectiveMonth)) return effectiveMonth;
    return months[months.length - 1] ?? "";
  }, [effectiveMonth, months]);
  const activeOverviewMonth = months.includes(month)
    ? month
    : months.includes(defaultOverviewMonth)
      ? defaultOverviewMonth
      : (months[months.length - 1] ?? "");
  const overviewQ = useNewsMonthDays(
    activeOverviewMonth || null,
    historyOpen && Boolean(activeOverviewMonth) && ymInRange(activeOverviewMonth, firstDate, lastDate),
  );
  const overviewDays = useMemo(
    () =>
      [...(overviewQ.data?.items ?? [])]
        .filter((d) => (!firstDate || d.date >= firstDate) && (!latestDate || d.date <= latestDate))
        .sort((a, b) => a.date.localeCompare(b.date)),
    [overviewQ.data, firstDate, latestDate],
  );
  const overviewPresent = overviewDays.filter((d) => d.present.length > 0).length;

  // ---- 信息流：默认 20 条 + offset 分页加载更多 ----

  const feed = useInfiniteQuery({
    queryKey: ["news-feed", qParam.trim(), srcFilter, dateFilter, companyOnly],
    queryFn: ({ pageParam }) => {
      const fp = new URLSearchParams();
      fp.set("limit", "20");
      fp.set("offset", String(pageParam));
      if (qParam.trim()) fp.set("q", qParam.trim());
      if (srcFilter) fp.set("source", srcFilter);
      if (dateFilter) fp.set("date", dateFilter);
      if (companyOnly) fp.set("company_only", "1");
      return api<NewsFeed>(`/news/feed?${fp.toString()}`);
    },
    initialPageParam: 0,
    getNextPageParam: (last) => {
      const nextOffset = (last.offset ?? 0) + last.items.length;
      return last.items.length > 0 && nextOffset < last.total ? nextOffset : undefined;
    },
    retry: 0,
  });

  const feedMeta = feed.data?.pages[0];
  const feedItems = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const feedTotal = feedMeta?.total ?? 0;
  const feedCounts = feedMeta?.counts ?? {};
  const hasMore = Boolean(feed.hasNextPage);

  // ---- 每日精选归档：仅在展开时读取（days + feed 均用 archive=1） ----

  const picksFirst = picksCoverage?.first_date ?? null;
  const picksLast = picksCoverage?.last_date ?? null;
  const archiveDays = useQuery({
    queryKey: ["news-archive-days", picksFirst, picksLast],
    queryFn: () =>
      api<NewsDays>(
        `/news/days?from=${encodeURIComponent(picksFirst!)}&to=${encodeURIComponent(picksLast!)}&sources=daily_picks&archive=1`,
      ),
    enabled: archiveOpen && Boolean(picksFirst && picksLast),
    retry: 0,
  });
  const archiveDayItems = archiveDays.data?.items ?? [];
  const activeArchiveDate =
    archiveDate && archiveDayItems.some((d) => d.date === archiveDate)
      ? archiveDate
      : (picksLast ?? "");
  const archiveFeed = useQuery({
    queryKey: ["news-archive-feed", activeArchiveDate],
    queryFn: () =>
      api<NewsFeed>(
        `/news/feed?source=daily_picks&archive=1&date=${encodeURIComponent(activeArchiveDate)}&limit=20`,
      ),
    enabled: archiveOpen && Boolean(activeArchiveDate),
    retry: 0,
  });

  // ---- 同步状态轮询（手动同步交互保留 202/409 逻辑；测试不触发） ----

  const syncStatus = useQuery({
    queryKey: ["news-sync-status"],
    queryFn: () => api<NewsSyncStatus>("/news/sync/status"),
    enabled: syncStarted || Boolean(health.data?.sync_running),
    refetchInterval: syncStarted || health.data?.sync_running ? 1500 : false,
    retry: 0,
  });

  useEffect(() => {
    if (!syncStarted) return;
    const st = syncStatus.data;
    if (!st || st.running) return;
    const last = st.last_run;
    const finishedMs = last?.finished_at ? Date.parse(last.finished_at) : NaN;
    // 等本次触发后的新运行记录（旧台账的 finished_at 早于触发时间）。
    if (!Number.isFinite(finishedMs) || finishedMs < syncStartRef.current - 5000) return;
    setSyncStarted(false);
    if (last?.status === "succeeded") {
      setSyncNotice({ tone: "ok", text: "同步完成，已刷新本地资讯。" });
    } else {
      setSyncNotice({
        tone: last?.status === "failed" ? "error" : "warn",
        text: `同步${NEWS_RUN_STATUS_CN[last?.status ?? ""] ?? last?.status ?? "结束"}${
          last?.error ? `：${last.error}` : ""
        }`,
      });
    }
    qc.invalidateQueries({ queryKey: ["news-health"] });
    qc.invalidateQueries({ queryKey: ["news-coverage"] });
    qc.invalidateQueries({ queryKey: ["news-days"] });
    qc.invalidateQueries({ queryKey: ["news-feed"] });
    qc.invalidateQueries({ queryKey: ["news-sync-status"] });
  }, [syncStatus.data, syncStarted, qc]);

  // ---- URL 参数辅助 ----

  function setParam(key: string, value: string | null, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace },
    );
  }

  function openDigest(source: string, date: string, title?: string | null) {
    setFallbackItem(null);
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.set("source", source);
      next.set("date", date);
      if (title) next.set("title", title);
      else next.delete("title");
      return next;
    });
  }

  function openReader(item: NewsItem) {
    setFallbackItem(item.kind === "item" ? item : null);
    const next = new URLSearchParams(params);
    next.set("source", item.source);
    next.set("date", item.date);
    if (item.kind === "item" && item.title) next.set("title", item.title);
    else next.delete("title");
    setParams(next);
  }

  function closeReader() {
    setFallbackItem(null);
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("source");
      next.delete("date");
      next.delete("title");
      return next;
    });
  }

  function clearFilters() {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("q");
      next.delete("src");
      next.delete("fdate");
      next.delete("company");
      return next;
    });
    setSearchInput("");
  }

  /** 选择日期：最新数据日等价于“不加筛选”；随后滚到总结卡。 */
  function chooseDate(date: string | null) {
    const normalized = date && date === latestDate ? null : date;
    setParam("fdate", normalized);
    setWheelOpen(false);
    window.setTimeout(() => scrollToId("intel-summary"), 30);
  }

  function openFeed() {
    setFeedOpen(true);
    window.setTimeout(() => scrollToId("news-feed"), 30);
  }

  /** 页头常驻搜索框：回车写入 q（与下方资讯检索共用同一状态）并展开/滚动到结果区。 */
  function submitSearch(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const trimmed = searchInput.trim();
    setFeedOpen(true);
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (trimmed) next.set("q", trimmed);
      else next.delete("q");
      return next;
    });
    window.setTimeout(() => scrollToId("news-feed"), 60);
  }

  async function triggerSync() {
    const syncing = syncStarted || Boolean(health.data?.sync_running);
    if (syncing) return;
    const ok = window.confirm(
      "将立即从 AI Hot 官方 API 与 TrendRadar newsnow 公开实例拉取资讯（运行时数据链路不依赖用户 GitHub 仓库，只读本地）。同步期间页面可继续浏览；是否开始？",
    );
    if (!ok) return;
    setSyncNotice(null);
    try {
      await api("/news/sync", { method: "POST" });
      syncStartRef.current = Date.now();
      setSyncStarted(true);
      qc.invalidateQueries({ queryKey: ["news-sync-status"] });
    } catch (err) {
      setSyncNotice({ tone: "error", text: apiErrorMessage(err, "触发同步失败") });
      qc.invalidateQueries({ queryKey: ["news-health"] });
    }
  }

  // ---- 派生展示数据 ----

  const healthSources = health.data?.sources ?? [];
  const { fresh, total: freshTotal } = healthFreshCount(health.data);
  const lastRun = health.data?.last_sync ?? null;
  const lastRunText = lastRun
    ? `${NEWS_TRIGGER_CN[lastRun.trigger ?? ""] ?? lastRun.trigger ?? "未知触发"} · ${
        NEWS_RUN_STATUS_CN[lastRun.status ?? ""] ?? lastRun.status ?? "状态未知"
      } · ${fmtNewsDT(lastRun.finished_at ?? lastRun.started_at)}`
    : "无记录";
  const syncing = syncStarted || Boolean(health.data?.sync_running);
  const notes = health.data?.notes ?? [];

  const coverageSummary = useMemo(() => coverageRangeSummary(coreCoverage), [coreCoverage]);
  const rangeText =
    coverageSummary.first && coverageSummary.last
      ? `${coverageSummary.first} → ${coverageSummary.last} · 共 ${coverageSummary.span} 天 · 有数据 ${coverageSummary.present} 天`
      : coverage.isLoading
        ? "全量范围加载中…"
        : coverage.isError
          ? "全量范围读取失败"
          : "暂无资讯记录";

  /**
   * 前后一天：在全量覆盖区间 [firstDate, latestDate] 上跨月查找（相邻月按需取数并缓存），
   * 返回该方向上最近的一个“有数据日”——缺失日跳过、范围外不可选（与滚轮 Q8 一致）。
   */
  function adjacentPresent(date: string, dir: -1 | 1): { date: string | null; loading: boolean } {
    if (!firstDate || !latestDate) return { date: null, loading: false };
    let cursor = shiftIsoDate(date, dir);
    for (let steps = 0; steps < 62; steps += 1) {
      if (cursor < firstDate || cursor > latestDate) return { date: null, loading: false };
      const ym = cursor.slice(0, 7);
      const items = monthItemsFor(ym);
      if (!items) {
        const q =
          ym === effectiveMonth
            ? effectiveMonthQ
            : ym === olderMonthKey
              ? olderMonthQ
              : ym === newerMonthKey
                ? newerMonthQ
                : ym === latestMonthKey
                  ? latestMonthQ
                  : null;
        return { date: null, loading: q ? q.isPending : ymInRange(ym, firstDate, latestDate) };
      }
      const summary = items.find((d) => d.date === cursor);
      if (summary && summary.status !== "missing" && summary.present.length > 0) {
        return { date: cursor, loading: false };
      }
      cursor = shiftIsoDate(cursor, dir);
    }
    return { date: null, loading: false };
  }

  const olderAdj = effectiveDate
    ? adjacentPresent(effectiveDate, -1)
    : { date: null, loading: false };
  const newerAdj = effectiveDate
    ? adjacentPresent(effectiveDate, 1)
    : { date: null, loading: false };
  const olderDay = olderAdj.date;
  const newerDay = newerAdj.date;

  const trCoverage = coreCoverage.find((c) => c.source === "trendradar");
  const worldGaps = trCoverage?.missing_days ?? [];

  const feedFiltersActive = Boolean(qParam.trim() || srcFilter || dateFilter || companyOnly);
  const feedShown = feedItems.length;

  const picksDays = archiveDayItems;
  const picksFeedItems = archiveFeed.data?.items ?? [];

  return (
    <div data-intel-page>
      <PageHeader
        seal="讯"
        title="情报台"
        sub={`AI 热点 × 世界新闻 · 内容本地存储 · AI Hot 官方直连 + TrendRadar newsnow 快照${
          health.data?.summary_next_run
            ? ` · 每日总结 ${fmtNewsHM(health.data.summary_next_run)}（北京时间）`
            : ""
        }`}
        right={
          <div className="text-right text-[11px] leading-5 text-ink-soft">
            <div>
              核心源 <span className="num">{fresh}/{freshTotal || "—"}</span> 新鲜
            </div>
            <div>
              数据日 <span className="num">{latestDate ?? "—"}</span>
            </div>
            <div>只读本地 · 打开“原文”才联网</div>
          </div>
        }
      />

      <IntelTabs />

      {/* ---- 页头常驻搜索：资讯检索（全量）前置入口；回车设置 q 并展开/滚动到 #news-feed ---- */}
      <form
        onSubmit={submitSearch}
        role="search"
        aria-label="搜索全部资讯"
        data-intel-search
        className="mb-2 min-w-0"
      >
        <div className="search-shell min-w-0">
          <Icon name="search" size={17} className="ml-4 text-ink-soft" />
          <input
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="搜索全部资讯（标题 / 摘要 / 来源），如：Anthropic、英伟达"
            aria-label="搜索全部资讯"
            enterKeyHint="search"
            className="min-w-0 flex-1"
          />
          <button
            type="submit"
            className="btn btn-primary m-1.5 shrink-0 px-4 py-2 text-[12.5px]"
            data-intel-search-submit
          >
            搜索
          </button>
        </div>
      </form>
      <p className="mb-5 text-[11px] leading-5 text-ink-soft" data-intel-search-hint>
        资讯检索（全量）：覆盖 AI Hot + TrendRadar 全部核心条目
        {coreItemCount > 0 ? `（当前 ${coreItemCount.toLocaleString()} 条，随同步增长）` : ""}
        ，不含已冻结的每日精选；输入关键词回车即跳转到下方结果区。
      </p>

      <div
        className={`mt-5 ${
          readerOpen
            ? "grid items-start gap-5 min-[1200px]:grid-cols-[minmax(0,1fr)_560px]"
            : "block"
        }`}
      >
        <div className="min-w-0 space-y-5">
          {/* ---- 顶部日期条：前一天 / 日期（点开年·月·日滚轮）/ 后一天 / 回到最新 ---- */}
          <section
            data-intel-date-bar
            aria-label="日期选择"
            className="min-w-0 rounded-[var(--radius-panel)] border border-line/80 bg-panel px-3 py-2.5 shadow-panel"
          >
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => olderDay && chooseDate(olderDay)}
                disabled={!olderDay}
                data-intel-prev-day
                className="btn btn-outline min-h-11 shrink-0"
                aria-label="前一天"
                title={
                  olderDay
                    ? `前一天 ${olderDay}（周${weekdayCn(olderDay)}）`
                    : olderAdj.loading
                      ? "读取前一天…"
                      : "已是最早数据日"
                }
              >
                <Icon name="chevron-left" size={14} />
                <span className="num">{olderDay ? mmdd(olderDay) : olderAdj.loading ? "…" : "—"}</span>
              </button>
              <button
                type="button"
                onClick={() => setWheelOpen(true)}
                disabled={!effectiveDate}
                data-intel-date-trigger
                aria-haspopup="dialog"
                aria-expanded={wheelOpen}
                aria-label={`当前日期 ${effectiveDate ?? "—"}，点击打开年月日滚轮`}
                title="点击打开年 / 月 / 日三列滚轮"
                className="btn btn-outline min-h-11 justify-center gap-1.5 px-3 max-[420px]:px-2 min-[640px]:flex-1"
                style={{ minWidth: "max-content" }}
              >
                <span className="num text-[13px] font-medium">{effectiveDate ?? "—"}</span>
                <span className="text-[12px] text-ink-soft">周{weekdayCn(effectiveDate)}</span>
                <Icon name="chevron-down" size={13} className="text-ink-soft" />
              </button>
              <button
                type="button"
                onClick={() => newerDay && chooseDate(newerDay)}
                disabled={!newerDay}
                data-intel-next-day
                className="btn btn-outline min-h-11 shrink-0"
                aria-label="后一天"
                title={
                  newerDay
                    ? `后一天 ${newerDay}（周${weekdayCn(newerDay)}）`
                    : newerAdj.loading
                      ? "读取后一天…"
                      : "已是最新数据日"
                }
              >
                <span className="num">{newerDay ? mmdd(newerDay) : newerAdj.loading ? "…" : "—"}</span>
                <Icon name="chevron-right" size={14} />
              </button>
              <button
                type="button"
                onClick={() => chooseDate(null)}
                disabled={!dateFilter}
                data-intel-back-latest
                className="btn btn-outline min-h-11 shrink-0 px-3 text-[12px]"
                title={dateFilter ? `回到最新数据日 ${latestDate ?? "—"}` : "当前已是最近数据日"}
              >
                回到最新
              </button>
            </div>
            <p className="mt-1.5 text-[11px] leading-5 text-ink-soft" data-intel-range-summary>
              全量 <span className="num text-ink">{rangeText}</span>
              {trCoverage && trCoverage.missing_count > 0 && (
                <span className="text-warning">
                  {" "}· 世界新闻缺日{" "}
                  <span className="num">{gapText(trCoverage.missing_days, 12)}</span>（如实标注，不补假数据）
                </span>
              )}
              {" "}· 点击日期打开年/月/日滚轮；前一天/后一天仅在有数据的日期间步进（缺失日跳过、范围外不可选）。
            </p>
          </section>

          {wheelOpen && effectiveDate && (
            <DateWheelPicker
              value={effectiveDate}
              minDate={firstDate}
              maxDate={latestDate}
              onSelect={(d) => chooseDate(d)}
              onClose={() => setWheelOpen(false)}
            />
          )}

          {/* ---- 页头状态条：数据日 / 本地存储 / 两源直连与快照 / 总结时间 / 下次运行 ---- */}
          <section
            data-intel-status
            aria-label="数据状态"
            className="min-w-0 rounded-[var(--radius-panel)] border border-line/80 bg-panel px-3.5 py-3 shadow-panel"
          >
            {health.isLoading && <Skeleton className="h-10 w-full" />}
            {health.isError && (
              <CardNotice tone="error">
                状态读取失败：{apiErrorMessage(health.error, "请确认后端在线")}。已同步的本地数据仍可在下方浏览。
              </CardNotice>
            )}
            {health.data && (
              <>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <span className="font-display text-[15px] font-semibold leading-6">
                    今日情报 · 数据日{" "}
                    <span className="num">{latestDate ?? "—"}</span>
                  </span>
                  <Badge tone="success" size="sm">
                    内容已本地存储
                  </Badge>
                  {health.data.sync_running && (
                    <Badge tone="warning" size="sm">
                      同步运行中
                    </Badge>
                  )}
                  {health.data.news_enabled === false && (
                    <span className="text-[11px] text-warning">自动同步已停用（设置中启用）</span>
                  )}
                </div>
                <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] leading-5 text-ink-soft">
                  <span>
                    <b className="font-normal text-ink">
                      AI Hot {fmtNewsHM(health.data.next_sync)} 官方直连
                    </b>
                    {" · "}
                    <b className="font-normal text-ink">
                      TrendRadar newsnow {fmtNewsHM(health.data.afternoon_next_run)} 快照
                    </b>
                    {" · "}
                    <b className="font-normal text-ink">
                      每日总结 {fmtNewsHM(health.data.summary_next_run)}
                    </b>
                    {health.data.summary_retry_next_run
                      ? `（${fmtNewsHM(health.data.summary_retry_next_run)} 重试）`
                      : ""}
                    <span className="num text-ink-soft">（北京时间）</span>
                  </span>
                  <span>
                    上次成功{" "}
                    <b className="num font-normal text-ink">
                      {fmtNewsDT(health.data.last_success_at)}
                    </b>
                  </span>
                  <span>
                    下次运行{" "}
                    <b className="num font-normal text-ink">{fmtNewsDT(health.data.next_sync)}</b>
                    {health.data.retry_next_run && (
                      <span className="num text-ink-soft">
                        {" "}（重试 {fmtNewsDT(health.data.retry_next_run)}）
                      </span>
                    )}
                  </span>
                  <span>
                    下次总结{" "}
                    <b className="num font-normal text-ink">
                      {fmtNewsDT(health.data.summary_next_run)}
                    </b>
                    {health.data.summary_retry_next_run && (
                      <span className="num text-ink-soft">
                        {" "}（重试 {fmtNewsDT(health.data.summary_retry_next_run)}）
                      </span>
                    )}
                  </span>
                </div>
                <p className="mt-1.5 border-t border-panel-line/60 pt-1.5 text-[11px] leading-5 text-ink-soft">
                  数据说明：AI Hot 为官方 API 直连（官方日报）；世界新闻为 TrendRadar 官网配置 +
                  newsnow 公开实例的当前热榜快照（无官方 AI 分析/RSS）；历史日报与 rawdb 补录逐日标注。
                  运行时数据链路不依赖用户 GitHub 仓库，页面只读本地 SQLite 快照。
                </p>
              </>
            )}
          </section>

          {/* ---- 今日总结（首屏第一块）：含「当日原始条目」可折叠区（原独立「最新内容」卡并入） ---- */}
          <NewsSummaryCard
            selectedDate={dateFilter || null}
            latestDataDate={latestDate}
            activeDay={activeDay}
            worldGaps={worldGaps}
            nextRun={health.data?.summary_next_run ?? null}
            retryNextRun={health.data?.summary_retry_next_run ?? null}
            enabled={health.data?.summary_enabled}
            source={srcFilter}
            onSourceChange={(s) => setParam("src", s || null)}
            onOpenItem={openReader}
            onViewAll={openFeed}
            expandDayItemsSignal={dayItemsExpandSignal}
          />

          {/* ---- 两源最新：AI-HOT / 世界新闻（TrendRadar） ---- */}
          <div className="grid gap-4 min-[760px]:grid-cols-2" aria-label="两源最新">
            {health.isLoading &&
              [0, 1].map((i) => <Skeleton key={i} className="h-56 w-full" />)}
            {health.data &&
              healthSources.map((s) => (
                <LatestSourceCard
                  key={s.source}
                  variant={s.source === "trendradar" ? "trendradar" : "aihot"}
                  health={s}
                  latestDay={
                    s.latest_date
                      ? latestMonthItems.find((d) => d.date === s.latest_date)
                      : undefined
                  }
                  coverage={coreCoverage.find((c) => c.source === s.source)}
                  healthData={health.data}
                  onOpenDigest={() => {
                    if (s.latest_date) openDigest(s.source, s.latest_date);
                  }}
                  onViewLatest={() => {
                    setParam("src", s.source);
                    // 展开总结卡内「当日原始条目」折叠区（#intel-latest）后再滚动到该锚点。
                    setDayItemsExpandSignal((n) => n + 1);
                    window.setTimeout(() => scrollToId("intel-latest"), 60);
                  }}
                />
              ))}
          </div>

          {/* ---- 折叠：同步与数据覆盖 + 只读按月覆盖概览（默认折叠；地址选择走顶部日期条 + 滚轮） ---- */}
          <details
            id="news-coverage"
            data-intel-history
            className="fold-block min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel shadow-panel"
            open={historyOpen}
            onToggle={(e) => setHistoryOpen(e.currentTarget.open)}
          >
            <summary className="flex min-h-[56px] cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 min-[700px]:px-5">
              <span className="text-[15px] font-medium leading-6">历史与数据覆盖</span>
              <span className="flex flex-wrap items-center gap-2 text-[11px] text-ink-soft">
                <span className="num">
                  全量 {coverageSummary.span || "—"} 天 · 缺 {gapText(worldGaps)}
                </span>
                <Icon name="chevron-down" size={13} className="fold-chevron" />
              </span>
            </summary>
            <div className="space-y-4 border-t border-panel-line/70 px-4 py-4 min-[700px]:px-5">
              <section aria-label="同步与数据覆盖">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-[13.5px] font-medium">同步与数据覆盖</h3>
                  <div className="flex flex-wrap items-center gap-2">
                    {health.data?.sync_running && (
                      <Badge tone="warning" size="sm">
                        同步运行中
                      </Badge>
                    )}
                    <button
                      type="button"
                      onClick={triggerSync}
                      disabled={syncing}
                      data-news-sync
                      className="btn btn-outline min-h-11"
                    >
                      <Icon name="refresh" size={14} />
                      {syncing ? "同步中…" : "手动同步"}
                    </button>
                  </div>
                </div>

                {coverage.isLoading && <Skeleton className="mt-2 h-24 w-full" />}
                {coverage.isError && (
                  <CardNotice tone="error" className="mt-2">
                    覆盖率读取失败：{apiErrorMessage(coverage.error, "请确认后端在线")}
                  </CardNotice>
                )}
                {lastRun?.error && (
                  <CardNotice tone="warn" className="mt-2">
                    最近同步错误：{lastRun.error}
                  </CardNotice>
                )}
                {syncNotice && (
                  <CardNotice tone={syncNotice.tone} className="mt-2">
                    {syncNotice.text}
                  </CardNotice>
                )}

                {coverage.data && (
                  <>
                    <div className="mt-2 grid gap-2 min-[720px]:grid-cols-3">
                      <div className="min-w-0 rounded-[var(--radius-control)] border border-line/80 bg-paper-deep/30 px-3 py-2">
                        <div className="text-[11px] text-ink-soft">整体区间</div>
                        <div className="num text-[13px] leading-6">
                          {firstDate ?? "—"} → {lastDate ?? "—"}
                        </div>
                        <div className="text-[11px] text-ink-soft">核心两源并集 · 全量可浏览</div>
                      </div>
                      <div className="min-w-0 rounded-[var(--radius-control)] border border-line/80 bg-paper-deep/30 px-3 py-2">
                        <div className="text-[11px] text-ink-soft">核心在库</div>
                        <div className="num text-[13px] leading-6">
                          {coverage.isLoading ? "…" : coverageSummary.present} 天
                          <span className="ml-1 text-[11px] text-ink-soft">
                            / 跨度 {coverageSummary.span || "—"} 天
                          </span>
                        </div>
                        <div className="text-[11px] text-ink-soft">两源任一有数据即计入</div>
                      </div>
                      <div className="min-w-0 rounded-[var(--radius-control)] border border-line/80 bg-paper-deep/30 px-3 py-2">
                        <div className="text-[11px] text-ink-soft">上次同步</div>
                        <div className="text-[12px] leading-6">{lastRunText}</div>
                        <div className="num text-[11px] text-ink-soft">
                          上次成功 {fmtNewsDT(health.data?.last_success_at)}
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 space-y-2">
                      {coreCoverage.map((c) => {
                        const h = healthSources.find((s) => s.source === c.source);
                        return (
                          <div
                            key={c.source}
                            data-news-coverage-source={c.source}
                            className="min-w-0 border border-line/80 bg-paper-deep/20 px-3 py-2"
                          >
                            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                              <span className="flex flex-wrap items-center gap-1.5 text-[12px] font-medium">
                                {c.name}
                                {c.source === "aihot" && h?.upstream_status === "ok" ? (
                                  <Badge
                                    tone="neutral"
                                    size="sm"
                                    title="AI Hot 官方 API 直连；历史日由官方 API 回补（官方稿，非 rawdb）"
                                  >
                                    官方 API
                                  </Badge>
                                ) : (
                                  <UpstreamBadge status={h?.upstream_status} />
                                )}
                              </span>
                              <span className="num text-[11.5px]">
                                覆盖率 <b className="text-ink">{coveragePct(c.coverage)}</b>
                              </span>
                            </div>
                            <div className="num mt-1 text-[11px] leading-4 text-ink-soft">
                              首日 {c.first_date ?? "—"} · 末日 {c.last_date ?? "—"} · 在库{" "}
                              {c.present_days}/{c.span_days ?? "—"} 天 · 条目{" "}
                              {c.item_count.toLocaleString()} 条
                            </div>
                            <div
                              className={`mt-0.5 break-words text-[11px] leading-4 ${
                                c.missing_count > 0 ? "text-warning" : "text-ink-soft"
                              }`}
                            >
                              缺日：{gapText(c.missing_days, 12)}
                              {c.missing_count > 0 ? `（${c.missing_count} 天，不补假数据）` : ""}
                            </div>
                          </div>
                        );
                      })}
                      {picksCoverage && (
                        <p className="text-[11px] leading-4 text-ink-soft">
                          另：每日精选历史归档{" "}
                          {archiveCoverage?.digest_days ?? picksCoverage.present_days} 天（
                          {picksCoverage.first_date} ~ {picksCoverage.last_date}），冻结导入、不计入来源健康与上述核心统计。
                        </p>
                      )}
                    </div>

                    {/* 按月覆盖概览（只读）：随折叠区默认收起；展开后按月取数（≤31 天/次，与滚轮共用缓存） */}
                    <div
                      className="mt-3 border-t border-panel-line/70 pt-3"
                      data-news-overview
                      aria-label="按月覆盖概览（只读）"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                        <h3 className="text-[13.5px] font-medium">按月覆盖概览（只读）</h3>
                        <span className="num text-[11px] text-ink-soft">
                          {overviewDays.length > 0
                            ? `${monthLabel(activeOverviewMonth)} · 有数据 ${overviewPresent}/${overviewDays.length} 天`
                            : activeOverviewMonth
                              ? `${monthLabel(activeOverviewMonth)} · 读取中…`
                              : "暂无月份"}
                        </span>
                      </div>
                      {months.length === 0 ? (
                        <p className="mt-2 text-[12px] text-ink-soft">暂无资讯记录；同步成功后会在此出现。</p>
                      ) : (
                        <>
                          <div
                            className="mt-2 flex min-w-0 flex-wrap items-center gap-1.5"
                            role="group"
                            aria-label="月份选择"
                          >
                            <span className="mr-1 text-[11px] text-ink-soft">月份</span>
                            {months.map((m) => (
                              <button
                                key={m}
                                type="button"
                                data-news-month={m}
                                aria-pressed={activeOverviewMonth === m}
                                onClick={() => setMonth(m)}
                                className="chip min-h-11 min-w-[56px] px-2.5 text-[12px]"
                              >
                                {monthLabel(m)}
                              </button>
                            ))}
                          </div>

                          {overviewQ.isLoading && <Skeleton className="mt-2.5 h-28 w-full" />}
                          {overviewQ.isError && (
                            <CardNotice tone="error" className="mt-2">
                              按月数据读取失败：{apiErrorMessage(overviewQ.error, "请确认后端在线")}
                            </CardNotice>
                          )}
                          {!overviewQ.isLoading && !overviewQ.isError && overviewDays.length > 0 && (
                            <div className="mt-2.5 grid grid-cols-2 gap-1.5 min-[420px]:grid-cols-3 min-[640px]:grid-cols-4 min-[1000px]:grid-cols-6">
                              {overviewDays.map((d) => {
                                const active = effectiveDate === d.date;
                                const missing = d.status === "missing";
                                const partial = d.status === "partial";
                                const isLatest = d.date === latestDate;
                                const gapNote = partial ? missingSourcesText(d.gaps) : "";
                                return (
                                  <button
                                    key={d.date}
                                    type="button"
                                    data-news-day={d.date}
                                    data-day-status={d.status}
                                    disabled={missing}
                                    aria-pressed={active}
                                    title={`${d.date} 周${weekdayCn(d.date)} · ${DAY_STATUS_CN[d.status] ?? d.status} · 共 ${d.total} 条${
                                      gapNote ? `（${gapNote}）` : ""
                                    }`}
                                    onClick={() => chooseDate(d.date)}
                                    className={`min-h-[68px] min-w-0 rounded-[var(--radius-control)] border px-2 py-1.5 text-left transition-colors ${
                                      active
                                        ? "border-accent bg-accent/10 text-ink"
                                        : missing
                                          ? "cursor-not-allowed border-dashed border-line text-ink-soft opacity-60"
                                          : pickTone(partial)
                                    }`}
                                  >
                                    <span className="flex items-baseline justify-between gap-1">
                                      <span className="num text-[12px]">{mmdd(d.date)}</span>
                                      <span className="text-[11px] text-ink-soft">
                                        {weekdayCn(d.date)}
                                        {isLatest ? " · 最新" : ""}
                                      </span>
                                    </span>
                                    <span
                                      className={`num mt-0.5 block text-[11px] leading-4 ${
                                        active ? "text-accent" : partial ? "text-warning" : "text-ink-soft"
                                      }`}
                                    >
                                      {missing
                                        ? "缺失 · 上游未产出"
                                        : `${d.total} 条 · ${
                                            partial ? gapNote || "部分来源缺失" : DAY_STATUS_CN[d.status] ?? d.status
                                          }`}
                                    </span>
                                    {!missing && (
                                      <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[10px] leading-3 text-ink-soft">
                                        {d.present.map((s) => (
                                          <span key={s} className="num">
                                            {newsSourceShort(s)} {d.counts[s] ?? 0}
                                          </span>
                                        ))}
                                        <DayUpstreamTags day={d} />
                                      </span>
                                    )}
                                  </button>
                                );
                              })}
                            </div>
                          )}

                          <p className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] leading-4 text-ink-soft">
                            <span>
                              齐全 = 两源均有数据；部分 = 至少缺一源；缺失日不可点。逐日徽标：rawdb = 历史原始榜单补录，
                              快照 = newsnow 热榜快照，回补 = 官方 API 历史回补，日报 = 历史日报快照。
                            </span>
                            {trCoverage && trCoverage.missing_count > 0 && (
                              <span className="flex flex-wrap items-center gap-1.5 text-warning">
                                世界新闻缺日 {trCoverage.missing_count} 天（{gapText(trCoverage.missing_days, 12)}），不补
                              </span>
                            )}
                          </p>
                        </>
                      )}
                    </div>

                    {notes.length > 0 && (
                      <details className="fold-block mt-3 border border-line/80">
                        <summary className="flex min-h-10 cursor-pointer flex-wrap items-center justify-between gap-2 bg-paper-deep/30 px-3 py-2 text-[11.5px]">
                          <span>同步说明 / 存储与安全检查</span>
                          <span className="flex items-center gap-2 text-[11px] text-ink-soft">
                            本地 read-only 模型
                            <Icon name="chevron-down" size={13} className="fold-chevron" />
                          </span>
                        </summary>
                        <div className="px-3 py-2 text-[11px] leading-5 text-ink-soft">
                          <ul className="list-disc space-y-0.5 pl-4">
                            {notes.map((n, i) => (
                              <li key={i}>{n}</li>
                            ))}
                          </ul>
                          <p className="mt-1">
                            安全：仅 http/https 外链在新窗口打开（rel=noopener noreferrer nofollow）；
                            图片不自动加载；仅个人本地阅读，不对外转载。
                          </p>
                        </div>
                      </details>
                    )}
                  </>
                )}
              </section>
            </div>
          </details>

          {/* ---- 折叠：资讯检索（全量） ---- */}
          <details
            id="news-feed"
            data-intel-feed
            className="fold-block min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel shadow-panel"
            open={feedOpen}
            onToggle={(e) => setFeedOpen(e.currentTarget.open)}
          >
            <summary className="flex min-h-[56px] cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 min-[700px]:px-5">
              <span className="flex flex-wrap items-center gap-2">
                <span className="text-[15px] font-medium leading-6">资讯检索（全量）</span>
                {feedFiltersActive && (
                  <span className="border border-accent/40 bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent">
                    已筛选
                  </span>
                )}
              </span>
              <span className="flex flex-wrap items-center gap-2 text-[11px] text-ink-soft">
                <span className="num">
                  {feed.data ? `${feedTotal} 条` : "按条件检索"} · 关键词 / 来源 / 日期
                </span>
                <Icon name="chevron-down" size={13} className="fold-chevron" />
              </span>
            </summary>
            <div className="border-t border-panel-line/70 px-4 py-4 min-[700px]:px-5">
              <div className="space-y-3">
                <p
                  className="border border-line/70 bg-paper-deep/30 px-3 py-2 text-[11px] leading-5 text-ink-soft"
                  data-intel-feed-note
                >
                  覆盖 <b className="text-ink">AI Hot + TrendRadar 全部核心条目</b>
                  {coreItemCount > 0 && (
                    <>
                      （当前 <span className="num text-ink">{coreItemCount.toLocaleString()}</span> 条，随每日同步增长）
                    </>
                  )}
                  ；检索标题 / 摘要 / 来源名，不含日报正文；
                  <b className="text-ink">不含已冻结的每日精选归档</b>（归档见下方独立区块）。
                  「只看公司线索」= 命中你的研报与公司缓存名单（非语义实体识别）。
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="搜索标题 / 摘要 / 公司，如：英伟达、宁德时代"
                    aria-label="搜索资讯"
                    data-news-search
                    className="control min-h-11 min-w-0 flex-1 min-[701px]:max-w-[340px]"
                  />
                  <button
                    type="button"
                    onClick={() => setParam("company", companyOnly ? null : "1")}
                    aria-pressed={companyOnly}
                    data-news-company-only
                    className="chip min-h-11 px-3"
                  >
                    只看公司线索
                  </button>
                  {dateFilter && (
                    <span className="flex min-h-11 items-center gap-1.5 rounded-[var(--radius-chip)] border border-accent/40 bg-accent/10 px-2.5 text-[11px] text-accent">
                      日期 <span className="num">{dateFilter}</span>
                      <button
                        type="button"
                        onClick={() => setParam("fdate", null)}
                        aria-label="清除日期筛选"
                        className="ml-1 grid min-h-8 min-w-8 place-items-center rounded-full border border-accent/30 px-1.5 text-[13px] leading-none"
                      >
                        ×
                      </button>
                    </span>
                  )}
                  {feedFiltersActive && (
                    <button
                      type="button"
                      onClick={clearFilters}
                      className="min-h-11 text-[11.5px] text-accent hover:underline"
                    >
                      清除筛选
                    </button>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="来源筛选">
                  <span className="mr-1 text-[11px] text-ink-soft">来源</span>
                  <button
                    type="button"
                    onClick={() => setParam("src", null)}
                    aria-pressed={!srcFilter}
                    data-news-filter-source=""
                    className="chip min-h-11 px-2.5"
                  >
                    全部
                    <span className="num chip-count ml-1">{feedTotal}</span>
                  </button>
                  {NEWS_SOURCE_ORDER.map((key) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setParam("src", srcFilter === key ? null : key)}
                      aria-pressed={srcFilter === key}
                      data-news-filter-source={key}
                      className="chip min-h-11 px-2.5"
                    >
                      {NEWS_SOURCE_LABEL[key]}
                      {feedCounts[key] != null && (
                        <span className="num chip-count ml-1">{feedCounts[key]}</span>
                      )}
                    </button>
                  ))}
                </div>

                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-t border-line/60 pt-2 text-[11px] text-ink-soft">
                  <span>
                    已显示 <b className="num text-ink">{feedShown}</b> / 共{" "}
                    <b className="num text-ink">{feed.data ? feedTotal : "—"}</b> 条
                    {qParam.trim() && (
                      <>
                        {" "}
                        · 关键词「<b className="text-ink">{qParam.trim()}</b>」
                      </>
                    )}
                    {dateFilter && <> · 日期 {dateFilter}</>}
                    {companyOnly && <> · 仅公司线索</>}
                  </span>
                  <span className="num">
                    {Object.entries(feedCounts)
                      .map(([k, v]) => `${newsSourceShort(k)} ${v}`)
                      .join(" / ")}
                  </span>
                </div>

                {feed.isLoading && (
                  <div className="space-y-2">
                    {[...Array(5)].map((_, i) => (
                      <Skeleton key={i} className="h-14 w-full" />
                    ))}
                  </div>
                )}
                {feed.isError && (
                  <CardNotice tone="error">
                    信息流读取失败：{apiErrorMessage(feed.error, "请确认后端在线")}
                  </CardNotice>
                )}
                {!feed.isLoading && !feed.isError && feedItems.length === 0 && (
                  <div className="border border-dashed border-line px-4 py-8 text-center text-[12.5px] leading-6 text-ink-soft">
                    {qParam.trim() ? (
                      <>没有找到与「{qParam.trim()}」匹配的线索；试试公司简称、英文名或调整来源/日期筛选。</>
                    ) : dateFilter ? (
                      <>
                        {dateFilter} 该筛选下没有条目
                        {activeDay?.status === "partial"
                          ? `：${missingSourcesText(activeDay.gaps)}（缺口日如实展示，不补数据）。`
                          : "；该日为缺失日或上游未产出。"}
                      </>
                    ) : (
                      <>暂无匹配条目；资讯尚未同步或来源未产出。</>
                    )}
                  </div>
                )}
                {feedItems.length > 0 && (
                  <>
                    <ul className="min-w-0">
                      {feedItems.map((item, idx) => (
                        <FeedRow
                          key={`${item.source}-${item.date}-${item.id ?? idx}`}
                          item={item}
                          onOpen={openReader}
                        />
                      ))}
                    </ul>
                    <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                      {hasMore ? (
                        <button
                          type="button"
                          onClick={() => void feed.fetchNextPage()}
                          disabled={feed.isFetchingNextPage}
                          data-news-load-more
                          className="min-h-11 border border-ink px-5 text-[12px] transition-colors hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          {feed.isFetchingNextPage ? "加载中…" : `加载更多（剩余 ${feedTotal - feedShown} 条）`}
                        </button>
                      ) : (
                        feedTotal > 0 && (
                          <span className="text-[11px] text-ink-soft">已显示全部 {feedTotal} 条</span>
                        )
                      )}
                    </div>
                  </>
                )}
              </div>
            </div>
          </details>

          {/* ---- 历史归档：每日精选（折叠，冻结，不计来源健康） ---- */}
          <details
            id="news-archive"
            data-news-archive
            className="fold-block min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel shadow-panel"
            open={archiveOpen}
            onToggle={(e) => setArchiveOpen(e.currentTarget.open)}
          >
            <summary className="flex min-h-[56px] cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 min-[700px]:px-5">
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                <span className="text-[15px] font-medium leading-6">历史归档 · 每日精选（已冻结）</span>
                <span className="border border-gold/70 bg-note px-1.5 py-0.5 text-[11px] text-gold">
                  不计入来源健康
                </span>
              </span>
              <span className="flex items-center gap-2 text-[11px] text-ink-soft">
                <span className="num">
                  {archiveCoverage?.digest_days ?? picksCoverage?.present_days ?? "—"} 天 ·{" "}
                  {picksCoverage?.item_count ?? "—"} 条 · 最新{" "}
                  {mmdd(archiveCoverage?.latest_date)}
                </span>
                <Icon name="chevron-down" size={13} className="fold-chevron" />
              </span>
            </summary>
            <div className="border-t border-panel-line/70 px-4 py-4 min-[700px]:px-5">
              <p className="border border-gold/40 bg-note px-3 py-2 text-[11px] leading-5 text-ink-soft">
                每日精选是上游基于当时多个信息源内容生成的{" "}
                <b className="text-ink">LLM 编辑摘要</b>
                （约 5 条/日 + 数字/领域速览），条目<b className="text-ink">没有原文链接</b>；
                2026-12-10 起已停止导入，仅保留本地历史归档（
                {picksCoverage?.first_date ?? "—"} ~ {picksCoverage?.last_date ?? "—"}）。
                它不是独立信息源，不参与来源健康、覆盖率与核心计数。
              </p>

              {archiveDays.isLoading && <Skeleton className="mt-3 h-16 w-full" />}
              {archiveDays.isError && (
                <CardNotice tone="error" className="mt-3">
                  精选归档日期读取失败：{apiErrorMessage(archiveDays.error, "请确认后端在线")}
                </CardNotice>
              )}
              {picksDays.length > 0 && (
                <>
                  <div className="mt-3 grid grid-cols-3 gap-1.5 min-[560px]:grid-cols-4 min-[1000px]:grid-cols-6">
                    {picksDays.map((d) => {
                      const active = activeArchiveDate === d.date;
                      const missing = !d.present.length;
                      return (
                        <button
                          key={d.date}
                          type="button"
                          data-news-archive-date={d.date}
                          disabled={missing}
                          aria-pressed={active}
                          onClick={() => setArchiveDate(d.date)}
                          title={`${d.date} · ${missing ? "缺失" : `${d.total} 条`}`}
                          className={`min-h-11 rounded-[var(--radius-control)] border px-2 py-1 text-left text-[11px] transition-colors ${
                            active
                              ? "border-accent bg-accent/10 text-ink"
                              : missing
                                ? "cursor-not-allowed border-dashed border-line text-ink-soft opacity-60"
                                : "border-line text-ink-soft hover:border-ink/30 hover:text-ink"
                          }`}
                        >
                          <span className="num block">{mmdd(d.date)}</span>
                          <span className={`num block text-[11px] ${active ? "text-accent" : "text-ink-soft"}`}>
                            {missing ? "缺" : `${d.total} 条`}
                          </span>
                        </button>
                      );
                    })}
                  </div>

                  {activeArchiveDate && (
                    <div className="mt-3 border border-line/80">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 bg-paper-deep/30 px-3 py-2 text-[11px]">
                        <span className="num">
                          {activeArchiveDate} · 精选摘要{" "}
                          {archiveFeed.data ? `${archiveFeed.data.total} 条` : "…"}
                        </span>
                        <span className="text-[11px] text-ink-soft">上游编辑摘要 · 无原文链接</span>
                      </div>
                      {archiveFeed.isLoading && <Skeleton className="m-3 h-16 w-full" />}
                      {archiveFeed.isError && (
                        <CardNotice tone="error" className="m-3">
                          精选条目读取失败：{apiErrorMessage(archiveFeed.error, "请确认后端在线")}
                        </CardNotice>
                      )}
                      {!archiveFeed.isLoading &&
                        !archiveFeed.isError &&
                        picksFeedItems.length === 0 && (
                          <p className="px-3 py-4 text-[11.5px] leading-5 text-ink-soft">
                            该日没有归档条目（上游可能为降级稿或空稿）。
                          </p>
                        )}
                      {picksFeedItems.length > 0 && (
                        <ul className="min-w-0">
                          {picksFeedItems.map((item, idx) => (
                            <li
                              key={`${item.id ?? idx}`}
                              data-news-archive-item
                              className="border-b border-line/50 px-3 py-2.5 last:border-b-0"
                            >
                              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                                {item.section && (
                                  <span className="border border-line px-1.5 py-0.5 text-[11px] text-ink-soft">
                                    {item.section}
                                  </span>
                                )}
                                <span className="num text-[11px] text-ink-soft">{item.date}</span>
                              </div>
                              <div className="mt-1 break-words text-[12.5px] leading-5">
                                {item.title}
                              </div>
                              {item.summary && (
                                <p className="mt-0.5 line-clamp-4 whitespace-pre-line break-words text-[11px] leading-5 text-ink-soft">
                                  {item.summary}
                                </p>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </details>

          <p className="text-[11px] leading-5 text-ink-soft">
            核心来源：AI Hot 官方 API（aihot.news）· 世界新闻（TrendRadar 官网 + newsnow 公开实例，
            newsnow 快照无官方 AI 分析/RSS）；历史日报（rawdb/官方）只读保留并逐日标注。
            内容全部本地存储，仅“原文”外链会联网；第三方公开内容摘要，保留来源与原文链接，仅供个人学习，
            不构成投资建议。运行时数据链路不依赖用户 GitHub 仓库。
            <Link to="/settings#settings-tasks" className="ml-1 text-accent hover:underline">
              调整资讯同步时间 →
            </Link>
          </p>
        </div>

        {readerOpen && (
          <NewsReader
            source={openSource}
            date={openDate}
            highlightTitle={highlightTitle}
            onClose={closeReader}
            healthSource={healthSources.find((s) => s.source === openSource) ?? null}
            fallbackItem={fallbackItem}
          />
        )}
      </div>
    </div>
  );
}
