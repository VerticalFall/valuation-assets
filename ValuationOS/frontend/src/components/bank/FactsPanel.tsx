import type { ReactNode } from "react";
import {
  fmtDateTime,
  fmtDay,
  fmtNum,
  fmtRatioPct,
  fmtUnitPct,
  fmtYi,
  peKindLabel,
  type BankDetail,
  type BankSources,
} from "../../lib/bank";
import { toneColor, toneFromPercentile } from "../../lib/tone";
import { DetailsBlock } from "../ui/DetailsBlock";
import { Panel } from "../ui/Panel";
import { DualListedBadge, FlagBadges, LayerBadge, MetricCell, MissingValue, StaleBadge } from "./common";

/**
 * 个股估值卡 · 事实区：
 * 行情/报告事实（不随假设改变）；质量指标可得则列、缺失显示「— · 未获取」；
 * 数据来源（sources）与口径 flags 折叠展示。
 */

function valOrMissing(
  v: number | null | undefined,
  fmt: (x: number | null | undefined) => string,
): ReactNode {
  if (v == null || typeof v !== "number" || !Number.isFinite(v)) {
    return <MissingValue hint="未获取" />;
  }
  return fmt(v);
}

function SourceRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-[11px] leading-5 text-ink-soft">{label}</dt>
      <dd className="min-w-0 break-words text-[11.5px] leading-5">{children}</dd>
    </>
  );
}

function sourceSummary(src: BankSources | null | undefined): ReactNode {
  if (!src) return <span className="text-muted">未记录来源</span>;
  const q = src.quote;
  const fin = src.financial;
  const div = src.dividend;
  const fx = src.fx && Object.keys(src.fx).length ? JSON.stringify(src.fx) : null;
  const cache =
    src.cache && Object.keys(src.cache).length
      ? Object.entries(src.cache)
          .map(
            ([k, v]) =>
              `${k}: ${v?.cached ? "缓存" : "新抓"}${v?.stale_cache ? "（过期缓存）" : ""}${
                v?.cache_fetched_at ? ` @ ${fmtDateTime(v.cache_fetched_at)}` : ""
              }`,
          )
          .join("；")
      : null;
  return (
    <dl className="grid gap-x-3 gap-y-1 min-[600px]:grid-cols-[72px_minmax(0,1fr)]">
      {q && (
        <SourceRow label="行情">
          {q.source ?? "—"}
          {q.price_date ? ` · 价格日 ${q.price_date}` : ""}
          {q.price_date_basis ? `（${q.price_date_basis}）` : ""}
          {q.pe_kind ? ` · PE 口径 ${q.pe_kind}` : ""}
        </SourceRow>
      )}
      {fin && (
        <SourceRow label="财务">
          {fin.interface ?? "—"}
          {fin.symbol ? ` · ${fin.symbol}` : ""}
          {fin.indicator ? ` · ${fin.indicator}` : ""}
          {fin.report_period ? ` · 报告期 ${fin.report_period}` : ""}
          {fin.annual_report_period ? ` · 年报期 ${fin.annual_report_period}` : ""}
          {fin.currency_text ? ` · 原始币种 ${fin.currency_text}` : ""}
        </SourceRow>
      )}
      {div && (
        <SourceRow label="分红">
          {div.interface ?? "—"}
          {div.symbol ? ` · ${div.symbol}` : ""}
          {div.fiscal_year != null ? ` · 财年 ${div.fiscal_year}` : ""}
        </SourceRow>
      )}
      {src.market_cap && <SourceRow label="市值">{String(src.market_cap)}</SourceRow>}
      {fx && <SourceRow label="汇率">{fx}</SourceRow>}
      {cache && <SourceRow label="缓存">{cache}</SourceRow>}
      <SourceRow label="抓取时间">
        <span className="num">{fmtDateTime(src.fetched_at ?? null)}</span>
      </SourceRow>
    </dl>
  );
}

export function BankFactsPanel({ detail }: { detail: BankDetail }) {
  const hist = detail.history;
  const pbPct = detail.pb_pct_5y ?? hist?.pb_pct_5y ?? null;
  const pbMedian = detail.pb_hist_median ?? hist?.pb_hist_median ?? null;
  const pbTone = toneFromPercentile(typeof pbPct === "number" ? pbPct * 100 : null);
  const peKind = peKindLabel(detail.pe_kind);
  const pbKindHint =
    detail.pb_kind === "computed"
      ? "PB 自算（股价×汇率÷BPS）"
      : detail.pb_kind === "vendor"
        ? "PB 来自行情源（vendor）"
        : undefined;
  const peHint =
    detail.pe_kind === "ttm"
      ? "TTM 口径（pe_kind=ttm）"
      : detail.pe_kind === "dynamic"
        ? "动态口径（pe_kind=dynamic，不等于 TTM）"
        : undefined;

  const qualityAllMissing =
    detail.npl_ratio == null &&
    detail.provision_coverage == null &&
    detail.cet1 == null &&
    detail.nim == null;

  return (
    <Panel
      title={
        <span className="flex flex-wrap items-center gap-2">
          事实区
          <LayerBadge kind="fact" />
          {detail.dual_listed && <DualListedBadge aCode={detail.a_code} />}
          {detail.stale && <StaleBadge stale reason={detail.stale_reason} size="md" />}
        </span>
      }
      sub="行情与报告事实（来自银行数据底座，不随假设改变）；缺失显示「—」，不写 0。"
    >
      <div data-bank-facts>
        {detail.stale && detail.stale_reason && (
          <p className="mb-3 rounded-[var(--radius-control)] border border-warning/45 bg-warning/5 px-3 py-2 text-[12px] leading-5 text-ink-soft">
            <b className="text-warning">stale：</b>
            {detail.stale_reason}
          </p>
        )}

        <dl className="grid grid-cols-4 gap-x-4 gap-y-3 max-[900px]:grid-cols-3 max-[700px]:grid-cols-2">
          <MetricCell
            label="现价"
            value={
              detail.price != null && Number.isFinite(detail.price) ? (
                <span>
                  {fmtNum(detail.price, 2)}{" "}
                  <span className="text-[11px] font-normal text-ink-soft">{detail.currency}</span>
                </span>
              ) : (
                <MissingValue hint="未获取" />
              )
            }
            hint={`数据日 ${fmtDay(detail.price_date)}`}
          />
          <MetricCell
            label="总市值"
            value={
              detail.market_cap != null && Number.isFinite(detail.market_cap) ? (
                <span>
                  {fmtYi(detail.market_cap, 1)}{" "}
                  <span className="text-[11px] font-normal text-ink-soft">{detail.currency}</span>
                </span>
              ) : (
                <MissingValue hint="未获取" />
              )
            }
            hint={
              detail.currency === "HKD" && detail.market_cap_cny != null
                ? `约 ${fmtYi(detail.market_cap_cny, 1)} CNY（折算）`
                : undefined
            }
          />
          <MetricCell
            label="市净率 PB"
            value={fmtNum(detail.pb, 2)}
            hint={pbKindHint}
            attr={{ "data-bank-fact": "pb" }}
          />
          <MetricCell
            label={`市盈率 PE${peKind ? `（${peKind}）` : ""}`}
            value={fmtNum(detail.pe, 2)}
            hint={peHint}
            attr={{ "data-bank-fact": "pe" }}
          />
          <MetricCell
            label="股息率"
            value={fmtRatioPct(detail.dividend_yield, 2)}
            hint="最新完整年度 DPS ÷ 现价"
          />
          <MetricCell
            label="支付率"
            value={fmtRatioPct(detail.payout_ratio, 2)}
            hint="DPS ÷ 年报 EPS（报告值）"
          />
          <MetricCell
            label="ROE（年报报告值）"
            value={fmtRatioPct(detail.roe, 2)}
            hint={detail.roe_basis ?? "最新年报"}
            attr={{ "data-bank-fact": "roe" }}
          />
          <MetricCell
            label="ROE（最新报告期）"
            value={fmtRatioPct(detail.roe_latest, 2)}
            hint={detail.roe_latest_basis ?? "期间累计，未年化"}
          />
          <MetricCell
            label="每股净资产 BPS"
            value={fmtNum(detail.bps, 2)}
            hint={`报告期 ${fmtDay(detail.report_period)}`}
            attr={{ "data-bank-fact": "bps" }}
          />
          <MetricCell
            label="每股收益 EPS（最新报告期）"
            value={fmtNum(detail.eps, 2)}
            hint={detail.report_period ? `报告期 ${fmtDay(detail.report_period)}（累计）` : undefined}
          />
          <MetricCell
            label="每股收益 EPS（年报）"
            value={fmtNum(detail.eps_annual, 2)}
            hint={detail.annual_report_period ? `年报期 ${fmtDay(detail.annual_report_period)}` : undefined}
          />
          {detail.eps_ttm != null && (
            <MetricCell
              label="每股收益 EPS（TTM）"
              value={fmtNum(detail.eps_ttm, 2)}
              hint="近十二个月"
            />
          )}
          <MetricCell
            label="每股股利 DPS（最新完整年度）"
            value={fmtNum(detail.dps, 3)}
            hint={`报价币种 ${detail.currency}`}
          />
          <MetricCell
            label="报告期 / 披露日"
            value={<span className="num">{fmtDay(detail.report_period)}</span>}
            hint={
              detail.disclosure_date ? (
                `披露日 ${fmtDay(detail.disclosure_date)}`
              ) : (
                <MissingValue hint="披露日未获取" />
              )
            }
          />
          <MetricCell
            label="年报期 / 披露日"
            value={<span className="num">{fmtDay(detail.annual_report_period)}</span>}
            hint={
              detail.annual_disclosure_date ? (
                `披露日 ${fmtDay(detail.annual_disclosure_date)}`
              ) : (
                <MissingValue hint="披露日未获取" />
              )
            }
          />
          <MetricCell
            label="近 5 年 PB 中位"
            value={fmtNum(pbMedian, 2)}
            hint={
              hist?.pb_hist_last != null
                ? `最新 ${fmtNum(hist.pb_hist_last, 2)} @ ${fmtDay(hist.pb_hist_last_date)}${
                    hist.pb_hist_n != null ? ` · ${hist.pb_hist_n} 点` : ""
                  }`
                : undefined
            }
          />
          <MetricCell
            label="近 5 年 PB 分位"
            value={
              <span style={{ color: toneColor(pbTone) }}>{fmtRatioPct(pbPct, 1)}</span>
            }
            hint={hist?.pb_hist_n != null ? `样本 ${hist.pb_hist_n} 点（百度历史序列）` : undefined}
          />
        </dl>

        {/* 质量指标 */}
        <div className="mt-4 border-t border-panel-line/70 pt-3" data-bank-quality>
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
            <h3 className="text-[12.5px] font-medium">质量指标（银行专项）</h3>
            <span className="text-[11px] text-ink-soft">
              来自财报指标 · 报告期 <span className="num">{fmtDay(detail.report_period)}</span>
              ；缺失显示「— · 未获取」（不写 0）
            </span>
          </div>
          {qualityAllMissing && (
            <p className="mb-2 rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-2.5 py-1.5 text-[11.5px] leading-5 text-ink-soft">
              本标的质量指标未获取：港股数据源不提供不良率 / 拨备覆盖率 / CET1 / 净息差；不以 0 填充。
            </p>
          )}
          <dl className="grid grid-cols-3 gap-x-4 gap-y-3 max-[700px]:grid-cols-2">
            <MetricCell
              label="不良率"
              value={valOrMissing(detail.npl_ratio, (v) => fmtUnitPct(v, 2))}
              hint={detail.npl_ratio != null ? `报告期 ${fmtDay(detail.report_period)}` : undefined}
            />
            <MetricCell
              label="拨备覆盖率"
              value={valOrMissing(detail.provision_coverage, (v) => fmtUnitPct(v, 2))}
              hint={
                detail.provision_coverage != null
                  ? `报告期 ${fmtDay(detail.report_period)}`
                  : undefined
              }
            />
            <MetricCell
              label="核心一级资本充足率 CET1"
              value={valOrMissing(detail.cet1, (v) => fmtUnitPct(v, 2))}
              hint={detail.cet1 != null ? `报告期 ${fmtDay(detail.report_period)}` : undefined}
            />
            <MetricCell
              label="净息差 NIM"
              value={valOrMissing(detail.nim, (v) => fmtUnitPct(v, 2))}
              hint={detail.nim != null ? `报告期 ${fmtDay(detail.report_period)}` : undefined}
            />
            <MetricCell
              label="资本充足率"
              value={valOrMissing(detail.capital_adequacy, (v) => fmtUnitPct(v, 2))}
              hint={
                detail.capital_adequacy != null
                  ? `报告期 ${fmtDay(detail.report_period)}`
                  : undefined
              }
            />
            <MetricCell
              label="一级资本充足率"
              value={valOrMissing(detail.tier1, (v) => fmtUnitPct(v, 2))}
              hint={detail.tier1 != null ? `报告期 ${fmtDay(detail.report_period)}` : undefined}
            />
          </dl>
        </div>

        {/* 来源与口径 */}
        <DetailsBlock
          className="mt-4"
          title="数据来源与口径（sources / flags）"
          summary={`抓取时间 ${fmtDateTime(detail.fetched_at)}${
            detail.flags?.length ? ` · ${detail.flags.length} 个口径提示` : ""
          }`}
        >
          {detail.flags?.length ? (
            <div className="mb-2">
              <div className="mb-1 text-[11px] text-ink-soft">口径提示（flags）</div>
              <FlagBadges flags={detail.flags} />
            </div>
          ) : null}
          {sourceSummary(detail.sources)}
          <p className="mt-2 text-[11px] leading-4 text-ink-soft">
            港股 PB/PE 为自算（股价×汇率÷BPS、EPS），百度历史序列仅用于分位与总市值；PE
            口径按 pe_kind 标注；A 股行情无日期字段时价格日取抓取日。
          </p>
        </DetailsBlock>
      </div>
    </Panel>
  );
}
