# Subagent dispatch — tiers and gotchas

Read this before fanning out any subagent work: which mode to launch it in, and
which model tier to pick. Read it too before changing the tier a call site
already names (§ Moving a call site).

## Fire-and-return vs. named-background

- **Fire-and-return work** (the common case): no `name`, `run_in_background:
  false`. The agent runs, reports, and the slot is freed.
- **Named + background** creates a persistent teammate that parks idle between
  turns. Only use this when you actually intend to check back in on a
  long-running agent later — not as the default for a quick fan-out task.
- If you're not sure which you need, test one subagent before fanning out a
  batch — a misconfigured batch of persistent idle agents is expensive to
  notice and clean up.

## Model tier rubric

The interactive session runs on Fable. A subagent with no `model` inherits
that — so **always pass `model`**, never inherit. Fable is for the live
conversation; every handoff that makes sense on Opus goes to Opus.

Pick the tier by how much the agent must *do*, not by the topic:

- **`haiku`** — single-step, self-verifying, no navigation. Classify or
  extract against a rubric, reformat one given file, a lookup where you hand
  the agent the file directly.
  - Example: "Given this file's contents, extract every TODO into a list."
- **`sonnet`** (default for fan-out) — multi-step mechanical work that
  navigates but needs no judgment. Grep sweeps, surveys, locating code,
  specified codemods, doc-reading research passes.
  - Example: "Find every call site of `parseConfig` across the repo and list
    the files." The agent must search and navigate, but there's no judgment
    call in what counts as a match.
- **`sonnet` is also the implementation tier** — ticket-sized, spec'd coding
  with tests. The code lane's downstream nets (TDD red-green, the three axes
  of `/multi-axis-code-review`, the after-the-fact log read) are exactly the tie-breaker's "a check would
  catch a miss", so builds default down, not up. Escalate a build to Opus
  only when the ticket itself is a judgment call: design still fuzzy, gnarly
  concurrency, or no test can express the requirement.
- **`opus`** — the agent's own reasoning *is* the deliverable. Adversarial
  review, diagnosis, security review, spec/ticket decomposition, deliverable
  prose.
  - Example: "Review this migration for concurrency safety" — the value is in
    the judgment call, not in finding the file.
- **`fable`** — the rung above Opus. Not a subagent tier by default: the
  session already runs on it. Pass it to a subagent only when Opus has
  visibly fallen short on that exact task and nothing downstream would catch
  a wrong answer. Costs about double Opus and a single turn can run many
  minutes.

The Sonnet/Haiku split is about navigation, not reasoning depth: an Explore
task that must navigate the repo is Sonnet-tier even when the judgment it
exercises along the way is nil (pure pattern matching).

**Fable 5.1 at low effort is not a subagent tier here**, despite Anthropic's
cost-per-task claims: Fable draws from a separate quota, so routing subagent
work to it spends the budget reserved for the live session.

**Tie-breaker:** when unsure between two tiers, drop to the cheaper one only if
a downstream check — a test, a build, or your own review — would catch a
miss. If nothing downstream would catch a wrong answer, go up a tier.

## Moving a call site

A call site is one place that launches an agent with a named model. Before its
tier changes, up or down, run a paired trial. A call site that keeps its tier
is not re-tested.

1. Take 3 to 5 recent real tasks that call site ran, each with the prompt it
   was given, any file that prompt names, and the commit it started from. The
   transcripts under `~/.claude/projects/` hold the prompt, branch and time (a
   subagent's are in `<session>/subagents/`). A task whose commit or files are
   gone does not count. With fewer than 3 left, the tier stays.
2. Rerun each on both models, same prompt and commit, each run in its own
   throwaway worktree, told to return what it would have written outside that
   worktree (comment, ticket, push, message) as text instead.
3. Judge blind: an `opus` agent that did none of the runs gets the task and the
   two results as A and B, in an order shuffled per task, with model names
   removed. It answers A, B or tie, with the failure that decided it.
4. Move down only if the cheaper model loses no task. Move up only if the
   dearer model wins more tasks than it loses.
5. Add a row to § Trials, whichever way it went, and write the trial's date
   beside the tier at the call site.

The trial runs on leftover quota: it waits while Chris is saving quota
(`~/.agents/skills/flow/claude/QUOTA.md`).

The move is ready once every task is judged and the row is in § Trials.

### Trials

| Date | Call site | Tiers compared | Wins / losses / ties of the new tier | Moved |
|---|---|---|---|---|
| 2026-12-21 | `diff-reviewer` on `agy` (`review_launch.py --review-model`) | `pro` (Hydrogen XHigh) to `inherit` under a Neon XHigh parent | 5 / 0 / 0 (`docs/research/2026-12-21-agy-reviewer-trial.md`) | Ruled yes by Chris 2026-12-21; never built: `pro` became Helium XHigh, see the next row |
| 2026-12-23 | `diff-reviewer` on `agy` (`review_launch.py --review-model`) | `pro` (Helium XHigh) to Neon XHigh | 2 / 3 / 0 (`docs/research/2026-12-21-agy-reviewer-trial.md`, the Helium rerun) | No: ruled by Chris 2026-12-23, `pro` stays (#3186 closed) |
