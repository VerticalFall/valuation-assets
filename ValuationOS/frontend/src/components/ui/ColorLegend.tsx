/**
 * 每页固定的颜色图例：
 * 状态色 / 方向色 / 功能灰 三套语义分开，文案与 PM 定调一致。
 */
export function ColorLegend({ className = "" }: { className?: string }) {
  const item = (color: string, label: string) => (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      <span
        aria-hidden
        className="inline-block h-2 w-2 rounded-[2px]"
        style={{ backgroundColor: color }}
      />
      {label}
    </span>
  );
  return (
    <div
      className={`flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-soft ${className}`}
    >
      {item("var(--color-state-cool)", "绿=低/冷/便宜")}
      {item("var(--color-state-mid)", "黄=中性")}
      {item("var(--color-state-hot)", "红=高/热/贵")}
      <span className="inline-flex items-center gap-1 whitespace-nowrap">
        <span aria-hidden className="font-bold text-[11px]" style={{ color: "var(--color-up)" }}>
          +
        </span>
        /<span aria-hidden className="font-bold text-[11px]" style={{ color: "var(--color-down)" }}>
          −
        </span>
        带符号的涨跌、净申购用红涨绿跌
      </span>
      {item("var(--color-muted)", "灰=未验证/缺失")}
    </div>
  );
}
