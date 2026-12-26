---
name: planted-bugs
description: Plant bugs a user would notice, one at a time, and see which ones a repo's tests let through; on request, find redundant tests and prove each deletion safe.
disable-model-invocation: true
argument-hint: "[repo path] [part ...] [prune]"
---

# Planted bugs

Write down what the product promises, break one promise at a time in a
scratch worktree, and record which test goes red. A break no test notices is a
**miss**. It answers what reading the tests cannot: would they catch the bug
that hurts?

Three neighbors do something else. `/test-audit` judges tests by reading them,
`/mutation-audit` changes one module's code automatically and knows nothing of
the product, and `/user-trial` uses the product without looking at its tests.

## Run

1. **Scope.** Arguments: a repo path (default: here), then the parts to
   audit. A part is one thing a user can name: a script, a page, a command.
   With none named, take the parts that save a user's work first. `prune` adds
   step 5; without it no test is judged for deletion.
   First read in the repo's `AGENTS.md` what must not be started or touched.
   Done when each part has its source files, its test files, and the command
   that runs one test file against a changed source (with the build step, where
   tests read built files).
2. **Auditors.** One Opus subagent per part gets § The auditor's brief. Make
   its worktree after a fetch, with `git -C <repo> worktree add --detach
   <repo>/.claude/worktrees/planted-<part> origin/<default branch>`; where the
   repo does not ignore `.claude/worktrees/`, first add that line to its
   `.git/info/exclude`. Fill the brief's `<job-run line>` and `<k>` from the
   repo's `AGENTS.md`, else from `~/.agents/skills/flow/claude/MACHINE-LOAD.md`.
   At most two agents run at once.
3. **Skeptic.** When an auditor reports real bugs, one fresh Opus subagent
   reproduces each from its steps alone, with a script of its own.
4. **Report** to Chris: per part, bugs planted, caught, missed; then the real
   bugs, worst first; then each miss as what a user would see and the test that
   would catch it; then what was left out. File or write only what Chris
   approves: tests for the misses go in through the repo's normal lane.
5. **Prune** (only when asked). An auditor's deletion list goes to a **second
   reader**, a fresh Opus subagent with § The second reader's brief. Show Chris
   the list as it stands after that. Nothing is deleted before Chris approves,
   and the checks the reader moved land in the same change as the deletions.

Done when every bug on each list is caught, missed, without visible effect or
named as left out, every real bug was reproduced twice independently, and each
worktree made here is gone, its scripts and results first copied to
`~/.cache/agent-reviews/<repo>/planted-<date>/`.

## The auditor's brief

> Find out which bugs the tests of `<part>` in `<repo>` would let through. Work
> in `<worktree>`; commit, push and file nothing, and spawn no agents. Run every
> job over a minute under `<job-run line>`, on at most `<k>` cores. Use fakes,
> recordings and made-up data only: never the live service, a live rig or
> Chris's own profile. `<what AGENTS.md forbids>`
>
> 1. **List the bugs before you open any test.** Knowing the tests steers the
>    list toward what they cover. Sources: the help text, site and docs (one bug
>    per promise), closed bug tickets (one per past bug), the source (one per
>    way of losing or spoiling saved work). Write each as what a person would see
>    go wrong. Always include these, where the product has them, since each has
>    been a real bug:
>    - setting or pasting one value resets the others;
>    - a save writes stale values over what another tab or window saved;
>    - a removed entry comes back, or its Undo brings it back empty;
>    - a write that fails, or fails halfway, reads as done;
>    - an older copy is offered over newer work;
>    - a change made just before a reload, close or switch is lost.
> 2. **Get a clean baseline.** Run the test files you will use on unchanged code
>    and note any that are red or slow.
> 3. **Plant each bug alone.** Make the smallest source change that causes it,
>    build, and confirm that the edit is in the file the tests load. Run the
>    cheapest covering tests first and stop at the first red. Read the failure
>    message: a crash, a syntax error or a test that only compares source text
>    did not catch the bug. Restore and confirm the tree is clean before the next.
> 4. **Prove each miss.** Run it against every test file that could plausibly
>    catch it, then show the effect a person would see, clean against planted. No
>    effect: record it as `no visible effect`, not as a miss. A test that is red
>    only by chance (another run is green, or a stub happened to break) is a miss.
> 5. **For each miss, write the test that catches it**, or the exact check to
>    add to an existing test, and see it red with the bug and green without. Make
>    it wait on a state, never on a fixed time.
> 6. **Report a real bug** when clean code already does the wrong thing: exact
>    steps, expected, actual, the command that reproduces it. Search the tickets
>    first. Do not fix it.
> 7. `<with prune only>` **List redundant tests.** An entry names the test, the
>    test that stays, and the bug that turned the one that stays red with the
>    other removed. Same coverage or a similar name is no proof. Keep a test for
>    a bug somebody hit, or for lost data, unless its replacement was shown red
>    for that same bug. Then remove the whole list at once and plant every caught
>    bug again: entries that name each other as cover leave a hole only then.
>
> A run that proves nothing looks green: a name filter that matches no test, a
> planted edit that was never built, a file that never ends. Check the pass count
> and give every run a time limit.
>
> Report: the counts; a table of every bug (what a person sees, caught by, first
> red test); the misses with their tests; the real bugs; the deletion list; and
> what you left out or did not run, by name.

## The second reader's brief

> Another agent proposes deleting the tests in `<list>`. Try to prove that each
> deletion loses a check. Work in your own `<worktree>`, under the limits
> pasted here: `<limits of the auditor's brief>`.
>
> For each test, read it and its source, and list every separate thing it
> checks. Plant bugs of your own, aimed at what this test alone checks; the list's
> own proof may have broken something both tests share, which hides the
> difference. Run the test and its named cover.
> Verdict: DELETE; KEEP, with the bug only it caught; or MOVE, with the assertion
> to add to a named test first. Say when a bug is contrived, and when a verdict
> rests on reading alone.
>
> Then apply the whole list with the moved checks, run it clean, and plant the
> deciding bugs again: each must turn a remaining test red. Take a sample of the
> auditor's new tests too: each red for the reason it states, and green with a
> stall put between its steps.
