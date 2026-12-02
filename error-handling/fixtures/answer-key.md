# Answer key

Both tools run over `error-handling/fixtures/sample.py` with the **same
absolute scope path** so their `filename` fields align:

```sh
scope="$(realpath error-handling/fixtures/sample.py)"
~/.agents/skills/.venv/bin/ruff check --select BLE,TRY,B904,SIM105 --output-format json "$scope"
~/.agents/skills/.venv/bin/bandit -r "$scope" -f json -t B110,B112
```

Captured raw output (this repo, both tools; relevant fields, path
shortened to `sample.py` for readability):

```json
// ruff
[
  {"filename": "sample.py", "location": {"row": 14}, "code": "BLE001",
   "message": "Do not catch blind exception: `Exception`"},
  {"filename": "sample.py", "location": {"row": 23}, "code": "SIM105",
   "message": "Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`"},
  {"filename": "sample.py", "location": {"row": 25}, "code": "BLE001",
   "message": "Do not catch blind exception: `Exception`"}
]
```

```json
// bandit .results[]
[
  {"filename": "sample.py", "line_number": 14, "test_id": "B110",
   "issue_text": "Try, Except, Pass detected."},
  {"filename": "sample.py", "line_number": 25, "test_id": "B110",
   "issue_text": "Try, Except, Pass detected."}
]
```

`sample.py:23` is ruff's `SIM105` reporting at the `try`'s row, not the
`except`'s — bandit's `B110` and ruff's `BLE001` both report at the
`except`'s row (14, 25) for the same block. `parse_findings` merges same-line
hits into one row (14 and 25) and leaves 23 as its own row — three rows
total for two except blocks, which is correct: 23 and 25 are the *same*
silence (`notify_best_effort`'s except), just reported by ruff at two
different lines of that block.

Running `python3 error-handling/audit.py` over the captured JSON produces:

```json
{"bucket": "fix", "file": "sample.py", "line": 14, "category": "bare-except", "summary": "bare except at sample.py:14 (B110, BLE001)", "failure": "exception silenced with no visible re-raise or log: Do not catch blind exception: `Exception`; Try, Except, Pass detected.", "extra": {"codes": ["B110", "BLE001"]}}
{"bucket": "fix", "file": "sample.py", "line": 23, "category": "try-except-pass", "summary": "try except pass at sample.py:23 (SIM105)", "failure": "exception silenced with no visible re-raise or log: Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`", "extra": {"codes": ["SIM105"]}}
{"bucket": "fix", "file": "sample.py", "line": 25, "category": "bare-except", "summary": "bare except at sample.py:25 (B110, BLE001)", "failure": "exception silenced with no visible re-raise or log: Do not catch blind exception: `Exception`; Try, Except, Pass detected.", "extra": {"codes": ["B110", "BLE001"]}}
```

## Expected findings table

| # | Function | Line(s) | Codes | Parser bucket | Pass-two bucket | Reason |
|---|----------|---------|-------|----------------|------------------|--------|
| 1 | `load_config` | 14 | BLE001, B110 | `fix` | **`fix`** | Catches `Exception` broadly and drops it with no re-raise, no log, no comment explaining why. Nothing in context justifies the silence. |
| 2 | `notify_best_effort` | 23, 25 | SIM105 / BLE001, B110 | `fix` (both rows) | **`justified`** (both rows) | Same tool signature as #1 — broad except, silent pass — but the comment at line 26-27 documents a deliberate reason: notification failures are expected and must never break the caller's primary operation. Pass two must read the comment and reassign both of this function's rows to `justified`, distinguishing them from `load_config`'s identical-looking but unjustified swallow. |

Tally: 3 mechanical rows (parser, all `bucket: fix` by default), pass-two
verdict: 1 `fix` (row 1), 2 `justified` (rows 2-3, same silence).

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
