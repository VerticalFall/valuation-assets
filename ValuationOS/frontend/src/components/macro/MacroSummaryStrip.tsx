import { Link } from "react-router-dom";
import { fmtNum } from "../../lib/tone";
import { useMacroOverview } from "../../lib/macro";
import { Icon } from "../ui/Icon";

/**
 * 门户「海外与商品」摘要带：位于 VolumeSummaryBar 之后、今日仪表盘三卡之前。
 * 自带 /api/macro/overview?range=1y 查询；失败独立降级，不影响量能条/市场温度/三卡。
 * 明确写“美债10Y”，与中国 10Y（市场温度 hero）区分。
 */
export function MacroSummaryStrip({ className = "" }: { className?: string }) {
  const { data, isLoading, isError } = useMacroOverview("1y");
  const yields = data?.us_yields?.latest;
  const eq = data?.equities?.latest;
  const xau = data?.commodities?.xau?.latest;
  const brent = data?.commodities?.brent?.latest;
  const ok =
    Boolean(data?.available) &&
    yields?.us_10y != null &&
    eq?.sp500 != null &&
    eq?.nasdaq != null &&
    xau != null &&
    brent != null;
  const asOf = data?.as_of?.us ?? null;

  if (isLoading) {
    return (
      <div
        className={`flex min-h-[54px] items-center gap-3 rounded-[var(--radius-panel)] border border-panel-line bg-panel px-4 py-2.5 shadow-panel ${className}`}
        data-macro-summary="loading"
        aria-busy="true"
      >
        <span className="seal-tile h-7 w-7 text-[12px]">海</span>
        <span className="text-[12px] text-ink-soft">海外与商品读取中…</span>
      </div>
    );
  }

  if (isError || !ok) {
    return (
      <Link
        to="/macro"
        data-macro-summary="error"
        className={`lift flex min-h-[54px] flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-[var(--radius-panel)] border border-warning/40 bg-panel px-4 py-2.5 text-[12px] text-warning shadow-panel ${className}`}
      >
        <span className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded-[var(--radius-control)] border border-warning/50 font-display text-[12px]">
            海
          </span>
          海外与商品暂不可用（独立加载失败，不影响量能、市场温度与三卡）
        </span>
        <span className="inline-flex items-center gap-0.5">
          打开海外与商品 <Icon name="chevron-right" size={12} />
        </span>
      </Link>
    );
  }

  const reading = (label: string, value: string, suffix = "") => (
    <span className="inline-flex min-w-0 items-baseline gap-1 whitespace-nowrap">
      <span className="text-[11px]">{label}</span>
      <b className="num text-[12px] leading-5 text-ink min-[700px]:text-[13px]">{value}</b>
      {suffix && <span>{suffix}</span>}
    </span>
  );

  return (
    <Link
      to="/macro"
      data-macro-summary="ready"
      className={`group lift flex min-h-[54px] min-w-0 flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[var(--radius-panel)] border border-panel-line bg-panel px-4 py-2.5 shadow-panel max-[700px]:gap-x-3 max-[700px]:gap-y-1 ${className}`}
      aria-label={`海外与商品摘要：美债10Y ${fmtNum(yields?.us_10y, 2)}%，标普500 ${fmtNum(eq?.sp500, 2)}，纳斯达克 ${fmtNum(eq?.nasdaq, 2)}，伦敦金 ${fmtNum(xau, 2)}，布伦特 ${fmtNum(brent, 2)}，数据日 ${asOf ?? "—"}；点击查看海外与商品`}
    >
      <span className="flex min-w-0 items-center gap-2.5 max-[700px]:order-1">
        <span className="seal-tile h-7 w-7 shrink-0 text-[12px]">海</span>
        <span className="min-w-0">
          <span className="block text-[13px] font-medium leading-5">海外与商品</span>
          <span className="block text-[11px] leading-4 text-ink-soft max-[700px]:hidden">
            美债·美股·黄金原油
          </span>
          <span className="hidden text-[11px] leading-4 text-ink-soft max-[700px]:block">
            数据日 {asOf ?? "—"}（美市收盘）
          </span>
        </span>
      </span>
      <span
        className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-ink-soft max-[700px]:order-3 max-[700px]:grid max-[700px]:basis-full max-[700px]:grid-cols-3 max-[700px]:gap-x-2 max-[700px]:gap-y-0.5"
        data-macro-summary-readings
      >
        {reading("美债10Y", `${fmtNum(yields?.us_10y, 2)}%`)}
        {reading("标普500", fmtNum(eq?.sp500, 2))}
        {reading("纳指", fmtNum(eq?.nasdaq, 2))}
        {reading("伦敦金", fmtNum(xau, 2))}
        {reading("布伦特", fmtNum(brent, 2))}
        <span className="num text-[11px] text-ink-soft max-[700px]:hidden">
          数据日 {asOf ?? "—"}（美市收盘口径）
        </span>
      </span>
      <span className="ml-auto flex shrink-0 items-center text-[11px] text-accent max-[700px]:order-2 max-[700px]:ml-auto">
        查看
        <Icon
          name="chevron-right"
          size={12}
          className="ml-0.5 transition-transform duration-200 group-hover:translate-x-0.5"
        />
      </span>
    </Link>
  );
}
