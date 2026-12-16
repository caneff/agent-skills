---
name: implement-spec
description: "Drive one sliced spec as one run: dispatch its slices through the loop, with an exploration pass, an integration branch its slices land on, one spec-level review and fix round, and one integration PR to the default branch."
disable-model-invocation: true
---

One spec's slices, driven as one **run**. You are the **controller**: you
dispatch a worker per clump, rule on what comes back and merge it. The terms
are `~/.agents/skills/GLOSSARY.md`'s; a worker's own job is
[`implement`](~/.agents/skills/implement/SKILL.md). A queue of unrelated
tickets is `drain`'s, one bundle at a time. Parallel work exists only here.

## Prerequisite: the spec is sliced

A spec run needs slices: sub-issues of the spec, filed by `/to-tickets`. A
spec with none is not run. Slice it with `/to-tickets` first, or, when its
slices exist unlinked, link them as sub-issues. `implement-dispatch --spec`
refuses such a spec and prints the link command.

## The dispatcher

A run is started by a session or by `drain`, and it has its own `--slots`,
5 when omitted. Nothing debits them: the box rule (§ The loop step 7) is the
only bound across runs.

- **Started with `implement-dispatch --spec <n> --slots <k>`** from a session.
  That session is this run's controller, and the brief names it. This run
  reports, parks and escalates to it the way any worker does
  (`implement/SKILL.md` § Control), and a message these sections address to
  Chris goes to that session, which rules or relays.
- **Started by `drain`.** A controller named `drain` is no session
  (`drain` dispatches spec runs too, #1477):
  `implement/references/controller-variants.md` governs it, with the
  integration
  PR up and this run idle
  as its stop.
- **Started by typing `/implement-spec` in a session.** No controller sits
  above it. That session merges the integration PR by
  `implement/references/merge.md`, and reports to Chris directly. Its first
  step, before the exploration pass and `runfile.py start`, is the
  integration-branch command:

  ```
  implement-dispatch --repo <primary checkout> --spec <n> --branch-only
  ```

  It leaves `origin/spec-<n>` as `implement-dispatch --spec` would
  (`references/finish.md` § The integration branch), starting no session, and
  says which it did.
  A non-zero exit stops the run: report its reason.

Toward its slices it is always a controller: what one rules on
is `implement/SKILL.md` § Control, and the merge is
`implement/references/merge.md`.

## The exploration pass

One pass over the spec, before any slice is dispatched: what the spec's
decisions say, and what the code already does about each one. Its output is a
**summary** — one line per decision — plus whatever must reach Chris.

What reaches him is read by
[`contradictions.py`](contradictions.py), not by eye:

```
python3 implement-spec/contradictions.py <exploration.json>
```

A decision the code does not implement, that a ticket of this spec builds, is
**not yet built**, never a ruling for Chris; only "the code does this,
**differently**" escalates. One no slice builds is a gap in the slicing, for the
controller to close by filing. Where both readings fit, it is the first.

**Post the summary on the spec issue** before the first dispatch, so no slice
worker repeats the pass: `references/exploration.md` § The posted summary.

The three verdicts, that boundary, the input the reader takes, and the run
this rule came from: [`references/exploration.md`](references/exploration.md).

## The loop

The dispatch loop picks the next clumps, starts them, waits, and starts more as
slots free up (#779). Its mechanical steps are `loop.py`; why each rule reads
the way it does, with the evidence it came from:
[`references/loop.md`](references/loop.md).

**Where the controller runs.** A primary checkout's **default branch** — read
from `refs/remotes/origin/HEAD`, never assumed to be `main` — or the linked
worktree on this run's `spec-<n>` branch that `implement-dispatch --spec` makes.
It need not be the target repo's checkout: the loop addresses the target with
`--repo` on every tracker call. `python3 implement-spec/loop.py seat` refuses
any other linked worktree and says why, because inside one `/implement`'s
front-door rule reads the session as a **worker** and the same prompt would
start a build instead of a run. It refuses a detached HEAD and a non-default
branch too.

**Open the run.**

A brief ending `-- Resumed run:` (`implement-dispatch --spec <n> --resume`, which
`drain` starts in a spec's kept workspace after a stop, #2131) means this
run's file exists: find it under `~/.cache/spec-run/` (`runfile.py show
<run-id>`: its target repo is this checkout and its clumps are this spec's
slices) and take the resume path, never `runfile.py start`.

1. Take the seat (above), then `runfile.py start` the run with its slot
   budget (5 when `--slots` is omitted), the controller's own herdr
   agent name, and `--repo <primary checkout>`, required: the run's target,
   which every printed `implement-dispatch` command carries and
   `counts.py --repo` is checked against (§ Run state).
   Resuming an existing run instead:
   [`references/resume.md`](references/resume.md).
2. Read the frontier (this file's § The frontier) and clump **only the slices
   of this spec
   it reports clear, or reports `blocked` and a ruling waives** (§ Clumping,
   `references/rulings.md` § Waiving a hold): `closure.py --json` into the
   candidates
   file, never built by hand. `loop.py dispatch` reads no blocked-by edge, so a
   blocked slice in the candidates file is dispatched as if clear (#1542). That
   exploration is the run's **frozen** candidate set: a ticket filed while the
   run is going waits for the next run, with one exception — a ticket filed
   *during* the run **because the run is stuck on what it fixes**. You add
   that one yourself and name the clump it unblocks when you say so.
   `closure.py` has no append mode — run on one ticket it prints a
   one-clump list — so write that list to its own file and concatenate the
   two lists into the candidates file:
   `closure.py --json <repo-root> <n>=<paths> > <new>`, then
   `jq -s add <candidates> <new> > <candidates>.tmp && mv <candidates>.tmp <candidates>`.
   **The candidates file lives at
   `~/.cache/spec-run/<run-id>/candidates.json` and step 5's in-flight file at
   `~/.cache/spec-run/<run-id>/in-flight.json`** — `mkdir -p` the directory
   first, never `/tmp` (`references/run-file.md` § Why
   `~/.cache/spec-run/<run-id>.json` says why, and why a directory: a run id may
   contain dots, so a `<run-id>.candidates.json` could be another run's run
   file). The candidates file is the run's frozen set; a lost one is rebuilt by
   hand, as two runs found (#1896).

3. The **opening report** carries `closure.py`'s announcement line verbatim,
   so the reader can tell all three declaration states apart: a declared
   directive, a **declared None** — the repo has no include graph — and
   **silence**, where the hold reads only the files each candidate names. A
   controller reading "conservative" has to know which of the last two it
   got.

**Then, until the slices and the slots are both empty:**

4. **Recompute the frontier at each landing** and dispatch into every free
   slot. Refill is **continuous**: no waves, because a wave holds slots
   empty waiting for its slowest clump. A slice of the frozen set that the
   landing newly unblocks is clumped then and appended to the candidates
   file the way step 2 adds a ticket filed during the run; it was explored,
   so it is no ticket filed since (#1542).
5. **At each dispatch, re-resolve the closures** — the clump's own and
   every **in-flight** clump's, through `closure.py` against current
   `origin/spec-<n>` (`origin/<default>` for a one-slice spec), **one hop**.
   `closure.py` takes no ref and reads a working tree, so bring one current
   first and pass it as `<repo-root>`: the run's own `spec-<n>` workspace,
   after `git fetch origin && git merge --ff-only origin/spec-<n>`; for a
   one-slice spec, which has none, the primary checkout on the default
   branch, after `git merge --ff-only origin/<default>`; an in-flight clump's
   tickets and workspace come from the run
   file, its closure from that re-resolution, and the two together are
   `loop.py dispatch`'s `--in-flight`; its job record is in neither, and
   `--run <run-id>` is required, and dispatch reads it from the run file by
   the clump's lowest ticket, ignoring any `job` in the in-flight file.
   `loop.py dispatch` reads a clump the run file records as closed as not
   live, drops any candidate sharing a ticket with a clump there
   (`landed #<n>: skipped` if settled, else `in flight #<n>: skipped`),
   so the candidates file stays the frozen set and the run file is the
   progress, and then unions each unsettled in-flight workspace's real
   diff (`git diff --name-only` against `origin/spec-<n>`, or
   `origin/<default>` for a one-slice spec), its uncommitted edits and
   its untracked files into that closure (#1212, #1486), so a file the worker
   reached that no candidate list named still counts as an overlap; a diff it
   cannot read refuses the tick. A clump sharing a file with a
   live workspace, or with a clump picked earlier the same tick, is
   **dispatched anyway** (#2357, reversing the shared-file hold;
   `references/loop.md` § The overlap rule and what it costs):
   `loop.py dispatch` picks **widest closure first** so a wide clump does not
   sit behind narrow ones (#1026), and prints one `overlap` line per overlap
   naming the clump, the live workspace or earlier pick and the shared paths.
   Dispatching overlaps costs more conflicts in the merge tail, resolved by the
   later
   lander: on an `overlap` line, tell that worker the branch will move under
   it, to merge and rerun per `implement/references/merge-seam.md`. Only a
   hold request holds a clump (`references/rulings.md` § Holding a clump on a
   shared file), with a `held` line giving the reason. A run drains **out of
   ticket order**, because widest closure goes first.
6. **Full re-exploration fires on one trigger**: a landing whose diff touched
   a **hub** — a file two or more candidates' closures share
   (`loop.py hub`). Every other landing gets step 5 and nothing more.
7. **Box check before every dispatch** — `loop.py dispatch` runs it, so
   read neither `uptime` nor `free` for it. Pass it the committed `ulimit -v`
   GB as `--committed-gb`:
   the sum of the `ulimit -v` caps of the jobs now running on the box, 0 when
   none, not `free -g`'s `used`. `loop.py dispatch` weighs every
   worker the tick would start, takes only as many as the box has room for,
   and refuses outright when that is none. The **28** cap is on **Claude
   sessions**, subagents included, across the whole shared box, not this
   run's and **not OS processes**. What
   `loop.py` counts as a session, and what it falls back to when herdr cannot
   answer: `references/loop.md` § The box check. `--processes <n>` overrides
   both. A box it
   cannot measure by either counter, or a process listing no `claude` at all (the
   controller is one), is refused, never read as empty; pass `--processes`
   with a count you took. The ~**24 GB**
   ceiling is on the sum of the per-process `ulimit -v` caps. A slot the box
   cannot afford stays empty; that is not a reason to dispatch into it
   anyway. A slot is budgeted at its **peak**, not its steady state (#933):
   `references/loop.md` § The box check, and `loop.py dispatch` prints the
   `peak:` line that goes in the status line
   (`references/liveness-rules.md` § Liveness). `loop.py box --live <n>
   --committed-gb <g>` is the same check for a subagent you start outside a
   dispatch (a fix or review worker), `<n>` the workers already running.
8. **Dispatch in one call.** `loop.py dispatch --start subagent` (a spec with
   more than one slice) or `--start pane` (a one-slice spec) picks, and runs
   each pick's `implement-dispatch`, `--clump` and `--run` included; `pane`
   also registers each worker in the run file. A `subagent` pick is
   registered after its `Agent` call (`references/subagent-slice.md`).
   Dispatch and merge through
   `implement/references/dispatch.md` § Dispatch, what that
   `implement-dispatch` does and refuses;
   `implement/references/merge.md` § The merge,
   which merges and cleans up, is the controller's own step there. A dispatch
   that exits **69** is at a cap (the box's session cap, or the repo's declared worker cap), not a failure:
   register nothing, park nothing, and dispatch it again on the next tick.
   With no worker of this run live nothing wakes that tick, so start the wait
   in the background and end the turn; its completion, room or 30 minutes
   still full, is the tick:
   `job-run --name await-slot-<run-id> --timeout 0 -- implement-dispatch --repo <checkout> --await-slot`.
   When two in-flight branches turn out to touch
   the same files, the collision procedure, the closure defect it implies,
   and the rule that every outstanding worker question is answered **before**
   cleanup: [`references/merge-tail.md`](references/merge-tail.md). A clump
   the run file does not hold leaves step 1's resume nothing to re-announce
   to, so act on any `NOT registered` line. Record each clump that finishes with no landing of its own
   (its ticket found already fixed on `main`) with
   `runfile.py close <run-id> --clump <n> --reason <text>`, never
   a `land` at `main`'s tip (why, and the recovery when one was recorded:
   `references/run-file.md`). On each "PR up", one call runs the mechanical
   checks, `loop.py pr-check <run-id> --clump <n> --pr <n> --seam-run-at
   <sha>` (the report's `Seam run at:` line; leave the flag out when it has
   none), and record the PR with `runfile.py pr-up <run-id>
   --clump <n> --pr <n>` in the same turn, for `references/liveness-rules.md` §
   Liveness, so a
   restart can pick the run back up with nothing transcribed by hand. The
   controller clears the
   PR-up record with `runfile.py pr-up <run-id> --clump <n> --clear` whenever
   it hands findings back to the worker (a red seam's failure, or any ruling
   that sends it back to work), since the PR stays open through the fix round,
   and records it again on the next "PR up".

   Subagent behaviour question: before the docs, read
   `~/.agents/skills/docs/research/2026-12-13-pane-removal-feasibility.md`.

   **A slice runs as a subagent** (#2381), inside this session and with no
   pane: before dispatching a slice of a spec with more than one, read
   [`references/subagent-slice.md`](references/subagent-slice.md): it changes
   this step's lines. A one-slice spec's slice takes the pane path above.

9. **Wait on the wake, and sweep pane workers on an idle one** (a subagent
   has no pane, so a run of subagent slices has nothing to sweep). A
   `job-run` wake carries the end of the job's output: read no file for what
   it shows. The loop waits by being
   idle, never inside a tool call: a controller in one hears no worker until
   it returns. What it trusts while it waits, in rank order, and the bounded
   backstop it runs when it wakes with nothing else to do:
    `references/liveness-rules.md` § Liveness. A
   clump that cannot go on parks, and a run that parks twice with no landing
   between stops: `references/rulings.md` § Parking and escalation.
10. **When the last slice has landed**, finish the spec
    (`references/finish.md` § The integration branch), and
    **at run close send the closing report**
    (`references/finish.md` § The closing report).

## The frontier

Which slices a run may dispatch next — open, labelled, unclaimed, waiting on
nothing — is read by `frontier.py`, not by a regex at the call site: `python3
implement-spec/frontier.py <owner/repo> <label>` prints the `unblocked`,
`blocked`, `upstream`, `unresolved`, `spec`, `slice` and `stranded` buckets.
Native tracker dependencies first, the `## Blocked by` section as the
fallback.

A ticket whose parent carries `spec` and which nothing blocks reads as
`slice`, naming its parent, so **this run's candidates are the `slice` lines
naming this spec**, and every other line belongs to something else. A slice
with an open blocker stays `blocked` until a landing clears it; or `upstream`
if all landed on other specs' branches. A slice whose stated blockers cannot
be resolved is `unresolved`: never assumed clear. No `Blocked by` at all reads
as `unblocked`. Grammar: [`references/frontier.md`](references/frontier.md).

## Holds, parks and rulings

Before you waive or request a hold, park a clump, escalate, rule on a worker's
question or friction, or act on a ruling that changes the spec, read
[`references/rulings.md`](references/rulings.md).

## Clumping

Each slice is its own clump — one worker, one workspace, one PR (#1542, ruling
d; #1634, ruling 1). `closure.py` groups nothing. It resolves the files each
clump overlaps, from the include closure and not from the tickets' declared seams:
`python3 implement-spec/closure.py <repo-root> <n>=<path>[,<path>]...` prints
the mode and each clump with its **include closure**
(`references/closure.md` § Every candidate is its own clump); `--json` prints
the clump list `loop.py dispatch --candidates` reads. The repo declares its
include directive and its generator command in `AGENTS.md`; the resolver
follows that declaration one hop and **never runs the generator**. In a repo
that declares nothing the overlap reads only the files each candidate names, and
the run's **opening report carries the announcement line** the reader returns,
so a controller can see which of the three modes it got. An in-flight clump's
file set is wider than its closure by the time a dispatch reads it: § The loop
step 5 unions in its workspace's real diff. What the overlap check cannot see,
the grammar and evidence:
[`references/closure.md`](references/closure.md).

## Run state

A run's state is **one JSON file per run** at `~/.cache/spec-run/<run-id>.json`,
read and written by `runfile.py` — not the controller's context, and
not a per-repo log. It holds the run id, the slot budget (default 5, set by
`runfile.py start --slots <k>`), the controller's herdr agent name, the target
repo
(`runfile.py start --repo <checkout>`, recorded as the absolute path of its
primary checkout, so a linked worktree names the same target; a
run file from before the field makes `loop.py dispatch` and `counts.py
--repo` refuse, since a missing target must not read as no check), and
per clump its ticket list, workspace, worker's herdr agent name, the
parallel job its worker has out (`references/liveness-rules.md` § Liveness) and
squash sha once it
lands. `runfile.py resume <run-id> --live
<names> --controller <my agent name>` reads it back and splits the clumps into
the live workers to **re-announce** the controller to, the vanished ones to
reconcile by hand, and the landings already banked — the live names read off
the machine, never off the file.

Workers are addressed by herdr agent name. The contract, the JSON shape and the
resume procedure: [`references/run-file.md`](references/run-file.md).

## Liveness

While workers are out the controller waits idle. Before acting on a silence, a
stop alert or a worker's parallel job, read
[`references/liveness-rules.md`](references/liveness-rules.md).

## Finishing the run

When the last slice has landed, when a run stops, and before a one-slice spec's
slice is dispatched, read [`references/finish.md`](references/finish.md): the
integration branch, the closing check, the spec-level review and the closing
report.

## The friction log

A friction point the controller hits — a harness refusal, a rule that cost a
turn, a tool that misreported — is one line appended to the one log,
`docs/agents/friction-log.md` in this skills repo (`~/.agents/skills`),
whichever repo the run targets, and never a ticket of its own. Each line is
committed on its own with the subject `friction: <what happened>`; the line
itself is date, repo, what happened, what it cost (ADR 0005). The weekly retro
reads the log; a point becomes a ticket only on its second occurrence, and
then through the search-before-filing rule in `flow/claude/WORKFLOW.md` § Before
filing a ticket. The line
is a docs-only change and ships on the default branch the way any non-code
edit does.

## What the controller says to Chris

Only two things reach Chris: a decision that is contested or cannot be undone,
restated in full (the number, the options and the recommendation, never "as
above"), and the one closing report. A routine reversible choice is applied on
the controller's recommendation and listed in the closing report. A worker's
idle or stop notice and its "PR up" are never relayed, and a duplicate idle
notification gets no reply at all. The one hand-off is the merge line of a
`ready-for-human` ticket or a one-way PR, which Chris merges himself
(`implement/references/merge.md`).
