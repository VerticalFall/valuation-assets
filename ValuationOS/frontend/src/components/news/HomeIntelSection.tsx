import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import {
  healthFreshCount,
  intelHref,
  mmdd,
  type NewsHealth,
  type NewsToday,
} from "../../lib/news";
import { NewsSourceBadge, companyBrief } from "./NewsCommon";
import { Skeleton } from "../Skeleton";
import { Badge } from "../ui/Badge";
import { Icon } from "../ui/Icon";

/**
 * 首页“今日情报”：三卡之后、最近研报之前，最多 5 条。
 * 独立加载与降级，失败不影响首页三卡；所有条目点击进入 /intel 并打开对应 digest/条目。
 */
export function HomeIntelSection() {
  const today = useQuery({
    queryKey: ["news-today", 5],
    queryFn: () => api<NewsToday>("/news/today?limit=5"),
    retry: 0,
  });
  const health = useQuery({
    queryKey: ["news-health"],
    queryFn: () => api<NewsHealth>("/news/health"),
    retry: 0,
    refetchInterval: 120_000,
  });

  const { fresh, total } = healthFreshCount(health.data);
  let healthText = "健康未知";
  let healthTone: "neutral" | "success" | "warning" = "neutral";
  if (health.isLoading) {
    healthText = "健康检查中";
  } else if (health.isError) {
    healthText = "健康未知";
  } else if (health.data?.sync_running) {
    healthText = "同步中…";
    healthTone = "warning";
  } else if (total > 0) {
    healthText = `${fresh}/${total} 源新鲜`;
    healthTone = fresh === total ? "success" : "warning";
  }

  const items = today.data?.items ?? [];
  const syncAt = health.data?.last_success_at;

  return (
    <section
      data-home-intel
      className="mb-8 min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-[var(--space-panel)] shadow-panel max-[700px]:p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-display text-lg font-semibold">今日情报</h2>
          <Badge tone={healthTone} size="sm">
            {healthText}
          </Badge>
          {today.data?.available && today.data.date && (
            <span className="num text-[11px] text-ink-soft">数据日 {today.data.date}</span>
          )}
          {syncAt && (
            <span className="hidden text-[11px] text-ink-soft min-[700px]:inline">
              同步于 {syncAt.replace("T", " ").slice(0, 16)}
            </span>
          )}
        </div>
        <Link
          to="/intel"
          className="inline-flex items-center gap-0.5 text-[12.5px] text-accent hover:underline"
        >
          进入情报台
          <Icon name="chevron-right" size={13} />
        </Link>
      </div>

      {today.isLoading ? (
        <div className="mt-3 space-y-2">
          {[...Array(5)].map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : today.isError || !today.data?.available || items.length === 0 ? (
        <div className="mt-3 rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 px-4 py-6 text-center text-[12.5px] leading-6 text-ink-soft">
          {today.isError
            ? "情报读取失败（不影响上方三卡与下方研报）。"
            : "资讯尚未同步，或当前没有可用的情报速览（来源未更新）。"}
          <Link to="/intel" className="ml-1 inline-flex items-center gap-0.5 text-accent hover:underline">
            去情报台查看原因
            <Icon name="chevron-right" size={12} />
          </Link>
        </div>
      ) : (
        <ul className="mt-2 min-w-0">
          {items.slice(0, 5).map((item, idx) => {
            const brief = companyBrief(item.company_matches, 2);
            return (
              <li key={`${item.source}-${item.date}-${item.kind}-${item.id ?? idx}`}>
                <Link
                  to={intelHref(item)}
                  data-home-intel-item
                  className="group flex min-h-[44px] min-w-0 flex-wrap items-start gap-x-2.5 gap-y-1 border-b border-panel-line/60 py-2.5 transition-colors last:border-b-0 hover:bg-paper-deep/20"
                >
                  <span className="flex shrink-0 items-center gap-1.5 pt-0.5">
                    <NewsSourceBadge source={item.source} sourceName={item.source_name} />
                    <span className="num text-[11px] text-ink-soft">{mmdd(item.date)}</span>
                  </span>
                  <span className="min-w-0 flex-1 basis-[15rem]">
                    <span className="block text-[13px] leading-5 group-hover:text-accent">
                      {item.title}
                    </span>
                    {item.kind === "digest" && item.summary && (
                      <span className="mt-0.5 block text-[11px] leading-4 text-ink-soft">
                        {item.summary}
                      </span>
                    )}
                    {brief && (
                      <span className="mt-0.5 block text-[11px] leading-4 text-ink-soft">
                        公司线索：{brief}
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 pt-0.5 text-[11px] text-ink-soft">
                    {item.kind === "digest" ? "整篇 →" : "阅读 →"}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-2 text-[11px] leading-4 text-ink-soft">
        资讯本地存储，打开“原文”才联网；第三方公开内容摘要，保留来源与原文链接，仅供个人学习，不构成投资建议。
      </p>
    </section>
  );
}
