"""One bounded herdr probe per live slot, and the lines a controller reads
from it. Why: `references/loop.md`.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agents
import runfile
from holds import key_of

# One deadline for the **whole** sweep, not one per probe. A per-probe bound
# composes: N hung panes would hold the controller inside one tool call for N
# timeouts, and a controller in a tool call hears no worker at all. So the
# worst case is this constant, whatever the wave size; a slot the deadline
# did not reach is read on the next wake, which costs nothing because the
# sweep only ever runs on a wake the controller already had.
SWEEP_BUDGET = 10.0


def sweep(clumps, get, budget=SWEEP_BUDGET, clock=time.monotonic, jobs=None):
    """One probe per live slot: which workers herdr still has a pane for, and
    what each of those panes is doing.

    `get(agent, timeout) -> decoded herdr answer` is the caller's probe —
    `herdr agent get <name>`, which the controller runs itself. **Bounded**
    twice over: at most one call per live, unsettled clump, no retry and no
    wait, and the whole sweep inside one `budget` seconds however many slots
    there are. Each probe is handed the budget that is **left**, and a slot
    the deadline did not reach is `unswept` — a slot nobody asked about, read
    on the next wake, which is a different fact from a pane that answered.
    It is the backstop under the wake, not a substitute for it, and it is
    never a timer: a controller inside a tool call hears no worker at all.

    A subagent clump is `not probed`: herdr never lists one, so asking would
    read a live slice as vanished.

    A vanished pane — herdr has no agent by that name — is the one failure
    only this sweep can find, and it is reported as its own verdict rather
    than as an idle worker. What the sweep cannot see is the other shape: a
    pane that is present and busy looks `working` whatever it is busy with.
    A finished pane on a clump with no "PR up" on record (`pr_up`, the run
    file's) is `stalled`, a line that says read the pane — unless it is
    waiting on a job (#2088): `jobs(answer, timeout)` (`agents.live_jobs`)
    finds a live background shell under the worker's session, or the probe
    could not run and the clump's job record is `running`. The verdict is
    `waiting on a job`, naming it. A `running` record with a probe that
    found nothing is `stalled`, the record stale. Nothing about one
    clump ends the sweep: a probe that fails, and a clump the run file left
    with no agent name, are each that one worker's verdict, so a herdr that
    answers for two workers and not the third still tells the controller
    about two.
    """
    workers = [c for c in clumps if not runfile.settled(c)]
    started = clock()
    calls = 0
    read = []
    for clump in workers:
        agent = clump.get("agent")
        if not isinstance(agent, str) or not agent.strip():
            read.append(
                {
                    "agent": "-",
                    "tickets": clump["tickets"],
                    "workspace": clump.get("workspace", ""),
                    "verdict": "unnamed",
                    "detail": "the run file names no herdr agent for this "
                    "clump, and the sweep probes by name",
                }
            )
            continue
        if clump.get("kind") == runfile.SUBAGENT:
            read.append(
                {
                    "agent": agent,
                    "tickets": clump["tickets"],
                    "workspace": clump.get("workspace", ""),
                    "verdict": "not probed",
                    "detail": "a subagent, which herdr has no pane for: it "
                    "returns to the controller, and a lost one is resumed by "
                    "`SendMessage` to this id",
                }
            )
            continue
        left = budget - (clock() - started)
        if left <= 0:
            read.append(
                {
                    "agent": agent,
                    "tickets": clump["tickets"],
                    "workspace": clump.get("workspace", ""),
                    "verdict": "unswept",
                    "detail": f"the sweep's {budget:g}s deadline expired "
                    "before this slot — read on the next wake",
                }
            )
            continue
        calls += 1
        try:
            answer = get(agent, left)
        except Exception as exc:
            verdict, detail = "unreachable", str(exc)
        else:
            verdict, detail = agents.verdict(answer)
            # A finished turn with no "PR up" on record ended mid-lane, or on
            # a question the controller still owes: either way, read the pane
            # `idle` counts as well as `done`, since focusing a pane turns
            # one into the other. Only a PR number is on record: a
            # hand-built workers file can carry 0 or "x".
            pr = clump.get("pr_up")
            on_record = isinstance(pr, int) and not isinstance(pr, bool) and pr > 0
            if verdict in ("done", "idle") and not on_record:
                waiting, note = agents.running_job(
                    clump, answer, jobs, max(budget - (clock() - started), 0.1)
                )
                if waiting:
                    verdict, detail = "waiting on a job", waiting
                else:
                    verdict, detail = (
                        "stalled",
                        (
                            f"{verdict} with no PR up; read the pane (a worker "
                            "waiting on your answer reads the same)" + note
                        ),
                    )
        read.append(
            {
                "agent": agent,
                "tickets": clump["tickets"],
                "workspace": clump.get("workspace", ""),
                "verdict": verdict,
                "detail": detail,
            }
        )
    return {
        "calls": calls,
        "workers": read,
        "vanished": [w for w in read if w["verdict"] == "vanished"],
    }


def render_sweep(state):
    """The sweep as a controller reads it: one line per live slot, the
    vanished ones named as vanished and not as idle."""
    lines = [
        f"{w['verdict']:<16} #{key_of(w)}  {w['agent']}  {w['workspace']}"
        f"  {w['detail']}".rstrip()
        for w in state["workers"]
    ]
    return "\n".join(lines) or "no live slots to sweep"
