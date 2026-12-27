import { fmtNum, type BankSensitivity } from "../../lib/bank";

/**
 * 3×3 敏感性网格（PB–ROE 每股价值；行=可持续 ROE ±2pp，列=Ke ±1pp）。
 * 不可用格显示「—」并以 title/脚注给出原因（不输出 NaN/Infinity）。
 */
export function BankSensitivityGrid({ grid }: { grid: BankSensitivity | null | undefined }) {
  const rows = grid?.rows ?? [];
  const cols = grid?.cols ?? [];
  if (!grid || rows.length === 0 || cols.length === 0) {
    return (
      <p className="rounded-[var(--radius-control)] border border-line bg-paper-deep/40 px-3 py-2 text-[11.5px] text-ink-soft">
        敏感性网格不可用（缺少 BPS/ROE 等假设）。
      </p>
    );
  }
  const base = grid.base ?? {};
  const isBase = (a: number | null | undefined, b: number | null | undefined) =>
    typeof a === "number" && typeof b === "number" && Math.abs(a - b) < 1e-6;
  const reasons = new Set<string>();
  for (const row of grid.cells ?? []) {
    for (const cell of row ?? []) {
      if (!cell?.applicable && cell?.reason) reasons.add(cell.reason);
    }
  }
  return (
    <div data-bank-sensitivity>
      {grid.formula && <p className="text-[11px] leading-4 text-ink-soft">{grid.formula}</p>}
      <div className="mt-2 overflow-x-auto">
        <table className="ledger-table w-full">
          <thead>
            <tr>
              <th>ROE \ Ke</th>
              {cols.map((c, j) => (
                <th key={j} className="text-right">
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td className="whitespace-nowrap text-[11.5px] text-ink-soft">ROE {r.label}</td>
                {cols.map((c, j) => {
                  const cell = grid.cells?.[i]?.[j];
                  const ok =
                    !!cell?.applicable &&
                    typeof cell.value === "number" &&
                    Number.isFinite(cell.value);
                  const baseCell = isBase(r.roe, base.roe) && isBase(c.ke, base.ke);
                  const title = !ok
                    ? cell?.reason ?? "不适用"
                    : baseCell
                      ? "基准格（当前假设）"
                      : undefined;
                  return (
                    <td
                      key={j}
                      data-bank-sens-cell={ok ? "ok" : "na"}
                      className={`num text-right ${
                        baseCell && ok ? "bg-accent/10 font-semibold text-accent" : ""
                      }`}
                      title={title}
                    >
                      {ok ? fmtNum(cell.value, 2) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {reasons.size > 0 && (
        <p className="mt-1.5 text-[11px] leading-4 text-ink-soft">
          「—」不可用格：{Array.from(reasons).join("；")}
        </p>
      )}
    </div>
  );
}
