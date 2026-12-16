#!/usr/bin/env python3
"""SubagentStop hook (#2907): send a silent-stopping subagent worker back once.

The subagent counterpart of worker-stop-alert.sh and worker-dirty-stop.sh,
which cover pane workers. Reads the event on stdin (`agent_id`,
`last_assistant_message`) and the worker's clump from the run files under
the spec-run cache. A stop is held, once per agent id, with
{"decision":"block","reason":...} when the clump is unsettled (neither landed
nor closed, so its ticket is open), no PR is recorded for it, its job record
is not `running`, and the last message asks no question. A second stop of the
same agent, or one already continued by a hook (`stop_hook_active`), passes.

A second hold, with its own mark: a last message that is a "PR up" (a line
starting `PR up:`) with no line starting `Seam run at:` or `Seam deferred at:`
is sent back once with a reason naming the missing line. It needs no run file.

Anything it cannot read passes: no output, exit 0. An unreadable event, no
`agent_id`, no run file with the agent's clump, or a run file that fails to
load while no other file has the clump. The mark that a stop was held is
written before the decision goes out, so a mark that cannot be written holds
nobody rather than looping.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "implement-spec"))
import runfile

REASON = (
    "You are stopping with {tickets} open, no PR up, no job running and no "
    "question for your controller. Nobody reads a silent stop. Finish the "
    "ticket and open the PR, or end your message with the question you are "
    "blocked on. You are sent back once only."
)

SEAM_REASON = (
    "Your 'PR up' report has no 'Seam run at: <sha>' line and no 'Seam deferred "
    "at: <sha> | <last output line>' line. Add the one that fits, as its own "
    "line, in the shape of implement/references/pr.md § The PR, and send the "
    "report again. You are sent back once only."
)


def find_clump(agent_id):
    """The clump `agent_id` works, or None. Raises when none is found and a
    run file could not be read, since the clump may be in that one."""
    unread = None
    for path in sorted(Path(runfile.cache_root(runfile.env_root())).glob("*.json")):
        try:
            data = json.loads(path.read_text())
            # The cache also holds lists and other records beside run files.
            if not (isinstance(data, dict) and "clumps" in data):
                continue
            run = runfile.load(path.stem, runfile.env_root())
        except (OSError, ValueError, runfile.RunFileError) as exc:
            unread = exc
            continue
        for clump in run["clumps"]:
            if clump["agent"] == agent_id:
                return clump
    if unread:
        raise unread
    return None


def missing_seam_line(message):
    """Whether `message` is a "PR up" report without its seam line."""
    lines = [line.strip() for line in (message or "").splitlines()]
    if not any(line.startswith("PR up:") for line in lines):
        return False
    return not any(
        line.startswith(("Seam run at:", "Seam deferred at:")) for line in lines
    )


def hold_once(agent_id, kind, reason):
    """Print a block with `reason` unless `agent_id` was held for `kind`
    before. The mark is written before the decision goes out."""
    marks = Path(runfile.cache_root(runfile.env_root())) / "subagent-stop-held"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in agent_id)
    mark = marks / f"{safe}.{kind}"
    if mark.exists():
        return
    marks.mkdir(parents=True, exist_ok=True)
    mark.write_text("held\n")
    print(json.dumps({"decision": "block", "reason": reason}))


def asks_question(message):
    """Whether the last non-empty line of `message` holds a question mark."""
    lines = [line for line in (message or "").splitlines() if line.strip()]
    return bool(lines) and "?" in lines[-1]


def main():
    event = json.load(sys.stdin)
    agent_id = event.get("agent_id")
    if not agent_id or event.get("stop_hook_active") is True:
        return
    message = event.get("last_assistant_message")
    if missing_seam_line(message):
        hold_once(agent_id, "seam", SEAM_REASON)
        return
    clump = find_clump(agent_id)
    if clump is None or runfile.settled(clump) or clump.get("pr_up"):
        return
    if (clump.get("job") or {}).get("state") == "running":
        return
    if asks_question(message):
        return
    tickets = " ".join(f"#{n}" for n in clump["tickets"])
    hold_once(agent_id, "silent", REASON.format(tickets=tickets))


if __name__ == "__main__":
    main()
