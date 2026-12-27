/**
 * 一次性 headless Chrome / CDP 工具（零新增依赖，Node 24 内置 WebSocket/fetch）。
 *
 * 用法：
 *   node cdp.mjs shot --url <url> --out <png> [--width 1440] [--height 900]
 *                    [--prefs '{"vos-style":"paper"}'] [--settle 2500] [--full]
 *                    [--eval '<js expr>'] [--mobile]
 *   node cdp.mjs test --base http://127.0.0.1:8770 --outdir <dir>
 *        （外观交互自检：6 强调色/两风格/三密度/三动效/持久化/恢复默认/跨标签同步/390 溢出）
 *
 * 说明：只做只读页面访问与本地 localStorage 偏好切换；不触发任何数据刷新/同步。
 */
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";

const CHROME = "C:\\Users\\Administrator\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getArg(name, def) {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : def;
}
const hasFlag = (name) => process.argv.includes(`--${name}`);

async function fetchJson(url) {
  const r = await fetch(url);
  return r.json();
}

let msgSeq = 0;
function createConn(wsUrl) {
  const ws = new WebSocket(wsUrl);
  const pending = new Map();
  const events = [];
  let closed = false;
  const ready = new Promise((resolve, reject) => {
    ws.onopen = () => resolve();
    ws.onerror = (e) => reject(new Error(`ws error ${e?.message ?? ""}`));
    ws.onclose = () => { closed = true; };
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
      const id = ++msgSeq;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${method}: CDP timeout`));
      }, 30000);
      pending.set(id, {
        resolve: (v) => { clearTimeout(timer); resolve(v); },
        reject: (e) => { clearTimeout(timer); reject(e); },
        method,
      });
      ws.send(JSON.stringify({ id, method, params }));
    });
  }
  return { ws, send, events, ready, isClosed: () => closed };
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

async function launchChrome(port, width, height) {
  const profile = mkdtempSync(join(tmpdir(), "vos-cdp-"));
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
    const list = await fetchJson(`http://127.0.0.1:${port}/json/list`);
    return list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  }, 15000);
  const version = await fetchJson(`http://127.0.0.1:${port}/json/version`);
  return { child, profile, pageTarget, browserWs: version.webSocketDebuggerUrl };
}

function killChrome(child, profile) {
  try { child.kill(); } catch { /* ignore */ }
  setTimeout(() => {
    try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ }
  }, 400);
}

function summarizeMessages(conn, ignoreFavicon = true) {
  const consoleErrors = [];
  const consoleWarnings = [];
  const httpErrors = [];
  const exceptions = [];
  for (const ev of conn.events) {
    if (ev.method === "Runtime.consoleAPICalled") {
      const type = ev.params.type;
      const text = ev.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300);
      if (type === "error") consoleErrors.push(text);
      else if (type === "warning") consoleWarnings.push(text);
    } else if (ev.method === "Runtime.exceptionThrown") {
      exceptions.push(ev.params.exceptionDetails?.text ?? "exception");
    } else if (ev.method === "Log.entryAdded") {
      const entry = ev.params.entry;
      if (entry.level === "error" && !(ignoreFavicon && /favicon/i.test(entry.url ?? ""))) {
        consoleErrors.push(`${entry.text ?? ""} ${entry.url ?? ""}`.trim().slice(0, 300));
      }
    } else if (ev.method === "Network.responseReceived") {
      const { response, type } = ev.params;
      if (response.status >= 400) {
        if (ignoreFavicon && /favicon/i.test(response.url)) continue;
        httpErrors.push(`${response.status} ${type} ${response.url}`);
      }
    }
  }
  return { consoleErrors, consoleWarnings, httpErrors, exceptions };
}

async function bootPage(conn, { width, height, mobile, prefs, settle, probeBoot }) {
  await conn.send("Page.enable");
  await conn.send("Runtime.enable");
  await conn.send("Log.enable");
  await conn.send("Network.enable");
  await conn.send("Emulation.setDeviceMetricsOverride", {
    width, height, deviceScaleFactor: 1, mobile: !!mobile,
  });
  if (typeof prefs === "string" && prefs.length) {
    const seed = JSON.parse(prefs);
    const src = `try { ${Object.entries(seed)
      .map(([k, v]) => `localStorage.setItem(${JSON.stringify(k)}, ${JSON.stringify(String(v))});`)
      .join(" ")} } catch (e) {}`;
    await conn.send("Page.addScriptToEvaluateOnNewDocument", { source: src });
  }
  if (probeBoot) {
    // 在页面任何脚本之前注入：记录 html data-* 的最早变化与 DOMContentLoaded 快照
    const probe = `(function () {
      window.__bootProbe = { phases: [], atDCL: null, atLoad: null, err: null };
      function snap(tag) {
        var d = document.documentElement.dataset;
        return { tag: tag, t: Math.round(performance.now()),
          theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion };
      }
      try {
        var mo = new MutationObserver(function () {
          if (window.__bootProbe.phases.length < 4) window.__bootProbe.phases.push(snap('mutation'));
        });
        var target = document.documentElement || document;
        mo.observe(target, { attributes: true, subtree: true,
          attributeFilter: ['data-theme','data-style','data-accent','data-density','data-motion'] });
        document.addEventListener('DOMContentLoaded', function () { window.__bootProbe.atDCL = snap('dcl'); });
        window.addEventListener('load', function () { window.__bootProbe.atLoad = snap('load'); });
      } catch (e) { window.__bootProbe.err = String(e); }
    })();`;
    await conn.send("Page.addScriptToEvaluateOnNewDocument", { source: probe });
  }
  return settle;
}

async function navigateAndSettle(conn, url, settleMs) {
  await conn.send("Page.navigate", { url });
  await waitFor(async () => {
    const r = await conn.send("Runtime.evaluate", {
      expression: `document.readyState === "complete"`,
      returnByValue: true,
    });
    return r.result?.value === true;
  }, 20000).catch(() => {});
  await sleep(settleMs);
}

async function evalJs(conn, expression) {
  const r = await conn.send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (r.exceptionDetails) {
    throw new Error(`eval error: ${r.exceptionDetails.text} ${r.result?.description ?? ""}`);
  }
  return r.result?.value;
}

async function capture(conn, out, full) {
  mkdirSync(dirname(out), { recursive: true });
  let params = { format: "png" };
  if (full) {
    const metrics = await conn.send("Page.getLayoutMetrics");
    const size = metrics.cssContentSize ?? metrics.contentSize;
    params = {
      format: "png",
      captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: Math.ceil(size.width), height: Math.ceil(size.height), scale: 1 },
    };
  }
  const { data } = await conn.send("Page.captureScreenshot", params);
  writeFileSync(out, Buffer.from(data, "base64"));
}

async function runShot() {
  const url = getArg("url");
  const out = getArg("out");
  const width = Number(getArg("width", "1440"));
  const height = Number(getArg("height", "900"));
  const settle = Number(getArg("settle", "2500"));
  const prefs = getArg("prefs", "");
  const mobile = hasFlag("mobile");
  const full = hasFlag("full");
  const evalExpr = getArg("eval", "");
  if (!url || !out) throw new Error("shot requires --url and --out");
  const port = 9300 + Math.floor(Math.random() * 400);
  const { child, profile, pageTarget } = await launchChrome(port, width, height);
  const conn = createConn(pageTarget.webSocketDebuggerUrl);
  try {
    await conn.ready;
    await bootPage(conn, { width, height, mobile, prefs, settle, probeBoot: hasFlag("probe-boot") });
    await navigateAndSettle(conn, url, settle);
    const result = {};
    if (hasFlag("probe-boot")) {
      result.bootProbe = await evalJs(conn, `window.__bootProbe ?? null`);
    }
    if (hasFlag("tab")) {
      await conn.send("Input.dispatchKeyEvent", {
        type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
      });
      await conn.send("Input.dispatchKeyEvent", {
        type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
      });
      await sleep(120);
    }
    const focusSel = getArg("focus", "");
    if (focusSel) {
      await evalJs(conn, `document.querySelector(${JSON.stringify(focusSel)})?.focus()`);
      await sleep(150);
      result.focus = await evalJs(conn, `(() => {
        const el = document.activeElement;
        if (!el) return null;
        const cs = getComputedStyle(el);
        return { tag: el.tagName, attr: el.getAttribute('data-density-option') || el.getAttribute('data-motion-option') || el.getAttribute('data-accent-option') || el.getAttribute('data-style-option'),
          focusVisible: el.matches(':focus-visible'), outline: cs.outlineStyle + ' ' + cs.outlineWidth + ' ' + cs.outlineColor, outlineOffset: cs.outlineOffset };
      })()`);
    }
    if (evalExpr) result.eval = await evalJs(conn, evalExpr);
    result.dataset = await evalJs(conn, `(() => { const d = document.documentElement.dataset; return { ...d }; })()`);
    await capture(conn, out, full);
    result.messages = summarizeMessages(conn);
    result.out = out;
    const logPath = getArg("log", "");
    if (logPath) {
      mkdirSync(dirname(logPath), { recursive: true });
      writeFileSync(logPath, JSON.stringify(result, null, 2));
    }
    console.log(JSON.stringify(result, null, 2));
  } finally {
    try { conn.ws.close(); } catch { /* ignore */ }
    killChrome(child, profile);
  }
}

/* ---------------- 外观交互自检 ---------------- */
async function runTest() {
  const base = getArg("base", "http://127.0.0.1:8770");
  const outdir = getArg("outdir", "");
  const width = 1440, height = 900;
  const port = 9700 + Math.floor(Math.random() * 200);
  const { child, profile, pageTarget, browserWs } = await launchChrome(port, width, height);
  const conn = createConn(pageTarget.webSocketDebuggerUrl);
  const browserConn = createConn(browserWs);
  const report = { steps: [], errors: [] };
  const record = (name, data) => {
    console.error(`[test] ${name} done`);
    report.steps.push({ name, ...data });
  };
  try {
    await conn.ready;
    await bootPage(conn, { width, height, mobile: false, prefs: "", settle: 3000 });
    // 预绘制注入记录：捕获 html 属性在 head 脚本运行后的最早状态
    await conn.send("Page.addScriptToEvaluateOnNewDocument", {
      source: `window.__boot = { at: Date.now(), phases: [] };
        try {
          var mo = new MutationObserver(function () {
            if (document.documentElement.dataset.theme && window.__boot.phases.length === 0) {
              var d = document.documentElement.dataset;
              window.__boot.phases.push({ t: performance.now(), theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion });
            }
          });
          mo.observe(document.documentElement, { attributes: true });
          document.addEventListener('DOMContentLoaded', function () {
            var d = document.documentElement.dataset;
            window.__boot.atDCL = { theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion };
          });
        } catch (e) {}`,
    });
    await navigateAndSettle(conn, `${base}/settings#settings-appearance`, 3200);

    // 1. 默认状态 + 预绘制
    const defaults = await evalJs(conn, `(() => {
      const d = document.documentElement.dataset;
      return { theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion,
        ls: { style: localStorage.getItem('vos-style'), density: localStorage.getItem('vos-density'), motion: localStorage.getItem('vos-motion') },
        boot: window.__boot };
    })()`);
    record("defaults", defaults);

    // 2. 六个强调色
    const accents = [];
    for (const id of ["ledger", "pine", "cinnabar", "graphite", "deepsea", "indigo"]) {
      const r = await evalJs(conn, `(async () => {
        const el = document.querySelector('[data-accent-option="${id}"]');
        if (!el) return { missing: true };
        el.click();
        await new Promise(r => setTimeout(r, 60));
        const d = document.documentElement.dataset;
        const pressed = [...document.querySelectorAll('[data-accent-option]')].map(b => ({ id: b.dataset.accentOption, pressed: b.getAttribute('aria-pressed') }));
        const accent = getComputedStyle(document.documentElement).getPropertyValue('--color-accent').trim();
        return { id: d.accent, stored: localStorage.getItem('vos-accent'), accent, pressed };
      })()`);
      accents.push(r);
    }
    record("accents", { items: accents });

    // 3. 风格切换
    const styles = [];
    for (const id of ["paper", "mica"]) {
      const r = await evalJs(conn, `(async () => {
        const el = document.querySelector('[data-style-option="${id}"]');
        if (!el) return { missing: true };
        el.click();
        await new Promise(r => setTimeout(r, 80));
        const d = document.documentElement.dataset;
        const vars = {
          paper: getComputedStyle(document.documentElement).getPropertyValue('--color-paper').trim(),
          radiusPanel: getComputedStyle(document.documentElement).getPropertyValue('--radius-panel').trim(),
          fontDisplay: getComputedStyle(document.documentElement).getPropertyValue('--font-display').trim(),
          blur: getComputedStyle(document.documentElement).getPropertyValue('--blur-chrome').trim(),
        };
        const pressed = [...document.querySelectorAll('[data-style-option]')].map(b => ({ id: b.dataset.styleOption, pressed: b.getAttribute('aria-pressed') }));
        return { id: d.style, stored: localStorage.getItem('vos-style'), vars, pressed };
      })()`);
      styles.push(r);
    }
    record("styles", { items: styles });

    // 4. 密度 / 动效（Segmented）
    const density = [];
    for (const id of ["standard", "compact", "comfortable"]) {
      density.push(await evalJs(conn, `(async () => {
        const el = document.querySelector('[data-density-option="${id}"]');
        if (!el) return { missing: true };
        el.click();
        await new Promise(r => setTimeout(r, 60));
        const d = document.documentElement.dataset;
        return { id: d.density, stored: localStorage.getItem('vos-density'),
          rowH: getComputedStyle(document.documentElement).getPropertyValue('--row-h').trim(),
          pressed: [...document.querySelectorAll('[data-density-option]')].map(b => b.getAttribute('aria-pressed')) };
      })()`));
    }
    record("density", { items: density });
    const motion = [];
    for (const id of ["lively", "reduce", "standard"]) {
      motion.push(await evalJs(conn, `(async () => {
        const el = document.querySelector('[data-motion-option="${id}"]');
        if (!el) return { missing: true };
        el.click();
        await new Promise(r => setTimeout(r, 60));
        const d = document.documentElement.dataset;
        return { id: d.motion, stored: localStorage.getItem('vos-motion'),
          dur: getComputedStyle(document.documentElement).getPropertyValue('--dur-base').trim(),
          pressed: [...document.querySelectorAll('[data-motion-option]')].map(b => b.getAttribute('aria-pressed')) };
      })()`));
    }
    record("motion", { items: motion });

    // 5. 组合持久化：paper + indigo + compact + lively + dark，然后刷新
    await evalJs(conn, `(async () => {
      document.querySelector('[data-style-option="paper"]')?.click();
      document.querySelector('[data-accent-option="indigo"]')?.click();
      document.querySelector('[data-density-option="compact"]')?.click();
      document.querySelector('[data-motion-option="lively"]')?.click();
      await new Promise(r => setTimeout(r, 100));
      return true;
    })()`);
    await conn.send("Page.reload", {});
    await sleep(2600);
    const persisted = await evalJs(conn, `(() => { const d = document.documentElement.dataset;
      return { theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion,
        boot: window.__boot, aria: [...document.querySelectorAll('[data-accent-option]')].map(b => ({ id: b.dataset.accentOption, pressed: b.getAttribute('aria-pressed') })) }; })()`);
    record("persistedAfterReload", persisted);

    // 6. 演示自选组合后恢复默认
    const reset = await evalJs(conn, `(async () => {
      document.querySelector('[data-reset-prefs]')?.click();
      await new Promise(r => setTimeout(r, 120));
      const d = document.documentElement.dataset;
      return { theme: d.theme, style: d.style, accent: d.accent, density: d.density, motion: d.motion,
        keys: { style: localStorage.getItem('vos-style'), accent: localStorage.getItem('vos-accent'),
                density: localStorage.getItem('vos-density'), motion: localStorage.getItem('vos-motion'),
                theme: localStorage.getItem('vos-theme-mode') },
        pressed: {
          style: [...document.querySelectorAll('[data-style-option]')].map(b => ({ id: b.dataset.styleOption, pressed: b.getAttribute('aria-pressed') })),
          accent: [...document.querySelectorAll('[data-accent-option]')].map(b => ({ id: b.dataset.accentOption, pressed: b.getAttribute('aria-pressed') })),
          density: [...document.querySelectorAll('[data-density-option]')].map(b => ({ id: b.dataset.densityOption, pressed: b.getAttribute('aria-pressed') })),
          motion: [...document.querySelectorAll('[data-motion-option]')].map(b => ({ id: b.dataset.motionOption, pressed: b.getAttribute('aria-pressed') })),
        } };
    })()`);
    record("reset", reset);

    // 7. 跨标签同步：新标签读取同一 profile，主标签切换 pine，等待 storage 事件
    console.error("[test] cross-tab sync start");
    const second = await browserConn
      .send("Target.createTarget", { url: `${base}/settings` })
      .catch((e) => { console.error(`[test] createTarget failed: ${e.message}`); return null; });
    if (second?.targetId) {
      const list = await fetchJson(`http://127.0.0.1:${port}/json/list`);
      const t2 = list.find((t) => t.id === second.targetId);
      if (t2?.webSocketDebuggerUrl) {
        const conn2 = createConn(t2.webSocketDebuggerUrl);
        try {
          await conn2.ready;
          await conn2.send("Page.enable");
          await conn2.send("Runtime.enable");
          await waitFor(() => evalJs(conn2, `document.readyState === "complete"`), 15000).catch(() => {});
          await sleep(1600);
          await evalJs(conn, `document.querySelector('[data-accent-option="pine"]')?.click()`);
          await evalJs(conn, `document.querySelector('[data-style-option="mica"]')?.click()`);
          await sleep(500);
          const synced = await evalJs(conn2, `(() => { const d = document.documentElement.dataset; return { accent: d.accent, style: d.style }; })()`);
          record("crossTabSync", synced);
        } finally {
          try { conn2.ws.close(); } catch { /* ignore */ }
        }
      }
    }
    // 关闭第二标签并激活主标签，避免后台标签截图挂起
    if (second?.targetId) {
      await browserConn.send("Target.closeTarget", { targetId: second.targetId }).catch(() => {});
    }
    await browserConn.send("Target.activateTarget", { targetId: pageTarget.id }).catch(() => {});
    await conn.send("Page.bringToFront").catch(() => {});

    // 8. 焦点可见（先用真实 Tab 建立键盘模态，再聚焦目标）+ 390 溢出
    await conn.send("Input.dispatchKeyEvent", {
      type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
    });
    await conn.send("Input.dispatchKeyEvent", {
      type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
    });
    await sleep(120);
    const focus = await evalJs(conn, `(async () => {
      const btn = document.querySelector('[data-density-option="comfortable"]');
      if (!btn) return { missing: true };
      btn.focus();
      await new Promise(r => setTimeout(r, 120));
      const cs = getComputedStyle(btn);
      return { active: document.activeElement === btn, focusVisible: btn.matches(':focus-visible'),
        outline: cs.outlineStyle + ' ' + cs.outlineWidth + ' ' + cs.outlineColor, outlineOffset: cs.outlineOffset };
    })()`);
    record("focus", focus);

    await conn.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await navigateAndSettle(conn, `${base}/settings#settings-appearance`, 3200);
    const overflow = await evalJs(conn, `(() => {
      const de = document.documentElement;
      const section = document.getElementById('settings-appearance');
      const wide = [...document.querySelectorAll('#settings-appearance *')].filter(el => el.getBoundingClientRect().right > de.clientWidth + 0.5).slice(0, 8).map(el => el.tagName + '.' + (el.className && typeof el.className === 'string' ? el.className.split(' ').slice(0,4).join('.') : ''));
      return { innerWidth: window.innerWidth, clientWidth: de.clientWidth, scrollWidth: de.scrollWidth,
        noHorizontalOverflow: de.scrollWidth <= de.clientWidth + 1, sectionVisible: !!section, wide };
    })()`);
    record("mobile390", overflow);
    if (outdir) {
      await capture(conn, join(outdir, "appearance-mica-light-390.png"));
      await evalJs(conn, `document.documentElement.dataset.themeMode = 'dark'; localStorage.setItem('vos-theme-mode','dark'); location.reload(); true`);
      await sleep(2800);
      await capture(conn, join(outdir, "appearance-mica-dark-390.png"));
    }

    record("messages", summarizeMessages(conn));
    report.ok = true;
  } catch (e) {
    report.ok = false;
    report.errors.push(String(e?.stack || e));
    console.error(`[test] FAILED: ${e?.message ?? e}`);
  } finally {
    try {
      record("messages", summarizeMessages(conn));
    } catch { /* ignore */ }
    console.log(JSON.stringify(report, null, 2));
    try { conn.ws.close(); } catch { /* ignore */ }
    try { browserConn.ws.close(); } catch { /* ignore */ }
    killChrome(child, profile);
  }
}

const mode = process.argv[2];
if (mode === "shot") await runShot();
else if (mode === "test") await runTest();
else {
  console.error("mode required: shot | test");
  process.exit(1);
}
