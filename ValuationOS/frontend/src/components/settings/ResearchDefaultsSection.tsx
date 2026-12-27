import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage, type AppSettings } from "../../lib/api";
import {
  DELIVERABLES,
  QUICK_MAX_TURNS,
  QUICK_TIMEOUT_MIN,
  sanitizeDeliverables,
  type Deliverable,
  type ResearchMode,
} from "../../lib/research";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { CheckboxRow, ChoiceButton, Field, INPUT_CLS } from "./Field";
import { SaveBar } from "./SaveBar";

type Draft = {
  mode: ResearchMode;
  deliverables: Deliverable[];
  maxConcurrent: string;
  timeoutMin: string;
  leekLlm: boolean;
};

function sameList(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

function parseBoundedInt(value: string, min: number, max: number): number | null {
  const trimmed = value.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const n = Number(trimmed);
  return n >= min && n <= max ? n : null;
}

export function ResearchDefaultsSection() {
  const qc = useQueryClient();
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
  });
  const data = settingsQ.data;

  const [draft, setDraft] = useState<Draft | null>(null);
  const [saved, setSaved] = useState(false);
  const [savedMessage, setSavedMessage] = useState<string | undefined>();

  useEffect(() => {
    if (!data || draft) return;
    setDraft({
      mode: data.default_research_mode === "full" ? "full" : "quick",
      deliverables: sanitizeDeliverables(data.default_deliverables),
      maxConcurrent: String(data.max_concurrent_research),
      timeoutMin: String(data.research_timeout_min),
      leekLlm: !!data.leek_llm_enabled,
    });
  }, [data, draft]);

  const concurrencyError =
    draft && parseBoundedInt(draft.maxConcurrent, 1, 4) === null
      ? "并发上限必须是 1-4 的整数。"
      : undefined;
  const timeoutError =
    draft && parseBoundedInt(draft.timeoutMin, 10, 600) === null
      ? "研究超时必须是 10-600 分钟的整数。"
      : undefined;

  const dirty =
    !!data &&
    !!draft &&
    (draft.mode !== data.default_research_mode ||
      !sameList(draft.deliverables, sanitizeDeliverables(data.default_deliverables)) ||
      draft.maxConcurrent.trim() !== String(data.max_concurrent_research) ||
      draft.timeoutMin.trim() !== String(data.research_timeout_min) ||
      draft.leekLlm !== !!data.leek_llm_enabled);

  const save = useMutation({
    mutationFn: (d: Draft) =>
      api<AppSettings>("/settings", {
        method: "PUT",
        body: JSON.stringify({
          default_research_mode: d.mode,
          default_deliverables: d.deliverables,
          max_concurrent_research: Number(d.maxConcurrent),
          research_timeout_min: Number(d.timeoutMin),
          leek_llm_enabled: d.leekLlm,
        }),
      }),
    onSuccess: (resp) => {
      qc.setQueryData(["settings"], resp);
      setSaved(true);
      setSavedMessage(
        resp.concurrency_pending != null
          ? `已保存，新任务生效。并发上限将在当前运行任务结束后生效（待生效 ${resp.concurrency_pending}）。`
          : "已保存，新任务生效；并发上限已即时生效。",
      );
    },
  });

  function update(patch: Partial<Draft>) {
    setSaved(false);
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev));
  }

  function toggleDeliverable(d: Deliverable) {
    if (!draft || d === "文字报告") return;
    const set = new Set<string>(draft.deliverables);
    if (set.has(d)) set.delete(d);
    else set.add(d);
    set.add("文字报告");
    const ordered = DELIVERABLES.filter((x) => set.has(x));
    update({ deliverables: [...ordered] });
  }

  return (
    <SettingsCard
      id="settings-research"
      title="研究默认值"
      desc="新建研究时的初始选择；保存后对新任务生效，不影响已启动的任务。"
      footer={
        <SaveBar
          dirty={!!dirty}
          saving={save.isPending}
          onSave={() => draft && save.mutate(draft)}
          saved={saved}
          savedMessage={savedMessage}
          error={save.isError ? apiErrorMessage(save.error) : null}
          disabled={!!concurrencyError || !!timeoutError}
          disabledReason="请先修正并发/超时输入。"
          dataSave="research-defaults"
        />
      }
    >
      {settingsQ.isError && (
        <CardNotice tone="error">设置不可用：{apiErrorMessage(settingsQ.error)}</CardNotice>
      )}

      <Field label="默认研究模式">
        <div className="flex flex-wrap gap-2">
          <ChoiceButton
            active={draft?.mode === "quick"}
            onClick={() => update({ mode: "quick" })}
            className="min-w-[120px] flex-1"
          >
            快速
            <span className="mt-0.5 block text-[11px] opacity-80">
              核心交付物，近期实测 2.8–4.1 分钟
            </span>
          </ChoiceButton>
          <ChoiceButton
            active={draft?.mode === "full"}
            onClick={() => update({ mode: "full" })}
            className="min-w-[120px] flex-1"
          >
            完整
            <span className="mt-0.5 block text-[11px] opacity-80">
              全部交付物与 PDF
            </span>
          </ChoiceButton>
        </div>
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">
          快速模式硬限制：最多 {QUICK_MAX_TURNS} 个回合 / {QUICK_TIMEOUT_MIN} 分钟；完整模式使用下方研究超时。
        </p>
      </Field>

      <Field
        label="默认交付物（文字报告为必选基线）"
        hint="与新建研究页的交付物选项一致；快速/完整模式可用的交付物不受此默认值限制。"
      >
        <div className="flex flex-wrap gap-2">
          {DELIVERABLES.map((d) => {
            const locked = d === "文字报告";
            return (
              <ChoiceButton
                key={d}
                active={!!draft?.deliverables.includes(d)}
                onClick={() => toggleDeliverable(d)}
                disabled={locked}
                title={locked ? "文字报告为必选基线" : undefined}
                className={locked ? "cursor-default opacity-90" : ""}
              >
                {d}
                {locked ? "（必选）" : ""}
              </ChoiceButton>
            );
          })}
        </div>
      </Field>

      <div className="grid gap-4 min-[640px]:grid-cols-2">
        <Field
          id="rd-max-concurrent"
          label="并发研究上限"
          error={concurrencyError}
          hint={
            data
              ? `当前生效 ${data.concurrency_effective} 个${
                  data.concurrency_running > 0 ? ` · 运行中 ${data.concurrency_running}` : ""
                }${
                  data.concurrency_pending != null
                    ? ` · 已保存 ${data.concurrency_pending}，当前运行任务结束后生效`
                    : ""
                }`
              : "无运行中任务时保存即时生效；否则在当前任务结束后生效。"
          }
        >
          <input
            id="rd-max-concurrent"
            type="number"
            min={1}
            max={4}
            step={1}
            value={draft?.maxConcurrent ?? ""}
            onChange={(e) => update({ maxConcurrent: e.target.value })}
            className={INPUT_CLS}
          />
        </Field>
        <Field
          id="rd-timeout"
          label="研究超时（分钟）"
          error={timeoutError}
          hint="完整模式的研究超时；快速模式固定 12 分钟。保存后新任务生效。"
        >
          <input
            id="rd-timeout"
            type="number"
            min={10}
            max={600}
            step={1}
            value={draft?.timeoutMin ?? ""}
            onChange={(e) => update({ timeoutMin: e.target.value })}
            className={INPUT_CLS}
          />
        </Field>
      </div>

      <div className="border-t border-line/70 pt-3">
        <CheckboxRow
          id="rd-leek-llm"
          checked={!!draft?.leekLlm}
          onChange={(next) => update({ leekLlm: next })}
          label="启用韭菜指数 LLM 叙事改写"
          hint="下一次韭菜运行时生效；使用快速模型（空 = 继承研究模型）。关闭后回退规则稿。"
        />
      </div>
    </SettingsCard>
  );
}
