## The seam at merge

The seam rerun, skip and extra runs of `merge.md` § The merge step 3. "Step 2"
and
"step 3" below are that list's steps.

GitHub's CLEAN is a textual-merge verdict, not a test verdict, and
two PRs sharing no file each pass their own gate and can break `<default>`
together even though neither PR's own gate saw the other's change (#1145).
So before the merge, run the worker's per-change command
(`review.md` § Review step 3)
again on the PR merged into current `origin/<default>`. The step runs no
full seam: the nightly backstop is the only full run, and a breakage the
narrowing missed surfaces there (#1592). From the primary checkout, after
`git fetch origin`, with `<state>` an absolute path under `.scratch/`,
outside the worktree the run reads:

```
git worktree add --detach <absolute path under .scratch/> origin/<default>
cd <that path> && git merge --no-edit <headRefOid> \
  && cmd=$(python3 ~/.agents/skills/implement/selector_check.py command --root . --rev origin/<default> --base origin/<default>) \
  && { python3 ~/.agents/skills/implement/selector_check.py list --root . --rev origin/<default> --base origin/<default> --state <state>; listed=$?
       sh -c "$cmd"; ran=$?
       [ "$listed" != 0 ] || python3 ~/.agents/skills/implement/selector_check.py comment --root . --rev origin/<default> --base origin/<default> --state <state> --pr <pr> --repo <owner/name>
       (exit "$ran"); }
```

Under the scope rule of `review.md` § Review step 3, a scope the repo's
`AGENTS.md` names for this kind of change is the run, in place of the
whole `{ ...; }` group; otherwise it is what `selector_check.py command`
prints. `--rev` reads the section from `origin/<default>`, not the merged
tree, so a PR that edits its own seam section does not choose the command
that gates it. A non-zero exit from the resolver names what the section
lacks, and the chain stops there before anything runs: tell Chris and
merge nothing on this step's say-so. State the run's worker and core
count in your status line before you launch it. The controller merges
only on green. A merge conflict or a red run blocks the merge: send the
worker the failure to fix, and its next "PR up" restarts at step 2, so the
fix is read and re-run like any other commit.

**Say whose red it is** (#2622). Before you send a red run back, save its
output to a file and, from the primary checkout, run

```
python3 ~/.agents/skills/drain/main_red.py --root . --main origin/<default> --head <headRefOid> --command "$cmd" --log <that file>
```

It runs the same command on main with the PR's paths marked as changed and
prints which failures are `already red on main` and which are `red only on the
PR` (`drain/CONTRACT.md`). Send that line with the failure; a red on main is
not the worker's to fix, so tell Chris. It changes no verdict: a red PR does
not merge.

**An exit 75 is not red** (#2038): the run, or an extra run below, said
"not now" (`drain/SKILL.md` § The seam's exit codes). Never send the PR
back to the worker for it. Leave the PR open and unmerged, tell Chris
`deferred: <the run's last output line>`, and rerun this step once the
cause that line names has cleared.

Remove the worktree
after the last run that needs it (the extra runs below) with `git worktree
remove --force`, since a conflicted merge leaves it dirty.

**Extra runs** (#1898). An extra run is defined in
`review.md` § Review step 3: a
command the repo's seam section names to run in addition, never a
replacement for the selector or scope run above. After that run goes
green, read the PR's changed files (`gh pr diff <pr> --name-only`)
against each such sentence in the section as read from `origin/<default>`
(the `--rev` rule), and run every extra run it triggers in the same
worktree. A red extra run blocks the merge as a red selector run does.
Remove the worktree only after the last of them. The skip rule below skips
an extra run the worker's report vouches for, and no other (#2066).

**Skip when the base is already in the head** (#1616, Chris 2026-10-22).
After `git fetch origin`, skip the worktree and the run when all three
hold: `git merge-base --is-ancestor origin/<default> <headRefOid>` exits
0; the "PR up" `Seam run at:` line equals <headRefOid>; and
`python3 ~/.agents/skills/implement/selector_check.py seam-section --root .
--base-rev origin/<default> --head-rev <headRefOid>`
exits 0 (prints `same`). The merge
then yields the tree the worker's green run covered, so the rerun repeats
it. The third condition keeps a PR from choosing its own gate: the
worker's run reads the command from the PR's own `AGENTS.md`, step 3 from
the base's, and only the `## End-to-end seam` section chooses it (#1911),
so an edit elsewhere in `AGENTS.md` keeps the skip. The comparison reads
the section's gate text only (#1975), as `seam_gate.py`'s `gate_text`
defines it: a prose-only reword keeps the skip. A repo states every extra
rerun rule in that section, in a sentence that says what "runs", never in
a file it points to. Exit 1 (the gate text differs) and exit 2 (a side
missing or unreadable) both keep the rerun.
Record the skip with `gh pr comment <pr> --repo <owner/name>
--body "seam rerun skipped: origin/<default> <sha> is in the head
<headRefOid>, worker's run at <headRefOid>"`. It is not a `selector:`
comment, so a skipped PR leaves no listing and the backstop grades its
suites `unknown`. A visual PR's screenshot still happens.

**An extra run is skipped on the same three conditions** (#2066, Chris
2026-11-28) when the report vouches for it. Per extra run the diff
triggered, run
`python3 ~/.agents/skills/implement/selector_check.py extra-ran --head
<headRefOid> --command "<its command>" --root . --rev origin/<default>`
with the "PR up" report on stdin. Exit 0 prints its counts and the run is
skipped; exit 1 names why and the run happens. A run the report does not
vouch for is rerun, so a run nobody did is still caught (#1898); a seam
section that says the run is never skipped is read by the same command
(`--root`, `--rev`), so that sentence is honoured without the controller
remembering it. The skip comment names each extra run skipped, after the
selector line: `; extra run skipped: <command> (<k> pass, 0 fail at
<headRefOid>)`. The selector skip stands beside an unvouched extra run, and
the worktree is made for the unvouched runs alone. `drain` does the same
from the PR body's lines (`pr.md` § The PR), with a headless judge reading
which
extra runs the diff triggers, and names each run it made or skipped in a PR
comment (#2211; `drain/CONTRACT.md`).

**A slice under a slice scope runs no extra run here either**
(`slice.md` § A slice): a PR into `spec-<p>`, when the seam section declares
a `Slice` key, owes its extra runs to the integration PR, not to this
merge. Read the declaration from the base the PR cannot edit:
`python3 ~/.agents/skills/implement/selector_check.py slice --root . --rev
origin/spec-<p>` exits 0 printing `declared`; any other answer keeps the
extra runs.

**A slice in a repo whose CI runs the seam** (#2277) is merged on green
CI at its approved head, with no worktree, no seam rerun and no rerun when
the base moved. Read the declaration the way the skip rule below reads the
seam section, from the base the PR cannot edit:
`python3 ~/.agents/skills/implement/selector_check.py ci --root . --rev
origin/spec-<p>`
exits 0 printing `declared`. Exit 1 prints why not, and the slice takes
the ordinary rerun and skip rules below. CI's verdict is
`pr_settle.py`'s, which the merge line runs: it never returns CLEAN on a
failed check, and `--match-head-commit` binds the merge to the head CI saw.
But in a repo with no `pull_request` workflow it accepts CLEAN with no
check at all, so a declaration with no CI behind it would merge unrun. Read
`gh pr view <pr> --repo <owner/name> --json statusCheckRollup --jq length`
first: `0` means CI ran nothing on this head, and the slice takes the
ordinary rerun and skip rules below. A visual PR's screenshot
still happens. Both paths:
`implement-spec/references/merge-tail.md` § The slice gate.

Anything else gets the rerun: a moved base, a head past the worker's run,
a report without the line, a PR that edits the seam section. A seam
section edited on `<default>` after the worker's run reads `differs` for
every PR in flight, so the controller sends the worker to merge `<default>`
in and rerun once before "PR up" (`review.md` § Review step 3 already merges
it), and
does not rerun itself: the cost is one run, not two. A slice reads
`origin/spec-<p>` for `origin/<default>`, and the integration PR's `Seam
run at:` is its spec run's `review.md` § Review step 3 run. The
final `git fetch origin` of `merge.md` step 3 compares against the sha this
check read:
a base that moved since is a moved base. `drain` gets no "PR up" report, so
it reads the `Seam run at:` line from the PR body instead (`pr.md` § The PR)
and
applies the same three checks and comment (#1949); a body without the
line keeps the rerun.

**Selector evidence** (#1537, #1593). The `list` and `comment` lines
record the suites the narrowed command selected as one comment on the PR:
`list` before the run, `comment` after it, green or red, from the tree the run
used. Where the section names no command that only lists
(`implement-spec/references/closing-ticket.md`), `list` runs nothing and the
comment says `not checked` (#2240). `list` exiting 3 means the repo declares
no narrowed line and the run is its `**Seam**`: `comment` is skipped, and no
listing and no comment are owed. A run scoped by the repo's own rule (above)
is not the narrowed command, so neither line is owed for it. A PR whose run is
repeated (a fix, a moved `<default>`) gets another comment; the last one
is the run it merged on. The comment reads `selector: listed <k> suites
from `<command>`` followed by the suites, or `selector: not checked:
<why>` (no listing record, a listing that failed or printed nothing), so
an absent listing is never recorded as an empty one. Where the run's row in
the repo's `seam-runs.jsonl` carries a `reused` field, the same comment adds
`cache: reused <n> suites` and their addresses (#3078;
`implement/seam_listing.py` says where the log is and when it reads `cache:
not checked`). It judges nothing:
the nightly backstop reads it to tell a failing suite some merge selected
from one no merge did (#1596). The script exits 0 whatever it recorded,
and the run's own exit alone decides the merge.
