# Backends: `claude` or `agy`

`driver.py sweep`, `multi`, `mutation` and `index` take `--backend claude|agy`
(#2932). It picks what runs every audit, the synthesis lede and the mutation
prepass.

## The default

With no flag the backend follows the caller:

| Caller | Marker | Backend |
|---|---|---|
| `agy` session, one started from Claude Code included | `ANTIGRAVITY_AGENT` | `agy` |
| Claude Code session | `CLAUDECODE=1` | `claude` |
| anything else: a terminal, a timer | neither | `agy` |

`--backend claude` runs Claude from any caller. `scheduled.py` names it, since a
timer's environment has no marker.

## On `agy`

No `claude` process starts. Running it from a Claude session spends Claude only
on that session.

- Reports, `collection/`, `logs/` and `manifests/` are where a Claude run puts
  them. The index lists the audits under `Run on agy:`, and the audit record
  says `Backend: agy`.
- A failed audit fails the sweep, with its reason on the index and the record.
  No report of it is collected or cached. A logged-out `agy` fails every audit;
  after a quota refusal no further audit starts.
- The staleness cache reads and writes `agy`'s own entry, so what Claude last
  ran does not make an audit stale or fresh.
- `SWEEP_JOBS` sizes the pool (`SWEEP_AGY_JOBS` is the second opinion's alone);
  `SWEEP_AGY_TIMEOUT` (default 3000 s) is each run's print timeout. There is no
  smoke test and no budget gate.
- A synthesis `agy` cannot write is left out, and the lede says why.
- `--second-opinion` is refused: there is no second backend.

The two backends find different things (2026-12-11 sudoku-kit trial, #2476):
this one trades that for no Claude quota.
