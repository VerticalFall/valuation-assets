import { useState, type ReactNode } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { apiErrorMessage } from "../../lib/api";
import {
  copyPath,
  fetchSystemMap,
  fetchSystemMapDoc,
  formatBytes,
  formatCount,
  revealPath,
  type SystemMapDoc,
  type SystemMapLeekIndex,
  type SystemMapModule,
  type SystemMapNationalTeamIndex,
  type SystemMapReportsIndex,
  type SystemMapRoot,
  type SystemMapSource,
  type SystemMapSubdir,
} from "../../lib/systemMap";
import { CardNotice, SettingsCard } from "./SettingsCard";
import { Skeleton } from "../Skeleton";
import { fmtDT } from "../LeekStatusCard";

/** 按钮基线（高度 ≥32px、键盘可达）；分节内复用。 */
const BTN_CLS =
  "inline-flex min-h-8 items-center justify-center border border-line bg-card px-3 text-[12px] leading-4 text-ink transition-colors hover:border-ink hover:text-accent disabled:cursor-not-allowed disabled:opacity-45";

/** 应用内文字链接（≥32px 触摸目标）。 */
const LINK_CLS =
  "inline-flex min-h-8 items-center text-[12px] text-accent underline decoration-accent/35 underline-offset-2 transition-colors hover:decoration-accent";

const SUBHEAD_CLS = "font-display text-[14px]";

function SubSection({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="border-t border-line/70 pt-4">
      <h3 className={SUBHEAD_CLS}>{title}</h3>
      {hint && <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">{hint}</p>}
      {children}
    </div>
  );
}

function ExistsBadge({ exists }: { exists: boolean }) {
  return (
    <span
      className={`inline-block border px-1.5 py-0.5 text-[11px] leading-4 ${
        exists ? "border-bear/50 text-bear" : "border-bull/50 text-bull"
      }`}
    >
      {exists ? "已找到" : "未找到"}
    </span>
  );
}

const SOURCE_META: Record<string, { label: string; cls: string }> = {
  official: { label: "官方", cls: "border-accent/60 text-accent" },
  third_party: { label: "三方", cls: "border-gold/60 text-gold" },
  local: { label: "本地", cls: "border-line text-ink-soft" },
};

function SourceChip({ source }: { source: SystemMapSource }) {
  const meta =
    SOURCE_META[source.type] ?? { label: source.type || "未知", cls: "border-line text-ink-soft" };
  return (
    <span className="inline-flex max-w-full items-center gap-1 border border-line bg-paper-deep/40 px-1.5 py-0.5 text-[11px] leading-4">
      <span className={`shrink-0 border px-1 ${meta.cls}`}>{meta.label}</span>
      <span className="min-w-0 break-words text-ink-soft">{source.name}</span>
    </span>
  );
}

function CopyPathButton({ text, what }: { text: string; what: string }) {
  const [state, setState] = useState<"idle" | "ok" | "fail">("idle");
  async function onCopy() {
    const ok = await copyPath(text);
    setState(ok ? "ok" : "fail");
    window.setTimeout(() => setState("idle"), 2400);
  }
  return (
    <button
      type="button"
      onClick={onCopy}
      className={BTN_CLS}
      aria-label={`复制${what}路径`}
      title="复制路径到剪贴板；失败时可手动选中路径文本"
    >
      {state === "ok" ? "已复制" : state === "fail" ? "复制失败，请选中路径" : "复制路径"}
    </button>
  );
}

type RevealFeedback = { ok: boolean; text: string };

function useRevealAction() {
  const [feedback, setFeedback] = useState<Record<string, RevealFeedback>>({});
  const mutation = useMutation({
    mutationFn: (key: string) => revealPath(key),
    onSuccess: (_data, key) =>
      setFeedback((prev) => ({ ...prev, [key]: { ok: true, text: "已在本机资源管理器中打开" } })),
    onError: (error, key) =>
      setFeedback((prev) => ({
        ...prev,
        [key]: {
          ok: false,
          text: error instanceof Error ? error.message : "打开失败，请复制路径后手动打开",
        },
      })),
  });
  return { mutation, feedback };
}

type RevealController = ReturnType<typeof useRevealAction>;

function OpenDirButton({
  controller,
  actionKey,
  label,
}: {
  controller: RevealController;
  actionKey: string;
  label: string;
}) {
  const { mutation } = controller;
  const pending = mutation.isPending && mutation.variables === actionKey;
  return (
    <button
      type="button"
      onClick={() => mutation.mutate(actionKey)}
      disabled={mutation.isPending}
      className={BTN_CLS}
      aria-label={`打开目录：${label}`}
      title="在资源管理器中打开（本机操作）"
    >
      {pending ? "打开中…" : "打开目录"}
    </button>
  );
}

function RevealFeedbackLine({
  controller,
  actionKey,
}: {
  controller: RevealController;
  actionKey: string;
}) {
  const fb = controller.feedback[actionKey];
  if (!fb) return null;
  return (
    <p role="status" className={`mt-1.5 text-[11.5px] leading-5 ${fb.ok ? "text-bear" : "text-bull"}`}>
      {fb.text}
    </p>
  );
}

/** 数据根：路径可换行、可选中；open=true 才显示“打开目录”；含凭据不提供打开。 */
function RootCard({ root, controller }: { root: SystemMapRoot; controller: RevealController }) {
  return (
    <li className="border border-line bg-paper-deep/30 px-3 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-medium">{root.name}</span>
        <ExistsBadge exists={root.exists} />
        {root.contains_credentials && (
          <span className="inline-block border border-gold/60 px-1.5 py-0.5 text-[11px] leading-4 text-gold">
            含凭据
          </span>
        )}
      </div>
      <p className="num mt-1.5 select-all break-all text-[11.5px] leading-5 text-ink-soft">
        {root.path}
      </p>
      {root.note && <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">{root.note}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <CopyPathButton text={root.path} what={root.name} />
        {root.open ? (
          <OpenDirButton controller={controller} actionKey={root.key} label={root.name} />
        ) : (
          <span className="text-[11px] leading-5 text-ink-soft">
            不提供打开{root.contains_credentials ? "（含凭据，避免误暴露）" : ""}
          </span>
        )}
      </div>
      <RevealFeedbackLine controller={controller} actionKey={root.key} />
    </li>
  );
}

/** 06 子目录统计：缺失显示未找到与 —；备份单列；截断/错误如实标注。 */
function SubdirStatsTable({ subdirs }: { subdirs: SystemMapSubdir[] }) {
  if (subdirs.length === 0) {
    return <p className="mt-2 text-[12px] text-ink-soft">尚未生成统计（未找到 06 子目录定义）。</p>;
  }
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="ledger-table">
        <thead>
          <tr>
            <th scope="col">子目录</th>
            <th scope="col" className="text-right">
              文件数
            </th>
            <th scope="col" className="text-right">
              大小
            </th>
            <th scope="col" className="text-right">
              备份数
            </th>
            <th scope="col">状态</th>
          </tr>
        </thead>
        <tbody>
          {subdirs.map((s) => (
            <tr key={s.key} className="align-top">
              <td title={s.path}>{s.name}</td>
              <td className="num text-right">{s.exists ? formatCount(s.file_count) : "—"}</td>
              <td className="num text-right">{s.exists ? formatBytes(s.bytes) : "—"}</td>
              <td className="num text-right">
                {s.exists ? formatCount(s.backup_count) : "—"}
              </td>
              <td>
                {s.exists ? (
                  <span className="text-bear">已找到</span>
                ) : (
                  <span className="text-bull">未找到</span>
                )}
                {s.exists && s.truncated && (
                  <span className="block text-[11px] leading-4 text-gold">
                    统计已截断（超 2 万条目）
                  </span>
                )}
                {s.error && (
                  <span className="block break-words text-[11px] leading-4 text-bull">{s.error}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModuleCard({ module: m, controller }: { module: SystemMapModule; controller: RevealController }) {
  return (
    <li className="border border-line bg-paper-deep/30 px-3 py-3">
      <div className="flex flex-wrap items-start gap-2">
        <span className="grid h-7 w-7 shrink-0 place-items-center border border-ink/30 font-display text-[12px]">
          {m.seal}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="text-[13px] font-medium">{m.name}</span>
            <Link to={m.path} className={LINK_CLS} aria-label={`进入${m.name}（${m.path}）`}>
              {m.path} →
            </Link>
          </div>
          <p className="mt-0.5 text-[11.5px] leading-5 text-ink-soft">{m.desc}</p>
        </div>
        {m.open_key && <OpenDirButton controller={controller} actionKey={m.open_key} label={m.name} />}
      </div>

      {m.sources.length > 0 && (
        <div className="mt-2 flex min-w-0 flex-wrap gap-1.5">
          {m.sources.map((s, i) => (
            <SourceChip key={`${s.type}-${s.name}-${i}`} source={s} />
          ))}
        </div>
      )}

      <div className="mt-2 space-y-0.5 break-words text-[11.5px] leading-5 text-ink-soft">
        <p>
          <span className="text-ink">存储：</span>
          {m.storage.length > 0 ? m.storage.join("；") : "—"}
        </p>
        <p>
          <span className="text-ink">刷新：</span>自动 {m.refresh.auto ?? "—"}；手动{" "}
          {m.refresh.manual_api ?? "—"}；补跑 {m.refresh.catch_up ? "支持" : "无"}
        </p>
        {m.fallback && (
          <p>
            <span className="text-ink">失败降级：</span>
            {m.fallback}
          </p>
        )}
      </div>
      {m.open_key && <RevealFeedbackLine controller={controller} actionKey={m.open_key} />}
    </li>
  );
}

function ExternalLinkButton({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex min-h-8 items-center border border-line bg-card px-3 text-[12px] leading-4 text-accent transition-colors hover:border-ink"
    >
      {children}
    </a>
  );
}

function DisabledLinkButton({ children, reason }: { children: ReactNode; reason: string }) {
  return (
    <span
      className="inline-flex min-h-8 cursor-not-allowed items-center border border-line bg-card px-3 text-[12px] leading-4 text-ink-soft opacity-50"
      title={reason}
    >
      {children}
    </span>
  );
}

function LeekIndexBlock({ leek }: { leek: SystemMapLeekIndex }) {
  return (
    <div className="border border-line bg-paper-deep/30 px-3 py-3">
      <h4 className="font-display text-[13px]">韭菜指数 · 最近一期</h4>
      <p className="mt-1 text-[12.5px]">
        {leek.date ? (
          <>
            日期 <span className="num">{leek.date}</span>
            {leek.status && (
              <>
                {" "}
                · 状态 <span className="num">{leek.status}</span>
              </>
            )}
          </>
        ) : (
          <span className="text-ink-soft">尚未生成</span>
        )}
      </p>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        {leek.html_url && leek.online ? (
          <ExternalLinkButton href={leek.html_url}>打开报告 HTML ↗</ExternalLinkButton>
        ) : (
          <DisabledLinkButton reason={leek.note ?? "仅归档未入台账，在线端点不可用"}>
            报告 HTML
          </DisabledLinkButton>
        )}
        {leek.png_url && leek.online ? (
          <ExternalLinkButton href={leek.png_url}>查看长图 ↗</ExternalLinkButton>
        ) : (
          <DisabledLinkButton reason={leek.note ?? "仅归档未入台账，在线端点不可用"}>
            长图
          </DisabledLinkButton>
        )}
        <Link to="/leek" className={LINK_CLS}>
          查看历史 →
        </Link>
      </div>
      {leek.note && <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">{leek.note}</p>}
      {!leek.online && (
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">
          当前仅归档、未入 DB 台账：在线端点依赖台账，可能不可用；可复制上方 06 目录路径后手动查看。
        </p>
      )}
    </div>
  );
}

function NationalTeamIndexBlock({ nt }: { nt: SystemMapNationalTeamIndex }) {
  return (
    <div className="border border-line bg-paper-deep/30 px-3 py-3">
      <h4 className="font-display text-[13px]">国家队持仓 · 最新归档</h4>
      {nt.available ? (
        <>
          <p className="mt-1 text-[12.5px]">
            份额日 <span className="num">{nt.share_date ?? "—"}</span>
            {nt.status && (
              <>
                {" "}
                · 状态 <span className="num">{nt.status}</span>
              </>
            )}
            {nt.started_at && (
              <>
                {" "}
                · 生成于 <span className="num">{fmtDT(nt.started_at)}</span>
              </>
            )}
          </p>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            {nt.html_url ? (
              <ExternalLinkButton href={nt.html_url}>打开看板 HTML ↗</ExternalLinkButton>
            ) : (
              <DisabledLinkButton reason="看板 HTML 尚未生成">看板 HTML</DisabledLinkButton>
            )}
            <Link to="/national-team" className={LINK_CLS}>
              国家队页面 →
            </Link>
          </div>
          {nt.archive_path && (
            <p className="mt-1.5 select-all break-all text-[11px] leading-5 text-ink-soft">
              归档文件：{nt.archive_path}
            </p>
          )}
        </>
      ) : (
        <p className="mt-1 text-[12px] text-ink-soft">尚未生成{nt.note ? `：${nt.note}` : "。"}</p>
      )}
      {nt.available && nt.note && (
        <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">{nt.note}</p>
      )}
    </div>
  );
}

function sourceLabel(source: string | null): string {
  if (!source) return "—";
  return source === "workshop" ? "工坊研究" : source;
}

function ReportsIndexBlock({ reports }: { reports: SystemMapReportsIndex }) {
  return (
    <div className="border border-line bg-paper-deep/30 px-3 py-3">
      <h4 className="font-display text-[13px]">研报库 · 最近</h4>
      {reports.error ? (
        <p className="mt-1 break-words text-[12px] text-bull">索引读取失败：{reports.error}</p>
      ) : reports.latest.length === 0 ? (
        <p className="mt-1 text-[12px] text-ink-soft">索引为空（尚未生成研报）。</p>
      ) : (
        <ul className="mt-1.5 border-t border-line/60">
          {reports.latest.map((r) => (
            <li
              key={r.id}
              className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 border-b border-line/60 py-1.5 text-[12px] last:border-b-0"
            >
              <span className="min-w-0 break-words">
                <span className="num text-ink-soft">{r.code ?? "—"}</span> · {r.name}
              </span>
              <span className="flex flex-wrap items-center gap-x-2 text-[11px] text-ink-soft">
                <span className="num">{r.report_date ?? "—"}</span>
                <span>{sourceLabel(r.source)}</span>
                <Link to={r.detail_url} className={LINK_CLS} aria-label={`查看研报详情：${r.name}`}>
                  详情 →
                </Link>
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1.5 text-[11.5px] leading-5 text-ink-soft">
        共 {formatCount(reports.total)} 篇
      </p>
    </div>
  );
}

/** 本地文档：存在项按需读取 API 文本；缺失项置灰。 */
function DocRow({ doc }: { doc: SystemMapDoc }) {
  const [open, setOpen] = useState(false);
  const docQ = useQuery({
    queryKey: ["system-map-doc", doc.key],
    queryFn: () => fetchSystemMapDoc(doc.url),
    enabled: open && doc.exists,
    staleTime: Infinity,
    retry: 0,
  });
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 flex-1">
          <span className={`text-[12.5px] ${doc.exists ? "" : "text-ink-soft"}`}>
            {doc.name}
            {!doc.exists && <span className="ml-1.5 text-[11px] text-ink-soft">（未找到）</span>}
          </span>
          <p className="select-all break-all text-[11px] leading-5 text-ink-soft">{doc.path}</p>
        </div>
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          disabled={!doc.exists}
          aria-expanded={doc.exists ? open : undefined}
          aria-label={
            doc.exists ? `${open ? "收起" : "查看"}文档：${doc.name}` : `${doc.name} 缺失，无法查看`
          }
          className={BTN_CLS}
          title={doc.exists ? (open ? "收起文本" : "读取并展示 API 文本") : "文档缺失"}
        >
          {doc.exists ? (open ? "收起" : "查看") : "缺失"}
        </button>
      </div>
      {open && doc.exists && (
        <div className="mt-2 border border-line bg-card/60">
          {docQ.isPending ? (
            <div className="p-3">
              <Skeleton className="h-16 w-full" />
            </div>
          ) : docQ.isError ? (
            <div className="p-2">
              <CardNotice tone="error">
                {docQ.error instanceof Error ? docQ.error.message : "文档读取失败"}
              </CardNotice>
            </div>
          ) : (
            <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words p-3 text-[11.5px] leading-5">
              {docQ.data}
            </pre>
          )}
        </div>
      )}
    </li>
  );
}

/**
 * 系统地图（设置第 6 分节）：只读展示系统组成、数据根、统计与索引。
 * 缺失一律显示“未找到/尚未生成/—”，不写 0；不渲染 file:// 链接。
 */
export function SystemMapSection() {
  const mapQ = useQuery({
    queryKey: ["system-map"],
    queryFn: fetchSystemMap,
    retry: 0,
  });
  const reveal = useRevealAction();
  const data = mapQ.data;

  return (
    <SettingsCard
      id="settings-map"
      title="系统地图"
      desc="系统组成、数据根、实时统计与索引的只读视图；缺失显示“未找到 / 尚未生成 / —”，不写 0。"
    >
      {mapQ.isPending && (
        <div aria-label="系统地图加载中" className="space-y-3">
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-12 w-2/3" />
        </div>
      )}

      {mapQ.isError && (
        <div className="space-y-2">
          <CardNotice tone="error">
            系统地图加载失败：{apiErrorMessage(mapQ.error, "无法读取系统地图")}
          </CardNotice>
          <button
            type="button"
            onClick={() => mapQ.refetch()}
            disabled={mapQ.isFetching}
            className={BTN_CLS}
            aria-label="重新加载系统地图"
          >
            {mapQ.isFetching ? "重试中…" : "重试"}
          </button>
        </div>
      )}

      {data && (
        <>
          <CardNotice tone="info">
            <b className="text-ink">只读声明：</b>
            {data.notice || "只读统计：缺失数据以 — 表示，不写 0；本页不会移动、复制或删除任何文件。"}
          </CardNotice>

          {/* 1. 数据根 */}
          <SubSection
            title="数据根"
            hint="路径可直接选中复制；“打开目录”会在本机资源管理器中打开；含凭据的目录不提供打开。不生成 file:// 链接。"
          >
            {data.roots.length === 0 ? (
              <p className="mt-2 text-[12px] text-ink-soft">未找到数据根定义。</p>
            ) : (
              <ul className="mt-2 space-y-2">
                {data.roots.map((root) => (
                  <RootCard key={root.key} root={root} controller={reveal} />
                ))}
              </ul>
            )}
          </SubSection>

          {/* 2. 实时统计 */}
          <SubSection
            title="实时统计"
            hint="06 三个子目录递归统计；计数与大小不含 *_backup-* 目录与 *.bak-* 文件，备份数量单列。目录缺失显示“未找到”与 —。"
          >
            <SubdirStatsTable subdirs={data.stats.subdirs} />
            <div className="mt-3 border-t border-line/60 pt-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <h4 className="font-display text-[13px]">DB 表计数</h4>
                {!data.stats.db.available && (
                  <span className="border border-bull/50 px-1.5 py-0.5 text-[11px] leading-4 text-bull">
                    数据库不可用
                  </span>
                )}
              </div>
              {!data.stats.db.available ? (
                <p className="mt-1 break-words text-[12px] text-ink-soft">
                  表计数未读取{data.stats.db.error ? `：${data.stats.db.error}` : "。"}
                </p>
              ) : Object.keys(data.stats.db.tables).length === 0 ? (
                <p className="mt-1 text-[12px] text-ink-soft">尚未生成表计数。</p>
              ) : (
                <ul className="mt-1.5 flex flex-wrap gap-1.5">
                  {Object.entries(data.stats.db.tables).map(([name, t]) => (
                    <li
                      key={name}
                      title={t.error ?? undefined}
                      className={`inline-flex max-w-full items-center gap-1.5 border px-1.5 py-0.5 text-[11px] leading-4 ${
                        t.error
                          ? "border-bull/50 text-bull"
                          : "border-line bg-paper-deep/40 text-ink-soft"
                      }`}
                    >
                      <span className="break-all">{name}</span>
                      <span className={`num font-medium ${t.error ? "text-bull" : "text-ink"}`}>
                        {formatCount(t.count)}
                      </span>
                      {t.error && <span>读取失败</span>}
                    </li>
                  ))}
                </ul>
              )}
              {data.stats.db.path && (
                <p className="mt-2 select-all break-all text-[11px] leading-5 text-ink-soft">
                  DB 文件：{data.stats.db.path}
                </p>
              )}
            </div>
          </SubSection>

          {/* 3. 模块清单 */}
          <SubSection
            title={`模块清单（${data.modules.length}）`}
            hint="入口使用应用内链接；有 open_key 的模块可在本机打开产物目录。来源徽标：官方 / 三方 / 本地。"
          >
            {data.modules.length === 0 ? (
              <p className="mt-2 text-[12px] text-ink-soft">模块清单为空。</p>
            ) : (
              <ul className="mt-2 space-y-2">
                {data.modules.map((m) => (
                  <ModuleCard key={m.id} module={m} controller={reveal} />
                ))}
              </ul>
            )}
          </SubSection>

          {/* 4. 索引 */}
          <SubSection title="索引" hint="最近归档与文档；仅在数据真实可用时提供打开链接。">
            <div className="mt-2 space-y-2">
              <LeekIndexBlock leek={data.indexes.leek} />
              <NationalTeamIndexBlock nt={data.indexes.national_team} />
              <ReportsIndexBlock reports={data.indexes.reports} />
              <div className="border border-line bg-paper-deep/30 px-3 py-3">
                <h4 className="font-display text-[13px]">本地文档</h4>
                <p className="mt-1 text-[11.5px] leading-5 text-ink-soft">
                  白名单 md/txt 只读；存在项可展开查看 API 文本，缺失项置灰。
                </p>
                {data.indexes.docs.length === 0 ? (
                  <p className="mt-2 text-[12px] text-ink-soft">文档白名单为空。</p>
                ) : (
                  <ul className="mt-1.5 border-t border-line/60">
                    {data.indexes.docs.map((doc) => (
                      <DocRow key={doc.key} doc={doc} />
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </SubSection>

          {/* 5. 维护约定 */}
          <SubSection title="维护约定">
            <p className="mt-1 break-words text-[11.5px] leading-5 text-ink-soft">
              新增模块必须更新{" "}
              <span className="num">backend/app/services/system_map.py</span>{" "}
              的模块清单；后端覆盖测试（test_system_map_covers_modules）会强制检查，缺条目即失败。本页只读，不写入任何文件或数据库。
            </p>
            <p className="mt-1 text-[11px] leading-5 text-ink-soft">
              数据版本 v{data.version} · 生成于 {fmtDT(data.generated_at)}
            </p>
          </SubSection>
        </>
      )}
    </SettingsCard>
  );
}
