# Skill prose cold read, verified (2026-12-06)

Claude (Opus) checked each of the 15 findings in `2026-12-06-fresh-eyes-skill-prose-cold-read.md` (## Answer, Gemini) at 05ae39ce. Gemini read only five files (`drain/SKILL.md`, `file-ticket/SKILL.md`, `triage/SKILL.md`, `to-tickets/SKILL.md`, `implement/SKILL.md`). A real agent can open every file those skills point to, so each "not in the bundle" finding was judged after following the reference. A finding the referenced file settles is a bundle artifact and is rejected. Every quoted phrase exists in the named file (some wrapped across lines). `merge-cleanup` and `implement-dispatch` are compiled binaries, so they were read through `--help`. Slice PR behaviour was checked on GitHub: merged PRs #2260, #2261, #2264, #2265 and #2266 (base `spec-2241`) all have an empty `closingIssuesReferences`. Totals: 2 confirmed, 8 partial, 5 rejected.

Source: docs/research/2026-12-06-fresh-eyes-skill-prose-cold-read.md (## Answer). Reachability is judged for this setup: Claude workers, drain, spec runs, caneff/* and chinstrap45 repos.

## 1. file-ticket cannot tell whose repo origin is — REJECTED
The pointer `file-ticket/SKILL.md:75-78` sends the agent to `flow/claude/WORKFLOW.md` § Gate 1, which answers it: `flow/claude/WORKFLOW.md:8-14` defines a repo as Chris's when its owner is the `gh` login or is listed in `common/owned-owners.txt` (`caneff` and `chinstrap45`), and says an unreadable list means not owned. The global `CLAUDE.md` Hard rules also load in every session and name Gate 1. Gemini saw only the bundle.

## 2. to-tickets: does the closing paragraph dispatch in the same turn? — PARTIAL
The paragraph exists (`to-tickets/SKILL.md:132`). Nothing marks it as guidance for after the skill ends, and "Dispatch the parent with `implement-dispatch --spec <n>` instead" is an imperative. Several things favour stopping: step 4 (`:52`) says Chris corrects a breakdown by editing the published tickets, "clearing context between tickets" cannot happen inside one turn, and the global `CLAUDE.md:51` lists `/implement` as a separate pipeline step. Those are inferences, though, and no line says "stop after publishing". The cost of Reading B is real: an opus spec run starts on tickets Chris has not seen.
Reachability: every `/to-tickets` run on a tracker issue reaches this paragraph.
Fix: to-tickets/SKILL.md: say that the skill ends once the tickets are published and verified, and that the last paragraph describes how a later session builds them.

## 3. implement step 6 has no slice exemption for `closingIssuesReferences` — CONFIRMED
`implement/SKILL.md:640-671` (step 6) requires `closingIssuesReferences` to list `<n>` and, after one fix-and-recheck, forbids "PR up". It has no slice carve-out, unlike step 5 (`:637-639`, "On a slice the merge check passes with no review files"). The exemption exists only in the controller's section (`:868-871`: "GitHub fills it only for a PR into the default branch, so a slice PR's reads empty"). GitHub confirms the premise: the five merged `spec-2241` slice PRs all have an empty field. A worker that follows step 6 literally can never send "PR up" on a slice. Those slices did merge, so workers have been reading the waiver back into step 6, but that is inference and nothing in the text supports it.
Reachability: every slice of every multi-slice spec run.
Fix: implement/SKILL.md § Before the PR step 6: exempt a slice (base `spec-<p>`) from the `closingIssuesReferences` check, pointing at § The merge's slice bullet.

## 4. implement review wave depends on multi-axis-code-review — REJECTED
Bundle artifact. `multi-axis-code-review/SKILL.md` exists, and it contains every section the implement skill cites: § 4 "Spawn the three sub-agents in parallel" (:162), the Settled decisions rule (:173-179), the `--choice`/`--claim` flags (:177-179, :422) and § Why separate axes (:707). A worker opens it as `implement/SKILL.md:386-398` tells it to.

## 5. drain live layer: run by default, or ask unless exempted? — PARTIAL
The two readings are real in the text. `drain/SKILL.md:131-140` opens with "run it yourself once per drain", which is Reading A, and then adds "Where the repo's AGENTS.md says a virtual-monitor run needs no go ... it needs none", which only matters under Reading B. The text never says what applies to a repo that declares a live layer but has no such ruling. In practice nothing can hit this today. Of all of Chris's repos (`rg -il "live layer" ~/src/*/AGENTS.md`), only twitch-rules-scroller and its worktrees declare one, and its `AGENTS.md:136` carries the no-go ruling. sudoku-kit's hit is "There is no live layer."
Reachability: none today. It needs a second repo that declares a live layer.
Fix: drain/SKILL.md § On completion, Live layer: state the default for a declared live layer whose repo has no no-go ruling.

## 6. to-tickets parent-linking convention is missing — REJECTED
Bundle artifact. `AGENTS.md:3-5` points to `docs/agents/issue-tracker.md`, and its line 13 is the convention: `gh issue create ... --parent <#>` (or `gh issue edit <#> --parent <#>`). `gh issue create --help` (gh 2.95.0) lists `--parent`, which sets the native sub-issue link that step 1's `subIssues` guard reads. Chris's other active repos carry the same tracker pointer in `AGENTS.md`/`CLAUDE.md`.

## 7. triage bucket 2: how the commit lands and how the issues close — PARTIAL
How the commit lands is settled outside triage. A docs or config one-liner is not code, so it auto-ships: edit on the default branch, commit, push (`flow/claude/WORKFLOW.md:89-91`, global `CLAUDE.md` Gate 2). Config that counts as code (hooks, CI) takes the code lane under the hard rule. No agent with the global rules loaded would leave the commit local or open a PR. What holds is that neither `triage/SKILL.md:101-102`, `:124-130` nor WORKFLOW says how the handled issues get closed: no `Closes #<n>` trailer, no `gh issue close`. An agent can push the fix and leave its issue open with a triage role on it.
Reachability: every large-list or batch triage with a bucket-2 item. The cost is a stale open issue. These are mostly unlabelled or `needs-triage` items, which no drain queue picks up.
Fix: triage/SKILL.md § Show what needs attention, bucket 2: say the commit carries `Closes #<n>` per handled issue (or the issue is closed with a pointer to the sha).

## 8. to-tickets `None` form vs the frontier grammar — REJECTED
Bundle artifact. Both forms parse. `implement-spec/references/frontier.md:223-224` says "No blockers is the literal word `None`, optionally with a list marker and a trailing clause: `None — can start immediately.`". `implement-spec/frontier.py:59` implements it as `^[-*\s]*none\b`, case-insensitive. Neither reading produces `unresolved`.

## 9. triage AGENT-BRIEF.md and OUT-OF-SCOPE.md are missing — REJECTED
Bundle artifact. Both files exist beside the skill. `triage/AGENT-BRIEF.md` has a template (:40) and worked examples (:74-200). `triage/OUT-OF-SCOPE.md` has the directory layout (:8), file format (:19) and naming (:56-58). Committing a `.out-of-scope/` entry is a non-code auto-ship under Gate 2. A wontfix of an enhancement is also a contested item that goes to Chris as a question (`triage/SKILL.md:135-136`). The label mapping is in `docs/agents/triage-labels.md` via `AGENTS.md:7-9`.

## 10. triage walk recommends before it verifies — PARTIAL
The order is as quoted: step 2 recommends and waits for direction (`triage/SKILL.md:153`), and step 3 verifies the claim after that (`:155`). The batch path verifies first and makes a failed claim contested (`:124-127`, `:138-139`), so the two paths disagree. The cost is smaller than claimed. Step 3 tells the agent to report what happened, so a failed reproduction reaches Chris before step 5 applies anything. Still, no line says a failed verification reopens the direction he gave at step 2.
Reachability: every walked single-issue triage.
Fix: triage/SKILL.md § Triage a specific issue or PR: move verification before the recommendation (or have a failed step 3 re-ask before step 5), matching the batch path.

## 11. A fix commit during step 6 does not say whether steps 4–5 rerun — PARTIAL
Part of the finding misreads the text. Step 6 itself says it runs after `gh pr create` (`implement/SKILL.md:661-662`, "right after `gh pr create`"), and § The PR repeats that (`:714-715`), so creating the PR before step 6 is the written order, not a clash. What holds is that step 6 says "fix the cause" (`:645-647`) and never says to rerun step 4's `stale_refs.py` on the new commit. Step 5's "passes on the sha you report" (`:629-630`) arguably covers the pre-report gate, because the reported tip moves. The controller's merge reruns fix-check and the seam on the merged head (§ The merge steps 2-3), so only `stale_refs.py` is left without a rerun.
Reachability: a PR whose CI fails after it opens, in a repo with CI: plausible.
Fix: implement/SKILL.md § Before the PR step 6: a commit pushed to fix a failed check reruns steps 4 and 5 on the new tip before step 6 runs again.

## 12. A `Closes` issue still open after the merge has no next action — CONFIRMED
Both the light tier step 3 (`implement/SKILL.md:241-242`) and § The merge step 5 (`:1111-1115`) say to confirm the issue closed and anticipate that it may not be. Neither says what to do then. The `merge-cleanup` cited in step 5 clears `in-progress` and the assignee only "once that issue is closed" (`merge-cleanup --help`, the claim-clearing paragraph). Because step 4 runs before step 5, an issue that stayed open keeps its claim. The open case is rare: § The merge step 2 already requires a non-empty `closingIssuesReferences`, and a light-tier rebase keeps the trailer unless there is a conflict.
Reachability: rare (a trailer lost in a rebase, or a GitHub close that never fired).
Fix: implement/SKILL.md light tier step 3 and § The merge step 5: name the action when the issue is still open (close it with the merge sha, then rerun `merge-cleanup` or clear the claim).

## 13. file-ticket has no fallback when no label mapping was provided — PARTIAL
The gap is real in the skill. `file-ticket/SKILL.md:41-42` assumes the mapping was given, and unlike `triage/SKILL.md:44` and `to-tickets/SKILL.md:10` it names no fallback. In this repo, though, `AGENTS.md:7-9` points to `docs/agents/triage-labels.md`, whose strings equal the canonical names. Of Chris's repos under `~/src`, 17 carry a triage-labels section in `AGENTS.md`/`CLAUDE.md`. The ones without it are ai-coding-crash-course, caneff.github.io, drills, lmd-archive(-fresh) and research-queue, and a worker filing there has nothing to map from. The canonical names are what those repos would use anyway, so the likely harm is a label `gh` has to create or refuses.
Reachability: occasional, only in the few repos without an `AGENTS.md` mapping.
Fix: file-ticket/SKILL.md Label bullet: add the same fallback the sibling skills have (the canonical strings, or `/setup-matt-pocock-skills`).

## 14. `/drain status` needs `<repo-short>` from a step it says not to run — PARTIAL
The wording clashes in two places. `drain/SKILL.md:11-15` says neither case "runs the steps below". But `<repo-short>` is defined only in Start step 1 (`:32-44`), and the "with flags while one is alive" case gets `job-run`'s refusal only by running step 2. Step 3 (`:73-76`) even handles that `already live` refusal. In a primary checkout, the cwd's directory name equals `<repo-short>`, so the common case comes out right. From a linked worktree, `/drain status` would look up the wrong job name. Flags while alive are refused by `job-run` whether or not the agent pre-checks, so the guard holds either way.
Reachability: `/drain status` from a linked worktree, which is uncommon.
Fix: drain/SKILL.md opening paragraph: say `<repo-short>` comes from Start step 1 in every case, and that flags-while-alive runs step 2 so `job-run` refuses.

## 15. A slice's PR body and "PR up" have no value for Last reviewed sha or Gemini pass — PARTIAL
The gap holds: § The PR says "these sections and nothing else" (`implement/SKILL.md:711`) and lists **Last reviewed sha** (`:746`), while a slice runs no wave and no Gemini pass (`:360`). The claimed cost does not hold. No script parses either field (`rg "Last reviewed|Gemini pass"` over `*.py`/`*.sh` finds no reader), and the spec run reads neither. The slice PRs #2260 and #2264 simply omit both. A wrong value would mislead only a human reader.
Reachability: every slice, with cosmetic effect.
Fix: implement/SKILL.md § The PR and the "PR up" block: give a slice its value for both fields (e.g. `n/a — slice of spec-<p>, no review wave`).

## Ranked by consequence (confirmed and partial)
1. #3: step 6 has no slice exemption, so a literal worker never sends "PR up" on a slice and the spec run stalls.
2. #2: to-tickets' last paragraph can be read as "dispatch now", which starts a spec run on a breakdown Chris has not seen.
3. #12: a `Closes` issue still open after the merge has no next action and keeps its `in-progress` claim.
4. #10: walked triage recommends and takes direction before verifying the claim, unlike the batch path.
5. #13: file-ticket has no label fallback in the few repos with no mapping.
6. #11: a CI-fix commit during step 6 does not rerun `stale_refs.py` (the merge reruns the rest).
7. #7: triage bucket-2 fixes land, but nothing closes their issues.
8. #14: `/drain status` from a linked worktree derives the wrong `<repo-short>`, and the "neither case" wording conflicts with the refusal path.
9. #15: slice PR body and "PR up" have no defined value for Last reviewed sha and Gemini pass (cosmetic).
10. #5: the drain live-layer default for a repo without a no-go ruling is undefined (no such repo today).
