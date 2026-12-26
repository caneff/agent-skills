# Two-phase ponytail-audit with a scout, a pre-check script and verifiers

`ponytail-audit` stays one pass that checks each cut before it lists it. There
is no unverified scout pass, no separate pre-check script and no verifier
subagents.

## Why this is out of scope

The 2026-12-20 simplification audit claimed 29,738 removable lines and kept
13,550 after a re-review. The proposal was a pipeline that verifies every cut
in a second phase. #3086 then put the caller, forced-edit and past-ruling
checks into `ponytail-audit/SKILL.md` itself, and the evidence since is that
few false findings are left for a second phase to remove:

- `docs/research/2026-12-23-audit-skills-evidence.md` checked 109 ordinary
  findings across the audits against the code. None was wrong at its core. It
  advises against a verification stage.
- The 2026-12-23 sweep of this repo (#3242) listed 14 cards. The second
  reader's file holds five `ponytail-audit` items, and all five were confirmed.
- One card, splitting `collect` in `all-audits/index.py`, repeated a cut
  already ruled out on 2026-12-20. That ruling is now in `.audit-ignore.md`,
  which is the cheaper fix for a repeat.

A second phase would add model passes to every audit to catch that little.

Revisit if a run lists cuts that fail on a caller or a forced edit, the faults
the per-cut checks exist to stop.

## Prior requests

- #3084 — "Two-phase ponytail-audit: scout, pre-check script, and verifiers" (closed 2026-12-26, Chris)
