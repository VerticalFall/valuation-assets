import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { fmtNum, fmtSigned } from "../../lib/tone";
import { Icon } from "../ui/Icon";

type SampleSet = {
  eligible: number;
  pending: number;
  missing: number;
  completed: number;
  rows: {
    range: string;
    count: number;
    median_pct: number | null;
    positive_pct: number | null;
    worst_drawdown_pct: number | null;
  }[];
};
type Result = {
  reason?: string | null;
  start: string | null;
  end: string | null;
  excluded_records: number;
  recorded: SampleSet;
  replayed: SampleSet;
};

export function TemperatureReview({ updatedAt }: { updatedAt?: string | null }) {
  const anchor = useRef<HTMLDetailsElement>(null);
  const { hash } = useLocation();
  const [open, setOpen] = useState(hash === "#temperature-review");
  const [horizon, setHorizon] = useState(60);
  const [recorded, setRecorded] = useState(false);
  useEffect(() => {
    if (hash !== "#temperature-review") return;
    setOpen(true);
    anchor.current?.scrollIntoView({ block: "start" });
  }, [hash]);
  const { data, isError } = useQuery({
    queryKey: ["temperature-review", horizon, updatedAt],
    queryFn: () => api<Result>(`/market/validation?horizon=${horizon}`),
    enabled: open,
    retry: 0,
  });
  const samples = recorded ? data?.recorded : data?.replayed;
  return (
    <details
      ref={anchor}
      id="temperature-review"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      className="fold-block mt-4 min-w-0 scroll-mt-14 rounded-[var(--radius-control)] border border-panel-line bg-panel text-[12px] text-ink-soft"
    >
      <summary className="flex min-h-[44px] cursor-pointer flex-wrap items-center gap-2 px-3 py-2">
        <span className="font-medium text-ink">温度分档与后续表现</span>
        <span className="flex-1">沪深300 · 60 / 240 个交易日</span>
        <Icon name="chevron-down" size={14} className="fold-chevron" />
      </summary>
      <div className="space-y-2 border-t border-panel-line px-3 py-3 leading-5">
        <div className="flex flex-wrap items-center gap-2">
          {[false, true].map((live) => (
            <button type="button" key={String(live)} aria-pressed={recorded === live}
              className={`btn btn-sm ${recorded === live ? "btn-primary" : "btn-outline"}`}
              onClick={() => setRecorded(live)}>{live ? "当晚实录" : "历史回算"}</button>
          ))}
          <select className="ml-auto rounded border border-line bg-card px-2 py-1 text-ink" aria-label="后续表现观察窗口"
            value={horizon} onChange={(e) => setHorizon(Number(e.target.value))}>
            <option value="60">60 个交易日</option><option value="240">240 个交易日</option>
          </select>
        </div>
        {isError ? <p>未能读取本地检验数据。</p> : !data || !samples ? <p>读取中…</p> : (
          <>
            <p>{recorded
              ? `只纳入估值日收盘后、当晚留存的温度。隔日补录或时间不明等 ${data.excluded_records} 条已排除。`
              : "按当前五因子公式逐日回算，仅使用截至各日的数据。历史数据可能修订，与当晚实录分开统计。"}</p>
            <p className="num">
              {data.start && data.end && `${data.start} 至 ${data.end} · `}
              温度记录 {samples.eligible} · 完整窗口 {samples.completed} · 未到期 {samples.pending} · 缺少日线 {samples.missing}
            </p>
            {data.reason || !samples.completed ? (
              <p className="text-warning">{data.reason ?? "尚无完整观察窗口，暂不统计。"}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="ledger-table num w-full min-w-[470px] text-right">
                  <thead><tr>
                    <th className="text-left">温度区间</th><th>样本数</th><th>涨跌幅中位数</th><th>上涨占比</th><th>最深回撤</th>
                  </tr></thead>
                  <tbody>
                    {samples.rows.map((r) => (
                      <tr key={r.range} className="border-t border-panel-line">
                        <td className="py-1.5 text-left">{r.range}</td>
                        <td>{r.count}</td>
                        <td>{r.median_pct == null ? "—" : `${fmtSigned(r.median_pct, 2)}%`}</td>
                        <td>{r.positive_pct == null ? "—" : `${fmtNum(r.positive_pct, 1)}%`}</td>
                        <td>{r.worst_drawdown_pct == null ? "—" : `${fmtNum(r.worst_drawdown_pct, 2)}%`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-[11.5px]">区间含下限，100 归入最高档。以次交易日收盘为起点，核对交易日历和中证日线，计算其后 {horizon} 日指数涨跌幅和各窗口内峰值至谷底的最深回撤。窗口重叠，样本并非独立，结果仅供描述历史。</p>
          </>
        )}
      </div>
    </details>
  );
}
