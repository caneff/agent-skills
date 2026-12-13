// A hand-rolled CDP client for the scripts here that drive a Chrome: lmd_driver.mjs and tinyurl.mjs. Every
// request, the connection and each page load has the caller's deadline; a JavaScript dialog on the page is
// dismissed and is a failure; the tab is closed on every exit. Node builtins only.
export class DriverError extends Error {}
export const fail = (msg) => { throw new DriverError(msg); };
// A bad command line, which the scripts exit 2 on.
export class UsageError extends Error {}
export function timeoutFrom(raw) {
  const ms = Number(raw);
  if (!(ms > 0)) throw new UsageError(`--timeout-ms must be a positive number, got ${raw}`);
  return ms;
}

// One HTTP call to Chrome's CDP endpoint, with the deadline; the body is read inside it too.
async function cdpHttp(endpoint, url, timeoutMs, init = {}) {
  try {
    const r = await fetch(url, { ...init, signal: AbortSignal.timeout(timeoutMs) });
    return { ok: r.ok, status: r.status, body: await r.text() };
  } catch (e) {
    if (e.name === "TimeoutError") fail(`CDP ${url} did not answer within ${timeoutMs} ms`);
    fail(`no CDP endpoint at ${endpoint}: ${e.cause?.message ?? e.message}`);
  }
}

// Opens a new tab, runs `run` on it and closes it, whatever happened.
export async function withTab(endpoint, timeoutMs, run) {
  const created = await cdpHttp(endpoint, `${endpoint}/json/new?about:blank`, timeoutMs, { method: "PUT" });
  if (!created.ok) fail(`CDP ${endpoint}/json/new answered ${created.status} ${created.body}`);
  let tab;
  try { tab = JSON.parse(created.body); } catch { fail(`CDP ${endpoint}/json/new answered with a body that is not JSON: ${created.body.slice(0, 300)}`); }
  try {
    if (typeof tab?.webSocketDebuggerUrl !== "string") fail(`CDP ${endpoint}/json/new answered with no webSocketDebuggerUrl: ${created.body.slice(0, 300)}`);
    return await withSession(tab.webSocketDebuggerUrl, timeoutMs, run);
  } finally {
    if (tab?.id) {
      await cdpHttp(endpoint, `${endpoint}/json/close/${tab.id}`, timeoutMs)
        .catch((e) => process.stderr.write(`could not close tab ${tab.id}: ${e.message}\n`));
    }
  }
}

// One CDP session on a tab's websocket, hand-rolled on Node's global WebSocket like twitch-rules-scroller's
// e2e client (e2e/chrome-windows.mjs withCdp): no dependency. Every wait has a deadline, and every wait ends
// at once when the session ends: the socket closed, or the page opened a dialog.
async function withSession(url, timeoutMs, run) {
  let ws;
  try { ws = new WebSocket(url); } catch (e) { fail(`CDP gave a websocket URL that cannot be opened, ${url}: ${e.message}`); }
  const pending = new Map();
  const listeners = new Set();
  let nextId = 0;
  let endSession;
  const ended = new Promise((_, rej) => { endSession = rej; });
  ended.catch(() => {});
  // Waits for `start` to settle its promise, for at most timeoutMs; `start` returns its own cleanup.
  const bounded = (start, late) => {
    let timer, cleanup;
    return Promise.race([
      new Promise((res, rej) => {
        timer = setTimeout(() => rej(new DriverError(late)), timeoutMs);
        cleanup = start(res, rej);
      }),
      ended,
    ]).finally(() => { clearTimeout(timer); cleanup?.(); });
  };
  const send = (method, params = {}) => bounded((res, rej) => {
    const id = ++nextId;
    pending.set(id, { res, rej, method });
    ws.send(JSON.stringify({ id, method, params }));
    return () => pending.delete(id);
  }, `CDP ${method} got no answer within ${timeoutMs} ms`);
  const waitFor = (method, what) => bounded((res) => {
    const listener = (msg) => { if (msg.method === method) res(msg.params); };
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, `${what} did not finish loading within ${timeoutMs} ms`);
  ws.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.method === "Page.javascriptDialogOpening") {
      // A dialog blocks the page's script, so no evaluate would answer: dismiss it and stop.
      ws.send(JSON.stringify({ id: ++nextId, method: "Page.handleJavaScriptDialog", params: { accept: false } }));
      const { type, message, url: at } = msg.params;
      endSession(new DriverError(`the page opened a ${type} dialog, dismissed unanswered, at ${at}: ${JSON.stringify(message)}`));
      return;
    }
    if (msg.id === undefined) { for (const l of listeners) l(msg); return; }
    const p = pending.get(msg.id);
    if (!p) return;
    if (msg.error) p.rej(new DriverError(`CDP ${p.method}: ${msg.error.message}`));
    else p.res(msg.result);
  };
  ws.onclose = () => endSession(new DriverError(`the CDP socket at ${url} closed`));
  const evaluate = async (expression) => {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) fail(`the page threw: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
    return result?.value;
  };
  const navigate = async (to) => {
    const loaded = waitFor("Page.loadEventFired", to);
    const { errorText } = await send("Page.navigate", { url: to });
    if (errorText) fail(`cannot open ${to}: ${errorText}`);
    await loaded;
  };
  // Runs `expression`, which submits a form, and waits for the page it leads to.
  const submit = async (expression, what) => {
    const loaded = waitFor("Page.loadEventFired", what);
    await evaluate(expression);
    await loaded;
  };
  try {
    await bounded((res, rej) => {
      ws.onopen = res;
      ws.onerror = () => rej(new DriverError(`CDP websocket unreachable at ${url}`));
    }, `the CDP websocket at ${url} did not open within ${timeoutMs} ms`);
    await send("Page.enable");
    return await run({ send, evaluate, navigate, submit });
  } finally {
    ws.close();
  }
}
