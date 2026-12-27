import {
  fmtNum,
  fmtRatioPct,
  fmtSignedRatioPct,
  type BankScenario,
  type BankScenarioAnchor,
  type BankValuationResp,
} from "../../lib/bank";
import { Badge } from "../ui/Badge";

/**
 * 三情景（悲观 / 基准 / 乐观）：默认在基准上 ROE±2pp、Ke∓0.5pp、g±0.5pp（source=default_delta），
 * 基准情景与上方当前假设一致（source=same_as_base）。仅展示接口返回值，不改事实区。
 */

const SCENARIO_ORDER: Array<"conservative" | "base" | "optimistic"> = [
  "conservative",
  "base",
  "optimistic",
];

const ANCHOR_KEYS = ["pb_roe", "ri", "ddm"] as const;
const ANCHOR_SHORT_LABEL: Record<string, string> = { pb_roe: "PB–ROE", ri: "RI", ddm: "DDM" };

function scenarioSourceLabel(source: string | null | undefined): string {
  if (source === "default_delta") return "基准±默认偏移";
  if (source === "same_as_base") return "同基准";
  return source ?? "—";
}

function anchorText(a: BankScenarioAnchor | undefined): { ok: boolean; value: string; margin: string; reason: string } {
  if (!a || !a.applicable || typeof a.value !== "number" || !Number.isFinite(a.value)) {
    return { ok: false, value: "不适用", margin: "", reason: a?.reason ?? "不适用" };
  }
  return {
    ok: true,
    value: fmtNum(a.value, 2),
    margin: fmtSignedRatioPct(a.margin, 1),
    reason: "",
  };
}

function AssumptionLine({ s }: { s: BankScenario | undefined }) {
  const a = s?.assumptions ?? {};
  return (
    <span className="text-[11px] leading-4 text-ink-soft">
      ROE <b className="num text-ink">{fmtRatioPct(a.roe, 1)}</b> · Ke{" "}
      <b className="num text-ink">{fmtRatioPct(a.ke, 1)}</b> · g{" "}
      <b className="num text-ink">{fmtRatioPct(a.g, 1)}</b> · 支付率{" "}
      <b className="num text-ink">{fmtRatioPct(a.payout, 1)}</b>
    </span>
  );
}

export function BankScenariosTable({
  scenarios,
}: {
  scenarios: BankValuationResp["scenarios"] | null | undefined;
}) {
  if (!scenarios) {
    return (
      <p className="rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-3 py-2 text-[11.5px] text-ink-soft">
        三情景暂不可用。
      </p>
    );
  }
  const items = SCENARIO_ORDER.map((k) => ({ key: k, s: scenarios[k] })).filter(
    (x): x is { key: (typeof SCENARIO_ORDER)[number]; s: BankScenario } => !!x.s,
  );
  if (items.length === 0) {
    return (
      <p className="rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-3 py-2 text-[11.5px] text-ink-soft">
        三情景暂不可用。
      </p>
    );
  }
  return (
    <div data-bank-scenarios>
      {/* 桌面表格 */}
      <div className="hidden overflow-x-auto min-[720px]:block">
        <table className="ledger-table w-full">
          <thead>
            <tr>
              <th>情景</th>
              <th>假设（ROE / Ke / g / 支付率）</th>
              <th className="text-right">PB–ROE</th>
              <th className="text-right">RI</th>
              <th className="text-right">DDM</th>
            </tr>
          </thead>
          <tbody>
            {items.map(({ key, s }) => (
              <tr key={key}>
                <td className="whitespace-nowrap">
                  <div className="flex items-center gap-1.5">
                    <span className="font-medium">{s.label}</span>
                    {key === "base" && (
                      <Badge tone="accent" size="sm">
                        同当前
                      </Badge>
                    )}
                  </div>
                  <div className="text-[10.5px] text-ink-soft">{scenarioSourceLabel(s.source)}</div>
                </td>
                <td>
                  <AssumptionLine s={s} />
                </td>
                {ANCHOR_KEYS.map((ak) => {
                  const a = s.anchors?.[ak];
                  const t = anchorText(a);
                  return (
                    <td
                      key={ak}
                      className="num text-right"
                      title={!t.ok ? t.reason : undefined}
                      data-bank-scenario-cell={`${key}:${ak}`}
                    >
                      {t.ok ? (
                        <>
                          <div className="font-semibold">{t.value}</div>
                          <div className="text-[10.5px] font-normal text-ink-soft">
                            安全边际 {t.margin}
                          </div>
                        </>
                      ) : (
                        <span className="font-normal text-muted">不适用</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 移动卡片 */}
      <div className="space-y-2 min-[720px]:hidden">
        {items.map(({ key, s }) => (
          <div
            key={key}
            className="min-w-0 rounded-[var(--radius-control)] border border-panel-line/80 bg-panel-soft px-3 py-2.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5">
              <span className="flex items-center gap-1.5">
                <span className="text-[13px] font-medium">{s.label}</span>
                {key === "base" && (
                  <Badge tone="accent" size="sm">
                    同当前
                  </Badge>
                )}
              </span>
              <span className="text-[10.5px] text-ink-soft">{scenarioSourceLabel(s.source)}</span>
            </div>
            <div className="mt-1">
              <AssumptionLine s={s} />
            </div>
            <div className="mt-2 grid grid-cols-3 gap-2 border-t border-panel-line/60 pt-1.5">
              {ANCHOR_KEYS.map((ak) => {
                const a = s.anchors?.[ak];
                const t = anchorText(a);
                return (
                  <div key={ak} className="min-w-0" data-bank-scenario-cell={`${key}:${ak}`}>
                    <div className="text-[10.5px] leading-4 text-ink-soft">
                      {ANCHOR_SHORT_LABEL[ak]}
                    </div>
                    {t.ok ? (
                      <>
                        <div className="num text-[13px] font-semibold leading-5">{t.value}</div>
                        <div className="num text-[10.5px] leading-4 text-ink-soft">
                          {t.margin}
                        </div>
                      </>
                    ) : (
                      <div className="text-[11.5px] leading-5 text-muted" title={t.reason}>
                        不适用
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11px] leading-4 text-ink-soft">
        三情景只改变假设，不改变事实区原始数据；默认偏移：悲观 ROE−2pp / Ke+0.5pp / g−0.5pp，乐观相反。
      </p>
    </div>
  );
}
