# Verification of the 2026-12-20 agy thermo-nuclear code quality review

Checks Gemini Neon's whole-repo `/thermo-nuclear-code-quality-review` (audited at `main` `b56c9520`; report source `.scratch/thermo-nuclear-code-quality-review-20261220-131130/build_report.py`) against `origin/main` `2735ca13`. Three read-only Claude subagents verified it: A (headline, Findings 1, 2, 10, 11, the `agy_wait.py` open call), B (Findings 3-8), C (Findings 9, 12-15). Their drafts follow, verbatim, after the decisions. Probe paths they name were in the session scratchpad and are not kept.

## Factual errors and overstatements in the review

- **F4:** "dead `bypass_reason`" is false. It is called on every agy run, and #2800 keeps it. The multiline-log claim is overstated: a real log is one JSON line.
- **F1:** "`validate_run` and `clump` enforce different rules" is overstated. The fail-open fields (`landed: false`, a misspelled `kind`) are real.
- **F5:** the worktree-removal fallthrough is overstated. Git's own refusal stops it before the remote delete and claim clear. No git hook runs the lane binaries.
- **F9:** "mutates an immutable stored sweep" is overstated. Rewriting the stored index is what `load` is for.
- **F11:** "unblocks deletions under #3074" is overstated.
- **F12:** `GH_SLOTS` is a separate cap by design (peak 4 `gh` processes). The 20 KB overage is already owed in `tests/file-size-exceptions.txt`.
- **F13:** the counts hold (3,371 `_old_ranges` calls for 50 unique fixes, 59 s of log calls), but the code runs only during an ablation, and none runs.
- **F14:** the cargo preflight is dead but not silent: with no cargo each Cargo suite fails rc 127.
- **Missed:** the `$'...'` gap also hides a git destroyer. `echo $'it\'s' && git reset --hard HEAD~1` passes `block-dangerous-git.sh` (rc 0; re-run by the lead on 2026-12-20), while `echo $'a'; git reset --hard` is blocked. `tokenizer_unsure()` covers only the cd and dry-clean checks.
- **Missed:** Finding 2 already caused an incident. On 2026-12-20 the sudokupad-scripts and twitch-rules-scroller drains both used `~/.cache/spec-run/drain-1796.json`. The second overwrote the first's finished record, and a hand repair broke `pr-up` in another run.

## Decisions pending (Claude's recommendations, awaiting Chris and agy's re-review)

1. **F2** drain run IDs collide across repos: take, own bug ticket (repo-key `drain-<n>.json`; add the repo check `subagent_clump` skips).
2. **F3** tokenizer: take, one high-priority bug ticket (read `$'...'`, fix the overwritten word span, delete regex `check_force_push` since tokenized `check_git_flags` covers force-push). Move #3091's R5 (same root cause) into it.
3. **F7** `pr_settle.failed_run_ids` returns `[]` for a superseded cancelled check plus a real failure: take, bug ticket, `classify_checks` form; skip the tracker-arguments part.
4. **F4** quota stop misread as timeout: narrow to the ~15-line fix; skip `exec_agy` unification and the `bypass_reason` deletion. "agy hardening" ticket with 5; comment on #3003.
5. **F6** `flow/agy/hooks/` fail-open (truncated JSON on exit 0 passes `--fail-closed`; one bad line drops all queued notes): take, with 4.
6. **F5** `lane::runner` `GIT_*` scrub, contradictory test name, worktree-removal fallthrough: narrow, "harness hardening" ticket with 7 and 8.
7. **F8** `job-run` atomic exit write, admission race, early `started_at`: take in harness hardening; comment `--remove` on #3087.
8. **F9** `stored_sweeps.write_json` atomic, synthesis pass `returncode`: take in harness hardening; skip the `collect` split.
9. **Quick fixes**, one small code-lane ticket: F12 comment only; F13 `functools.cache` on `_old_ranges`/`_origins` plus a negative-window guard; F14 two one-line preflight edits; F15 unknown-`FAKE_MODE` check and trim nine dead modes; guard the `sys.path.insert` in `closing_ticket.py`; parse each file once in `run_store.run_files`.
10. **F1** Rust run-file reader: narrow (one typed reader refusing bad fields, full scan in `clump_holding`, no shared fixture table), blocked by #3083.
11. **F11** blocker rules: one ticket; needs Chris's ruling on whether body `## Blocked by` entries count when native edges exist. Recommend (a) both count.
12. **F10** drain globals, cycles, `wait_for_worker` split: defer, cleanup-list comment on #3074.
13. **F12** split `board_sources.py`, share `GH_SLOTS`, scan progress once: skip.
14. **F13** full rewrite: defer.
15. **F15** `write` mode and `main()` split: comment on #3003.
16. **`agy_wait.py`** open call: comment on #3003 with its two defects; deletion is decided with #3003 (ruling 8 on the simplification re-review).


---

## Thermo review verification, part A (headline, F1, F2, F10, F11, agy_wait open call)

Code read at origin/main 2735ca13. `git diff --stat b56c9520 origin/main` touches only two docs/research notes, so every code citation in the review still applies. The complexity figures were re-run with `ruff --select PLR0912,PLR0913,PLR0915` and match: drain_worker.py:191 (36 branches / 94 statements / 7 parameters), frontier.py:145 (102 / 7), run_schema.py:214 (23 / 68), run_records.py:164 (7 parameters), agy_wait.py:284 (16 / 54) and :413 (13). radon is not installed, so the radon grades were not checked.

## Headline: run-file contract plus repo-scoped drain IDs

- The core is true. Run files are read by three Rust parsers (caps.rs `run_file_workers`, runs.rs `clump_holding`, blockers.rs `open_blocker_waiver`) and by Python `run_store.run_files`/`validate_run`. A fourth reader the review missed: `implement-spec/agents.py:273 run_file_subagents`.
- The cache directory is resolved twice in Rust: blockers.rs:17 `run_file_path` and runs.rs:41 `run_dir`, the same logic copied.
- "11 repos share one flat namespace": **true**. ~/.cache/spec-run holds 99 `drain-*.json` files across exactly 11 repos.
- Recommendation: **take F2 now as its own ticket** (bug, live harm, below). **Take F1 narrowed** as a second ticket. Do not do it as one "unify the contract" move: F2 is a small Python fix and F1 is a Rust refactor, and the two do not depend on each other.

## Finding 1: Rust run-file reading into lane::run_file, fail-open gaps

Claims:
- "Both Rust binaries parse ad-hoc": **true**. caps.rs:51-93 and runs.rs:57-111 each hand-walk `serde_json::Value`.
- "`landed: false` / bad `kind` fail open": **true**.
  - caps.rs:80 `!c["landed"].is_null()` reads `false` as settled, so the clump is not counted toward the cap.
  - caps.rs:83-84 reads `kind: "Subagent"` (a typo) as not a subagent, so it is not counted.
  - runs.rs:104 does the same for `settled`, and :92 for `subagent`, which disarms `is_live`, so the merge-cleanup removal guard passes.
  - Python fails closed on the same file: run_schema.py:248-249 calls `checked_sha(False)` and raises, and :233 refuses an unknown kind.
  - Who writes such values: no code path does, since every writer goes through validated loads. Hand edits do happen, though: the 2026-12-20 #1796 repair (F2) was a hand-written `json.dumps` over a run file.
- "Unsorted walk returns first match, settled clump hides live worker or corrupt file": **true as code, rare in practice**.
  - runs.rs:66 iterates `read_dir` unsorted and returns at :100.
  - A shadowing settled clump needs two run files naming the same workspace. Subagent workspaces are `agent-<id>`, unique per agent, so it happens only through the F2 collision or a hand copy.
  - The "corrupt file hidden" half is real: a malformed file later in the walk is never reported. That breaks the function's own docstring contract ("anything that cannot be read is an Err").
- "validate_run and run_records.clump enforce different rules": **overstated**. `clump` is the writer and adds writer-side refusals: it refuses another agent's `agent-*` tree (run_records.py:204-208), checks the backend, and refuses a ticket that sits in two clumps. The reader re-validates on load. That is a writer stricter than its reader, not two grammars that disagree.
- "run_store.run_files parses each JSON twice": **true**. run_store.py:239 runs `json.loads`, then `load(file.stem)` at :245 re-opens and re-parses the file. Fix: call `validate_run(data, file.stem, file)` directly.

Overlap:
- **#3083** (Box count: count live claude and agy processes, not only run-file clumps) changes the count behind `implement-dispatch`'s cap, which is caps.rs `run_file_workers` plus agents.py. The caps.rs half of F1 should land with or after #3083, not race it.
- #3074 keeps run_schema.py, run_store.py and run_records.py (its body: "keeps ... the run-file modules"), so nothing here gets deleted.
- No `.out-of-scope` or `.audit-ignore` entry covers this.

Costs found:
- No recorded failure from the fail-open path.
- The risk is AGENTS.md defect class 1: the merge-cleanup guard could remove a live subagent's worktree, or a dispatch could pass the 28 cap.
- run_files' double parse costs one extra read and parse per file per call. The cache holds 1,072 files, and `loop.py box` and agents.py call run_files.

Recommendation: **narrow**.
- First pass (the review's version): a shared typed reader plus a cross-language JSON fixture table. That is about 150+ lines of Rust and a new test harness.
- Cheaper pass, same safety:
  1. One `lane::run_file` fn (in lib, beside `ticket_body.rs`) that returns typed clumps and fails closed on non-string/non-null `landed`/`closed` and on unknown `kind`. caps.rs and runs.rs both call it, and it owns the cache-dir resolution that blockers.rs and runs.rs now duplicate.
  2. `clump_holding` scans every file, errors on any unreadable one, and prefers an unsettled match.
  3. Skip the shared JSON fixture table: two Rust unit tests on `landed:false` and `kind:"Subagent"` witness the fail-closed behavior.
- Queued as a ticket. Not a 2-minute fix.
- The run_files double-parse is a **2-minute on-the-spot fix** (one line plus its test), but it is code, so it goes through the code lane. It can ride along in the same ticket.

## Finding 2: scope drain run IDs by repo, merge the two clump readers

Claims:
- `drain_dispatch.run_id` is flat (drain_dispatch.py:38-40, `f"drain-{anchor}"`): **true**.
- Ticket bands overlap (sudokupad-scripts 1713-1835, twitch-rules-scroller 1765-1892 in the cache): **true**.
- `subagent_clump` omits the repo check that `other_backend_clump` runs: **true**. drain_claims.py:68-86 has no `run.get("repo") == realpath(ctx.root)`, while :55 has it.
- "Two repos draining the same ticket number overwrite each other's run files": **true, and it has already happened.**

Live reproduction:
- `~/.cache/spec-run/drain-1796.json` (repo sudokupad-scripts, PR 1832) and `drain-1796-twitch-rules-scroller.json` (twitch-rules-scroller) both exist.
- The sudokupad-scripts session (`~/.claude/projects/-home-caneff-src-sudokupad-scripts/d61ef378-...jsonl`, 2026-12-20T05:39Z) reported: "drain names run files by ticket number alone, so drain-1796 collided with a finished twitch-rules-scroller run. My first clump call overwrote that record's agent and workspace fields. I restored both from that session's transcript." It hand-moved the file to the suffixed name and said "I have not filed it".
- Follow-on damage: a twitch-rules-scroller session's `pr_tail.py` `runfile.py pr-up` step then failed with "drain-1796-twitch-rules-scroller.json says it is run 'drain-1796'". That came from `run_files` meeting the renamed file before its `run_id` was fixed, so that run's `pr-up` record was not written.

Mechanism:
- drain_dispatch.py:320-325 only checks `Path(...).exists()` and reuses the file whatever its `repo`.
- `runfile.clump` then re-registers the same lowest ticket by replacing the entry (run_records.py "Registering the same lowest ticket again moves the workspace and the agent").
- A second effect: caps.rs:70 names the worker from the run's `repo`, so repo B's worker counts under repo A's per-repo worker cap.

Overlap: no open ticket covers it. #3074 edits drain_dispatch.py and drain_claims.py (the spec path) but keeps both functions. #3003 adds `other_backend_clump` uses.

Recommendation: **take, file now as a bug**.
- Cheapest version: `run_id(ctx, anchor)` → `drain-<repo-basename>-<anchor>` (basename is enough, since all 11 repos have distinct basenames). Plus a repo check in `subagent_clump`.
- Until that lands, drain should refuse an existing file whose `repo` differs rather than reuse it.
- The review's legacy-name fallback can be dropped. drain files are short-lived (all 99 are dated 2026-12-16 to 2026-12-20), so a one-time read of the old name for files whose `repo` matches is optional.
- Merging the two clump readers so `other_backend_clump` filters `subagent_clump`: take, about −15 lines.
- Queued as a ticket, not a 2-minute fix: about 6 call sites (drain_dispatch, drain_claims ×2, drain_host:155-158, drain_merge:344/368) plus tests.
- Test: two repos draining #N in one sandbox each keep their own clump.

## Finding 10: drain/ circular imports, four hidden globals, split wait_for_worker

Claims:
- Four globals: **true**. `drain_claims.LAST_MIXED` (:26, written :372/:411/:416, read via drain.py:99-103), `_KEPT_SAID` (:146), `_PARENTS` (:444, cleared by drain_claims_owner_test.py:238), `drain_merge.RERAN_HEADS` (:108, read by drain_work.py:217/:310 as a length delta).
- Cycles: **true**, but "three cycles" is a count of the edges to cut.
  - The import graph has one strongly connected set: claims, worker, work, host, merge, seam.
  - Each back edge is a single symbol: claims→worker uses only `open_pr`, worker→work only `resume`, seam→merge only `run_judge`. So the review's three moves would break the cycles.
- wait_for_worker is 172 lines (191-362) with an 8-way mixed loop: **true**.
- "drain_host.restart outside the error-counting try": **true** (it sits in the `else:` block), but **overstated as a defect**. A failing restart raises straight out as a failed build, which is defensible behavior. No incident was found.

Costs found:
- No failure, import error or test leak traced to the globals or the cycles. Each global is cleared where it is read, and one test clears `_PARENTS`.
- The cost is readability and test isolation only.

Overlap:
- **#3074** rewrites drain's spec path in drain.py, drain_work.py, drain_dispatch.py and drain_claims.py.
- Most of wait_for_worker's branching is `spec` (`spec_waiting_on`, `slices_working`, `claimed_slices`, the spec deadline, `unhosted_spec`), and the settled #3074 comment deletes "the spec functions in drain/drain_host.py".
- Splitting the loop now would be redone by #3074.

Recommendation: **defer; comment on #3074**. After #3074 lands, ask for: (a) the wait_for_worker split, (b) `resumable` returning the mixed tickets in place of `LAST_MIXED`, and (c) moving `open_pr`, `run_judge` and `resume` down a layer.
- `_PARENTS` and `_KEPT_SAID` are per-process caches and dedup sets. Moving them onto Ctx is optional.
- None of this is a 2-minute fix.

## Finding 11: blocker and parent rules, Python vs Rust; inverted common/ imports

Claims:
- Rust fails open on prose: **true**.
  - `## Blocked by\nTBD` → `Declared::Text("TBD")` → `bare_refs` → [] → unblocked (blockers.rs:147-151, ticket_body.rs:98).
  - An `owner/repo#42` in the body is dropped by `bare_refs` (`/` before `#`), even though the `open_blockers` docstring promises cross-repo blockers come back as `owner/name#<n>`. That promise holds only for native edges.
  - Python `section_blockers` returns `None` plus a reason, so the ticket is unresolved (body_grammar.py:213-224).
- Python ignores the body once any native dependency exists: **true**. frontier.py:260-279 returns early when `_native(issue)` is not None, and `_native` is not None whenever `total_blocked_by > 0`, even with every native blocker closed. Rust unions native-open plus body refs (blockers.rs:136-160).
- Parent grammars differ: **true but documented**. body_grammar.py:244-247 says mod.rs `body_parent` "states where its 'no number' answers differ".
- common/tracker_core.py:71 imports `frontier` upward via sys.path: **true** (guarded, inserts once).
- closing_ticket.py:195 `sys.path.insert` on every call: **true**. `seam_command` inserts with no `if not in` guard, so sys.path grows by one entry per call.
- "Unblocks deletion of holds.py / seat_box.py / clump_repo.py under #3074": **overstated**. The settled #3074 comment shrinks holds.py and seat_box.py and keeps `LoopError`. Nothing ties that to these cycles.

Costs found:
- **Rust fail-open:** in drain, the Python frontier picks first and already refuses a prose `Blocked by`. The gap opens only on a direct `/implement <n>`, where `implement-dispatch` is the only gate.
- **Python native-early-return:** drain can pick a ticket that has a closed native blocker and an open body blocker. Rust then refuses it, which costs a wasted claim attempt per drain pass. I did not search transcripts for an instance.

Overlap:
- **#3075's notes** already carry "Card 8: frontier.py classify PLR0915... helpers could become module functions" (notes, outside its acceptance).
- #3074 keeps frontier.py, body_grammar.py and closing_ticket.py, so nothing here gets deleted.

Recommendation: **narrow, queue one ticket**.
1. Rust: port `section_blockers` (refs / None / unreadable → `Refusal::answer`), keep a foreign `owner/repo#N` from the body as a foreign blocker, and share one JSON case table between `ticket_body.rs` tests and body_grammar tests. That makes this a real two-language seam.
2. Python: decide the native-plus-body rule. Either union, like Rust, or have Rust match Python. This is a domain choice for Chris, so the ticket has to state the rule.
3. Moving the Markdown grammar into common/markdown_grammar.py: **skip for now**. tracker_core's guarded lazy import works.
- **2-minute on-the-spot fix:** guard closing_ticket.py:195 with `if path not in sys.path` (same shape as tracker_core.py:70-72). It is code, so it goes through the code lane.

## Open call: implement/agy_wait.py

- Zero runtime callers: **true for code**. No module imports it. References on origin/main: flow/claude/OPERATIONS.md:136 (documented ad-hoc agy pane wait), flow/bin/job-run-checks.sh:98 (named in the poll-loop refusal message), job-run-checks.test.sh:50-61, and agy_wait_test.py.
- Never run for real: I found **no concrete invocation** in any `~/.claude/projects` or `~/.gemini/antigravity-cli` transcript. `rg 'job-run --name wait-X -- python3 ...agy_wait.py <name>'` returned nothing, only placeholder text.
- #2912 did not touch it. Its herdr dependency still exists for ad-hoc agy panes and the drain host.
- Slated for deletion: **no**.
  - Spec #3003 ships it (user story 13, live check at #3003 line 74).
  - The 2026-12-20 verification ruling 8, accepted, reads: "take #3075 item 2; decide deleting the file with #3003".
  - The agy re-review agreed to keep it for #3003. #3085 excludes it.
- The two defects the review names are **real**:
  - `run_wait` → `completion_outcome` → `open_pr_for_branch` has no freshness check, so a PR open before launch ends the wait as `idle_pr` the first time a job ends.
  - `wait_for_shell` with `deadline=None` swallows herdr's `TimeoutWaitError`, unregisters herdr and keeps watching only the shell, so a `done` or `blocked` reported after that is missed until the shell exits.
- Recommendation: **comment on #3003**. Record both defects as acceptance for its agy_wait work (or its live check). Leave #3075 item 2 as filed. If #3003's live check never runs agy_wait, delete it then, as ruling 8 says.
- No change now. Not a 2-minute fix.

## Ticket grouping

- **Ticket A (new bug, file now):** F2, repo-scoped drain run IDs plus the `subagent_clump` repo check plus merging the two clump readers. Cite the #1796 collision.
- **Ticket B (new):** F1 narrowed: `lane::run_file` typed reader that fails closed, `clump_holding` full scan, one cache-dir function, plus the run_files double-parse. Sequence it after or with #3083.
- **Ticket C (new):** F11 Rust `section_blockers` port, the native-plus-body rule (needs Chris's ruling) and a shared case table. The closing_ticket.py sys.path guard can ride here.
- **Comment on #3074:** F10, as a post-#3074 cleanup list.
- **Comment on #3003:** the agy_wait defects.
- A and B both touch run-file reading but share no code (Python drain vs Rust lane), so keep them separate tickets.

---

## Thermo review verification, part B (Findings 3-8)

Code read at origin/main 2735ca13 (exported with `git archive` to
`/tmp/claude-1000/s/099995639544/scratchpad/thermo-b/src`). Probes live in
`/tmp/claude-1000/s/099995639544/scratchpad/thermo-b/probe/`. Each one ran with `python3 -I` from `/tmp`.
Open issues: 34 were read (`gh issue list`). None of them covers Findings 3-8 directly. The overlaps are listed per finding.

## Finding 3: footgun_tokenize.py bugs and quote-blind git regexes

### 3a. `$'...'` ANSI-C escapes ignored (tokenize lines 105-110): TRUE, and worse than the review says
- Tokenizer probe (`probe/tok.py`): `echo $'it\'s'; pkill -f foo` gives the tokens `echo`, `$it\s; pkill -f foo`. The tokenizer reads the second command as a quoted word.
- End to end, `block-footguns.py` returns rc=0 on that command, while plain `pkill -f foo` is blocked.
- **Missing from the review:** the same quoting hides a git destroyer from `block-dangerous-git.sh`. `echo $'it\'s' && git reset --hard HEAD~1` gives **rc=0** (`probe/run_git.sh` on the exported tree). The controls `git reset --hard` and `echo $'a'; git reset --hard` both give rc=2. The bash-side quote reader (`quote_views`/`CMD_BARE`) misreads the same input, so `check_destroyers` and `check_git_flags` both miss it.
- The repo already knows about this. `block-dangerous-git.sh:141-143` `tokenizer_unsure()` says the tokenizer does not read `$'...'`. That fallback guards only `runs_cd` and `only_dry_cleans`, not the destroyer or flag checks. This is defect class 2: a stated fallback that is wired to only part of what it covers.
- Cost: one silent bypass of a hard-rule guard (history destroyers). Hitting it takes `$'..\'..'` before the destroyer in the same call: rare by accident, and nothing else stops it.
- Fix choices:
  - (i) Teach `tokenize` and `close_paren` ANSI-C quoting. This is about 10 lines and fixes all 9 Python readers.
  - (ii) Apply `tokenizer_unsure` to `check_destroyers` and `check_git_flags`, which then fall back to the raw-text grep. This over-blocks only commands that contain `$'`.
  - Both are small. (i) is the root fix. (ii) is the 2-minute stopgap. Recommend (i) plus a test per guard (pkill, git reset).
- **Recommend: take, as a bug, at high priority.**

### 3b. Double-quoted backticks reach `ticks` but not `nested` (lines 130-136): TRUE in the tokenizer, but no live bypass
- Probe: `echo "`pkill -f foo`"` gives `nested=[]`, `ticks=['pkill -f foo']`, and `full_match_kill` returns None. The review's "returns None" is accurate.
- End to end the command is **blocked** (rc=2). The last check in `block-footguns.py`, `backtick_bodies` at lines 231-241, refuses every backtick substitution, double-quoted ones included, on every Bash call. `hooks.json` also runs block-footguns under agy with `--fail-closed`. So no command with a backtick runs, whichever guard misses it.
- What it does cost: `git-guard-read.py:54-61` carries a `ticks` re-scan loop just to work around it. Fixing the tokenizer (append to `nested` too) would let that loop go.
- **Recommend: narrow.** Fold it into the 3a tokenizer ticket as cleanup, at no priority of its own.

### 3c. Line 143 overwrites the word `start` on `$(`/backtick: TRUE
- Probe (`probe/span.py`): `gh pr view -R$(echo o/r) 1` puts the span of `-R$x` at (15,24) = `'echo o/r)'`, where it should be (11,24). `bash -c x$(true)"git status"` gets a span that starts inside the substitution.
- Consumers: `git-guard-read.py:125` `blank_other_dash_r` and `footgun_records.py:57` (the `-c` script replacement). Both splice the wrong range, which only matters for a `-R`/`-c` word that holds a substitution. Rare.
- Fix: one line (a local `body_start`). **This is a 2-minute on-the-spot fix plus one test.** Take it in the 3a ticket.

### 3d. `check_force_push` and `check_push` are quote-blind and false-block quoted text: TRUE for check_force_push
- Probe: `git commit -m 'never git push --force here'` gives rc=2 "bare force-push". The double-quoted `-f` form gives rc=2 too. `git commit -m 'undo git reset --hard'` gives rc=0, so the destroyer check is quote-aware and the force-push check is not.
- `check_git_flags` (`git-guard-destroyers-lib.sh:323-343`, which calls `git-guard-read.py flags` and `destroys()`) already blocks a force push by tokenized words, `+refspec` and `--handed` scripts included. That makes `check_force_push` redundant apart from its false blocks. Before deleting it, a worker should run `git-guard-push.test.sh` and `git-guard-destroyers.test.sh` to confirm no case depends on it alone.
- `check_push` (the "cannot tell where to" refusal) is not in my scope for repro. It is the 329-block top reason in `docs/research/2026-12-20-hook-friction-30d.md`, and **it belongs to the hook-friction review under way.** Do not file it from here.
- `only_dry_cleans`/`drycleans`: the review wants them deleted. They exist for #2953 (`git clean -f --dry-run`). They stop being needed only if `check_destroyers` moves to tokenized words, which is a larger change than this finding. Defer.
- `.out-of-scope/unified-policy-engine.md` says to revisit if misfires remain after the hooks share the tokenizer. Deleting `check_force_push` in favour of the tokenized `check_git_flags` follows that note's direction. It is not the engine rewrite.
- **Recommend:** take the `check_force_push` deletion, and hand the false-block count to the hook-friction agent. The friction note does not count force-push false blocks.

### 3e. "Drops tokenize from radon F-44 to ~12": refactor taste. Splitting out the `_read_*` helpers is optional. Do it only if it falls out of the 3a fix.

Overlap: #2812 (footgun_shell launcher lists, parked until a launcher miss) is a different concern, and this finding does not trip its gate. Hook-friction note: 3d's `check_push` belongs there.

## Finding 4: unify agy launchers, delete "dead" bypass_reason

### 4a. Three Popen+killpg copies: TRUE
They are `agy_session.run` (`common/agy_session.py:255`, Popen at 297, killpg at 326), `agy_audit.audit` (`common/agy_audit.py:68`, lines 108/126) and `implement/gemini-usage-gate.py` `fetch_live` (lines 108/115/131). Merging them into `exec_agy` is refactor taste.

### 4b. Timeout checked before quota in `agy_audit.audit`: TRUE, a real bug, and already recorded in the repo
- `agy_audit.py:134-141`: `elapsed >= timeout` returns "reached the print timeout" before the quota check. Separately, an exit-0 run with `status: ERROR` JSON returns None. `audit()` never parses the JSON.
- The repo's own note records a live instance. `docs/research/agy-headless-cli-reference.md` § 9: comment-audit ran out of quota (`RESOURCE_EXHAUSTED`, `status: ERROR`) after 2991 s, and "the driver called it `reached the print timeout`, because `agy_audit.audit` compares the wall time before it looks for a quota refusal". The same misses appear in `docs/research/2026-12-14-fresh-eyes-2800-agy-unsandboxed-launch.md` item 6.
- Effect: `agy_half.Gate.note` (`all-audits/agy_half.py:99`) never trips, so a sweep keeps launching audits into an empty quota. Each one burns up to `PRINT_TIMEOUT_DEFAULT` = 3000 s. `agy_audit.ask` (used by `drain/drain_dispatch.py:219` since #3032) turns this into `Refused` and not `QuotaReached`, so drain does not stop cleanly on quota.
- No open issue covers it. Searches for "print timeout quota" and "bypass_reason" found only the closed #2732 and #2800.
- Narrow fix: in `audit()`, parse the last JSON object from `said` (`_json_objects` already exists) and return "agy quota reached" when its `error` matches `QUOTA`, before the elapsed check. Have exit-0 runs with a non-SUCCESS status return a reason. That is about 15 lines plus tests. The full `exec_agy` unification is not needed for it.
- **Recommend: take the narrow fix as its own bug ticket.** Queue it; it is not a 2-minute fix, because the `ask()` string parsing at lines 245-253 depends on the reason strings.

### 4c. "Dead post-#2800 `bypass_reason`": FALSE
- It is live. `all-audits/agy_half.py:79-82` passes it as `Backend.also_wrong`, and `all-audits/audit_run.py:331` `verdict()` calls it on every agy run.
- It is kept on purpose. The #2800 body, filed from Chris's conversation of 2026-12-14, says: "`bypass_reason` stays as it is: with no sandbox a `BypassSandbox` call means the launch went wrong."
- The multiline-log claim is overstated. A real log, `~/.cache/all-audits/run-20261214-200816/logs/agy/dependencies.log`, is one line of JSON that holds `conversation_id`. The test fixture matches it.
- What it does cost: any "not checked" branch (missing transcript, or `invoke_subagent` count above subagent records) fails an otherwise good run. No instance of that was found.
- **Recommend: skip the deletion. It goes against a recorded ruling.** `on_start` exists only to feed `bypass_reason`, so it stays too.
- The `denied_reason` multiline-JSON claim is overstated for the same reason (single-line output).

### 4d. Two temp dirs and the `` `agy` exited (\d+) `` regex re-parse (agy_half.ask, then agy_audit.ask): TRUE but taste
It is brittle string coupling. It shrinks naturally if 4b makes `audit()` return a structured result. Fold it into 4b only if that is cheap.

### 4e. `agy_transcript.verify` E-31 and `isinstance(calls, list)`: taste or minor
`tool_calls` (lines 14-33) assumes `tool_calls` is a list. Defer.

Overlaps: #3003 (agy worker backend) **builds on** `agy_session`/`agy_audit` (line 51 of its body: headless judges run through `agy_session.launch_env` and `audit_settings`, and stop on `QuotaReached`). It deletes no launcher. #3085 item 10 deletes `scheduled.py`/`quota_gate` in all-audits, but `agy_half` and `agy_audit.audit` stay. So 4b is worth fixing now: #3003's "stop the drain cleanly on QuotaReached" depends on it. Consider commenting on #3003 that the quota-stop requirement needs 4b first.

## Finding 5: lane runner GIT_* scrub, git_origin, worktree-removal fallthrough

### 5a. `runner.rs` strips no `GIT_*` variables: TRUE, but the impact is overstated
- `command_in` (`flow/lane/src/runner.rs:37-44`) does no `env_remove`. `quiet_stdout`/`quiet_ok` build their own `Command`, so they need the same fix. Python has the scrub: `common/shellcmd.py:23-39` `GIT_REDIRECT_VARS`/`scrubbed_env` (#625).
- #625 was about `all-audits/driver.py`, not Rust. "Restores #625" is a loose attribution.
- Exposure: only when `implement-dispatch`/`merge-cleanup` runs with `GIT_DIR` set, that is, from inside a git hook. I found no git hook that runs them, and no incident. The lane tests already work around it (`tests/support/cleanup.rs:128`, `reap_replan.rs`).
- **Recommend: take as a small consistency fix.** Put the scrub in one helper and use it in `command_in`, `quiet_*` and `bounded`. Low priority. Queue it.

### 5b. `slug_of_url` returns a non-GitHub URL as given, and the test name contradicts its assertion: TRUE
- `git_origin.rs:16-31` documents "a URL that is not on github.com is returned as given". The test at line 160, `origin_slug_is_none_for_a_non_github_remote`, asserts `Some("/some/where/notgithub")`, which is defect class 3 by name.
- Cost: `merge-cleanup` passes the path to `gh --repo` and dies "could not read PR" (`main.rs:229-235`). That is a loud failure with no damage, and every repo of Chris's is on GitHub.
- **Recommend: narrow.** Make it return None (callers already handle None: "no origin remote"), rename the test, and drop `implement_dispatch/claim.rs:valid_slug` only if nothing else needs it. Otherwise just rename the test, which takes 2 minutes. Same ticket as 5a/5c.

### 5c. A failed `git worktree remove --force` falls through (`merge_cleanup/branch.rs:172`): TRUE, but overstated
- There is no `else { return false }`, so prune and step 4 run anyway.
- The review says it falls through into "branch deletion, remote deletion, and claim clearing". In practice the still-registered worktree holds `b`, so `git branch -d` refuses ("used by worktree", as the comment at line 103 says). `delete_local` then returns false before the remote delete and the claim clear. It does first write a harmless `refs/deleted/<b>@<sha>` record.
- That protection depends on git's refusal. If the removal half-succeeded and the registration went, the run continues.
- Fix: about 3 lines plus a test (failpoint style, as in `MERGE_CLEANUP_AFTER_GUARDS`). **Recommend: take, as a small bug.** Queue it with 5a/5b as one "lane hardening" ticket.
- The `CleanupOutcome` enum and the "unbounded network calls" bullet are refactor taste. Skip them unless the ticket wants them.

Overlaps: #3003 changes `merge_cleanup/branch.rs` (agy `subagent-*` branch, already partly landed at lines 83-127) and #1472 (reflog expiry). Neither covers these lines. A worker on 5c should rebase onto #3003 work if it is in flight.

## Finding 6: flow/agy/hooks/ fail-open and queue drain

### 6a. Exit 0 with unparseable stdout reads as allow under `--fail-closed`: TRUE
- Probe (`probe/adapter.py`): a script that exits 0 and prints the truncated `{"systemMessage": "guard did not ru` makes `_run_pre(..., fail_closed=True)` return `{'decision': 'allow'}`. `_claude_answer` (`claude_hook_adapter.py:118-123`) returns `{}`.
- Claude Code does the same for non-JSON stdout, so this matches the harness. But agy runs `block-dangerous-git.sh` and `block-footguns.sh` with `--fail-closed` on purpose, and a guard's "did not run" signal is a JSON systemMessage on exit 0 (line 240). That is defect class 1. A real truncation needs the guard to die mid-print with exit 0, so it is unlikely.
- Fix: under `fail_closed`, deny when stdout is non-empty and not a JSON object. That is about 4 lines plus a test. Check first that neither fail-closed guard prints non-JSON to stdout on success; block-footguns prints only JSON. **Recommend: take. It is a 2-minute fix plus a test.**

### 6b. `_native_rule` does not check that `ask`/`deny` are lists, and matches by substring: TRUE but low cost
- A string `ask` is iterated character by character and matches nothing, so the rewrite goes ahead. But agy itself would not accept such a settings file. `agy_audit.user_permissions` (`common/agy_audit.py:32-45`) already validates list-ness, which makes this an inconsistency.
- Substring matching can only over-match, which skips the `job-run` wrap: the safe direction.
- **Recommend: narrow.** Reuse the list check (about 2 lines) in the same ticket as 6a. The substring part is taste. Skip it.

### 6c. `context_queue.drain` unlinks before parsing, so one bad line drops every note: TRUE
- Probe: notes "note one", "{bad", "note two" give `drain: []` and leave the queue dir empty. Both good notes are lost.
- Writers append `json.dumps(text)` lines, so corruption needs a torn concurrent append. The fixed `.draining` name only collides if two drains overlap, and there is one PreInvocation per model call.
- Cost: lost teaching or context notes, not a safety failure.
- Fix: parse per line, keep the good ones, and use a unique `.draining` suffix. About 6 lines. **Recommend: take in the 6a ticket. It is a 2-minute fix.**

Overlaps: none open. The hook-friction note counts Claude Code transcripts only, not agy adapter behaviour, so this does not belong there.

## Finding 7: pr_settle.classify / failed_run_ids and superseded checks

### 7a. `failed_run_ids` filter lacks `not superseded(...)`: TRUE, reproduced
- Probe (`probe/settle.py`): the rollup is `tests` CANCELLED at 10:00 (run 100), `tests` SUCCESS at 10:05 (run 101) and `lint` FAILURE (run 102). `classify` gives `([], ['lint'])` and `failed_run_ids` gives **`[]`**. The answer should be `[102]`.
- The only caller is `pr_settle.py:428`. Its `FailedCheckError` feeds `drain/drain_merge.py:61` `rerun_failed_checks`. With `[]`, drain's one CI re-run is skipped and a flaky red goes to Chris.
- Superseded cancelled checks happen often enough that #2376 added `superseded()`.
- Fix choices: add `and not superseded(c, rollup)` to the filter at line 290 (1 line), or the review's `classify_checks` returning check dicts (about 20 lines), which removes the duplicated predicate class for good.
- **Recommend: take the `classify_checks` form.** It is small and prevents the drift, which is the actual defect. Queue it. The 1-line stopgap is a 2-minute fix if wanted now. Add the probe's rollup as the test.

### 7b. `settle` E-35, `merge` with 12 args, five `GhTracker` instances in `main()`: refactor taste. Skip, or defer to a later `pr_settle` change.

Overlaps: none open. #3072 (drain fixes a DIRTY PR) touches drain_merge but not this.

## Finding 8: job-run exit records, admission races, witness-cap.sh

### 8a. Non-atomic exit record: TRUE, with a tiny window
- `job-run:333-334` writes `> exit` then `>> exit` (note). `job-run-admit.sh:257` writes it in one step but not atomically.
- `verdict()` (`job-run-status.sh:27-37`) tests `-e exit` while the wrapper is still alive. A torn read prints `finished <n> rc= cause=` and returns 0. That is defect class 1 in shape (an absent rc reads as a finish).
- The window is microseconds per run, polled every `WAIT_INTERVAL`, and no incident is recorded.
- Fix: write `exit.new`, then `mv`, in both places. About 4 lines. **Recommend: take. It is a 2-minute fix and the test is a static or ordering check.**

### 8b. `admit_measure` reads `$d/parent` and `$d/memory` outside the lock: TRUE but unlikely
- `job-run-admit.sh:172-174,138-140`. `prune` (lines 51-66) deletes only dead runs untouched for 14 days, so it cannot race. The only fast deleter is `witness-cap.sh:54` (`rm -rf` right after its own run ends).
- A sibling would have to see the run live and then lose the dir within milliseconds. If it does, `waived[]` gets a "bad array subscript" (`set -uo pipefail`, no `-e`, so not fatal), or `unclaimed` dies and aborts the sibling launch.
- Fix: `cat ... 2>/dev/null` guards (2 lines). **Recommend: take it with 8a as cheap hardening.**

### 8c. `witness-cap.sh` starts `started_at` before `--await-memory`: TRUE
- Line 31 sets it before the job-run launch at line 32. A memory wait W inflates the elapsed time, so a suite that exits 124/137 on its own after W+t >= limit reads as `timed_out`.
- That needs a memory wait and a self-inflicted 124/137, so it is rare. Fixing it needs the admission time from job-run (for example the `pid` file mtime, which is written at admission). Medium effort.
- **Recommend: narrow.** Use the mtime of `$job_dir/$name/pid` in place of `started_at`. Queue it.

### 8d. `witness-cap.sh` greps `note=` prose (line 52) and deletes job-run's directory itself (line 54): TRUE, and it is coupling to private layout
- A `cause=unattributed` field and a `job-run --remove` would make that contract public. This is taste with a real drift risk: rewording the note silently turns `unattributed` into a red. That is defect class 1.
- **Recommend: take only the structured `cause`/flag** (for example `unattributed=1` in the exit record). `--remove` pairs naturally with #3087 (`job-run --list`, which adds a read-only listing). **Comment on #3087** that a `--remove <name>` sibling would replace `witness-cap.sh`'s `rm -rf`. Do not widen #3087's own acceptance.

### 8e. The EXIT trap is armed late, leaving an orphan gap between `mkfifo` and the trap: plausible but unverified
- `trap ... EXIT` is set at `job-run` around line 354, after the pid write around line 240.
- A kill in that window leaves a pid with no exit record. `verdict()` then reports it dead or killed, which is accurate. Leftover fifo or slice is possible.
- Low. Defer.

Overlaps: #3087 (job-run --list): comment there for 8d. #2895 (session-start notice versus job-run waits) is unrelated. `.out-of-scope/python-package-and-runner-ports.md` keeps job-run in Bash, and nothing here asks to port it.

## Ticket grouping

1. **Guard bypass via `$'...'` plus tokenizer fixes** (3a, 3b, 3c, 3d's `check_force_push` deletion). Bug, high priority, one ticket in `flow/claude/hooks/`. Hand the `check_push` friction to the hook-friction agent.
2. **agy audit quota misread** (4b, plus 4d if cheap). Bug, its own ticket. Comment on #3003 that its QuotaReached stop depends on it. Skip 4c (ruled in #2800).
3. **pr_settle superseded re-run** (7a). Bug, its own small ticket.
4. **agy adapter fail-closed and queue drain** (6a, 6b list check, 6c). One small ticket.
5. **lane hardening** (5a, 5b, 5c). One small ticket.
6. **job-run record hardening** (8a, 8b, 8c, 8d's structured cause). One small ticket, plus a comment on #3087 for `--remove`.

2-minute on-the-spot candidates: 3c (span), 7a one-line stopgap, 6a, 6c, 8a, the 5b test rename. Everything else is queued.

Refactor taste, recommend skip or defer: 3e (radon), 4a (`exec_agy` unification), 4e, 5's `CleanupOutcome` and network-bounds bullet, 6b substring, 7b (tracker args), 8e.

---

## Thermo review verification, part C: Findings 9, 12, 13, 14, 15

Code read at origin/main `2735ca13`. Review source: `.scratch/thermo-nuclear-code-quality-review-20261220-131130/build_report.py` (card numbers are the `finding_card(N, ...)` first argument). Probes are under `/tmp/claude-1000/s/099995639544/scratchpad/thermo-c/`.

Bottom line: every finding has one real bug or a measured cost at its core, and in each case a fix of 1 to 5 lines covers it. The proposed refactors (SweepSpec, board_github.py, ProgressSummary, typed runner column, the handler split) are taste. The two exceptions are the board_sources.py split, which the standing ratchet already owns, and the fake_agy.py `main()` split, which #3003 will reshape.

---

## Finding 9: all-audits/index.py `collect`

| Claim | Verdict | Evidence |
|---|---|---|
| `collect` has 17 arguments, mixes ingest with render | true | `all-audits/index.py:216-234`: 17 parameters. Callers: `sweep.py:359`, `sweep.py:405`, `multi.py:186` (load). Tests: `index_test.py`, `audit_run_test.py`, `agy_half_test.py`, `sweep_record_ignore_test.py` ×2. |
| `load_mode` calls `RunDir.create(stored)` on an immutable stored sweep | overstated | `multi.py:180`. `RunDir.create` (`sweep.py:55-87`) creates `logs/`, `manifests/` inside the stored sweep, prunes old `run-*` dirs in the cache base, and sets `os.environ["TMPDIR"]` to the stored sweep. `load` exists to rewrite the stored `index.html` (docstring `multi.py:154`), so writing there is intended. No code or doc calls a stored sweep immutable. Real but small side effects: two empty folders, and a run-prune pass on `load`. |
| Claude synthesis ignores the exit code | true | `index.py:345-349`: `_run` is `procs.run` (`check=False`); `result.stdout.strip()` is used whatever `returncode` is. A failed `claude` with empty stdout gives no synthesis and no "No synthesis" note (only the agy branch sets `no_synthesis`, `:341-343`). A failed `claude` that prints its error on stdout writes the error text as the synthesis into `synthesis.md` and the audit record. |
| `stored_sweeps.write_json` is non-atomic; a truncated `audit-record.json` blocks `multi` even with `--force` | true; "permanently" overstated | `stored_sweeps.py:315-317` is a plain `open("w")` + `json.dump`. `records.save_record` (`records.py:76-83`) is write-then-rename. A torn record makes `stored_records` yield `rec=None` (`:129-134`), then `earlier_record` returns `(None, why)` (`:165-169`), and `_multi_one` returns `refused` at `multi.py:70-72`, before the `force` check at `:73`. It stays refused until someone fixes or deletes the named file by hand; the refusal names the path. `prune_closed_sweeps` also keeps it forever (`:261-266`). `write_json` callers: `stored_sweeps.py:198,349,363`, `sweep.py:197`, `sweep_record.py:289`, `sweep_numbers.py:347`, `scheduled.py:168` (deleted by #3085 item 10). |
| `agy` mutates in place across four files; five options drill through six functions | true as description, taste as a problem | `multi_mode` → `_multi_one` → `_sweep_origin_default` carry `only, short, force, second_opinion, backend` one by one (`multi.py:38-95`). No bug is attached. |

Costs today: no failure observed; the torn write needs a crash mid-`json.dump` of a small file. The silent-synthesis case costs a lede that is missing or wrong in a filed audit record, with nothing saying so.

Overlaps: #3085 item 10 deletes `scheduled.py`, one `write_json` caller. No open ticket touches `index.py`, `stored_sweeps.write_json` or the synthesis exit code. No ruling in `.audit-ignore.md`, `.out-of-scope/` or the 2026-12-20 verification doc covers them.

Recommendation:
- 9a, atomic `write_json`: **take, narrow.** Make `stored_sweeps.write_json` write `path + ".tmp"` then `Path.replace`, or call `records.save_record`. About 3 lines, every caller fixed at once. This is code, so it goes in the code lane; it is under 2 minutes for a worker.
- 9b, check the claude exit code in the synthesis pass: **take, narrow.** `if result.returncode: no_synthesis = f"No synthesis: claude exited {rc}"`, mirroring the agy branch. About 4 lines plus one test.
- 9c, `load_mode` side effects: **skip.** The rewrite is the purpose of `load`; the empty folders cost nothing.
- 9d, split `collect` into `ingest_sweep`/`render_index`, `SweepSpec`, `StoreTarget`: **defer / skip.** Taste; it fixes no bug that 9a and 9b leave. Second pass: the only measurable costs are the 17-argument signature and its four test callers; nothing fails.
- Ticket: 9a and 9b together in one small all-audits ticket.

---

## Finding 12: drain-board/board_sources.py

| Claim | Verdict | Evidence |
|---|---|---|
| 20,837 bytes, over the 20 KB cap | true, and already tracked | `wc -c` = 20837. `tests/file-size-exceptions.txt` lists it as a bare (owed) line, second after `drain-board/board_api_test.py`. The standing ratchet ticket handles one owed file at a time: #3077 ("Ratchet: drain-board/board_api_test.py") is open now, and `docs/agents/ratchet.md` refiles it for the next owed file, which is `board_sources.py`. `.out-of-scope/delete-file-size-ratchet.md` keeps the cap. `board_state.py` is 19,225 bytes, 4% under the cap, so a split must not push code into it. |
| `fetch_counts` never acquires `GH_SLOTS` | true; "four concurrent gh past the two-process cap" is one reading of an ambiguous comment | `board_sources.py:204-230`: no `GH_SLOTS`. `GH_SLOTS` is acquired only in `fetch_ticket` (`:384`). Counts run on their own pool, `ThreadPoolExecutor(max_workers=GH_AT_A_TIME)` (`:320`), so counts are capped at 2 by pool size. Tickets are capped at 2 by `GH_SLOTS`: the prefetch pool has 1 worker (`:437`), and hovers call `fetch_ticket` from `ThreadingHTTPServer` handler threads (`board_server.py:17,277`). Peak is 4 `gh` processes. The comment at `:24` says "ticket views share the cap", and the `TicketCache` docstring (`:430`) says prefetch runs one at a time "so a hover ... always finds a free slot". Together they read as two caps of 2 by design. `GH_AT_A_TIME`'s comment says 8 broke 256M in the prototype; the board now runs under `--memory 512M` (`drain-board/SKILL.md:18`). |
| `STATUS_POOL` leaks at import | overstated | `:102` is a module-level `ThreadPoolExecutor(8)` for a long-lived server. Threads start lazily and `concurrent.futures` joins them at exit. |
| `SLUGS` has no lock | true, harmless | `:534-548`. A race makes two threads both ask git and store the same value. One extra `git` call. |
| Five copies of atomic JSON writes across four files | true | `board_sources.py:357-359`, `board_dismissed.py:47-49`, `board_merges.py:52-54`, `board_queue.py:67-69` and `:116-118`. 3 lines each. |
| `board_state.py` scans progress up to 8 times per snapshot | true, and the cost is nil | `board_state.py:290` (`outcomes`), `:282` (`failed`), `:305` (reversed), `:329` (`progress_wait` → `no_step_wait` → `outcomes`), `:333` (`done_bundles`), `:378,393` (`card`). Measured: the 18 live `drain-*/progress` files hold at most 51 lines, so 8 passes over 51 lines is microseconds per snapshot. |

Costs: no failure seen. Two `gh` processes more than the comment's reading allows, under a 512M cap that the 2-at-a-time prototype limit was set against at 256M (not measured at 4).

Second pass on GH_SLOTS: the proposed fix (`with GH_SLOTS:` in `fetch_counts`) has a cost. Two slow count refreshes (60 s timeout each) would then make a hover wait, which breaks the "a hover always finds a free slot" promise. A cheaper fix: correct the `:24` comment to say what is enforced ("ticket views: 2 at a time; counts: 2 at a time on their own pool; at most 4 gh"). Or, if 4 is too many, measure the board's peak RSS with 4 `gh` before choosing.

Recommendation:
- 12a, split under 20 KB: **skip as a separate ticket.** The ratchet files it next after #3077. Optionally comment on #3077 so the next ratchet ticket can use the review's seam (a GitHub reader module owning `fetch_counts`, `fetch_ticket`, `GH_SLOTS`, about 7 KB).
- 12b, GH_SLOTS: **narrow.** Fix the comment on the spot (under 2 minutes, a comment-only line, still code-lane because it is a `.py` file). Enforcing a shared cap is a design choice for Chris: hover latency against memory.
- 12c, one `write_json_atomic` helper: **fold into the 12a ratchet split** if the split creates a shared module; otherwise skip (3-line copies).
- 12d, STATUS_POOL, SLUGS lock, 8x progress scan: **skip.** The cost is measured as nil.

---

## Finding 13: multi-axis-code-review/ledger_escapes.py

| Claim | Verdict | Evidence |
|---|---|---|
| Fix blaming nests inside the reviewed-ticket loop | true | `ledger_escapes.py:152-173`: for each landed ticket, `git log landing..default`; for each fix in the window, `_old_ranges(fix)`, then `_origins` per file span. Neither is cached. |
| 609 reviewed, 588 landed, 3,365 `_old_ranges` calls for 50 unique fixes | true (the ledger has grown by one) | Probe `probe_escapes.py` (stubs `_old_ranges` to `{}` and counts; `--no-fetch`; run under `job-run --name thermo-ledger --timeout 600 --memory 1G`): `reviewed=610 landed=589`, `git calls (logs only)=1199`, `old_ranges calls=3371 unique fixes=50`, `wall=58.8s`. So 67× repeated work. Each real `_old_ranges` call starts 1 + 3 per file + 1 blame per span `git` processes, so "over 125,000" is plausible. Not measured, because the full run is the expensive thing. |
| Unguarded negative window at line 163 | true, minor | `int(ts) - landed_at > days*86400` lets through a descendant whose committer time is earlier than the landing's, and `days` comes out negative. It only happens with clock skew or a preserved committer date. |

Costs: `docs/agents/friction-log.md:189,213,214,280` record four runs: over 120 s twice, a run stopped after 8 minutes (sudokupad-scripts), and the crashes later fixed by #1979. Today the command runs only while an ablation is `running` (`implement-spec/references/finish.md:181-187`). Both ablations in `docs/agents/ablations.md` are `ended`, so the current cost is zero until one starts. The 2026-12-03 entry was a controller running it when no ablation needed it.

Second pass: a narrower fix captures most of the gain. Put `@functools.cache` on `_old_ranges(repo_dir, fix)` and `_origins(repo_dir, fix, path, first, last)`; their arguments are hashable. That cuts the 3,371 calls to 50 and dedupes the blames, in about 3 lines, with no change in behaviour. The 1,199 log calls (59 s) remain. Removing them needs the review's one-`git log` inversion, which is the larger rewrite.

Overlaps: none open. #3085 item 3 deletes the Gemini ledger code (`ledger_gemini*`, `tally_review_axes*`) but not `ledger_escapes.py`. `.audit-ignore.md` keeps `review_ledger.py` in one file, which does not bear on this.

Recommendation: **take, narrow.** Add the memo plus a `max(0, ...)` or skip for a negative window. That is under 5 lines; a test can count `git` calls with a fake. Queue it as a small ticket in the code lane. **Defer** the full inversion until an ablation is running again and the 59 s of log calls matters.

---

## Finding 14: tests/all.sh preflight

| Claim | Verdict | Evidence |
|---|---|---|
| Cargo preflight is dead since #1950 | true | `tests/all.sh:81` emits `bash tests/lane-cargo.sh <toml> -- cargo test ...`; `:298` greps `cut -f2` for `^cargo test `. Probe: the real line piped through that grep prints `NOMATCH`. Dead since `4f460094` (2026-11-17, #1950). |
| A missing cargo "skips preflight silently" (the class-1 callout) | overstated | With cargo off PATH, `bash tests/lane-cargo.sh flow/lane/Cargo.toml -- cargo --version` gives `tests/lane-cargo.sh: line 45: cargo: command not found`, `rc=127`. The Cargo suite FAILs loudly. Only the friendly early message is lost; nothing passes. |
| Line 379 checks all `suites`, not `$selection` | true | `:379`: `suites \| cut -f2 \| grep -q '^claude plugin test '` against every tracked mod. A narrowed run that touches no mod still exits 1 if `claude` is absent. Introduced with `97807bf5` (#1380); the cargo and uv checks at `:298,305` use `$selection`. It bites only on a host with no `claude`, which no current runner is shown to be. |
| node preflight missing | true, low cost | `tests/lane-node.sh:10` `exec node --test`; a missing node FAILs each `.test.mjs` with 127. |

Overlaps: `.audit-ignore.md:36` rejects moving selection into Python with an edge table, which this does not touch. `.out-of-scope/python-package-and-runner-ports.md` keeps `all.sh` in Bash. `tests/all.sh` is kept whole under the cap (#2841). There is no open ticket; #3085 item 7 only edits a comment that names `replay_selection.py`.

Second pass: the typed runner column fixes the class for future wrappers. It changes `suites()`'s output format, which `tests/suite-edges.py --select` and the gate fixtures that copy `all.sh` read, so it is a wider change. The narrow fix is two edits: `:298` grep `-- cargo test ` (or `lane-cargo.sh`), and `:379` read `$selection` in place of `suites`.

Recommendation: **take, narrow.** Make the two one-line edits, plus a test that a cargo-less PATH gets the named message (`tests/all.sh` has gate fixtures). Under 2 minutes to write, code lane. **Skip** the runner-tag column; the wrapper failure mode is already loud (rc 127).

---

## Finding 15: implement/fake_agy.py

| Claim | Verdict | Evidence |
|---|---|---|
| Ten unused modes | true | `fake_agy.py:32-62` defines 29. Grepping every file that installs the stub (`install_agy` callers: `drain/drain_sandbox.py`, `fresh-eyes/fresh_eyes_support.py`, `flow/ccstatusline-table/*`, `implement/gemini_usage_gate*_test.py`, `multi-axis-code-review/review_launch_cli_test.py`, `tests/lane_sweep_e2e_test.py`, `tests/statusline_sweep_e2e_test.py`) and every `FAKE_MODE` assignment gives 19 used modes. The unused ten are `error`, `empty`, `nostructured`, `slow`, `nosentinel`, `read-inside`, `read-outside`, `read-nopath`, `write`, `commit`. `FAKE_PR_REPO` and `FAKE_REVIEW` have no reader outside the stub. `--json-schema` has no live caller passing it (only a docstring at `common/agy_session.py:265`). |
| `MODES` never checked; a typo runs as `ok` | true | `:143` `mode = os.environ.get("FAKE_MODE", "ok")`; `MODES` is used only as documentation. A test with a misspelled mode would pass against `ok` behaviour: defect class 3, a test passing for the wrong reason. |
| `main` F-51 | not re-measured | `main` spans `:129-300` of a 304-line, 12,221-byte file. |

Overlaps: open spec #3003 (agy worker backend) says to "extend the existing `implement/fake_agy.py` (the one stub `agy` every test installs) rather than adding a second stub". So the file stays and will grow. The unused `write` mode ("writes, commits and moves branches in its cwd") is the shape an agy worker test may want, so deleting it may be reverted. #3075 and #3085 do not touch `fake_agy.py`. The verification doc's ruling 8 keeps `agy_wait.py` pending #3003, a separate file.

Recommendation:
- 15a, fail loud on an unknown `FAKE_MODE`: **take on the spot.** It is 2 lines after `:143`: `if mode not in MODES: sys.exit(f"fake_agy: unknown FAKE_MODE={mode!r}")`. A `bash tests/all.sh --changed` run confirms no test uses an undefined mode. Code lane.
- 15b, delete the unused modes: **narrow.** Delete the nine that no planned test needs (`error`, `empty`, `nostructured`, `slow`, `nosentinel`, `read-inside`, `read-outside`, `read-nopath`, `commit` with `FAKE_PR_REPO`, and `--json-schema`/`FAKE_REVIEW` once confirmed dead). For `write`, comment on #3003 and let its slice keep or delete it.
- 15c, split `main` into three handlers: **defer to #3003.** Its slice will edit `main` anyway; doing the split now forces a rebase on that work for taste alone.

---

## Grouping

- **Ticket A (all-audits, small):** 9a atomic `write_json` + 9b synthesis exit code.
- **Ticket B (test harness, small):** 14 cargo grep + `:379` `$selection`, together with 15a fail-loud `FAKE_MODE` and 15b's dead-mode trim. All are "the harness answers wrongly or less clearly" fixes; they could also be two tickets.
- **Ticket C (review ledger, small):** 13 memo + negative-window guard.
- **No ticket:** 12a (the ratchet owns it; optional comment on #3077), 12d, 9c, 9d, 14's runner column.
- **Comment on #3003:** 15c split and the `write` mode's fate.
- **Chris's call:** 12b, whether `gh` count reads share the ticket-view cap (hover latency against memory). Default: fix the comment only.

## Ruled 2026-12-20 by Chris, after agy's re-review

agy's re-review: `docs/research/2026-12-20-agy-thermo-rereview.md` (A 10/10 agree; B 10 agree, 6 disagree; all six disagreements accepted after spot checks against `b97f11c0`). Approved in one pass:

- Tickets: (1) F2 repo-scoped drain run IDs with a repo-checked legacy read fallback, the repo check in `subagent_clump`, and one bundle anchor in `drain_dispatch.py`; (2) F3 `$'...'` in `footgun_tokenize.py` and `QUOTE_VIEW_AWK`, the word-span fix, double-quoted backticks into `nested`, delete `check_force_push` and update the pinned `$SCAN` count, absorbing #3091 R5; (3) F7 `classify_checks`; (4) agy hardening, F4 quota-before-timeout including `agy_audit.py`'s exact-string check, plus F6 with the 6b list check; (5) lane hardening (Rust); (6) `job-run` hardening (Bash) with `witness-cap.sh`'s `unattributed` field and `started_at` inside `$root/covering`; (7) all-audits `write_json` and `returncode`; (8) quick fixes (F13 cache and window guard, F14, F15 unknown mode plus all 10 dead modes trimmed, `closing_ticket.py` path guard, `run_store` single parse keeping `checked_run_id`); (9) F1 narrowed, blocked by #3083; (10) F11, union of native and body blockers, with a cross-repo `owner/repo#N` in the body read as unresolved in both languages.
- F12's `GH_SLOTS` comment moves into the ratchet's `board_sources.py` split, filed after #3077; no hand-filed split.
- Comments: #3091 (R5 moved; blocked by ticket 2), #3074 (F10 cleanup list), #3003 (two `agy_wait.py` defects), #3087 (`--remove`).
- Skipped: `exec_agy` unification, `bypass_reason` deletion, F7 tracker arguments, `collect` split, F12 split by hand, `GH_SLOTS` sharing, single progress scan, runner-tag column, `main()` split, F1 shared fixture table. Deferred: F10, F13 full rewrite.
