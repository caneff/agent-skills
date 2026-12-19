---
name: to-tickets
description: Break a plan, spec, or the current conversation into tracer-bullet tickets on the configured tracker, each sized for one fresh worker and declaring its blocking edges.
---

# To Tickets

Break a plan, spec, or conversation into a set of **tickets**: tracer-bullet vertical slices, each sized for one worker and each declaring the tickets that **block** it.

The issue tracker and triage label vocabulary should have been provided to you — run `/setup-matt-pocock-skills` if not.

## Process

### 1. Gather context

Work from whatever is already in the conversation context. If the user passes a reference (a spec path, an issue number or URL) as an argument, fetch it and read its full body and comments.

Check whether the source issue already has sub-issues before slicing it: run `gh issue view <n> --repo <owner>/<repo> --json subIssues` bare — piping it through another command (`| jq`, `| grep`) substitutes that command's exit status for `gh`'s own, which reopens the failure this guard exists to close. Its exit status and its output split into three outcomes, never two:

- **Exit 0, `subIssues.nodes` a non-empty array**: already sliced — stop and list the children instead of slicing again. One exception, a re-slice after a ruled spec change (`implement-spec/references/rulings.md` § After a ruled spec change): the request names the ruling, and every child is either closed or merged, by the check in that section's step 1, which you run. Slice only what the edited spec still lacks; when `origin/spec-<n>` exists, read the code there wherever this skill says `origin/<default>`.
- **Exit 0, `subIssues.nodes` present and an empty array**: confirmed no children — proceed to slice.
- **Non-zero exit, or exit 0 with `subIssues.nodes` missing or not an array** (missing `gh`, no network, an auth failure, an unexpected output shape, any other lookup error): the lookup failed, not "no children" — stop, report the error, and publish nothing. Never fall through to slicing on a failed lookup; a failure read as an empty answer is how a duplicate ticket set gets published under the same parent with nothing erroring to flag it.

### 2. Explore the codebase (optional)

If you have not already explored the codebase, do so to understand the current state of the code. Ticket titles and descriptions should use the project's domain glossary vocabulary, and respect ADRs in the area you're touching.

Look for opportunities to prefactor the code to make the implementation easier. "Make the change easy, then make the easy change."

### 3. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is demoable or verifiable on its own
- Each slice is sized to fit in a single fresh context window
- Any prefactoring should be done first
- A spec's end-to-end test and spec-level review are never a ticket of their own. With more than one slice they run on the spec's integration PR, in a closing-check section the spec run generates once every slice has landed on `spec-<n>`; a one-slice spec's section goes in its only slice (`implement-spec/references/finish.md` § The closing check)

</vertical-slice-rules>

Give each ticket its **blocking edges** — the other tickets that must complete before it can start. A ticket with no blockers can start immediately.

Give each ticket its **seams under test** — the public boundaries `/implement` will write its failing tests against (see the `tdd` skill for what a seam is). Name the interface, not the internals. Naming them here is what makes them the "pre-agreed seams" `/implement` needs, so implementation never starts without a place to put the red test.

**Wide refactors are the exception to vertical slicing.** A **wide refactor** is one mechanical change — rename a column, retype a shared symbol — whose **blast radius** fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green. Don't force it into a tracer bullet; sequence it as **expand–contract**. First expand: add the new form beside the old so nothing breaks. Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists. Finally contract: delete the old form once no caller remains, in a ticket blocked by every migrate batch. When even the batches can't stay green alone, keep the sequence but let them share an integration branch, and put the final verification in the last batch's PR — green is promised only there.

**A settled rename is the first ticket.** When the source settled a rename of something in the code, the rename is its own ticket, and every ticket that touches the renamed thing is blocked by it. A rename too wide for one ticket follows the wide-refactor rule above.

### 4. Show the breakdown

Print the proposed breakdown as a numbered list, then go straight on to step 5 and publish it. Do not ask the user anything and do not wait for approval: Chris answers every breakdown quiz with yes, and corrects a breakdown afterward by editing the published tickets. For each ticket, show:

- **Title**: short descriptive name
- **Blocked by**: which other tickets (if any) must complete first
- **What it delivers**: the end-to-end behaviour this ticket makes work
- **Seams under test**: the public boundaries its tests will be written against

### 5. Publish the tickets to the configured tracker

**A slice cut from a sweep audit carries the audit's findings.** Copy and re-check them for every slice before you publish the first one. Copy every finding the slice acts on from the sweep's `findings.jsonl` (the audit's report when it writes none), or from the audit record when the run folder is gone, into the ticket's `Audit findings` section: verbatim, each with the path of the file it names, inside a fence longer than any fence the finding holds. A row number, a finding id, "see the audit" or a pointer to a transcript is not a copy: the worker has only the ticket. Where your ruling on a finding differs from its recommendation, `What to build` states the ruling, and says it overrides the finding.

Then re-check each named file against the current tree: `git fetch origin`, and read the file as it stands on `origin/<default>`, the tree the worker branches from. A path missing there may be a rename: take the last commit that touched it (`git log -1 --format=%H origin/<default> -- <path>`) and read `git show -M --name-status <sha>`. A renamed file keeps its finding verbatim, with the new path beside it. A finding whose file was deleted, or that the file no longer shows, leaves the slice. A slice left with no finding and no other work is not published, and a ticket it blocked takes its blockers instead. A finding you cannot read from its source, or a fetch or file read that fails for any reason but a missing path, is not "gone": publish nothing and report it. Never write a finding from memory.

Publish the tickets. **How** depends on the tracker `/setup-matt-pocock-skills` configured — the tickets are the same either way, only the shape of the blocking edges changes:

- **Local files** → write one file per ticket under `.tickets/<feature-slug>/issues/<NN>-<slug>.md`, numbered from `01` in dependency order (blockers first). Each file's "Blocked by" lists the numbers/titles it depends on. Use the per-ticket file template below — one ticket per file, never a single combined file.
- **A real issue tracker (GitHub, Linear, …)** → publish one issue per ticket in dependency order (blockers first) so each ticket's blocking edges can reference real identifiers. Set the platform's **native blocking** / sub-issue relationship where it has one (on GitHub, `gh issue edit <n> --add-blocked-by <#>`) — and write the `## Blocked by` section **in addition to** it, never instead of it. When the source is a parent issue, link each published ticket as a child using the issue tracker doc's parent-linking convention **immediately after publishing it, before the next one** — a crash then leaves the parent with children, so a re-run stops at step 1's guard and lists them, where publishing all first and linking after leaves a parent with none and a re-run slices again and publishes a duplicate set. On GitHub, when the doc names none, the link is a native sub-issue: `gh issue create --repo <owner>/<repo> ... --parent <parent>`, or `gh issue edit <parent> --repo <owner>/<repo> --add-sub-issue <n>` for a ticket that already exists. A task list or a `Part of #<parent>` line alone leaves the parent with no children, and `implement-dispatch --spec` refuses it. Before labelling the parent, verify it reports the full ticket count as children, on a re-slice the new tickets beside the old ones (on GitHub, `gh issue view <parent> --repo <owner>/<repo> --json subIssues`). One window is left: a crash between publishing the first ticket and linking it leaves the parent with no children, and a re-run then slices again — when a run was interrupted, check the tracker for tickets already carrying this parent in their `## Parent` section before re-slicing, and report a count short of the plan to the user rather than re-slicing.

On a tracker, **never omit the `## Blocked by` section** — not on a tracker with native edges, and not on a ticket with no blockers, where it reads `None — can start immediately.` The frontier reader reads a ticket with neither native edges nor that section as **unblocked** (#2060), so an omitted section on a ticket that does have a blocker dispatches it before its prerequisite lands. Write the section in the grammar that reader parses — the heading exactly `Blocked by`, one bare `#NNN` per blocking issue in this repo, or the literal `None`. The grammar and what each answer means: `~/.agents/skills/implement-spec/references/frontier.md`.

Either way, give each ticket exactly one of three triage roles — its label on a tracker, its **Status** line in a local file: `ready-for-agent` when it is fully specified and an agent can build it unattended; `ready-for-human` when it is specified but a human builds it (a taste call, credentials, something the user wants to write themselves), or when it is a plain ticket (no spec parent) or the only slice of a one-slice spec (no integration branch) a worker can build but whose proof needs a live session or Chris's eye, so the live check is Chris's (`~/.agents/skills/flow/claude/WORKFLOW.md` § Auto mode and harness work); `needs-info` when it needs grilling first. A ticket genuinely too unclear to call is `needs-info`, with its body saying what is unclear. Never `needs-triage` — that role is for issues outside people open. Why: a ticket marked ready is dispatched as it stands, so one that still needs grilling must carry `needs-info` or it gets built before anyone grills it.

A slice of a multi-slice spec whose only human part is a live check is `ready-for-agent`, and carries that check as a "Live check after merge" item, written even when nobody asked for one. Why: nothing in a slice is live until the spec's integration PR merges, the run close collects the check after that, and `~/.agents/skills/implement-spec/references/finish.md` § The integration branch step 5 gives that one merge to Chris.

A `ready-for-human` slice is one a human builds, and it holds its whole spec out of `drain`: the spec is passed over while that slice is open (#2006).

Work the **frontier**: any ticket whose blockers are all done. For a purely linear chain that means top to bottom.

When the source was a tracker issue — a spec or plan these tickets now decompose — keep its `ready-for-agent` label and add `spec`. The `spec` label marks the issue as a parent reference for `/implement-spec`; plain `implement-dispatch` refuses a `spec`-labelled issue, so the label does not send an ordinary agent to build it unsliced. Leave the issue open as the tickets' parent reference; don't otherwise edit its contents.

**While any slice is `needs-info`, the parent is not `ready-for-agent`.** Give it `spec` and `needs-info`, and remove `ready-for-agent` (`gh issue edit <n> --repo <owner>/<repo> --add-label spec,needs-info --remove-label ready-for-agent`; a local `spec.md`'s `Status:` line reads `needs-info`). Once every slice is settled, swap the parent back to `ready-for-agent`. Why: a spec run never dispatches a `needs-info` slice, so its integration PR would close that slice unbuilt, and `drain` and a fresh `implement-dispatch --spec` both hold such a spec (`--resume` does not check) (#2333).

<local-ticket-template>

# <NN> — <Ticket title>

**TL;DR:** one or two sentences of plain English — what this ticket gets working, said so anyone (non-engineer included) understands it. No domain jargon, no coined terms, no glossary words that need a gloss. Everything below this line may use the project's full technical vocabulary freely.

**What to build:** the end-to-end behaviour this ticket makes work, from the user's perspective — not a layer-by-layer implementation list.

**Blocked by:** the numbers/titles of the tickets that gate this one, or "None — can start immediately".

**Seams under test:** the public boundaries the tests go against — the ones the breakdown named, so `/implement` writes its failing tests here without asking.

**Files:** the files and hub files this slice touches, by path.

**Audit findings:** each finding, verbatim in a fence, with its file path (a slice cut from a sweep audit only; step 5).

**Status:** the triage role step 5 chose — ready-for-agent, ready-for-human, or needs-info

- [ ] Acceptance criterion 1
- [ ] Acceptance criterion 2
- [ ] Live check after merge: <what to look at> (omit unless owed; see below the templates)

</local-ticket-template>

<issue-template>

## Parent

Exactly the line `Part of #<n>`, `<n>` being the parent issue's number in this repo, never `owner/repo#<n>` (if the source was an existing issue, otherwise omit this section).

## TL;DR

One or two sentences of plain English — what this ticket gets working, said so anyone (non-engineer included) understands it. No domain jargon, no coined terms, no glossary words that need a gloss. Every section below may use the project's full technical vocabulary freely.

## What to build

The end-to-end behaviour this ticket makes work, from the user's perspective — not layer-by-layer implementation.

## Files

- The files and hub files this slice touches, by path.

## Audit findings

Each finding, verbatim in a fence, with its file path (a slice cut from a sweep audit only, otherwise omit this section; step 5).

## Acceptance criteria

- [ ] Criterion 1
- [ ] Criterion 2
- [ ] Live check after merge: <what to look at> (omit unless owed; see below the templates)

## Blocked by

- A reference to each blocking ticket, or "None — can start immediately".

## Seams under test

- The public boundaries the tests go against — the ones the breakdown named, so `/implement` writes its failing tests here without asking.

</issue-template>

A live or by-eye check — asked for by the user or the spec, or owed because a slice's proof needs a live check (step 5) — is written as a "Live check after merge" item on the slice that makes it true, in those words: the run close collects only that form (`~/.agents/skills/implement-spec/references/run-close-live.md`).

In either form, name the files and hub files the slice touches: a spec run reads the paths a ticket names to keep colliding tickets apart. A hub file is a shared file the change reaches past one include hop; the closure stops after one hop, so a ticket that reaches one names it as a target (`~/.agents/skills/implement-spec/references/closure.md` § One hop). Give no line numbers and no code snippets — they go stale fast. A copied audit finding (step 5) stays as the audit wrote it, line numbers and snippets included. Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it and note briefly that it came from a prototype. Trim to the decision-rich parts — not a working demo, just the important bits.

Publishing local ticket files, and amending them later, both change tracked files in the working checkout. Commit and push them to main before the next `/implement` — that command branches from the pushed main, so an uncommitted ticket edit is either missing inside the worktree or duplicated into it, and a duplicate that then advances on the branch conflicts when the work ships.

Work the frontier one ticket at a time with `/implement`, clearing context between tickets. One exception: when the source was a tracker issue, step 5 labelled it `spec`, and its slices are never built as ordinary tickets. Start a run over the parent instead: `implement-dispatch --spec <n>`, or `/implement-spec <n>` typed in a session.

Once the tickets are published and verified, report to the user each ticket's number (or file) and the label it carries, and for each `needs-info` slice the open question, put to them as a question. Say when the parent was given `needs-info` and so waits on those answers. Name each finding and slice the step 5 re-check dropped, with what the tree showed.

When step 5 labelled a tracker issue `spec`, the report's last line is the one that starts the run in this session, on a line of its own with the real number, after a sentence saying that Chris types it (and, with a `needs-info` slice, only once its question is answered):

```
/implement-spec <n>
```

A source that was not a tracker issue gets no such line.

This skill ends with that report: it describes how a later session builds them, and nothing in this run dispatches, since Chris has not yet seen the tickets.
