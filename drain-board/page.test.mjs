// The drain board's page: page.mjs's pure functions, and jsdom over the real page.html
// with a stub fetch.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { JSDOM } from "jsdom";
import { mount, renderCard, renderRow, sortRows, tabTitle } from "./page.mjs";

const drain = (done, label = "finished") => ({ job: "j", state: "finished", label, bundle: null, done, last_ran_days: 1 });
const row = (name, ready, done = []) => ({
  name, path: `/r/${name}`, listed: true, ready, human: 0,
  triage: { unlabeled: 1, "needs-triage": 0, "needs-info": 0, total: 1 }, drain: drain(done),
});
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

test("a row without counts yet shows an ellipsis, not zero", () => {
  assert.match(renderRow({ ...row("a", null), human: null, triage: null }), /<td>…<\/td><td>…<\/td><td>…<\/td>/);
});

const page = () => new JSDOM(readFileSync(new URL("./page.html", import.meta.url), "utf8"));
// A stub EventSource: `emit(state)` delivers an event, `drop()` is the browser giving up.
const streams = [];
class StubSource {
  constructor(url) { this.url = url; this.readyState = 1; streams.push(this); }
  close() { this.readyState = 2; }
  emit(state) { this.onmessage({ data: JSON.stringify(state) }); }
  drop() { this.readyState = 2; this.onerror(); }
}

test("mounted over page.html, an event renders rows, cards and the title, and a header click re-sorts", () => {
  streams.length = 0;
  const doc = page().window.document;
  mount(doc, StubSource, { setTimer: () => {} });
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
  mount(doc, StubSource, { setTimer: () => {} });
  streams[0].emit({ rows: [row("a", 1)], needs_you: [] });
  streams[0].emit({ rows: [row("a", 1), row("z", 0)], needs_you: [] });
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 2);
});

test("a dropped stream reconnects, and one the browser is still retrying is left alone", () => {
  streams.length = 0;
  const doc = page().window.document;
  const timers = [];
  mount(doc, StubSource, { setTimer: (f) => timers.push(f) });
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
