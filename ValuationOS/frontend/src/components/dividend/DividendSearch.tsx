import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { SearchItem } from "./common";
import { DataTag } from "./common";
import { Icon } from "../ui/Icon";

/**
 * 红利指数/ETF 搜索：名称、代码、拼音、别名。
 * 点击指数 → 加入对比并跳到对比页签；点击 ETF → 概览页定位到对应 ETF 卡。
 */
export function DividendSearch({
  onPickIndex,
  onPickEtf,
  selectedCodes,
}: {
  onPickIndex: (code: string) => void;
  onPickEtf: (code: string) => void;
  selectedCodes: string[];
}) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(q.trim()), 220);
    return () => window.clearTimeout(t);
  }, [q]);

  useEffect(() => {
    function onDown(e: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  const search = useQuery({
    queryKey: ["dividend-search", debounced],
    queryFn: () =>
      api<{ q: string; items: SearchItem[] }>(
        `/dividend/search?q=${encodeURIComponent(debounced)}`,
      ),
    enabled: debounced.length > 0,
    staleTime: 30000,
    retry: 0,
  });

  function pick(item: SearchItem) {
    setNotice(null);
    if (item.type === "index") {
      if (selectedCodes.length >= 4 && !selectedCodes.includes(item.code)) {
        setNotice("对比最多同时选择 4 个指数，请先移除一个。");
        return;
      }
      onPickIndex(item.code);
    } else {
      onPickEtf(item.code);
    }
    setOpen(false);
    setQ("");
    setDebounced("");
  }

  const items = search.data?.items ?? [];
  const showPanel = open && debounced.length > 0;

  return (
    <div ref={boxRef} className="relative">
      <div className="search-shell">
        <span aria-hidden className="pl-3 text-ink-soft">
          <Icon name="search" size={16} />
        </span>
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
            setNotice(null);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && items.length > 0) pick(items[0]);
            if (e.key === "Escape") setOpen(false);
          }}
          aria-label="搜索红利指数或 ETF"
          placeholder="搜索名称 / 代码 / 拼音 / 别名，如：低波50、512890、标普红利"
          className="min-w-0 flex-1 bg-transparent py-2.5 pr-1 text-[13.5px] outline-none placeholder:text-ink-soft/60"
        />
        {q && (
          <button
            type="button"
            onClick={() => {
              setQ("");
              setDebounced("");
            }}
            className="shrink-0 px-2 text-[12px] text-ink-soft hover:text-ink"
            aria-label="清空搜索"
          >
            清空
          </button>
        )}
      </div>

      {notice && (
        <p className="mt-2 border border-gold/50 bg-note px-2.5 py-1.5 text-[11.5px] text-gold">
          {notice}
        </p>
      )}

      {showPanel && (
        <div className="absolute inset-x-0 top-full z-30 mt-1 max-h-[320px] overflow-y-auto rounded-[var(--radius-control)] border border-line bg-card shadow-pop">
          {search.isLoading && (
            <p className="px-3 py-2.5 text-[12px] text-ink-soft">检索中…</p>
          )}
          {search.isError && (
            <p className="px-3 py-2.5 text-[12px] text-bull">搜索失败：请确认后端在线。</p>
          )}
          {search.isSuccess && items.length === 0 && (
            <p className="px-3 py-2.5 text-[12px] text-ink-soft">
              没有匹配「{debounced}」的指数或 ETF；可试“红利”“低波”“512890”。
            </p>
          )}
          {items.map((it) => (
            <button
              key={`${it.type}-${it.code}`}
              type="button"
              onClick={() => pick(it)}
              className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-line/50 px-3 py-2.5 text-left transition-colors last:border-b-0 hover:bg-paper-deep/50"
            >
              <span className="flex min-w-0 items-center gap-2">
                <DataTag tone={it.type === "index" ? "soft" : "gold"}>
                  {it.type === "index" ? "指数" : "ETF"}
                </DataTag>
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium">{it.name}</span>
                  <span className="num block text-[11px] text-ink-soft">
                    {it.code}
                    {it.subtitle ? ` · ${it.subtitle}` : ""}
                  </span>
                </span>
              </span>
              <span className="shrink-0 text-[11.5px] text-accent">
                {it.type === "index" ? "加入对比 →" : "查看 ETF →"}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
