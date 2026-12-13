# Post-sweep grilling workflow

`all-audits/SKILL.md` points here after the sweep reports its index — the
sweep continues straight into this, the grill's own walk of every report it
produced, without being asked and without the user naming one to start.

## Check the ignore-file path, in both modes

Before the offer below, and so before the first DROP is written, look for
rejections kept anywhere in the audited repo other than `.audit-ignore.md` —
a `<repo>/docs/audit-ignores.md`, an `audit-ignore` section in another file.
The driver reads only the one path in `IGNORE-FILE.md` § Location, so an entry
anywhere else never reaches an audit's prompt and its finding comes back in
this sweep as fresh. If you find one, ask the user about it now, in the same
message as the offer, with a recommendation, whichever mode follows. Until
the user answers, treat each finding such an entry rejected as a reversal of
an ignore-file entry: in the batch mode it is asked, never decided.

## Offer the batch mode

Right after the index, ask one question before the first report:

> Grill each report (default), or apply my recommendation to every finding
> and ask only the contested ones?

A user reply in that spirit selects the batch mode too — "your recs to
everything except controversial stuff" is one. Any other reply is the
default: grill every fresh finding per § Grilling a report, unchanged. Ask
once per sweep; never re-offer between reports.

The per-finding grill exists because a decision is the user's, not the
agent's. The batch mode keeps that: the user opted in, and these
categories still go to the user as questions, never decided by the agent:

- a doc-vs-code contradiction — the user's precedence rules make it the
  user's call;
- anything irreversible, or anything that needs a golden re-freeze;
- a reversal of an ADR or of an existing ignore-file entry, wherever that
  entry is kept;
- a choice where the evidence is thin, or where the audit itself defers to
  the user ("your ruling which");
- how a visual pick looks (§ Picture the visual picks);
- a finding that says `no reason found` for why a thing exists
  (`AUDIT-RUN.md` § Whether it should exist).

For every other finding, the agent decides, walking the reports in the same
order as the default mode:

- **Read every report** in full, from its record (below), not its summary.
- **Spot-check against the source** the claims it is about to act on, and
  the claims behind each DROP. A finding is the audit's claim, not a fact.
- **Apply the auto-carry rule unchanged** (below).
- **Write each DROP to the ignore file as it is decided**, exactly per
  § Grilling a report. A contested finding is not decided until the user
  answers, so its DROP is written then.

When the walk is done, send **one reply** carrying:

1. **Biggest improvements**, first: the three to seven accepted changes that
   improve the repo most (by user-visible effect, risk removed, or code
   removed), whether the agent decided them or they wait in item 2. One line
   each: what changes, which audit, why it ranks. Why: in batch mode the
   user is asked only the contested findings, so the largest changes would
   otherwise land unseen (Chris, 2026-11-17);
2. the contested questions, numbered, each with a recommendation;
3. **Calls I applied without asking** — a short list of the close calls the
   agent decided that were reversible, so the user can overrule any one;
4. the specs and ticket drafts (§ Land one spec per area, step 1),
   written as if every recommendation in item 2 were taken.

When the walk leaves at least one visual pick, first run
§ Picture the visual picks. The reply then carries items 1 to 3 and the
pictures, and item 4 follows in a later reply, once the user has ruled on
both. A finding that only an answer or
an overrule turns into a visual pick is pictured before the drafts are shown.

The reply carrying item 4 is the single confirmation gate of § Land one spec
per area, step 2, unchanged. An answer that differs from a recommendation, or
an overrule of an applied call, is a change to the draft: apply it, then show
the redrafted specs and tickets again before anything is filed. An answer
that makes a finding a DROP writes its ignore entry right then. An overrule
that turns a written DROP into an ACT deletes that entry, and its ADR if it
got one (`IGNORE-FILE.md` § Reversing a rejection) — otherwise every later
sweep keeps hiding the finding its ticket is about.

## Name each finding's backend

Applies only when the sweep ran with a second opinion, which is when
`collection/agy/` exists beside `collection/`. A sweep with no
`collection/agy/` is grilled exactly as the rest of this file says, with no
label and no extra read.

Read each audit's agy findings from `collection/agy/<audit>/findings.jsonl`
beside `collection/<audit>/findings.jsonl`. `collection/agy/outcomes.json`
holds each audit's agy status. Only an audit whose status gave a report
(`done`, or `reused` for a cached one) has agy findings to read; any other
status leaves that audit's findings as Claude-only, and you say the status
once when you open that audit.

Take the three lists from the index's comparison for the audit
(`second_opinion.Comparison`: `both`, `claude_only`, `agy_only`), never from
a comparison of your own. Label every finding you put to the user with its
list:

- `both`: **raised by both**.
- `claude_only`: **Claude only**.
- `agy_only`: **agy only**.

The label goes on each finding in the default mode, as the finding is put to
the user, and in the batch mode on each contested question and each line of
the biggest-improvements and applied-calls lists. A finding the batch mode
decides without asking is labelled where it is listed, not asked about.

An audit with no findings log has no comparison (the index cell says `not
compared: no findings log`). Read both audits' reports in full, as § Grilling
a report says for an audit that renders HTML, and label each finding by
whether the other model's report names the same issue. When you cannot tell,
label it with the one model whose report you read it in.

## Grilling a report

Grill every report the sweep produced, one after another. Start at the top of
the order below and work down. Run the `grilling` skill over **one report's findings at a
time**. Grill the findings toward decisions — which to act on, which to drop,
which need a closer look. Walk one audit at a time; never merge two reports
into one grilling — a comment cut and an architecture deepening share no
design tree.

**Order: widest-reaching first, fixed.** Grill in this order, so the run
that touches the most decisions settles first and cheapens everything after
it. Skip any name below that has no report in this run:

1. `improve-codebase-architecture` — shallow modules and deepening opportunities.
2. `thermo-nuclear-code-quality-review` — abstraction quality, giant files, spaghetti growth.
3. `crap-audit` — per-function CRAP score, real risk hotspots.
4. `ponytail-audit` — over-engineering: what to delete, shrink, or replace with stdlib.
5. `duplication` — one behavior with two homes.
6. `dead-code` — functions, classes, imports nobody calls.
7. `error-handling` — swallowed errors against the fail-loud rule.
8. `type-tightness` — loose `Any`, unexplained `# type: ignore`, fake boundaries.
9. `domain-drift` — code vocabulary that drifts from the project's domain terms.
10. `docstring-coverage` — undocumented public API on a `py.typed` surface.
11. `test-audit` — tests that prove nothing or check the wrong thing.
12. `comment-audit` — comments that do not earn their place.
13. `audit-instructions` — instruction files against Anthropic's current guidance.
14. `mechanism-audit` — stated rules with no mechanism, and mechanisms nothing reaches.
15. `ci-downloads` — CI steps that download a tool on every run with no cache guard.
16. `dependencies` — dependencies unused, undeclared, far behind or with a known advisory.
17. `orphan-files` — files and config nothing reaches.
18. `performance` — the slowest tests and code written slowly.
19. `polish-audit` — what a person sees and uses in a shipped product.

A report whose audit is not named above is grilled after the last one.

Read the findings from the audit's own record: for an audit that writes
`findings.jsonl` (see [`findings-schema.md`](findings-schema.md)), the full
list is there — read that, not the summary HTML, which holds only
grouped counts. For an audit that renders a full HTML report instead, the
report is the record.

**Rule: a semantic match with a settled decision is carried forward, never
asked again.** You grill the audits one after another in the same session, so
the decisions you have already reached are in context — use them. For every
finding in the current report, check it against what you already decided. The
match test is **semantic, not same-file**: the same underlying issue or fix,
even if two reports word it differently or name different files, is a match;
two audits touching one file for unrelated reasons is **not** a match. For a
finding that matches a settled decision, do not grill it cold and do not put
it to the user as a question — surface it as carried forward: "already decided
`<decision>` while grilling `<audit>` — carrying it forward (say if you want
it re-opened instead)." Grill only the fresh, non-matching findings from
scratch.

A finding carrying evidence the settled decision did not weigh
(`IGNORE-FILE.md` § New evidence) is not a match: put it to the user, naming
the decision.

**An entry already in `.audit-ignore.md` is a settled decision too.** A finding
that semantically matches one, and brings no evidence that entry did not weigh,
is carried forward the same way, naming the entry: "already rejected by
`<entry>` in `.audit-ignore.md` — carrying it forward (say if you want it
re-opened instead)." It gets no new entry. Why: the driver never matches an
entry's prose, so a reworded repeat can reach the grill as if fresh.

Grilling changes no code and opens no PR — the sweep and its grill are
report-and-decide-and-file only; applying any finding's fix is a separate,
opt-in step outside this workflow.

**Write down each rejection as you reach it.** The moment a finding is
decided DROP, append it to the audited repo's `.audit-ignore.md` right then —
don't wait for the sweep to finish grilling. One entry per rejection, in the
format `harness/IGNORE-FILE.md` defines (finding, reason, date, audit). When
the rejection covers a whole category, or a category under a path, the entry
also gets a `match` line (`harness/IGNORE-FILE.md` § `match`); a rejection of
one finding stays prose. A report may still name a finding whose row the
driver moved to `findings.ignored.jsonl`: that one is already rejected, so do
not ask about it. This
is independent of whether any spec below ever gets approved: a rejection is
real the moment it's decided, and a session that ends mid-sweep must not lose
the DROPs it already made. A DROP that is a standing architectural decision —
not just "not now" but "not ever, and here's why" — also gets an ADR written
in the audited repo (its `docs/adr/` convention if it has one, else a new
`docs/adr/` there), and that ignore entry's `adr:` field links to it. Most
rejections are too small for this; reserve it for the ones worth prose on
their own.

## Picture the visual picks

Run this once the findings are grilled and before § Land one spec per area,
on every pick that changes what a person sees, whichever audit raised it. A
pick is a finding decided ACT, carried-forward ones included, or in the batch
mode a contested one recommended as ACT. A pick with nothing to see skips it,
and a run with no visual pick skips the step. Why: an idea approved in words
can turn out confusing once seen (Chris, 2026-12-03).

1. **Mock each pick in a throwaway worktree** of the audited repo:
   `git worktree add --detach` into a temporary directory, never the repo's
   checkout and never a branch that ships. Not a clone: a clone lacks the main
   checkout's secrets, such as an `obs-password.txt`. Write the shots where the
   audited repo's `AGENTS.md` says shots go, reading a path there against the
   repo's own checkout, not this worktree. When it names no place, use
   `~/.local/share/all-audits-mocks/<repo>/`. Never write them under `/tmp`.
   The mock-up code is thrown away once the user has ruled
   (`git worktree remove --force`); the ticket's worker implements from the
   ruling and the pictures, not from that code.
2. **Shoot before and after through the repo's own live layer**, which its
   `AGENTS.md` names. Both pictures use the same window size and the same
   state, and each theme the product supports gets its own pair. Label every
   picture with the finding's number. Put a pair side by side with the sheet
   tool, [`sheet.py`](sheet.py) (its docstring gives the arguments), in two
   columns, never with a script of your own.
3. **Judge them yourself, then show them to the user.** Judge them by
   `flow/claude/VISUAL-INSPECTION.md` § Judging visual work. Show them by
   `flow/claude/VISUAL-INSPECTION.md` § Showing me a file.
4. **The user rules on each by number: take it, change it, or drop it.** A
   change is drawn and shown again. A drop is written to the ignore file as
   any other rejection (§ Grilling a report).

A pick that cannot be mocked (the repo has no live layer, its `AGENTS.md`
limits that layer to uses a mock is not, such as acceptance criteria only, or
the pick needs a login, a live rig or a person) is said to be so, with the
reason, and the user rules on it from words.

The specs and tickets are drafted from what the user ruled on the pictures.

## Land one spec per area

Once every report in the run is grilled, land the sweep's ACT decisions as
**one spec per area, each sliced into tickets** — never one spec per audit,
and never a map. An area cuts across audits, so the per-audit structure
survives as a section per audit inside each area's spec. A later audit's
amendment or overrule of an earlier one stays readable in the same document —
call out each amendment or overrule explicitly in the section of the audit
that made it, naming the decision it changes. When the decision it changes
sits in another area's spec, name it in both.

Why areas: with one spec for the whole sweep, the parent stays open until the
slowest area finishes and its closing live check covers every area at once.
An area closes on its own.

**Grouping** (ruled by Chris, 2026-10-13):

- **An area is your judgement of which accepted findings touch the same
  code.** It is not a mechanical grouping by include closure or by directory:
  a flat repo would put nearly everything in one area.
- **The floor.** An area with fewer than three tickets folds into its nearest
  neighbour. A sweep with fewer than about ten tickets in all stays one spec.
- **A ticket is one piece of work, not one finding.** Slice an area's ACT
  decisions by the code a worker changes together (one module, one owner,
  one rebuild, one doc set) and put every small decision on that code into
  the same ticket. Never give an S-sized finding a ticket of its own when
  another ticket in the area touches the same code. A whole sweep lands at
  about 20 tickets, with an area at about two to five. Past that, merge
  further before showing the draft. Why: each ticket costs a worker, a PR, a
  review and, on a repo with a live gate, a live run. A draft sliced per
  finding came to 47 tickets where the same scope fit in 21, and past sweeps
  filed 23 to 36 (Chris, 2026-12-06: "group like that in the future").
  One exception: each `audit-instructions` CHECK ruled ACT is its own ticket,
  never merged with another and not counted toward the twenty.
- **A ticket that crosses areas** goes in the spec of the area whose code it
  changes most, with a native blocker edge to the other area's ticket. The two
  areas do not merge.
  The edge holds the dependent slice until the other spec's integration PR
  merges, since a blocker frees early only when it landed on the dependent
  ticket's own integration branch. Keep the edges between any two areas
  pointing one way: edges in both directions deadlock both specs. When
  drafting produces opposite edges, move one ticket to the other area to break
  the cycle.
- **No parent over the specs.** Each spec carries one line naming the sweep
  run, as `Sweep run: <the run folder holding index.html>`, and nothing else
  ties them together.

1. **Draft the specs and their slices, together.** Group the ACT decisions
   into areas first. Then write each spec directly using `/to-spec`'s
   template — skip its interview and its seam-check-with-the-user step, since
   every decision the template needs is already settled from grilling. Each
   ACT item becomes an implementation decision, grouped under its audit's
   section; write it as a user story only where a real actor and benefit
   exist — most audit findings are internal code-quality fixes with neither,
   and forcing "as a developer, I want fewer unused functions" onto one is
   padding, not a story. DROPs stay out of the specs; they already went to
   the ignore file above. Then, still in this same drafting pass and before
   showing the user anything, break each spec into vertical slices using
   `/to-tickets`'s own rules — title, blocking edges, what it delivers, seams
   under test per ticket — including the cross-area edges above. One
   confirmation has to cover the whole shape, so the shape has to exist before
   that confirmation, not after.
2. **One confirmation, then file — and only one.** Show the user every
   drafted spec and the full ticket breakdown (not just titles — blocking
   edges and seams too, the cross-area edges marked with their direction), and
   wait for one approval covering all of it. Nothing is written to the tracker
   until it lands; asked for changes, redraft and show again; declined
   outright, stop — the draft stays in this session only. An approval of only
   some areas counts as asked for changes (redraft and show again) when any
   approved ticket has a blocker edge into an unapproved area: filed without
   its blocker, it would carry no edge and no `#NNN`, and the frontier reader
   would treat it as unblocked. Otherwise file the approved areas, and tell the
   user that the unfiled areas' decisions are recorded nowhere unless they are
   ruled DROP. A sweep of the whole set can propose twenty-plus tickets in one
   go, so this is the one point in the whole run the agent writes something the
   user would otherwise delete by hand.
3. **On approval, publish — specs first, unlabelled, then tickets, then
   cross-area edges, then both labels on each parent last.** File each
   approved spec as an issue with no `spec` label yet. Publish the approved
   tickets as their spec's children, each labelled `ready-for-agent`, using
   `/to-tickets`'s publish step and its blocking-edge and parent-linking
   conventions — its breakdown step is skipped, since the breakdown was
   already approved in step 2. A cross-area blocker edge needs both
   tickets to exist, so add those edges only after every spec's children are
   filed, and then add the blocker to the dependent ticket's `## Blocked by`
   section too, so the written section and the native edge agree. Only once every child is linked and every edge is in place, label
   each parent `spec` **and** `ready-for-agent` — plain `implement-dispatch`
   refuses a `spec`-labelled issue, so that pair sends it to `/implement-spec`
   instead of an ordinary agent building it unsliced, and a parent labelled
   early could be dispatched before its blockers exist.

## Land the ignore file

Every grill runs this section. A plain sweep runs it in the repo it swept; a
triage (`SKILL.md` Triage section) runs it in the `checkout:` path that
`driver.py load` prints. Run it once the grill ends, in that checkout, after
§ Land one spec per area, or after the confirmation when no spec was filed.
It lands the DROPs the grill wrote; the ignore file and any ADR are the only
changes it commits. It ends at step 5; closing the record stays with Triage.

1. **Write what is still missing.** Every DROP is already in the
   ignore file (§ Grilling a report). Add an entry now for each rejection an applied recommendation implied but did not write, in the
   format `IGNORE-FILE.md` defines.
2. **Check the branch and what changed.** `git branch --show-current` is the
   repo's default branch; any other branch stops the step. Then
   `git status --porcelain --untracked-files=all` lists only
   `.audit-ignore.md` and the ADR files this grill wrote. Any other path
   stops the step. Nothing listed skips steps 3 to 5 and says so.
3. **Update, then commit literal paths.** `git pull --ff-only`; a refusal
   stops the step. Then `git add -- .audit-ignore.md <each ADR path>` and
   commit. Never `git add -A` or `git commit -a`.
4. **Check the author before the push.** `git log -1 --format=%ae` prints the
   checkout's own configured address, not the one in the session context. A
   different address stops the step with nothing pushed.
5. **Push.** `git push` on a repo the user owns. On another owner's repo,
   stop at the commit and hand the user the push line.

A stop reports its reason verbatim, and Triage then closes nothing: the
rejections are not on the default branch, so the record stays open.
