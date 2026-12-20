net: -29738 lines, -450 files possible

# Simplification review of caneff/agent-skills (2026-12-20)

Read-only audit of `/home/caneff/.agents/skills` from `b109dc8d` (2026-11-20, 921 tracked files) to `130c45e1` (2026-12-20, 1,898 tracked files; 698 commits and 609 GitHub issues created in that window). Every caller check scans this repo, `~/src/` (including hidden `.claude/` directories), `~/.claude.json`, `~/.gemini/antigravity-cli/settings.json`, `crontab`, and `systemctl --user`. Usage counts scan 3,154 top-level Claude Code transcripts (`~/.claude/projects/*/*.jsonl`) and 299 Antigravity transcripts (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`).

All 17 ranked cuts below exclude files already targeted by `#3074`, `#2912`, and `#3075`, and assign each file to at most one cut so the `net:` header is an exact deduplicated sum.

## Already filed (`#3074`, `#2912`, `#3075`, `#3072`)

- **Disagree with `#3075` item 2** (deduplicate `is_agy_proc` between `implement/agy_wait.py` and `drain/drain_proc.py` into `common/job_runs.py` to save ~50 lines). `implement/agy_wait.py` has 0 runtime callers anywhere in this repo, `~/src/`, or 3,154 Claude sessions, and exists only to wait on herdr `agy` panes that `#2912` deletes. Deleting `implement/agy_wait.py` and `implement/agy_wait_test.py` cuts 1,312 lines and 2 files (Cut 6 below) and leaves `drain/drain_proc.py` as the sole copy.
- **Disagree with the DIRTY-PR fix-round half of `#3072`** (on hold). Raising the 60 s "no check registered" wait in `implement/pr_settle.py` is a small constant change worth taking. Adding a worker-resume conflict-resolution loop inside `drain/drain_merge.py` and `drain/drain_work.py` adds a new retry state machine to a 14,496-line subsystem for two conflicted PRs (`#3055` and `#1856`, which counted as 6 tickets only because bundles close several tickets per PR).
- **Gaps in `#3074`** (counted in Cut 3, zero overlap with `#3074`'s list): `#3074` omits `implement-spec/repo_scan.py`, keeps `holds.py` only for a 1-line `LoopError` class, keeps `seat_box.py` only for two `common/shellcmd.py` wrappers, leaves `agents.py` + `box_caps.py` + `run_workers.py` alive only for 20-line `witness_busy.py`, and omits the spec-controller exploration pass (`contradictions.py`, `implement-spec/references/exploration.md`, `flow/lane/src/exploration.rs`) plus `drain/SPEC.md` and `drain/drain_host.py`'s spec handoff functions.
- **Gaps in `#2912`** (counted in Cuts 10 and 14, zero overlap with `#2912`'s list): `#2912` explicitly excludes `flow/agy/hooks/worker_dirty_stop.py` (whose regex matches only quoted pane briefs `--controller "<name>"`, never subagent briefs `--controller subagent`), and leaves `flow/claude/hooks/dirty-sha-stop.sh` sourcing `worker-alert-lib.sh` which `#2912` deletes.

---

## Ranked cuts

### 1. Delete or archive 64 unlinked `docs/research/` files (`-7,022 lines, -64 files`)

- **Files:** 64 of the 152 tracked files under `docs/research/` (59 `.md` notes totaling 6,681 lines, plus 5 stray scripts/logs: `docs/research/2026-09-14-wispr-keyprobe.log`, `docs/research/2026-09-14-wispr-keyprobe.py`, `docs/research/2026-09-14-wispr-pasteprobe.log`, `docs/research/2026-09-14-wispr-pasteprobe.py`, `docs/research/curate_pushback_30d.py`, totaling 341 lines). 28 of the 64 are dated on or after 2026-11-20 (2,192 lines).
- **Verified:** Zero references anywhere in `agent-skills` and zero references anywhere in `~/src/`. (71 files / 8,742 lines have zero references inside `agent-skills`, and 7 of those are cited from `~/src/`, leaving 64 truly unlinked files.)
- **Replaces it:** Nothing; git history retains every deleted note on demand.
- **Risk:** A future session checking an old probe or experiment must search `git log` instead of grepping `docs/research/`.

### 2. Remove 21 disabled (`skillOverrides: "off"`) and zero-use legacy skills (`-6,248 lines, -65 files`)

- **Files:** The 17 skills explicitly set to `"off"` in `flow/claude/settings.json` (`add-molab-badge/` 1f/109L, `anywidget-generator/` 1f/82L, `auto-paper-demo/` 2f/154L, `find-skills/` 1f/110L, `implement-paper-auto/` 2f/154L, `loop-me/` 2f/37L, `marimo-batch/` 3f/589L, `marimo-notebook/` 14f/1,295L, `marimo-pair/` 10f/1,648L, `setup-ts-deep-modules/` 3f/203L, `streamlit-to-marimo/` 1f/125L, `to-questionnaire/` 2f/59L, `wasm-compatibility/` 2f/172L, `wizard/` 5f/397L, `writing-beats/` 2f/72L, `writing-fragments/` 2f/84L, `writing-shape/` 2f/84L — 55 files, 5,374 lines), plus 4 zero-use legacy/marimo skills not yet marked `"off"` (`implement-paper/` 3f/184L, `jupyter-to-marimo/` 3f/323L, `extract-coding-standards/` 1f/170L, `setup-peacock-color/` 3f/197L — 10 files, 874 lines). Drop their corresponding entries in `flow/claude/settings.json` `skillOverrides` and `.skill-lock.json`.
- **Verified:** All 21 have 0 slash-command invocations and 0 `Skill` tool invocations across 3,154 Claude sessions and 0 mentions across 299 `agy` sessions (except `setup-peacock-color` in 2 `agy` audit/doc mentions; `#2127` records that Chris no longer uses VS Code). Zero production code callers outside `which-skill/SKILL.md` and `.audit-ignore.md`.
- **Replaces it:** Nothing; vendored skills can be reinstalled via `npx skills` if marimo or VS Code work resumes.
- **Risk:** Resuming marimo notebook or Peacock work requires reinstalling those skills from git history or upstream.

### 3. Delete dead `implement-spec/`, `flow/lane/`, and `drain/` files omitted from `#3074` (`-3,328 lines net, -16 files`)

- **Files (3,348 raw lines, +20 lines replacement):**
  - `implement-spec/agents.py` (454L), `implement-spec/agents_test.py` (478L), `implement-spec/box_caps.py` (100L), `implement-spec/box_caps_test.py` (67L), `implement-spec/run_workers.py` (25L) — 1,124 lines, 5 files.
  - `implement-spec/contradictions.py` (229L), `implement-spec/contradictions_test.py` (208L), `implement-spec/references/exploration.md` (118L), `flow/lane/src/exploration.rs` (50L), `flow/lane/tests/implement_dispatch/exploration.rs` (135L) — 740 lines, 5 files.
  - `implement-spec/holds.py` (224L), `implement-spec/holds_test.py` (466L) — 690 lines, 2 files.
  - `implement-spec/repo_scan.py` (431L) — 1 file.
  - `implement-spec/seat_box.py` (146L), `implement-spec/seat_box_test.py` (163L) — 309 lines, 2 files.
  - `drain/SPEC.md` (54L) — 1 file (plus deleting `spec_brief`, `ignore_workspaces`, `prepare_spec`, and `hand_spec` in `drain/drain_host.py`, ~115 inline lines not added to the whole-file total).
- **Verified:** After `#3074` deletes `loop.py` and `closure.py` and `#2912` removes pane workers:
  - `repo_scan.py` has 0 callers outside `closure.py`.
  - All 5 non-`#3074` callers of `holds.py` (`closing_ticket.py`, `clump_repo.py`, `pr_tail.py`, `revalidate.py`, `review_launch.py`) execute only `from holds import LoopError` and call zero functions in `holds.py`.
  - Both non-`#3074` callers of `seat_box.py` (`closing_ticket.py`, `clump_repo.py`) import only `git` and `origin_default`, which are 3-line wrappers around `common/shellcmd.py`.
  - The sole non-`#3074` caller of `agents.py`, `box_caps.py`, and `run_workers.py` is 20-line `multi-axis-code-review/witness_busy.py`, calling `count_working_herdr_agents()` (pane counting, gone with `#2912`) and `PROCESS_CAP = 28`.
  - `contradictions.py` and `flow/lane/src/exploration.rs` exist only for the spec controller's exploration pass (`implement-spec/SKILL.md`), which `drain` never runs.
- **Replaces it:** Move `class LoopError(Exception): pass` into `clump_repo.py` or use `RuntimeError`; call `shellcmd.git` / `shellcmd.default_branch` directly; inline a ~15-line `ps -eo comm=` + `PROCESS_CAP = 28` check inside `multi-axis-code-review/witness_busy.py` (~20 lines total).
- **Risk:** If a future spec workflow revives a pre-slice exploration pass or multi-slot file-overlap scheduling, those modules must be pulled from git history.

### 4. Retire the `Class check:` auto-filing rule and delete 14 single-incident meta-linters in `tests/` (`-3,305 lines, -19 files`)

- **Files:**
  - `tests/exit_one_message.py` (340L), `tests/exit_one_message_test.py` (318L)
  - `tests/ledger_append_types_test.py` (518L)
  - `tests/check-poll-fallthrough.py` (266L), `tests/poll-fallthrough.test.sh` (9L), `tests/check_poll_fallthrough_test.py` (133L)
  - `tests/check-errexit-tail.py` (171L), `tests/errexit-tail.test.sh` (8L), `tests/check_errexit_tail_test.py` (173L)
  - `tests/timeout_status_test.py` (258L)
  - `tests/ls_remote_ref_test.py` (213L)
  - `tests/bare_assert_helper_test.py` (205L)
  - `tests/unmarked_helper_test.py` (139L)
  - `tests/worktree_ignore_test.py` (125L)
  - `tests/agy_status_test.py` (110L)
  - `tests/script_shell_test.py` (105L)
  - `tests/sys_path_pop_test.py` (99L)
  - `tests/runfile_names_test.py` (66L)
  - `tests/walker_dangling_symlink_test.py` (49L)
- **Verified:** Zero production callers outside `tests/all.sh` and their own tests. Each is a bespoke `# all.sh: repo-wide` AST or regex linter triggered by one bug caught in review (`implement/references/review.md:70` + `multi-axis-code-review/briefs/correctness.md`), forcing every narrowed worker run of `tests/all.sh --changed origin/main` to execute 14 custom whole-repo scanners forever. Remove the `Class check:` filing mandate from `implement/references/review.md` and `multi-axis-code-review/briefs/correctness.md`.
- **Replaces it:** Standard tools already in `tests/all.sh` (`check-ruff.py`, `check-shellcheck.py`), per-feature regression tests beside the fixed code, and code review.
- **Risk:** A bug shape previously caught by one of these 14 bespoke scanners can recur once in a new file unless Ruff, ShellCheck, unit tests, or review catches it.

### 5. Delete retired review passes (Gemini, Codex `migrate`) and the 2026-09-16 tally in `multi-axis-code-review/` (`-2,165 lines net, -8 files`)

- **Files (2,190 raw lines, +25 lines replacement):**
  - `multi-axis-code-review/tally_review_axes.py` (406L), `multi-axis-code-review/tally_review_axes_test.py` (259L), `multi-axis-code-review/tally_review_axes_sidecar_test.py` (500L) — 1,165 lines, 3 files.
  - `multi-axis-code-review/ledger_gemini.py` (292L), `multi-axis-code-review/review_ledger_gemini_test.py` (398L), `multi-axis-code-review/review_ledger_gemini_support.py` (213L), `tests/fixtures/review_ledger_e2e_gemini_rows.jsonl` (3L) — 906 lines, 4 files.
  - `multi-axis-code-review/review_ledger_migrate_test.py` (119L) — 1 file.
  - Also drop `_gemini_findings` (38 inline lines in `implement/fix_check_findings.py`) and `cmd_migrate` (~35 inline lines in `multi-axis-code-review/ledger_store.py` + `review_ledger.py` subcommand).
- **Verified:**
  - The Gemini review pass (`implement/gemini-gate-run.py`, `implement/gemini-audit.md`) was deleted in `d05b4086` (`#2587`). There are **0** `gemini-adversarial-*-gate.json` files anywhere under `~/.cache/agent-reviews/`.
  - `review_ledger.py migrate` is a one-time archive migration of the retired Codex pass (`review_ledger.py:82`) that already ran on 2026-12-05 (`~/.cache/agent-reviews/ledger.codex-archive.jsonl`).
  - `tally_review_axes.py` is a one-shot research tally for `docs/research/2026-09-16-review-axis-tally.md` with three hardcoded September repo slugs. Its only live production import is `ledger_harvest.py:30` (`from tally_review_axes import find_gemini_records, find_sidecar_files`).
- **Replaces it:** Move the ~25-line `find_sidecar_files` function into `multi-axis-code-review/sidecar_records.py`; keep reading existing historical rows already stored in `ledger.jsonl`.
- **Risk:** Re-harvesting pre-2026-12-13 Gemini `.out` files or re-running the 2026-12-05 Codex ledger migration would require checking out an earlier commit.

### 6. Delete `implement/agy_wait.py` and its test (`-1,312 lines, -2 files`)

- **Files:** `implement/agy_wait.py` (486L), `implement/agy_wait_test.py` (826L).
- **Verified:** Added 2026-12-19 (`ab8d723b`). Zero runtime callers in this repo, zero in `~/src/`, and 0 invocations across 3,154 Claude sessions. The only non-test mentions are an error hint string in `flow/bin/job-run-checks.sh:98` ("for an agy pane") and prose in `flow/claude/OPERATIONS.md`. `drain` never calls it; `#2912` deletes pane workers.
- **Replaces it:** Nothing (`drain/drain_proc.py` already handles live `agy` shell detection for `drain`, superseding `#3075` item 2).
- **Risk:** Waiting non-polling on an interactive `agy` herdr pane outside `drain` has no dedicated helper script.

### 7. Delete 4 zero-use or duplicate skills added since 2026-11-20 (`-1,197 lines, -15 files`)

- **Files:**
  - `session-retro/SKILL.md` (69L), `session-retro/retro.py` (214L), `session-retro/retro_test.py` (322L) — 605 lines, 3 files (added 2026-12-12).
  - `setup-python-deep-modules/` (7 files: `setup-python-deep-modules/SKILL.md` 115L, `setup-python-deep-modules/agents/openai.yaml` 5L, 4 template files 29L, `setup-python-deep-modules/templates_test.py` 147L) — 296 lines, 7 files (added 2026-12-16).
  - `which-skill/SKILL.md` (122L), `which-skill/references/phase-boundaries.md` (21L), `which-skill/skill_test.py` (79L) — 222 lines, 3 files (added 2026-12-12).
  - `prune-domain-docs/SKILL.md` (57L), `tests/prune-domain-docs.test.sh` (17L) — 74 lines, 2 files (added 2026-12-12).
- **Verified:** All four have **0** slash-command and **0** `Skill` tool invocations across 3,154 Claude sessions; `setup-python-deep-modules` and `prune-domain-docs` also have 0 mentions in 299 `agy` sessions (`session-retro` and `which-skill` have 1 `agy` audit/dev mention each). `session-retro` overlaps `~/src/second-brain-v2/.claude/scripts/retro.py` and `flow/harness_cost.py`; `prune-domain-docs` literally delegates to `grilling` and `domain-modeling`; `which-skill` duplicates the skill catalog already in system context; `setup-python-deep-modules`'s twin `setup-ts-deep-modules` is already `"off"`.
- **Replaces it:** Existing `/grilling` + `/domain-modeling`, `second-brain-v2` weekly retro + `flow/harness_cost.py`, and the harness's built-in skill list.
- **Risk:** Running a manual single-session transcript dump or wiring `import-linter` into a new Python repo uses ad-hoc prompting instead of a dedicated slash command.

### 8. Inline `tests/fixtures/section-references/` (160 files) and drop comment/quoted pointer extensions (`-1,023 lines net, -162 files`)

- **Files (1,243 raw lines, 163 files; replacement +220 lines, +1 file):**
  - `tests/fixtures/section-references/` — 160 tracked fixture files (934 lines), 86 of which were added since 2026-11-20.
  - `tests/section-references.test.sh` (136L) — spawns 88 separate `git init` + `python3` subprocesses in a bash loop.
  - `tests/section_sources.py` (114L) and `tests/section_quoted.py` (59L) — Class-check extensions (`#2597`, `#2694`) that parse Python/Rust/JS/shell comments, docstrings, and quoted prose strings for heading references.
- **Verified:** `tests/fixtures/section-references/` accounts for 8.4% of the repo's entire tracked file count. Zero production callers read `section_sources.py` or `section_quoted.py` outside `tests/check-section-references.py`.
- **Replaces it:** One `tests/section_references_test.py` (~220 lines) building Markdown cases in pytest `tmp_path` and testing `check-section-references.py` in-process for Markdown `§ Heading` links only.
- **Risk:** A stale `§ Heading` or quoted heading reference inside a code comment or docstring is no longer flagged automatically by CI.

### 9. Delete completed one-shot cron `flow/claude/pointer_reads.py` and its test (`-828 lines, -2 files`)

- **Files:** `flow/claude/pointer_reads.py` (333L), `flow/claude/pointer_reads_test.py` (495L).
- **Verified:** Built for ticket `#1413` on 2026-10-04 as a one-shot recount 14 days after `#1413` closed. It already ran on 2026-10-18, wrote its table into `docs/research/2026-10-04-claude-md-pointer-reads.md`, and deleted its own crontab line (`crontab -l` has no entry). Zero production callers in this repo or `~/src/` (only `.audit-ignore.md` mentions it).
- **Replaces it:** Nothing.
- **Risk:** Re-running the 2026-10-04 pointer-read experiment requires restoring the script from git history.

### 10. Remove 3 zero-firing or post-`#2912`-broken Claude hooks (`-583 lines, -7 files`)

- **Files:**
  - `flow/claude/hooks/name-slice-ask.py` (113L), `flow/claude/hooks/name-slice-ask.sh` (9L), `flow/claude/hooks/name-slice-ask.test.sh` (119L) — 241 lines, 3 files (added 2026-12-11).
  - `flow/claude/hooks/dirty-sha-stop.sh` (68L), `flow/claude/hooks/dirty-sha-stop.test.sh` (107L) — 175 lines, 2 files (added 2026-12-15).
  - `flow/claude/hooks/warn-ci-download.sh` (53L), `flow/claude/hooks/warn-ci-download.test.sh` (114L) — 167 lines, 2 files (added 2026-12-02).
  - Remove their entries from `flow/claude/settings.json`, `flow/agy/hooks.json` (`warn-ci-download`), and `flow/backup-sync.sh` `SUITES`.
- **Verified:**
  - `warn-ci-download.sh` runs on every `Edit|Write|MultiEdit` in both Claude Code and `agy` yet produced **0** real hook warnings across 3,154 Claude sessions in 18 days.
  - `name-slice-ask` fired in **0** production repos outside `agent-skills` (2 sessions total, one of which was its own `implement-2397` build worktree); all 64 `permissions.ask` rules in `settings.json` are `twitch-rules-scroller` OBS/`--main-monitor` commands, and serial `drain` after `#3074` has no concurrent slices.
  - `dirty-sha-stop.sh` fired in 3 sessions total, every entry in `~/.claude/dirty-sha-stop.log` (5 of 5) is a false positive on `flow/agy/settings.json`, and lines 46–50 source `worker-alert-lib.sh` which `#2912` deletes.
- **Replaces it:** Nothing (`ci-downloads/audit.py` still runs during `/all-audits`; `subagent-stop-hold.py` and `pre-report-gate.sh` guard worker stops).
- **Risk:** An interactive session can cite a commit SHA over a dirty tree without a Stop block, and an uncached download added to a workflow file waits until the next `/all-audits` run.

### 11. Refold 45 small ratchet-split test files outside `drain/` and `implement/` (`-540 lines est., -45 files`)

- **Files:** First-fit bin-packing under 18 KB (staying strictly below the 20 KB cap and excluding `fixtures/`, `testlib`, `# all.sh: repo-wide` suites, and files already in other cuts) across 9 fragmented test families not covered by `#3075` item 1:
  - `all-audits/*_test.py`: 31 → 17 files (`-14` files)
  - `multi-axis-code-review/review_ledger*_test.py`: 16 → 9 files (`-7` files)
  - `flow/mods/job-wake/hooks/*.test.ts`: 8 → 3 files (`-5` files; all 8 are under 10 KB, 37.9 KB combined)
  - `drain-board/board_*_test.py`: 11 → 6 files (`-5` files)
  - `multi-axis-code-review/witness-*.test.sh`: 8 → 4 files (`-4` files)
  - `flow/bin/job-run*.test.sh`: 9 → 6 files (`-3` files)
  - `flow/claude/hooks/block-footguns*.test.sh`: 5 → 2 files (`-3` files)
  - `test-audit/*.test.sh` (excluding `repo-wide` gates): 4 → 1 file (`-3` files)
  - `test-audit/*_test.py`: 4 → 3 files (`-1` file)
  - Conservative line cut: ~12 lines of duplicate `sys.path`/shebang/import preamble removed per folded file (`-540` lines).
- **Verified:** Every family was split by `#2517`–`#2837` ratchet commits or follow-up PRs; zero tests or assertions are removed.
- **Replaces it:** The same test cases grouped into fewer files under the existing 20 KB cap (or raise/exempt test files in `tests/check-file-size.py`).
- **Risk:** Merging small test files slightly reduces per-file pytest parallelism when a change touches only one narrow feature.

### 12. Delete 6 prose-pinning shell tests, 2 retired-string scans, and `tests/replay_selection.py` (`-521 lines, -9 files`)

- **Files:**
  - Prose-pinning `.test.sh` files that bypassed `test-audit --prose-gate` (which scans only `*_test.py`): `tests/setup-python-repo-data-sources.test.sh` (23L), `tests/setup-python-repo-no-hook-install.test.sh` (22L), `tests/setup-python-repo-no-vscode.test.sh` (20L), `tests/setup-skills-agree.test.sh` (41L), `tests/testing-guidance-agree.test.sh` (63L), `tests/flow-grill-first-step.test.sh` (39L) — 208 lines, 6 files.
  - Permanent whole-tree scans for long-retired strings: `tests/retired_engine_test.py` (136L, scans for `co`+`dex` retired 2026-12-05), `tests/no-testcmd-gate.test.sh` (61L, scans for `land.testcmd` retired 2026-11-14) — 197 lines, 2 files.
  - One-shot `#1955` measurement script: `tests/replay_selection.py` (116L) — 0 callers anywhere, result already recorded in `.audit-ignore.md`.
- **Verified:** Zero production callers outside `tests/all.sh`. All 6 prose shell tests assert literal English substrings in `SKILL.md` files contrary to `#1414` / `#1959`.
- **Replaces it:** Nothing (optionally extend `test-audit --prose-gate` to flag `*.test.sh` files that only grep `.md` files).
- **Risk:** A future edit to `setup-python-repo` or `setup-matt-pocock-skills` prose is checked by review rather than a fixed-string grep test.

### 13. Delete uninstalled `all-audits` scheduled-audit subsystem and third Node quota gate (`-488 lines, -6 files`)

- **Files:** `all-audits/scheduled.py` (201L), `all-audits/scheduled_test.py` (231L), `all-audits/quota_gate.mjs` (37L), `all-audits/scheduled.json` (1L), `flow/systemd/scheduled-audit.service` (10L), `flow/systemd/scheduled-audit.timer` (8L). Remove its link block in `flow/install.sh` and mentions in `all-audits/SKILL.md`.
- **Verified:** Added 2026-12-12 (`#2429`). `systemctl --user list-timers --all` shows `scheduled-audit.timer` is not installed or enabled; `~/.local/share/all-audits/.scheduled/` holds only a 0-byte `lock` file from Dec 13 with zero completed audits; `all-audits/scheduled.json` lists only `~/.agents/skills`; all transcript hits for `scheduled.py` and `quota_gate.mjs` come from `agent-skills` build/test worktrees. `quota_gate.mjs` adds a third quota-gate implementation in Node.js reaching across repos into `~/src/research-queue/plan.ts`.
- **Replaces it:** Hand-run `/all-audits` sweeps (which actually ran in 89 Claude sessions and 121 `agy` sessions).
- **Risk:** Unattended hourly leftover-quota audit runs are unavailable unless re-added and enabled in systemd.

### 14. Delete dead `flow/agy/hooks/worker_dirty_stop.py` and its test (`-411 lines, -2 files`)

- **Files:** `flow/agy/hooks/worker_dirty_stop.py` (201L), `flow/agy/worker_dirty_stop_test.py` (210L). Remove its `Stop` hook block from `flow/agy/hooks.json`.
- **Verified:** Explicitly excluded from `#2912`. `WORKER_BRIEF_RE` (`worker_dirty_stop.py:27–30`) matches only quoted `--controller "<name>"`, which `flow/lane/src/bin/implement_dispatch/brief.rs:142` emits exclusively for pane workers (subagent workers receive unquoted `--controller subagent`). `~/.gemini/worker-dirty-stop.log` contains zero production firings (only one pytest temp-dir entry from 2026-12-10).
- **Replaces it:** Nothing (`pre-report-gate.sh` inside `pr_tail.py` already blocks dirty trees before a PR opens).
- **Risk:** An `agy` pane worker stopped manually with uncommitted edits before opening a PR is no longer nagged by a Stop hook once pane workers are gone anyway.

### 15. Delete obsolete Orca retirement check `flow/bin/orca-gone` and its test (`-353 lines, -2 files`)

- **Files:** `flow/bin/orca-gone` (104L), `flow/bin/orca-gone.test.sh` (249L).
- **Verified:** Zero callers anywhere in `agent-skills`, `~/src/`, or `~/.local/bin/`, and 0 invocations in 3,154 Claude sessions. Orca was retired in September 2026 (`#728`).
- **Replaces it:** Nothing.
- **Risk:** Reintroducing the retired word `orca` outside `docs/research/` is no longer checked by a standalone script.

### 16. Fold `flow/mods/tmp-redirect/` TypeScript mod into `block-footguns.py` (`-238 lines net, -4 files`)

- **Files (268 raw lines, +30 lines replacement):** `flow/mods/tmp-redirect/.claude-plugin/plugin.json` (5L), `flow/mods/tmp-redirect/hooks/hooks.json` (1L), `flow/mods/tmp-redirect/hooks/register.ts` (144L), `flow/mods/tmp-redirect/hooks/register.test.ts` (118L).
- **Verified:** `tmp-redirect` is active (61 Claude sessions, 138 hits), so the rule earns its keep — but its implementation is a standalone TypeScript mod with a 60-line hand-rolled shell lexer that runs only in Claude Code (never in `agy`). `flow/claude/hooks/block-footguns.py` already runs on every `Bash` / `run_command` call in both Claude Code and `agy` (via `claude_hook_adapter.py`) with a tested shell tokenizer (`footgun_tokenize.py` / `footgun_shell.py`).
- **Replaces it:** One ~30-line check inside `block-footguns.py` reusing `footgun_shell.scan_commands`, which also extends the `/tmp` redirect guard to `agy`.
- **Risk:** A subtle redirection form handled by the TypeScript lexer must be covered by unit tests in `block-footguns.test.sh` during the port.

### 17. Fold 22 small single-reader and ratchet-split Markdown files into parent docs (`-176 lines est., -22 files`)

- **Files (1,197 raw lines; prose stays in parent docs, cutting ~8 lines of header/pointer boilerplate per folded file):**
  - `polish-audit/`: `lens-docs.md` (23L), `lens-siblings.md` (29L), `lens-tooling.md` (22L), `lens-users-read.md` (22L), `live-layer.md` (24L) → fold into `polish-audit/lens-rules.md` / `SKILL.md` (`-5` files).
  - `implement/references/`: `controller-variants.md` (63L), `slice.md` (61L), `dispatch.md` (100L), `merge-seam.md` (174L), `visual-prs.md` (109L) → after `#2912`/`#3074` prune pane/controller prose, fold into `implement/SKILL.md` and `implement/references/merge.md` (`-5` files).
  - `all-audits/`: `all-audits/harness/FINDING-BACKENDS.md` (35L, read only by `GRILLING.md`), `all-audits/references/backends.md` (40L), `all-audits/references/triage.md` (32L, read only by `SKILL.md`) → fold into `all-audits/harness/GRILLING.md` and `all-audits/SKILL.md` (`-3` files).
  - `teach/`: `LEARNING-RECORD-FORMAT.md` (46L), `MISSION-FORMAT.md` (31L), `RESOURCES-FORMAT.md` (32L) — all read only by `teach/SKILL.md` (138L; combined 247L) (`-3` files).
  - `drain/`: `AGY.md` (57L) and `HOST.md` (22L) → fold into `drain/CONTRACT.md` (`-2` files).
  - `flow/claude/`: `controller-recovery.md` (67L) and `herdr-config.md` (71L), both read only by `OPERATIONS.md` (split out solely by `#2826` for the 20 KB cap; post-`#2912` `OPERATIONS.md` fits whole) (`-2` files).
  - `docs/agents/path-references.md` (63L, 0 non-test callers) → fold into `docs/agents/section-references.md` (`-1` file).
  - `fresh-eyes/VERIFY.md` (74L, read only by `fresh-eyes/SKILL.md` 110L; combined 184L) → fold into `fresh-eyes/SKILL.md` (`-1` file).
- **Verified:** Every listed file has 0 or 1 non-test reader (or is a `#2531`/`#2826` ratchet split of one parent doc). None are `@`-imported by `CLAUDE.md`, so the 1,100-word always-on budget is unaffected.
- **Replaces it:** Sections inside each tool's parent Markdown file.
- **Risk:** Sessions reading a parent doc load slightly more text per read when only one sub-section applies, and `OPERATIONS.md` or `implement/SKILL.md` may need a kept-whole line if still near 20 KB.

---

## Rules and process that generate files and tickets (Lens 2)

Six written rules drove most of the 921 → 1,898 file jump and 609 issues created between 2026-11-20 and 2026-12-20:

| Rule | Where it lives | Tickets (Nov 20–Dec 20) | Git commits & files produced | What to change |
|---|---|---:|---|---|
| **20 KB file-size ratchet** | `docs/agents/ratchet.md`, `tests/check-file-size.py`, `tests/ratchet_ticket.py`, `AGENTS.md` § Deploy | 73 (63 `Ratchet:`) | 69 split commits (+374 added, **351 still tracked** — 35% of all new files in 30 days) | Keep the reformed cap (`.out-of-scope/delete-file-size-ratchet.md`), but exempt or raise the cap for test files so suites stop fracturing into 3–8 KB fragments. |
| **Correctness `Class check:` filing** | `multi-axis-code-review/briefs/correctness.md`, `implement/references/review.md:70` | 29 | 8+ commits adding **59 still-tracked files** (14 `# all.sh: repo-wide` meta-linters + 42 section-ref comment fixtures) | Drop the auto-file mandate; require a second real occurrence in the repo before adding a repo-wide static check. |
| **Review `moved` finding filing** | `implement/references/review.md:58–65` | 116 | Feeds continuous follow-up tickets and new guards/tests | Keep `moved` only for concrete defects; stop moving style or hypothetical hardening items onto new tickets. |
| **Research note before chat + `/fresh-eyes` to `docs/research/`** | `flow/RULES.md` § Work, `fresh-eyes/SKILL.md` | 50 (`fresh-eyes` / Gemini reviews) | 73 files added under `docs/research/` (62 still tracked; 64 total notes have 0 links anywhere) | Keep architectural/reference notes in `docs/research/`; drop one-off probe notes once their ticket lands, or keep scratch probes in `.scratch/`. |
| **Weekly digest / retro ticket routing** | `session-retro/SKILL.md`, `docs/agents/friction-log.md`, `second-brain-v2` `/digest` | 51 (digest/retro) | Generates hooks, guards, and new skills from single-week friction | Require `harness_cost.py` firing/cost evidence before converting a friction entry into a new hook or skill. |
| **`all-audits` audit records** | `all-audits/SKILL.md`, `all-audits/scheduled.py` | 51 (audit/sweep) | Added 6 new audit skills since Nov 20 (92 files, 9,147 lines) | Keep sweeps hand-run; delete uninstalled `scheduled.py` (Cut 13) and avoid adding single-pattern audits with dedicated hooks. |

---

## New skills since 2026-11-20 — transcript usage audit (Lens 1)

Counts across 3,154 Claude Code top-level sessions (`~/.claude/projects/*/*.jsonl`) and 299 Antigravity sessions (`transcript.jsonl`). "Path/cmd" includes build/test sessions in `agent-skills` worktrees, so slash/`Skill` tool counts separate actual invocations from development work.

| Skill (added since Nov 20) | Files | Lines | Claude slash | Claude `Skill` tool | Claude path/cmd | `agy` mentions | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| `drain-board` | 31 | 6,748 | 2 | 0 | 8 | 2 | **Keep** (live browser UI; refold tests in Cut 11) |
| `performance` | 24 | 2,607 | 3 | 0 | 10 | 6 | **Keep** (part of `all-audits`) |
| `ci-downloads` | 11 | 2,059 | 1 | 0 | 14 | 5 | **Cut hook** (`warn-ci-download` 0 real firings, Cut 10); audit skill marginal |
| `polish-audit` | 15 | 1,774 | 4 | 0 | 31 | 17 | **Keep** (active; fold 5 tiny lens `.md` files in Cut 17) |
| `fresh-eyes` | 8 | 1,627 | 0 | 1 | 18 (`fresh_eyes.py`: 28) | 29 | **Keep** (active; fold `VERIFY.md` in Cut 17) |
| `dependencies` | 16 | 1,260 | 8 | 0 | 8 | 14 | **Keep** (active in `all-audits`) |
| `solve-guide` | 8 | 1,146 | 0 | 0 | 22 (+16 refs in `sudoku-kit`) | 3 | **Keep** (active puzzle workflow) |
| `orphan-files` | 16 | 908 | 3 | 0 | 8 | 4 | **Keep** (active in `all-audits`; overlaps JS `knip` file check in `dead-code`) |
| `session-retro` | 3 | 605 | 0 | 0 | 4 (dev only) | 1 | **Cut** (Cut 7 — 0 real runs, duplicates `~/src/second-brain-v2/.claude/scripts/retro.py`) |
| `mechanism-audit` | 10 | 539 | 6 | 0 | 11 | 5 | **Keep** (active in `all-audits`) |
| `setup-python-deep-modules` | 7 | 296 | 0 | 0 | 0 | 0 | **Cut** (Cut 7 — 0 runs; twin `setup-ts-deep-modules` is `"off"`) |
| `which-skill` | 3 | 222 | 0 | 0 | 2 (dev only) | 1 | **Cut** (Cut 7 — 0 real runs, duplicates built-in skill list) |
| `sp-link` | 2 | 181 | 0 | 1 | 1 | 0 | **Keep** (companion to `sm-link`, 28 sessions) |
| `prune-domain-docs` | 1 | 57 | 0 | 0 | 0 | 0 | **Cut** (Cut 7 — 0 runs, delegates to `grilling` + `domain-modeling`) |

---

## Parallel implementations across the repo (Lens 5)

1. **Five shell command lexers in three languages:** `flow/claude/hooks/footgun_tokenize.py` + `footgun_shell.py` (Python, 383L, also used by `git-guard-read.py`), `flow/claude/hooks/command-scan-lib.sh` (Bash/AWK, 91L, used by `block-dangerous-git.sh` and `teach-lib.sh`), `flow/mods/tmp-redirect/hooks/register.ts` (TypeScript, 144L — Cut 16 collapses this into `block-footguns.py`), `ci-downloads/shellscan.py` (Python, 438L), and `flow/bin/job-run-checks.sh` (Bash, 117L).
2. **Rust vs. Python re-implementations of the ticket grammar and run-file reader:** `flow/lane/src/ticket_body.rs` (112L) explicitly re-implements `implement-spec/body_grammar.py` (280L) with the comment *"a change to one is a change to both"*. `flow/lane/src/bin/implement_dispatch/base/blockers.rs` (158L), `caps.rs` (322L, also holding `SESSION_CAP = 28` beside `box_caps.py`'s `PROCESS_CAP = 28` and `SPEC_RUN_CAP = 8` which dies with `#3074`), and `flow/lane/src/bin/merge_cleanup/runs.rs` (154L) re-implement `implement-spec/runfile.py` (`run_schema.py` / `run_store.py`) in Rust even though `flow/lane/src/` already invokes `python3` in 6 call sites (including `runs.rs:134,145` calling `runfile.py` to write). Not counted in `net:` because collapsing Rust reads onto Python trades startup speed and warrants its own decision.
3. **Five Claude Code JSONL transcript readers:** `flow/claude/pointer_reads.py` (333L — dead, Cut 9), `session-retro/retro.py` (214L — unused, Cut 7), `flow/harness_cost.py` (466L — kept for `digest.py`), `multi-axis-code-review/ledger_costs.py` + `ledger_harvest.py` (773L — live ledger), and `flow/claude/hooks/restart_reprompt.py` (234L — live hook), plus `dirty-sha-stop.sh` (68L — Cut 10). Open issue `#2967` tracks unifying the remaining live readers.
4. **Two workspace/claim dispatchers (`drain/drain_host.py` vs. `implement-dispatch`):** `drain/drain_host.py:36–118` duplicates `implement-dispatch`'s `info/exclude` edit, claim locking, GitHub relabeling, `git worktree add`, `branch.<branch>.forkpoint` write, and `scratch_run.py install` solely to hand a spec parent to a hosted `/implement-spec` controller; `#3074` makes all four functions dead (noted in Cut 3).
5. **Three quota/usage gates:** `multi-axis-code-review/claude-usage-gate.py` (103L, Claude 5h/7d gate), `implement/gemini-usage-gate.py` (288L, Gemini gate + statusline cache writer), and `all-audits/quota_gate.mjs` (37L, Node bridge into `~/src/research-queue/plan.ts` for the uninstalled scheduled-audit timer — Cut 13 removes this third gate).
6. **Two PR-settle / merge-check wrappers:** `implement/pr_tail.py` (360L, worker-side PR creation + settle) and `drain/drain_merge.py` (412L, merger-side settle + CI rerun + seam + visual check) both call `implement/pr_settle.py` rather than duplicating settle logic; they serve different actors and stay separate.

---

## Keep

Things that look like bloat or have low transcript counts, but earn their place:

- **`flow/bin/nvbroadcast-mcp-wait`, `flow/bin/windows-session-exec`, and `flow/bin/mcp-exit-log` (587 lines, 6 files):** Low Bash transcript counts because Claude Code invokes them as MCP server commands from `~/.claude.json` (all three are wired live there). They fix real WSL2 session-0 desktop interop failures and Windows boot races for NVIDIA Broadcast and Windows MCP servers.
- **`flow/harness_cost.py` and `flow/harness_cost_test.py` (886 lines, 2 files):** Only 1 Claude session ran it by hand, but `~/src/second-brain-v2/.claude/scripts/digest.py:51` runs it automatically every week and its refusal/churn metrics are how hook bloat gets caught.
- **`rules-wanted-<n>.jsonl` sidecars in `multi-axis-code-review/`:** Zero readers exist inside `agent-skills`, which makes the 388 sidecar files look orphaned, but `~/src/second-brain-v2/.claude/scripts/retro.py:463` and `digest.py:338` actively consume them every Sunday.
- **High-signal hooks that actually fire in production repos:** `flow/claude/hooks/block-dangerous-git.sh` (611 sessions), `wrap-background-jobs.sh` (1,824 sessions), `teach-merge.sh` (1,689 sessions), `teach-process-kill.sh` (809 sessions), `teach-filing.sh` (109 sessions), `teach-visual.sh` (86 sessions), `flag-masked-exit.sh` (86 denied sessions), `warn-cwd-drift.sh` (52 sessions), `block-footguns.py` (35 sessions), and `flow/mods/agent-model/` (enforces explicit subagent model tiers on `Agent` calls, preventing accidental Fable inheritance).
- **`flow/claude/hooks/subagent-stop-hold.py` and `flow/claude/hooks/restart_reprompt.py`:** Both are 4 days old (added 2026-12-16). `subagent-stop-hold.py` already fired in 3 real sessions (`agent-skills`, `penpa-edit`) and is the subagent replacement for the pane stop hooks `#2912` deletes. `restart_reprompt.py` has no state directory yet only because the WSL VM uptime is 4 days 22 hours (no reboot since install).
- **Tiny pointer docs in `flow/claude/` (`QUOTA.md` 5L, `DRILLS.md` 8L, `RESEARCH-FIRST.md` 9L, `SYMPTOMS.md` 13L):** These look like trivial micro-files, but each is a deliberate read-on-demand target that keeps the always-on `CLAUDE.md` under its 1,100-word progressive-disclosure budget (`flow/claude/rules/instruction-files.md`).
- **`flow/backup-sync.sh` and its tests:** Runs on `SessionStart` to back up `flow/agy/settings.json` (since `agy` replaces symlinks with regular files on every write, `#2413`) and commits live changes to `flow/claude/settings.json` only after its suites pass.
- **`common/agy_session.py` vs. `common/agy_audit.py`:** Two headless `agy` launchers look redundant, but `agy_session.py` manages size-capped multi-message `stream-json` sessions (`fresh-eyes`) while `agy_audit.py` launches long single-call `-p --mode accept-edits` audit runs (`all-audits`, `drain`), and both share `agy_session.launch_env`.
- **Active new user-facing tools:** `drain-board/` (31 files, 6,748 lines; live local board actively iterated on 2026-12-19 in `#3046`), `fresh-eyes/` (28 Claude / 29 `agy` sessions), `solve-guide/` (22 Claude sessions and 16 references in `~/src/sudoku-kit`), `sp-link/` (companion to `sm-link`), and `landed/` + `refresh-landed.sh` (actively maintains `~/.claude/landed.html`, 4.6 MB, updated on push).
- **Core repo-wide gates in `tests/`:** `check-ruff.py`, `check-shellcheck.py`, `check-always-on.py`, `permission_flag_test.py`, `check-section-references.py` (Markdown headings only, after Cut 8), and `check-file-size.py` (kept per `.out-of-scope/delete-file-size-ratchet.md`, narrowed for test files as recommended in Lens 2).
