import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AuditBadge, ratingPaused, type ResearchAudit } from "../components/ResearchAudit";
import { IndependentBadge } from "../components/IndependentReview";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { EmptyState } from "../components/EmptyState";
import { Skeleton } from "../components/Skeleton";
import { Badge } from "../components/ui/Badge";
import { Icon } from "../components/ui/Icon";
import { Segmented } from "../components/ui/Segmented";
import { api, apiErrorMessage } from "../lib/api";

type ReportItem = {
  id: string;
  code: string;
  market: string;
  name: string;
  report_date: string;
  title: string;
  display_rating: string | null;
  audit?: ResearchAudit;
  checked?: boolean;
  quality: number | null;
  confidence: number | null;
  confidence_label: string | null;
  source: string;
  version: number;
  is_latest: boolean;
  invalid?: boolean;
  invalid_reason?: string | null;
  invalid_at?: string | null;
};

type ReportsResponse = {
  items: ReportItem[];
  total: number;
  counts_by_source: Record<string, number>;
  counts_by_market: Record<string, number>;
  counts_by_rating: Record<string, number>;
  counts_by_audit?: Record<string, number>;
  invalid_count?: number;
};

const MARKETS = ["全部", "A股", "港股", "美股", "韩股"];
const SOURCES = [
  { key: "全部", label: "全部来源" },
  { key: "workshop", label: "工坊" },
  { key: "history", label: "资产库历史" },
] as const;
const SORTS = [
  { key: "report_date_desc", label: "报告日（新→旧）" },
  { key: "quality_desc", label: "按评分口径分组" },
  { key: "name_asc", label: "公司名称（A→Z）" },
] as const;
const RATING_ORDER = [
  "便宜",
  "合理偏低",
  "合理",
  "合理偏贵",
  "略贵",
  "偏贵",
  "昂贵",
  "很贵",
  "非常贵",
  "极贵",
  "极度昂贵",
  "高估",
  "增持",
  "观察",
  "回避",
  "中性",
  "减持",
  "卖出",
  "买入",
];

const RATING_TONE: Record<string, string> = {
  便宜: "text-bear border-bear",
  合理偏低: "text-bear border-bear",
  合理: "text-accent border-accent",
  合理偏贵: "text-gold border-gold",
  略贵: "text-gold border-gold",
  偏贵: "text-gold border-gold",
  昂贵: "text-bull border-bull",
  很贵: "text-bull border-bull",
  非常贵: "text-bull border-bull",
  极贵: "text-bull border-bull",
  极度昂贵: "text-bull border-bull",
  高估: "text-bull border-bull",
  买入: "text-bear border-bear",
  增持: "text-bear border-bear",
  中性: "text-accent border-accent",
  减持: "text-bull border-bull",
  卖出: "text-bull border-bull",
};

const AUDIT_EMPTY_TITLE: Record<string, string> = {
  pending: "没有需要处理的研报",
  independent: "暂无独立复核发现分歧的报告",
  legacy: "暂无旧稿提取报告",
  checked: "暂无已人工复核报告",
  blocked: "暂无评级暂缓报告",
  review: "暂无待复核报告",
  passed: "暂无内部核验通过报告",
  invalid: "暂无已标记无效报告",
};

function SourceBadge({ source }: { source: string }) {
  const workshop = source === "workshop";
  return (
    <Badge tone={workshop ? "accent" : "warning"} size="sm">
      {workshop ? "工坊" : "资产库历史"}
    </Badge>
  );
}

function ReportRow({
  r,
  showDate,
  allVersions,
}: {
  r: ReportItem;
  showDate: boolean;
  allVersions: boolean;
}) {
  return (
    <li className="max-[640px]:mb-2 max-[640px]:border max-[640px]:border-line max-[640px]:bg-card/60 max-[640px]:p-3 min-[640px]:border-b min-[640px]:border-line/60">
      <Link
        to={`/reports/${r.id}`}
        className="group flex min-w-0 flex-col gap-2 min-[640px]:flex-row min-[640px]:flex-wrap min-[640px]:items-start min-[640px]:justify-between min-[640px]:gap-x-5"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="text-[14px] font-medium transition-colors group-hover:text-accent">
              {r.name}
            </span>
            <span className="num text-[11px] text-ink-soft">{r.code}</span>
            <Badge tone="outline" size="sm">
              {r.market}
            </Badge>
            <SourceBadge source={r.source} />
            {allVersions ? (
              <Badge
                tone={r.is_latest ? "success" : "neutral"}
                size="sm"
                title={r.is_latest ? "同公司同报告日的最新版本" : "历史版本"}
              >
                第 {r.version || 1} 版{r.is_latest ? " · 最新" : " · 旧版"}
              </Badge>
            ) : (
              r.version > 1 && (
                <Badge tone="warning" size="sm">
                  第 {r.version} 版
                </Badge>
              )
            )}
            {showDate && (
              <span className="num text-[11px] text-ink-soft">{r.report_date}</span>
            )}
          </div>
          <p className="mt-1 text-[12px] leading-5 text-ink-soft">{r.title}</p>
          {r.invalid && (
            <p className="mt-1 break-words text-[11.5px] leading-4 text-bull">
              已标记无效：{r.invalid_reason || "—"}
              {r.invalid_at && <span className="num ml-1 text-ink-soft">（{r.invalid_at.replace("T", " ")}）</span>}
              <span className="ml-1 text-ink-soft">· 评级暂缓，不计入待办</span>
            </p>
          )}
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-1.5 min-[640px]:max-w-[48%] min-[640px]:justify-end">
          {r.invalid ? (
            <Badge tone="danger" size="sm" title={r.invalid_reason ?? "已标记无效"}>
              已标记无效
            </Badge>
          ) : (
            <>
              <AuditBadge audit={r.audit} />
              {(r.audit?.structured || r.audit?.independent_review) && <IndependentBadge review={r.audit.independent_review} />}
              {r.checked && <Badge tone="accent" size="sm">已人工复核</Badge>}
            </>
          )}
          {r.invalid || ratingPaused(r.audit) ? null : r.display_rating ? (
            <span
              className={`inline-block rotate-[-1.5deg] border px-1.5 py-0.5 text-[11px] ${
                RATING_TONE[r.display_rating] ?? "border-line text-ink-soft"
              }`}
            >
              {r.display_rating}
            </span>
          ) : (
            <Badge tone="outline" size="sm">
              评级 {r.audit?.rating_origin ?? "—"}
            </Badge>
          )}
          <Badge tone="outline" size="sm" className="min-w-0 max-w-full" title={r.audit?.score_scheme || undefined}>
            <span className="shrink-0">质量 <span className="num">{r.quality ?? "—"}</span></span>
            {r.quality != null && <span className="truncate"> · {r.audit?.score_scheme || "口径不明"}</span>}
          </Badge>
          <Badge tone="outline" size="sm">
            置信{" "}
            <span className="num">
              {r.confidence_label ?? (r.confidence != null ? String(r.confidence) : "—")}
              {r.audit?.confidence_mapped ? " · 定性" : r.confidence != null && r.confidence_label ? ` · ${r.confidence}` : ""}
            </span>
          </Badge>
          <span className="ml-1 inline-flex items-center gap-0.5 text-[11.5px] text-accent">
            阅读
            <Icon name="chevron-right" size={12} />
          </span>
        </div>
      </Link>
    </li>
  );
}

export default function Reports() {
  const qc = useQueryClient();
  const [search, setSearch] = useSearchParams();
  const auditStatus = search.get("audit") ?? "";
  const [market, setMarket] = useState("全部");
  const [source, setSource] = useState<(typeof SOURCES)[number]["key"]>("全部");
  const [rating, setRating] = useState("全部");
  const [sort, setSort] = useState<(typeof SORTS)[number]["key"]>("report_date_desc");
  const [mode, setMode] = useState<"latest" | "all">("latest");
  const [q, setQ] = useState("");

  const params = new URLSearchParams();
  if (auditStatus) params.set("audit_status", auditStatus);
  if (market !== "全部") params.set("market", market);
  if (source !== "全部") params.set("source", source);
  if (rating !== "全部") params.set("rating", rating);
  if (sort !== "report_date_desc") params.set("sort", sort);
  if (mode === "all") params.set("all_versions", "1");
  if (q.trim()) params.set("q", q.trim());

  const list = useQuery({
    queryKey: ["reports", auditStatus, market, source, rating, sort, mode, q.trim()],
    queryFn: () => api<ReportsResponse>(`/reports?${params.toString()}`),
  });

  const scan = useMutation({
    mutationFn: () =>
      api<{ scanned: number; db_after: number; skipped_count: number }>("/reports/scan", {
        method: "POST",
      }),
    onSuccess: () => qc.invalidateQueries({ predicate: q => /^(report|tracking)/.test(String(q.queryKey[0])) }),
  });

  const data = list.data;
  const ratingOptions = useMemo(() => {
    const known = Object.keys(data?.counts_by_rating ?? {});
    const extras = known.filter((r) => !RATING_ORDER.includes(r)).sort();
    return [...RATING_ORDER, ...extras];
  }, [data]);

  const groups = useMemo(() => {
    const items = data?.items ?? [];
    if (sort === "name_asc") {
      return [
        {
          key: "all",
          label: "按公司名称排序",
          items,
        },
      ];
    }
    const map = new Map<string, ReportItem[]>();
    for (const it of items) {
      const key = sort === "quality_desc" ? it.audit?.score_scheme || "未注明口径 · 不参与排名" : it.report_date;
      const arr = map.get(key) ?? [];
      arr.push(it);
      map.set(key, arr);
    }
    if (sort === "quality_desc") {
      map.get("未注明口径 · 不参与排名")?.sort((a,b) => b.report_date.localeCompare(a.report_date));
    }
    return Array.from(map.entries()).map(([date, items]) => ({ key: date, label: date, items }));
  }, [data, sort]);

  const sourceTotal = (data?.counts_by_source.workshop ?? 0) + (data?.counts_by_source.history ?? 0);
  const auditCount = (key: string) => {
    const n = key === "invalid" ? data?.invalid_count : data?.counts_by_audit?.[key];
    return n == null ? "" : `（${n}）`;
  };
  const auditNote = new Map([
    ["pending", "这里列出内部核验或独立复核发现的问题。仅含旧稿提取、已人工复核和已标记无效的报告不计入待办。"],
    ["independent", "仅列出独立复核发现分歧或疑点的有效报告。登记人工复核后仍保留在这里，评级限制不变。"],
    ["passed", "内部核验只检查数据一致性。即使公式与摘要一致，独立复核仍可能发现分歧并暂缓评级。"],
    ["legacy", "旧稿缺少 research.json，仅从正文提取信息。保留原文，缺失的评分和置信度不补值，也不计入首页待办。"],
    ["invalid", "标记无效后保留原文件，不展示评级，不计入待办和评级统计。可在详情页撤销。"],
  ]).get(auditStatus);

  return (
    <div>
      <PageHeader
        seal="档"
        title="研报库"
        sub="默认展示同一公司同日的最新版本。原文评级可用于检索，核验条件不足时暂停展示评级和安全边际。"
        right={
          <button
            onClick={() => scan.mutate()}
            disabled={scan.isPending}
            className="btn btn-primary"
          >
            <Icon name="refresh" size={14} />
            {scan.isPending ? "索引中…" : "刷新索引"}
          </button>
        }
      />

      {scan.isSuccess && (
        <p className="mb-4 text-[12.5px] text-bear">
          索引完成：共 {scan.data.scanned} 份报告入库（跳过 {scan.data.skipped_count} 个非标准目录）。
        </p>
      )}
      {scan.isError && (
        <p className="mb-4 border border-bull/40 bg-bull/5 px-3 py-2 text-[12.5px] text-bull">
          索引失败：{apiErrorMessage(scan.error, "索引失败")}
        </p>
      )}

      <div className="mb-5 space-y-3 rounded-[var(--radius-panel)] border border-line bg-card/40 p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索公司 / 代码 / 标题"
            aria-label="搜索公司名称或代码"
            className="control min-w-0 flex-1 min-[640px]:max-w-[320px]"
          />
          <label className="flex items-center gap-1.5 text-[11.5px] text-ink-soft">
            排序
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as (typeof SORTS)[number]["key"])}
              aria-label="排序方式"
              className="rounded-[var(--radius-control)] border border-line bg-card px-2 py-1.5 text-[12px] text-ink outline-none focus:border-accent"
            >
              {SORTS.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <select className="control text-[12px]" aria-label="研究核验状态" value={auditStatus}
            onChange={e => setSearch(e.target.value ? { audit: e.target.value } : {})}>
            <option value="">全部核验状态</option>
            <option value="pending">需处理{auditCount("pending")}</option>
            <option value="independent">独立复核有分歧{auditCount("independent")}</option>
            <option value="legacy">旧稿提取{auditCount("legacy")}</option>
            <option value="invalid">已标记无效{auditCount("invalid")}</option>
            <option value="checked">已人工复核{auditCount("checked")}</option>
            <option value="blocked">内部核验 · 评级暂缓{auditCount("blocked")}</option>
            <option value="review">内部核验 · 待复核{auditCount("review")}</option>
            <option value="passed">内部核验通过{auditCount("passed")}</option>
          </select>
          <Segmented
            ariaLabel="版本范围"
            optionDataAttr="report-mode"
            options={[
              { id: "latest", label: "最新版" },
              { id: "all", label: "全部版本" },
            ]}
            value={mode}
            onChange={setMode}
            className="min-w-[168px]"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11px] text-ink-soft">市场</span>
          {MARKETS.map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMarket(m)}
              aria-pressed={market === m}
              className="chip"
            >
              {m}
              {m !== "全部" && (
                <span className="num chip-count ml-0.5">{data?.counts_by_market?.[m] ?? 0}</span>
              )}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11px] text-ink-soft">来源</span>
          {SOURCES.map((s) => (
            <button
              key={s.key}
              type="button"
              onClick={() => setSource(s.key)}
              aria-pressed={source === s.key}
              className="chip"
            >
              {s.label}
              {s.key !== "全部" && (
                <span className="num chip-count ml-0.5">{data?.counts_by_source?.[s.key] ?? 0}</span>
              )}
            </button>
          ))}
        </div>

        {ratingOptions.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11px] text-ink-soft">原文评级</span>
            <button
              type="button"
              onClick={() => setRating("全部")}
              aria-pressed={rating === "全部"}
              className="chip"
            >
              全部评级
            </button>
            {ratingOptions.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRating(r)}
                aria-pressed={rating === r}
                className="chip"
              >
                {r}
                {rating === "全部" && (
                  <span className="num chip-count ml-0.5">
                    {data?.counts_by_rating?.[r] ?? 0}
                  </span>
                )}
              </button>
            ))}
          </div>
        )}
      </div>

      {auditNote && (
        <p className="mb-3 rounded-[var(--radius-control)] border border-dashed border-line px-3 py-2 text-[11.5px] leading-5 text-ink-soft">
          {auditNote}
        </p>
      )}

      {data && (
        <p className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] text-ink-soft">
          <span>
            共 <b className="num text-ink">{data.total}</b> 份
            {mode === "latest" ? "（最新版）" : "（全部版本）"}
          </span>
          <span>
            来源（当前筛选）：工坊 <span className="num">{data.counts_by_source.workshop ?? 0}</span> · 资产库历史{" "}
            <span className="num">{data.counts_by_source.history ?? 0}</span>
          </span>
          <span>
            市场（当前筛选）：A股 <span className="num">{data.counts_by_market["A股"] ?? 0}</span> · 港股{" "}
            <span className="num">{data.counts_by_market["港股"] ?? 0}</span> · 美股{" "}
            <span className="num">{data.counts_by_market["美股"] ?? 0}</span> · 韩股{" "}
            <span className="num">{data.counts_by_market["韩股"] ?? 0}</span>
          </span>
          {source === "全部" && sourceTotal > 0 && (
            <span className="text-ink-soft/70">（计数随筛选联动）</span>
          )}
        </p>
      )}

      {list.isLoading && (
        <div className="space-y-2">
          {[...Array(8)].map((_, i) => (
            <Skeleton key={i} className="h-9 w-full" />
          ))}
        </div>
      )}
      {list.isError && (
        <div className="border border-bull/40 bg-bull/5 px-3 py-2.5 text-[12.5px] text-bull">
          研报索引读取失败：{apiErrorMessage(list.error, "请确认后端在线")}
        </div>
      )}

      {data && data.items.length === 0 && (
        <EmptyState
          title={
            q.trim()
              ? "没有匹配的报告"
              : (auditStatus && AUDIT_EMPTY_TITLE[auditStatus]) || "暂无报告"
          }
          hint={
            q.trim()
              ? `没有找到与「${q.trim()}」匹配的报告；试试公司简称、代码或调整筛选。`
              : auditStatus === "legacy"
                ? "旧稿提取报告（无 research.json）会单列在这里，不计入首页待办，仍可查看原文。"
                : auditStatus === "invalid"
                  ? "标为无效的旧报告会单列在这里：评级暂缓、不计入待办，可在详情撤销或重新研究。"
                  : auditStatus
                    ? "当前核验状态筛选下没有报告；可切换「全部核验状态」或调整其它筛选。"
                    : "点击「刷新索引」把资产库历史输出与 vault/research 的研报收进台账。"
          }
        />
      )}

      {data && data.items.length > 0 && (
        <div>
          {groups.map((g) => (
            <section key={g.key} className="mb-1">
              <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2 border-b border-line pb-1">
                <h2 className="num min-w-0 font-display text-[13.5px] [overflow-wrap:anywhere]">{g.label}</h2>
                <span className="num text-[11px] text-ink-soft">
                  {g.items.length} 份
                  {sort === "report_date_desc" && mode === "latest" ? " · 默认最新版" : ""}
                </span>
              </div>
              <ul className="min-[640px]:border-x min-[640px]:border-line/40 min-[640px]:px-3">
                {g.items.map((r) => (
                  <ReportRow
                    key={r.id}
                    r={r}
                    showDate={sort !== "report_date_desc"}
                    allVersions={mode === "all"}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}

      <p className="mt-4 text-[11px] text-ink-soft">
        质量分 / 置信度缺失显示“—”；来源与市场为 E2 规范化后的短标签，原始值保留在索引中以供追溯。
      </p>
    </div>
  );
}
