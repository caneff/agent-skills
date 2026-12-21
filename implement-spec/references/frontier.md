# The frontier: what a run may dispatch next

The **frontier** is the set of tickets a run may dispatch right now: open,
carrying the run's label, unclaimed, and not waiting on anything. Reading it
is `implement-spec/frontier.py` — `python3 implement-spec/frontier.py
<owner/repo> <label>`, or `frontier(repo, label)` in process — and it answers
in seven buckets, not two. The body grammar is `body_grammar.py`, the tracker
reads `frontier_fetch.py`. With every bucket empty it prints one line naming
the label and whether any open issue carries it.

```
unblocked   901 The closure resolver
blocked     903 The dispatch loop  (blocked by #901)
upstream    905 Board  (blocked by #12 landed on spec-9, not on this ticket's own spec branch: that spec's PR frees it)
unresolved  907 Liveness  (`Blocked by` names #912, whose state could not be read)
spec        885 Spec: the lane rebuilt  (a spec parent: dispatch with `/implement-spec 885 --slots <k>`)
slice       891 Slice one  (a slice of spec #885: hand off with `/implement-spec 885 --slots <k>`, never as its own ticket)
stranded    895 Slice two  (a slice of spec #880, which is closed or its state unread: reopen the spec or remove the slice's `## Parent` line and sub-issue link)
```

**A bucket is a claim about what an entry is**, so an entry that fits no
existing bucket gets a bucket rather than the nearest wrong one. That is the
rule behind the fourth bucket below, and the reason not to collapse it back
into `unresolved` for tidiness. A ticket with no `Blocked by` of any form is
not in `unresolved`: Chris ruled on 2026-11-28 (#2060) that it reads as
`unblocked`, as if the section said `None — can start immediately.`

**The queue is listed twice** (#1897): a listing read right after a label edit
(a `merge-cleanup` clearing a claim) dropped a clear slice from every bucket,
then listed it seconds later. `settled_listing` reads the label's issues twice, a pause between them;
a ticket only the first read listed is read on its own and kept while still
open and carrying the label. A read that fails stops the frontier, never
counts as an absent ticket. The cost: a pause of `SETTLE_SECONDS` between the reads (the environment
variable `FRONTIER_SETTLE_SECONDS` overrides it, for tests), one extra listing
call, and one issue read per ticket only the first listing had.

A claimed ticket — one with an assignee, or the `in-progress` label — is in
no bucket at all. It is off the frontier because someone already has it.

**A non-dispatchable ticket is in no bucket either.** `implement-dispatch`
refuses some tickets on a label alone, whatever their blockers say, and a
ticket it will not take is not work this reader may offer. The set is
`NON_DISPATCHABLE_LABELS` in the reader; it holds `needs-info` — a ticket
waiting on grilling, not on another ticket. (`in-progress` is refused too,
and is handled above as a claim: an assignee says the same thing without a
label.)

The drop happens **before any bucket is decided**, so such a ticket's body
is never read. This is not the same posture as silence, and the difference
is the point: `unresolved` means "this ticket's blocking state could not be
determined, so a human must look", and that is the wrong question to ask
about a ticket no run may dispatch either way. Padding the bucket with items
a controller cannot act on trains them to skim it, which is the failure the
bucket was created to prevent.

## `spec` — dispatchable, by a different verb

A `spec`-labelled parent is **neither** of the above, which is why it has a
bucket of its own (#910).

It is not a drop: `implement-dispatch` refuses it in plain mode *while
naming the route that takes it* — `/implement-spec <n> --slots
<k>`, the spec run #897 landed. It is dispatchable work, and dropping it
hides real work from the only reader that surfaces it.

It is not `unresolved` either: nothing about its blocking state is in doubt,
and no human needs to look. What it needs is a different verb.

So the entry **names that verb**, with the ticket's own number filled in.
That is the point of the bucket rather than a decoration on it: a controller
reading the frontier can act on the line without opening another document.
An entry that said "this is a spec" and no more would have moved the problem
rather than answered it.

A claim outranks it. A spec parent that is assigned or `in-progress` is off
the frontier like any other claimed ticket — someone already has it, so
there is no route left to offer.

**`blocked` outranks `spec`, and the order is not arbitrary.** A spec parent
is dispatched by a different verb, but the frontier still checks its
prerequisites first: one with an open blocker — native edge or stated
section — reads `blocked`, not `spec`. Both would be true claims about the
entry, and that is exactly the trap. Only `spec` carries a dispatch verb,
and a controller copies a line like that; the cost of being wrong here is a
whole spec run over blocked work, against a controller seeing `blocked`
and having no line to copy, which is the correct experience for a ticket
that is not ready.

**An unreadable declaration stays `unresolved` too**, for the same reason a
blocked one stays `blocked`. Silence is the case that goes to `spec` — a
spec parent that never mentions blockers is off the frontier's blocking
question by its own nature. A ticket that *states* prerequisites this reader
cannot resolve has not been silent, and an unknown prerequisite is not a met
one. The route is offered only once the prerequisites are known and met.

## `slice` — a ticket whose parent is a spec

A spec parent reaches the `spec` bucket only when it carries the queried
label. One left by an earlier spec run with `spec` alone never does, and its
slices then read as ordinary `unblocked` tickets and are built one by one,
which is the failure this bucket exists to stop (#1242,
seen on burn-2026-09-27). So the reader also looks at each candidate's
**parent**: `gh api repos/<o>/<r>/issues/<n>/parent`, and where that answers
404, the body's parent line: `Part of #<n>`, a `Part of` line linking this repo's issue URL (what
`/to-tickets` writes under `## Parent`), or a bare `#<n>` / issue URL under a
`## Parent` heading. A parent carrying `spec` puts the
candidate in `slice`, naming the parent and the `--spec <parent>` handoff.

The same ordering as `spec` applies. `blocked` outranks `slice`; silence
about blockers goes to `slice`, since the spec run orders its own slices; a
stated declaration the reader could not resolve stays `unresolved`. A claim
removes the ticket first. A candidate that is itself a `spec` parent is not
asked for its own parent.

**A parent that cannot be read is `unresolved`**, never unblocked: a failed
call that answered nothing is not an answer of "no parent", and reading it so
dispatches the slice under a spec nobody could see. Only a 404 with no
parent line is "no parent". A `## Parent` section naming no issue in this
repo — empty, prose, another repo's link — is a parent line that cannot be
read, so `unresolved` too (#1406); `None` under it is no parent.

**A slice its spec cannot run is `stranded`** (#1485). When the parent carrying
`spec` is closed, or lives in another repo (its `repository_url` is not the
queried repo), or its repo or state could not be read, `--spec <parent>` would hand off nothing or name a different
issue in this repo. The entry gets no verb to copy: its reason names the
parent's repo and number, or the closed spec. `drain` prints each as
`stranded: #<n>, <why>` once per slice, each time it reads the frontier. `blocked` still
outranks it.

## Three sources, in order

**1. The tracker's native dependencies, where it has them.** On GitHub that
is `issue_dependencies_summary.blocked_by`, which counts **open blockers
only** and so is the live gate: nonzero is blocked, zero is unblocked (a blocker landed on the spec
branch is met, as above). This is the canonical path — the edges are queryable, the UI shows them, and
closing a blocker moves the count without anyone editing prose. Set them with
`gh issue edit <n> --add-blocked-by <#>` (see `docs/agents/issue-tracker.md`).

`total_blocked_by` counts every blocker, open or closed. A ticket whose
`total_blocked_by` is zero has **no native edges at all** — that is silence,
not an answer, and the reader falls through to the section. Native edges and
the section are a **union** (#3102): a ticket is blocked while any open
blocker appears in either, so a closed native edge never hides an open body
blocker, and removing a blocker means clearing both the edge and the body
line. A section that is not a list of refs (`TBD`) or whose only content is
`owner/repo#N`, reads as unresolved (a foreign ref beside local ones is carried
by its native edge, which `GhTracker` files with it), never as unblocked, in this reader and in
`implement-dispatch` alike.

**2. A stated `Blocked by`**, for a repo whose tickets carry the
relationship as prose. The reader parses the grammar below and nothing else.

**3. Nothing at all** — no native edges and no section. That ticket is
**unblocked**, as if the section said `None` (Chris, 2026-11-28, #2060: "no
blocked by should just be treated as None"). Its entry's `why` says so. A
declaration the reader cannot resolve is a different case and stays
`unresolved`: a section declared twice, an empty or unreadable one, or one
naming a ticket whose state cannot be read.

History: silence was once `unresolved` (#906), because on
`sudokumaker-custom-constraints` (#781) **8 of 21** `ready-for-agent`
tickets had no section. The risk stays covered without it: spec slices go to
the `slice` bucket whatever they declare, native dependencies are read before
the body, and the skills `docs/agents/issue-tracker.md` names as writers, with
the tracker's `create_issue`, always write the section.

**A blocker landed on an integration branch is met** (#1466). A slice merged
into its spec's `spec-<p>` integration branch stays open until the
integration PR closes it, so "open" alone would block every slice after it
and stall the spec run. The reader therefore asks of each *open* blocker,
native or stated, whether it landed on the branch of **the dependent ticket's
own parent spec**: the numbers on the closing lines (a line opening with one of
GitHub's closing keywords, then `#<n>` and any more joined by a comma or `and`)
of the PRs merged into `spec-<parent>` (`gh pr list --base spec-<parent>
--state merged`; GitHub's closing references stay empty off the default branch,
so the body is the record, and a clump's PR names every ticket it closes). A
ticket with no `spec` parent is never freed this way, and neither is one
whose blocker landed on another spec's branch. A ticket whose open blockers
**all** landed on other specs' branches is its own state, `upstream` (#2485):
still not freed, and its entry names each blocker and the branch. Native
blockers are listed, every page, from `issues/<n>/dependencies/blocked_by`;
an unclosed one outside this repo, or a malformed entry, is a list that
cannot be read. A closed one is met wherever it lives (#2485). Every lookup
fails closed: a call that did not answer leaves the ticket `blocked`, its
entry saying `landing lookup failed`.

## The `## Blocked by` grammar

This is what `/to-tickets` emits and what the fallback reader parses. Nothing
outside it is read as an edge.

- **Three written forms**, because the tree already writes three, and a
  ticket written to one of the repo's own templates must not read as silence:
  - a **section** under an ATX heading whose text is exactly `Blocked by` —
    `## Blocked by` canonically, any level, any case, optional trailing
    colon. It runs to the next heading of any level, or to the end of the
    body. This is what `/to-tickets` emits.
  - an **inline line** — `Blocked by: #7, #8` at the top of the body, the
    form `docs/agents/issue-tracker.md` gives `/wayfinder` children.
  - a **bold inline line** — `**Blocked by:** ...`, from `/to-tickets`'s
    local ticket template. The markers are not part of the answer, whichever
    side of them the colon sits on.

  An inline line reaches to the end of that line and no further, and counts
  only in the **preamble** — the body above the first heading. The words
  must start the line: prose that says "this one is blocked by #7, we think"
  mid-sentence is not a declaration. Neither is anything indented four or
  more spaces (an indented code block) or starting with `>` (a blockquote):
  those lines are quotation everywhere, so they are not declarations and
  not part of a real section's answer either.
- **One declaration, or none.** Every visible section and every preamble
  inline line is a declaration. A ticket with more than one — two sections,
  two inline lines, or a section beside an inline line — is **ambiguous**,
  and ambiguous is unresolved: which one is the ticket's own cannot be told
  from the text, and a quoted copy of another ticket's blocker list looks
  the same as the real one. The reader never takes the first.
- **A fenced region is quoted, never declared.** Anything between ``` or ~~~
  fences is an example. A fence opens only at CommonMark's own bound — at
  most three spaces of indentation; four spaces or a tab is an indented code
  block, the same quotation the paragraph above already drops, not a fence
  (#999) — and closes CommonMark's way — on the same
  character, with a run at least as long as the opener, and nothing after it
  on the line — so a ```` fence goes on protecting a ``` line inside it,
  which is exactly how a ticket quotes this grammar: `/to-tickets` ships a fenced issue template
  containing a `## Blocked by` heading, and a ticket quoting this grammar
  carries one too. A ticket whose only `Blocked by` is inside a fence has
  stated nothing, so it falls to source 3 above and is unblocked. The
  quoted text is never read as that ticket's answer, neither a `#NNN` in it
  nor the template's own `None — can start immediately.`. A fence that never
  closes quotes everything after it, a real section included.
- **A blocker** is a bare `#NNN` reference to an issue in the same repo,
  anywhere in the section — one per list item is the house form. A ticket is
  blocked when any referenced issue is open, and unblocked when every one of
  them is closed.
- **No blockers** is the literal word `None`, optionally with a list marker
  and a trailing clause: `None — can start immediately.` That is a statement,
  and it reads as unblocked.
- **Anything else is unresolved.** An empty section, or an inline line
  with nothing after it, states nothing. Prose
  naming no `#NNN` ("the database work, probably") states nothing this
  grammar can read. A cross-repo `owner/repo#NNN` is outside the grammar —
  the reader will not read its tail as a local `#NNN`, because gating a
  ticket on an unrelated local issue is worse than admitting it cannot tell.
- **A blocker whose state cannot be read** — a number that names nothing in
  this repo, or a `gh` call that fails — is unresolved too. A blocker that
  cannot be found is not a closed blocker.

## Why it is not just a regex at the call site

A skill cannot say "take the frontier" and mean a query that does not exist.
The one wave computed by hand on #781 meant fetching all 21 bodies and
regex-parsing them in the controller's own context, with no place for the
third answer to live. The reader exists so that the third answer — *I cannot
tell* — has a name, a bucket, and a test.
