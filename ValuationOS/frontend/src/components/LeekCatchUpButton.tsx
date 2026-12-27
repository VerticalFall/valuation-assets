import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";

type RunResult = { date?: string; status?: string };

/** 补跑最近交易日（live 采集，约 1–2 分钟）。首页与韭菜页共用。 */
export function LeekCatchUpButton({
  date,
  label,
}: {
  date?: string | null;
  label?: string;
}) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () =>
      api<RunResult>("/leek/run", {
        method: "POST",
        body: JSON.stringify({ mode: "live", date: date || null }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leek-days"] });
      qc.invalidateQueries({ queryKey: ["leek-status"] });
      qc.invalidateQueries({ queryKey: ["leek-day"] });
      qc.invalidateQueries({ queryKey: ["leek-scheduler"] });
      qc.invalidateQueries({ queryKey: ["leek-runs"] });
      qc.invalidateQueries({ queryKey: ["leek-calendar"] });
    },
  });

  return (
    <div className="flex flex-col gap-1.5">
      <button
        type="button"
        onClick={() => run.mutate()}
        disabled={run.isPending}
        className="btn btn-danger self-start disabled:cursor-wait"
      >
        {run.isPending
          ? "补跑中（约 1–2 分钟）…"
          : label ?? `补跑最近交易日${date ? ` ${date}` : ""}`}
      </button>
      {run.isPending && (
        <span className="text-[11.5px] leading-5 text-ink-soft">
          正在实时采集并生成报告，请勿关闭页面；完成后本区域会自动刷新。
        </span>
      )}
      {run.isError && (
        <span className="text-[11.5px] leading-5 text-danger">
          补跑失败：{String(run.error)}
        </span>
      )}
      {run.isSuccess && (
        <span className="text-[11.5px] leading-5 text-success" role="status">
          补跑完成 {run.data.date ?? date ?? ""}（{run.data.status ?? "ok"}）。
        </span>
      )}
    </div>
  );
}
