import {
  ANCHOR_LABELS,
  assumptionSourceLabel,
  fmtDay,
  fmtNum,
  fmtRatioPct,
  fmtSignedRatioPct,
  type BankAnchor,
  type BankAnchorKey,
  type BankReverseItem,
  type BankValuationResp,
} from "../../lib/bank";
import { Skeleton } from "../Skeleton";
import { Badge } from "../ui/Badge";
import { Panel } from "../ui/Panel";
import { InlineNotice, LayerBadge } from "./common";
import { BankScenariosTable } from "./ScenariosTable";
import { BankSensitivityGrid } from "./SensitivityGrid";

/**
 * 个股估值卡 · 结果区（全部来自 POST /api/banks/valuation 响应）：
 * - 三锚并列（PB–ROE / RI / DDM），不自动加权、不出综合分；主锚仅用于观察价默认来源；
 * - PE 交叉校验仅辅助；观察价阶梯（bands）；现价反求（reverse）；3×3 敏感性（sensitivity_grid）；三情景（scenarios）；
 * - valuation_available=false / Ke≤g 等显示「不适用：原因」，不渲染 NaN/Infinity；
 * - 展示 assumptions_used（本次计算采用的假设与来源）与 disclaimer。
 */

const ANCHOR_ORDER: BankAnchorKey[] = ["pb_roe", "ri", "ddm"];

const BAND_KEYS: [string, string][] = [
  ["0%", "0%（价值）"],
  ["10%", "10% 折价"],
  ["20%", "20% 折价"],
  ["30%", "30% 折价"],
];

const USED_KEYS: [string, string][] = [
  ["roe", "ROE"],
  ["ke", "Ke"],
  ["g", "g"],
  ["payout", "支付率"],
  ["bps", "BPS"],
  ["eps", "EPS"],
  ["dps", "DPS"],
];

function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function reasonText(reason: string | null | undefined): string {
  if (!reason) return "不适用（原因未提供）";
  return reason.startsWith("不适用") ? reason : `不适用：${reason}`;
}

function marginColor(margin: number | null | undefined): string {
  if (!isNum(margin)) return "var(--color-muted)";
  return margin >= 0 ? "var(--color-success)" : "var(--color-warning)";
}

function usedValueText(key: string, v: number | null | undefined): string {
  if (!isNum(v)) return "—";
  if (key === "roe" || key === "ke" || key === "g" || key === "payout") return fmtRatioPct(v, 2);
  if (key === "dps") return fmtNum(v, 3);
  return fmtNum(v, 2);
}

function AnchorCard({
  model,
  anchor,
  primary,
  currency,
}: {
  model: BankAnchorKey;
  anchor: BankAnchor | undefined;
  primary: boolean;
  currency: string | null;
}) {
  const applicable = !!anchor?.applicable && isNum(anchor?.value);
  const value = applicable ? (anchor!.value as number) : null;
  const reason = reasonText(anchor?.reason);
  const wp = anchor?.watch_prices ?? null;
  const hasWp = wp != null && ["0%", "10%", "20%", "30%"].some((k) => isNum(wp[k]));

  return (
    <div
      data-bank-anchor={model}
      data-bank-applicable={applicable ? "true" : "false"}
      data-bank-anchor-value={value != null ? String(value) : undefined}
      className={`min-w-0 rounded-[var(--radius-panel)] border bg-panel p-3.5 shadow-panel ${
        primary ? "border-accent ring-1 ring-accent/30" : "border-panel-line"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <h3 className="flex flex-wrap items-center gap-1.5 text-[13px] font-medium">
          {ANCHOR_LABELS[model]}
          {primary && (
            <Badge tone="accent" size="sm" title="主锚仅用于观察价默认来源，不是综合加权结论">
              主锚
            </Badge>
          )}
        </h3>
        <LayerBadge kind="calc" />
      </div>

      {applicable && value != null ? (
        <>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
            <span className="num text-[26px] font-semibold leading-8 tracking-[-0.02em]">
              {fmtNum(value, 2)}
            </span>
            <span className="text-[11px] text-ink-soft">{currency ?? "报价币种"} / 股</span>
          </div>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[11.5px]">
            <span className="text-ink-soft">
              安全边际{" "}
              <b className="num" style={{ color: marginColor(anchor?.margin) }}>
                {fmtSignedRatioPct(anchor?.margin, 1)}
              </b>
            </span>
            <span className="text-ink-soft">
              潜在空间 <b className="num text-ink">{fmtSignedRatioPct(anchor?.upside, 1)}</b>
            </span>
          </div>
          {model === "pb_roe" && (
            <div className="mt-2 text-[11.5px] leading-5">
              合理 PB <b className="num" data-bank-fair-pb>{fmtNum(anchor?.fair_pb, 4)}</b>
              <span className="text-ink-soft">（(ROE−g)/(Ke−g) × BPS）</span>
            </div>
          )}
          {model === "ri" && (
            <div className="mt-2 text-[11.5px] leading-5 text-ink-soft">
              期初 BPS <b className="num text-ink">{fmtNum(anchor?.bps, 2)}</b> · 超额收益现值{" "}
              <b className="num text-ink">{fmtNum(anchor?.pv_ri_total, 2)}</b> · 终值权重{" "}
              <b className="num text-ink">{fmtRatioPct(anchor?.terminal_weight, 1)}</b>
            </div>
          )}
          {model === "ddm" && (
            <div className="mt-2 text-[11.5px] leading-5 text-ink-soft">
              EPS₀ <b className="num text-ink">{fmtNum(anchor?.eps0, 2)}</b> · D₀{" "}
              <b className="num text-ink">{fmtNum(anchor?.dps0, 2)}</b> · 股利现值{" "}
              <b className="num text-ink">{fmtNum(anchor?.pv_dividends, 2)}</b> · 终值权重{" "}
              <b className="num text-ink">{fmtRatioPct(anchor?.terminal_weight, 1)}</b>
            </div>
          )}
          {hasWp && wp && (
            <div className="mt-2 border-t border-panel-line/60 pt-1.5 text-[11px] leading-4 text-ink-soft">
              0/10/20/30% 观察价：{" "}
              <span className="num">
                {["0%", "10%", "20%", "30%"].map((k) => fmtNum(wp[k] ?? null, 2)).join(" / ")}
              </span>
            </div>
          )}
        </>
      ) : (
        <div
          className="mt-2 rounded-[var(--radius-control)] border border-warning/45 bg-warning/5 px-2.5 py-2 text-[11.5px] leading-5 text-ink-soft"
          data-bank-anchor-reason
        >
          {reason}
        </div>
      )}

      {anchor?.formula && (
        <p className="mt-2 break-words text-[11px] leading-4 text-ink-soft">{anchor.formula}</p>
      )}
    </div>
  );
}

function ReverseCard({
  item,
  kind,
}: {
  item: BankReverseItem | undefined;
  kind: "implied_roe" | "implied_g" | "implied_exit";
}) {
  const title =
    kind === "implied_roe" ? "隐含 ROE" : kind === "implied_g" ? "隐含永续增长 g" : "隐含退出估值";
  if (kind === "implied_exit") {
    const ok = !!item?.applicable;
    return (
      <div
        data-bank-reverse-item="implied_exit"
        className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-3 py-2"
      >
        <div className="text-[11px] leading-4 text-ink-soft">{title}</div>
        {ok ? (
          <>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
              <span className="num text-[18px] font-semibold leading-6">
                PB {fmtNum(item?.implied_exit_pb, 2)}
              </span>
              <span className="text-[12px] text-ink-soft">
                PE{" "}
                {isNum(item?.implied_exit_pe) ? (
                  <b className="num text-ink">{fmtNum(item?.implied_exit_pe, 2)}</b>
                ) : (
                  <span title={item?.implied_exit_pe_reason ?? undefined}>—</span>
                )}
              </span>
            </div>
            <div className="mt-0.5 text-[11px] leading-4 text-ink-soft">
              RI 终值 BV <span className="num">{fmtNum(item?.ri_terminal_bv, 2)}</span> · DDM 终值 EPS{" "}
              <span className="num">{fmtNum(item?.ddm_terminal_eps, 2)}</span>
              {!isNum(item?.implied_exit_pe) && item?.implied_exit_pe_reason
                ? `；退出 PE：${item.implied_exit_pe_reason}`
                : ""}
            </div>
          </>
        ) : (
          <div className="mt-1 text-[11.5px] leading-5 text-ink-soft" title={item?.reason ?? undefined}>
            {reasonText(item?.reason)}
          </div>
        )}
      </div>
    );
  }
  const ok = !!item?.applicable && isNum(item?.value);
  return (
    <div
      data-bank-reverse-item={kind}
      className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-3 py-2"
    >
      <div className="text-[11px] leading-4 text-ink-soft">{title}</div>
      {ok ? (
        <>
          <div className="num mt-0.5 text-[18px] font-semibold leading-6">
            {fmtRatioPct(item?.value, 2)}
          </div>
          {item?.formula && (
            <div className="mt-0.5 break-words text-[11px] leading-4 text-ink-soft">{item.formula}</div>
          )}
        </>
      ) : (
        <div className="mt-1 text-[11.5px] leading-5 text-ink-soft" title={item?.reason ?? undefined}>
          {reasonText(item?.reason)}
        </div>
      )}
    </div>
  );
}

export function BankResultsPanel({
  resp,
  loading,
  fetching,
  errorText,
}: {
  resp: BankValuationResp | undefined;
  loading: boolean;
  fetching: boolean;
  errorText?: string | null;
}) {
  const currency = resp?.currency ?? null;
  const unavailableReasons = resp
    ? Array.from(
        new Set(
          ANCHOR_ORDER.map((k) => resp.anchors?.[k]?.reason).filter(
            (x): x is string => typeof x === "string" && x.length > 0,
          ),
        ),
      )
    : [];
  const bands = resp?.bands;
  const bandSource = bands?.source ? ANCHOR_LABELS[bands.source] ?? bands.source : null;
  const wp = bands?.watch_prices ?? null;
  const rev = resp?.reverse;

  return (
    <Panel
      title={
        <span className="flex flex-wrap items-center gap-2">
          三锚估值结果
          <LayerBadge kind="calc" />
          {resp?.primary_anchor && (
            <Badge tone="accent" size="sm">
              主锚 {ANCHOR_LABELS[resp.primary_anchor] ?? resp.primary_anchor}
            </Badge>
          )}
        </span>
      }
      sub="三锚并列展示，不自动加权、不输出综合分；主锚仅用于观察价默认来源。金额为每股、报价币种；比率小数→百分比显示。"
      action={
        fetching ? (
          <span className="text-[11px] text-warning" data-bank-calc-pending>
            计算中…
          </span>
        ) : null
      }
    >
      <div data-bank-results>
        {errorText && (
          <InlineNotice tone="error" className="mb-3" attr={{ "data-bank-calc-error": "true" }}>
            计算失败：{errorText}
            {resp ? "（下方为上一次成功计算的结果，可能已与输入不一致）" : ""}
          </InlineNotice>
        )}

        {loading && !resp ? (
          <div className="space-y-3">
            <Skeleton className="h-12 w-full" />
            <div className="grid grid-cols-3 gap-3 max-[900px]:grid-cols-1">
              <Skeleton className="h-[190px] w-full" />
              <Skeleton className="h-[190px] w-full" />
              <Skeleton className="h-[190px] w-full" />
            </div>
            <Skeleton className="h-[180px] w-full" />
          </div>
        ) : !resp ? (
          <p className="text-[12px] text-ink-soft">暂未取得估值结果（等待接口响应或检查后端）。</p>
        ) : (
          <>
            {!resp.valuation_available && (
              <InlineNotice
                tone="warn"
                className="mb-3"
                attr={{ "data-bank-unavailable": "true" }}
              >
                <b>当前假设下不可估值（不适用）：</b>
                {unavailableReasons.join("；") ||
                  bands?.reason ||
                  "请检查假设（例如 Ke 必须大于 g）或缺失项"}
                {resp.missing?.length ? `；缺失：${resp.missing.join("、")}` : ""}
              </InlineNotice>
            )}

            {/* 本次计算采用的假设（来自接口 assumptions_used） */}
            <div
              className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-3 py-2 text-[11.5px] leading-5"
              data-bank-assumptions-used
            >
              <span className="font-medium">本次计算假设</span>
              {USED_KEYS.map(([k, label]) => {
                const entry = resp.assumptions_used?.[k];
                return (
                  <span
                    key={k}
                    data-bank-used={k}
                    data-bank-used-source={entry?.source ?? ""}
                    title={`${entry?.label ?? label}（来源：${assumptionSourceLabel(entry?.source)}）`}
                  >
                    {label} <b className="num text-ink">{usedValueText(k, entry?.value)}</b>
                    <span className="ml-1 text-[10.5px] text-ink-soft">
                      {assumptionSourceLabel(entry?.source)}
                    </span>
                  </span>
                );
              })}
            </div>

            {/* 三锚并列 */}
            <div className="grid grid-cols-3 gap-3 max-[900px]:grid-cols-1">
              {ANCHOR_ORDER.map((k) => (
                <AnchorCard
                  key={k}
                  model={k}
                  anchor={resp.anchors?.[k]}
                  primary={resp.primary_anchor === k}
                  currency={currency}
                />
              ))}
            </div>

            {/* PE 交叉校验（辅助） */}
            {(() => {
              const pe = resp.anchors?.pe_crosscheck;
              const ok = !!pe?.applicable && isNum(pe?.value);
              return (
                <div
                  className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--radius-control)] border border-line bg-panel-soft px-3 py-2 text-[11.5px] leading-5"
                  data-bank-pe-crosscheck
                >
                  <span className="text-[12px] font-medium">PE 交叉校验</span>
                  <Badge tone="outline" size="sm">
                    辅助 · 不参与加权
                  </Badge>
                  {ok ? (
                    <>
                      <span className="text-ink-soft">
                        合理 PE <b className="num text-ink">{fmtNum(pe?.fair_pe, 2)}</b>
                      </span>
                      <span className="text-ink-soft">
                        价值 <b className="num text-ink">{fmtNum(pe?.value, 2)}</b>
                      </span>
                      <span className="text-ink-soft">
                        安全边际 <b className="num text-ink">{fmtSignedRatioPct(pe?.margin, 1)}</b>
                      </span>
                      {pe?.fair_pe_source && (
                        <span className="text-[11px] text-ink-soft">{pe.fair_pe_source}</span>
                      )}
                    </>
                  ) : (
                    <span className="text-ink-soft">{reasonText(pe?.reason)}</span>
                  )}
                  <span className="text-[11px] text-ink-soft">
                    正常化 EPS × 合理 PE（默认 Gordon：支付率 /（Ke−g））
                  </span>
                </div>
              );
            })()}

            {/* 观察价阶梯 */}
            <section data-bank-bands className="mt-4 border-t border-panel-line/70 pt-3">
              <div className="mb-2 flex flex-wrap items-center gap-x-2 gap-y-1">
                <h3 className="text-[13px] font-medium">观察价阶梯（0 / 10 / 20 / 30% 安全边际档）</h3>
                {bandSource && (
                  <Badge tone="accent" size="sm" title="观察价按主锚价值×0/90/80/70% 计算（非综合加权值）">
                    主锚来源：{bandSource}
                  </Badge>
                )}
              </div>
              {wp ? (
                <>
                  <div className="grid grid-cols-4 gap-2 max-[700px]:grid-cols-2">
                    {BAND_KEYS.map(([k, label]) => (
                      <div
                        key={k}
                        data-bank-band={k}
                        className="min-w-0 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-3 py-2"
                      >
                        <div className="text-[11px] leading-4 text-ink-soft">{label}</div>
                        <div className="num mt-0.5 text-[18px] font-semibold leading-6">
                          {fmtNum(wp[k] ?? null, 2)}
                        </div>
                        <div className="text-[10.5px] leading-4 text-ink-soft">
                          {currency ?? ""} / 股
                        </div>
                      </div>
                    ))}
                  </div>
                  <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
                    主锚价值 <span className="num">{fmtNum(bands?.value, 2)}</span> · 现价{" "}
                    <span className="num">{fmtNum(resp.price, 2)}</span> · 安全边际{" "}
                    <span className="num">{fmtSignedRatioPct(bands?.margin, 1)}</span>
                    {bands?.note ? `；${bands.note}` : ""}
                  </p>
                </>
              ) : (
                <InlineNotice tone="warn" attr={{ "data-bank-bands-reason": "true" }}>
                  {bands?.reason ?? "暂不显示观察价（三锚均不适用或价值非正）"}
                  {bands?.note ? `（${bands.note}）` : ""}
                </InlineNotice>
              )}
            </section>

            {/* 现价反求 */}
            <section data-bank-reverse className="mt-4 border-t border-panel-line/70 pt-3">
              <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
                <h3 className="text-[13px] font-medium">现价反求（单变量，仅供检验现价隐含假设）</h3>
                <span className="text-[11px] text-ink-soft">
                  现价隐含 PB{" "}
                  <b className="num text-ink">{fmtNum(rev?.pb_observed, 2)}</b>
                  {rev?.pb_observed_source ? `（${rev.pb_observed_source}）` : ""}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2 max-[900px]:grid-cols-1">
                <ReverseCard item={rev?.implied_roe} kind="implied_roe" />
                <ReverseCard item={rev?.implied_g} kind="implied_g" />
                <ReverseCard item={rev?.implied_exit} kind="implied_exit" />
              </div>
              {rev?.note && <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">{rev.note}</p>}
            </section>

            {/* 3×3 敏感性 */}
            <section className="mt-4 border-t border-panel-line/70 pt-3">
              <h3 className="mb-1.5 text-[13px] font-medium">
                3×3 敏感性网格（PB–ROE 每股价值；行=可持续 ROE，列=Ke）
              </h3>
              <BankSensitivityGrid grid={resp.sensitivity_grid} />
            </section>

            {/* 三情景 */}
            <section className="mt-4 border-t border-panel-line/70 pt-3">
              <h3 className="mb-1.5 text-[13px] font-medium">三情景（悲观 / 基准 / 乐观）</h3>
              <BankScenariosTable scenarios={resp.scenarios} />
            </section>

            {/* 口径说明 / 免责声明 */}
            {resp.notes?.length > 0 && (
              <ul className="mt-4 list-disc space-y-1 border-t border-panel-line/70 pt-3 pl-4 text-[11.5px] leading-5 text-ink-soft">
                {resp.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
            <p
              className="mt-2 rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-3 py-2 text-[11.5px] leading-5"
              data-bank-disclaimer
            >
              {resp.disclaimer || "仅供研究，不构成买卖指令。"}
            </p>
            <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
              公式版本 {resp.formula_version}
              {resp.ke_reference_range && resp.ke_reference_range.length === 2
                ? ` · Ke 参考区间 ${fmtRatioPct(resp.ke_reference_range[0], 1)}–${fmtRatioPct(resp.ke_reference_range[1], 1)}`
                : ""}{" "}
              · 数据日 <span className="num">{fmtDay(resp.price_date)}</span> · 计算为纯函数复算，不调用
              LLM。
            </p>
          </>
        )}
      </div>
    </Panel>
  );
}
