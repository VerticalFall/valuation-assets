import { fmtNum, toneColor } from "../../lib/tone";
import {
  fmtUpdatedAt,
  pctTone,
  type VolumeLatest,
  type VolumeQuality,
  type VolumeRange,
  type VolumeStatWindow,
} from "../../lib/volume";
import { Panel } from "../ui/Panel";
import { DetailsBlock } from "../ui/DetailsBlock";

const WINDOWS: { key: VolumeRange; label: string }[] = [
  { key: "1y", label: "近 1 年" },
  { key: "3y", label: "近 3 年" },
  { key: "5y", label: "近 5 年" },
];

/**
 * 1/3/5 年窗口统计 + 窗口分位说明 + 折叠口径/来源/质量/免责声明。
 * 数值全部来自 /api/volume/overview。
 */
export function VolumeStats({
  stats,
  latest,
  range,
  caliber,
  source,
  disclaimer,
  quality,
  stale,
  staleReason,
  asOf,
  updatedAt,
}: {
  stats: Record<string, VolumeStatWindow> | null | undefined;
  latest: VolumeLatest | null;
  range: VolumeRange;
  caliber: string | null;
  source: string | null;
  disclaimer: string | null;
  quality: VolumeQuality | null;
  stale: boolean;
  staleReason: string | null;
  asOf: string | null;
  updatedAt: string | null;
}) {
  const pctOf = (key: VolumeRange) =>
    key === "1y" ? latest?.pct_1y : key === "3y" ? latest?.pct_3y : latest?.pct_5y;
  const missing = quality?.missing_recent ?? [];

  return (
    <Panel
      title="窗口统计"
      sub="成交额单位：亿元 · 均值/中位数/标准差/P5/P95 按对应窗口计算"
      action={
        <span className="text-[11px] text-ink-soft">
          当前图：{WINDOWS.find((w) => w.key === range)?.label ?? "—"}
        </span>
      }
      ariaLabel="量能窗口统计"
    >
      <div className="min-w-0 overflow-x-auto">
        <table className="ledger-table min-w-[400px]" data-volume-stats>
          <thead>
            <tr className="text-ink-soft">
              <th className="py-1.5 pr-2 text-left font-medium">窗口</th>
              <th className="px-1.5 py-1.5 text-right font-medium">最新分位</th>
              <th className="px-1.5 py-1.5 text-right font-medium">均值</th>
              <th className="px-1.5 py-1.5 text-right font-medium">中位数</th>
              <th className="px-1.5 py-1.5 text-right font-medium">标准差</th>
              <th className="px-1.5 py-1.5 text-right font-medium">P5</th>
              <th className="py-1.5 pl-1.5 text-right font-medium">P95</th>
            </tr>
          </thead>
          <tbody>
            {WINDOWS.map((w) => {
              const s = stats?.[w.key];
              const pct = pctOf(w.key);
              const active = range === w.key;
              return (
                <tr
                  key={w.key}
                  className={`border-b border-panel-line/50 ${
                    active ? "bg-panel-soft font-medium" : ""
                  }`}
                  data-volume-stats-row={w.key}
                  data-active={active ? "true" : "false"}
                >
                  <td className="whitespace-nowrap py-1.5 pr-2">
                    {active && (
                      <span aria-hidden className="mr-1 inline-block h-3 w-[3px] bg-gold align-middle" />
                    )}
                    {w.label}
                  </td>
                  <td
                    className="num px-1.5 py-1.5 text-right font-medium"
                    style={{ color: pct != null ? toneColor(pctTone(pct)) : undefined }}
                  >
                    {pct != null ? `${fmtNum(pct, 1)}%` : "—"}
                  </td>
                  <td className="num px-1.5 py-1.5 text-right">{fmtNum(s?.mean_yi, 0)}</td>
                  <td className="num px-1.5 py-1.5 text-right">{fmtNum(s?.median_yi, 0)}</td>
                  <td className="num px-1.5 py-1.5 text-right">{fmtNum(s?.std_yi, 0)}</td>
                  <td className="num px-1.5 py-1.5 text-right">{fmtNum(s?.p5_yi, 0)}</td>
                  <td className="num py-1.5 pl-1.5 text-right">{fmtNum(s?.p95_yi, 0)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <p className="mt-2 text-[11px] leading-5 text-ink-soft">
        窗口依赖：最新成交额在近 1 年分位{" "}
        <b className="num" style={{ color: toneColor(pctTone(latest?.pct_1y)) }}>
          {latest?.pct_1y != null ? `${fmtNum(latest.pct_1y, 1)}%` : "—"}
        </b>
        、近 3 年{" "}
        <b className="num" style={{ color: toneColor(pctTone(latest?.pct_3y)) }}>
          {latest?.pct_3y != null ? `${fmtNum(latest.pct_3y, 1)}%` : "—"}
        </b>
        、近 5 年{" "}
        <b className="num" style={{ color: toneColor(pctTone(latest?.pct_5y)) }}>
          {latest?.pct_5y != null ? `${fmtNum(latest.pct_5y, 1)}%` : "—"}
        </b>
        。窗口越短越接近近期区间；1 年偏冷不代表 5 年也低。切换范围只改变图表窗口，读数条三档分位始终同时展示。
      </p>

      <DetailsBlock
        title="口径、来源与数据质量"
        summary={`数据日 ${asOf ?? "—"} · ${quality?.row_count ?? "—"} 个交易日 · ${stale ? "stale" : "正常"}`}
        className="mt-2"
      >
        <div className="space-y-1 text-[11px] leading-5">
          <p>口径：{caliber ?? "—"}</p>
          <p>来源：{source ?? "—"}；上交所官方“股票”成交额抽样校验（沪市差值容忍 ±0.5%）。</p>
          <p>
            质量：数据日 <b className="num text-ink">{quality?.last_date ?? asOf ?? "—"}</b>，
            本地序列 {quality?.row_count ?? "—"} 个交易日；
            {quality?.validation_note ?? "未执行缺失校验"}；
            近 60 日缺口：
            {missing.length > 0 ? (
              <span className="num text-warning">{missing.join("、")}</span>
            ) : (
              "无"
            )}
            。
          </p>
          <p>
            stale：{stale ? <span className="text-warning">是（{staleReason ?? "原因待查"}）</span> : "否"}；
            更新时间 <span className="num">{fmtUpdatedAt(updatedAt)}</span>。
          </p>
          <p>
            极值规则：前 250 个交易日（不含当日）分位 ≥95% 为放量、≤5% 为缩量；相邻事件日间隔 ≤5
            个交易日合并为一段，段内峰值日作锚点；价格位置 = 上证收盘在前 250 日区间中的位置，≥90%
            标“高位”、≤10% 标“低位”。仅作历史位置参考，不做预测或推荐。
          </p>
          <p>深市官方逐日接口不稳定时，用两市合计的公开历史值（如 2024-09-24、2024-10-08）交叉验证。</p>
          <p className="text-ink-soft">
            {disclaimer ??
              "仅个人研究，不构成投资建议；顶部/底部是参考区域，不是精确点位/买卖信号；历史规律可能失效。"}
          </p>
          <p className="text-ink-soft">
            窗口说明：百分比为“当日成交额在窗口内（不含当日）的排名分位”，会随所选窗口变化。
          </p>
        </div>
      </DetailsBlock>
    </Panel>
  );
}
