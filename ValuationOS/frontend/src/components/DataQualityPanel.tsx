export type LeekQualityIndex = {
  source?: string;
  last_date?: string | null;
  as_of_present?: boolean;
  has_amount?: boolean;
};

export type LeekQuality = {
  as_of?: string | null;
  critical_ok?: boolean;
  missing?: string[];
  index_as_of?: { ok?: boolean; per_index?: Record<string, LeekQualityIndex> };
  amount?: { ok?: boolean };
  breadth?: { ok?: boolean; stat_date?: string | null; mismatch?: boolean };
  zt?: { ok?: boolean };
  zb?: { ok?: boolean };
  dt?: { ok?: boolean; tc?: number | null };
  zt_hist_coverage?: {
    ok?: boolean;
    valid?: number;
    total?: number;
    min_required?: number;
    repaired?: number;
    backup?: string | null;
  };
  boards?: {
    ok?: boolean;
    source?: string;
    count?: number;
    fetched_at?: string | null;
  };
  news?: { ok?: boolean; source?: string; count?: number };
  timeline?: { ok?: boolean };
  llm?: { used?: boolean; applied?: string[]; error?: string | null };
  etfs?: { ok?: boolean };
};

function Chip({ ok, label }: { ok: boolean | undefined; label: string }) {
  const tone =
    ok === undefined
      ? "border-line text-ink-soft"
      : ok
        ? "border-success/50 bg-success/5 text-success"
        : "border-warning/50 bg-warning/5 text-warning";
  return <span className={`border px-2 py-0.5 text-[11.5px] ${tone}`}>{label}</span>;
}

/** 韭菜数据完整性：指数当天/成交额/涨停覆盖/各源 fallback（只读展示）。
 *  present=false（旧记录 quality=null）时显示灰色“数据质量未记录”，不得伪装成齐全。 */
export function DataQualityPanel({
  quality,
  present,
}: {
  quality?: LeekQuality | null;
  present?: boolean | null;
}) {
  if (!quality) {
    if (present === false) {
      return (
        <section className="border border-panel-line bg-panel-soft p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-display text-[15px] text-ink">数据完整性</h2>
            <span className="text-[12px] text-ink-soft">数据质量未记录</span>
          </div>
          <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">
            该期由旧版本生成或仅为历史归档，未保存数据质量明细；不能据此判断当日关键数据是否齐全。
          </p>
        </section>
      );
    }
    return null;
  }
  const idx = quality.index_as_of?.per_index ?? {};
  const cov = quality.zt_hist_coverage;
  const missing = quality.missing ?? [];
  const boardsSource = quality.boards?.source;
  const boardsLabel = `板块${
    boardsSource === "ths"
      ? "（ths）"
      : boardsSource === "sina"
        ? "（sina 49）"
        : quality.boards?.ok
          ? ""
          : "（缺）"
  }`;
  return (
    <section className="border border-panel-line bg-panel p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-[15px]">数据完整性</h2>
        <span className={`text-[12px] ${quality.critical_ok ? "text-success" : "text-warning"}`}>
          {quality.critical_ok ? "关键数据齐全" : "关键数据不完整"}
        </span>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Chip ok={quality.index_as_of?.ok} label={`指数当天${quality.index_as_of?.ok ? "" : "（缺）"}`} />
        <Chip ok={quality.amount?.ok} label={`成交额${quality.amount?.ok ? "" : "（缺）"}`} />
        <Chip
          ok={quality.breadth?.ok}
          label={`涨跌家数${quality.breadth?.stat_date ? ` ${quality.breadth.stat_date}` : ""}${
            quality.breadth?.ok ? "" : "（缺）"
          }`}
        />
        <Chip ok={quality.zt?.ok} label={`涨停池${quality.zt?.ok ? "" : "（缺）"}`} />
        <Chip ok={quality.zb?.ok} label={`炸板池${quality.zb?.ok ? "" : "（缺）"}`} />
        {quality.dt !== undefined && (
          <Chip ok={quality.dt.ok} label={`跌停池${quality.dt.ok ? "" : "（不可得）"}`} />
        )}
        <Chip
          ok={cov?.ok}
          label={`涨停历史 ${cov?.valid ?? 0}/${cov?.total ?? 0}${
            cov?.min_required ? `（需≥${cov.min_required}）` : ""
          }`}
        />
        <Chip ok={quality.boards?.ok} label={boardsLabel} />
        {quality.news !== undefined && (
          <Chip
            ok={quality.news.ok}
            label={`快讯 ${quality.news.count ?? 0} 条${
              quality.news.source && quality.news.source !== "none" ? `（${quality.news.source}）` : ""
            }`}
          />
        )}
        {quality.timeline !== undefined && (
          <Chip ok={quality.timeline.ok} label="尾盘时间轴" />
        )}
        <Chip ok={quality.etfs?.ok} label={`ETF${quality.etfs?.ok ? "" : "（缺）"}`} />
        {quality.llm !== undefined && (
          <Chip
            ok={quality.llm.error ? false : quality.llm.used ? true : undefined}
            label={
              quality.llm.used
                ? "文案：LLM 改写"
                : quality.llm.error
                  ? "文案：规则稿（LLM 失败）"
                  : "文案：规则稿"
            }
          />
        )}
      </div>
      {Object.keys(idx).length > 0 && (
        <div className="mt-3 grid gap-0.5 text-[11.5px] leading-5 text-ink-soft">
          {Object.entries(idx).map(([name, v]) => (
            <div key={name} className="num">
              <span className="text-ink">{name}</span>：来源 <b>{v.source ?? "unknown"}</b> ·{" "}
              {v.as_of_present ? (
                <span className="text-success">含当日</span>
              ) : (
                <span className="text-warning">缺当日（最新 {v.last_date ?? "—"}）</span>
              )}
              {v.has_amount ? " · 成交额可用" : " · 无成交额"}
            </div>
          ))}
        </div>
      )}
      {cov?.repaired ? (
        <p className="mt-2 text-[11.5px] text-ink-soft">本次机会式修复涨停历史 {cov.repaired} 天。</p>
      ) : null}
      {missing.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11.5px] leading-5 text-warning">
          {missing.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
