import { useQuery } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../../lib/api";
import {
  DAY_STATUS_CN,
  mmdd,
  newsSourceShort,
  type NewsDaySummary,
  type NewsFeed,
  type NewsItem,
} from "../../lib/news";
import { Skeleton } from "../Skeleton";
import { Icon } from "../ui/Icon";
import { NewsSourceBadge } from "./NewsCommon";
import { CardNotice } from "../settings/SettingsCard";

const STAGE_LIMIT = 8;

/** 当日原始条目最多展示条数（折叠标题使用）。 */
export const DAY_ITEMS_LIMIT = STAGE_LIMIT;

/** 合并两源时各取若干条后交错，保证两源都有露出。 */
function interleave(ai: NewsItem[], tr: NewsItem[], limit: number): NewsItem[] {
  const out: NewsItem[] = [];
  const max = Math.max(ai.length, tr.length);
  for (let i = 0; i < max && out.length < limit; i += 1) {
    if (ai[i]) out.push(ai[i]);
    if (tr[i] && out.length < limit) out.push(tr[i]);
  }
  return out;
}

function LatestRow({
  item,
  onOpen,
}: {
  item: NewsItem;
  onOpen: (item: NewsItem) => void;
}) {
  const meta = [item.section, item.platform, item.rank != null ? `#${item.rank}` : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="border-b border-panel-line/60 py-2.5 last:border-b-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <NewsSourceBadge source={item.source} sourceName={item.source_name} />
        <span className="num text-[11px] text-ink-soft">{mmdd(item.date)}</span>
        {meta && (
          <span className="min-w-0 break-words text-[11px] leading-4 text-ink-soft">{meta}</span>
        )}
      </div>
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="mt-0.5 block min-h-11 w-full min-w-0 text-left"
        title="打开所在整篇并在站内定位该条"
      >
        <span className="block break-words text-[13px] leading-5 hover:text-accent">
          {item.title}
        </span>
        {item.summary && (
          <span className="mt-0.5 line-clamp-2 block text-[11.5px] leading-5 text-ink-soft">
            {item.summary}
          </span>
        )}
      </button>
    </li>
  );
}

/**
 * 当日原始条目（Q9 方案 a）：原独立「最新内容」卡并入每日总结卡作为可折叠区的内容体。
 * - 按所选日期取数（date = 总结卡 displayDate）；合并两源（交错）或按源筛选，最多 8 条；
 * - 保留来源筛选 chips、空态/错误态、条目点击进入站内阅读器；
 * - 折叠外壳（<details id="intel-latest">、默认折叠/展开、标题「当日原始条目」）由 NewsSummaryCard 提供；
 * - 「查看全部 / 搜索」由父级展开并滚动到「资讯检索（全量）」（#news-feed）。
 */
export function IntelLatestPanel({
  date,
  activeDay,
  source,
  onSourceChange,
  onOpenItem,
  onViewAll,
}: {
  date: string | null;
  activeDay?: NewsDaySummary;
  source: "" | "aihot" | "trendradar";
  onSourceChange: (source: "" | "aihot" | "trendradar") => void;
  onOpenItem: (item: NewsItem) => void;
  onViewAll: () => void;
}) {
  const mergedQ = useQuery({
    queryKey: ["intel-latest-merged", date],
    queryFn: async () => {
      const suffix = `date=${encodeURIComponent(date!)}&limit=5`;
      const [ai, tr] = await Promise.all([
        api<NewsFeed>(`/news/feed?${suffix}&source=aihot`),
        api<NewsFeed>(`/news/feed?${suffix}&source=trendradar`),
      ]);
      return interleave(ai.items, tr.items, STAGE_LIMIT);
    },
    enabled: Boolean(date && !source),
    retry: 0,
  });

  const singleQ = useQuery({
    queryKey: ["intel-latest-single", date, source],
    queryFn: () =>
      api<NewsFeed>(
        `/news/feed?date=${encodeURIComponent(date!)}&source=${encodeURIComponent(source)}&limit=${STAGE_LIMIT}`,
      ),
    enabled: Boolean(date && source),
    retry: 0,
  });

  const items: NewsItem[] = source ? (singleQ.data?.items ?? []) : (mergedQ.data ?? []);
  const loading = source ? singleQ.isLoading : mergedQ.isLoading;
  const qError = source ? singleQ.error : mergedQ.error;
  const qIsError = source ? singleQ.isError : mergedQ.isError;
  const counts = activeDay?.counts ?? {};
  const total = activeDay?.status === "missing" ? 0 : activeDay?.total ?? 0;
  const missingDay = activeDay?.status === "missing";

  return (
    <div className="min-w-0" data-intel-day-items>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="当日原始条目来源筛选"
        >
          <span className="mr-1 text-[11px] text-ink-soft">来源</span>
          <button
            type="button"
            aria-pressed={!source}
            onClick={() => onSourceChange("")}
            className="chip min-h-11 px-2.5"
          >
            合并
            <span className="num chip-count ml-1">{total}</span>
          </button>
          <button
            type="button"
            aria-pressed={source === "aihot"}
            onClick={() => onSourceChange(source === "aihot" ? "" : "aihot")}
            className="chip min-h-11 px-2.5"
          >
            AI-HOT
            <span className="num chip-count ml-1">{counts.aihot ?? 0}</span>
          </button>
          <button
            type="button"
            aria-pressed={source === "trendradar"}
            onClick={() => onSourceChange(source === "trendradar" ? "" : "trendradar")}
            className="chip min-h-11 px-2.5"
          >
            世界新闻
            <span className="num chip-count ml-1">{counts.trendradar ?? 0}</span>
          </button>
          {activeDay?.status === "partial" && (
            <span className="text-[11px] text-warning">
              {activeDay.gaps.map((g) => `缺${newsSourceShort(g)}`).join(" / ")}
            </span>
          )}
          {missingDay && (
            <span className="text-[11px] text-warning">
              {DAY_STATUS_CN[activeDay?.status ?? ""] ?? "缺失"} · 该日上游未产出
            </span>
          )}
        </div>
        <button type="button" onClick={onViewAll} className="btn btn-outline min-h-11">
          <Icon name="search" size={14} />
          查看全部 / 搜索
        </button>
      </div>

      {loading && (
        <div className="mt-2 space-y-2">
          {[...Array(4)].map((_, i) => (
            <Skeleton key={i} className="h-12 w-full" />
          ))}
        </div>
      )}
      {qIsError && (
        <CardNotice tone="error" className="mt-2">
          当日原始条目读取失败：{apiErrorMessage(qError, "请确认后端在线")}
        </CardNotice>
      )}
      {!loading && !qIsError && items.length === 0 && (
        <p className="mt-3 border border-dashed border-line px-3 py-5 text-center text-[12px] leading-5 text-ink-soft">
          {missingDay
            ? "该日缺失（上游未产出）；不补假数据。可用顶部日期条选择其他日期，或展开下方“历史与数据覆盖”查看。"
            : "该筛选下暂无条目。"}
        </p>
      )}
      {!loading && items.length > 0 && (
        <ul className="mt-1 min-w-0">
          {items.slice(0, STAGE_LIMIT).map((item, idx) => (
            <LatestRow
              key={`${item.source}-${item.date}-${item.id ?? idx}`}
              item={item}
              onOpen={onOpenItem}
            />
          ))}
        </ul>
      )}

      <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-panel-line/60 pt-2 text-[11px] leading-4 text-ink-soft">
        <span>
          合并 = AI-HOT 与世界新闻交错；按所选日期取数，可在顶部日期条切换。
        </span>
        <button
          type="button"
          onClick={onViewAll}
          className="min-h-11 text-[11.5px] text-accent hover:underline"
        >
          查看全部与搜索 →
        </button>
      </div>
    </div>
  );
}
