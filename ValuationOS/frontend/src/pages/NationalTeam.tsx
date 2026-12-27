import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { Stamp } from "../components/Stamp";
import { cronHuman, fmtDT } from "../components/LeekStatusCard";
import { api } from "../lib/api";
import type { NationalPayload } from "../lib/market";
import { fmtNum as toneNum, fmtSigned as toneSigned } from "../lib/tone";
import { Panel } from "../components/ui/Panel";
import { StateNumber } from "../components/ui/StateNumber";
import { ColorLegend } from "../components/ui/ColorLegend";
import { DetailsBlock } from "../components/ui/DetailsBlock";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { CumulativeFlowChart } from "../components/charts/CumulativeFlowChart";
import { DailyNetBars } from "../components/charts/DailyNetBars";

type SzseAttempt = {
  date?: string | null;
  pages_ok?: boolean | null;
  pagecount?: number | null;
  pages_fetched?: number | null;
  hit?: number | null;
  watch_total?: number | null;
  watch_hit?: Record<string, boolean> | null;
  szse_missing?: string[] | null;
  attempt_complete?: boolean | null;
  accepted?: boolean | null;
  updated?: string | null;
};

type HoldingsEstimate = {
  available?: boolean;
  estimated?: boolean;
  official?: boolean;
  as_of?: string | null;
  share_asof?: { sse?: string | null; szse?: string | null } | null;
  szse_stale?: boolean;
  unit?: string;
  anchor?: string;
  assumptions?: Record<string, number | boolean> | null;
  conservative?: number | null;
  neutral?: number | null;
  aggressive?: number | null;
  range?: number[] | null;
  components?: Record<string, number> | null;
  note?: string | null;
};

type MetricMeta = {
  name?: string;
  value?: number | null;
  scope?: string;
  start?: string | null;
  asof?: string | null;
  price_asof?: string | null;
  valuation?: string | null;
  estimated?: boolean;
  official?: boolean;
  unit?: string;
  is_holdings?: boolean;
  share_asof?: { sse?: string | null; szse?: string | null } | null;
  szse_stale?: boolean;
  note?: string | null;
};

type MetricsMeta = {
  cum_net?: MetricMeta | null;
  net_sse?: MetricMeta | null;
  full_net?: MetricMeta | null;
  total_mv?: MetricMeta | null;
  roll_add?: MetricMeta | null;
};

type NtLatest = {
  available?: boolean;
  error?: string;
  asof?: string | null;
  share_date?: string | null;
  price_date?: string | null;
  asof_share_szse?: string | null;
  latest_trading_day?: string | null;
  share_stale?: boolean;
  price_stale?: boolean;
  stale?: boolean;
  szse_stale?: boolean;
  szse_share?: {
    asof?: string | null;
    stale?: boolean;
    payload_claimed_asof?: string | null;
    fallback?: boolean;
    latest_attempt?: SzseAttempt | null;
  } | null;
  total_mv?: number | null;
  total_mv_missing?: string[];
  net_wide?: number | null;
  net_growth?: number | null;
  net_sse?: number | null;
  full_net?: number | null;
  full_net_missing?: string[];
  cum_net?: number | null;
  model_rmse?: number | null;
  model_ok?: boolean | null;
  szse_missing?: string[];
  bridge?: {
    total?: number;
    sse?: number;
    szse?: number;
    sse_codes?: string[];
    szse_codes?: string[];
  };
  share_sources?: Record<string, number>;
  hist_verified?: boolean;
  warnings?: string[];
  holdings_estimate?: HoldingsEstimate | null;
  metrics_meta?: MetricsMeta | null;
};

type NtRun = {
  id: string;
  trigger: string;
  status: string;
  stage?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
  share_date?: string | null;
  price_date?: string | null;
  total_mv?: number | null;
  net_wide?: number | null;
  net_growth?: number | null;
  full_net?: number | null;
  model_ok?: boolean | null;
  stale?: boolean | null;
  payload_path?: string | null;
  html_path?: string | null;
  log_path?: string | null;
  error?: string | null;
};

type NtStatus = {
  enabled?: boolean;
  cron?: string | null;
  retry_cron?: string | null;
  scheduler_running?: boolean;
  running?: boolean;
  active_run?: NtRun | null;
  running_stage?: string | null;
  running_since?: string | null;
  next_run?: string | null;
  retry_next_run?: string | null;
  last_run?: NtRun | null;
  last_status?: string | null;
  retry_pending?: boolean;
  retry_at?: string | null;
  retry_reason?: string | null;
  latest?: NtLatest | null;
  stale?: boolean | null;
};

const NT_STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  degraded: "降级完成",
  failed: "失败",
  running: "运行中",
  canceled: "已取消",
};

const NT_TRIGGER_CN: Record<string, string> = {
  auto: "自动",
  manual: "手动",
  retry: "自动重试",
  catch_up: "启动补跑",
};

const RETRY_REASON_CN: Record<string, string> = {
  stale: "份额/价格待披露",
  failed: "上次运行失败",
  running: "运行中",
  retry_attempted: "今日已重试",
  no_primary_run: "今日无主跑",
  succeeded: "无需重试",
  window_closed: "已过重试窗口",
  weekend: "周末",
  disabled: "调度未启用",
};

const fmtNum = (v?: number | null, digits = 1): string => toneNum(v, digits);
const fmtSigned = (v?: number | null, digits = 1): string => toneSigned(v, digits);

/** A 股方向：正红↑ / 负绿↓（仅带符号或箭头时使用）。 */
const dirTone = (v?: number | null): "up" | "down" | "ink" =>
  v == null || !Number.isFinite(v) || v === 0 ? "ink" : v > 0 ? "up" : "down";
const dirArrow = (v?: number | null): string =>
  v == null || !Number.isFinite(v) || v === 0 ? "" : v > 0 ? "↑" : "↓";
const dirTextColor = (v?: number | null): string | undefined =>
  v == null || !Number.isFinite(v)
    ? undefined
    : v > 0
      ? "var(--color-up)"
      : v < 0
        ? "var(--color-down)"
        : "var(--color-ink-soft)";

function Field({
  label,
  children,
  tone,
}: {
  label: string;
  children: React.ReactNode;
  tone?: "warning" | "success" | "soft";
}) {
  const color =
    tone === "warning"
      ? "text-warning"
      : tone === "success"
        ? "text-success"
        : tone === "soft"
          ? "text-ink-soft"
          : "";
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-ink-soft">{label}</dt>
      <dd className={`mt-0.5 break-words text-[12.5px] leading-5 ${color}`}>{children}</dd>
    </div>
  );
}

export default function NationalTeam() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["nt-status"],
    queryFn: () => api<NtStatus>("/national-team/status"),
    retry: 0,
    refetchInterval: (q) => (q.state.data?.running ? 5000 : 30000),
  });
  const latestQ = useQuery({
    queryKey: ["nt-latest"],
    queryFn: () => api<NtLatest>("/national-team/latest"),
    retry: 0,
    refetchInterval: 60000,
  });
  const payloadQ = useQuery({
    queryKey: ["nt-payload"],
    queryFn: () => api<NationalPayload>("/national-team/latest/payload"),
    retry: 0,
    refetchInterval: 120000,
  });
  const runsQ = useQuery({
    queryKey: ["nt-runs"],
    queryFn: () => api<{ items: NtRun[] }>("/national-team/runs?limit=20"),
    retry: 0,
    refetchInterval: 60000,
  });
  const runNow = useMutation({
    mutationFn: () =>
      api<{ run_id: string; status: string }>("/national-team/run", { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["nt-status"] });
      qc.invalidateQueries({ queryKey: ["nt-runs"] });
      qc.invalidateQueries({ queryKey: ["nt-latest"] });
      qc.invalidateQueries({ queryKey: ["nt-payload"] });
    },
  });

  const st = status.data;
  const latest = latestQ.data ?? st?.latest ?? null;
  const available = !!latest?.available;
  const runs = runsQ.data?.items ?? [];
  const running = !!st?.running;
  const busy = running || runNow.isPending;
  const stage = st?.running_stage ?? st?.active_run?.stage ?? null;
  const lastRun = st?.last_run ?? null;
  const latestTrading = latest?.latest_trading_day ?? null;
  const shareDate = latest?.share_date ?? null;
  const priceDate = latest?.price_date ?? null;
  const mismatch = !!shareDate && !!priceDate && shareDate !== priceDate;
  const bridge = latest?.bridge;
  const fullNetMissing = latest?.full_net_missing ?? [];

  const dailyDates = payloadQ.data?.daily?.dates ?? [];
  const dailyNet = payloadQ.data?.daily?.net ?? [];
  const dailyCum = payloadQ.data?.daily?.cum ?? [];
  const cumLast =
    dailyCum.length > 0 && dailyCum[dailyCum.length - 1] != null
      ? (dailyCum[dailyCum.length - 1] as number)
      : (latest?.cum_net ?? null);
  const payloadNetLast =
    dailyNet.length > 0 ? dailyNet[dailyNet.length - 1] : null;
  const payloadNote =
    payloadNetLast != null && latest?.net_sse != null && Math.abs(payloadNetLast - latest.net_sse) >= 0.05
      ? `柱图末点 ${fmtSigned(payloadNetLast)} 亿与摘要 ${fmtSigned(latest.net_sse)} 亿存在舍入差，均取份额日口径。`
      : null;

  const metaCum = latest?.metrics_meta?.cum_net ?? null;
  const metaNet = latest?.metrics_meta?.net_sse ?? null;
  const metaMv = latest?.metrics_meta?.total_mv ?? null;
  const est = latest?.holdings_estimate ?? null;
  const szseAsOf = latest?.asof_share_szse ?? latest?.szse_share?.asof ?? "2026-11-06";
  const szseAttempt = latest?.szse_share?.latest_attempt ?? null;
  const estRange = est?.range ?? null;
  const estRangeText =
    estRange && estRange.length >= 2
      ? `${fmtNum(estRange[0], 0)}–${fmtNum(estRange[1], 0)}`
      : null;
  const totalMvNote = metaMv?.note ?? "16 只 ETF 全体持有人总规模，不是国家队持仓";

  const htmlSrc = `/api/national-team/latest/html?static=1${
    latest?.share_date || latest?.asof
      ? `&t=${encodeURIComponent(latest.share_date || latest.asof || "")}`
      : ""
  }`;

  function handleRun() {
    if (busy) return;
    const ok = window.confirm(
      "将执行一次真实刷新（约 3–10 分钟，依赖上交所/深交所/东财网络），期间可继续使用页面。继续？",
    );
    if (!ok) return;
    runNow.mutate();
  }

  return (
    <div>
      <PageHeader
        seal="队"
        title="国家队 ETF 监测"
        sub="16 只 ETF 份额与净申购追踪 · 每交易日 21:30 主跑 / 22:30 重试。持仓与净申购均为推算，非官方披露；总规模为全体持有人口径。"
        right={
          <span className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-soft">
            <span
              className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                st?.scheduler_running ? "bg-success" : "bg-danger"
              }`}
              title={st?.scheduler_running ? "调度器在线" : "调度器未在线"}
            />
            <span>
              自动 · {cronHuman(st?.cron, "每交易日 21:30")}
              {st?.next_run ? (
                <>
                  {" "}
                  · 下次 <span className="num">{fmtDT(st.next_run)}</span>
                </>
              ) : null}
            </span>
            {running && (
              <span className="flex items-center gap-1.5 text-warning">
                <span className="relative flex h-1.5 w-1.5">
                  <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-warning" />
                </span>
                运行中{stage ? ` · ${stage}` : ""}
              </span>
            )}
          </span>
        }
      />

      {status.isError && (
        <p className="mb-4 rounded-md border border-danger/40 bg-danger/5 px-3 py-2 text-[12.5px] text-danger">
          国家队状态不可用：{String(status.error)}
        </p>
      )}

      {latestQ.isLoading && !st ? (
        <Skeleton className="mb-4 h-64" />
      ) : available ? (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-ink-soft">
            <ColorLegend />
          </div>

          <div
            className="mb-4 grid min-w-0 grid-cols-4 gap-3 max-[1100px]:grid-cols-2 max-[620px]:grid-cols-1"
            aria-label="国家队 ETF 关键口径"
            data-nt-cards
          >
            <div
              className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel"
              title={est?.note ?? undefined}
              data-nt-card="estimate"
            >
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span className="text-[11.5px] text-ink-soft">估算持仓区间</span>
                <Badge tone="outline" size="sm">
                  推算 · 非官方
                </Badge>
              </div>
              {estRangeText ? (
                <div className="num mt-1 flex flex-wrap items-baseline gap-x-1 text-[28px] font-semibold leading-none tracking-[-0.02em]">
                  <span>{estRangeText}</span>
                  <span className="text-[12px] font-normal text-ink-soft">亿元</span>
                </div>
              ) : (
                <StateNumber value={null} size="md" className="mt-1" />
              )}
              <p className="mt-1 text-[11px] leading-4 text-ink-soft">保守–激进区间 · 非单值</p>
              <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">
                数据截至 {est?.as_of ?? shareDate ?? "—"} · 深市份额{" "}
                {est?.share_asof?.szse ?? szseAsOf ?? "—"}
              </p>
              {est?.note && (
                <DetailsBlock
                  className="mt-2"
                  title="口径说明"
                  summary="锚定 2026-06-30 非个人存量 + 7-01 起新增归因"
                >
                  <p>{est.note}</p>
                  {est.anchor && <p className="mt-1">锚点：{est.anchor}</p>}
                  {(est.conservative != null ||
                    est.neutral != null ||
                    est.aggressive != null) && (
                    <p className="mt-1">
                      保守 {fmtNum(est.conservative, 0)} · 中性 {fmtNum(est.neutral, 0)} · 激进{" "}
                      {fmtNum(est.aggressive, 0)}（亿元）
                    </p>
                  )}
                </DetailsBlock>
              )}
            </div>

            <div
              className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel"
              title={metaCum?.note ?? undefined}
              data-nt-card="cum"
            >
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span className="text-[11.5px] text-ink-soft">
                  {metaCum?.name ?? "沪市 11 只 ETF 累计净申购（推算）"}
                </span>
                <Badge tone="outline" size="sm">
                  沪市 11 只 · 推算
                </Badge>
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-1.5">
                <StateNumber
                  value={cumLast}
                  unit="亿元"
                  tone={dirTone(cumLast)}
                  size="md"
                  signed
                  digits={1}
                />
                <span
                  aria-hidden
                  className="text-[15px] font-medium"
                  style={{ color: dirTextColor(cumLast) }}
                >
                  {dirArrow(cumLast)}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-4 text-ink-soft">
                {metaCum?.start ?? "2026-07-01"} 起 · 份额差×最新价
              </p>
              <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">
                数据截至 {metaCum?.asof ?? shareDate ?? "—"} · 最新价估值
              </p>
            </div>

            <div
              className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel"
              title={metaNet?.note ?? undefined}
              data-nt-card="net"
            >
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span className="text-[11.5px] text-ink-soft">最新份额日净申购</span>
                <Badge tone="outline" size="sm">
                  推算
                </Badge>
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-x-1.5">
                <StateNumber
                  value={latest?.net_sse}
                  unit="亿元"
                  tone={dirTone(latest?.net_sse)}
                  size="md"
                  signed
                  digits={1}
                />
                <span
                  aria-hidden
                  className="text-[15px] font-medium"
                  style={{ color: dirTextColor(latest?.net_sse) }}
                >
                  {dirArrow(latest?.net_sse)}
                </span>
              </div>
              <p className="mt-1 text-[11px] leading-4 text-ink-soft">
                份额日 {shareDate ?? "—"} · 宽基 {fmtSigned(latest?.net_wide)} / 成长{" "}
                {fmtSigned(latest?.net_growth)}
              </p>
              <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">沪市 11 只 · 申赎轧差</p>
            </div>

            <div
              className="min-w-0 rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3.5 shadow-panel"
              title={totalMvNote}
              data-nt-card="total"
            >
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span className="text-[11.5px] text-ink-soft">16 只 ETF 总规模</span>
                {latest?.szse_stale && (
                  <Badge tone="warning" size="sm">
                    深市 {szseAsOf.slice(5)} 旧值
                  </Badge>
                )}
              </div>
              <StateNumber
                value={latest?.total_mv}
                unit="亿元"
                tone="ink"
                size="md"
                className="mt-1"
              />
              <p className="mt-1 text-[11px] leading-4 text-ink-soft">
                全体持有人规模 · 非国家队持仓
              </p>
              <p className="mt-0.5 text-[11px] leading-4 text-ink-soft">
                数据截至 {shareDate ?? "—"} · 深市份额 {szseAsOf}（旧值）
              </p>
            </div>
          </div>

          <div className="grid min-w-0 grid-cols-12 gap-4 max-[900px]:grid-cols-1">
            <Panel
              className="col-span-8 flex flex-col max-[900px]:col-span-1"
              title={metaCum?.name ?? "沪市 11 只 ETF 累计净申购（推算）"}
              sub={`沪市 ${bridge?.sse ?? 11} 只 · ${metaCum?.start ?? "2026-07-01"} 起 · 份额日口径 · 最新价估值`}
              action={
                <span className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink-soft">
                  <span className="num">
                    数据截至 {shareDate ?? "—"}
                    {priceDate && priceDate !== shareDate ? `（价格日 ${priceDate}）` : ""}
                  </span>
                  {(latest?.stale || latest?.share_stale) && (
                    <Badge tone="warning" size="sm">
                      {latest?.share_stale ? "份额待披露" : "STALE"}
                    </Badge>
                  )}
                </span>
              }
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <StateNumber
                    value={cumLast}
                    unit="亿元"
                    tone={dirTone(cumLast)}
                    size="hero"
                    signed
                    digits={1}
                  />
                  <span
                    aria-hidden
                    className="text-[22px] font-medium leading-none"
                    style={{ color: dirTextColor(cumLast) }}
                  >
                    {dirArrow(cumLast)}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[12px]">
                  <span className="text-ink-soft">最新份额日净申购</span>
                  <span
                    className="num font-medium"
                    style={{ color: dirTextColor(latest?.net_sse) }}
                  >
                    {latest?.net_sse == null
                      ? "—"
                      : `${dirArrow(latest.net_sse)} ${fmtSigned(latest.net_sse)} 亿`}
                  </span>
                  <span className="text-ink-soft">· 累计为沪市 11 只 ETF 份额推算（上界，非官方）</span>
                </div>
                <div
                  className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1"
                  title={totalMvNote}
                >
                  <span className="text-[12px] text-ink-soft">16 只 ETF 总规模（全体持有人）</span>
                  <StateNumber value={latest?.total_mv} unit="亿元" tone="ink" size="lg" />
                  <span className="text-[11px] text-ink-soft">
                    非国家队持仓{latest?.szse_stale ? ` · 深市份额 ${szseAsOf} 旧值` : ""}
                  </span>
                </div>
              </div>
              <div className="mt-2 min-w-0 flex-1">
                {payloadQ.isLoading ? (
                  <Skeleton className="h-[230px] w-full" />
                ) : payloadQ.isError || dailyCum.length < 2 ? (
                  <div className="flex h-[160px] items-center justify-center rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 text-[11.5px] text-ink-soft">
                    累计序列暂不可用（不写 0）；累计值取自摘要 {fmtSigned(latest?.cum_net)} 亿。
                  </div>
                ) : (
                  <div className="chart-shell">
                    <CumulativeFlowChart dates={dailyDates} values={dailyCum} unit="亿" height={220} />
                  </div>
                )}
              </div>
              <p className="mt-2 border-t border-panel-line/60 pt-2 text-[11px] leading-4 text-ink-soft">
                ETF 总规模为 16 只全体持有人规模（含深市 {szseAsOf} 旧值），不是国家队持仓；持仓估算
                7,498–10,870 亿为推算。深市 5 只无日频份额，不计入逐日序列；历史数据标注，不构成投资建议。
              </p>
            </Panel>

            <Panel
              className="col-span-4 flex flex-col max-[900px]:col-span-1"
              title={metaNet?.name ?? "沪市 11 只最新份额日净申购（推算）"}
              sub={`份额日 ${metaNet?.asof ?? shareDate ?? "—"} · 沪市 11 只`}
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <StateNumber
                    value={latest?.net_sse}
                    unit="亿元"
                    tone={dirTone(latest?.net_sse)}
                    size="xl"
                    signed
                  />
                  <span
                    aria-hidden
                    className="text-[20px] font-medium leading-none"
                    style={{ color: dirTextColor(latest?.net_sse) }}
                  >
                    {dirArrow(latest?.net_sse)}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[11.5px]">
                  <span className="text-ink-soft">
                    宽基{" "}
                    <span
                      className="num font-medium"
                      style={{ color: dirTextColor(latest?.net_wide) }}
                    >
                      {latest?.net_wide == null
                        ? "—"
                        : `${dirArrow(latest.net_wide)} ${fmtSigned(latest.net_wide)} 亿`}
                    </span>
                  </span>
                  <span className="text-ink-soft">
                    成长{" "}
                    <span
                      className="num font-medium"
                      style={{ color: dirTextColor(latest?.net_growth) }}
                    >
                      {latest?.net_growth == null
                        ? "—"
                        : `${dirArrow(latest.net_growth)} ${fmtSigned(latest.net_growth)} 亿`}
                    </span>
                  </span>
                </div>
              </div>
              <div className="mt-2 min-w-0 flex-1">
                {payloadQ.isLoading ? (
                  <Skeleton className="h-[170px] w-full" />
                ) : payloadQ.isError || dailyNet.length < 2 ? (
                  <div className="flex h-[130px] items-center justify-center rounded-[var(--radius-control)] border border-line/60 bg-panel-soft/60 text-[11.5px] text-ink-soft">
                    每日序列暂不可用
                  </div>
                ) : (
                  <div className="chart-shell">
                    <DailyNetBars dates={dailyDates} values={dailyNet} maxBars={60} height={165} unit="亿" />
                  </div>
                )}
              </div>
              <div className="mt-2 rounded border border-warning/50 bg-warning/5 px-2 py-1.5 text-[11px] leading-4 text-warning">
                全口径待披露（缺 {fullNetMissing.length || 5} 只深市）
                {latest?.full_net != null ? ` · 全口径 ${fmtSigned(latest.full_net)} 亿` : " · 不写 0"}
              </div>
            </Panel>
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-[11.5px] leading-5 text-ink-soft">
            <span className="min-w-0">
              口径桥接：{bridge?.total ?? 16} 只 = 沪市 {bridge?.sse ?? 11} 只（有日频份额）+ 深市{" "}
              {bridge?.szse ?? 5} 只（无日频历史，不计入逐日序列）。
            </span>
            <a
              href={htmlSrc}
              target="_blank"
              rel="noreferrer"
              className="shrink-0 text-accent hover:underline"
            >
              打开归档完整看板 ↗
            </a>
          </div>

          <div className="mt-4 space-y-2.5">
            <DetailsBlock
              title="运行与调度"
              summary={
                st?.scheduler_running
                  ? `调度器在线 · 下次 ${fmtDT(st?.next_run)}`
                  : "调度器未在线"
              }
            >
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleRun}
                  disabled={busy}
                  className="btn btn-primary min-h-[44px] px-5 font-display tracking-[0.1em] disabled:cursor-wait"
                >
                  {runNow.isPending ? "提交中…" : running ? "运行中" : "立即运行"}
                </button>
                {running ? (
                  <span className="flex items-center gap-1.5 text-[12px] text-warning">
                    <span className="relative flex h-2 w-2">
                          <span className="relative inline-flex h-2 w-2 rounded-full bg-warning" />
                    </span>
                    运行中{stage ? ` · ${stage}` : ""}
                    {st?.running_since ? ` · ${fmtDT(st.running_since)}` : ""}
                  </span>
                ) : (
                  <span className="text-[11.5px] text-ink-soft">
                    运行约 3–10 分钟；21:30 主跑，失败或份额未披露会在 22:30 自动重试一次。
                  </span>
                )}
              </div>
              <dl className="mt-3 grid gap-x-6 gap-y-2.5 min-[900px]:grid-cols-3 max-[900px]:grid-cols-1">
                <Field label="自动运行">{cronHuman(st?.cron, "每交易日 21:30")}</Field>
                <Field label="下次运行">
                  <span className="num">{fmtDT(st?.next_run)}</span>
                </Field>
                <Field label="上次运行" tone={lastRun ? undefined : "soft"}>
                  {lastRun ? (
                    <>
                      {fmtDT(lastRun.finished_at ?? lastRun.started_at)} ·{" "}
                      {NT_STATUS_CN[lastRun.status] ?? lastRun.status}
                      <span className="text-ink-soft">
                        （{NT_TRIGGER_CN[lastRun.trigger] ?? lastRun.trigger}）
                      </span>
                    </>
                  ) : (
                    "无记录"
                  )}
                </Field>
                <Field label="自动重试" tone={st?.retry_pending ? "warning" : "soft"}>
                  {st?.retry_pending ? (
                    <>
                      22:30 待执行 · <span className="num">{fmtDT(st.retry_at)}</span>
                      {st.retry_reason
                        ? `（${RETRY_REASON_CN[st.retry_reason] ?? st.retry_reason}）`
                        : ""}
                    </>
                  ) : (
                    <>
                      无待执行 · 下次窗口 <span className="num">{fmtDT(st?.retry_next_run)}</span>
                    </>
                  )}
                </Field>
                <Field label="待披露 / stale" tone={latest?.stale || latest?.share_stale ? "warning" : "soft"}>
                  {latest?.share_stale
                    ? `份额待披露（份额日 ${shareDate ?? "—"}，最近交易日 ${latestTrading ?? "—"}）`
                    : latest?.stale
                      ? "数据过期（stale）"
                      : "无"}
                </Field>
                <Field label="份额日 / 价格日">
                  <span className="num">{shareDate ?? "—"}</span>
                  {" / "}
                  <span className="num">{priceDate ?? "—"}</span>
                </Field>
              </dl>
              {lastRun?.error && (
                <p className="mt-2 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] text-danger">
                  上次运行错误：{lastRun.error}
                </p>
              )}
              {runNow.isError && (
                <p className="mt-2 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] text-danger">
                  运行未提交：{String(runNow.error)}
                </p>
              )}
              {runNow.isSuccess && (
                <p className="mt-2 text-[12px] text-success" role="status">
                  已提交运行（run {runNow.data.run_id.slice(0, 8)}），后台执行中；本卡会自动刷新阶段。
                </p>
              )}
            </DetailsBlock>

            <DetailsBlock
              title={`数据提示${latest?.warnings?.length ? `（${latest.warnings.length}）` : ""}`}
              summary={
                latest?.share_stale || latest?.stale || latest?.szse_stale
                  ? "含滞后/待披露"
                  : "份额日与价格日口径"
              }
            >
              <div className="space-y-1.5">
                <p>
                  份额日 <b className="num text-ink">{shareDate ?? "—"}</b> · 价格日{" "}
                  <b className="num text-ink">{priceDate ?? "—"}</b>
                  {latest?.asof && <span> · asof {latest.asof}</span>}
                  {mismatch && <span className="text-warning"> · 两日不一致，金额按份额日口径。</span>}
                </p>
                {latest?.share_stale && (
                  <p className="text-warning">
                    份额日 {shareDate ?? "—"} 落后最近交易日 {latestTrading ?? "—"}：当日份额待交易所披露，未写 0。
                  </p>
                )}
                {latest?.szse_stale && (
                  <p className="text-warning">
                    深市份额日 <b className="num">{szseAsOf}</b>（旧值，未更新至最近交易日{" "}
                    {latestTrading ?? "—"}）：深市 5 只按最近一期官方值展示，不参与逐日序列；
                    16 只总规模与持仓估算含深市旧值，不代表深市当日份额。
                    {szseAttempt && (
                      <>
                        {" "}最近一次抓取（<span className="num">{szseAttempt.date ?? "—"}</span>）仅{" "}
                        <span className="num">
                          {szseAttempt.pages_fetched ?? "—"}/{szseAttempt.pagecount ?? "—"}
                        </span>{" "}
                        页、命中{" "}
                        <span className="num">
                          {szseAttempt.hit ?? "—"}/{szseAttempt.watch_total ?? "—"}
                        </span>
                        ；未采用，沿用 {szseAsOf}。
                      </>
                    )}
                  </p>
                )}
                {!!latest?.szse_missing?.length && (
                  <p className="text-warning">
                    深市目标未命中：{latest.szse_missing.join("、")}（待披露，不写 0）。
                  </p>
                )}
                {!!latest?.warnings?.length && (
                  <ul className="list-disc space-y-0.5 pl-5 text-[11.5px] leading-5">
                    {latest.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                )}
                {payloadNote && <p>{payloadNote}</p>}
              </div>
            </DetailsBlock>

            <DetailsBlock
              title="历史记录"
              summary={`最近 ${runs.length} 次运行 · 单条 run 暂无独立在线 HTML 端点`}
            >
              <div className="overflow-x-auto">
                <table className="ledger-table w-full min-w-[860px]">
                  <thead>
                    <tr className="text-left text-ink-soft">
                      <th className="py-2">日期</th>
                      <th>触发</th>
                      <th>状态</th>
                      <th>份额日</th>
                      <th>价格日</th>
                      <th>沪市净申购（宽/成）</th>
                      <th>全口径</th>
                      <th className="text-right">打开</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runsQ.isLoading && (
                      <tr>
                        <td colSpan={8} className="py-2">
                          <Skeleton className="h-7 w-full" />
                        </td>
                      </tr>
                    )}
                    {runs.map((r, idx) => (
                      <tr key={r.id} className="border-b border-panel-line/60 hover:bg-panel-soft">
                        <td className="num whitespace-nowrap py-2">{fmtDT(r.started_at)}</td>
                        <td>
                          <Badge tone="neutral" size="sm">
                            {NT_TRIGGER_CN[r.trigger] ?? r.trigger}
                          </Badge>
                        </td>
                        <td>
                          <span
                            className={
                              r.status === "failed"
                                ? "text-danger"
                                : r.status === "degraded"
                                  ? "text-warning"
                                  : r.status === "succeeded"
                                    ? "text-success"
                                    : "text-ink-soft"
                            }
                            title={r.error ?? undefined}
                          >
                            {NT_STATUS_CN[r.status] ?? r.status}
                          </span>
                          {r.error && (
                            <span className="ml-1 text-[11px] text-danger" title={r.error}>
                              有错误
                            </span>
                          )}
                        </td>
                        <td className="num">{r.share_date ?? "—"}</td>
                        <td className="num">{r.price_date ?? "—"}</td>
                        <td className="num whitespace-nowrap">
                          {r.net_wide == null && r.net_growth == null ? (
                            "—"
                          ) : (
                            <>
                              {fmtSigned(r.net_wide)} / {fmtSigned(r.net_growth)}
                            </>
                          )}
                        </td>
                        <td className="num">
                          {r.full_net == null ? (
                            <span className="text-warning">待披露</span>
                          ) : (
                            fmtSigned(r.full_net)
                          )}
                        </td>
                        <td className="text-right">
                          {r.html_path ? (
                            idx === 0 ? (
                              <a
                                href={htmlSrc}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-0.5 text-accent hover:underline"
                              >
                                打开看板
                                <Icon name="arrow-up-right" size={12} />
                              </a>
                            ) : (
                              <span className="text-[11.5px] text-ink-soft" title={r.html_path}>
                                已归档
                              </span>
                            )
                          ) : (
                            <span className="text-ink-soft">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                    {!runsQ.isLoading && !runs.length && (
                      <tr>
                        <td colSpan={8} className="py-4 text-ink-soft">
                          暂无运行记录
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </DetailsBlock>

            <DetailsBlock
              title="口径与来源"
              summary="沪市 11 只 · 份额日口径 · 总规模是全体持有人规模，不是国家队持仓"
            >
              <p>
                口径桥接：{bridge?.total ?? 16} 只 = 沪市 {bridge?.sse ?? 11} 只（有日频份额）
                + 深市 {bridge?.szse ?? 5} 只（深交所无日频历史，不计入逐日序列）。
              </p>
              <p className="mt-1">
                <b>累计净申购</b>：{metaCum?.name ?? "沪市 11 只 ETF 累计净申购（推算）"}，起点{" "}
                {metaCum?.start ?? "2026-07-01"}，估值口径 {metaCum?.valuation ?? "latest_price"}；
                as-of {metaCum?.asof ?? shareDate ?? "—"}。{metaCum?.note ?? ""}
              </p>
              <p className="mt-1">
                <b>最新份额日净申购</b>：{metaNet?.name ?? "沪市 11 只最新份额日净申购（推算）"}；
                as-of {metaNet?.asof ?? shareDate ?? "—"}。{metaNet?.note ?? ""}
              </p>
              <p className="mt-1">
                <b>16 只 ETF 总规模</b>：{metaMv?.name ?? "16 只 ETF 全体持有人总规模"}；
                as-of {metaMv?.asof ?? shareDate ?? "—"}；is_holdings=
                {String(metaMv?.is_holdings ?? false)}。{totalMvNote}
              </p>
              <p className="mt-1">
                <b>持仓估算区间</b>：{estRangeText ? `${estRangeText} 亿元` : "—"}
                （保守={fmtNum(est?.conservative, 0)} / 中性={fmtNum(est?.neutral, 0)} / 激进=
                {fmtNum(est?.aggressive, 0)}），estimated={String(est?.estimated ?? true)}，
                official={String(est?.official ?? false)}，as-of {est?.as_of ?? shareDate ?? "—"}。
                {est?.note ?? ""}
              </p>
              <p className="mt-1">
                反推模型：样本外 RMSE{" "}
                {latest?.model_ok === false
                  ? "暂不展示（样本不足）"
                  : `${fmtNum(latest?.model_rmse)} 亿`}
                （门槛 ≤100 亿），仅作参考；序列起点 2026-07-01，不称“长期”。
              </p>
              <p className="mt-1">
                以上持仓与净申购均为根据 ETF 份额与价格推算，非官方披露；16 只总规模含深市最近一期官方份额旧值
                （{szseAsOf}）。{payloadQ.data?.asof_share ? ` 份额序列 asof ${payloadQ.data.asof_share}。` : ""}
              </p>
              {latest?.hist_verified === false && (
                <p className="mt-1">跨期同比/环比未核验复权（hist.verified=false），本页不展示。</p>
              )}
              <p className="mt-1">历史数据标注，不构成投资建议。</p>
            </DetailsBlock>
          </div>

          {latest?.model_ok === false && (
            <p className="mt-3 text-[11px] text-ink-soft">
              <Stamp text="模型样本不足" tone="gold" /> 反推模型暂不展示预估。
            </p>
          )}
        </>
      ) : (
        <div className="mb-4">
          <EmptyState
            title="尚未运行"
            hint={
              latestQ.data?.error
                ? `尚无可用摘要：${latestQ.data.error}`
                : "尚未运行，将在 21:30 自动执行；可在下方「运行与调度」中手动运行。"
            }
          />
        </div>
      )}
    </div>
  );
}
