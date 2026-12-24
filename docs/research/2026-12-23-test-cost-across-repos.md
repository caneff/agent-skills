# Test cost across the repos: where penpa-edit's fixes apply (2026-12-23)

penpa-edit cut its worker's pre-PR test run (the seam) from a mean of 63 CPU-minutes to under 1 (#969, #984;
`chinstrap45/penpa-edit` `research/test-cost-plan-2026-12.md`). This note checks the same seven fixes against the other
repos whose seams cost anything. Read-only: three analysis agents read each repo's selector, CI and journal; nothing
ran but selector dry runs.

The seven fixes: (1) the local seam runs only what the change touches, CI or the nightly is the backstop; (2)
comment-only changes select nothing; (3) a helper many tests import does not drag all of them in; (4) strict
up-to-date required checks off; (5) slow sweeps to a nightly-only tier; (6) checks moved down a layer; (7) flaky tests
fixed.

## Cost, 2026-12-16 to 12-23

From `journalctl --user`: each `job-run-*-seam-*.scope`'s `Started` line (the command) joined to its `Consumed ... CPU
time` line, the repo read from the `--run` id's run file (`~/.cache/spec-run/<id>.json`, `repo`). Counts move by a few
runs with how loosely the join is made; the shape does not.

| Repo | Seam CPU-min | Runs | Mean | Runs over 30 |
| --- | --- | --- | --- | --- |
| penpa-edit | 7,683 | 122 | 63.0 | 58 |
| agent-skills | 3,281 to 3,298 | 151 to 155 | 21.5 | 27 |
| sudokupad-scripts | 1,711 to 1,793 | 88 to 101 | 18 | 21 |
| grid-hunts | 568 | 47 | 12.1 | 1 |
| sudokumaker-custom-constraints | 439 to 569 | 19 | 23 | 3 |
| twitch-rules-scroller | 329 | 76 | 4.3 | 0 |

Another 50 `tests/all.sh --changed origin/main` scopes (1,148 CPU-min) are not attributed by run file. `all.sh` is the
seam's runner in agent-skills, grid-hunts and sudokumaker-custom-constraints, and these scopes may be nested inside
revalidate scopes and so counted twice; not checked.

## agent-skills

- Seam: `implement/revalidate.py`, which runs `tests/all.sh --changed origin/main`; selection is
  `tests/suite-edges.py --select` (the changed top-level directories' suites, all of `tests/`, repo-wide suites, and
  suites reaching a changed file by edges).
- `~/.cache/test-runs/runs.jsonl` (50 runs, 777 CPU-min, per-suite CPU): 11 runs selected 380 or more of about 395
  suites and cost 38% of the CPU; the other 39 averaged 12.3 CPU-min.
- Replay of the selector over the 143 first-parent commits on `main` since 12-16: 23 (16%) select the full set. 11 by a
  root file (`GLOSSARY.md` 5, `.audit-ignore.md` 3, `AGENTS.md` 2, `pyproject.toml`, `package-lock.json`), 5 by an
  extension-less script under `flow/bin/`, 4 by `tests/all.sh` or `tests/edge_sources.py`, 2 by `which-skill/` (no suite).
- Heaviest suites by share of all CPU: drain tests 13% (`drain_spec_test` 5.5%), `flow/lane/Cargo.toml` 12% (about 180
  CPU-s each; ran in 23 of the 39 narrowed runs; `lane-cargo.sh` cleans the crate each run), git-guard suites about 7%,
  `flow/install.test.sh` 6%.
- No CI (no `.github/`, no rulesets, no protection on `main`), so fixes 4 and 7 do not apply. 17 of the 50 sampled
  runs failed; why was not read.
- Ranked: (a) root prose files (`GLOSSARY.md`, `AGENTS.md`, `.audit-ignore.md`) and extension-less `flow/bin/` scripts
  stop widening to the full set: about 38% of the sample's CPU, a small edit to `select()`. (b) the Cargo, drain and
  install suites run only when their own directory or edges change: up to about 25%. (c) full runs only in a backstop,
  never a worker's run. Estimates from the sample, not measured savings.

### After #3244 (measured 2026-12-24)

Both selectors replayed over the same commits, each at its own tree and against its parent. The count above says 23
full sets where this replay finds 21: the 143-commit window ends at another commit.

| over 143 first-parent commits ending at `95931026` | before | after |
|---|--:|--:|
| verdict `full` | 21 | 7 |
| verdict `dirs` | 118 | 131 |
| verdict `prose` | 4 | 5 |
| verdict `wide` | 0 | 0 |
| verdict `NOANSWER` | 0 | 0 |
| suites selected, summed | 27186 | 23869 |
| runs of `flow/lane/Cargo.toml` | 96 | 57 |
| runs of `drain/drain_spec_test.py` | 14 | 13 |
| runs of `flow/install.test.sh` | 112 | 101 |

| commit | before | after | why full before | why full after |
|---|--:|--:|---|---|
| 084e71b7 | 394 | 218 | `.audit-ignore.md` |  |
| bff6b7ec | 395 | 395 | `pyproject.toml` | `pyproject.toml` |
| 6b422210 | 395 | 395 | `tests/all.sh` | `tests/all.sh` |
| d3b923e7 | 389 | 279 | `GLOSSARY.md` |  |
| 2620aafc | 389 | 389 | `tests/edge_sources.py` | `tests/edge_sources.py` |
| a647d660 | 389 | 389 | `AGENTS.md` | `tests/suite-edges.py` |
| 614bb529 | 406 | 406 | `package-lock.json` | `package-lock.json` |
| 5159fb46 | 407 | 407 | `AGENTS.md` | `tests/all.sh` |
| eddf4fff | 407 | 192 | `tests/all.sh` |  |
| f9c7220e | 407 | 199 | `GLOSSARY.md` |  |
| dcdd635b | 416 | 281 | `.audit-ignore.md` |  |
| ca4dbd80 | 435 | 435 | `tests/all.sh` | `tests/all.sh` |
| 4e1307ed | 434 | 204 | `flow/bin/nvbroadcast-mcp-wait` |  |
| 00576d0d | 432 | 203 | `flow/bin/job-run` |  |
| 9b124f4f | 428 | 33 | `GLOSSARY.md` |  |
| 549ca036 | 428 | 336 | `.audit-ignore.md` |  |
| 130c45e1 | 439 | 173 | `flow/bin/nvbroadcast-mcp-wait` |  |
| 0aea49aa | 429 | 160 | `flow/bin/issue-counts` |  |
| 08621f33 | 429 | 170 | `flow/bin/job-run` |  |
| 2c4f837f | 426 | 183 | `GLOSSARY.md` |  |
| 94b6ad0a | 414 | 85 | `GLOSSARY.md` |  |

A change under `drain/` now also selects 12 `flow/` suites, `flow/install.test.sh` among them: `flow/bin/drain`, which
the old selector could not read, runs `drain/`, and `flow/install.sh` names it.

## sudokupad-scripts

- Seam: `npm test && npm run test:live:changed -- --changed origin/dev`; selection is reach in `live/changed.mjs`
  (`live/README.md` § The live gate). A change to any root `*.user.js`, or a `src/<script>/` or imported `lib/` file,
  selects that script's `live/<script>/*` plus every top-level live file that installs all scripts (about 60 of 163).
  `live/board.mjs`, `live/session.mjs`, `script-registry.js` and `lib/sudokupad.js` select nearly everything.
- Replay over the 72 first-parent `dev` commits since 12-16: median 1 file, 31 select none, 13 select 100 or more of 163
  (11 of them 152-163). A `lib/` edit makes `build.js` rewrite every root `*.user.js`, which selects everything; some
  docs-only commits selected 162-163 through a path not traced (a `.png` under `docs/research/`,
  `changelog-history.json` and `changelog-check.js` are files the selector cannot place).
- The 21 runs over 30 CPU-min hold 54% of the seam CPU. CI runs only `npm test` and lint (median 136 s, 148 of the last
  150 green, 1.13 runs per branch); no rulesets or protection, so fix 4 does not apply. No per-file timing record.
- The nightly full live suite (`watch.yml`, Chromium and Firefox) was red 12-20 to 12-23, mostly Firefox: Progress
  Backup, Puzzle History removing, Text Anywhere's note box wheel. Flake or regression not read.
- Ranked: (a) fixes 1 and 3 together, the local run takes the changed live files and the direct importers of a changed
  helper, and the "every installer file" rule goes: an estimated 700-900 CPU-min a week. (b) the selector places the
  files it cannot place today. (c) triage the red nightly.

## grid-hunts and sudokumaker-custom-constraints

Both already narrow (`tests/all.sh --changed origin/main` over Pants dependents), keep slow tests out of the gate, run
the full set nightly and have no strict checks; neither has a flaky CI history in its last 60 runs.

- grid-hunts: leave it. Its cost is real solver tests (`finders/ubahn/`, 429 of the 564 s of a full non-slow run,
  `docs/research/2026-10-13-gate-wall-clock.md`); 9 of 37 commits in the week widened, mostly gate work.
- sudokumaker-custom-constraints: one change worth making, `pyproject.toml`, `uv.lock` and `pants.toml` edits stop
  widening the local seam (runner files and deletions still widen); an estimated 100 CPU-min a week, from commit lists.

## What was not verified

Per-run attribution of the `all.sh` scopes and their nesting; per-file live timing in sudokupad-scripts; why 17 of 50
agent-skills runs failed; whether sudokupad-scripts' nightly failures are flakes. Every saving above is an estimate
from samples, replays and commit lists, not a measured before and after.
