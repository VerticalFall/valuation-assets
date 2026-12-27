import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { cronHuman, fmtDT } from "../LeekStatusCard";
import { CardNotice } from "./SettingsCard";

type NtRun = {
  trigger?: string | null;
  status?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
  share_date?: string | null;
  price_date?: string | null;
  stale?: boolean | null;
};

type NtStatus = {
  enabled?: boolean;
  cron?: string | null;
  retry_cron?: string | null;
  scheduler_running?: boolean;
  running?: boolean;
  running_stage?: string | null;
  next_run?: string | null;
  retry_next_run?: string | null;
  last_run?: NtRun | null;
  last_status?: string | null;
  retry_pending?: boolean;
  retry_at?: string | null;
  stale?: boolean | null;
  latest?: {
    share_date?: string | null;
    price_date?: string | null;
    stale?: boolean | null;
  } | null;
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

function Row({
  label,
  children,
  tone,
}: {
  label: string;
  children: React.ReactNode;
  tone?: "gold" | "bear" | "soft";
}) {
  const color =
    tone === "gold" ? "text-gold" : tone === "bear" ? "text-bear" : tone === "soft" ? "text-ink-soft" : "";
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-ink-soft">{label}</dt>
      <dd className={`mt-0.5 break-words text-[12.5px] leading-5 ${color}`}>{children}</dd>
    </div>
  );
}

/** 国家队调度只读卡（数据源 /api/national-team/status）；不提供任何编辑入口。 */
export function NationalTeamStatusCard() {
  const q = useQuery({
    queryKey: ["national-team-status"],
    queryFn: () => api<NtStatus>("/national-team/status"),
    retry: 0,
    refetchInterval: 30000,
  });
  const s = q.data;
  const running = !!s?.running;
  const stale = s?.stale ?? s?.latest?.stale ?? false;
  const last = s?.last_run;
  const lastText = last
    ? `${fmtDT(last.finished_at ?? last.started_at)} · ${
        NT_STATUS_CN[last.status ?? ""] ?? last.status ?? "状态未知"
      }${last.trigger ? `（${NT_TRIGGER_CN[last.trigger] ?? last.trigger}）` : ""}`
    : s?.last_status
      ? NT_STATUS_CN[s.last_status] ?? s.last_status
      : "无记录";

  return (
    <div className="border border-line bg-card/40 p-4 min-[600px]:p-5" aria-label="国家队调度状态（只读）">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-display text-[15px]">国家队持仓 · 运行与调度</h3>
        <div className="flex flex-wrap items-center gap-3 text-[12px]">
          {running && <span className="text-gold">正在运行{s?.running_stage ? ` · ${s.running_stage}` : ""}</span>}
          {stale && <span className="border border-gold/60 bg-note px-1.5 py-0.5 text-[11px] text-gold">数据滞后</span>}
          <Link to="/national-team" className="text-accent underline-offset-4 hover:underline">
            查看国家队看板 →
          </Link>
        </div>
      </div>

      {q.isError && (
        <CardNotice tone="error" className="mt-3">
          国家队状态不可用：请确认后端在线。
        </CardNotice>
      )}

      <dl className="mt-3 grid gap-x-6 gap-y-2.5 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-3">
        <Row label="主跑时间">{cronHuman(s?.cron, "每交易日 21:30")}</Row>
        <Row label="重试时间">{cronHuman(s?.retry_cron, "每交易日 22:30")}</Row>
        <Row label="下次主跑">
          <span className="num">{fmtDT(s?.next_run)}</span>
        </Row>
        <Row label="下次重试">
          <span className="num">{fmtDT(s?.retry_next_run)}</span>
        </Row>
        <Row label="上次运行" tone={last ? undefined : "soft"}>
          {lastText}
        </Row>
        <Row label="数据日期">
          {s?.latest?.share_date ? (
            <>
              份额日 <span className="num">{s.latest.share_date}</span> · 价格日{" "}
              <span className="num">{s.latest.price_date ?? "—"}</span>
            </>
          ) : (
            "—"
          )}
        </Row>
        <Row label="调度器" tone={s?.scheduler_running ? "bear" : "gold"}>
          {s ? (s.scheduler_running ? "在线" : "未在线") : "—"}
        </Row>
        <Row label="自动重试" tone={s?.retry_pending ? "gold" : "soft"}>
          {s?.retry_pending ? `待执行 · ${fmtDT(s.retry_at ?? s.retry_next_run)}` : "无"}
        </Row>
        <Row label="开关">{s ? (s.enabled ? "已启用" : "已停用") : "—"}</Row>
      </dl>

      <p className="mt-3 border-t border-line/60 pt-2 text-[11.5px] leading-5 text-ink-soft">
        调度编辑与热应用将在后续版本提供；当前修改需编辑 backend/data/config.json 并重启后端。
      </p>
    </div>
  );
}
