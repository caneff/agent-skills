## Review

One review wave, one fix round, then the seam (ADR 0004,
`docs/adr/0004-workers-fix-their-own-findings.md`). There is no re-review: the
seam is the convergence check.

**A slice runs none of this** (#1457): it reads `slice.md` § A slice, not the
steps below.

**The spec's own review** runs once on its integration branch, and its fix
round follows steps 2–3 below keyed on the spec number:
`implement-spec/references/finish.md` § The integration branch.

1. **Run the wave.** The three axes of `/multi-axis-code-review` —
   standards, spec and correctness, all three waited for
   (`multi-axis-code-review/SKILL.md` § Why separate axes, which says why
   the built-in `/code-review` is not run here; `/code-review low` only when
   the owner asks) — run in parallel on the same commit. The axes are
   subagents and return to you. Nothing is fixed until every reviewer you
   started has finished; a subagent worker receiving an early empty or
   waiting-on-background-work notice pauses as
   `multi-axis-code-review/SKILL.md` § 4 (*Wait for every axis*) says so its
   spawner can forward the stray report.

   **Launch it in one call**, from the workspace, after committing:

   ```
   python3 ~/.agents/skills/multi-axis-code-review/review_launch.py --ticket <n> [--ticket <m>] [--review-model pro|inherit]
   ```

   It runs the usage gate, fetches and captures the diff, reads every ticket
   named with its comments (the render of `implement/SKILL.md` § The brief),
   renders the three briefs and prints the three reviewer calls, each passed
   unedited. On `agy` (`ANTIGRAVITY_AGENT` set, or `--backend agy`), pass
   `--review-model` from the worker brief (`pro` or `inherit`; omitted
   refuses): `review_launch.py` runs `implement/gemini-usage-gate.py --percent`
   instead of `claude-usage-gate.py` (refusing on capped or `unknown`,
   honouring `claude-usage-gate-lift`) and prints three parallel
   `invoke_subagent` calls (`TypeName: "diff-reviewer"`, `Model: <model>`).
   Launch all three in parallel; `flow/agy/agents/diff-reviewer.md` and
   `implement/fix-check.sh` stay strict with no bypass. Do none of those steps
   by hand. Exit 20 is a capped axis: spawn none and stop the lane as
   `multi-axis-code-review/references/usage-limit.md` says. Exit 1 names what failed: fix it
   and run it again.

   Pass every ruled or other-ticket item as `--ruling "<text>"`
   (`multi-axis-code-review/SKILL.md` § 4's Settled decisions). A choice you
   made yourself goes as `--choice` and a check you ran as `--claim`, never as
   settled (`multi-axis-code-review/SKILL.md` § 4's *A "Settled decisions"
   block*).

2. **Fix every valid finding.** Every finding every reviewer returned gets
   exactly one disposition, one of three outcomes:

   - `fixed`: fixed in a commit of this PR. No size bar, no "adjacent" test,
     no leftover: a valid finding is fixed in the PR the review covers. One
     commit may fix several findings; the disposition names that commit's sha.
   - `moved`: the finding needs a design of its own, so it goes onto the open
     ticket for its component and the disposition names that ticket. Search
     open issues for the same file or component first and add the finding as a
     comment (`gh issue comment`), per
     `~/.agents/skills/flow/claude/WORKFLOW.md` § Before filing a ticket. An
     `in-progress` issue takes no finding, since its worker has already read
     it. Only when no open issue can take the finding does `/file-ticket` file
     one.
   - `disputed: <why>`: the finding is wrong or cannot occur, in a reason Chris
     can read. A finding whose failure cannot occur here is disputed under the
     reachability bar below, whatever its rating.

   Fanning the fixes out: render with `fanout-brief.py`
   (`implement/SKILL.md` § Build),
   `--finding` per id (#1620), never a hand-typed task.

   **The reachability bar.** Stated here once, applied before a finding is
   fixed or moved: its failure must be nameable in our environment — this box
   (WSL, one user, shared 32 cores), our repos (all SHA-1, all `caneff/*`), and
   the ticket and PR bodies people here actually write, not a constructed
   pathological input. A finding that fails the bar is
   `disputed: unreachable — <why>`, the why naming how that environment rules
   the failure out; a bare "unlikely" is not one.

   On a repo that is not Chris's (`flow/claude/WORKFLOW.md` § Gate 1),
   `/file-ticket` hands the command back instead of filing, so a `moved`
   finding has no ticket number there: the disposition is `disputed: needs
   its own design — filing command handed to the controller`, with the
   command in your "PR up" message (`pr.md` § Someone else's repo).

3. **Write the dispositions, then run the seam.** You write
   `~/.cache/agent-reviews/<repo>/dispositions-<n>.jsonl` (`<repo>` as in
   `pr.md` § The PR), one JSON object per line, one line per finding, joined
   to the finding
   by its `id` — `S1`/`P2`/`C3` from the axes' sidecars:

   - `{"id": "<id>", "outcome": "fixed", "sha": "<sha>"}`
   - `{"id": "<id>", "outcome": "moved", "ticket": <n>}`
   - `{"id": "<id>", "outcome": "disputed", "reason": "<why>"}`

   Write the file even when every reviewer found nothing: it is then empty,
   and its absence is not a clean review. One line per finding id; a changed
   disposition rewrites its line. Then commit and, **before the seam, on a plain ticket in your own repo**, open the
   draft so CI runs beside it (#3329):

   ```
   python3 ~/.agents/skills/implement/pr_tail.py --draft --title "<title>" --ticket <n> [--ticket <m>]
   ```

   It needs the body file of `pr.md` § The PR, written without the `Seam run at:`
   line, and runs the gate (clean tree, `fix-check.sh`) before it pushes. Exit 4
   means the repo runs no checks on its PRs: skip the draft and go on as before. A
   slice, a light ticket and someone else's repo never make this call. Then run the
   seam in one call:

   ```
   job-run --name seam-<n> -- python3 ~/.agents/skills/implement/revalidate.py --cores <k> [--run <run-id> --clump <n>]
   ```

   with `run_in_background: true` (on `agy`, `run_command` with
   `WaitMsBeforeAsync: 500`). Keep `job-run` on the line yourself: the
   script does not start it. It fetches, merges `origin/<default>` (a merge, not
   a rebase: a rebase rewrites the shas the `fixed` dispositions name), and
   runs what `selector_check.py command` prints: the repo's per-change command,
   the `**Narrowed**` command of its `AGENTS.md` § End-to-end seam, else its
   `**Seam**` (#1593). Its last line is the verdict: `Seam run at: <sha>`,
   `Seam deferred at: <sha> | <line>` (exit 75, not red: the end of this step),
   or red, which you fix, commit and run again with the same call (with a draft
   open, `git push` the fix first so CI follows it; the draft stays a draft and
   no "PR up" goes out until a green seam). A merge
   conflict is left in the tree: resolve it, commit, run it again. A resolver
   refusal names what the section lacks: send it to the controller and run
   nothing on a guess. Read the run's result from `job-run --status seam-<n>`
   and the job's own progress file (`~/.cache/agent-jobs/seam-<n>/progress`,
   which holds the verdict line), never from a log in the scratchpad: subagent
   workers share it, and a sibling's log reads as yours (#2920). A scope below
   is the same call with `--command '<command>'`, an extra run with `--extra
   '<command>'`, which runs on HEAD as it is, with no merge, so the seam's sha
   still names the tip. When, per the repo's `AGENTS.md` § End-to-end seam, the
   repo scopes the run for this kind of change, that scope governs instead of
   this default, and the default applies only when the section names none
   (Chris's ruling 2026-10-14, #1581). A scope is a sentence there that names
   the command or tests to run for a class of change, as sudokupad-art's "a
   puzzle update runs only that puzzle's tests"; a `**Narrowed**` line is the
   per-change command for every change no scope sentence names. A scope
   replaces the default; an **extra run** adds to it (#1898): a sentence there
   that says `extra run` (its grammar:
   `implement-spec/references/closing-ticket.md`) and names a command to run in
   addition to the selector or scope run when the change touches something
   (sudokupad-scripts' `npm run test:tampermonkey` on an `@version` header
   change). Run every extra run the diff triggers after that run, in the same
   checkout, and each must be green; each is named in "PR up" by its own `Extra
   run at:` line (`pr.md` § The PR), which is what keeps the merge from running it
   again. This is the ticket's one suite run, just before "PR up", and the
   merge takes it as its own while it is at the PR's head
   (`merge-seam.md` § The seam at merge): a commit after it means a new run,
   here or at the merge.
   The run is a parallel job (`implement/SKILL.md` § Control): `--cores <k>`
   sets `TESTS_JOBS=<k>`, and `--run <run-id> --clump <n>` (the brief's
   `--run`) declares those `<k>` cores before the command starts and closes the
   record after it. `tests/all.sh` caps an unset
   `TESTS_JOBS` in a linked worktree (#1808); a cap is not a declaration, and
   the run file charges zero until the record is written.
   `fix-check.sh <n>` (and the pre-report gate that runs it) checks the
   rest mechanically: every finding id in the three findings sidecars has
   exactly one disposition, every `fixed` sha is a commit on
   this branch past `origin/<default>`, every `moved` ticket is open and is not one this PR
   closes, and every review that ran left its sidecar beside its completion marker
   and its `review_ledger.py append` row, a skip row not counting
   (`multi-axis-code-review/references/sidecar.md`). A review the ledger records as
   skipped needs no sidecar.

   **A run that exits 75 is a deferral** (#2038, `drain/SKILL.md` § The
   seam's exit codes): the command says "not now", such as a live step while
   OBS streams. Under every controller, a slice included: do not retry it, do
   not fix anything for it and run no extra run after it. Put the PR up with no
   `Seam run at:` line and, in its place, one bare line in both the PR body and
   "PR up": `Seam deferred at: <full 40-char sha> | <the run's last output
   line>`. A 75 before any test ran is accepted as it stands: the merge
   makes the run for such a PR, and it must exit 0 before anything merges.
   An extra run that exits 75 after a green run keeps `Seam run at:`, gets no
   `Extra run at:` line, so the merge runs it, and is named under Decisions
   made with its last output line.

No second pass. Commits after the wave are checked by the seam and by the
mechanical check, not re-reviewed; the PR body's last reviewed sha says where
review stopped.

After the run, read `pr.md` § Before the PR.
