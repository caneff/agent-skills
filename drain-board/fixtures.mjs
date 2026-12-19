import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { mount } from "./page.mjs";

// Shared fixtures for the drain board's page tests: a row, its view, a card, and a summary
// with nothing in it (EMPTY_SUMMARY) and one with counts (BUSY_SUMMARY).
const LIVE = ["running", "stalled", "unknown", "queued"]; // as `LIVE` in board_state.py
export const view = (status = "finished", extra = {}) => ({
  status, step: null, why: null, bundle: null, started: null, last_line: null, done: [], rank: 3, idle: false, needs_you: false, merged_today: 0,
  live: LIVE.includes(status), actions: { drain: !LIVE.includes(status), triage: true }, ...extra,
});
export const bundle = (n, outcome = "merged", pr = n + 1000) => ({ tickets: [n], title: `title ${n}`, outcome, pr, url: pr ? `https://x/pull/${pr}` : null });
export const row = (name, ready, done = []) => ({
  name, path: `/r/${name}`, listed: true, ready, human: 0,
  triage: { unlabeled: 1, "needs-triage": 0, "needs-info": 0, total: 1 }, drain: { state: "finished" },
  view: view("finished", { done: done.map((n) => bundle(n)) }),
});
export const EMPTY_SUMMARY = { running: 0, queued: 0, stalled: 0, unknown: 0, merged_today: 0, memory: null };
export const card = { kind: "handed", at: null, pr: null, job: "drain-a", repo: "/r/a", repo_name: "a", tickets: [5], reason: "r <b>", merge: "! gh pr merge 9", deploy: "! deploy x", cleanup: null, links: ["/h/seam.log"] };

export const BUSY_SUMMARY = { running: 2, queued: 1, stalled: 0, unknown: 0, merged_today: 4, memory: { used: 10240, total: 16384 } };
export const running = (extra = {}, status = "running") => ({ ...row("a", 1), drain: { state: "running" }, view: view(status, extra) });

// The real page.html under jsdom, a stub EventSource and a stub fetch.
export const page = () => new JSDOM(readFileSync(new URL("./page.html", import.meta.url), "utf8"), { url: "http://127.0.0.1:4790/" });
// A stub EventSource: `emit(state)` delivers an event, `drop()` is the browser giving up.
export const streams = [];
export class StubSource {
  constructor(url) { this.url = url; this.readyState = 1; streams.push(this); }
  close() { this.readyState = 2; }
  emit(state) { this.onmessage({ data: JSON.stringify(state) }); }
  drop() { this.readyState = 2; this.onerror(); }
}
export const noFetch = async () => ({ json: async () => ({}) });
// Mount over a stub fetch (tickets) and a stub EventSource, then deliver `state` as the first event.
export const start = (doc, state, tickets = {}, options = {}) => {
  const fetchFn = async (url) => ({ json: async () => tickets[new URL(url, "http://x").searchParams.get("number")] ?? { error: "gh could not read it" } });
  const mounted = mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {}, ...options });
  mounted.source.emit(state);
  return mounted;
};

export const tick = () => new Promise((r) => setTimeout(r, 0));
export const order = (doc) => [...doc.querySelectorAll("#repos tbody tr.row")].map((tr) => tr.dataset.repo);
export const pillOf = (doc, path) => doc.querySelector(`tr.row[data-path="${path}"] td:nth-child(5)`).textContent.trim();
export const open = (doc, path) => doc.querySelector(`tr.row[data-path="${path}"]`).click();
