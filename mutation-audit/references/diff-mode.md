# Diff-scoped mode

Which lines of this change can be wrong without a test noticing? From inside
the repo, with the change committed:

```sh
python3 ~/.agents/skills/mutation-audit/diff_mode.py --diff <base>
```

`<base>` is a ref such as `origin/<default>`; the change is its merge base
with `HEAD`, up to `HEAD`.

**Survivors are information for the worker, never a gate.** They exit 0, block
no commit and no merge, and go into no findings log, report or ledger. Read
each row, strengthen the test where the mutant is a real bug the test should
catch, and leave the rest: some mutants cannot change behavior.

## What it reads

- One JSON row per survivor on stdout, in the module-audit row shape.
  `extra.diff` is the mutation (Python); `extra.mutant` names it (both). Every
  row's `bucket` is `rewrite`: a diff run does not tell an uncovered line from
  a weakly asserted one in Python.
- One `diff:` line per changed `.py`, `.mjs` or `.js` module on stderr: how
  many mutants ran, or why none did (`not checked: no sibling test file`,
  `only deletes lines`, `a test, fixture or __init__ file`, `no mutant on the
  changed lines`). None of those is a clean result. Other languages are not
  mutated and get no line.
- Exit 3 with `INCONCLUSIVE: <why>`: uncommitted source, a bad base, a test
  that fails unmutated, a tool not installed or failed, or
  `MUTATION_AUDIT_TIMEOUT` passed. The other modules' rows still print.

## How it mutates

- **Python**: cosmic-ray, narrowed by `cr-filter-git`, in a throwaway worktree
  of `HEAD` (the checkout's `.venv` and `node_modules` linked in), one mutant
  at a time. It runs
  `python -m pytest -x -q <sibling tests>` from the skills repo's `.venv`, so a
  mutant only another file's test would kill shows as a survivor.
- **JavaScript**: StrykerJS with `--mutate <file>:<from>-<to>` per changed
  range (`../SKILL.md` § JavaScript targets; `MUTATION_CONCURRENCY` workers).
  A mutant that reaches outside the changed lines is not made.

A test that runs the installed copy of the module (an absolute path under
`~/.agents/skills`) never sees the mutant, which then survives.

**Cost.** One test run per mutant. A whole new module against a slow suite
runs for as long as the hour limit; run it in the background. A stopped run
(SIGINT, SIGTERM, SIGHUP) removes its worktree and test processes; a SIGKILL
cannot, and `git worktree list` then shows the leftover.

## Against single-diff witness mode

| | Diff-scoped mode | Single-diff witness mode |
|---|---|---|
| Who writes the mutation | the tool, many | you, one patch |
| Question | which changed lines are unwatched | does this test notice this change |
| Result | survivors, information | `red` / `green` / `unknown`, ledgered in a review |

A diff run's survivor is a lead. To prove a test now catches it, use
`witness.sh` or `witness-check.sh`.
