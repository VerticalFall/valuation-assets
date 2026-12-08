import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { api } from "../lib/api";

type SettingsPayload = {
  vault_root: string;
  claude_cmd: string;
  claude_model: string;
  max_concurrent_research: number;
  research_timeout_min: number;
  leek_enabled: boolean;
  leek_catch_up: boolean;
  leek_llm_enabled: boolean;
  leek_cron: string;
  backend_port: number;
  derived: Record<string, string | boolean>;
};

type FormState = {
  vault_root: string;
  claude_cmd: string;
  claude_model: string;
  max_concurrent_research: string;
  research_timeout_min: string;
  leek_enabled: boolean;
  leek_catch_up: boolean;
  leek_llm_enabled: boolean;
  leek_cron: string;
  backend_port: string;
};

const EMPTY: FormState = {
  vault_root: "",
  claude_cmd: "claude",
  claude_model: "",
  max_concurrent_research: "1",
  research_timeout_min: "120",
  leek_enabled: true,
  leek_catch_up: true,
  leek_llm_enabled: true,
  leek_cron: "10 15 * * 1-5",
  backend_port: "8770",
};

export default function Settings() {
  const qc = useQueryClient();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [saved, setSaved] = useState(false);

  const { data, isError } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<SettingsPayload>("/settings"),
    retry: 0,
  });

  useEffect(() => {
    if (!data) return;
    setForm({
      vault_root: data.vault_root,
      claude_cmd: data.claude_cmd,
      claude_model: data.claude_model,
      max_concurrent_research: String(data.max_concurrent_research),
      research_timeout_min: String(data.research_timeout_min),
      leek_enabled: data.leek_enabled,
      leek_catch_up: data.leek_catch_up ?? true,
      leek_llm_enabled: data.leek_llm_enabled ?? true,
      leek_cron: data.leek_cron,
      backend_port: String(data.backend_port),
    });
  }, [data]);

  const save = useMutation({
    mutationFn: () =>
      api<SettingsPayload>("/settings", {
        method: "PUT",
        body: JSON.stringify({
          ...form,
          max_concurrent_research: Number(form.max_concurrent_research) || 1,
          research_timeout_min: Number(form.research_timeout_min) || 120,
          backend_port: Number(form.backend_port) || 8770,
        }),
      }),
    onSuccess: () => {
      setSaved(true);
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  function field<K extends keyof FormState>(key: K, value: FormState[K]) {
    setSaved(false);
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  const inputCls =
    "num mt-1 block w-full border-2 border-ink bg-card px-3 py-1.5 text-[13.5px] outline-none focus:border-accent";

  const checks: Array<[string, boolean]> = data
    ? [
        ["Obsidian 库", Boolean(data.derived.vault_found)],
        ["巴菲特 Skill", Boolean(data.derived.buffett_skill_found)],
        ["韭菜指数规范", Boolean(data.derived.leek_spec_found)],
        ["红利专区", Boolean(data.derived.dividend_found)],
      ]
    : [];

  return (
    <div>
      <PageHeader
        seal="设"
        title="设置"
        sub="路径、模型与调度；修改保存到 backend/data/config.json。"
        right={
          <button
            onClick={() => save.mutate()}
            disabled={!data || save.isPending}
            className="border-2 border-ink bg-ink px-5 py-1.5 text-[12.5px] text-paper hover:bg-accent disabled:opacity-50"
          >
            {save.isPending ? "保存中…" : "保存设置"}
          </button>
        }
      />
      {isError && (
        <p className="mb-6 border border-bull/40 bg-bull/5 px-4 py-3 text-[13px] text-bull">
          后端未连接，无法读取配置。请先确认 uvicorn 已启动（端口 8770）。
        </p>
      )}
      {save.isSuccess && saved && (
        <p className="mb-6 border border-bear/40 bg-bear/5 px-4 py-2.5 text-[12.5px] text-bear">
          已保存。模型 / 超时 / 任务数即时生效；端口与调度（cron、启停）需重启后端生效。
        </p>
      )}
      {save.isError && (
        <p className="mb-6 border border-bull/40 bg-bull/5 px-4 py-2.5 text-[12.5px] text-bull">
          保存失败：{String(save.error)}
        </p>
      )}

      <div className="grid grid-cols-12 gap-10 max-[900px]:grid-cols-1">
        <section className="col-span-7 space-y-4">
          <h2 className="font-display text-[16px]">研究引擎</h2>
          <label className="block text-[13px]">
            <span className="text-ink-soft">研究模型（空 = 跟随本机 Claude CLI 配置）</span>
            <input
              value={form.claude_model}
              onChange={(e) => field("claude_model", e.target.value)}
              className={inputCls}
              placeholder="例如：deepseek-flash / 留空"
            />
          </label>
          <label className="block text-[13px]">
            <span className="text-ink-soft">Claude CLI 命令</span>
            <input
              value={form.claude_cmd}
              onChange={(e) => field("claude_cmd", e.target.value)}
              className={inputCls}
            />
          </label>
          <div className="grid grid-cols-2 gap-4">
            <label className="block text-[13px]">
              <span className="text-ink-soft">并发研究上限</span>
              <input
                type="number"
                min={1}
                max={4}
                value={form.max_concurrent_research}
                onChange={(e) => field("max_concurrent_research", e.target.value)}
                className={inputCls}
              />
            </label>
            <label className="block text-[13px]">
              <span className="text-ink-soft">研究超时（分钟）</span>
              <input
                type="number"
                min={10}
                value={form.research_timeout_min}
                onChange={(e) => field("research_timeout_min", e.target.value)}
                className={inputCls}
              />
            </label>
          </div>

          <h2 className="pt-2 font-display text-[16px]">韭菜指数调度</h2>
          <div className="flex flex-wrap gap-6 text-[13px]">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.leek_enabled}
                onChange={(e) => field("leek_enabled", e.target.checked)}
              />
              启用每日自动运行
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.leek_catch_up}
                onChange={(e) => field("leek_catch_up", e.target.checked)}
              />
              启动时补跑最近交易日
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.leek_llm_enabled}
                onChange={(e) => field("leek_llm_enabled", e.target.checked)}
              />
              启用 LLM 叙事改写
            </label>
          </div>
          <label className="block text-[13px]">
            <span className="text-ink-soft">Cron（Asia/Shanghai，交易日守卫另判）</span>
            <input
              value={form.leek_cron}
              onChange={(e) => field("leek_cron", e.target.value)}
              className={inputCls}
            />
          </label>

          <h2 className="pt-2 font-display text-[16px]">路径与端口</h2>
          <label className="block text-[13px]">
            <span className="text-ink-soft">Obsidian 库根目录</span>
            <input
              value={form.vault_root}
              onChange={(e) => field("vault_root", e.target.value)}
              className={inputCls}
            />
          </label>
          <label className="block text-[13px]">
            <span className="text-ink-soft">后端端口</span>
            <input
              type="number"
              value={form.backend_port}
              onChange={(e) => field("backend_port", e.target.value)}
              className={inputCls}
            />
          </label>
        </section>

        <section className="col-span-5 max-[900px]:col-span-1">
          <h2 className="font-display text-[16px]">路径检查</h2>
          <ul className="mt-3 border-t border-line">
            {checks.map(([label, ok]) => (
              <li key={label} className="flex items-center justify-between border-b border-line py-2.5 text-[13px]">
                <span>{label}</span>
                <span className={ok ? "text-bear" : "text-bull"}>{ok ? "✓ 已找到" : "✗ 未找到"}</span>
              </li>
            ))}
            {!data && <li className="py-3 text-[13px] text-ink-soft">加载中…</li>}
          </ul>
          {data && (
            <p className="mt-4 break-all text-[11.5px] leading-5 text-ink-soft">
              产物根目录：{String(data.derived.out_root)}
            </p>
          )}
          <div className="mt-5 border border-gold/50 bg-note px-3 py-2.5 text-[12px] leading-6 text-ink-soft">
            <b className="text-gold">安全提示：</b>
            研究任务以 <span className="num">--dangerously-skip-permissions</span>{" "}
            无人值守运行（仅授权库内估值目录），仅限本机个人使用；不要将后端端口暴露到公网。
          </div>
        </section>
      </div>
    </div>
  );
}
