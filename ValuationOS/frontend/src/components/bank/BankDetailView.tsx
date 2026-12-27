import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { PageHeader } from "../PageHeader";
import { EmptyState } from "../EmptyState";
import { Skeleton } from "../Skeleton";
import { Badge } from "../ui/Badge";
import { apiErrorMessage } from "../../lib/api";
import {
  BANK_MARKET_LABELS,
  addWatch,
  fetchBankDetail,
  fmtDateTime,
  fmtDay,
  fmtNum,
  postBankValuation,
  removeWatch,
  type BankAssumptionEntry,
  type BankDetail,
  type BankMarket,
  type BankValuationOverrides,
} from "../../lib/bank";
import { BankAlertBar, InlineNotice } from "./common";
import { BankDeepReportPanel } from "./DeepReportPanel";
import { BankFactsPanel } from "./FactsPanel";
import {
  ASSUMPTION_FIELD_KEYS,
  BankAssumptionsPanel,
  initAssumptionInputs,
  parseFieldInput,
  toDecimal,
  type AssumptionDirty,
  type AssumptionInputs,
  type FieldKey,
} from "./AssumptionsPanel";
import { BankResultsPanel } from "./ResultsPanel";

/**
 * 个股估值卡（/banks/:market/:code，深链直达）：
 * - 事实区（GET /api/banks/{market}/{code}）→ 假设区（可改/可重置，默认来自 detail.defaults）→ 结果区；
 * - 假设变更 450ms 防抖后自动 POST /api/banks/valuation（无状态纯计算）；「计算」按钮立即重算；
 * - 未修改的字段不发送（沿用后端默认），从而保留接口给出的来源标签（报告值/默认假设）。
 */

function clockText(ts: number): string {
  try {
    return new Date(ts).toLocaleTimeString("zh-CN", { hour12: false });
  } catch {
    return "";
  }
}

export function BankDetailView({ market, code }: { market: string; code: string }) {
  const mkt = (market ?? "").trim().toUpperCase();
  const codeNorm = code ?? "";
  const validMarket = mkt === "CN" || mkt === "HK";
  const backHref = validMarket && mkt === "HK" ? "/banks?market=HK" : "/banks";
  const qc = useQueryClient();
  const [watchNotice, setWatchNotice] = useState<string | null>(null);

  const detailQ = useQuery({
    queryKey: ["bank-detail", mkt, codeNorm],
    queryFn: () => fetchBankDetail(mkt, codeNorm),
    enabled: validMarket,
    retry: 0,
    staleTime: 60_000,
  });
  const detail = detailQ.data;

  // 关注/取消关注：乐观更新 detail.watched，失败回滚并提示；成功后刷新总览缓存。
  const watchM = useMutation({
    mutationFn: (next: boolean) =>
      next ? addWatch(mkt, codeNorm) : removeWatch(mkt, codeNorm),
    onMutate: (next) => {
      const prev = qc.getQueryData<BankDetail>(["bank-detail", mkt, codeNorm]);
      if (prev) {
        qc.setQueryData<BankDetail>(["bank-detail", mkt, codeNorm], { ...prev, watched: next });
      }
      return { prev };
    },
    onSuccess: (res) => {
      const cur = qc.getQueryData<BankDetail>(["bank-detail", mkt, codeNorm]);
      if (cur) {
        qc.setQueryData<BankDetail>(["bank-detail", mkt, codeNorm], {
          ...cur,
          watched: !!res.watched,
        });
      }
      setWatchNotice(null);
      qc.invalidateQueries({ queryKey: ["bank-overview"] });
    },
    onError: (err, _next, ctx) => {
      if (ctx?.prev) {
        qc.setQueryData<BankDetail>(["bank-detail", mkt, codeNorm], ctx.prev);
      }
      setWatchNotice(`关注操作失败：${apiErrorMessage(err, "请求失败")}`);
    },
  });

  const [inputs, setInputs] = useState<AssumptionInputs | null>(null);
  const [dirty, setDirty] = useState<AssumptionDirty>({});
  const defaultsRef = useRef<Record<string, BankAssumptionEntry> | null>(null);

  const overrides: BankValuationOverrides = useMemo(() => {
    const out: BankValuationOverrides = {};
    if (!inputs) return out;
    for (const key of ASSUMPTION_FIELD_KEYS) {
      if (!dirty[key]) continue;
      const parsed = parseFieldInput(inputs[key]);
      if (parsed.state === "ok") out[key] = toDecimal(key, parsed.value);
    }
    return out;
  }, [inputs, dirty]);
  const payloadKey = JSON.stringify(overrides);

  const invalidCount = useMemo(() => {
    if (!inputs) return 0;
    return ASSUMPTION_FIELD_KEYS.filter((k) => parseFieldInput(inputs[k]).state === "invalid").length;
  }, [inputs]);

  // 防抖：输入稳定 450ms 后才发起新的估值请求，避免每次按键都请求。
  const [debouncedKey, setDebouncedKey] = useState("{}");
  const [manualTick, setManualTick] = useState(0);
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedKey(payloadKey), 450);
    return () => window.clearTimeout(t);
  }, [payloadKey]);

  const sentOverrides: BankValuationOverrides = useMemo(() => {
    try {
      return JSON.parse(debouncedKey) as BankValuationOverrides;
    } catch {
      return {};
    }
  }, [debouncedKey]);

  const valuationQ = useQuery({
    queryKey: ["bank-valuation", mkt, code, debouncedKey, manualTick],
    queryFn: () => postBankValuation(mkt, code, sentOverrides),
    enabled: validMarket,
    retry: 0,
    placeholderData: (prev) => prev,
  });

  // 首次取得默认假设（detail.defaults 优先，其次 valuation.assumptions_used）→ 初始化输入框。
  useEffect(() => {
    if (inputs != null) return;
    const defaults = detail?.defaults?.defaults ?? valuationQ.data?.assumptions_used ?? null;
    if (!defaults) return;
    defaultsRef.current = defaults;
    setInputs(initAssumptionInputs(defaults));
  }, [inputs, detail, valuationQ.data]);

  function handleInput(key: FieldKey, value: string) {
    setInputs((prev) => ({ ...(prev ?? initAssumptionInputs(null)), [key]: value }));
    setDirty((prev) => ({ ...prev, [key]: true }));
  }

  function handleReset() {
    setInputs(initAssumptionInputs(defaultsRef.current));
    setDirty({});
    setDebouncedKey("{}");
    setManualTick((n) => n + 1);
  }

  function handleCalc() {
    setDebouncedKey(payloadKey);
    setManualTick((n) => n + 1);
  }

  if (!validMarket) {
    return (
      <div data-bank-detail>
        <PageHeader seal="银" title="银行估值" sub="个股估值卡" right={<Link to="/banks" className="btn btn-outline btn-sm" data-bank-back>← 返回总览</Link>} />
        <InlineNotice tone="error">
          未知市场「{market}」：仅支持 CN（A 股）与 HK（港股）。
        </InlineNotice>
      </div>
    );
  }

  const headerTitle = detail ? `${detail.name} ${detail.code}` : `${mkt} ${code}`;
  const headerSub = detail
    ? `${BANK_MARKET_LABELS[detail.market as BankMarket] ?? detail.market} · ${detail.category}${
        detail.dual_listed && detail.a_code ? ` · A+H（对应 A 股 ${detail.a_code}，两地分别计价）` : ""
      } · 现价 ${fmtNum(detail.price, 2)} ${detail.currency}（数据日 ${fmtDay(detail.price_date)}）· 抓取 ${fmtDateTime(detail.fetched_at)}`
    : "银行估值 · 个股估值卡：事实区 / 假设区 / 三锚结果（PB–ROE · RI · DDM）";

  const valuationResp = valuationQ.data;
  const errorText = valuationQ.isError
    ? apiErrorMessage(valuationQ.error, "估值计算失败")
    : null;
  const fetching = valuationQ.isFetching;
  let calcLabel = "";
  if (invalidCount > 0) {
    calcLabel = `有 ${invalidCount} 项输入无效，无效项不参与计算（留空 = 沿用默认）`;
  } else if (debouncedKey !== payloadKey) {
    calcLabel = "输入已变更，即将自动重算…";
  } else if (valuationQ.isError) {
    calcLabel = "计算失败，见结果区提示";
  } else if (valuationQ.dataUpdatedAt) {
    calcLabel = `已计算 ${clockText(valuationQ.dataUpdatedAt)}`;
  }

  const detailError = detailQ.isError
    ? apiErrorMessage(detailQ.error, "读取银行详情失败")
    : null;

  return (
    <div data-bank-detail>
      <PageHeader
        seal="银"
        title={headerTitle}
        sub={headerSub}
        right={
          <>
            {detail?.stale && (
              <Badge tone="warning" size="sm" title={detail.stale_reason ?? "数据陈旧"}>
                stale
              </Badge>
            )}
            {detail && (
              <button
                type="button"
                data-bank-watch={detail.code}
                data-bank-watched={detail.watched ? "true" : "false"}
                aria-pressed={!!detail.watched}
                aria-label={detail.watched ? `取消关注 ${detail.name}` : `关注 ${detail.name}`}
                title={detail.watched ? "已关注 · 点击取消关注" : "点击关注（可配合总览「只看关注」筛选）"}
                disabled={watchM.isPending}
                onClick={() => watchM.mutate(!detail.watched)}
                className={`btn btn-outline btn-sm ${detail.watched ? "border-accent/50 text-accent" : ""}`}
              >
                <span aria-hidden className="text-[13px] leading-none">
                  {detail.watched ? "★" : "☆"}
                </span>
                {detail.watched ? "已关注" : "关注"}
              </button>
            )}
            {detail?.dual_listed && detail.a_code && (
              <Link to={`/banks/CN/${detail.a_code}`} className="btn btn-ghost btn-sm">
                查看 A 股 {detail.a_code}
              </Link>
            )}
            <Link to={backHref} className="btn btn-outline btn-sm" data-bank-back>
              <span aria-hidden>←</span> 返回银行估值总览
            </Link>
          </>
        }
      />

      {watchNotice && (
        <InlineNotice tone="error" className="mb-4" attr={{ "data-bank-watch-error": "true" }}>
          {watchNotice}
        </InlineNotice>
      )}

      {detailError && !detail && (
        <>
          <EmptyState
            icon="bank"
            title="未能打开该银行"
            hint={detailError}
            action={
              <Link to={backHref} className="btn btn-outline btn-sm">
                ← 返回银行估值总览
              </Link>
            }
          />
        </>
      )}

      {detailQ.isLoading && !detail && (
        <div className="space-y-4">
          <Skeleton className="h-[300px] w-full" />
          <Skeleton className="h-[220px] w-full" />
          <Skeleton className="h-[360px] w-full" />
        </div>
      )}

      {detail && (
        <div className="space-y-4">
          <BankAlertBar alerts={detail.alerts} notes={detail.alert_notes} />

          <BankFactsPanel detail={detail} />

          {inputs ? (
            <BankAssumptionsPanel
              inputs={inputs}
              dirty={dirty}
              used={valuationResp?.assumptions_used}
              defaults={detail.defaults?.defaults ?? defaultsRef.current ?? undefined}
              keRange={valuationResp?.ke_reference_range ?? detail.defaults?.ke_reference_range ?? null}
              defaultsNote={valuationResp?.defaults_note ?? null}
              missing={valuationResp?.missing}
              formulaVersion={valuationResp?.formula_version ?? detail.defaults?.formula_version ?? null}
              pending={fetching}
              calcLabel={calcLabel}
              onInput={handleInput}
              onReset={handleReset}
              onCalc={handleCalc}
            />
          ) : (
            <Skeleton className="h-[240px] w-full" />
          )}

          <BankResultsPanel
            resp={valuationResp}
            loading={valuationQ.isLoading && !valuationResp}
            fetching={fetching}
            errorText={errorText}
          />

          <BankDeepReportPanel market={detail.market} code={detail.code} />

          <p className="border-t border-line pt-3 text-[11px] leading-5 text-ink-soft">
            本页事实来自本地银行数据底座快照（只读 SQLite）；估值由假设驱动、纯函数复算（不调用
            LLM、不写库）。三锚并列、不自动加权；仅供研究，不构成买卖指令。
          </p>
        </div>
      )}
    </div>
  );
}
