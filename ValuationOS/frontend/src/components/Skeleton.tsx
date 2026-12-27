/**
 * 骨架块（A2）：无边框软底 + 一次柔光扫过（CSS，非循环）；
 * reduce（OS 或 app）下静止为纯色块。
 */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden className={`skeleton ${className}`} />;
}
