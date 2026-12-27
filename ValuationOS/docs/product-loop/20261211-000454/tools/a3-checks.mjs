/**
 * A3 图表统一验收（headless Chrome + CDP，零新增依赖，Node 24 内置 WebSocket/fetch）。
 * 只读：不点击同步/刷新，不写后端；仅切换本地外观偏好与图表时间范围（GET 读接口）。
 *
 * 用法：node a3-checks.mjs [--base http://127.0.0.1:8770] [--out <json>]
 */
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";

const CHROME = "C:\\Users\\Administrator\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getArg = (name, def) => {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : def;
};
const BASE = getArg("base", "http://127.0.0.1:8770");
const OUT = getArg("out", "");

let seq = 0;
function createConn(wsUrl) {
  const ws = new WebSocket(wsUrl);
  const pending = new Map();
  const events = [];
  const ready = new Promise((resolve, reject) => {
    ws.onopen = () => resolve();
    ws.onerror = (e) => reject(new Error(`ws error ${e?.message ?? ""}`));
  });
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.id) {
      const p = pending.get(msg.id);
      if (!p) return;
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(`${p.method}: ${JSON.stringify(msg.error)}`));
      else p.resolve(msg.result);
    } else {
      events.push(msg);
    }
  };
  async function send(method, params = {}) {
    await ready;
    return new Promise((resolve, reject) => {
      const id = ++seq;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${method}: CDP timeout`));
      }, 20000);
      pending.set(id, {
        resolve: (v) => { clearTimeout(timer); resolve(v); },
        reject: (e) => { clearTimeout(timer); reject(e); },
      });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }
  return { ws, send, events };
}

async function waitFor(fn, timeoutMs, stepMs = 120) {
  const start = Date.now();
  let lastErr;
  while (Date.now() - start < timeoutMs) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) { lastErr = e; }
    await sleep(stepMs);
  }
  throw new Error(`waitFor timeout ${timeoutMs}ms${lastErr ? ` (${lastErr.message})` : ""}`);
}

async function evalJs(conn, expression) {
  const r = await conn.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) {
    throw new Error(`eval error: ${r.exceptionDetails.text} ${r.result?.description ?? ""}`);
  }
  return r.result?.value;
}

function summarizeMessages(conn, fromIndex = 0) {
  const consoleErrors = [];
  const consoleWarnings = [];
  const httpErrors = [];
  const exceptions = [];
  for (const ev of conn.events.slice(fromIndex)) {
    if (ev.method === "Runtime.consoleAPICalled") {
      const text = ev.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300);
      if (ev.params.type === "error") consoleErrors.push(text);
      else if (ev.params.type === "warning") consoleWarnings.push(text);
    } else if (ev.method === "Runtime.exceptionThrown") {
      exceptions.push(ev.params.exceptionDetails?.text ?? "exception");
    } else if (ev.method === "Network.responseReceived") {
      const { response } = ev.params;
      if (response.status >= 400 && !/favicon/i.test(response.url)) {
        httpErrors.push(`${response.status} ${response.url}`);
      }
    } else if (ev.method === "Log.entryAdded") {
      const entry = ev.params.entry;
      if (entry.level === "error" && !/favicon/i.test(entry.url ?? "")) {
        consoleErrors.push(`${entry.text ?? ""} ${entry.url ?? ""}`.trim().slice(0, 300));
      }
    }
  }
  return { consoleErrors, consoleWarnings, httpErrors, exceptions };
}

async function launchChrome(port, width, height) {
  const profile = mkdtempSync(join(tmpdir(), "vos-a3-"));
  const child = spawn(
    CHROME,
    [
      "--headless=new",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-gpu",
      "--hide-scrollbars",
      "--force-device-scale-factor=1",
      `--window-size=${width},${height}`,
      "about:blank",
    ],
    { stdio: "ignore", windowsHide: true },
  );
  const pageTarget = await waitFor(async () => {
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    return list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  }, 15000);
  return { child, profile, pageTarget };
}

function killChrome(child, profile) {
  try { child.kill(); } catch { /* ignore */ }
  setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ } }, 400);
}

async function bootPage(conn, { width, height, mobile, prefs, osReduce }) {
  await conn.send("Page.enable");
  await conn.send("Runtime.enable");
  await conn.send("Log.enable");
  await conn.send("Network.enable");
  await conn.send("Emulation.setDeviceMetricsOverride", {
    width, height, deviceScaleFactor: 1, mobile: !!mobile,
  });
  await conn.send("Emulation.setEmulatedMedia", {
    features: [{ name: "prefers-reduced-motion", value: osReduce ? "reduce" : "no-preference" }],
  });
  if (prefs && Object.keys(prefs).length) {
    const src = `try { ${Object.entries(prefs)
      .map(([k, v]) => `localStorage.setItem(${JSON.stringify(k)}, ${JSON.stringify(String(v))});`)
      .join(" ")} } catch (e) {}`;
    await conn.send("Page.addScriptToEvaluateOnNewDocument", { source: src });
  }
}

async function navigate(conn, url) {
  await conn.send("Page.navigate", { url });
  await waitFor(async () => {
    const r = await conn.send("Runtime.evaluate", {
      expression: `document.readyState === "complete"`,
      returnByValue: true,
    });
    return r.result?.value === true;
  }, 20000).catch(() => {});
}

/** 通用图表度量：tick 字号、线宽、圆点、charted plot、溢出。 */
const METRICS_EXPR = `(() => {
  const ticks = [...document.querySelectorAll(".chart-tick-label")].map((el) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return { text: (el.textContent || "").trim().slice(0, 24), size: parseFloat(cs.fontSize), left: r.left, right: r.right };
  });
  const svgTicks = [...document.querySelectorAll("svg .chart-tick")].map((el) => ({
    text: (el.textContent || "").trim().slice(0, 16), size: parseFloat(getComputedStyle(el).fontSize),
  }));
  const widths = {};
  for (const el of document.querySelectorAll("svg polyline[stroke], svg path[stroke]")) {
    const w = el.getAttribute("stroke-width") || getComputedStyle(el).strokeWidth;
    const key = String(w);
    widths[key] = (widths[key] || 0) + 1;
  }
  const dots = [];
  for (const el of document.querySelectorAll("[role=img] span, .chart-draw span")) {
    if (el.style.width !== "7px" || el.style.height !== "7px") continue;
    const cs = getComputedStyle(el);
    dots.push({
      title: el.getAttribute("title"), shadow: cs.boxShadow, radius: cs.borderRadius,
      w: Math.round(el.getBoundingClientRect().width * 10) / 10,
      h: Math.round(el.getBoundingClientRect().height * 10) / 10,
    });
  }
  const anim = [];
  for (const el of document.querySelectorAll(".chart-draw, .gauge-arc, .thermo-fill, .gain-fill")) {
    const cs = getComputedStyle(el);
    const list = el.getAnimations().map((a) => ({
      name: a.animationName, state: a.playState,
      duration: a.effect?.getTiming?.().duration ?? null,
      iterations: a.effect?.getTiming?.().iterations ?? null,
    }));
    anim.push({
      cls: el.className?.baseVal ?? el.className, name: cs.animationName,
      duration: cs.animationDuration, iter: cs.animationIterationCount,
      running: list.filter((a) => a.state === "running").length,
      list,
    });
  }
  const legends = [...document.querySelectorAll(".chart-legend-label, .chart-note-label")].map((el) => ({
    cls: el.className?.baseVal ?? el.className, size: parseFloat(getComputedStyle(el).fontSize),
  }));
  return {
    docWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth,
    ticks, svgTicks, widths, dots: dots.slice(0, 120), anim, legends,
  };
})()`;

async function collect(conn, url, name, prefs, opts = {}) {
  const from = conn.events.length;
  await navigate(conn, url);
  await sleep(opts.settle ?? 2800);
  const metrics = await evalJs(conn, METRICS_EXPR);
  const messages = summarizeMessages(conn, from);
  const result = { name, url, ...metrics, messages };
  if (opts.extra) result.extra = await opts.extra(conn, { name });
  return result;
}

async function runTooltipProbe(conn, { surfaceSel, tipSel }) {
  return evalJs(conn, `(async () => {
    const s = document.querySelector(${JSON.stringify(surfaceSel)});
    if (!s) return { missing: true };
    const r = s.getBoundingClientRect();
    const opts = { bubbles: true, cancelable: true, clientX: r.left + r.width * 0.6, clientY: r.top + r.height * 0.5, pointerType: "mouse", isPrimary: true };
    s.dispatchEvent(new PointerEvent("pointerover", opts));
    s.dispatchEvent(new PointerEvent("pointerenter", opts));
    s.dispatchEvent(new PointerEvent("pointermove", opts));
    await new Promise((res) => setTimeout(res, 180));
    const tip = document.querySelector(${JSON.stringify(tipSel)});
    if (!tip) return { missingTip: true };
    const sizes = [...tip.querySelectorAll("*")].map((el) => parseFloat(getComputedStyle(el).fontSize));
    return {
      found: true,
      tipFont: parseFloat(getComputedStyle(tip).fontSize),
      minFont: Math.min(...sizes.filter((n) => Number.isFinite(n))),
      text: (tip.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 160),
    };
  })()`);
}

async function runReduceProbe(conn, label) {
  return evalJs(conn, `(() => {
    const out = { label: ${JSON.stringify(label)}, nodes: [], transitions: [] };
    for (const el of document.querySelectorAll(".chart-draw, .gauge-arc, .thermo-fill, .gain-fill, .chart-shell")) {
      const cs = getComputedStyle(el);
      const anims = el.getAnimations().map((a) => ({
        name: a.animationName, state: a.playState,
        duration: a.effect?.getTiming?.().duration ?? null,
      }));
      out.nodes.push({
        cls: el.className?.baseVal ?? el.className,
        name: cs.animationName, durationMs: cs.animationDuration,
        transitionMs: cs.transitionDuration,
        anims,
        longRunning: anims.filter((a) => a.state === "running" && (a.duration ?? 0) > 10).length,
      });
    }
    return out;
  })()`);
}

async function main() {
  const report = { base: BASE, startedAt: new Date().toISOString(), steps: [], errors: [] };
  const port = 9860 + Math.floor(Math.random() * 120);
  const { child, profile, pageTarget } = await launchChrome(port, 1440, 900);
  const conn = createConn(pageTarget.webSocketDebuggerUrl);
  try {
    await conn.ready;

    // ---- 1) 桌面亮色：六个代表页 ----
    await bootPage(conn, { width: 1440, height: 900, prefs: { "vos-theme-mode": "light", "vos-style": "mica", "vos-motion": "standard" } });
    const pages = [
      { name: "home", path: "/" },
      { name: "leek", path: "/leek" },
      { name: "volume", path: "/volume", extra: async (c) => {
        const tip = await runTooltipProbe(c, { surfaceSel: "[data-volume-hover-surface]", tipSel: "[data-volume-tip]" });
        return { tooltip: tip };
      } },
      { name: "macro", path: "/macro", extra: async (c) => {
        const tip = await runTooltipProbe(c, { surfaceSel: "[data-yields-hover-surface]", tipSel: "[data-yields-tip]" });
        return { tooltip: tip };
      } },
      { name: "dividend", path: "/dividend" },
      { name: "national-team", path: "/national-team" },
    ];
    for (const p of pages) {
      report.steps.push(await collect(conn, `${BASE}${p.path}`, `${p.name}-1440-light`, null, { extra: p.extra }));
      console.error(`[a3] ${p.name} done`);
    }

    // ---- 2) 首绘动效（Volume）：数据就绪后立即采样，再等待完成 ----
    await navigate(conn, `${BASE}/volume`);
    const firstDraw = await waitFor(async () => {
      const r = await evalJs(conn, `(() => {
        const els = [...document.querySelectorAll(".chart-draw")];
        const running = els.flatMap((el) => el.getAnimations().filter((a) => a.playState === "running").map((a) => ({
          name: a.animationName, duration: a.effect?.getTiming?.().duration ?? null,
          iterations: a.effect?.getTiming?.().iterations ?? null, currentTime: a.currentTime,
        })));
        return running.length ? { running, count: els.length } : null;
      })()`);
      return r;
    }, 8000, 60).catch(() => null);
    await sleep(900);
    const after = await evalJs(conn, `(() => {
      const els = [...document.querySelectorAll(".chart-draw")];
      const running = els.flatMap((el) => el.getAnimations().filter((a) => a.playState === "running"));
      const finished = els.flatMap((el) => el.getAnimations().map((a) => ({
        name: a.animationName, state: a.playState,
        duration: a.effect?.getTiming?.().duration ?? null,
        iterations: a.effect?.getTiming?.().iterations ?? null,
      })));
      return { running: running.length, finished };
    })()`);
    report.firstDraw = { sample: firstDraw, after };

    // ---- 3a) 切换时间范围（新查询键 → 加载态重建图表 = 一次新挂载） ----
    const replay = await evalJs(conn, `(async () => {
      const btn = document.querySelector('[data-volume-range="3y"]');
      if (!btn) return { missing: true };
      const plots = [...document.querySelectorAll(".chart-draw")];
      plots.forEach((el, i) => el.setAttribute("data-a3-mark", String(i)));
      const before = plots.map((el) => ({ mark: el.getAttribute("data-a3-mark"), anims: el.getAnimations().map((a) => ({ name: a.animationName, state: a.playState, start: a.startTime, current: a.currentTime })) }));
      btn.click();
      await new Promise((r) => setTimeout(r, 400));
      const duringLoad = document.querySelectorAll(".chart-draw").length;
      await new Promise((r) => setTimeout(r, 1600));
      const range = document.querySelector("[data-volume-chart]")?.getAttribute("data-volume-chart-range");
      const after = [...document.querySelectorAll(".chart-draw")].map((el) => ({ mark: el.getAttribute("data-a3-mark"), anims: el.getAnimations().map((a) => ({ name: a.animationName, state: a.playState, start: a.startTime, current: a.currentTime })) }));
      const running = [...document.querySelectorAll(".chart-draw")].flatMap((el) => el.getAnimations().filter((a) => a.playState === "running")).length;
      return { range, before, duringLoad, after, running, remounted: after.every((el) => el.mark == null) };
    })()`);
    report.replay = replay;

    // ---- 3b) 同 key 后台刷新（国家队 payload 120s 定时重取）不重播 ----
    await navigate(conn, `${BASE}/national-team`);
    await waitFor(() => evalJs(conn, `document.querySelectorAll(".chart-draw").length >= 2`), 12000, 150).catch(() => {});
    await sleep(1500);
    const refreshFrom = conn.events.length;
    const refreshBefore = await evalJs(conn, `(() => {
      const els = [...document.querySelectorAll(".chart-draw")];
      els.forEach((el, i) => { el.setAttribute("data-a3-refresh-mark", String(i)); });
      return els.map((el) => ({ mark: el.getAttribute("data-a3-refresh-mark"), anims: el.getAnimations().map((a) => ({ name: a.animationName, state: a.playState, start: a.startTime })) }));
    })()`);
    let refreshSeen = false;
    const refreshWaitStart = Date.now();
    while (Date.now() - refreshWaitStart < 150000) {
      const hit = conn.events.slice(refreshFrom).find((ev) =>
        ev.method === "Network.responseReceived" && /\/api\/national-team\/latest\/payload/.test(ev.params?.response?.url ?? ""));
      if (hit) { refreshSeen = true; break; }
      await sleep(500);
    }
    await sleep(1500);
    const refreshAfter = await evalJs(conn, `(() => {
      const els = [...document.querySelectorAll(".chart-draw")];
      return {
        marks: els.map((el) => el.getAttribute("data-a3-refresh-mark")),
        running: els.flatMap((el) => el.getAnimations().filter((a) => a.playState === "running")).length,
        anims: els.map((el) => el.getAnimations().map((a) => ({ name: a.animationName, state: a.playState, start: a.startTime }))),
      };
    })()`);
    report.backgroundRefresh = {
      waitedMs: Date.now() - refreshWaitStart,
      responseSeen: refreshSeen,
      before: refreshBefore,
      after: refreshAfter,
      nodeReused: refreshAfter.marks.every((m) => m != null),
    };

    // ---- 4) app reduce：动画/过渡近零 ----
    await bootPage(conn, { width: 1440, height: 900, prefs: { "vos-theme-mode": "light", "vos-style": "mica", "vos-motion": "reduce" } });
    await navigate(conn, `${BASE}/volume`);
    await sleep(1500);
    report.reduceApp = await runReduceProbe(conn, "app-reduce-volume");

    // ---- 5) OS reduce（偏好 standard）：动画/过渡近零 ----
    await bootPage(conn, { width: 1440, height: 900, prefs: { "vos-theme-mode": "light", "vos-style": "mica", "vos-motion": "standard" }, osReduce: true });
    await navigate(conn, `${BASE}/leek`);
    await sleep(1500);
    report.reduceOS = await runReduceProbe(conn, "os-reduce-leek");

    // ---- 6) 390 溢出与图表 tick ----
    await bootPage(conn, { width: 390, height: 844, mobile: true, prefs: { "vos-theme-mode": "light", "vos-style": "mica", "vos-motion": "standard" } });
    for (const p of [{ name: "volume", path: "/volume" }, { name: "leek", path: "/leek" }]) {
      report.steps.push(await collect(conn, `${BASE}${p.path}`, `${p.name}-390-light`, null));
      console.error(`[a3] ${p.name} 390 done`);
    }

    // ---- 7) 暗色抽查（tap 图表语义色与 tick） ----
    await bootPage(conn, { width: 1440, height: 900, prefs: { "vos-theme-mode": "dark", "vos-style": "mica", "vos-motion": "standard" } });
    report.steps.push(await collect(conn, `${BASE}/volume`, "volume-1440-dark", null));
    console.error("[a3] volume dark done");

    // ---- 汇总 ----
    const tickViolations = [];
    for (const s of report.steps) {
      for (const t of s.ticks || []) if (t.size < 10.4) tickViolations.push({ page: s.name, text: t.text, size: t.size });
      for (const t of s.svgTicks || []) if (t.size < 10.4) tickViolations.push({ page: s.name, text: t.text, size: t.size, svg: true });
    }
    report.summary = {
      tickViolations,
      overflow: report.steps.filter((s) => s.docWidth > s.innerWidth + 1).map((s) => ({ page: s.name, docWidth: s.docWidth, innerWidth: s.innerWidth })),
      dotViolations: report.steps.flatMap((s) => (s.dots || []).filter((d) => !/2px/.test(d.shadow) || Math.abs(d.w - 7) > 0.6 || Math.abs(d.h - 7) > 0.6).map((d) => ({ page: s.name, ...d }))),
      messageCounts: report.steps.map((s) => ({ page: s.name, ...Object.fromEntries(Object.entries(s.messages).map(([k, v]) => [k, v.length])) })),
      firstDraw: Boolean(report.firstDraw?.sample?.running?.length),
      rangeSwitchRemounted: report.replay?.remounted ?? null,
      rangeSwitchRunning: report.replay?.running ?? null,
      backgroundRefreshResponseSeen: report.backgroundRefresh?.responseSeen ?? null,
      backgroundRefreshNodeReused: report.backgroundRefresh?.nodeReused ?? null,
      backgroundRefreshRunning: report.backgroundRefresh?.after?.running ?? null,
      backgroundRefreshStartTimesKept:
        JSON.stringify((report.backgroundRefresh?.before || []).map((x) => x.anims.map((a) => a.start))) ===
        JSON.stringify((report.backgroundRefresh?.after?.anims || []).map((x) => x.map((a) => a.start))),
      reduceAppLongRunning: (report.reduceApp?.nodes || []).reduce((n, x) => n + x.longRunning, 0),
      reduceOSLongRunning: (report.reduceOS?.nodes || []).reduce((n, x) => n + x.longRunning, 0),
      reduceAppDurations: [...new Set((report.reduceApp?.nodes || []).map((n) => `${n.durationMs}/${n.transitionMs}`))].slice(0, 12),
      reduceOSDurations: [...new Set((report.reduceOS?.nodes || []).map((n) => `${n.durationMs}/${n.transitionMs}`))].slice(0, 12),
    };

    if (OUT) {
      mkdirSync(dirname(OUT), { recursive: true });
      writeFileSync(OUT, JSON.stringify(report, null, 2));
    }
    console.log(JSON.stringify(report.summary, null, 2));
  } catch (e) {
    report.errors.push(String(e?.stack ?? e));
    console.error("ERROR", e?.stack ?? e);
    if (OUT) {
      mkdirSync(dirname(OUT), { recursive: true });
      writeFileSync(OUT, JSON.stringify(report, null, 2));
    }
    process.exitCode = 1;
  } finally {
    try { conn.ws.close(); } catch { /* ignore */ }
    killChrome(child, profile);
  }
}

main();
