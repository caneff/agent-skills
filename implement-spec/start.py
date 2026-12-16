"""`loop.py dispatch --start`: run each pick's `implement-dispatch`, and
register the clump where its report names the worker.

`pane` registers each worker from the report's `worktree:` and `agent:` lines.
`subagent` has no worker yet: the report is the prep and the slice prompt, the
controller makes the `Agent` call, and one `runfile.py clump --agent <id>`
registers it.
"""

import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runfile
from dispatch_view import dispatch_command
from holds import key_of
from run_schema import SUBAGENT


def reported(report, key):
    """The value of the report's `<key>:` line, or None."""
    for line in report.splitlines():
        name, sep, value = line.partition(":")
        if sep and name == key and value.strip():
            return value.strip()
    return None


def start_picks(picked, run_id, repo, mode, root=None):
    """0 when every pick was prepared, else the status of the step that
    failed: `implement-dispatch`'s own (69 is a cap), or 1. The picks after it
    are not started, and are printed as such."""
    for index, clump in enumerate(picked):
        status = start_one(clump, run_id, repo, mode, root)
        if status:
            left = ", ".join(f"#{key_of(c)}" for c in picked[index + 1 :])
            if left:
                print(f"not started: {left}")
            return status
    return 0


def start_one(clump, run_id, repo, mode, root):
    command = dispatch_command(clump, run_id, repo)
    if mode == SUBAGENT:
        command.insert(1, "--subagent")
    print(f"--- #{key_of(clump)}: {shlex.join(command)}", flush=True)
    try:
        # stderr is left on the caller's: a refusal is read as it was said.
        done = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=False)
    except OSError as exc:
        print(f"loop.py: implement-dispatch did not run: {exc}", file=sys.stderr)
        return 1
    print(done.stdout.rstrip(), flush=True)
    if done.returncode != 0:
        print(
            f"loop.py: #{key_of(clump)}: implement-dispatch exited {done.returncode}",
            file=sys.stderr,
        )
        return done.returncode
    tickets = ",".join(str(n) for n in clump["tickets"])
    if mode == SUBAGENT:
        print(
            f"register  after the Agent call: runfile.py clump {run_id} "
            f"--tickets {tickets} --agent <agent id>"
        )
        return 0
    workspace = reported(done.stdout, "worktree")
    agent = reported(done.stdout, "agent")
    try:
        missing = [k for k, v in (("worktree", workspace), ("agent", agent)) if not v]
        if missing:
            raise runfile.RunFileError(f"the report has no {' or '.join(missing)} line")
        runfile.clump(run_id, clump["tickets"], workspace, agent, root=root)
    except runfile.RunFileError as exc:
        print(
            f"loop.py: #{key_of(clump)} is dispatched but NOT registered ({exc}): "
            f"run `runfile.py clump {run_id} --tickets {tickets} --workspace "
            "<worktree> --agent <agent>`",
            file=sys.stderr,
        )
        return 1
    print(f"registered #{key_of(clump)}  {agent}  {workspace}")
    return 0
