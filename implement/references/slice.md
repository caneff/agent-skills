## A slice

**A slice runs no review wave** (#1457, ruling 6y). A slice is a ticket whose
branch dispatch recorded on a spec's integration branch:
`git config branch.implement-<n>.base` reads `spec-<p>`, and the brief says
so. The spec is reviewed once on `spec-<p>` after its last slice lands, so a
slice keeps `implement/SKILL.md` § Build: TDD with mutation and reuse before
writing. Then it does
two things. It runs the one-call revalidation,
`job-run --name seam-<n> -- python3 ~/.agents/skills/implement/revalidate.py`
with the flags of `review.md` § Review step 3, which for a slice merges
`origin/spec-<p>` in and runs what
`selector_check.py command --root . --slice --base origin/spec-<p>`
prints as its one suite run (none in a repo that declares its CI, below):
the repo's `Slice` command when it declares one (below), else the per-change
command. Its result is read as `review.md` § Review step 3 says, from
`job-run --status seam-<n>` and the job's progress file. `--base`
points the narrowed command's `--changed <ref>` at `origin/spec-<p>`, so the
run selects the slice's own changes and not what earlier slices landed there
(#1895). A command with no `--changed <ref>` runs as declared, as wide as it
is, and the resolver says so on stderr: a wider run than the slice alone,
never a narrower one. Then it opens its PR with `pr.md` § The PR's one call,
which passes `pr.md` § Before the PR step 5's pre-report gate.
No review wave, no `dispositions-<n>.jsonl`, and no
review row in the review ledger, not even a skip row: a skip row would read as
an ablated review in the escape count. Rows typed `worker-mutation`
(`implement/SKILL.md` § Build)
are not review rows and are still written. A slice's base is `origin/spec-<p>`
wherever `review.md` and `pr.md` diff or count from `origin/<default>` or the
reviewed sha: against the default branch a diff also holds every slice already
landed on `spec-<p>`. The merge check reads the same recorded key:
`fix-check.sh <n>` exits 0 on a slice branch with no review files, saying
`slice of spec-<p>, no review wave`, as long as `origin/spec-<p>` exists; a
key naming an integration branch that is gone is refused. It also reads the
base of any open PR from `implement-<n>` off GitHub and refuses one that does
not target `spec-<p>`. The pre-report gate's clean-tree, ancestor and
`.scratch/` checks still run.

**Under `drain`** (`drain/CONTRACT.md` § A spec parent) nobody reads the "PR up": `drain` checks the PR
itself and merges it into `spec-<p>`. A PR into any other base, or whose body lacks a
bare `Closes #<n>` line or a valid `Door:` line, is sent back once and then handed to
Chris. A question goes to Chris the same way, and no later slice starts until it is
settled.

**A repo whose CI runs the seam** (#2277) declares it in its seam section
(the line and its grammar: `implement-spec/references/closing-ticket.md`). For
a slice there, `command --slice` prints no command and says so on stderr: the
slice runs no local suite, the TDD loop's own runs
(`implement/SKILL.md` § Build) are all the local
running there is, and green CI on the PR's head is its gate. Its "PR up"
carries no `Seam run at:` and no `Extra run at:` line, since no run happened,
and a declared CI outranks a slice scope. A repo not declared keeps the local
run above, which the merge takes as its own
(`merge-seam.md` § The seam at merge). Both paths:
`implement-spec/references/merge-tail.md` § The slice gate.

**A slice scope** (#2066, #2601). A repo declares what a PR into `spec-<p>`
runs with the seam section's `**Slice**` key (grammar:
`implement-spec/references/closing-ticket.md`). `command --slice` prints that
command, which holds every scope run: run it whole. A sentence saying what a
slice "runs" declares nothing: no command prints it and no rule honours it.
Under a declared `Slice` key the slice runs no extra run, and its "PR up"
carries no `Extra run at:` line. The integration PR is the ordinary change: it
carries the full gate, extra runs included, once. The merge reads the key from
the base (`merge-seam.md` § The seam at merge).
A branch with no recorded base is an ordinary ticket, and a missing
dispositions file still fails it.
