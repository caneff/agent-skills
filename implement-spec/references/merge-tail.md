# The merge tail: two branches in the same files

The include closure ([`closure.md`](closure.md)) exists so that two workers
are never dispatched into one file. This file is the tail for when that
failed anyway — a collision found at merge time, after both branches exist.
Until a merge conflicts, the loop's landing step is all there is.

Nothing here is a second review. Both diffs were reviewed on their own
branches; what follows moves one of them onto the other's base without
changing what it says.

## First PR to land wins

The **first PR to land wins**, whichever ticket is lower and whichever branch
started first. The other moves onto the default branch and catches up. Not
the reverse, and not a negotiation: the landed branch is on `main`, where
undoing it is a revert everybody sees, and the unlanded one is a branch its
own worker can move.

**A slice's base is `origin/spec-<p>`, not the default branch**, and the
branch that lands second there is moved by the slice lane's own merge
(`implement/references/review.md` § Review), not the rebase below, which would
drop the
work already landed on `spec-<p>`. A slice's worker runs:

1. `git fetch origin && git merge --no-edit origin/spec-<p>`.
2. Resolve each conflict as step 2 below says, then `git add -- <the paths
   you resolved>` by name, read `git diff --cached`, and `git commit`. In a
   merge the sides are the other way round from the rebase this file
   describes: `--theirs` is `origin/spec-<p>`, the landed side, and `--ours`
   is the slice.
3. Check `git diff origin/spec-<p>...HEAD` as step 4 says, run the tests, and
   `git push origin <branch>`: no rebase and no force-push.
4. Report as step 6 says.

**A branch with dispositions never rebases** either: its `fixed` lines name
shas that a rebase would rewrite (`implement/references/review.md` § Review).
It has them
when `~/.cache/agent-reviews/<repo>/dispositions-<n>.jsonl` exists or its PR
body names a last reviewed sha; either one is enough, so a cleared cache does
not send a reviewed branch to the rebase. Its worker merges
`origin/<default>`: the four steps above, with `origin/<default>` wherever
they say `origin/spec-<p>`.

The rest of this file is written for a branch whose base is the default
branch and that has no dispositions.

The losing branch's worker runs these steps, in its own workspace:

1. `git fetch origin && git rebase origin/<default>`.
2. Resolve each conflict — **generated artifacts by regenerating** (below),
   everything else by hand, keeping both sides' intent.
3. Stage what you resolved, by name, and read it before continuing:
   ```
   git add -- <the paths you resolved>
   git diff --cached        # read it: this is what the rebase is about to commit
   git rebase --continue
   ```
   **Never `git add -A` here.** Steps 2 and 3 repeat for every commit the
   rebase stops on; go on to step 4 only once `git rebase --continue` reports
   the rebase finished.
4. Check the result against what was reviewed:
   `git diff origin/<default>...HEAD` says the same thing the reviewed diff
   said, plus the landed branch's changes, and nothing else. A rebase that
   silently drops a hunk is the failure mode here.
5. Run the tests, then `git push --force-with-lease origin <branch>` — the
   lease refuses if anyone else pushed, and an `implement-*` branch is
   disposable by design.
6. Report the new tip to the controller, with the commits past the last
   reviewed sha named and classed as any "PR up" does
   (`implement/references/pr.md` § The PR, *The tip, accounted for*).

Why step 3 names its paths: `git add -A` stages every tracked modification
and every untracked file the workspace happens to hold — a diagnostic script,
a local config, a credential — and this recipe ends in a force-push, so
whatever it swept up is published as part of a collision recovery. A recipe
written down is run verbatim under pressure, which is when nobody checks. The
step is the same for a generated artifact and a hand-merge; only how the file
got resolved differs.

Two harness notes, because both cost a worker hours on #781: finishing a
rebase already under way is sanctioned, as is `--force-with-lease` to the
worker's own `implement-*` branch. Neither is a history rewrite that needs
Chris, and a worker parked mid-rebase waiting to ask is the outcome that
carve-out exists to stop.

## Generated artifacts are regenerated, never hand-merged

An artifact conflict is **not resolved by reading it**. Take the default
branch's side of the file and then **regenerate** it from the sources on the
rebased branch:

```
git checkout --ours -- <generated paths>
<the repo's declared Generator command>
```

Then stage as § First PR to land wins step 3 says, naming the regenerated paths beside the ones you
resolved by hand.

The Generator command is the one declared in the repo's `AGENTS.md` § Include
closure, never one remembered from another repo.

`--ours` is the confusing half and it is the right one: **inside a rebase the
sides are inverted**, because git is replaying your commits onto the upstream
— `--ours` is `origin/<default>`, the branch that already landed, and
`--theirs` is the commit being replayed. Taking `--ours` is not the answer to
the merge; it is how the tree gets clean enough to run the generator, which
is the answer.

Hand-merging a generated file produces a tree that no generator run would
produce, and the next run of that generator reverts it — silently, in someone
else's PR. On #781 four link artifacts conflicted this way and regenerating
them took one command; reading them would have taken an afternoon and shipped
a diff nobody could check.

A repo that declares no generator has nothing to regenerate, and its
conflicts are all hand-merges, staged as § First PR to land wins step 3 says.

## An escaped collision is a defect in the include grammar

A collision that reached the merge tail **escaped the closure**, and that is
a defect in the repo's declared include grammar, not bad luck. File it against
the repo with `/file-ticket` — never an ad hoc `gh issue create`, which leaves
it with no routing role — naming the two files, the two tickets, and which of
the four shapes it was:

- **No declaration.** The repo has no `## Include closure` section in its
  `AGENTS.md`, so the hold read only the files each ticket named and the
  two files were not among them. The ticket adds the section.
- **A directive that missed.** The section exists and the real include line
  does not match its template — a second spelling the repo also uses, or a
  generator that resolves paths some other way. The ticket fixes the
  template.
- **A hub past the one-hop ceiling.** The edge was real and two hops away.
  One hop is a stated cost ceiling, so the fix is not a deeper walk: the
  ticket names the hub file as a target on the tickets that reach it.
- **A body that under-names its targets.** The repo declares no include
  graph, so a candidate's closure is the files its body names, or declares
  one and the diff reached a file no closure named, because the body named
  too little and no include line leads to the file. Either way the diff
  reached more (#1342: `loop.py` and `loop_test.py` beside a ticket that named
  `runfile.py`). `loop.py dispatch` already holds a clump sharing a
  directory with a live workspace or an earlier pick, so this shape is a
  collision across directories. The ticket names the file the body missed.

Without the ticket the same two files collide on every run, the closure never
learns, and each run pays this tail again.

## Answer before cleanup

Every outstanding worker question is answered **before cleanup**, and
**cleanup is the last act** of a landing. The merge may come before or after
the answer. `landing.landing_steps` lists the answers, then the merge, then
cleanup, and `loop.py tail` (below) refuses cleanup while anything is owed.
`python3 implement-spec/loop.py landing --clump <n> --agent <name>
[--outstanding <question>]` is the same gate alone, for a merge whose cleanup
`tail` does not run.

Merging with a question outstanding is survivable; `merge-cleanup` is not,
because cleanup **closes the worker's pane** and with it the only channel
the answer had. An answer sent between the merge and cleanup arrives. An
answer sent after cleanup is `No agent named 'implement-454-12' is
reachable`, which is exactly what #781 got: `#454`'s worker asked for a
ruling in good faith, the controller merged, cleaned up, and then sent the
ruling into a closed pane. Nothing was lost materially that time. On a
longer-lived worker, a question asked and never answered is a worker that
stops asking.

"Outstanding" means asked and not yet answered, whatever the controller
intends to say — including a question the controller means to refuse, and a
question whose answer is "this is filed, build it as it stands". A ruling the
worker never receives is not a ruling.

The same ordering is the single-ticket lane's, at the step that runs cleanup:
[`implement/references/merge.md`](~/.agents/skills/implement/references/merge.md) § The merge.

## A slice's tail in one call

After a slice's PR merges, with the `merged=<sha>` the merge line printed:

```
python3 implement-spec/loop.py tail <run-id> --clump <n> --sha <sha> \
  (--no-outstanding | --outstanding "<question>" ...)
```

It holds the gate above, then runs `merge-cleanup` (with `--unlock-agent`
for a subagent), `runfile.py land`, the hub check (`../SKILL.md` § The loop
step 6) and the frontier, and prints a line for each. `--sha` must be on the
base branch, so a PR's head is refused. When the branch and its worktree are
already gone (a cleanup that removed them and then failed), the line does not
run `merge-cleanup` again: it takes the base from the clump's PR, which must be
merged at `--sha`, and records the landing. It refuses, naming the command,
while origin still has the branch or the ticket is still `in-progress`. `hub ... unknown` or `frontier ...
unknown` (exit 1) is a read that failed after the landing was recorded: run
the same line again, which skips the cleanup and repeats the two reads. Never
read `unknown` as nothing there.

## The slice gate

A slice's gate (#2277) is one of two paths, chosen by the repo's seam
declaration (`closing-ticket.md` § The declaration), never by inference from
its workflow files.

| | declared: `- **CI**: runs the seam on PRs into spec-<p>` | not declared |
|---|---|---|
| Worker before the PR | no local suite run: `selector_check.py command --slice` prints none | the suite run `selector_check.py command --slice --base origin/spec-<p>` prints (the repo's `Slice` command, when its seam section declares one, #2601) |
| "PR up" | no `Seam run at:` line | `Seam run at: <sha>` |
| Controller at merge | `selector_check.py ci --root . --rev origin/spec-<p>` exits 0 and the head has at least one check; merge on CI green at the approved head (`pr_settle.py`), no rerun when the base moved | the seam rerun, or its skip when the base is already in the head (`implement/references/merge-seam.md`) |

A repo that is not declared (the grammar and what counts as one:
`closing-ticket.md`) keeps the local run and the rerun, with or without CI, so
a repo with private-repo minute limits simply never declares the line. A head
with no check at all (`statusCheckRollup` empty) takes the not-declared path
whatever the line says. The closing check on `spec-<p>` and the integration
PR's CI are unchanged on both paths: they are the only full-branch checks.
