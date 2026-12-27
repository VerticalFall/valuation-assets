import { Link } from "react-router-dom";
import {
  fmtNum,
  fmtRatioPct,
  fmtDay,
  peKindLabel,
  type BankRow,
} from "../../lib/bank";
import { toneColor, toneFromPercentile } from "../../lib/tone";
import { BankAlertBadges, DualListedBadge, NoDataBadge, StaleBadge } from "./common";

/**
 * 银行总览列表：
 * - 桌面（≥900px）：账本表格（名称/代码/类别 · 现价 · PB · PE(口径) · 股息率 · ROE · BPS · 5年PB分位 · 数据日 · 估值入口）；
 * - 移动（<900px）：卡片列表，无横向滚动；
 * - 缺失一律「—」（不写 0）；A+H 标徽标、不合并；stale 标徽标；
 * - 每行「关注」星标（data-bank-watch）+ 研究提示徽标（data-bank-alert，pb_low_percentile 用 accent）。
 */

function pbKindTitle(pbKind: string | null): string | undefined {
  if (pbKind === "computed") return "PB 自算（股价×汇率÷BPS）";
  if (pbKind === "vendor") return "PB 来自行情源";
  return undefined;
}

function peCell(row: BankRow) {
  const kind = peKindLabel(row.pe_kind);
  if (row.pe == null || !Number.isFinite(row.pe)) {
    return <span className="text-muted">—</span>;
  }
  return (
    <span className="inline-flex items-baseline justify-end gap-1">
      <span className="num">{fmtNum(row.pe, 2)}</span>
      {kind && (
        <span
          className="text-[10px] leading-none text-ink-soft"
          title={`PE 口径：${kind}（由 pe_kind 标注）`}
        >
          {kind}
        </span>
      )}
    </span>
  );
}

function PctilCell({ row }: { row: BankRow }) {
  const p = row.pb_pct_5y;
  const tone = toneFromPercentile(typeof p === "number" ? p * 100 : null);
  return (
    <span
      className="num inline-flex items-baseline gap-1"
      title={
        row.pb_hist_median != null
          ? `近 5 年 PB 分位 ${fmtRatioPct(p, 1)}（中位 ${fmtNum(row.pb_hist_median, 2)}）`
          : "近 5 年 PB 分位（历史序列未获取）"
      }
      style={p != null ? { color: toneColor(tone) } : undefined}
    >
      {fmtRatioPct(p, 1)}
    </span>
  );
}

function openLabel(row: BankRow): string {
  return `查看 ${row.name}（${row.code}）估值`;
}

function WatchButton({
  row,
  pending,
  onToggleWatch,
}: {
  row: BankRow;
  pending: boolean;
  onToggleWatch?: (row: BankRow) => void;
}) {
  const watched = !!row.watched;
  return (
    <button
      type="button"
      data-bank-watch={row.code}
      data-bank-watched={watched ? "true" : "false"}
      aria-pressed={watched}
      aria-label={watched ? `取消关注 ${row.name}` : `关注 ${row.name}`}
      title={watched ? "已关注 · 点击取消关注" : "点击关注（可配合「只看关注」筛选）"}
      disabled={pending}
      onClick={(e) => {
        e.stopPropagation();
        onToggleWatch?.(row);
      }}
      className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-[var(--radius-chip)] border text-[12px] leading-none transition-colors disabled:opacity-40 ${
        watched
          ? "border-accent/50 bg-accent/10 text-accent"
          : "border-line text-ink-soft hover:border-accent/60 hover:text-accent"
      }`}
    >
      <span aria-hidden>{watched ? "★" : "☆"}</span>
    </button>
  );
}

export function BankOverviewTable({
  rows,
  onOpen,
  onToggleWatch,
  watchPending,
}: {
  rows: BankRow[];
  onOpen?: (row: BankRow) => void;
  onToggleWatch?: (row: BankRow) => void;
  /** 正在提交关注请求的标的 key（market:code），期间禁用对应星标避免重复提交 */
  watchPending?: string | null;
}) {
  return (
    <>
      {/* 桌面：账本表格 */}
      <div className="hidden min-[900px]:block">
        <div className="overflow-x-auto">
          <table className="ledger-table w-full min-w-[800px]">
            <thead>
              <tr>
                <th>名称 / 代码 / 类别</th>
                <th className="text-right">现价</th>
                <th className="text-right">PB</th>
                <th className="text-right">PE</th>
                <th className="text-right">股息率</th>
                <th className="text-right">ROE（年报）</th>
                <th className="text-right">BPS</th>
                <th className="text-right">5年PB分位</th>
                <th>数据日</th>
                <th className="text-right">估值</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={`${r.market}-${r.code}`}
                  data-bank-row={r.code}
                  data-market={r.market}
                  data-name={r.name}
                  data-category={r.category}
                  data-watched={r.watched ? "true" : "false"}
                  data-stale={r.stale ? "true" : undefined}
                  data-dual={r.dual_listed ? "true" : undefined}
                  className="cursor-pointer"
                  onClick={() => onOpen?.(r)}
                >
                  <td>
                    <div className="flex min-w-0 items-start gap-1.5">
                      <WatchButton
                        row={r}
                        pending={watchPending === `${r.market}:${r.code}`}
                        onToggleWatch={onToggleWatch}
                      />
                      <div className="min-w-0">
                        <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5">
                          <Link
                            to={`/banks/${r.market}/${r.code}`}
                            className="font-medium transition-colors hover:text-accent"
                            title={openLabel(r)}
                            onClick={(e) => e.stopPropagation()}
                          >
                            {r.name}
                          </Link>
                          <span className="num text-[11px] text-ink-soft">{r.code}</span>
                          {r.dual_listed && <DualListedBadge aCode={r.a_code} />}
                          {r.stale && <StaleBadge stale reason={r.stale_reason} />}
                          {!r.has_data && <NoDataBadge />}
                        </div>
                        <div className="mt-0.5 text-[11px] leading-4 text-ink-soft">{r.category}</div>
                        <BankAlertBadges
                          alerts={r.alerts}
                          notes={r.alert_notes}
                          className="mt-1"
                        />
                      </div>
                    </div>
                  </td>
                  <td className="num text-right" title={r.currency}>
                    {fmtNum(r.price, 2)}
                  </td>
                  <td className="num text-right" title={pbKindTitle(r.pb_kind)}>
                    {fmtNum(r.pb, 2)}
                  </td>
                  <td className="text-right">{peCell(r)}</td>
                  <td className="num text-right">{fmtRatioPct(r.dividend_yield, 2)}</td>
                  <td className="num text-right" title={r.roe_basis ?? undefined}>
                    {fmtRatioPct(r.roe, 2)}
                  </td>
                  <td className="num text-right">{fmtNum(r.bps, 2)}</td>
                  <td className="text-right">
                    <PctilCell row={r} />
                  </td>
                  <td className="num text-[11.5px] whitespace-nowrap">
                    {fmtDay(r.price_date)}
                    {r.stale && r.stale_reason && (
                      <span className="block max-w-[150px] truncate text-[10.5px] font-normal text-warning" title={r.stale_reason}>
                        {r.stale_reason}
                      </span>
                    )}
                  </td>
                  <td className="text-right">
                    <Link
                      to={`/banks/${r.market}/${r.code}`}
                      className="inline-flex items-center gap-0.5 whitespace-nowrap text-[11.5px] text-accent hover:underline"
                      aria-label={openLabel(r)}
                      onClick={(e) => e.stopPropagation()}
                    >
                      估值
                      <span aria-hidden>→</span>
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] leading-4 text-ink-soft">
          点击任意行进入个股估值卡；星标可关注/取消关注（配合「只看关注」筛选）；研究提示仅为提示，不构成买卖建议；
          A+H 同一发行人按市场拆两行、分别计价（不合并市值）；PE 按 pe_kind 标注（TTM / 动态）；缺失显示「—」，不写 0。
        </p>
      </div>

      {/* 移动：卡片列表（无横向滚动） */}
      <ul className="space-y-2 min-[900px]:hidden">
        {rows.map((r) => (
          <li key={`${r.market}-${r.code}`} className="relative">
            <div
              data-bank-mobile-card={r.code}
              data-market={r.market}
              data-name={r.name}
              data-category={r.category}
              data-watched={r.watched ? "true" : "false"}
              data-stale={r.stale ? "true" : undefined}
              data-dual={r.dual_listed ? "true" : undefined}
              role="link"
              tabIndex={0}
              aria-label={openLabel(r)}
              onClick={() => onOpen?.(r)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onOpen?.(r);
                }
              }}
              className="lift block min-w-0 cursor-pointer rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3 shadow-panel"
            >
              <div className="flex min-w-0 items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                    <WatchButton
                      row={r}
                      pending={watchPending === `${r.market}:${r.code}`}
                      onToggleWatch={onToggleWatch}
                    />
                    <Link
                      to={`/banks/${r.market}/${r.code}`}
                      className="text-[13.5px] font-medium transition-colors hover:text-accent"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {r.name}
                    </Link>
                    <span className="num text-[11px] text-ink-soft">{r.code}</span>
                    {r.dual_listed && <DualListedBadge aCode={r.a_code} />}
                    {r.stale && <StaleBadge stale reason={r.stale_reason} />}
                    {!r.has_data && <NoDataBadge />}
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-soft">
                    {r.category} · 报告期 {fmtDay(r.report_period)}
                  </div>
                  <BankAlertBadges alerts={r.alerts} notes={r.alert_notes} className="mt-1" />
                </div>
                <div className="shrink-0 text-right">
                  <div className="num text-[15px] font-semibold leading-5">{fmtNum(r.price, 2)}</div>
                  <div className="num text-[10.5px] leading-4 text-ink-soft">{fmtDay(r.price_date)}</div>
                </div>
              </div>
              <div className="mt-2 grid grid-cols-4 gap-x-2 gap-y-1.5">
                <div className="min-w-0">
                  <div className="text-[10.5px] leading-4 text-ink-soft">PB</div>
                  <div className="num text-[12.5px] font-medium" title={pbKindTitle(r.pb_kind)}>
                    {fmtNum(r.pb, 2)}
                  </div>
                </div>
                <div className="min-w-0">
                  <div className="text-[10.5px] leading-4 text-ink-soft">PE{peKindLabel(r.pe_kind) ? `(${peKindLabel(r.pe_kind)})` : ""}</div>
                  <div className="num text-[12.5px] font-medium">{fmtNum(r.pe, 2)}</div>
                </div>
                <div className="min-w-0">
                  <div className="text-[10.5px] leading-4 text-ink-soft">股息率</div>
                  <div className="num text-[12.5px] font-medium">{fmtRatioPct(r.dividend_yield, 2)}</div>
                </div>
                <div className="min-w-0">
                  <div className="text-[10.5px] leading-4 text-ink-soft">ROE</div>
                  <div className="num text-[12.5px] font-medium">{fmtRatioPct(r.roe, 2)}</div>
                </div>
              </div>
              <div className="mt-2 flex items-center justify-between gap-2 border-t border-panel-line/60 pt-1.5 text-[11px]">
                <span className="text-ink-soft">
                  5年PB分位 <PctilCell row={r} />
                </span>
                <Link
                  to={`/banks/${r.market}/${r.code}`}
                  className="inline-flex items-center gap-0.5 text-accent hover:underline"
                  onClick={(e) => e.stopPropagation()}
                >
                  查看估值 <span aria-hidden>→</span>
                </Link>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
