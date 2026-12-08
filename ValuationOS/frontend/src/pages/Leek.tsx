import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Stamp } from "../components/Stamp";
import { Skeleton } from "../components/Skeleton";
import { api } from "../lib/api";

type Score = { key: string; name: string; score: number; label: string; color: string };
type DayItem = { date: string; status: string; scores: Score[]; created_at?: string };
type RunResult = { date: string; status: string; files?: { cjk?: number } };

const ORDER = ["market_heat", "money_effect", "discussion", "fear_greed", "risk_appetite"];
const DIM_NAME: Record<string, string> = {
  market_heat: "市场热度",
  money_effect: "赚钱效应",
  discussion: "讨论热度",
  fear_greed: "恐贪情绪",
  risk_appetite: "风险偏好",
};
const STATUS_CN: Record<string, string> = {
  succeeded: "成功",
  degraded: "降级完成",
  failed: "失败",
  canceled: "已取消",
  running: "运行中",
};

function scoreOf(item: DayItem, key: string): Score | undefined {
  return item.scores?.find((s) => s.key === key);
}

/** 五温度计迷你柱：高度∝分数，颜色取当日色阶（悬停见数值与判定）。 */
function MiniThermos({ item }: { item: DayItem }) {
  return (
    <span
      className="inline-flex items-end gap-[3px]"
      role="img"
      aria-label={ORDER.map((k) => {
        const s = scoreOf(item, k);
        return `${s?.name ?? k}${s?.score ?? "—"}度`;
      }).join("，")}
    >
      {ORDER.map((key) => {
        const s = scoreOf(item, key);
        const h = s ? Math.max(4, Math.round(s.score * 0.22)) : 4;
        return (
          <span
            key={key}
            title={s ? `${s.name} ${s.score}° · ${s.label}` : key}
            className="w-[7px] rounded-[1px] transition-transform hover:scale-y-110"
            style={{ height: h, backgroundColor: s?.color ?? "var(--color-line)" }}
          />
        );
      })}
    </span>
  );
}

/** 五温度计走势：每支一行小图（SVG 折线 + HTML 圆点，避免拉伸变形）。
 *  规则：虚线=50° 中线；末端点用当日色阶并带 2px 纸面描边；悬停任意点看日期与判定。 */
function TrendSection({ items }: { items: DayItem[] }) {
  const asc = [...items].slice(0, 20).reverse();
  if (asc.length < 2) return null;

  const yOf = (score: number) => 88 - score * 0.76; // 0°→88%，100°→12%

  return (
    <section className="mb-10 border border-line bg-card/60 p-5">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-lg">五温度计走势</h2>
        <span className="num text-[11.5px] text-ink-soft">
          近 {asc.length} 期 · {asc[0].date} → {asc[asc.length - 1].date}
        </span>
      </div>
      <div className="space-y-3">
        {ORDER.map((key) => {
          const pts = asc.map((d, i) => {
            const s = scoreOf(d, key);
            const xp = asc.length === 1 ? 50 : (i / (asc.length - 1)) * 100;
            const yp = yOf(s?.score ?? 0);
            return { xp, yp, s, date: d.date };
          });
          const last = pts[pts.length - 1];
          const color = last.s?.color ?? "var(--color-ink-soft)";
          return (
            <div key={key} className="flex items-center gap-4">
              <span className="w-14 shrink-0 text-[12.5px] text-ink-soft">{DIM_NAME[key]}</span>
              <div
                className="relative h-9 min-w-0 flex-1"
                role="img"
                aria-label={`${DIM_NAME[key]}走势，最近 ${last.s?.score ?? "—"} 度`}
              >
                <svg
                  viewBox="0 0 100 100"
                  preserveAspectRatio="none"
                  className="absolute inset-0 h-full w-full"
                >
                  <line
                    x1="0"
                    y1="50"
                    x2="100"
                    y2="50"
                    stroke="var(--color-line)"
                    strokeWidth="1"
                    strokeDasharray="2 3"
                    vectorEffect="non-scaling-stroke"
                  />
                  <polyline
                    points={pts.map((p) => `${p.xp.toFixed(2)},${p.yp.toFixed(2)}`).join(" ")}
                    fill="none"
                    stroke="var(--color-ink-soft)"
                    strokeWidth="2"
                    strokeLinejoin="round"
                    strokeLinecap="round"
                    vectorEffect="non-scaling-stroke"
                  />
                </svg>
                {pts.map((p, i) => {
                  const isLast = i === pts.length - 1;
                  return (
                    <span
                      key={`${p.date}-${i}`}
                      title={`${p.date} · ${DIM_NAME[key]} ${p.s?.score ?? "—"}° ${p.s?.label ?? ""}`}
                      className="absolute -translate-x-1/2 -translate-y-1/2 cursor-help p-2"
                      style={{ left: `${Math.min(98, Math.max(2, p.xp))}%`, top: `${p.yp}%` }}
                    >
                      <span
                        className={`block rounded-full ${isLast ? "h-2.5 w-2.5" : "h-1.5 w-1.5"}`}
                        style={{
                          backgroundColor: isLast ? color : "var(--color-ink-soft)",
                          boxShadow: "0 0 0 2px var(--color-card)",
                        }}
                      />
                    </span>
                  );
                })}
              </div>
              <span className="w-10 shrink-0 text-right">
                <span className="num text-[15px] font-bold" style={{ color: last.s?.color }}>
                  {last.s?.score ?? "—"}
                </span>
                <span className="text-[10px] text-ink-soft">°</span>
              </span>
            </div>
          );
        })}
      </div>
      <p className="mt-3 text-[11.5px] leading-5 text-ink-soft">
        虚线为 50° 中线；末端色点取当日色阶（红过热 → 绿冰冷）。悬停任意点可见日期与判定。
      </p>
    </section>
  );
}

export default function Leek() {
  const qc = useQueryClient();
  const [day, setDay] = useState("2026-10-29");
  const [mode, setMode] = useState<"replay" | "live">("replay");
  const [riskA, setRiskA] = useState("");
  const [riskD, setRiskD] = useState("");

  const days = useQuery({
    queryKey: ["leek-days"],
    queryFn: () => api<{ items: DayItem[] }>("/leek/days"),
  });

  const run = useMutation({
    mutationFn: () =>
      api<RunResult>("/leek/run", {
        method: "POST",
        body: JSON.stringify({
          date: day,
          mode,
          risk_attack: riskA === "" ? null : Number(riskA),
          risk_defense: riskD === "" ? null : Number(riskD),
        }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["leek-days"] }),
  });

  const latest = days.data?.items?.[0];
  const items = days.data?.items ?? [];

  return (
    <div>
      <PageHeader
        seal="韭"
        title="韭菜指数"
        sub="每日市场情绪温度计：五支锚定公式打分，可复算、可回测。"
        right={<Stamp text="M2 已接通" tone="gold" />}
      />

      <section className="mb-10 border border-line bg-card/60 p-5">
        <div className="flex flex-wrap items-end gap-4">
          <label className="text-[13px]">
            <span className="text-ink-soft">交易日</span>
            <input
              value={day}
              onChange={(e) => setDay(e.target.value)}
              className="num mt-1 block border-2 border-ink bg-card px-3 py-1.5"
              placeholder="YYYY-MM-DD"
            />
          </label>
          <label className="text-[13px]">
            <span className="text-ink-soft">模式</span>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as "replay" | "live")}
              className="mt-1 block border-2 border-ink bg-card px-3 py-1.5"
            >
              <option value="replay">回放（不触网，读缓存/库内历史）</option>
              <option value="live">实时采集（收盘后运行）</option>
            </select>
          </label>
          <label className="text-[13px]">
            <span className="text-ink-soft">进攻组%（可选）</span>
            <input
              value={riskA}
              onChange={(e) => setRiskA(e.target.value)}
              className="num mt-1 block w-24 border-2 border-ink bg-card px-3 py-1.5"
              placeholder="-2.3"
            />
          </label>
          <label className="text-[13px]">
            <span className="text-ink-soft">防御组%（可选）</span>
            <input
              value={riskD}
              onChange={(e) => setRiskD(e.target.value)}
              className="num mt-1 block w-24 border-2 border-ink bg-card px-3 py-1.5"
              placeholder="-0.4"
            />
          </label>
          <button
            onClick={() => run.mutate()}
            disabled={run.isPending}
            className="border-2 border-ink bg-ink px-6 py-2 font-display tracking-[0.25em] text-paper transition-colors hover:bg-accent disabled:cursor-wait disabled:bg-ink/50"
          >
            {run.isPending ? "运行中…" : "运 行"}
          </button>
          <button
            onClick={() => {
              setDay("2026-10-29");
              setMode("replay");
              setRiskA("-2.3");
              setRiskD("-0.4");
            }}
            className="border border-line px-3 py-2 text-[12.5px] text-ink-soft transition-colors hover:border-ink hover:text-ink"
          >
            预置：回放 10-29
          </button>
        </div>
        {run.isPending && (
          <p className="mt-3 flex items-center gap-2 text-[12.5px] text-ink-soft">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-gold opacity-60 motion-reduce:animate-none" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-gold" />
            </span>
            实时采集含节流与重试，约需 1–2 分钟；渲染长图约 15 秒。
          </p>
        )}
        {run.isError && (
          <p className="mt-3 border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
            运行失败：{String(run.error)}
          </p>
        )}
        {run.isSuccess && (
          <p className="mt-3 text-[12.5px] text-bear" role="status">
            已完成 {run.data.date}（{run.data.status}）· 可见中文 {run.data.files?.cjk ?? "—"} 字
          </p>
        )}
      </section>

      {days.isLoading ? (
        <section className="mb-10">
          <Skeleton className="mb-3 h-6 w-48" />
          <div className="grid grid-cols-5 gap-3 max-[900px]:grid-cols-2">
            {[...Array(5)].map((_, i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
        </section>
      ) : latest ? (
        <section className="mb-10">
          <div className="mb-3 flex items-baseline justify-between">
            <h2 className="font-display text-lg">最近一期 · {latest.date}</h2>
            <Link
              to={`/leek/${latest.date}`}
              className="text-[12.5px] text-accent hover:underline"
            >
              查看报告 →
            </Link>
          </div>
          <div className="grid grid-cols-5 gap-3 max-[900px]:grid-cols-2">
            {ORDER.map((key) => {
              const s = scoreOf(latest, key);
              return (
                <div
                  key={key}
                  className="border border-line bg-card px-4 py-3 transition-colors hover:border-ink/40"
                >
                  <div className="text-[12px] text-ink-soft">{s?.name ?? key}</div>
                  <div className="num mt-1 text-[26px] font-bold" style={{ color: s?.color }}>
                    {s?.score ?? "—"}
                    <span className="text-[12px] text-ink-soft">°</span>
                  </div>
                  <div className="text-[11.5px]" style={{ color: s?.color }}>
                    {s?.label ?? ""}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ) : (
        <EmptyState
          title="还没有复盘记录"
          hint="选择交易日与模式后点击「运行」；首期建议先用预置回放验证 2026-10-29。"
        />
      )}

      <TrendSection items={items} />

      <section>
        <h2 className="mb-3 font-display text-lg">历史台账</h2>
        <table className="w-full border-t border-line text-[13px]">
          <thead>
            <tr className="border-b border-line text-left text-ink-soft">
              <th className="py-2">日期</th>
              <th>状态</th>
              <th>五温度计（热度 / 赚钱 / 讨论 / 恐贪 / 偏好）</th>
              <th className="text-right">报告</th>
            </tr>
          </thead>
          <tbody>
            {days.isLoading &&
              [...Array(2)].map((_, i) => (
                <tr key={i}>
                  <td colSpan={4} className="py-2">
                    <Skeleton className="h-7 w-full" />
                  </td>
                </tr>
              ))}
            {items.map((item) => (
              <tr
                key={item.date}
                className="border-b border-line/60 transition-colors hover:bg-paper-deep/40"
              >
                <td className="num py-2">{item.date}</td>
                <td>{STATUS_CN[item.status] ?? item.status}</td>
                <td className="py-1.5">
                  <MiniThermos item={item} />
                </td>
                <td className="text-right">
                  <Link to={`/leek/${item.date}`} className="text-accent hover:underline">
                    查看 →
                  </Link>
                </td>
              </tr>
            ))}
            {!days.isLoading && !items.length && (
              <tr>
                <td colSpan={4} className="py-4 text-ink-soft">
                  暂无记录
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
