import MarkdownIt from "markdown-it";
import DOMPurify from "dompurify";

const md = new MarkdownIt({ html: true, linkify: true, breaks: true });

function stripFrontmatter(src: string): string {
  if (src.startsWith("---")) {
    const end = src.indexOf("\n---", 3);
    if (end > 0) return src.slice(end + 4);
  }
  return src;
}

function wikilinksToSpans(src: string): string {
  return src.replace(/\[\[([^\]|]+?)(?:\|([^\]]+))?\]\]/g, (_m, target: string, alias?: string) => {
    const label = alias || target.split("/").pop() || target;
    return `<span class="wl">${label}</span>`;
  });
}

export function renderReportMarkdown(text: string, reportId: string): string {
  let src = stripFrontmatter(text);
  src = src.replace(/!\[\[([^\]|]+?)(?:\|[^\]]*)?\]\]/g, (_m, file: string) => {
    const url = `/api/reports/${reportId}/files/${encodeURIComponent(file.trim())}`;
    return `![](${url})`;
  });
  src = wikilinksToSpans(src);
  return DOMPurify.sanitize(md.render(src));
}

export function renderPlainMarkdown(text: string): string {
  const src = wikilinksToSpans(stripFrontmatter(text));
  return DOMPurify.sanitize(md.render(src));
}
