# Were the file-size ratchet's 46 splits sound modules?

Asked by Chris on 2026-12-14, after the standing ratchet ticket
(`docs/agents/ratchet.md`) had split 46 files in two days: audit them with
the `codebase-design` lens. The answer: 30 of the 46 are clean, 16 are not,
and the misses concentrate in source code, where 4 of 14 splits are clean.
Chris ruled the same day that a split lands only when it is sound from a
design point of view; #2773 carries that change to the machinery, and this
note is its evidence.

## How it was read

Five read-only agents, each given a slice of the 46 `Ratchet:` commits
between `c5d7b6d4` and `ac70947c`, read each commit's diff and the tree at
`origin/main` `f360be1c`. Nothing was run: import-time behaviour and hook
exit codes below come from reading the code. Importers were found with
`git grep` on module names, so an import built at runtime is not counted.
The test agents read helpers and import lists in full but not every test
body. The questions asked of each split: what each piece's interface is
(names others import, plus ordering and shared state), whether a piece is
deep or shallow, whether folding it back would move any complexity, whether
the seam follows something that varies on its own, and what leaks across it.

## Result

| Kind | Splits | Clean | Not clean |
|---|---|---|---|
| Python source | 7 | 1 | 2 leaky, 1 shallow, 3 mixed |
| Rust, JS, shell, hook source | 7 | 3 | 4 mixed |
| Test files | 24 | 20 | 4 leaky |
| Markdown (`SKILL.md`, `README.md`) | 8 | 6 | 2 mixed |
| All | 46 | 30 | 16 |

All three Rust splits are clean; no Python, JS or shell source split outside
`implement/selector_check.py` is.

## What went wrong, by shape

1. **Callers left on the old import path.** The old module re-exports or
   passes through the moved names, so callers and tests keep importing from
   it and the new piece's interface is hidden behind the old one. Seen in
   `tally_review_axes.py`, `implement-spec/closure.py`,
   `review_ledger_support.py`, `common/tracker.py` and `block-footguns.py`.
   `implement/selector_check.py` repointed seven outside callers to the
   pieces that own what they use, and is the one clean Python split.
2. **The procedure stayed and the steps moved.** The leftover module calls
   each moved function in order and threads state between them, so a piece
   hides nothing. Seen in `implement/fix_check.py`, `backstop_ticket.py`,
   `backstop_seamlog.py`, and the `--run` composition of
   `performance/audit.py`, now spread over three files.
3. **Helpers that were private became interface.** Python, JS and shell have
   no `pub(super)`, so a cut through a file turns its private helpers into
   names another file imports: `tracker_core` (4 underscore names),
   `footgun_shell` (12 of 18 names), `syntax.mjs` (15 of 18 exports taken by
   `smells.mjs`, 14 private before), `witness-report.sh` (reads 17 of its
   sourcer's globals). Rust's module scoping is why its three splits widened
   nothing.
4. **Import-time state became an ordering rule between files.**
   `perf_base.py` does the `sys.path` insert every sibling needs first;
   `table_statusline_support.py` runs `table-statusline.py` at import;
   `block-footguns.py` now imports eight `footgun_*` modules at top level,
   outside the `try` in `main` that turns a guard fault into a
   `systemMessage`. A broken module there exits 1 with a traceback and none
   of the six guards runs. Two such imports predate the split.
5. **A Markdown core turned into a list of always-true pointers.**
   `visual-plan/SKILL.md` and `visual-recap/SKILL.md` send the reader to
   references "before creating a plan" or "before acting on any comment",
   which is every run, so the moved text is core text in another file. Two
   "owns that rule" pointers in those cores name sections that are now stubs.

## What the sound splits have in common

Each cut follows something that varies or is chosen on its own: a second
adapter (`tracker_memory`), a retired review pass (the Gemini fixtures), a
separate `AGENTS.md` key with its own callers (the four `seam_*` pieces), a
language path (`crap-audit`'s plain-node reference), a mode entered by a
literal command (`all-audits` triage), a behaviour under test (20 of the 24
test splits).

## Side effects of the cap itself

- Four of the eight split Markdown files are vendored: `visual-plan` and
  `visual-recap` (`.skill-lock.json`), `humanizer` and `prompt-master`
  (`.extra-skills.json`). An upstream edit to a moved block will likely
  conflict in `skills-safe-update`. Predicted from the skill's text; no
  update was run.
- Several results sit just under the cap: `humanizer/SKILL.md` at 20388 of
  20480 bytes, `visual-plan/SKILL.md` at 19558, `review_ledger_support.py`
  at 19247. The next added sentence forces another cut.

## What this suggests for #2773

Offered as input to the grilling, not as rulings:

- The PR for a split could list, for each new piece, the names other files
  import from it, and state what varies across the seam. Shapes 1 and 3 are
  countable from that list.
- "Repoint every caller; leave no re-export" is checkable by script.
- A listed file with no seam that varies on its own needs a way off the
  list that is not a cut.
- Vendored skills may not belong under the cap at all.

The five agents' full reports follow, unedited apart from heading depth.


## Report: Python source splits

## Split audit: Python source modules (7 commits)

All reads are from `origin/main` at audit time unless a sha is named. "Names imported" counts distinct names other files take from the piece (sibling pieces, callers, tests).

### 243e2f3f docs/research/tally_review_axes.py
Verdict: leaky
Pieces: tally_review_axes.py (5 names to 3 production callers: `ALL_AXES, OUTCOME_DETAIL_FIELD, load_jsonl, find_sidecar_files, find_gemini_records`; its two test files use 14 attributes); sidecar_records.py (10 names, all 10 of its public names, taken by tally_review_axes.py; tests take 6)
Evidence:
- `docs/research/tally_review_axes.py:37-48` imports every public name of `sidecar_records` (10 of 10). For its one production importer the interface is the whole module. That is acceptable for a record-format module, whose parsers and types *are* its interface.
- The seam is real: the sidecar line format (`sidecar_records.py:1-3` docstring) changes on its own schedule, separate from the PR-matching and rollup in `tally_review_axes.py`.
- Leak: three production modules still take sidecar-format names through the rollup script, not from their owner. `multi-axis-code-review/ledger_costs.py:24` `from tally_review_axes import ALL_AXES`; `ledger_outcomes.py:15` `ALL_AXES, OUTCOME_DETAIL_FIELD`; `ledger_harvest.py:30` `load_jsonl` (plus `find_sidecar_files`, `find_gemini_records`, which tally does own). The split created the right owner but left `tally_review_axes` as a transit for 3 of the 5 names those callers take. A change to the format now has two import paths to keep working.
- Deletion test: folding `sidecar_records` back changes only the byte count. Its single production importer is tally, so no complexity reappears anywhere.
Would improve it: repoint `ledger_costs.py:24`, `ledger_outcomes.py:15` and the `load_jsonl` half of `ledger_harvest.py:30` to `from sidecar_records import ...`, so `tally_review_axes` stops being a transit.
Confidence: high

### 08e9ceb9 implement/fix_check.py
Verdict: shallow
Pieces: fix_check.py (4 names used by tests: `slice_prs`, `moved_state`, `Unanswerable`, `tracker` (patched); CLI via `implement/fix-check.sh:8`); fix_check_findings.py (4 names, taken only by fix_check.py)
Evidence:
- The seam is sound: reading the review cache (findings sidecars, ledger rows, Gemini records) vs. judging dispositions against it (`fix_check_findings.py:1-3`).
- Only 4 of ~10 public names cross (`fix_check.py:91-96`), but the protocol behind them is wide. `fix_check.py:267-270` must call `ledger_types` first, then pass its `rowed, skipped` output plus caller-owned mutable `problems` and `notes` lists into `axis_findings(reviews, n, branch, rowed, skipped, problems)` and `gemini_findings(reviews, n, branch, problems, notes)`. Those are ordering constraints and shared mutable out-params, all part of the interface.
- `fix_check_findings.py:161,213` calls `branch.fresh(...)` on a `Branch` defined in `fix_check.py:158`. It is a duck-typed dependency back on the caller's class.
- `Unanswerable` now lives in the findings piece (`fix_check_findings.py:18`). Yet `fix_check.py` raises it 7 times for git/gh failures (`:114,130,132,146,155,173,195`) that have nothing to do with findings.
- Deletion test: one importer. Folding it back changes only the byte count, and a change to how findings are gathered still edits both files when the out-param lists change.
Would improve it: give `fix_check_findings` one entry point, `findings(reviews, n, branch) -> (ids, problems, notes)`, that does the `ledger_types` → `axis_findings` → `gemini_findings` sequence internally. That leaves one name and no out-params.
Confidence: high

### 593f5225 implement-spec/closure.py
Verdict: leaky
Pieces: closure.py (loop.py `import closure as closure_mod`; tests use 13 attributes); repo_scan.py (4 names to closure.py: `SCAN_LIMIT, ClosureError, include_edges, repo_files`; 2 to `tests/unmarked_helper_test.py:19`: `ClosureError, imported_modules`)
Evidence:
- Good seam and good depth: `repo_scan.py` (git listing, Python import scanning, edge building, ~17 public names) crosses to closure.py through 4 names. A second, unrelated caller (`tests/unmarked_helper_test.py:19`) uses its import scanner directly. That is real leverage.
- Re-export shim kept only for tests: `implement-spec/closure.py:44-46`, `SCAN_LIMIT,  # noqa: F401` under the comment "`SCAN_LIMIT` is not used here: tests read it through this module."
- Tests reach repo_scan's names through closure: `C.include_edges` (2), `C.repo_files` (1), `C.ClosureError` (14), `C.SCAN_LIMIT` (1) in `implement-spec/closure_test.py`.
- Because `from repo_scan import repo_files` binds the name twice, a spy must patch both modules: `implement-spec/closure_test.py:387` `for name in ("closure.repo_files", "repo_scan.repo_files")`. The test now encodes how the two modules import each other.
- Locality: a change to scanning touches `repo_scan.py` alone. A change to clumping touches `closure.py` alone. That is better than before.
Would improve it: drop the `SCAN_LIMIT` re-export, and point `closure_test.py` at `repo_scan` for the scan names it tests (or have closure call `repo_scan.repo_files` by attribute, so one patch suffices).
Confidence: high

### 96555b60 docs/research/review_ledger_support.py
Verdict: mixed
Pieces: review_ledger_support.py (imported by 13 test/support files); review_ledger_transcript_support.py (8 names, all 8 of its public names, imported by review_ledger_support.py; 2 by gemini_support; 0 by any test directly); review_ledger_gemini_support.py (4 names to `review_ledger_gemini_test.py:9`, 2 to `tests/review_ledger_e2e_test.py:56`)
Evidence:
- The Gemini piece is clean. It holds the fixtures for one retired pass (`OUT_*`, `record`, `put`, `build_gemini_cache`), and only the two suites about that pass import it.
- The transcript piece is shallow and hidden behind a facade. `docs/research/review_ledger_support.py:13-22` imports all 8 of its names. Tests then take 6 of them (`SKILLS_PROJ, finding, transcript, usage, write_jsonl, wt`) from `review_ledger_support`, e.g. `review_ledger_append_test.py:14`, `review_ledger_append_harvest_test.py:6`, `review_ledger_mutation_test.py:8`, `review_ledger_units_test.py:9`, `review_ledger_report_test.py:5`, `tests/review_ledger_e2e_test.py:57`. No test imports `review_ledger_transcript_support` at all.
- Inconsistent paths to one name: `review_ledger_gemini_support.py:6` takes `write_jsonl` from transcript_support, while `review_ledger_gemini_test.py:10` takes it from `review_ledger_support`.
- `review_ledger_support.py` is still 19247 bytes against the 20480 cap. The cut bought ~1.2 KB of headroom on the shared helper every suite imports.
- Deletion test: folding transcript_support back changes only bytes. Every consumer already sees its names through `review_ledger_support`.
Would improve it: have tests that build transcripts import `review_ledger_transcript_support` directly, and drop those names from `review_ledger_support`'s re-exported surface. The helper's interface then shrinks to `Env`, the cache/cost builders and `section`.
Confidence: high

### df43ccd3 common/tracker.py
Verdict: mixed
Pieces: tracker.py (43 files import `tracker`; main names `GhTracker`, `MemoryTracker` (63 uses), `TrackerError`, `labels`, `BlockedByEdgeError`); tracker_memory.py (1 name, `MemoryTracker`, to tracker.py; callers told to import it from `tracker`, `tracker_memory.py:1-2`); tracker_core.py (10 names: 9 to tracker.py, 7 to tracker_memory.py, plus `_declares_blocked_by` to a test)
Evidence:
- `tracker_memory.py` follows a real seam with two adapters: `GhTracker` and `MemoryTracker` satisfy the same interface (`tracker.py:4-5`). It is deep, crossing as one name.
- `tracker_core.py` is the shared implementation of both adapters, and its interface is mostly private names. `common/tracker.py:16-26` imports `_add_edges, _blocker_refs, _edge_target, _read_text`. `common/tracker_memory.py:6-14` imports `_add_edges, _blocker_refs, _read_text`. That makes 4 distinct underscore names crossing pieces, used 15 times outside their module.
- Re-export shims: `tracker.py:18-19` `NONE_BLOCKERS,  # noqa: F401  (re-export)`, `BlockedByEdgeError,  # noqa: F401  (re-export)`; `tracker.py:27` `MemoryTracker  # noqa: F401`; `tracker.py:30` `labels = tracker_core.labels`. The memory re-export is the intended single entry point. The other three exist so old `tracker.X` callers keep working (`tracker.BlockedByEdgeError` ×2, `tracker.labels` ×11).
- Test past the interface: the split added `import tracker_core` to `common/tracker_write_test.py:13` to call `tracker_core._declares_blocked_by` (`:336-337`), which was `tracker._declares_blocked_by` before.
- Locality: a blocked-by edge change now touches `tracker_core.py`, and likely both adapters, since each calls `_add_edges`/`_blocker_refs` itself. That is the same as before the split, plus one more file.
Would improve it: rename the 4 crossing helpers without the underscore (they are tracker_core's interface now), or move the blocked-by edge writing behind one public function both adapters call.
Confidence: high

### bb6a116b backstop/backstop.py
Verdict: mixed
Pieces: backstop.py (CLI, `flow/bin/backstop-nightly:21`); backstop_night.py (1 name, `night`); backstop_seamlog.py (5 of its 6 public names); backstop_ticket.py (6 of 7 to backstop.py; test takes 5 incl. `Since`, `pr_listing`); backstop_core.py (8 to backstop.py, 9 to night, 4 to ticket, 1 to seamlog, 2 to the ticket test)
Evidence:
- `backstop_night.py` is deep. `backstop.py:126` imports one name, `night`, which hides CI vs. local runs, scratch trees and log parsing (`backstop_night.py:228`).
- `backstop_ticket.py` is shallow. `backstop.py:192-205` (`report_red`) sequences `open_backstop_tickets` → `commits_since` → `verdicts` → `ticket_body` → `file_ticket` → `record_verdicts`, threading `since` and `judged` between them. The caller knows the whole filing procedure.
- `backstop_seamlog.py` is shallow. `backstop.py:304,313,321,343` calls four separate readers, each on `seam_log(ctx)`, and `count_unjudged` after that. 5 of the module's 6 public names cross.
- `backstop_core.py` is a grab-bag kept to avoid cycles: outcome codes, `Ctx`/`Night` records, `BackstopError`, `git`, `asked`, and 4 path helpers (`backstop_core.py:12-60`). Every piece imports it.
- Locality cost: each new module had to be added to `NAMED_CALLERS` in `tests/spec_1730_e2e_test.py:80-83`. A new import-edge test was also needed, `tests/backstop_edges_test.py` `test_the_edge_finder_sees_the_backstops_own_import`. `backstop.py:112-145` wraps all piece imports in one `try`, so a broken piece shows only as an inconclusive night.
Would improve it: give `backstop_ticket` one entry point, `file_red(ctx, red, last) -> body`, that runs the six-step sequence, and give `backstop_seamlog` one `seam_report(ctx) -> (over, words, uncounted, verdict)`. backstop.py's interface to each then drops to one name.
Confidence: high

### 701650d2 implement/selector_check.py
Verdict: clean
Pieces: selector_check.py (CLI; `UNDECLARED` to `drain/drain_seam.py:28` and `selector_check_test.py:199`); seam_declaration.py (callers take 1-2 names each: `drain_merge` `visual_of, visual_touches`; `drain_seam` `agents_text`; `backstop_night` and `closing_ticket` `command_of`; `sweep_numbers` `command_of`); seam_deploy.py (3 names to `drain_finish`: `deploy_of, owed_lines, DEPLOY_SECONDS`); seam_gate.py (`drain_seam` `seam_section`; `extra_runs` `gate_blocks, reported_extra_runs`); seam_listing.py (`backstop_night` `failing_suites`)
Evidence:
- This split did what the others did not: it repointed the outside callers. Seven non-test callers that imported `selector_check` now import the piece that owns what they use (diff stat: `drain_finish.py`, `drain_merge.py`, `drain_seam.py`, `extra_runs.py`, `backstop_night.py`, `sweep_numbers.py`, `closing_ticket.py`). Each takes 1-3 names, so each piece is deep for its callers, and a change to deploy parsing now touches `seam_deploy.py` and its one caller.
- Cross-piece imports are small and one-way: every piece takes `agents_text`/`command_of` from `seam_declaration` (`seam_deploy.py:17`, `seam_gate.py:13`, `seam_listing.py:46`). There is no cycle among the pieces.
- Minor leak: `all-audits/sweep_numbers.py:35` `from seam_declaration import command_of, declaration`. `declaration` belongs to `closing_ticket` and passes through `seam_declaration.py:15`. The transit predates the split (it was `from selector_check import ...`).
- Minor stale comment: `implement-spec/closing_ticket.py:192-193` says "`selector_check` imports this module at its top, so a module-level import here would be circular". It is now `seam_declaration.py:15` that does, and the lazy import at `:199` still dodges that cycle.
- Minor: `drain/drain_seam.py:28` takes a stderr prefix constant from the CLI script (`selector_check.py:73`). This predates the split.
Would improve it: import `declaration` from `closing_ticket` in `sweep_numbers.py:35`, and correct the module named in `closing_ticket.py:192`.
Confidence: high

### Could not determine
- Whether any caller imports these modules dynamically (`importlib`, string module names) beyond what `git grep` for the module names finds. I grepped the whole tree, including `.sh` and Markdown, and found only the paths cited.
- I did not run anything, so no import-time behaviour was observed. The claims about the `try` import block in `backstop.py` and the `closing_ticket` cycle come from reading the code.

## Report: Rust, JS, shell and hook source splits

## Split audit: Rust, JS, shell and two Python splits

All paths and lines are on `origin/main` at f360be1c. `git log origin/main -- <file>`
shows no commit after each split touching its files, so each split stands as committed.

### 6ae457aa flow/lane/src/worktree_files.rs
Verdict: clean
Pieces: worktree_files.rs (unchanged public interface); worktree_files/entry.rs (6 names imported by the parent, plus `CACHE_DIRS` re-exported)
Evidence:
- `worktree_files.rs:12-14` imports `IgnoredEntry, declared_discardable, is_cache, is_declared, unquote` and re-exports `CACHE_DIRS`. `CACHE_DIRS` was `pub` before the split and its caller `bin/merge_cleanup/main.rs:19` still reads it as `lane::worktree_files::CACHE_DIRS`, so the re-export is the module's own interface, not a shim.
- Every widened item in `entry.rs` (`:13-16`, `:20`, `:29`, `:45`, `:66`, `:115`, `:129`) is `pub(super)`, so nothing outside `worktree_files` can reach it. `ignores_all` (`entry.rs:105`) stays private.
- The parent uses 6 of entry's 7 items, so it is shallow from the parent's side. But the seam follows one concept: decoding one porcelain entry and judging whether it is discardable (`entry.rs:1-3`). Policy changes to cache names, the `**Discardable**:` grammar or git quoting all land in `entry.rs` alone.
- Deletion test: there is one caller, so folding it back changes only the byte count. That is expected for a file-size split, and nothing leaks.
Would improve it: replace the two predicates the parent calls in sequence (`is_cache` then `is_declared`, `worktree_files.rs:147-149`) with one `entry.discardable(wt, &declared) -> Option<Cache|Declared>`. The parent would then import 3 names, not 6.
Confidence: high

### a99f2f2b flow/lane/src/runner.rs
Verdict: clean
Pieces: runner.rs (public facade, 9 names re-exported from the children); runner/bounded.rs (3 `pub(super)` names to its sibling: `READ_GRACE`, `run_bounded`, `wait_bounded`; 2 `pub` re-exported); runner/query.rs (7 `pub` re-exported, none to siblings)
Evidence:
- `runner.rs:15-19` re-exports both children. Callers keep the `crate::runner::*` paths. That is the facade's interface, not a shim.
- Visibility was widened only inside `runner`. `bounded.rs:29,50,160` go from private to `pub(super)`, and only `query.rs:9` imports them. The children take `command_in`, `combine` and `trim_trailing_newlines` from the parent (`bounded.rs:12`, `query.rs:10`); those stay private, since a child module can read its parent's private items.
- `bounded.rs` is deep. Three names hide the drain threads, the post-deadline chunk cap and the poll loop (`drain`, `recv_drained`, `take_queued`, `bounded.rs:81-140`).
- `run_bounded` returns a 5-tuple with two unnamed `bool`s (`bounded.rs:50`), and `query.rs:28` destructures it into `Quiet`. That tuple was private before and now crosses a file, so the meaning of each `bool` is carried by position alone.
- `status_bounded` (`query.rs:130-142`) reads no answer and uses only `wait_bounded`. It sits in `query.rs` even though that file's doc (`query.rs:1-3`) describes reading answers.
Would improve it: have `run_bounded` return a named struct (`Quiet`'s fields, minus `command`/`timeout`) defined in `bounded.rs`.
Confidence: high

### 6eb94ef6 flow/lane/src/bin/lane_fake.rs
Verdict: clean
Pieces: main.rs (`env_flag`, 1 name to children); allow (2: `gh_allowed`, `herdr_allowed`); barrier (1: `view_barrier`); gh (1: `run_gh`); gh_pr (2: `gh_pr_list`, `gh_pr_closes`); herdr (1: `run_herdr`); proc (3: `hangs_on`, `hang_forever`, `run_git`)
Evidence:
- The seams follow the fake's roles. `main.rs:65-86` dispatches by argv[0] to `run_gh`, `run_herdr` or `run_git`, and checks `allow` first. Each module exposes 1-3 names and keeps its helpers private (`gh_pr.rs:77,94,120`, `herdr.rs:9,108`).
- `pub(crate)` in a binary crate reaches only that binary, so nothing was widened past `lane_fake`.
- The old `lane_fake/tests.rs` (allowlist cases) moved into `allow.rs:68-103`, next to the code it tests. Locality improved.
- `gh_pr` exists for size (gh's PR verbs). It is a real sub-role, though: only `gh.rs:6` imports it.
Would improve it: nothing
Confidence: high

### e6bb126d multi-axis-code-review/witness-check.sh
Verdict: mixed
Pieces: witness-setup.sh (reads 3 globals `top`, `worktree`, `witness`; sets 1 `nm_missing`; defines 2 functions; exports 1 env var); witness-report.sh (reads 17 globals; sets 1 `append_ok`; defines `show`, `outcome`, `target_args` in the sourcer's scope)
Evidence:
- `witness-report.sh:3-5` states it reads 17 of the sourcer's variables: `id out root here reached status timed_out limit seconds nm_missing no_ledger ledger_args kind patch file old tokens`. It is 62 lines of inline code, with no function, sourced at `witness-check.sh:328`. That interface is nearly as large as the implementation, so it is shallow by the brief's own test.
- `witness-report.sh` mixes two jobs. It maps exit status to an outcome word (`:17-46`), which is cohesive and testable in isolation, and it writes the ledger row (`:50-62`), which is what pulls in `ledger_args`, `kind`, `patch`, `file`, `old` and `tokens`. Adding a ledger flag means editing the argument parser in `witness-check.sh:84-108` and also the read list and body in `witness-report.sh`. That is two files where there was one, so locality got worse.
- `witness-setup.sh` is narrower, and its seam follows a real concern (giving a fresh witness its node_modules, uv and bytecode setup; `:6-25`). It has source-time side effects the sourcer must order around: `export PYTHONDONTWRITEBYTECODE=1` (`:31`), `git` calls and stderr lines (`:43-54`, `:74-75`). It also leaks `dir`, `common` and `nm_source` into the sourcer's scope. The split kept its position (`witness-check.sh:291`, after the slot is taken), so ordering did not change.
- `carry_working_tree` (`witness-setup.sh:80-84`) reads `witness`, which the sourcer sets at `witness-check.sh:213`, before the source at `:291`. That ordering constraint is now spread across two files, and only the header comment (`witness-setup.sh:2-4`) states it.
- Deletion test: each piece has one sourcer and no other user (`git grep` finds only `witness-check.sh:291,328`). Folding either back changes only the byte count.
Would improve it: turn the outcome mapping into a function, `witness_outcome <id> <out> <reached> <status> <timed_out> <limit> <nm_missing>`, that prints the word. Keep the ledger append in `witness-check.sh`. The sourced interface then goes from 17 implicit globals to 7 positional arguments.
Confidence: high

### 02c32261 flow/claude/hooks/block-footguns.py
Verdict: mixed
Pieces: footgun_shell (12 of its 18 top-level names imported by siblings); footgun_rg (1: `bare_rg`); footgun_settings (1: `replaces_settings_link`); footgun_pkill (1: `full_match_kill`); footgun_records (2: `script_records`, `starts_job_run`); footgun_hook_bypass (2: `hook_bypass`, `git_call`)
Evidence:
- The guard modules are deep and follow the guards: each exports 1-2 names to `block-footguns.py:82-87` and keeps its rule tables private. Adding a guard rule touches one guard file.
- `footgun_shell` is shallow. Siblings import 12 names: `MAX_DEPTH, SHELLS, launched, scan_commands, strip_heredocs, ASSIGNMENT, PREFIX, WRAPPER_ARG, WRAPPERS, prefix_of, shell_c_call, strip_prefix`. Six of these are raw constant sets that guards recombine themselves: `footgun_pkill.py:47` `LAUNCHERS = PREFIX | WRAPPERS | {...}` and `footgun_rg.py:90` `KEYWORDS = PREFIX - {...}`. What counts as a launcher is therefore now spread across three files.
- Re-export shim. `block-footguns.py:80-82,88-94` keep `git_call`, `launched` (plus `commands`, `tokenize`) under `noqa: F401` only because `git-guard-worktree-remove.py:16-20` (uses `launched`, `tokenize`, `strip_heredocs`, `commands`, `git_call` at `:55,64-75`) and `name-slice-ask.py:31-47` (uses `strip_heredocs`, `scan_commands`, `strip_prefix`) `exec_module` the whole hook to reach the shell reader. Before the split the shim covered only the tokenize names (`02c32261^:block-footguns.py:82`). Those two loaders now import all 8 `footgun_*` modules, including every guard, to get names that live in `footgun_shell` and `footgun_hook_bypass`.
- Import-time ordering and fault handling. All 8 module imports run at top level (`block-footguns.py:79-94`), after the required `sys.path.insert` (`:79`) and outside `main`'s `try` (`:144`). The docstring promises that a guard fault is reported as a systemMessage with exit 0 (`:67-70`). An `ImportError` or `SyntaxError` in any `footgun_*` module instead exits 1 with a traceback through the shim's `exec python3 -I` (`block-footguns.sh:12`). Under Claude Code a non-0/2 exit is a non-blocking error, so all six guards are skipped without the promised message. This gap predates the split for `footgun_open` and `footgun_tokenize`; the split widened it from 2 modules to 8. This is defect class 1.
- The new modules have no import-time side effects beyond `re.compile` and set literals (checked by AST walk). I did not measure the import cost per call: the brief forbids running code in the repo, and running the hook would write `__pycache__` there.
Would improve it: move the `footgun_*` imports inside `main`'s `try`, or wrap them in their own `try` that prints the systemMessage. Then a broken module is reported as the docstring says.
Confidence: medium. The exit-1 behaviour is Claude Code's documented hook contract as I know it; I did not probe it this session.

### 38e4aeaa performance/audit.py
Verdict: mixed
Pieces: perf_base (8 names imported by others: `MAX_LOAD, DurationsFailed, LoadTooHigh, check_load, lens_not_run, is_number`, plus re-exported modules `auditlib`, `shellcmd`); perf_cost (4: `run_audit, parse_junit, context_sole_covers, cost_rows`); perf_patterns (1: `pattern_rows`); perf_record (5: `WAIT_SECONDS, read_recording, record, sweep_id, await_stamp`); perf_timing (5: `repo_name, run_timing_script_in, runtime_rows, tool_rows, time_command`)
Evidence:
- `perf_patterns` is deep: one name, `pattern_rows`, hides the whole AST lens. `perf_timing` and `perf_record` also have small interfaces and follow real lenses.
- `perf_base` is a path hub. At import it inserts `all-audits/harness` into `sys.path` (`perf_base.py:7-9`) and re-exports `auditlib` and `shellcmd` (`:10-11`, `noqa: F401 (perf_timing takes it from here)`). Every sibling imports `auditlib` from `perf_base`, not from `auditlib` (`perf_cost`, `perf_patterns`, `perf_record`, `perf_timing` import lists). This is an ordering constraint: no perf module can import `auditlib` unless `perf_base` was imported first.
- The `--run` composition (test-cost rows plus code-pattern rows) is cut across three files. `perf_cost.run_audit` appends `pattern_rows` (`perf_cost.py:18,287`). `perf_record.read_recording` appends it in 4 early-return branches (`perf_record.py:141,152,165,170`), and `audit.run_main` appends it once more (`audit.py`, the `--no-recording` branch). Before the split this was 7 occurrences in one file; now it is 6 across 3 files. As a result the test-cost module (`perf_cost`) and the recording module (`perf_record`) both import the patterns lens. A change to what `--run` emits now touches 3 files.
- `audit.py:40-44` names which sibling owns which name. `all-audits/sweep_numbers.py:222,225` still reads `check_load` and `LoadTooHigh` off `audit.py`, which `audit.py` itself uses (`_refuse_above_limit`), so that import is real, not a shim.
- Tests moved from `from audit import ...` to the sibling modules (`audit_test.py:15-17,230-235`, `audit_record_test.py:17-20`). They test the same functions as before, so this is no new reach past the interface.
Would improve it: make `run_audit` and `read_recording` return test-cost rows only, and have `audit.run_main` append `pattern_rows(root)` once. That drops `perf_patterns` from `perf_cost` and `perf_record`.
Confidence: high

### e3d49839 test-audit/audit.mjs
Verdict: mixed
Pieces: audit.mjs (4 exports, down from 19); smells.mjs (2 names used by audit.mjs, 11 exported, 9 of them only for tests); syntax.mjs (18 exported; smells.mjs imports 15, audit.mjs 3, tests 3)
Evidence:
- The CLI's interface shrank. `audit.mjs:192` exports `EXIT_UNABLE, gate, main, scanPath`, where the pre-split file exported 19 names (`e3d49839^:test-audit/audit.mjs`, export block).
- `smells.mjs` is deep for its caller. `audit.mjs:36` takes `LOST_DUPLICATE, smellsIn`, and `smellsIn` runs every detector (`smells.mjs:449`). Its other 9 exports (`smells.mjs:462-474`) exist for `audit.test.mjs:7-19`, which tests detectors one by one, as it did before the split.
- `syntax.mjs` is shallow by the brief's test. `smells.mjs:3-20` imports 15 of its 18 exports (`walk, identifierName, calleeName, memberCallee, TEST_ROOTS, SUITE_ALIAS_METHODS, isTestCall, testModifier, testCallback, testCalls, isVitestFile, memberPath, asExpectAssertion, assertBindings, assertCallInfo, assertionsIn`). Fourteen of these were private in the old `audit.mjs` and are exported only so `smells.mjs` compiles.
- The seam itself is a plausible one, between how to read a test file and which smells to flag (`syntax.mjs:1-2`, `smells.mjs:1-2`). Changing how an assertion is recognised touches only `syntax.mjs`, and adding a detector touches only `smells.mjs`, so locality held.
- `syntax.mjs:5-13` carries the import-time `await import("@babel/parser")` and `process.exit(2)`, moved from `audit.mjs:38`. Every importer, tests included, still hits it first, as before. No ordering change.
Would improve it: put the file gate behind smells. A `smellsOf(source, path)` that parses, returns `[]` for a non-test file and runs the detectors would let `audit.mjs:35-36` import from `smells.mjs` only, leaving `syntax.mjs` as smells' private vocabulary.
Confidence: high

### Could not determine
- The per-call import cost of the 8-module `block-footguns.py` against the single file. It was not measured, because the brief is read-only and running the hook writes `__pycache__` into the repo.
- Whether Claude Code surfaces the exit-1 traceback from `block-footguns.py` anywhere the operator would see it. The finding relies on the documented exit-code contract, not on a probe.

## Report: Test-file splits, first twelve

## Split audit, test-file splits, batch 1

All paths and lines are `origin/main`. Name counts are names imported by other pieces (tests, conftest, sibling helpers). No file in the repo was changed; the suite was not run.

Summary: 12 commits. 9 are clean or nearly so. The helpers are small (1 to 9 names), stateless Python or a sourced fixture, and each test file uses most of what it imports. Three have a real finding: a4bd0b95 (re-export shim plus import-time script load), 1775cb5e (directory-wide conftest fixture used by 3 of 28 suites and shadowed by a different `repo` in `closure_test.py`), and e75bdbe6 (private `_x` names imported across modules). 7953c9db moved a test-only runner class into a new module; no production code moved in any of the 12 commits.

### e75bdbe6 polish-audit/polish_test.py
Verdict: leaky (minor)
Pieces: polish_test.py (imports 4 from polish_testlib), polish_render_test.py (4 from polish_testlib), polish_testlib.py (exposes 4, all used by both files)
Evidence:
- `polish-audit/polish_test.py:14` and `polish-audit/polish_render_test.py:7`: `from polish_testlib import _cli, _designer, _row, _write`. All four are underscore-private names imported across modules. They are the module's whole interface.
- `polish-audit/polish_testlib.py:13,35,41,49`: the four are `_row`, `_write`, `_cli`, `_designer`. Usage counts: polish_test.py 26/31/9/17, polish_render_test.py 2/5/8/6. Both files need all four, so the helper is wide for its size. That is expected for row builders.
- The helper carries no state. Seam follows the code under test: CLI/validation tests vs renderer tests (`polish_render_test.py:4` parses rendered HTML).
- `polish_testlib.py:10` `HERE` plus `polish.py` path: the CLI runner hides the script path, which is real leverage.
Would improve it: drop the leading underscores (they were private when the helpers lived in one file; now they are the interface).
Confidence: high

### a47aa8ea implement/gemini_usage_gate_test.py
Verdict: clean
Pieces: gemini_usage_gate_test.py (10 from gemini_usage_fixtures), gemini_usage_gate_cli_test.py (10 from gemini_usage_fixtures), gemini_usage_fixtures.py (14 names; pre-existing, imported by 10 files; this commit added `put_cache` and `unused_week`)
Evidence:
- `implement/gemini_usage_gate_test.py:21-32` and `implement/gemini_usage_gate_cli_test.py:20-31`: import lists differ (the CLI file also takes `CACHE_REL`, `stamp`; the in-process file takes `EPOCH_ZERO`, `bucket`).
- Seam follows the code under test: in-process `reading()` vs the gate's command line. Docstring at `gemini_usage_gate_cli_test.py:1-8` states it.
- `gemini_usage_gate_test.py:33` and `gemini_usage_gate_cli_test.py:33`: `GATE = str(HERE / "gemini-usage-gate.py")` is repeated in both. Duplicated line, not a leak.
- `implement/gemini_usage_fixtures.py:98-105` `token_path` inserts into `sys.path` and imports lazily. Pre-existing, not from this split.
Would improve it: nothing for this split. The fixtures module is a shared dumping ground across 10 files (14 names), but the split added only 2 names to it and the other 8 importers predate it.
Confidence: high

### a4bd0b95 flow/ccstatusline-table/table_statusline_test.py
Verdict: leaky
Pieces: table_statusline_test.py (6 from support), table_statusline_agy_test.py (11), table_statusline_main_test.py (12), table_statusline_support.py (about 19 names exposed, including `ts`), conftest.py (4 from support; 3 fixtures `isolated_git`, `repo`, `env`)
Evidence:
- `flow/ccstatusline-table/table_statusline_support.py:19-26`: re-exports six `gemini_usage_fixtures` names with `# noqa: F401` ("the suites here take the names from this module"). That is a shim: the suites import `CACHE_REL`, `cache`, `stamp`, `token_path` from support instead of the module that defines them. Before the split (`a4bd0b95^`) the one test file imported them directly.
- `table_statusline_support.py:28-33`: import-time side effect. Importing the support module executes `table-statusline.py` and binds it as `ts`. Every importer, and `conftest.py:7`, pays for that load.
- `ts` is the real interface into the code under test and is used by all three files (40, 14, 10 `ts.` references). Tests also reach through it to `ts.subprocess` and `ts.json` (`table_statusline_main_test.py`). That predates the split.
- Usage per file: test 6/19, agy 11/19, main 12/19. Support mixes four things: script loader, git fixtures, render drivers, gemini fixture re-exports. It is a mid-size helper, not a wholesale dump, because no file takes more than 12 names.
- Seam: pure helpers / agy payloads / `main`. The docstrings at `table_statusline_agy_test.py:1` and `table_statusline_main_test.py:1-7` name the seam. This follows what varies.
- `conftest.py:1-2`: `isolated_git` is deliberately not autouse; `claude_usage_cache_test.py` in the same directory is protected. Good.
Would improve it: delete the re-export block and import the six gemini names from `gemini_usage_fixtures` directly in the test files that use them.
Confidence: high

### 2200874f tests/changed.test.sh
Verdict: clean
Pieces: changed.test.sh (sources all-fixture.sh), runner.test.sh (sources all-fixture.sh), all-fixture.sh (names: `check`, `has`, `has_pass`, `fresh`, `change`, plus variables `root`, `shadow`, `fail`, `base`, `out`)
Evidence:
- `tests/all-fixture.sh:2-5`: header states the contract (sets `$root`, `$shadow`, `$fail`; `fresh()` sets `$base`; `has` reads caller's `$out`). The ordering and shared-state rules are written down.
- Usage: `changed.test.sh` check 53, has 40, change 44; `runner.test.sh` check 23, has 6, has_pass 4, change 3. Both use the core 4 functions; `has_pass` is mostly runner's.
- `tests/all-fixture.sh:6-12`: import-time effects (unsets GIT_*, `mktemp`, EXIT trap). Normal for a sourced shell fixture, and both callers want them.
- Seam is `--changed` selection vs how the runner executes the selected suites (`changed.test.sh:1-6`, `runner.test.sh:1-6`). That is a split along two behaviours of `tests/all.sh`.
- Deletion test: folding all-fixture.sh into one file would re-add 37 lines to a file that was over the cap, so shared setup has to live somewhere.
Would improve it: nothing.
Confidence: high

### b85b9fa8 multi-axis-code-review/render_brief_test.py
Verdict: clean
Pieces: render_brief_test.py (4 from support), render_brief_output_test.py (3), render_brief_support.py (5 names: `RENDER`, `render_line`, `render`, `brief_at`, `section`), conftest.py (3 fixtures `home`, `wt`, `diff`, none autouse)
Evidence:
- `multi-axis-code-review/render_brief_support.py:13-73`: one CLI driver and its two readers. No module state.
- `render_brief_test.py:16`: `RENDER, render, render_line, section`; `render_brief_output_test.py:8`: `render, render_line, section`. Each file uses most of what the helper offers.
- `render_brief_support.py:17-21`: implicit ordering constraint. A caller must use the `home` fixture or the helper asserts. The constraint is written in the assertion message and enforced, not left as a trap.
- `conftest.py:1-2`: states "None is autouse, so this directory's other suites do not get them".
- Seam: brief content vs where the brief is written and sidecar names (`render_brief_output_test.py:1-3`). Follows two separate behaviours of one CLI.
Would improve it: nothing.
Confidence: high

### c1502fc6 flow/claude/hooks/wrap-background-jobs.test.sh
Verdict: clean
Pieces: wrap-background-jobs.test.sh (sources testlib; uses `fire`, `ok`, `no`, `$bg`, `$here`, `$hook`, `withjr` PATH), wrap-background-jobs-gate.test.sh (sources testlib; uses `fire` 17, `ok`, `no`, `$bg $fg $noflag $wrapped $other $nocmd`), wrap-background-jobs-testlib.sh (names: `ok`, `no`, `fire`, six JSON fixtures, `$here`, `$hook`, `$tmp`, `$fails`, two scratch PATHs)
Evidence:
- `flow/claude/hooks/wrap-background-jobs-testlib.sh:3-6`: header states what it sets (`$here`, `$hook`, `$tmp`, `$fails`).
- `wrap-background-jobs-testlib.sh:29-34`: six fixtures. `wrap-background-jobs.test.sh` uses only `$bg`; the gate suite uses all six. The rewrite suite takes more than it needs, but the fixtures are inert strings.
- `wrap-background-jobs-testlib.sh:9-11`: `mktemp` plus EXIT trap at source time. Both callers want it.
- `flow/hooks-manifest.sh:33` adds the testlib to `SOURCED_LIBS`; that is the repo's own registry for sourced files, so the manifest check keeps working. No leak.
- Seam: rewrite vs pass-through/deny decision (headers at `wrap-background-jobs.test.sh:2-6` and `wrap-background-jobs-gate.test.sh:2-5`). Follows two behaviours.
Would improve it: nothing.
Confidence: high

### 34516a98 docs/research/tally_review_axes_test.py
Verdict: clean
Pieces: tally_review_axes_test.py (uses 12 names from `tally_review_axes` as `t`), tally_review_axes_sidecar_test.py (uses 2: `find_sidecar_files`, `tally_sidecars`), no new helper
Evidence:
- `docs/research/tally_review_axes_sidecar_test.py:6-7`: imports only `pytest` and `tally_review_axes as t`; the fixture `shared_sidecar_fixture` comes from the existing `docs/research/conftest.py:13` (already shared with `sidecar_records_test.py:111`).
- The two files test disjoint functions of the code under test: report inventory/join vs the `--sidecars` half. Docstrings at `tally_review_axes_test.py:1-7` and `tally_review_axes_sidecar_test.py:1-3` cross-point.
- Non-test file touched: `docs/research/tally_review_axes.py:10` is a docstring edit naming the new test file. No code moved.
- No helper module created; no shared mutable state.
Would improve it: nothing.
Confidence: high

### 3844c584 crap-audit/audit_test.py
Verdict: clean
Pieces: audit_test.py (1 name from support), audit_ts_test.py (1), crap_audit_test_support.py (1 name: `assert_findings_schema`, pure function, 6 lines)
Evidence:
- `crap-audit/crap_audit_test_support.py:5-10`: one stateless function.
- `crap-audit/audit_test.py:17` and `crap-audit/audit_ts_test.py:15`: both import it; each file keeps its own fixtures dir (`audit_test.py:19`, `audit_ts_test.py:17`).
- Seam: Python path vs TypeScript path (`audit_ts_test.py:1-2`), which is how the code under test varies (`normalize` vs `normalize_ts`).
- Non-test edits are doc pointers only: `crap-audit/SKILL.md` and `fixtures/ts_sample_project/answer-key.md` now name `audit_ts_test.py`.
Would improve it: nothing. A 6-line helper module is borderline, but the alternative is duplicating the schema assertion.
Confidence: high

### ee1576e5 mutation-audit/audit_test.py
Verdict: clean
Pieces: audit_test.py (2 from support; 7 from `audit`), audit_run_test.py (2 from support; 2 from `audit`; also `copy_audit` from all-audits harness), mutation_audit_test_support.py (2 names: `JS_FIXTURES`, `stryker_report`)
Evidence:
- `mutation-audit/mutation_audit_test_support.py:7,10`: a path constant and a report builder. No state.
- `mutation-audit/audit_test.py:24` and `mutation-audit/audit_run_test.py:27`: both import both names.
- Seam: parsers and candidate selection in-process vs `--run` against stub tools (`audit_run_test.py:1-4`).
- `audit_run_test.py:20-25`: `sys.path.insert` before the imports, plus a second at `:26-27`; import-order dependency, but it is the existing repo idiom.
Would improve it: nothing.
Confidence: high

### 1775cb5e implement-spec/closing_ticket_test.py
Verdict: leaky (minor)
Pieces: closing_ticket_test.py (4 from testlib: `DECLARED GENERATOR body clean_env`), closing_ticket_declaration_test.py (1: `body`), closing_ticket_cli_test.py (2: `GENERATOR clean_env`), closing_ticket_testlib.py (4 names plus the `T` module alias), conftest.py (grew by one fixture, `repo`)
Evidence:
- `implement-spec/conftest.py:36-45`: the `repo` fixture moved into the directory-wide conftest. Only 3 of 28 suites in `implement-spec/` use it (`closing_ticket_test.py`, `closing_ticket_declaration_test.py`, `closing_ticket_cli_test.py`).
- `implement-spec/closure_test.py:53` defines its own, different `def repo(tmp_path_factory)` and uses it in 59 tests. It now shadows the conftest `repo`. This works, but a reader of either has to know both exist.
- `implement-spec/conftest.py:11`: `from closing_ticket_testlib import DECLARED`. Importing the testlib runs `import closing_ticket as T` and a `sys.path.insert` (`closing_ticket_testlib.py:10-12`) for every suite in the directory, including the 25 that do not touch closing_ticket.
- Improvement: `closing_ticket_cli_test.py:7` used to be `from closing_ticket_test import GENERATOR, clean_env, repo  # noqa: F401` (test-file-to-test-file import with a noqa). It is now a clean `from closing_ticket_testlib import GENERATOR, clean_env`. That part of the split removed a leak.
- Seam: declaration reading vs the rest of the closing check vs the CLI refusal. Follows what the code under test does.
Would improve it: define `repo` in `closing_ticket_testlib.py` and import it in the three files, or in a conftest scoped to those, so the directory-wide conftest does not load closing_ticket.
Confidence: high

### a892dfa4 flow/install.test.sh
Verdict: clean (one ordering constraint)
Pieces: install.test.sh (sources install-test-lib.sh), install-host.test.sh (sources install-test-lib.sh), install-test-lib.sh (names: `scratch_repo`, `$tmp`, `$stub`, PATH change, EXIT trap, GIT_* unsets), plus install-agy.test.sh (pre-existing; does not use the lib)
Evidence:
- `flow/install-test-lib.sh:2-3`: states "The caller sets `$root` first". That is an ordering constraint on the sourcing file; both callers satisfy it (`install.test.sh:10-11`, `install-host.test.sh:9-10`).
- `scratch_repo` use: `install.test.sh` 7, `install-host.test.sh` 2. `$tmp` 44 and 12. Both use the full surface.
- `flow/install-test-lib.sh:9-10,32`: source-time `mktemp`, trap and PATH mutation, all intended and all documented.
- `flow/install-agy.test.sh:9-18` re-implements the same stub loop and tmp setup instead of sourcing the lib. Its header (`:4-5`) explains why (it runs the real backup-sync.sh). The duplication predates the split.
- Non-test edit: `flow/backup-sync.sh` list gains `install-host.test.sh`; registry upkeep, no code moved.
Would improve it: nothing for this split. Optional: have `install-agy.test.sh` source the lib for the shared stub loop.
Confidence: medium; I did not read the full bodies of the three suites for further hidden coupling.

### 7953c9db docs/research/review_ledger_append_test.py
Verdict: clean (new module is test-only, with one duplicated fixture)
Pieces: review_ledger_append_test.py (1 from appender, 7 from support), review_ledger_append_harvest_test.py (1 from appender, 6 from support), review_ledger_appender.py (1 class, `Appender`; 5 methods own plus `Env` base), review_ledger_support.py (9 names, pre-existing)
Evidence:
- `docs/research/review_ledger_appender.py:3`: marked `# test-only: the review_ledger append suites'`. It is a test helper class built over `Env`, not production code. No production module was created or edited by this commit.
- `docs/research/review_ledger_appender.py:19-98`: methods `append`, `ok`, `harvest`, `harvested`, `shared_pair`. Append suite uses all five (`ap.ok` 22, `ap.append` 10, `ap.harvest` 1, `ap.harvested` 2, `ap.shared_pair` 1); harvest suite uses four (`ok` 16, `harvest` 14, `harvested` 2, `shared_pair` 2). It holds the cache/transcript state as instance attributes.
- Both suites define the same two-line `@pytest.fixture def ap(tmp_path): return Appender(tmp_path)` (`review_ledger_append_test.py:24-26`, `review_ledger_append_harvest_test.py:14-16`). The commit message says this is deliberate: `tests/ledger_append_types_test.py` only follows a helper into modules that import it. That means the split shape was bent to fit a static scanner.
- Seam: `append` tests vs a `harvest` that follows an `append`; the second file's docstring (`:1-2`) names it. Follows the command.
Would improve it: nothing for the split. If the scanner follows `conftest.py` fixtures, the duplicate `ap` could move there; I did not check the scanner.
Confidence: medium; I did not read `tests/ledger_append_types_test.py`.

### Could not determine
- Whether each shared-helper name in the Python files is exercised by every test (I counted imported names and, for shell, call counts; I did not count per-name Python call sites except where cited).
- Whether `tests/ledger_append_types_test.py` could follow a conftest-defined `ap`.

## Report: Test-file splits, second twelve

## Split audit: test-file splits, second half (12 commits)

Read on origin/main f360be1c, extracted with `git archive` into the scratchpad. Counts come from an AST pass over each helper module (names defined, names each importer takes via `from X import` or `X.attr`). No repo file touched, no tests run.

Test-file lens: does each test file exercise one interface of the code under test, and is the shared helper a small interface or a dumping ground? Every helper checked is a fixture or fake: none holds mutable module state across tests. The only import-time side effects are `sys.path.insert` lines and, in two helpers, a constant computed at import.

### 3abb683a performance/audit_test.py
Verdict: clean
Pieces: audit_test.py (3 helper names), audit_record_test.py (4), performance_audit_test_support.py (4 names: FIX, HERE, NOW, recorded_durations), conftest.py (1: FIX, for the `repo` fixture)
Evidence:
- performance/performance_audit_test_support.py:1-14 is 14 lines, 3 constants and one JSON reader. No state.
- audit_record_test.py:20 (`perf_record`: await_stamp, read_recording, record, sweep_id) lines up with perf_record.py. audit_test.py:15-18 and 230 (`perf_cost`, `perf_patterns`, `perf_timing`) cover the three other pieces of the later source split.
- 37 and 23 tests; the `repo` fixture is used by 12 and 14 tests, so the shared conftest is earning its place.
- audit_record_test.py:19 `parse_junit as _parse_junit` is a local alias of a public name, not a private import.
Would improve it: nothing.
Confidence: high

### 5545d653 implement/pr_settle_test.py
Verdict: clean (mild: shallow helper surface)
Pieces: pr_settle_test.py (9 helper names), pr_settle_cli_test.py (10), pr_settle_merge_test.py (5), pr_settle_refusal_test.py (3), pr_settle_testlib.py (14 names: HERE, SHA, TWO_WAY, view, run_check, Clock, WF_PR, WF_PUSH, BASE, FAKE_GH, cli, EARLY, LATE, timed_run)
Evidence:
- The split follows pr_settle.py's own three entry points: `settle`/`classify` in-process (pr_settle_test.py:1-6 docstring), `merge` (pr_settle_merge_test.py:1), the command line (pr_settle_cli_test.py:1). pr_settle.py (20356 bytes, not split) has settle at :255, merge at :333, main at :442.
- pr_settle_cli_test.py takes 10 of the 14 helper names, so the testlib is wide for its biggest user. But `cli` (testlib :105-150) hides a whole fake-gh sandbox and `view`/`run_check` hide the rollup shape; the surface is fixtures, and each file takes 3-10.
- `cli` is a pytest fixture imported by name, so three files carry `# ruff: noqa: F811` and `# noqa: F401` (pr_settle_cli_test.py:5,16; pr_settle_refusal_test.py:3,5). Other splits (fresh-eyes, backstop, performance) put the fixture in conftest.py.
- pr_settle_refusal_test.py is 2 tests on the CLI, in a file of its own (it pre-dates the split); it fits pr_settle_cli_test.py.
Would improve it: move the `cli` fixture into a conftest.py so the three files stop importing a fixture for its side effect; fold pr_settle_refusal_test.py into pr_settle_cli_test.py.
Confidence: high

### f330c9d4 common/tracker_test.py
Verdict: clean
Pieces: tracker_test.py (3 helper names), tracker_write_test.py (3), tracker_support.py (3: NONE_SECTION, issue, recording)
Evidence:
- common/tracker_support.py is 26 lines; both files take all 3 names. Every name is used by both, so it is as small as it can be.
- Both files go through the `tracker` module's public names: tracker_test.py uses GhTracker, TrackerError, MemoryTracker, labels (counts 30/27/16/4); tracker_write_test.py the same plus BlockedByEdgeError.
- Source was split later (common/tracker.py into tracker_core.py, tracker_memory.py). The tests do not follow it: no tracker_core or tracker_memory test file, and tracker.py (common/tracker.py:16-27) still re-exports tracker_core's names and `MemoryTracker`, so the tests keep working through it. That is testing through the interface, which is right, but the re-exports are now load-bearing for tests.
- One leak: tracker_write_test.py:336-337 calls `tracker_core._declares_blocked_by`, a private function, and imports `tracker_core` at :13 only for it.
Would improve it: expose `_declares_blocked_by` as public, or test it through `with_blocked_by`.
Confidence: high

### 1abfb826 test-audit/audit.test.mjs
Verdict: clean
Pieces: audit.test.mjs (imports smells.mjs 11 names, syntax.mjs 3), audit-gate.test.mjs (audit.mjs 4 names, smells.mjs 1, syntax.mjs 3). No shared helper module.
Evidence:
- audit.test.mjs:5-23 imports only from smells.mjs and syntax.mjs; audit-gate.test.mjs:9-23 imports from audit.mjs (EXIT_UNABLE, gate, main, scanPath). The split lines up with the source pieces audit.mjs already had (smells.mjs, syntax.mjs, audit.mjs). Test files in the later source state: no change needed.
- `mainStderr` moved with its only users into audit-gate.test.mjs:25; nothing is duplicated and nothing shared.
- audit-mjs.test.sh runs both files.
Would improve it: nothing. (Naming nit I did not count: audit.test.mjs tests smells.mjs, not audit.mjs.)
Confidence: high

### 4a63c095 fresh-eyes/fresh_eyes_test.py
Verdict: clean (mild: import-time constant)
Pieces: fresh_eyes_test.py (5 helper names), fresh_eyes_budget_test.py (6), fresh_eyes_walk_test.py (2), conftest.py (1: World), fresh_eyes_support.py (9 names: ROOT, SCRIPT, GIT, ANSWER, stream, World, assert_refused, RESETS, usage)
Evidence:
- fresh-eyes/fresh_eyes_support.py:46-60 `World` builds a per-test home, repo, bin and stub `agy` from `tmp_path`. It is deep: callers get a world from one fixture (conftest.py).
- The source `fresh_eyes.py` is a single 18 KB module. The three test files cut it by behaviour: refusal/bundle/ask, the mid-run budget (weekly_remaining, live_reading), `--walk`. All three exercise the command line or `fresh_eyes.py` as one interface.
- fresh_eyes_support.py:127 `RESETS = time.time() + 3 * 86400` is computed at import, so it is shared state taken by two files. It is only read, so harmless.
- fresh_eyes_support.py:17-23 puts `common/` and `implement/` on sys.path and imports `gemini_usage_fixtures` from `implement/`; two test files import that module directly as well. A cross-skill dependency, not a split leak.
- fresh_eyes_budget_test.py:198 loads the script by `spec_from_file_location`, past the command line. It pre-dates the split (the diff shows it moved unchanged).
Would improve it: nothing.
Confidence: high

### 6780a324 implement/selector_check_test.py
Verdict: leaky
Pieces: selector_check_test.py (the "helper": 11 names taken by other test files: HERE, SCRIPT, SEAM_HEAD, assert_differs, declared, init_repo, run_script, seam_section_run, two_revs, verdict, with_ci), seam_listing_test.py (5 names imported from it), seam_gate_test.py (7), selector_check_ci_test.py (4)
Evidence:
- There is no helper module. The shared fixtures stayed in a file of tests: implement/seam_listing_test.py:23-29, implement/seam_gate_test.py:8-16, implement/selector_check_ci_test.py:3 all `from selector_check_test import ...`. Counting all test files on origin/main, 6 import from it (also seam_deploy_test.py:15, seam_declaration_test.py:6, merge_skill_test.py:16). The commit message says so: "Shared helpers stay, so their importers are unchanged."
- Test modules are imported across files, so a rename or a new test-file fixture in selector_check_test.py can break 6 files; and a reader looking for `declared` or `two_revs` has to know to look in a file named after the old whole.
- Source split (701650d2, earlier the same day) made selector_check.py (8584 bytes) a CLI dispatcher over seam_declaration, seam_deploy, seam_gate, seam_listing (selector_check.py:66-69). Tests now match the pieces for seam_gate, seam_listing, seam_declaration and seam_deploy, but all of them drive the CLI through `SCRIPT` as a subprocess, so the seam really is the command line, not the pieces.
- selector_check_ci_test.py is 18 lines (2 tests) holding the `ci` subcommand, apart from selector_check_test.py:276-370 where the other `ci` tests (`with_ci`, `test_the_ci_line_reads_declared`) still sit.
Would improve it: move the 11 shared names to `selector_check_testlib.py` (as the pr_settle and fix_check splits did), and move the two tests in selector_check_ci_test.py next to the other `ci` tests.
Confidence: high

### 36beb847 backstop/backstop_test.py
Verdict: clean
Pieces: backstop_test.py (9 helper names), backstop_ci_test.py (5), backstop_seamlog_test.py (3), backstop_jobs_test.py (1), conftest.py (1: Sandbox), backstop_sandbox.py (13 names: HERE, BACKSTOP, FAKE_GH, FAKE_SEAM, FAKE_NOTIFY, AGENTS, write, read, Sandbox, red_night, failed_night, listed, verdict_lines)
Evidence:
- backstop/backstop_sandbox.py:1-10 states its seam: the command line `backstop.py --repo ... --jobs ... --notify ...` run as a subprocess against a real git repo with a fake gh, fake seam and fake notifier. `Sandbox` (:116) is the one deep entry point, delivered by conftest.py's `sb` fixture; most helpers are small readers of its output.
- The three suites each take a handful of names (9, 5, 3, 1 of 13); nobody takes the whole module. FAKE_GH is 40+ lines of fake that no test file sees.
- The source (backstop.py plus backstop_core, backstop_night, backstop_seamlog, backstop_ticket) was split later. Tests cut by scenario (local seam night, CI night, seam log, job count), not by source piece, which is right because they drive the command line. backstop_seamlog_test.py and backstop_ticket_test.py happen to match their pieces.
- backstop_sandbox.py:22-23 puts two directories on sys.path at import; the only import-time effect.
Would improve it: nothing.
Confidence: high

### 203060e7 flow/mods/job-wake/hooks/register.test.ts
Verdict: clean
Pieces: register.test.ts, end.test.ts, group.test.ts, launcher.test.ts, recovery.test.ts, serve.test.ts, signature.test.ts (6-9 names each from harness.ts), harness.ts (9 exports: JOBS, POLL, Job, job, ALIVE, DONE, world, bash, START)
Evidence:
- harness.ts is 105 lines; `world(on)` (:19-96) builds a fresh fake (jobs, wakes, agents, sends, faults, clock, tool) per call. No module state; constants only.
- Import lines: end/group/launcher/register take 7 names (all but Job and `serve`), recovery 6, signature 6, serve.test.ts 6. That is most of the module for every importer, so by name count the helper is wide; but the names are one fake's vocabulary (a job record, two canned statuses, the world, the call runner) and every test needs them together. Folding it back would put 105 lines into each of 7 files.
- Source register.ts (16866 bytes) exports one function, `register`; all 7 test files drive it through the same mocked `on`/`$`. The split follows behaviours of one interface (end, group, launcher, recovery, serve, signature), not pieces of the source.
- `world` returns an 8-field object that tests mutate (`w.jobs.hunt = ...`); that is the fake's interface and is consistent across files.
Would improve it: nothing.
Confidence: medium (I did not read the test bodies of the 7 files for behaviour overlap).

### d8d0051a test-audit/audit_test.py
Verdict: clean (mild: private-name reach)
Pieces: audit_test.py (11 names from audit, 1 from support), audit_exact_match_test.py (8 + 1), audit_gate_test.py (6 incl. 2 from support), audit_prose_test.py (8 incl. 2 from support), audit_test_support.py (3: func_from, main_stderr, quiet_main)
Evidence:
- test-audit/audit_test_support.py is 31 lines, 3 helpers, no state; each name is used by 1-3 files.
- The code under test, audit.py (42694 bytes, on the file-size exception list, tests/file-size-exceptions.txt:14), was not split. The 4 test files cut its 54 functions into detector families (per-function detectors / exact-match / gate and tree scan / prose). Every file imports only the names of its family from `audit`.
- Private reach: audit_test_support.py:8 and audit_test.py:18 import `_test_functions`; audit_prose_test.py:226-230 calls `audit._prose_names` and `audit._test_functions`. These test past the public names, but the tests did the same before the split.
Would improve it: nothing for the split; making `_test_functions` public would clear the private reach.
Confidence: high

### eb83efe1 docs/research/review_ledger_test.py
Verdict: clean (the helper it leans on is the weak point)
Pieces: review_ledger_test.py (4 names from review_ledger_support), review_ledger_cost_test.py (2), review_ledger_report_test.py (4); not new: review_ledger_support.py (9 own names plus re-exports)
Evidence:
- The three files go through the command line `review_ledger.py` (docs/research/review_ledger_test.py:1-3 docstring). They cut by subcommand: harvest, cost attribution within harvest, `report`. The source (multi-axis-code-review/review_ledger.py, with cmd_harvest in ledger_merge, cmd_report in ledger_report) lines up with this.
- The commit adds no helper. It reuses review_ledger_support.py; each new file takes 2-4 of its names.
- Outside this commit, but what these files import: review_ledger_support.py imports 9 names from review_ledger_transcript_support (:13-21) and 12 files import from it; names like `finding`, `transcript`, `usage`, `wt`, `SKILLS_PROJ` reach callers by passing through support (review_ledger_append_test.py, review_ledger_appender.py). That pass-through is from commit 96555b60, not this one.
- Docstring coupling: review_ledger_cost_test.py:2 and review_ledger_report_test.py:1 say "the run conventions are those of review_ledger_test.py", so the convention is stated in a test file.
Would improve it: nothing in this split.
Confidence: medium (source-side line-ups are by docstring and file names; I did not read the tests of the append, escapes, gemini files).

### 684c98e6 flow/agy/hooks_test.py
Verdict: clean
Pieces: hooks_test.py (2 helper names), claude_hook_adapter_test.py (2), ported_hooks_test.py (2), guard_test.py (3), worker_dirty_stop_test.py (2), git_guard_removal_test.py (4), hooks_testlib.py (7 names: AGY_DIR, HOOKS_JSON, isolated_env, guard_handler, run_handler, run_hook, argv)
Evidence:
- hooks_testlib.py is small (about 80 lines); each of 6 files takes 2-4 of the 7 names. No state.
- Files line up with the source files in flow/agy/hooks/: claude_hook_adapter_test.py with claude_hook_adapter.py (13414 bytes), worker_dirty_stop_test.py with worker_dirty_stop.py, guard_test.py with guard.sh, hooks_test.py with hooks.json plus ask_host_hazards and session_start, rules_test.py with plugin.json and the rules file.
- Small duplication: AGY_DIR and HOOKS_DIR are redefined in claude_hook_adapter_test.py:14-15, hooks_test.py:14-17, ported_hooks_test.py:14-15 and worker_dirty_stop_test.py:16-17, while hooks_testlib.py exports AGY_DIR and only git_guard_removal_test.py imports it. Cosmetic.
Would improve it: nothing material.
Confidence: high

### ac70947c implement/fix_check_test.py
Verdict: clean (mild: fixture imported by name)
Pieces: fix_check_test.py (7 helper names), fix_check_dispositions_test.py (7), fix_check_ledger_test.py (7), fix_check_testlib.py (12 names: HERE, CHECK, IDENT, GEMINI_OUT, World, fixed, disputed, assert_fix_check, age, make_world, world, clean)
Evidence:
- All three files take 7 of 12 names, the same 6 (`age`, `assert_fix_check`, `disputed`, `fixed`, `make_world`, `world`) plus `clean` in two and `CHECK` in the third. So the helper is the world they all run in: it hides a git repo, review cache, and fake gh behind `World`.
- Source (fix_check.py 13790 bytes, fix_check_findings.py 8912 bytes, split in 08e9ceb9) has the sidecar-reading and ledger functions in fix_check_findings.py (`ledger_types`, `axis_rounds`, `gemini_findings`, :45-182). The test files follow the merge check's two inputs (ledger rows vs disposition sidecars) plus the branch and slice logic, driven through `fix-check.sh` (fix_check_test.py:276), so they cut across the source pieces: ledger tests also reach `round_findings` territory, dispositions tests reach `check_disposition` in fix_check.py. Since the seam is fix-check.sh, not the pieces, this is acceptable.
- fix_check_test.py:292-305 calls `fix_check.slice_prs` and `fix_check.moved_state` directly; those are in fix_check.py, so these tests do cross the module interface in-process.
- The `world` fixture lives in the testlib and is imported by name: `# ruff: noqa: F811` and `# noqa: F401` in all three files (fix_check_ledger_test.py:4,10; fix_check_test.py:14,28; fix_check_dispositions_test.py:5,11). fix_check_testlib.py:17-19 adds two sys.path entries and builds `IDENT = fixture_identity.env()` at import.
Would improve it: move the `world` fixture into conftest.py, dropping the noqa lines (same as pr_settle).
Confidence: medium (did not trace which source function each test hits).

---

### Cross-commit pattern

- Helpers are all fixtures or fakes with no mutable module state. Name counts range 3 to 14; the widest are pr_settle_testlib (14), backstop_sandbox (13), fix_check_testlib (12). Each importer takes about half or less, except harness.ts, where the fake's names are used together.
- Only one commit made helpers leak: 6780a324 left 11 shared names inside a test file that 6 other test files import.
- Test pytest fixtures defined in a helper and imported by name (pr_settle_testlib `cli`, fix_check_testlib `world`) carry F811/F401 noqa lines in 5 files. The other splits used conftest.py. Not a depth problem, just an inconsistent shape.
- Where the source was later split (tracker, backstop, selector_check, fix_check, performance, test-audit .mjs), test files either already line up (performance, test-audit .mjs, seam_gate/seam_listing) or drive a seam that is not the source pieces (tracker via the `tracker` shim; backstop, fix_check, selector_check via a command line). Only tracker's tests depend on the old module's re-exports staying in place (common/tracker.py:16-27).
- Could not determine: whether any split moved tests so that two files cover the same behaviour; I counted tests and read headers, not bodies.

## Report: Markdown splits

## Markdown split audit (8 commits)

Method: read each core file on `origin/main` start to finish, read every reference, diffed each commit's removed text against the combined new files (script `/tmp/claude-1000/s/850203472451/scratchpad/lost.py`; it flagged only cross-reference rewrites, so no rule was dropped by any of the eight), and grepped `origin/main` for pointers at moved headings. Nothing was run and no repo file changed.

Terms: the core's "interface" is its pointer plus the condition for opening the reference. A reference opened on every run is not hidden behind anything; it is core text in another file.

Two facts apply to several commits:

- Vendored upstream: `.skill-lock.json` lists `visual-plan` and `visual-recap` (BuilderIO/agent-native, with `skillFolderHash`). `.extra-skills.json` lists `humanizer` (blader/humanizer) and `prompt-master` (nidhinjs/prompt-master). `skills-safe-update/SKILL.md:9,60` three-way merges local edits over upstream. Upstream edits to a hunk the split moved into a new file will land as modify/delete conflicts. I predicted this from the skill's text and did not run an update.
- Headroom: the cores now sit just under the 20480-byte cap: humanizer 20388, visual-plan 19558, all-audits 19197, test-audit 18348. The next added sentence re-trips the check.

### 5af4ba12 all-audits/SKILL.md
Verdict: clean
Pieces: SKILL.md core (1 pointer into it), references/triage.md (1 name: the `triage` mode, opened from 1 place)
Evidence:
- `all-audits/SKILL.md:291-294`: the `## Triage` heading stays and reads "On `/all-audits triage <issue>`, read references/triage.md and follow it." The condition is a literal command, so the trigger is unambiguous.
- `all-audits/references/triage.md:15,22`: links were re-based (`../harness/GRILLING.md`, matching the second commit message). The `§ Land the ignore file` target exists in GRILLING.md.
- External pointers still resolve through the kept stub: `triage/SKILL.md:74` cites `all-audits/SKILL.md § Triage`. It costs one extra hop and does not break.
- The moved text is the whole triage procedure, a mode entered by a different invocation, so the seam follows something that varies. No always-on step moved out. My diff check found no lost text.
Would improve it: nothing.
Confidence: high

### b9820b85 crap-audit/SKILL.md
Verdict: clean
Pieces: SKILL.md core (2 pointers out, 6 pointer sites), references/plain-node.md (opened when the repo is JavaScript-only), references/typescript.md (opened for verification, the no-JUnit sweep stamp, or the fallback)
Evidence:
- `crap-audit/SKILL.md:69` sends a `node --test` JavaScript repo to plain-node.md as part of language detection (step 2). The pointer comes before the step that needs it.
- `crap-audit/SKILL.md:24,102,120,182`: typescript.md is pointed at 4 times, each with its own condition (rule verification; sweep with no JUnit file; v8/jest config fallback; package cannot run). Step 4's TypeScript command (`:171-183`) stays in the core.
- The Python path, the fail-loudly rule (`:122-139`) and scoring (`:185-194`) stay in the core, so nothing needed on every run left.
- `plain-node.md:40-41` depends on the join described in `typescript.md`. That is one cross-reference between the two pieces, and it is named. The join itself is only a `git show 2bb412b:...` pointer, which is old and was not caused by the split (the commit exists, I checked).
Would improve it: nothing for the split. `typescript.md` mixes a one-time verification note with the live fallback, but each has its own pointer, so I count it as acceptable.
Confidence: high

### 6faf2b73 prompt-master/README.md
Verdict: clean
Pieces: README.md (1 link out), EXAMPLES.md (2 worked examples, 0 other importers)
Evidence:
- `prompt-master/README.md:94-96` keeps a `## Full Examples` heading and one link, `[EXAMPLES.md](EXAMPLES.md)`.
- README is a human install and marketing page. The skill loader reads `SKILL.md`. The moved text is two worked examples with no instructions in them.
- `git grep` found no other file pointing at README's moved headings (only research notes name `prompt-master`).
- Vendored upstream (see the top): a README edit by upstream above the cut merges fine, and one to the examples becomes a conflict. Low cost for a README.
Would improve it: nothing.
Confidence: high

### 8928c6fd test-audit/SKILL.md
Verdict: clean
Pieces: SKILL.md core (2 pointers out), references/scan.md (opened "before you read a scanner's output"), references/gates.md (opened "before you run, change or wire in a build gate")
Evidence:
- `test-audit/SKILL.md:25-30`: two pointers, each with a condition, placed in the intro, before the Run section that uses them. `:285` repeats the scan.md pointer where pass one runs.
- Code comments that named the old headings were updated: `audit.py` (2 sites), `audit.mjs` (3), `assertion-free-gate.test.sh:5`. On `origin/main` they now read `references/gates.md` and `references/scan.md`. I found no stale `SKILL.md "Gate mode"` or `"JS/TS reach"` pointer.
- The seam follows how the material is used: scan.md is the scanner's label catalogue, gates.md is the CI-gate contract (exit codes, `--prose-gate`). Both are look-up material, not steps.
- Small overlap: the judgment smells at `SKILL.md:157-178` (private-API, prose-assertion, vacuous loop at `:146-149`) are described again, with different detail, at `scan.md:12,40-46,58-63`. Core holds the judgment half and scan.md the mechanical half. They do not contradict.
- One edge: the `@babel/parser` missing, `npm ci` rule is only at `scan.md:75-77` and `gates.md:17`. A run that fails at `node audit.mjs` (core `:281`) sees the tool's own message, but the core never says to follow it. Low risk, because `all-audits/SKILL.md:134` also carries the rule.
Would improve it: nothing required. Optionally add "a missing `@babel/parser` fails the audit, see `all-audits/SKILL.md § Pinned tools`" to Run step 2.
Confidence: high

### 47e8dc85 prompt-master/SKILL.md
Verdict: clean
Pieces: SKILL.md core (2 route pointers plus a table), references/routes-llm.md (opened when the target is a language model), references/routes-tools.md (opened when the target is a coding, agent or media tool)
Evidence:
- `prompt-master/SKILL.md:80-83`: "read the file that lists the target tool", with each file's tool list spelled out. A reader can pick the file from the target name alone.
- Cross-piece edge is stated at the pointer: `SKILL.md:80` ("A coding or agent tool that runs a language model (Claude Code, Codex, Cline) also needs that model's route from routes-llm.md") and again at `routes-tools.md:7,18`. Cline's "Powered by Claude, GPT" (`routes-tools.md:45`) relies on the `:80` sentence only.
- The Model Recency Gate (`SKILL.md:69-76`) stays in the core and now names `routes-llm.md` as its "covered" list. Correct, because model churn lives in that file.
- The same two pointers appear twice in the core with different wording: `SKILL.md:82-83` and the Reference Files table at `:217-218`. This is a duplicate, but both agree. `:213` was reworded from "both" to "templates.md and patterns.md".
- The seam follows what varies (target tool, and model releases change routes-llm.md alone). The Diagnostic Checklist, Credential Safety and Output Lock stay in the core.
Would improve it: delete the two bullets at `:82-83` or the table rows at `:217-218`, whichever is less used. Nothing else.
Confidence: high

### a2cc41f9 visual-plan/SKILL.md
Verdict: mixed
Pieces: SKILL.md core (9 pointers to references), references/self-review.md (conditional), references/setup.md (conditional), references/visual-surface.md, references/tool-guidance.md, references/comment-anchors.md (these three are opened on every hosted run), plus pre-existing connection.md, canvas.md, wireframe.md, document-quality.md, exemplar.md, local-files.md
Evidence:
- Stale ownership pointers: `visual-plan/SKILL.md:19-20` and `:163` still say "the Visual Surface Choice section owns that rule", but that section (`:219-224`) is now a four-line stub. The rule text is in `references/visual-surface.md`. The same commit fixed this in `references/canvas.md` (diff: "the SKILL.md Visual Surface Choice section owns that" became "`references/visual-surface.md` owns that") and left the core's two mentions.
- Triggers that are always true: `:221` "Before creating a plan", `:290` "Before calling a hosted Plan tool", `:309` "Before acting on any comment from `get-plan-feedback`". Together with the older `:257` document-quality and `:263` exemplar pointers, a normal hosted run reads 5 to 7 references. Only `self-review.md` (`:215`, "only for high-stakes") and `setup.md` (`:322`, error or install) carry a real condition. For the other three the split moved bytes but hid nothing.
- Ordering: the read-before pointers sit at `:213-324`, after the Core Workflow that names the tools (`:145-209`: `create-*`, `update-visual-plan`, `get-plan-feedback`). Step 2 does not say "read tool-guidance.md first", and step 5 does not point at comment-anchors.md. An agent that follows the steps in order and stops reading at step 8 skips them. I did not observe an agent do this.
- Duplicated rules: `create-visual-questions` only on explicit request at `:92-94`, `:150-151` and `tool-guidance.md:15-16`. The resolve-then-consume rule at `:203-209` (step 7) and `comment-anchors.md:30-36`. All consistent today.
- Good pieces: `self-review.md` and `setup.md` are properly conditional, and `tool-guidance.md:18,35` cite core steps that still exist. My diff check found no lost text.
- Vendored upstream (BuilderIO/agent-native, `.skill-lock.json`): upstream edits to the five moved sections will conflict.
Would improve it: fold `visual-surface.md` back into the core. It is 76 lines, always read, and the core already carries its one-paragraph summary at `:17-20`. Otherwise add a one-line "Read visual-surface.md, tool-guidance.md and document-quality.md before step 2" at the top of Core Workflow, and reword `:19-20` and `:163` to say `references/visual-surface.md` owns the rule.
Confidence: medium. Whether agents skip late pointers is unmeasured.

### 9d89954f visual-recap/SKILL.md
Verdict: mixed
Pieces: SKILL.md core (4 pointers to the 3 new files, plus 3 older), references/ui-impact.md (conditional), references/report.md (opened "once the recap exists"), references/blocks.md (pointed at twice)
Evidence:
- One file, two stub headings: `visual-recap/SKILL.md:199-202` ("Diff → Block Mapping", "Before authoring any block") and `:204-208` ("Block reference", "Before writing any structured plan content") both point at `references/blocks.md`. Both triggers are always true, and the second stub only restates part of what the first already sends the reader to.
- Only `ui-impact.md` has a real condition (`:149-152`, diff changes rendered UI). `report.md` and `blocks.md` are read on every run, so the byte cap moved text into 2 mandatory files.
- The core still holds block rules that `blocks.md` also holds: split diff as the default and a horizontal `tabs` block under `## Key changes` (core `:108-113`, `:222-225`; `blocks.md:39-45`, `:51-57`, `:63-65`). Private-repo sign-in wording is in the core Security section (`:260-262`) and in `report.md:24-29`. Both existed in the old single file, so the split did not create the overlap. Now an edit has to touch two files.
- Two-hop stale pointer: `:291-294` ("see 'Interpreting comment anchors' in the visual-plan skill") now lands on a stub heading at `visual-plan/SKILL.md:307-310`, which points at `references/comment-anchors.md`. The recap's feedback loop (`:270-284`) never says when to open it. The pointer names no path.
- Good: `blocks.md:3` and `report.md:3` open with a "read this when" line, so the condition survives if the file is opened directly. My diff check found only one sentence flagged lost (the "catalog returns the authoritative block vocabulary" paragraph), which is present in `blocks.md:124-127` with different wording.
- Vendored upstream (`.skill-lock.json:406`): same merge-conflict exposure as visual-plan.
Would improve it: keep one pointer to `blocks.md` (delete `:204-208`), and change `:291-294` to name `../visual-plan/references/comment-anchors.md` directly.
Confidence: medium. The merge-conflict cost is predicted, not run.

### fb7cae61 humanizer/SKILL.md (and tests/humanizer_examples_test.py)
Verdict: clean
Pieces: SKILL.md core (2 pointers out, both in the numbered "How to work" steps), references/examples.md (26 before/after sections plus a Source credit), references/voice.md (3 paragraphs), tests/humanizer_examples_test.py (1 test)
Evidence:
- `humanizer/SKILL.md:36,37`: step 1 ("First read voice.md") and step 2 ("First read examples.md") sit inside the procedure, so they cannot be missed and each has a clear moment. Both are read every run by design.
- `humanizer/references/examples.md:1-3` states it holds "one section per pattern in `../SKILL.md`, under the same number and name". `tests/humanizer_examples_test.py:15-17` asserts `##` headings in examples.md equal `###` headings in SKILL.md (26 each). This guards the seam against drift, and it is the only split in this set with such a check.
- `references/voice.md:3` carries the override "the sample overrides the patterns ... including §8", and core `:97` says the same about §8, consistent.
- Cost not hidden: all 326 lines of examples.md are loaded each run, though step 2 only needs the sections for tells that were marked. The pointer could say "read the sections for the numbers you marked".
- Portability: `humanizer/AGENTS.md:11` still says `SKILL.md` keeps the skill portable, and the README (diff) now tells users of unsupported agents to copy `references/` as well. A copy of `SKILL.md` alone leaves steps 1 and 2 pointing at nothing. The commit documented this and did not remove it.
- Vendored upstream (blader/humanizer, `.extra-skills.json`): a merge-conflict exposure as above, but the numbered headings were deliberately left in SKILL.md so upstream's validator passes (commit message).
Would improve it: change step 2 to read only the examples sections for the pattern numbers marked in step 1. No structural change.
Confidence: high

### Patterns across the eight
- Strongest splits move a mode or a parallel catalogue with a real trigger: all-audits triage, crap-audit plain-node, humanizer examples (test-enforced), prompt-master routes, test-audit gates.
- Weak splits (visual-plan, visual-recap) leave the core as a table of "read X before Y" stubs whose conditions are always true, and the always-read references sit after the workflow that needs them. `blocks.md` has two stubs, and `visual-surface.md` has stale "owns the rule" mentions in the core.
- Stale pointers: the 5 `SKILL.md` code comments in test-audit were fixed, and the one in visual-plan `canvas.md` was fixed, but visual-plan's own core (`:19-20`, `:163`) and visual-recap's cross-skill pointer (`:291-294`) were missed. A cross-reference check on "owns the rule" prose would have caught both.
- Four of eight are vendored from upstream, so splits trade file size for future three-way-merge conflicts.
- Not determined: whether any agent actually skips a late pointer, and whether a safe-update would conflict. Neither was run.
