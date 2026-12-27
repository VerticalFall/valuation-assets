import type { ReactNode } from "react";

/**
 * 页头（A2）：去掉 2px 黑边，改为 hairline → 渐隐 + 留白；
 * 标题使用 --font-display；右侧操作区由调用方放 .btn 系列按钮。
 * 印章方块走 .seal-tile：mica 为柔和圆角软底，paper 回填方印。
 */
export function PageHeader({
  seal,
  title,
  sub,
  right,
}: {
  seal: string;
  title: string;
  sub?: string;
  right?: ReactNode;
}) {
  return (
    <header className="relative mb-7 pb-5">
      <span aria-hidden className="header-rule absolute inset-x-0 bottom-0 h-px" />
      <span aria-hidden className="absolute bottom-0 left-0 h-[2px] w-12 bg-gold" />
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 items-center gap-4 max-[700px]:items-start">
          <span aria-hidden className="seal-tile h-12 w-12 shrink-0 text-xl">
            {seal}
          </span>
          <div className="min-w-0">
            <h1 className="font-display text-[28px] leading-tight tracking-[-0.01em] max-[700px]:text-[23px]">
              {title}
            </h1>
            {sub && <p className="mt-1 max-w-3xl text-[12.5px] leading-5 text-ink-soft">{sub}</p>}
          </div>
        </div>
        {right && <div className="flex min-w-0 flex-wrap items-center gap-2 max-[700px]:w-full">{right}</div>}
      </div>
    </header>
  );
}
