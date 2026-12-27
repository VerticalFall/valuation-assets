import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiErrorMessage, type AppSettings } from "../../lib/api";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { Field, INPUT_CLS } from "./Field";
import { SaveBar } from "./SaveBar";

/** 数据与安全：库根可编辑（服务端显式保存）；端口只读；路径检查与更诚实的安全提示。 */
export function DataSecuritySection() {
  const qc = useQueryClient();
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
  });
  const data = settingsQ.data;

  const [vaultRoot, setVaultRoot] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (!data || vaultRoot !== null) return;
    setVaultRoot(data.vault_root);
  }, [data, vaultRoot]);

  const dirty = !!data && vaultRoot !== null && vaultRoot !== data.vault_root;
  const emptyError = vaultRoot !== null && !vaultRoot.trim() ? "Obsidian 库根目录不能为空。" : undefined;

  const save = useMutation({
    mutationFn: (root: string) =>
      api<AppSettings>("/settings", { method: "PUT", body: JSON.stringify({ vault_root: root }) }),
    onSuccess: (resp) => {
      qc.setQueryData(["settings"], resp);
      setSaved(true);
    },
  });

  const checks: Array<[string, boolean]> = data
    ? [
        ["Obsidian 库", Boolean(data.derived.vault_found)],
        ["巴菲特 Skill", Boolean(data.derived.buffett_skill_found)],
        ["韭菜指数规范", Boolean(data.derived.leek_spec_found)],
        ["红利专区", Boolean(data.derived.dividend_found)],
      ]
    : [];

  return (
    <SettingsCard
      id="settings-data"
      title="数据与安全"
      desc="库根目录影响新任务与新扫描；后端端口只读展示。"
      footer={
        <SaveBar
          dirty={!!dirty}
          saving={save.isPending}
          onSave={() => {
            if (vaultRoot !== null && !emptyError) save.mutate(vaultRoot.trim());
          }}
          saved={saved}
          savedMessage="已保存，新任务与新扫描生效。"
          error={save.isError ? apiErrorMessage(save.error) : null}
          disabled={!!emptyError}
          disabledReason={emptyError}
          dataSave="data-vault-root"
        />
      }
    >
      {settingsQ.isError && (
        <CardNotice tone="error">设置不可用：{apiErrorMessage(settingsQ.error)}</CardNotice>
      )}

      <Field
        id="ds-vault-root"
        label="Obsidian 库根目录"
        error={emptyError}
        hint="长路径可横向查看；保存后路径检查会按新配置重新计算。"
      >
        <input
          id="ds-vault-root"
          value={vaultRoot ?? ""}
          onChange={(e) => {
            setSaved(false);
            setVaultRoot(e.target.value);
          }}
          className={`${INPUT_CLS} num`}
          spellCheck={false}
        />
      </Field>

      <div className="border-t border-line/70 pt-4">
        <h3 className="font-display text-[14px]">路径检查</h3>
        <ul className="mt-2 border-t border-line">
          {checks.map(([label, ok]) => (
            <li
              key={label}
              className="flex items-center justify-between gap-3 border-b border-line py-2 text-[13px]"
            >
              <span>{label}</span>
              <span className={ok ? "text-bear" : "text-bull"}>{ok ? "✓ 已找到" : "✗ 未找到"}</span>
            </li>
          ))}
          {!data && <li className="py-2 text-[13px] text-ink-soft">加载中…</li>}
        </ul>
        {data && (
          <p className="mt-3 break-all text-[11.5px] leading-5 text-ink-soft">
            产物根目录：{String(data.derived.out_root)}
          </p>
        )}
      </div>

      <div className="border-t border-line/70 pt-4">
        <h3 className="font-display text-[14px]">后端端口（只读）</h3>
        <p className="mt-1 text-[13px]">
          <span className="num">{data?.backend_port ?? "—"}</span>
        </p>
        <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">
          端口由启动脚本（scripts/start.ps1）决定，设置页修改不生效；不要将后端端口暴露到公网。
        </p>
      </div>

      <div className="border border-gold/50 bg-note px-3 py-2.5 text-[12px] leading-6 text-ink-soft">
        <b className="text-gold">安全提示：</b>
        研究任务以 <span className="num">--dangerously-skip-permissions</span>{" "}
        无人值守运行：Agent 具备本机当前用户的文件读写与命令执行权限，并非沙箱隔离。仅限本机个人使用，
        请勿将后端端口暴露到公网。
      </div>
    </SettingsCard>
  );
}
