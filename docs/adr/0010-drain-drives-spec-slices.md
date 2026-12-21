# `drain` drives a spec's slices; the spec controller session is retired

Status: accepted, built (#3074; ruled by Chris 2026-12-15, the #2356 grilling: Q1–Q8)

## Context

A spec-run controller is a long-lived LLM session. Over four spec runs it was
31–67% of a run's tokens, and about half of its turns were mechanical: running
its loop script, `runfile.py`, `gh`, `git`, `pr_settle` and `merge-cleanup`, or
waiting on a wake. Every turn re-reads about 180k of context, so a one-line
command costs as much as a merge ruling. Batching steps into single calls
(#2861) removes about 15% of controller turns. The rest is waits (26%) and
investigation (39%), which batching cannot reach
(`docs/research/2026-12-15-spec-controller-token-share.md`).

`drain` already drives single tickets as code and calls short headless judges,
at about 39k context each, only where judgment is needed. For a spec it
started a full controller session as its worker.

## Decision

`drain/drain.py` grows to drive a spec's slices itself, the way it drives single
tickets, and the long-lived controller session goes away. No controller
judgment becomes a headless judge (#2862). Each slice is an ordinary `drain`
bundle, built one at a time. The finish (closing check, spec-level review, fix
rounds, integration PR) is one last ordinary worker. A worker's question or
escalation goes through `drain`'s stuck-ticket path to Chris, and a check of the
PR body fields replaces judging a "PR up". Success is measured as weighted
tokens per landed ticket for each lane (spec run, `drain`, standalone), against
the baseline in the research note.

## Considered options

- **implement-spec owns the dispatch loop (was ADR 0008, ruled 2026-11-03 on
  #1634).** We did this when the burn was retired: a controller session ran a
  spec's slices in parallel. Dropped because that session cost more than the
  slices' own mechanics needed (§ Context), and it was a second supervisor
  beside `drain`. Slices now run one at a time, which is slower.
- **Batching only (#2861), no supervisor.** Cheap and filed anyway. Rejected as
  the end state because it leaves the controller's waits and investigation
  turns, most of its cost, in place.
- **The spec controller's loop script grows into its own supervisor.** Rejected because it
  makes two supervisors for two lanes, when `drain` already is one.

## Open

The order against #2583 and #2851 is a decision on the #2356 map. Running
slices in parallel is out of scope for that map (#2864).
