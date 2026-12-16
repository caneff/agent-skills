---
name: multi-axis-code-review
description: Review the changes since a fixed point (commit, branch, tag, or merge-base) — or the union of a list of landed shas — along three axes — Standards (does the code follow this repo's documented coding standards, the Fowler smell baseline, and the over-engineering lens?), Spec (does the code match what the originating issue/spec asked for?) and Correctness (how does it fail in the field, and does every new test actually witness its claim?). Runs the three reviews in parallel sub-agents, waits for all of them, and reports every finding side by side. It replaces the built-in `/code-review` in the implement lane. Use when the user wants a branch, PR, or work-in-progress diff checked against its spec, the repo's standards, and runtime failure.
---

Review of the diff between `HEAD` and a fixed point the user supplies — or of
the union of a list of landed shas (`references/capture.md` § Sha-list mode) — along
three axes (it was two until #732; callers still saying "two-axis" mean this):

- **Standards** — does the code conform to this repo's documented coding standards?
- **Spec** — does the code faithfully implement the originating issue / spec?
- **Correctness** — how does it fail in the field, and does each new test witness what it claims?

The axes run as **parallel sub-agents** so they don't pollute each other's context, then this skill aggregates their findings.

The issue tracker should have been provided to you — run `/setup-matt-pocock-skills` if `docs/agents/issue-tracker.md` is missing.

## Process

### 1. Pin the fixed point, or take the sha list

**Which input is this?** Decide before anything else. A list of commits *to
review* — one sha or twenty — is sha-list mode, never a fixed point.
Take that branch first, because a single named commit reads as both and the two
answers differ: as a fixed point it means everything that landed *after* that
commit, as a one-element list it means that commit's own first-parent diff. A
list means the second, whatever its length, and a list of one is the shape a
caller reaches for first — after a single squash-merge.

Otherwise, whatever the user said is the fixed point — a commit SHA, branch name, tag, `HEAD~5`, etc. If they gave one, use it as-is and skip straight to capturing the diff command below.

If they didn't specify one, don't default to the local default branch — in a long-lived worktree it can sit far behind the remote, and a diff against it pulls in commits that were already squash-merged upstream, producing findings on code that isn't part of this change. Instead, resolve the fixed point fresh:

1. `git fetch origin` — if this fails (no network, no remote, auth error), say so explicitly to the user before continuing: "fetch failed, falling back to the local default branch — findings may include already-merged commits." Then use the local default branch as the fixed point and skip to capturing the diff command.
2. On a successful fetch, discover the remote's default branch — don't hard-code `main`: `git remote show origin | sed -n 's/.*HEAD branch: //p'` (or `git symbolic-ref refs/remotes/origin/HEAD` if already set).
3. Use `origin/<default>` (e.g. `origin/main`) as the fixed point.

Command sequence for the no-argument case:

```
git fetch origin
default=$(git remote show origin | sed -n 's/.*HEAD branch: //p')
fixed_point="origin/$default"
```

Capture the diff command once: `git diff <fixed-point>...HEAD` (three-dot, so the comparison is against the merge-base). Also note the list of commits via `git log <fixed-point>..HEAD --oneline`.

The diff *itself* is captured to a file in step 4 (`references/capture.md`), where the report directory and the issue number are both known; the command keeps its place in every prompt as the provenance record and the fallback.

Before going further, confirm the fixed point resolves (`git rev-parse <fixed-point>`) and the diff is non-empty. A bad ref or empty diff should fail here — not inside three parallel sub-agents.

In sha-list mode there is no fixed point: read [`references/capture.md`](references/capture.md) § Sha-list mode, for its semantics and refusals.

### 2. Identify the spec source

Look for the originating spec, in this order:

1. Issue references in the commit messages (`#123`, `Closes #45`, GitLab `!67`, etc.) — fetch via the workflow in `docs/agents/issue-tracker.md`.
2. A path the user passed as an argument.
3. A spec file under `docs/`, `specs/`, or `.scratch/` matching the branch name or feature.
4. If nothing is found, ask the user where the spec is. If they say there isn't one, the **Spec** sub-agent will skip and report "no spec available".

### 3. Identify the standards sources

Anything in the repo that documents how code should be written, such as `CODING_STANDARDS.md` or `CONTRIBUTING.md`.

**List them from the worktree, never from memory** (#1329). Briefs once
contradicted each other on whether `docs/agents/defect-classes.md` exists in
the same repo, because the caller asserted it. Step § 4 of this file has
`render-brief.py` run the existence check itself: it lists the standards files
present in the worktree, names `docs/agents/defect-classes.md` as a source only when it
exists there, and prints the three defect shapes inline when it does not. Those
shapes live in [`briefs/defect-shapes.md`](briefs/defect-shapes.md), one line
each, so a repo without the file is still checked for them; a prompt written
without the renderer does the same `ls` first and pastes that file.

On top of whatever the repo documents, the Standards axis always carries the smell baseline and the over-engineering lens: [`references/standards-baseline.md`](references/standards-baseline.md). The Standards reviewer reads it; it binds even when a repo documents nothing.

### 4. Spawn the three sub-agents in parallel

Run the usage gate first (*A rate-limited axis did not run*, below): exit 20
spawns nothing.

Spawn all three with the plain `Agent` tool, `subagent_type: diff-reviewer`, fire-and-return: no `name`, no teammate messaging. This is what makes the result reach *you* as the agent's completion notification — even when you yourself are a subagent of some other caller, provided the reviewer never stops with a background shell of its own live (`docs/research/2026-12-16-nested-agent-report-routing.md`). A named background teammate parks its report for `SendMessage`/`ListAgents` instead, and when you're a subagent nothing is polling for that: the report idles or lands nowhere.

Pass `model: opus` to all three. Review is Opus-tier and the user reads every line before merge, so a miss is caught downstream — do not let them inherit the session model.

The `diff-reviewer` agent definition (`flow/claude/agents/diff-reviewer.md`, installed at `~/.claude/agents/diff-reviewer.md` by `flow/install.sh`) carries the standing brief and points back at this file and `references/standards-baseline.md`, so a prompt passes only what is specific to this diff. If `diff-reviewer` is not among the available agent types, run `bash flow/install.sh` and it will be; failing that, spawn without `subagent_type` and paste § 3, `references/standards-baseline.md` and the axis brief in full — the reviews still run, at the cost of the paste.

**Settled decisions.** This is the one home for the rule; every caller passes the list and points here rather than rewording it. Every prompt carries a settled-decisions list: what the owner already ruled on — at a grill, in the issue's `**Settled:**` comments, or in an earlier round — one line each. With nothing settled, say so — "settled decisions: none" — rather than dropping the line, so the reviewer knows the list is empty and not forgotten. A reviewer that re-raises a settled decision costs a round the fixer spends re-arguing it, and a reviewer with the issue in reach reads those comments itself before writing a finding.

**A "Settled decisions" block carries only what Chris or the controller ruled**
(#1400). A choice the worker made itself is named as the worker's and marked
flag-if-you-disagree (`--choice`) — never listed as settled, because settled
tells the reviewer not to look. A check the worker ran itself is handled the
same way: its result goes to the reviewer as a claim to re-run (`--claim`),
never as settled. A verification brief hands the worker's claimed dispositions
to the verifier as claims to check — never as settled, and never with the
outcome pre-assigned, because a verdict written into the brief is the verdict
that comes back.

**A reviewer does its own reading and running and spawns no nested subagent**,
because deeper nesting risks uncounted subagent depth and misrouted reports if
a child stops with a background shell live; a task too large for one agent is
reported as such and stopped. **A brief that asks an agent to run solves, builds or test gates on
this box states the worker count and a wall-clock ceiling**, because three
reviewers each defaulting to 8 workers is 24 cores for one diff.

**A finding names the file and the intent, not the edit.** This is the one home for the rule; callers point here rather than reword it. Say where the problem is and what outcome is wrong; the fixer owns the file and picks the change. The observable: a finding never contains a command to run. A finding written as a patch to apply verbatim ("exactly these, nothing else", or a `git checkout <sha> -- <path>` the fixer is told to paste) turns one round into four — the fixer stops reading for the problem and starts applying the script, so a wrong script lands four times instead of being caught once.

Every prompt carries only the **diff, the commit list, the spec/standards sources, the settled decisions and the id prefix** — never this session's plan, reasoning, or messages. When this session authored the change, leaked rationale makes the reviewer read your *intent* instead of the code, recreating the same-context blindness the parallel sub-agents exist to remove. Feed the artifacts, not the thinking behind them.

**Report directory and diff capture.** Read [`references/capture.md`](references/capture.md) and run its blocks: it expands `<dir>` and `<n>` and captures the diff once, for a fixed point or a sha list. Every prompt below takes the path it prints.

A finding whose failure cannot occur here is disputed under
`implement/references/review.md` § Review 's reachability bar, whatever its
rating. Every
valid finding is fixed in the PR the review covers, as
that file says, so a reviewer rates in its own axis's words
and no rating decides whether a finding is fixed.

**Sidecar, completion marker and `append`.** Each reviewer writes a findings sidecar and runs `review_ledger.py append`. [`references/sidecar.md`](references/sidecar.md) holds the line format, the `.done` marker, the rules-wanted file and the `append` rules; read it before you aggregate, join or repair a sidecar or ledger row.

If the completion notification comes back missing or empty, read the report file its brief names before treating the report as absent.

**Render each axis's prompt; do not compose it** (#1216): hand-composed
briefs drift apart. One script holds the skeleton, and the three bullet lists
below are what it takes as inputs:

```
python3 ~/.agents/skills/multi-axis-code-review/render-brief.py --axis <axis> \
  --repo <repo> --worktree "$worktree" --ticket "$n" --base "$fixed_point" \
  --diff <the exact path the capture printed> --diff-command "<the capture's command>" \
  [--commit "<sha subject>"]... [--spec <path or pointer> | --no-spec] \
  [--ruling "<text>"]... [--choice "<text>"]... [--claim "<id>: <text>"]... \
  [--round <K> [--first-id <ordinal>]] \\
  [--workers <k>] [--ceiling <seconds>] [--test-command "<cmd>"] \\
  [--capture-stat "<the capture's printed stat line>"]
```

It reads the diff's line count from the file, prints the capture's stat line
under Inputs, refuses a spec or correctness axis that names neither `--spec` nor
`--no-spec`, lists the standards sources from
the worktree, pins one report name `review-<axis>-<n>.md` with the sidecar and
marker beside it, prints a ruling only under *Settled decisions*, a worker's own
choice only under its own flagged heading, and a claim only under *Claims to
check* — a heading that is absent when there are none. It writes no outcome of
its own. It states the worker count (default 1) and wall-clock ceiling (default
600 seconds) any solve, build or test run is held to, and that the reviewer
spawns no nested subagent; the correctness prompt also passes the worker count
to `witness-check.sh --slots` as workers x 3 axes (the cap on calls running at once) (#1855: only correctness runs
tests, so it takes the review's whole budget; the spec and standards briefs
carry no witness line). The correctness brief always tells the reviewer to run
only the test files its mutants target, unmutated, before mutating, never the narrowed or full suite
(#1856, #1928: the wave runs before the worker's seam, so no seam sha exists to
condition it on). Exit 2 means a bad input and nothing written.

It writes the brief to `<dir>/brief-<n>-<axis>.md` (`-2`, `-3` for a later wave
of the same ticket and axis: an earlier wave's brief is never overwritten) and
prints one line naming that path. **That line is the prompt: pass it to `Agent`
unedited**, never the brief's text and nothing appended to it, since the brief
already holds the report path, the sidecar and marker, the append step and the
limits (#1548). Two wording changes to a brief are two renders.

**Standards sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The list of standards-source files you found in step 3, and the settled decisions. The smell baseline and the over-engineering lens are the agent definition's to read from `references/standards-baseline.md`; paste them only in the no-definition fallback above.
- The brief: [`briefs/standards.md`](briefs/standards.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**Spec sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The path or fetched contents of the spec, and the settled decisions.
- The brief: [`briefs/spec.md`](briefs/spec.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**Correctness sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The path or fetched contents of the spec if there is one (so "behaviour the ticket did not ask for" has a referent), the test command the repo uses, and the settled decisions.
- The brief: [`briefs/correctness.md`](briefs/correctness.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**The witness check.** `witness-check.sh` is the only mutation runner. Read [`references/witness.md`](references/witness.md) before you run one: cost, isolation, the call's flags, the bound and the scope of what to re-run.

If the spec is missing, skip the Spec sub-agent and note this in the final report. The Correctness sub-agent still runs: render it with `--no-spec`, which puts `Spec: no spec available` under its Inputs, so its part (b) reports that instead of judging scope.

**A rate-limited axis did not run** (#1325). An axis whose completion carries an
HTTP 429 or a usage-limit message is `## <Axis> — NOT RUN (rate limit, resets
<time from the message>)`, never "no findings": a limit-killed reviewer leaves
no sidecar and no `.done` marker, and `implement/fix-check.sh` refuses that as a
reviewer that never ran. When every axis fails that way, no round happened:
report the reset time to the controller and stop the lane there, with the work
committed and pushed to its branch — never go idle with an unpushed commit and
no word. A controller named `drain` is no session, so the report goes into the
pane and the worker's final line names the reset time. A usage check runs
before the axes spawn (#1436):
`python3 ~/.agents/skills/multi-axis-code-review/claude-usage-gate.py` reads
the `rate_limits` cache the status line writes on each render
(`flow/ccstatusline-table/helpers/claude-usage.py`), since the plan's usage is
readable only from the status line's own session JSON, never from a script, and
reading it through the OAuth endpoint is barred. Exit 0: spawn. Exit 20 (a
window at or above the gate's `BLOCK_PERCENT`): spawn no axis, and treat it as
every axis failing the way above — the line's reset time is the report's, the
work stays pushed, and the lane stops. Exit 30 is unknown, not headroom, and
its line names the cause (no cache, older than the helper's `CACHE_TTL`, a
malformed window; a reset window is not unknown, it reads as 0% used): spawn,
and say in the report that usage was unread; the 429 path above is what covers a limit hit mid-round. The cache is
account-wide, so any live session's status line feeds it.

**Wait for every axis.** Each reviewer ends with a completion notification; do nothing with the round until every one you spawned has arrived. Never send a reviewer a "report now" or "wrap up" message — a reviewer hurried mid-pass returns what it has and its unread work is the round's biggest cost (agent-skills #732: eight finder reports, none read). A subagent worker (`--controller subagent`) getting an empty or `is waiting on its own background work` notice while the report file is still absent pauses for its spawner to forward the stray report (`implement/references/controller-variants.md` § Controller variants) instead of reporting `NO REPORT RECEIVED`. Otherwise, only when an axis's notification has arrived empty *and* its fallback file is absent do you report that axis in step 5 as `## Standards — NO REPORT RECEIVED` (or `## Spec — …`, `## Correctness — …`); a reviewer that is merely slow is waited on, not replaced.

**A second round** of the same ticket has its own file names, continued ids and ledger row: [`references/sidecar.md`](references/sidecar.md) § Running a second round.

### 5. Aggregate

Present the reports under `## Standards`, `## Spec` and `## Correctness` headings, verbatim or lightly cleaned. Every finding every axis returned is in the aggregate — none is dropped as minor, duplicate, or already known; the caller disposes of findings, this skill only collects them. Do **not** merge or rerank findings — the axes are deliberately separate (see _Why separate axes_).

Each finding carries the stable id its sidecar gave it (`S1`, `P2`, `C3`).
The worker's dispositions and the PR body's
Decisions made section cite that id rather than restating the finding
in its own prose; that's what makes the disposition sidecar joinable
without a reading pass (#855).

End with a one-line summary: total findings per axis, and the worst issue _within each axis_ (if any). Don't pick a single winner across axes — that's the reranking the separation exists to prevent.

## Why separate axes

A change can pass one axis and fail another:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**
- Code that matches the ticket and the conventions and deletes the wrong branch when stdin is a pipe → **Standards and Spec pass, Correctness fail.**

Reporting them separately stops one axis from masking another. On agent-skills #731 the standards and spec axes found the rule and ticket findings, and every runtime finding (the prompt lost under a pipe, the ahead count that was noise, the unrecorded `branch -D`) came from failure-scenario reading.

This is also the one home for why the built-in `/code-review` is not in the implement lane (#732, measured on that 250-line diff): at medium effort it forked eight finder agents for 80k output and 9.2M cached tokens and returned before reading them; one opus standards axis cost 9.4k output and 0.68M cached. `/code-review low` (3.4k / 70k, one finding) stays available when the owner asks for it.
