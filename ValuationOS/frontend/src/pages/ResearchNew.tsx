import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Stamp } from "../components/Stamp";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { api, type AppSettings } from "../lib/api";
import {
  DELIVERABLES,
  DELIVERY_PRESETS,
  QUICK_DELIVERABLES,
  RESEARCH_TIME_NOTE,
  activeDeliveryPreset,
  sanitizeDeliverables,
  type DeliveryPreset,
  type ResearchMode,
} from "../lib/research";

const MARKETS = ["自动识别", "A股", "港股", "美股", "韩股"];

type Question = { key: string; title: string; body: string; recommend: string };
type Intake = {
  id: string;
  company: string;
  questions: Question[];
  llm?: { used: boolean; error?: string };
};
type Suggestion = { code: string; name: string; market: string };

const TICKER_STOP = new Set([
  "US", "GAAP", "HK", "KS", "SH", "SZ", "BJ", "PDF", "PE", "PB", "ROE", "DCF",
  "ETF", "IPO", "AI", "ESG", "CEO", "CFO", "OK", "LLM", "API", "UI", "ADR",
  "ADS", "TTM", "EPS", "FCF", "NPV", "ROIC", "A", "H", "B",
]);

/** 从推荐答案里提取一个干净代码（提示仍展示整句，但不整句提交）。 */
function extractCodeFromText(text: string): string {
  const t = (text ?? "").trim();
  if (!t) return "";
  let m = t.match(/(\d{6})\.(SH|SZ|BJ)/i);
  if (m) return `${m[1]}.${m[2].toUpperCase()}`;
  m = t.match(/(\d{6})\.KS/i);
  if (m) return `${m[1]}.KS`;
  m = t.match(/(\d{4,5})\.HK/i);
  if (m) return `${m[1]}.HK`;
  m = t.match(/(^|[^\dA-Za-z])(\d{6})(?![.\dA-Za-z])/);
  if (m) return m[2];
  const exact = t.toUpperCase();
  if (/^[A-Z][A-Z0-9]{0,4}(\.[A-Z]{1,2})?$/.test(exact) && !TICKER_STOP.has(exact)) {
    return exact;
  }
  m = t.match(/(^|[^A-Za-z0-9.])([A-Z][A-Z0-9]{0,4}(\.[A-Z]{1,2})?)(?![A-Za-z0-9.])/);
  if (m && !TICKER_STOP.has(m[2])) return m[2];
  return "";
}

/** 确认单默认答案：code/market 不再把 recommend 整句作为提交值。 */
function seedAnswers(
  questions: Question[],
  mode: ResearchMode,
  marketFallback: string,
  codeFallback: string,
  deliverables: string[],
): Record<string, string> {
  const seed: Record<string, string> = {};
  const picked = MARKETS.includes(marketFallback) ? marketFallback : "";
  for (const q of questions) {
    if (q.key === "market") {
      const rec = q.recommend ?? "";
      const hit = MARKETS.find((m) => m !== "自动识别" && rec.includes(m));
      seed.market = (picked && picked !== "自动识别" ? picked : null) ?? hit ?? "自动识别";
    } else if (q.key === "code") {
      seed.code = codeFallback.trim() || extractCodeFromText(q.recommend ?? "");
    } else if (q.key === "deliverables") {
      // 沿用用户当前的交付物选择，而不是按模式重置默认值。
      seed.deliverables = (
        deliverables.length ? deliverables : mode === "quick" ? QUICK_DELIVERABLES : DELIVERABLES
      ).join("、");
    } else {
      seed[q.key] = "";
    }
  }
  return seed;
}

/** 提交前轻量清洗：market 收敛到枚举，超长 code 交给后端提取/待核实。 */
function cleanAnswers(src: Record<string, string>, mode: ResearchMode): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(src)) {
    let val = (value ?? "").trim();
    if (key === "market") val = MARKETS.includes(val) ? val : "自动识别";
    if (key === "code" && val.length > 40) val = "";
    out[key] = val;
  }
  out.mode = mode;
  return out;
}

function parseDeliverableText(text: string): string[] {
  // 只按白名单完整标签匹配，避免把「Excel 模型」按空白拆成「Excel」「模型」。
  return DELIVERABLES.filter((d) => (text ?? "").includes(d));
}

export default function ResearchNew() {
  const [params] = useSearchParams();
  const navigate = useNavigate();

  const [company, setCompany] = useState(params.get("q") ?? "");
  const [code, setCode] = useState("");
  const [market, setMarket] = useState("自动识别");
  const [focus, setFocus] = useState("");
  const [mode, setMode] = useState<ResearchMode>("quick");
  const [deliverables, setDeliverables] = useState<string[]>([...QUICK_DELIVERABLES]);

  // 研究默认值：仅在用户尚未手动改过模式/交付物且确认单未打开时套用；失败保持硬编码回退。
  const userTouchedDefaults = useRef(false);
  const settingsQ = useQuery({
    queryKey: ["settings"],
    queryFn: () => api<AppSettings>("/settings"),
    retry: 0,
    staleTime: 30_000,
  });
  const [intake, setIntake] = useState<Intake | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [showSuggest, setShowSuggest] = useState(false);
  const [suggestLoading, setSuggestLoading] = useState(false);
  const [suggestQueried, setSuggestQueried] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const abortRef = useRef<AbortController | null>(null);
  const reqSeq = useRef(0);
  const suggestId = "company-suggest-list";

  useEffect(() => {
    if (intake) return;
    const q = company.trim();
    if (q.length < 2) {
      setSuggestions([]);
      setSuggestLoading(false);
      setSuggestQueried(false);
      setActiveIndex(-1);
      return;
    }
    const seq = ++reqSeq.current;
    const timer = window.setTimeout(async () => {
      abortRef.current?.abort();
      const ac = new AbortController();
      abortRef.current = ac;
      setSuggestLoading(true);
      try {
        const params = new URLSearchParams({ q });
        if (market !== "自动识别") params.set("market", market);
        const data = await api<{ items: Suggestion[] }>(`/companies/search?${params}`, {
          signal: ac.signal,
        });
        if (seq !== reqSeq.current) return;
        setSuggestions(data.items ?? []);
        setActiveIndex(-1);
      } catch (err) {
        if ((err as Error).name !== "AbortError" && seq === reqSeq.current) {
          setSuggestions([]);
        }
      } finally {
        if (seq === reqSeq.current) {
          setSuggestLoading(false);
          setSuggestQueried(true);
        }
      }
    }, 300);
    return () => window.clearTimeout(timer);
  }, [company, market, intake]);

  useEffect(() => {
    if (activeIndex < 0) return;
    document.getElementById(`company-opt-${activeIndex}`)?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  // 设置里的研究默认值只做“初始值”：用户已手动选择或已打开确认单时不覆盖。
  useEffect(() => {
    const s = settingsQ.data;
    if (!s || intake || userTouchedDefaults.current) return;
    setMode(s.default_research_mode === "full" ? "full" : "quick");
    setDeliverables(sanitizeDeliverables(s.default_deliverables));
  }, [settingsQ.data, intake]);

  function selectSuggestion(s: Suggestion) {
    setCompany(s.name);
    setCode(s.code);
    if (["A股", "港股", "美股"].includes(s.market)) setMarket(s.market);
    setSuggestions([]);
    setShowSuggest(false);
    setActiveIndex(-1);
  }

  function onCompanyKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") {
      setShowSuggest(false);
      setActiveIndex(-1);
      return;
    }
    if (!suggestions.length) {
      if (e.key === "ArrowDown" && company.trim().length >= 2) setShowSuggest(true);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setShowSuggest(true);
      setActiveIndex((i) => (i + 1) % suggestions.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setShowSuggest(true);
      setActiveIndex((i) => (i <= 0 ? suggestions.length - 1 : i - 1));
    } else if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      selectSuggestion(suggestions[activeIndex]);
    } else if (e.key === "Tab") {
      setShowSuggest(false);
    }
  }

  const makeIntake = useMutation({
    mutationFn: () =>
      api<Intake>("/research/intake", {
        method: "POST",
        body: JSON.stringify({ company: company.trim(), code, market, mode }),
      }),
    onSuccess: (data) => {
      setIntake(data);
      setAnswers(seedAnswers(data.questions, mode, market, code, deliverables));
      setShowSuggest(false);
    },
  });

  const confirmIntake = useMutation({
    mutationFn: () =>
      api<{ job_id: string }>(`/research/intake/${intake?.id}/answers`, {
        method: "POST",
        body: JSON.stringify({ answers: cleanAnswers(answers, mode) }),
      }),
    onSuccess: (data) => navigate(`/jobs/${data.job_id}`),
  });

  const directStart = useMutation({
    mutationFn: () =>
      api<{ id: string }>("/research/jobs", {
        method: "POST",
        body: JSON.stringify({
          company: company.trim(),
          code: code.trim(),
          market: MARKETS.includes(market) ? market : "自动识别",
          focus,
          deliverables,
          mode,
        }),
      }),
    onSuccess: (data) => navigate(`/jobs/${data.id}`),
  });

  function toggle(d: string) {
    if (d === "文字报告") return; // 文字报告为必选基线
    userTouchedDefaults.current = true;
    setDeliverables((prev) =>
      prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d],
    );
  }

  function changeMode(next: ResearchMode) {
    userTouchedDefaults.current = true;
    setMode(next);
    // 切换模式保留当前交付物勾选，不静默重置（预设按钮才会同时调整模式与交付物）。
  }

  function applyPreset(preset: DeliveryPreset) {
    userTouchedDefaults.current = true;
    setMode(preset.mode);
    setDeliverables([...preset.deliverables]);
  }

  const activePreset = activeDeliveryPreset(mode, deliverables);
  const willGet = [
    { key: "md", label: "研究正文（Markdown，含数据来源与口径）", on: true },
    { key: "excel", label: "估值模型 Excel（三情景、敏感性）", on: deliverables.includes("Excel 模型") },
    { key: "dashboard", label: "估值仪表盘（PNG / SVG / HTML）", on: deliverables.includes("图表仪表盘") },
    { key: "pdf", label: "PDF 归档版", on: deliverables.includes("PDF") },
  ].filter((item) => item.on);
  const presetNote =
    activePreset?.id === "text"
      ? "仅文字报告：基于完整模式的研究深度，只交付 Markdown 正文；目标约 10–12 分钟，尚无真实样本，待实测。"
      : activePreset?.id === "core"
        ? "核心交付：近期 2 次实测 2.8–4.1 分钟（quick）。"
        : activePreset?.id === "full"
          ? "全套四件套：近期 2 次实测 25.2–29.0 分钟（full）。"
          : "自定义交付组合：耗时随交付物增加；实际取决于数据源与交付物。";

  function toggleAnswerDeliverable(d: string, current: string[]) {
    if (d === "文字报告") return;
    const set = new Set(current);
    if (set.has(d)) set.delete(d);
    else set.add(d);
    set.add("文字报告");
    const ordered = DELIVERABLES.filter((x) => set.has(x));
    setAnswers((prev) => ({ ...prev, deliverables: ordered.join("、") }));
  }

  if (intake) {
    return (
      <div>
        <PageHeader
          seal="单"
          title="研究确认单"
          sub={`${intake.company} · grilling 式关键信息确认；回答后即启动${mode === "quick" ? "快速研究" : "完整研究"}。`}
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
              <div key={q.key} className="rounded-[var(--radius-panel)] border border-line bg-card/70 p-5">
                <div className="flex items-baseline gap-3">
                  <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-ink font-display text-[12px] text-paper">
                    {i + 1}
                  </span>
                  <div>
                    <div className="font-display text-[15px]">{q.title}</div>
                    <p className="mt-1 text-[12.5px] leading-6 text-ink-soft">{q.body}</p>
                  </div>
                </div>
                <div className="mt-3 flex items-start gap-2 rounded-r-[var(--radius-control)] border-l-2 border-gold bg-note px-3 py-2 text-[12.5px] leading-6">
                  <span className="inline-flex shrink-0 items-center gap-1 font-medium text-gold">
                    <Icon name="arrow-right" size={13} />
                    推荐
                  </span>
                  <span className="text-ink-soft">{q.recommend}</span>
                </div>
                {q.key === "market" ? (
                  <select
                    value={answers.market ?? "自动识别"}
                    onChange={(e) => setAnswers((prev) => ({ ...prev, market: e.target.value }))}
                    className="control mt-3"
                  >
                    {MARKETS.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                ) : q.key === "code" ? (
                  <>
                    <input
                      value={answers.code ?? ""}
                      onChange={(e) => setAnswers((prev) => ({ ...prev, code: e.target.value }))}
                      placeholder="留空 = 待核实；如 600519.SH / 0700.HK / AAPL / 000660.KS"
                      className="control num mt-3"
                    />
                    <span className="mt-1 block text-[11px] leading-5 text-ink-soft">
                      仅接受合法代码：A 股 6 位（可带 .SH/.SZ/.BJ）、港股 4–5 位 + .HK、美股代码、韩股 6
                      位 + .KS；留空由服务端按市场核实。
                    </span>
                  </>
                ) : q.key === "deliverables" ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {DELIVERABLES.map((d) => {
                      const current = parseDeliverableText(answers.deliverables ?? "");
                      const on = current.includes(d);
                      const locked = d === "文字报告";
                      return (
                        <button
                          key={d}
                          type="button"
                          onClick={() => toggleAnswerDeliverable(d, current)}
                          aria-pressed={on}
                          className={`chip ${locked ? "cursor-default opacity-90" : ""}`}
                        >
                          {on && <Icon name="check" size={12} />}
                          {d}
                          {locked ? "（必选）" : ""}
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <textarea
                    value={answers[q.key] ?? ""}
                    onChange={(e) => setAnswers((prev) => ({ ...prev, [q.key]: e.target.value }))}
                    rows={2}
                    placeholder={
                      q.key === "focus" ? "留空 = 无特别要求，按标准完整研究执行" : "留空 = 采用推荐口径"
                    }
                    className="control mt-3 leading-6"
                  />
                )}
              </div>
            ))}

            <div className="flex flex-wrap items-center gap-4">
              <button
                onClick={() => confirmIntake.mutate()}
                disabled={confirmIntake.isPending}
                className="btn btn-primary px-8 py-3 font-display text-[14px] tracking-[0.24em] disabled:cursor-wait"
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
            <p className="mt-4">
              {mode === "quick"
                ? "快速模式近期 2 次实测 2.8–4.1 分钟"
                : "完整模式近期 2 次实测 25.2–29.0 分钟"}
              ；实际取决于数据源与交付物。进度页可视化全部工具调用。
            </p>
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
                  setActiveIndex(-1);
                }}
                onFocus={() => setShowSuggest(true)}
                onBlur={() => window.setTimeout(() => setShowSuggest(false), 150)}
                onKeyDown={onCompanyKeyDown}
                placeholder="例如：贵州茅台 / 腾讯控股 / AAPL"
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={
                  showSuggest &&
                  company.trim().length >= 2 &&
                  (suggestLoading || suggestions.length > 0 || suggestQueried)
                }
                aria-controls={showSuggest && company.trim().length >= 2 ? suggestId : undefined}
                aria-activedescendant={activeIndex >= 0 ? `company-opt-${activeIndex}` : undefined}
                className="control text-[14px]"
              />
              {showSuggest &&
                company.trim().length >= 2 &&
                (suggestLoading || suggestions.length > 0 || suggestQueried) && (
                  <ul
                    id={suggestId}
                    role="listbox"
                    className="absolute z-10 mt-1 max-h-64 w-full overflow-y-auto rounded-[var(--radius-control)] border border-line bg-card text-[13px] shadow-pop"
                  >
                    {suggestLoading && suggestions.length === 0 && (
                      <li className="px-3 py-2 text-ink-soft">搜索中…</li>
                    )}
                    {!suggestLoading && suggestions.length === 0 && suggestQueried && (
                      <li className="px-3 py-2 text-ink-soft">无匹配，可直接手输</li>
                    )}
                    {suggestions.map((s, i) => (
                      <li
                        key={`${s.market}-${s.code}`}
                        id={`company-opt-${i}`}
                        role="option"
                        aria-selected={i === activeIndex}
                      >
                        <button
                          type="button"
                          tabIndex={-1}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            selectSuggestion(s);
                          }}
                          onMouseEnter={() => setActiveIndex(i)}
                          className={`flex w-full items-baseline justify-between gap-3 px-3 py-1.5 text-left ${
                            i === activeIndex ? "bg-paper-deep" : "hover:bg-paper-deep"
                          }`}
                        >
                          <span className="min-w-0 truncate">{s.name}</span>
                          <span className="num shrink-0 text-[11.5px] text-ink-soft">
                            {s.code} · {s.market}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
            </div>
            <span className="mt-1 block text-[11.5px] text-ink-soft">
              输入 2 字以上出现建议，支持名称 / 代码 / 拼音首字母（如 gzmt）；首次使用需等后台缓存一次。
            </span>
          </label>

          <div className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="text-[13px] font-medium">代码（可选，自动识别可留空）</span>
              <input
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="600519.SH / 0700.HK / AAPL"
                className="control num mt-2 text-[14px]"
              />
            </label>
            <label className="block">
              <span className="text-[13px] font-medium">上市市场</span>
              <select
                value={market}
                onChange={(e) => setMarket(e.target.value)}
                className="control mt-2 text-[14px]"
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
              className="control mt-2 text-[14px] leading-6"
            />
          </label>

          <div>
            <span className="text-[13px] font-medium">研究模式</span>
            <div className="mt-2 grid grid-cols-2 gap-3 max-[640px]:grid-cols-1">
              <button
                type="button"
                onClick={() => changeMode("quick")}
                aria-pressed={mode === "quick"}
                data-research-mode="quick"
                className={`rounded-[var(--radius-control)] border px-4 py-3 text-left transition-colors ${
                  mode === "quick"
                    ? "border-accent bg-accent/10 text-ink"
                    : "border-line bg-card hover:border-ink/30"
                }`}
              >
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-display text-[15px]">快速</span>
                  <span
                    className={`num text-[11px] ${mode === "quick" ? "text-accent" : "text-ink-soft"}`}
                  >
                    近期 2 次实测 2.8–4.1 分钟
                  </span>
                </div>
                <div className="mt-1 text-[11.5px] leading-5 text-ink-soft">
                  核心交付物优先：Markdown + Excel + 仪表盘，默认跳过 PDF 与全量公式复算
                </div>
              </button>
              <button
                type="button"
                onClick={() => changeMode("full")}
                aria-pressed={mode === "full"}
                data-research-mode="full"
                className={`rounded-[var(--radius-control)] border px-4 py-3 text-left transition-colors ${
                  mode === "full"
                    ? "border-accent bg-accent/10 text-ink"
                    : "border-line bg-card hover:border-ink/30"
                }`}
              >
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-display text-[15px]">完整</span>
                  <span
                    className={`num text-[11px] ${mode === "full" ? "text-accent" : "text-ink-soft"}`}
                  >
                    近期 2 次实测 25.2–29.0 分钟
                  </span>
                </div>
                <div className="mt-1 text-[11.5px] leading-5 text-ink-soft">
                  交付物以勾选为准（默认全部与 PDF）、更严格的逐项自检，可随时中断后继续
                </div>
              </button>
            </div>
            <span className="mt-1.5 block text-[11.5px] text-ink-soft">
              快速模式限制 45 个回合 / 12 分钟，到点自动收尾并保留已有产物，可继续补齐。
              切换模式会保留当前交付物勾选；预设会同时调整模式与交付物。
            </span>
          </div>

          <div>
            <span className="text-[13px] font-medium">交付预设</span>
            <div
              className="mt-2 grid grid-cols-3 gap-3 max-[720px]:grid-cols-1"
              role="group"
              aria-label="交付预设"
            >
              {DELIVERY_PRESETS.map((preset) => {
                const active = activePreset?.id === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => applyPreset(preset)}
                    aria-pressed={active}
                    data-preset={preset.id}
                    className={`rounded-[var(--radius-control)] border px-3 py-2.5 text-left transition-colors ${
                      active
                        ? "border-accent bg-accent/10 text-ink"
                        : "border-line bg-card hover:border-ink/30"
                    }`}
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-1.5">
                      <span className="font-display text-[14px]">{preset.label}</span>
                      {preset.id === "text" && (
                        <Badge tone="warning" size="sm">
                          待实测
                        </Badge>
                      )}
                    </div>
                    <div
                      className={`num mt-1 text-[11px] leading-4 ${
                        active ? "text-accent" : "text-ink-soft"
                      }`}
                    >
                      {preset.timeNote}
                    </div>
                    <div className="mt-0.5 text-[11px] leading-4 text-ink-soft">
                      {preset.deliverables.join(" · ")}
                    </div>
                  </button>
                );
              })}
            </div>
            <p className="mt-1.5 text-[11px] leading-5 text-ink-soft">{RESEARCH_TIME_NOTE}</p>
          </div>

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
                    aria-pressed={on}
                    data-deliverable={d}
                    className={`chip ${locked ? "cursor-default opacity-90" : ""}`}
                  >
                    {on && <Icon name="check" size={12} />}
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
              className="btn btn-primary px-8 py-3 font-display text-[14px] tracking-[0.24em]"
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
            建议先「生成确认单」核对市场 / 代码 / 重点，再启动研究；任务在后台运行，可随时离开页面。
            耗时取决于数据源与交付物（近期实测：quick 2.8–4.1 分钟 ×2、full 25.2–29.0 分钟 ×2；
            仅文字预设尚无真实样本）。
          </p>
        </div>

        <aside className="col-span-5 border-l border-line pl-6 text-[13px] leading-7 text-ink-soft max-[900px]:border-l-0 max-[900px]:border-t max-[900px]:pl-0 max-[900px]:pt-6">
          <div className="font-display text-[15px] text-ink">研究完成后你会得到</div>
          <ul className="mt-3 list-disc space-y-1 pl-5">
            {willGet.map((item) => (
              <li key={item.key}>{item.label}</li>
            ))}
          </ul>
          {activePreset?.id === "text" && (
            <p className="mt-3 text-[12px] leading-5 text-gold">
              当前为仅文字交付：不生成 Excel / 仪表盘 / PDF，也不作相关承诺。
            </p>
          )}
          <p className="mt-4 rounded-r-[var(--radius-control)] border-l-2 border-line bg-note/60 px-3 py-2 text-[11.5px] leading-5">
            {presetNote}
          </p>
          <p className="mt-5">
            完整模式的执行顺序要求文字报告先行写入 Obsidian 库{" "}
            <span className="num">vault/research/个股研究/</span>；任务页检测到初稿后显示
            「文字报告已交付（初稿）」并可打开，后续修订以最终产物为准。完成后自动进入研报库索引。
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
