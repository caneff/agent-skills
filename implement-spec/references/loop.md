# The loop: why each rule reads the way it does

`implement-spec/SKILL.md` § The loop: that is the step list. This file is the
evidence
behind it — what a run got wrong by hand, and what the rule costs when it is
read the other way. `implement-spec/loop.py` is the reader that applies the
mechanical half.

## Where the controller sits

The loop refuses to run from a linked worktree, and says so. Inside one,
`/implement`'s front-door rule reads the session as a **worker**: the same
prompt that starts a controller starts a build instead, on the branch that
worktree holds. The one linked worktree it accepts is the `spec-<n>` branch
`implement-dispatch --spec <n>` makes for the `implement-spec` run,
which is a controller's by construction (#1312). The check is
`--absolute-git-dir` against `--git-common-dir`, not the path's spelling, and
the branch is checked against `refs/remotes/origin/HEAD` rather than against
`main` — a repo whose default branch is `trunk` is a checkout, not an
exception.

The checkout the controller sits in need not hold the repo the run targets. A
run against `caneff/sudokumaker-custom-constraints` is driven perfectly well
from `agent-skills`'s default branch; every tracker call carries `--repo`. The
seat is about which door the session came in by, nothing else.

## Why the candidate set is frozen

The initial exploration covers the **whole queue** — every open, labelled
ticket the run can reach, not the first wave's worth. That is the expensive
step, and it is the step that makes the closures comparable: a clump resolved
against one repo scan can be checked against every other candidate, and a
candidate explored later cannot.

So the set is frozen once it is explored, and it stays frozen as clumps land:
`loop.py dispatch` skips a candidate the run file records as landed, closed
or still in flight rather than expecting the file to be pruned (#1313,
#2623). A ticket filed while the run is going does not join it; the run
drains what it explored, and the next run takes the rest. Growing the set mid-run means re-resolving every closure
against a new member, which is the full re-exploration below, for a ticket
nobody is waiting on.

The one exception is a ticket filed **during** the run *because the run is
stuck on what it fixes* — a blocker discovered by a worker, filed so it can
be built. That one is dispatched into the run, and the controller names the
clump it unblocks when it adds it: the exception exists for a run that
cannot finish otherwise, and an unnamed one is how it would quietly
become "any ticket filed today".

## Why refill is continuous

A wave holds slots empty waiting for its slowest member. On #781 a clump
parked for hours mid-rebase, and every slot behind it in that wave sat idle
until someone noticed. Continuous refill has no wave to belong to: at each
landing the frontier is recomputed and every free slot is filled from it.

## Closure freshness, and the hub landing

At each dispatch the closures are re-resolved against current
`origin/spec-<n>` (`origin/<default>` for a one-slice spec) —
**one hop**, `closure.py`'s declared ceiling — the candidate's own and every
in-flight clump's, since the run file stores a clump's tickets and workspace
but no closure, and a closure stored at claim time is exactly what goes
stale. The two are what `loop.py dispatch` reads as `--in-flight`; the job
record comes from the run file through the required `--run <run-id>`. The
closure is only what the ticket's named files reach, so dispatch also unions
each unsettled in-flight workspace's `git diff --name-only
origin/<default>...HEAD`, uncommitted edits and untracked files into it
(#1212): on burn-trs-2026-09-27 two workers ran concurrently in files no
candidate list named. A slice workspace (its branch's recorded
`branch.<name>.base` reads `spec-<p>`) is diffed against `origin/spec-<p>`
instead (#1486), since its branch already holds every slice landed there;
if that ref is gone the tick refuses. An unreadable diff refuses the tick
rather than reading
as no change; `--no-workspace-diff` exists for fixtures without real
checkouts and a controller never passes it. That is cheap and it is enough
for the one question a dispatch asks: does *this* clump collide with anyone
live?

A **full** re-exploration is a different question, and it fires on one
trigger: a landing whose diff touched a **hub** — a file two or more
candidates' closures share. That is when other candidates' closures change,
because the file they all close over just moved. A landing that touched no
hub changes no other candidate's answer, so re-exploring after it spends the
exploration budget for an answer that is already on file.

`holds.hubs` reads a hub as a file in two or more closures. A file in exactly
one closure is not a hub however central it looks: nothing else in the queue
closes over it.

## The overlap rule and what it costs

A clump whose closure overlaps a live workspace's closure is **dispatched
anyway** (#2357). It used to be held off the frontier, so no worker would edit
a file another held; that left slots empty. `docs/agents/friction-log.md` has
16 entries where a hold idled slots and one where a conflict between slices
cost real time, and the standing rule is never to hold work back to avoid a
rebase or a small conflict. The cost of the new default: more conflicts in the
merge tail, resolved by the later lander, whose worker merges the integration
branch and reruns. `loop.py dispatch` says each overlap with an `overlap` line
(clump, the live workspace or earlier pick, the shared paths), so the
controller can tell that worker. Overlap (`holds.overlap`) is one rule for a
live workspace and for a clump picked earlier the same tick: a shared file, or
a file under a directory the other clump names.

**A hold request** is the only thing that holds a clump on an overlap: a
ruling asks for it per ticket (`implement-spec/references/rulings.md` § Holding
a
clump on a shared file), and the clump is then held exactly as every clump used
to be,
its `held` line naming the reason.

Among what is left, `picks` offers the free slots **widest closure first**
(#1026, grill Q12): a sweep ticket touching many files would otherwise go out
mid-run, once the frontier finally admits it, and hold most of the queue's
files for its whole run. Sorted before the same-tick guard walks the list, so
a wide clump is offered a slot ahead of narrower ones instead of sitting
behind them in ticket order.

The cost: a run drains out of ticket order, because the wide clump goes
first. With a hold requested on the narrower clumps, a slot can also go
unfilled that ticket order would have filled: the same-tick guard holds them
over the wide clump's file until the next landing.

A shared **parent directory** does not hold (#1695, reversing #1342's
directory hold): it ran spec runs one slice at a time on 3 to 5 slots, the
worst about 7½ hours serially with four slots idle. Only a shared file
overlaps, and a directory a ticket *names* overlaps the files under it
(#1406): a clump listing `examples/hit-counts` beside a live worker editing
`examples/hit-counts/build_size.py` is named as an overlap (spec-649-smcc). The cost: a ticket body
names fewer files than its diff reaches, so two clumps naming disjoint files
in one directory can still collide in the merge tail, as #1342 saw. That
conflict is the worker's to resolve on rebase; the idle slots were the larger
cost.

**The closure cap** (#1981). A closure that covers more than a quarter of the
repo's tracked source files stops holding on all of them: `loop.py dispatch`
reads such a clump's own `files` instead and prints one `closure cap applied`
line naming it. twitch-rules-scroller's one-hop closure covered most of a flat
tree, so the hold kept nearly every other slice back and a run went near-serial
for about two hours. The cost: a capped clump no longer holds the importers of
its files, so a collision the closure would have named surfaces in the merge
tail instead. Candidates and live clumps are both capped. When git cannot count
the source files, the line says the cap was not applied.

**A waiver** (#2364) was the way past the old hold, per ticket and only on a
ruling. #2357 made the pass the default, because the hold kept most of a
spec's slices off the free slots when one shared file or one wide include
directive sat in many closures. The open-blocker waiver is unchanged
(`implement-spec/references/rulings.md` § Waiving a hold);
`references/run-file.md` says
what becomes of an older `shared-file` waiver.

Two consequences, which a run with hold requests still has:

- **A run drains out of ticket order.** From the #781 burn: after `#453`
  landed, the obvious next candidates were `#452`, `#457` and `#458` — all
  three in the `examples/_shared/line-kind.js` include family, the same
  family holding parked `#455`. The slot went to `#501` instead, outside
  `examples/` entirely. A reader who expects ascending ticket numbers reads
  that as a bug.
- **One parked worker can hold a whole family.** With hold requests on a
  repo with one hot shared file, every requested candidate in that family
  stays off the frontier until the worker holding it lands. The fix is to
  land or park-and-reconcile the holder, or drop the request by ruling.

## The box check

Two readings, `uptime` and `free -g`, before **every** dispatch, against the
two caps `flow/claude/OPERATIONS.md` sets and `box_caps.box_check` holds
as its constants — a process count over the shared box, and the sum of the
per-process `ulimit -v` caps. The numbers live there, once. Two WSL crashes
forced PC restarts when the caps summed to nearly three times the budget.
`box_check` returns every refusal, not the first, so a controller fixes one
thing and is not refused twice, and `loop.py dispatch` requires both readings
rather than taking them as optional flags: an optional one is the step a
controller forgets.

The process cap charges a slot at its **peak** — one worker plus its review
fan-out, `SLOT_PEAK_PROCESSES` in `implement-spec/box_caps.py` — not the one
process it is between reviews (#933): each new worker costs the peak, and
each live worker keeps the peak less one in reserve.

The count that gates the cap is herdr's **working panes plus unlisted
claude pids** (`herdr agent list`; every `agent_status` counts except
`idle` and `done`, so a pane with no status or one herdr hasn't grown a
name for yet fails closed as working rather than reading as neither —
equality against the literal `"working"` let such a pane vanish from the
count, a second-model review finding), not every `claude` process on the box
read as one flat total: an idle or done pane costs no cores, and counting it
held a run to fewer live workers than the box actually had room for
(#1075). Like `ps`, herdr counts by pane — one
entry per Claude session, a review fan-out's subagents folded into that
entry rather than listed on their own — so a *foreign* controller's own
review fan-out is not visible as extra herdr entries. What the first
version of this fix (#1075's original build) missed is that those
subagents are still real `claude` processes `ps` sees: `count_working_
herdr_agents` matches each herdr pane to a pid through the sessions
registry (`~/.claude/sessions/<pid>.json`, the same resolution
`resolve-controller` does), validated against `/proc/<pid>/stat`'s own
start time the same way `worker-alert-lib.sh` and `resolve-controller`
do — a pid recycles, so a registry record surviving a WSL restart or an
ordinary pid reuse can name a pid now held by a live, unrelated process,
and a match on the name alone let that stale record silently claim the
live process's pid, dropping it out of `unlisted` while the record's own
(often idle) status counted nothing for it (second-model review finding on
9391bd8) — and adds every `claude` pid that matches no pane — a subagent
or a headless run — to the count, fail-closed, the same
way a herdr pane whose own session cannot be resolved is. A herdr listing
that is empty, or that resolves to none of the box's actual pids while
`claude` processes exist, is not read as an idle box: herdr's registry
reads as broken, and the count refuses the same way an all-idle `ps`
listing does. `agents.py` falls back to a flat process count (`ps -eo comm=
| grep -cx claude`, by command name, never a substring of the command line,
which overcounted 2x) only when herdr or the pid match cannot be taken at
all, and the refusal names which counter it used. The `peak:` line prints
the working and unlisted split beside the total, so a controller can see
what came from panes and what came from unlisted pids.

`ps | wc -l` is no counter either: an idle WSL box holds about 190 OS
processes, so it refuses every dispatch. `pgrep -f claude` also matches plugin
scripts and hook shims.

Before every dispatch, not once at the start: the box is shared, and the
process that puts it over the cap is as likely to be another agent's as this
run's.

## The commands four runs never called

The count behind #2861 (`docs/research/2026-12-15-spec-controller-token-share.md`)
found no call of four:

- `loop.py box`: `loop.py dispatch` runs the same check. Step 7 asked for
  `uptime` and `free` by hand and named `box` only in passing.
- `loop.py sweep`: it probes herdr panes, and every slice of those runs was a
  subagent, which it reports `not probed`. It is for pane workers.
- `loop.py landing`: only `merge-tail.md` named it, not the step a controller
  was on. `loop.py tail` now holds its gate.
- `runfile.py resume`: the restart path, and those runs had no restart.

## What resume owes each worker

A WSL restart renames every Claude session, and every worker's brief
names its controller in `--controller "<name>"`, a session name that a restart
invalidates when the controller had no herdr agent name. So on resume the
controller re-announces
itself — **exactly one message per live, unsettled worker**, which is
`runfile.reconcile`'s `announce` bucket and only that one. A landed or
closed clump's worker is finished however its agent looks. A vanished one is
reconciled or
re-dispatched by hand; messaging an agent nobody can find is not reconciliation.

The controller sends these itself: sending is `SendMessage`, which a Python
module cannot call, and no function stands between the `announce` bucket and
the send. The procedure, the message and what an unreached worker means are
stated once, in `SKILL.md`'s step 1; this section keeps only the why. An
unreached worker is named rather than left silently addressing a controller
that no longer exists.

The run file keys each worker by its **herdr agent name**. That name is the
durable key and not an address — the controller runs
`resolve-controller <herdr agent name>` immediately before each send, the
same resolution `implement-dispatch` does for the controller (#923), and
sends to what it prints. Skipping the resolve once sent a resumed
controller's re-announcement to no worker (#1013). Nothing is sent to a
guess. The message names the controller the same way, by the herdr agent
name the run file holds: a session name put there would re-point every
worker at a name the next restart invalidates. A resolved address
written into the run file is what aged and broke the last trial.
