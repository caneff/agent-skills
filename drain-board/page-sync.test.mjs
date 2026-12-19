// The drain board's page across updates: the idle footer, the filter and a press's pending word.
import assert from "node:assert/strict";
import test from "node:test";
import { mount } from "./page.mjs";
import { SUMMARY, StubSource, open, order, page, pillOf, row, tick, view } from "./fixtures.mjs";

const as = (r, status, extra = {}) => ({ ...r, view: view(status, extra) });
const idle = (n) => as(row(n, 0), "idle", { idle: true });
const emit = (m, rows) => m.source.emit({ summary: SUMMARY, rows, needs_you: [] });

test("a row moving between the table and the idle footer leaves the other rows where they are", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  emit(m, [row("a", 9), row("b", 5), row("c", 3), idle("d")]);
  assert.deepEqual(order(doc), ["a", "b", "c"]);
  emit(m, [row("a", 9), idle("b"), row("c", 3), idle("d")]);
  assert.deepEqual(order(doc), ["a", "c"]);
  assert.equal(doc.querySelector("#idle summary").textContent, "2 idle: b, d");
  emit(m, [row("a", 9), row("b", 5), row("c", 3), idle("d")]);
  assert.deepEqual(order(doc), ["a", "b", "c"]);
});

test("an expanded idle footer stays expanded across updates, and its node is not replaced when nothing changed", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  emit(m, [row("a", 1), idle("x"), idle("y")]);
  doc.querySelector("#idle summary").click();
  const node = doc.querySelector("#idle");
  emit(m, [row("a", 2), idle("x"), idle("y")]);
  assert.equal(doc.querySelector("#idle"), node);
  emit(m, [row("a", 2), idle("x"), idle("y"), idle("z")]);
  assert.equal(doc.querySelector("#idle").hasAttribute("open"), true);
  assert.equal(doc.querySelector("#idle summary").textContent, "3 idle: x, y, z");
});

test("a filter click hides rows without re-sorting, and an update applies the filter to a row's new status", () => {
  const doc = page().window.document;
  const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  const live = (n, ready, status = "running") => as(row(n, ready), status, { rank: status === "running" ? 1 : 3 });
  emit(m, [live("a", 1), live("b", 9, "queued"), live("c", 5)]);
  assert.deepEqual(order(doc), ["c", "a", "b"]);
  doc.querySelector('#summary a[data-filter="running"]').click();
  assert.deepEqual(order(doc), ["c", "a"]);
  emit(m, [live("a", 1, "finished"), live("b", 9, "running"), live("c", 5)]);
  assert.deepEqual(order(doc), ["c", "b"], "a and b swapped sides of the filter; the kept rows keep their order");
  doc.querySelector('#summary a[data-filter="running"]').click();
  assert.deepEqual(order(doc), ["c", "a", "b"], "clearing the filter puts every row back in its place");
});

// A press on Drain for repo a, with the server accepting it, then the states that follow.
const pressed = async (before, after) => {
  const doc = page().window.document;
  const timers = [];
  const m = mount(doc, async () => ({ ok: true, text: async () => "started a" }), { EventSourceCtor: StubSource, setTimer: (f) => timers.push(f), setTick: () => {} });
  emit(m, [as(row("a", 1), before, { actions: { drain: true, triage: true } })]);
  open(doc, "/r/a");
  doc.querySelector('button[data-drain="/r/a"]').click();
  await tick();
  const during = pillOf(doc, "/r/a");
  emit(m, [as(row("a", 1), after, { actions: { drain: true, triage: true } })]);
  return { during, now: pillOf(doc, "/r/a") };
};

test("an accepted Drain clears 'starting…' when the row turns stalled, unknown, running or queued", async () => {
  for (const after of ["stalled", "unknown", "running", "queued"]) {
    const got = await pressed("finished", after);
    assert.match(got.during, /starting…/);
    assert.match(got.now, new RegExp(after), after);
  }
});

test("a failure that was already there when Drain was pressed does not clear it, a new one does", async () => {
  assert.match((await pressed("failed", "failed")).now, /starting…/);
  assert.match((await pressed("finished", "failed")).now, /failed/);
});
