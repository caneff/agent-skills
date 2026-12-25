---
name: setup-python-repo
description: Set up a new Python repo — or convert an existing one — to my standard 2026 agent-assisted stack (uv, ruff, ty, pytest, pre-commit, justfile, AGENTS.md).
disable-model-invocation: true
---

# Set up a Python repo

Bring a repo to my standard stack: **uv, ruff, ty, pytest, pre-commit, justfile,
AGENTS.md.** Works on an empty dir (new) or an existing repo
(convert). The **target state is identical** either way — only the starting
point differs.

## 0. Detect: new or convert

Run `git remote -v`, `ls`, and read any `pyproject.toml`.

- **Empty / greenfield** → follow the steps below.
- **Existing project** (has `pyproject.toml`, source, or history) → **read
  [`convert.md`](convert.md) and follow it instead**, then rejoin at step 8
  (Verify). Convert is non-clobbering; the steps below assume a clean slate.

**Done when:** you've classified the repo and, if converting, loaded
`convert.md` (which itself rejoins here at step 8).

## 1. Init + structure

```bash
uv init --lib --name <pkg>      # src layout + uv_build + py.typed
```

Target layout (interleaved tests — test sits next to the code it tests):

```
src/<pkg>/__init__.py
src/<pkg>/py.typed
src/<pkg>/<module>.py
src/<pkg>/<module>_test.py     # *_test.py suffix, NEVER test_*.py
pyproject.toml
```

`uv init --lib` already writes `.python-version`, `.gitignore`, `README.md`, and
uses the `uv_build` backend — later steps *merge into* these, don't clobber them.

Write one real test beside the code, for example `src/<pkg>/greeting_test.py` over
the function `uv init` generated: pytest exits 5 when it collects nothing, and
step 8 needs a green gate.

**Done when:** `src/<pkg>/py.typed` exists, layout is src, not flat, and one
`*_test.py` asserts something.

## 2. Python version

Set `requires-python = ">=3.14"` and write `.python-version` = `3.14`.

**Done when:** both agree on 3.14.

## 3. Dependencies

Ask the optional data-science set — one round, defaults shown, veto any:

- **pandas + pandas-stubs** — [Y]  (pulls numpy transitively)
- **plotly** — [Y]
- **marimo** — [n]

```bash
uv add pandas pandas-stubs plotly        # whichever were kept
uv add --dev ruff ty pytest pytest-cov hypothesis pre-commit
uv tool install rust-just                # the `just` binary, in-ecosystem (needed for the justfile)
```

Every Python test in the repo is a pytest test
(`~/.agents/skills/docs/adr/0007-pytest-everywhere.md`): pytest is a declared
dev dependency, and tests use pytest's idiom, never `unittest.TestCase`,
`unittest.mock` or an assert-at-import script. Where a test needs a mock, also
`uv add --dev pytest-mock` and use its `mocker` fixture.

`uv add --dev` pins exact versions in `uv.lock` — that IS the pin (ty is beta;
the lock is what stops it floating).

**Done when:** dev group has all six tools and `uv.lock` exists.

## 4. Config

Merge the blocks from [`templates/pyproject-snippet.toml`](templates/pyproject-snippet.toml)
into `pyproject.toml` (ruff, ty, pytest, coverage, wheel-exclude). Don't
clobber the `[project]` uv already wrote — merge, don't overwrite.

**Done when:** `uv run ruff check .` and `uv run ty check` both execute (may
report findings — that's fine; they must *run*).

## 5. Gates: pre-commit

Copy [`templates/pre-commit-config.yaml`](templates/pre-commit-config.yaml) →
`.pre-commit-config.yaml`, then:

```bash
uv run pre-commit autoupdate      # refresh hook revs to current
```

Do **not** run `pre-commit install`: it takes the `pre-commit` and `pre-push`
hook slots that `implement-dispatch` owns, and dispatch then refuses the repo.
The first dispatch installs the hooks itself; its wrapper runs
`.pre-commit-config.yaml` through `pre-commit hook-impl`, so `pre-commit`
must be on `PATH` (`uv tool install pre-commit`).

Pattern: upstream isolated hooks (ruff, hygiene) + one `local` system hook for
`ty` (ty needs your venv to resolve imports). **pytest is NOT a hook** — too
slow for every commit; it runs in the merge gate (`just check`) only.

**Hook budget: 10 seconds.** It bounds one commit, so time
`uv run pre-commit run --files <one .py file>`, on a second run, after the hook
environments are installed. A hook that puts it over moves into `just check`.

**Done when:** `uv run pre-commit run --all-files` executes end to end, and the
one-file run is within the budget.

## 6. Gates: merge gate

CI is local, not GitHub Actions
(`~/.agents/skills/flow/claude/WORKFLOW.md` § CI): the merge gate is the
command `AGENTS.md`'s `## End-to-end seam` section names, and no workflow files
get copied. The lane's merges (`drain`, `implement`) run it; the `AGENTS.md`
template in step 7 declares it as `just check`. Nothing reads `git config
land.testcmd`, so set none.

**Done when:** after step 7
`python3 ~/.agents/skills/implement/selector_check.py command --root .` prints
`just check`.

## 7. Docs + task runner

Copy these templates, filling `<pkg>` / project one-liner:

- [`templates/AGENTS.md`](templates/AGENTS.md) → `AGENTS.md` — thin router:
  overview + commands + pointers. No CLAUDE.md.
- [`templates/CODING_STANDARDS.md`](templates/CODING_STANDARDS.md) →
  `CODING_STANDARDS.md` — the standards a reviewer loads to judge a diff.
- [`templates/justfile`](templates/justfile) → `justfile` — `just check` runs
  the whole gate.
- [`templates/gitignore`](templates/gitignore) → `.gitignore`.
- [`templates/LICENSE`](templates/LICENSE) → `LICENSE` — MIT, fill year + author.
- `README.md` — stub if missing.

Fill AGENTS.md's `## Data sources` from the repo: one command per source an
agent can read (logs, a running page, a database, the tracker). Delete the line
of a source the repo does not have.

**Done when:** AGENTS.md points at `just check` and `CODING_STANDARDS.md`, and
every Data sources line holds a real command, with no `<command>` left.

## 8. Verify (local, before it goes public)

```bash
just check      # ruff + ty + pytest — must be GREEN
```

Fix anything red. A repo that fails its own gate must not become a remote
artifact.

**Done when:** `just check` is fully green.

## 9. GitHub (new repos only — LATE, after green)

```bash
git add -A && git commit -m "Initial setup: uv + ruff + ty + pytest"
gh repo create <name> --source=. --private --push
```

Push a working repo, not a WIP. Skip if converting an already-remote repo.

**Done when:** the remote exists.

## 10. Matt Pocock skills config

Ask me to type `/setup-matt-pocock-skills` (issue tracker / triage labels /
domain docs), and wait. It is user-invoked, so you cannot invoke it, and you do
not read its file and follow it by hand instead. It runs **after** AGENTS.md
exists (it writes its `## Agent skills` block there) and after the remote exists
(it inspects `git remote` for the issue tracker).

**Once it is running, don't ask its three questions — my answers are always the
same, and the skills repo's root `AGENTS.md` (`~/.agents/skills/AGENTS.md`:
Issue tracker, Triage labels, Domain docs) states them. Use those answers and
proceed without stopping.**

Only stop to ask if the repo state contradicts them (e.g. no GitHub remote).

**Done when:** `docs/agents/*` exist and AGENTS.md has an `## Agent skills` block.

## Notes

- **ty is beta.** Its `[tool.ty]` surface drifts — the snippet was verified but
  re-check against current ty docs if a key is rejected.
- Everything except layout/packaging is identical for libraries and apps —
  there is no lib/app fork. "Publish" is a later, separate act.
