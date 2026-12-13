# One full audit sweep on both backends: what `agy` carried alone

Chris asked on 2026-12-13 for `agy` to be a viable full replacement for
Claude in audit sweeps. Until now the only evidence was one audit on one repo
(spec #2476's trial). This is the first sweep of the whole set on both.

## The run

- `driver.py sweep --second-opinion --force`, `SWEEP_JOBS=3`,
  `SWEEP_AGY_JOBS=2`, on sudoku-kit at `5d48667`, in a throwaway linked
  worktree of `origin/main` (not the primary checkout).
- `agy` 1.5.30 on `gemini-4-neon-xhigh` (`common/agy_session.py` `MODEL`).
- Wall clock about 66 minutes for both halves. Exit 0.
- Claude: 18 of 18 applicable audits wrote a manifest. `polish-audit` is not
  applicable to this repo.

## `agy`: 9 done, 9 failed

Every failure is `no manifest`, and `agy` reported `SUCCESS` and exit 0 on
each.

| Audit | `agy` | Why |
|---|---|---|
| ponytail-audit, thermo-nuclear-code-quality-review, improve-codebase-architecture, dead-code, mechanism-audit, dependencies, orphan-files | failed | `denied_actions: [read_file]`; five of the seven ended within 35 s |
| audit-instructions | failed | `denied_actions: [mcp]`, after 32 s |
| performance | failed | no denied action; the child ended its turn after 227 s calling its own run a failed audit |
| test-audit, comment-audit, duplication, error-handling, docstring-coverage, domain-drift, type-tightness, crap-audit, ci-downloads | done | |

A denied `read_file` ends a print-mode session the way a confirmation-gated
command does (`agy-headless-cli-reference.md` § 12). Which path was denied is
not in the JSON. The conversation database of one failed run names the
worktree's `.git` among the paths it handled; a linked worktree's `.git`
points into the primary checkout, outside the workspace. That is a guess, not
a finding: nobody compared it against a run in a plain clone, where the
2026-12-11 trial of `ponytail-audit` succeeded.

## Agreement on the nine audits both finished

Counts are findings past each audit's kept buckets
(`all-audits/audits_data.py` `KEPT_BUCKETS`), matched by
`second_opinion.compare`.

| Audit | Claude | `agy` | Both | Claude only | `agy` only |
|---|---|---|---|---|---|
| test-audit | 19 | 15 | 10 | 9 | 5 |
| comment-audit | 166 | 225 | 145 | 21 | 80 |
| duplication | 11 | 12 | 5 | 6 | 7 |
| error-handling | 3 | 3 | 0 | 3 | 3 |
| docstring-coverage | 3 | 10 | 3 | 0 | 7 |
| domain-drift | 48 | 26 | 2 | 46 | 24 |
| type-tightness | 1 | 1 | 1 | 0 | 0 |
| crap-audit | 14 | 14 | 14 | 0 | 0 |
| ci-downloads | 1 | 1 | 0 | 1 | 1 |
| total | 266 | 307 | 180 | 86 | 127 |

Nobody has read the unmatched findings, so this says how much the two
overlap, not which side is right. `crap-audit` and `type-tightness` are
tool-driven and agree fully. `domain-drift` and `error-handling` barely
overlap.

## What it means for an `agy`-only sweep

- Half the set cannot finish on `agy` today, for a reason that has nothing to
  do with model quality: a denied read or MCP call ends the run silently.
  The driver sees only `no manifest`; it should read `denied_actions` and
  name the action.
- The three structural audits, the ones whose record is a prose report, are
  all in the failed half, so this run says nothing about `agy`'s judgement on
  them.
- Where both finished, `agy` raised more findings than Claude, not fewer.
  The spec's "expect the agy half to add small findings and miss large ones"
  is not shown either way by counts.

## Not done

- Reading the Claude-only and `agy`-only findings to grade them.
- Finding the denied path, and rerunning the nine failures in a plain clone.
- Mutation mode, the synthesis pass, and `agy` as the orchestrating session.
