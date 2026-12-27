import type { ReactNode } from "react";
import { Badge, type BadgeTone } from "../ui/Badge";
import {
  bankAlertText,
  bankAlertTitle,
  bankAlertTone,
  bankFlagLabel,
  fmtRatioPct,
  type BankAlert,
} from "../../lib/bank";

/**
 * 银行估值页面共用小部件：
 * - 层标签（事实 / 假设 / 计算）——与接口 labels 的“事实/假设/计算”分层一致；
 * - A+H、stale、flags 徽标；
 * - 指标格（label / value / hint）。
 */

export type LayerKind = "fact" | "assume" | "calc";

const LAYER_META: Record<LayerKind, { label: string; tone: BadgeTone; title: string }> = {
  fact: {
    label: "事实",
    tone: "neutral",
    title: "事实（行情/报告，来自银行数据底座，不随假设改变）",
  },
  assume: {
    label: "假设",
    tone: "accent",
    title: "假设（默认值可调，每项标注来源）",
  },
  calc: {
    label: "计算",
    tone: "outline",
    title: "计算（纯函数复算，可手算复核）",
  },
};

export function LayerBadge({ kind, size = "sm" }: { kind: LayerKind; size?: "sm" | "md" }) {
  const m = LAYER_META[kind];
  return (
    <Badge tone={m.tone} size={size} title={m.title}>
      {m.label}
    </Badge>
  );
}

export function DualListedBadge({ aCode }: { aCode?: string | null }) {
  return (
    <Badge
      tone="outline"
      size="sm"
      title={`A+H 两地上市${aCode ? `（对应 A 股 ${aCode}）` : ""}；两地分别计价，不合并市值`}
    >
      A+H
    </Badge>
  );
}

export function StaleBadge({
  stale,
  reason,
  size = "sm",
}: {
  stale: boolean;
  reason?: string | null;
  size?: "sm" | "md";
}) {
  if (!stale) return null;
  return (
    <Badge tone="warning" size={size} title={reason ?? "数据陈旧，沿用上一快照"}>
      stale
    </Badge>
  );
}

export function NoDataBadge() {
  return (
    <Badge tone="warning" size="sm" title="尚无快照，请点击「刷新数据」">
      无数据
    </Badge>
  );
}

/** flags → 可读徽标（title 同时给出原始 flag 与说明）。 */
export function FlagBadges({ flags }: { flags: string[] | null | undefined }) {
  if (!flags || flags.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {flags.map((f) => {
        const label = bankFlagLabel(f);
        return (
          <Badge key={f} tone="neutral" size="sm" title={`flag: ${f}`}>
            {label}
          </Badge>
        );
      })}
    </div>
  );
}

/** 指标格：label / 数值 / 说明（单位与口径写清）。 */
export function MetricCell({
  label,
  value,
  hint,
  tone,
  attr,
  className = "",
}: {
  label: ReactNode;
  value: ReactNode;
  hint?: ReactNode;
  tone?: string;
  attr?: Record<string, string>;
  className?: string;
}) {
  return (
    <div className={`min-w-0 ${className}`} {...attr}>
      <dt className="text-[11px] leading-4 text-ink-soft">{label}</dt>
      <dd
        className="num mt-0.5 break-words text-[14px] font-semibold leading-5"
        style={tone ? { color: tone } : undefined}
      >
        {value}
      </dd>
      {hint != null && hint !== "" && (
        <div className="mt-0.5 break-words text-[11px] leading-4 text-ink-soft">{hint}</div>
      )}
    </div>
  );
}

/** 小号「缺失 / 未获取」占位（不写 0）。 */
export function MissingValue({ text = "—", hint = "未获取" }: { text?: string; hint?: string }) {
  return (
    <span className="inline-flex items-baseline gap-1 text-muted" title={hint}>
      <span>{text}</span>
      {hint && <span className="text-[10.5px] font-normal text-ink-soft">{hint}</span>}
    </span>
  );
}

/**
 * 告警徽标（行内 / 移动卡 / 详情告警条共用）：
 * - pb_low_percentile → accent（强调但不诱导交易，不用红色）；stale / missing_data → warning；
 * - alert_notes 原样小字展示；
 * - data-bank-alert=<code> 便于验证与自动化。
 */
export function BankAlertBadges({
  alerts,
  notes,
  className = "",
}: {
  alerts?: BankAlert[] | null;
  notes?: string[] | null;
  className?: string;
}) {
  const list = alerts ?? [];
  const noteList = notes ?? [];
  if (list.length === 0 && noteList.length === 0) return null;
  return (
    <div className={`flex flex-wrap items-center gap-1 ${className}`}>
      {list.map((a, i) => (
        <span
          key={`${a.code}-${i}`}
          data-bank-alert={a.code}
          className="inline-flex"
        >
          <Badge tone={bankAlertTone(a.code)} size="sm" title={bankAlertTitle(a)}>
            {bankAlertText(a)}
          </Badge>
        </span>
      ))}
      {noteList.length > 0 && (
        <span
          className="text-[10.5px] leading-4 text-ink-soft"
          data-bank-alert-notes
        >
          {noteList.join(" · ")}
        </span>
      )}
    </div>
  );
}

/** 详情页告警条：提示徽标 + 口径小字（阈值 / stale 原因 / 缺失字段 / alert_notes 原样）。 */
export function BankAlertBar({
  alerts,
  notes,
  className = "",
}: {
  alerts?: BankAlert[] | null;
  notes?: string[] | null;
  className?: string;
}) {
  const list = alerts ?? [];
  const noteList = notes ?? [];
  if (list.length === 0 && noteList.length === 0) return null;
  const hasPb = list.some((a) => a.code === "pb_low_percentile");
  const detailBits: string[] = [];
  for (const a of list) {
    if (a.code === "pb_low_percentile") {
      if (typeof a.threshold === "number" && Number.isFinite(a.threshold)) {
        detailBits.push(`近5年 PB 分位 ≤ ${fmtRatioPct(a.threshold, 0)} 阈值`);
      }
      if (a.note) detailBits.push(a.note);
    } else if (a.code === "stale") {
      if (a.reason) detailBits.push(a.reason);
    } else if (a.code === "missing_data") {
      if (a.label) detailBits.push(a.label);
      if (a.fields && a.fields.length) detailBits.push(`缺失字段：${a.fields.join("/")}`);
    } else if (a.note) {
      detailBits.push(a.note);
    }
  }
  for (const n of noteList) detailBits.push(n);
  const uniq = Array.from(new Set(detailBits.filter(Boolean)));
  return (
    <section
      data-bank-alert-bar
      className={`rounded-[var(--radius-control)] border px-3 py-2 ${
        hasPb ? "border-accent/35 bg-accent/[0.06]" : "border-warning/45 bg-warning/5"
      } ${className}`}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11.5px] font-medium text-ink">研究提示</span>
        {list.map((a, i) => (
          <span key={`${a.code}-${i}`} data-bank-alert={a.code} className="inline-flex">
            <Badge tone={bankAlertTone(a.code)} size="sm" title={bankAlertTitle(a)}>
              {bankAlertText(a)}
            </Badge>
          </span>
        ))}
      </div>
      {uniq.length > 0 && (
        <p className="mt-1 text-[11px] leading-4 text-ink-soft" data-bank-alert-notes>
          {uniq.join(" · ")}
        </p>
      )}
    </section>
  );
}

export function InlineNotice({
  tone = "info",
  children,
  className = "",
  attr,
}: {
  tone?: "ok" | "error" | "warn" | "info";
  children: ReactNode;
  className?: string;
  attr?: Record<string, string>;
}) {
  const cls =
    tone === "error"
      ? "border-danger/40 bg-danger/5 text-danger"
      : tone === "warn"
        ? "border-warning/45 bg-warning/5 text-ink-soft"
        : tone === "ok"
          ? "border-success/40 bg-success/5 text-ink-soft"
          : "border-line bg-paper-deep/50 text-ink-soft";
  return (
    <div
      role="status"
      className={`rounded-[var(--radius-control)] border px-3 py-2 text-[12px] leading-5 ${cls} ${className}`}
      {...attr}
    >
      {children}
    </div>
  );
}
