import {
  assumptionSourceLabel,
  fmtRatioPct,
  type BankAssumptionEntry,
} from "../../lib/bank";
import { Badge, type BadgeTone } from "../ui/Badge";
import { Panel } from "../ui/Panel";
import { InlineNotice, LayerBadge } from "./common";

/**
 * 个股估值卡 · 假设区：
 * - 可持续 ROE / Ke / g / 支付率 + BPS / EPS / DPS 可改；
 * - 每项标来源（报告值默认 / 默认假设 / 用户输入 / 无效）；默认值来自 detail.defaults；
 * - 自动重算（父级防抖调用 POST /api/banks/valuation）+ 「计算」立即重算 + 「重置为默认」。
 */

export type FieldKey = "roe" | "ke" | "g" | "payout" | "bps" | "eps" | "dps";

export type AssumptionInputs = Record<FieldKey, string>;
export type AssumptionDirty = Partial<Record<FieldKey, boolean>>;

export const ASSUMPTION_FIELD_KEYS: readonly FieldKey[] = [
  "roe",
  "ke",
  "g",
  "payout",
  "bps",
  "eps",
  "dps",
];

export const PERCENT_FIELD_KEYS: readonly FieldKey[] = ["roe", "ke", "g", "payout"];

type FieldMeta = {
  key: FieldKey;
  label: string;
  unit: "%" | "每股";
  percent: boolean;
  note?: string;
};

export const ASSUMPTION_FIELDS: readonly FieldMeta[] = [
  {
    key: "roe",
    label: "可持续 ROE",
    unit: "%",
    percent: true,
    note: "报告值非预测，可改为情景假设",
  },
  {
    key: "ke",
    label: "要求回报 Ke",
    unit: "%",
    percent: true,
    note: "须满足 Ke > g",
  },
  {
    key: "g",
    label: "永续增长 g",
    unit: "%",
    percent: true,
    note: "须满足 Ke > g 且 ROE > g",
  },
  {
    key: "payout",
    label: "支付率",
    unit: "%",
    percent: true,
    note: "缺失时默认 30%",
  },
  { key: "bps", label: "BPS 每股净资产", unit: "每股", percent: false, note: "可改" },
  { key: "eps", label: "EPS（年报）", unit: "每股", percent: false, note: "用于 DDM / PE 交叉校验，可改" },
  { key: "dps", label: "DPS（年度）", unit: "每股", percent: false, note: "报价币种，可改" },
];

export type ParsedField =
  | { state: "ok"; value: number }
  | { state: "empty" }
  | { state: "invalid" };

/** 解析输入框文本：允许 ""（留空=沿用默认）、数字、可带 % 与千分位。 */
export function parseFieldInput(raw: string): ParsedField {
  const t = raw.trim().replace(/[,，%\s]/g, "");
  if (t === "") return { state: "empty" };
  const n = Number(t);
  if (!Number.isFinite(n)) return { state: "invalid" };
  return { state: "ok", value: n };
}

export function toDecimal(key: FieldKey, n: number): number {
  const v = PERCENT_FIELD_KEYS.includes(key) ? n / 100 : n;
  return Math.round(v * 1e8) / 1e8;
}

/** 默认假设 → 输入框文本（百分比字段 ×100；节点四舍五入到 4 位小数）。 */
export function initAssumptionInputs(
  defaults: Record<string, BankAssumptionEntry> | null | undefined,
): AssumptionInputs {
  const out = {} as AssumptionInputs;
  for (const key of ASSUMPTION_FIELD_KEYS) {
    const v = defaults?.[key]?.value;
    if (v == null || typeof v !== "number" || !Number.isFinite(v)) {
      out[key] = "";
      continue;
    }
    const shown = PERCENT_FIELD_KEYS.includes(key) ? v * 100 : v;
    out[key] = String(Math.round(shown * 10000) / 10000);
  }
  return out;
}

function sourceTone(source: string | null | undefined, invalid: boolean): BadgeTone {
  if (invalid) return "warning";
  if (source === "input") return "accent";
  if (source === "missing") return "warning";
  if (source === "default") return "outline";
  return "neutral";
}

export function BankAssumptionsPanel({
  inputs,
  dirty,
  used,
  defaults,
  keRange,
  defaultsNote,
  missing,
  formulaVersion,
  pending,
  calcLabel,
  onInput,
  onReset,
  onCalc,
}: {
  inputs: AssumptionInputs;
  dirty: AssumptionDirty;
  used?: Record<string, BankAssumptionEntry>;
  defaults?: Record<string, BankAssumptionEntry>;
  keRange?: [number, number] | null;
  defaultsNote?: string | null;
  missing?: string[];
  formulaVersion?: string | null;
  pending: boolean;
  calcLabel: string;
  onInput: (key: FieldKey, value: string) => void;
  onReset: () => void;
  onCalc: () => void;
}) {
  return (
    <Panel
      title={
        <span className="flex flex-wrap items-center gap-2">
          假设区
          <LayerBadge kind="assume" />
        </span>
      }
      sub={
        defaultsNote ??
        "默认假设：Ke 10%（参考区间 9.5–11.5%）、g 3%、可持续 ROE=最新年报报告值（需可持续化）、支付率=最新完整年度或 30%。全部可改、可重置。"
      }
      action={
        <span className="text-[11px] text-ink-soft">
          修改后自动重算（450ms 防抖）
        </span>
      }
    >
      <div data-bank-assumptions>
        <div className="grid grid-cols-4 gap-x-3 gap-y-3 max-[900px]:grid-cols-2 max-[520px]:grid-cols-1">
          {ASSUMPTION_FIELDS.map((f) => {
            const parsed = parseFieldInput(inputs[f.key]);
            const invalid = parsed.state === "invalid";
            const localDirty = !!dirty[f.key] && parsed.state === "ok";
            const src = invalid
              ? "invalid"
              : localDirty
                ? "input"
                : used?.[f.key]?.source ?? defaults?.[f.key]?.source ?? null;
            const srcText = invalid
              ? "无效"
              : localDirty
                ? "用户输入"
                : assumptionSourceLabel(src);
            const apiLabel = localDirty
              ? "用户输入（覆盖默认值）"
              : used?.[f.key]?.label ?? defaults?.[f.key]?.label ?? null;
            const inputId = `bank-assume-${f.key}`;
            return (
              <div key={f.key} className="min-w-0" data-bank-field={f.key}>
                <label htmlFor={inputId} className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium leading-5">
                    {f.label}
                    <span className="ml-1 text-[11px] font-normal text-ink-soft">
                      {f.unit === "%" ? "（%）" : "（每股）"}
                    </span>
                  </span>
                  <Badge tone={sourceTone(src, invalid)} size="sm" title={`来源：${srcText}`}>
                    {srcText}
                  </Badge>
                </label>
                <input
                  id={inputId}
                  data-bank-input={f.key}
                  type="text"
                  inputMode="decimal"
                  autoComplete="off"
                  spellCheck={false}
                  className="control num mt-1"
                  style={invalid ? { borderColor: "var(--color-danger)" } : undefined}
                  value={inputs[f.key]}
                  placeholder={parsed.state === "empty" ? "留空=沿用默认" : undefined}
                  aria-label={`${f.label}（${f.unit === "%" ? "百分数" : "每股"}）`}
                  aria-invalid={invalid || undefined}
                  onChange={(e) => onInput(f.key, e.target.value)}
                />
                {invalid ? (
                  <span className="mt-1 block text-[11px] leading-4 text-danger">
                    请输入有效数字（留空则沿用默认）
                  </span>
                ) : (
                  <span className="mt-1 block break-words text-[11px] leading-4 text-ink-soft">
                    {apiLabel ??
                      (f.key === "ke" && keRange && keRange.length === 2
                        ? `默认假设（参考区间 ${fmtRatioPct(keRange[0], 1)}–${fmtRatioPct(keRange[1], 1)}）`
                        : f.note ?? "")}
                    {f.note ? ` · ${f.note}` : ""}
                  </span>
                )}
              </div>
            );
          })}
        </div>

        {missing && missing.length > 0 && (
          <InlineNotice tone="warn" className="mt-3" attr={{ "data-bank-missing": missing.join(",") }}>
            缺失假设/事实：{missing.join("、")}（缺失项相关锚将显示「不适用」，不以 0 代替）。
          </InlineNotice>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-panel-line/70 pt-3">
          <button
            type="button"
            data-bank-calc
            className="btn btn-primary btn-sm"
            onClick={onCalc}
            disabled={pending}
          >
            计算
          </button>
          <button
            type="button"
            data-bank-reset
            className="btn btn-outline btn-sm"
            onClick={onReset}
          >
            重置为默认
          </button>
          <span className="text-[11px] text-ink-soft" data-bank-calc-status>
            {pending ? "计算中…" : calcLabel}
          </span>
          {formulaVersion && (
            <span className="ml-auto text-[11px] text-ink-soft">公式版本 {formulaVersion}</span>
          )}
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink-soft">
          <span className="inline-flex items-center gap-1">
            <LayerBadge kind="fact" /> 报告值默认（fact_default）
          </span>
          <span className="inline-flex items-center gap-1">
            <LayerBadge kind="assume" /> 默认假设（default）/ 用户输入（input）
          </span>
          <span className="inline-flex items-center gap-1">
            <LayerBadge kind="calc" /> 纯函数复算（不自动加权）
          </span>
        </div>
      </div>
    </Panel>
  );
}
