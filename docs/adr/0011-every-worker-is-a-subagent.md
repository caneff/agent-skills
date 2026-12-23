# Every worker is a background subagent; the pane path is deleted

Status: accepted (spec #2583, built by #2912; Chris waived live checks 2 to 5 of #2583 on 2026-12-20, checks 1 and 6 have evidence from the overnight drains)

## Context

A worker used to get its own `herdr` pane. A plain `/implement` ticket, a `drain`
bundle and a spec run's controller each opened one, so a busy day put seven or
more panes in the sidebar for one repo, where Chris wants one tab per repo.

The panes also needed an addressing layer to work at all. A worker found its
controller by name (`resolve-controller`). A controller whose process died was
re-bound (`controller-adopt`, `controller-restore`). Three hooks caught the sends
that failed anyway (`worker-send-refuse.sh`, `worker-send-alert.sh`,
`worker-stop-alert.sh`), and `worker-dirty-stop.sh` caught a worker that stopped
silent. Spec #2381 named that layer the most frequent failure in
`docs/agents/friction-log.md`: a send to a session name that no longer resolved,
and a `controller-adopt` that refused a `drain` worker because drain workers have
no controller record.

Spec #2381 moved spec slices to background subagents and kept the pane path
until the subagent path had proven itself. A spec run (spec-2476) landed 7 of 7
slices as subagents, the two misses of the 2026-12-10 trial were fixed (#2397),
and a docs check and live probe on 2026-12-13
(`docs/research/2026-12-13-pane-removal-feasibility.md`) showed a background
subagent in its own worktree can start nested subagents and is woken by its own
background job.

## Decision

Every worker, plain, clump or slice, is a background subagent of a controller
session. `implement-dispatch` claims and prints the worker's prompt; the
dispatching session makes the `Agent` call (`isolation: "worktree"`,
`run_in_background: true`) and records the worker, with its agent id, in a run
file. The brief carries `--controller subagent`: the worker reports by returning
to its session and resolves no name.

The pane path is deleted, with the layer that kept it working:

- `resolve-controller`, `controller-adopt`, `controller-restore`, and the
  `<pid>.workers.jsonl` record they read;
- pane mode, pane-mode `--spec` dispatch (`--spec` survives only with
  `--branch-only` and `--await-slot`), `--resume`, `--slots` and `--controller` in
  `implement-dispatch`, and the `herdr` calls, `herdr.rs`, `sessions.rs`,
  `workers.rs` and `restore.rs` behind them;
- the five worker hooks above and their libraries, and the SessionStart
  orphan and "You control" notices;
- `merge-cleanup`'s pane closing, its registry-session guard and its herdr
  workspace close: a worker still running is read from the run file alone;
- the pane half of the dispatch caps. The session cap and a repo's declared
  worker cap count unsettled subagent clumps across the run files.

A silent stop is caught by the `SubagentStop` hook (`subagent-stop-hold.py`),
which reads the run file, and by `dirty-sha-stop.sh`.

One consequence is recorded here because it changes a limit. The spec-run cap
(8 live spec runs) counted `herdr` agents named `<repo>-spec-<n>`. A spec run is
now a controller session with no agent of its own, and a run file does not say
which of its runs is a spec, so the cap has nothing to count and is gone. A spec
run's slices still count against the session cap and the worker cap.

`herdr` itself stays: one tab per repo is where Chris watches the sessions.

## Considered options

- **Keep the pane path beside the subagent path.** Rejected: two ways to run a
  worker have to be kept in step, and the addressing layer is what failed.
- **Keep the live-session guard in `merge-cleanup` for a human's session in a
  workspace.** Rejected by #2583: a worker's life is in its run file, and a
  worktree a human works in is not a worker's.

## Consequences

A revert of #2912's PR restores the pane path, because nothing in it migrates
state. A worker's context is its own, but its report lands in its controller's,
so a long drain compacts its controller; the run file, not the conversation, is
what a resumed or compacted controller reads.
