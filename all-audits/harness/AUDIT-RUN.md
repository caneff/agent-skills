# Audit Run — scope and the write-and-deliver step

Every audit skill in the set (see `all-audits/SKILL.md`) shares this scope
rule, the existence rule and this final step. A skill's own `SKILL.md` keeps
only its bucket names, category vocabulary, and metabar shape — it points here
instead of restating the sections below.

## Scope

Whole-repo is the default — the tree, not a git diff or recent-changes
review, and not any audit's own hot-spot default; `driver.py`'s
`audit_prompt` (in `audit_run.py`) enforces this on each audit process
it launches. This is the
one place the rule is stated: an audit that takes an explicit branch scope
instead resolves it via `git merge-base` against the origin's default
branch — never an assumed `main`.

A `.scratch/` tree holds earlier runs' reports and is never audited.

## Folders an audit skips

This is the one place the list is stated; an audit's `SKILL.md` points here.
An audit reads the project's own tracked source and skips:

- vendored, generated and dependency trees, and build output: `node_modules`,
  `dist`, `build`, `.venv`, `venv`, `vendor`, `mutants`, plus lockfiles;
- `.git/`, and any `worktrees/` tree: a git worktree mirrors the whole repo, so
  scanning it multiplies every finding once per worktree;
- every other dot-directory, `.scratch/` among them (earlier runs' reports),
  except the ones that hold executed code: `.github`, `.claude`, `.husky`,
  `.circleci`, `.gitlab`.

The code lists are `auditlib.EXCLUDED_DIRS` and `auditlib.KEPT_DOT_DIRS`;
`auditlib.kept_dir` applies both, and `excluded-dirs.json` mirrors them for the
`test-audit/audit.mjs` JS twin (§ Shared code).

## Whether it should exist

No audit keeps something, or only proposes tidying or describing it better,
because it is already there. Before you pass over a thing or propose polishing
it, ask whether it should exist or work this way at all, and look for the
reason: past rulings, ADRs, git history, and who uses it.

- **The reason still holds:** keep it, and name the reason.
- **The reason no longer holds:** propose removing or changing it.
- **No reason found:** say so, and put it to the user with what removing it
  would break. Being there does not count in its favor, and a missing reason
  is not proof that it is safe to remove. Log it as an open call: bucket
  `unsure`, category `no-reason-found`, with `no reason found` and what
  removal would break in `failure`. Every audit may use that bucket and
  category for this, whether or not its `SKILL.md` lists them, and the row is
  actionable. `polish-audit` logs bucket `suspected`, since its checker names
  its buckets. An audit with no findings log lists the item in its report as
  an open question. It never goes in a kept bucket, nor in one that says to
  remove or change the thing.

The cost of a change (saved data, people's habits, a large rewrite) is a fair
reason to keep something when the audit names that cost.

An audit whose `SKILL.md` names its own verdict for one of these cases logs that
one: `comment-audit` logs an unverified workaround comment as `excuse`.

Past rulings and ignore-file entries: `IGNORE-FILE.md` § New evidence.

## Shared code

A parser-style audit (one with an `audit.py`) imports
[`auditlib.py`](auditlib.py) via a two-line path hook instead of carrying its
own excluded-directory set, source walk, or parse CLI dispatch — see
`dead-code/audit.py` for the pattern. `auditlib.EXCLUDED_DIRS` is the one
definition of the excluded-directory set; regenerate its JSON mirror
(`excluded-dirs.json`, read by the `test-audit/audit.mjs` JS twin) with
`python3 auditlib.py --write-json-mirror excluded-dirs.json` whenever the set
or `KEPT_DOT_DIRS` changes. `auditlib.is_test_or_fixture` is the one
definition of the test-file, fixture and `__init__.py` check (mutation-audit's
`sibling_tests` uses it directly rather than keeping its own copy).

## Write the findings log and render the summary — the default deliverable

Write every finding to `findings.jsonl`, then draw a grouped summary
`report.html` from it, following
[`findings-schema.md`](findings-schema.md) for both — the JSONL schema and
the summary's grouped-overview shape. Make the report folder first, once per
run:

```sh
python3 ~/.agents/skills/all-audits/harness/pagelib.py report-dir <skill> <audited folder>
```

It prints `<report-dir>`, a new `.scratch/<skill>-<timestamp>/` at the top of
the audited folder's git workspace (under the folder itself outside git),
git-ignored: a repo that does not ignore `.scratch/` gets the entry in its
local `info/exclude`, so no tracked file changes. A non-zero exit made no
folder: report its message and stop, and never fall back to `/tmp`. Write
both files there, with any scratch file the audit makes on the way, then
open the summary and hand off its path per
[`HTML-REPORT.md`](HTML-REPORT.md), whose `pagelib.page()` /
`pagelib.copy_assets()` render the page and deliver its assets. Print the
one-line verdict and the summary's absolute path, nothing else.

## The manifest

When `driver.py` runs an audit as part of a sweep, its prompt names an
absolute manifest path and asks for one more file after the report:
a JSON object at that path —

```json
{"report_path": "/abs/path/to/report.html", "count": 3, "headline": "one-line verdict"}
```

`driver.py` reads this file to find your report; it never scans your
process's stdout for a path. A run outside a sweep (invoked directly as
`/name`, no manifest path in the prompt) writes no manifest — there's
nothing to hand it to. A sweep audit that crashes or times out with no
manifest renders as a named failure row in the index, never a silent
"no report" that could be mistaken for a clean pass.

A part of an audit that could not run is a **stated gap**: the audit writes
one line naming it to `gap.txt` beside its report, and the sweep copies it into
the manifest as `gap` and onto the audit's index line (`dead-code` with no
`package.json`).

An audit whose figure the sweep records adds a `numbers` object to the
manifest: `duplication` writes `"numbers": {"clone_percent": <jscpd's
`statistics.total.percentage`, a number>}`. A sweep that finds no such key
shows the number as missing, never 0 (`all-audits/sweep_numbers.py`).
