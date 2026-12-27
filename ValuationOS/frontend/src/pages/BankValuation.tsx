import { useParams } from "react-router-dom";
import { BankOverviewView } from "../components/bank/BankOverviewView";
import { BankDetailView } from "../components/bank/BankDetailView";

/**
 * 银行估值（PM 条目 5 · 前端）：
 * - /banks → 总览（A 股 / 港股，筛选/搜索/排序/刷新；美股暂未开放，不暴露入口）；
 * - /banks/:market/:code → 个股估值卡（事实区 / 可调假设 / 三锚结果 / 观察价 / 反求 / 敏感性 / 三情景），
 *   支持深链直达；只调用 /api/banks/* 只读 GET 与无状态 POST /api/banks/valuation（以及手动触发的刷新 POST）。
 */
export default function BankValuation() {
  const { market, code } = useParams<{ market?: string; code?: string }>();
  if (market && code) {
    return <BankDetailView market={market} code={code} />;
  }
  return <BankOverviewView />;
}
