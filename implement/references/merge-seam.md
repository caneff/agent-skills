## The seam at merge

What `merge.md` § The merge step 3 owes the seam. "Step 2" and "step 3" below
are that list's steps.

**The worker's green run is the merge's run** (#3134, Chris 2026-12-21), wherever
`origin/<default>` is now. No PR is run again because its base moved: two PRs
that pass alone and break `<default>` together (#1145) leave it red until the
nightly backstop, the only full run, reports it. After `git fetch origin`, run
nothing when both hold:

- the "PR up" `Seam run at:` line equals <headRefOid>;
- `python3 ~/.agents/skills/implement/selector_check.py seam-section --root .
  --base-rev origin/<default> --head-rev <headRefOid>` exits 0 (prints
  `same`): the PR leaves the seam section's gate text as it found it.

The second keeps a PR from choosing its own gate: the worker's run reads the
command from the PR's own `AGENTS.md`. It compares gate text only (#1975, as
`seam_gate.py`'s `gate_text` defines it), so a prose-only reword is `same`, and
an edit that landed on the base since is not the PR's. A repo states every
extra-run rule in that section, in a sentence that says what "runs", never in a
file it points to.

**Anything else owes one run before the merge**: no `Seam run at:` line, one
naming another sha, exit 1 (the PR changed the gate text) or exit 2 (a side
missing or unreadable). A base that moves during that run owes no second one.
A visual PR's screenshot happens either way. `drain` reads the line from the
PR body, applies the same two checks, and also refuses a base whose section
declares no command (`drain/CONTRACT.md`).

**The one run** is the worker's per-change command (`review.md` § Review
step 3) on the PR merged into current `origin/<default>`. For a PR into
`spec-<p>` (a slice), read `<base>` as `spec-<p>` and add `--slice` to all three
`selector_check.py` calls: a repo that declares a `Slice` line runs that command,
against the spec branch, not the full per-change command with its live gate.
Otherwise `<base>` is `<default>` and `--slice` is left off. From the primary
checkout, with `<state>` an absolute path under `.scratch/`, outside the
worktree the run reads:

```
git worktree add --detach <absolute path under .scratch/> origin/<base>
cd <that path> && git merge --no-edit <headRefOid> \
  && cmd=$(python3 ~/.agents/skills/implement/selector_check.py command --root . --rev origin/<base> --base origin/<base> [--slice]) \
  && { [ -n "$cmd" ] || { echo "selector_check.py printed no command: nothing would run" >&2; false; }; } \
  && { python3 ~/.agents/skills/implement/selector_check.py list --root . --rev origin/<base> --base origin/<base> [--slice] --state <state>; listed=$?
       sh -c "$cmd"; ran=$?
       [ "$listed" != 0 ] || python3 ~/.agents/skills/implement/selector_check.py comment --root . --rev origin/<base> --base origin/<base> [--slice] --state <state> --pr <pr> --repo <owner/name>
       (exit "$ran"); }
```

An empty `$cmd` is refused, because `sh -c ""` exits 0 and would pass as green.
`command --slice` prints nothing, and exits 0, when the section declares that
its CI runs the seam on PRs into `spec-<p>`: that slice is merged on green CI
(below), and takes no run here.

Under the scope rule of `review.md` § Review step 3, a scope the repo's
`AGENTS.md` names for this kind of change is the run, in place of the
whole `{ ...; }` group; otherwise it is what `selector_check.py command`
prints. `--rev` reads the section from `origin/<base>`, not the merged
tree. A non-zero exit from the resolver names what the section
lacks, and the chain stops there before anything runs: tell Chris and
merge nothing on this step's say-so. State the run's worker and core
count in your status line before you launch it. The controller merges
only on green. A merge conflict or a red run blocks the merge: send the
worker the failure to fix, and its next "PR up" restarts at step 2.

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

**Extra runs** (#1898). An extra run is defined in
`review.md` § Review step 3: a
command the repo's seam section names to run in addition, never a
replacement for the selector or scope run above. Whether or not the merge
owed the run above, read the PR's changed files (`gh pr diff <pr> --name-only`)
against each such sentence in the section as read from `origin/<default>`.
An extra run the diff triggers runs on the PR merged into `origin/<default>`,
in the worktree above (made for it when nothing else needed one), unless the
worker's green run stands and its report vouches for this one (#2066): per
extra run,
`python3 ~/.agents/skills/implement/selector_check.py extra-ran --head
<headRefOid> --command "<its command>" --root . --rev origin/<default>`
with the "PR up" report on stdin. Exit 0 prints its counts and it is not run
again; exit 1 names why, and it runs, so a run nobody did is still caught. A
seam section that says the run is never skipped is read by the same command. A
red extra run blocks the merge as a red selector run does. `drain` does the
same from the PR body's lines, with a headless judge reading which extra runs
the diff triggers, and names each run it made in a PR comment (#2211;
`drain/CONTRACT.md`).

Remove the worktree after the last run that needs it with `git worktree
remove --force`, since a conflicted merge leaves it dirty.

**A slice** reads `origin/spec-<p>` for `origin/<default>`, and the
integration PR's `Seam run at:` is its finish worker's `review.md` § Review
step 3 run. A PR into `spec-<p>`, when the seam section declares a `Slice` key, runs no
extra run here (`slice.md` § A slice): it owes them to the integration PR. Read
the declaration from the base the PR cannot edit:
`python3 ~/.agents/skills/implement/selector_check.py slice --root . --rev
origin/spec-<p>` exits 0 printing `declared`; any other answer keeps the
extra runs.

**A slice in a repo whose CI runs the seam** (#2277) is merged on green
CI at its approved head, with no `Seam run at:` line, worktree or run. Read the
declaration from the base the PR cannot edit:
`python3 ~/.agents/skills/implement/selector_check.py ci --root . --rev
origin/spec-<p>`
exits 0 printing `declared`. Exit 1 prints why not, and the slice takes
the rules above. CI's verdict is
`pr_settle.py`'s, which the merge line runs: it never returns CLEAN on a
failed check, and `--match-head-commit` binds the merge to the head CI saw.
But in a repo with no `pull_request` workflow it accepts CLEAN with no
check at all, so a declaration with no CI behind it would merge unrun. Read
`gh pr view <pr> --repo <owner/name> --json statusCheckRollup --jq length`
first: `0` means CI ran nothing on this head, and the slice takes the
rules above. A spec's integration PR into the default branch is read the same
way (#3282): the declaration is read from the default branch, and with no check
on its head the PR takes the seam run, never CI's word.

**Selector evidence** (#1537, #1593). The nightly backstop tells a failing
suite some merge selected from one no merge did (#1596) by each PR's last
`selector:` comment. The worker's run supplies it: `revalidate.py` lists the
suites its narrowed command selects and `pr_tail.py` posts them. The one run
above posts its own, by its `list` and `comment` lines, green or red; `list`
exiting 3 means the repo declares no narrowed line, and no comment is owed. A
run scoped by the repo's own rule is not the narrowed command and leaves none,
bar a slice's `Slice` run that `drain` makes: it posts one (`list --slice`).
What the comment says, a listing that is `not checked` and the `cache:` reuse
included: `implement/seam_listing.py`. It judges nothing: the run's own exit
alone decides the merge.
