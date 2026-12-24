// The drain board's page, updates and presses: filters, the idle footer, rows patched in place, pending words.
import assert from "node:assert/strict";
import test from "node:test";
import { mount } from "./page.mjs";
import { renderIdle, tableRows } from "./render.mjs";
import { BUSY_SUMMARY, EMPTY_SUMMARY, StubSource, card, open, order, page, pillOf, row, running, start, tick, view } from "./fixtures.mjs";

test("a click on a summary count filters the table to those rows without a request, and a second click clears it", () => {
  const doc = page().window.document;
  const rows = [
    { ...row("a", 1), view: view("running", { rank: 1 }) }, { ...row("b", 1), view: view("queued", { rank: 2 }) },
    { ...row("c", 1), view: view("running", { rank: 1 }) }, { ...row("d", 0), view: view("idle", { idle: true }) },
  ];
  let requests = 0;
  const mounted = mount(doc, async () => { requests++; return { json: async () => ({}) }; }, { EventSourceCtor: StubSource, setTimer: () => {} });
  mounted.source.emit({ summary: BUSY_SUMMARY, rows, needs_you: [] });
  const names = () => [...doc.querySelectorAll("#repos tbody tr[data-repo]")].map((tr) => tr.dataset.repo);
  assert.deepEqual(names(), ["a", "c", "b"]);
  doc.querySelector('#summary a[data-filter="running"]').click();
  assert.deepEqual(names(), ["a", "c"]);
  assert.equal(doc.querySelector("#idle-footer").textContent, "");
  doc.querySelector('#summary a[data-filter="running"]').click();
  assert.deepEqual(names(), ["a", "c", "b"]);
  assert.equal(requests, 0);
});

test("idle repos render only in the folded footer line, which expands, and the checkbox is gone", () => {
  const doc = page().window.document;
  const idle = (n) => ({ ...row(n, 0), view: view("idle", { idle: true }) });
  start(doc, { summary: EMPTY_SUMMARY, rows: [row("a", 1), idle("x"), idle("y")], needs_you: [] });
  assert.equal(doc.querySelector("#hide-quiet"), null);
  assert.deepEqual([...doc.querySelectorAll("#repos tbody tr")].map((tr) => tr.dataset.repo), ["a"]);
  assert.equal(doc.querySelector("#idle summary").textContent, "2 idle: x, y");
  assert.equal(doc.querySelector("#idle").open, false);
  assert.equal(renderIdle([row("a", 1)]), "");
  assert.deepEqual(tableRows([idle("x"), row("a", 1)], null).map((r) => r.name), ["a"]);
});

test("the toolbar has Drain all and Triage all, and Next triage names the next repo only while a queue is open", () => {
  const doc = page().window.document;
  const mounted = start(doc, { summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
  const next = doc.querySelector("#triage-next");
  assert.equal(next.hidden, true);
  assert.deepEqual([...doc.querySelectorAll("#toolbar button")].map((b) => b.id), ["drain-all", "triage-all", "triage-next"]);
  mounted.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [], triage_queue: { current: { name: "a", total: 2 }, pending: [{ name: "beta", total: 3 }], message: null } });
  assert.equal(next.hidden, false);
  assert.equal(next.textContent, "Next triage: beta");
});

test("each count header carries its one-line tooltip", () => {
  const doc = page().window.document;
  assert.match(doc.querySelector('th[data-sort="human"]').title, /^For you: ready-for-human, yours to build or check$/);
  assert.match(doc.querySelector('th[data-sort="ready"]').title, /^Ready: ready-for-agent/);
  assert.match(doc.querySelector('th[data-sort="triage"]').title, /^Triage: /);
});

test("a mounted card shows its real age, not its position in the list", () => {
  const doc = page().window.document;
  start(doc, { summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [card, { ...card, at: Date.now() / 1000 - 7200 }, { ...card, at: Date.now() / 1000 - 7200 }] });
  assert.match(doc.querySelectorAll("#needs-you .card")[2].textContent, /2h 00m/);
});


test("a Drain press shows 'starting…' before the request resolves, and a refusal reverts it and shows the reason", async () => {
  const doc = page().window.document;
  let answer;
  const fetchFn = () => new Promise((resolve) => (answer = resolve));
  mount(doc, fetchFn, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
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
  mount(doc, async () => { throw new Error("down"); }, { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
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
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 1)], needs_you: [] });
  open(doc, "/r/a");
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  assert.match(pillOf(doc, "/r/a"), /starting…/);
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 1)], needs_you: [] });
  assert.match(pillOf(doc, "/r/a"), /starting…/, "an update that does not show the drain keeps it");
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [running({}, "running"), row("b", 1)], needs_you: [] });
  assert.match(pillOf(doc, "/r/a"), /running/);
  timers.at(-1)();
  assert.equal(doc.querySelector("#action-message").textContent, "started a", "a press the state answered says nothing when its time is up");
  // a second press that never shows up times out
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 1)], needs_you: [] });
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  timers.at(-1)();
  assert.match(pillOf(doc, "/r/a"), /finished/);
  assert.match(doc.querySelector("#action-message").textContent, /no drain showed up/);
});

test("Drain all and Triage all say 'starting…' at once, and a refusal shows its reason", async () => {
  const doc = page().window.document;
  let answer;
  mount(doc, () => new Promise((resolve) => (answer = resolve)), { EventSourceCtor: StubSource, setTimer: () => {} }).source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1)], needs_you: [] });
  doc.querySelector("#drain-all").click();
  assert.match(doc.querySelector("#action-message").textContent, /starting/);
  answer({ ok: false, text: async () => "no" });
  await tick();
  assert.equal(doc.querySelector("#action-message").textContent, "no");
  doc.querySelector("#triage-all").click();
  assert.match(doc.querySelector("#action-message").textContent, /starting/);
});

test("a new cores figure fills #cores, leaves #memory as it was, and a redraw keeps an expanded row open", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  const summary = (cores) => ({ ...BUSY_SUMMARY, cores });
  m.source.emit({ summary: summary(null), rows: [row("a", 1)], needs_you: [] });
  assert.equal(doc.querySelector("#cores").textContent, "cores ?");
  open(doc, "/r/a");
  const memory = doc.querySelector("#memory").innerHTML;
  m.source.emit({ summary: summary({ used: 13.7, total: 32 }), rows: [row("a", 1)], needs_you: [] });
  assert.equal(doc.querySelector("#cores").textContent, "cores 13.7 / 32");
  assert.equal(doc.querySelector("#memory").innerHTML, memory);
  assert.ok(doc.querySelector('tr.detail[data-detail="/r/a"]'), "expanded stays expanded");
});

test("an update keeps row order and expansion, flashes only the changed row, and issues no request", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 1), row("b", 5), row("c", 3)], needs_you: [] });
  assert.deepEqual(order(doc), ["b", "c", "a"]);
  assert.equal(doc.querySelectorAll("tr.flash").length, 0, "first paint does not flash");
  open(doc, "/r/c");
  const before = doc.querySelector('tr.row[data-path="/r/b"]');
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 9), row("b", 5), row("c", 3), row("d", 2)], needs_you: [] });
  assert.deepEqual(order(doc), ["b", "c", "a", "d"], "a changed count does not re-sort; a new repo goes last");
  assert.ok(doc.querySelector('tr.detail[data-detail="/r/c"]'), "expanded stays expanded");
  assert.deepEqual([...doc.querySelectorAll("tr.flash")].map((tr) => tr.dataset.repo), ["a"]);
  assert.equal(doc.querySelector('tr.row[data-path="/r/b"]'), before, "an unchanged row is the same node");
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [row("a", 9), row("c", 3), row("d", 2)], needs_you: [] });
  assert.deepEqual(order(doc), ["c", "a", "d"]);
  assert.equal(doc.querySelectorAll("tr.flash").length, 0, "no change, no flash");
});

test("a header click re-sorts, the elapsed ticker does not flash, and sort, filter and expand issue no request", (t) => {
  const doc = page().window.document;
  let tickFn;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: (f) => (tickFn = f) });
  const now = Date.now();
  t.after(() => (Date.now = real));
  const real = Date.now;
  Date.now = () => now;
  const started = Math.floor(now / 1000) - 5;
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [running({ started }), row("b", 5)], needs_you: [] });
  const node = doc.querySelector('tr.row[data-path="/r/a"]');
  Date.now = () => now + 65_000;
  tickFn();
  m.source.emit({ summary: EMPTY_SUMMARY, rows: [running({ started }), row("b", 5)], needs_you: [] });
  assert.equal(doc.querySelectorAll("tr.flash").length, 0);
  assert.equal(doc.querySelector('tr.row[data-path="/r/a"]'), node, "a row that differs only by the clock is not replaced");
  doc.querySelector('th[data-sort="name"]').click();
  open(doc, "/r/a");
  doc.querySelector('#summary a[data-filter="running"]').click();
  assert.deepEqual(order(doc), ["a"]);
});
