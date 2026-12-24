// The drain board's page across updates: the idle footer, the filter and a press's pending word.
import assert from "node:assert/strict";
import test from "node:test";
import { mount } from "./page.mjs";
import { EMPTY_SUMMARY, StubSource, open, order, page, pillOf, row, tick, view } from "./fixtures.mjs";

const as = (r, status, extra = {}) => ({ ...r, view: view(status, extra) });
const idle = (n) => as(row(n, 0), "idle", { idle: true });
const emit = (m, rows) => m.source.emit({ summary: EMPTY_SUMMARY, rows, needs_you: [] });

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

test("every count stays in the summary while it is the filter, so a click can clear it", () => {
  const keys = { running: "running", queued: "queued", stalled: "stalled", unknown: "unknown", merged: "merged_today" };
  for (const [key, field] of Object.entries(keys)) {
    const doc = page().window.document;
    const m = mount(doc, () => assert.fail("no fetch"), { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
    const b = row("b", 1);
    m.source.emit({ summary: { ...EMPTY_SUMMARY, [field]: 1 }, rows: [b], needs_you: [] });
    doc.querySelector(`#summary a[data-filter="${key}"]`).click();
    emit(m, [b]);
    assert.deepEqual(order(doc), [], key);
    const on = doc.querySelector("#summary a.on");
    assert.equal(on?.dataset.filter, key);
    on.click();
    assert.deepEqual(order(doc), ["b"], key);
  }
});

test("a click on an idle repo's name opens its tab and says nothing is starting", async () => {
  const doc = page().window.document;
  const asked = [];
  const m = mount(doc, async (url) => { asked.push(url); return { ok: true, text: async () => "opened x" }; }, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  emit(m, [row("a", 1), idle("x")]);
  doc.querySelector('#idle-footer a[data-focus="/r/x"]').click();
  assert.equal(doc.querySelector("#action-message").textContent, "");
  await tick();
  assert.deepEqual(asked, ["/api/focus"]);
  assert.equal(doc.querySelector("#action-message").textContent, "opened x");
});

test("the page runs a header of title, summary, toolbar, cores and memory, then notes, cards, table, footer, and the notes line keeps its height", () => {
  const { window } = page();
  const ids = [...window.document.body.children].map((el) => el.id || el.tagName).slice(0, 5);
  assert.deepEqual(ids, ["HEADER", "notes", "needs-you", "repos", "idle-footer"]);
  assert.deepEqual([...window.document.querySelector("header").children].map((el) => el.id || el.tagName), ["H1", "summary", "toolbar", "cores", "memory"]);
  const notes = window.document.querySelector("#notes");
  assert.deepEqual([...notes.children].map((el) => el.id), ["counts-age", "action-message"]);
  const style = window.getComputedStyle(notes);
  assert.ok(parseFloat(style.height) > 0, "it has a height while empty");
  assert.deepEqual([style.whiteSpace, style.overflow], ["nowrap", "hidden"], "a long message does not wrap");
});

test("on a page with no board token an idle repo's name opens nothing", async () => {
  const doc = page().window.document;
  doc.querySelector('meta[name="board-token"]').content = "";
  const asked = [];
  const m = mount(doc, async (url) => { asked.push(url); return { ok: true, text: async () => "opened x" }; }, { EventSourceCtor: StubSource, setTimer: () => {}, setTick: () => {} });
  emit(m, [row("a", 1), idle("x")]);
  doc.querySelector('#idle-footer a[data-focus="/r/x"]').click();
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(asked, []);
});
