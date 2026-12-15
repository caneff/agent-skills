# Deletion inventory: what serial drain-driven slices and every-worker-a-subagent make dead (#2897)

Date: 2026-12-15. Ticket: #2897, child of map #2356. Branch `research/deletion-inventory-2897`, read at `origin/main` 2b5e7659 (ADR 0010 as amended by #2862). Every line count below is `wc -l` on that tree, run by script (`wc` per file; a range is `end - start + 1`, read off the file with `sed -n`). Nothing here was run: no test was executed, no code deleted.

## The design this is judged against

- **ADR 0010 (as of 2b5e7659) and #2862's resolution.** `drain` drives a spec's slices itself, one at a time. Each slice is an ordinary `drain` bundle: `implement-dispatch`, wait for the PR, gate, merge into `spec-<n>`, `merge-cleanup`. No controller judgment becomes a headless judge. The finish (closing check, spec-level review, fix rounds, integration PR) is one last ordinary worker that runs `implement-spec/references/finish.md` as its brief. A worker's question or escalation goes through drain's stuck-ticket path (`drain/CONTRACT.md`) to Chris. Exploration and contradiction checks become each slice worker's own questions. A code check of the PR body fields replaces judging a "PR up". Running slices in parallel is out of scope (#2864).
- **#2583, as in its ticket.** Every worker is a background subagent of the session that started it. There is no pane per worker. The deletion list in #2583 is `resolve-controller`, `controller-adopt`, `controller-restore`, pane mode in `implement-dispatch`, `herdr.rs` and `sessions.rs` where nothing else reads them, the four `worker-*` hooks and `worker-alert-lib.sh`, their tests, the SessionStart notices and the prose that teaches them.
- **Parallel-only code.** The coordinator's rule: code that exists only for parallel slices (slot and box logic in `loop.py`, holds on files in flight, overlap and base-moved notices, clump parallelism) is dead or shrinks, unless drain's serial path or a plain ticket still uses it. Each parallel-only claim below names its importers, so the "unless" is checked.

"Dead" means nothing in the tree outside other dead code calls it once both efforts land. "Shrinks" means a named part goes. "Stays" says why. New code both efforts owe (a `SubagentStop` hook, drain's slice loop, the PR-body field check, the run-file registration of plain workers, the run-file cap count) is not subtracted here, so the totals are gross, not net.

## Totals

| Bucket | Files | Lines |
|---|---:|---:|
| Dead (firm) | 68 | **14,110** |
| Dead, lower confidence (exploration pass dropped) | 5 | 743 |
| Shrinks: removable part measured by line range | 73 files | **2,441** |
| Shrinks: file lines in rows whose removable part I did not measure | | 9,091 |
| Shrinks: total file lines of every shrinking file | 73 | 16,226 |
| Stays (listed below) | | 38,645 |

- **Dead + shrinks, firm and measured:** 14,110 + 2,441 = **16,551** lines. With the lower-confidence group: 17,294. The unmeasured shrink rows would add to this; they are file totals, not removals, and are not summed in.
- Split of the firm dead total: pane and controller-addressing layer (#2583) 8,394; parallel-only machinery (ADR 0010, serial) 5,716.
- Against the baseline in the ticket (about 106k lines of orchestration), the firm dead is about 13.3%.

### The five largest dead files

1. `implement-spec/loop_dispatch_test.py`, 524 lines
2. `implement-spec/dispatch_view_test.py`, 499 lines
3. `implement-spec/loop_test.py`, 478 lines
4. `implement-spec/holds_test.py`, 469 lines
5. `implement-spec/loop_run_file_test.py`, 411 lines

By group, the largest dead items are the parallel-slice machinery in `implement-spec/` (5,716 lines: `loop.py`, `dispatch_view.py`, `holds`/`closure`/`seat_box` tests, `references/loop.md`), the #2583 Rust pane layer (4,077) and the worker hooks (2,837).

## Dead (firm)

### A. Rust: the pane and controller-addressing layer (#2583)

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `flow/lane/src/bin/resolve_controller.rs` | 127 | #2583 list. Callers: its `[[bin]]`, the worker send step in `implement/SKILL.md` § Control, the `worker-send-*` hooks. |
| `flow/lane/src/bin/controller_adopt.rs` | 114 | #2583 list. Callers: `Cargo.toml`, `flow/lane-install.sh`, `GLOSSARY.md` prose. |
| `flow/lane/src/bin/controller_restore.rs` | 117 | #2583 list. Caller: the SessionStart entry in `flow/claude/settings.json` (lines 322-331). |
| `flow/lane/tests/resolve_controller.rs` | 274 | tests of the above |
| `flow/lane/tests/controller_adopt.rs` | 404 | tests of the above |
| `flow/lane/tests/controller_restore.rs` | 304 | tests of the above |
| `flow/lane/src/restore.rs` | 351 | `restore::` is read only by `controller_restore.rs` (rg: `lane::restore`, `restore::`). |
| `flow/lane/src/workers.rs` | 350 | The `<pid>.workers.jsonl` record. Readers: the three dead bins. Writer: `run/report.rs` (shrinks). Remover: `merge_cleanup/branch.rs` lines 91, 160 (shrinks). #2583 replaces it with the run file. |
| `flow/lane/src/workers/adoption.rs` | 361 | Used only by `controller_adopt.rs` and `controller_restore.rs`. |
| `flow/lane/src/workers/sidecar.rs` | 233 | The sidecar file the record lives in. |
| `flow/lane/src/herdr.rs` | 156 | #2583 list ('where nothing else reads them'). After the pane path and merge-cleanup's guard go, its readers are `caps.rs` (counts `herdr agent list`; moves to run files) and `tidy.rs` (closes a removed worktree's herdr workspace; a subagent worktree has none). All shrink rows below. |
| `flow/lane/src/sessions.rs` | 310 | #2583 list. Readers: `run/controller.rs`, `brief.rs`, `merge_cleanup/occupancy.rs` (all shrink rows) and the dead bins. |
| `flow/lane/src/proc_info.rs` | 57 | Readers: `sessions.rs`, `run/report.rs`, `run/controller.rs`, `brief.rs`, the dead bins. |
| `flow/lane/src/bin/implement_dispatch/run/brief.rs` | 106 | `deliver` types the brief into a herdr pane (`herdr agent prompt`, `send-keys`, `pane close`). The subagent mode prints the prompt instead. |
| `flow/lane/src/bin/lane_fake/herdr.rs` | 114 | The fake `herdr` for the lane's tests. |
| `flow/lane/tests/merge_cleanup/panes.rs` | 263 | Tests of closing idle panes. |
| `flow/lane/tests/merge_cleanup/live.rs` | 109 | Tests of the live-session and herdr-agent refusal. |
| `flow/lane/tests/merge_cleanup/worker_record.rs` | 121 | Tests of clearing the worker record. |
| `flow/lane/tests/implement_dispatch/controller.rs` | 206 | Tests of the controller name and the worker record. |
| **Subtotal** | **4077** | |

### B. Hooks: the worker alert family (#2583)

`flow/claude/hooks/`. The replacement `SubagentStop` hook is new code and is not counted against this.

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `flow/claude/hooks/worker-send-refuse.sh` | 58 | #2583 list: refuses a send to an unresolved controller. Registered at `settings.json:203`. |
| `flow/claude/hooks/worker-send-refuse.test.sh` | 145 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-send-alert.sh` | 79 | #2583 list: types a failed send into the controller's pane. `settings.json:293`. |
| `flow/claude/hooks/worker-send-alert.test.sh` | 168 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-alert.sh` | 201 | #2583 list: pane worker's Stop alert (`UNREGISTERED_BY_DESIGN` in `flow/hooks-manifest.sh`). |
| `flow/claude/hooks/worker-stop-alert.test.sh` | 150 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-alert-testlib.sh` | 193 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-dirty-stop.sh` | 57 | #2583 list. Its job moves to a new `SubagentStop` hook, which is new code. `settings.json:364`. |
| `flow/claude/hooks/worker-dirty-stop.test.sh` | 89 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-alert-lib.sh` | 266 | #2583 list. Sourced only by the four `worker-*` hooks. |
| `flow/claude/hooks/worker-alert-lib.test.sh` | 148 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-alert-testlib.sh` | 61 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-drain-lib.sh` | 43 | Sourced only by `worker-stop-alert.sh`. Its one outside mention is the comment at `drain/drain.py:480`. |
| `flow/claude/hooks/worker-stop-drain.test.sh` | 146 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-outstanding-lib.sh` | 167 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-outstanding.test.sh` | 252 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-transcript-lib.sh` | 68 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-resolution.test.sh` | 309 | its hook's tests / libs: listed with it |
| `flow/claude/hooks/worker-stop-waiting.test.sh` | 237 | its hook's tests / libs: listed with it |
| **Subtotal** | **2837** | |

### C. Docs

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `flow/claude/controller-recovery.md` | 60 | Teaches `controller-restore`/`controller-adopt` output (`You control`, `Orphaned worker`). Its only pointer is `OPERATIONS.md:122`. |
| `docs/adr/0008-retire-burndown-implement-spec-owns-the-loop.md` | 57 | ADR 0010 says it is 'rewritten or deleted' when the build lands: its decision (`implement-spec` owns the dispatch loop) is the one 0010 reverses. |
| **Subtotal** | **117** | |

### D. `implement-spec/`: pane liveness and controller resume

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `implement-spec/sweep_view.py` | 153 | `loop.py sweep`'s reader: one `herdr agent get` per live slot. Importers: `loop.py` only (rg `sweep_view`). `references/run-file.md:63` already says the sweep does not probe subagents. |
| `implement-spec/sweep_view_test.py` | 325 | tests of the above |
| `implement-spec/sweep_view_cli_test.py` | 315 | tests of the above |
| `implement-spec/landing.py` | 74 | The worker questions owed before `merge-cleanup` 'closes the pane the answer is owed on' (`loop.py` comment). Importer: `loop.py` only. A subagent's question is its return value. |
| `implement-spec/landing_test.py` | 215 | tests of the above |
| `implement-spec/references/liveness.md` | 114 | Evidence for the wake, the stop alert and the herdr sweep. |
| `implement-spec/references/liveness-rules.md` | 95 | Ranked liveness sources for an idle controller session. Its job-record half goes with the job record (see shrinks). |
| `implement-spec/references/resume.md` | 27 | `resolve-controller` plus a `SendMessage` per live worker to re-announce a controller. Replaced by `claude --resume` plus the run file. |
| `implement-spec/references/subagent-slice.md` | 45 | Patches step 8 of the controller loop. There is no controller loop. |
| **Subtotal** | **1363** | |

### E. Parallel-only machinery (ADR 0010: slices are serial)

The test for each row is the importer list. `drain/` imports `frontier` and `runfile` from `implement-spec/` and nothing else listed here (rg `^\s*(import|from) (loop|closure|holds|dispatch_view|seat_box|box_caps|agents)` over `drain/*.py`: no hit). Plain tickets reach `implement-dispatch` and its Rust caps, not these modules.

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `implement-spec/loop.py` | 370 | Every subcommand serves a controller driving parallel slots: `seat`, `box`, `dispatch` (slot picks, overlap, `--in-flight`), `hub`, `landing`, `sweep`. rg for `loop.py (dispatch|box|hub|seat)` outside `implement-spec/` finds only prose (`implement/SKILL.md:172`, `OPERATIONS.md:74`) and two e2e tests. Nothing under `drain/` imports `loop`. |
| `implement-spec/loop_test.py` | 478 | tests of `loop.py` |
| `implement-spec/loop_dispatch_test.py` | 524 | tests of `loop.py dispatch` |
| `implement-spec/loop_run_file_test.py` | 411 | tests of `loop.py dispatch` reading the run file |
| `implement-spec/loop_testlib.py` | 242 | imported only by the loop, sweep, landing, holds, dispatch_view and seat_box tests (rg `loop_testlib`) |
| `implement-spec/dispatch_view.py` | 274 | What `loop.py dispatch` reads and prints: clump files, live workspace diffs, run jobs. Importer: `loop.py` only. |
| `implement-spec/dispatch_view_test.py` | 499 | tests of the above |
| `implement-spec/seat_box_test.py` | 166 | tests of seat and core room |
| `implement-spec/holds_test.py` | 469 | tests of overlap, hold and widest-first picks |
| `implement-spec/closure.py` | 352 | The include closure that feeds the overlap check. `drain/CONTRACT.md:36` says drain 'does no directory or closure grouping'; nothing under `drain/` imports it. Its one non-controller reader is `closing_ticket_declaration_test.py:189` (`parse_declaration`), a test. |
| `implement-spec/closure_test.py` | 230 | tests of the above |
| `implement-spec/closure_clumps_test.py` | 326 | tests of the above |
| `implement-spec/closure_imports_test.py` | 247 | tests of the above |
| `implement-spec/closure_scan_test.py` | 299 | tests of the above |
| `implement-spec/closure_testlib.py` | 76 | imported by the closure tests |
| `implement-spec/references/closure.md` | 213 | Grammar of the closure declaration; `AGENTS.md:17` names it only for `closure.py`. |
| `implement-spec/references/loop.md` | 256 | Evidence for the loop: controller seat, frozen candidate set, continuous refill, closure freshness, overlap, box check, resume. Every section is parallel slots or the controller session. |
| `implement-spec/references/parking.md` | 88 | Evidence for a controller parking and escalating a clump. #2862 ruling 3 sends a stuck worker to Chris through drain's stuck-ticket path. |
| `flow/lane/tests/implement_dispatch/spec_run_cap.rs` | 196 | Tests of the live spec-run cap, which counts `-spec-<n>` controller sessions (`caps.rs` `session_kind`). No spec-run controller, nothing to count. |
| **Subtotal** | **5716** | |

## Dead, lower confidence

These go only if exploration and contradiction checks really stop being a pre-dispatch pass. #2862 ruling 3 says they become each slice worker's own questions and names no checker. If the slice brief still tells workers to run `contradictions.py`, the first three rows stay.

| File | Lines | Why dead, and the evidence |
|---|---:|---|
| `implement-spec/contradictions.py` | 229 | Reads the exploration pass's JSON. #2862 ruling 3: exploration verdicts and contradictions become each slice worker's own questions; no pass and no checker is named. Dead unless slice workers are told to run it. |
| `implement-spec/contradictions_test.py` | 211 | tests of the above |
| `implement-spec/references/exploration.md` | 118 | Grammar and verdicts of the pass. |
| `flow/lane/src/exploration.rs` | 50 | Reads the posted exploration summary for the brief; the controller's pass posts it. |
| `flow/lane/tests/implement_dispatch/exploration.rs` | 135 | tests of the above |
| **Subtotal** | **743** | |

## Shrinks

The "Removable" column is a line range I read, not an estimate. "not measured" means the file shrinks, I name the part, and I did not count lines for it; those files' lines are in the subtotal's note, not in the removable total. A text match in a Rust test row is an upper bound.

### `implement-spec/`, `implement/`, docs and tests of them

| File | Lines | Removable (range, measured) | Which part |
|---|---:|---:|---|
| `implement-spec/seat_box.py` | 146 | 106 (lines 41-146) | everything but `origin_default` (19-30), which `closing_ticket.py:35` imports: `seat()` and the slot core-room arithmetic |
| `implement-spec/holds.py` | 214 | 201 (lines 14-214) | everything but `LoopError` (9-12), which `closing_ticket.py:34` imports |
| `implement-spec/repo_scan.py` | 406 | not measured | `include_edges` and helpers go with `closure.py`; `imported_modules` and `ClosureError` stay: `tests/unmarked_helper_test.py:19` and `tests/bare_assert_helper_test.py:25` import them |
| `implement-spec/box_caps.py` | 100 | 77 (lines 24-100) | `box_check`, `box_room`, `projected_processes`, `render_peak`: only `loop.py` calls them. Lines 1-23 stay: `multi-axis-code-review/witness_busy.py` reads `PROCESS_CAP` |
| `implement-spec/box_caps_test.py` | 71 | not measured | tests of the functions above (whole file is box arithmetic) |
| `implement-spec/agents.py` | 434 | 185 (lines 250-434) | `agent_count`, `process_count`, `live_count` (loop's CLI helpers), `herdr_get`, `live_jobs`, `running_job`, `verdict` (sweep). Lines 29-249 stay: `witness_busy.py` calls `count_working_herdr_agents` |
| `implement-spec/agents_test.py` | 394 | not measured | tests of the dead functions (`agent_count_*`, `a_processes_override_*`, `herdr_get_*`, `live_jobs_*`: lines 241-297 and 343-394) |
| `implement-spec/run_records.py` | 312 | 65 (lines 126-159, 282-312) | `job`, `pr_up`, `hold`, `waive`. `waive` is read by `implement-dispatch` `base/blockers.rs:31`; nothing in drain writes one, so it is dead unless Chris waives by hand. Stays: `start`, `clump`, `land`, `close`, `read_dispositions` |
| `implement-spec/run_schema.py` | 274 | not measured | `job_record`, `pr_up`, `hold_record`, `waiver_record` and the `PANE` kind (lines 47-54, 170-200, 240-272) |
| `implement-spec/runfile.py` | 424 | 49 (lines 203-216, 221-255) | `render_job`, `render_pr_up`, the controller re-announce in `render_resume`; the `job`, `pr-up`, `waive`, `hold` subcommands and `--slots`/`--controller` in `main` (not measured). Stays: `start`, `clump`, `land`, `close`, `show`, `settled`, `load`: `drain_worker.py` and `name-slice-ask.py` import it |
| `implement-spec/SKILL.md` | 367 | 244 (lines 20-55, 80-265, 283-288, 331-336, 358-367) | § The dispatcher (36), § The loop (186), § Holds, parks and rulings (6), § Liveness (6), § What the controller says to Chris (10). If nothing types `/implement-spec` by hand the whole file goes: the finish worker's brief is `references/finish.md`, not this file. § The exploration pass is in the lower-confidence list |
| `implement-spec/references/merge-tail.md` | 194 | 176 (lines 1-176) | first PR wins, regenerated artifacts, escaped collision, answer before cleanup: parallel branches in the same files. § The slice gate (177-194) stays: it is the gate drain's merge runs |
| `implement-spec/references/rulings.md` | 130 | 90 (lines 7-96) | § Waiving a hold, § Holding a clump on a shared file, § Parking and escalation. § Before a controller rules and § After a ruled spec change (97-130) are lower confidence: they may become a worker's guidance |
| `implement-spec/references/run-file.md` | 305 | 100 (lines 111-147, 200-262) | § The job record, § The PR-up record, § Addressing: the herdr agent name, § Resume (controller re-announce). Stays: what it holds, dispositions and counts, location, writing |
| `implement/SKILL.md` | 327 | 69 (lines 116-145, 147-185) | § Control's send rules (30) and job-declaration paragraphs (39): the job record exists only for the slot box check |
| `AGENTS.md` | 72 | 7 (lines 11-17) | `### Include closure`: `closure.py` is its only reader (rg 'Include closure' finds only `tests/retirement_e2e_test.py`) |
| `to-tickets/SKILL.md` | 164 | not measured | line 148: 'name the files and hub files the slice touches: a spec run reads the paths a ticket names to keep colliding...' |
| `tests/retirement_e2e_test.py` | 180 | 75 (lines 97-171) | the closure and `loop.py dispatch` overlap tests; run-file and frontier tests stay |
| `tests/lane_sweep_e2e_test.py` | 214 | not measured | imports `loop` (line 47); asserts loop/box_caps structure (lines 7-12, 106-108) |
| `tests/subagent_slice_e2e_test.py` | 202 | not measured | imports `loop` (line 53) and uses `loop.sweep`; the sweep assertions go, the run-file life stays and is extended per #2583 |
| `implement-spec/run_records_reports_rulings_test.py` | 391 | not measured | two tests call `loop.sweep` (lines 140, 221) |
| `implement-spec/closing_ticket_declaration_test.py` | 382 | not measured | line 189 uses `closure.parse_declaration` |
| `implement-spec/spec_text_test.py` | 146 | 11 (lines 136-146) | two tests read `references/subagent-slice.md` and `worker-stop-drain-lib.sh`; others read deleted sections (not measured) |
| `implement/references/controller-variants.md` | 42 | 22 (lines 6-27) | the `drain`-is-no-session variant; #2583 makes every worker's controller `subagent`. The subagent paragraph stays but loses its `runfile.py job` sentences |
| `implement/references/dispatch.md` | 52 | 9 (lines 44-52) | 'starts the worker in a herdr pane', the `send to (SendMessage):` line, 'you stay that worker's controller' |
| `flow/claude/OPERATIONS.md` | 313 | 34 (lines 91-95, 96-124) | § Herdr configuration (5) and § Control's pairing and `/clear` pointer (29); § Wait (122) and § Dispatch (82) need a line-level read not done here |
| **Subtotal** | **6256** | **1520** | 2498 file lines are in rows with no measured range |

### Rust (`flow/lane`)

| File | Lines | Removable (range, measured) | Which part |
|---|---:|---:|---|
| `flow/lane/src/bin/implement_dispatch/brief.rs` | 372 | 216 (lines 157-372) | `worker_session_name`, the session poll, `send_to_line`, `resolve_controller_pid`, `pane_preconditions` and their tests. Stays: `seed_trust`, `plain_brief`, `numbered`, the ignore checks (1-156) |
| `flow/lane/src/bin/implement_dispatch/run/controller.rs` | 83 | 69 (lines 15-83) | the session lookup, herdr-name derivation, `pane_preconditions`; a `--subagent` worker needs only `home` and `claude_json_path` |
| `flow/lane/src/bin/implement_dispatch/run/workspace.rs` | 143 | 51 (lines 93-143) | `start_agent` (`herdr worktree open`, `herdr agent start`). `create` goes once the harness makes the worktree, but the spec's integration branch still needs it: not counted |
| `flow/lane/src/bin/implement_dispatch/run/report.rs` | 106 | 38 (lines 48-85) | the `workers.jsonl` record write and its warnings |
| `flow/lane/src/bin/implement_dispatch/timeouts.rs` | 97 | 20 (lines 12-31) | the five herdr timeouts |
| `flow/lane/src/bin/implement_dispatch/caps.rs` | 260 | 41 (lines 8-8, 31-57, 105-117) | `SPEC_RUN_CAP`, the herdr agent-name parser, `live_sessions` (counts `herdr agent list`; #2583 counts run files). Session/worker cap arithmetic and slot files stay: plain tickets and drain's `--await-slot` use them |
| `flow/lane/src/bin/merge_cleanup/occupancy.rs` | 334 | 143 (lines 1-66, 138-169, 192-236) | herdr agent and registry-session occupancy, `occupancy`, `guard_live` (#2583: 'its pane-closing and live-session guard go'). Stays: `guard_lock`, `recheck`, `guard_files` |
| `flow/lane/src/bin/merge_cleanup/tidy.rs` | 252 | 21 (lines 71-91) | `close_removed_herdr_workspaces` |
| `flow/lane/src/bin/merge_cleanup/branch.rs` | 276 | not measured | the two `lane::workers` calls (lines 91, 160) |
| `flow/lane/src/bin/merge_cleanup/main.rs` | 271 | not measured | `herdr`/`sessions` imports and the `close_removed_herdr_workspaces` call (line 269) |
| `flow/lane/src/bin/implement_dispatch/main.rs` | 43 | not measured | herdr/sessions/proc_info imports |
| `flow/lane/src/bin/implement_dispatch/args.rs` | 131 | not measured | `--slots`, `--clump`/`--run` job plumbing; `--subagent` becomes the default |
| `flow/lane/src/bin/lane_fake/allow.rs` | 102 | not measured | herdr allow-list (23 herdr mentions) |
| `flow/lane/src/bin/lane_fake/main.rs` | 87 | not measured | the herdr role |
| `flow/lane/src/bin/lane_fake/gh_pr.rs` | 212 | not measured | the `controller-restore` `--json number,state` shape (lines 29, 70-88) |
| `flow/lane/tests/support/mod.rs` | 359 | not measured | fake herdr fixtures (9 mentions) |
| `flow/lane/tests/support/cleanup.rs` | 322 | not measured | fake herdr fixtures |
| `flow/lane/tests/implement_dispatch/session.rs` | 258 | not measured | 11 tests mention the herdr agent, session name or controller flag (191 lines by text match: an upper bound) |
| `flow/lane/tests/implement_dispatch/caps.rs` | 299 | not measured | 15 tests build herdr agent listings (187 lines by text match; the cap arithmetic tests stay) |
| `flow/lane/tests/implement_dispatch/workspace.rs` | 188 | not measured | the herdr-call test (27 lines) |
| `flow/lane/tests/merge_cleanup/remote.rs` | 147 | not measured | 5 tests that fake herdr agents (86 lines by text match) |
| `flow/lane/tests/merge_cleanup/unlock.rs` | 132 | not measured | 2 tests (32 lines by text match) |
| `flow/lane/Cargo.toml` | 41 | 12 (lines 20-31) | the three `[[bin]]` stanzas for the dead bins |
| `flow/lane/src/lib.rs` | 21 | not measured | five `pub mod` lines |
| **Subtotal** | **4536** | **611** | 2848 file lines are in rows with no measured range |

### Settings, manifests, install and herdr docs

| File | Lines | Removable (range, measured) | Which part |
|---|---:|---:|---|
| `flow/claude/settings.json` | 489 | not measured | entries for `worker-send-refuse.sh` (203), `worker-send-alert.sh` (293), `worker-stop-alert.sh` (359), `worker-dirty-stop.sh` (364) and the `controller-restore` SessionStart (322-331). `name-slice-ask.sh` (251) stays |
| `flow/hooks-manifest.sh` | 34 | not measured | the `worker-*` names on lines 13-33 |
| `flow/lane-install.sh` | 47 | not measured | installs the three dead bins |
| `flow/backup-sync.sh` | 179 | not measured | line 45 lists `worker-send-refuse.test.sh` |
| `flow/backup-sync.test.sh` | 212 | not measured | fixtures name `worker-stop-alert.sh` (77, 95, 189) |
| `flow/install.test.sh` | 271 | not measured | links `worker-dirty-stop.sh` (98, 102) |
| `flow/settings-rules.test.sh` | 241 | not measured | asserts `worker-stop-alert.sh` and `worker-dirty-stop.sh` are wired (205-225) |
| `flow/claude/agent-status.md` | 93 | not measured | herdr agent-status table; pane-per-worker reading goes, the repo tab stays |
| `flow/claude/herdr-config.md` | 71 | not measured | herdr stays for the one tab per repo (#2583 story 2); pane-per-worker config goes |
| **Subtotal** | **1637** | **0** | 1637 file lines are in rows with no measured range |

### `drain/`, `common/` and the e2e tests

| File | Lines | Removable (range, measured) | Which part |
|---|---:|---:|---|
| `drain/drain_worker.py` | 340 | 140 (lines 67-91, 223-337) | `slices_working` (the spec run's idle pane while slices work) and `wait_for_worker`'s pane polling; replaced by a wait on the run file and the PR. `live_work`, `live_shell`, `live_job`, `subagent_trees` stay |
| `drain/drain_dispatch.py` | 242 | 47 (lines 18-64) | `agent_name`, `agent_info`, `agent_status`, `stop_worker`: herdr record and pane close |
| `drain/drain_work.py` | 513 | not measured | herdr `prompt` (128), pane-gone check (173), pane-closed wording (435), the spec-run-as-worker prompt (97) |
| `drain/drain.py` | 484 | 3 (lines 479-481) | `live_job = drain_worker.live_job`, exported only for `worker-stop-drain-lib.sh` |
| `drain/CONTRACT.md` | 260 | 47 (lines 38-84) | the spec-run-controller paragraph and pane waits: `<repo-short>-spec-<n>` pane, 12 h wall clock, `--resume` restart. Rewritten, not simply removed: drain grows a slice loop here |
| `drain/SKILL.md` | 153 | not measured | lines 48, 71, 87-99 name panes |
| `drain/drain_stubs.py` | 206 | not measured | herdr stub |
| `drain/drain_sandbox.py` | 277 | not measured | herdr stub wiring |
| `drain/drain_worker_test.py` | 235 | not measured | 6 pane/herdr tests (71 lines by test name) |
| `common/shellcmd.py` | 164 | 30 (lines 73-102) | `herdr` and `herdr_agent`: callers are `drain_dispatch.py` and `agents.herdr_get`, both above |
| `common/shellcmd_test.py` | 199 | 43 (lines 157-199) | `fake_herdr` and its three tests |
| `tests/spec_1730_e2e_test.py` | 507 | not measured | the herdr-helper tests (4 tests, 89 lines by test) |
| `GLOSSARY.md` | 111 | not measured | entries Controller (28-31), Run (33-35), Slot, Clump (45-47), Run file (85-87), Worker, Workspace: rewritten, not deleted |
| `docs/agents/defect-classes.md` | 106 | not measured | cites the removed hooks (#2583 'Docs') |
| **Subtotal** | **3797** | **310** | 2108 file lines are in rows with no measured range |

## Stays

### `implement-spec/` files neither dead nor shrinking

| File | Lines | Why it stays |
|---|---:|---|
| `implement-spec/body_grammar.py` | 280 | Python half of the blocked-by grammar; `flow/lane/src/ticket_body.rs` ports it (the ticket's last bullet). Both stay: see § Stays, ticket_body |
| `implement-spec/body_grammar_test.py` | 347 | tests of a file that stays |
| `implement-spec/closing_ticket.py` | 498 | the closing seam reader; `implement/seam_*.py`, `backstop/backstop_night.py`, drain's extra-run judge and the finish worker read what it defines |
| `implement-spec/closing_ticket_cli_test.py` | 25 | tests of a file that stays |
| `implement-spec/closing_ticket_test.py` | 383 | tests of a file that stays |
| `implement-spec/closing_ticket_testlib.py` | 47 | tests of a file that stays |
| `implement-spec/conftest.py` | 31 | suite config |
| `implement-spec/counts.py` | 202 | the closing report's counts; the finish worker writes the report |
| `implement-spec/counts_test.py` | 448 | tests of a file that stays |
| `implement-spec/frontier.py` | 442 | drain's pick reads it (`drain_queue.py`, `drain_claims.py`, `drain_config.py`, `drain_worker.py` all `import frontier`) |
| `implement-spec/frontier_fetch.py` | 78 | the frontier's tracker reads |
| `implement-spec/frontier_fetch_test.py` | 278 | tests of a file that stays |
| `implement-spec/frontier_landed_test.py` | 312 | tests of a file that stays |
| `implement-spec/frontier_parent_test.py` | 269 | tests of a file that stays |
| `implement-spec/frontier_slice_test.py` | 166 | tests of a file that stays |
| `implement-spec/frontier_test.py` | 482 | tests of a file that stays |
| `implement-spec/frontier_testlib.py` | 187 | tests of a file that stays |
| `implement-spec/run_fixtures.py` | 121 | fixtures for the run-file tests |
| `implement-spec/run_records_test.py` | 346 | tests of a file that stays |
| `implement-spec/run_schema_test.py` | 241 | tests of a file that stays |
| `implement-spec/run_store.py` | 219 | where a run file lives and how it is read |
| `implement-spec/run_store_test.py` | 281 | tests of a file that stays |
| `implement-spec/runfile_test.py` | 280 | tests of a file that stays |
| `implement-spec/runfile_testlib.py` | 121 | tests of a file that stays |
| `implement-spec/references/closing-ticket.md` | 171 | grammar of the seam declaration that drain's gate and the finish worker read |
| `implement-spec/references/finish.md` | 185 | the finish worker's brief (the closing check, spec-level review, fix rounds, integration PR); ruling 2 of #2862 |
| `implement-spec/references/frontier.md` | 248 | grammar `frontier.py`, `body_grammar.py` and `ticket_body.rs` implement |
| `implement-spec/references/run-close-live.md` | 47 | read by `drain/SKILL.md` § On completion, `implement/references/merge.md` and `finish.md` |
| **Subtotal** | **6735** | |

### Everything else, by group

| Group | Files | Lines | Why |
|---|---:|---:|---|
| `flow/lane/src/ticket_body.rs` | 1 | 112 | the Rust port of `body_grammar.py` (see note below) |
| `flow/lane/src/*.rs (the rest)` | 12 | 2008 | `atomic`, `exploration` is lower-confidence and excluded, `git_origin`, `io_safe`, `issue_state`, `runner`, `targets`, `worktree`, `worktree_files`: the git/gh/worktree layer every dispatch and cleanup uses |
| `flow/lane/src/bin/implement_dispatch/ (rest)` | 12 | 1838 | claim, base and blockers, guard hooks, preflight, gate, request, `--subagent` report: the one dispatch path both efforts keep |
| `flow/lane/src/bin/merge_cleanup/ (rest)` | 5 | 969 | branch, claims, merged, sweep, keep: cleanup of a subagent worktree and branch |
| `flow/lane/tests/ (rest)` | 43 | 7144 | tests of the surviving dispatch and cleanup |
| `flow/claude/hooks/name-slice-ask.*` | 3 | 240 | names a run-file clump by agent id; #2583 widens it to every worker, no contract change |
| `implement/ (worker lane)` | 47 | 10478 | `pr_settle`, `fix_check`, `seam_*`, `selector_check`, review and PR references, `pre-report-gate.sh` (the new `SubagentStop` hook calls it, as `worker-dirty-stop.sh` did) |
| `drain/ (rest)` | 45 | 8687 | chooser, queue, claims, seam, merge, finish, visual, main-red, deploy: the machinery a spec's slices now go through as ordinary bundles |
| `multi-axis-code-review/witness_busy.py` | 1 | 20 | imports `agents` and `box_caps`; pins `agents.py` lines 1-249 and `box_caps.py` lines 1-23 |
| `flow/agy/hooks/worker_dirty_stop.py and test` | 2 | 414 | the Antigravity port of `worker-dirty-stop.sh`. Neither effort names agy: unverified, see § Could not verify |
| **Subtotal** | | **31910** | |

`flow/lane/src/ticket_body.rs` (112 lines) and `implement-spec/body_grammar.py` (280 lines): both stay. `body_grammar.py` is read by `frontier.py`, which drain's pick runs. `ticket_body.rs` is read by `implement-dispatch` at claim time, which every dispatch still does, including a plain `/implement <n>` neither effort touches; so the port has a live caller on both sides. The ticket's rule ('a change to one is a change to both') is unchanged. Merging them is a different change and not made dead by either effort.

Other things that stay and that a reader might expect on the dead list:
- `finish.md` and what the finish worker needs: `closing_ticket.py`, `counts.py`, the run-file readers, `references/closing-ticket.md`, `references/run-close-live.md`, the slice gate in `merge-tail.md` (177-194).
- `runfile.py` `start`, `clump`, `land`, `close`, `show`: #2583 registers every worker in a run file, and `name-slice-ask.py` and `drain_worker.py` read it.
- `implement-dispatch` caps (`--await-slot`, session cap 28, repo worker cap): drain's plain-ticket path still hits them (`drain/CONTRACT.md`: 'A dispatch refused at a cap ... is waited out').
- `implement-dispatch --branch-only` and the `spec-<n>` integration branch: the finish worker's PR needs the branch.
- `repo_scan.imported_modules`: `tests/unmarked_helper_test.py:19` and `tests/bare_assert_helper_test.py:25` import it.

## Evidence for the dead claims

All searches ran with `rg` from the tree root; `docs/research/**` and `docs/agents/friction-log.md` are history and were set aside.

| Claim | Search | Result |
|---|---|---|
| `loop.py` has no non-controller caller | `rg -n 'loop\.py (dispatch\|box\|hub\|seat\|sweep\|landing)'` outside `implement-spec/`; `rg '^\s*(import\|from) loop\b' --glob '*.py'` | only prose (`implement/SKILL.md:172`, `flow/claude/OPERATIONS.md:74`) and three tests (`tests/lane_sweep_e2e_test.py:47`, `tests/subagent_slice_e2e_test.py:53`, `implement-spec/run_records_reports_rulings_test.py:140,221`). No `drain/` hit. |
| `dispatch_view.py` | importers, non-test | `implement-spec/loop.py:38` only |
| `sweep_view.py` | importers, non-test | `implement-spec/loop.py:50` only |
| `landing.py` | importers, non-test | `implement-spec/loop.py:48` only |
| `seat_box.py` (rest) | importers, non-test | `loop.py:49`, `dispatch_view.py:15`, and `closing_ticket.py:35` (`origin_default` only, kept) |
| `holds.py` (rest) | importers, non-test | `loop.py`, `dispatch_view.py`, `landing.py`, `sweep_view.py`, `seat_box.py` (all dead) and `closing_ticket.py:34` (`LoopError` only, kept) |
| `closure.py` | importers, non-test; `rg 'closure' drain/` | `loop.py:36` only; test readers `closing_ticket_declaration_test.py:9`, `body_grammar_test.py:333`; `drain/` hit is only the sentence at `CONTRACT.md:36` |
| `box_caps.py` (24-100), `agents.py` (250-434) | importers | `loop.py` and `sweep_view.py`; `multi-axis-code-review/witness_busy.py:12-13` imports `agents` and `box_caps` and calls `count_working_herdr_agents` and `PROCESS_CAP` only, hence the kept ranges |
| `resolve-controller` | `rg -l 'resolve-controller\|resolve_controller'` | every non-research referrer is a dead file or a shrink row: `GLOSSARY.md`, `flow/claude/settings.json`, `flow/lane-install.sh`, `flow/lane/Cargo.toml`, `implement_dispatch/{brief.rs,run/controller.rs,run/report.rs,help.txt}`, `implement-spec/agents.py` (comment), `implement-spec/references/{loop.md,run-file.md}`, `implement/SKILL.md`, `implement/references/controller-variants.md` |
| `controller-adopt`, `controller-restore`, `restore.rs`, `workers*.rs` | `rg -l`; `rg 'lane::restore\|restore::'` | `restore::` read only by `controller_restore.rs`; `workers::` read by the three dead bins, `run/report.rs` (shrink) and `merge_cleanup/branch.rs:91,160` (shrink); `settings.json` SessionStart entry (shrink) |
| the `worker-*` hooks and libs | `rg -l 'worker-(send\|stop\|dirty\|alert)'` | referrers outside the dead set: `settings.json`, `hooks-manifest.sh`, `backup-sync.{sh,test.sh}`, `install.test.sh`, `settings-rules.test.sh`, `OPERATIONS.md`, `implement/SKILL.md`, `implement/references/controller-variants.md`, `implement-spec/{agents.py,spec_text_test.py,references/loop.md}`, `drain/drain.py:480`, `implement/pre-report-gate.sh:14` (comment), and `flow/agy/*` (see below). All are shrink rows, comments, or the agy port. |
| `herdr.rs`, `sessions.rs`, `proc_info.rs` | `rg 'herdr::\|sessions::\|proc_info'` in `flow/lane/src/bin` | readers: `run/controller.rs`, `brief.rs`, `run/report.rs`, `run/workspace.rs`, `run/brief.rs`, `caps.rs:105-117`, `merge_cleanup/{occupancy,tidy,main}.rs`, `lane_fake/*`. Each is in a dead file or a shrink row above. This is #2583's own claim ('where nothing else reads them'), checked file by file. |
| `controller-recovery.md` | `rg 'controller-recovery'` | `flow/claude/OPERATIONS.md:122` only |
| `references/resume.md`, `subagent-slice.md` | `rg` | `implement-spec/SKILL.md` and `spec_text_test.py` only |

## Could not verify

- Whether parallel-only code has a caller I did not look for: the importer searches are over `*.py` and the `rg` of prose and shell. A caller through `subprocess` with a computed path would not show. `rg 'implement-spec/loop(\.py)?'` over `*.sh`, `*.rs`, `*.md`, `*.json`, `*.yml` outside `implement-spec/`, `docs/research` and the friction log found only ADR 0010's rejected option and `.audit-ignore.md:51` (an audit-ignore note on a shared reader of `~/.claude/sessions`, which would need the same edit as `sessions.rs`).
- Whether a human can still type `/implement-spec`. The map's 'Not yet specified' asks it. If yes, `SKILL.md` § The loop shrinks instead of going, and `loop.py seat` is not obviously dead. I counted the controller sections as dead on the strength of ADR 0010 saying the controller session goes.
- `waive`: `implement-dispatch` reads a run-file waiver for an open blocker (`base/blockers.rs:31`). Nothing in drain writes one. I put it under dead-unless-Chris-waives-by-hand; drain's blocked-slice path under the new design is not specified.
- Who hosts the subagents when `drain` is a headless process. #2583 has drain start or reuse a controller session in the repo's tab to host workers; ADR 0010 retires the spec controller session. Whether those are the same session is #2865's, and the pane-layer deletions above hold either way, but the size of `drain`'s new code does not.
- `flow/agy/hooks/worker_dirty_stop.py` (201) and its test (213) port `worker-dirty-stop.sh` to Antigravity. Neither effort names agy. Left under Stays.
- The removable part of rows marked 'not measured', and the Rust test rows, which are text-match upper bounds. `flow/claude/OPERATIONS.md` § Wait (122) and § Dispatch (82) need a line-level read I did not do.
- No test was run, so I did not confirm that a deleted file's tests are the only tests that break. `spec_text_test.py` and `tests/retirement_e2e_test.py` read deleted sections and will need edits.
- Net lines: the totals are gross. The spec's own deletion acceptance needs the new code subtracted.
