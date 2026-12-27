import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  api,
  apiErrorMessage,
  type AiProvider,
  type AiProvidersResponse,
  type AiTestResult,
  type AiTemplate,
  type AppSettings,
} from "../../lib/api";
import { prefersReducedMotion } from "../../lib/prefs";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { Field, INPUT_CLS, SELECT_CLS } from "./Field";
import { SaveBar } from "./SaveBar";

const AUTH_MODE_CN: Record<string, string> = {
  bearer: "Bearer",
  "x-api-key": "X-Api-Key",
  inherit: "跟随本机环境",
};

const TEST_ERROR_HINT: Record<string, string> = {
  cli_not_found:
    "未找到 Claude CLI。请检查下方「高级」中的 CLI 命令路径，或确认本机已安装并可用 claude。",
  unauthorized:
    "密钥无效或无权限。请核对 API Key 与鉴权方式（Bearer / X-Api-Key 需与服务商要求一致）。",
  not_found:
    "模型不存在或端点错误。请检查研究模型名称与 base URL（必须是服务商提供的 Anthropic 兼容地址）。",
  timeout: "连接超时（最长 60 秒）。网络不可达或服务商响应过慢；可稍后重试或检查代理。",
  network: "网络错误。请检查 DNS、代理、防火墙与 base URL 是否正确。",
  busy: "已有连接测试在进行中，请稍后再试。",
  unknown: "测试失败。请检查 base URL、模型名与网络后重试。",
};

type LocalDraft = {
  claude_model: string;
  fast_model: string;
  claude_cmd: string;
};

type ProviderDraft = {
  name: string;
  base_url: string;
  auth_mode: "bearer" | "x-api-key";
  model: string;
  fast_model: string;
  api_key: string;
  templateId: string;
};

type ProviderErrors = Partial<Record<"name" | "base_url" | "model" | "api_key", string>>;
type EditorState = { mode: "create" } | { mode: "edit"; id: string };

const EMPTY_PROVIDER_DRAFT: ProviderDraft = {
  name: "",
  base_url: "",
  auth_mode: "bearer",
  model: "",
  fast_model: "",
  api_key: "",
  templateId: "custom",
};

function validateProviderDraft(
  draft: ProviderDraft,
  existing: AiProvider | undefined,
  opts?: { ignoreKey?: boolean },
): ProviderErrors {
  const errors: ProviderErrors = {};
  if (!draft.name.trim()) errors.name = "名称必填。";
  const url = draft.base_url.trim();
  if (!url) {
    errors.base_url = "Base URL 必填。";
  } else if (!/^https?:\/\/[^\s]+$/i.test(url)) {
    errors.base_url = "必须是 http(s) 地址。";
  } else {
    try {
      const parsed = new URL(url);
      if (parsed.username || parsed.password) errors.base_url = "URL 不得包含用户名或密码。";
    } catch {
      errors.base_url = "URL 格式不正确。";
    }
  }
  if (!draft.model.trim()) errors.model = "研究模型必填。";
  if (!opts?.ignoreKey && !draft.api_key.trim() && !existing?.has_key) {
    errors.api_key = "请填写 API Key（保存后仅显示末四位）。";
  }
  return errors;
}

function TestResultLine({ result }: { result?: AiTestResult }) {
  if (!result) return null;
  if (result.ok) {
    return (
      <div className="border-t border-bear/30 bg-bear/5 px-3 py-2 text-[12px] leading-5 text-bear">
        ✓ 连接成功 · {result.latency_ms} ms
        {result.message ? <span className="ml-2 text-ink-soft">{result.message}</span> : null}
      </div>
    );
  }
  const hint = TEST_ERROR_HINT[result.error_type ?? "unknown"] ?? TEST_ERROR_HINT.unknown;
  return (
    <div className="border-t border-bull/30 bg-bull/5 px-3 py-2 text-[12px] leading-5 text-bull">
      <p>✗ {hint}</p>
      {result.message ? (
        <p className="mt-0.5 break-all text-[11px] leading-5 text-ink-soft">{result.message}</p>
      ) : null}
    </div>
  );
}

function providerModelText(p: AiProvider, data: AppSettings | undefined): { research: string; fast: string } {
  if (p.is_builtin) {
    return {
      research: data?.claude_model?.trim() || "跟随本机 CLI 配置",
      fast: data?.fast_model?.trim() || "继承研究模型",
    };
  }
  return {
    research: p.model || "未设置",
    fast: p.fast_model || "继承研究模型",
  };
}

export function AiModelsSection() {
  const qc = useQueryClient();

  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
  });
  const providersQ = useQuery({
    queryKey: ["ai-providers"],
    queryFn: () => api<AiProvidersResponse>("/ai/providers"),
    retry: 0,
  });

  const data = settingsQ.data;
  const providers = providersQ.data?.providers ?? [];
  const templates = providersQ.data?.templates ?? [];
  const activeId = data?.ai_provider ?? providersQ.data?.active ?? "local";

  const [local, setLocal] = useState<LocalDraft | null>(null);
  const [localSaved, setLocalSaved] = useState(false);
  useEffect(() => {
    if (!data || local) return;
    setLocal({
      claude_model: data.claude_model,
      fast_model: data.fast_model,
      claude_cmd: data.claude_cmd,
    });
  }, [data, local]);

  const localDirty =
    !!data &&
    !!local &&
    (local.claude_model !== data.claude_model ||
      local.fast_model !== data.fast_model ||
      local.claude_cmd !== data.claude_cmd);

  const saveLocal = useMutation({
    mutationFn: (draft: LocalDraft) =>
      api<AppSettings>("/settings", { method: "PUT", body: JSON.stringify(draft) }),
    onSuccess: (resp) => {
      qc.setQueryData(["settings"], resp);
      qc.invalidateQueries({ queryKey: ["ai-providers"] });
      setLocalSaved(true);
    },
  });

  // ---- 当前供应商切换 ----
  const [activeNotice, setActiveNotice] = useState<string | null>(null);
  const activate = useMutation({
    mutationFn: (id: string) =>
      api<AppSettings>("/settings", { method: "PUT", body: JSON.stringify({ ai_provider: id }) }),
    onSuccess: (resp, id) => {
      qc.setQueryData(["settings"], resp);
      qc.invalidateQueries({ queryKey: ["ai-providers"] });
      const name = providers.find((p) => p.id === id)?.name ?? id;
      setActiveNotice(`已切换当前供应商为「${name}」，新任务生效；运行中的任务不受影响。`);
    },
    onError: () => setActiveNotice(null),
  });

  // ---- 连接测试：同一时间只允许一个 ----
  const [testTarget, setTestTarget] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, AiTestResult>>({});
  const runTest = useMutation({
    mutationFn: (vars: { key: string; payload: Record<string, unknown> }) =>
      api<AiTestResult>("/ai/test", { method: "POST", body: JSON.stringify(vars.payload) }),
    onSuccess: (res, vars) => {
      setTestResults((prev) => ({ ...prev, [vars.key]: res }));
    },
    onError: (err, vars) => {
      setTestResults((prev) => ({
        ...prev,
        [vars.key]: {
          ok: false,
          latency_ms: 0,
          error_type: "unknown",
          message: apiErrorMessage(err, "测试请求失败"),
        },
      }));
    },
  });

  function requestTest(key: string, payload: Record<string, unknown>) {
    if (testTarget) return;
    setTestTarget(key);
    setTestResults((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    runTest.mutate(
      { key, payload },
      {
        onSettled: () => setTestTarget(null),
      },
    );
  }

  // ---- 供应商表单 ----
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [draft, setDraft] = useState<ProviderDraft>(EMPTY_PROVIDER_DRAFT);
  const [formTouched, setFormTouched] = useState(false);
  const [formSaved, setFormSaved] = useState<AiProvider | null>(null);
  const [clearKeyConfirm, setClearKeyConfirm] = useState(false);
  const [deleteConfirm, setDeleteConfirm] = useState(false);

  const existing =
    editor?.mode === "edit"
      ? providers.find((p) => p.id === editor.id) ??
        (formSaved?.id === editor.id ? formSaved : undefined)
      : undefined;

  const liveErrors = formTouched ? validateProviderDraft(draft, existing) : {};

  function scrollToEditor() {
    window.setTimeout(() => {
      document.getElementById("ai-provider-editor")?.scrollIntoView({
        behavior: prefersReducedMotion() ? "auto" : "smooth",
        block: "start",
      });
    }, 30);
  }

  function resetEditorTransientState() {
    setFormTouched(false);
    setFormSaved(null);
    setClearKeyConfirm(false);
    setDeleteConfirm(false);
    saveProvider.reset();
    deleteProvider.reset();
    setTestResults((prev) => {
      const next = { ...prev };
      delete next.draft;
      return next;
    });
  }

  function openCreate() {
    resetEditorTransientState();
    setEditor({ mode: "create" });
    setDraft(EMPTY_PROVIDER_DRAFT);
    scrollToEditor();
  }

  function openEdit(p: AiProvider) {
    resetEditorTransientState();
    setEditor({ mode: "edit", id: p.id });
    setDraft({
      name: p.name,
      base_url: p.base_url,
      auth_mode: p.auth_mode === "x-api-key" ? "x-api-key" : "bearer",
      model: p.model,
      fast_model: p.fast_model,
      api_key: "",
      templateId: "custom",
    });
    scrollToEditor();
  }

  function closeEditor() {
    setEditor(null);
    setFormTouched(false);
    setClearKeyConfirm(false);
    setDeleteConfirm(false);
  }

  function updateDraft(patch: Partial<ProviderDraft>) {
    setFormSaved(null);
    setDraft((prev) => ({ ...prev, ...patch }));
  }

  function applyTemplate(templateId: string) {
    const tpl: AiTemplate | undefined = templates.find((t) => t.id === templateId);
    if (!tpl) {
      updateDraft({ templateId: "" });
      return;
    }
    updateDraft({
      templateId,
      name: tpl.name,
      base_url: tpl.base_url,
      auth_mode: tpl.auth_mode === "x-api-key" ? "x-api-key" : "bearer",
      model: tpl.model,
      fast_model: tpl.fast_model,
    });
  }

  function buildSavePayload(opts?: { clearKey?: boolean }): Record<string, unknown> | null {
    setFormTouched(true);
    const errors = validateProviderDraft(draft, existing, { ignoreKey: opts?.clearKey });
    if (Object.keys(errors).length > 0) return null;
    return {
      ...(existing ? { id: existing.id } : {}),
      name: draft.name.trim(),
      base_url: draft.base_url.trim(),
      auth_mode: draft.auth_mode,
      model: draft.model.trim(),
      fast_model: draft.fast_model.trim(),
      ...(draft.api_key.trim() ? { api_key: draft.api_key.trim() } : {}),
      ...(opts?.clearKey ? { clear_key: true } : {}),
    };
  }

  const saveProvider = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      api<{ provider: AiProvider; active: string }>("/ai/providers", {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["ai-providers"] });
      setFormSaved(res.provider);
      setEditor({ mode: "edit", id: res.provider.id });
      setDraft((prev) => ({ ...prev, api_key: "" }));
      setFormTouched(false);
      setClearKeyConfirm(false);
    },
  });

  function submitProvider(opts?: { clearKey?: boolean }) {
    const payload = buildSavePayload(opts);
    if (payload) saveProvider.mutate(payload);
  }

  function testEditor() {
    const keyTrim = draft.api_key.trim();
    if (!keyTrim && existing) {
      // 留空密钥 = 测试已保存配置（走 provider_id，避免读取/回显密钥）
      requestTest("draft", { provider_id: existing.id });
      return;
    }
    setFormTouched(true);
    const errors = validateProviderDraft(draft, existing);
    if (Object.keys(errors).length > 0) return;
    requestTest("draft", {
      base_url: draft.base_url.trim(),
      auth_mode: draft.auth_mode,
      model: draft.model.trim(),
      ...(keyTrim ? { api_key: keyTrim } : {}),
    });
  }

  const deleteProvider = useMutation({
    mutationFn: (id: string) =>
      api<{ ok: boolean; active: string }>(`/ai/providers/${encodeURIComponent(id)}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ai-providers"] });
      qc.invalidateQueries({ queryKey: ["settings"] });
      closeEditor();
    },
  });

  const anyTestRunning = testTarget !== null;

  return (
    <section id="settings-ai" className="scroll-mt-28 space-y-5 min-[900px]:scroll-mt-8">
      <SettingsCard
        title="AI 与模型 · 当前供应商"
        desc={
          <>
            当前供应商决定新研究任务使用的服务。研究任务用研究模型；韭菜叙事与研究确认单用快速模型（空 =
            继承研究模型）。切换只影响新任务，运行中的任务保持原服务。
            <span className="mt-1 block text-gold">
              测试连接会消耗少量额度（一次极小的 CLI 调用，最长约 60 秒）；同一时间只允许一个测试。
            </span>
          </>
        }
        headerRight={
          <button
            type="button"
            onClick={openCreate}
            className="border border-line bg-card px-3 py-1.5 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            + 新增供应商
          </button>
        }
      >
        {providersQ.isError && (
          <CardNotice tone="error">AI 供应商列表不可用：{apiErrorMessage(providersQ.error)}</CardNotice>
        )}
        {activate.isError && (
          <CardNotice tone="error">切换供应商失败：{apiErrorMessage(activate.error)}</CardNotice>
        )}
        {activeNotice && !activate.isError && <CardNotice tone="ok">{activeNotice}</CardNotice>}

        <div className="space-y-2">
          {providersQ.isPending && <p className="text-[12.5px] text-ink-soft">加载供应商…</p>}
          {providers.map((p) => {
            const isActive = activeId === p.id;
            const models = providerModelText(p, data);
            const testing = testTarget === `p:${p.id}`;
            return (
              <div key={p.id} className="border border-line bg-paper-deep/30">
                <div className="flex flex-col gap-2 px-3 py-3 min-[640px]:flex-row min-[640px]:items-start min-[640px]:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-display text-[14px] leading-5">{p.name}</span>
                      {isActive && (
                        <span className="border border-bear/50 bg-bear/5 px-1.5 py-0.5 text-[11px] leading-4 text-bear">
                          使用中
                        </span>
                      )}
                      <span className="text-[11px] text-ink-soft">
                        {p.is_builtin ? "内置" : AUTH_MODE_CN[p.auth_mode] ?? p.auth_mode}
                      </span>
                      {!p.is_builtin &&
                        (p.has_key ? (
                          <span className="text-[11px] text-bear">密钥 {p.key_hint}</span>
                        ) : (
                          <span className="text-[11px] text-gold">未保存密钥</span>
                        ))}
                    </div>
                    <div className="mt-1 break-all text-[11.5px] leading-5 text-ink-soft">
                      {p.is_builtin ? "继承宿主环境；无需 base URL / 密钥" : p.base_url}
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-x-4 gap-y-0.5 text-[11.5px] leading-5 text-ink-soft">
                      <span>
                        研究模型：<span className="text-ink">{models.research}</span>
                      </span>
                      <span>
                        快速模型：<span className="text-ink">{models.fast}</span>
                      </span>
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {!isActive && (
                      <button
                        type="button"
                        onClick={() => {
                          setActiveNotice(null);
                          activate.mutate(p.id);
                        }}
                        disabled={activate.isPending}
                        data-activate-provider={p.id}
                        className="border border-line bg-card px-2.5 py-1 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink disabled:opacity-50"
                      >
                        {activate.isPending && activate.variables === p.id ? "切换中…" : "设为当前"}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => requestTest(`p:${p.id}`, { provider_id: p.id })}
                      disabled={anyTestRunning || (!p.is_builtin && !p.has_key)}
                      title={!p.is_builtin && !p.has_key ? "请先保存 API Key 再测试" : undefined}
                      data-test-provider={p.id}
                      className="border border-line bg-card px-2.5 py-1 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {testing ? "测试中…" : "测试"}
                    </button>
                    {!p.is_builtin && (
                      <button
                        type="button"
                        onClick={() => openEdit(p)}
                        data-edit-provider={p.id}
                        className="border border-line bg-card px-2.5 py-1 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
                      >
                        编辑
                      </button>
                    )}
                  </div>
                </div>
                <TestResultLine result={testResults[`p:${p.id}`]} />
              </div>
            );
          })}
        </div>
      </SettingsCard>

      <SettingsCard
        title="跟随本机 Claude CLI（local）"
        desc="本机 CLI 的模型与命令只在当前供应商为「跟随本机 Claude CLI」时生效；测试使用已保存的配置。"
        headerRight={
          activeId === "local" ? (
            <span className="border border-bear/50 bg-bear/5 px-1.5 py-0.5 text-[11px] leading-4 text-bear">
              使用中
            </span>
          ) : (
            <span className="text-[11px] text-ink-soft">未使用</span>
          )
        }
        footer={
          <SaveBar
            dirty={!!localDirty}
            saving={saveLocal.isPending}
            onSave={() => local && saveLocal.mutate(local)}
            saved={localSaved}
            savedMessage="已保存，新任务生效；运行中的任务不受影响。"
            error={saveLocal.isError ? apiErrorMessage(saveLocal.error) : null}
            dataSave="ai-local"
          />
        }
      >
        {settingsQ.isError && (
          <CardNotice tone="error">设置不可用：{apiErrorMessage(settingsQ.error)}</CardNotice>
        )}
        <Field
          id="ai-local-model"
          label="研究模型（空 = 跟随本机 Claude CLI 配置）"
          hint="研究任务使用；例如 deepseek-flash。留空沿用 CLI 自带模型。"
        >
          <input
            id="ai-local-model"
            value={local?.claude_model ?? ""}
            onChange={(e) => {
              setLocal((prev) => (prev ? { ...prev, claude_model: e.target.value } : prev));
              setLocalSaved(false);
            }}
            placeholder="例如：deepseek-flash / 留空"
            className={INPUT_CLS}
          />
        </Field>
        <Field
          id="ai-local-fast-model"
          label="快速模型（空 = 继承研究模型）"
          hint="用于韭菜 LLM 叙事与研究确认单等轻量调用。"
        >
          <input
            id="ai-local-fast-model"
            value={local?.fast_model ?? ""}
            onChange={(e) => {
              setLocal((prev) => (prev ? { ...prev, fast_model: e.target.value } : prev));
              setLocalSaved(false);
            }}
            placeholder="留空 = 继承研究模型"
            className={INPUT_CLS}
          />
        </Field>

        <details className="border border-line bg-paper-deep/40 px-3 py-2">
          <summary className="cursor-pointer text-[12.5px] text-ink-soft">高级：Claude CLI 命令</summary>
          <div className="mt-3">
            <Field
              id="ai-local-cmd"
              label="Claude CLI 可执行命令"
              hint="仅在本机 CLI 模式使用；更换后下一次调用生效。"
            >
              <input
                id="ai-local-cmd"
                value={local?.claude_cmd ?? ""}
                onChange={(e) => {
                  setLocal((prev) => (prev ? { ...prev, claude_cmd: e.target.value } : prev));
                  setLocalSaved(false);
                }}
                placeholder="claude"
                className={INPUT_CLS}
              />
            </Field>
          </div>
        </details>

        <div className="flex flex-wrap items-center gap-3 border-t border-line/70 pt-3">
          <button
            type="button"
            onClick={() => requestTest("p:local", { provider_id: "local" })}
            disabled={anyTestRunning}
            data-test-provider="local"
            className="border border-line bg-card px-3 py-1.5 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
          >
            {testTarget === "p:local" ? "测试中…" : "测试本机 CLI 连接"}
          </button>
          <span className="text-[11.5px] leading-5 text-ink-soft">
            测试使用已保存的模型与 CLI；如需测试修改后的值，请先保存。
          </span>
        </div>
        <TestResultLine result={testResults["p:local"]} />
      </SettingsCard>

      {editor && (
        <SettingsCard
          id="ai-provider-editor"
          title={editor.mode === "create" ? "新增自定义供应商" : "编辑自定义供应商"}
          desc="Anthropic 兼容 v1：base URL 需为服务商提供的 Anthropic 端点；API Key 只写、不回显。"
          footer={
            <div className="space-y-2">
              {formSaved && (
                <CardNotice tone="ok">
                  已保存「{formSaved.name}」。密钥仅保留末四位（{formSaved.key_hint || "未设置"}）。
                  {formSaved.id !== activeId && (
                    <span className="ml-2 inline-flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => activate.mutate(formSaved.id)}
                        disabled={activate.isPending}
                        className="border border-bear/60 px-2 py-0.5 text-[11.5px] text-bear hover:bg-bear/10 disabled:opacity-50"
                      >
                        设为当前
                      </button>
                    </span>
                  )}
                </CardNotice>
              )}
              {saveProvider.isError && (
                <CardNotice tone="error">保存失败：{apiErrorMessage(saveProvider.error)}</CardNotice>
              )}
              {deleteProvider.isError && (
                <CardNotice tone="error">删除失败：{apiErrorMessage(deleteProvider.error)}</CardNotice>
              )}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => submitProvider()}
                    disabled={saveProvider.isPending}
                    data-save-provider
                    className="btn btn-primary disabled:cursor-wait"
                  >
                    {saveProvider.isPending ? "保存中…" : "保存供应商"}
                  </button>
                  <button
                    type="button"
                    onClick={testEditor}
                    disabled={anyTestRunning}
                    data-test-draft
                    className="btn btn-outline min-h-8 px-3 py-1.5 text-[12px] disabled:cursor-not-allowed"
                  >
                    {testTarget === "draft" ? "测试中…" : "测试连接"}
                  </button>
                  <button
                    type="button"
                    onClick={closeEditor}
                    className="px-2 py-1.5 text-[12px] text-ink-soft underline-offset-4 hover:text-ink hover:underline"
                  >
                    收起
                  </button>
                </div>
                {existing && !existing.is_builtin && (
                  <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                    {!deleteConfirm ? (
                      <button
                        type="button"
                        onClick={() => setDeleteConfirm(true)}
                        className="text-bull underline-offset-4 hover:underline"
                      >
                        删除该供应商…
                      </button>
                    ) : (
                      <>
                        <span className="text-bull">删除后当前任务不受影响；若正在使用将回退到本机 CLI。确认？</span>
                        <button
                          type="button"
                          onClick={() => deleteProvider.mutate(existing.id)}
                          disabled={deleteProvider.isPending}
                          data-confirm-delete-provider
                          className="border border-bull bg-bull px-2 py-0.5 text-[11.5px] text-paper hover:bg-bull/90 disabled:opacity-50"
                        >
                          {deleteProvider.isPending ? "删除中…" : "确认删除"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteConfirm(false)}
                          className="text-ink-soft hover:text-ink"
                        >
                          取消
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
              <p className="text-[11px] leading-5 text-ink-soft">
                {draft.api_key.trim()
                  ? "「测试连接」将使用当前表单草稿（不保存、不落盘）。"
                  : existing
                    ? "密钥留空时，「测试连接」测试已保存的供应商配置。"
                    : "填写 API Key 后可直接测试草稿，或先保存再测试。"}
              </p>
            </div>
          }
        >
          {editor.mode === "create" && (
            <Field
              id="ai-provider-template"
              label="从模板快速填充"
              hint="模板仅填充字段，不会自动保存或启用；模型名可按服务商文档修改。"
            >
              <select
                id="ai-provider-template"
                value={draft.templateId}
                onChange={(e) => applyTemplate(e.target.value)}
                className={SELECT_CLS}
              >
                <option value="">选择模板…</option>
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </Field>
          )}

          <div className="grid gap-4 min-[640px]:grid-cols-2">
            <Field id="ai-provider-name" label="名称" error={liveErrors.name}>
              <input
                id="ai-provider-name"
                value={draft.name}
                onChange={(e) => updateDraft({ name: e.target.value })}
                placeholder="例如：DeepSeek 主账号"
                className={INPUT_CLS}
              />
            </Field>
            <Field id="ai-provider-auth" label="鉴权方式" hint="Bearer → ANTHROPIC_AUTH_TOKEN；X-Api-Key → ANTHROPIC_API_KEY。">
              <select
                id="ai-provider-auth"
                value={draft.auth_mode}
                onChange={(e) =>
                  updateDraft({ auth_mode: e.target.value === "x-api-key" ? "x-api-key" : "bearer" })
                }
                className={SELECT_CLS}
              >
                <option value="bearer">Bearer</option>
                <option value="x-api-key">X-Api-Key</option>
              </select>
            </Field>
          </div>

          <Field
            id="ai-provider-base-url"
            label="Base URL"
            error={liveErrors.base_url}
            hint="必须是服务商提供的 Anthropic 兼容地址，例如 https://api.deepseek.com/anthropic。"
          >
            <input
              id="ai-provider-base-url"
              value={draft.base_url}
              onChange={(e) => updateDraft({ base_url: e.target.value })}
              placeholder="https://…/anthropic"
              className={INPUT_CLS}
              spellCheck={false}
            />
          </Field>

          <Field
            id="ai-provider-key"
            label={existing?.has_key ? "API Key（已保存，留空不修改）" : "API Key（只写，不回显）"}
            error={liveErrors.api_key}
            hint={
              existing?.has_key
                ? `当前密钥 ${existing.key_hint}；接口只返回掩码，不返回明文。`
                : "仅保存在本机 backend/data/secrets.json；页面只显示末四位提示。"
            }
          >
            <input
              id="ai-provider-key"
              type="password"
              autoComplete="new-password"
              value={draft.api_key}
              onChange={(e) => updateDraft({ api_key: e.target.value })}
              placeholder={existing?.has_key ? "留空 = 保留已保存密钥" : "粘贴服务商 API Key"}
              className={INPUT_CLS}
              spellCheck={false}
            />
          </Field>

          {existing?.has_key && (
            <div className="flex flex-wrap items-center gap-2 text-[11.5px] leading-5">
              {!clearKeyConfirm ? (
                <button
                  type="button"
                  onClick={() => setClearKeyConfirm(true)}
                  className="text-bull underline-offset-4 hover:underline"
                >
                  清除已保存密钥…
                </button>
              ) : (
                <>
                  <span className="text-bull">清除后需重新填写密钥才能调用该供应商，确认？</span>
                  <button
                    type="button"
                    onClick={() => submitProvider({ clearKey: true })}
                    disabled={saveProvider.isPending}
                    data-confirm-clear-key
                    className="border border-bull px-2 py-0.5 text-[11.5px] text-bull hover:bg-bull/5 disabled:opacity-50"
                  >
                    确认清除
                  </button>
                  <button
                    type="button"
                    onClick={() => setClearKeyConfirm(false)}
                    className="text-ink-soft hover:text-ink"
                  >
                    取消
                  </button>
                </>
              )}
            </div>
          )}

          <div className="grid gap-4 min-[640px]:grid-cols-2">
            <Field id="ai-provider-model" label="研究模型" error={liveErrors.model}>
              <input
                id="ai-provider-model"
                value={draft.model}
                onChange={(e) => updateDraft({ model: e.target.value })}
                placeholder="例如：deepseek-flash"
                className={INPUT_CLS}
                spellCheck={false}
              />
            </Field>
            <Field
              id="ai-provider-fast-model"
              label="快速模型（可选）"
              hint="留空 = 继承研究模型（也可用设置里的快速模型）。"
            >
              <input
                id="ai-provider-fast-model"
                value={draft.fast_model}
                onChange={(e) => updateDraft({ fast_model: e.target.value })}
                placeholder="留空 = 继承研究模型"
                className={INPUT_CLS}
                spellCheck={false}
              />
            </Field>
          </div>

          <TestResultLine result={testResults.draft} />

          {editor.mode === "edit" && existing && (
            <p className="text-[11px] leading-5 text-ink-soft">
              供应商 ID：<span className="num">{existing.id}</span>
              {existing.id === activeId ? " · 当前使用中" : " · 未启用"}
            </p>
          )}
        </SettingsCard>
      )}

    </section>
  );
}
