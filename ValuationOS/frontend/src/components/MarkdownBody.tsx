import { useEffect, useRef } from "react";

/**
 * 渲染已消毒的 Markdown HTML；把表格包进横向滚动容器，
 * 避免 390 窄屏时整页被宽表撑出横向滚动。
 */
export function MarkdownBody({
  html,
  className = "",
}: {
  html: string;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    root.querySelectorAll("table").forEach((table) => {
      if (table.closest(".md-table-wrap")) return;
      const wrap = document.createElement("div");
      wrap.className = "md-table-wrap";
      table.parentNode?.insertBefore(wrap, table);
      wrap.appendChild(table);
    });
  }, [html]);

  return (
    <div
      ref={ref}
      className={`report-md ${className}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
