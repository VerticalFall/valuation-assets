import type { DividendEtf, DividendIndex, DividendOverview, DividendStatus } from "./common";
import {
  DataTag,
  fmtDateTime,
  fmtNum,
  fmtPct,
  fmtYi,
  Metric,
} from "./common";

function statusBadges(index: DividendIndex) {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {index.manual && <DataTag tone="gold" title="非自动刷新">手工</DataTag>}
      {index.stale && (
        <DataTag tone="gold" title={index.stale_reason ?? "数据未更新"}>
          滞后
        </DataTag>
      )}
    </div>
  );
}

export function IndexCard({
  index,
  onAddCompare,
  inCompare,
}: {
  index: DividendIndex;
  onAddCompare: (code: string) => void;
  inCompare: boolean;
}) {
  const isManual = index.manual || index.code === "CSPSADRP";
  return (
    <article
      id={`div-index-${index.code}`}
      className="flex min-w-0 flex-col border border-line bg-card/60 p-4"
    >
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-2">
            <h3 className="font-display text-[16px] leading-6">{index.name}</h3>
            <span className="num text-[11.5px] text-ink-soft">{index.code}</span>
          </div>
          <p className="mt-0.5 text-[11px] text-ink-soft">{index.publisher ?? "—"}</p>
        </div>
        {statusBadges(index)}
      </header>

      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2.5 min-[520px]:grid-cols-3">
        <Metric label="收盘" value={fmtNum(index.close)} hint={index.asof ? `数据日 ${index.asof}` : undefined} />
        <Metric
          label="PE(TTM)"
          value={fmtNum(index.pe_ttm)}
          hint={isManual ? "手工 factsheet" : undefined}
        />
        <Metric label="股息率 DY1" value={fmtPct(index.dy1)} hint={index.dy2 != null ? `DY2 ${fmtPct(index.dy2)}` : undefined} />
        <Metric
          label="PE 10 年分位"
          value={index.pe_pct_10y != null ? fmtPct(index.pe_pct_10y, 1) : "—"}
          hint={index.pe_pct_5y != null ? `5 年 ${fmtPct(index.pe_pct_5y, 1)}` : "样本不足"}
        />
        <Metric
          label="价格 z"
          value={fmtNum(index.price_z)}
          hint={index.price_baseline != null ? `5 年带 ${fmtNum(index.price_band_low)}–${fmtNum(index.price_band_high)}` : "无自动趋势带"}
        />
        <Metric label="权重日" value={index.weight_asof ?? "—"} hint={index.industry_asof ? `行业日 ${index.industry_asof}` : undefined} />
      </dl>

      {index.code === "H30269" && index.methodology_effective && (
        <p className="mt-3 border border-gold/50 bg-note px-2.5 py-2 text-[11px] leading-5 text-gold">
          编制切换：{index.methodology_version ?? "新编制"} 于 {index.methodology_effective} 生效；当前权重日{" "}
          {index.weight_asof ?? "—"} 为旧编制/旧样本，生效后需重新抓取。
        </p>
      )}

      {isManual && (
        <p className="mt-3 border border-gold/50 bg-note px-2.5 py-2 text-[11px] leading-5 text-ink-soft">
          <b className="text-gold">手工数据：</b>
          来自 S&P factsheet（{index.valuation_date ?? index.asof ?? "—"}）+ 562060 ETF 篮子；非当前自动值，
          无自动 PE 分位 / 趋势带，不参与自动对比结论。
        </p>
      )}

      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2.5 text-[11px] text-ink-soft">
        <span className="min-w-0 break-words" title={index.source ?? undefined}>
          来源：{index.source ?? "—"}
        </span>
        <button
          type="button"
          onClick={() => onAddCompare(index.code)}
          disabled={inCompare}
          className="shrink-0 border border-line px-2 py-0.5 text-[11px] text-accent transition-colors hover:border-accent disabled:cursor-default disabled:border-line/60 disabled:text-ink-soft"
          data-compare-add={index.code}
        >
          {inCompare ? "已在对比" : "加入对比 →"}
        </button>
      </div>
    </article>
  );
}

function feeText(etf: DividendEtf): { text: string; verified: boolean } {
  if (etf.fee_manage != null && etf.fee_custody != null) {
    return { text: `${fmtNum(etf.fee_manage)}% + ${fmtNum(etf.fee_custody)}%`, verified: true };
  }
  if (etf.fee_manage != null) {
    return { text: fmtNum(etf.fee_manage) + "%", verified: true };
  }
  return { text: "待核", verified: false };
}

export function EtfCard({ etf, indexName }: { etf: DividendEtf; indexName: string | undefined }) {
  const fee = feeText(etf);
  return (
    <article
      id={`div-etf-${etf.code}`}
      className="flex min-w-0 flex-col border border-line bg-card/60 p-4"
    >
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-2">
            <h3 className="font-display text-[15px] leading-6">{etf.name}</h3>
            <span className="num text-[11.5px] text-ink-soft">{etf.code}</span>
          </div>
          <p className="mt-0.5 text-[11px] text-ink-soft">
            跟踪 {etf.index_code}
            {indexName ? ` · ${indexName}` : ""} · {etf.exchange}
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {etf.stale && (
            <DataTag tone="gold" title={etf.stale_reason ?? "数据未更新"}>
              滞后
            </DataTag>
          )}
          <DataTag tone={fee.verified ? "soft" : "gold"}>{fee.verified ? "费率已核" : "费率待核"}</DataTag>
        </div>
      </header>

      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2.5 min-[520px]:grid-cols-3">
        <Metric label="估算规模" value={fmtYi(etf.aum_est)} hint="份额 × 收盘价" />
        <Metric label="综合费率" value={fee.text} hint={etf.fee_note ?? undefined} />
        <Metric label="PCF 日期" value={etf.pcf_date ?? "—"} hint={etf.pcf_date ? "申赎篮子" : "未提供/待披露"} />
        <Metric label="价格日" value={etf.price_date ?? "—"} hint={etf.price != null ? `收盘 ${fmtNum(etf.price, 3)}` : undefined} />
        <Metric label="份额日" value={etf.shares_date ?? "—"} />
        <Metric
          label="份额"
          value={etf.shares != null ? `${(etf.shares / 1e8).toLocaleString("zh-CN", { maximumFractionDigits: 1 })} 亿份` : "—"}
        />
      </dl>

      {etf.fee_note && (
        <p className="mt-2 text-[11px] leading-4 text-ink-soft">{etf.fee_note}</p>
      )}
      <p className="mt-2 border-t border-line/60 pt-2 text-[11px] leading-4 text-ink-soft">
        {etf.aum_note ?? "规模为估算值，不是基金净资产"} · 来源：{etf.source ?? "—"}
      </p>
    </article>
  );
}

const RUN_STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  running: "运行中",
  failed: "失败",
  partial: "部分完成",
  degraded: "降级完成",
  canceled: "已取消",
};

const TRIGGER_CN: Record<string, string> = {
  manual: "手动",
  auto: "自动",
  retry: "自动重试",
  catch_up: "启动补跑",
};

export function RefreshStatusPanel({
  overview,
  status,
}: {
  overview: DividendOverview | undefined;
  status: DividendStatus | undefined;
}) {
  const run = status?.last_run ?? overview?.last_run ?? null;
  const running = status?.running ?? false;
  const statusText = run
    ? `${fmtDateTime(run.finished_at ?? run.started_at)} · ${
        RUN_STATUS_CN[run.status ?? ""] ?? run.status ?? "状态未知"
      }${run.trigger ? `（${TRIGGER_CN[run.trigger] ?? run.trigger}）` : ""}${
        run.duration_s != null ? ` · ${Math.round(run.duration_s)}s` : ""
      }`
    : "无记录";
  const stale = overview?.stale ?? status?.stale ?? false;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-control)] border border-panel-line bg-panel px-3 py-2.5">
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] leading-5 text-ink-soft">
        <span className="flex items-center gap-1.5">
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              running ? "bg-warning" : status?.scheduler_running ? "bg-success" : "bg-danger"
            }`}
          />
          {running ? "刷新运行中" : status?.scheduler_running ? "自动调度在线" : "调度器未在线"}
        </span>
        <span>
          数据日 <b className="num text-ink">{overview?.asof ?? "—"}</b>
        </span>
        <span>
          上次刷新：<span className="num">{statusText}</span>
        </span>
        <span>
          下次自动：<span className="num">{fmtDateTime(status?.next_run)}</span>
        </span>
        {stale && <DataTag tone="gold">ETF 份额源待核（指数独立）</DataTag>}
      </div>
      <button
        type="button"
        disabled
        title="数据刷新请到设置定时任务或手动触发；本页仅展示最近一次运行状态。"
        className="cursor-not-allowed border border-line px-2.5 py-1 text-[11.5px] text-ink-soft/70"
      >
        刷新数据（请到设置中触发）
      </button>
    </div>
  );
}
