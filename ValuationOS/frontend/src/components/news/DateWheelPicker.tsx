import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import {
  DAY_STATUS_CN,
  clampIsoDate,
  daysInMonth,
  enumerateYears,
  fetchNewsMonthDays,
  makeIsoDate,
  missingSourcesText,
  newsMonthDaysQueryKey,
  pad2,
  parseIsoDate,
  weekdayCn,
  type NewsDaySummary,
} from "../../lib/news";
import { Icon } from "../ui/Icon";

/** 滚轮单格高度与可见格数（固定像素，滚动定位按此计算）。 */
const ITEM_H = 40;
const VISIBLE = 5;
const COL_H = ITEM_H * VISIBLE;
const PAD = ITEM_H * ((VISIBLE - 1) / 2);

type ColKey = "year" | "month" | "day";
type DayState = "complete" | "partial" | "missing" | "out-of-range" | "loading" | "unknown";

type DayInfo = {
  date: string;
  day: number;
  state: DayState;
  statusText: string;
  disabled: boolean;
  title: string;
};

function clampIdx(i: number, len: number): number {
  return Math.max(0, Math.min(len - 1, i));
}

/** 部分缺源 → 紧凑标注（如「缺世界新闻」）。 */
function shortGapText(gaps?: string[] | null): string {
  const arr = gaps ?? [];
  const parts: string[] = [];
  if (arr.includes("trendradar")) parts.push("缺世界新闻");
  if (arr.includes("aihot")) parts.push("缺 AI-HOT");
  return parts.length > 0 ? parts.join("、") : "部分缺源";
}

const STATE_TEXT: Record<DayState, string> = {
  complete: "齐全",
  partial: "部分缺源",
  missing: "缺失",
  "out-of-range": "范围外",
  loading: "…",
  unknown: "—",
};

const STATE_COLOR: Record<DayState, string> = {
  complete: "text-success",
  partial: "text-warning",
  missing: "text-ink-soft",
  "out-of-range": "text-ink-soft",
  loading: "text-ink-soft",
  unknown: "text-ink-soft",
};

/**
 * 年 / 月 / 日三列滚轮日期选择弹层（零依赖）。
 * - 年列仅含数据覆盖年份；月列 1–12；日列仅当月天数（随年月/闰年变化）。
 * - 日状态按月取数（/news/days 当月窗口 ≤31 天，与页面共用缓存）：
 *   齐全 / 部分缺源（标注缺哪源，可选）/ 缺失（置灰不可选）/ 范围外（置灰）。
 * - 交互：鼠标滚轮、鼠标拖拽、触屏滑动（scroll-snap 居中）、键盘 ↑↓ + Enter + Esc、
 *   点击项选中；点击日列日期或「选择」/ Enter 立即应用并关闭，点击外部或 Esc 关闭。
 * - 无障碍：dialog + listbox/option + aria-activedescendant；焦点默认在日列。
 */
export function DateWheelPicker({
  value,
  minDate,
  maxDate,
  onSelect,
  onClose,
}: {
  /** 当前生效日期（YYYY-MM-DD）；弹层打开时定位到该日期并居中。 */
  value: string | null;
  /** 数据覆盖首日（coverage first_date）；范围外置灰不可选。 */
  minDate?: string | null;
  /** 数据覆盖末日（coverage last_date）；范围外置灰不可选。 */
  maxDate?: string | null;
  /** 选择后回调（立即应用；父级负责关闭）。 */
  onSelect: (date: string) => void;
  onClose: () => void;
}) {
  const rawId = useId();
  const idBase = rawId.replace(/[^a-zA-Z0-9_-]/g, "");

  const [initDate] = useState(() => {
    const base = value && parseIsoDate(value) ? value : (maxDate ?? minDate ?? "2026-01-01");
    return clampIsoDate(base, minDate, maxDate);
  });
  const initParts = parseIsoDate(initDate) ?? { year: 2026, month: 1, day: 1 };

  const [selYear, setSelYear] = useState(initParts.year);
  const [selMonth, setSelMonth] = useState(initParts.month);
  const [selDay, setSelDay] = useState(initParts.day);

  const years = useMemo(() => {
    const ys = enumerateYears(minDate, maxDate);
    return ys.length > 0 ? ys : [initParts.year];
  }, [minDate, maxDate, initParts.year]);

  const ym = `${selYear}-${pad2(selMonth)}`;
  const monthInRange =
    (!minDate || ym >= minDate.slice(0, 7)) && (!maxDate || ym <= maxDate.slice(0, 7));

  const monthQ = useQuery({
    queryKey: newsMonthDaysQueryKey(ym),
    queryFn: () => fetchNewsMonthDays(ym),
    enabled: monthInRange,
    retry: 0,
  });
  const monthMap = useMemo(() => {
    const map = new Map<string, NewsDaySummary>();
    for (const d of monthQ.data?.items ?? []) map.set(d.date, d);
    return map;
  }, [monthQ.data]);

  const dayCount = daysInMonth(selYear, selMonth);
  const effDay = Math.min(selDay, dayCount);
  const monthLoading = monthInRange && monthQ.isPending;

  function dayInfo(day: number): DayInfo {
    const date = makeIsoDate(selYear, selMonth, day);
    const wd = `周${weekdayCn(date)}`;
    if ((minDate && date < minDate) || (maxDate && date > maxDate)) {
      return {
        date,
        day,
        state: "out-of-range",
        statusText: STATE_TEXT["out-of-range"],
        disabled: true,
        title: `${date} ${wd} · 超出数据覆盖范围（${minDate ?? "—"} → ${maxDate ?? "—"}），不可选`,
      };
    }
    if (monthLoading) {
      return {
        date,
        day,
        state: "loading",
        statusText: STATE_TEXT.loading,
        disabled: true,
        title: `${date} ${wd} · 正在读取当月每日状态…`,
      };
    }
    if (monthQ.isError) {
      return {
        date,
        day,
        state: "unknown",
        statusText: STATE_TEXT.unknown,
        disabled: false,
        title: `${date} ${wd} · 当月每日状态读取失败（仍可选择）`,
      };
    }
    const sum = monthMap.get(date);
    if (!sum || sum.status === "missing" || sum.present.length === 0) {
      return {
        date,
        day,
        state: "missing",
        statusText: STATE_TEXT.missing,
        disabled: true,
        title: `${date} ${wd} · 缺失（上游无数据），不可选`,
      };
    }
    if (sum.status === "partial") {
      return {
        date,
        day,
        state: "partial",
        statusText: shortGapText(sum.gaps),
        disabled: false,
        title: `${date} ${wd} · 部分缺源：${missingSourcesText(sum.gaps) || "部分来源缺失"}（可选）· 共 ${sum.total} 条`,
      };
    }
    return {
      date,
      day,
      state: "complete",
      statusText: DAY_STATUS_CN.complete ?? STATE_TEXT.complete,
      disabled: false,
      title: `${date} ${wd} · 齐全 · 共 ${sum.total} 条`,
    };
  }

  const pendingDate = makeIsoDate(selYear, selMonth, effDay);
  const pendingInfo = dayInfo(effDay);
  const pendingSelectable = !pendingInfo.disabled;

  // ---- 滚动容器引用与定位 ----

  const yearRef = useRef<HTMLDivElement>(null);
  const monthRef = useRef<HTMLDivElement>(null);
  const dayRef = useRef<HTMLDivElement>(null);

  function colEl(col: ColKey): HTMLDivElement | null {
    return col === "year" ? yearRef.current : col === "month" ? monthRef.current : dayRef.current;
  }

  function scrollColTo(col: ColKey, index: number) {
    const el = colEl(col);
    if (el) el.scrollTop = Math.max(0, index) * ITEM_H;
  }

  // 打开时定位到当前选中日期并居中，焦点置于日列（↑↓ 直接调日期）。
  useLayoutEffect(() => {
    scrollColTo("year", years.indexOf(selYear));
    scrollColTo("month", selMonth - 1);
    scrollColTo("day", effDay - 1);
    dayRef.current?.focus({ preventScroll: true });
    // 仅挂载时执行一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 年/月变化导致日列重排：把日列重新定位到新的选中日（clamp 后的 effDay）。
  const prevYmRef = useRef(ym);
  useLayoutEffect(() => {
    if (prevYmRef.current !== ym) {
      prevYmRef.current = ym;
      scrollColTo("day", effDay - 1);
    }
  }, [ym, effDay]);

  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, []);

  // ---- 选中态更新 ----

  function handleYearScroll() {
    const el = yearRef.current;
    if (!el) return;
    const idx = clampIdx(Math.round(el.scrollTop / ITEM_H), years.length);
    const y = years[idx];
    if (y !== selYear) {
      setSelYear(y);
      setSelDay((d) => Math.min(d, daysInMonth(y, selMonth)));
    }
  }

  function handleMonthScroll() {
    const el = monthRef.current;
    if (!el) return;
    const idx = clampIdx(Math.round(el.scrollTop / ITEM_H), 12);
    const m = idx + 1;
    if (m !== selMonth) {
      setSelMonth(m);
      setSelDay((d) => Math.min(d, daysInMonth(selYear, m)));
    }
  }

  function handleDayScroll() {
    const el = dayRef.current;
    if (!el) return;
    const idx = clampIdx(Math.round(el.scrollTop / ITEM_H), dayCount);
    const d = idx + 1;
    if (d !== selDay) setSelDay(d);
  }

  function selectYear(y: number) {
    setSelYear(y);
    setSelDay((d) => Math.min(d, daysInMonth(y, selMonth)));
    scrollColTo("year", years.indexOf(y));
  }

  function selectMonth(m: number) {
    setSelMonth(m);
    setSelDay((d) => Math.min(d, daysInMonth(selYear, m)));
    scrollColTo("month", m - 1);
  }

  function selectDay(d: number) {
    setSelDay(d);
    scrollColTo("day", d - 1);
  }

  function apply(date = pendingDate) {
    if (!pendingSelectable && date === pendingDate) return;
    onSelect(date);
  }

  // ---- 鼠标拖拽（触屏走原生滑动 + scroll-snap；鼠标滚轮走原生滚动） ----

  const dragRef = useRef<{
    col: ColKey;
    startY: number;
    startScroll: number;
    moved: boolean;
    pointerId: number;
  } | null>(null);
  const lastDragEndRef = useRef(0);

  function dragJustEnded(): boolean {
    return Date.now() - lastDragEndRef.current < 200;
  }

  function onColPointerDown(col: ColKey, e: ReactPointerEvent<HTMLDivElement>) {
    if (e.pointerType !== "mouse" || e.button !== 0) return;
    const el = colEl(col);
    if (!el) return;
    dragRef.current = {
      col,
      startY: e.clientY,
      startScroll: el.scrollTop,
      moved: false,
      pointerId: e.pointerId,
    };
  }

  function onColPointerMove(col: ColKey, e: ReactPointerEvent<HTMLDivElement>) {
    const dr = dragRef.current;
    if (!dr || dr.col !== col || e.pointerType !== "mouse") return;
    const el = colEl(col);
    if (!el) return;
    const dy = e.clientY - dr.startY;
    if (!dr.moved) {
      if (Math.abs(dy) < 5) return;
      dr.moved = true;
      try {
        el.setPointerCapture(dr.pointerId);
      } catch {
        /* 忽略：部分环境不支持 pointer capture */
      }
      el.style.scrollSnapType = "none";
    }
    el.scrollTop = dr.startScroll - dy;
  }

  function onColPointerUp(col: ColKey, e: ReactPointerEvent<HTMLDivElement>) {
    const dr = dragRef.current;
    if (!dr || dr.col !== col) return;
    dragRef.current = null;
    const el = colEl(col);
    if (dr.moved && el) {
      el.style.scrollSnapType = "";
      const len = col === "year" ? years.length : col === "month" ? 12 : dayCount;
      const idx = clampIdx(Math.round(el.scrollTop / ITEM_H), len);
      el.scrollTop = idx * ITEM_H;
      if (col === "year") handleYearScroll();
      else if (col === "month") handleMonthScroll();
      else handleDayScroll();
      lastDragEndRef.current = Date.now();
    }
    try {
      el?.releasePointerCapture(dr.pointerId);
    } catch {
      /* 忽略 */
    }
  }

  // ---- 键盘：↑↓ 调整当前列、Enter 应用、Esc 由弹层根处理 ----

  function onColumnKeyDown(col: ColKey, e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      apply();
      return;
    }
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const delta = e.key === "ArrowDown" ? 1 : -1;
      if (col === "year") {
        const next = clampIdx(years.indexOf(selYear) + delta, years.length);
        selectYear(years[next]);
      } else if (col === "month") {
        selectMonth(clampIdx(selMonth - 1 + delta, 12) + 1);
      } else {
        selectDay(clampIdx(effDay - 1 + delta, dayCount) + 1);
      }
      return;
    }
    if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const target = e.key === "Home" ? 0 : 1;
      if (col === "year") {
        selectYear(years[target === 0 ? 0 : years.length - 1]);
      } else if (col === "month") {
        selectMonth(target === 0 ? 1 : 12);
      } else {
        selectDay(target === 0 ? 1 : dayCount);
      }
    }
  }

  function handleYearClick(y: number) {
    if (dragJustEnded()) return;
    selectYear(y);
  }

  function handleMonthClick(m: number) {
    if (dragJustEnded()) return;
    selectMonth(m);
  }

  function handleDayClick(info: DayInfo) {
    if (dragJustEnded()) return;
    if (info.disabled) return;
    onSelect(info.date);
  }

  // ---- 渲染 ----

  const colBaseClass =
    "date-wheel-col relative min-w-0 overflow-y-auto rounded-[var(--radius-control)] border border-line/80 bg-paper-deep/20 outline-none focus-visible:border-accent";

  const band = (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2"
      style={{ height: ITEM_H }}
    >
      <div className="h-full border-y border-accent/40" />
    </div>
  );

  const dialog = (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/30 p-3"
      data-intel-date-wheel-backdrop
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="选择日期"
        data-intel-date-wheel
        data-intel-date-wheel-date={pendingDate}
        data-intel-date-wheel-state={pendingInfo.state}
        className="max-h-[calc(100vh-24px)] w-[min(360px,calc(100vw-24px))] overflow-y-auto rounded-[var(--radius-panel)] border border-panel-line bg-panel p-3 shadow-pop"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="font-display text-[15px] font-semibold leading-6">选择日期</h3>
            <p className="num text-[11.5px] leading-4 text-ink-soft" data-intel-date-wheel-pending>
              待选 {pendingDate} 周{weekdayCn(pendingDate)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            data-intel-date-wheel-close
            aria-label="关闭日期选择"
            className="btn btn-ghost min-h-11 min-w-11 px-2"
          >
            <Icon name="x" size={16} />
          </button>
        </div>

        <div className="mt-2 grid grid-cols-[76px_56px_minmax(0,1fr)] gap-1.5">
          <span className="text-center text-[11px] leading-4 text-ink-soft" aria-hidden="true">
            年
          </span>
          <span className="text-center text-[11px] leading-4 text-ink-soft" aria-hidden="true">
            月
          </span>
          <span className="text-center text-[11px] leading-4 text-ink-soft" aria-hidden="true">
            日 · 数据状态
          </span>
        </div>

        <div className="mt-1 grid grid-cols-[76px_56px_minmax(0,1fr)] gap-1.5">
          {/* ---- 年列 ---- */}
          <div className="relative min-w-0">
            <div
              ref={yearRef}
              role="listbox"
              tabIndex={0}
              aria-label="年份"
              aria-activedescendant={`${idBase}-y-${selYear}`}
              data-intel-date-wheel-col="year"
              className={colBaseClass}
              style={{ height: COL_H }}
              onScroll={handleYearScroll}
              onKeyDown={(e) => onColumnKeyDown("year", e)}
              onPointerDown={(e) => onColPointerDown("year", e)}
              onPointerMove={(e) => onColPointerMove("year", e)}
              onPointerUp={(e) => onColPointerUp("year", e)}
              onPointerCancel={(e) => onColPointerUp("year", e)}
            >
              <div aria-hidden="true" style={{ height: PAD }} />
              {years.map((y) => {
                const selected = y === selYear;
                return (
                  <div
                    key={y}
                    id={`${idBase}-y-${y}`}
                    role="option"
                    aria-selected={selected}
                    data-intel-date-wheel-option="year"
                    data-year={y}
                    title={`${y} 年`}
                    style={{ height: ITEM_H }}
                    onClick={() => handleYearClick(y)}
                    className={`num flex cursor-pointer select-none items-center justify-center text-[13px] transition-colors ${
                      selected
                        ? "bg-accent/10 font-medium text-accent"
                        : "text-ink-soft hover:text-ink"
                    }`}
                  >
                    {y} 年
                  </div>
                );
              })}
              <div aria-hidden="true" style={{ height: PAD }} />
            </div>
            {band}
          </div>

          {/* ---- 月列 ---- */}
          <div className="relative min-w-0">
            <div
              ref={monthRef}
              role="listbox"
              tabIndex={0}
              aria-label="月份"
              aria-activedescendant={`${idBase}-m-${selMonth}`}
              data-intel-date-wheel-col="month"
              className={colBaseClass}
              style={{ height: COL_H }}
              onScroll={handleMonthScroll}
              onKeyDown={(e) => onColumnKeyDown("month", e)}
              onPointerDown={(e) => onColPointerDown("month", e)}
              onPointerMove={(e) => onColPointerMove("month", e)}
              onPointerUp={(e) => onColPointerUp("month", e)}
              onPointerCancel={(e) => onColPointerUp("month", e)}
            >
              <div aria-hidden="true" style={{ height: PAD }} />
              {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => {
                const selected = m === selMonth;
                return (
                  <div
                    key={m}
                    id={`${idBase}-m-${m}`}
                    role="option"
                    aria-selected={selected}
                    data-intel-date-wheel-option="month"
                    data-month={m}
                    title={`${m} 月`}
                    style={{ height: ITEM_H }}
                    onClick={() => handleMonthClick(m)}
                    className={`num flex cursor-pointer select-none items-center justify-center text-[13px] transition-colors ${
                      selected
                        ? "bg-accent/10 font-medium text-accent"
                        : "text-ink-soft hover:text-ink"
                    }`}
                  >
                    {m} 月
                  </div>
                );
              })}
              <div aria-hidden="true" style={{ height: PAD }} />
            </div>
            {band}
          </div>

          {/* ---- 日列 ---- */}
          <div className="relative min-w-0">
            <div
              ref={dayRef}
              role="listbox"
              tabIndex={0}
              aria-label="日期"
              aria-activedescendant={`${idBase}-d-${effDay}`}
              data-intel-date-wheel-col="day"
              className={colBaseClass}
              style={{ height: COL_H }}
              onScroll={handleDayScroll}
              onKeyDown={(e) => onColumnKeyDown("day", e)}
              onPointerDown={(e) => onColPointerDown("day", e)}
              onPointerMove={(e) => onColPointerMove("day", e)}
              onPointerUp={(e) => onColPointerUp("day", e)}
              onPointerCancel={(e) => onColPointerUp("day", e)}
            >
              <div aria-hidden="true" style={{ height: PAD }} />
              {Array.from({ length: dayCount }, (_, i) => i + 1).map((day) => {
                const info = dayInfo(day);
                const selected = day === effDay;
                return (
                  <div
                    key={day}
                    id={`${idBase}-d-${day}`}
                    role="option"
                    aria-selected={selected}
                    aria-disabled={info.disabled || undefined}
                    data-intel-date-wheel-option="day"
                    data-date={info.date}
                    data-day-status={info.state}
                    title={info.title}
                    style={{ height: ITEM_H }}
                    onClick={() => handleDayClick(info)}
                    className={`flex select-none items-center gap-2 px-2.5 transition-colors ${
                      info.disabled ? "cursor-not-allowed opacity-45" : "cursor-pointer"
                    } ${selected ? "bg-accent/10 text-ink" : "text-ink-soft hover:text-ink"}`}
                  >
                    <span
                      className={`num w-5 shrink-0 text-right text-[13px] ${
                        selected ? "font-medium text-accent" : ""
                      }`}
                    >
                      {day}
                    </span>
                    <span
                      className={`min-w-0 truncate text-[10.5px] leading-4 ${STATE_COLOR[info.state]} ${
                        info.state === "complete" && !selected ? "text-ink-soft" : ""
                      }`}
                      data-intel-date-wheel-day-status={info.state}
                    >
                      {info.statusText}
                    </span>
                  </div>
                );
              })}
              <div aria-hidden="true" style={{ height: PAD }} />
            </div>
            {band}
          </div>
        </div>

        <div className="mt-3 border-t border-panel-line/70 pt-2.5">
          <p className="text-[11px] leading-5 text-ink-soft" data-intel-date-wheel-hint>
            {pendingInfo.state === "missing" && "该日缺失（上游无数据），不可选择；请选择有数据的日期。"}
            {pendingInfo.state === "out-of-range" &&
              `超出数据覆盖范围（${minDate ?? "—"} → ${maxDate ?? "—"}），不可选择。`}
            {pendingInfo.state === "partial" &&
              `该日部分缺源：${shortGapText(monthMap.get(pendingDate)?.gaps)}（仍可选择，缺失来源如实展示）。`}
            {pendingInfo.state === "complete" && "该日两源齐全，可选择。"}
            {pendingInfo.state === "loading" && "正在读取当月每日状态…"}
            {pendingInfo.state === "unknown" && "当月每日状态读取失败；仍可选择日期。"}
          </p>
          <div className="mt-2 flex items-center gap-2">
            <button
              type="button"
              onClick={() => apply()}
              disabled={!pendingSelectable}
              data-intel-date-wheel-confirm
              className="btn btn-primary min-h-11 flex-1"
            >
              <Icon name="check" size={14} />
              <span className="num">选择 {pendingDate}</span>
            </button>
            <button type="button" onClick={onClose} className="btn btn-outline min-h-11">
              取消
            </button>
          </div>
          <p className="mt-1.5 text-[10.5px] leading-4 text-ink-soft">
            滚轮 / 拖拽 / 触屏滑动选择；键盘 ↑↓ 调整、Enter 确认、Esc 关闭；点击日列日期立即应用。
            齐全 = 两源均有数据；部分 = 至少缺一源（可选并标注）；缺失 = 上游无数据（不可选）。
          </p>
        </div>
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(dialog, document.body) : null;
}
