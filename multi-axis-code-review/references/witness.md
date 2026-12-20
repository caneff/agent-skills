# Witness check: cost, isolation and runner

**What the witness check costs, and what actually isolates it** (#939). The
check itself is the most valuable thing a review does. Neither line below runs it less.

*Where they live* (#1324). One home: `witness-check.sh --repo <repo>` puts
every throwaway worktree under `~/.cache/agent-reviews/<repo>/witness.XXXXXX/`,
beside the reports the same review writes, and removes it before exiting
(`--no-ledger`, which has no repo, outside a review, keeps `mktemp -d`). Not a
`/tmp` directory nothing names. The 14-day sweep in [`capture.md`](capture.md) removes files, not
directories, so a root kept after exit 3 is removed by the prune described next.
Each run first prunes any `witness.*` directory in that repo's cache home
older than 7 days: what a killed run leaves behind (#1547). A reviewer or
worker never makes a copy of a repo in the cache by hand, whether `cp`,
`rsync` or a `mut*` or `scratch-*` directory: a witness lives where
`witness-check.sh` puts it, and nothing else sweeps a hand-made copy. A prune
that fails keeps the directory and says so. A hook or classifier may refuse
`git worktree remove --force`
on that path: `flow/claude/settings.json` has an autoMode allow entry added for
it, written without reproducing the original denial (#1324 could not be
reproduced from a worker session), so a reviewer that is still refused reports
the refusal verbatim and stops, never reaching the removal another way.

*Isolation.* `witness-check.sh` makes a throwaway `git worktree add --detach`
worktree per mutation and undoes it with `git worktree remove --force`: that is the one rule, the same in
`implement/briefs/fanout-worker.md` and `implement/SKILL.md` § Build, #1696.
`witness-check.sh` sets `CARGO_TARGET_DIR=<mutation worktree>/target` in each
witness, since the worktree isolates the tree and not cargo's build dir. **Never
`cp -a`**, or any other byte copy of the reviewed tree: a linked worktree's
`.git` is a *file holding a gitdir pointer*, not a directory, so a copy of one
still points at the original's gitdir and shares its index, HEAD and refs.
Reviews in this lane always run on a linked worktree, so the copy is not weaker
isolation — it is none: a `git rm --cached` inside the copy stages a deletion
in the real checkout's index. A worktree has its
own index and HEAD, so the same command cannot reach the checkout, and `git
clone --no-hardlinks` is the other safe answer. Sharing the object store also
costs no copy of the tracked tree. `HEAD` is
the revision the captured diff ends at, so the mutation lands on exactly the
code under review.

*One mutation per call* (#1708, #957). The mutations share nothing — each has its own
worktree, its own index and its own output file — so calls may run together, and a review
costs one covering-suite run of wall clock instead of one per mutated test. The caller starts
them: one `witness-check.sh` call per mutation, looped, or run concurrently
with `&` and `wait` inside one foreground Bash call, never `run_in_background`; the
script bounds how many run at once (*The bound*, below). Mind the Bash tool's 600 s ceiling:
the calls in one tool call must fit inside it, or each call goes in its own.

A call-site mutation (correctness brief, (e)) is one more call, one per protected entry
point, enumerated beside the constraint mutation it accompanies and passed `--call-site`. Each
gets its own id, its own worktree and its own output. No two mutations, call-site or
constraint, share an id: a repeated id on one ticket and round replaces that
row (`append` keys rows by id), so the earlier outcome is lost.

Two things must not be lost. **The message stays paired with its mutation**: reading the
message rather than the exit status is what catches defect class 3, and every output line is
tagged with the id that produced it. **An unreached mutation is `unknown`, not a pass**: a
worktree that failed to create, a replacement that did not land, a suite that never started,
a command that failed having printed nothing. Reported by name, never folded in with the
assertions that genuinely held — that is defect class 1, and it is the failure this whole
block is most exposed to.

There is **nothing to restore**: nothing is shared, and each worktree is
discarded whole. No step here reaches back into the checkout to undo
anything, and reintroducing one would be the `cp -a` defect by another route.

*The bound.* The box cap is 28 working agents machine-wide
(`flow/claude/OPERATIONS.md`: idle and done sessions do not count), counted
by `implement-spec/agents.py`'s `count_working_herdr_agents` through
[`witness_busy.py`](../witness_busy.py). This axis is one of three
running in parallel and does not own the box, so it takes a third of the
headroom under that cap, capped at four: past that a CPU-bound covering suite
stops overlapping and starts contending. A busy box drives the bound to 1 —
the sequential check this replaces, slower but still run. So does a box whose
agents cannot be counted at all (no process table, no herdr listing): an
unreadable count is treated as a full machine, never as an idle one, which is
class 1 applied to the bound itself, and the run says so on stderr.
It never refuses: a witness check that declines because the machine is loaded
is worse than a slow one. The bound is enforced across calls: each call holds
one of that many `flock`ed slot files under
`~/.cache/agent-reviews/.witness-slots/` while it runs and waits for a free
one, so calls started side by side never exceed it. A waiting call counts
again every 5 s, so a queue formed on a busy box speeds up when the box frees.
`--slots <k>` lowers it. A `flock` that fails for any reason but contention
stops the call with an error rather than waiting.

The check is a script shipped with this skill,
[`witness-check.sh`](../witness-check.sh); its header holds the full contract.
**No other runner may be used** (#1708): it is the only way to run a mutation.
No sourced file, no worktree of your own, no hand-made runner, no
hand-written ledger row. A guard that refuses a hand-rolled probe is correct
(#1906): report the refusal, never reach the probe another way. One call is
one mutation, given by flags:

```
bash ~/.agents/skills/multi-axis-code-review/witness-check.sh \
  --worktree <the worktree under review> --id <id> \
  --file <path in the tree> --old '<text, once>' --new '<its replacement>' \
  --test '<the command that runs only the covering suite>' \
  --repo <repo> --ticket <n> [--baseline-seconds <s>] [--slots <k>] \
  [--with-working-tree] [--call-site | --worker]
```

`--old` is replaced by `--new` once, literally: quotes, `$`, backslashes and
newlines are text, and `--new ''` deletes. `--old` must occur exactly once in
the file at `HEAD`; a count of zero or two is refused with the count, before
anything runs, and writes no row. Give enough surrounding text to match one
place. `--file` is relative to the tree and tracked at `HEAD`, the revision
the captured diff ends at (commit first: an uncommitted edit is not in the
witness; `--with-working-tree` builds the witness from the tree as it stands
instead, for a fan-out sub-worker that cannot commit, and counts `--old` in
the working file). A mutation that is already a unified diff goes in as
`--patch <file>` instead of `--file/--old/--new` (`mutation-audit/witness.sh`
is that wrapper). `--test` runs from the witness's top level under `bash -o
pipefail -c`; the script puts the mutation in, then runs it, and writes the
covering command's own exit status down as the outcome. A command that fails
having printed nothing (`grep -q`, `cmp -s`) reads `unknown`, so make it
print. `--call-site` and `--worker` are not both. To run several mutations in one
call, list them in a JSON file and pass it first, `witness-check.sh --list
<file> <the flags every mutation takes>`; a worker records every green's
disposition with `--dispose <file>` (#2866). Both list formats are
[`witness_list.py`](../witness_list.py)'s docstring's. It runs this script once
per entry, in order. Never write a loop or runner that does the mutating
itself.

*The time limit* (#1854). One mutant that hangs must not stall the review (a
4739 s mutant once cost 88 minutes). Pass `--baseline-seconds <s>`, the
unmutated run's own time of the target files; the header holds the rest (the
3x rule, the 240 s default, `red (timeout)`).

*The memory cap* (#2904). A mutant that allocates without bound outruns any time
limit: on 2026-12-15 two grew by about 1 GB a second and took WSL down. Each
suite runs under `flow/bin/job-run`'s memory cap, set by witness-check's own
default of 4G unless `--memory` says otherwise; raise it for a suite whose
unmutated run needs more. The header holds the rest (`red (oom)`, the unmutated rerun, exit 5, the wait for memory and
`unknown (no memory)`).

`--repo` and `--ticket` are the ledger's, as in the `append` line of [`sidecar.md`](sidecar.md); `--no-ledger`
replaces them only outside a review. `--call-site` types the row a call-site
mutation.
Exit 0 means the mutation ran and was reported — `<id>: red` with its own message,
`<id>: HOLLOW`, or `<id>: unknown` — so read the output, not the status; the header lists
the other exit codes.

*What a call costs* (#1708). Every call makes its own worktree and setup rather than reusing
a shared one: a tree an earlier mutation edited could leak into the next, which is class 3.
Measured at #1708 on this repo (923 tracked files, a `uv.lock`): 0.35 s per
call on an idle box and 0.75 s under review load, worktree, link and sync
together, so the setup is noise beside any covering suite.

Each witness gets the setup a fresh worktree lacks (#1219), which
`witness-setup.sh`'s header states: no Python bytecode, no `__pycache__`, and a link to the
`node_modules` Node would find from the reviewed tree: the nearest one walking up
from its top level, else the primary checkout's (#1969), and in each subfolder
at or above a `package.json`, that folder's own or the primary checkout's (#3045).
A `package.json` that declares dependencies and has no `node_modules` on its path
makes a mutation that cannot load a module `unknown`. The
covering command runs under `pipefail`, so a pipe through `tail` or `grep` still
reports the test's own exit status. A tree whose HEAD has a `uv.lock` gets `uv sync
--frozen` run in each witness, so every witness has its own `.venv`; one
with no `uv.lock` leaves `.venv` unset and the run says so (#1528). The
reviewed tree's `.venv` is never symlinked in: an editable install there
imports the reviewed tree's code, so the suite would test the wrong tree.
Other ignored dependency directories (`vendor`) are not set up. A Cargo
`target/` is not shared either: a fresh
worktree has no `target/`, so each witness builds into its own.

`git worktree remove`, never `rm -rf`: a directory deleted out from under the
registration leaves a stale entry that stalls the next `worktree remove` and
any later `merge-cleanup` on this repo.

*Scope.* Re-run the suite that covers the mutated test — the file it lives in,
run the way the repo's gate runs that file (here `tests/all.sh`: `bash
<name>.test.sh`, `uv run --locked pytest <name>_test.py`) — not the whole
gate. `bash tests/all.sh` runs every suite in the repo, so a diff adding five tests would pay it five times inside one
axis, while the covering suite finishes in seconds. The whole gate belongs to
the worker's own pre-report gate, where it already runs once. The same holds
before mutating (#1856, #1928): run only the files the planned mutants target,
unmutated, to confirm they start green, never the narrowed or full suite. The
worker's seam run comes after the wave, so it is never the reason to skip a rerun
of those files.
