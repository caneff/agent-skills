#!/usr/bin/env python3
"""SubagentStop hook (#2907): send a silent-stopping subagent worker back once.

The subagent counterpart of worker-stop-alert.sh and worker-dirty-stop.sh,
which cover pane workers. Reads the event on stdin (`agent_id`,
`last_assistant_message`) and the worker's clump from the run files under
the spec-run cache (`runfile.run_files`).

A last message that is a "PR up" (a line starting `PR up:`) is the worker's
report, and never a silent stop. When it carries its seam line (a line
starting `Seam run at:` or `Seam deferred at:`) it goes through, and the PR
number its `PR up:` line names is recorded on the clump (`runfile.py pr-up`),
since nobody else records it for a plain or `drain` worker before cleanup
reads it (#2583). When it carries neither it is sent back once with a reason
naming the missing line, unless it is a slice's report ("slice of spec-") in
a repo whose seam section declares CI runs the seam: that slice ran no suite
and carries neither (`implement/references/slice.md`).

A block on a `SubagentHandback` reaches the worker on Claude Code 2.1.353: the
hook runs before delivery, the report is withheld and the worker takes another
turn. On 2.1.347 and 2.1.349, as probed, the report was already delivered and
the block did nothing. The hook does not check the version: it assumes 2.1.353
or later, and on an older one it spends its one hold on a block that goes
nowhere (`docs/research/2026-12-20-subagent-stop-block.md`, #2978).

Any other stop is held, once per agent id, with
{"decision":"block","reason":...} when the clump is unsettled (neither landed
nor closed, so its ticket is open), no PR is recorded for it, its job record
is not `running`, and the last line of its message neither asks a question
(a `?`) nor says what blocks it (the word "block", as a `drain` worker's
one-line stop does). A second stop of the same agent, or one already
continued by a hook (`stop_hook_active`), passes.

Anything it cannot read passes: no output, exit 0. An unreadable event, no
`agent_id`, no run file with the agent's clump, or a run file that fails to
load while no other file has the clump. The mark that a stop was held is
written before the decision goes out, so a mark that cannot be written holds
nobody rather than looping. A `pr-up` record that fails is not retried: the
stop still goes through.
"""

import contextlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "implement-spec"))
sys.path.insert(0, str(HERE.parents[2] / "implement"))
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

PR_LINE = re.compile(r"PR up:\s*\S*?/pull/(\d+)")


def find_clump(agent_id):
    """`(run, clump)` for the clump `agent_id` works, or None. Raises when
    none is found and a run file could not be read, since the clump may be
    in that one."""
    unread = None
    for _, run, error in runfile.run_files(runfile.env_root()):
        if error is not None:
            unread = error
            continue
        for clump in run["clumps"]:
            if clump["agent"] == agent_id:
                return run, clump
    if unread:
        raise unread
    return None


def lines_of(message):
    return [line.strip() for line in (message or "").splitlines()]


def pr_up_number(message):
    """The PR number a "PR up" report names, `0` for a report whose `PR up:`
    line names no `/pull/<n>`, or None when `message` is no "PR up"."""
    heads = [line for line in lines_of(message) if line.startswith("PR up:")]
    if not heads:
        return None
    found = PR_LINE.match(heads[0])
    return int(found[1]) if found else 0


def has_seam_line(message):
    return any(
        line.startswith(("Seam run at:", "Seam deferred at:"))
        for line in lines_of(message)
    )


def ci_runs_slice_seam(found, message):
    """Whether this report is a slice's in a repo whose CI runs the seam, so
    it rightly carries no seam line. Unreadable reads as no."""
    if found is None or "slice of spec-" not in (message or ""):
        return False
    try:
        from seam_declaration import ci_of

        return ci_of(found[0]["repo"])[0]
    except Exception:  # unreadable holds, as before #2583
        return False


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


def says_why(message):
    """Whether the last non-empty line of `message` asks a question or says
    what blocks the worker."""
    lines = [line for line in lines_of(message) if line]
    return bool(lines) and ("?" in lines[-1] or "block" in lines[-1].lower())


def record_pr_up(found, pr):
    """Record `pr` on the clump unless it is settled or already names it. Best
    effort."""
    run, clump = found
    if pr and not runfile.settled(clump) and clump.get("pr_up") != pr:
        with contextlib.suppress(OSError, ValueError, runfile.RunFileError):
            runfile.pr_up(run["run_id"], clump["tickets"][0], pr, runfile.env_root())


def main():
    event = json.load(sys.stdin)
    agent_id = event.get("agent_id")
    if not agent_id or event.get("stop_hook_active") is True:
        return
    message = event.get("last_assistant_message")
    pr = pr_up_number(message)
    if pr is not None:
        try:
            found = find_clump(agent_id)
        except (OSError, ValueError, runfile.RunFileError):
            found = None
        if has_seam_line(message) or ci_runs_slice_seam(found, message):
            if found is not None:
                record_pr_up(found, pr)
            return
        hold_once(agent_id, "seam", SEAM_REASON)
        return
    found = find_clump(agent_id)
    if found is None:
        return
    clump = found[1]
    if runfile.settled(clump) or clump.get("pr_up"):
        return
    if (clump.get("job") or {}).get("state") == "running":
        return
    if says_why(message):
        return
    tickets = " ".join(f"#{n}" for n in clump["tickets"])
    hold_once(agent_id, "silent", REASON.format(tickets=tickets))


if __name__ == "__main__":
    main()
