export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

export type ModuleItem = {
  id: string;
  name: string;
  seal: string;
  path: string;
  desc: string;
  /** 侧栏分组（/api/modules 新增字段；旧 API 缺失时前端用本地兜底清单） */
  group?: string;
  /** 组内排序（升序；缺失时回落本地兜底/组末） */
  order?: number;
};

export type HealthInfo = {
  status: string;
  version: string;
  time: string;
};

/** 从 api() 抛出的 "API <status>: <body>" 中提取可读错误（后端 detail.errors 优先）。 */
export function apiErrorMessage(err: unknown, fallback = "请求失败"): string {
  const raw = err instanceof Error ? err.message : String(err ?? "");
  const m = raw.match(/^API (\d+): ([\s\S]*)$/);
  if (!m) return raw || fallback;
  try {
    const data = JSON.parse(m[2]) as {
      detail?: string | { message?: string; errors?: Record<string, string> };
      message?: string;
    };
    const detail = data?.detail;
    if (typeof detail === "string" && detail) return detail;
    if (detail && typeof detail === "object") {
      if (detail.errors && typeof detail.errors === "object") {
        const joined = Object.values(detail.errors).filter(Boolean).join("；");
        if (joined) return joined;
      }
      if (detail.message) return String(detail.message);
    }
    if (typeof data?.message === "string" && data.message) return data.message;
  } catch {
    /* 非 JSON 错误体：退回到状态码文案 */
  }
  return `${fallback}（HTTP ${m[1]}）`;
}

// ---- 设置（GET/PUT /api/settings） ----
export type ScheduleTask = {
  enabled: boolean;
  time: string;
  retry_time: string | null;
  next_run: string | null;
  next_runs: string[];
  cron: string | null;
  retry_cron: string | null;
  retry_next_run: string | null;
  retry_next_runs: string[];
  env_overridden: boolean;
  env_overrides: string[];
  editable?: boolean;
  editable_fields?: string[];
  note?: string;
  /** 早版 + 多档重试（leek） */
  retry_times?: string[];
  retry_window_end?: string | null;
  /** 终版时点（dividend 22:45） */
  final_time?: string | null;
  final_next_run?: string | null;
  /** 资讯多时段（news） */
  afternoon_time?: string | null;
  afternoon_retry_time?: string | null;
  evening_time?: string | null;
  summary_enabled?: boolean;
  summary_time?: string | null;
  summary_retry_time?: string | null;
  summary_watchdog_enabled?: boolean | null;
  afternoon_next_run?: string | null;
  afternoon_retry_next_run?: string | null;
  evening_next_run?: string | null;
  evening_next_runs?: string[];
  summary_next_run?: string | null;
  summary_retry_next_run?: string | null;
  summary_next_runs?: string[];
  summary_retry_next_runs?: string[];
};

export type Schedules = {
  leek: ScheduleTask;
  national: ScheduleTask;
  dividend: ScheduleTask;
  /** 资讯同步（N1 后端已下发；旧后端缺省时前端隐藏该卡）。 */
  news?: ScheduleTask;
  /** 银行估值 16:15 自动行情刷新（P2-A 后端已下发；editable_fields=["enabled"]，time 固定只读）。 */
  banks?: ScheduleTask;
};

export type AppSettings = {
  vault_root: string;
  claude_cmd: string;
  claude_model: string;
  max_concurrent_research: number;
  research_timeout_min: number;
  default_research_mode: "quick" | "full";
  default_deliverables: string[];
  ai_provider: string;
  fast_model: string;
  leek_enabled: boolean;
  leek_catch_up: boolean;
  leek_llm_enabled: boolean;
  leek_cron: string;
  leek_llm_timeout_s?: number;
  national_team_enabled?: boolean;
  national_team_cron?: string;
  national_team_retry_cron?: string;
  backend_port: number;
  derived: Record<string, string | boolean>;
  concurrency_effective: number;
  concurrency_pending: number | null;
  concurrency_running: number;
  national_team?: {
    enabled: boolean;
    cron: string;
    retry_cron: string;
    env_overridden: boolean;
    env_overrides: string[];
    editable: boolean;
  };
  schedules?: Schedules;
};

// ---- AI 供应商（/api/ai/providers、/api/ai/test） ----
export type AiAuthMode = "bearer" | "x-api-key" | "inherit";

export type AiProvider = {
  id: string;
  name: string;
  base_url: string;
  auth_mode: AiAuthMode;
  model: string;
  fast_model: string;
  has_key: boolean;
  key_hint: string;
  is_builtin: boolean;
};

export type AiTemplate = {
  id: string;
  name: string;
  base_url: string;
  auth_mode: "bearer" | "x-api-key";
  model: string;
  fast_model: string;
};

export type AiProvidersResponse = {
  active: string;
  providers: AiProvider[];
  templates: AiTemplate[];
};

export type AiTestResult = {
  ok: boolean;
  latency_ms: number;
  error_type:
    | "cli_not_found"
    | "unauthorized"
    | "not_found"
    | "timeout"
    | "network"
    | "busy"
    | "unknown"
    | null;
  message?: string;
};
