// The drain board's page: jsdom over the real page.html with a stub fetch and EventSource.
import assert from "node:assert/strict";
import test from "node:test";
import { mount } from "./page.mjs";
import { countsAgeNote, renderRow } from "./render.mjs";
import { EMPTY_SUMMARY, StubSource, bundle, card, noFetch, open, order, page, row, running, start, streams, tick, view } from "./fixtures.mjs";

test("a row without counts yet shows an ellipsis, not zero", () => {
  assert.match(renderRow({ ...row("a", null), human: null, triage: null }), /<td class="n">…<\/td><td class="n">…<\/td><td class="n">…<\/td>/);
});

test("mounted over page.html, an event renders rows, cards and the title, and a header click re-sorts", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  assert.equal(streams[0].url, "/api/events");
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 5)], needs_you: [card] });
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

test("an event shows the Drain all rate-limit hold in the toolbar and clears it", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [], drain_hold: "GitHub rate limit until 03:00:00Z" });
  assert.equal(doc.querySelector("#drain-hold").textContent, "GitHub rate limit until 03:00:00Z");
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [], drain_hold: null });
  assert.equal(doc.querySelector("#drain-hold").textContent, "");
});

test("a later event re-renders the newer state", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("z", 0)], needs_you: [] });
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
  streams[1].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 1);
});


test("a click expands a row and a second click collapses it, with no request", () => {
  const doc = page().window.document;
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [running({ step: "seam", why: "w" })], needs_you: [] });
  assert.equal(doc.querySelectorAll("tr.detail").length, 0);
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 1);
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 0);
});

test("elapsed times tick locally", () => {
  const doc = page().window.document;
  let tick;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: (f) => (tick = f) }).source.emit({ summary: EMPTY_SUMMARY, rows: [running({ started: Date.now() / 1000 - 125 })], needs_you: [] });
  doc.querySelector("[data-since]").textContent = "stale";
  tick();
  assert.equal(doc.querySelector("[data-since]").textContent, "2m");
});

test("the Drain button posts the repo with the page token, and is absent while that drain is live", async () => {
  const dom = page();
  const doc = dom.window.document;
  doc.querySelector('meta[name="board-token"]').content = "tok";
  const live = { ...running(), name: "b", path: "/r/b" };
  const posts = [];
  const fetchFn = async (url, init) => {
    posts.push({ headers: init.headers, body: JSON.parse(init.body) });
    return { ok: true, text: async () => "job-run: already alive" };
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), live], needs_you: [] });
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

test("hovering a ticket number fetches and shows it, and an error shows too", async () => {
  const dom = page();
  const doc = dom.window.document;
  const r = { ...row("a", 1), view: view("running", { bundle: { tickets: [7, 8], title: "t" } }) };
  start(doc, { summary: EMPTY_SUMMARY, rows: [r], needs_you: [] }, { 7: { number: 7, title: "Seven", state: "OPEN", labels: [], blocked_by: [], excerpt: "e", last_comment: null } });
  const hover = async (n) => {
    const el = doc.querySelector(`.ticket[data-n="${n}"]`);
    el.dispatchEvent(new dom.window.MouseEvent("mouseover", { bubbles: true }));
    await new Promise((res) => setTimeout(res, 10));
  };
  await hover(7);
  assert.match(doc.querySelector("#hovercard").textContent, /Seven/);
  await hover(8);
  assert.match(doc.querySelector("#hovercard").textContent, /gh could not read it/);
  doc.querySelector('.ticket[data-n="8"]').dispatchEvent(new dom.window.MouseEvent("mouseout", { bubbles: true }));
  assert.equal(doc.querySelector("#hovercard").hidden, true);
});

test("the Triage button and the repo-tab link post their repo with the page token", async () => {
  const dom = page();
  const doc = dom.window.document;
  doc.querySelector('meta[name="board-token"]').content = "tok";
  const posts = [];
  const fetchFn = async (url, init) => {
    posts.push({ url, token: init.headers["X-Board-Token"], body: JSON.parse(init.body) });
    return { ok: true, text: async () => "done" };
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-triage="/r/a"]').click();
  await new Promise((r) => setTimeout(r, 0));
  doc.querySelector("#action-message").textContent = "before";
  doc.querySelector('a[data-focus="/r/a"]').click();
  assert.equal(doc.querySelector("#action-message").textContent, "before", "opening a tab starts nothing");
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
      return { ok: true, text: async () => JSON.stringify({ started: ["/r/b"], queued: ["/r/a"], refused: [] }) };
    }
    throw new Error(`unexpected fetch ${url}: the stream, not a poll, carries state`);
  };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 5)], needs_you: [] });
  doc.querySelector("#drain-all").click();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(posts, ["tok"]);
  assert.equal(doc.querySelector("#action-message").textContent, "started b; queued a");
});

test("the state embedded in the page renders at mount, before any event or fetch", () => {
  streams.length = 0;
  const doc = page().window.document;
  doc.querySelector("#first-state").textContent = JSON.stringify({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [card] });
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
  doc.querySelector("#first-state").textContent = JSON.stringify({ summary: EMPTY_SUMMARY, rows, needs_you: [] });
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {} });
  assert.equal(doc.querySelector("#counts-age").textContent, "counts from 5 min ago");
  const greyed = () => [...doc.querySelectorAll("#repos tbody tr.saved-counts")].map((tr) => tr.dataset.repo);
  assert.deepEqual(greyed(), ["a"]);
  streams[0].onmessage({ data: JSON.stringify({ summary: EMPTY_SUMMARY, rows: rows.map((r) => ({ ...r, counts_saved_at: null })), needs_you: [] }) });
  assert.equal(doc.querySelector("#counts-age").textContent, "");
  assert.deepEqual(greyed(), []);
});

test("an expanded row on saved counts greys only the collapsed row's count cells", () => {
  const doc = page().window.document;
  const rows = [{ ...row("a", 1), counts_saved_at: Date.now() / 1000 - 60 }];
  mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows, needs_you: [] });
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("tr.detail").length, 1);
  assert.deepEqual([...doc.querySelectorAll("tr.saved-counts")].map((tr) => tr.className), ["row quiet open saved-counts"]);
  assert.equal(doc.querySelector("tr.detail").classList.contains("saved-counts"), false);
});

test("Dismiss and Clear all post to the board at once, each with the page's token", async () => {
  const calls = [];
  const fetchFn = async (url, init) => {
    calls.push({ url, token: init.headers["X-Board-Token"], body: JSON.parse(init.body) });
    return { ok: true, text: async () => "dismissed" };
  };
  const doc = page().window.document;
  const m = mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  const second = { ...card, key: "k2" };
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1" }, second] });
  doc.querySelector('button[data-dismiss="k1"]').click();
  await tick();
  assert.equal(calls[0].url, "/api/dismiss");
  assert.deepEqual(calls[0].body.key, "k1");
  assert.equal(typeof calls[0].token, "string");
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 1);
  doc.querySelector("#clear-all").click();
  await tick();
  assert.equal(calls[1].url, "/api/dismiss-all");
  assert.deepEqual(calls[1].body.keys, ["k2"]);
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 0);
});

test("a refused dismissal leaves the card and says why", async () => {
  const fetchFn = async () => ({ ok: false, text: async () => "no such card" });
  const doc = page().window.document;
  const m = mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1" }] });
  doc.querySelector('button[data-dismiss="k1"]').click();
  await tick();
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 1);
  assert.equal(doc.querySelector("#action-message").textContent, "no such card");
});

test("a Copy button copies its line exactly, and the card prints no command text", async () => {
  const doc = page().window.document;
  const line = `! gh pr merge 9 --repo o/a "x" && echo 'y' <z>`;
  const copied = [];
  const m = mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {}, writeClipboard: async (t) => copied.push(t) });
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k", merge: line, cleanup: "! merge-cleanup a" }] });
  assert.equal(doc.querySelector("#needs-you").textContent.includes("! "), false);
  doc.querySelector('button[data-copy="merge"]').click();
  doc.querySelector('button[data-copy="cleanup"]').click();
  await tick();
  assert.deepEqual(copied, [line, "! merge-cleanup a"]);
});

test("the quiet separator sits before the trailing quiet rows, and rows keep their places around it", () => {
  const doc = page().window.document;
  const m = mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  const live = { ...running(), name: "l", path: "/r/l" };
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [live, row("q", 1)], needs_you: [] });
  const kinds = () => [...doc.querySelectorAll("#repos tbody tr")].map((tr) => (tr.classList.contains("sep") ? "sep" : tr.dataset.repo));
  assert.deepEqual(kinds(), ["l", "sep", "q"]);
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [live, row("q", 1)], needs_you: [] });
  assert.deepEqual(kinds(), ["l", "sep", "q"]);
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("q", 1)], needs_you: [] });
  assert.deepEqual(kinds(), ["q"], "no separator with nothing live above it");
});

test("a page with no board token shows no action control, on the first state and after an update", async () => {
  streams.length = 0;
  const doc = page().window.document;
  doc.querySelector('meta[name="board-token"]').content = "";
  doc.querySelector('meta[name="view-token"]').content = "";
  const posts = [];
  mount(doc, async (url) => { posts.push(url); return { ok: true, text: async () => "" }; }, { EventSourceCtor: StubSource, setTimer: () => {} });
  // Every button but Copy is an action, and Clear all is one too.
  const actions = () => doc.querySelectorAll("button:not([data-copy]), #clear-all").length;
  const state = { summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1" }], triage_queue: { running: null, pending: [{ name: "b" }] } };
  streams[0].emit(state);
  open(doc, "/r/a");
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 1);
  assert.ok(doc.querySelectorAll("button[data-copy]").length > 0); // Copy is not an action on the board
  assert.ok(doc.querySelector("tr.detail")); // the expanded row is where Drain and Triage were
  assert.equal(actions(), 0);
  streams[0].emit({ ...state, rows: [row("a", 2)] });
  assert.ok(doc.querySelector("tr.detail"), "the row is still open after the update");
  assert.equal(actions(), 0);
  doc.querySelector('a[data-focus="/r/a"]').click();
  await tick();
  assert.deepEqual(posts, [], "a tab link sends nothing from a view-only page");
});

test("a view-host page with a view token keeps only Clear all, and posts it with that token alone", async () => {
  streams.length = 0;
  const doc = page().window.document;
  doc.querySelector('meta[name="board-token"]').content = "";
  doc.querySelector('meta[name="view-token"]').content = "vtok";
  const calls = [];
  const fetchFn = async (url, init) => { calls.push({ url, headers: init.headers, body: JSON.parse(init.body) }); return { ok: true, text: async () => "dismissed 2" }; };
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} });
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1" }, { ...card, key: "k2" }] });
  assert.equal(doc.querySelectorAll("button:not([data-copy])").length, 1);
  assert.ok(doc.querySelector("#clear-all"));
  doc.querySelector("#clear-all").click();
  await tick();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/dismiss-all");
  assert.equal(calls[0].headers["X-View-Token"], "vtok");
  assert.equal(calls[0].headers["X-Board-Token"], undefined);
  assert.deepEqual(calls[0].body.keys, ["k1", "k2"]);
  assert.equal(doc.querySelectorAll("#needs-you .card").length, 0);
});

test("tapping a Needs-you card opens it, tapping again closes it, an update keeps it open, and links and buttons stay themselves", async () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {}, writeClipboard: async () => {} });
  const state = { summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1", pr: { number: 9, url: "https://x/pull/9" } }, { ...card, key: "k2" }] };
  streams[0].emit(state);
  const opened = () => [...doc.querySelectorAll("#needs-you .card.open")].map((c) => c.querySelector("[data-dismiss]").dataset.dismiss);
  doc.querySelector("#needs-you .card .reason").click();
  assert.deepEqual(opened(), ["k1"]);
  streams[0].emit({ ...state, rows: [row("a", 2)] });
  assert.deepEqual(opened(), ["k1"], "an update does not close an opened card");
  doc.querySelector('#needs-you .card a.pr').addEventListener("click", (e) => e.preventDefault());
  doc.querySelector("#needs-you .card a.pr").click();
  doc.querySelector('button[data-copy="merge"]').click();
  assert.deepEqual(opened(), ["k1"], "a link or button does not toggle the card");
  doc.querySelector("#needs-you .card .reason").click();
  assert.deepEqual(opened(), []);
});

test("a tap that ends a text selection does not toggle the card", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, noFetch, { EventSourceCtor: StubSource, setTimer: () => {} });
  streams[0].emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [{ ...card, key: "k1" }] });
  const reason = doc.querySelector("#needs-you .card .reason");
  doc.defaultView.getSelection().selectAllChildren(reason);
  reason.click();
  assert.equal(doc.querySelectorAll("#needs-you .card.open").length, 0);
  doc.defaultView.getSelection().removeAllRanges();
  reason.click();
  assert.equal(doc.querySelectorAll("#needs-you .card.open").length, 1);
});
