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

5. **Steps 5–7 are one call**, with the stale-reference check, the push and
   the create, made once you have written the body file (§ The PR). It prints one
   verdict line a step; a failed step stops the ones after it, which it lists
   as not run. Fix the cause, commit and make the same call again: it reuses
   the open PR and rewrites its body from the file.

   ```
   python3 ~/.agents/skills/implement/pr_tail.py --title "<title>" --ticket <n> [--ticket <m>]
   ```

   Run it with `run_in_background: true` (on `agy`, `run_command` with
   `WaitMsBeforeAsync: 500`): it waits for CI itself (#1526), up to
   `--checks-seconds`; never wrap it in a wait or a `timeout` of your own
   (#2139). Exit 3 is checks still running at that limit, none failed: run it
   again, with a longer `--checks-seconds` if CI is known to be slower.

   - **preflight**: verifies the work branch, own repo, bare `Closes #<n>`
     line(s), and a bare `Door: two-way` or `Door: one-way:` line (matching
     `pr_settle.door_refusal` for both Claude and `agy`). On exit 0, `pr_tail.py`
     records `runfile.py pr-up` directly on any active unsettled clump for the
     branch.

   - **stale** (#1252): every tracked line still carrying a path or top-level
     name the committed diff renamed or removed, as `file:line` (the skipped
     noise is `stale_refs.py`'s docstring's). Fix each hit, or name it under
     Decisions made with why it stays (a dated record such as `docs/research/`
     describes history, a port's "ported from" comment names its source) and
     pass `--stale-ok`.
   - **gate**: `pre-report-gate.sh` on HEAD: the tree is clean, and the merge
     check (`fix-check.sh`, `review.md` § Review step 3) passes on an
     `implement-<n>` branch or a spec run's `spec-<n>`: no finding without a
     disposition, no `fixed` sha off the branch, no closed `moved` ticket, no
     missing `dispositions-<n>.jsonl` (#1188), no empty findings sidecar with no
     completion marker. On a slice it passes with no review files.
   - **listing**: posts the `selector:` comment `revalidate.py` left for HEAD,
     which the nightly backstop reads (`merge-seam.md` § The seam at merge). It
     never stops the call; on `not posted`, make the same call again.
6. **settle and closes.** `settle` passes on `draft=false state=CLEAN
   head=<headRefOid>` (or `state=UNSTABLE` when only checks the base declares
   advisory are red or running, which counts as CLEAN, #2888); `head` is the sha GitHub computed that reading against,
   the one "CLEAN observed at" carries (§ The PR), never `git rev-parse HEAD`. A
   `DIRTY` because the base moved (a slice's `origin/spec-<p>` above all) is
   resolved per `implement-spec/references/merge-tail.md` § First PR to land
   wins. `closes` passes when `closingIssuesReferences` lists every ticket of
   your `--ticket` flags, in this repo; a slice has none. A `Part of #<n>` parent
   issue never should be in your body as closing. Still missing after one fix of
   the body and a rerun: do not send "PR up" — a PR that closes nothing must not
   reach the merge. Tell the controller what you tried and what
   `gh pr view <pr> --json closingIssuesReferences` returns; it rules.
7. **cleanup** (#1032): `merge-cleanup --dry-run`'s `blocker: ` and
   `blockers: ` lines, which you copy into the report. No such line fails the
   step: what blocks is then unknown, never `none`. Your own session shows as a
   `live-session` blocker and clears when you go idle; keep the line anyway. A
   `scratch` line is no blocker (step 3). Anything else — an ignored build
   artifact, e2e evidence — is what `merge-cleanup` would refuse after the merge,
   when you are gone and only Chris's `--discard` can clear it.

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

§ Before the PR step 5's one call pushes the branch and runs
`gh pr create --body-file` on it. Never run that create yourself: the git guard
refuses it from a worker workspace (`flow/claude/hooks/block-dangerous-git.sh`
says which checkouts count), because only `pr_tail.py` checks the `Door:` line
(#3067). A slice (`slice.md` § A slice) opens against
`spec-<p>` off its recorded base, with no flag of yours: a PR against
`<default>` is refused by the slice check (`merge.md` § The merge).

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

  A PR whose ticket (or spec, for an integration PR) carries a "Live check
  after merge" item is one-way for that reason alone — slice PRs included,
  so the integration PR's hold is enforced mechanically
  (`implement-spec/references/finish.md` § The integration branch step 5).

  Code reads only the `Door:` value; the reason and the size are for the
  reader. A PR with no bare `Door: two-way` line, or with any other `Door:`
  value, is Chris's to merge (`merge.md` § The merge). A slice PR into
  `spec-<p>` is not held: the integration PR carries the door
  (`implement-spec/references/finish.md` step 5).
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
  shape, so no prose stands in for it; a run with no such line is made at the
  merge. Under every controller, not only `drain`. None when the diff
  triggered none, or the repo declares a `Slice` key for a slice.
- **Seam run at: \<sha\>** — under every controller: a bare line, the full
  40-character sha the `review.md` § Review step 3 run covered, exactly as the
  "PR up" field of that name. It is the record that the PR merged on that run
  (`merge-seam.md` § The seam at merge), and `drain` reads it there; a line that
  is missing, shortened or stale costs one run at the merge.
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

End your turn with "PR up" in this shape as your final message (on `agy`, also
`send_message` to the caller's `conversationId`):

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
  line and the deploy line per
  implement/references/merge.md § The merge, each with the `! ` prefix, and a
  userscript PR's reload reminder:
  ! gh pr merge <pr> --repo <owner/name> --squash --match-head-commit <headRefOid>
  ! cd <primary checkout> && git pull --ff-only && python3 ~/.agents/skills/implement/selector_check.py deploy --root . --before <before>
  Once the PR reads MERGED, the cleanup is yours to run, never his:
  cd <primary checkout> && merge-cleanup --repo <primary checkout> implement-<n>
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

When `origin`'s owner is not Chris, either tier: `pr_tail.py` refuses it. Commit
on the branch, and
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
