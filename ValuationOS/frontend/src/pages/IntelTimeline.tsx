import { useEffect, useMemo, useRef } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Skeleton } from "../components/Skeleton";
import { EmptyState } from "../components/EmptyState";
import { CardNotice } from "../components/settings/SettingsCard";
import { NewsSourceBadge, SafeExtLink } from "../components/news/NewsCommon";
import { IntelTabs } from "../components/news/IntelTabs";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { Panel } from "../components/ui/Panel";
import { Segmented } from "../components/ui/Segmented";
import { api, apiErrorMessage } from "../lib/api";
import {
  digestHref,
  fmtNewsHM,
  isHttpUrl,
  weekdayCn,
  type TimelineEntities,
  type TimelineEvent,
  type TimelineEvents,
  type TimelineStatus,
} from "../lib/news";

/**
 * 重大事件时间线（PM 6B）：AI 重点主体重大事件合集。
 * - 顶部只读状态条：GET /api/news/timeline/status（今日是否已自动更新/待更新/构建中/失败原因；
 *   运行/待更新/等总结时约 20s 轮询，其余 120s；状态转为 done 时刷新主体与事件列表；只读无按钮/POST）；
 * - 主体 chips（含「全部主体」）→ GET /api/news/timeline/entities；
 * - 重要度开关：默认 min_importance=3（重要事件），可切到「全部事件」（min_importance=0）；
 * - 事件按日期倒序分组；每条含类型 / 重要度 / 来源 / 日期，可打开对应日报（站内阅读）与原文外链；
 * - URL 参数：entity=<key|all>、min_importance=0（缺省=默认阈值）；无事件时显示友好空态，不判为错误。
 */

const PAGE_SIZE = 100;
const ALL_ENTITY = "all";
const TIMELINE_POLL_ACTIVE_MS = 20_000;
const TIMELINE_POLL_IDLE_MS = 120_000;
const TIMELINE_ACTIVE_STATES = new Set(["running", "pending", "waiting_summary"]);
const TIMELINE_WINDOW_TEXT = "自动更新窗口 09:00–21:00（窗口外不自动构建）";

type ImportanceScope = "important" | "all";

type TimelineStatusView = {
  tone: BadgeTone;
  label: string;
  text: string;
  extra?: string;
};

function trimStatusError(text?: string | null, max = 120): string {
  const t = (text ?? "").replace(/\s+/g, " ").trim();
  if (!t) return "未提供错误详情（见服务日志）";
  return t.length > max ? `${t.slice(0, max)}…` : t;
}

/** 状态枚举 → 状态条文案（未知 state 柔和兜底，不报错）。 */
function timelineStatusView(st: TimelineStatus): TimelineStatusView {
  const processed = st.entities_done?.length ?? 0;
  const pending = st.entities_pending?.length ?? 0;
  const failed = st.entities_failed?.length ?? 0;
  const watchdogAt = st.next_watchdog_run ? fmtNewsHM(st.next_watchdog_run) : null;
  switch (st.state) {
    case "done":
      return {
        tone: "success",
        label: "已自动更新",
        text: `今日时间线（${st.day}）已自动更新 · ${st.events_today} 条事件${
          st.last_built_at ? ` · ${fmtNewsHM(st.last_built_at)} 更新` : ""
        }`,
        extra: watchdogAt
          ? `看门狗 09:00–21:00 每 10 分钟巡检；下次 ${watchdogAt}（只读状态，自动构建失败会重试）。`
          : "看门狗 09:00–21:00 每 10 分钟巡检（只读状态）。",
      };
    case "pending":
      return {
        tone: "warning",
        label: "待更新",
        text: "今日时间线待更新（每日总结完成后自动构建，看门狗每 10 分钟巡检）",
        extra: pending > 0 ? `待建主体 ${pending} 个（每主体 1 批，约数分钟）。` : undefined,
      };
    case "running":
      return {
        tone: "warning",
        label: "构建中",
        text: `今日时间线构建中…（已处理 ${processed}/${processed + pending} 个主体）`,
        extra: "构建完成后自动刷新主体计数与事件列表。",
      };
    case "waiting_summary":
      return {
        tone: "neutral",
        label: "等待每日总结",
        text: "今日总结完成后自动更新时间线",
        extra: watchdogAt
          ? `看门狗 09:00–21:00 每 10 分钟巡检；下次 ${watchdogAt}。`
          : "看门狗 09:00–21:00 每 10 分钟巡检。",
      };
    case "failed":
      return {
        tone: "danger",
        label: "构建失败",
        text: `今日时间线构建失败：${trimStatusError(st.last_error)}`,
        extra: `失败主体 ${failed} 个；看门狗每 10 分钟自动重试失败主体，21:00 截止。`,
      };
    case "no_candidates":
      return {
        tone: "neutral",
        label: "无候选",
        text: "今日暂无可归入时间线的事件",
      };
    case "disabled":
      return {
        tone: "neutral",
        label: "未启用",
        text: "时间线自动更新未启用（随每日总结开关）",
      };
    case "before_window":
    case "after_window":
      return { tone: "neutral", label: "窗口外", text: TIMELINE_WINDOW_TEXT };
    default:
      return {
        tone: "neutral",
        label: "状态未知",
        text: `今日时间线状态：${st.state || "未知"}（不影响下方时间线浏览）`,
      };
  }
}

function TimelineCard({ ev, showEntity }: { ev: TimelineEvent; showEntity: boolean }) {
  const href = digestHref(ev.source, ev.source_date || ev.date);
  const high = ev.importance >= 4;
  return (
    <li
      data-timeline-event={ev.id}
      data-importance={ev.importance}
      data-event-type={ev.event_type}
      className={`min-w-0 rounded-[var(--radius-control)] border px-3 py-2.5 ${
        high ? "border-accent/40 bg-accent/5" : "border-line/80 bg-paper-deep/20"
      }`}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge
          tone={high ? "accent" : "neutral"}
          size="sm"
          title={`重要度 ${ev.importance}/5（≥4 以强调色标出）`}
        >
          重要度 <span className="num">{ev.importance}</span>
        </Badge>
        <Badge tone="outline" size="sm" title="事件类型">
          {ev.event_type_label}
        </Badge>
        {showEntity && (
          <Badge tone="neutral" size="sm" title={`主体：${ev.display_name}`}>
            {ev.display_name}
          </Badge>
        )}
        <NewsSourceBadge source={ev.source} />
        <span className="num ml-auto text-[11px] text-ink-soft" title="证据条目来源日期">
          {ev.source_date || ev.date}
        </span>
      </div>
      <h3 className="mt-1.5 break-words text-[13.5px] font-medium leading-6">
        <Link to={href} className="transition-colors hover:text-accent" title="打开对应日报（站内阅读）">
          {ev.title}
        </Link>
      </h3>
      {ev.summary && (
        <p className="mt-1 whitespace-pre-line break-words text-[12px] leading-5 text-ink-soft">
          {ev.summary}
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link
          to={href}
          className="inline-flex min-h-11 items-center gap-1 text-[11.5px] text-accent hover:underline"
          title={`打开 ${ev.source_date || ev.date} 的对应日报（站内阅读）`}
        >
          <Icon name="news" size={13} />
          查看当日日报
        </Link>
        {isHttpUrl(ev.url) && <SafeExtLink url={ev.url} className="min-h-11 text-[11.5px]" />}
      </div>
    </li>
  );
}

export default function IntelTimeline() {
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();

  const entityParam = (params.get("entity") ?? "").trim();
  const allEvents = params.get("min_importance") === "0";

  // 今日时间线自动更新状态（只读 GET；运行/待更新/等待总结时约 20s 轮询，其余 120s）。
  const statusQuery = useQuery({
    queryKey: ["news-timeline-status"],
    queryFn: () => api<TimelineStatus>("/news/timeline/status"),
    retry: 0,
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state && TIMELINE_ACTIVE_STATES.has(state)
        ? TIMELINE_POLL_ACTIVE_MS
        : TIMELINE_POLL_IDLE_MS;
    },
  });
  const timelineStatus = statusQuery.data ?? null;
  const statusView = timelineStatus ? timelineStatusView(timelineStatus) : null;
  const timelineState = timelineStatus?.state ?? (statusQuery.isError ? "unavailable" : "loading");

  // 状态由非 done 变为 done（如 running→done）时，自动刷新主体计数与事件列表。
  const prevTimelineState = useRef<string | null>(null);
  useEffect(() => {
    const cur = timelineStatus?.state ?? null;
    const prev = prevTimelineState.current;
    if (cur === "done" && prev && prev !== "done") {
      qc.invalidateQueries({ queryKey: ["news-timeline-entities"] });
      qc.invalidateQueries({ queryKey: ["news-timeline-events"] });
    }
    prevTimelineState.current = cur;
  }, [timelineStatus?.state, qc]);

  const entitiesQuery = useQuery({
    queryKey: ["news-timeline-entities"],
    queryFn: () => api<TimelineEntities>("/news/timeline/entities"),
    retry: 0,
    staleTime: 60_000,
  });

  const entities = entitiesQuery.data?.entities ?? [];
  const threshold = entitiesQuery.data?.min_display_importance ?? 3;
  const minImportance = allEvents ? 0 : threshold;
  const entityKeys = useMemo(() => entities.map((e) => e.key), [entities]);

  // 默认主体：URL 指定且有效 → 用它；否则首个已有事件的主体；都无事件时取词表首个（OpenAI）。
  const autoKey = useMemo(() => {
    const withEvents = entities.find((e) => e.event_count > 0);
    return (withEvents ?? entities[0])?.key ?? "";
  }, [entities]);
  const selectedKey =
    entityParam === ALL_ENTITY ? ALL_ENTITY : entityKeys.includes(entityParam) ? entityParam : autoKey;
  const selectedEntity =
    selectedKey === ALL_ENTITY ? null : (entities.find((e) => e.key === selectedKey) ?? null);
  const knownEvents = useMemo(
    () => entities.reduce((sum, e) => sum + (e.event_count || 0), 0),
    [entities],
  );

  const eventsQuery = useInfiniteQuery({
    queryKey: ["news-timeline-events", selectedKey, minImportance],
    queryFn: ({ pageParam }) => {
      const fp = new URLSearchParams();
      if (selectedKey && selectedKey !== ALL_ENTITY) fp.set("entity", selectedKey);
      fp.set("min_importance", String(minImportance));
      fp.set("limit", String(PAGE_SIZE));
      fp.set("offset", String(pageParam));
      return api<TimelineEvents>(`/news/timeline/events?${fp.toString()}`);
    },
    initialPageParam: 0,
    getNextPageParam: (last) => {
      const nextOffset = (last.offset ?? 0) + last.events.length;
      return last.events.length > 0 && nextOffset < last.total ? nextOffset : undefined;
    },
    enabled: entitiesQuery.isSuccess,
    retry: 0,
  });

  const events = eventsQuery.data?.pages.flatMap((p) => p.events) ?? [];
  const total = eventsQuery.data?.pages[0]?.total ?? 0;
  const unknownEntity = eventsQuery.data?.pages[0]?.unknown_entity ?? false;

  // 按日期倒序分组（接口已按 date DESC, importance DESC, id DESC 排序）。
  const groups = useMemo(() => {
    const out: Array<{ date: string; events: TimelineEvent[] }> = [];
    for (const ev of events) {
      const last = out[out.length - 1];
      if (last && last.date === ev.date) last.events.push(ev);
      else out.push({ date: ev.date, events: [ev] });
    }
    return out;
  }, [events]);

  function chooseEntity(key: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("entity", key);
        return next;
      },
      { replace: true },
    );
  }

  function setAllEvents(all: boolean) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (all) next.set("min_importance", "0");
        else next.delete("min_importance");
        return next;
      },
      { replace: true },
    );
  }

  const scopeLabel = selectedKey === ALL_ENTITY ? "全部启用主体" : (selectedEntity?.display_name ?? "—");
  const aliasText = selectedEntity?.aliases?.length
    ? `别名：${selectedEntity.aliases.slice(0, 5).join("、")}${selectedEntity.aliases.length > 5 ? " 等" : ""}`
    : "";
  const globalEmpty = entitiesQuery.isSuccess && knownEvents === 0;
  const loading = entitiesQuery.isLoading || eventsQuery.isLoading;

  return (
    <div data-intel-timeline>
      <PageHeader
        seal="讯"
        title="重大事件时间线"
        sub="AI 重点主体重大事件合集 · 模型 / 产品 / 融资 / 监管 / 财报等 · 按日报日期倒序 · 每条事件附来源与证据条目"
        right={
          <div className="text-right text-[11px] leading-5 text-ink-soft">
            <div>
              启用主体 <span className="num">{entitiesQuery.data ? entities.length : "—"}</span> 个
            </div>
            <div>
              当前列表 <span className="num">{eventsQuery.data ? total : "—"}</span> 条事件
            </div>
            <div>
              默认仅重要度 ≥ <span className="num">{threshold}</span>
            </div>
          </div>
        }
      />
      <IntelTabs />

      <div className="space-y-5">
        {/* ---- 今日时间线自动更新状态条（只读；轮询 /news/timeline/status；无按钮/POST） ---- */}
        <section
          data-timeline-status
          data-timeline-status-state={timelineState}
          aria-label="今日时间线自动更新状态"
          className="min-w-0 rounded-[var(--radius-panel)] border border-line/80 bg-panel px-3.5 py-2.5 shadow-panel"
        >
          {statusView && timelineStatus ? (
            <>
              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[12px] leading-5">
                <Badge tone={statusView.tone} size="sm">
                  {statusView.label}
                </Badge>
                <span className="min-w-0 break-words">{statusView.text}</span>
              </div>
              {statusView.extra && (
                <p className="mt-1 text-[11px] leading-5 text-ink-soft">{statusView.extra}</p>
              )}
            </>
          ) : statusQuery.isError ? (
            <p className="text-[11px] leading-5 text-ink-soft">
              时间线自动更新状态暂不可用（不影响下方时间线浏览）。
            </p>
          ) : (
            <p className="text-[11px] leading-5 text-ink-soft">时间线自动更新状态读取中…</p>
          )}
        </section>

        {/* ---- 主体切换 + 重要度开关 ---- */}
        <Panel
          ariaLabel="时间线筛选"
          title="主体与重要度"
          sub={
            selectedKey === ALL_ENTITY
              ? "全部启用主体 · 按日期倒序"
              : `${scopeLabel}${aliasText ? ` · ${aliasText}` : ""}`
          }
          action={
            <Segmented<ImportanceScope>
              ariaLabel="重要度筛选"
              optionDataAttr="timeline-importance"
              options={[
                {
                  id: "important",
                  label: `重要事件（≥${threshold}）`,
                  title: `仅展示重要度 ≥ ${threshold} 的事件（默认）`,
                },
                { id: "all", label: "全部事件", title: "展示全部重要度的事件（min_importance=0）" },
              ]}
              value={allEvents ? "all" : "important"}
              onChange={(v) => setAllEvents(v === "all")}
              className="w-[232px] max-w-full"
            />
          }
        >
          {entitiesQuery.isLoading && <Skeleton className="h-11 w-full" />}
          {entitiesQuery.isError && (
            <CardNotice tone="error">
              主体词表读取失败：{apiErrorMessage(entitiesQuery.error, "请确认后端在线")}。
              <button
                type="button"
                onClick={() => void entitiesQuery.refetch()}
                data-timeline-retry="entities"
                className="btn btn-outline ml-2 min-h-9"
              >
                重试
              </button>
            </CardNotice>
          )}
          {entitiesQuery.isSuccess && (
            <>
              <div
                className="flex min-w-0 gap-1.5 overflow-x-auto pb-1"
                role="group"
                aria-label="主体切换"
                data-timeline-entities
              >
                <button
                  type="button"
                  data-timeline-entity={ALL_ENTITY}
                  aria-pressed={selectedKey === ALL_ENTITY}
                  onClick={() => chooseEntity(ALL_ENTITY)}
                  className="chip min-h-11 shrink-0 px-3 text-[12px]"
                  title="查看全部启用主体的事件"
                >
                  全部主体
                </button>
                {entities.map((e) => (
                  <button
                    key={e.key}
                    type="button"
                    data-timeline-entity={e.key}
                    aria-pressed={selectedKey === e.key}
                    onClick={() => chooseEntity(e.key)}
                    className="chip min-h-11 shrink-0 px-3 text-[12px]"
                    title={`${e.display_name}${e.aliases?.length ? ` · 别名：${e.aliases.join("、")}` : ""}`}
                  >
                    {e.display_name}
                    {e.event_count > 0 && <span className="num chip-count">{e.event_count}</span>}
                  </button>
                ))}
              </div>
              <p className="mt-1.5 text-[11px] leading-5 text-ink-soft" data-timeline-entity-meta>
                {selectedKey === ALL_ENTITY
                  ? `全部启用主体 · 已抽取事件 ${knownEvents} 条（含各重要度）。`
                  : selectedEntity
                    ? `${selectedEntity.display_name}：已抽取事件 ${selectedEntity.event_count} 条 · 最新事件日 ${selectedEntity.latest_date ?? "—"}。`
                    : "请选择主体。"}
                {entities.length === 0 ? "当前没有启用的主体。" : ""}
              </p>
            </>
          )}
        </Panel>

        {/* ---- 事件时间线 ---- */}
        <Panel
          ariaLabel="重大事件列表"
          title="事件时间线"
          sub={`${scopeLabel} · 按日期倒序${allEvents ? " · 全部重要度" : ` · 仅重要度 ≥ ${threshold}`}`}
          action={
            <span className="num text-[11px] text-ink-soft" data-timeline-count>
              已显示 {events.length} / 共 {eventsQuery.data ? total : "—"} 条
            </span>
          }
        >
          {loading && (
            <div className="space-y-2">
              {[...Array(5)].map((_, i) => (
                <Skeleton key={i} className="h-20 w-full" />
              ))}
            </div>
          )}

          {entitiesQuery.isError && (
            <p className="text-[12px] leading-5 text-ink-soft">主体词表读取失败，无法加载时间线；请在上方重试。</p>
          )}

          {eventsQuery.isError && (
            <CardNotice tone="error">
              时间线读取失败：{apiErrorMessage(eventsQuery.error, "请确认后端在线")}。
              <button
                type="button"
                onClick={() => void eventsQuery.refetch()}
                data-timeline-retry="events"
                className="btn btn-outline ml-2 min-h-9"
              >
                重试
              </button>
            </CardNotice>
          )}

          {eventsQuery.isSuccess && events.length === 0 && (
            <EmptyState
              icon="activity"
              title={
                unknownEntity
                  ? "未知主体"
                  : globalEmpty
                    ? "尚未生成时间线事件"
                    : allEvents
                      ? "该主体暂无事件"
                      : `暂无重要度 ≥ ${threshold} 的事件`
              }
              hint={
                unknownEntity
                  ? "该主体不在时间线词表中，请从上方主体 chips 重新选择。"
                  : globalEmpty
                    ? "时间线事件由本地模型基于每日情报抽取（每日总结完成后由看门狗自动增量当日事件），当前尚未生成或尚未产出。生成后会按日期在此展示；不影响情报台与每日总结的浏览。"
                    : allEvents
                      ? "该主体暂无已抽取的事件，可切换其他主体或「全部主体」查看。"
                      : `「${scopeLabel}」暂无重要度 ≥ ${threshold} 的事件；可切换「全部事件」查看已抽取事件，或选择其他主体。`
              }
              action={
                !unknownEntity && !globalEmpty && !allEvents ? (
                  <button
                    type="button"
                    onClick={() => setAllEvents(true)}
                    data-timeline-show-all
                    className="btn btn-outline min-h-11"
                  >
                    查看全部事件
                  </button>
                ) : undefined
              }
            />
          )}

          {eventsQuery.isSuccess && events.length > 0 && (
            <>
              <ol className="space-y-4" data-timeline-list>
                {groups.map((g) => (
                  <li key={g.date} data-timeline-date={g.date}>
                    <div className="mb-2 flex items-center gap-2">
                      <span className="num text-[12.5px] font-medium">{g.date}</span>
                      <span className="text-[11px] text-ink-soft">周{weekdayCn(g.date)}</span>
                      <span aria-hidden className="h-px min-w-4 flex-1 bg-line/70" />
                      <span className="num text-[11px] text-ink-soft">{g.events.length} 条</span>
                    </div>
                    <ul className="space-y-2">
                      {g.events.map((ev) => (
                        <TimelineCard key={ev.id} ev={ev} showEntity={selectedKey === ALL_ENTITY} />
                      ))}
                    </ul>
                  </li>
                ))}
              </ol>
              <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
                {eventsQuery.hasNextPage ? (
                  <button
                    type="button"
                    onClick={() => void eventsQuery.fetchNextPage()}
                    disabled={eventsQuery.isFetchingNextPage}
                    data-timeline-load-more
                    className="btn btn-outline min-h-11"
                  >
                    {eventsQuery.isFetchingNextPage
                      ? "加载中…"
                      : `加载更多（剩余 ${Math.max(total - events.length, 0)} 条）`}
                  </button>
                ) : (
                  <span className="text-[11px] text-ink-soft">已显示全部 {total} 条</span>
                )}
              </div>
            </>
          )}
        </Panel>

        <p className="text-[11px] leading-5 text-ink-soft">
          时间线事件由本地模型从已采集的 AI Hot / TrendRadar 条目中抽取，日期使用日报 /
          快照日期（不伪造精确时刻）；每日总结完成后由看门狗（09:00–21:00 每 10 分钟）自动增量当日事件，
          失败主体下一轮自动重试；每条事件附来源与证据条目，点击可打开对应日报的站内阅读。
          内容仅供个人学习，不构成投资建议。
        </p>
      </div>
    </div>
  );
}
