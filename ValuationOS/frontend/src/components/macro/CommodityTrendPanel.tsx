import { MacroSeriesChart } from "../charts/MacroSeriesChart";
import { Panel } from "../ui/Panel";
import {
  COMMODITY_RATIO_NOTE,
  commodityShortSource,
  type MacroCommodities,
  type MacroRange,
  type MacroRatio,
} from "../../lib/macro";

const TREND_DEFS = [
  {
    key: "xau",
    name: "伦敦金（XAU 现货）",
    subtitle: "美元/盎司 · 现货口径",
    color: "var(--color-gold)",
  },
  {
    key: "brent",
    name: "布伦特原油",
    subtitle: "美元/桶 · 连续合约",
    color: "var(--color-accent)",
  },
  {
    key: "copper",
    name: "COMEX 铜（HG）",
    subtitle: "美分/磅 · 期货口径",
    color: "var(--color-ink-soft)",
  },
  {
    key: "dxy",
    name: "美元指数（DXY）",
    subtitle: "点 · 新浪外汇 DINIW",
    color: "var(--color-accent)",
  },
  {
    key: "vix",
    name: "VIX 波动率指数",
    subtitle: "点 · CBOE 官方",
    color: "var(--color-ink-soft)",
  },
] as const;

const rangeText = (range: MacroRange) => `${range.toUpperCase()} 窗口`;

/** ④ 商品与风险走势：5 张独立长图（共用页面 1/3/5Y 开关，各自独立 y 轴）。 */
export function CommodityTrendPanel({
  range,
  commodities,
}: {
  range: MacroRange;
  commodities: MacroCommodities;
}) {
  return (
    <Panel
      className="mt-4"
      title="④ 商品与风险走势"
      sub="与上方 1/3/5Y 开关联动 · 每图独立 y 轴、无双轴 · 缺失跳过不补 0、不插值"
      action={<span className="text-[11px] text-ink-soft">窗口降采样 ≤520 点，保留最高/最低</span>}
      ariaLabel="商品与风险走势"
    >
      <div
        className="grid grid-cols-1 gap-3 min-[701px]:grid-cols-2"
        data-commodity-trends
      >
        {TREND_DEFS.map((def) => {
          const c = commodities[def.key];
          if (!c) return null;
          return (
            <MacroSeriesChart
              key={def.key}
              dataKey={`commodity-${def.key}`}
              title={def.name}
              subtitle={def.subtitle}
              dates={c.dates}
              values={c.values}
              unit={c.unit}
              color={def.color}
              digits={2}
              asOf={c.as_of}
              availableFrom={c.available_from ?? null}
              source={commodityShortSource(def.key, c.source)}
              stale={c.stale}
              staleReason={c.stale_reason}
              lagNote={c.lag_note}
              rangeLabel={rangeText(range)}
              height={168}
              ariaLabel={`${def.name} ${rangeText(range)}走势`}
            />
          );
        })}
      </div>
      <p className="mt-2 text-[11px] leading-4 text-ink-soft">
        数据日落后美市基准 1 个交易日时以黄色提示（可能休市）；落后 ≥2 个交易日或抓取报错才标
        stale。各图只做观察参考，不预测商品走势。
      </p>
    </Panel>
  );
}

/** ⑤ 金油比：全宽连续图，任一腿 stale 或两腿末日不一致 → ratio stale。 */
export function GoldOilRatioPanel({
  range,
  ratio,
}: {
  range: MacroRange;
  ratio: MacroRatio | null | undefined;
}) {
  return (
    <Panel
      className="mt-4"
      title="⑤ 金油比（连续）"
      sub={ratio?.formula ?? "伦敦金（XAU，美元/盎司）÷ 布伦特（OIL，美元/桶）"}
      action={<span className="text-[11px] text-ink-soft">同日交集相除 · 派生比值</span>}
      ariaLabel="金油比连续图"
    >
      <MacroSeriesChart
        dataKey="gold-oil-ratio"
        title="金油比（倍）"
        subtitle="仅同日双值相除，不插值；任一腿 stale 或末日不一致 → ratio stale"
        dates={ratio?.dates ?? []}
        values={ratio?.values ?? []}
        unit="倍"
        color="var(--color-gold)"
        digits={2}
        asOf={ratio?.as_of ?? null}
        availableFrom={ratio?.available_from ?? null}
        source="XAU ÷ Brent（同日交集）"
        stale={ratio?.stale}
        staleReason={ratio?.stale_reason}
        lagNote={ratio?.lag_note}
        rangeLabel={rangeText(range)}
        height={220}
        ariaLabel={`金油比 ${rangeText(range)}连续走势`}
        framed={false}
      />
      <p className="mt-2 text-[11px] leading-4 text-ink-soft">
        {COMMODITY_RATIO_NOTE}黄金与布伦特末日不一致时不做跨日补值，整条比值序列标
        stale 直到两腿对齐。本轮不做铜金比，也不展示买卖/预测语义。
      </p>
    </Panel>
  );
}
