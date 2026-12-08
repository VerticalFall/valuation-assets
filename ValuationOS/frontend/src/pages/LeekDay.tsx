import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { api } from "../lib/api";

type Score = { key: string; name: string; score: number; label: string; color: string; degraded?: boolean };
type DayDetail = {
  date: string;
  status: string;
  scores: Score[];
  degraded: string[];
  files: { html?: string; png?: string };
};

export default function LeekDay() {
  const { day } = useParams();
  const q = useQuery({
    queryKey: ["leek-day", day],
    queryFn: () => api<DayDetail>(`/leek/days/${day}`),
    retry: 0,
  });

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
      {q.data && (
        <>
          <div className="mb-6 flex flex-wrap items-center gap-3">
            {q.data.scores.map((s) => (
              <span key={s.key} className="border border-line bg-card px-3 py-1.5 text-[12.5px]">
                {s.name}{" "}
                <b className="num" style={{ color: s.color }}>
                  {s.score}°
                </b>
                {s.degraded ? " ·降级" : ""}
              </span>
            ))}
            {q.data.files.png && (
              <a
                href={`/api/leek/days/${day}/png`}
                target="_blank"
                rel="noreferrer"
                className="text-[12.5px] text-accent hover:underline"
              >
                打开长图 PNG →
              </a>
            )}
          </div>
          {q.data.degraded.length > 0 && (
            <p className="mb-4 border border-dashed border-gold/60 bg-note px-3 py-2 text-[12px] leading-6 text-ink-soft">
              数据降级：{q.data.degraded.join("；")}
            </p>
          )}
          {q.data.files.html ? (
            <iframe
              title="韭菜指数报告"
              src={`/api/leek/days/${day}/html`}
              className="h-[1200px] w-full border border-line bg-card"
            />
          ) : (
            <EmptyState title="HTML 产物缺失" hint="报告中只有部分文件，请重新运行该日期。" />
          )}
        </>
      )}
    </div>
  );
}
