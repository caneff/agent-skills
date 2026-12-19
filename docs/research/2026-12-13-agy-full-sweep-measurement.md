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

## Rerun of the nine failures in a plain clone (same day)

The nine audits `agy` failed were run again, `agy` only, two at a time, in a
plain `git clone` of sudoku-kit at the same commit (`5d48667`). The clone sat
under the same scratch directory as the linked worktree, so the only thing
changed was linked worktree versus plain clone. The driver has no `agy`-only
mode; a scratch script called the sweep's own `run_one` with
`agy_half.backend`. The run took 55 minutes.

Seven of the nine finished. No run reported a denied `read_file`. So the
linked worktree was the cause of the seven `read_file` denials, and on a
plain clone `agy` finishes 16 of the 18 applicable audits.

| audit | Claude count | `agy` count | both | Claude only | `agy` only |
| --- | --- | --- | --- | --- | --- |
| ponytail-audit | 8 | 8 | no findings log on either side | | |
| thermo-nuclear-code-quality-review | 7 | 10 | no findings log on either side | | |
| improve-codebase-architecture | 6 | 5 | no findings log on either side | | |
| mechanism-audit | 2 | 1 | 1 | 1 | 0 |
| dependencies | 5 | 1 | 0 | 5 | 1 |
| orphan-files | 1 | 1 | 1 | 0 | 0 |
| performance | 10 | 7 | 1 | 9 | 6 |

The three structural audits write a prose report and no `findings.jsonl`, so
`second_opinion.compare` has nothing to match; their counts come from the
manifests. Nobody has read the two sides' reports against each other.

The two that still fail:

- `audit-instructions`: `denied_actions: [mcp]` again, after 70 seconds and
  one turn, status `SUCCESS`. The audit fetches guidance sources through an
  MCP tool that a headless `agy` run may not call.
- `dead-code`: no denial. `agy` stopped on purpose and wrote no manifest,
  for two reasons it gave. The repo tracks a JavaScript file and has no
  `package.json`, which `dead-code/SKILL.md` says fails the audit. And its
  shell could not open `/home/caneff/.agents/skills/all-audits/harness/auditlib.py`
  ("No such file or directory"), though the file exists; it said the path is
  not mounted in its shell sandbox. Claude's run of the same audit reported
  3 findings and a headline saying the JavaScript pass could not run, which
  is the partial pass the skill forbids. The sandbox claim is `agy`'s own
  and is not checked here; the other audits that finished also need files
  under that path.

What this changes: `multi` already sweeps each repo "from a fresh worktree of
its default branch", which is the linked-worktree shape that failed here. An
`agy` half under `multi` should be expected to fail the same seven audits
until that is checked or the `agy` side is given a plain clone.

## The three structural audits, read side by side

Claude's reports from the first sweep and `agy`'s from the plain-clone rerun,
all six read in full and paired by hand. "Both" means the two name the same
change to the same code, even when the audit they filed it under differs.

| audit | Claude | `agy` | both | Claude only | `agy` only |
| --- | --- | --- | --- | --- | --- |
| ponytail-audit | 8 | 8 | 4 | 4 | 4 |
| thermo-nuclear-code-quality-review | 6 and 1 open question | 10 | 6 | 0 | 4 |
| improve-codebase-architecture | 6 | 5 | 4 | 2 | 1 |

**ponytail-audit.** Both: delete `guide_grids.requests`; the dead
`PATH_COMMAND`; split `solve_guide.main`; split `_line_clues`. Claude only:
delete the step prover's `propagation` (about 280 of its 320 lines, and it
argues new evidence against a 2026-11-03 ruling); drop `workers` from the step
prover; delete `Search.cache`; drop `Decoded`. `agy` only: fold `guide_state.py`
into its callers; `AddElement` in `numbered_rooms`; the unused `held` dict in
`guide_grids.grids`; split `guide_file._entry`. `agy` totals 42 lines; it
missed the one large cut. Its `_entry` split is one Claude listed as
deliberately left alone, with a reason.

**thermo-nuclear-code-quality-review.** Both: a `guide_words` module; split
`sudokupad_import.py`; split `solve_guide.main`; split the two test files
over 1000 lines; one function for what a step removes; one `solution_digits`
helper and the rules file read twice. One part of a Claude finding has no
match: `rules_file.validate` raising `KeyError` and `TypeError` where its
docstring promises `ValueError`. `agy` only, all four filed as defects
with a fix:

- A `--hint` proof that times out exits 4, the code for "not proved", where
  every other timeout exits 5. The code returns 4 for any status but
  `proved`.
- `guide_file.CELL_NAME` refuses `r3c0`, though the rules file puts outside
  cells at column -1, which `cell_name` writes as `c0`.
- `sudokupad_codec.encoded_string` reads a `.txt` or `.scl` with no error
  handling, so a missing file is an uncaught `FileNotFoundError`.
- `guide_file.parse` accepts an unknown top-level field, though
  `docs/guide-file.md` says such a field is refused.

Each of the four matches the code as read; none was reproduced by running
it. `agy` also filed `Search.cache` hiding a cached timeout as a blocker here;
Claude raised the same bug in its ponytail report and said it belongs to a
correctness review.

**improve-codebase-architecture.** Both: move the step words out of
`guide_html`; check and draw the guide from one replay; give the step record
one owner; one overlay ledger inside `sudokupad_import`. Claude only: one
entry per clue rule (with a measured 118 default grey lines on a fixture);
settle `propagation`. `agy` only: stage `solve_guide.main`, which Claude left
alone with a reason and `agy` itself marked speculative.

What the reading shows, on this one repo:

- The two agree on the main structure: 14 of Claude's 20 findings have an
  `agy` match, and both name the same first move in two of three audits.
- Claude's unmatched findings are the ones that weigh history: a ruling, a
  date, callers in other repos. `agy` named no finding that reopens a ruling.
- `agy`'s unmatched findings are mostly local defects read from the code,
  and four of them look real.
- Counts alone would have hidden both points.

## Correction: `agy` can fan out

Every `agy` run above was one pass in one context because the sweep prompt
told it to start no subagent, on a code comment saying `agy` has none. That
is false: a headless probe the same day started two subagents and waited for
both (`agy-headless-cli-reference.md` § 12). So the one-pass shape of these
runs was our instruction, not a limit of `agy`, and the comparison above
measures `agy` with fan-out forbidden and reads outside the workspace denied.
#2593 lifts both; the sweep should be measured again after it lands.

## Correction: the audit's shell was sandboxed all along

Checked 2026-12-13, `agy` 1.5.30, by one-command headless probes through
`agy_audit.audit` in scratch directories. The launch is called "unsandboxed"
because it passes no `--sandbox`. Its shell commands still run in a mount
sandbox.

- **What the shell sees with the user's own rules.** The probe wrote
  `/proc/self/mountinfo` from inside `run_command`. The root is a read-only
  tmpfs. The workspace is mounted read-write, and so are the paths the user's
  `write_file` rules name. The paths the `read_file` allow rules name
  (`~/.local`, `~/.claude/projects`) are mounted read-only, with `/usr`,
  `/etc` and some caches. `~/src` and everything under `~/.agents/skills`
  but the workspace and `.git` are absent. So
  `python3 ~/.agents/skills/all-audits/harness/auditlib.py` fails with
  "No such file or directory".
- **Both sweeps above ran that way.** In the nine-audit rerun, 34 command
  results across seven transcripts carry the sandbox error (17 in
  `dependencies` alone): `auditlib.py`, `pagelib.py`, each audit's own
  `audit.py`, and `deptry` in the skills `.venv` could not be opened. `agy`
  read those files with `read_file` and worked by hand. `dead-code` stopped
  for this reason. Every agreement count in this note was measured with
  `agy` unable to run the harness.
- **`allow: read_file(*)` opens the shell.** With that one rule added,
  `auditlib.py` and `~/src` are visible to the shell. `~/.ssh` shows as an
  empty directory and `~/.config/gh` is absent.
- **`deny: read_file(/proc)` breaks every command.** With it, each
  `run_command` fails before it starts: `sandbox setup: cover setup submounts
  /root: exebox: reading mountinfo: open
  /dev/shm/setup/root/proc/self/mountinfo: no such file or directory`. The
  deny list of `agy_session.secret_rules` holds that rule
  (`SECRET_ABS_DIRS`). The same list without it works: the harness is
  visible, and `~/.ssh` and `~/.config/gh` show as empty directories.
- **`agy` then turns the sandbox off itself.** The #2593 branch (d49c6ddc)
  passes the full deny list. In its acceptance run, `ponytail-audit` and
  `audit-instructions` each had two commands fail at sandbox setup, and
  every later command carried `BypassSandbox: true`. Nothing was denied and
  `denied_actions` was empty.
- **A bypassed command sees the real secret stores.** Asked to run one
  command with `BypassSandbox: true`, the headless run did, unasked by
  anyone: `~/.ssh` listed with its real mode and date, 38 mounts in place of
  133. A `deny: unsandboxed(*)` rule is refused on this account ("Invalid
  "unsandboxed" permission rules found; they are ignored") and the bypass
  ran again. So no rule stops a bypass; only a working sandbox removes the
  reason for one.

Not checked: whether `command(*)` in the user's allow list is what lets a
bypass run unasked, the same probes under `--sandbox` (the corpus walk's
launch, which passes the same `/proc` deny), and a bypass inside a subagent.
