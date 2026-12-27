import { useMemo } from "react";
import MarkdownIt from "markdown-it";
import DOMPurify from "dompurify";
import { MarkdownBody } from "./MarkdownBody";

/**
 * 资讯专用 Markdown 渲染（外部内容，必须按不可信输入处理）：
 * - markdown-it { html:false, linkify:true, breaks:true } —— 不给原始 HTML 任何执行面；
 * - DOMPurify 二次消毒；
 * - 仅放行 http/https 外链，统一 target=_blank + rel="noopener noreferrer nofollow"；
 * - 图片不自动加载：一律降级为外链文本（http/https）；
 * - 去掉 frontmatter 与首个 H1（阅读器头部已展示标题），避免正文重复。
 *
 * 注意：不要复用研报的 html:true 渲染配置。
 */
const newsMd = new MarkdownIt({ html: false, linkify: true, breaks: true });

const HTTP_URL = /^https?:\/\//i;

function stripFrontmatter(src: string): string {
  if (src.startsWith("---")) {
    const end = src.indexOf("\n---", 3);
    if (end > 0) return src.slice(end + 4);
  }
  return src;
}

function stripLeadingH1(src: string): string {
  const trimmed = src.replace(/^\s+/, "");
  if (!trimmed.startsWith("# ")) return trimmed;
  const lineEnd = trimmed.indexOf("\n");
  return lineEnd >= 0 ? trimmed.slice(lineEnd + 1).replace(/^\s+/, "") : "";
}

export function renderNewsMarkdown(text: string, stripTitle = true): string {
  let src = stripFrontmatter(text ?? "");
  if (stripTitle) src = stripLeadingH1(src);
  const rendered = newsMd.render(src);
  const sanitized = DOMPurify.sanitize(rendered, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: [
      "style",
      "link",
      "meta",
      "form",
      "input",
      "button",
      "textarea",
      "select",
      "iframe",
      "frame",
      "frameset",
      "object",
      "embed",
      "applet",
      "svg",
      "math",
      "video",
      "audio",
      "source",
    ],
    FORBID_ATTR: ["srcset", "formaction", "action"],
  });

  // 惰性文档：DOMParser 产出的 document 不执行脚本、不加载资源（含图片）。
  const doc = new DOMParser().parseFromString(sanitized, "text/html");

  doc.querySelectorAll("a").forEach((a) => {
    const href = (a.getAttribute("href") ?? "").trim();
    if (!HTTP_URL.test(href)) {
      // 非 http/https（javascript:/data:/file:/相对路径等）一律降级为纯文本。
      a.replaceWith(doc.createTextNode(a.textContent ?? ""));
      return;
    }
    a.setAttribute("href", href);
    a.setAttribute("target", "_blank");
    a.setAttribute("rel", "noopener noreferrer nofollow");
  });

  doc.querySelectorAll("img").forEach((img) => {
    const src = (img.getAttribute("src") ?? "").trim();
    const alt = (img.getAttribute("alt") ?? "").trim() || "图片";
    if (!HTTP_URL.test(src)) {
      img.remove();
      return;
    }
    const link = doc.createElement("a");
    link.setAttribute("href", src);
    link.setAttribute("target", "_blank");
    link.setAttribute("rel", "noopener noreferrer nofollow");
    link.textContent = `[图片：${alt}]`;
    img.replaceWith(link);
  });

  return doc.body.innerHTML;
}

export function NewsMarkdown({
  text,
  className = "",
  stripTitle = true,
}: {
  text: string;
  className?: string;
  stripTitle?: boolean;
}) {
  const html = useMemo(() => renderNewsMarkdown(text, stripTitle), [text, stripTitle]);
  return (
    <div data-news-markdown className="min-w-0">
      <MarkdownBody html={html} className={`news-md ${className}`} />
    </div>
  );
}
