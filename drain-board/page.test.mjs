// The drain board's page: page.mjs's pure functions, and jsdom over the real page.html
// with a stub fetch.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { JSDOM } from "jsdom";
import { countsAgeNote, drainAllMessage, isQuiet, mount, nextSort, renderCard, renderRow, renderStrip, renderTicket, sortRows, tabTitle, visibleRows } from "./page.mjs";

const drain = (done, label = "finished") => ({ job: "j", state: "finished", label, bundle: null, done, last_ran_days: 1 });
const view = (status = "finished", extra = {}) => ({
  status, step: null, why: null, bundle: null, started: null, last_line: null, done: [],
  actions: { drain: !["running", "stalled", "unknown", "queued"].includes(status), triage: true }, ...extra,
});
const bundle = (n, outcome = "merged", pr = n + 1000) => ({ tickets: [n], title: `title ${n}`, outcome, pr, url: pr ? `https://x/pull/${pr}` : null });
const row = (name, ready, done = []) => ({
  name, path: `/r/${name}`, listed: true, ready, human: 0,
  triage: { unlabeled: 1, "needs-triage": 0, "needs-info": 0, total: 1 }, drain: drain(done),
  view: view("finished", { done: done.map((n) => bundle(n)) }),
});
const open = (doc, path) => doc.querySelector(`tr.row[data-path="${path}"]`).click();
const card = { kind: "handed", job: "drain-a", repo: "/r/a", repo_name: "a", tickets: [5], reason: "r <b>", merge: "! gh pr merge 9", deploy: "! deploy x", cleanup: null, links: ["/h/seam.log"] };

test("sorting by Ready goes by number, either direction, with unread counts last", () => {
  const rows = [row("a", 2), row("b", 10), row("c", null)];
  assert.deepEqual(sortRows(rows, "ready", "asc").map((r) => r.name), ["c", "a", "b"]);
  assert.deepEqual(sortRows(rows, "ready", "desc").map((r) => r.name), ["b", "a", "c"]);
});

test("sorting by Done goes by count, not by text", () => {
  const rows = [row("a", 0, [1, 2, 3]), row("b", 0, [10]), row("c", 0, [])];
  assert.deepEqual(sortRows(rows, "done", "desc").map((r) => r.name), ["a", "b", "c"]);
});

test("the tab title carries the Needs-you count", () => {
  assert.equal(tabTitle({ needs_you: [card, card] }), "(2) drain board");
  assert.equal(tabTitle({ needs_you: [] }), "drain board");
});

test("a card shows its lines and file links, and escapes the reason", () => {
  const html = renderCard(card);
  assert.match(html, /gh pr merge 9/);
  assert.match(html, /! deploy x/);
  assert.match(html, /href="\/api\/file\?path=%2Fh%2Fseam\.log"/);
  assert.match(html, /r &lt;b&gt;/);
});

test("a URL in a card's reason is one link to the whole URL", () => {
  const html = renderCard({ ...card, reason: "see https://github.com/caneff/a/pull/9 now" });
  const hrefs = [...html.matchAll(/<a href="([^"]*)"/g)].map((m) => m[1]).filter((h) => !h.startsWith("/api/file"));
  assert.deepEqual(hrefs, ["https://github.com/caneff/a/pull/9"]);
  assert.doesNotMatch(html, />\/\/github\.com</);
});

test("punctuation after a URL in a reason is not part of its link", () => {
  const html = renderCard({ ...card, reason: "see https://github.com/caneff/a/pull/9." });
  assert.match(html, /<a href="https:\/\/github\.com\/caneff\/a\/pull\/9">[^<]*<\/a>\./);
});

test("a row without counts yet shows an ellipsis, not zero", () => {
  assert.match(renderRow({ ...row("a", null), human: null, triage: null }), /<td>…<\/td><td>…<\/td><td>…<\/td>/);
});

const page = () => new JSDOM(readFileSync(new URL("./page.html", import.meta.url), "utf8"), { url: "http://127.0.0.1:4790/" });
// A stub EventSource: `emit(state)` delivers an event, `drop()` is the browser giving up.
const streams = [];
class StubSource {
  constructor(url) { this.url = url; this.readyState = 1; streams.push(this); }
  close() { this.readyState = 2; }
  emit(state) { this.onmessage({ data: JSON.stringify(state) }); }
  drop() { this.readyState = 2; this.onerror(); }
}
const noFetch = async () => ({ json: async () => ({}) });
// Mount over a stub fetch (tickets) and a stub EventSource, then deliver `state` as the first event.
const start = (doc, state, tickets = {}, options = {}) => {
  const fetchFn = async (url) => ({ json: async () => tickets[new URL(url, "http://x").searchParams.get("number")] ?? { error: "gh could not read it" } });
  const mounted = mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {}, ...options });
  mounted.source.emit(state);
  return mounted;
};

test("mounted over page.html, an event renders rows, cards and the title, and a header click re-sorts", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  assert.equal(streams[0].url, "/api/events");
  streams[0].emit({ rows: [row("a", 1), row("b", 5)], needs_you: [card] });
  assert.equal(doc.title, "(1) drain board");
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 2);
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 1);
  const order = () => [...doc.querySelectorAll("#repos tbody tr")].map((tr) => tr.dataset.repo);
  const th = doc.querySelector('th[data-sort="ready"]');
  th.click();
  assert.deepEqual(order(), ["a", "b"]);
  th.click();
  assert.deepEqual(order(), ["b", "a"]);
});

test("a later event re-renders the newer state", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  streams[0].emit({ rows: [row("a", 1)], needs_you: [] });
  streams[0].emit({ rows: [row("a", 1), row("z", 0)], needs_you: [] });
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 2);
});

test("a dropped stream reconnects, and one the browser is still retrying is left alone", () => {
  streams.length = 0;
  const doc = page().window.document;
  const timers = [];
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: (f) => timers.push(f) });
  streams[0].readyState = 0;
  streams[0].onerror();
  assert.equal(timers.length, 0);
  streams[0].drop();
  assert.equal(timers.length, 1);
  timers[0]();
  assert.equal(streams.length, 2);
  streams[1].emit({ rows: [row("a", 1)], needs_you: [] });
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 1);
});

const running = (extra = {}, status = "running") => ({ ...row("a", 1), drain: { ...drain([], "running"), state: "running" }, view: view(status, extra) });

test("the expanded row's strip lights the step the drain is on, on one line, with the why-sentence", () => {
  const html = renderRow(running({ step: "seam", why: "Waiting on <seam>" }), true);
  assert.match(html, /<span class="step lit">seam<\/span>/);
  assert.equal((html.match(/class="step lit"/g) || []).length, 1);
  assert.match(html, /<div class="why">Waiting on &lt;seam&gt;<\/div>/);
  assert.match(html, /choose<\/span>.*build<\/span>.*checks<\/span>.*seam<\/span>.*live<\/span>.*merge<\/span>/);
});

test("deploy and cleanup light the merge step, and PR checks and live gate their short labels", () => {
  for (const step of ["merge", "deploy", "cleanup"]) assert.match(renderStrip(step), /<span class="step lit">merge<\/span>/);
  assert.match(renderStrip("PR checks"), /<span class="step lit">checks<\/span>/);
  assert.match(renderStrip("live gate"), /<span class="step lit">live<\/span>/);
});

test("a stalled strip is amber, and a row with no step has no strip", () => {
  assert.match(renderStrip("build", true), /class="strip stalled"/);
  assert.equal(renderStrip(null), "");
  assert.doesNotMatch(renderRow(row("a", 1), true), /class="strip/);
});

test("a collapsed row is one line: pill, step, in-flight ticket and title, ticking elapsed, done count", () => {
  const html = renderRow(running({ step: "build", bundle: { tickets: [5], title: "Fix <it>" }, started: 1000, done: [bundle(3)] }));
  assert.equal((html.match(/<tr/g) || []).length, 1);
  assert.match(html, /<span class="pill running">running<\/span>/);
  assert.match(html, /data-n="5"/);
  assert.match(html, /Fix &lt;it&gt;/);
  assert.match(html, /data-since="1000"/);
  assert.doesNotMatch(html, /strip|<button/);
});

test("the collapsed row's step is one word, the strip's short label", () => {
  const word = (step) => renderRow(running({ step })).match(/<span class="muted">([^<]*)<\/span><\/td><td class="flight"/)[1];
  assert.deepEqual(["PR checks", "live gate", "deploy", "cleanup", "seam"].map(word), ["checks", "live", "merge", "merge", "seam"]);
});

test("a click expands a row and a second click collapses it, with no request", () => {
  const doc = page().window.document;
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} }).source.emit({ rows: [running({ step: "seam", why: "w" })], needs_you: [] });
  assert.equal(doc.querySelectorAll("tr.detail").length, 0);
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 1);
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 0);
});

test("the expanded row lists done bundles one line each, PR linked, handed and deferred marked, no PR link without a PR", () => {
  const done = [bundle(2917, "merged", 2984), bundle(5, "handed", null), bundle(6, "deferred", 77)];
  const html = renderRow({ ...row("a", 1), view: view("finished", { done }) }, true);
  assert.match(html, /PR <a href="https:\/\/x\/pull\/2984">#2984<\/a> · .*#2917.* title 2917/);
  assert.match(html, /#5<\/span> title 5 <span class="muted">\(handed\)/);
  assert.doesNotMatch(html, /PR <a[^>]*>#null/);
  assert.match(html, /\(deferred\)/);
  assert.equal((html.match(/class="done"/g) || []).length, 3);
});

test("each status gets its own pill, and the expanded row shows start and last-line times", () => {
  for (const status of ["running", "stalled", "failed", "queued", "finished", "idle", "unknown"]) {
    assert.match(renderRow({ ...row("a", 1), view: view(status) }), new RegExp(`class="pill ${status}"`));
  }
  assert.match(renderRow(running({ started: 1000, last_line: 1100 }), true), /started .*last line /);
});

test("elapsed times tick locally", () => {
  const doc = page().window.document;
  let tick;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: (f) => (tick = f) }).source.emit({ rows: [running({ started: Date.now() / 1000 - 125 })], needs_you: [] });
  doc.querySelector("[data-since]").textContent = "stale";
  tick();
  assert.equal(doc.querySelector("[data-since]").textContent, "2m");
});

test("the Drain button posts the repo with the page token, and is absent while that drain is live", async () => {
  const dom = page();
  const doc = dom.window.document;
  doc.querySelector('meta[name="board-token"]').content = "tok";
  const live = row("b", 1);
  live.drain.state = "running";
  live.view = view("running");
  const posts = [];
  const fetchFn = async (url, init) => {
    posts.push({ headers: init.headers, body: JSON.parse(init.body) });
    return { text: async () => "job-run: already alive" };
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1), live], needs_you: [] });
  open(doc, "/r/a");
  open(doc, "/r/b");
  assert.equal(doc.querySelector('button[data-drain="/r/b"]'), null);
  assert.equal(doc.querySelectorAll("button[disabled]").length, 0);
  doc.querySelector('button[data-drain="/r/a"]').click();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(posts.length, 1);
  assert.equal(posts[0].headers["X-Board-Token"], "tok");
  assert.deepEqual(posts[0].body, { repo: "/r/a" });
  assert.equal(doc.querySelector("#action-message").textContent, "job-run: already alive");
});

test("the default order is live drains first, then most ready", () => {
  const live = { ...row("z", 0), drain: { ...drain([]), state: "running" } };
  const rows = [row("a", 2), row("b", 9), live, row("c", null)];
  assert.deepEqual(sortRows(rows, null).map((r) => r.name), ["z", "b", "a", "c"]);
});

test("a header click cycles ascending, descending, default", () => {
  let s = { key: null, direction: "asc" };
  s = nextSort(s, "ready");
  assert.deepEqual(s, { key: "ready", direction: "asc" });
  s = nextSort(s, "ready");
  assert.deepEqual(s, { key: "ready", direction: "desc" });
  assert.deepEqual(nextSort(s, "ready"), { key: null, direction: "asc" });
  assert.deepEqual(nextSort(s, "done"), { key: "done", direction: "asc" });
});

test("hide-quiet hides exactly the repos with nothing ready, to triage or recent", () => {
  const quiet = { ...row("q", 0), triage: { total: 0 }, drain: { ...drain([]), state: "idle" } };
  const noDrain = { ...quiet, name: "n", drain: null };
  const recent = { ...quiet, name: "r", drain: drain([]) };
  const ready = { ...quiet, name: "y", ready: 1 };
  const triage = { ...quiet, name: "t", triage: { total: 2 } };
  const unread = { ...quiet, name: "u", ready: null };
  assert.deepEqual(visibleRows([quiet, noDrain, recent, ready, triage, unread], true).map((r) => r.name), ["r", "y", "t", "u"]);
  assert.equal(visibleRows([quiet], false).length, 1);
  assert.equal(isQuiet(noDrain), true);
});

test("the toggle hides quiet repos and survives a reload through localStorage", async () => {
  const quiet = { ...row("q", 0), triage: { total: 0 }, drain: null };
  const state = { rows: [quiet, row("a", 1)], needs_you: [] };
  const dom = page();
  const doc = dom.window.document;
  start(doc, state);
  const toggle = doc.querySelector("#hide-quiet");
  toggle.checked = true;
  toggle.dispatchEvent(new dom.window.Event("change"));
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 1);
  const doc2 = page().window.document;
  start(doc2, state, {}, { storage: dom.window.localStorage });
  assert.equal(doc2.querySelector("#hide-quiet").checked, true);
  assert.equal(doc2.querySelectorAll("#repos tbody tr").length, 1);
});

test("a ticket's card shows its fields, and a failed lookup shows the error", () => {
  const html = renderTicket({ number: 7, title: "T <x>", state: "OPEN", labels: ["a", "b"], blocked_by: [3], excerpt: "body", last_comment: { author: "c", excerpt: "late" } });
  for (const want of ["T &lt;x&gt;", "OPEN", "a, b", "Blocked by #3", "body", "late"]) assert.match(html, new RegExp(want));
  assert.match(renderTicket({ error: "nope" }), /class="error">nope/);
});

test("hovering a ticket number fetches and shows it, and an error shows too", async () => {
  const dom = page();
  const doc = dom.window.document;
  const r = { ...row("a", 1), view: view("running", { bundle: { tickets: [7, 8], title: "t" } }) };
  start(doc, { rows: [r], needs_you: [] }, { 7: { number: 7, title: "Seven", state: "OPEN", labels: [], blocked_by: [], excerpt: "e", last_comment: null } });
  const hover = async (n) => {
    const el = doc.querySelector(`.ticket[data-n="${n}"]`);
    el.dispatchEvent(new dom.window.MouseEvent("mouseover", { bubbles: true }));
    await new Promise((res) => setTimeout(res, 10));
  };
  await hover(7);
  assert.match(doc.querySelector("#hovercard").textContent, /Seven/);
  await hover(8);
  assert.match(doc.querySelector("#hovercard").textContent, /gh could not read it/);
});

test("the Triage button and the repo-tab link post their repo with the page token", async () => {
  const dom = page();
  const doc = dom.window.document;
  doc.querySelector('meta[name="board-token"]').content = "tok";
  const posts = [];
  const fetchFn = async (url, init) => {
    posts.push({ url, token: init.headers["X-Board-Token"], body: JSON.parse(init.body) });
    return { text: async () => "done" };
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-triage="/r/a"]').click();
  await new Promise((r) => setTimeout(r, 0));
  doc.querySelector('a[data-focus="/r/a"]').click();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(posts, [
    { url: "/api/triage", token: "tok", body: { repo: "/r/a" } },
    { url: "/api/focus", token: "tok", body: { repo: "/r/a" } },
  ]);
});

test("Drain all posts with the token and says which repos started and which are queued", async () => {
  const dom = page();
  const doc = dom.window.document;
  doc.querySelector('meta[name="board-token"]').content = "tok";
  const posts = [];
  const fetchFn = async (url, init) => {
    if (url === "/api/drain-all") {
      posts.push(init.headers["X-Board-Token"]);
      return { text: async () => JSON.stringify({ started: ["/r/b"], queued: ["/r/a"], refused: [] }) };
    }
    throw new Error(`unexpected fetch ${url}: the stream, not a poll, carries state`);
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1), row("b", 5)], needs_you: [] });
  doc.querySelector("#drain-all").click();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(posts, ["tok"]);
  assert.equal(doc.querySelector("#action-message").textContent, "started b; queued a");
});

test("Drain all before the counts arrive says the counts are unread, not that nothing is ready", () => {
  const rows = [row("a", null), row("b", 0)];
  assert.equal(drainAllMessage({ started: [], queued: [], refused: [] }, rows), "ticket counts not read yet for a");
});

test("an unknown drain shows its own pill and no Drain button; Triage hides at count 0", () => {
  const maybe = { ...row("a", 1), view: view("unknown", { actions: { drain: false, triage: false } }) };
  const html = renderRow(maybe, true);
  assert.match(html, /class="pill unknown"/);
  assert.doesNotMatch(html, /<button/);
});

test("a queued repo shows its place, and an empty result says nothing to drain", () => {
  assert.match(renderRow({ ...row("a", 1), queued: 2, view: view("queued") }), /queued<\/span> <span class="muted">\(2\)/);
  assert.doesNotMatch(renderRow({ ...row("a", 1), queued: null }), /\(\d\)/);
  assert.equal(drainAllMessage({ started: [], queued: [], refused: [] }), "nothing to drain");
});

test("the state embedded in the page renders at mount, before any event or fetch", () => {
  streams.length = 0;
  const doc = page().window.document;
  doc.querySelector("#first-state").textContent = JSON.stringify({ rows: [row("a", 1)], needs_you: [card] });
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {} });
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 1);
  assert.equal(doc.title, "(1) drain board");
});

test("only the rows on saved counts are greyed, and the note names the oldest", () => {
  assert.equal(countsAgeNote(null, 1000), "");
  assert.equal(countsAgeNote(1000 - 600, 1000), "counts from 10 min ago");
  assert.equal(countsAgeNote(1000 - 7200, 1000), "counts from 2 h ago");
  streams.length = 0;
  const doc = page().window.document;
  const saved = Date.now() / 1000 - 300;
  const rows = [{ ...row("a", 1), counts_saved_at: saved }, { ...row("b", 2), counts_saved_at: null }];
  doc.querySelector("#first-state").textContent = JSON.stringify({ rows, needs_you: [] });
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {} });
  assert.equal(doc.querySelector("#counts-age").textContent, "counts from 5 min ago");
  const greyed = () => [...doc.querySelectorAll("#repos tbody tr.saved-counts")].map((tr) => tr.dataset.repo);
  assert.deepEqual(greyed(), ["a"]);
  streams[0].onmessage({ data: JSON.stringify({ rows: rows.map((r) => ({ ...r, counts_saved_at: null })), needs_you: [] }) });
  assert.equal(doc.querySelector("#counts-age").textContent, "");
  assert.deepEqual(greyed(), []);
});

test("an expanded row on saved counts greys only the collapsed row's count cells", () => {
  const doc = page().window.document;
  const rows = [{ ...row("a", 1), counts_saved_at: Date.now() / 1000 - 60 }];
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} }).source.emit({ rows, needs_you: [] });
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 1);
  assert.deepEqual([...doc.querySelectorAll("tr.saved-counts")].map((tr) => tr.className), ["row open saved-counts"]);
  assert.equal(doc.querySelector("tr.detail").classList.contains("saved-counts"), false);
});

const tick = () => new Promise((r) => setTimeout(r, 0));
const order = (doc) => [...doc.querySelectorAll("#repos tbody tr.row")].map((tr) => tr.dataset.repo);
const pillOf = (doc, path) => doc.querySelector(`tr.row[data-path="${path}"] td:nth-child(5)`).textContent.trim();

test("a Drain press shows 'starting…' before the request resolves, and a refusal reverts it and shows the reason", async () => {
  const doc = page().window.document;
  let answer;
  const fetchFn = () => new Promise((resolve) => (answer = resolve));
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-drain="/r/a"]').click();
  assert.match(pillOf(doc, "/r/a"), /starting…/);
  assert.equal(doc.querySelector('button[data-drain="/r/a"]'), null, "no second press while pending");
  answer({ ok: false, text: async () => "memory is short" });
  await tick();
  assert.match(pillOf(doc, "/r/a"), /finished/);
  assert.ok(doc.querySelector('button[data-drain="/r/a"]'));
  assert.equal(doc.querySelector("#action-message").textContent, "memory is short");
});

test("a network error counts as a refusal", async () => {
  const doc = page().window.document;
  mount(doc, async () => { throw new Error("down"); }, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  assert.match(pillOf(doc, "/r/a"), /finished/);
  assert.equal(doc.querySelector("#action-message").textContent, "could not reach the board");
});

test("an accepted Drain stays 'starting…' until the state shows it running, and gives up after the time limit", async () => {
  const doc = page().window.document;
  const timers = [];
  const m = mount(doc, async () => ({ ok: true, text: async () => "started a" }), { EventSourceCtor: StubSource, setTimer: (f) => timers.push(f) });
  m.source.emit({ rows: [row("a", 1), row("b", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  assert.match(pillOf(doc, "/r/a"), /starting…/);
  m.source.emit({ rows: [row("a", 1), row("b", 1)], needs_you: [] });
  assert.match(pillOf(doc, "/r/a"), /starting…/, "an update that does not show the drain keeps it");
  m.source.emit({ rows: [running({}, "running"), row("b", 1)], needs_you: [] });
  assert.match(pillOf(doc, "/r/a"), /running/);
  // a second press that never shows up times out
  m.source.emit({ rows: [row("a", 1), row("b", 1)], needs_you: [] });
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  timers.at(-1)();
  assert.match(pillOf(doc, "/r/a"), /finished/);
  assert.match(doc.querySelector("#action-message").textContent, /no drain showed up/);
});

test("Drain all and Triage all say 'starting…' at once, and a refusal shows its reason", async () => {
  const doc = page().window.document;
  let answer;
  mount(doc, () => new Promise((resolve) => (answer = resolve)), { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ rows: [row("a", 1)], needs_you: [] });
  doc.querySelector("#drain-all").click();
  assert.match(doc.querySelector("#action-message").textContent, /starting/);
  answer({ ok: false, text: async () => "no" });
  await tick();
  assert.equal(doc.querySelector("#action-message").textContent, "no");
  doc.querySelector("#triage-all").click();
  assert.match(doc.querySelector("#action-message").textContent, /starting/);
});

test("an update keeps row order and expansion, flashes only the changed row, and issues no request", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  m.source.emit({ rows: [row("a", 1), row("b", 5), row("c", 3)], needs_you: [] });
  assert.deepEqual(order(doc), ["b", "c", "a"]);
  assert.equal(doc.querySelectorAll("tr.flash").length, 0, "first paint does not flash");
  open(doc, "/r/c");
  const before = doc.querySelector('tr.row[data-path="/r/b"]');
  m.source.emit({ rows: [row("a", 9), row("b", 5), row("c", 3), row("d", 2)], needs_you: [] });
  assert.deepEqual(order(doc), ["b", "c", "a", "d"], "a changed count does not re-sort; a new repo goes last");
  assert.ok(doc.querySelector('tr.detail[data-detail="/r/c"]'), "expanded stays expanded");
  assert.deepEqual([...doc.querySelectorAll("tr.flash")].map((tr) => tr.dataset.repo), ["a"]);
  assert.equal(doc.querySelector('tr.row[data-path="/r/b"]'), before, "an unchanged row is the same node");
  m.source.emit({ rows: [row("a", 9), row("c", 3), row("d", 2)], needs_you: [] });
  assert.deepEqual(order(doc), ["c", "a", "d"]);
  assert.equal(doc.querySelectorAll("tr.flash").length, 0, "no change, no flash");
});

test("a header click re-sorts, the elapsed ticker does not flash, and sort, filter and expand issue no request", () => {
  const doc = page().window.document;
  let tickFn;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: (f) => (tickFn = f) });
  const started = Math.floor(Date.now() / 1000) - 5;
  m.source.emit({ rows: [running({ started }), row("b", 5)], needs_you: [] });
  tickFn();
  m.source.emit({ rows: [running({ started }), row("b", 5)], needs_you: [] });
  assert.equal(doc.querySelectorAll("tr.flash").length, 0);
  doc.querySelector('th[data-sort="name"]').click();
  open(doc, "/r/a");
  doc.querySelector("#hide-quiet").click();
  assert.deepEqual(order(doc), ["a", "b"]);
});
