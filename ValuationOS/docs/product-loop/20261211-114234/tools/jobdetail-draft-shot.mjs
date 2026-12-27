/**
 * JobDetail「初稿已交付」UI 可视验证（不发起研究、不改任何数据）。
 *
 * 仅用 Page.addScriptToEvaluateOnNewDocument 覆写 window.fetch：
 * 把 GET /api/research/jobs/<existingJobId> 的响应替换为「运行中 + report_ready」的 mock，
 * 其余请求（静态资源、SSE）仍走真实服务。用于截图/断言页面在初稿态下的渲染。
 *
 * 用法：node jobdetail-draft-shot.mjs --base http://127.0.0.1:8770 \
 *        --job 19b22ff37568 --out ../shots/after-research/jobdetail-draft-mock-light-1440.png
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

async function fetchJson(url) {
  const r = await fetch(url);
  return r.json();
}

let msgSeq = 0;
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
      const id = ++msgSeq;
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error(`${method}: CDP timeout`));
      }, 30000);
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
  while (Date.now() - start < timeoutMs) {
    try { const v = await fn(); if (v) return v; } catch { /* retry */ }
    await sleep(stepMs);
  }
  throw new Error(`waitFor timeout ${timeoutMs}ms`);
}

async function evalJs(conn, expression) {
  const r = await conn.send("Runtime.evaluate", {
    expression, returnByValue: true, awaitPromise: true,
  });
  if (r.exceptionDetails) throw new Error(`eval error: ${r.exceptionDetails.text}`);
  return r.result?.value;
}

function summarizeMessages(conn) {
  const consoleErrors = [];
  const httpErrors = [];
  const exceptions = [];
  for (const ev of conn.events) {
    if (ev.method === "Runtime.consoleAPICalled" && ev.params.type === "error") {
      consoleErrors.push(ev.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300));
    } else if (ev.method === "Runtime.exceptionThrown") {
      exceptions.push(ev.params.exceptionDetails?.text ?? "exception");
    } else if (ev.method === "Network.responseReceived") {
      const { response } = ev.params;
      if (response.status >= 400 && !/favicon/i.test(response.url)) {
        httpErrors.push(`${response.status} ${response.url}`);
      }
    }
  }
  return { consoleErrors, httpErrors, exceptions };
}

const base = getArg("base", "http://127.0.0.1:8770");
const jobId = getArg("job");
const out = getArg("out");
if (!jobId || !out) throw new Error("--job and --out are required");

const real = await fetchJson(`${base}/api/research/jobs/${jobId}`);
const md = (real.artifacts || []).find((a) => a.kind === "md");
if (!md) throw new Error("job has no md artifact to simulate");
const mock = {
  ...real,
  status: "running",
  finished_at: null,
  started_at: "2026-12-11T12:50:00",
  error: null,
  report_ready_at: "2026-12-11T13:02:05",
  report_ready_files: [md],
};

const injection = `(function(){
  const MOCK = ${JSON.stringify(mock)};
  const target = "/api/research/jobs/${jobId}";
  const orig = window.fetch.bind(window);
  window.fetch = function(input, init){
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const method = (init && init.method) || (input && input.method) || "GET";
    if (method === "GET" && url.split("?")[0] === target) {
      return Promise.resolve(new Response(JSON.stringify(MOCK), {
        status: 200, headers: { "Content-Type": "application/json" },
      }));
    }
    return orig(input, init);
  };
})();`;

const port = 9400 + Math.floor(Math.random() * 300);
const profile = mkdtempSync(join(tmpdir(), "vos-draft-"));
const child = spawn(
  CHROME,
  [
    "--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars",
    "--force-device-scale-factor=1", "--window-size=1440,1000", "about:blank",
  ],
  { stdio: "ignore", windowsHide: true },
);

try {
  const pageTarget = await waitFor(async () => {
    const list = await fetchJson(`http://127.0.0.1:${port}/json/list`);
    return list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  }, 15000);
  const conn = createConn(pageTarget.webSocketDebuggerUrl);
  await conn.send("Page.enable");
  await conn.send("Runtime.enable");
  await conn.send("Network.enable");
  await conn.send("Emulation.setDeviceMetricsOverride",
    { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await conn.send("Page.addScriptToEvaluateOnNewDocument", { source: injection });
  await conn.send("Page.navigate", { url: `${base}/jobs/${jobId}` });
  await waitFor(() => evalJs(conn, `document.readyState === "complete"`), 20000).catch(() => {});
  await sleep(2500);
  const state = await evalJs(conn, `(() => {
    const body = document.body.innerText;
    const de = document.documentElement;
    return {
      hasRunning: /研究中/.test(body),
      hasDraftBadge: /初稿已交付/.test(body),
      hasDraftBanner: /文字报告已交付（初稿）/.test(body),
      hasOpenLink: [...document.querySelectorAll("a")].some(a => a.textContent.includes("打开初稿") && a.href.includes("/files/")),
      draftTimeText: (body.match(/初稿于[^\\n]*/) || [null])[0],
      overflow: { sw: de.scrollWidth, cw: de.clientWidth, noHScroll: de.scrollWidth <= de.clientWidth + 1 },
      note: "本页 API 由脚本 mock 为运行中+初稿态，仅验证 UI，不代表真实任务",
    };
  })()`);
  mkdirSync(dirname(out), { recursive: true });
  const metrics = await conn.send("Page.getLayoutMetrics");
  const size = metrics.cssContentSize ?? metrics.contentSize;
  const { data } = await conn.send("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Math.ceil(size.width), height: Math.ceil(size.height), scale: 1 },
  });
  writeFileSync(out, Buffer.from(data, "base64"));
  console.log(JSON.stringify({ ok: true, out, state, messages: summarizeMessages(conn) }, null, 2));
  conn.ws.close();
} finally {
  try { child.kill(); } catch { /* ignore */ }
  setTimeout(() => { try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ } }, 400);
}
