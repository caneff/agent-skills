## The merge

The controller merges on a repo Chris owns; Chris reads it after via
`/landed`, and revert is the undo. There is no review step here: the review
wave ran in the worker's `review.md` § Review, and what the controller checks
is
mechanical.

**A slice merges into its spec's integration branch** (#1460). A slice
(`slice.md` § A slice) is known by its recorded base, read in the primary
checkout. `drain`
merges it by its own gate (`drain/CONTRACT.md` § A spec parent). Merged by hand,
it takes these steps with three substitutions:

- **The base is `spec-<p>`.** Read it for `<default>` throughout, the merge
  sha of step 6 included. Step 2 adds `baseRefName` to its `gh pr view`
  fields, and it must read `spec-<p>`: fix-check passes a slice with no
  review files, so a slice PR opened against `<default>` would land there
  unreviewed. Fix-check reads the same base off GitHub and refuses such a
  PR too. It goes back to the worker for
  `gh pr edit <pr> --repo <owner/name> --base spec-<p>`.
- **The seam check reads `origin/spec-<p>`** wherever `merge-seam.md` names
  `origin/<default>`. In a repo that declares its CI runs the seam,
  `merge-seam.md`'s paragraph on it replaces the check.
- **`closingIssuesReferences` is not required.** GitHub fills it only for a
  PR into the default branch, so a slice PR's reads empty and blocks nothing.
  The slice ticket stays open until the spec's integration PR closes it, so
  step 5 has no closed issue to confirm.

Not-draft, CLEAN, fix-check and `--match-head-commit` still apply, and step
4's `merge-cleanup` reads the same recorded base.

**The integration PR** (base `<default>`, head `spec-<p>`) merges by these
steps unchanged, its merge check keyed on the spec number:
`fix-check.sh <p> origin/spec-<p>`. Step 5 confirms every slice and the spec
closed.

1. **Check who merges twice** (a one-way door, below step 3's merge line, is
   a second way a PR becomes Chris's): the live labels
   (`gh issue view <n> --repo <owner/name> --json labels`) are the primary
   signal — `ready-for-human` stays on a Chris-merges ticket through its
   whole build, so it still reads even from a controller compacted or
   resumed since dispatch. "Chris merges" in the dispatch report or the
   worker's "PR up" is the second signal, for a ticket dispatched before this
   rule. Either one present → the exception below; Chris can also relabel a
   ticket mid-build. If "PR up" says "Chris merges" but the other two sources
   disagree — no `ready-for-human` label, and no "Chris merges" in the
   dispatch report — do not decide alone either way: hand Chris the merge
   line as in the exception below, and name the disagreement.
2. **The PR is still not-draft, CLEAN (`pr_settle.py` exit 0, #2888), closes what it should, and every
   finding is disposed** — the
   same check as `pr.md` § Before the PR: step 6 (`pr_settle.py` with no
   `--merge`
   waits out `UNKNOWN` and running checks), rerun because `main` may have
   moved since "PR up". `closingIssuesReferences` empty or missing the
   ticket blocks the merge same as a draft or a conflict does — a PR that
   closes nothing does not merge. So does a heavy PR whose
   findings are not all disposed (#1401):
   `bash ~/.agents/skills/implement/fix-check.sh <n> origin/implement-<n>`
   (`<n>` the clump's lowest ticket, run from the primary checkout after
   `git fetch origin`) must exit 0, or the merge waits and the worker is sent
   back to `review.md` § Review step 3. It reads the review cache by the
   checkout's own
   key, so no repo name is filled in, and `origin/implement-<n>` is the head
   the PR merges, which the `fixed` shas must be on: the local branch can hold
   a commit that was never pushed. Exit 2 is the environment's (git, `gh`), not
   a refusal the worker can fix. A slice passes it on its recorded base, with
   no review files (`slice.md` § A slice). Then read the report's
   `Cleanup blockers` field: every line but the worker's own `live-session` is
   ruled on now, while the worker is alive to commit or move it, bar a
   `scratch` line (`pr.md` § Before the PR step 7) — kept
   evidence moved out, or Chris asked whether `--discard` may take it — never
   discovered from `merge-cleanup`'s refusal after the merge.
3. Merge. First read `merge-seam.md` § The seam at merge. It says
   when the worker's green run is enough, the one run owed when it is not, and
   the extra runs. A PR
   that changes what a user script shows also reads
   `visual-prs.md` § The merge-time screenshot. The merge waits on
   both.

   Immediately before the merge, `git fetch origin` again and read
   `git rev-parse origin/<default>` as `<before>`, the default branch just
   before this merge, for step 7's deploy. A base that moved owes no run.

   ```
   python3 ~/.agents/skills/implement/pr_settle.py <pr> --repo <owner/name> --head <headRefOid> --merge
   ```

   It settles the PR to CLEAN again, then runs `gh pr merge --squash
   --match-head-commit <headRefOid>`, retrying GitHub's "Base branch was
   modified" refusal (#1526), and exits non-zero naming the last state on any
   limit. After a merge it prints `merged=<sha>`, the squash commit.
   `merged=unread` means it merged, and the `gh pr view` line on stderr reads
   the sha. Exit 3 (checks still running at `--checks-seconds`) is rerun as it
   stands, never wrapped in a wait loop of your own (#2139). **Exit 4 is a
   one-way door** (#2424): the PR body has no bare `Door: two-way` line, or
   has a `Door:` line of any other value (a line in a list, fence, quote or
   comment does not count), or a two-way spec integration PR over a slice PR
   whose `Door:` line is not two-way (the refusal names them; a slice with no
   `Door:` line holds nothing), and nothing merged. A slice
   PR into `spec-<p>` never exits 4 for its door (#2503). It is not a failure: hand Chris the lines of the
   exception below, with the refusal's own words, and never edit the body to
   get past it. `--head` is required: the match binds the merge to the
   head the seam ran on (step 2's `headRefOid`), and GitHub refuses it
   atomically if the head moved since. It refuses a repo that is not
   Chris's (`flow/claude/WORKFLOW.md` § Gate 1), as the ownership hook does
   for a bare `gh pr merge`. The
   `ready-for-human` merge line, in the `--chris-merges` report block of
   `pr.md` § The PR, is a bare `gh pr merge` with the same flag, which Chris
   runs.

   **Exit 75 from the merge line is a live run** (#2426): the PR changes
   scripts that runs read in place (`run_hold.MACHINERY`, into the default
   branch of the skills repo), and a drain is alive
   (`implement/run_hold.py`'s docstring says what counts). Nothing merged. Leave
   the PR open and tell Chris `deferred: <the printed reason>`. Nothing wakes
   you when that run ends: step 3 is rerun when Chris asks.

   No `--delete-branch`: git refuses to delete a branch a worktree has
   checked out, and the merge fails on it; `merge-cleanup` removes the
   workspace and deletes the branch after.
4. **Answer every outstanding question from this worker**, then **wait for
   it to go idle** (`SendMessage` with `notify_when_idle: true`), then clean
   up from the primary checkout. The answer goes **before cleanup**, which ends
   the worker and with it the only channel the answer had. Outstanding means
   asked and not yet answered, a question you mean to refuse included.

   ```
   cd <absolute primary checkout> && merge-cleanup --repo <absolute primary checkout> --unlock-agent <agent id> implement-<n>
   ```

   Its live-session guard refuses a worker still `working`; an idle one it
   stops itself.
5. **`gh issue view <n> --repo <owner/name>` shows each `Closes` issue
   closed** — a squash or rebase can rewrite the commit so the trailer never
   fires. `merge-cleanup` clears a closed ticket's `in-progress` label and
   assignee itself (#821); this step's job is only to confirm the issue
   closed at all. One still open is closed with the merge sha
   (`gh issue close <n> --repo <owner/name> --comment "Merged in <sha>"`,
   the sha being step 6's), and `merge-cleanup`, which step 4 already ran,
   runs again so it clears the closed ticket's `in-progress` label and
   assignee; with the cleanup refusing, clear the claim by hand
   (`gh issue edit <n> --repo <owner/name> --remove-label in-progress
   --remove-assignee <login>`).
6. Record "merged, sha X" for the closing report, X being step 3's
   `merged=<sha>`, the squash commit on the base branch.
   Chris is sent nothing per merge: he reads `/landed` after.

7. **Deploy** (#2296). A slice deploys nothing: it merges into `spec-<p>`,
   and the integration PR's merge deploys the spec. After any other merge, in
   the primary checkout, after `git pull --ff-only`, with step 3's `<before>`:

   ```
   python3 ~/.agents/skills/implement/selector_check.py deploy --root . --before <before>
   ```

   It runs the repo's `Deploy` line
   (`implement-spec/references/closing-ticket.md`) with `{before}` filled and prints each `Still owed, by eye:` line (the repo's
   `Owed marker`) as `deploy: <line>`: carry every one verbatim into the
   report. A repo with no `Deploy` line prints `no deploy declared`: say so.
   Exit 1 is `deploy failed: <why>`, which includes a `<before>` that is not
   a commit and a checkout off the default branch, and exit 2 an unreadable
   declaration: report either as a failed deploy, never as no deploy.

   Then run § The run-close live step.

**The one exception: a `ready-for-human` ticket** ("Chris merges"), or a
one-way PR (step 3's exit 4). Nothing merges automatically. After step 3's
seam check (a red run goes to the worker, not to Chris), hand Chris the merge line and (for a merge into `<default>`, not a
slice) the deploy line, each with the `! ` prefix and paths expanded, and no
cleanup line: ask him to reply `merged` once they have run, and stop merging.
The deploy line follows the merge line (#2296), as the `--chris-merges` block
gives it (`pr.md` § The PR), with `<before>` read from `git rev-parse
origin/<default>` when it is handed over: a sha at or before Chris's merge, so
the deploy covers it. The line prints the owed `Still owed, by eye:` lines for
Chris to read. A PR whose diff touches a userscript (twitch-rules-scroller's
`sudokupad-sync.user.js` or `sudokupad-sync.stub.user.js`) also gets the
reminder: "reload the puzzle tab so it runs the new userscript".
Why: Chris marked that work for his own hands, or a revert would not undo it,
so he sees it before it lands.

**After Chris merges, the cleanup is yours.** Each time you next wake (his
reply, a worker's return) and before a closing report, read the PR; never
poll for it:

```
gh pr view <pr> --repo <owner/name> --json state,mergeCommit
```

When `state` is `MERGED` and `mergeCommit.oid` is non-empty, run steps 4 to 6
with `mergeCommit.oid` as the merge sha (passing `--unlock-agent <agent id>`
from the run file for a subagent worker), then,
for a merge into the default branch, § The run-close live step. Its deploy
line stays Chris's. Any other state, a null `mergeCommit`, or a read that
fails leaves the workspace as it is. A session that ends before Chris merges
leaves cleanup to the single-branch command (`merge-cleanup --repo <primary
checkout> <branch>`, with `--unlock-agent <agent id>` from the run file for a
subagent): `merge-cleanup --reap` covers only unlocked `implement-*`
workspaces and neither removes `spec-<n>` nor unlocks a subagent worktree.

## The run-close live step

`drain` and `/implement` (§ The merge step 7) each run this once, after the
last merge, before they call a run green (#2296).
Say "live layer not run: nothing merged" when nothing merged. The layer is
declared in the repo's `AGENTS.md` § End-to-end seam, above its merge seam. With
none declared, say "no live layer declared" and list every owed live check,
ticket by ticket (#2331).

1. **Run the layer** on merged `main`, in the primary checkout after `git pull
   --ff-only`, with the owed live checks: the "Live check after merge" items of
   the merged tickets and every `deploy:` line of § The merge step 7.
2. **Open `scenes.html`**, where the repo delivers one, **and look at every
   board box**, per `~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § Judging
   visual work. A green log is not that look: a box that is blank, solid,
   misplaced or unlike its siblings is red.
3. **It needs Chris's go** unless the repo's `AGENTS.md` says a virtual-monitor
   run needs none. Even there, a check that needs `--main-monitor` or
   `--cursor-bench` waits for it. End the report with the ask, never run on a
   guess.
4. **Red** gets a fix or revert ticket, named in the report.
5. **Exit 75 is not red** (`drain/SKILL.md` § The seam's exit codes): say "live
   layer not run: <its last line>", list the owed checks as still owed, file
   nothing and do not retry.
