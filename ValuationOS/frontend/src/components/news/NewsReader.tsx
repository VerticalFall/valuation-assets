import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../../lib/api";
import {
  fmtNewsDT,
  newsSourceLabel,
  type NewsDigest,
  type NewsItem,
  type NewsSourceHealth,
} from "../../lib/news";
import { NewsMarkdown } from "../NewsMarkdown";
import { Skeleton } from "../Skeleton";
import { Icon } from "../ui/Icon";
import {
  CompanyClues,
  NewsSourceBadge,
  NewsStatusBadge,
  SafeExtLink,
  UpstreamBadge,
} from "./NewsCommon";

/** 视口 < 1200px：阅读器挂到 body，避免被父级动画 transform 影响 fixed 定位。 */
function useNarrowReader(): boolean {
  const [narrow, setNarrow] = useState(() => {
    if (typeof window === "undefined") return false;
    return window.matchMedia("(max-width: 1199px)").matches;
  });
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 1199px)");
    const onChange = () => setNarrow(mq.matches);
    mq.addEventListener("change", onChange);
    setNarrow(mq.matches);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return narrow;
}

/**
 * 情报阅读器：整篇 digest（Markdown 消毒渲染）+ 条目列表 + attribution/许可。
 * 桌面由父级放在右侧 560px 粘性栏；移动端以全屏浮层呈现（portal 到 body）。
 */
export function NewsReader({
  source,
  date,
  highlightTitle,
  onClose,
  healthSource,
  fallbackItem,
}: {
  source: string;
  date: string;
  highlightTitle?: string;
  onClose: () => void;
  healthSource?: NewsSourceHealth | null;
  fallbackItem?: NewsItem | null;
}) {
  const q = useQuery({
    queryKey: ["news-digest", source, date],
    queryFn: () => api<NewsDigest>(`/news/digest/${encodeURIComponent(source)}/${encodeURIComponent(date)}`),
    enabled: Boolean(source && date),
    retry: 0,
    staleTime: 60_000,
  });

  const digest = q.data;
  const itemsBoxRef = useRef<HTMLDetailsElement>(null);
  const [itemsOpen, setItemsOpen] = useState(Boolean(highlightTitle));
  const narrow = useNarrowReader();

  useEffect(() => {
    if (!narrow) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, [narrow]);

  useEffect(() => {
    if (highlightTitle) setItemsOpen(true);
  }, [highlightTitle]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!digest || !highlightTitle) return;
    const box = itemsBoxRef.current;
    if (!box) return;
    const target = Array.from(
      box.querySelectorAll<HTMLElement>("[data-digest-item]"),
    ).find((el) => el.dataset.title === highlightTitle);
    if (!target) return;
    // 等 details 展开完成后只滚动阅读器容器，避免把整个页面一起滚走。
    window.setTimeout(() => {
      const scroller = target.closest("[data-news-reader]") as HTMLElement | null;
      if (!scroller) {
        target.scrollIntoView({ block: "nearest" });
        return;
      }
      const targetRect = target.getBoundingClientRect();
      const scrollerRect = scroller.getBoundingClientRect();
      if (targetRect.top < scrollerRect.top || targetRect.bottom > scrollerRect.bottom) {
        scroller.scrollTop += targetRect.top - scrollerRect.top - Math.min(160, scrollerRect.height / 4);
      }
    }, 60);
  }, [digest, highlightTitle]);

  const sourceLabel = newsSourceLabel(source, healthSource?.name ?? digest?.source);
  const digestItems = digest?.items ?? [];
  const digestMeta = digest?.meta;
  const fallbackMatches =
    fallbackItem && fallbackItem.source === source && fallbackItem.date === date ? fallbackItem : null;

  const panel = (
    <aside
      data-news-reader
      data-news-reader-source={source}
      data-news-reader-date={date}
      className="min-w-0 border border-panel-line bg-panel shadow-panel max-[1199px]:fixed max-[1199px]:inset-0 max-[1199px]:z-40 max-[1199px]:overflow-y-auto max-[1199px]:border-0 min-[1200px]:sticky min-[1200px]:top-4 min-[1200px]:max-h-[calc(100vh-2rem)] min-[1200px]:overflow-y-auto"
      aria-label="资讯阅读器"
    >
      <div className="sticky top-0 z-10 flex items-center justify-between gap-2 border-b border-panel-line bg-panel px-4 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <NewsSourceBadge source={source} sourceName={healthSource?.name} />
          <span className="num text-[11px] text-ink-soft">{date}</span>
          {healthSource && <NewsStatusBadge status={healthSource.status} />}
          <UpstreamBadge status={digest?.meta?.upstream_status} />
          {digest?.meta?.archive && (
            <span className="border border-gold/70 bg-note px-1.5 py-0.5 text-[11px] leading-4 text-gold">
              历史归档
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          data-news-reader-close
          className="grid h-11 w-11 shrink-0 place-items-center border border-line text-[16px] leading-none text-ink-soft transition-colors hover:border-ink hover:text-ink"
          aria-label="关闭阅读器"
          title="关闭（Esc）"
        >
          ×
        </button>
      </div>

      <div className="px-4 pb-6 pt-4">
        {q.isLoading && (
          <div className="space-y-2">
            <Skeleton className="h-7 w-4/5" />
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-40 w-full" />
          </div>
        )}

        {q.isError && (
          <div className="space-y-3">
            <div className="border border-danger/40 bg-danger/5 px-3 py-2.5 text-[12.5px] leading-5 text-danger">
              日报读取失败：{apiErrorMessage(q.error, "该来源在该日期没有资讯数据")}
            </div>
            {fallbackMatches ? (
              <div className="border border-line bg-paper-deep/40 px-3 py-2.5">
                <div className="text-[13px] font-medium">{fallbackMatches.title}</div>
                {fallbackMatches.summary && (
                  <p className="mt-1 text-[12px] leading-5 text-ink-soft">{fallbackMatches.summary}</p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-3 text-[12px]">
                  <SafeExtLink url={fallbackMatches.url} />
                  {fallbackMatches.section && (
                    <span className="text-ink-soft">{fallbackMatches.section}</span>
                  )}
                </div>
              </div>
            ) : (
              <p className="text-[12px] leading-5 text-ink-soft">
                可能是上游当日未产出或该日期缺失；请在「按日浏览」查看其他日期，或在「同步与覆盖率」确认缺口。
              </p>
            )}
          </div>
        )}

        {digest && (
          <article className="min-w-0">
            <header className="mb-3 border-b border-panel-line/70 pb-3">
              <h2 className="font-display text-[18px] leading-6" data-news-reader-title>
                {digest.title || "（无标题日报）"}
              </h2>
              <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] leading-4 text-ink-soft">
                <span>{sourceLabel}</span>
                <span className="num">{digest.date || date}</span>
                <span className="num">{digestItems.length || digestMeta?.item_count || 0} 条</span>
                {healthSource?.latest_date && (
                  <>
                    <span aria-hidden>·</span>
                    <span>
                      最新 <span className="num">{healthSource.latest_date}</span>
                      {healthSource.lag_days != null && healthSource.lag_days > 0
                        ? ` · 滞后 ${healthSource.lag_days} 天`
                        : " · 当日/最新"}
                    </span>
                  </>
                )}
                {digestMeta?.parse_status && digestMeta.parse_status !== "ok" && (
                  <span className="text-warning">· 解析 {digestMeta.parse_status}</span>
                )}
              </p>
            </header>

            {digestMeta?.upstream_status === "rawdb_backfill" && (
              <div className="mb-3 border border-gold/60 bg-note px-3 py-2 text-[11px] leading-5 text-ink-soft">
                <span className="font-medium text-gold">历史 rawdb 补录</span>
                ：该历史日期官方日报未产出，保留 TrendRadar rawdb 原始榜单补录（无 AI 分析/RSS），
                仅为历史快照、不改写。
              </div>
            )}
            {digestMeta?.upstream_status === "newsnow_snapshot" && (
              <div className="mb-3 border border-accent/40 bg-accent/5 px-3 py-2 text-[11px] leading-5 text-ink-soft">
                <span className="font-medium text-accent">newsnow 热榜快照</span>
                ：TrendRadar 官网配置 + newsnow 公开实例的当前热榜条目（11 平台），
                无官方 AI 分析/RSS；公开实例无 SLA，缺失平台按 partial 如实标注。
              </div>
            )}
            {digestMeta?.archive && (
              <div className="mb-3 border border-gold/60 bg-note px-3 py-2 text-[11px] leading-5 text-ink-soft">
                <span className="font-medium text-gold">历史归档</span>
                ：每日精选为上游基于多源内容生成的 LLM 编辑摘要（无原文链接），
                2026-12-10 起停止导入，仅保留本地历史，不计入来源健康。
              </div>
            )}

            {digest.body_md?.trim() ? (
              <NewsMarkdown text={digest.body_md} />
            ) : (
              <p className="border border-dashed border-line px-3 py-4 text-[12px] text-ink-soft">
                该日报没有可渲染的正文，请查看下方条目列表。
              </p>
            )}

            {digestItems.length > 0 && (
              <details
                className="fold-block mt-4 border border-panel-line/80"
                open={itemsOpen}
                onToggle={(e) => setItemsOpen(e.currentTarget.open)}
                ref={itemsBoxRef}
                data-news-digest-items
              >
                <summary className="flex min-h-11 cursor-pointer flex-wrap items-center justify-between gap-2 bg-paper-deep/40 px-3 py-2 text-[12px]">
                  <span className="font-medium">本期条目（{digestItems.length}）</span>
                  <span className="flex items-center gap-1.5 text-[11px] text-ink-soft">
                    条目可跳原文（如有）
                    <Icon name="chevron-down" size={13} className="fold-chevron" />
                  </span>
                </summary>
                <ul className="px-3 py-2">
                  {digestItems.map((item) => {
                    const highlighted = Boolean(highlightTitle && item.title === highlightTitle);
                    return (
                      <li
                        key={item.id}
                        data-digest-item
                        data-title={item.title ?? ""}
                        className={`border-b border-panel-line/50 py-2 last:border-b-0 ${
                          highlighted ? "-mx-2 bg-note px-2" : ""
                        }`}
                      >
                        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                          <span className="num shrink-0 text-[11px] text-ink-soft">
                            {String(item.ord).padStart(2, "0")}
                          </span>
                          <span className="min-w-0 flex-1 break-words text-[12.5px] leading-5">
                            {item.title ?? "（无标题）"}
                          </span>
                          <SafeExtLink url={item.url} className="shrink-0 text-[11px]" />
                        </div>
                        <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] leading-4 text-ink-soft">
                          {item.section && <span>{item.section}</span>}
                          {item.platform && <span>{item.platform}</span>}
                          {item.rank != null && <span className="num">#{item.rank}</span>}
                          {item.published_time && <span className="num">{item.published_time}</span>}
                        </div>
                        <CompanyClues matches={item.company_matches} max={3} className="mt-1" />
                      </li>
                    );
                  })}
                </ul>
              </details>
            )}

            <div className="mt-4 space-y-1 border-t border-panel-line/70 pt-3 text-[11px] leading-5 text-ink-soft">
              {digestMeta?.attribution && <p>来源与署名：{digestMeta.attribution}</p>}
              {digestMeta?.license_note && <p>许可说明：{digestMeta.license_note}</p>}
              {digestMeta?.fetched_at && (
                <p className="num">抓取时间：{fmtNewsDT(digestMeta.fetched_at)}</p>
              )}
              {digestMeta?.remote_path && (
                <p className="break-all">快照路径：{digestMeta.remote_path}</p>
              )}
              <p className="border border-line bg-paper-deep/40 px-2 py-1.5 text-[11px] text-ink-soft">
                免责声明：仅供个人学习，不构成投资建议。资讯为第三方公开内容摘要，请以原文与来源为准。
              </p>
            </div>
          </article>
        )}
      </div>
    </aside>
  );

  if (narrow) return createPortal(panel, document.body);
  return panel;
}
