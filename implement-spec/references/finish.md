# Finishing a spec: the closing check, the review and the integration PR

You are the finish worker of spec `#<n>`. Every slice has landed on its
**integration branch**, `spec-<n>`, each by a PR of its own with no review
wave, and `drain` started you to get that branch into the default branch in
one PR (#1457, rulings 1a, 2a, 4y, 5y; ADR 0006, ADR 0010). `drain` merges the
PR and cleans up. Your brief names the spec, `--run <run-id>` and
`--clump <n>`.

**Your workspace** is the worktree you started in, on `spec-<n>` by your
brief's first step. A switch git refuses means another workspace holds the
branch: stop on that (below) and never build beside it.

**Whom you answer to.** Nobody reads your messages: `drain` reads the PR. Read
`~/.agents/skills/implement/references/controller-variants.md` § Controller
variants, its `drain` paragraph, for which question you decide yourself. For
one you cannot, a red closing check you cannot fix, or a step that was denied,
put no PR up: commit what you have, push `spec-<n>`, and end your turn with one
last line starting `Blocked:` that says what Chris has to rule. `drain` hands
the spec to him with its slices left as they are.

**Prompted to continue**, you start from what is already there: the closing
check's comment on the spec, the findings sidecars, `spec-<n>` on origin, and
the open PR, which `pr_tail.py` reuses. Redo none of it.

## The integration branch

1. **Keep current.** Merge the default branch in and push:
   `git fetch origin && git merge --ff-only origin/spec-<n> && git
   merge --no-edit origin/<default> && git push origin spec-<n>`, the block
   the closing check carries. Never a rebase: it rewrites the shas the
   dispositions name. A conflict is the fix round's first job.
2. **The closing check.** Generate and post its section (§ The closing check).
   Its end-to-end run is the one full run the spec owes besides the
   nightly backstop, except in a repo that declares `CI`
   (`implement-spec/references/closing-ticket.md`): there the section asks only
   for the new end-to-end test and the per-change command, and the integration
   PR's green CI is the full run.
3. **One review.** Run the spec-level review (§ The spec-level review).
4. **One fix round.** Follow steps 2–3 of
   `~/.agents/skills/implement/references/review.md` § Review, with the spec
   number for `<n>`: every finding gets one disposition in
   `dispositions-<spec>.jsonl`, and the run is step 3's one `revalidate.py`
   call from `spec-<n>`, which merges `origin/<default>` in again and runs the
   repo's per-change command, the narrowed run and not a full one. The
   pre-report gate runs the merge check on `spec-<n>` keyed on the spec
   number, so
   `fix-check.sh <spec> spec-<spec>` must exit 0 before the PR goes up. Then
   run `python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py
   harvest`, which joins each finding's outcome into the ledger.
5. **The integration PR.** Merge nothing more in: the merge takes step 4's run
   only at the head it covered. Write its body, then open it with
   `python3 ~/.agents/skills/implement/pr_tail.py --title "<title>"
   --ticket <slice>... --ticket <spec> --body-file <path>`, one `--ticket`
   per `Closes` line. Never a bare `gh pr create`: it skips the `Door:` check,
   and the git guard refuses it from a worker workspace (#3067). The body is
   `~/.agents/skills/implement/references/pr.md` § The PR's, keyed on the spec
   number, with a bare `Closes #<slice>` line for every slice and a bare
   `Closes #<spec>`: `drain` refuses a PR that leaves an open slice or the spec
   out. A spec that stays open once it lands (§ The closing check's
   `--keep-spec-open`) gets no `Closes #<spec>` and no `--ticket <spec>`;
   `drain`'s refusal then takes the PR to Chris, so when it prompts you for
   that line, say why it is missing and add nothing.

   Its `Door:` line covers every slice: one-way when any slice's PR was. The
   hold falls here, not on the slices: a slice PR merges into `spec-<n>`
   whatever its door, and the merge refuses this PR's `Door: two-way` over a
   slice PR whose `Door:` line is not two-way, naming the slice PRs (#2503). A
   slice with no `Door:` line holds nothing (#3229).

   End your turn with the "PR up" block of that section.

   **A spec with live checks: the integration PR is Chris's to merge**, and it
   is the one merge Chris makes for the spec. Any PR whose ticket carries a
   "Live check after merge" item — slice PRs included — writes `Door: one-way:
   a live check is owed after merge (#<ticket>, ...)`, whatever a revert could
   undo; the integration PR carries that line whenever the spec or any slice
   does. Marking those slice PRs one-way lets the merge refuse a
   `Door: two-way` integration PR mechanically too. `drain` then hands Chris
   the merge, deploy and cleanup lines (`drain/CONTRACT.md`).

A one-slice spec gets no integration branch and no finish (ruling 3a): its
slice branches from and lands on the default branch with its own review wave,
as a lone ticket does.

## The closing check

The spec has no ticket of its own for it. Generate the closing-check section
with [`closing_ticket.py`](../closing_ticket.py) and post it as a comment on
the spec issue (`gh issue comment <spec> --body-file`), so the review and the
fix round read it with the spec, then do what it asks. The end-to-end test runs
there, at the seam on `spec-<n>` merged with current `<default>` (the new
end-to-end test alone in a repo that declares `CI`, never the full seam). A
one-slice spec has no integration PR: `drain` posts its section, made with `--one-slice`,
on that slice before its worker starts, with no spec-level review, since
the slice's own review wave is the review. The generator refuses to omit two
things a worker left to write the section on its own would otherwise have to
invent:

```
python3 ~/.agents/skills/implement-spec/closing_ticket.py <repo-root> <spec> --surface <what> [--surface <what>]...
python3 ~/.agents/skills/implement-spec/closing_ticket.py <repo-root> <spec> --no-surface
python3 ~/.agents/skills/implement-spec/closing_ticket.py <repo-root> <spec> --one-slice --no-surface   # one-slice spec
```

A spec that stays open once it lands takes `--keep-spec-open`: the section
then forbids `Closes #<spec>` and still requires the slices' lines. Pass it
only when the spec's body rules that outright, or the run's outcome is
already a miss. A conditional miss ruling ("if the target is not met, keep it
open") is unknown when the section is generated, before the end-to-end result
exists: generate the default section, and amend the section and the PR body
by hand if the run then misses. Nothing records the ruling but the
spec, so read it before you pass the flag.

`<default>` is read off the repo's `origin/HEAD`, or given with `--default`;
the generator refuses rather than assume `main`.

- It names the repo's **end-to-end seam** and **what that seam is blind
  to** — from the repo's `## End-to-end seam` declaration. For a half it omits,
  pass `--seam` or `--blind-to` with what the repo's docs and CI run; when they
  name none, that is a `Blocked:` line for Chris. A value that differs from a
  declared one is refused, and so is a seam with no stated blind spot: a green
  run at a seam that has drifted from the shipping surface is the failure this
  names.
- Where the spec has a **user-visible surface the seam cannot reach**, the
  section says so, and its acceptance carries **one open of the real thing**
  for each — checked in the shipping surface, not in the seam.

The declaration grammar and the evidence:
[`closing-ticket.md`](closing-ticket.md).

## The spec-level review

One wave, after `origin/<default>` is merged in,
over `origin/<default>...spec-<n>` from your workspace on `spec-<n>`:
the three axes of `/multi-axis-code-review origin/<default>`, launched as
`~/.agents/skills/implement/references/review.md` § Review step 1 says. The
integration branch holds this spec's slices and merges of `<default>`, nothing
else, so the range is the review's own.

The ticket text the review judges against is the spec and every slice, one
`--ticket` each, the spec first,
bodies and comments, each rendered as `implement/SKILL.md` § The brief
renders a ticket. The findings sidecars, the review-ledger
rows and `dispositions-<spec>.jsonl` are all keyed on the spec number, so
the escape count attributes a later bug to the review that missed it. The
slices recorded no review rows at all, not skip rows.
