# Where a nested agent's report goes

Probed 2026-12-16 for #3001 on Claude Code 2.1.348, from an interactive
session: session → subagent A → nested agent B, all `general-purpose` on haiku,
launched with no `name`. Read off the session's `subagents/*.jsonl` transcripts.

| B | B's report reaches |
|---|---|
| runs a foreground command, returns | A, even after A has ended (A is resumed) |
| runs a background shell, stops, returns once it ends | **the top session**, not A |

- **The early notice.** When B stops with its shell live, A gets a
  task-notification for B (`is waiting on its own background work`, or
  `completed`) holding no report. B's later report and its second notice go to
  the top session.
- **No foreground launch.** A subagent's `Agent` tool has no
  `run_in_background` parameter, and passing `"false"` still launched in the
  background. A worker cannot block on its reviewers.
- **A timeout backgrounds too.** A foreground Bash call (`sleep 25`,
  `timeout: 5000`) in a subagent came back `moved to the background`.
- **The hook sees the caller.** A subagent's `PreToolUse` payload carries
  `agent_id` and `agent_type` (`diff-reviewer`), read with a dump hook under
  `claude -p --settings`.
- **Named agents differ.** A `name` made a teammate (`in_process_teammate`)
  here; neither the worker nor the review axes are launched with one.

## The case it came from

second-brain-v2 bundle #188: the correctness reviewer ran `witness-check.sh`
calls in a background shell (through a `$W` variable, so the #1929 deny did not
match) and stopped. The worker got the early notice, the harness's
`handback-send-enforce` then forced it to hand back unfinished, and 19 minutes
later the review reached the host session.

## What follows

- A `diff-reviewer`'s background Bash call is denied
  (`flow/claude/hooks/wrap-background-jobs.sh`).
- The deny cannot reach a timeout, so whoever spawned the worker is told to
  forward a stray report to it (`drain/drain_dispatch.py` `forward_prompt`,
  `implement/references/controller-variants.md` § Controller variants).
