---
name: all-audits
description: Run every repo audit at once — nineteen audit skills in parallel, one HTML index linking each report, then grill through them one at a time and land the sweep as one spec per area.
disable-model-invocation: true
argument-hint: "[path] | multi [paths…] | triage <issue>"
---

Run the whole audit set over one repo in a single sweep. Nineteen audit skills fan
out in parallel, each as its own process; each writes a self-contained report;
the reports collect under one folder behind an `index.html` that links them. The
sweep runs to completion on its own: past the index, it grills every report
widest-first and lands the run as one spec per area. Grilling itself still
questions the user on each fresh finding, unless the user takes the batch
mode and is asked only the contested ones, and writes each rejection to the
audited repo's ignore file as it's decided; the single confirmation gate is only
about the tracker — nothing goes to a spec issue or its tickets before that
one approval. It **reports and files only** — no edit is applied, no PR is
opened.

## Scope

`$ARGUMENTS` names the repo path if given, else the current working directory.

Whole-repo by default, and the branch-scope exception — see
[`harness/AUDIT-RUN.md`](harness/AUDIT-RUN.md#scope).

## The set — nineteen skills

Each audits the whole repo. Most write a `findings.jsonl` + grouped-summary
`report.html` pair (see `harness/findings-schema.md`); the three structural
audits (`ponytail-audit`, `thermo-nuclear-code-quality-review`,
`improve-codebase-architecture`) render a full HTML report as their record, with
no log file:

- `ponytail-audit` — over-engineering: what to delete, shrink, or replace with stdlib.
- `test-audit` — tests that prove nothing or check the wrong thing.
- `comment-audit` — comments that do not earn their place.
- `thermo-nuclear-code-quality-review` — abstraction quality, giant files, spaghetti growth.
- `improve-codebase-architecture` — shallow modules and deepening opportunities.
- `audit-instructions` — instruction files (`CLAUDE.md`, `SKILL.md`) against Anthropic's current guidance.
- `dead-code` — functions, classes, imports (and JS files, exports) nobody calls.
- `duplication` — one behavior with two homes, token clones and same-data-two-ways.
- `error-handling` — swallowed errors against the repo's fail-loud rule.
- `docstring-coverage` — undocumented public API on a `py.typed` surface.
- `domain-drift` — code vocabulary that drifts from the project's domain terms.
- `type-tightness` — loose `Any` (and JS `any` in JSDoc), fake boundaries, and any suppression with no reason.
- `crap-audit` — per-function CRAP score (complexity² × uncovered fraction³ + complexity), real risk hotspots.
- `mechanism-audit` — stated rules with no mechanism behind them, and mechanisms nothing reaches.
- `dependencies` — dependencies unused, undeclared, more than one major version behind, or with a known advisory; two doing one job.
- `orphan-files` — scripts, fixtures, data files and docs nothing names; environment variables read and set nowhere, config keys set and read nowhere.
- `performance` — the slowest tests ranked against what only they cover, and code written slowly (a process or network call in a loop, a repeated parse, a quadratic loop).
- `ci-downloads` — CI steps that download a tool on every run with no cache guard; planned only on a repo that has a GitHub folder (#2053).
- `polish-audit` — what a person sees and uses in a shipped product; planned only on the repos in its `repos` field in `audits_data.py`, "not applicable" elsewhere. Its read-only lenses run in the sweep; its driven lens (clicks every control) and its designer lens (uses the product as a new user and gives opinions, #2230) are opt-in by name, never in a sweep (#2082).

`skill-audit` is **not** in the set (it scans the global skills directory, not
this repo), nor is `mutation-audit` (opt-in, one module); invoke it by name, or run
`driver.py mutation <repo> --modules a.py,b.py` for the scripted per-module
form. The whole repo is a separate explicit ask, never part of this sweep:
`driver.py mutation <repo> --all` (`mutation-audit/SKILL.md` § Whole-repo mode).
Mutation mode runs up to `MUTATION_JOBS` modules at once (default 4). Each
module gets its own worktree: a `.mjs`/`.js` one runs `npm ci` there only when
it has a `package-lock.json` and no `node_modules`; any other needs `uv.lock`
or `pyproject.toml` there and runs `uv sync`. No module's run opens its report;
the driver opens the mutation index (`collection/mutation/index.html`, printed
as `index:`) once, when the run finishes, and nothing when no page exists. A
standalone `/mutation-audit <module>` still opens its own. With neither
`--modules` nor `--all`, `mutation` takes its candidates from
`mutation-audit/audit.py`'s `plan` (the list `suggest` prints; the model's
prepass only ranks it) and orders them never-run first, then changed since
their recorded sha, then oldest run first, before `MUTATION_MAX` cuts. Each finished module is recorded under `mutation_modules`
in the per-repo cache file.

## Opt-in edits

**Every audit skill in the set reports by default.** Applying edits is opt-in
(the user asks by name) and lands as a reviewable PR on its own branch, never a
direct commit to main. Carry this into any new audit skill.

## The runnable sweep — `driver.py`

`driver.py` is the Python orchestrator that runs each guarded audit as its own
`claude -p "/name"` process and collects the reports. Each mode is a
subcommand with only its own flags — `sweep`, `index`, `multi`,
`multi-index`, `load`, `suggest`, `mutation` — and argparse refuses a flag
its mode does not take. `driver.py --help` lists the modes and `driver.py <mode> --help` is that
mode's flag reference; this doc doesn't restate them, so they can't drift apart. The stored sweeps and
their audit records on GitHub belong to `stored_sweeps.py`. A sweep is three
steps: `plan_sweep` asks the staleness cache what still needs running, `execute`
spawns the audits (the only step that does), and `collect` assembles the
collection and renders the index — the `index` mode calls `collect` alone.
`audits_data.py` holds the audit set — adding an audit is one entry there.

**Sweep numbers (#2081).** `collect` also gathers tracked lines by language, test
count, full-seam seconds (the repo's `**Seam**` command, timed; `SWEEP_NO_SEAM=1`
skips it), clone percentage (`duplication`'s manifest `numbers.clone_percent`) and
the ten worst CRAP scores (`crap-audit`'s findings log). `sweep_numbers.py` owns
them. They are stored as `collection/sweep-numbers.json`, shown on the sweep index
and filed in the audit record, each against the last stored sweep of that repo (no
change column on a repo's first sweep). A number whose source did not run is shown
as missing, never 0. A test count that met a kind of test file it cannot count
(`*.test.sh`) is shown as partial, naming the kinds. The full seam is timed only
on a default sweep (never with `--only` or `--short`) and not when the 1-minute
load is above `performance/audit.py`'s `MAX_LOAD`; that load is shown beside
the seconds. `index` and `load` recompute none. Nothing is gated on them.

**Staleness cache.** The two expensive LLM passes — `domain-drift` and
`type-tightness` — are gated: while the repo is materially unchanged since their
last run, they are skipped and their cached report is reused in the index, marked
"unchanged since `<sha>`". `should_run()` in `driver.py` owns the skip/run
decision; `driver.decide`/`driver.update_cache` gather git state, read/write the per-repo record at
`~/.cache/all-audits/<repo-key>.json`, and persists each gated report to a stable
location that survives the run-dir TTL prune (`RunDir` owns that folder layout
and the 3-day prune, for both the sweep and mutation mode). Skip holds only when the tree is
clean, fewer than `N` files (default 10) changed since the last-run SHA, no
change touched `domain-drift`'s ground-truth (`GLOSSARY.md`, `docs/adr/`), and the
last run is within the time backstop (default 30 days).

**Ignore file.** A repo can carry `.audit-ignore.md` at its root to suppress
findings it has already reviewed and rejected, so a sweep stops re-raising
them: every audit gets the file on its prompt, and the driver itself drops the
findings an entry's `match` line names. An audit may question an entry only
with new evidence. Opt-in per repo — see
[`harness/IGNORE-FILE.md`](harness/IGNORE-FILE.md).

## Pinned tools

An audit runs ruff, bandit, mutmut, ESLint, knip, tsc and Stryker from this
repo's own installs (`~/.agents/skills/.venv/bin`,
`~/.agents/skills/node_modules/.bin`), pinned by `uv.lock` and
`package-lock.json`, and never fetches them. A missing one is a failed audit:
report it, naming `uv sync` or `npm ci` in `~/.agents/skills`, and stop.
Never run the install yourself mid-audit and never borrow another copy.
The same holds for `test-audit`'s `@babel/parser`, locked in
`test-audit/package-lock.json`: the command to name is `npm ci` in
`~/.agents/skills/test-audit`. The one install an audit makes itself is
`crap-audit`'s `istanbul-lib-instrument` (its `SKILL.md`).

## Not applicable

Each audit lists the languages it can judge (`languages` in `audits_data.py`,
empty for an audit that reads any): `docstring-coverage` Python alone,
`dead-code` Python and JavaScript, `error-handling` and `type-tightness`
Python, JavaScript and Shell. On a repo with none of them, "nothing found" is
also what the audit not running produces, so a clean report would be a false
pass (#1751). The rule, stated once here:

- **The check.**
  `python3 ~/.agents/skills/all-audits/harness/auditlib.py --applicable <scope>`
  (with `--languages A,B` for an audit that lists more than Python, as
  `dead-code` and `type-tightness` do) prints `applicable` and exits 0, or
  prints `not applicable: <language>` and exits 3. It counts the files git
  tracks under `<scope>` (minus vendored and excluded trees), so an untracked
  stray `.py` or a report folder's `.js` assets never change the answer; a
  folder outside any git repo is walked instead. A repo with no recognised
  source at all is `applicable`.
- **Run on its own** (step 0 of each skill that lists its languages): on exit
  3 the audit stops there. Write no findings log, and report `not applicable:
  <language>` as the headline with a manifest `"not_applicable": "<language>"`
  (count 0). On exit 0, go on.
- **In a sweep.** `plan_sweep` asks once per sweep and `run_one` starts no
  `claude` process for the audits it rules out: it writes that manifest, a
  one-line report and a `not-applicable.txt` beside the report naming the
  language. Every index built over the collection (a sweep, `index --out`,
  `load`) reads that file, so the Status column says `NOT APPLICABLE:
  <language>` beside "open report", never an empty Status that reads as a
  clean pass, and the report is never cached as a clean result. The smoke
  test is the first audit that starts `claude`; with none, there is none.

An audit may also list `repos` (`polish-audit`, #2082): the repo names
(`name` of the origin's `owner/name`) it is planned for. Elsewhere `plan_sweep`
reports it not applicable by the same manifest and index path as above, with
the repo name as the reason; a checkout with no github.com origin has no name
and is not applicable. `auditlib.py --repo-applicable <audit> <repo>` is the
standalone check, same exit codes as `--applicable`. An audit's `sweep_scope`
line is appended to its sweep prompt, which is how `polish-audit`'s driven and
designer lenses stay out of every sweep.

An audit may also name a folder the repo root must hold (`needs_dir`:
`ci-downloads` needs `.github`, #2053). Without it `plan_sweep` reports it not
applicable by the same path, the reason being `no .github/`.

## Run

Two front doors, one engine. `driver.py` runs the whole sweep: each audit as its
own `claude -p "/name"` process, the report folders collected, `index.html`
built with the synthesis lede. Both doors call it.

The script, not a subagent, runs the audits: several set
`disable-model-invocation`, so the `Skill` tool refuses them from any agent and
a subagent fan-out silently loses them; a `-p "/name"` process is an explicit
slash invocation the gate honors.

From a terminal, run `driver.py` directly for its flags and the cache.

`--second-opinion` (`sweep`, `multi`) also runs every selected audit on `agy`
and shows both reports: an index column, files under `agy/` in `manifests/`,
`logs/` and `collection/` (`collection/agy/outcomes.json`: each status).
`SWEEP_AGY_JOBS` (default 1) sizes its pool; `SWEEP_AGY_TIMEOUT` (default 3000 s)
is its print timeout; both are checked as `SWEEP_JOBS` is. It spends `agy` quota
and has no budget gate. It cannot fail the sweep: a logged-out `agy`, a quota
refusal (the audits not yet started are skipped), a timeout or a missing report
is that audit's named status; the exit status and numbers read Claude alone.

When you are invoked in-session as `/all-audits [path]`:

1. **Resolve the repo.** Use `$ARGUMENTS` if given, else the current directory. If
   the argument is `short` (`/all-audits short [path]`), add `--short` to run only
   the three structural audits.

2. **Check the box, then run the script in the background.** Check it per
   `flow/claude/OPERATIONS.md` § Dispatch, the before-every-launch check. When
   the 1-minute load is above 24, stop and ask before launching. `SWEEP_JOBS`
   is how many audits run at once (default 4): set `<k>`, at least 1, from that
   check, lower on a busy box. Then launch under `job-run` and end the turn per
   `flow/claude/OPERATIONS.md` § Wait:
   `job-run --name all-audits-<repo> --timeout 0 --memory 12G -- env SWEEP_JOBS=<k> python3 ~/.agents/skills/all-audits/driver.py sweep [--short] <repo>`.
   In `--name`, `<repo>` is the repo's folder name, with each character other
   than a letter, digit, dot, dash or underscore replaced by `-`. Keep
   `job-run` first, so the background-job hook does not wrap the call again.
   The script does the fan-out, collection, `index.html` and lede. It reports
   only: it applies nothing and opens no PR. Do not fan out subagents yourself
   or invoke any audit through the `Skill` tool; that is the broken path this
   replaces.

3. **Report the index, then grill.** On wake, read the job's output
   (`~/.cache/agent-jobs/all-audits-<repo>/progress`). A run that ended with no
   `index:` line failed: report its `job-run --status` line and last output
   lines, and stop. The script prints `index: <path>` and opens that page
   itself — do not open it again. Print its absolute path and list the audits,
   then continue straight into the grill — no separate ask to start it — which
   walks every report widest-first per
   [`harness/GRILLING.md`](harness/GRILLING.md). It opens with one question,
   `harness/GRILLING.md` § Offer the batch mode.
   A non-zero exit with an index built ends on a `FAILED audits:` line. Before
   the grill, name each failed audit with its reason (its `[<name>] FAILED:`
   line) and its log, `<run>/logs/<name>.log` (`<run>/logs` is the `logs:`
   line). Grill the rest, and offer a re-run of the failed audits by name
   (`--out <run> --only <a>,<b>` on the launch line above). Never retry one
   silently.

## Multi-repo — `/all-audits multi [paths…]`

Sweeps several owned repos in one background run. Each repo is swept from a
fresh worktree of its default branch (`origin/<default>`, read from
`git symbolic-ref refs/remotes/origin/HEAD`, never assumed to be `main`; a
repo with no recorded `origin/HEAD` is not swept), one after another, and
stored under
`~/.local/share/all-audits/<repo>/<sweep-id>/` (`driver.py multi`). One page,
`~/.local/share/all-audits/multi/<sweep-id>/index.html`, links every repo's
sweep: the pass rewrites it after each repo finishes, so it is also the pass's
progress page, and opens it once at the end. No repo's own index opens during
the pass. The pass prints its path first, as `multi-repo index (rewritten as
each repo finishes): <path>`, and last, as `index: <path>`.

1. **Pick the repos.** With paths, use them and skip the ask. With none, run
   `driver.py suggest`. It prints one `suggest: <path>` line per owned repo
   with a PR you authored in the last 14 days and a local checkout directly
   under `~/src` or `~/.agents` (`--roots DIR,DIR` changes that), and one `skipped:
   <owner/name> (no local checkout)` line per repo with recent PRs and no
   checkout. A repo with two checkouts is listed once. If the verb exits
   non-zero, show its error and stop: do not fall back to a guessed list.
2. **Ask once.** Show the `suggest:` paths as one pre-ticked list, name the
   `skipped:` repos, and take the user's final list. This is the only
   question of the run.
3. **Launch it under `job-run`, then end the turn.**
   `job-run --name all-audits-multi --timeout 0 --memory 12G -- driver.py multi <path> <path>…`.
   Do not poll or sleep; completion wakes the session.
4. **On wake, report from the page.** Read the pass's `index:` line, the last
   line of the job's progress (`job-run --status all-audits-multi`), and give
   that page's path first: it is already open. Then give each repo's outcome
   from the `== multi-repo summary ==` block above it, which says what the
   page's rows say: `swept` with its audit record link (the
   `audit record: <issue url>` on its line, or "no audit record" when it found
   nothing), `refused` or `failed` with its reason and any record link. A failed repo is reported as failed, never as swept.
   `triage pending (<issue link>)` means the repo's last audit record is still
   open, so nothing was swept; say so and give the link. Only when the user
   asks, re-run that repo with `--force`: it bypasses the staleness cache too
   and the new record links the open one. A pass with no page (started before
   the page existed, or deleted) gets one from `driver.py multi-index
   <sweep-id>`, which runs no `claude` and prints `index: <path>`.

## Scheduled — `scheduled.py`

`flow/systemd/scheduled-audit.timer` runs `scheduled.py` hourly (installed by
`flow/install.sh`). A run does nothing unless the research-queue drainer's
leftover-quota rule says quota is left on its published usage snapshot; then it
sweeps one repo with one audit, and files an audit record when that sweep found
something or failed. A repo with 3 open audit records is skipped; a hand-typed
`/all-audits` is not capped. The repos and audits are `scheduled.json`;
`scheduled.py`'s docstring holds the rotation, exit codes and design answers.
Its output: `journalctl --user -u scheduled-audit`.

## Triage — `/all-audits triage <issue>`

Opens a saved audit by its audit record's issue number, walks the user through
deciding on each problem, files what they accept, and closes the record.

1. **Load.** Run `driver.py load <issue> [repo-name]`. It finds the stored
   sweep whose `audit-record.json` names that issue, rebuilds its collection
   and `index.html` as it was swept (failed and unchanged audits keep their
   notes, and no `claude` runs), and prints `stored: <dir>`, `repo:
   <owner/name>`, `checkout: <local path>` and `index: <path>`. Give the
   repo name only when the verb says two repos share the number. A non-zero
   exit (no stored sweep, or a sweep whose collection is gone) is reported
   verbatim with its path, and the triage stops: do not re-sweep, and do not
   work from the issue body alone.
2. **Grill.** Continue straight into [`harness/GRILLING.md`](harness/GRILLING.md)
   over the stored collection: the batch-mode offer, the per-finding grill,
   rejections written to the audited repo's `.audit-ignore.md`, and one spec per
   area after one confirmation. The audited repo is the record's repo, not the
   current directory: `.audit-ignore.md` goes in the `checkout:` path, and specs
   are filed with `--repo <owner/name>`.
3. **Land the ignore file, then close the record.** Run
   `harness/GRILLING.md` § Land the ignore file; if it stops, close nothing.
   Otherwise comment on audit record `<issue>` listing the specs the
   grill filed (links), or saying none were filed, then close it:
   `gh issue comment <issue> --repo <owner/name> --body-file …` and
   `gh issue close <issue> --repo <owner/name>`.
   Closing is what lets `multi` sweep that repo again. It frees the stored
   sweep for deletion only once every spec filed from it is closed too: the
   driver lists the repo's open issues and keeps the sweep while any body has a
   `Sweep run:` line naming it (the line every spec carries), and keeps it,
   printing why, when that listing fails. If the grill stopped before the
   confirmation, close nothing: the record stays open and `triage pending`.

## After the sweep

The sweep never stops at the index waiting to be told to grill. For the grill's walk of every report — order, per-report grilling,
the auto-carry rule, and how the run lands as one spec per area with its
rejections written to `.audit-ignore.md` as they're decided — see
[`harness/GRILLING.md`](harness/GRILLING.md).
