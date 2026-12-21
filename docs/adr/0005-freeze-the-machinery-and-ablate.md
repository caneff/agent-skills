# Freeze the burn and review machinery; change it by removal

Status: accepted (ruled by Chris 2026-10-04, "2 y")

## Context

77% of the 301 tickets filed 2026-09-20 to 10-04 target the burn, review and
implement tooling, which runs to about 5k lines of code, 8.8k of tests and
42k words of skill prose. Each friction point became a prevention ticket and
each ticket more machinery. Prior art (`docs/research/2026-10-04-agent-workflow-prior-art.md`)
changes a harness by removing one component at a time and measuring escapes.

## Decision

- No new tickets against the burn/review/implement machinery, except a bug
  that blocks work. Controller friction goes into one append-only friction
  log (`docs/agents/friction-log.md`), read at retro.
- For the next burns, one component at a time is switched off (the
  verification pass and Codex pass 2 are already removed by ADR 0004's
  one-wave ruling; the first ablation is in #1401); the review ledger
  counts bugs that escape to the seam or a later review. A component with no
  escapes is deleted.

## Consequences

The spec that carries ADR 0004's review shape also defines the escape count
and the ablation order.

## Note, 2026-10-07: per-slice review waves removed

ADR 0006 removes the review wave of each slice of a multi-slice spec: the
spec is reviewed once on its integration branch instead. It is recorded here
as a removal, the kind of change this ADR allows, and it was built under
Chris's 2026-10-06 rulings on #1457, which outrank this ADR's freeze on new
machinery tickets. The Codex kill switch still governs the one
integration-branch pass, so the running ablation (`docs/agents/ablations.md`)
is not ended early.

## Note, 2026-11-03: the burn retired

The burn and `/burndown` are removed, and `implement-spec` owned the dispatch
loop until ADR 0010. Several parts go at once with no ablation, which this ADR's
one-at-a-time rule would not allow, and #1634's slices are tickets against the
machinery. Both were built under Chris's 2026-11-03 rulings on #1634, which
outrank this ADR on those two points. The friction log and the review ledger
stand.

## Note, 2026-11-13: the freeze lifted

Chris ruled on the 2026-11-13 audit sweep triage (audit record #1719, Q1 (c))
that tickets against the review and implement machinery are allowed again,
restructures included, not only removals and bugs that block work. The friction
log (`docs/agents/friction-log.md`) and the review ledger and its ablation stand
unchanged, the same carve-out as the 2026-11-03 note.

## Note, 2026-12-15: the ablation loop is dormant

No ablation has run since 2026-11-14. `docs/agents/ablations.md` records two,
both ended. This ADR's rule "a component with no escapes is deleted" has
nothing behind it. Nothing records which hook block or gate failure was a real
catch, so no component's escape count exists to test the rule against. Chris
ruled in triage of #2853 that removal decisions are made by him, each week,
from a cost report built from data that does exist. It gives, per hook and
gate, blocks by reason from session transcripts, commits touching the
component, and friction-log entries naming it (#2853, shown in the Sunday
digest). Nothing is deleted or filed automatically. Measured the same day:
agent-skills held 386 of about 1,022 tickets filed across Chris's repos from
2026-12-01 to 12-15 (38%, against the Context's 77%).
