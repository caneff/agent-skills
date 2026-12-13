## Review

One review wave, one fix round, then the seam (ADR 0004,
`docs/adr/0004-workers-fix-their-own-findings.md`). There is no re-review: the
seam is the convergence check.

**A slice runs none of this** (#1457): `git config branch.implement-<n>.base`
reads `spec-<p>` and the brief says so. A slice reads `slice.md` § A slice
instead of the steps below.

**The spec's own review** runs once on its integration branch, and its fix
round follows steps 2–3 below keyed on the spec number:
`implement-spec/SKILL.md` § The integration branch.

1. **Run the wave.** The three axes of `/multi-axis-code-review` —
   standards, spec and correctness, all three waited for
   (`multi-axis-code-review/SKILL.md` § Why separate axes, which says why
   the built-in `/code-review` is not run here; `/code-review low` only when
   the owner asks) — run in parallel on the same commit. The axes are
   subagents and return to you. Nothing is fixed until every reviewer you
   started has finished.

   `render-brief.py --spec` is passed the rendered ticket: body plus quoted
   comments, every ticket of a clump, rendered as in `implement/SKILL.md` § The brief. Write it
   with your file-write tool to its own file under `.scratch/`.

   Pass the reviewers every ruled or other-ticket item as settled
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

   A valid finding's `Class check:` line is filed too
   (`flow/claude/WORKFLOW.md` § Before filing a ticket).

   Fanning the fixes out: render with `fanout-brief.py` (`implement/SKILL.md` § Build),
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
   `pr.md` § The PR), one JSON object per line, one line per finding, joined to the finding
   by its `id` — `S1`/`P2`/`C3` from the axes' sidecars:

   - `{"id": "<id>", "outcome": "fixed", "sha": "<sha>"}`
   - `{"id": "<id>", "outcome": "moved", "ticket": <n>}`
   - `{"id": "<id>", "outcome": "disputed", "reason": "<why>"}`

   Write the file even when every reviewer found nothing: it is then empty,
   and its absence is not a clean review. One line per finding id; a changed
   disposition rewrites its line. Then bring the branch up to current
   `origin/<default>` with `git fetch origin && git merge --no-edit
   origin/<default>` (a merge, not a rebase: a rebase rewrites the shas the
   `fixed` dispositions name), and run what
   `python3 ~/.agents/skills/implement/selector_check.py command --root .`
   prints: the repo's per-change command, its `AGENTS.md` § End-to-end seam's
   `**Narrowed**` command, else its `**Seam**` (#1593). Green is the exit,
   red is fixed and rerun, and exit 75 is a deferral, not red (the end of this
   step). A non-zero exit of the resolver names what the section lacks: send
   it to the controller and run nothing on a guess. When, per the repo's
   `AGENTS.md` § End-to-end seam, the repo scopes the run for this kind of
   change, that scope governs instead of this default, and the default
   applies only when the section names none (Chris's ruling 2026-10-14,
   #1581). A scope is a sentence there that names the command or tests to
   run for a class of change, as sudokupad-art's "a puzzle update runs only
   that puzzle's tests"; a `**Narrowed**` line is the per-change command for
   every change no scope sentence names. A scope replaces the default; an
   **extra run** adds to it (#1898): a sentence there that says `extra run`
   (its grammar: `implement-spec/references/closing-ticket.md`) and names a
   command to run in addition to the selector or scope run when the change touches
   something (sudokupad-scripts' `npm run test:tampermonkey` on an `@version`
   header change). Run every extra run the diff triggers after that run, in
   the same checkout, and each must be green; each is named in "PR up" by its
   own `Extra run at:` line (`pr.md` § The PR), which is what lets the merge skip it
   (`merge.md` § The merge step 3). This is the ticket's one suite
   run, just before "PR up"; the merger runs the same command again on the PR
   merged into current `<default>` before it merges (`merge.md` § The merge step 3).
   The run is a parallel job (`implement/SKILL.md` § Control): set `TESTS_JOBS=<k>` on it and
   declare `<k>` cores before you launch. `tests/all.sh` caps an unset
   `TESTS_JOBS` in a linked worktree (#1808); a cap is not a declaration, and
   the run file charges zero until you write the record.
   `fix-check.sh <n>` (and the pre-report gate that runs it) checks the
   rest mechanically: every finding id in the three findings sidecars has
   exactly one disposition, every `fixed` sha is a commit on
   this branch past `origin/<default>`, every `moved` ticket is open and is not one this PR
   closes, and every review that ran left its sidecar beside its completion marker
   and its `review_ledger.py append` row, a skip row not counting
   (`multi-axis-code-review/SKILL.md` § 4). A review the ledger records as
   skipped needs no sidecar.

   **A run that exits 75 is a deferral** (#2038, `drain/SKILL.md` § The
   seam's exit codes): the command says "not now", such as a live step while
   OBS streams. Under every controller, a slice included: do not retry it, do
   not fix anything for it and run no extra run after it. Put the PR up with no
   `Seam run at:` line and, in its place, one bare line in both the PR body and
   "PR up": `Seam deferred at: <full 40-char sha> | <the run's last output
   line>`. A 75 before any test ran is accepted as it stands: the merge-time
   run is never skipped for such a PR and must exit 0 before anything merges.
   An extra run that exits 75 after a green run keeps `Seam run at:`, gets no
   `Extra run at:` line, so the merge runs it, and is named under Decisions
   made with its last output line.

No second pass. Commits after the wave are checked by the seam and by the
mechanical check, not re-reviewed; the PR body's last reviewed sha says where
review stopped.

After the run, read `pr.md` § Before the PR.
