import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { DataQualityPanel, type LeekQuality } from "../components/DataQualityPanel";
import {
  LEEK_STATUS_CN,
  LEEK_TRIGGER_CN,
  fmtDT,
  type LeekRunBrief,
} from "../components/LeekStatusCard";
import { api } from "../lib/api";
import { LeekCoverage, type ScoreSummary } from "../components/LeekCoverage";
import { toneColor, toneFromLeekScore } from "../lib/tone";

type DayDetail = {
  date: string;
  status: string;
  score_summary?: ScoreSummary;
  degraded: string[];
  quality?: LeekQuality | null;
  quality_present?: boolean;
  in_ledger?: boolean;
  files: { html?: string; png?: string };
  created_at?: string | null;
};
type RunItem = LeekRunBrief & { id: string; date: string };

export default function LeekDay() {
  const { day } = useParams();
  const q = useQuery({
    queryKey: ["leek-day", day],
    queryFn: () => api<DayDetail>(`/leek/days/${day}`),
    retry: 0,
  });
  const runs = useQuery({
    queryKey: ["leek-runs", "day", day],
    queryFn: () => api<RunItem[]>(`/leek/runs?limit=5&date=${day}`),
    enabled: !!day,
    retry: 0,
  });

  // 长图可能 404（渲染失败非致命）：先探测再给链接，避免破图。
  const [pngOk, setPngOk] = useState<boolean | null>(null);
  const hasPng = !!q.data?.files?.png;
  useEffect(() => {
    setPngOk(null);
    if (!hasPng || !day) {
      setPngOk(false);
      return;
    }
    let alive = true;
    const ctrl = new AbortController();
    fetch(`/api/leek/days/${day}/png`, { signal: ctrl.signal })
      .then((res) => {
        if (alive) setPngOk(res.ok);
        ctrl.abort();
      })
      .catch(() => {
        if (alive && !ctrl.signal.aborted) setPngOk(false);
      });
    return () => {
      alive = false;
      ctrl.abort();
    };
  }, [day, hasPng]);

  const latestRun = runs.data?.[0];
  const data = q.data;
  const qualityMissing = data?.quality_present === false;
  const criticalBad = data?.quality?.critical_ok === false;
  const cov = data?.quality?.zt_hist_coverage;
  const covGap = !!(cov && cov.valid != null && cov.total != null && cov.valid < cov.total);
  const degradedN = data?.degraded?.length ?? 0;
  const incomplete = data?.score_summary?.mean == null;
  const succeededWithGap =
    data?.status === "succeeded" &&
    (qualityMissing || criticalBad || degradedN > 0 || covGap || incomplete);

  const statusTone =
    data == null
      ? "border-line text-ink-soft"
      : data.status === "succeeded"
        ? succeededWithGap
          ? "border-gold/60 bg-note text-gold"
          : "border-bear/50 bg-bear/5 text-bear"
        : data.status === "degraded"
          ? "border-gold/60 bg-note text-gold"
          : data.status === "failed"
            ? "border-bull/50 bg-bull/5 text-bull"
            : "border-line text-ink-soft";

  return (
    <div>
      <PageHeader
        seal="温"
        title={`韭菜指数 · ${day}`}
        sub="五温度计、围观榜与深吃瓜（原始报告内嵌）。"
        right={
          <Link to="/leek" className="text-[12.5px] text-accent hover:underline">
            返回历史 →
          </Link>
        }
      />
      {q.isError && <EmptyState title="报告不存在" hint="该日期尚未生成，或运行尚未完成。" />}
      {q.isLoading && <p className="text-[13px] text-ink-soft">加载中…</p>}
      {data && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[12px]">
            <span className={`inline-block border px-2 py-0.5 ${statusTone}`}>
              {succeededWithGap
                ? "成功（含历史缺口/降级说明）"
                : (LEEK_STATUS_CN[data.status] ?? data.status)}
            </span>
            {qualityMissing ? (
              <span className="inline-block border border-line bg-paper-deep px-2 py-0.5 text-ink-soft">
                数据质量未记录
              </span>
            ) : (
              <span className="text-ink-soft">
                数据质量{data.quality ? (criticalBad ? "有缺项" : "已记录") : "未记录"}
              </span>
            )}
            {degradedN > 0 && (
              <span className="inline-block border border-gold/60 bg-note px-2 py-0.5 text-gold">
                降级/缺口说明 {degradedN} 条
              </span>
            )}
            {covGap && (
              <span className="text-ink-soft">
                涨停历史 {cov?.valid}/{cov?.total}
              </span>
            )}
            {data.created_at && (
              <span className="num text-ink-soft">生成于 {fmtDT(data.created_at)}</span>
            )}
            {latestRun ? (
              <span className="inline-flex flex-wrap items-center gap-1.5 text-ink-soft">
                <span className="text-ink-soft">最近运行：</span>
                <span className="border border-line px-1.5 py-0.5 text-[11px]">
                  {LEEK_TRIGGER_CN[latestRun.trigger ?? ""] ?? latestRun.trigger ?? "未知"}
                </span>
                <span>
                  {LEEK_STATUS_CN[latestRun.status ?? ""] ?? latestRun.status ?? "—"}
                  {latestRun.started_at ? ` · ${fmtDT(latestRun.started_at)}` : ""}
                </span>
                <span className="num text-[11px]" title={latestRun.id}>
                  #{latestRun.id.slice(0, 8)}
                </span>
              </span>
            ) : (
              <span className="text-ink-soft" title="运行台账自 2026-12-09 启用">
                运行来源：台账启用前/未知
              </span>
            )}
          </div>

          <div className="mb-2 flex flex-wrap items-center gap-3">
            {data.score_summary?.items.map((s) => (
              <span key={s.key} className="border border-line bg-card px-3 py-1.5 text-[12.5px]">
                {s.name}{" "}
                <b className="num" style={{ color: toneColor(toneFromLeekScore(s.score)) }}>
                  {s.score == null ? "—" : `${s.score}°`}
                </b>
                {s.state === "partial" ? " · 估算" : ""}
              </span>
            ))}
            {hasPng && pngOk === true && (
              <a
                href={`/api/leek/days/${day}/png`}
                target="_blank"
                rel="noreferrer"
                className="text-[12.5px] text-accent hover:underline"
              >
                打开长图 PNG →
              </a>
            )}
            {hasPng && pngOk === false && (
              <span className="border border-line bg-card px-2.5 py-1 text-[12px] text-ink-soft">
                长图不可用，可查看下方 HTML
              </span>
            )}
            {hasPng && pngOk === null && (
              <span className="text-[11.5px] text-ink-soft">长图可用性检查中…</span>
            )}
          </div>
          <div className="mb-4"><LeekCoverage summary={data.score_summary} /></div>
          <DataQualityPanel quality={data.quality} present={data.quality_present} />
          {degradedN > 0 && (
            <p className="mb-4 border border-dashed border-gold/60 bg-note px-3 py-2 text-[12px] leading-6 text-ink-soft">
              数据降级：{data.degraded.join("；")}
            </p>
          )}
          {incomplete && <p className="mb-2 text-xs text-ink-soft">历史原稿和长图可能用 50 表示缺失。请以上方有效读数为准。</p>}
          {data.files.html ? (
            <iframe
              title={`韭菜指数报告 ${data.date}`}
              src={`/api/leek/days/${day}/html`}
              className="h-[1200px] w-full max-w-full border border-line bg-card"
            />
          ) : (
            <EmptyState title="HTML 产物缺失" hint="报告中只有部分文件，请重新运行该日期。" />
          )}
        </>
      )}
    </div>
  );
}
