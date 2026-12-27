/**
 * 一次性对比度审计（零依赖）：从 frontend/src/index.css 解析 token 块，
 * 计算 mica/paper × 亮/暗 的关键文本对比度（WCAG 2.x）。
 * 阈值：ink/panel ≥7；ink-soft、muted、accent 文本、方向红 ≥4.5。
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const __dirname = dirname(fileURLToPath(import.meta.url));
const cssPath = resolve(__dirname, "../../../../frontend/src/index.css");
const css = readFileSync(cssPath, "utf8");

function blockFor(selector) {
  const needle = `${selector} {`;
  const start = css.indexOf(needle);
  if (start < 0) throw new Error(`selector not found: ${selector}`);
  const bodyStart = start + needle.length;
  const end = css.indexOf("}", bodyStart);
  if (end < 0) throw new Error(`unclosed block: ${selector}`);
  const body = css.slice(bodyStart, end);
  const vars = {};
  for (const m of body.matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    vars[m[1]] = m[2].trim();
  }
  return vars;
}

function hexToRgb(hex) {
  const h = hex.replace("#", "").trim();
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ];
}

function luminance(hex) {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(fg, bg) {
  const l1 = luminance(fg);
  const l2 = luminance(bg);
  const [hi, lo] = l1 >= l2 ? [l1, l2] : [l2, l1];
  return (hi + 0.05) / (lo + 0.05);
}

const base = blockFor(":root");
const darkMica = blockFor('html[data-theme="dark"]');
const paperLight = blockFor('html[data-style="paper"]');
const paperDark = blockFor('html[data-theme="dark"][data-style="paper"]');
const accentLightBlocks = {
  ledger: blockFor('html[data-accent="ledger"]'),
  pine: blockFor('html[data-accent="pine"]'),
  cinnabar: blockFor('html[data-accent="cinnabar"]'),
  graphite: blockFor('html[data-accent="graphite"]'),
  deepsea: blockFor('html[data-accent="deepsea"]'),
  indigo: blockFor('html[data-accent="indigo"]'),
};
const accentDarkBlocks = {
  ledger: blockFor('html[data-theme="dark"][data-accent="ledger"]'),
  pine: blockFor('html[data-theme="dark"][data-accent="pine"]'),
  cinnabar: blockFor('html[data-theme="dark"][data-accent="cinnabar"]'),
  graphite: blockFor('html[data-theme="dark"][data-accent="graphite"]'),
  deepsea: blockFor('html[data-theme="dark"][data-accent="deepsea"]'),
  indigo: blockFor('html[data-theme="dark"][data-accent="indigo"]'),
};

function resolveSet(theme, style) {
  const dark = theme === "dark";
  const merged = {
    ...base,
    ...(dark ? darkMica : {}),
    ...(style === "paper" ? paperLight : {}),
    ...(dark && style === "paper" ? paperDark : {}),
  };
  return { ...merged, ...(dark ? accentDarkBlocks : accentLightBlocks).ledger };
}

function resolveAccent(theme, style, accent) {
  const dark = theme === "dark";
  const merged = {
    ...base,
    ...(dark ? darkMica : {}),
    ...(style === "paper" ? paperLight : {}),
    ...(dark && style === "paper" ? paperDark : {}),
  };
  return { ...merged, ...(dark ? accentDarkBlocks : accentLightBlocks)[accent] };
}

const rows = [];
let failures = 0;
function check(label, fg, bg, threshold) {
  const ratio = contrast(fg, bg);
  const pass = ratio >= threshold;
  if (!pass) failures++;
  rows.push({ label, fg, bg, ratio: ratio.toFixed(2), threshold, pass });
}

const combos = [
  ["mica-light", "light", "mica"],
  ["mica-dark", "dark", "mica"],
  ["paper-light", "light", "paper"],
  ["paper-dark", "dark", "paper"],
];

for (const [name, theme, style] of combos) {
  const v = resolveSet(theme, style);
  const panel = v["color-panel"];
  const paper = v["color-paper"];
  check(`${name} ink/panel`, v["color-ink"], panel, 7);
  check(`${name} ink/paper`, v["color-ink"], paper, 7);
  check(`${name} ink-soft/panel`, v["color-ink-soft"], panel, 4.5);
  check(`${name} ink-soft/paper`, v["color-ink-soft"], paper, 4.5);
  check(`${name} muted/panel`, v["color-muted"], panel, 4.5);
  check(`${name} muted/paper`, v["color-muted"], paper, 4.5);
  check(
    `${name} ${theme === "dark" ? "方向红 up/panel" : "gold/panel"}`,
    theme === "dark" ? v["color-up"] : v["color-gold"],
    panel,
    4.5,
  );
  if (theme === "dark") {
    check(`${name} bull/panel`, v["color-bull"], panel, 4.5);
    check(`${name} down/panel`, v["color-down"], panel, 4.5);
    check(`${name} gold/panel`, v["color-gold"], panel, 4.5);
  }
  for (const accent of Object.keys(accentLightBlocks)) {
    const av = resolveAccent(theme, style, accent);
    check(`${name} accent:${accent}/panel`, av["color-accent"], panel, 4.5);
    check(`${name} accent:${accent}/paper`, av["color-accent"], paper, 4.5);
  }
}

const width = Math.max(...rows.map((r) => r.label.length));
console.log(`\n${"检查项".padEnd(width)}  fg        bg        ratio   阈值  结果`);
for (const r of rows) {
  console.log(
    `${r.label.padEnd(width)}  ${r.fg}  ${r.bg}  ${String(r.ratio).padStart(5)}  ${String(r.threshold).padEnd(4)} ${r.pass ? "PASS" : "FAIL"}`,
  );
}
console.log(`\n共 ${rows.length} 项，失败 ${failures} 项。`);
process.exit(failures ? 1 : 0);
