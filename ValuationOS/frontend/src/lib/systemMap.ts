/**
 * 系统地图：类型、只读拉取、白名单目录 reveal、本地文档读取与复制辅助。
 * 原则：缺失数据保持 null（页面显示 —/未找到），不补 0；不渲染 file:// 链接。
 */
import { api } from "./api";

export type SystemMapRoot = {
  key: string;
  name: string;
  path: string;
  exists: boolean;
  open: boolean;
  contains_credentials: boolean;
  note: string | null;
};

export type SourceType = "official" | "third_party" | "local";

export type SystemMapSource = {
  name: string;
  /** 后端约定为 official | third_party | local；未知值原样保留。 */
  type: SourceType | string;
};

export type SystemMapRefresh = {
  auto: string | null;
  manual_api: string | null;
  catch_up: boolean;
};

export type SystemMapModule = {
  id: string;
  name: string;
  seal: string;
  path: string;
  desc: string;
  sources: SystemMapSource[];
  fallback: string | null;
  storage: string[];
  refresh: SystemMapRefresh;
  endpoints: string[];
  open_key: string | null;
};

export type SystemMapSubdir = {
  key: string;
  name: string;
  path: string;
  exists: boolean;
  file_count: number | null;
  bytes: number | null;
  backup_count: number | null;
  truncated: boolean;
  error: string | null;
};

export type SystemMapDbTable = {
  count: number | null;
  error: string | null;
};

export type SystemMapDb = {
  available: boolean;
  path: string | null;
  tables: Record<string, SystemMapDbTable>;
  error: string | null;
};

export type SystemMapLeekIndex = {
  date: string | null;
  status: string | null;
  html_url: string | null;
  png_url: string | null;
  online: boolean;
  in_ledger: boolean;
  note: string | null;
};

export type SystemMapNationalTeamIndex = {
  available: boolean;
  html_url: string | null;
  run_id: string | null;
  share_date: string | null;
  status: string | null;
  started_at: string | null;
  archive_path: string | null;
  note: string | null;
};

export type SystemMapReportIndexItem = {
  id: string;
  name: string;
  code: string | null;
  report_date: string | null;
  source: string | null;
  detail_url: string;
};

export type SystemMapReportsIndex = {
  latest: SystemMapReportIndexItem[];
  total: number | null;
  error: string | null;
};

export type SystemMapDoc = {
  key: string;
  name: string;
  path: string;
  exists: boolean;
  url: string;
};

export type SystemMap = {
  version: string;
  generated_at: string;
  notice: string;
  roots: SystemMapRoot[];
  modules: SystemMapModule[];
  stats: {
    subdirs: SystemMapSubdir[];
    db: SystemMapDb;
  };
  indexes: {
    leek: SystemMapLeekIndex;
    national_team: SystemMapNationalTeamIndex;
    reports: SystemMapReportsIndex;
    docs: SystemMapDoc[];
  };
};

export function fetchSystemMap(): Promise<SystemMap> {
  return api<SystemMap>("/system-map");
}

/** 带 HTTP 状态的动作错误（reveal / doc 读取共用）。 */
export class SystemMapActionError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "SystemMapActionError";
    this.status = status;
  }
}

function detailFromBody(text: string): string | null {
  try {
    const data = JSON.parse(text) as { detail?: unknown };
    if (typeof data?.detail === "string" && data.detail.trim()) return data.detail;
  } catch {
    /* 非 JSON 错误体 */
  }
  return null;
}

/**
 * 在资源管理器中打开白名单目录（仅用户点击触发；服务端要求 JSON + X-VOS-Action 头）。
 * 失败时抛出带 status 的 SystemMapActionError（400 未知 key/缺头、403 不可打开、404 不存在、500 打开失败）。
 */
export async function revealPath(key: string): Promise<void> {
  const res = await fetch("/api/system-map/reveal", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-VOS-Action": "reveal",
    },
    body: JSON.stringify({ key }),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    const detail = detailFromBody(text);
    const fallback =
      res.status === 403
        ? "该项不可打开（可能包含凭据），请复制路径后手动打开"
        : res.status === 404
          ? "路径不存在（目录可能已移动或删除）"
          : res.status === 500
            ? "打开失败，请复制路径后在资源管理器中打开"
            : `打开目录失败（HTTP ${res.status}）`;
    throw new SystemMapActionError(res.status, detail ?? fallback);
  }
}

/** 读取白名单本地文档的 API 文本（md/txt）。 */
export async function fetchSystemMapDoc(url: string): Promise<string> {
  const res = await fetch(url);
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    const detail = detailFromBody(body);
    const fallback =
      res.status === 403
        ? "该文档不可查看"
        : res.status === 404
          ? "文档不存在（可能已移动或删除）"
          : `读取文档失败（HTTP ${res.status}）`;
    throw new SystemMapActionError(res.status, detail ?? fallback);
  }
  return res.text();
}

/**
 * 复制路径：优先 navigator.clipboard；失败返回 false，
 * 由界面提示用户手动选中已渲染的路径文本（路径始终可选中，不用 0 或假的“已复制”）。
 */
export async function copyPath(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* 权限或安全上下文限制：走手动选择兜底 */
  }
  return false;
}

/** 人类可读字节：缺失为 —；保留一位小数（≥100 时取整）。 */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"] as const;
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const shown = value >= 100 ? value.toFixed(0) : value.toFixed(1);
  return `${shown} ${units[unit]}`;
}

/** 计数：缺失保持 —，绝不显示 0 代替缺失。 */
export function formatCount(count: number | null | undefined): string {
  if (count == null || !Number.isFinite(count)) return "—";
  return count.toLocaleString("zh-CN");
}
