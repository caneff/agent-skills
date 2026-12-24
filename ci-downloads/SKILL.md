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

**The declared seam.** A repo's own gate is the one its `AGENTS.md` § End-to-end
seam names, wherever it sits. The audit reads each script the `Seam`, `Narrowed`
and `Slice` commands run (`node run-tests.mjs`, `bash x.sh`, `./x.sh`,
`uv run x.py`, and `npm run <name>` / `npm test` followed into `package.json`'s
`scripts`; `yarn <name>` and `pnpm <name>` alike), and the test files by name:
`*.test.*` and `*.spec.*` in JavaScript or TypeScript, `*_test.py`, `test_*.py`
and `*.sandbox.*`, anywhere in the repo. That is an approximation of "the test
files the runner runs": a runner whose tests are named otherwise has those
files unread, and nothing says so. In a script or test
file a download is an argument list, so each list that is a program and its
arguments is read as the command it spells (`execFileSync('uv', ['run',
'--with', 'pillow'])`, `subprocess.run(["uvx", "ruff"])`), a `...NAME` spread of
an array the same file defines spelled out. A list whose program arguments
come from a variable the file does not define (`['...BASE_FROM_ELSEWHERE',
...]`, `spawn('npx', [pkg])`) is a `check-by-eye` row, `quoted-command`.
A `// ci-download-ok: <reason>` or `# ci-download-ok: <reason>` marks one.
A seam command the audit cannot follow to a file (`make
check`, a missing file, an `npm run` script `package.json` lacks, a language it
does not read), or an `AGENTS.md` it cannot read, is a `check-by-eye` row,
`seam-unread`, `not checked: <what>` (the checker alone prints them under `not
checked (declared seam):`): never "not applicable", never clean. The
`warn-ci-download.sh` hook does not follow the seam: it keeps `is_gate`'s paths,
since reading `AGENTS.md` on every edit of every code file costs more than the
sweep's catch of a seam file the hook never saw.

A local gate has six of the findings below: `npm ci`, `uvx <tool>` (`uv tool
run` alike), `uv run --with <package>`, the `npx` family and
`pnpm dlx`/`yarn dlx`, `pip install`, and `curl … | sh`; a bare
`# ci-download-ok` too. The rest pass there, since a setup recipe may install a
browser or a binary once. A CI step has every finding but `uvx`, `uv run
--with` and `npm ci`.

**A finding:**

- `playwright install`, and `playwright install-deps` in a job that caches no
  `ms-playwright` folder
- `curl … | sh` or `| bash`, and a shell, `eval` or `source` handed a
  `$(curl …)` or `<(curl …)`
- `wget`
- `uvx <tool>` and `uv tool run <tool>` without `--offline` (local gates only)
- `uv run --with <package>` (`--with-requirements` alike) without `--offline`
  among uv's flags, or `UV_OFFLINE=1` before it (local gates only): with a stale
  cached index it asks PyPI, and with an empty cache it downloads the package
- `pip install`, `go install`, `cargo install`
- `npm install <package>`, `-g` included
- `npm ci` (local gates only): it empties `node_modules` and installs it again.
  Dependencies are installed once, in the primary checkout, and every worktree
  shares them; a gate calls the shared installer instead,
  `python3 ~/.agents/skills/common/scratch_run.py install <dir> <seconds>`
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
- `npm ci` in a CI step, `npm install` with no package named (it installs from
  the lock file), `uv sync`, `apt-get`, `npx --no-install`

It reads no script a step calls and no `uses:` action. A command inside a
quoted string handed to another shell (`bash -c "…"`) is not read as a command:
at most it is listed by eye, below.

**Quoted command, check by eye.** A gate that keeps its commands as data
(`printf '%s\n' "pip install ruff"`, or `CMD="pip install ruff"`, run later)
hides them from a reader of commands, and a message can quote the same words
(`echo 'npx playwright install chromium'`), so no static rule tells the two
apart. The checker prints a second section, `quoted command, check by eye:`,
with `file:line: <string>` for each quoted string that is a whole word of a
command (or of an assignment's value) and whose first word is a download
command it flags in that file (the same findings, the same local-gate and CI
split, `npx` of a listed package passing). A string with a `$(…)` in it is not
listed. It is no finding: it changes no exit status, and a string already
reported as the command's own finding is not repeated. `--run` writes each as
a `check-by-eye` row. A reader decides whether each string runs; if it does,
fix the gate or mark the line `# ci-download-ok: <reason>`.

## Buckets & categories

- **`check-by-eye`** (not actionable until read) — a quoted string that begins
  with a download command (`category`: `quoted-command`), or a part of the
  declared seam that was not checked (`category`: `seam-unread`).

- **`unguarded`** (actionable) — every row. `category`: `playwright-install`,
  `playwright-install-deps`, `curl-pipe-shell`, `wget`, `pip-install`,
  `go-install`, `cargo-install`, `npm-install`, `npm-ci`, `npx-fetch`, `uvx-fetch`,
  `uv-run-with`, `bare-allow-marker`.

## Run

0. **Applicable?** Step 2 answers it: exit 3 prints `not applicable: no
   .github/ or local gate file`: no CI, no gate file and no declared seam.
   Stop there, write no findings log, and report that line as the headline
   with a manifest `"not_applicable": "no .github/ or local gate file"` (count 0).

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
   file. Metabar: `N unguarded` (`, M check by eye` when there are any); findings
   grouped by category with counts.

The checker alone, on files or a repo folder, prints `file:line: <reason>` and
exits 0 clean, 1 on findings, 2 on unreadable input:

```sh
python3 ~/.agents/skills/ci-downloads/audit.py <path>...
```
