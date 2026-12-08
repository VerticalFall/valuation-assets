import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Stamp } from "../components/Stamp";
import { api } from "../lib/api";

const MARKETS = ["自动识别", "A股", "港股", "美股", "韩股"];
const DELIVERABLES = ["文字报告", "Excel 模型", "图表仪表盘", "PDF"];

type Question = { key: string; title: string; body: string; recommend: string };
type Intake = {
  id: string;
  company: string;
  questions: Question[];
  llm?: { used: boolean; error?: string };
};
type Suggestion = { code: string; name: string; market: string };

export default function ResearchNew() {
  const [params] = useSearchParams();
  const navigate = useNavigate();

  const [company, setCompany] = useState(params.get("q") ?? "");
  const [code, setCode] = useState("");
  const [market, setMarket] = useState("自动识别");
  const [focus, setFocus] = useState("");
  const [deliverables, setDeliverables] = useState<string[]>([...DELIVERABLES]);

  const [intake, setIntake] = useState<Intake | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [showSuggest, setShowSuggest] = useState(false);

  useEffect(() => {
    if (intake) return;
    const q = company.trim();
    if (q.length < 2) {
      setSuggestions([]);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const data = await api<{ items: Suggestion[] }>(
          `/companies/search?q=${encodeURIComponent(q)}`,
        );
        setSuggestions(data.items ?? []);
      } catch {
        setSuggestions([]);
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [company, intake]);

  const makeIntake = useMutation({
    mutationFn: () =>
      api<Intake>("/research/intake", {
        method: "POST",
        body: JSON.stringify({ company: company.trim(), code, market }),
      }),
    onSuccess: (data) => {
      setIntake(data);
      const seed: Record<string, string> = {};
      for (const q of data.questions) seed[q.key] = q.recommend;
      setAnswers(seed);
      setShowSuggest(false);
    },
  });

  const confirmIntake = useMutation({
    mutationFn: () =>
      api<{ job_id: string }>(`/research/intake/${intake?.id}/answers`, {
        method: "POST",
        body: JSON.stringify({ answers }),
      }),
    onSuccess: (data) => navigate(`/jobs/${data.job_id}`),
  });

  const directStart = useMutation({
    mutationFn: () =>
      api<{ id: string }>("/research/jobs", {
        method: "POST",
        body: JSON.stringify({ company: company.trim(), code, market, focus, deliverables }),
      }),
    onSuccess: (data) => navigate(`/jobs/${data.id}`),
  });

  function toggle(d: string) {
    if (d === "文字报告") return; // 文字报告为必选基线
    setDeliverables((prev) =>
      prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d],
    );
  }

  if (intake) {
    return (
      <div>
        <PageHeader
          seal="单"
          title="研究确认单"
          sub={`${intake.company} · grilling 式关键信息确认；回答后即启动完整研究。`}
          right={
            <div className="flex items-center gap-3">
              <Stamp text={intake.llm?.used ? "LLM 生成" : "静态问题集"} tone="gold" />
              <button
                onClick={() => {
                  setIntake(null);
                  setAnswers({});
                }}
                className="text-[12.5px] text-accent hover:underline"
              >
                返回修改 →
              </button>
            </div>
          }
        />
        <p className="mb-5 max-w-2xl text-[13px] leading-6 text-ink-soft">
          每问已附推荐答案，可直接采纳或改成你的决定；确认后答案随任务冻结，执行 Agent
          不再向用户提问。
          {intake.llm && !intake.llm.used && (
            <span className="text-gold">
              （LLM 不可用，已回退静态问题集：{intake.llm.error ?? "未知原因"}）
            </span>
          )}
        </p>

        <div className="grid grid-cols-12 gap-6 max-[900px]:grid-cols-1">
          <div className="col-span-8 space-y-4 max-[900px]:col-span-1">
            {intake.questions.map((q, i) => (
              <div key={q.key} className="border border-line bg-card/70 p-5">
                <div className="flex items-baseline gap-3">
                  <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-ink font-display text-[12px] text-paper">
                    {i + 1}
                  </span>
                  <div>
                    <div className="font-display text-[15px]">{q.title}</div>
                    <p className="mt-1 text-[12.5px] leading-6 text-ink-soft">{q.body}</p>
                  </div>
                </div>
                <div className="mt-3 flex items-start gap-2 border-l-2 border-gold bg-note px-3 py-2 text-[12.5px] leading-6">
                  <span className="shrink-0 font-bold text-gold">➡️ 推荐</span>
                  <span className="text-ink-soft">{q.recommend}</span>
                </div>
                <textarea
                  value={answers[q.key] ?? ""}
                  onChange={(e) => setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))}
                  rows={2}
                  className="mt-3 w-full border-2 border-ink bg-card px-3 py-2 text-[13.5px] leading-6 outline-none focus:border-accent"
                />
              </div>
            ))}

            <div className="flex flex-wrap items-center gap-4">
              <button
                onClick={() => confirmIntake.mutate()}
                disabled={confirmIntake.isPending}
                className="border-2 border-ink bg-ink px-8 py-3 font-display text-[14px] tracking-[0.3em] text-paper hover:bg-accent disabled:cursor-wait disabled:bg-ink/40"
              >
                {confirmIntake.isPending ? "创建任务…" : "按确认单启动研究"}
              </button>
              <button
                onClick={() => directStart.mutate()}
                disabled={directStart.isPending}
                className="text-[12.5px] text-ink-soft underline-offset-4 hover:text-ink hover:underline"
              >
                跳过确认单，直接按当前输入启动
              </button>
            </div>
            {confirmIntake.isError && (
              <p className="border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
                启动失败：{String(confirmIntake.error)}
              </p>
            )}
            {directStart.isError && (
              <p className="border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
                启动失败：{String(directStart.error)}
              </p>
            )}
          </div>

          <aside className="col-span-4 border-l border-line pl-6 text-[13px] leading-7 text-ink-soft max-[900px]:col-span-1 max-[900px]:border-l-0 max-[900px]:border-t max-[900px]:pl-0 max-[900px]:pt-6">
            <div className="font-display text-[15px] text-ink">确认单规则（grilling 协议）</div>
            <ul className="mt-3 list-disc space-y-1 pl-5">
              <li>只确认决策，事实由执行 Agent 自己查证</li>
              <li>每问附推荐答案，「是」即接受推荐</li>
              <li>答案随任务冻结；执行 Agent 不再提问</li>
            </ul>
            <p className="mt-4">研究任务通常 30–120 分钟，进度页可视化全部工具调用。</p>
          </aside>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        seal="研"
        title="新建个股研究"
        sub="巴菲特skill完整流程：生意、护城河、管理层、财务、分红与三情景估值。"
        right={<Stamp text="M4 已接通" tone="gold" />}
      />

      <div className="grid grid-cols-12 gap-10 max-[900px]:grid-cols-1">
        <div className="col-span-7 space-y-6">
          <label className="block">
            <span className="text-[13px] font-medium">公司名称 *</span>
            <div className="relative mt-2">
              <input
                value={company}
                onChange={(e) => {
                  setCompany(e.target.value);
                  setShowSuggest(true);
                }}
                onFocus={() => setShowSuggest(true)}
                onBlur={() => window.setTimeout(() => setShowSuggest(false), 150)}
                placeholder="例如：贵州茅台 / 腾讯控股"
                className="w-full border-2 border-ink bg-card px-4 py-2.5 text-[14px] outline-none focus:border-accent"
              />
              {showSuggest && suggestions.length > 0 && (
                <ul className="absolute z-10 mt-1 max-h-56 w-full overflow-y-auto border-2 border-ink bg-card text-[13px]">
                  {suggestions.map((s) => (
                    <li key={s.code}>
                      <button
                        type="button"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          setCompany(s.name);
                          setCode(s.code);
                          setSuggestions([]);
                        }}
                        className="flex w-full items-baseline justify-between px-3 py-1.5 text-left hover:bg-paper-deep"
                      >
                        <span>{s.name}</span>
                        <span className="num text-[11.5px] text-ink-soft">
                          {s.code} · {s.market}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <span className="mt-1 block text-[11.5px] text-ink-soft">
              输入 2 字以上会出现 A 股代码建议（本地缓存命中即显；首次使用需等后台缓存一次）。
            </span>
          </label>

          <div className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="text-[13px] font-medium">代码（可选，自动识别可留空）</span>
              <input
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="600519.SH / 0700.HK / AAPL"
                className="num mt-2 w-full border-2 border-ink bg-card px-4 py-2.5 text-[14px] outline-none focus:border-accent"
              />
            </label>
            <label className="block">
              <span className="text-[13px] font-medium">上市市场</span>
              <select
                value={market}
                onChange={(e) => setMarket(e.target.value)}
                className="mt-2 w-full border-2 border-ink bg-card px-3 py-2.5 text-[14px] outline-none focus:border-accent"
              >
                {MARKETS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <label className="block">
            <span className="text-[13px] font-medium">研究重点（可选）</span>
            <textarea
              value={focus}
              onChange={(e) => setFocus(e.target.value)}
              rows={3}
              placeholder="例如：重点检查分红可持续性；对 AI 资本开支做压力测试"
              className="mt-2 w-full border-2 border-ink bg-card px-4 py-2.5 text-[14px] leading-6 outline-none focus:border-accent"
            />
          </label>

          <div>
            <span className="text-[13px] font-medium">交付物（文字报告为必选基线）</span>
            <div className="mt-2 flex flex-wrap gap-2">
              {DELIVERABLES.map((d) => {
                const on = deliverables.includes(d);
                const locked = d === "文字报告";
                return (
                  <button
                    key={d}
                    type="button"
                    onClick={() => toggle(d)}
                    className={`border px-3 py-1.5 text-[12.5px] ${
                      on
                        ? "border-ink bg-ink text-paper"
                        : "border-line text-ink-soft hover:border-ink"
                    } ${locked ? "cursor-default opacity-90" : ""}`}
                  >
                    {on ? "✓ " : ""}
                    {d}
                    {locked ? "（必选）" : ""}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <button
              onClick={() => makeIntake.mutate()}
              disabled={!company.trim() || makeIntake.isPending}
              className="border-2 border-ink bg-ink px-8 py-3 font-display text-[14px] tracking-[0.3em] text-paper hover:bg-accent disabled:cursor-not-allowed disabled:bg-ink/40"
            >
              {makeIntake.isPending ? "生成确认单…" : "生成确认单"}
            </button>
            <button
              onClick={() => directStart.mutate()}
              disabled={!company.trim() || directStart.isPending}
              className="text-[12.5px] text-ink-soft underline-offset-4 hover:text-ink hover:underline disabled:opacity-40"
            >
              跳过确认单直接启动
            </button>
          </div>
          {makeIntake.isPending && (
            <p className="text-[12.5px] leading-6 text-ink-soft">
              正在按 grilling 协议生成 3–5 个确认问题（一次轻量 LLM 调用；不可用时自动回退静态问题集）。
            </p>
          )}
          {makeIntake.isError && (
            <p className="border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
              确认单生成失败：{String(makeIntake.error)}
            </p>
          )}
          {directStart.isError && (
            <p className="border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
              启动失败：{String(directStart.error)}
            </p>
          )}
          <p className="text-[12.5px] leading-6 text-ink-soft">
            建议先「生成确认单」核对市场 / 代码 / 重点，再启动研究；任务在后台运行（通常
            30–120 分钟），可随时离开页面。
          </p>
        </div>

        <aside className="col-span-5 border-l border-line pl-6 text-[13px] leading-7 text-ink-soft max-[900px]:border-l-0 max-[900px]:border-t max-[900px]:pl-0 max-[900px]:pt-6">
          <div className="font-display text-[15px] text-ink">研究完成后你会得到</div>
          <ul className="mt-3 list-disc space-y-1 pl-5">
            <li>研究正文（Markdown，含数据来源与口径）</li>
            <li>估值模型 Excel（三情景、敏感性）</li>
            <li>估值仪表盘（PNG / SVG / HTML）</li>
            <li>PDF 归档版</li>
          </ul>
          <p className="mt-5">
            产物自动写入 Obsidian 库{" "}
            <span className="num">06_估值系统/个股研究/</span> 并进入研报库索引。
          </p>
          <p className="mt-3">
            确认单（市场 / 代码 / 研究重点 / 交付物 / 数据截止）会随任务冻结；若自动识别有歧义，
            agent 会在研究中显式写明假设。
          </p>
        </aside>
      </div>
    </div>
  );
}
