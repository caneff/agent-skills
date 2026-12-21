# Verification of the 2026-12-20 agy simplification review

Gemini Neon (agy) audited the repo at `130c45e1` and claimed `net: -29738 lines, -450 files` over 17 cuts plus rule changes (`docs/research/2026-12-20-agy-simplification-review.md`). Four read-only Claude Sonnet agents checked every cut against origin/main `68ece88c`, `~/src` (hidden `.claude/` included), `~/.claude.json`, crontab and `systemctl --user`; the controller re-checked the claims that decide a ruling. About -13,900 lines and -260 files survive. A re-review prompt for agy with these findings is at `.scratch/agy-rereview-prompt.md` (untracked); its answer goes to `docs/research/2026-12-20-agy-simplification-rereview.md`.

## Why the audit was wrong

- The prompt said "excluding tests" when hunting callers. It meant a file's own test does not count; agy dropped every test, so it missed other features' tests that run or import a file (cuts 3, 9, 10, 13).
- Claims about what code does were taken from names and docstrings, not function bodies (the #3072 retry loop, the prose gate's file walk, the shell tokenizer).
- "Unused" was measured by transcript invocations only: blind to notes found by grep or linked from issues, and to skills 8 days old. Rulings in GitHub issues were never searched (#2127, #2429, #3003).
- The `net:` header and biggest-first ranking reward the widest cut.

## Factual errors (checked)

- **#3072:** `drain/drain_work.py:245` already retries (`for attempt in (1, 2)`); on PR #3055 attempt 2 made a merge commit and the PR stayed DIRTY. `implement/pr_settle.py` uses one `UNKNOWN_SECONDS = 60` for the UNKNOWN wait and the "no check registered" error.
- **Cut 6:** open spec #3003 ships `implement/agy_wait.py` (user story 13, tests, live check); `flow/bin/job-run-checks.test.sh:50-61` runs it.
- **Cut 12:** `test-audit/audit.py:323` walks `*.test.sh`; the six shell tests pass because `audit_prose.py` `is_shell_prose_test` reads `git rev-parse --show-toplevel` as code.
- **Cut 16:** `footgun_tokenize.commands()` drops redirect targets; the fold nets about -100 lines, not -238.
- **Cut 8:** origin/main has 144 `§` pointers in code comments; #2597 was filed after the #2531 split broke such pointers.
- **Cut 7:** `session-retro` writes `docs/agents/friction-log.md`, read by second-brain-v2 `retro.py` and `flow/harness_cost.py` (ADR 0005). `which-skill` is the only map of skills marked `disable-model-invocation: true`, which the harness skill list omits.
- **Cut 3:** `tests/bare_assert_helper_test.py` and `tests/unmarked_helper_test.py` import `repo_scan`; `flow/lane/src/exploration.rs` runs on every slice dispatch (`run/gate.rs:102`); #2912 keeps the herdr count in `agents.py` (~330 lines overstated); `seat_box` wrappers convert failures to `LoopError`, which four callers catch.
- **Cut 9:** `tests/disclosure_levels_e2e_test.py` runs `pointer_reads.py`; `tests/spec_1730_e2e_test.py` lists it.
- **Cut 10:** `flow/agy/hooks_test.py` and `ported_hooks_test.py` depend on `warn-ci-download`; `tests/subagent_slice_e2e_test.py` depends on `name-slice-ask`; origin/main has 76 ask rules, not 64.
- **Cut 13:** `flow/install-host.test.sh`, `all-audits/driver.py` and three docs name the scheduled audit; it came from Chris's 2026-12-11 rulings (#2429).
- **Cut 2:** keeping `.skill-lock.json` entries is what keeps a deleted vendored skill deleted; #2127 keeps `setup-peacock-color`.
- **Cut 1:** 11 of the first 12 "unlinked" notes are cited in GitHub issues; only about 24 of 71 were checked.
- **Cut 4:** 7 of the 14 linters landed 2026-12-20, each with an incident chain; no ruff or shellcheck rule replaces any. The 16 suites cost about 128 CPU-s per narrowed run.
- **Cut 17:** many of the files have 3-12 readers; the 20 KB cap blocks most folds.
- **Lens 2:** the class-check mandate is removed by PR #3080. The ratchet split commits all landed 2026-12-13..17.

## Decisions pending (wait on agy's re-review)

1. **Cut 2, vendored skills:** delete the 17 "off" skills, set `implement-paper` and `jupyter-to-marimo` off and delete them; keep lock entries, overrides, `setup-peacock-color`, `extract-coding-standards`. About -5,900 lines, -61 files. Recommend take.
2. **Cut 5, retired Gemini and Codex review passes:** take as-is plus four test and three docstring edits; keep the `is_gemini` readers and `ledger_schema.py` types. About -2,165 lines. Recommend take.
3. **Amend #3074:** shrink `holds.py` to `LoopError` and `seat_box.py` to its two wrappers (keep the named exception), about -650 lines; fold `agents.py` into `witness_busy.py` after #3074, about -300; defer the exploration cut. Recommend take.
4. **Cut 8, narrower:** one pytest file in `tmp_path` replaces the 160 fixtures and the bash loop; keep the comment and quoted-text checks. About -150 files, -800 lines, 13 to 2 CPU-s. Recommend take.
5. **Small certain deletes:** `flow/claude/pointer_reads.py` (plus two test edits), `flow/bin/orca-gone`, `tests/retired_engine_test.py`, `tests/no-testcmd-gate.test.sh`, `tests/replay_selection.py` (plus the `tests/all.sh` comment), cut 1's five stray scripts and logs. About -1,900 lines. Recommend take.
6. **Cut 4, narrower:** delete `ledger_append_types_test.py` and `runfile_names_test.py`; fold the two 9-line `.test.sh` wrappers; make the poll and errexit pytest files cheaper. About -700 lines, 20-40 CPU-s. Recommend take.
7. **Cut 10, narrower:** delete `warn-ci-download` (fix the agy tests); `dirty-sha-stop` skips untracked files and `flow/agy/settings.json`; keep `name-slice-ask`. Recommend take.
8. **`agy_wait.py`:** take #3075 item 2; decide deleting the file with #3003. Recommend that.
9. **Amend #3072 (backlog):** a third attempt for a DIRTY result, or drain merges main itself; a separate `NO_CHECK_SECONDS` wait. Recommend take.
10. **Cut 13, scheduled audit:** delete (plus five references) or install. Reverses #2429. Recommend delete.
11. **Cut 7 (Chris ruled in part):** delete `which-skill` (Chris) and repoint `handoff/SKILL.md:10`; keep `prune-domain-docs` (Chris; run it after #3074); keep `session-retro`; re-check `setup-python-deep-modules` on 2027-01-12.
12. **Cut 12:** fix `is_shell_prose_test`, then delete the six prose-pinning shell tests. Recommend take.
13. **Cut 14:** delete `flow/agy/hooks/worker_dirty_stop.py` after #3074 and #3003. Recommend take.
14. **Skip:** cut 11 beyond #3075 item 1, the 20 KB cap exemption for tests, cut 16, cut 17 (polish-audit lens fold at most), Lens 5 (lexers ruled out in `.out-of-scope/unified-policy-engine.md`).

Ruled 2026-12-20 on PR #3081 (#2912): rulings 1-7 accepted (Settled comment on #2912); needs-info gate added to #3074; box-count follow-up #3083.

## Ruled 2026-12-20 on the re-review

Chris accepted every recommendation:

- **Take, as #3085:** the 18 vendored skills and `which-skill`; cut 5; the 160 section-reference fixtures, inlined; `pointer_reads.py`; `orca-gone`; `replay_selection.py`; fix `is_shell_prose_test` and delete the six prose-pinning `.test.sh` files; delete `ledger_append_types_test.py` and `runfile_names_test.py` and make the errexit and poll suites cheaper; delete the scheduled audit (reverses #2429); delete `tests/statusline_sweep_e2e_test.py` once its behaviour tests are covered beside the code, then the same check on the other spec-numbered `_e2e_test.py` files; fold `controller-recovery.md` into `OPERATIONS.md`.
- **Take, on #3074:** the `holds.py`, `seat_box.py` and `repo_scan.py` shrinks, `drain/SPEC.md`, the `drain_host.py` spec functions; then `worker_dirty_stop.py` after #3074 and #3003.
- **Take, as #3086:** `ponytail-audit/SKILL.md` per-cut caller, forced-edit and ruling checks, replacing "(excluding tests)". #3084 moved to backlog.
- **Keep:** the nine zero-citation research notes; hooks #2053, #2397, #2715; `retired_engine_test.py` and `no-testcmd-gate.test.sh`.
- **Skip:** the tmp-redirect fold (#1234), the 46-file test refold beyond #3075 item 1, the 10 Markdown folds.
- **Prune sweep:** `brain` is skipped.
