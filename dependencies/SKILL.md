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
   For a repo with `pyproject.toml` or `requirements.txt` it runs `deptry`
   (unused, undeclared); `pip-audit -r <pins> --no-deps --disable-pip`
   (advisories) over the pinned set, which is `uv export` of `uv.lock`, else
   `requirements.txt`, so no venv is built; and `uv pip list --outdated` over
   the repo's `.venv` (a package more than one major behind). For one with
   `package.json` it runs `knip` (unused, undeclared), `npm audit`
   (advisories) and `npm outdated` (more than one major behind). `knip` is
   the tool the skills repo's `package-lock.json` pins. `deptry` and
   `pip-audit` are the copies the skills repo's `uv.lock` pins, run from its
   `.venv/bin`. Nothing is installed or downloaded by the audit.

   **A non-zero exit is a failed audit, never "no findings".** A missing tool,
   a tool that crashes, output that is not the tool's report, and a repo with
   no manifest each print the cause naming the tool and print no rows: report
   the audit failed with that cause and stop. So does a Python repo with
   neither `uv.lock` nor `requirements.txt` (no pinned set to audit), and an
   outdated check that cannot reach the index. A Python repo with no `.venv`
   (a sweep's fresh checkout has none) keeps its other rows and gets one row
   saying its major-version lag was not checked; an `npm outdated` entry for
   a git or unregistered dependency is a row saying its gap is not checked.
   Neither is a failure, and neither is "none behind".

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
   audit reports and changes no file. Metabar:
   `F fix · U unsure`; actionable findings grouped by bucket then category with
   counts, since `keep` is not actionable (`findings-schema.md`,
   *Actionable only*); callout for each advisory marked `reachable`.

## Verify against the fixture

`fixtures/answer-key.json` is the key: the mechanical rows each recorded
output must give, with where each output came from, and the verdict per
dependency. `fixtures/js/` is a JavaScript project with one unused
(`left-pad`), one undeclared (`chalk`) and one vulnerable (`lodash`)
dependency; its `knip-output.json`, `npm-audit.json` and `npm-outdated.json`
are captured output. `fixtures/py/` is the same shape for Python; its
output files are captured too, and the key says how. `audit_test.py` runs
the parsers over them, runs `--run`'s Python pass on fake tools that print
them, and covers the failed-tool path.
