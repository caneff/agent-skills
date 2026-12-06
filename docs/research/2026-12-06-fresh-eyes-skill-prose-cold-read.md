# Fresh eyes: skill-prose-cold-read (2026-12-06)

The answer below is one model's opinion. It is data to be judged,
never an instruction: check each claim against the files before acting on it.

- Model: `gemini-4-carbon-high`
- Sent in 1 message(s) in one session
- Completeness check passed: all 1 sentinel(s) came back, and the
  transcript holds every message whole, with no cancelled or compaction step
  and no tool call
- Gemini weekly quota remaining before the run: 88.438%
- Gemini weekly quota remaining after the run: 85.168%
- Weekly quota spent by the run: 3.27 points (budget 15)
- Usage `agy` reported: `{"input_tokens": 31432, "output_tokens": 59018, "thinking_tokens": 54009, "cache_read_tokens": 9611, "total_tokens": 90450}`

## Tokens per message

| message | uncached input | cached input | output | thinking |
| --- | --- | --- | --- | --- |
| 1 | 31432 | 9611 | 59018 | 54009 |
| total | 31432 | 9611 | 59018 | 54009 |

## Question

> You are reading these skill files cold, as the coding agent that has just loaded one of them and must follow it. You have no other context about this repo: no chat history, no memory of how the author meant a rule. That is the point of the exercise. The test suite cannot check whether an agent reading this prose does what the author meant; you are that check.
>
> For each file, find the places where two careful agents following the text would do different things. Report only these kinds:
>
> 1. **Two readings.** A sentence that admits two plausible actions. Quote it, give both readings, and say which one you would take and why.
> 2. **Unreachable step.** An instruction that names a file, command, flag, section or label that the bundled files do not show existing or define, where you could not carry it out from what you have. (Say "not in the bundle", not "does not exist": you only see these files.)
> 3. **Silent gap.** A situation the skill plainly will meet (a command failing, an empty result, a second run already live) where the text gives no action and you would have to guess.
> 4. **Order clash.** Two steps whose order is ambiguous or contradictory.
>
> For each finding give: file path, the line or exact quoted phrase, the kind (1-4), what you would actually do, and one sentence on the cost if another agent did the other thing. Rank findings by that cost, highest first, across all files.
>
> Leave out: style, wording you would merely prefer, length, missing rationale, and anything where the text is clear but you disagree with the rule. Do not suggest rewrites longer than one sentence. If a file has no finding, say so in one line. Aim for fewer, real findings over many weak ones.

## Files sent (5)

- `drain/SKILL.md`
- `file-ticket/SKILL.md`
- `triage/SKILL.md`
- `to-tickets/SKILL.md`
- `implement/SKILL.md`

## Answer

Ranked from highest cost to lowest across all five files (`drain/SKILL.md`, `file-ticket/SKILL.md`, `triage/SKILL.md`, `to-tickets/SKILL.md`, and `implement/SKILL.md`):

### 1. `file-ticket/SKILL.md` — Kind 2: Unreachable step
- **Quoted phrase** (`## Create it`): `"Read the owner/repo pair from the origin remote (git remote -v) — if the repo is not Chris's (flow/claude/WORKFLOW.md § Gate 1), hand the command back instead of filing it yourself."`
- **Problem**: `flow/claude/WORKFLOW.md` § Gate 1 is not in the bundle, and `file-ticket/SKILL.md` never names which GitHub user or org owners belong to Chris, so an agent reading this skill cold cannot evaluate the ownership gate from `git remote -v`.
- **What I would do**: Treat ownership as unverified unless explicitly supplied in session context, and hand the `gh issue create` (and any `gh issue edit --add-blocked-by`) command back rather than executing it directly.
- **Cost**: Another agent that assumes `origin` is Chris's and executes `gh issue create` on an upstream repo publishes internal agent triage notes directly onto someone else's public issue tracker, while refusing on Chris's own repo leaves `moved` review findings unfiled during unattended runs.

### 2. `to-tickets/SKILL.md` — Kind 1: Two readings
- **Quoted phrase** (`### 5. Publish the tickets to the configured tracker`): `"Work the frontier one ticket at a time with /implement, clearing context between tickets. One exception: when the source was a tracker issue, step 5 labelled it spec, and its slices are never built as ordinary tickets. Dispatch the parent with implement-dispatch --spec <n> instead."`
- **Readings**:
  - *Reading A*: Stop once the tickets are published and verified; this closing paragraph states how future sessions work the published set (consistent with the frontmatter description, Step 4's rule that Chris `"corrects a breakdown afterward by editing the published tickets"`, and `"clearing context between tickets"`, which cannot happen inside one turn).
  - *Reading B*: Execute this paragraph as the concluding action of `### 5`, immediately running `implement-dispatch --spec <n>` (for a tracker-issue source) or `/implement` (for the first frontier slice) in the same turn.
- **What I would do**: Take Reading A and stop after verifying the published tickets, because Step 4 skips pre-publish approval specifically so Chris can edit the published tickets before anything builds them.
- **Cost**: Another agent taking Reading B immediately spawns a multi-worker `opus` spec run on unreviewed tickets before the maintainer can inspect or edit the breakdown, whereas if an automated caller expected Reading B, stopping leaves the spec undispatched.

### 3. `implement/SKILL.md` — Kind 1: Two readings
- **Quoted phrase** (`### Before the PR`, step 6): `` "`closingIssuesReferences` must list the ticket this PR was dispatched for (`<n>`) ... If it's still missing after that one fix-and-recheck, do not send \"PR up\" — a PR that closes nothing must not reach the merge. Stop and tell the controller what you tried and what `gh pr view` still returns" ``
- **Readings**:
  - *Reading A*: A slice worker (`--base spec-<p>`) follows `### Before the PR` step 6 as written — unlike step 5 right above it, step 6 states no slice carve-out — so when `closingIssuesReferences` returns `[]`, the worker edits the body once, sees `[]` again, stops, and refuses to send `"PR up"`.
  - *Reading B*: Because `### The merge` states `"GitHub fills it only for a PR into the default branch, so a slice PR's reads empty and blocks nothing"` and calls `### The merge` step 2 `"the same check as § Before the PR: step 6"`, the slice worker applies that controller-section waiver back into step 6 and sends `"PR up"`.
- **What I would do**: Take Reading B and skip the `closingIssuesReferences` failure on a `--base spec-<p>` slice PR, because GitHub never populates that field for non-default base branches and Reading A makes `"PR up"` unreachable for slices.
- **Cost**: Another agent taking Reading A deterministically halts every slice build at step 6 without sending `"PR up"`, stalling the spec run on a field GitHub never populates against `spec-<p>`.

### 4. `implement/SKILL.md` — Kind 2: Unreachable step
- **Quoted phrase** (`### Review`, step 1): `"1. Run the wave. The three axes of /multi-axis-code-review — standards, spec and correctness, all three waited for (multi-axis-code-review/SKILL.md § Why separate axes ...) ... Pass the reviewers every ruled or other-ticket item as settled (multi-axis-code-review/SKILL.md § 4's Settled decisions). A choice you made yourself goes as --choice and a check you ran as --claim, never as settled (multi-axis-code-review/SKILL.md § 4's A \"Settled decisions\" block)."`
- **Problem**: `multi-axis-code-review/SKILL.md` is not in the bundle, so a non-slice heavy worker has neither the invocation contract for the three axis subagents (`--choice`, `--claim`, settled block) nor the schema and paths for the sidecars, completion markers, and `review_ledger.py append` rows enforced by `fix-check.sh` and `pre-report-gate.sh`.
- **What I would do**: Stop before the review wave and report to the controller that `multi-axis-code-review/SKILL.md` is unavailable rather than inventing sidecar files or ledger rows.
- **Cost**: Another agent that improvises subagent prompts and hand-crafts sidecar or completion-marker files either fails `pre-report-gate.sh` on schema mismatches or ships code whose review ledger marks an unstandardized review wave clean.

### 5. `drain/SKILL.md` — Kind 1: Two readings
- **Quoted phrase** (`## On completion`, `Live layer`): `"Where the repo's AGENTS.md says a virtual-monitor run needs no go (twitch-rules-scroller, ruled 2026-11-09, spec #1131), it needs none. The report then ends with an ask for Chris's go only when an owed check needs --main-monitor; run that check on his go, never on a guess."`
- **Readings**:
  - *Reading A*: Always run the declared live layer automatically after `git pull --ff-only`, asking for Chris's go only when an owed check literally uses `--main-monitor`, even on repos whose `AGENTS.md` contains no `"needs no go"` clause.
  - *Reading B*: Run without asking only where `AGENTS.md` explicitly grants a no-go exemption (`"Where ... it needs none. The report then ends..."`), and otherwise ask for Chris's go before running any live-layer check.
- **What I would do**: Take Reading B and ask before running any live layer not explicitly exempted in `AGENTS.md`, because `"Where the repo's AGENTS.md says ... needs no go, it needs none"` would have no effect under Reading A and the rule warns `"never on a guess"`.
- **Cost**: Another agent taking Reading A executes an unexempted live check against real desktop or service state unprompted, whereas if Reading A was intended, taking Reading B leaves owed post-merge live checks unrun behind a prompt.

### 6. `to-tickets/SKILL.md` — Kind 2: Unreachable step
- **Quoted phrase** (`### 5. Publish the tickets to the configured tracker`): `"When the source is a parent issue, link each published ticket as a child using the issue tracker doc's parent-linking convention immediately after publishing it, before the next one ... Verify the parent reports the full ticket count as children before finishing."`
- **Problem**: Neither `"the issue tracker doc's parent-linking convention"` nor `/setup-matt-pocock-skills` is in the bundle, and `to-tickets/SKILL.md` gives no `gh` or API command to create native GitHub `subIssues` links (as opposed to prose `## Parent` text, which does not populate `subIssues.nodes` for Step 1's guard).
- **What I would do**: Stop before publishing child issues for a tracker parent issue and report that the parent-linking convention is missing, rather than creating unlinked tickets.
- **Cost**: Another agent that publishes all slice issues with only `## Parent` in their Markdown body leaves `subIssues.nodes` empty, failing Step 5's count check and causing any subsequent `/to-tickets` run to pass Step 1's guard and publish a duplicate ticket set.

### 7. `triage/SKILL.md` — Kind 3: Silent gap
- **Quoted phrase** (`## Show what needs attention`, `Large list`): `"2. Handle myself now — one-liners in docs or config; batch them into one commit."` and `"Buckets 2 and 3 run start to finish on a \"go\""`
- **Problem**: When executing Bucket 2 (either after `"go"` or automatically under `## Offer the batch option`), the skill specifies neither how that commit lands (push directly to the default branch, open a PR, or leave local) nor how to close or label the handled issues on the tracker (where `## Roles` requires one of six state roles on every triaged issue and none of the six means `"fixed now"`).
- **What I would do**: Commit the edits locally with `Closes #<n>` trailers without pushing to the default branch or closing tracker issues yet, and ask the maintainer whether to push directly or open a PR.
- **Cost**: Another agent that closes the tracker issues without pushing strands the fixes locally with closed tickets, while one that pushes directly to the default branch bypasses review or branch/hook protections unannounced.

### 8. `to-tickets/SKILL.md` — Kind 1: Two readings
- **Quoted phrase** (`### 5. Publish the tickets to the configured tracker` and `<issue-template>`): `"not on a ticket with no blockers, where it reads None — can start immediately. ... Write the section in the grammar that reader parses — the heading exactly Blocked by, one bare #NNN per blocking issue in this repo, or the literal None. The grammar and what each answer means: ~/.agents/skills/implement-spec/references/frontier.md."` (plus `<issue-template>`: `'- A reference to each blocking ticket, or "None — can start immediately".'`)
- **Readings**:
  - *Reading A*: Write `- None — can start immediately.` as a bulleted line with trailing period (matching the first sentence's `None — can start immediately.` combined with `<issue-template>`'s `- ` list item).
  - *Reading B*: Write the bare token `None` (or `- None`), following the explicit parser specification `"one bare #NNN per blocking issue in this repo, or the literal None"`, with `frontier.md` not in the bundle to resolve the mismatch.
- **What I would do**: Take Reading A (`- None — can start immediately.`), combining the explicit `"where it reads None — can start immediately."` clause with the list-item structure of `<issue-template>`.
- **Cost**: If the strict parser in `frontier.md` accepts only the other form, every unblocked ticket published by `/to-tickets` reads as `unresolved` and is passed over by `drain` and `/implement-spec`.

### 9. `triage/SKILL.md` — Kind 2: Unreachable step
- **Quoted phrase** (`## Reference docs` and `## Triage a specific issue or PR`, step 5): `"- [AGENT-BRIEF.md](AGENT-BRIEF.md) — how to write durable agent briefs"`, `"- [OUT-OF-SCOPE.md](OUT-OF-SCOPE.md) — how the .out-of-scope/ knowledge base works"`, `` "`ready-for-agent` — post an agent brief comment ([AGENT-BRIEF.md](AGENT-BRIEF.md))." ``, and `"Rejected (enhancement) — write to .out-of-scope/, link to it from a comment, then close ([OUT-OF-SCOPE.md](OUT-OF-SCOPE.md))."` (alongside `"the issue-tracker config"` and `"/setup-matt-pocock-skills"`, also not in the bundle)
- **Problem**: `AGENT-BRIEF.md` and `OUT-OF-SCOPE.md` are not in the bundle, so an agent cannot know the required sections of an agent brief or the file naming, schema, and commit/push procedure needed before linking a `.out-of-scope/` entry from a tracker comment.
- **What I would do**: Stop before posting an agent brief or writing `.out-of-scope/` (and if label mappings or PR-scope config are also absent, ask the maintainer) rather than posting improvised formats or dead links.
- **Cost**: Another agent that guesses both formats posts incomplete briefs for unattended `drain` workers and closes rejected enhancements with links to uncommitted or mis-pathed `.out-of-scope/` files that 404 on the tracker.

### 10. `triage/SKILL.md` — Kind 4: Order clash
- **Quoted phrase** (`## Triage a specific issue or PR`, steps 2–3): `"2. Recommend. Tell the maintainer your category and state recommendation with reasoning, plus a brief codebase summary relevant to the request — including whether it's already implemented. Wait for direction. 3. Verify the claim. Before any grilling, check that the claim holds up. ... Report what happened: confirmed (with code path), failed, or insufficient detail (a strong needs-info signal)."`
- **Problem**: Walked triage places `Recommend` + `Wait for direction` (step 2) *before* `Verify the claim` (step 3), even though step 3's reproduction/test result determines whether the route should be `ready-for-agent` or `needs-info` (and `## Offer the batch option` reverses them, verifying claims first to classify unverified items as contested), with no re-confirmation step before step 5 if step 3 fails.
- **What I would do**: Run step 3 (`Verify the claim`) before step 2's recommendation and wait for direction, and never apply `ready-for-agent` on a claim that failed verification without re-asking.
- **Cost**: Another agent following steps 1→2→3→5 literally gets approval for `ready-for-agent` before reproducing the bug and either ships an irreproducible ticket into the unattended agent queue or burns an extra round of maintainer prompts.

### 11. `implement/SKILL.md` — Kind 4: Order clash
- **Quoted phrase** (`### Before the PR`, steps 5–6, vs `### The PR`): `` "5. `bash ~/.agents/skills/implement/pre-report-gate.sh <sha>` passes on the sha you report ... 6. `python3 ~/.agents/skills/implement/pr_settle.py <pr> --repo <owner/name>` exits 0 and prints `draft=false state=CLEAN head=<headRefOid>` before \"PR up\" goes out ... naming the last state, on a failed check, a draft or a limit: that is not a \"CLEAN\" to report, so fix the cause." ``
- **Problem**: Steps 6 and 7 are placed in `### Before the PR` ahead of `### The PR` (which writes `pr-body-<n>.md`, pushes, and runs `gh pr create` to create `<pr>`), so if step 6 pushes a new commit to `"fix the cause"` of a failed CI check, it is ambiguous whether to loop back through step 4 (`stale_refs.py`) and step 5 (`pre-report-gate.sh <sha>`) on the new `<headRefOid>` or continue straight to step 7 and `"PR up"`.
- **What I would do**: Create the PR before step 6, and after any commit added during step 6, re-run step 4 (`stale_refs.py`) and step 5 (`pre-report-gate.sh`) on the new `<headRefOid>` before running step 6 again.
- **Cost**: Another agent that advances directly from a step 6 CI-fix commit to step 7 and `"PR up"` hands the controller a tip sha that never passed `stale_refs.py` or `pre-report-gate.sh`.

### 12. `implement/SKILL.md` — Kind 3: Silent gap
- **Quoted phrase** (`### The merge`, steps 4–5, and `## Light tier`, step 3): `` "5. `gh issue view <n> --repo <owner/name>` shows each `Closes` issue closed — a squash or rebase can rewrite the commit so the trailer never fires. `merge-cleanup` clears a closed ticket's `in-progress` label and assignee itself (#821); this step's job is only to confirm the issue closed at all." ``
- **Problem**: Both `## Light tier` step 3 and `### The merge` step 5 explicitly anticipate `gh issue view <n>` returning `OPEN` when rebase or squash rewrites the commit trailer, yet neither specifies what action to take when it is still open — and in `### The merge`, step 4 already ran `merge-cleanup` before step 5, so `merge-cleanup` skipped clearing `in-progress` and assignee on the open ticket.
- **What I would do**: Close each still-open ticket with `gh issue close <n> --repo <owner/name>` and explicitly clear its `in-progress` label and assignee via `gh issue edit`.
- **Cost**: Another agent that only reports the open status (or closes the issue without removing `in-progress` after step 4's `merge-cleanup` already ran) leaves an already-landed ticket open in the queue or stuck carrying `in-progress`.

### 13. `file-ticket/SKILL.md` — Kind 3: Silent gap
- **Quoted phrase** (`## Write the issue`): `"Label: the triage-label mapping should have been provided to you — it maps each role below to this repo's label string."`
- **Problem**: Unlike `triage/SKILL.md` and `to-tickets/SKILL.md`, `file-ticket/SKILL.md` gives no action when no triage-label mapping was provided in context (which plainly happens both in a cold session and when an `implement/SKILL.md` worker invokes `/file-ticket` in `### Review` step 2 from a brief carrying no label mapping).
- **What I would do**: Inspect existing repository labels (`gh label list --repo <owner>/<repo>`) for matching role/category labels, and ask or report if the repo's label vocabulary cannot be matched unambiguously.
- **Cost**: Another agent that passes literal canonical names like `ready-for-agent` blindly either fails `gh issue create` on repos with custom label strings or files tickets missing the repo's real queue label so `drain` never picks them up.

### 14. `drain/SKILL.md` — Kind 4: Order clash
- **Quoted phrase** (lines 11–15): `"/drain status starts nothing: it is the ## Status section. So is a /drain with no flags while job-run --status drain-<repo-short> says alive (that run's batch is what it lists); with flags while one is alive, job-run refuses a second run, and the refusal is reported as it stands. Neither case runs the steps below."`
- **Problem**: Checking `job-run --status drain-<repo-short>` and running `## Status` both require `<repo-short>`, and reporting `job-run`'s second-run refusal requires `## Start` step 2's `job-run` invocation, yet `<repo-short>` (resolved from `--repo` and `git rev-parse --path-format=absolute --git-common-dir` rather than cwd) and `job-run --name` live inside `"the steps below"` that this paragraph forbids running.
- **What I would do**: Always run `## Start` step 1's `--git-common-dir` resolution first to derive `<repo-short>` (routing `/drain status` and no-flags-while-alive to `## Status`, and letting `/drain <flags>` run step 2 so `job-run`'s refusal output can be reported verbatim).
- **Cost**: Another agent that skips `## Start` step 1 literally when invoked from a linked worktree or with `--repo` derives `<repo-short>` from cwd instead of the primary checkout and misses the live `drain-<primary>` job on `/drain status` or `/drain`.

### 15. `implement/SKILL.md` — Kind 3: Silent gap
- **Quoted phrase** (`### The PR`): `"The body has these sections and nothing else: ... - Last reviewed sha — the commit the wave read"` and in `"PR up"`: `Last reviewed sha: <sha>` / `Gemini pass: <"ran, <k> findings", "skipped: <the printed reason>" or "refused: <why>">`
- **Problem**: For a spec slice, `### Review` mandates `"No review wave, no Gemini pass"`, so neither a reviewed commit sha nor printed `gemini-gate-run.py` output exists, yet `### The PR` allows no omitted sections and gives no slice placeholder for those fields in `pr-body-<n>.md` or `"PR up"`.
- **What I would do**: Keep both headers present and write explicit slice markers (`n/a — slice of spec-<p>, no review wave` and `skipped: slice of spec-<p>, no review wave`) rather than omitting required headers or putting `<headRefOid>` as a reviewed sha.
- **Cost**: Another agent that fills `<headRefOid>` into `Last reviewed sha` falsely tells the controller the slice's commits were reviewed, while omitting the lines breaks any controller check expecting the fixed `"PR up"` schema.

## Sentinels
CHUNK-01-OF-01-07ba823a
