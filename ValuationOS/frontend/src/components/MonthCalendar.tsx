import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { LEEK_STATUS_CN } from "./LeekStatusCard";

export type LeekCalendarDay = {
  date: string;
  trading: boolean | null;
  has_report: boolean;
  status: string | null;
  critical_ok: boolean | null;
  quality_present: boolean;
};

export type LeekCalendarData = {
  year: number;
  month: number;
  today: string;
  last_trading_day: string | null;
  calendar_ok: boolean;
  /** 后端实际字段为 calendar_stale / calendar_updated_at / calendar_note；兼容旧名。 */
  calendar_stale?: boolean;
  stale?: boolean;
  calendar_updated_at?: string | null;
  updated_at?: string | null;
  calendar_note?: string | null;
  note?: string | null;
  days: LeekCalendarDay[];
};

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

const pad2 = (n: number) => String(n).padStart(2, "0");
const isoOf = (y: number, m: number, d: number) => `${y}-${pad2(m)}-${pad2(d)}`;

export function parseISODate(iso: string): { y: number; m: number; d: number } {
  const [y, m, d] = iso.split("-").map(Number);
  return { y, m, d };
}

function daysInMonth(y: number, m: number): number {
  return new Date(y, m, 0).getDate();
}

/** 周一起始的星期序号：周一=0 … 周日=6。 */
function weekdayMon(y: number, m: number, d: number): number {
  return (new Date(y, m - 1, d).getDay() + 6) % 7;
}

function addDays(y: number, m: number, d: number, delta: number) {
  const dt = new Date(y, m - 1, d + delta);
  return { y: dt.getFullYear(), m: dt.getMonth() + 1, d: dt.getDate() };
}

export function statusDotColor(status: string | null): string {
  switch (status) {
    case "succeeded":
      return "var(--color-success)";
    case "degraded":
      return "var(--color-warning)";
    case "failed":
    case "canceled":
      return "var(--color-danger)";
    case "archived":
      return "var(--color-ink-soft)";
    case "running":
      return "var(--color-accent)";
    default:
      return "var(--color-ink-soft)";
  }
}

export function useLeekCalendar(year: number, month: number) {
  return useQuery({
    queryKey: ["leek-calendar", year, month],
    queryFn: () =>
      api<LeekCalendarData>(`/leek/calendar?year=${year}&month=${month}`),
    staleTime: 5 * 60 * 1000,
    retry: 0,
  });
}

function dayAriaLabel(d: LeekCalendarDay, today: string): string {
  const { y, m, d: dd } = parseISODate(d.date);
  const parts = [`${d.date} 星期${WEEKDAYS[weekdayMon(y, m, dd)]}`];
  if (d.trading === false) parts.push("非交易日");
  else if (d.trading === true) parts.push("交易日");
  else parts.push("交易日历不可用，无法确认是否交易日");
  if (d.date > today) parts.push("未来日期，不可运行");
  if (d.has_report) {
    parts.push(`已有报告：${LEEK_STATUS_CN[d.status ?? ""] ?? d.status ?? "状态未知"}`);
    if (!d.quality_present) parts.push("数据质量未记录");
  } else {
    parts.push("无报告");
  }
  return parts.join("，");
}

export function MonthCalendar({
  year,
  month,
  onMonthChange,
  selected,
  onSelect,
  latestReportDate,
}: {
  year: number;
  month: number;
  onMonthChange: (year: number, month: number) => void;
  selected: string;
  onSelect: (date: string) => void;
  latestReportDate?: string | null;
}) {
  const cal = useLeekCalendar(year, month);
  const data = cal.data;

  const [focusDate, setFocusDate] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const shouldFocusRef = useRef(false);
  const gridRef = useRef<HTMLDivElement>(null);

  const dayMap = useMemo(() => {
    const m = new Map<string, LeekCalendarDay>();
    for (const d of data?.days ?? []) m.set(d.date, d);
    return m;
  }, [data?.days]);

  const monthPrefix = `${year}-${pad2(month)}`;
  const focusValid = focusDate.startsWith(monthPrefix);
  const selectedValid = selected.startsWith(monthPrefix);
  const firstOfMonth = isoOf(year, month, 1);
  const activeDate = focusValid ? focusDate : selectedValid ? selected : firstOfMonth;

  // 键盘跨月/换月后，等目标格渲染出来再还焦点（roving tabindex）。
  useEffect(() => {
    if (!shouldFocusRef.current) return;
    const el = gridRef.current?.querySelector<HTMLButtonElement>(
      `button[data-date="${activeDate}"]`,
    );
    if (el) {
      el.focus({ preventScroll: true });
      shouldFocusRef.current = false;
    }
  }, [activeDate, year, month, data?.days]);

  const today = data?.today ?? "";
  const lastTrading = data?.last_trading_day ?? null;

  const prevTrading = useMemo(() => {
    if (!data || !lastTrading) return null;
    const before = data.days.filter((d) => d.trading === true && d.date < lastTrading);
    return before.length ? before[before.length - 1].date : null;
  }, [data, lastTrading]);

  const years = useMemo(() => {
    const current = new Date().getFullYear();
    const from = Math.min(2020, year);
    const to = Math.max(current + 1, year);
    return Array.from({ length: to - from + 1 }, (_, i) => from + i);
  }, [year]);

  const cells = useMemo(() => {
    const offset = weekdayMon(year, month, 1);
    const dim = daysInMonth(year, month);
    return Array.from({ length: 42 }, (_, i) => {
      const nth = i - offset + 1;
      const dt = new Date(year, month - 1, nth);
      const y = dt.getFullYear();
      const m = dt.getMonth() + 1;
      const d = dt.getDate();
      return {
        iso: isoOf(y, m, d),
        d,
        inMonth: nth >= 1 && nth <= dim,
      };
    });
  }, [year, month]);

  function selectOrExplain(cellIso: string) {
    const info = dayMap.get(cellIso);
    if (!info) return;
    const future = !!today && cellIso > today;
    if (future) {
      setNotice(`${cellIso} 为未来日期，不能运行或选择。`);
      return;
    }
    if (info.trading === false) {
      setNotice(`${cellIso} 为非交易日，不能运行。`);
      return;
    }
    setNotice(null);
    onSelect(cellIso);
  }

  function moveFocus(target: string) {
    const { y, m } = parseISODate(target);
    if (y !== year || m !== month) {
      onMonthChange(y, m);
    }
    setFocusDate(target);
    shouldFocusRef.current = true;
  }

  function onGridKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const target = e.target as HTMLElement;
    if (!target.dataset?.date) return;
    const current = target.dataset.date;
    const { y, m, d } = parseISODate(current);
    let next: string | null = null;
    switch (e.key) {
      case "ArrowLeft": {
        const t = addDays(y, m, d, -1);
        next = isoOf(t.y, t.m, t.d);
        break;
      }
      case "ArrowRight": {
        const t = addDays(y, m, d, 1);
        next = isoOf(t.y, t.m, t.d);
        break;
      }
      case "ArrowUp": {
        const t = addDays(y, m, d, -7);
        next = isoOf(t.y, t.m, t.d);
        break;
      }
      case "ArrowDown": {
        const t = addDays(y, m, d, 7);
        next = isoOf(t.y, t.m, t.d);
        break;
      }
      case "Home": {
        const t = addDays(y, m, d, -weekdayMon(y, m, d));
        next = t.m === m ? isoOf(t.y, t.m, t.d) : isoOf(y, m, 1);
        break;
      }
      case "End": {
        const t = addDays(y, m, d, 6 - weekdayMon(y, m, d));
        next = t.m === m ? isoOf(t.y, t.m, t.d) : isoOf(y, m, daysInMonth(y, m));
        break;
      }
      case "PageUp": {
        const py = m === 1 ? y - 1 : y;
        const pm = m === 1 ? 12 : m - 1;
        next = isoOf(py, pm, Math.min(d, daysInMonth(py, pm)));
        break;
      }
      case "PageDown": {
        const ny = m === 12 ? y + 1 : y;
        const nm = m === 12 ? 1 : m + 1;
        next = isoOf(ny, nm, Math.min(d, daysInMonth(ny, nm)));
        break;
      }
      case "Enter":
      case " ": {
        e.preventDefault();
        const info = dayMap.get(current);
        if (info) selectOrExplain(current);
        return;
      }
      default:
        return;
    }
    e.preventDefault();
    if (next) moveFocus(next);
  }

  const unavailable =
    data != null &&
    (!data.calendar_ok || data.days.some((d) => d.trading === null));
  const stale = data?.calendar_stale ?? data?.stale ?? false;
  const updatedAt = data?.calendar_updated_at ?? data?.updated_at ?? null;
  const note = data?.calendar_note ?? data?.note ?? null;

  return (
    <section
      className="border border-line bg-card/60 px-1 py-3 min-[600px]:p-5"
      aria-label="韭菜指数交易日历"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => onMonthChange(month === 1 ? year - 1 : year, month === 1 ? 12 : month - 1)}
            className="grid h-11 w-11 place-items-center border border-line text-[16px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
            aria-label="上一个月"
            title="上一个月"
          >
            ‹
          </button>
          <button
            type="button"
            onClick={() => onMonthChange(month === 12 ? year + 1 : year, month === 12 ? 1 : month + 1)}
            className="grid h-11 w-11 place-items-center border border-line text-[16px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
            aria-label="下一个月"
            title="下一个月"
          >
            ›
          </button>
          <span className="ml-1 font-display text-[15px]" aria-live="polite">
            {year} 年 {month} 月
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <select
            aria-label="选择年份"
            value={year}
            onChange={(e) => onMonthChange(Number(e.target.value), month)}
            className="num h-11 border border-line bg-card px-2 text-[12.5px] outline-none focus:border-accent"
          >
            {years.map((y) => (
              <option key={y} value={y}>
                {y} 年
              </option>
            ))}
          </select>
          <select
            aria-label="选择月份"
            value={month}
            onChange={(e) => onMonthChange(year, Number(e.target.value))}
            className="num h-11 border border-line bg-card px-2 text-[12.5px] outline-none focus:border-accent"
          >
            {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
              <option key={m} value={m}>
                {m} 月
              </option>
            ))}
          </select>
        </div>
      </div>

      {cal.isError && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border border-danger/40 bg-danger/5 px-3 py-2 text-[12px] text-danger">
          <span>日历加载失败：{String(cal.error)}</span>
          <button
            type="button"
            onClick={() => cal.refetch()}
            className="border border-danger px-2.5 py-1 text-[11.5px] hover:bg-danger/10"
          >
            重试
          </button>
        </div>
      )}
      {!cal.isError && unavailable && (
        <div className="mb-3 border border-warning/50 bg-warning/5 px-3 py-2 text-[12px] leading-5 text-warning">
          交易日历不可用或缓存过期
          {updatedAt ? `（缓存更新于 ${updatedAt.replace("T", " ").slice(0, 16)}）` : ""}
          ：无法判断交易日，暂不能运行；已有报告仍可打开。
          {note ? <div className="mt-0.5 text-[11.5px] text-ink-soft">{note}</div> : null}
        </div>
      )}
      {!cal.isError && !unavailable && stale && (
        <div className="mb-3 border border-line bg-note px-3 py-2 text-[12px] leading-5 text-ink-soft">
          交易日历缓存较旧
          {updatedAt ? `（更新于 ${updatedAt.replace("T", " ").slice(0, 16)}）` : ""}
          ，节假日信息可能不完整。
        </div>
      )}

      {cal.isLoading ? (
        <div>
          <div className="mb-1 grid grid-cols-7 gap-1">
            {WEEKDAYS.map((w) => (
              <span key={w} className="py-1 text-center text-[11px] text-ink-soft">
                {w}
              </span>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1" aria-hidden>
            {Array.from({ length: 42 }, (_, i) => (
              <span key={i} className="skeleton h-11 min-h-[44px] min-w-[44px]" />
            ))}
          </div>
          <p className="mt-2 text-[12px] text-ink-soft">日历加载中…</p>
        </div>
      ) : data ? (
        <div className="overflow-x-auto">
        <div
          ref={gridRef}
          role="grid"
          aria-label="韭菜指数交易日历（周一起始）"
          onKeyDown={onGridKeyDown}
        >
          <div role="row" className="grid grid-cols-7 gap-1">
            {WEEKDAYS.map((w) => (
              <span
                key={w}
                role="columnheader"
                className="min-w-[44px] py-1 text-center text-[11px] text-ink-soft"
              >
                周{w}
              </span>
            ))}
          </div>
          {Array.from({ length: 6 }, (_, r) => (
            <div role="row" key={r} className="grid grid-cols-7 gap-1">
              {cells.slice(r * 7, r * 7 + 7).map((cell) => {
                if (!cell.inMonth) {
                  return (
                    <span
                      key={cell.iso}
                      aria-hidden
                      className="grid h-11 min-h-[44px] min-w-[44px] place-items-center text-[12px] text-ink-soft/30"
                    >
                      {cell.d}
                    </span>
                  );
                }
                const info = dayMap.get(cell.iso);
                const trading = info?.trading ?? null;
                const future = !!today && cell.iso > today;
                const disabled = future || trading === false;
                const isSelected = selected === cell.iso;
                const isToday = cell.iso === today;
                const dotColor = info?.has_report ? statusDotColor(info.status) : null;
                const dotLabel = info?.has_report
                  ? ` · ${LEEK_STATUS_CN[info.status ?? ""] ?? info.status ?? "有报告"}`
                  : "";
                return (
                  <button
                    key={cell.iso}
                    type="button"
                    role="gridcell"
                    data-date={cell.iso}
                    tabIndex={activeDate === cell.iso ? 0 : -1}
                    aria-selected={isSelected}
                    aria-disabled={disabled}
                    aria-label={info ? dayAriaLabel(info, today) : cell.iso}
                    title={
                      info
                        ? `${dayAriaLabel(info, today)}${dotLabel}`
                        : cell.iso
                    }
                    onClick={() => selectOrExplain(cell.iso)}
                    onFocus={() => setFocusDate(cell.iso)}
                    className={`relative flex h-11 min-h-[44px] min-w-[44px] flex-col items-center justify-center rounded-[var(--radius-control)] border text-[13px] transition-colors ${
                      isSelected
                        ? "border-accent bg-accent/10 text-ink"
                        : "border-transparent hover:border-line"
                    } ${disabled ? "cursor-not-allowed text-ink-soft/40" : "cursor-pointer text-ink"} ${
                      isToday && !isSelected ? "outline outline-1 -outline-offset-2 outline-gold" : ""
                    }`}
                  >
                    <span className="num leading-none">{cell.d}</span>
                    {dotColor ? (
                      <span
                        aria-hidden
                        className="mt-1 block h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: dotColor }}
                      />
                    ) : trading === false ? (
                      <span aria-hidden className="mt-0.5 block text-[11px] leading-none text-ink-soft/50">
                        休
                      </span>
                    ) : (
                      <span aria-hidden className="mt-1 block h-1.5 w-1.5" />
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
        </div>
      ) : null}

      {notice && (
        <p
          role="status"
          aria-live="polite"
          className="mt-2 border border-warning/50 bg-warning/5 px-2.5 py-1.5 text-[12px] text-warning"
        >
          {notice}
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line/60 pt-3">
        <span className="text-[11.5px] text-ink-soft">快捷：</span>
        {lastTrading && (
          <button
            type="button"
            onClick={() => onSelect(lastTrading)}
            className="min-h-[44px] border border-line px-3 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            最近交易日 <span className="num">{lastTrading}</span>
          </button>
        )}
        {prevTrading && (
          <button
            type="button"
            onClick={() => onSelect(prevTrading)}
            className="min-h-[44px] border border-line px-3 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            上一交易日 <span className="num">{prevTrading}</span>
          </button>
        )}
        {latestReportDate && (
          <button
            type="button"
            onClick={() => onSelect(latestReportDate)}
            className="min-h-[44px] border border-line px-3 text-[12px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            最近报告 <span className="num">{latestReportDate}</span>
          </button>
        )}
        {!prevTrading && lastTrading && (
          <span className="text-[11px] text-ink-soft/70">
            上一交易日需切换到最近交易日月查看
          </span>
        )}
        <span className="ml-auto hidden items-center gap-3 text-[11px] text-ink-soft min-[600px]:flex">
          <span className="flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-success" /> 成功
          </span>
          <span className="flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-warning" /> 降级
          </span>
          <span className="flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-ink-soft" /> 归档
          </span>
          <span className="flex items-center gap-1">
            <span className="h-1.5 w-1.5 rounded-full bg-danger" /> 失败
          </span>
        </span>
      </div>
      <p className="mt-1.5 text-[11px] leading-5 text-ink-soft/80 min-[600px]:hidden">
        <span className="mr-2">● 绿=成功</span>
        <span className="mr-2 text-warning">● 金=降级</span>
        <span className="mr-2">● 灰=归档</span>
        <span>● 红=失败</span>
      </p>
    </section>
  );
}
