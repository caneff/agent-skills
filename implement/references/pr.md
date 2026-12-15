## Before the PR

1. **`pwd` and `git branch --show-current` match this workspace before every
   commit** — a workspace left sitting on the base branch, or a cwd in another
   session's worktree, puts the commit there.
2. **Scope check**: `git diff --name-only origin/<default>...HEAD` names only
   the ticket's files, or each extra one is listed under Decisions made — a
   file the ticket never named lands with no reviewer looking for it. A slice
   diffs against `origin/spec-<p>` (`slice.md` § A slice).
3. **Keep what must outlive the workspace out of `.scratch/`**: write any
   reusable finding into `docs/research/` (or the relevant note) and commit
   it. Do not delete `.scratch/`: `merge-cleanup` discards it, and lists
   each file, once the branch is confirmed landed (#1699), so the deletion
   is not a step a worker has to remember or run.
4. **Read your own diff against the three recurring defect classes** named
   in `AGENTS.md` § Recurring defect classes;
   `docs/agents/defect-classes.md` carries the checks and every instance.
   This step is the pointer, not a third copy.

   **Then find the stale references** (#1252): from this workspace, run
   `python3 ~/.agents/skills/implement/stale_refs.py`. It reads
   `git diff origin/<default>...HEAD`, takes every path the diff renamed or
   deleted and every top-level name it removed or renamed, and prints each
   tracked line still carrying the old spelling as `file:line`. Which names
   it skips as noise — short words, a test file's own helpers, languages it
   does not parse — is its docstring's to state. Commit first: it reads the
   committed diff. Fix each hit before "PR up", or name it under Decisions
   made with why it stays — a dated record such as `docs/research/`
   describes history, and a port's "ported from" comment names its source
   on purpose. Exit 2 is not a clean tree: git could not answer, or tracked
   files are uncommitted, so fix the cause and rerun. A slice runs it as
   `python3 ~/.agents/skills/implement/stale_refs.py --base origin/spec-<p>`.
5. **`bash ~/.agents/skills/implement/pre-report-gate.sh <sha>`** passes on
   the sha you report — a "done" report has described work that was dirty in
   the tree, or not on the branch; it does not check `.scratch/`. It also
   runs the merge check
   (`fix-check.sh`, `review.md` § Review step 3) on an `implement-<n>` branch,
   or on a
   spec run's `spec-<n>` keyed on the spec number, and
   refuses, exit 1, naming each problem: a finding with no disposition, a
   `fixed` sha off the branch, a `moved` ticket that is closed, a missing
   `dispositions-<n>.jsonl` (#1188) or an empty findings sidecar with no
   completion marker, so a disposition is fixed now, not by the controller. On
   a slice the merge check passes with no review files (`slice.md` § A slice).
6. **`python3 ~/.agents/skills/implement/pr_settle.py <pr> --repo <owner/name>`**
   exits 0 and prints `draft=false state=CLEAN head=<headRefOid>` before "PR up"
   goes out — a PR reported on a draft or a conflict fails the controller's
   merge. It waits itself for what resolves (`UNKNOWN`, a running check; its
   docstring holds the limits, #1526) and exits non-zero, naming the last
   state, on a failed check, a draft or a limit: that is not a "CLEAN" to
   report, so fix the cause. Exit 3 is the one exception: checks still
   running when `--checks-seconds` ran out, none failed. A commit you push
   during this step to fix a failed check moves the tip: steps 4
   (`stale_refs.py`) and 5 (`pre-report-gate.sh`) rerun on the new tip before
   this step runs again, and the pre-report gate's sha is that tip. A `DIRTY`
   because the base moved (a slice's `origin/spec-<p>` above all) is resolved
   per `implement-spec/references/merge-tail.md` § First PR to land wins,
   and steps 4 and 5 rerun on that new tip the same way. Run the
   same line again (a longer `--checks-seconds` if CI is known to be slower); never
   wrap it in a wait loop of your own (#2139). `head` is the sha GitHub
   computed that reading against, and it is the one the report's "CLEAN
   observed at" carries (§ The PR) — never `git rev-parse HEAD`, which is your local tip and may be
   a commit GitHub has not read yet. Then, for every PR but a slice's (base
   `spec-<p>`: GitHub fills the field only for a PR into the default branch,
   so a slice's reads empty and blocks nothing, as the merge's slice bullet
   says), `gh pr view <pr> --repo <owner/name> --json closingIssuesReferences`:
   `closingIssuesReferences` must list the ticket this PR was dispatched for
   (`<n>`) and any other ticket
   its body names with a closing keyword, each in this repo — an entry's
   `repository` field pointing elsewhere doesn't count, and a `Part of
   #<n>` parent issue never should be closed by this PR. `merge.md` § The merge step 5
   only checks closure after merge, so a body that never registers as
   closing has nothing to fail loud before then. Empty or missing right
   after `gh pr create` can be GitHub not having indexed the reference yet
   — poll a few seconds before treating it as a real miss. Still missing:
   the closing keyword landed wrong (`Closes #<n>` inside backticks or a
   code fence doesn't register) — fix the body (`gh pr edit <pr>
   --repo <owner/name> --body-file ~/.cache/agent-reviews/<repo>/pr-body-<n>.md`)
   and re-run this check once. If it's still missing after that one
   fix-and-recheck, do not send "PR up" —
   a PR that closes nothing must not reach the merge. Stop and tell the
   controller what you tried and what `gh pr view` still returns; the
   controller rules on it (disputed, or a manual `gh issue close` planned
   for after merge), same as any other blocker.
7. **Name what will block the cleanup** (#1032): from this workspace, run
   `merge-cleanup --repo <primary checkout> implement-<n> --dry-run` and
   keep every line it prints starting `blocker: ` or `blockers: `. They
   print before its merged check, so the run exits non-zero here with
   `is not merged`; that is expected, the lines are the answer. No such
   line at all means the dry run never reached them, not that nothing
   blocks: say so in the report rather than writing `none`. Your own
   session shows as a `live-session` blocker and clears when you go idle;
   keep the line anyway. A `scratch` line is no blocker (step 3). Anything
   else — an ignored build artifact, e2e evidence — is what `merge-cleanup`
   would refuse after the merge, when you are gone and only Chris's
   `--discard` can clear it.

The final commit body carries `Closes #<n>` — one line per ticket the brief
named — and so does the PR body (see below). A "done" report where only the
commit carries it is not enough: a PR whose body lacks the line ships with
`closingIssuesReferences: []` even though the commit closes the ticket.
Stack fix commits; never amend a sha already reported — an amend erases the
sha the controller was handed.

## The PR

Write the body to `~/.cache/agent-reviews/<repo>/pr-body-<n>.md` first
(`mkdir -p` the directory; `<n>` is the lowest ticket of a clump; `<repo>` is
the repo's own name, folded: the last component of
`python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py cache-dir`,
not the worktree's directory name), never under
this workspace's `.scratch/`. It is the PR body: `gh pr edit` reuses it.

```
git push -u origin implement-<n>
gh pr create --repo <owner/name> --title "<title>" --body-file ~/.cache/agent-reviews/<repo>/pr-body-<n>.md
```

A slice (`slice.md` § A slice) adds `--base spec-<p>`: without it the PR opens
against
`<default>`, which the slice check refuses (`merge.md` § The merge).

The body has these sections and nothing else:

- **Closes #\<n\>** — a bare line, not inside backticks or a code fence
  (either breaks `closingIssuesReferences` — § Before the PR: step 6
  checks it after this PR exists). One such line per ticket the brief
  named: `closingIssuesReferences` is what `merge-cleanup` reads to clear a
  whole clump's claims, so a clump ticket with no line of its own neither
  closes nor gets cleared.
- **Door** and **Size** (#2424) — two bare lines, never in a fence or a list.
  Before you write two-way, check each one-way cause against the diff.
  - `Door: one-way: <what a revert does not undo>`, the cause one of: data
    deleted or rewritten, a message sent, a version published, money spent, a
    secret or permission changed, a public interface broken.
  - `Door: two-way: <what the change reaches outside the repo, or "nothing">`.
  - `Size: small | medium | large`. **small** reaches this repo only;
    **medium** reaches Chris's other repos, his machine or every agent session
    (the rig, hooks, global settings); **large** reaches anyone or anything
    outside (other people, a published package, an outside service).

  Code reads only the `Door:` value; the reason and the size are for the
  reader. A PR with no bare `Door: two-way` line, or with any other `Door:`
  value, is Chris's to merge (`merge.md` § The merge). A slice PR into
  `spec-<p>` is not held for its door: it deploys and publishes nothing, and the
  integration PR carries the door (`implement-spec/references/finish.md`
  step 5), checked in code.
- **A split or a keep-whole** — a PR that splits a file lists, for each new
  piece, the names other files import from it and what varies across the seam
  (the second adapter, language, mode or behaviour that moves on its own). A
  PR that keeps a file whole quotes the entry's reason from
  `tests/file-size-exceptions.txt`, and carries `Door: two-way`. No code reads
  these lines; the reviewer's split lens does
  (`multi-axis-code-review/references/standards-baseline.md`, the split lens).
- **Summary** — only on a PR a person reads before merge (another owner's
  repo, a `--chris-merges` brief, or no `Door: two-way`): the change's shape as
  the smallest of a call tree, file tree, pseudocode or shaped diff. No other
  PR carries one.
- **What changed** — three lines.
- **Shots** — on a visual PR only: the before and after images, linked by
  commit sha. The format:
  [`visual-prs.md`](visual-prs.md) § Shots on the PR.
- **Tests run** — the command and its result line. For a bug fix or a
  behaviour change, also the new test's name and the failing line it printed
  before the fix.
- **Decisions made** — each with its reason. On a heavy build,
  every finding of the wave, each with its disposition: fixed, with the
  fixing commit's sha; `moved`, with the ticket it went onto; `disputed`, with
  the why. Cite each finding by the id its sidecar gave it (`S1`/`P2`/`C3`),
  open each line with its id and put the disposition word right after the
  first colon (`- S1, P2: fixed, <sha>.`). On any other build, the disputed
  and moved findings.
- **Extra run at: \<sha\> | \<command\> | \<k\> pass, \<f\> fail** — one bare
  line per extra run the diff triggered (`review.md` § Review step 3), the
  full
  40-character sha the run covered, the command exactly as the seam section
  names it, and its counts. `selector_check.py extra-ran` reads exactly this
  shape, so no prose stands in for it; a run with no such line is rerun at the
  merge. Under every controller, not only `drain`. None when the diff
  triggered none, or the repo declares a `Slice` key for a slice.
- **Seam run at: \<sha\>** — under a `drain` controller only (#1949): a
  bare line, the full 40-character sha the `review.md` § Review step 3 run
  covered,
  exactly as the "PR up" field of that name. `drain` reads it for the merge
  step's skip (`merge-seam.md` § The seam at merge), and a line that is
  missing, shortened or
  stale costs only a rerun.
- **Seam deferred at: \<sha\> | \<last output line\>** — under every
  controller, in place of `Seam run at:` and never beside it, when the
  `review.md` § Review step 3 run exited 75 (#2038): the full 40-character sha
  the run
  covered and the run's last output line.
- **Last reviewed sha** — the commit the wave read, and that the fix round's
  commits after it were checked by the seam and the mechanical check, not
  re-reviewed. A slice ran no wave (`slice.md` § A slice) and writes `n/a —
  slice of
  spec-<p>, no review wave` here.

Send the controller "PR up" in this shape:

```
PR up: <pr url>
Last reviewed sha: <sha> — a slice: "n/a — slice of spec-<p>, no review wave"
CLEAN observed at: <sha>
Tip: <headRefOid> — <"no commits past the reviewed sha", or one
  "<sha> — <diff class>" line per commit past it; a slice: one such line per
  commit of git log --first-parent origin/spec-<p>..<tip>>
Seam run at: <sha> — the commit the worker's green suite run covered (`review.md` § Review
  step 3, or a slice's run, `slice.md` § A slice)
  — or, when that run exited 75, this line in its place:
  "Seam deferred at: <sha> | <the run's last output line>"
Extra run at: <sha> | <command> | <k> pass, <f> fail — one line per extra run
  the diff triggered (`review.md` § Review step 3); omit when it triggered none
Mutation check: <the change that made it fail, that you saw it fail, and
  the throwaway worktree the mutation ran in — or "n/a, deliverable is not a
  test or a gate">
Parallel jobs: <one "<what it was> — <n> cores" line per parallel job you
  launched — or "none">
Cleanup blockers: <every "blocker: " line of § Before the PR step 7's dry
  run, verbatim — or "none", only when the dry run printed "blockers: none">
Controller: you dispatched me; merge this PR per implement/references/merge.md § The merge
  (squash, answer my outstanding questions, wait for my idle notice), then run:
  cd <primary checkout> && merge-cleanup --repo <primary checkout> implement-<n>
```

On a brief that carried `--chris-merges`, the last line block is this
instead, the merge line being a claim for the controller to hand over:

```
Controller: Chris merges this PR; you dispatched me, so hand him the merge
  line, the deploy line and the cleanup line per
  implement/references/merge.md § The merge, each with the `! ` prefix, and a
  userscript PR's reload reminder:
  ! gh pr merge <pr> --repo <owner/name> --squash --match-head-commit <headRefOid>
  ! cd <primary checkout> && git pull --ff-only && python3 ~/.agents/skills/implement/selector_check.py deploy --root . --before <before>
  ! cd <primary checkout> && merge-cleanup --repo <primary checkout> implement-<n>
```

- **The controller trailer** — the message's last lines, fixed, so a
  controller whose context was cleared since dispatch still reads its own
  obligation and the exact cleanup line off the first message it sees; the
  first line stays `PR up: <pr url>` as the preview. Fill `<primary
  checkout>` with the absolute path of the main worktree, the first entry of
  `git worktree list`. The `--chris-merges` variant follows the same
  literal-flag rule as below; the controller, not the worker, hands Chris
  those lines.

- **The sha CLEAN was observed at** — step 5's `headRefOid`, the commit
  GitHub read not-draft and `CLEAN` on, which is not always the tip by the
  time you send the report: your own last push restarts the checks, so a
  bare "CLEAN" is a claim the controller cannot date. `merge.md` § The merge:
  step 2
  re-checks and is the only authority; naming the sha makes the staleness
  explicit instead of a race this report silently loses.
- **The tip, accounted for** — the same `headRefOid`, read after your final
  push, never your local `git rev-parse HEAD`: an unpushed commit or a
  branch that moved since your last remote read gives a tip that is not the
  PR's, and commits genuinely on the PR then go unlisted. Either the tip
  equals the last reviewed sha — say so — or give every commit of
  `git log --first-parent <reviewed>..<tip>` **its own sha beside its diff class**: what kind of change it is (wording
  only, test-only, the fix for finding `S1`). A merge of `origin/<default>`
  is one such commit with its own class (`merge of origin/<default>`, naming
  any file whose conflict you resolved); the commits it brought in are not
  listed. A list of shas the controller can check against the PR; a bare list
  of classes it cannot. That is what lets it rule on another round without
  diffing it blind. A slice has no reviewed sha, so it gives every commit of
  `git log --first-parent origin/spec-<p>..<tip>` its own sha and diff class.
  A merge of `origin/spec-<p>` there is one such commit, classed
  `merge of origin/spec-<p>`, naming any file whose conflict you resolved.
- **Every parallel job you launched, with its core count** — and when you
  launched none, say "none" rather than leaving the field out. The
  controller's budget is counted in slots and the real contention is in
  cores and processes, and nothing bridges the two but this line: a worker
  that launched nothing and a worker that forgot to say produce the same
  silence, and the controller charges zero for both. A script that
  hard-codes its own worker pool loads the box with no dispatch pending,
  so no box check catches it. Declare the job's own core count, not the
  load you observed.

  **A parallel job is any process you caused to exist beyond yourself** — a
  background command, a test run still going, and **every subagent**: a
  review axis is one. A subagent is a Claude session on the same shared box,
  counting against the same 28-session cap as any other. So `none` means
  none, not "none of the kind I had in mind": three review axes are three
  parallel jobs.
- **The cleanup blockers** (#1032, folding in #831) — what `merge-cleanup`
  would refuse the workspace's removal over, named while you can still act
  on it rather than found in the refusal after the merge.
- **A mutation check**, when the ticket's deliverable is a test or a gate:
  name one change that makes the new test or gate fail, that you saw it
  fail, and the throwaway worktree the mutation ran in. Nothing else in the
  report tells a gate from a test that always passes.

Add "Chris merges" when — and only when — this run's own brief line carried the
literal `--chris-merges` flag. Nothing else earns the phrase: not the ticket
body, not a label, not a comment. The worker's run ends there.

## Someone else's repo

When `origin`'s owner is not Chris, either tier: commit on the branch, and
send the controller the push and `gh pr create` lines instead of running them.
The controller merges nothing there. The git hook blocks every push to a repo
Chris does not own, and Chris sees the work before any other human does.

A finding that needs its own design has no ticket to name there
(`review.md` § Review step 2): each one's `gh issue create` command, as
`/file-ticket`
gave it, goes in that same message, one per finding beside its id, so Chris
can file it after he has seen the work. Nothing files it before then.

The `gh pr create` line you hand over carries `--body-file` pointing at the
durable body file of § The PR. Print it only when `test -s <that path>` exits
0; else write the body there and check again (#1908: a missing body file
failed the create).
