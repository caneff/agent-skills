---
name: drain
description: Start a drain (work the ready-for-agent queue unattended, one PR at a time) from a slash command.
disable-model-invocation: true
---

`<suffix>` is empty for a `claude` drain and `-agy` for an `agy` one:
`--backend agy`, or no `--backend` with `ANTIGRAVITY_AGENT` set in this session.
A `claude` and an `agy` drain may run on one repo side by side
(`drain/CONTRACT.md` § Two drains on one repo), each under its own job name.

`/drain [--once] [--max <n>] [--anchor <n>] [--bundle-max <k>]
[--repo <path>] [--backend claude|agy]` starts `drain`. What a drain does,
picks, merges and refuses is `drain/CONTRACT.md` (#1403) and `drain/AGY.md`; this
skill restates none of it.

`/drain status` starts nothing: it is the `## Status` section. So is a `/drain` with
no flags while `job-run --status drain-<repo-short><suffix>` says `alive` (that run's
batch is what it lists); with flags while one is alive, `job-run` refuses a
second run, and the refusal is reported as it stands. Neither case runs the
steps below in full. `<repo-short>` always comes from Start step 1, and
flags while one is alive run Start step 2 so `job-run` refuses.

## The seam's exit codes

drain gates each merge on the command a repo declares in its
`AGENTS.md` § End-to-end seam: the worker's green run at the PR's head, else
one run on the PR merged into current main.
Exit 0 merges.
**Exit 75** (`EX_TEMPFAIL`, "try again later") says "not now": drain defers
the PR and tries it again later, as `drain/CONTRACT.md` states
(#2035). A worker's own run and a controller's merge run read it
the same way (`implement/references/review.md` § Review step 3 and
`implement/references/merge-seam.md` § The seam at merge,
#2038). Every other non-zero exit is a failed build, and `FAIL <name>` and
`PASS <name>` output lines are what let drain say which failures were already red
on main (`drain/CONTRACT.md`). A repo's step that
cannot run now, such as a live check while OBS streams, exits 75 and prints
why as its last line, which becomes the PR's `deferred:` note.
A PR that changes the skills repo's own run scripts (`run_hold.MACHINERY`) is
deferred the same way while another drain is alive (#2426,
`implement/run_hold.py`).

## Start

1. **Resolve the primary checkout.** `<dir>` is `--repo` if given, else this
   session's directory:

   ```
   git -C <dir> rev-parse --absolute-git-dir
   git -C <dir> rev-parse --path-format=absolute --git-common-dir
   ```

   The two differing means `<dir>` is in a linked worktree: relay that and
   stop, because inside one `/implement` reads the session as a worker and
   drain's workers are keyed on the primary checkout. Otherwise `<repo>` is the
   common dir's parent, and `<repo-short>` its directory name, never `<dir>`'s:
   drain names its panes and its run after the primary checkout.
2. **Start it in the background** with the Bash tool's `run_in_background`:

   ```
   job-run --name drain-<repo-short><suffix> --timeout 0 --memory 3G -- drain --repo <repo> <the other flags, unchanged>
   ```

   `job-run` refuses a second run under the same name while one is alive,
   and `drain.py` itself refuses a second drain of the same backend on the repo
   (`drain.py: a drain of --backend <b> is already live ...`). Pass the flags through
   as typed; do not add, drop or reinterpret one.
3. **Wait for the first bundle in this turn, then print it.** The chooser is
   one headless `claude -p` (or `agy -p` under `--backend agy`), so the bundle
   line follows within minutes. Before step 2, read
   `date -u +%Y-%m-%dT%H:%M:%SZ` as `<start>`: the progress file
   holds the previous run's lines until `job-run` empties it, and only a line
   stamped at or after `<start>` is this run's. Arm the Monitor tool
   (`timeout_ms` 250000) on one blocking read that ends at the first such line
   and at its own 240 seconds:

   ```
   awk -v s=<start> -v f=1 '$f >= s && /bundle started:|stopped:|Z ended:|drain\.py:/ {print; fflush(); exit}' < <(timeout 240 tail -n +1 -F ~/.cache/agent-jobs/drain-<repo-short><suffix>/progress)
   ```

   - A `bundle started:` line: print its tickets with their titles and the
     host session, as drain printed them, and say `/drain status` shows the
     batch from here on. Then end the turn. Any `unresolved at start:` lines
     in the progress file after `<start>` come first: print each as it stands
     (they name ready tickets with no readable `Blocked by`, which drain
     passes over).
   - `ended:` or `stopped:`: drain ended first; report its summary from the
     progress file as it stands: the `nothing to drain`, `specs:` or `stopped:`
     lines, and the `passed over:` and `ended:` lines after them.
   - `drain.py:`: drain refused before it read the queue; report that line
     alone, since no `passed over:` or `ended:` line follows it.
   - No line before the deadline, or the background command ends first (the
     `already live` refusal of step 2 never reaches the progress file): report
     it, quoting `job-run --status drain-<repo-short><suffix>` and the background
     command's output. This one wait is the only one; the run's completion
     wakes you after the turn ends.

Say where to watch it: each build runs in the repo's host session, the herdr agent
`<repo-short>-host` (`<repo-short>-host-agy` under `--backend agy`, `herdr agent list`), and
`job-run --status drain-<repo-short><suffix>` says whether the run is alive.

## Status

Read the progress file
(`~/.cache/agent-jobs/drain-<repo-short><suffix>/progress`), `herdr agent list` and
`job-run --status drain-<repo-short><suffix>`, and print:

- the bundle in flight: the last `bundle started:` line with no
  `bundle ended:` after it, its tickets with titles, its host session, and that
  session's herdr state;
- each bundle already ended in this drain, with its `bundle ended:` outcome;
- the `unresolved at start:` lines, as printed: the ready tickets this drain
  passed over because their `Blocked by` was unreadable.

A drain that is not alive has no batch to list: say so, quoting
`job-run --status`.

## Stopping a drain

Stop a drain with `drain --stop --repo <repo> --reason "<why>"` (it ends both
backends' drains of the repo; `--all` for every repo), never with a bare kill:
the hold it leaves is the record that the stop was asked for. Never restart a drain whose repo is held, and run
`drain --resume --repo <repo>` (or `--all`) only on Chris's word. What a hold
does: `drain/CONTRACT.md` § A held stop.

## On completion

A run ended by `drain --stop` prints no summary and no `ended:` line: its last
progress line is `stopped: held since ...`. Report that line, say the stop was
asked for, and do not restart it (§ Stopping a drain).

Run `job-run --status drain-<repo-short><suffix>`. A line beginning `killed` means the
run died with no record: say so and quote its last progress line. Otherwise
read the background command's own output: a refusal (`already live`, an
argparse error, `drain.py: ...`) is reported verbatim as a start that never
ran, not as a crash. A drain that ran ends with drain's summary, in
`~/.cache/agent-jobs/drain-<repo-short><suffix>/progress` after the timestamp on each
line, starting at the line `merged:`, `closed, no PR:`, `handed to Chris:`,
`deferred:`, `specs:`, `stopped:` or
`nothing to drain`, and ending with its `ended:` line. Open
the report with every bundle this drain worked, one per
`bundle started:` line in the progress file with its `bundle ended:` outcome,
then the summary:

- **merged**: each ticket set with its PR and squash sha.
  A repo's post-merge deploy (`drain/CONTRACT.md`) leaves indented
  `deploy: <line>` lines under its ticket set: what the deploy owes by eye. Carry
  each one into the report under that ticket set, verbatim.
- **closed, no PR**: each ticket set with how drain recorded it, as printed:
  `moot (closed, no PR)` is a ticket closed by hand, which landed nothing.
- **handed to Chris**: each ticket set with the reason, as drain printed it.
- **deferred**: each ticket set with its PR and the seam's last line, as
  printed: an open PR whose seam said "not now" (§ The seam's exit
  codes), which the next drain tries again.
- **specs**: each spec this drain worked and where it stands, as printed: what
  its next slice waits on, or how its finish ended (its rules:
  `drain/CONTRACT.md` § A spec parent). The next drain takes an
  unfinished one up again. A `moved aside:` progress line is a handed-over
  ticket readied again: its old workspace (when there is one) and branch were
  renamed `attempt-<n>-<k>` and it was built afresh. A `landing:` line is the
  same ticket with an open PR, which drain checked and merged with no worker
  (`drain/CONTRACT.md` § When it hands over to Chris). A `kept:` line is a PR
  drain left alone: it also closes a ticket still `ready-for-human`, it could
  not be checked, it is a spec's finish or a slice's, drain never handed its
  ticket over, or its branch is not in this checkout.
- **stopped**: the reason, when drain printed one.
- **ended**: the closing `ended: <cause>` line, as printed (its causes are
  in `drain/CONTRACT.md`), then each `passed over:` ticket with
  its reason. The `unresolved at start:` lines are not repeated here: the
  `passed over:` lines carry the same reasons. It is not a stop: an empty
  queue exits 0.
- **Live layer**: `implement/references/merge.md` § The run-close live step,
  once per drain, with its own report line.
