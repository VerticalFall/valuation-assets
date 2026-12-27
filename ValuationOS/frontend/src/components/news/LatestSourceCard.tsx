import {
  fmtNewsDT,
  gapText,
  mmdd,
  type NewsCoverageSource,
  type NewsDaySummary,
  type NewsHealth,
  type NewsSourceHealth,
} from "../../lib/news";
import { Badge } from "../ui/Badge";
import { Panel } from "../ui/Panel";
import { NewsnowBadge, NewsStatusBadge } from "./NewsCommon";

/**
 * 两源最新卡：AI-HOT（官方 API 直连）与 世界新闻（TrendRadar newsnow 快照）。
 * 只展示最新数据日与该日条数 + 来源/时间；点击打开对应日 digest。
 */
export function LatestSourceCard({
  variant,
  health,
  latestDay,
  coverage,
  healthData,
  onOpenDigest,
  onViewLatest,
}: {
  variant: "aihot" | "trendradar";
  health?: NewsSourceHealth;
  latestDay?: NewsDaySummary;
  coverage?: NewsCoverageSource;
  healthData?: NewsHealth | null;
  onOpenDigest: () => void;
  onViewLatest: () => void;
}) {
  const isAi = variant === "aihot";
  const name = health?.name ?? (isAi ? "AI-HOT" : "世界新闻（TrendRadar）");
  const count = latestDay?.counts?.[variant] ?? health?.item_count ?? 0;
  const aiHot = healthData?.ai_hot ?? null;
  const tr = healthData?.trend_radar ?? null;
  const gaps = coverage?.missing_days ?? health?.gaps ?? [];
  const checkedAt = isAi ? aiHot?.adapter_checked_at : (tr?.checked_at ?? healthData?.last_success_at);
  const platforms = tr?.ok_platforms ?? null;

  return (
    <div data-news-core-card={variant} className="min-w-0">
      <Panel
        ariaLabel={`${name} 最新来源卡`}
        title={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            {name}
            {isAi ? (
              <Badge tone="success" size="sm" title="AI Hot 官方 API 直连（aihot.news，无 key）">
                官方 API 直连
              </Badge>
            ) : (
              <NewsnowBadge />
            )}
          </span>
        }
        action={<NewsStatusBadge status={health?.status} />}
        className="h-full"
      >
        <div className="flex flex-wrap items-end justify-between gap-x-3 gap-y-1">
          <div className="flex min-w-0 items-baseline gap-2">
            <span className="num font-display text-[30px] leading-9">{mmdd(health?.latest_date)}</span>
            <span className="text-[11.5px] leading-5 text-ink-soft">
              最新日 · 当日 <b className="num text-ink">{count}</b> 条
            </span>
          </div>
          <span className="text-[11px] text-ink-soft">
            {health?.lag_days != null
              ? health.lag_days <= 0
                ? "当日已更新"
                : `滞后 ${health.lag_days} 天`
              : "暂无滞后信息"}
          </span>
        </div>

        <p className="mt-2 text-[11.5px] leading-5 text-ink-soft">
          {isAi ? (
            <>
              来源：<b className="font-normal text-ink">AI Hot 官方</b>（aihot.news · 每日 08:00 发布 ·
              无需 key）；内容为官方每日 AI 日报条目。
            </>
          ) : (
            <>
              来源：<b className="font-normal text-ink">TrendRadar 官网</b>
              （trendradar.sandev.cc）+ newsnow 公开实例；为当前热榜快照，
              <b className="font-normal text-warning">无官方 AI 分析/RSS</b>。
            </>
          )}
        </p>

        <p className="num mt-1 text-[11px] leading-5 text-ink-soft">
          {isAi
            ? `官方接口检查：${fmtNewsDT(checkedAt)}`
            : `快照检查：${fmtNewsDT(checkedAt)}${platforms != null ? ` · ${platforms} 平台` : ""}`}
          {!isAi && latestDay?.counts?.trendradar != null
            ? ` · 本次 ${latestDay.counts.trendradar} 条热榜`
            : ""}
        </p>

        {!isAi && (
          <p className={`mt-1 break-words text-[11px] leading-5 ${gaps.length > 0 ? "text-warning" : "text-ink-soft"}`}>
            历史覆盖缺口：{gapText(gaps)}（如实标注，不伪造补数）
          </p>
        )}

        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={onOpenDigest}
            disabled={!health?.latest_date}
            className="btn btn-primary min-h-11"
          >
            打开 {mmdd(health?.latest_date)} 整篇
          </button>
          <button type="button" onClick={onViewLatest} className="btn btn-outline min-h-11">
            最新内容 →
          </button>
        </div>
      </Panel>
    </div>
  );
}
