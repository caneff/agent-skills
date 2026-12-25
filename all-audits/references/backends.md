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

`--backend claude` runs Claude from any caller, including one whose environment has no marker.

## On `agy`

No `claude` process starts. Running it from a Claude session spends Claude only
on that session.

- Reports, `collection/`, `logs/` and `manifests/` are where a Claude run puts
  them. The index lists the audits under `Run on agy:`, and the audit record
  says `Backend: agy`.
- A failed audit fails the sweep, with its reason on the index and the record.
  No report of it is collected. A logged-out `agy` fails every audit;
  after a quota refusal no further audit starts.
- One audit runs at a time: `SWEEP_JOBS` defaults to 1 here (4 on Claude), because
  each audit fans out into subagents and three fan-outs together drain one 5-hour
  quota window (2026-12-24 measurement, #3283). An explicit `SWEEP_JOBS` sizes the
  pool (`SWEEP_AGY_JOBS` is the second opinion's alone);
  `SWEEP_AGY_TIMEOUT` (default 3000 s) is each run's print timeout. There is no
  smoke test and no budget gate.
- An audit cut off by the quota is run again after the reset in the same `agy`
  conversation (`--conversation <id>`, the id its log names), told to use what the
  finished subagents returned and start only the parts that never reported. A log
  that names no id starts the audit afresh. Its subagents that only read run on
  the `pro` tier, at most 4 at a time, and the main agent writes the report.
- A synthesis `agy` cannot write is left out, and the lede says why.
- `--second-opinion` is refused: there is no second backend.

The two backends find different things (2026-12-11 sudoku-kit trial, #2476):
this one trades that for no Claude quota.
