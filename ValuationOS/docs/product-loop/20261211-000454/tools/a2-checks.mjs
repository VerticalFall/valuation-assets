/**
 * A2 组件/动效验收（headless Chrome + CDP，零新增依赖，Node 24 内置 WebSocket/fetch）。
 * 只读页面：不触发同步/刷新；仅修改 localStorage 偏好并测量 DOM/CSS。
 *
 * 用法：node a2-checks.mjs [--base http://127.0.0.1:8770] [--out <json>]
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
      }, 12000);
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

async function navigate(conn, url, settle = 2200) {
  await conn.send("Page.navigate", { url });
  await waitFor(async () => {
    const r = await conn.send("Runtime.evaluate", {
      expression: `document.readyState === "complete"`,
      returnByValue: true,
    });
    return r.result?.value === true;
  }, 20000).catch(() => {});
  await sleep(settle);
}

function messagesSince(conn, fromIndex = 0) {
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
      if (ev.params.response.status >= 400 && !/favicon/i.test(ev.params.response.url)) {
        httpErrors.push(`${ev.params.response.status} ${ev.params.response.url}`);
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

const overflowExpr = `(() => ({
  scrollWidth: document.documentElement.scrollWidth,
  clientWidth: document.documentElement.clientWidth,
  bodyScrollWidth: document.body.scrollWidth,
  overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth
}))()`;

const motionExpr = `(() => {
  const pick = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const cs = getComputedStyle(el);
    return {
      animationName: cs.animationName, animationDuration: cs.animationDuration,
      transitionProperty: cs.transitionProperty, transitionDuration: cs.transitionDuration,
      transitionTimingFunction: cs.transitionTimingFunction,
      transform: cs.transform,
    };
  };
  return {
    pageEnter: pick('.page-enter'),
    lift: pick('.lift'),
    navIndicator: pick('.nav-indicator'),
    button: pick('button:not(:disabled)'),
    input: pick('.search-shell input') || pick('.control') || pick('input'),
  };
})()`;

const indicatorExpr = `(() => {
  const nav = document.querySelector('[data-sidebar-nav]');
  const ind = document.querySelector('[data-nav-indicator]');
  const active = nav ? [...nav.querySelectorAll('a')].find((a) => a.getAttribute('aria-current') === 'page') : null;
  if (!nav || !ind || !active) return { ok: false, reason: 'missing', nav: !!nav, ind: !!ind, active: !!active };
  const nr = nav.getBoundingClientRect();
  const ir = ind.getBoundingClientRect();
  const ar = active.getBoundingClientRect();
  return {
    ok: Math.abs(ir.top - ar.top) <= 1.5 && Math.abs(ir.height - ar.height) <= 1.5,
    indTop: +(ir.top - nr.top).toFixed(1),
    activeTop: +(ar.top - nr.top).toFixed(1),
    indHeight: +ir.height.toFixed(1),
    activeHeight: +ar.height.toFixed(1),
    activeLabel: active.textContent.trim().slice(0, 20),
  };
})()`;

const rulesExpr = `(() => {
  let activeRule = false, liftRule = false, pageRule = false, shimmerRule = false;
  for (const sheet of document.styleSheets) {
    let rules;
    try { rules = sheet.cssRules; } catch { continue; }
    const walk = (list) => {
      for (const r of list) {
        const t = r.cssText || '';
        if (t.includes('button:not(:disabled):active') && t.includes('scale(0.985)')) activeRule = true;
        if (t.includes('.lift:hover') && t.includes('translateY(-1px)')) liftRule = true;
        if (t.includes('.page-enter') && t.includes('page-enter')) pageRule = true;
        if (t.includes('skeleton-sheen')) shimmerRule = true;
        // Chrome 的 CSSStyleRule 也暴露（可能为空的）cssRules，需先判断自身再递归。
        if (r.cssRules && r.cssRules.length) walk(r.cssRules);
      }
    };
    walk(rules);
  }
  return { activeRule, liftRule, pageRule, shimmerRule };
})()`;

async function moveMouse(conn, x, y) {
  await conn.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y, button: "none", buttons: 0 });
}

async function mouseHold(conn, x, y, down) {
  await conn.send("Input.dispatchMouseEvent", {
    type: down ? "mousePressed" : "mouseReleased",
    x, y, button: "left", buttons: down ? 1 : 0, clickCount: 1,
  });
}

async function tabKey(conn) {
  await conn.send("Input.dispatchKeyEvent", {
    type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
  });
  await conn.send("Input.dispatchKeyEvent", {
    type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, nativeVirtualKeyCode: 9,
  });
  await sleep(120);
}

async function launch() {
  const port = 9700 + Math.floor(Math.random() * 200);
  const profile = mkdtempSync(join(tmpdir(), "vos-a2-"));
  const child = spawn(
    CHROME,
    [
      "--headless=new",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars",
      "--force-device-scale-factor=1", "--window-size=1440,900", "about:blank",
    ],
    { stdio: "ignore", windowsHide: true },
  );
  const pageTarget = await waitFor(async () => {
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    return list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  }, 15000);
  return { child, profile, pageTarget };
}

async function main() {
  const { child, profile, pageTarget } = await launch();
  const conn = createConn(pageTarget.webSocketDebuggerUrl);
  const report = { base: BASE, scenarios: {}, errors: [] };
  try {
    await conn.ready;
    await conn.send("Page.enable");
    await conn.send("Runtime.enable");
    await conn.send("Log.enable");
    await conn.send("Network.enable");
    await conn.send("Page.bringToFront").catch(() => {});
    await conn.send("Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});
    await conn.send("Emulation.setDeviceMetricsOverride", {
      width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
    });
    const seed = `try {
      if (!localStorage.getItem('vos-theme-mode')) localStorage.setItem('vos-theme-mode','light');
      if (!localStorage.getItem('vos-style')) localStorage.setItem('vos-style','mica');
      if (!localStorage.getItem('vos-accent')) localStorage.setItem('vos-accent','ledger');
      if (!localStorage.getItem('vos-density')) localStorage.setItem('vos-density','comfortable');
      if (!localStorage.getItem('vos-motion')) localStorage.setItem('vos-motion','standard');
    } catch (e) {}
    /* 只读验收：拦截确认弹窗，确保任何误触都不会触发同步/刷新 */
    try { window.confirm = () => false; window.alert = () => {}; window.print = () => {}; } catch (e) {}`;
    await conn.send("Page.addScriptToEvaluateOnNewDocument", { source: seed });

    let mark = conn.events.length;
    console.error("[a2] navigate volume");
    await navigate(conn, `${BASE}/volume`, 2400);
    const standardMotion = await evalJs(conn, motionExpr);
    const standardRules = await evalJs(conn, rulesExpr);
    const indicator = await evalJs(conn, indicatorExpr);
    const overflow1440 = await evalJs(conn, overflowExpr);
    const navNames = await evalJs(conn, `[...document.querySelectorAll('[data-sidebar-nav] a')].map(a=>a.textContent.trim().replace(/\\s+/g,' ').slice(0,20))`);
    const navScroll = await evalJs(conn, `(() => { const nav=document.querySelector('[data-sidebar-nav]'); if(!nav) return null; const last=nav.querySelector('a:last-of-type'); const nr=nav.getBoundingClientRect(); const lr=last?last.getBoundingClientRect():null; return { clientHeight: nav.clientHeight, scrollHeight: nav.scrollHeight, scrollable: nav.scrollHeight > nav.clientHeight + 1, lastLabel: last?last.textContent.trim().slice(0,10):null, lastFullyVisible: lr ? lr.bottom <= nr.bottom + 1 : null }; })()`);
    const settingsVisible = await evalJs(conn, `(() => { const nav=document.querySelector('[data-sidebar-nav]'); const el=[...nav.querySelectorAll('a')].find(a=>a.textContent.includes('设置')&&a.textContent.includes('路径')); if(!el) return null; const r=el.getBoundingClientRect(); const navR=nav.getBoundingClientRect(); return { visible: r.top >= navR.top - 1 && r.bottom <= navR.bottom + 1, top:+r.top.toFixed(1), bottom:+r.bottom.toFixed(1), navBottom:+navR.bottom.toFixed(1) }; })()`);

    // 悬停抬升（首页可点击卡）与按压
    console.error("[a2] hover/press");
    await moveMouse(conn, 700, 700);
    await sleep(200);
    await navigate(conn, `${BASE}/`, 2400);
    const liftBox = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); if(!el) return null; el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2, before:getComputedStyle(el).transform}; })()`);
    let hover = null;
    if (liftBox) {
      await sleep(120);
      const box = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2}; })()`);
      try {
        await moveMouse(conn, box.x, box.y);
        await sleep(420);
        hover = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); const cs=getComputedStyle(el); return { transform: cs.transform, transitionProperty: cs.transitionProperty, transitionDuration: cs.transitionDuration, hover: el.matches(':hover') }; })()`);
        await moveMouse(conn, 5, 890);
      } catch (e) {
        hover = { error: String(e) };
      }
    }
    await navigate(conn, `${BASE}/volume`, 2200);

    // 按压 scale(.985)（在工具栏按钮上测）
    const btnBox = await evalJs(conn, `(() => { const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('手动刷新')); if(!b) return null; b.scrollIntoView({block:'center'}); const r=b.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2}; })()`);
    let press = null;
    if (btnBox) {
      await sleep(100);
      const b2 = await evalJs(conn, `(() => { const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('手动刷新')); const r=b.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2}; })()`);
      try {
        await moveMouse(conn, b2.x, b2.y);
        await mouseHold(conn, b2.x, b2.y, true);
        await sleep(80);
        press = await evalJs(conn, `(() => { const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('手动刷新')); return { transform: getComputedStyle(b).transform, active: b.matches(':active') }; })()`);
        // 在别处松开：取消 click，避免触发确认刷新（只读验收）
        await moveMouse(conn, 5, 5);
        await mouseHold(conn, 5, 5, false);
        await sleep(120);
      } catch (e) {
        press = { error: String(e) };
      }
    }

    // 路由切换：点击侧栏“会话”式导航（选择 首页），检查 URL + 入场动画
    console.error("[a2] route/focus");
    const route = await evalJs(conn, `(async () => {
      const a=[...document.querySelectorAll('[data-sidebar-nav] a')].find(x=>x.textContent.includes('门户'));
      if(!a) return {ok:false, reason:'no-link'};
      a.click();
      await new Promise(r=>setTimeout(r,80));
      const el=document.querySelector('.page-enter');
      const cs=el?getComputedStyle(el):null;
      return { ok: location.pathname==='/' && !!el, path: location.pathname,
        animationName: cs?.animationName, animationDuration: cs?.animationDuration };
    })()`);
    await sleep(500);

    // 键盘 Tab：焦点环可见
    const focus = [];
    for (let i = 0; i < 6; i++) {
      await tabKey(conn);
      focus.push(await evalJs(conn, `(() => {
        const el=document.activeElement;
        if(!el) return null;
        const cs=getComputedStyle(el);
        const shell=el.closest('.search-shell');
        const scs=shell?getComputedStyle(shell):null;
        return { tag: el.tagName, label: (el.getAttribute('aria-label')||el.textContent||'').trim().slice(0,24),
          focusVisible: el.matches(':focus-visible'),
          outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth, outlineOffset: cs.outlineOffset,
          shellOutline: scs ? { style: scs.outlineStyle, width: scs.outlineWidth, offset: scs.outlineOffset } : null };
      })()`));
    }

    // 390：首页 + 量能页无横向溢出
    console.error("[a2] mobile");
    await conn.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await navigate(conn, `${BASE}/`, 2400);
    const overflow390Home = await evalJs(conn, overflowExpr);
    const mobileHeader = await evalJs(conn, `(() => { const h=document.querySelector('header'); if(!h) return null; const cs=getComputedStyle(h); return { position: cs.position, backdropFilter: cs.backdropFilter || cs.webkitBackdropFilter, background: cs.backgroundColor }; })()`);
    await navigate(conn, `${BASE}/volume`, 2600);
    const overflow390Volume = await evalJs(conn, overflowExpr);
    await navigate(conn, `${BASE}/intel`, 2800);
    const overflow390Intel = await evalJs(conn, overflowExpr);
    report.scenarios.mobile390 = { overflow390Home, overflow390Volume, overflow390Intel, mobileHeader };

    // reduce：所有 transition/animation ≈ 0，悬停不位移
    console.error("[a2] reduce");
    await conn.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await evalJs(conn, `localStorage.setItem('vos-motion','reduce')`);
    await navigate(conn, `${BASE}/`, 2400);
    const reduceMotion = await evalJs(conn, motionExpr);
    const reduceLiftBox = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); if(!el) return null; el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
    let reduceHover = null;
    if (reduceLiftBox) {
      await sleep(120);
      const b = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
      try {
        await moveMouse(conn, b.x, b.y);
        await sleep(350);
        reduceHover = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); return { transform: getComputedStyle(el).transform, hover: el.matches(':hover') }; })()`);
      } catch (e) {
        reduceHover = { error: String(e) };
      }
    }
    report.scenarios.reduce = { motion: reduceMotion, hoverTransform: reduceHover, dataset: await evalJs(conn, `({...document.documentElement.dataset})`) };

    // OS reduce 优先：app 动效偏好仍为标准时，系统 reduce 也强制静止
    console.error("[a2] os-reduce");
    await conn.send("Emulation.setEmulatedMedia", {
      features: [{ name: "prefers-reduced-motion", value: "reduce" }],
    });
    await evalJs(conn, `localStorage.setItem('vos-motion','standard')`);
    await navigate(conn, `${BASE}/`, 2200);
    const osReduceMotion = await evalJs(conn, motionExpr);
    let osReduceHover = null;
    const osBox = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); if(!el) return null; el.scrollIntoView({block:'center'}); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
    if (osBox) {
      await sleep(120);
      const b = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); const r=el.getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()`);
      try {
        await moveMouse(conn, b.x, b.y);
        await sleep(350);
        osReduceHover = await evalJs(conn, `(() => { const el=document.querySelector('.lift'); return { transform: getComputedStyle(el).transform, hover: el.matches(':hover') }; })()`);
      } catch (e) {
        osReduceHover = { error: String(e) };
      }
    }
    report.scenarios.osReduce = {
      motion: osReduceMotion,
      hoverTransform: osReduceHover,
      dataset: await evalJs(conn, `({...document.documentElement.dataset})`),
      matchesReduce: await evalJs(conn, `window.matchMedia('(prefers-reduced-motion: reduce)').matches`),
    };
    await conn.send("Emulation.setEmulatedMedia", { features: [] }).catch(() => {});

    report.scenarios.desktop = {
      overflow1440, indicator, standardRules, standardMotion, navNames, navScroll, settingsVisible,
      hover, press, route, focus, dataset: await evalJs(conn, `({...document.documentElement.dataset})`),
      messages: messagesSince(conn, mark),
    };
  } catch (e) {
    report.errors.push(String(e?.stack ?? e));
  } finally {
    try { conn.ws.close(); } catch { /* ignore */ }
    try { child.kill(); } catch { /* ignore */ }
    setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ } }, 300);
  }
  const json = JSON.stringify(report, null, 2);
  if (OUT) {
    mkdirSync(dirname(OUT), { recursive: true });
    writeFileSync(OUT, json);
  }
  console.log(json);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
