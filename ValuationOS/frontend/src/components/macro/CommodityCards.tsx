import { fmtNum } from "../../lib/tone";
import {
  COMMODITY_RATIO_NOTE,
  commodityShortSource,
  type MacroCommodities,
  type MacroRatio,
} from "../../lib/macro";
import { Panel } from "../ui/Panel";
import { Badge } from "../ui/Badge";
import { Sparkline } from "../charts/Sparkline";

const COMMODITY_DEFS = [
  { key: "xau", name: "伦敦金", note: "XAU 现货", color: "var(--color-gold)" },
  { key: "brent", name: "布伦特", note: "连续合约", color: "var(--color-accent)" },
  { key: "copper", name: "COMEX 铜", note: "期货", color: "var(--color-ink-soft)" },
  { key: "dxy", name: "DXY", note: "美元指数", color: "var(--color-accent)" },
  { key: "vix", name: "VIX", note: "波动率指数", color: "var(--color-ink-soft)" },
] as const;

const FALLBACK_UNITS: Record<(typeof COMMODITY_DEFS)[number]["key"], string> = {
  xau: "美元/盎司",
  brent: "美元/桶",
  copper: "美分/磅",
  dxy: "点",
  vix: "点",
};

/**
 * ③ 大宗商品与风险：5 张卡（伦敦金/布伦特/COMEX铜/DXY/VIX）+ 金油比。
 * 每卡独立 sparkline、最新值、数据日、来源；不共享 y 轴，不做铜金比。
 */
export function CommodityCards({
  commodities,
  goldOil,
}: {
  commodities: MacroCommodities;
  goldOil: MacroRatio | null | undefined;
}) {
  return (
    <Panel
      className="mt-4"
      title="③ 大宗商品与风险"
      sub="摘要卡：5 个代表指标 · 各自独立 sparkline，不共享 y 轴 · 长周期走势见下方 ④ / ⑤"
      action={<span className="text-[11px] text-ink-soft">单位见各卡</span>}
      ariaLabel="大宗商品与风险"
    >
      <div
        className="grid grid-cols-5 gap-3 max-[1050px]:grid-cols-3 max-[700px]:grid-cols-2 max-[480px]:grid-cols-1"
        data-commodity-cards
      >
        {COMMODITY_DEFS.map((def) => {
          const c = commodities[def.key];
          if (!c) return null;
          const unit = c.unit || FALLBACK_UNITS[def.key];
          return (
            <article
              key={def.key}
              className="min-w-0 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-3 py-2.5"
              data-commodity-card={def.key}
              title={`${c.label} · ${c.source ?? "来源待核"}`}
            >
              <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
                <span className="text-[12px] font-medium">
                  {def.name}
                  <span className="ml-1 text-[11px] font-normal text-ink-soft">{def.note}</span>
                </span>
                {c.stale && (
                  <Badge tone="warning" size="sm" title={c.stale_reason ?? undefined}>
                    stale
                  </Badge>
                )}
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-1">
                <b className="num text-[22px] font-semibold leading-none tracking-[-0.02em] text-ink">
                  {fmtNum(c.latest, 2)}
                </b>
                <span className="text-[11px] text-ink-soft">{unit}</span>
              </div>
              <div className="chart-shell mt-1.5">
                <Sparkline
                  values={c.values}
                  color={def.color}
                  height={36}
                  ariaLabel={`${def.name}走势`}
                  unit={` ${unit}`}
                  digits={2}
                />
              </div>
              <div className="mt-1 flex flex-wrap items-baseline justify-between gap-x-2 text-[11px] leading-4 text-ink-soft">
                <span className="num">数据日 {c.as_of ?? "—"}</span>
                <span className="truncate" title={c.source ?? undefined}>
                  {commodityShortSource(def.key, c.source)}
                </span>
              </div>
            </article>
          );
        })}
      </div>

      <div
        className="mt-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-[var(--radius-control)] border border-panel-line/70 bg-panel-soft px-3 py-2 text-[11.5px] text-ink-soft"
        data-gold-oil-ratio
      >
        <span className="inline-flex items-center gap-1.5">
          <span className="grid h-6 w-6 place-items-center border border-gold/60 font-display text-[11px] text-gold">
            金
          </span>
          <span className="font-medium text-ink">金油比</span>
          <b className="num text-[18px] leading-none text-ink">{fmtNum(goldOil?.value, 2)}</b>
        </span>
        <span className="min-w-0">
          公式：{goldOil?.formula ?? "伦敦金（美元/盎司）÷ 布伦特（美元/桶）"}
        </span>
        <span className="num">数据日 {goldOil?.as_of ?? "—"}</span>
        <span className="text-[11px]">
          派生比值仅作相对变化参考；连续图见下方 ⑤；本轮不做铜金比。
        </span>
      </div>

      <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
        {COMMODITY_RATIO_NOTE}COMEX 铜单位为美分/磅，勿与沪铜/伦敦铜（美元/吨）混用。数据均来自公开来源，仅作外围观察。
      </p>
    </Panel>
  );
}
