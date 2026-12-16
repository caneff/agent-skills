# The `drain` contract

`drain.py [--repo <path>] [--once] [--max <n>] [--bundle-max <k>]
[--anchor <n>]`: work the `ready-for-agent` queue unattended, serially, one PR
at a time.

The **anchor** is the oldest unblocked ready ticket (`implement-spec/frontier.py`)
or clear spec parent, whichever has the lower number, or, for the first bundle
drain picks, the ticket or spec `--anchor <n>` names (refused unless `<n>` is
open, ready, unblocked and without a kept workspace; a resumed bundle goes
first and the anchor waits for the next pick). Tickets numbered
below the anchor never join its bundle, because the worker's branch and herdr
agent are named for the lowest ticket of a bundle.

`drain` leaves a `drain anchor:` comment on it, has one headless one-turn
`claude -p` session choose the **bundle** (the other unblocked ready tickets it
would naturally fix in the same PR, at most `--bundle-max` in all; the anchor
alone, with a `drain chooser:` comment saying why, when the session fails),
records the choice in a `drain bundle: <tickets> (of <k> candidates)` comment,
singles included, and starts the bundle through `implement-dispatch`, the one
dispatch path. A plain bundle's worker is a background subagent of the repo's
**host session**, spec #2583: `drain` starts a run file `drain-<anchor>` and runs
`implement-dispatch --subagent --run drain-<anchor>`, which claims and prints the worker's prompt;
it ensures the host session, the herdr agent `<repo-short>-host` (a `claude` it starts
in a new tab of the repo's herdr workspace when none is there), and hands it that prompt as one
`herdr agent prompt`. The host makes the `Agent` call (isolation worktree, in the
background) and registers the clump in the run file with the worker's agent id. A spec
parent is handed to the same session as a spec run (below). A dispatch
refused at a cap (the box's session cap or the repo's declared worker cap,
#2152, #2212) is waited out: a `waiting:` line, then the dispatch again once
`implement-dispatch --await-slot` returns. A headless build cannot wait on its reviewers, which
is an exit in `-p` mode, so the worker is an ordinary interactive one and `drain` waits for it:
its PR appears and its host session goes idle, under a three-hour wall clock. A plain bundle's
state is read from the run file and the PR, never from a worker pane: it is `working` while a
subagent clump of the bundle in a run file of this checkout has live work in its worktree
(below), and otherwise it is the host session's own herdr status, with the host gone counting as
the worker gone. A host session that sits idle or blocked with no PR and no live work in the
bundle's worktree for half an hour has stalled (the ticket's own evidence of a healthy wait on a
reviewer is 22 minutes), unless it is idle beside live work of its own, which restarts the half
hour: a `job-run` job (#1715), or a Bash tool background shell at most 10 minutes old (#2350). A
worker idle with no PR past it, plain or spec run, is prompted once through herdr (a `resumed:`
line; for a plain bundle the prompt goes to the host session, which `SendMessage`s the worker
named by `runfile.py resume`) and gets the half hour again; idle again is a failed build with no
second nudge (#1710,
#2151). A resume prompt that fails counts as that one try. A blocked one is not
resumed or nudged: it is handed over once the grace has passed. `drain` does no directory or closure
grouping.

A **spec parent** is a bundle of its own (#1477). The frontier's `spec` bucket holds the parents
`implement-dispatch --spec` accepts (`ready-for-agent`, not claimed, not blocked), so only they
anchor: a spec without the ready label, or one a session already runs, leaves its slices
unbuilt, as a slice never is built as a lone ticket. `drain` hands it to the host session with
no chooser, since the spec's slices are its bundle: it runs `implement-dispatch --spec <n>
--branch-only` (the integration branch), claims the spec under the claim lock, makes its
`spec-<n>` workspace, and types the host session `/implement-spec <n> --slots 5 --controller
"drain"`, after `implement-dispatch --await-slot --spec <n>` returns, so the spec-run and box
caps hold as for a dispatched run (#2152). This is a stopgap (#2865, ruling 4). A spec with no
unblocked slice on the frontier (none at all, or every one blocked, a blocker in another repo
included) never anchors: it is a `passed over:` line naming its blocked slices and their
blockers, since its run would open with nothing to build and end idle with no PR (#1974). So
does a spec with any open slice labelled `ready-for-human` or `needs-info`, blocked or not and
with or without `ready-for-agent` (`--anchor` on it included). A `ready-for-human` slice's PR
needs Chris's merge and `drain` has no controller session to hand it to, so the run would idle
and be handed to Chris as a failed build (#2006). A `needs-info` slice is never dispatched, so
the run's integration PR would close it unbuilt (#2333). Either is a `passed over: #<spec> slice
#<n> is <label>` line (`slices #<n>, #<m> are <label>` for several, the two labels joined by `;
`). Waiting on Chris would hold the serial queue on a person. A spec with a blocked slice that
waits on a slice of another spec, merged into that spec's `spec-<m>` branch and not yet on main,
anchors only after spec #<m>:
#<m> is anchored first when it is startable, else the spec is a `passed over:` line naming #<m>
and its branch, since nothing else lands that blocker (#2166). When nothing else is startable, a
`waiting:` line names each spec whose slices are ready but which `drain` cannot start. The spec
run is the worker: the host session, workspace and branch `spec-<n>`, and it drives its slices
itself (`implement-spec/SKILL.md`). Its stop is the integration PR up and the host session idle,
and the wait differs in two ways: the half-hour idle grace does not run while a slice worker is
`working` or idle beside live work in its workspace, the one resume also prompts each idle slice
worker with no PR (#2350), the wall clock is twelve hours (`SPEC_WALL_CLOCK_SECONDS`), and the
PR must close the spec and may close any number of its slices (a ticket whose parent is the
spec), with no `--bundle-max` cap, since the spec's size is its own. A failed spec run is handed
to Chris with the spec, its claimed slices and every pane of the slices closed; the host session
stays up. A spec with one slice has no integration branch and no `spec-<n>` PR: its run lands
the slice itself, and `drain` reports the spec as landed with no PR, its own PR check never
having run. A spec run is waited on with the slices it claims, and a spec closed with no PR is
recorded with them, each counted toward `--max`; a slice still claimed when its spec closes is a
failed build, handed to Chris with its pane closed (#2302). `--anchor` on a spec that waits on
an upstream spec is refused, and a wanted anchor whose dispatch exits 75 or is lost stops the
drain rather than building another ticket (#2301). `--max` stops the loop after that many
tickets (a bundle counts all of its tickets); `--once` stops after one bundle.

A PR whose body does not call its door two-way (`pr_settle.door_refusal`, #2424)
is not merged, except a slice PR into a spec's `spec-<p>` branch: the
integration PR carries the door (`implement-spec/references/finish.md` step 5,
#2503). A PR held for its door is, once the checks below pass, handed to Chris
with that reason and the merge, deploy and cleanup lines, with no retry. Nothing failed,
so it ends a run of failures, as a merge does.

Then it checks (the PR is not draft, CLEAN once `implement/pr_settle.py` has waited out UNKNOWN
and running checks (#1526), closes the anchor within the bundle cap, and the repo's per-change
command passes on the PR merged into current main), squash-merges, runs `merge-cleanup` (which
closes the worker's pane; for a plain bundle's subagent it first records the merged PR on the
clump with `runfile.py pr-up`, or closes the clump when every ticket closed with no PR, since
`merge-cleanup` refuses a subagent its run file shows working, and passes `--unlock-agent <agent
id>` for the locked isolation worktree), and returns any ticket the worker claimed but the PR
did not close to the queue. The per-change command is what `implement/selector_check.py command`
reads from current main's `AGENTS.md` § End-to-end seam, never the merged tree's, so a PR that
edits that section does not choose its own gate: its `Narrowed` command, else its `Seam`
(#1597). It runs on every merge but one the worker's green run already covered: the PR body's
`Seam run at: <sha>` line names the head, current main is in that head, and the seam section is
unchanged and declares a command. That merge skips the run with a `seam rerun skipped:` comment
on the PR, the lane's merge step's #1616 skip (#1949). A main that moved by the fetch before the
merge is checked again. A run that happens has `TESTS_JOBS` at most `SEAM_JOBS`, and a repo that
declares a `Narrowed` line gets that run's listing, or `not checked` with nothing run where the
section names no command that only lists (#2240), as one `selector:` comment on the PR, posted
before the command, as the lane's merge step does (#1593). Each run writes `<branch>-seam.log`
in the log directory (an extra run, `<branch>-seam-extra-<i>.log`), over the last one. A failed
run's log, `DEFER_EXIT` apart, is also copied beside it as `...-red-<k>.log`, the first `k` not
taken (#2803); a `seam failed: log kept at <path>` progress line names the copy, and so does a
failure reason that names a log. A run that exits non-zero, `DEFER_EXIT` apart, is compared with
the same command on main (#2622, `main_red.py`), the extra runs' included: a red scenario on
main must not read as the PR's break. main's run is current main plus one commit marking each
path the PR changes as changed (the executable bit set, or one newline on a file that already
has it), so a command narrowed by the diff selects there what it selected on the PR; a path the
PR adds is not on main. A check that reads file modes or trailing blank lines can go red from
the mark itself. The two outputs' `FAIL <name>` and `PASS <name>` lines split the PR's failures
into `already red on main <sha>:`, `red only on the PR:` and `main's run did not report:` (main
is red, and the name is on neither line). A main run that cannot be made, exits `DEFER_EXIT`,
126 or 127, or exits non-zero with no `FAIL` or `PASS` line at all, reads `main not checked:`,
never a pass and never a red main; the last of these says main may be red, since a gate that
prints neither word (pytest's `FAILED`) lands there. An exit 0 is main passing, result lines or
none. A second try reuses a run already made. The split is part of the failure's reason, and
nothing about the gate changes: a red PR never merges. A section that declares no command merges
nothing. No full seam runs in drain: the nightly backstop (`backstop/`) is the only full run. A
section that names an **extra run** (#2211; `implement-spec/references/closing-ticket.md` words
one) also gets one headless `claude -p` call saying which the PR's diff triggers, read from
current main's section; a command the PR body's `Extra run at:` lines name is owed besides. Each
one owed runs on the PR merged into main, after the per-change command or its skip, and is named
in an `extra run passed:` comment, unless the skip covers it and the body's line vouches for it
(`selector_check.py extra-ran`,
#2066): then the skip comment names it. A red one is a failed build and a
`DEFER_EXIT` one defers the PR, as the per-change run's do. A judge that
fails, times out or answers unreadably, or names a command no extra-run block
holds, hands the PR to Chris at once, never merges it.
A run that exits `DEFER_EXIT` (75, the code `drain/SKILL.md` § The seam's
exit codes reserves for repos) defers the PR rather than failing it (#2035):
the PR, its worker and its claims stay as they are, one `deferred: <the
command's last output line>` comment on the PR is posted or edited to match,
`bundle ended: <tickets>  deferred: <line>` goes to the progress file, and
the loop moves on. A deferral is no failure and counts toward neither `--max`
nor `--once`. After each later bundle that ends any other way, every deferred
PR is resumed and checked again; one still deferred when the drain ends is
listed under `deferred:` in the summary, and the next drain resumes it as it
resumes any anchored ticket. A drain that ends on a reached limit (`--once`,
`--max`) leaves its deferred PRs to the next drain without that retry, and a
deferred PR merged or closed by hand before the summary is dropped from it.
A repo that declares a `Visual` command and `Visual paths` in that section (#2087; grammar in
`implement-spec/references/closing-ticket.md`, read from current main, never the PR's tree)
gets a visual check after the seam is green and before the merge, on a PR whose diff touches
one of those paths. `drain` runs the command on current main and on the PR merged into it, each
in a scratch worktree, and pairs the images by file name: a repo's command renders each
surface in every theme it declares, so a pair is one surface in one theme. One headless
`claude -p` call (the chooser's mechanism and mode; `visual.py` has the prompt and the
reading) gets each pair's two paths, the closed tickets' text and the PR's "What changed",
and answers a verdict per pair. Every pair `pass` merges. Anything else hands the PR to Chris
at once, with no retry and nothing sent to the worker: the `handed to Chris:` reason carries
the judge's lines and the directories holding the base and head images
(`<log dir>/visual/<branch>/{base,head}`, the same file names in each). A pair the judge left
unanswered or answered unreadably, a surface only one side rendered, a command that failed or
wrote no image, a judge that failed or timed out, a declaration that cannot be read, a ticket
that cannot be read and verdicts that cannot be posted are all handed over the same way, never
merged. The verdicts go on the PR as one `visual check:` comment and into the progress file as
`visual #<n>: <name>: <verdict>; ...`. A repo with no `Visual` line, or a PR touching no visual
path, merges as before and says `visual #<n>: no visual check declared` or `no visual path
touched`. Main is not re-read after the check, so a merge onto a main that moved since was
judged against the older one.
`implement/references/merge-visual.md` § The merge-time screenshot gate, is
the interactive
lanes' version, which a controller judges by eye.
After each merge, before the next bundle starts, a repo that declares a
`- **Deploy**: `<command>`` line in that section (#1726; `{before}` is
current main's sha just before the merge) has the primary checkout
fast-forwarded and the command run there, read from main after the merge.
`deploy <tickets>: `<command>` -> exit <n>` and the last 15 output lines
(`deploy output: ...`) go to the progress file. A non-zero exit, a timeout, a
checkout that cannot fast-forward or a declaration that cannot be read ends the
drain with `stopped: deploy ...` naming the merged PR; merges already made stay
merged. An output line starting with the repo's `- **Owed marker**: `<text>``
(backticked, any number) or the default `owed:` is carried into the summary
as `    deploy: <line>` under its merged ticket. A repo with no `Deploy` line runs
nothing and prints nothing more.
A drain that stops mid-spec (a failed GitHub call, herdr down, a kill) leaves the spec
`in-progress` with its `drain anchor:` note and its `spec-<n>` workspace and run file
kept, and no pane; the next drain takes it up first (#2131). A resumed spec whose
kept workspace has no run (the host session gone or idle, no slice working, no PR) is not a gone
worker: drain types the host session (started first when it is gone) the spec run's brief with
`-- Resumed run:` on its end, which tells the run to reopen its run file (`runfile.py resume`), and
waits for it as for any run. That hand-over is the one try the resume gets: if it fails, it stops
the drain (the bundle stays resumable, and counts toward no handoff), and a restarted run that then
ends with no PR is handed over as any failed build is.

A host session gone mid-bundle is started again once and handed the run file:
[`HOST.md`](HOST.md). A PR whose settle fails only on a failed check first has that check's
Actions runs re-run once (`gh run rerun <run> --failed`, #2403), since a runner fault (a failed
apt fetch) is a red check with no code failure: drain logs `re-ran failed checks on <pr>: run
<id>` and settles again, and only a check still red is a failed bundle. One re-run per head sha;
a failed check with no Actions run behind it is a failed bundle at once. A bundle that fails,
other than idle or blocked with no PR (the resume was its try), is given one more try by
prompting the same worker with the reason (waiting for it to start working before it looks
again); a second failure closes the pane of each slice worker of a spec run (a plain bundle's
subagent has none, and the host session stays up), labels the anchor and every claimed ticket
`ready-for-human`, keeps the worktree, and the loop moves on. The comment gives the last failure
and, under `What was tried:`, one line per try (#2631): how it was run, the commits the worker
added in it, drain's resume prompt or re-run of a failed check, and what it ended on. A ticket
whose workspace is kept is never picked again until that workspace is removed: `implement-<n>`,
or a plain bundle's unsettled subagent clump's isolation worktree
(`.claude/worktrees/agent-<id>`), which the hand-over comment names; a run file that cannot be
read keeps the ticket too. Readied again after a hand-over, the branch is moved aside as
`attempt-<n>-<k>` and the subagent clump closed, its locked worktree left where it is. Two
bundles in a row handed to Chris stop the loop instead: that is the environment failing (auth,
quota, herdr), not the tickets, unless one of those bundles has a failure already red on main,
when the stop line names those and the PRs' own. A spec run's worker brief names the controller
`drain`, which no session bears; a plain bundle's names `subagent`, whose "PR up" is the
worker's return to the host session, where nothing reads it: `drain` reads the PR. What a worker
does then is in `implement/references/controller-variants.md` § Controller variants: no
messages, no job notices, "PR up" is its stop. `drain` waits for that stop.

Progress is one flushed line per event on stdout, which `job-run` copies into the run's progress
file as it happens: `bundle started: #<n> <title>; ... host session <repo-short>-host` when a
bundle's worker exists, `bundle ended: #<n> ... merged <pr> <sha>` or `... handed to Chris:
<reason>` or `... deferred: <line>` or `... stopped: <reason>` when it ends, then the summary.
Before the first bundle, one `unresolved at start: #<n> <title>  <why>` per ready ticket whose
`Blocked by` cannot be read (one with none at all reads as unblocked), worded as its `passed
over:` line; the run goes on without it. A ticket the worker closed with no PR is recorded as
what closed it, from its `closed` event: `(landed on main, no PR)` with that commit's sha, or
with the sha of the main commit whose message says `Closes #<n>` when a hand closed it after the
trailer did not fire; `moot (closed, no PR)` with no sha when neither exists; or an unverified
close with the reason, never as main's tip. This drain's last lines are one `passed over: #<n>
<why>` per ready ticket it did not build (human-held, claimed, blocked, a kept workspace, not
started), read fresh when a limit ends the drain, and one `ended: <cause>`: `queue empty`, `no
startable ticket` (every queued ticket has a kept workspace), `dispatch could not read GitHub`
(every startable ticket was passed over because `implement-dispatch` could not read GitHub for
it, after something else was built; a drain that built nothing for that reason is a `stopped:`
line and exit 1, never `nothing to drain`), `--once reached`, `--max <n> reached`, or `stopped`
beside its `stopped:` line. `ended:` is no `stopped:` line and leaves the exit code alone. A
queue read that comes back empty is read once more after 45 s, since GitHub's label listing lags
a relabel. `drain/SKILL.md` reads these lines for its same-turn print, its status and its
completion report.

State lives in GitHub, git and herdr, nowhere else. An open, in-progress
ticket carrying drain's own `drain anchor:` comment is resumed (a worker
started by `implement-dispatch` outside drain has none, so it is never taken;
a dispatch that claimed nothing after the note, a refusal or an exit 75, ends
the ticket's drain notes in `drain anchor withdrawn:`, so a hand dispatch that
claims it later is not taken either, #2301)
and its worker or open PR is waited on and checked rather than rebuilt. A
bundle is the anchor plus the tickets its `drain bundle:` note names, never a
ticket only the PR closes, so a failed build never relabels another session's
claim. Only
repos whose origin owner is the `gh` login or on the owned-owners list
(`common/owners.py`, #2005).

## Progress lines

Drain writes where it is and what it waits for, so a reader (the drain board, `/drain status`,
a session) can tell a slow drain from a stuck one. Two forms, each one line through
`drain_shell.say_where`:

```
step: <step> <branch>[  until <UTC> (<limit>)]
worker: <state> <branch>[  until <UTC> (<limit>)]
```

`<branch>` is the bundle's worker branch (`implement-<n>` or `spec-<n>`). `<UTC>` is an absolute
time, `YYYY-MM-DDTHH:MM:SSZ`; `until` appears only where a deadline applies, after two spaces.

- `step:` is written on entering a step; a step never reached writes nothing. Steps and
  deadlines: `choose` (`chooser limit`), `build` (`wall clock`, per wait on the worker),
  `PR checks` (`checks limit`), `seam` (`wall clock`), `live gate`, `merge`, `deploy`
  (`deploy limit`, only when the repo declares one), `cleanup`. `live gate` is written once,
  within a second of the seam command's own output first having a line starting `live gate`.
- `worker:` is written when the worker's state or limit changes, never for a look at an
  unchanged one. States: `working` (`wall clock`; also an idle worker with live work in its
  workspace), `idle` and `blocked` (`idle grace, then nudge` for an idle worker not yet
  prompted, `idle grace, then hand over` for a blocked or already-prompted one) and `PR up`
  (no deadline). Each wait on a worker starts from no state said.
