---
name: dependencies
description: Find dependencies a repo should not carry or should not lack — unused, undeclared, more than one major version behind, with a known security advisory, or two doing one job — in Python and JavaScript, and say whether an advisory's vulnerable code is reached.
disable-model-invocation: true
argument-hint: "[path]"
---

Run the dependency tools over the target, then judge each hit. The tools see
manifests and imports; they cannot see whether the advisory's function is
called, or that two packages do one job. That is the judgment pass.

**Two passes.** `audit.py` in this skill's directory is pass one, mechanical:
it runs the tools and parses their output into findings rows, every row
`bucket: unsure`. The judgment pass reads those rows and assigns the bucket.

## Buckets & categories

- **`fix`** — change the dependency list: delete an unused entry, declare an
  undeclared one, upgrade past an advisory or a major gap, drop one of two
  packages doing one job.
- **`keep`** — the tool flagged it, a mechanism it cannot see justifies it
  (below). Say which in `failure`.
- **`unsure`** — the evidence does not settle it.

`category`: `unused-dependency`, `undeclared-dependency`,
`vulnerable-dependency`, `outdated-dependency`, `duplicate-job` (the last one
is the judgment pass's alone; no tool reports it).

## Run

0. **Python and JavaScript only.** Run
   `python3 ~/.agents/skills/all-audits/harness/auditlib.py --applicable <scope> --languages Python,JavaScript`
   and follow `~/.agents/skills/all-audits/SKILL.md` § Not applicable: exit 3
   means this audit stops and reports `not applicable: <language>`.

1. **Scope.** Audit `$ARGUMENTS` if given, else per
   `~/.agents/skills/all-audits/SKILL.md`'s Scope section. The repo root is the
   scope: a manifest decides what is declared.

2. **Pass one.**
   ```sh
   mkdir -p .scratch/dependencies
   python3 ~/.agents/skills/dependencies/audit.py --run <repo> > .scratch/dependencies/rows.jsonl
   ```
   It runs, for a repo with `pyproject.toml` or `requirements.txt`, `deptry`
   (unused, undeclared) and `pip-audit` (advisories); for one with
   `package.json`, `knip` (unused, undeclared) and `npm audit` (advisories),
   plus `npm outdated` (a package more than one major behind). `knip` is the
   tool the skills repo's `package-lock.json` pins (`npm ci` there once).
   `deptry` and `pip-audit` are found on `PATH` and are never downloaded by the
   audit; the dev-group pin is open (#2078).

   **A non-zero exit is a failed audit, never "no findings".** A missing tool,
   a tool that crashes, output that is not the tool's report, and a repo with
   no manifest each print the cause naming the tool and print no rows: report
   the audit failed with that cause and stop. Python's outdated check is not
   in `--run`: when wanted, capture `uv pip list --outdated --format json` and
   parse it with `audit.py pip-outdated <file>` (same failure rule).

   `knip`'s unused-file, export and type findings are `dead-code`'s; this audit
   reads only its dependency half.

3. **Pass two — judge every row.**
   - **Unused.** Search for a non-import use the tool misses: a CLI the scripts
     run (`binaries`), a plugin named in a config file, a `@types/*` or
     stubs package for another dependency, an import by string. Found: `keep`,
     naming it. Otherwise `fix`.
   - **Undeclared.** Confirm the import is real code, not a test fixture or
     a generated file. A package that arrives only through another dependency
     is still undeclared. `fix`.
   - **Advisory.** Read the advisory (`extra.ids`, or the `url` in npm's
     report). State whether the repo calls the vulnerable function: `reachable:
     <file:line that calls it>`, `not reachable: <why>`, or `not determined`
     when it cannot be told. The mechanical row says `not determined` until
     you have read the call sites; never leave it unstated, and never write
     `not reachable` without having searched.
   - **Outdated.** A major gap of two or more. `fix` only when the newer
     version's changelog shows the repo's own use unaffected or fixed.
   - **Two dependencies doing one job.** From the manifest, name pairs in one
     role (two HTTP clients, two date libraries, two YAML readers, `requests`
     and `urllib3` called directly). Read their call sites; `fix` when one
     covers the other's every use here, with the call sites that would move.

4. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`. Every row obeys the
   swept repo's `.audit-ignore.md` (`all-audits/harness/IGNORE-FILE.md`). The
   audit reports and changes no file. Metabar: `N flagged · F fix · K keep · U
   unsure`; findings grouped by bucket then category with counts; callout for
   each advisory marked `reachable`.

## Verify against the fixture

`fixtures/answer-key.json` is the key: the mechanical rows each recorded
output must give, with where each output came from, and the verdict per
dependency. `fixtures/js/` is a JavaScript project with one unused
(`left-pad`), one undeclared (`chalk`) and one vulnerable (`lodash`)
dependency; its `knip-output.json`, `npm-audit.json` and `npm-outdated.json`
are captured output. `fixtures/py/` is the same shape for Python; its two
output files are **written to the tools' documented format, not captured**,
and the key says so. `audit_test.py` runs the parsers over them and covers the
failed-tool path.
