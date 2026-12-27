import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Panel } from "../components/ui/Panel";
import { DetailsBlock } from "../components/ui/DetailsBlock";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { Skeleton } from "../components/Skeleton";
import { YieldsChart } from "../components/macro/YieldsChart";
import { EquityCompareChart } from "../components/macro/EquityCompareChart";
import { CommodityCards } from "../components/macro/CommodityCards";
import {
  CommodityTrendPanel,
  GoldOilRatioPanel,
} from "../components/macro/CommodityTrendPanel";
import { FedEvents } from "../components/macro/FedEvents";
import { apiErrorMessage } from "../lib/api";
import { fmtNum, toneColor, toneFromZone } from "../lib/tone";
import { useMarketTemperature } from "../lib/market";
import { fmtUpdatedAt, useVolumeOverview } from "../lib/volume";
import {
  MACRO_DISCLAIMER,
  MACRO_RANGES,
  fmtFedRange,
  startMacroRefresh,
  useMacroOverview,
  useMacroRefreshStatus,
  type MacroRange,
} from "../lib/macro";

function RelatedReadings() {
  const market = useMarketTemperature();
  const volume = useVolumeOverview("1y");
  const temp = market.data?.temp;
  const tempTone = toneFromZone(market.data?.zone?.state, temp);

  return (
    <Panel
      className="mt-4"
      title="相关读数"
      sub="各页独立加载与降级；中国 10Y 与中国利率见门户市场温度，本页不重复抓取"
      ariaLabel="相关读数"
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[12px]">
        <Link
          to="/"
          data-macro-related="market"
          className="group inline-flex items-baseline gap-1.5 text-ink-soft transition-colors hover:text-ink"
        >
          大霄市场温度
          <b className="num text-[18px]" style={{ color: toneColor(tempTone) }}>
            {fmtNum(temp, 1)}
          </b>
          <span>/100</span>
          <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
            →
          </span>
        </Link>
        <Link
          to="/volume"
          data-macro-related="volume"
          className="group inline-flex items-baseline gap-1.5 text-ink-soft transition-colors hover:text-ink"
        >
          两市量能
          <b className="num text-[18px] text-ink">{fmtNum(volume.data?.latest?.total_yi, 0)}</b>
          <span>亿（含融资余额）</span>
          <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
            →
          </span>
        </Link>
        <Link
          to="/"
          data-macro-related="home"
          className="group inline-flex items-baseline gap-1.5 text-ink-soft transition-colors hover:text-ink"
        >
          门户
          <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
            →
          </span>
        </Link>
      </div>
    </Panel>
  );
}

export default function Macro() {
  const [range, setRange] = useState<MacroRange>("1y");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshMsg, setRefreshMsg] = useState<string | null>(null);
  const refreshSince = useRef(0);
  const qc = useQueryClient();

  const overview = useMacroOverview(range);
  const d = overview.data;
  const rangeLabel = MACRO_RANGES.find((r) => r.key === range)?.label ?? range;
  const statusQ = useMacroRefreshStatus(refreshing);
  const s = statusQ.data;
  const lastSuccess = s?.last_success ?? d?.refresh?.last_success ?? null;
  const nextMorning = s?.next ?? s?.scheduler?.next ?? null;
  const nextRetry = s?.next_retry ?? s?.scheduler?.next_retry ?? null;

  useEffect(() => {
    if (!refreshing) return;
    const s = statusQ.data;
    if (!s || s.running) return;
    // 只用“启动之后获取”的状态，避免读到上一次的旧缓存。
    if (statusQ.dataUpdatedAt < refreshSince.current) return;
    setRefreshing(false);
    qc.invalidateQueries({ queryKey: ["macro-overview"] });
    const run = s.last_run;
    if (run?.status === "succeeded") {
      setRefreshMsg("刷新完成，美债/美股/商品读数已更新。");
    } else if (run?.status === "degraded") {
      setRefreshMsg("刷新完成（部分降级）：个别数据源未更新，旧数据已保留并标注 stale。");
    } else if (run?.status === "failed") {
      setRefreshMsg(`刷新失败：${(run.error ?? "数据源不可用").slice(0, 120)}`);
    } else {
      setRefreshMsg("刷新结束。");
    }
  }, [refreshing, statusQ.data, statusQ.dataUpdatedAt, qc]);

  async function handleRefresh() {
    if (refreshing) return;
    const confirmed = window.confirm(
      "刷新海外与商品数据？将抓取美债收益率、美联储事件、美股与商品（约 10–30 秒）。只更新本页数据源，不触发研究/韭菜/国家队任务。",
    );
    if (!confirmed) return;
    setRefreshMsg(null);
    try {
      await startMacroRefresh();
      refreshSince.current = Date.now();
      setRefreshing(true);
      setRefreshMsg("刷新已启动，正在抓取美债/美联储/美股/商品…");
    } catch (err) {
      const msg = apiErrorMessage(err, "刷新启动失败");
      setRefreshMsg(
        /409/.test(err instanceof Error ? err.message : String(err))
          ? `已有刷新任务在运行：${msg}`
          : `刷新未启动：${msg}`,
      );
    }
  }

  const headerRight = (
    <div className="flex max-w-full flex-col items-end gap-1.5 text-[11.5px] text-ink-soft max-[700px]:items-start">
      <div className="flex flex-wrap items-center justify-end gap-x-2.5 gap-y-1 max-[700px]:justify-start">
        <span>
          美市数据日 <b className="num text-[13px] text-ink">{d?.as_of?.us ?? "—"}</b>
        </span>
        <span>
          事件核验 <span className="num">{d?.as_of?.events_verified ?? "—"}</span>
        </span>
        {d?.updated_at && (
          <span>
            更新 <span className="num">{fmtUpdatedAt(d.updated_at)}</span>
          </span>
        )}
        {d?.stale && (
          <Badge tone="warning" size="sm" title={d.stale_reason ?? undefined}>
            stale{d.stale_reason ? " · 待刷新" : ""}
          </Badge>
        )}
      </div>
      <button
        type="button"
        onClick={handleRefresh}
        disabled={refreshing}
        data-macro-refresh
        title="抓取美债/美联储/美股/商品（约 10–30 秒）；不触发研究/韭菜/国家队"
        className="btn btn-outline btn-sm"
      >
        <Icon name="refresh" size={13} />
        {refreshing ? "刷新中…" : "手动刷新"}
      </button>
    </div>
  );

  const yields = d?.us_yields;
  const yieldsFirst = yields?.dates?.[0];
  const yieldsLast = yields?.dates?.[yields.dates.length - 1];

  return (
    <div data-macro-page>
      <PageHeader
        seal="海"
        title="海外与商品"
        sub="美债·美联储·美股·黄金原油·外围风险 · 观察参考"
        right={headerRight}
      />

      <div
        className="mb-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[11px] leading-4 text-ink-soft"
        data-macro-refresh-meta
      >
        <span>
          最近成功刷新{" "}
          <b className="num text-ink">
            {lastSuccess?.finished_at ? fmtUpdatedAt(lastSuccess.finished_at) : "—"}
          </b>
          {lastSuccess?.trigger ? `（${lastSuccess.trigger}）` : ""}
          {lastSuccess?.status && lastSuccess.status !== "succeeded"
            ? ` · ${lastSuccess.status}`
            : ""}
        </span>
        <span>
          下次晨间刷新 <b className="num text-ink">{fmtUpdatedAt(nextMorning)}</b>
          {nextRetry ? (
            <>
              {" "}
              · 失败/落后重试 <span className="num">{fmtUpdatedAt(nextRetry)}</span>
            </>
          ) : null}
        </span>
        {s?.running && <span className="text-accent">刷新进行中…</span>}
      </div>

      {refreshMsg && (
        <div
          role="status"
          data-macro-refresh-msg
          className="mb-3 rounded-[var(--radius-control)] border border-panel-line bg-panel-soft px-3 py-2 text-[11.5px] leading-5 text-ink-soft"
        >
          {refreshMsg}
        </div>
      )}

      {d?.stale && !overview.isLoading && (
        <div
          className="mb-3 rounded border border-warning/50 bg-warning/5 px-3 py-2 text-[11.5px] leading-5 text-warning"
          data-macro-stale-banner
        >
          宏观数据 stale：{d.stale_reason ?? "数据源待刷新"}。判定：周二至周六 08:00
          后当天无成功刷新（今晨尚未刷新）、序列落后美市基准 ≥2 个交易日、抓取报错，或金油比两腿
          stale/末日不一致；各面板保留旧值并分别标注，不影响其它页面。
        </div>
      )}

      {overview.isLoading ? (
        <div className="space-y-4" aria-busy="true">
          <Skeleton className="h-[86px] w-full" />
          <Skeleton className="h-[380px] w-full" />
          <Skeleton className="h-[260px] w-full" />
          <Skeleton className="h-[220px] w-full" />
        </div>
      ) : overview.isError ? (
        <Panel title="海外与商品" sub="独立加载失败，不影响其他页面与模块">
          <div className="rounded border border-warning/50 bg-warning/5 px-3 py-2.5 text-[12px] leading-5 text-warning">
            海外与商品暂不可用：{apiErrorMessage(overview.error, "接口待确认")}。
          </div>
          <button
            type="button"
            onClick={() => overview.refetch()}
            className="btn btn-outline btn-sm mt-2 min-h-[32px]"
          >
            重试
          </button>
        </Panel>
      ) : !d?.available || !yields || yields.dates.length < 2 ? (
        <Panel title="宏观数据尚未初始化">
          <div className="rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 px-3 py-6 text-center text-[12px] leading-6 text-ink-soft">
            海外与商品数据尚未初始化；点击右上「手动刷新」抓取美债/美联储/美股/商品。
            <br />
            初始化完成后展示收益率、目标区间带、归一化对比与商品卡片；不显示假曲线。
          </div>
        </Panel>
      ) : (
        <>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            <div
              role="group"
              aria-label="时间范围"
              className="inline-flex flex-wrap gap-1 rounded-[var(--radius-chip)] border border-line bg-paper-deep/60 p-1"
            >
              {MACRO_RANGES.map((r) => (
                <button
                  key={r.key}
                  type="button"
                  data-macro-range={r.key}
                  aria-pressed={range === r.key}
                  onClick={() => setRange(r.key)}
                  className="chip min-h-[30px] border-transparent bg-transparent"
                >
                  {r.label}
                </button>
              ))}
            </div>
            <span className="text-[11px] text-ink-soft">
              切换联动美债 / 美股 / 商品卡片 / 五张长图 / 金油比 · 当前：{rangeLabel}
              {range === "1y" ? "" : "（降采样 ≤520 点，保首末、事件日与窗口最高/最低）"}
            </span>
          </div>

          <p className="mb-3 text-[11px] leading-4 text-ink-soft" data-macro-legend>
            图例：1Y accent / 5Y gold / 10Y ink 粗线 / 30Y ink-soft 虚线；标普 accent / 纳指 gold；
            Fed 目标区间为浅金阶梯带，▲/▼ 为中性 ink/gold（不用红绿）；商品长图与金油比单序列独立
            y 轴（黄金 gold / 布伦特与 DXY accent / 铜与 VIX ink-soft）。量/收益率/商品均不使用 A
            股涨跌色，不展示买卖/预测语义。
          </p>

          <Panel
            title="① 美债与美联储"
            sub={
              yieldsFirst
                ? `${yieldsFirst} → ${yieldsLast} · ${yields.dates.length} 个交易日点 · 单位：%`
                : "单位：%"
            }
            action={
              <span className="flex flex-wrap items-center justify-end gap-2 text-[11px] text-ink-soft">
                {d.fed?.current && (
                  <span className="border border-gold/40 bg-gold/5 px-1.5 py-0.5 text-[11px]">
                    Fed 目标{" "}
                    {fmtFedRange(d.fed.current.low, d.fed.current.high)}
                    {d.fed.current.asof ? `（${d.fed.current.asof} 生效）` : ""}
                  </span>
                )}
                {yields.stale && (
                  <span className="border border-warning/50 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning">
                    stale
                  </span>
                )}
              </span>
            }
            ariaLabel="美债与美联储"
          >
            <div className="chart-shell">
              <YieldsChart
                range={range}
                dates={yields.dates}
                us1y={yields.us_1y}
                us5y={yields.us_5y}
                us10y={yields.us_10y}
                us30y={yields.us_30y}
                band={d.fed?.band ?? []}
                events={d.fed?.events ?? []}
                unit={yields.unit || "%"}
              />
            </div>
            <p className="mt-2 text-[11px] leading-4 text-ink-soft">
              目标利率区间为美联储已公布的目标区间（下限–上限），阶梯带随事件生效日切换；窗口起点前最近一次事件包含在带内。
              标记只表示已发生的加息/降息，不是方向信号；悬停/点按查看四档收益率与当日目标区间。
              {yieldsLast
                ? `最新四档：1Y ${fmtNum(yields.latest?.us_1y, 2)}% · 5Y ${fmtNum(yields.latest?.us_5y, 2)}% · 10Y ${fmtNum(yields.latest?.us_10y, 2)}% · 30Y ${fmtNum(yields.latest?.us_30y, 2)}%（${yields.latest?.date ?? yieldsLast}）。`
                : ""}
            </p>
            <FedEvents
              events={d.fed?.events ?? []}
              verifiedAt={d.fed?.verified_at ?? d.as_of?.events_verified ?? null}
            />
          </Panel>

          <Panel
            className="mt-4"
            title="② 美股对比（归一化，基准=100）"
            sub={d.equities?.base_note ?? "窗口内各自首个有效收盘 = 100"}
            action={
              <span className="flex flex-wrap items-center justify-end gap-2 text-[11px] text-ink-soft">
                <span className="num">数据日 {d.equities?.latest?.date ?? "—"}</span>
                {d.equities?.stale && (
                  <span className="border border-warning/50 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning">
                    stale
                  </span>
                )}
              </span>
            }
            ariaLabel="美股对比"
          >
            <div className="chart-shell">
              <EquityCompareChart range={range} equities={d.equities} />
            </div>
            <p className="mt-2 text-[11px] leading-4 text-ink-soft">
              归一化用于比较窗口内相对走势，不是价格；悬停/点按同时查看归一化值与原始点位。
              最新原始收盘：标普500 {fmtNum(d.equities?.latest?.sp500, 2)} · 纳斯达克{" "}
              {fmtNum(d.equities?.latest?.nasdaq, 2)}（{d.equities?.latest?.date ?? "—"}）。
            </p>
          </Panel>

          <CommodityCards commodities={d.commodities} goldOil={d.ratios?.gold_oil ?? null} />

          <CommodityTrendPanel range={range} commodities={d.commodities} />

          <GoldOilRatioPanel range={range} ratio={d.ratios?.gold_oil ?? null} />

          <RelatedReadings />

          <Panel
            className="mt-4"
            title="口径、来源与免责声明"
            sub={`美市 ${d.as_of?.us ?? "—"} · 事件核验 ${d.as_of?.events_verified ?? "—"} · 更新 ${fmtUpdatedAt(d.updated_at)}`}
            ariaLabel="口径来源与免责声明"
          >
            <div className="space-y-1.5 text-[11px] leading-5 text-ink-soft">
              <p>
                stale：
                {d.stale ? (
                  <span className="text-warning">是（{d.stale_reason ?? "原因待查"}）</span>
                ) : (
                  "否"
                )}
                ；页面级规则：周二至周六 08:00 后当天无成功刷新 →「今晨尚未刷新」；序列落后
                max(标普,纳指) ≥2 个交易日或抓取报错 → 该序列 stale；仅落后 1 日以黄色提示
                「可能休市」；金油比任一腿 stale 或末日不一致 → ratio stale。失败时展示旧值、不造假。
              </p>
              <p>
                数据口径：美债为美国财政部官方收益率；Fed 为美联储官网已公布目标区间；美股为新浪财经日线；商品为新浪外盘/新浪外汇与 CBOE
                官方公开数据。现货与期货口径不同；金油比为派生比值，金油比 = 伦敦金（美元/盎司）÷
                布伦特（美元/桶），仅作相对变化参考。
              </p>
              <p>
                「美债10Y」与市场温度 hero 的中国 10Y 不是同一资产；本页不重复抓取中国国债收益率，
                <Link to="/" className="text-accent hover:underline">
                  中国 10Y 见市场温度
                </Link>
                。
              </p>
              <p>{MACRO_DISCLAIMER}</p>
            </div>
            <DetailsBlock
              title="完整来源、刷新方式与备注"
              summary={`${d.sources?.us_yields ? "官方 + 公开接口" : "来源待核"} · 晨间 06:40（周二–周六）/ 08:30 重试 + 15:10/19:30 后置 + 启动补跑 + 手动`}
              className="mt-2"
            >
              <div className="space-y-1 text-[11px] leading-5">
                <p>美债：{d.sources?.us_yields ?? "—"}</p>
                <p>美联储：{d.sources?.fed ?? "—"}（只做已发生事件，不含概率/预测）</p>
                <p>美股：{d.sources?.equities ?? "—"}（归一化不是价格）</p>
                <p>
                  商品：{d.sources?.commodities?.realtime_hist ?? "—"}；DXY：
                  {d.sources?.commodities?.dxy ?? "—"}；VIX：{d.sources?.commodities?.vix ?? "—"}
                </p>
                <p>
                  刷新方式：周二至周六 06:40（美东前一交易日收盘后）自动刷新；08:30
                  仅在当天无成功刷新或抓取报错/序列落后 ≥2 个交易日时重试一次。另随每日 15:10
                  韭菜任务、19:30 红利任务后置刷新、启动补跑（周二至周六 07:00
                  后当天无成功 run 即补）与页面「手动刷新」；手动刷新只更新本页宏观数据，不触发研究/韭菜/国家队任务。
                </p>
                <p>数据日：美市 {d.as_of?.us ?? "—"}；事件核验 {d.as_of?.events_verified ?? "—"}。</p>
                {(d.notes ?? []).map((note, i) => (
                  <p key={i}>· {note}</p>
                ))}
                <p>{d.disclaimer ?? MACRO_DISCLAIMER}</p>
              </div>
            </DetailsBlock>
          </Panel>
        </>
      )}
    </div>
  );
}
