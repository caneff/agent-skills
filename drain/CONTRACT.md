# The `drain` contract

`drain [--repo <path>] [--once] [--max <n>] [--bundle-max <k>] [--anchor <n>]
[--backend claude|agy]` works the `ready-for-agent` queue unattended, one PR at a time.
`--backend` defaults to `agy` when `ANTIGRAVITY_AGENT` is non-empty, else `claude`
([`AGY.md`](AGY.md)). It runs only on repos whose origin owner is the `gh` login or on the
owned-owners list (`common/owners.py`).

## What it picks up

- The **anchor** is the lowest-numbered unblocked ready ticket (`implement-spec/frontier.py`) or
  clear spec parent. `--anchor <n>` names the first one instead, and is refused unless `<n>` is
  open, ready, unblocked and has no kept workspace, or is a spec a drain left in progress. A named
  spec with nothing to start stops the drain. Work already in flight goes first.
- The **bundle** is the anchor plus the ready tickets a one-turn session would fix in the same PR,
  at most `--bundle-max`, none numbered below the anchor. When that session fails it is the anchor
  alone. The issue carries a `drain anchor:` and a `drain bundle:` comment.
- `--max` stops after that many tickets, `--once` after one bundle.
- **Passed over:** a ticket that is human-held, claimed, blocked or has a kept workspace, and a
  spec with an open slice labelled `ready-for-human` or `needs-info`. So is a ticket whose branch
  has an open PR, whatever its notes say, bar the one drain lands (§ When it hands over to Chris);
  it joins no other ticket's bundle either. A ticket `implement-dispatch` refuses (exit 65) is
  passed over once per drain with its reason, a bundle being asked for again as its anchor alone,
  and a slice's refusal holds its spec. One GitHub could not be read for (exit 75) is tried again
  after the next bundle, and a cap (exit 69) is waited out. Any other refusal stops the drain, as
  does 65 or 75 on the ticket `--anchor` names.
- A ready ticket whose `Blocked by` cannot be read is named at the start and passed over. One with
  no `Blocked by` reads as unblocked.

The worker is a background subagent of the repo's **host session** (`<repo-short>-host`), recorded
in the run file `drain-<repo>-<anchor>`. At a session or worker cap, drain waits for room. A worker
has three hours. One idle for half an hour with no PR and nothing running is prompted once, then
counts as a failed build. A blocked one is handed over without the prompt.

## When it merges

Drain merges a PR when all of these hold:

- It is not a draft, reads CLEAN bar the checks its base declares advisory, and closes the
  anchor. A worker that ends with only a draft PR has not put one up: it is idle with no PR
  (#3329).
- The repo's per-change command (`AGENTS.md` § End-to-end seam: `Narrowed`, else `Seam`, read from
  current main) is green: the worker's run, when the PR body's `Seam run at:` names the head and
  the PR leaves the gate text alone, else one run on the PR merged into main. A main that moved
  since owes no second run. A repo that declares no command merges nothing.
- Each **extra run** that section names and the diff triggers is green: the worker's, when the body
  vouches for it, else drain's own, named in an `extra run passed:` comment. When the session that
  reads which ones are owed fails, the PR goes to Chris.
- The visual check passes, where the repo declares `Visual` and the PR touches a `Visual paths`
  entry. A session compares each surface on main and on the PR merged into it, and any answer but
  `pass` for every pair hands the PR to Chris at once, with the image directories in the reason.
- Its body says `Door: two-way`. Any other PR goes to Chris with the merge, deploy and cleanup
  lines, once every check above has passed.

A red run is compared with the same command on main, and the reason says which failures are
`already red on main`, which are `red only on the PR`, and which `main's run did not report`.
`main not checked` says nothing about main. A red PR never merges, whatever main shows.

After the merge, drain runs `merge-cleanup`, returns any ticket the PR did not close to the queue,
and runs the repo's `Deploy` command from the primary checkout. A deploy that fails stops the
drain; its merges stay merged. Output lines starting with `owed:` or a declared `Owed marker` go
into the summary as `deploy: <line>`.

## When it defers

A run that exits 75 (`drain/SKILL.md` § The seam's exit codes) defers the PR, as does a PR that
changes the lane's own scripts while another drain is alive (`implement/run_hold.py`). The PR, its
worker and its claims stay as they are, and the PR gets a `deferred:` comment. Drain checks it again
when nothing else is startable, if another bundle has ended in anything but a deferral since. The
lowest goes first, and a ticket its merge unblocks is worked before the next. A drain that ends on a
limit or a stop checks none again, and the next drain takes them up. A deferral is no failure and
counts toward neither `--max` nor `--once`.

## When it hands over to Chris

- A failed bundle gets one more try: the same worker is prompted with the reason. A failed check is
  re-run once per head first, and a PR that conflicts gets one fix round besides. An idle worker's
  prompt was its try. After a conflict or a red run, drain checks again once the worker has pushed,
  or after half an hour idle.
- Then the anchor and every claimed ticket are labelled `ready-for-human`, with a comment giving the
  failure and, under `What was tried:`, one line per try. The worktree is kept, and the ticket is
  not picked again until that is removed. Readied again after a hand-over, its branch is moved aside
  as `attempt-<n>-<k>` and it is built afresh.
- **Readied again with an open PR** (the relabel is Chris's consent, so no flag): drain lands the
  PR and builds nothing. A `landing:` line opens it and no worker is started or prompted. It gets
  the checks a built PR gets (not a draft, `CLEAN` once settled, closes the anchor, the per-change
  command on the PR merged into current main, the visual step, the door) and the same merge, deploy
  and cleanup; the PR's own tickets are the bundle and it counts as one toward `--once`. A failed
  check is not tried again: every ticket of the PR goes back to `ready-for-human` with the reason,
  and the PR, branch and workspace stay. A deferred seam or a busy merge is `deferred`; a door hold
  hands Chris his merge lines. A PR that closes a ticket still `ready-for-human`, or an open PR
  that cannot be read, is not landed and not built over: a `kept:` line names why. A spec's finish
  PR, a slice's, that of a ticket drain never handed over and one whose branch is not in this
  checkout keep the `kept:` line. A dispatch refused since the hand-over changes none of this.
- Two bundles in a row handed over as failures stop the drain.

## After a crash or a stop

State lives in GitHub, git, herdr and the run files. The next drain resumes an open, in-progress
ticket that carries drain's own `drain anchor:` comment, and its worker or PR is waited on, not
rebuilt. A ticket somebody else dispatched is never taken.

A host session that is gone mid-bundle is started again once, on its recorded session id or fresh,
and handed the run file to resume its worker in the kept worktree. Gone again is a failed build. A
host still there is never replaced.

Logs are in `DRAIN_LOG_DIR`, else `~/.cache/drain`: `<branch>-seam.log` for the last run,
`...-red-<k>.log` for each red one, and `<owner>__<name>-<branch>-cleanup.log`.

## A held stop

`drain --stop --repo <checkout> --reason "<why>"` writes a hold file for that repo under
`~/.cache/drain/holds/`, then sends SIGTERM to each live drain of that repo, of either backend, if there is one; `--all`
in place of `--repo` holds every repo and signals every live drain. It leaves workers, worktrees
and claims as they are. A drain refuses a held repo, or any repo under an `--all` hold, before it
claims, moves or resumes anything, and exits 1 naming when it was stopped, the reason and the
command that lifts the hold. A drain ended by SIGTERM under a hold writes the hold's time and
reason as its last line, opening `stopped:`. A hold file that is there but cannot be read counts as a hold.
`drain --resume --repo <checkout>` (or `--all`) removes that one hold and starts nothing; an
`--all` hold and a repo's own are lifted separately. A live drain whose mark records no repo
(started before holds) is named and not signalled by `--stop --repo`, which then exits 1.

## Two drains on one repo

One drain per backend may run on a repo at once, a `claude` one and an `agy` one, each on its
own tickets. A second drain of the same backend is refused before it claims, moves or resumes
anything: it exits 1 naming the live one. The refusal is an atomic per-repo, per-backend lock
(`run_hold.drain_slot`), so of two started together exactly one runs. Its mark in
`~/.cache/drain/alive/` records the repo and the backend; a drain that finds a live mark
recording no backend (written before this) yields to it, since it may be its own backend's.

Ownership is the backend in the ticket's latest standing `drain anchor:` note, else (a note
naming none) its unsettled run-file clump's, else unknown; an unknown owner is any live drain's.
A drain that resumes or lands a ticket whose note names another backend posts a `taken over`
anchor note that moves ownership, so the other drain, restarted, finds it held. While the
owner is live the other drain never takes the ticket up again, resumes it, nudges its worker,
checks, merges or cleans up its PR, moves its kept workspace aside, bundles it or lands its
handed-over PR: from the moment the anchor note is written, whether or not a clump or PR exists
yet, and for a PR the seam deferred. A ticket so held is passed over with a line naming the live
drain. `note_anchor` also refuses a ticket the other's anchor note already holds, so two drains
started together never claim one ticket. The other tickets of a bundle a drain handed over
carry no note of their own: readied again while their anchor's drain is live, they are built
afresh, as they are with one drain.

With the owner dead, every state is handled as before (`AGY.md` § Live shells, judges, specs,
and mixed backends). Each merge still runs the seam against the default branch as it then
stands. `drain --stop --repo` ends both. On the skills repo itself a machinery merge
(`run_hold.MACHINERY`) is deferred while any other drain is alive, so each of the two defers the
other's merges of the run scripts.

## A spec parent

`drain --repo <checkout> --anchor <spec>` is the one way to run a spec (ADR 0010). `--backend agy`
passes specs over.

- **What anchors.** A ready, unclaimed, unblocked spec with an unblocked slice, or with every slice
  landed and its finish left. A slice is never picked as a lone ticket. A spec that waits on a
  slice landed only on another spec's branch anchors after that spec.
- **Slices** are bundles of one, lowest number first, one at a time, each merged into `spec-<n>`. A
  landed slice's ticket stays open and `in-progress` until the integration PR. While one waits on
  Chris, on another session or on a deferred PR, no other starts.
- **A slice's PR** must have `spec-<n>` as its base, a bare `Closes #<slice>` and a valid `Door:`
  line, but the door does not hold it. The gate reads `spec-<n>` for main, the seam section included.
  Where that section declares a `Slice` command, a run drain makes, its listing and its comparison
  on `spec-<n>` use that command and no extra run is owed; a `Slice` line that names no command, or
  several, goes to Chris with the reason. Where the repo declares that CI runs the seam, a head with
  a check merges on its checks. Nothing deploys.
- **The finish** is one last worker, briefed by `implement-spec/references/finish.md`. Its PR goes
  to the default branch and must close the spec and every open slice, and nothing else. It counts
  as one ticket toward `--max`. A failure or a question hands Chris the spec alone, and readied
  again it starts afresh from `origin/spec-<n>`.
- **A drain that stops mid-spec** leaves the spec `in-progress`, and the next one takes it up first.
- **A one-slice spec** has no integration branch and no finish: its slice is a plain ticket whose PR
  closes the spec too, with the closing check posted on it. A repo with no declared seam hands it to
  Chris.

## Progress lines

One line per event on stdout, which `job-run` copies into the progress file with a timestamp. The
drain board and `/drain status` parse them. In order:

```
unresolved at start: #<n> <title>  <why>
bundle started: #<n> <title>; ...  host session <repo-short>-host
landing: #<n> ...  <pr> (handed back by Chris)
bundle ended: #<n> ...  merged  <pr>  <sha>
bundle ended: #<n> ...  handed to Chris: <reason>
bundle ended: #<n> ...  deferred: <line>
bundle ended: #<n> ...  stopped: <reason>
note: #<n> ...  <a step around the merge that failed>
passed over: #<n> <why>
ended: <cause>
```

A ticket closed with no PR ends as `(landed on main, no PR)` with its commit, `moot (closed, no PR)`,
or an unverified close with the reason. The summary comes before the `passed over:` lines. The
causes are `queue empty`, `no startable ticket`, `GitHub could not be read`, `--once reached`,
`--max <n> reached` and `stopped`, which sits beside a `stopped:` line and exit 1.

Where drain is and what it waits for:

```
step: <step> <branch>[  until <UTC> (<limit>)]
worker: <state> <branch>[  until <UTC> (<limit>)]
spec: #<n> <why nothing can start>
```

`<branch>` is `implement-<n>`, or `spec-<n>` for a spec's finish, and `<UTC>` is
`YYYY-MM-DDTHH:MM:SSZ`. `until` appears only where a deadline applies.

- **Steps**, written on entry: `choose` (`chooser limit`), `build` (`wall clock`), `PR checks`
  (`checks limit`), `seam` (`wall clock`), `live gate`, `merge`, `deploy` (`deploy limit`),
  `cleanup`. `live gate` is written once, when the seam command's own output first has a line
  starting `live gate`.
- **States**, written on a change: `working` (`wall clock`), `idle` and `blocked` (`idle grace, then
  nudge`, `idle grace, then hand over` or `idle grace, then check again`) and `PR up`.
