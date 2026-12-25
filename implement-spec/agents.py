#!/usr/bin/env python3
"""Agent counting: how many agents the box is running, for
`implement-dispatch`'s session cap and `multi-axis-code-review/witness_busy.py`.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

# The box's agent cap, from `flow/claude/OPERATIONS.md`, its source: agents, not OS processes.
PROCESS_CAP = 28


class AgentError(Exception):
    """A count or probe that could not be taken: refused, never read as
    zero or as a dead agent."""


def _run_counted(cmd, timeout=10):
    """(status, stdout) of a counting command. An `OSError` or a subprocess
    failure reads as a failed run, not a crash: the caller decides whether
    that is refusable."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{exc}"
    return done.returncode, done.stdout


def _proc_start(pid, proc_root="/proc"):
    """The start time of `pid` (field 22 of `/proc/<pid>/stat`), or `None` when
    it cannot be read. `comm` can itself hold spaces or parens, so this splits
    after the last `)`, not on whitespace."""
    try:
        with (Path(proc_root) / str(pid) / "stat").open() as fh:
            text = fh.read()
    except OSError:
        return None
    end = text.rfind(")")
    if end == -1:
        return None
    fields = text[end + 1 :].split()
    return fields[19] if len(fields) > 19 else None


def _session_pids(sessions_dir=None, proc_start=None):
    """`{sessionId: pid}` from `~/.claude/sessions/<pid>.json`. A pid recycles,
    so a record whose `procStart` does not match `/proc` is dropped: a stale
    one would claim a live process's pid and leave it uncounted.

    Read fresh on every call. An unreadable directory or file is skipped, not
    raised: a registry gap fails one session's match, which
    `count_working_herdr_agents` already fails closed on. `proc_start` takes a
    pid and returns its start time or `None`.
    """
    sessions_dir = sessions_dir or str(Path("~/.claude/sessions").expanduser())
    if proc_start is None:
        proc_start = _proc_start
    mapping = {}
    try:
        names = [p.name for p in Path(sessions_dir).iterdir()]
    except OSError:
        return mapping
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with (Path(sessions_dir) / name).open() as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        sid, pid = data.get("sessionId"), data.get("pid")
        if not (isinstance(sid, str) and sid and isinstance(pid, int)):
            continue
        if proc_start(pid) != data.get("procStart"):
            continue
        mapping[sid] = pid
    return mapping


def count_working_herdr_agents(ps=None, herdr=None, sessions=None):
    """(working, unlisted) agents on the box. `working` is every listed pane
    whose status is not `idle` or `done`, or whose session resolves to no pid:
    an unknown status or pid fails closed as working. An `agy` pane counts by
    its status alone. `unlisted` is every `claude` pid `ps` shows that no
    listed pane resolved to (herdr does not list a subagent), plus the `agy`
    processes beyond the `agy` panes listed.

    `ps`/`herdr` take a command and return (status, stdout); `sessions`
    returns `{sessionId: pid}`. Raises `AgentError` when either cannot be
    asked or answers something unusable, or when the listing is empty or
    resolves to none of the box's `claude` pids while `ps` shows some:
    herdr's registry is read as broken, not the box as idle.
    """
    if ps is None:
        ps = _run_counted
    if herdr is None:
        herdr = _run_counted
    if sessions is None:
        sessions = _session_pids

    pid_status, pid_out = ps(["ps", "-eo", "pid,comm"])
    if pid_status != 0 or not pid_out.strip():
        raise AgentError(
            "could not list claude pids on the box (`ps -eo pid,comm` "
            "failed or listed nothing), and an unmeasured box is not an "
            "empty one: refusing to dispatch"
        )
    claude_pids = set()
    agy_pids = set()
    for line in pid_out.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit():
            if parts[1].strip() == "claude":
                claude_pids.add(int(parts[0]))
            elif parts[1].strip() == "agy":
                agy_pids.add(int(parts[0]))
    if not claude_pids and not agy_pids:
        # Whatever runs this is a claude or an agy session, so a healthy
        # listing with neither means the names did not match.
        raise AgentError(
            "`ps -eo pid,comm` listed processes and none named claude or "
            "agy: the pid count cannot be trusted, so refusing to dispatch"
        )

    status, out = herdr(["herdr", "agent", "list"])
    if status != 0:
        raise AgentError(
            f"herdr agent list failed: {(out or '').strip() or 'no output'}"
        )
    try:
        answer = json.loads(out)
    except (TypeError, ValueError) as exc:
        raise AgentError(f"herdr agent list did not answer JSON: {exc}") from exc
    result = answer.get("result") if isinstance(answer, dict) else None
    agents = result.get("agents") if isinstance(result, dict) else None
    if not isinstance(agents, list):
        raise AgentError(
            f"herdr agent list answered {answer!r}, no agents list to count"
        )

    sid_to_pid = sessions()
    working = 0
    matched_pids = set()
    agy_panes = 0
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        if agent.get("agent") == "agy":
            # An agy session is in no Claude registry, so its pane cannot be
            # tied to a pid: it counts by its own status, and each such pane
            # accounts for one `agy` process below.
            agy_panes += 1
            if agent.get("agent_status") not in ("idle", "done"):
                working += 1
            continue
        session = agent.get("agent_session")
        sid = session.get("value") if isinstance(session, dict) else None
        pid = sid_to_pid.get(sid) if isinstance(sid, str) else None
        if pid is None:
            working += 1
            continue
        matched_pids.add(pid)
        # Only "idle" and "done" exclude a pane: tested against "working"
        # alone, a wedged or unclassified pane vanished from the count.
        if agent.get("agent_status") not in ("idle", "done"):
            working += 1

    if claude_pids and not matched_pids:
        raise AgentError(
            f"herdr agent list named {len(agents)} agent(s) but none "
            f"resolved to any of the {len(claude_pids)} claude pid(s) `ps` "
            "shows on the box — herdr's registry reads as broken, not the "
            "box as idle"
        )

    unlisted = len(claude_pids - matched_pids) + max(0, len(agy_pids) - agy_panes)
    return working, unlisted


def main(argv=None):
    """`agents.py live`: the live non-idle agent count alone, one integer on
    stdout, for `implement-dispatch`'s session cap (which counts the run files
    itself). A count that cannot be taken exits 1 with the reason on stderr."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("command", choices=["live"])
    parser.parse_args(argv)
    try:
        working, unlisted = count_working_herdr_agents()
    except AgentError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(working + unlisted)
    return 0


if __name__ == "__main__":
    sys.exit(main())
