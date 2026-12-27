import { Link } from "react-router-dom";
import { fmtNum, toneColor } from "../../lib/tone";
import { Icon } from "../ui/Icon";
import { pctTone, useVolumeOverview, volumeStatusTag } from "../../lib/volume";

/**
 * 两市量能摘要入口：门户用整条摘要（bar），韭菜页用一行小入口（inline）。
 * 自带 /api/volume/overview?range=1y 查询；失败时独立降级，不影响同页其他模块。
 */
export function VolumeSummaryBar({
  variant = "bar",
  className = "",
}: {
  variant?: "bar" | "inline";
  className?: string;
}) {
  const { data, isLoading, isError } = useVolumeOverview("1y");
  const latest = data?.latest;
  const ok = Boolean(data?.available && latest?.total_yi != null);
  const pct1y = latest?.pct_1y ?? null;
  const tag = volumeStatusTag(pct1y);

  if (variant === "inline") {
    if (isLoading) {
      return (
        <span
          className={`inline-flex items-center border border-panel-line/70 px-1.5 py-0.5 text-[11.5px] text-ink-soft ${className}`}
        >
          量能读取中…
        </span>
      );
    }
    if (isError || !ok) {
      return (
        <Link
          to="/volume"
          className={`inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-warning/40 px-1.5 py-0.5 text-[11.5px] text-warning hover:border-warning ${className}`}
          data-volume-entry="leek"
        >
          量能暂不可用 <Icon name="chevron-right" size={12} />
        </Link>
      );
    }
    return (
      <Link
        to="/volume"
        data-volume-entry="leek"
        className={`group inline-flex min-w-0 flex-wrap items-center gap-x-1 rounded-[var(--radius-chip)] border border-panel-line/70 px-1.5 py-0.5 text-[11.5px] text-ink-soft transition-colors hover:border-ink/30 hover:text-ink ${className}`}
        aria-label={`两市量能：最新 ${fmtNum(latest?.total_yi, 0)} 亿（数据日 ${data?.as_of ?? "—"}），1 年 ${fmtNum(pct1y, 1)}% 分位，${tag.label}；查看量能页`}
      >
        <span className="font-medium text-ink">量能</span>
        <b className="num text-ink">{fmtNum(latest?.total_yi, 0)} 亿</b>
        <span className="num">{data?.as_of ?? "—"}</span>
        <span aria-hidden>·</span>
        <span>1 年</span>
        <b className="num" style={{ color: toneColor(pctTone(pct1y)) }}>
          {fmtNum(pct1y, 1)}%
        </b>
        <span>分位</span>
        <Icon
          name="chevron-right"
          size={12}
          className="transition-transform duration-200 group-hover:translate-x-0.5"
        />
      </Link>
    );
  }

  if (isLoading) {
    return (
      <div
        className={`flex min-h-[54px] items-center gap-3 rounded-[var(--radius-panel)] border border-panel-line bg-panel px-4 py-2.5 shadow-panel ${className}`}
        data-volume-summary="loading"
        aria-busy="true"
      >
        <span className="seal-tile h-7 w-7 text-[12px]">量</span>
        <span className="text-[12px] text-ink-soft">两市量能读取中…</span>
      </div>
    );
  }

  if (isError || !ok) {
    return (
      <Link
        to="/volume"
        data-volume-summary="error"
        className={`lift flex min-h-[54px] flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-[var(--radius-panel)] border border-warning/40 bg-panel px-4 py-2.5 text-[12px] text-warning shadow-panel ${className}`}
      >
        <span className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-[var(--radius-control)] border border-warning/50 font-display text-[12px]">
            量
          </span>
          两市量能暂不可用（独立加载失败，不影响市场温度与三卡）
        </span>
        <span className="inline-flex items-center gap-0.5">
          打开量能页 <Icon name="chevron-right" size={12} />
        </span>
      </Link>
    );
  }

  return (
    <Link
      to="/volume"
      data-volume-summary="ready"
      className={`group lift flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[var(--radius-panel)] border border-panel-line bg-panel px-4 py-2.5 shadow-panel ${className}`}
      aria-label={`两市量能摘要：最新成交额 ${fmtNum(latest?.total_yi, 0)} 亿，1 年分位 ${fmtNum(pct1y, 1)}%，${tag.label}，数据日 ${data?.as_of ?? "—"}；点击查看量能页`}
    >
      <span className="flex min-w-0 items-center gap-2.5">
        <span className="seal-tile h-7 w-7 shrink-0 text-[12px]">量</span>
        <span className="min-w-0">
          <span className="block text-[13px] font-medium leading-5">两市量能</span>
          <span className="block text-[11px] leading-4 text-ink-soft">沪市+深市股票成交额</span>
        </span>
      </span>
      <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-ink-soft max-[700px]:flex-none max-[700px]:basis-full">
        <span className="inline-flex flex-wrap items-baseline gap-x-1">
          <span>{data?.stale ? "最新（滞后）" : "最新"}</span>
          <b className="num text-[15px] leading-5 text-ink">{fmtNum(latest?.total_yi, 0)}</b>
          <span>亿</span>
          <span className="num">· {data?.as_of ?? "—"}</span>
        </span>
        <span className="inline-flex items-baseline gap-1">
          <span>1 年分位</span>
          <b className="num text-[13px]" style={{ color: toneColor(pctTone(pct1y)) }}>
            {fmtNum(pct1y, 1)}%
          </b>
        </span>
        <span
          className="inline-flex items-center rounded-[var(--radius-chip)] border px-1.5 py-0.5 text-[11px] font-medium"
          style={{ color: toneColor(tag.tone), borderColor: toneColor(tag.tone) }}
        >
          {tag.label}
        </span>
        {data?.stale && (
          <span className="rounded-[var(--radius-chip)] border border-warning/50 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning">
            stale
          </span>
        )}
        <span className="num text-[11px] text-ink-soft">数据日 {data?.as_of ?? "—"}</span>
      </span>
      <span className="ml-auto flex shrink-0 items-center text-[11px] text-accent">
        查看量能
        <Icon
          name="chevron-right"
          size={12}
          className="ml-0.5 transition-transform duration-200 group-hover:translate-x-0.5"
        />
      </span>
    </Link>
  );
}
