import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage } from "../../lib/api";
import {
  NEWS_TRIGGER_CN,
  fmtNewsDT,
  fmtNewsHM,
  gapText,
  missingSourcesText,
  summaryModeLabel,
  summaryStatusLabel,
  weekdayCn,
  type NewsDaySummary,
  type NewsItem,
  type NewsSummary,
  type NewsSummaryHistory,
  type NewsSummaryStatus,
} from "../../lib/news";
import { NewsMarkdown } from "../NewsMarkdown";
import { Skeleton } from "../Skeleton";
import { Badge } from "../ui/Badge";
import { Icon } from "../ui/Icon";
import { Panel } from "../ui/Panel";
import { CardNotice, type NoticeTone } from "../settings/SettingsCard";
import { DAY_ITEMS_LIMIT, IntelLatestPanel } from "./IntelLatestPanel";

/**
 * 每日总结卡（首屏第一块）：
 * - 轮询 /news/summary/status（约 10s）显示 生成中/待重试/等待输入/未鉴权/失败原因；
 * - 选中日期用 GET /news/summary/{date} 加载该日总结（无稿显示“当日未生成”）；
 * - 历史总结计数：/news/summary/history?limit=1 取 total（已生成 N 天）；长条历史 chips
 *   已按 Q7 移除，日期选择统一走页面顶部日期条 + 年/月/日滚轮；
 * - “立即生成”POST /news/summary/run?force=1（202 后刷新；409 提示已在生成；不触发同步/研究）；
 * - body_md 走 NewsMarkdown（markdown-it html:false + DOMPurify），禁止 innerHTML 直插原始 HTML；
 * - 正文渲染前剥离“数据口径（自动）”段，口径改由结构化底部行展示；
 * - 时间与下次重试/看门狗均来自 status/health（不写死）；保留降级/旧稿不覆盖提示；
 * - 当日原始条目（Q9 方案 a）：原独立「最新内容」并入本卡为可折叠区（id="intel-latest"），
 *   有总结默认折叠、无总结默认展开；保留来源筛选/站内阅读/「查看全部 / 搜索」；
 * - 只读展示，不提供买卖建议、目标价或预测强化。
 */

const noop = () => {};

function stripDataCaliber(body: string): string {
  const idx = body.search(/\n##\s*数据口径/);
  return idx >= 0 ? body.slice(0, idx).trimEnd() : body.trim();
}

function isApi404(err: unknown): boolean {
  return /^API 404\b/.test(err instanceof Error ? err.message : String(err ?? ""));
}

const WAITING_TONE: Record<string, NoticeTone> = {
  generating: "warn",
  syncing: "warn",
  waiting_inputs: "warn",
  before_window: "info",
  retry_pending: "warn",
  disabled: "info",
  missed: "warn",
  auth_unavailable: "error",
  missing_model: "error",
  not_configured: "error",
  cli_not_found: "error",
  failed: "error",
};

const MODEL_ISSUE_CODES = new Set([
  "auth_unavailable",
  "missing_model",
  "not_configured",
  "cli_not_found",
]);

export function NewsSummaryCard({
  selectedDate,
  latestDataDate,
  activeDay,
  worldGaps,
  nextRun,
  retryNextRun,
  enabled,
  source = "",
  onSourceChange,
  onOpenItem,
  onViewAll,
  expandDayItemsSignal = 0,
}: {
  /** URL 中显式选择的日期；为空 = 最新数据日。 */
  selectedDate: string | null;
  latestDataDate: string | null;
  activeDay?: NewsDaySummary;
  /** 世界新闻（TrendRadar）历史覆盖缺口，用于数据口径行。 */
  worldGaps: string[];
  nextRun?: string | null;
  retryNextRun?: string | null;
  enabled?: boolean | null;
  /** 当日原始条目来源筛选（与资讯检索共用 ?src=；空 = 合并两源）。 */
  source?: "" | "aihot" | "trendradar";
  onSourceChange?: (source: "" | "aihot" | "trendradar") => void;
  /** 点击当日原始条目：打开站内阅读器。 */
  onOpenItem?: (item: NewsItem) => void;
  /** 「查看全部 / 搜索」：由页面展开并滚动到「资讯检索（全量）」（#news-feed）。 */
  onViewAll?: () => void;
  /** 递增信号：>0 时展开当日原始条目区（供两源最新卡「最新内容 →」调用）。 */
  expandDayItemsSignal?: number;
}) {
  const qc = useQueryClient();
  const [runPending, setRunPending] = useState(false);
  const [runNotice, setRunNotice] = useState<{
    tone: NoticeTone;
    text: string;
  } | null>(null);
  // 当日原始条目折叠区：null = 跟随默认（有总结折叠 / 无总结展开）；true/false = 显式展开/收起。
  const [dayItemsOpen, setDayItemsOpen] = useState<boolean | null>(null);

  const statusQ = useQuery({
    queryKey: ["news-summary-status"],
    queryFn: () => api<NewsSummaryStatus>("/news/summary/status"),
    retry: 0,
    refetchInterval: 10_000,
  });
  const latestQ = useQuery({
    queryKey: ["news-summary-latest"],
    queryFn: () => api<NewsSummary>("/news/summary/latest"),
    retry: 0,
    refetchInterval: 60_000,
  });
  // Q7：只保留“已生成 N 天”计数（total 与 limit 无关），不再拉 400 条历史 chips。
  const historyQ = useQuery({
    queryKey: ["news-summary-history"],
    queryFn: () => api<NewsSummaryHistory>("/news/summary/history?limit=1"),
    retry: 0,
    refetchInterval: 60_000,
  });

  const status = statusQ.data ?? null;
  const todayInfo = status?.today ?? null;
  const latestSummary = latestQ.data?.available ? latestQ.data : null;
  const selected = selectedDate;
  const displayDate =
    selected ?? latestDataDate ?? latestSummary?.date ?? todayInfo?.date ?? null;
  const latestSummaryDate = latestSummary?.date ?? null;

  // 选中日期用既有 GET /news/summary/{date} 加载；404 视为当日未生成。
  const byDateQ = useQuery({
    queryKey: ["news-summary-date", displayDate],
    queryFn: () =>
      api<NewsSummary>(`/news/summary/${encodeURIComponent(displayDate!)}`),
    enabled: Boolean(displayDate),
    retry: 0,
  });
  const byDateNotFound = byDateQ.isError && isApi404(byDateQ.error);
  const dateError =
    byDateQ.isError && !byDateNotFound ? byDateQ.error : null;
  const summary: NewsSummary | null = byDateQ.data?.available
    ? byDateQ.data
    : latestSummary && displayDate === latestSummaryDate
      ? latestSummary
      : null;

  const loading =
    latestQ.isLoading ||
    (Boolean(displayDate) &&
      byDateQ.isLoading &&
      !summary &&
      !byDateNotFound);

  // 生成完成（running true→false 或今日状态签名变化）后自动刷新 latest/history/按日。
  const wasRunning = useRef(false);
  const prevSig = useRef("");
  const todaySig = `${todayInfo?.generated_at ?? ""}|${todayInfo?.status ?? ""}|${
    todayInfo?.has_summary ? 1 : 0
  }`;
  useEffect(() => {
    const running = Boolean(status?.running);
    if (wasRunning.current && !running) {
      qc.invalidateQueries({ queryKey: ["news-summary-latest"] });
      qc.invalidateQueries({ queryKey: ["news-summary-history"] });
      qc.invalidateQueries({ queryKey: ["news-summary-date"] });
    }
    wasRunning.current = running;
  }, [status?.running, qc]);
  useEffect(() => {
    if (prevSig.current && prevSig.current !== todaySig) {
      qc.invalidateQueries({ queryKey: ["news-summary-latest"] });
      qc.invalidateQueries({ queryKey: ["news-summary-history"] });
      qc.invalidateQueries({ queryKey: ["news-summary-date"] });
    }
    prevSig.current = todaySig;
  }, [todaySig, qc]);
  // 切换所看日期时恢复当日原始条目的默认折叠态（有总结折叠 / 无总结展开）。
  useEffect(() => {
    setDayItemsOpen(null);
  }, [displayDate]);
  // 外部信号（两源最新卡「最新内容 →」）：展开当日原始条目区。
  useEffect(() => {
    if (expandDayItemsSignal > 0) setDayItemsOpen(true);
  }, [expandDayItemsSignal]);

  async function triggerRun() {
    if (runPending || status?.running) return;
    setRunPending(true);
    setRunNotice(null);
    try {
      // 仅生成每日总结；不触发资讯同步/研究。
      await api("/news/summary/run?force=1", { method: "POST" });
      setRunNotice({
        tone: "ok",
        text: "已开始生成每日总结；状态约每 10 秒刷新，完成后自动刷新最新与历史。",
      });
      qc.invalidateQueries({ queryKey: ["news-summary-status"] });
    } catch (err) {
      const msg = apiErrorMessage(err, "触发每日总结失败");
      if (/409|已在生成|已在跑/.test(msg)) {
        setRunNotice({ tone: "warn", text: "每日总结已在生成中，请稍候（状态自动刷新）。" });
      } else {
        setRunNotice({ tone: "error", text: msg });
      }
      qc.invalidateQueries({ queryKey: ["news-summary-status"] });
    } finally {
      setRunPending(false);
    }
  }

  const isLatestDataDay = Boolean(displayDate && displayDate === latestDataDate);
  const titlePrefix = isLatestDataDay ? "今日总结" : "当日总结";
  const effectiveEnabled = status?.enabled ?? enabled;
  const running = Boolean(status?.running);

  const meta = summary?.meta ?? {};
  const srcMeta = meta.sources ?? {};
  const aiMeta = srcMeta.aihot;
  const trMeta = srcMeta.trendradar;
  const input = summary?.input ?? {};
  const platforms =
    trMeta?.platforms_present ?? input.platforms_present ?? ([] as string[]);
  const aiCount =
    aiMeta?.item_count ?? input.aihot_items ?? activeDay?.counts?.aihot ?? null;
  const trTotal =
    trMeta?.digest_item_count ??
    trMeta?.item_count ??
    input.trendradar_items ??
    activeDay?.counts?.trendradar ??
    null;
  const dayGaps = meta.gaps ?? activeDay?.gaps ?? [];
  const generatedAt = summary?.generated_at ?? summary?.updated_at ?? null;
  const nextAt = nextRun ? fmtNewsDT(nextRun) : null;
  const retryAt = retryNextRun ? fmtNewsDT(retryNextRun) : null;
  const dayMissing = activeDay?.status === "missing";
  const bodyText = summary?.body_md?.trim() ? stripDataCaliber(summary.body_md) : "";
  // 当日原始条目（原「最新内容」并入）：有总结（已生成正文/有稿）默认折叠；无总结（含缺源/缺失日）默认展开。
  const dayItemsDefaultOpen = !loading && !summary && !dateError && !latestQ.isError;
  const dayItemsExpanded = dayItemsOpen ?? dayItemsDefaultOpen;
  // 记录当前受控的展开态：<details> 的 open 由程序变更时浏览器会异步派发 toggle，
  // 若把它当作用户操作写回 dayItemsOpen，会在切换日期加载期间把显式 false 写死，
  // 导致无总结日无法恢复默认展开；仅当 toggle 后的值与当前受控值不同才视为用户操作。
  const dayItemsExpandedRef = useRef(dayItemsExpanded);
  dayItemsExpandedRef.current = dayItemsExpanded;
  const dayItemsTotal = activeDay && activeDay.status !== "missing" ? activeDay.total : null;

  // 状态/时间动态取自 /news/summary/status（回退 health 的 nextRun/retryNextRun）。
  const statusNext = status?.next_run ?? nextRun ?? null;
  const statusRetry = status?.retry_next_run ?? retryNextRun ?? null;
  const nextHM = statusNext ? fmtNewsHM(statusNext) : "—";
  const retryHM = statusRetry ? fmtNewsHM(statusRetry) : "—";
  const watchdogAt = todayInfo?.next_watchdog_at ?? status?.watchdog_next_run ?? null;
  const todayIsDisplay = Boolean(todayInfo && displayDate === todayInfo.date);
  const waitingCode = todayInfo?.waiting_code ?? null;
  const waitingLabel = todayInfo?.waiting_label ?? null;
  const waitingDetail = todayInfo?.waiting_detail ?? null;
  const showWaiting = Boolean(todayInfo && waitingCode && waitingCode !== "done");
  // 已生成总结总天数（v3：total 与 limit 无关；limit=1 仅取轻量计数，不再渲染长条 chips）。
  const historyTotal = historyQ.data?.total ?? (historyQ.data ? historyQ.data.items.length : null);

  return (
    <Panel
      id="intel-summary"
      ariaLabel="每日总结"
      title={
        <span className="font-display text-[17px] leading-6">
          {titlePrefix}（
          <span className="num">{displayDate ?? "—"}</span>）
        </span>
      }
      sub="每日总结基于本地两源输入生成；仅摘要事实与线索，不构成投资建议。"
      action={
        <div className="flex max-w-full flex-wrap items-center justify-end gap-1.5">
          {summary && (
            <>
              <Badge tone={summary.mode === "llm" ? "success" : "warning"} size="sm">
                {summaryModeLabel(summary.mode)}
              </Badge>
              {summary.status && summary.status !== "ok" && (
                <Badge tone={summary.status === "degraded" ? "warning" : "neutral"} size="sm">
                  {summaryStatusLabel(summary.status)}
                </Badge>
              )}
              {generatedAt && (
                <span className="num text-[11px] text-ink-soft">
                  生成 {fmtNewsDT(generatedAt)}
                </span>
              )}
            </>
          )}
          {running && (
            <Badge tone="warning" size="sm">
              生成中
            </Badge>
          )}
          {effectiveEnabled !== false && (
            <button
              type="button"
              onClick={triggerRun}
              disabled={running || runPending}
              data-news-summary-run
              title="立即生成每日总结（仅总结，不触发资讯同步/研究）"
              className="btn btn-outline min-h-11"
            >
              <Icon name="refresh" size={14} />
              {running ? "生成中…" : runPending ? "触发中…" : "立即生成"}
            </button>
          )}
        </div>
      }
    >
      {latestQ.isError && !summary && (
        <CardNotice tone="error">
          每日总结读取失败：{apiErrorMessage(latestQ.error, "请确认后端在线")}。已同步的资讯仍可浏览。
        </CardNotice>
      )}
      {runNotice && (
        <CardNotice tone={runNotice.tone} className="mb-2.5">
          {runNotice.text}
        </CardNotice>
      )}
      {showWaiting && todayInfo && waitingCode && (
        <CardNotice
          tone={WAITING_TONE[waitingCode] ?? "warn"}
          className="mb-2.5"
        >
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span className="font-medium text-ink">
              {todayIsDisplay ? "今日总结" : `今日（${todayInfo.date}）`} ·{" "}
              {waitingLabel ?? waitingCode}
            </span>
            <span className="num text-[11px] text-ink-soft">每 10 秒刷新</span>
          </div>
          {waitingDetail && (
            <p className="mt-0.5 break-words">{waitingDetail}</p>
          )}
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-ink-soft">
            <span>
              下次总结{" "}
              <b className="num text-ink">{nextAt ?? "—"}</b>
            </span>
            {statusRetry && (
              <span>
                重试 <b className="num text-ink">{retryAt ?? "—"}</b>
              </span>
            )}
            {watchdogAt && status?.watchdog_enabled !== false && (
              <span>
                看门狗{" "}
                <b className="num text-ink">{fmtNewsDT(watchdogAt)}</b>
              </span>
            )}
            <span>北京时间</span>
            {MODEL_ISSUE_CODES.has(waitingCode) && (
              <Link to="/settings" className="text-accent hover:underline">
                前往设置配置模型 →
              </Link>
            )}
          </div>
          {todayInfo.last_attempt && (
            <p className="num mt-1 text-[11px] text-ink-soft">
              上次尝试：
              {NEWS_TRIGGER_CN[todayInfo.last_attempt.trigger ?? ""] ??
                todayInfo.last_attempt.trigger ??
                "—"}
              {" · "}
              {todayInfo.last_attempt.status ?? "—"}
              {" · "}
              {fmtNewsDT(todayInfo.last_attempt.started_at)}
            </p>
          )}
        </CardNotice>
      )}
      {dateError && (
        <CardNotice tone="error" className="mb-2.5">
          当日总结读取失败：{apiErrorMessage(dateError, "请确认后端在线")}。
        </CardNotice>
      )}

      {loading && (
        <div className="space-y-2">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-32 w-full" />
        </div>
      )}

      {!loading && summary && (
        <>
          {bodyText ? (
            <NewsMarkdown text={bodyText} stripTitle={false} />
          ) : (
            <p className="border border-dashed border-line px-3 py-4 text-[12px] leading-5 text-ink-soft">
              该总结正文为空（可能为降级稿或生成失败）；请查看下方数据口径与当日资讯。
            </p>
          )}

          <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-panel-line/70 pt-2.5 text-[11px] leading-5 text-ink-soft">
            <span>
              数据口径：AI Hot 官方 <b className="num text-ink">{aiCount ?? "—"}</b> 条
              {aiMeta?.date ? `（${aiMeta.date}）` : ""}
            </span>
            <span>
              世界新闻（newsnow 快照）<b className="num text-ink">{trTotal ?? "—"}</b> 条
              {platforms.length > 0 ? ` · ${platforms.length} 平台` : ""}
            </span>
            {dayGaps.length > 0 ? (
              <span className="text-warning">当日缺口：{missingSourcesText(dayGaps)}</span>
            ) : (
              <span>当日缺口：无</span>
            )}
            <span className={worldGaps.length > 0 ? "text-warning" : ""}>
              历史覆盖缺口：{gapText(worldGaps)}（不补）
            </span>
            <span className="num">
              生成 {fmtNewsDT(generatedAt)}（北京时间）
              {summary.model ? ` · ${summary.model}` : ""}
              {summary.prompt_version ? ` · ${summary.prompt_version}` : ""}
            </span>
            <span>仅基于上述本地输入；不构成投资建议。</span>
          </div>

          {summary.mode === "fallback" && (
            <p className="mt-1 break-words text-[11px] leading-5 text-warning">
              当前为确定性降级稿（仅摘录）；已有模型总结时不会被降级稿覆盖，
              下次重试/看门狗生成成功后会升级为模型稿。
            </p>
          )}
          {meta.notice && (
            <p className="mt-1 break-words text-[11px] leading-5 text-ink-soft">
              提示：{meta.notice}
            </p>
          )}
          {summary.error && (
            <p className="mt-1 break-words text-[11px] leading-5 text-warning">
              生成告警：{summary.error}
            </p>
          )}
        </>
      )}

      {!loading && !summary && !dateError && !latestQ.isError && (
        <div className="rounded-[var(--radius-control)] border border-dashed border-line bg-paper-deep/30 px-3.5 py-3 text-[12px] leading-6 text-ink-soft">
          <p className="font-medium text-ink">
            {dayMissing ? "该日无资讯数据，当日未生成总结" : "当日未生成总结"}
          </p>
          {effectiveEnabled === false ? (
            <p className="mt-1">每日总结已停用（可在设置中启用）。</p>
          ) : todayIsDisplay || isLatestDataDay || !displayDate ? (
            <p className="mt-1">
              每日总结按排期生成：下次{" "}
              <b className="num text-ink">{nextHM}</b>（北京时间）
              {statusRetry ? (
                <>
                  ，重试 <span className="num">{retryHM}</span>
                </>
              ) : null}
              ；自动总结执行双源同日硬规则（AI Hot 与 TrendRadar 均须为总结日数据；
              缺任一源则等待，21:00 仍缺记 missed）；09:00–21:00 看门狗每 10 分钟补跑；
              仅基于本地两源输入。
              {nextAt && <span className="num"> 下次：{nextAt}。</span>}
            </p>
          ) : (
            <p className="mt-1">
              该日尚未生成总结：历史日期由批量补生成工具按“双源同日”（AI Hot 与
              TrendRadar 同日均有数据）补齐；单源日（04-22–07-02）与缺口日
              （10-15、12-03）不生成总结；已有模型总结不被降级稿覆盖。
              {latestSummaryDate && (
                <>
                  {" "}
                  最新有稿日期：<span className="num">{latestSummaryDate}</span>。
                </>
              )}
            </p>
          )}
          {activeDay && activeDay.status !== "missing" && (
            <p className="num mt-1 text-[11px]">
              该日资讯：AI-HOT {activeDay.counts.aihot ?? 0} 条 · 世界新闻{" "}
              {activeDay.counts.trendradar ?? 0} 条
              {activeDay.gaps.length > 0 ? `（${missingSourcesText(activeDay.gaps)}）` : ""}
            </p>
          )}
          {(nextAt || retryAt) && !todayIsDisplay && (
            <p className="num mt-1 text-[11px]">
              下一份：{nextAt ?? "—"}
              {retryAt ? ` · 重试 ${retryAt}` : ""}（北京时间）
            </p>
          )}
        </div>
      )}

      {/* 当日原始条目（Q9 方案 a）：原「最新内容」独立卡并入本卡为可折叠区；
          有总结默认折叠、无总结默认展开；#intel-latest 锚点供两源最新卡「最新内容 →」滚动定位。 */}
      <details
        id="intel-latest"
        data-intel-latest
        data-intel-latest-open={dayItemsExpanded ? "1" : "0"}
        open={dayItemsExpanded}
        onToggle={(e) => {
          const next = e.currentTarget.open;
          // 忽略受控 open 程序变更引发的异步 toggle（与当前渲染值一致），只记录用户操作。
          if (next === dayItemsExpandedRef.current) return;
          setDayItemsOpen(next);
        }}
        className="fold-block mt-3 min-w-0 scroll-mt-20 rounded-[var(--radius-control)] border border-panel-line/70 min-[900px]:scroll-mt-4"
      >
        <summary
          className="flex min-h-12 cursor-pointer flex-wrap items-center justify-between gap-x-3 gap-y-1 bg-paper-deep/30 px-3 py-2"
          aria-label="当日原始条目（可折叠）"
        >
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
            <span className="text-[13.5px] font-medium leading-6">当日原始条目</span>
            <span className="num text-[11px] leading-4 text-ink-soft">
              {displayDate ? `${displayDate}（周${weekdayCn(displayDate)}）` : "—"}
              {isLatestDataDay ? " · 最新数据日" : ""}
              {" · "}
              {dayItemsTotal != null ? `当日共 ${dayItemsTotal} 条 · ` : ""}
              最多展示 {DAY_ITEMS_LIMIT} 条 · 合并 / AI-HOT / 世界新闻
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-2 text-[11px] text-ink-soft">
            <span>{dayItemsExpanded ? "收起" : "展开"}</span>
            <Icon name="chevron-down" size={13} className="fold-chevron" />
          </span>
        </summary>
        <div className="border-t border-panel-line/70 px-3 py-3">
          <IntelLatestPanel
            date={displayDate}
            activeDay={activeDay}
            source={source}
            onSourceChange={onSourceChange ?? noop}
            onOpenItem={onOpenItem ?? noop}
            onViewAll={onViewAll ?? noop}
          />
        </div>
      </details>

      {/* 历史总结计数（Q7）：长条历史 chips 已移除；日期选择统一走顶部日期条 + 年/月/日滚轮。 */}
      <div
        className="mt-3 border-t border-panel-line/70 pt-2.5"
        data-news-summary-history-count={historyTotal ?? ""}
      >
        <p className="text-[11px] leading-5 text-ink-soft">
          历史总结（按日，只读）· 已生成{" "}
          <b className="num text-ink">
            {historyTotal == null ? (historyQ.isLoading ? "…" : "—") : historyTotal}
          </b>{" "}
          天
          {!historyQ.isLoading && historyQ.isError && (
            <span className="text-warning">（历史总结计数读取失败）</span>
          )}
          ；日期选择统一用页面顶部日期条（年/月/日滚轮）；历史日期由批量补生成按“双源同日”补齐，
          单源日（04-22–07-02）与缺口日（10-15、12-03）不生成（该日无总结时显示“尚未生成”）；
          已有模型总结不被降级稿覆盖。
        </p>
      </div>
    </Panel>
  );
}
