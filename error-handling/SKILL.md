---
name: error-handling
description: "Find swallowed errors — bare excepts, `except Exception: pass`, `|| true`, empty or log-only catches, silent drops, in Python, JavaScript and shell — and sort a justified silence from an unjustified one, enforcing the repo's fail-loud rule where a plain linter stops short."
disable-model-invocation: true
argument-hint: "[path]"
---

Run ruff (for JavaScript, ESLint; for shell, shellcheck and a
silence scan) over the target, then judge every hit: is this silence
deliberate and correct, or is an error going missing with nobody the wiser?
A plain linter flags `except Exception: pass` the same way whether it's a
documented, narrow, best-effort suppression or a lazy catch-all hiding a real
bug — the judgment pass here is what tells them apart.

**Languages: Python, JavaScript and shell.** The Python recipe is below;
JavaScript and shell each have their own mechanical pass
(§ JavaScript, § Shell). The judgment pass is the same question for all
three, and the repo's fail-loud rule is the standard.

**Two passes.** `audit.py` in this skill's directory is pass one for Python —
mechanical: run ruff, parse its JSON output into findings rows, one per
handler.
It never judges justified vs unjustified; every row it emits starts
`bucket: fix` (a caught-and-dropped exception is a real smell by construction
— same reasoning `duplication`'s parser uses for a token clone). The judgment
pass below reads those rows and reassigns the real bucket.

## Buckets & categories

- **`fix`** — the silence is unjustified: no re-raise, no log, no comment
  explaining why swallowing is correct here. Make it fail loud — log it,
  re-raise it, or narrow the caught type.
- **`justified`** — the silence is deliberate and correct: a documented
  reason (a comment naming why this failure is expected and safe to ignore),
  a genuinely-optional cleanup, or `contextlib.suppress` with a narrow named
  exception and a comment. Leave it while that reason still holds; one that no
  longer does is a `fix`
  (`~/.agents/skills/all-audits/harness/AUDIT-RUN.md` § Whether it should
  exist).
- **`unsure`** — flagged, and it isn't a clean fit for either bucket above:
  no comment, but the surrounding code makes the intent ambiguous rather than
  clearly careless.

`category` is the tool code slugged into a small closed set: `bare-except`
(ruff `BLE001` / `E722`), `try-except-pass` (ruff `S110` / `SIM105`),
`try-except-continue` (ruff `S112`), `raise-without-from` (ruff `B904`). Ruff
reports one handler under several rules, so the rules on one handler merge
into one row (`SIM105`, reported at the `try` line, moves onto its handler);
`bare-except` > `raise-without-from` > `try-except-continue` >
`try-except-pass` picks the row's category, and `extra.codes` lists every rule
that fired, so pass two sees the full mechanical picture. Style rules (`TRY`)
are not selected. A file ruff cannot parse was not judged: one `unparsed` row,
`unsure`.

## Run

0. **Python, JavaScript and shell only.** First run
   `python3 ~/.agents/skills/all-audits/harness/auditlib.py --applicable <scope> --languages Python,JavaScript,Shell`
   and follow ~/.agents/skills/all-audits/SKILL.md § Not applicable: exit 3
   means this audit stops there and reports `not applicable: <language>`;
   exit 0, go on.

1. **Scope tight.** Audit `$ARGUMENTS` if given; with no argument, scope
   defaults per `~/.agents/skills/all-audits/SKILL.md`'s Scope section. Skip
   vendored, generated, and dependency trees (`node_modules`, `dist`, `.venv`,
   `vendor`, build output, lockfiles) and any `.git/` or `worktrees/` tree.

2. **Pass one — run ruff over the scope.**
   ```sh
   mkdir -p .scratch/error-handling
   python3 ~/.agents/skills/error-handling/audit.py --run <scope> > .scratch/error-handling/python-rows.jsonl
   ```
   `<scope>` is the absolute path step 1 resolved, written into every command
   (a shell variable does not survive to the next Bash call, and the shell
   has no `ARGUMENTS`). ruff is the copy `uv.lock` pins, run from the skills repo's
   `.venv`; nothing is fetched. **A non-zero exit is a failed audit** (exit 3
   prints `INCONCLUSIVE: <why>`, with `uv sync` in `~/.agents/skills` when a
   tool is not installed): report it failed and stop, never "no findings".

   `audit.py`'s `parse_findings(ruff_json) -> list[dict]` is the
   tested parse seam (`~/.agents/skills/error-handling/fixtures/` +
   `answer-key.md` back it, mirroring `~/.agents/skills/dead-code/fixtures/`)
   — pure, no subprocess inside it, fed ruff's captured JSON text. This
   is a candidate list, not a verdict — every row still needs the judgment
   pass.

   **JavaScript.** When the scope holds JavaScript (`.js`, `.mjs`, `.cjs`,
   `.jsx`), run its pass too, over the same scope:
   ```sh
   python3 ~/.agents/skills/error-handling/js_audit.py <scope> > .scratch/error-handling/js-rows.jsonl
   ```
   What it reports: § JavaScript. **A non-zero exit is a failed audit**:
   report it failed and stop, never "no findings".

   **Shell.** When the scope holds shell (a `.sh`, `.bash` or `.bats` file,
   or a shell shebang), run its pass too, over the same scope:
   ```sh
   python3 ~/.agents/skills/error-handling/shell_audit.py <scope> > .scratch/error-handling/shell-rows.jsonl
   ```
   What it reports: § Shell. **A non-zero exit is a failed audit**:
   report it failed and stop, never "no findings".

3. **Pass two — judge every row.** For each row, read the except in context:
   is there a comment explaining why the silence is safe? Is the exception
   type narrow and named, or a blind catch-all? Is the failure re-raised,
   logged, or otherwise surfaced anywhere nearby? Reassign `bucket` per the
   rules above, and rewrite `summary` / `failure` to say *why* — "documented
   as an optional best-effort notification at line N" for a `justified`, "no
   comment, no re-raise, no log — a real error goes missing" for a `fix`.
   Judge each shell row by the rules in § Shell. A Python handler is one
   row; judge rows that point at the same block together and give them the
   same verdict.

4. **Write the findings log and render the summary — the default
   deliverable.** See
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md` for the shared
   write-and-deliver step (the report folder, `findings.jsonl` +
   `report.html`, opening, and the final print). This audit
   touches no code — fixing a swallowed error is a separate, opt-in step the
   user asks for by name. This skill's own bucket names and metabar:

   - **Log** — one JSONL line per merged hit. `bucket` is `fix` / `justified`
     / `unsure`. `category` is the tool-code slug (see above), or the
     JavaScript or shell category (§ JavaScript, § Shell). `extra.codes`
     carries every code that fired on that line.
   - **Summary** — the verdict, the `F fix · U unsure` metabar, the
     actionable findings grouped by bucket then category with counts;
     `justified` is not actionable (`findings-schema.md`, *Actionable only*).
     No per-hit cards. Call out the `justified` finds in a `vt-callout` — the
     ones a naive tool-only read would have wrongly told the user to fix.

## JavaScript

`js_audit.py <root>` in this skill's directory is pass one for JavaScript: it
prints one findings row per line of JSON for every tracked `.js`, `.mjs`,
`.cjs` and `.jsx` file, through the ESLint `package-lock.json` pins (`npm ci`
in `~/.agents/skills` installs it; nothing is fetched). The swept repo's
ESLint config is neither read nor written. Three shapes, the `category`:

- **`empty-catch`**: a `catch` block with no statement. A comment alone does
  not make it handled.
- **`empty-promise-catch`**: a `.catch()` handler with an empty body, or one
  that only gives back `undefined` or `null`.
- **`log-only-catch`**: a `catch` whose only statement is `console.log` or
  `console.debug`: logged, not handled.

A site is not reported when an `eslint-disable-line` comment on its line, or
an `eslint-disable-next-line` on the line above, states a reason
(`-- <why>`) and names no rule, `no-empty` or `no-restricted-syntax`. The
same comment with no reason leaves the finding, and the summary says so.
Block-wide `eslint-disable` suppresses nothing here. Several sites of one
shape on one line are one row, `extra.sites` counting them. A `.js` file that
is no strict module is read again as a classic script; a file ESLint cannot
parse either way is one `unparsed` row (`unsure`): it was not judged. A promise that is
never awaited or caught needs data flow and is not reported. Minified files
are read like any other; judge them, or reject them in `.audit-ignore.md`.

Judgment pass, same buckets: `justified` is a catch whose comment says why
this failure is expected and safe; `fix` is one that says nothing; an
`unparsed` row stays `unsure`.

## Shell

`shell_audit.py <root>` in this skill's directory is pass one for shell: it
prints one findings row per line of JSON for every tracked shell file (a
`.sh`/`.bash`/`.bats` suffix or a shell shebang). Two sources, listed
together and sorted by file and line; one line can carry a shellcheck row and
a scan row, and the judgment pass reads them together:

- **shellcheck** at every severity (`-S style`), the pinned `shellcheck-py`
  from the skills lockfile, never a binary on PATH. `category: shellcheck`,
  `extra.codes: ["SC2086"]`.
- **A silence scan** for what shellcheck does not flag: `or-true` (`|| true`,
  `|| :`), `devnull-stderr` (`2>/dev/null`, `&>/dev/null`, `>/dev/null 2>&1`),
  the scan reading inside a quoted `"$(...)"` too, `no-set-e` (no `set -e`,
  `set -o errexit` or `#!/bin/sh -e`; one row at line 1), `no-pipefail` (a
  pipeline in a script with no `pipefail`). When several fire on one line the
  priority is `or-true` > `devnull-stderr` > `no-pipefail`; `extra.codes`
  lists them all.

A shellcheck that is missing or fails makes the whole script exit non-zero
with a message and no rows: **a non-zero exit is a failed audit, never "no
findings"** — report it as failed and stop. It reads lines, not a shell
grammar, so a heredoc body or a `case` pattern `a|b)` can raise a row; judge
it and mark it `justified`.

Judgment pass, same buckets: `justified` is a silence with a comment naming
why the failure is expected and safe (`rm -f "$tmp" 2>/dev/null || true #
best-effort cleanup`); `fix` is a silence with no reason (a `cp ... || true`
whose failure leaves the script running on a missing file); `no-set-e` and
`no-pipefail` are `fix` unless the script says why it runs without them
(a sourced library, a script that checks `$?` itself). Pass the resolved scope as
`<root>`. Every row obeys the swept repo's `.audit-ignore.md`
(`all-audits/harness/IGNORE-FILE.md`); the audit reports and changes no file.

## Verify against the fixture

`~/.agents/skills/error-handling/fixtures/answer-key.md` is the fixture's spec — the captured
ruff output, the parser's mechanical rows, and the pass-two verdict
for each. Running this skill over `~/.agents/skills/error-handling/fixtures/` must reproduce
it exactly; the shell fixture is `fixtures/sample.sh`, its key the
`## Shell` section of `answer-key.md`, and `shell_audit_test.py` checks the
key against the real pinned shellcheck. The JavaScript fixture is
`fixtures/sample.mjs`, its key the `## JavaScript` section, checked by
`js_audit_test.py` against the real pinned ESLint.
