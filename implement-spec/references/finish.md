# Finishing a run: the integration branch, the closing check, the review and the report

`implement-spec/SKILL.md` sends you here when the last slice has landed, when a
run stops, and before a one-slice spec's slice is dispatched (this file's
§ The closing check).

## The integration branch

A spec with more than one slice is built on its **integration branch**,
`spec-<n>`, and reaches the default branch in one PR (#1457, rulings 1a, 2a,
4y, 5y; ADR 0006). `implement-dispatch --spec <n>` pushes `spec-<n>` off
`origin/<default>`, or reuses an `origin/spec-<n>` already there (a typed run
gets the same from `--branch-only`,
`implement-spec/SKILL.md` § The dispatcher), and a dispatched run's
own workspace is on it. Each slice is dispatched onto it: its workspace
branches from `origin/spec-<n>`, and it builds with TDD, its narrowed seam and
the pre-report gate but no review wave (`implement/references/slice.md`). This
run merges each slice PR into `spec-<n>` by `implement/references/merge.md`
with its slice substitutions; a slice ticket stays open until the
integration PR closes it.

When the last slice has landed, steps 1–5 run in the `spec-<n>` worktree: a
run seated on the default branch runs each with `git -C <that worktree>`,
never on the default branch, where step 1's fast-forward would put unreviewed
slices on it.

1. **Keep current.** In that worktree, take in the slices first: they
   merged into `origin/spec-<n>` on GitHub, and the local `spec-<n>` stays
   where dispatch cut it until it does. Then merge `origin/<default>` in and
   push: `git fetch origin && git merge --ff-only origin/spec-<n> && git
   merge --no-edit origin/<default> && git push origin spec-<n>`, the block
   the closing check carries. Never a rebase: it rewrites the shas the
   dispositions name. A conflict is the fix round's first job.
2. **The closing check.** Generate and post its section (§ The closing check).
   Its end-to-end run is the one full run the spec owes besides the
   nightly backstop.
3. **One review.** Run the spec-level review (§ The spec-level review).
4. **One fix round.** This run is the spec's one fix worker, in its own
   workspace on `spec-<n>`: git refuses a second checkout of a branch a
   workspace already holds. It follows steps 2–3 of
   `implement/references/review.md`, with the spec number for `<n>`: every
   finding gets one disposition in
   `dispositions-<spec>.jsonl`, and the run is what
   `python3 ~/.agents/skills/implement/selector_check.py command --root .`
   prints from `spec-<n>`, with `origin/<default>` merged in again: the
   repo's per-change command, as
   `implement/references/review.md` § Review step 3 runs
   it, the narrowed run and not a full one. The pre-report gate runs the merge
   check on `spec-<n>` keyed on the spec number, so
   `fix-check.sh <spec> spec-<spec>` must exit 0 before the PR goes up.
5. **The integration PR.** Run step 1's block once more. Write its body, then
   open it from inside the `spec-<n>` worktree (`pr_tail.py` works on its
   current directory), whatever branch the run is seated on, with
   `python3 ~/.agents/skills/implement/pr_tail.py --title "<title>"
   --ticket <slice>... [--ticket <spec>] --body-file <path>`, one `--ticket`
   per `Closes` line. Never a bare `gh pr create`: it skips the `Door:` check,
   and the git guard refuses it from a worker workspace (#3067). The body is
   `implement/references/pr.md` § The PR's, keyed on the spec number, with a
   bare
   `Closes #<slice>` line for every slice and a bare `Closes #<spec>`, unless
   the spec stays open once it lands: then no `Closes #<spec>` (the closing
   check's `--keep-spec-open`). Its `Door:` line covers every slice:
   one-way when any slice's PR was. The hold falls here, not on the slices:
   `pr_settle.py --merge` merges a slice PR into `spec-<n>` whatever its door,
   and refuses this PR's `Door: two-way` over a slice PR that was not two-way,
   naming the slice PRs (#2503).
   Report it to this run's own controller as "PR up" in that section's
   shape, with `fix-check.sh <spec> origin/spec-<spec>` as the controller's
   merge check. The controller merges it unchanged by
   `implement/references/merge.md` § The merge, with step 5's check that each
   `Closes`
   issue closed; a `ready-for-human` spec hands Chris the merge line.

   **A spec with live checks: the integration PR is Chris's to merge**, and it
   is the one merge Chris makes for the spec. Any PR whose ticket carries a
   "Live check after merge" item — slice PRs included — writes `Door: one-way:
   a live check is owed after merge (#<ticket>, ...)`, whatever a revert could
   undo; the integration PR carries that line whenever the spec or any slice
   does. A slice PR into `spec-<n>` is never held for its door (#2503), and
   marking those slice PRs one-way lets `pr_settle.py --merge` refuse a
   `Door: two-way` integration PR mechanically too. On the integration PR,
   `pr_settle.py --merge` exits 4 for a session controller and `drain` alike:
   a session controller follows `implement/references/merge.md` § The merge,
   handing Chris the merge and deploy lines only and cleaning up after he
   merges; `drain` follows `drain/CONTRACT.md` (it hands Chris the cleanup
   line too, since no session stays open to wake on his merge).

A one-slice spec gets no integration branch (ruling 3a): its slice branches
from and lands on the default branch with its own review wave, as a lone
ticket does.

## The closing check

The spec has no ticket of its own for it. Once the last slice has landed on
`spec-<n>`, this run generates the closing-check section for the integration
PR with [`closing_ticket.py`](../closing_ticket.py) and posts it as a comment on
the spec issue (`gh issue comment <spec> --body-file`), so the review and the
fix round read it with the spec. The end-to-end test runs there, at the seam
on `spec-<n>` merged with current `<default>`. A one-slice spec has no
integration PR: `--one-slice` makes a section for that slice's body, appended
before it is dispatched (`gh issue edit`), with no spec-level review, since
the slice's own review wave is the review. The generator refuses to omit two
things a worker left to write the section on its own would otherwise have to
invent:

```
python3 implement-spec/closing_ticket.py <repo-root> <spec> --surface <what> [--surface <what>]...
python3 implement-spec/closing_ticket.py <repo-root> <spec> --no-surface
python3 implement-spec/closing_ticket.py <repo-root> <spec> --one-slice --no-surface   # one-slice spec
```

A spec that stays open once it lands takes `--keep-spec-open`: the section
then forbids `Closes #<spec>` and still requires the slices' lines. Pass it
only when the spec's body rules that outright, or the run's outcome is
already a miss. A conditional miss ruling ("if the target is not met, keep it
open") is unknown when the section is generated, before the end-to-end result
exists: generate the default section, and amend the section and the PR body
by hand if the run then misses. The run file records no ruling, so the
controller reads the spec and passes the flag; nothing else carries it.

`<default>` is read off the repo's `origin/HEAD`, or given with `--default`;
the generator refuses rather than assume `main`.

- It names the repo's **end-to-end seam** and **what that seam is blind
  to** — from the repo's `## End-to-end seam` declaration, which outranks
  the exploration pass; the pass fills only what the declaration omits, and
  where both are present and differ the generator refuses and names both. A
  seam with no stated blind spot is refused too: a green run at a seam that
  has drifted from the shipping surface is the failure this names.
- Where the spec has a **user-visible surface the seam cannot reach**, the
  section says so, and its acceptance carries **one open of the real thing**
  for each — checked in the shipping surface, not in the seam.

The declaration grammar and the evidence:
[`closing-ticket.md`](closing-ticket.md).

## The spec-level review

One wave, after the last slice lands and `origin/<default>` is merged in,
over `origin/<default>...spec-<n>` from this run's workspace on `spec-<n>`:
the three axes of `/multi-axis-code-review origin/<default>`. The integration
branch holds this spec's slices and merges of `<default>`, nothing else, so
the range is the review's own; the merge-sha list and the cherry-picked
comparison a spec landing slice by slice needed are gone.

The ticket text the review judges against is the spec and every slice,
bodies and comments, each rendered as `implement/SKILL.md` § The brief
renders a ticket. The findings sidecars, the review-ledger
rows and `dispositions-<spec>.jsonl` are all keyed on the spec number, so
the escape count attributes a later bug to the review that missed it. The
slices recorded no review rows at all, not skip rows.

## The closing report

A run ends with one report, and no sweep ticket: every valid review
finding was fixed in the PR that raised it, or moved onto the open ticket for
its component (`implement/references/review.md`), so no run carries findings
forward. It goes where a message for Chris goes
(`implement-spec/SKILL.md` § The dispatcher), and a run under `drain` leaves it
in its
pane. Before writing it, run `python3
~/.agents/skills/multi-axis-code-review/review_ledger.py
harvest`, which joins each
finding's outcome from the dispositions sidecars into the ledger. The report
carries two counts, **fixed** and **moved**,

```
python3 implement-spec/counts.py <run-id> --repo <primary checkout> --spec <n>
```

read from the spec's one `dispositions-<n>.jsonl`, naming each closed clump as
skipped: slices run no review wave and have no sidecar, so none is required per
slice, and a missing spec sidecar is refused (#1542). A one-slice spec has no
integration branch, so it drops `--spec`: its slice's own sidecar is the
record. The sidecars are found under the `--repo` checkout's cache directory,
never the cwd's, which is not always the target; `--repo` is refused unless it
is the run's recorded target. A sidecar that should exist and does not is
refused by number, never counted as zero: the worker writes it even when its
reviewers found nothing.

While an ablation runs (`docs/agents/ablations.md`, a section whose heading
ends `running`), the report also carries its escape table, read from the
ledger:

```
python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py escapes --repo-dir <primary checkout>
```

The table has one line per skipped component, with the number of PRs it was
skipped on and the escapes attributed to them. What decides the ablation, and
when, is that file's.

Before the report is written, run the shared run-close live step
(`implement-spec/references/run-close-live.md`, #2296) when the run merged
work into the default branch: it opens `scenes.html` and looks at every board
box, and the report carries its result. A run is not called green before it.
An integration PR held for Chris has not merged yet, so the step runs after
his merge (`implement/references/merge.md` § The merge).

The report also carries the **friction-log count**: the commits the run made
to the log
(`implement-spec/SKILL.md` § The friction log), counted with
`git -C ~/.agents/skills log --oneline --since=<run start> --grep='^friction:'`.
A run that stopped on two parks
(`implement-spec/references/rulings.md` § Parking and escalation) sends the same
report.
