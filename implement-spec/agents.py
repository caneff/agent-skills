#!/usr/bin/env python3
"""Agent counting and the worker probes: how many agents the box is running,
and what one worker's pane and jobs are doing. They live here so a reader of
the box (`loop.py`, `drain`, the backstop) imports them without the dispatch
loop. Whether the box has room for that count is `box_caps.py`'s.

Why each rule reads the way it does: `references/loop.md`.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile


class AgentError(Exception):
    """A count or probe that could not be taken: refused, never read as
    zero or as a dead agent."""


AGENT_COUNTER = "`ps -eo comm=` lines equal to claude plus unsettled subagent clumps in the run files"
HERDR_COUNTER = "`herdr agent list` working panes plus claude pids no pane resolves to plus unsettled subagent clumps in the run files"


def _run_counted(cmd, timeout=10):
    """(status, stdout) for a counting command — `ps` or `herdr` — run with
    a 10s timeout; the default `ps`/`run` both counters take when the
    caller passes none. An `OSError` (the binary is missing) or a
    subprocess failure reads as a failed run, not a crash: the caller
    decides whether that is refusable."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{exc}"
    return done.returncode, done.stdout


def count_agent_processes(ps=None):
    """The agent processes on the box, counted by command name: one per
    `claude` session (subagents run inside it). Counting by name and not by
    argument (`pgrep -f claude`) keeps plugin scripts and hook shims, whose
    arguments merely mention a claude path, out of the count.

    A count that could not be taken raises: a failed or empty `ps` is not
    "0 agents, the box is wide open". `ps` takes the command and returns
    (exit status, stdout).
    """
    if ps is None:
        ps = _run_counted
    status, out = ps(["ps", "-eo", "comm="])
    names = [line.strip() for line in out.splitlines() if line.strip()]
    if status != 0 or not names:
        raise AgentError(
            "could not count the agent processes on the box (`ps -eo comm=` "
            "failed or listed nothing), and an unmeasured box is not an "
            "empty one: refusing to dispatch — pass --processes <n> with a "
            "count you took"
        )
    agents = sum(1 for name in names if name == "claude")
    if agents == 0:
        # The controller running this is itself a claude session, so a
        # healthy listing with none means the name did not match (a wrapper,
        # a renamed launcher) and the cap would never fire.
        raise AgentError(
            f"`ps -eo comm=` listed {len(names)} processes and none named "
            "claude, yet this controller is one: the count cannot be "
            "trusted, so refusing to dispatch — pass --processes <n> with a "
            "count you took"
        )
    return agents


def _proc_start(pid, proc_root="/proc"):
    """Field 22 of `/proc/<pid>/stat` — the kernel's own start-time
    fingerprint for that pid, the same field `agent-status.md`'s liveness
    check and `worker-alert-lib.sh`/`resolve-controller` compare a
    registry record's `procStart` against. `None` when the process is
    gone or `/proc` cannot be read.

    The `comm` field (2nd) is parenthesised and can itself contain spaces
    or parens, so this splits on the *last* `)` rather than on whitespace
    — the same reader `ps`'s own `comm=` parsing sidesteps by never
    touching this file at all.
    """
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
    """`{sessionId: pid}` off the live sessions registry
    (`~/.claude/sessions/<pid>.json`), the same file `agent-status.md`
    reads and `resolve-controller` resolves through — validated against
    `/proc/<pid>/stat`'s own start time the same way both of those do.
    A pid recycles: after a WSL restart or an ordinary pid reuse, a stale
    record can still name a pid that is alive again as a completely
    different process. Matching on the name alone let that stale record
    claim the live process's pid, dropping it out of
    `count_working_herdr_agents`'s `unlisted` bucket while the record's
    own (often idle) status added nothing for it — a live process
    silently uncounted. A record whose `procStart` does not match is not
    a match; its pid stays unresolved.

    Read fresh on every call — a pane's session can end between ticks —
    and skipped rather than raised on a directory or file this run cannot
    read: a registry gap fails a session's *match*, which
    `count_working_herdr_agents` already fails closed on, not the whole
    count. `proc_start` takes a pid and returns field 22 or `None`
    (default `_proc_start`, reading `/proc` directly).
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
    """(working, unlisted): the box's working agents, herdr's own way —
    herdr counts by pane, one entry per Claude session, a review
    fan-out's subagents folded into that one entry rather than listed on
    their own. `working` is every listed pane whose `agent_status` is
    not `idle` or `done` — those two are the only statuses read as not
    working; a missing, null or unrecognised status fails closed as
    working rather than vanishing from the count — plus every listed pane
    whose session cannot be resolved to a pid (a resolution failure fails
    closed the same way, counted as working rather than dropped).
    `unlisted` is every `claude` pid `ps` shows that no listed pane
    resolved to — a subagent or headless run herdr does not pane-list,
    which still burns a core and fails closed the same way; measurement
    showed herdr does not list a subagent as its own agent.

    `ps`/`herdr` take a command and return (status, stdout), the contract
    `count_agent_processes` uses; `sessions` takes nothing and returns
    `{sessionId: pid}` (default `_session_pids`). Raises when either `ps`
    or herdr cannot be asked or answers something unusable, or when the
    herdr listing is empty or resolves to none of the box's actual
    `claude` pids while `ps` shows some exist — herdr's registry read as
    broken, not the box read as idle, the same shape of refusal
    `count_agent_processes` gives an all-idle `ps` listing.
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
            "empty one: refusing to dispatch — pass --processes <n> with a "
            "count you took"
        )
    claude_pids = set()
    for line in pid_out.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit() and parts[1].strip() == "claude":
            claude_pids.add(int(parts[0]))
    if not claude_pids:
        # The controller running this is itself a claude session, so a
        # healthy listing with none means the name did not match.
        raise AgentError(
            "`ps -eo pid,comm` listed processes and none named claude, yet "
            "this controller is one: the pid count cannot be trusted, so "
            "refusing to dispatch — pass --processes <n> with a count you "
            "took"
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
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        session = agent.get("agent_session")
        sid = session.get("value") if isinstance(session, dict) else None
        pid = sid_to_pid.get(sid) if isinstance(sid, str) else None
        if pid is None:
            working += 1  # unresolved: fail closed, counted working
            continue
        matched_pids.add(pid)
        # Only "idle" and "done" exclude a pane. A missing, null or
        # unrecognised status is not known idle, so it counts as working —
        # the same fail-closed reading an unresolved pane already gets;
        # equality against "working" alone let a wedged or unclassified
        # pane read as neither working nor unlisted and vanish from the
        # count.
        if agent.get("agent_status") not in ("idle", "done"):
            working += 1

    if not matched_pids:
        raise AgentError(
            f"herdr agent list named {len(agents)} agent(s) but none "
            f"resolved to any of the {len(claude_pids)} claude pid(s) `ps` "
            "shows on the box — herdr's registry reads as broken, not the "
            "box as idle; pass --processes <n> with a count you took"
        )

    return working, len(claude_pids - matched_pids)


def process_count(text):
    """A `--processes` override: 0 is a deliberate count, a negative one would
    sit under the cap and disarm the gate."""
    count = int(text)
    if count < 0:
        raise argparse.ArgumentTypeError(
            f"--processes {count} is negative; give the agent processes you "
            "counted, 0 or more"
        )
    return count


def live_count(text):
    """A `--live` count: negative would subtract reserve and disarm the gate,
    the same typo `process_count` refuses."""
    count = int(text)
    if count < 0:
        raise argparse.ArgumentTypeError(
            f"--live {count} is negative; give the live workers you counted, 0 or more"
        )
    return count


def _is_run_file(file):
    """Whether `file` claims to be a run: a JSON object with a `run_id`. The
    cache directory also holds other tools' JSON (a candidates list), which is
    no run and is skipped; a file that claims to be one and fails validation is
    still refused by `runfile.load`, and one that is not JSON at all is
    refused here."""
    try:
        with file.open() as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise AgentError(
            f"could not read {file}, so the subagent workers cannot be "
            f"counted: {exc}"
        ) from exc
    return isinstance(data, dict) and "run_id" in data


def run_file_subagents(root=None):
    """How many unsettled subagent clumps the run files hold, across every run
    file under the cache root: a subagent is no `claude` process and no herdr
    pane, so the run file is the only place the box can read it. A settled
    clump (landed or closed) does not count. A run file that cannot be read is
    an `AgentError`, never zero: an unmeasured box is not an empty one."""
    directory = Path(runfile.cache_root(root))
    if not directory.exists():
        return 0
    try:
        files = sorted(directory.glob("*.json"))
    except OSError as exc:
        raise AgentError(f"could not list the run files in {directory}: {exc}") from exc
    live = 0
    for file in files:
        if not _is_run_file(file):
            continue
        try:
            run = runfile.load(file.stem, root)
        except runfile.RunFileError as exc:
            raise AgentError(
                f"could not read the run file {file}, so the subagent "
                f"workers cannot be counted: {exc}"
            ) from exc
        live += sum(
            1
            for entry in run["clumps"]
            if entry["kind"] == runfile.SUBAGENT and not runfile.settled(entry)
        )
    return live


def agent_count(args, herdr=None, ps=None, sessions=None, runs_root=None):
    """(count, counter label, working, unlisted): the override when one was
    passed, else herdr's (working panes + unlisted claude pids) — see
    `count_working_herdr_agents`, which corrected a plain working-panes
    count once measurement showed herdr does not list a subagent as its own
    agent. `working`/`unlisted` are `None` when `count` did not come from
    that split — an override, or the process-count fallback — so the peak
    line prints a flat number rather than a fabricated one.

    A herdr or `ps`-pid failure falls back to the plain process count (all
    `claude` on the box, idle included) for `count` — an unmeasured box is
    not an empty one, so the fallback is a measurement, never a default
    that reads as zero — and the counter label names the fallback so a
    refusal says which counter it used.

    Unsettled subagent clumps in the run files are added to either count as
    working: neither source lists a subagent. An unreadable run file raises
    `AgentError` out of here and never reaches the fallback, which would
    otherwise answer for a box the run files cannot describe.
    """
    if args.processes is not None:
        return args.processes, "passed by --processes", None, None
    subagents = run_file_subagents(runs_root or runfile.env_root())
    try:
        working, unlisted = count_working_herdr_agents(
            ps=ps, herdr=herdr, sessions=sessions
        )
    except AgentError as exc:
        total = count_agent_processes(ps)
        return (
            total + subagents,
            (f"herdr could not answer ({exc}); fell back to " + AGENT_COUNTER),
            None,
            None,
        )
    working += subagents
    return working + unlisted, HERDR_COUNTER, working, unlisted


def herdr_get(agent, timeout):
    """`herdr agent get <name>` through `shellcmd.herdr_agent`, in the answer
    shape `verdict` reads: `{"result": {"agent": ...}}`, or an
    `agent_not_found` error for an agent herdr has no pane for. herdr that
    cannot be asked (a timeout, an unparseable answer, any other error) is an
    `AgentError`.

    `timeout` is what the sweep has left of its whole deadline, not a fresh
    allowance: "bounded" has to mean the wall clock too, and a herdr that
    never answers would otherwise hold the controller inside a tool call,
    where no worker can reach it at all."""
    try:
        record = shellcmd.herdr_agent(agent, timeout=timeout)
    except shellcmd.CmdError as exc:
        raise AgentError(str(exc)) from None
    if record is None:
        return {
            "error": {"code": "agent_not_found", "message": f"no agent named {agent}"}
        }
    return {"result": {"agent": record}}


_SHELLS = ("bash", "sh", "zsh", "dash")


def live_jobs(answer, timeout=10, sessions=None, ps=None):
    """The live background jobs under a worker's session, one description each.

    A job is a **shell** that is a direct child of the worker's `claude`
    process: the Bash tool runs a background command in one and the shell
    stays until the command ends. A child that is not a shell (an MCP server,
    a `powershell.exe` bridge) lives as long as the session and is no job, so
    counting children by number would call every idle worker busy.

    The session comes from the pane's own answer (`agent_session.value`),
    resolved to a pid through the live sessions registry. A session that
    cannot be resolved, or a `ps` that fails, raises `AgentError`: the caller
    reads an unanswered probe as "no job seen", never as "no job".
    """
    result = answer.get("result") if isinstance(answer, dict) else None
    record = result.get("agent") if isinstance(result, dict) else None
    session = record.get("agent_session") if isinstance(record, dict) else None
    sid = session.get("value") if isinstance(session, dict) else None
    pid = (sessions or _session_pids)().get(sid) if isinstance(sid, str) else None
    if pid is None:
        raise AgentError(f"could not resolve the pane's session {sid!r} to a pid")
    cmd = ["ps", "-eo", "pid=,ppid=,comm=,args="]
    status, out = ps(cmd) if ps else _run_counted(cmd, timeout)
    if status != 0:
        raise AgentError("could not read the process table (`ps` failed)")
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append(
                (
                    int(parts[0]),
                    int(parts[1]),
                    parts[2],
                    parts[3] if len(parts) > 3 else "",
                )
            )
    if not rows:
        raise AgentError("could not read the process table (`ps` listed nothing)")
    found = []
    for spid, ppid, comm, _ in rows:
        if ppid != pid or comm not in _SHELLS:
            continue
        below = [r for r in rows if r[1] == spid]
        what = below[0][3] if below else "shell"
        found.append(f"shell pid {spid}: {what[:60]}")
    return found


def running_job(clump, answer, jobs, timeout=10):
    """`(waiting, note)` for an idle pane with no PR up: `waiting` is what it
    is waiting on, or "" when nothing is known; `note` is what to add to a
    `stalled` line. A live process the `jobs` probe finds is the evidence.
    The run file's `running` record stands in only when the probe could not
    run (no probe, or it raised): a record the probe contradicts is stale
    (a worker that never said `--done`), so it reads `stalled`, never as a
    healthy wait (class 1)."""
    record = clump.get("job")
    recorded = isinstance(record, dict) and record.get("state") == "running"
    found = None
    why = "no process probe"
    if jobs is not None:
        try:
            found = jobs(answer, timeout)
        except AgentError as exc:
            why = f"process probe failed: {exc}"
    if found:
        return "live process: " + "; ".join(found), ""
    if found is None:
        if recorded:
            return f"job on record: {record.get('cores')} cores ({why})", ""
        return "", f"; {why}"
    if recorded:
        return "", "; the job record says running but no live process was found"
    return "", ""


# The pane states `herdr agent get` reports that the sweep passes through as
# its verdict. A state herdr grows later reads as `unknown` and is reported
# with the word herdr used, rather than being silently folded into `working` —
# which is the reading that would let a stuck worker pass as healthy.
_AGENT_STATES = frozenset({"working", "idle", "blocked", "done"})


def verdict(answer):
    """One `herdr agent get` answer read as a verdict and the detail behind
    it: the sweep's reading of `herdr_get`."""
    if not isinstance(answer, dict):
        return "unknown", f"herdr answered {answer!r}"
    error = answer.get("error")
    if isinstance(error, dict):
        code = error.get("code", "")
        if code == "agent_not_found":
            return "vanished", error.get("message", code)
        return "unreachable", error.get("message", code) or "herdr errored"
    result = answer.get("result")
    if not isinstance(result, dict):
        return "unknown", f"herdr answered {answer!r}"
    nested = result.get("agent")
    status = nested.get("agent_status") if isinstance(nested, dict) else None
    if status is None:
        status = result.get("agent_status")
    if status in _AGENT_STATES:
        return status, str(status)
    return "unknown", f"herdr reports agent_status {status!r}"
