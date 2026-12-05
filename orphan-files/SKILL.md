---
name: orphan-files
description: Find files, fixtures, docs, environment variables and config keys that nothing in the repo uses, so they can be deleted — and sort the truly orphaned from the ones reached by a mechanism a reference index cannot see.
disable-model-invocation: true
argument-hint: "[path]"
---

Index who names what, then judge each hit. The index sees imports, path
strings and file names; it cannot see a slash command, a hook registered in
settings, a glob, or a variable a deployment sets. That is the judgment pass.

**Two passes.** `audit.py` in this skill's directory is pass one, mechanical:
it builds the reference index over the files git tracks and prints findings
rows, every row `bucket: unsure`. The judgment pass reads those rows and
assigns the bucket. Function-level dead code is `dead-code`'s and unused
dependencies are `dependencies`'; this audit reports neither.

## Buckets & categories

- **`orphan`** — nothing reaches it. Delete it.
- **`reached`** — the index found no name, but a mechanism it cannot see
  reaches it (below). Say which in `failure`.
- **`unsure`** — the evidence does not settle it.

`category`:

- `unreferenced-file` — a script, a fixture, golden or data file, or a doc
  that no other tracked file names by import, path string or file name.
  `extra.file_class` says which.
- `env-read-never-set` — the code reads the variable (`os.environ`,
  `os.getenv`, `process.env`) and nothing in the repo sets it: no export, no
  workflow `env:`, no `.env` file, no test's `setenv`. `extra.has_default`
  says whether every read has a fallback. Platform variables (`HOME`, `PATH`,
  `GITHUB_*`, `XDG_*`) are not reported.
- `config-set-never-read` — a config file (`.env*`, YAML, JSON, TOML) sets
  an `UPPER_SNAKE` key and no other line in the repo mentions it. Ordinary
  keys (4+ characters) are checked too, in tracked YAML, JSON and TOML files
  only; lockfiles, toolchain manifests (`package.json`, `pyproject.toml`),
  dot-directory files, tests and fixtures are skipped, because a tool reads
  their keys by schema.

## Run

0. **Any language.** The index reads text, so there is no `--applicable` step.

1. **Scope.** Audit `$ARGUMENTS` if given, else per
   `~/.agents/skills/all-audits/SKILL.md`'s Scope section. The repo root is the
   scope: a file is orphaned against the whole repo, not a subfolder.

2. **Pass one.**
   ```sh
   mkdir -p .scratch/orphan-files
   python3 ~/.agents/skills/orphan-files/audit.py --run <repo> > .scratch/orphan-files/rows.jsonl
   ```
   **A non-zero exit is a failed audit, never "no findings".** `git ls-files`
   failing, a repo with no tracked files, and a tracked file that cannot be
   read each print the cause and no rows: report the audit failed with that
   cause and stop. A binary or over-1 MB file is skipped, since it names
   nothing.

3. **Pass two — judge every row.**
   - **Unreferenced file.** Look for what the index cannot see, in this order:
     a skill directory (`SKILL.md`, its `references/`), a slash command or
     hook named in `settings.json`, a `package.json` `bin`/`scripts`/`main`
     entry, a console-script entry in `pyproject.toml`, a glob or directory
     walk that reads the file's folder (`glob(`, `readdir`, a test that
     parametrizes over every file in `fixtures/`), a path built at run time,
     and a tool that finds it by name (`conftest.py`, a workflow folder,
     `index.html`). Found: `reached`, naming it. A fixture whose test the git
     log shows deleted, a script no workflow or doc runs, a doc about a design
     the repo dropped: `orphan`. A fixture only an `answer-key` names counts as
     named; read the key to see whether its test still exists.
   - **Env var read, never set.** Search for where it is set outside the repo:
     a deployment file, a README that tells the user to export it, a CI secret.
     Documented as the user's to set: `reached`. A read with no default that
     nothing sets or documents: `orphan` (the read fails the day it runs). A
     read with a default: `reached`, since the default is the setting.
   - **Config key set, never read.** Search the repo for the name under another
     spelling or in a tool's own config (a framework reads `PORT` itself).
     Read by something external: `reached`. Otherwise `orphan`.

4. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`. Every row obeys the
   swept repo's `.audit-ignore.md` (`all-audits/harness/IGNORE-FILE.md`). The
   audit reports and changes no file; deleting is a separate step Chris asks
   for by name. Metabar: `O orphan · U unsure`;
   actionable findings grouped by bucket then category with counts, since
   `reached` is not actionable
   (`findings-schema.md`, *Actionable only*); a callout for each
   `reached` row, the ones a naive index read would have told Chris to delete.

## Verify against the fixture

`fixtures/repo/` is a small tracked repo and `fixtures/answer-key.json` is the
key: the mechanical rows `audit.py --run` gives (an unreferenced script, an
unreferenced doc, a fixture whose test was deleted, an env var read and never
set, a config key set and never read), the files and variables it must not
report, and the verdict per row. `audit_test.py` copies the fixture to a
temporary git repo and compares the rows with the key.
