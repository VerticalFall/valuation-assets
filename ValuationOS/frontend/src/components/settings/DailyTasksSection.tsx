import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  api,
  apiErrorMessage,
  type AppSettings,
  type ScheduleTask,
} from "../../lib/api";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { Field, INPUT_CLS } from "./Field";
import { healthFreshCount, type NewsHealth } from "../../lib/news";

type TaskKey = "leek" | "national" | "dividend" | "news" | "banks";
type Draft = { enabled: boolean; time: string; retry_time: string };

type RunBrief = {
  trigger?: string | null;
  status?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
};

type LeekSched = {
  scheduler_running?: boolean;
  running?: boolean;
  last_auto_run?: RunBrief | null;
  last_manual_run?: RunBrief | null;
  last_report?: { date?: string | null; status?: string | null } | null;
  retry_pending?: boolean;
  retry_at?: string | null;
};

type NtReadiness = {
  available?: boolean;
  status?: string | null;
  ready?: boolean;
  reason?: string | null;
  target_date?: string | null;
  latest_share_date?: string | null;
  probe_at?: string | null;
  probe_times?: string[];
};

type NtStatusT = {
  scheduler_running?: boolean;
  running?: boolean;
  stale?: boolean | null;
  next_run?: string | null;
  retry_next_run?: string | null;
  readiness_next_run?: string | null;
  readiness?: NtReadiness | null;
  last_run?: (RunBrief & { share_date?: string | null; price_date?: string | null }) | null;
  latest?: { share_date?: string | null; price_date?: string | null; stale?: boolean | null } | null;
};

type DivStatusT = {
  scheduler_running?: boolean;
  running?: boolean;
  stale?: boolean | null;
  latest_asof?: string | null;
  last_run?: RunBrief | null;
};

type BankStatusT = {
  running?: boolean;
  schedule?: {
    enabled?: boolean;
    scheduler_running?: boolean;
    next_run?: string | null;
    today_done?: boolean;
  } | null;
  last_run?: (RunBrief & { error?: string | null }) | null;
};

const TASK_META: Record<
  TaskKey,
  { title: string; desc: string; to: string; linkLabel: string }
> = {
  leek: {
    title: "韭菜指数",
    desc: "每交易日情绪复盘 · 五温度计 · 早版 + 多档重试",
    to: "/leek",
    linkLabel: "查看韭菜指数 →",
  },
  national: {
    title: "国家队 ETF 监测",
    desc: "ETF 份额与净申购追踪 · 21:30/22:30 + 就绪探测",
    to: "/national-team",
    linkLabel: "查看国家队 →",
  },
  dividend: {
    title: "红利数据刷新",
    desc: "指数估值/权重/ETF 快照 · 19:30/20:30 + 22:45 终版",
    to: "/dividend",
    linkLabel: "查看红利专区 →",
  },
  news: {
    title: "资讯同步",
    desc: "AI Hot + TrendRadar 快照 · 晨间采集 + 下午刷新 + 每日总结（看门狗补跑）· 时间线随总结自动增量",
    to: "/intel",
    linkLabel: "查看情报台 →",
  },
  banks: {
    title: "银行估值",
    desc: "工作日 16:15 自动刷新行情，默认开启、可关；财报指标按报告期/手动刷新；失败/缺失标 stale",
    to: "/banks",
    linkLabel: "查看银行估值 →",
  },
};

const ENV_BY_FIELD: Record<TaskKey, Partial<Record<keyof Draft, string>>> = {
  leek: {},
  national: {
    enabled: "NATIONAL_TEAM_ENABLED",
    time: "NATIONAL_TEAM_CRON",
    retry_time: "NATIONAL_TEAM_RETRY_CRON",
  },
  dividend: {},
  news: {},
  banks: {},
};

const RUN_STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  degraded: "降级完成",
  failed: "失败",
  canceled: "已取消",
  running: "运行中",
  partial: "部分完成",
};

const TRIGGER_CN: Record<string, string> = {
  auto: "自动",
  manual: "手动",
  retry: "自动重试",
  catch_up: "启动补跑",
};

function fmtDT(iso?: string | null): string {
  return iso ? iso.replace("T", " ").slice(0, 16) : "—";
}

function runText(run?: RunBrief | null): string {
  if (!run) return "无记录";
  return `${fmtDT(run.finished_at ?? run.started_at)} · ${
    RUN_STATUS_CN[run.status ?? ""] ?? run.status ?? "状态未知"
  }${run.trigger ? `（${TRIGGER_CN[run.trigger] ?? run.trigger}）` : ""}`;
}

/** 从 api() 抛出的错误中提取 detail.errors（字段级校验错误）。 */
function parseFieldErrors(err: unknown): Record<string, string> {
  const raw = err instanceof Error ? err.message : String(err ?? "");
  const m = raw.match(/^API \d+: ([\s\S]*)$/);
  if (!m) return {};
  try {
    const data = JSON.parse(m[1]) as {
      detail?: { errors?: Record<string, string> };
    };
    const e = data?.detail?.errors;
    if (e && typeof e === "object") return e;
  } catch {
    /* 非 JSON 错误体 */
  }
  return {};
}

function draftFrom(task: ScheduleTask): Draft {
  return {
    enabled: !!task.enabled,
    time: task.time ?? "",
    retry_time: task.retry_time ?? "",
  };
}

function ScheduleTaskCard({
  taskKey,
  task,
  runInfo,
  extras,
  schedulerRunning,
  running,
}: {
  taskKey: TaskKey;
  task: ScheduleTask;
  runInfo: React.ReactNode;
  extras?: React.ReactNode;
  schedulerRunning?: boolean;
  running?: boolean;
}) {
  const qc = useQueryClient();
  const meta = TASK_META[taskKey];
  const [draft, setDraft] = useState<Draft>(() => draftFrom(task));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [generalError, setGeneralError] = useState<string | null>(null);

  useEffect(() => {
    if (!dirty && !saving) setDraft(draftFrom(task));
  }, [task, dirty, saving]);

  const editableFields = task.editable_fields ?? ["enabled", "time", "retry_time"];
  const fieldEditable = (field: keyof Draft): boolean => {
    if (task.editable === false) return false;
    if (field === "retry_time" && taskKey === "leek") return false;
    return editableFields.includes(field);
  };

  const envFor = (field: keyof Draft): string | undefined => ENV_BY_FIELD[taskKey][field];

  function update(patch: Partial<Draft>) {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
    setSavedMsg(null);
    setErrors({});
    setGeneralError(null);
  }

  async function save() {
    setSaving(true);
    setSavedMsg(null);
    setErrors({});
    setGeneralError(null);
    const body: Record<string, unknown> = {};
    if (fieldEditable("enabled")) body.enabled = draft.enabled;
    if (fieldEditable("time")) body.time = draft.time;
    if (taskKey !== "leek" && fieldEditable("retry_time")) body.retry_time = draft.retry_time;
    try {
      const res = await api<AppSettings>("/settings", {
        method: "PUT",
        body: JSON.stringify({ schedules: { [taskKey]: body } }),
      });
      qc.setQueryData(["settings"], res);
      qc.invalidateQueries({ queryKey: ["settings"] });
      if (taskKey === "banks") {
        qc.invalidateQueries({ queryKey: ["bank-settings-status"] });
        qc.invalidateQueries({ queryKey: ["bank-refresh-status"] });
        qc.invalidateQueries({ queryKey: ["bank-overview"] });
      }
      setDirty(false);
      setSavedMsg("已保存并热应用，无需重启");
    } catch (err) {
      const fieldErrors = parseFieldErrors(err);
      const prefix = `schedules.${taskKey}.`;
      const relevant: Record<string, string> = {};
      for (const [k, v] of Object.entries(fieldErrors)) {
        if (k.startsWith(prefix)) relevant[k.slice(prefix.length)] = v;
      }
      setErrors(relevant);
      if (Object.keys(relevant).length === 0) {
        setGeneralError(apiErrorMessage(err, "保存失败"));
      }
    } finally {
      setSaving(false);
    }
  }

  const mainRuns = task.next_runs ?? [];
  const retryRuns = task.retry_next_runs ?? [];
  const retryTimes = task.retry_times ?? [];
  const retryWindow = task.retry_window_end ?? null;
  const disabled = !dirty || saving || task.editable === false;

  return (
    <div
      className="min-w-0 border border-line bg-card/40 p-4"
      data-schedule-task={taskKey}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-display text-[15px]">{meta.title}</h3>
          <p className="mt-0.5 text-[11px] text-ink-soft">{meta.desc}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span
            className={`border px-1.5 py-0.5 ${
              task.enabled
                ? "border-bear/50 bg-bear/5 text-bear"
                : "border-line text-ink-soft"
            }`}
          >
            {task.enabled ? "已启用" : "已停用"}
          </span>
          {schedulerRunning != null && (
            <span className={`border px-1.5 py-0.5 ${schedulerRunning ? "border-line text-ink-soft" : "border-gold/60 bg-note text-gold"}`}>
              {schedulerRunning ? "调度器在线" : "调度器未在线"}
            </span>
          )}
          {running && (
            <span className="border border-gold/60 bg-note px-1.5 py-0.5 text-gold">运行中</span>
          )}
          {task.env_overridden && (
            <span
              className="border border-gold/60 bg-note px-1.5 py-0.5 text-gold"
              title={task.env_overrides?.join("、")}
            >
              环境变量覆盖：{task.env_overrides?.join("、") ?? "—"}
            </span>
          )}
          <Link to={meta.to} className="px-1 text-accent hover:underline">
            {meta.linkLabel}
          </Link>
        </div>
      </div>

      <div className="mt-3 grid gap-3 min-[520px]:grid-cols-3">
        <Field label="自动运行" hint="工作日执行；保存后热应用。">
          <label className="flex min-h-10 items-center gap-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.enabled}
              disabled={!fieldEditable("enabled")}
              onChange={(e) => update({ enabled: e.target.checked })}
              data-schedule-field="enabled"
              className="h-4 w-4 accent-[var(--color-accent)]"
            />
            {draft.enabled ? "启用" : "停用"}
          </label>
          {!fieldEditable("enabled") && envFor("enabled") && (
            <p className="text-[11px] text-gold">被环境变量 {envFor("enabled")} 覆盖（只读）</p>
          )}
        </Field>

        <Field
          label="主跑时间"
          error={errors.time}
          hint={
            taskKey === "banks"
              ? "固定 16:15 · 工作日（只读，不可修改）"
              : !fieldEditable("time") && envFor("time")
                ? `被环境变量 ${envFor("time")} 覆盖（只读）`
                : "HH:MM · Asia/Shanghai"
          }
        >
          <input
            type="time"
            value={draft.time}
            disabled={!fieldEditable("time")}
            onChange={(e) => update({ time: e.target.value })}
            data-schedule-field="time"
            className={`${INPUT_CLS} max-w-[170px]`}
          />
        </Field>

        <Field
          label={
            taskKey === "leek"
              ? "重试（自动）"
              : taskKey === "banks"
                ? "重试时间（不适用）"
                : "重试时间"
          }
          error={errors.retry_time}
          hint={
            taskKey === "leek"
              ? `早版主跑后关键数据缺失自动重试 ${retryTimes.join(" / ") || "—"}，${
                  retryWindow ?? "—"
                } 截止；质量达标即停，不可单独设置。`
              : taskKey === "banks"
                ? "银行刷新无单独重试时间（只读）"
                : !fieldEditable("retry_time") && envFor("retry_time")
                  ? `被环境变量 ${envFor("retry_time")} 覆盖（只读）`
                  : "HH:MM · 必须晚于主跑时间"
          }
        >
          <input
            type="time"
            value={taskKey === "leek" ? retryTimes[0] ?? task.retry_time ?? "" : draft.retry_time}
            disabled={taskKey === "leek" || !fieldEditable("retry_time")}
            onChange={(e) => update({ retry_time: e.target.value })}
            data-schedule-field="retry_time"
            className={`${INPUT_CLS} max-w-[170px]`}
          />
        </Field>
      </div>

      {extras && (
        <div
          className="mt-3 rounded-[var(--radius-control)] border border-line/60 bg-paper-deep/30 px-2.5 py-2 text-[11px] leading-5 text-ink-soft"
          data-schedule-extras={taskKey}
        >
          {extras}
        </div>
      )}

      <div className="mt-3 grid gap-3 min-[640px]:grid-cols-2">
        <div className="min-w-0 border-t border-line/60 pt-2">
          <div className="flex flex-wrap items-baseline justify-between gap-1 text-[11px] text-ink-soft">
            <span>cron（只读）</span>
            <span className="num">{task.cron ?? "—"}</span>
          </div>
          <div className="mt-1.5 text-[11px] leading-5">
            <div className="text-ink-soft">下次主跑</div>
            {!task.enabled || mainRuns.length === 0 ? (
              <div className="text-ink-soft">未启用 / 无计划</div>
            ) : (
              <ol className="num space-y-0.5">
                {mainRuns.slice(0, 3).map((t) => (
                  <li key={t}>{fmtDT(t)}</li>
                ))}
              </ol>
            )}
          </div>
        </div>
        <div className="min-w-0 border-t border-line/60 pt-2">
          <div className="flex flex-wrap items-baseline justify-between gap-1 text-[11px] text-ink-soft">
            <span>重试 cron（只读）</span>
            <span className="num">{taskKey === "leek" ? "主跑内触发" : task.retry_cron ?? "—"}</span>
          </div>
          <div className="mt-1.5 text-[11px] leading-5">
            <div className="text-ink-soft">未来三次重试</div>
            {taskKey === "leek" ? (
              <div className="num text-ink-soft">
                {retryTimes.join(" / ") || "主跑内触发"}
                {retryWindow ? ` · ${retryWindow} 截止` : ""}
              </div>
            ) : taskKey === "banks" ? (
              <div className="text-ink-soft">银行刷新无单独重试（失败/缺失标 stale，下次刷新或手动重试）</div>
            ) : !task.enabled || retryRuns.length === 0 ? (
              <div className="text-ink-soft">未启用 / 无计划</div>
            ) : (
              <ol className="num space-y-0.5">
                {retryRuns.slice(0, 3).map((t) => (
                  <li key={t}>{fmtDT(t)}</li>
                ))}
              </ol>
            )}
          </div>
        </div>
      </div>

      <div className="mt-3 border-t border-line/60 pt-2 text-[11px] leading-5 text-ink-soft">
        {runInfo}
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line/60 pt-2">
        <span className="text-[11px] text-ink-soft">
          {task.editable === false
            ? "该任务字段均被环境变量覆盖，页面不可编辑。"
            : dirty
              ? "有未保存更改；保存后热应用，无需重启。"
              : "修改时间后需显式保存。"}
        </span>
        <button
          type="button"
          onClick={save}
          disabled={disabled}
          data-schedule-save={taskKey}
          className="btn btn-primary btn-sm"
        >
          {saving ? "保存中…" : "保存并热应用"}
        </button>
      </div>

      {generalError && (
        <CardNotice tone="error" className="mt-2">
          保存失败：{generalError}
        </CardNotice>
      )}
      {Object.keys(errors).length > 0 && (
        <CardNotice tone="error" className="mt-2">
          字段校验失败：{Object.values(errors).join("；")}
        </CardNotice>
      )}
      {savedMsg && !dirty && (
        <CardNotice tone="ok" className="mt-2">
          {savedMsg}
        </CardNotice>
      )}
    </div>
  );
}

/** 每日任务：韭菜 / 国家队 / 红利 三卡可编辑，保存后经 PUT /settings 热应用。 */
export function DailyTasksSection() {
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
  });
  const leekQ = useQuery({
    queryKey: ["leek-scheduler"],
    queryFn: () => api<LeekSched>("/system/leek-scheduler"),
    retry: 0,
  });
  const ntQ = useQuery({
    queryKey: ["national-team-status"],
    queryFn: () => api<NtStatusT>("/national-team/status"),
    retry: 0,
  });
  const divQ = useQuery({
    queryKey: ["dividend-status"],
    queryFn: () => api<DivStatusT>("/dividend/refresh/status"),
    retry: 0,
  });
  const newsQ = useQuery({
    queryKey: ["news-health"],
    queryFn: () => api<NewsHealth>("/news/health"),
    retry: 0,
    refetchInterval: 30000,
  });
  const bankQ = useQuery({
    queryKey: ["bank-settings-status"],
    queryFn: () => api<BankStatusT>("/banks/refresh/status"),
    retry: 0,
    refetchInterval: 30000,
  });

  const schedules = settingsQ.data?.schedules;
  const newsLast = newsQ.data?.last_sync ?? null;
  const newsFresh = healthFreshCount(newsQ.data);
  const probeTimes = ntQ.data?.readiness?.probe_times ?? [];
  const readiness = ntQ.data?.readiness ?? null;

  return (
    <section id="settings-tasks" className="scroll-mt-28 min-[900px]:scroll-mt-8">
      <SettingsCard
        title="每日任务"
        desc="韭菜（早版+重试）/ 国家队（主跑+重试+就绪探测）/ 红利（主跑+重试+终版）/ 银行估值（工作日 16:15 自动刷新行情，可开关）/ 资讯（两时段+每日总结+时间线自动增量）。可编辑字段保存后热应用，无需重启后端；本分节不提供“立即运行”或“立即同步”。"
      >
        {settingsQ.isError && (
          <CardNotice tone="error">无法读取调度设置，请确认后端在线。</CardNotice>
        )}
        {settingsQ.isLoading && (
          <p className="text-[12.5px] text-ink-soft">调度设置加载中…</p>
        )}

        {schedules && (
          <div className="space-y-4">
            <ScheduleTaskCard
              taskKey="leek"
              task={schedules.leek}
              schedulerRunning={leekQ.data?.scheduler_running}
              running={leekQ.data?.running}
              extras={
                <>
                  <b className="text-ink">早版 + 终版</b>：{schedules.leek.time} 为早版主跑；
                  {schedules.leek.retry_times?.length
                    ? `关键数据缺失自动重试 ${schedules.leek.retry_times.join(" / ")}`
                    : "关键数据缺失自动重试"}
                  {schedules.leek.retry_window_end
                    ? `，${schedules.leek.retry_window_end} 截止`
                    : ""}
                  ；质量达标即停（重试档位不可单独设置）。
                </>
              }
              runInfo={
                <>
                  上次运行：
                  {leekQ.data?.last_auto_run || leekQ.data?.last_manual_run
                    ? runText(leekQ.data?.last_auto_run ?? leekQ.data?.last_manual_run)
                    : "无记录（运行台账自 12-09 启用）"}
                  {leekQ.data?.last_report && (
                    <>
                      {" "}
                      · 最近报告 <span className="num">{leekQ.data.last_report.date ?? "—"}</span> ·{" "}
                      {RUN_STATUS_CN[leekQ.data.last_report.status ?? ""] ??
                        leekQ.data.last_report.status ??
                        "—"}
                    </>
                  )}
                  {leekQ.data?.retry_pending && (
                    <span className="text-gold"> · 自动重试待执行 {fmtDT(leekQ.data.retry_at)}</span>
                  )}
                </>
              }
            />

            <ScheduleTaskCard
              taskKey="national"
              task={schedules.national}
              schedulerRunning={ntQ.data?.scheduler_running}
              running={ntQ.data?.running}
              extras={
                <>
                  <b className="text-ink">主跑 + 重试 + 就绪探测</b>：主跑 {schedules.national.time}；
                  重试 {schedules.national.retry_time ?? "—"}；就绪探测{" "}
                  {probeTimes.length ? probeTimes.join(" / ") : "—"}
                  （仅检查当日官方份额是否已披露，不跑全量、不覆盖终版；{probeTimes[0] ?? "16:00"}{" "}
                  无官方当日份额）。
                  {readiness?.reason ? ` 当前：${readiness.reason}` : ""}
                </>
              }
              runInfo={
                <>
                  上次运行：{runText(ntQ.data?.last_run)}
                  {ntQ.data?.latest?.share_date && (
                    <>
                      {" "}
                      · 份额日 <span className="num">{ntQ.data.latest.share_date}</span> · 价格日{" "}
                      <span className="num">{ntQ.data.latest.price_date ?? "—"}</span>
                    </>
                  )}
                  {(ntQ.data?.stale ?? ntQ.data?.latest?.stale) && (
                    <span className="text-gold"> · 数据滞后</span>
                  )}
                </>
              }
            />

            <ScheduleTaskCard
              taskKey="dividend"
              task={schedules.dividend}
              schedulerRunning={divQ.data?.scheduler_running}
              running={divQ.data?.running}
              extras={
                <>
                  <b className="text-ink">主跑 + 终版</b>：主跑 {schedules.dividend.time}；
                  重试 {schedules.dividend.retry_time ?? "—"}；终版{" "}
                  {schedules.dividend.final_time ?? "—"}（紧跟国家队 22:30 份额，当日已成功则去重跳过）。
                </>
              }
              runInfo={
                <>
                  上次刷新：{runText(divQ.data?.last_run)}
                  {divQ.data?.latest_asof && (
                    <>
                      {" "}
                      · 数据日 <span className="num">{divQ.data.latest_asof}</span>
                    </>
                  )}
                  {divQ.data?.stale && <span className="text-gold"> · 存在滞后数据</span>}
                </>
              }
            />

            {schedules.news ? (
              <ScheduleTaskCard
                taskKey="news"
                task={schedules.news}
                running={newsQ.data?.sync_running}
                extras={
                  <>
                    <b className="text-ink">v4 排期（北京时间）</b>：晨间采集{" "}
                    {schedules.news.time} / 就绪复采{" "}
                    {schedules.news.retry_time ?? "—"}；下午刷新{" "}
                    {schedules.news.afternoon_time ?? "—"} / 重试{" "}
                    {schedules.news.afternoon_retry_time ?? "—"}（仅刷新资讯，不驱动总结）；每日总结{" "}
                    {schedules.news.summary_time ?? "—"} / 重试{" "}
                    {schedules.news.summary_retry_time ?? "—"}；看门狗 09:00–21:00 每 10
                    分钟补跑
                    {schedules.news.summary_watchdog_enabled === false ? "（已关闭）" : ""}
                    ；时间线随每日总结完成后自动增量（09:00–21:00 每 10
                    分钟看门狗，仅当日有候选且未建/失败主体，失败自动重试，21:00 截止；状态见时间线页顶部）；晚间二次主跑{" "}
                    {schedules.news.evening_time ? schedules.news.evening_time : "未启用"}。
                  </>
                }
                runInfo={
                  <>
                    上次同步：
                    {newsLast
                      ? `${fmtDT(newsLast.finished_at ?? newsLast.started_at)} · ${
                          RUN_STATUS_CN[newsLast.status ?? ""] ?? newsLast.status ?? "状态未知"
                        }${newsLast.trigger ? `（${TRIGGER_CN[newsLast.trigger] ?? newsLast.trigger}）` : ""}`
                      : "无记录"}
                    {" "}
                    · 来源{" "}
                    <span className="num">
                      {newsQ.isSuccess ? `${newsFresh.fresh}/${newsFresh.total}` : "—"}
                    </span>{" "}
                    新鲜
                    {newsLast?.error && (
                      <span className="text-bull"> · 错误：{newsLast.error}</span>
                    )}
                    {" · "}
                    <Link to="/intel" className="text-accent hover:underline">
                      同步与覆盖率 / 手动同步 →
                    </Link>
                  </>
                }
              />
            ) : (
              <CardNotice tone="warn">
                后端未返回资讯同步调度（旧版本）；升级后端后此处会出现第四张“资讯同步”卡。
              </CardNotice>
            )}

            {schedules.banks ? (
              <ScheduleTaskCard
                taskKey="banks"
                task={schedules.banks}
                schedulerRunning={
                  bankQ.data?.schedule?.scheduler_running ?? bankQ.data?.schedule?.enabled
                }
                running={bankQ.data?.running}
                extras={
                  <>
                    <b className="text-ink">工作日 16:15 自动刷新行情</b>：默认开启、可关；财报指标按报告期/手动刷新；失败/缺失标
                    stale。时点固定 16:15（只读）；当日已有成功刷新（手动/自动/补跑）则去重跳过，启动补跑。
                  </>
                }
                runInfo={
                  <>
                    上次刷新：{runText(bankQ.data?.last_run)}
                    {bankQ.data?.last_run?.error && (
                      <span className="text-bull"> · 错误：{bankQ.data.last_run.error}</span>
                    )}
                    {bankQ.data?.schedule?.today_done && (
                      <span> · 今日已有成功刷新（自动刷新去重跳过）</span>
                    )}
                    {" · "}
                    <Link to="/banks" className="text-accent hover:underline">
                      银行估值与手动刷新 →
                    </Link>
                  </>
                }
              />
            ) : (
              <CardNotice tone="warn">
                后端未返回银行估值调度（旧版本）；升级后端后此处会出现“银行估值”卡。
              </CardNotice>
            )}
          </div>
        )}

        <p className="text-[11px] leading-5 text-ink-soft">
          保存会调用 PUT /api/settings 并立即重排对应调度；字段校验失败时保留旧配置，错误显示在对应卡片。
          环境变量覆盖的字段只读。手动运行请到各模块页；资讯手动同步在情报台页（设置页不提供，避免误触）。
        </p>
      </SettingsCard>
    </section>
  );
}
