import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import { cardKind, drainAllMessage, issuesLink, nextSort, renderCard, renderCores, renderMemory, renderRow, renderStrip, renderSummary, renderTicket, sortRows, tabTitle } from "./render.mjs";
import { BUSY_SUMMARY, bundle, card, row, running, view } from "./fixtures.mjs";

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

test("a repo's second live drain shows its bundle beside the first in the one flight cell", () => {
  const html = renderRow(running({ bundle: { tickets: [5], title: "Mine" }, also: [{ job: "drain-a-agy", stalled: false, bundle: { tickets: [9], title: "Theirs" } }, { job: "drain-b", stalled: true, bundle: null }] }));
  const flight = html.match(/<td class="flight">(.*?)<\/td>/)[1];
  assert.match(flight, /data-n="5".*Mine<br>.*drain-a-agy.*data-n="9".*Theirs<br>.*drain-b \(stalled\).*between bundles/);
});

test("the collapsed row's step is one word, the strip's short label", () => {
  const word = (step) => renderRow(running({ step })).match(/<span class="muted">([^<]*)<\/span><\/td><td class="flight"/)[1];
  assert.deepEqual(["PR checks", "live gate", "deploy", "cleanup", "seam"].map(word), ["checks", "live", "merge", "merge", "seam"]);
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

test("the default order is the server's rank, then most ready, then name", () => {
  const ranked = (name, ready, rank) => ({ ...row(name, ready), view: view("finished", { rank }) });
  const rows = [ranked("a", 2, 3), ranked("b", 9, 3), ranked("z", 0, 1), ranked("s", 0, 0), ranked("q", 5, 2), ranked("c", null, 3)];
  assert.deepEqual(sortRows(rows, null).map((r) => r.name), ["s", "z", "q", "b", "a", "c"]);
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

test("a ticket's card shows its fields, and a failed lookup shows the error", () => {
  const html = renderTicket({ number: 7, title: "T <x>", state: "OPEN", labels: ["a", "b"], blocked_by: [3], excerpt: "body", last_comment: { author: "c", excerpt: "late" } });
  for (const want of ["T &lt;x&gt;", "OPEN", "a, b", "Blocked by #3", "body", "late"]) assert.match(html, new RegExp(want));
  assert.match(renderTicket({ error: "nope" }), /class="error">nope/);
});

test("Drain all before the counts arrive says the counts are unread, not that nothing is ready", () => {
  const rows = [row("a", null), row("b", 0)];
  assert.equal(drainAllMessage({ started: [], queued: [], refused: [] }, rows), "ticket counts not read yet for a");
});

test("Drain all says the rate-limit hold it stopped on", () => {
  assert.equal(drainAllMessage({ started: [], queued: ["/a"], refused: [], held: "GitHub rate limit, no drain starts until 03:00:00Z" }, [{ path: "/a", name: "a", ready: 1 }]), "queued a; GitHub rate limit, no drain starts until 03:00:00Z");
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

test("the summary line shows each count and the memory, with unknown only when there is one and ? for an unread memory", () => {
  const text = (h) => h.replace(/<[^>]+>/g, "");
  assert.equal(text(renderSummary(BUSY_SUMMARY)), "2running1queued0stalled4merged today");
  assert.equal(text(renderSummary({ ...BUSY_SUMMARY, unknown: 2 })), "2running1queued0stalled2unknown4merged today");
  assert.match(renderSummary(BUSY_SUMMARY, "queued"), /<a href="#" class="stat queued on" data-filter="queued">/);
  assert.equal(text(renderMemory(BUSY_SUMMARY.memory)), "memory 10.0 / 16.0 G");
  assert.match(renderMemory(BUSY_SUMMARY.memory), /width:63%/);
  assert.equal(text(renderMemory(null)), "memory ?");
});

test("the cores figure is load over cores with a bar, ? and an empty bar when unread, and a load above the cores shows its real number with a full bar", () => {
  const text = (h) => h.replace(/<[^>]+>/g, "");
  assert.equal(text(renderCores({ used: 13.7, total: 32 })), "cores 13.7 / 32");
  assert.match(renderCores({ used: 13.7, total: 32 }), /width:43%/);
  assert.equal(text(renderCores({ used: 14, total: 32 })), "cores 14.0 / 32");
  assert.equal(text(renderCores({ used: 40.2, total: 32 })), "cores 40.2 / 32");
  assert.match(renderCores({ used: 40.2, total: 32 }), /width:100%/);
  assert.equal(text(renderCores(null)), "cores ?");
  assert.match(renderCores(null), /width:0/);
});

test("a card row holds repo, tickets, reason, age and actions; the PR number is a button-link and no raw URL shows", () => {
  const html = renderCard({ ...card, pr: { number: 9, url: "https://github.com/o/r/pull/9" }, at: 1000, reason: "seam failed, see https://example.com/x/y `! gh pr merge 9` then `! merge-cleanup`", cleanup: "! merge-cleanup" }, 1000 + 3 * 3600);
  const text = html.replace(/<[^>]+>/g, "|");
  assert.match(text, /a\|.*#5/);
  assert.doesNotMatch(text, /\(/);
  assert.match(html, /<div class="reason" title="seam failed, see https:\/\/example.com\/x\/y">seam failed, see <a href="https:\/\/example.com\/x\/y">link<\/a><\/div>/);
  assert.match(html, /<span class="age">3h 00m<\/span>/);
  assert.match(html, /<a class="pr button" href="https:\/\/github\.com\/o\/r\/pull\/9">PR #9<\/a>/);
  assert.doesNotMatch(html.replace(/ (href|title|data-line)="[^"]*"/g, ""), /https?:/);
});

test("a card's kind is a class: handed, merge for a card with a merge line, failed", () => {
  assert.equal(cardKind({ ...card, merge: null }), "handed");
  assert.equal(cardKind(card), "merge");
  assert.equal(cardKind({ ...card, kind: "failed", merge: null }), "failed");
  for (const [c, want] of [[{ ...card, merge: null }, "handed"], [card, "merge"], [{ ...card, kind: "failed" }, "failed"]]) {
    assert.match(renderCard(c), new RegExp(`<div class="card ${want}"`));
  }
});

test("merge, deploy and cleanup lines are Copy buttons holding the line exactly, and never printed as text", () => {
  const lines = { merge: `! gh pr merge 9 --repo "o/a" & <x>`, deploy: "! deploy x", cleanup: "! merge-cleanup a" };
  const html = renderCard({ ...card, ...lines });
  const doc = new JSDOM(html).window.document;
  for (const k of ["merge", "deploy", "cleanup"]) {
    assert.equal(doc.querySelector(`button[data-copy="${k}"]`).dataset.line, lines[k]);
  }
  assert.equal(doc.body.textContent.includes("! "), false);
  assert.equal(doc.querySelector("code"), null);
  assert.equal(doc.querySelectorAll("button.copy").length, 3);
  assert.equal(new JSDOM(renderCard({ ...card, merge: null, deploy: null })).window.document.querySelectorAll("button.copy").length, 0);
});

test("a zero count is faint plain text, not a link; a non-zero count keeps its filtered-issues link", () => {
  const zero = renderRow({ ...row("a", 0), human: 0, slug: "o/r", triage: { unlabeled: 0, "needs-triage": 0, "needs-info": 0, total: 0 } });
  assert.equal((zero.match(/<td class="n num0">/g) || []).length, 4, "ready, for you, triage and done");
  assert.doesNotMatch(zero, /issues\?q=/);
  const some = renderRow({ ...row("a", 3), human: 0, slug: "o/r" });
  assert.match(some, /<td class="n"><a href="https:\/\/github\.com\/o\/r\/issues[^"]*ready-for-agent">3<\/a><\/td>/);
  assert.match(some, /<td class="n num0">0<\/td><td class="n"><span title="unlabeled 1[^"]*">1<\/span>|<td class="n"><a href="[^"]*"><span title/);
});

test("a row's tone is a class: live, bad for failed, quiet; a live row draws a step bar with the current step pulsing", () => {
  assert.match(renderRow(running({ step: "seam" })), /class="row live"/);
  assert.match(renderRow({ ...row("a", 1), view: view("failed") }), /class="row bad"/);
  assert.match(renderRow(row("a", 1)), /class="row quiet"/);
  const html = renderRow(running({ step: "seam" }));
  assert.match(html, /<span class="steps"><i class="on"><\/i><i class="on"><\/i><i class="on"><\/i><i class="now"><\/i><i><\/i><i><\/i><\/span>/);
  assert.doesNotMatch(renderRow(running({ step: null })), /class="steps/);
});
test("a command in a reason that the card gives no Copy button stays in the reason", () => {
  const html = renderCard({ ...card, reason: "gate failed, run `! bash ~/x/check.sh --retry` then `! gh pr merge 9`" });
  assert.match(html, /gate failed, run `! bash ~\/x\/check\.sh --retry`<\/div>/);
  assert.doesNotMatch(html, /gh pr merge 9`/, "the merge line is a Copy button, not text");
});

test("a repo with a card for Chris is never quiet", () => {
  assert.match(renderRow({ ...row("a", 1), view: view("finished", { needs_you: true }) }), /class="row need"/);
});

test("a done line escapes its title", () => {
  const html = renderRow({ ...row("a", 1), view: view("finished", { done: [{ ...bundle(5), title: "<img src=x>" }] }) }, true);
  assert.match(html, /&lt;img src=x&gt;/);
  assert.doesNotMatch(html, /<img/);
});

test("a card with no PR leaves the PR part out but keeps its file links", () => {
  const html = renderCard({ ...card, pr: null, at: 1000, reason: "done with no PR" }, 1060);
  assert.match(html, /<div class="reason" title="done with no PR">done with no PR<\/div><span class="age">1m<\/span>/);
  assert.doesNotMatch(html, /PR #|class="pr/);
  assert.match(renderCard({ ...card, pr: null }), /api\/file/);
});

test("Ready, For you and Triage link to the repo's issue list for that label, and plain when the repo's name is unknown", () => {
  const html = renderRow({ ...row("a", 3), human: 2, slug: "o/r" });
  assert.match(html, /<a href="https:\/\/github\.com\/o\/r\/issues\?q=is%3Aissue%20is%3Aopen%20label%3Aready-for-agent">3<\/a>/);
  assert.match(html, /label%3Aready-for-human">2<\/a>/);
  assert.match(html, /label%3Aneeds-triage/);
  assert.equal(issuesLink(null, "ready", "3"), "3");
  assert.equal(issuesLink("o/r", "ready", "…"), "…");
});

test("a running drain with no step line yet shows its sentence and no strip", () => {
  const html = renderRow(running({ step: null, why: "Starting: <b>no step line yet</b>." }), true);
  assert.doesNotMatch(html, /class="strip/);
  assert.match(html, /<div class="why">Starting: &lt;b&gt;no step line yet&lt;\/b&gt;\.<\/div>/);
});

test("a card with a key carries a Dismiss button for that key, escaped", () => {
  assert.match(renderCard({ ...card, key: 'j|1"x' }), /<button class="dismiss" data-dismiss="j\|1&quot;x">Dismiss<\/button>/);
});
