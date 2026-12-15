---
name: ci-downloads
description: "Find GitHub Actions steps and local gates (justfiles, tests/*.sh, hook scripts) that download a tool on every run: playwright install, curl piped to a shell, wget, pip, go or cargo install, uvx, and npx of an unlisted package."
disable-model-invocation: true
argument-hint: "[path]"
---

The rule, for every repo: **a tool a check needs is installed (apt, the CI
image, a pinned dev dependency that ships its binary, or a cache), never
downloaded while the check runs.** A download on every run fails the check on
the host's rate limit or outage: the `shellcheck` npm wrapper re-downloaded
its binary each CI run and GitHub's rate limit failed penpa-edit CI twice
(Chris, 2026-11-24, penpa-edit#416).

The same holds in a local gate: install the tool once, as a pinned dev
dependency in the lock run with `uv run` or `npm exec` from the installed copy,
or a `uv tool install` or system package. `uvx`, `npx` of an unlisted package
and `pip install` in a justfile, gate script or hook download it again on each
run (grid-hunts, 2026-12-13: its gate fetched ruff with `uvx`).

`audit.py` in this skill's directory carries it out, mechanically. Two things
run it: the `warn-ci-download.sh` hook after an Edit or Write of a workflow or
action file or a local gate file in any repo (it warns and never blocks), and
this audit, in the `/all-audits` sweep.

## What it reads

**CI:** each step's `run:` in the repo's `.github` folder: every YAML file in
its workflows folder, and each action's `action.yml` in its actions folder,
installed packages apart.

**Local gates**, anywhere in the repo: justfiles (`justfile`, `.justfile`,
`*.just`; recipe lines and backticks), `*.sh` directly under a `tests/` folder,
and hook scripts (`*.sh` directly under a `hooks/` folder, and the `.githooks`
and `.husky` scripts). Fixtures, installed packages, build output and worktrees
are left out.

A local gate has four of the findings below: `uvx <tool>` (`uv tool run`
alike), the `npx` family and `pnpm dlx`/`yarn dlx`, `pip install`, and
`curl … | sh`; a bare `# ci-download-ok` too. The rest pass there, since a
setup recipe may install a browser or a binary once. A CI step has every
finding but `uvx`.

**A finding:**

- `playwright install`, and `playwright install-deps` in a job that caches no
  `ms-playwright` folder
- `curl … | sh` or `| bash`, and a shell, `eval` or `source` handed a
  `$(curl …)` or `<(curl …)`
- `wget`
- `uvx <tool>` and `uv tool run <tool>` without `--offline` (local gates only)
- `pip install`, `go install`, `cargo install`
- `npm install <package>`, `-g` included
- `pnpm dlx` and `yarn dlx`
- `npx <tool>` (`bunx` and `npm exec` alike) where no `package.json`
  dependency (repo root or the step's `working-directory`; for a local gate, its
  folder or one above it) provides the tool, by name or by a bin the lock file
  or `node_modules` lists for it (`tsc` of a listed `typescript` is known
  without either)
- a `# ci-download-ok` comment with no reason

**It passes:**

- a step whose `if:` reads `steps.<id>.outputs.cache-hit` of an earlier
  `actions/cache` or `actions/cache/restore` step in the same job
- `playwright install-deps` beside a cached `ms-playwright`: it installs apt
  packages, which the cache cannot restore
- a step marked `# ci-download-ok: <reason>`: on the command's own line, on the
  step's first line or its `run:` line, or alone on the line above any of those.
  In a local gate: on the command's own line or alone on the line above it
- `npm ci`, `npm install` with no package named (it installs from the lock
  file), `uv sync`, `apt-get`, `npx --no-install`

It reads no script a step calls, no `uses:` action and no quoted string handed
to another shell (`bash -c "…"`). A download hidden in one of those is not
found.

**Quoted command, check by eye.** A gate that keeps its commands as data
(`printf '%s\n' "uvx ruff check src"`, run later) hides them from a reader of
commands, and a message can quote the same words (`echo 'npx playwright install
chromium'`), so no static rule tells the two apart. The checker prints a second
section, `quoted command, check by eye:`, with `file:line: <string>` for each
quoted string that is a whole word of a command and whose first word is a
download command it flags in that file (the same findings, the same local-gate
and CI split, `npx` of a listed package passing). It is no finding: it changes
no exit status, adds no `--run` row, and a string already reported as the
command's own finding is not repeated. A reader decides whether each string
runs; if it does, fix the gate or mark the line `# ci-download-ok: <reason>`.

## Buckets & categories

- **`unguarded`** (actionable) — every row. `category`: `playwright-install`,
  `playwright-install-deps`, `curl-pipe-shell`, `wget`, `pip-install`,
  `go-install`, `cargo-install`, `npm-install`, `npx-fetch`, `uvx-fetch`,
  `bare-allow-marker`.

## Run

0. **Applicable?** Step 2 answers it: exit 3 prints `not applicable: no
   .github/ or local gate file`. Stop there, write no findings log, and report
   that line as the headline with a manifest
   `"not_applicable": "no .github/ or local gate file"` (count 0).

1. **Scope.** The repo `$ARGUMENTS` names, else per
   `~/.agents/skills/all-audits/SKILL.md`'s Scope section. The repo root is the
   scope.

2. **Run the checker.**
   ```sh
   mkdir -p .scratch/ci-downloads
   python3 ~/.agents/skills/ci-downloads/audit.py --run <repo> > .scratch/ci-downloads/rows.jsonl
   ```
   **Any other non-zero exit is a failed audit, never "no findings":** a file
   that cannot be read or parsed prints the cause and no rows. Report the audit
   failed with that cause and stop.

3. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`: the rows as printed,
   less any the swept repo's `.audit-ignore.md` rejects
   (`~/.agents/skills/all-audits/harness/IGNORE-FILE.md`). The audit changes no
   file. Metabar: `N unguarded`; findings grouped by category with counts.

The checker alone, on files or a repo folder, prints `file:line: <reason>` and
exits 0 clean, 1 on findings, 2 on unreadable input:

```sh
python3 ~/.agents/skills/ci-downloads/audit.py <path>...
```
