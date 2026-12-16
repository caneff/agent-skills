// The drain board's page: page.mjs's pure functions, and jsdom over the real page.html
// with a stub fetch.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { JSDOM } from "jsdom";
import { mount, renderCard, renderRow, renderStrip, sortRows, tabTitle } from "./page.mjs";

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
const stub = (state) => async (url) => {
  assert.equal(url, "/api/state");
  return { json: async () => state };
};

test("mounted over page.html, a state renders rows, cards and the title, and a header click re-sorts", async () => {
  const dom = page();
  const doc = dom.window.document;
  await mount(doc, stub({ rows: [row("a", 1), row("b", 5)], needs_you: [card] }), { setTimer: () => {} });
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

test("a poll renders the newer state", async () => {
  const dom = page();
  const doc = dom.window.document;
  let state = { rows: [row("a", 1)], needs_you: [] };
  let tick;
  await mount(doc, async () => ({ json: async () => state }), { setTimer: (f) => (tick = f) });
  state = { rows: [row("a", 1), row("z", 0)], needs_you: [] };
  await tick();
  assert.equal(doc.querySelectorAll("#repos tbody tr").length, 2);
});

const waiting = (step, stalled = false) => ({ step, sentence: `Waiting on <${step}>`, until: null, stalled });
const running = (wait) => ({ ...row("a", 1), drain: { ...drain([], "running"), state: "running", wait } });

test("the strip lights the step the drain is on and shows the sentence under it", () => {
  const html = renderRow(running(waiting("seam")));
  assert.match(html, /<span class="step lit">seam<\/span>/);
  assert.equal((html.match(/class="step lit"/g) || []).length, 1);
  assert.match(html, /<div class="why">Waiting on &lt;seam&gt;<\/div>/);
  assert.doesNotMatch(html, /stalled/);
});

test("deploy and cleanup light the merge + deploy step", () => {
  for (const step of ["merge", "deploy", "cleanup"]) {
    assert.match(renderStrip(waiting(step)), /<span class="step lit">merge \+ deploy<\/span>/);
  }
});

test("a stalled wait turns the strip amber and a drain with no wait shows no strip", () => {
  assert.match(renderStrip(waiting("build", true)), /class="strip stalled"/);
  assert.equal(renderStrip(null), "");
  assert.doesNotMatch(renderRow(row("a", 1)), /strip/);
});
