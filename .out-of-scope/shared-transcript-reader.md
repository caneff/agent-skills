# One shared transcript reader that pairs tool results by tool_use_id

Each script that reads a session transcript keeps its own small reader. There
is no shared module, in Python or spanning Python and Bash, that pairs tool
results with their calls.

## Why this is out of scope

The #2901 review found a reader that paired a tool result with the last tool
call by position, so two parallel calls with one result named the wrong call.
The proposal was one shared reader for every hook that reads transcripts. The
files it named were read on 2026-12-23, and none has that bug:

- `flow/claude/hooks/restart_reprompt.py` and `flow/harness_cost.py` pair by
  `tool_use_id`.
- The session-retro script (deleted later, #3339) printed records in order and paired nothing.
- `flow/agy/hooks/claude_hook_adapter.py` copies one hook event's call id and
  passes the transcript path on. It pairs nothing.
- `worker-stop-transcript-lib.sh` and `worker-stop-outstanding-lib.sh` were
  deleted with the herdr pane path (#2912).

That leaves two readers that pair at all. They want different things from the
transcript (an unanswered call against a hook's denial), so a shared module
would add an interface and remove a few lines.

Revisit if a reader pairs by position again, or if a third script needs to pair
results with calls.

## Prior requests

- #2967 — "Share one transcript reader that pairs tool results by tool_use_id" (closed 2026-12-23, Chris)
