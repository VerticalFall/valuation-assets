import { Link } from "react-router-dom";
import {
  isHttpUrl,
  newsSourceShort,
  newsStatusMeta,
  type CompanyMatch,
  type NewsItem,
} from "../../lib/news";
import { Badge, type BadgeTone } from "../ui/Badge";
import { Icon } from "../ui/Icon";

const SOURCE_BADGE_TONE: Record<string, BadgeTone> = {
  aihot: "accent",
  trendradar: "warning",
  daily_picks: "warning",
};

const STATUS_TONE: Record<string, BadgeTone> = {
  fresh: "success",
  lagging: "warning",
  stale: "danger",
  retired: "danger",
  error: "danger",
};

/** 来源徽标：[AI-HOT] / [世界新闻] / [精选]。 */
export function NewsSourceBadge({
  source,
  sourceName,
  title,
}: {
  source: string;
  sourceName?: string | null;
  title?: string;
}) {
  return (
    <Badge tone={SOURCE_BADGE_TONE[source] ?? "neutral"} size="sm" title={title ?? sourceName ?? source}>
      {newsSourceShort(source)}
    </Badge>
  );
}

/** 历史 rawdb 补录徽标：该日官方日报未产出，保留上游 rawdb 原始榜单（无 AI 分析/RSS）。 */
export function RawdbBadge({ compact = false }: { compact?: boolean }) {
  return (
    <Badge
      tone="warning"
      size="sm"
      title="历史日期：官方日报未产出，保留 TrendRadar rawdb 原始榜单补录（无 AI 分析/RSS）；仅为历史快照，不改写"
    >
      {compact ? "补录" : "历史 rawdb 补录"}
    </Badge>
  );
}

/** newsnow 热榜快照徽标：TrendRadar 官网配置 + newsnow 公开实例，无官方 AI 分析/RSS。 */
export function NewsnowBadge({ compact = false }: { compact?: boolean }) {
  return (
    <Badge
      tone="accent"
      size="sm"
      title="TrendRadar 官网配置 + newsnow 公开实例的当前热榜快照；无官方 AI 分析/RSS，公开实例无 SLA"
    >
      {compact ? "快照" : "newsnow 快照"}
    </Badge>
  );
}

/** 上游状态徽标：官方直连 / 官方回补 / newsnow 快照 / rawdb 补录 / 历史日报。 */
export function UpstreamBadge({ status, compact = false }: { status?: string | null; compact?: boolean }) {
  if (!status) return null;
  if (status === "newsnow_snapshot") return <NewsnowBadge compact={compact} />;
  if (status === "rawdb_backfill") return <RawdbBadge compact={compact} />;
  if (status === "api_ok") {
    return (
      <Badge tone="success" size="sm" title="AI Hot 官方 API 直连（aihot.news，无 key）">
        官方直连
      </Badge>
    );
  }
  if (status === "api_backfill") {
    return (
      <Badge tone="neutral" size="sm" title="AI Hot 官方 API 历史回补（官方稿，非 rawdb）">
        官方回补
      </Badge>
    );
  }
  if (status === "ok") {
    return (
      <Badge tone="neutral" size="sm" title="历史日报快照（旧链路只读保留；运行时不再依赖用户 GitHub 仓库）">
        历史日报
      </Badge>
    );
  }
  return (
    <Badge tone="neutral" size="sm">
      {status}
    </Badge>
  );
}

/** 来源健康状态章（fresh/lagging/stale/retired/error → 状态色）。 */
export function NewsStatusBadge({ status }: { status?: string | null }) {
  const meta = newsStatusMeta(status);
  return (
    <Badge tone={STATUS_TONE[status ?? ""] ?? "neutral"} size="sm">
      {meta.label}
    </Badge>
  );
}

/** 外链：仅 http/https，统一新窗口 + noopener noreferrer nofollow。 */
export function SafeExtLink({
  url,
  className = "",
  children,
  title,
}: {
  url?: string | null;
  className?: string;
  children?: React.ReactNode;
  title?: string;
}) {
  if (!isHttpUrl(url)) return null;
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer nofollow"
      title={title ?? url}
      className={`inline-flex items-center gap-0.5 text-accent hover:underline ${className}`}
    >
      {children ?? (
        <>
          原文
          <Icon name="external" size={12} />
        </>
      )}
    </a>
  );
}

/** 平台 / 排名 / 时间等来源元信息。 */
export function NewsOrigin({ item }: { item: NewsItem }) {
  const bits: string[] = [];
  if (item.platform) bits.push(item.platform);
  if (item.rank != null) bits.push(`#${item.rank}`);
  if (item.published_time) bits.push(item.published_time);
  if (item.section) bits.push(item.section);
  if (bits.length === 0) return null;
  return (
    <span className="min-w-0 break-words text-[11px] leading-4 text-ink-soft">
      {bits.join(" · ")}
    </span>
  );
}

/** 公司线索（交互版）：已有研报 → /reports/:id；研究 → /research?q=。 */
export function CompanyClues({
  matches,
  max = 4,
  className = "",
}: {
  matches?: CompanyMatch[] | null;
  max?: number;
  className?: string;
}) {
  const shown = (matches ?? []).filter((m) => m && m.name).slice(0, max);
  if (shown.length === 0) return null;
  return (
    <div
      className={`flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] leading-4 ${className}`}
      onClick={(e) => e.stopPropagation()}
    >
      <span className="shrink-0 text-ink-soft">公司线索</span>
      {shown.map((m) => {
        const reports = m.report_ids ?? [];
        return (
          <span
            key={`${m.name}-${m.code ?? ""}`}
            className="inline-flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-[var(--radius-chip)] border border-line/80 bg-paper-deep/40 px-1.5 py-0.5"
          >
            <span className="break-words text-ink">{m.name}</span>
            {m.code && <span className="num text-[11px] text-ink-soft">{m.code}</span>}
            {m.has_report && reports[0] && (
              <Link
                to={`/reports/${reports[0]}`}
                onClick={(e) => e.stopPropagation()}
                className="text-accent hover:underline"
                title="打开最新版研报"
              >
                已有研报 {reports.length} 版
              </Link>
            )}
            <Link
              to={`/research?q=${encodeURIComponent(m.name)}`}
              onClick={(e) => e.stopPropagation()}
              className="text-accent hover:underline"
              title="到个股估值新建研究（不会自动启动）"
            >
              研究 →
            </Link>
          </span>
        );
      })}
    </div>
  );
}

/** 公司线索（只读短文案，供首页 5 条使用，避免嵌套链接）。 */
export function companyBrief(matches?: CompanyMatch[] | null, max = 2): string | null {
  const shown = (matches ?? []).filter((m) => m && m.name).slice(0, max);
  if (shown.length === 0) return null;
  return shown
    .map((m) => {
      const n = m.report_ids?.length ?? 0;
      return m.has_report && n > 0 ? `${m.name}（研报 ${n} 版）` : m.name;
    })
    .join("、");
}
