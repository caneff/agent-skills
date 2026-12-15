## A slice

**A slice runs no review wave** (#1457, ruling 6y). A slice is a ticket whose
branch dispatch recorded on a spec's integration branch:
`git config branch.implement-<n>.base` reads `spec-<p>`, and the brief says
so. The spec is reviewed once on `spec-<p>` after its last slice lands, so a
slice keeps `implement/SKILL.md` § Build: TDD with mutation and reuse before
writing. Then it does
three things. It merges `origin/spec-<p>` in with
`git fetch origin && git merge --no-edit origin/spec-<p>`. It runs what
`python3 ~/.agents/skills/implement/selector_check.py command --root . --slice --base origin/spec-<p>`
prints as its one suite run (none in a repo that declares its CI, below), or
the scope the repo's seam section names for the change
(`review.md` § Review step 3),
exactly as an ordinary ticket does. `--base`
points the narrowed command's `--changed <ref>` at `origin/spec-<p>`, so the
run selects the slice's own changes and not what earlier slices landed there
(#1895). A command with no `--changed <ref>` runs as declared, as wide as it
is, and the resolver says so on stderr: a wider run than the slice alone,
never a narrower one. It passes `pr.md` § Before the PR step 5's pre-report
gate.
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

**A repo whose CI runs the seam** (#2277) declares it in its seam section
(the line and its grammar: `implement-spec/references/closing-ticket.md`). For
a slice there, `command --slice` prints no command and says so on stderr: the
slice runs no local suite, the TDD loop's own runs
(`implement/SKILL.md` § Build) are all the local
running there is, and green CI on the PR's head is its gate. Its "PR up"
carries no `Seam run at:` and no `Extra run at:` line, since no run happened,
and a declared CI outranks a slice scope. A repo not declared keeps the local
run above and the controller's rerun when the base moves
(`merge-seam.md` § The seam at merge). Both paths:
`implement-spec/references/merge-tail.md` § The slice gate.

**A slice scope** (#2066). A repo's seam section declares what a PR into
`spec-<p>` runs with the key `- **Slice**: \`<command>\`` (#2601, grammar:
`implement-spec/references/closing-ticket.md`), and `selector_check.py command
--slice --base origin/spec-<p>` prints that command: run it whole, since it
holds every scope run. A repo that still states the scope only as a sentence
saying what a slice "runs" has declared none: the command prints the ordinary
one, so the sentence reaches no worker. When a scope is named either way, the
slice runs that and no extra run, and its "PR up" carries no
`Extra run at:` line. The integration PR is the ordinary change: it carries
the full gate, extra runs included, once. A section that names no slice scope
leaves the slice on the ordinary rule above. The merge honours it
(`merge-seam.md` § The seam at merge: a slice under a slice scope runs no
extra run).
A branch with no recorded base is an ordinary ticket, and a missing
dispositions file still fails it.
