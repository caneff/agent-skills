# Answer key

ruff runs over `error-handling/fixtures/sample.py`:

```sh
scope="$(realpath error-handling/fixtures/sample.py)"
~/.agents/skills/.venv/bin/ruff check --select BLE001,E722,S110,S112,B904,SIM105 --output-format json "$scope"
```

Ruff reports each silenced block under several rules: `BLE001` and `S110`
at the `except`'s row (14, 25), and `SIM105` at the `try`'s row (23) with an
`end_location` that spans the statement. `parse_findings` moves the `SIM105`
hit onto the handler inside that span, so the run gives one row per handler,
two rows for the two except blocks, each naming every rule that fired.

`python3 error-handling/audit.py --run error-handling/fixtures/sample.py`
produces (path shortened to `sample.py`):

```json
{"bucket": "fix", "file": "sample.py", "line": 14, "category": "bare-except", "summary": "bare except at /home/caneff/.agents/skills/.claude/worktrees/agent-af9b71be1d47ff536/error-handling/fixtures/sample.py:14 (BLE001, S110)", "failure": "", "extra": {"codes": ["BLE001", "S110"]}}
{"bucket": "fix", "file": "sample.py", "line": 25, "category": "bare-except", "summary": "bare except at /home/caneff/.agents/skills/.claude/worktrees/agent-af9b71be1d47ff536/error-handling/fixtures/sample.py:25 (BLE001, S110, SIM105)", "failure": "", "extra": {"codes": ["BLE001", "S110", "SIM105"]}}
```

## Expected findings table

| # | Function | Line(s) | Codes | Parser bucket | Pass-two bucket | Reason |
|---|----------|---------|-------|----------------|------------------|--------|
| 1 | `load_config` | 14 | BLE001, S110 | `fix` | **`fix`** | Catches `Exception` broadly and drops it with no re-raise, no log, no comment explaining why. Nothing in context justifies the silence. |
| 2 | `notify_best_effort` | 25 | BLE001, S110, SIM105 | `fix` | **`justified`** | Same tool signature as #1 — broad except, silent pass — but the comment at line 26-27 documents a deliberate reason: notification failures are expected and must never break the caller's primary operation. Pass two must read the comment and reassign this function's row to `justified`, distinguishing them from `load_config`'s identical-looking but unjustified swallow. |

Tally: 2 mechanical rows (parser, all `bucket: fix` by default), pass-two
verdict: 1 `fix` (row 1), 1 `justified` (row 2).

## Shell

`fixtures/sample.sh`, run through `shell_audit.py` (repo root as `<root>`, the
file tracked). shellcheck is the pinned `shellcheck-py`, recorded from the real
tool:

```sh
shellcheck --norc -S style -f json1 error-handling/fixtures/sample.sh
```

It reports one comment: `SC2086` (info) at line 19 (`ls $1`, unquoted). It
reports nothing on lines 6, 11 or 15, which is why the silence scan exists.

The scan's rows, all `bucket: fix` from the parser:

| Line | Category | Pass-two bucket | Reason |
|------|----------|-----------------|--------|
| 1 | `no-set-e` | **`fix`** | No `set -e`; the header comment says so, and a comment is not a reason the script runs without it. |
| 6 | `or-true` (+ `devnull-stderr`) | **`fix`** | `cp ... 2>/dev/null \|\| true`: a failed copy vanishes and the script carries on. |
| 11 | `or-true` (+ `devnull-stderr`) | **`justified`** | `rm -f ... \|\| true` with a comment naming why: best-effort cleanup, never fatal. |
| 15 | `no-pipefail` | **`fix`** | `grep \| sort` with no `pipefail`: a failing `grep` is masked by `sort`'s exit. |
| 19 | `shellcheck` SC2086 | **`fix`** | Unquoted `$1`; not a silence, but shellcheck's finding stands. |

Tally: 5 mechanical rows, 1 `justified`.

## JavaScript

`python3 error-handling/js_audit.py <root>` over a git repo holding only
`fixtures/sample.mjs`; `js_audit_test.py` checks this table against the real
pinned ESLint.

| line | category | why |
|---|---|---|
| 3 | `empty-catch` | `catch {}` |
| 5 | `empty-catch` | `catch (e) {}` |
| 9 | `empty-catch` | a comment alone is still an empty catch |
| 13 | `empty-promise-catch` | empty handler |
| 14 | `empty-promise-catch` | returns only `undefined` |
| 15 | `empty-promise-catch` | returns only `null` |
| 17 | `log-only-catch` | `console.log` and nothing else |
| 19 | `log-only-catch` | `console.debug` and nothing else |
| 39 | `empty-catch` | disabled with no reason |
| 42 | `empty-catch` | the disable names another rule |

Lines 21 to 31 handle, rethrow or return a value. Lines 34 and 36 disable the
rule with a reason.

Judgment pass: lines 3, 5, 13, 14, 15, 17, 19, 39 and 42 are `fix`. Line 9 is
`justified`: its comment says why the failure is expected.
