"""A finished pane that is waiting on a job (#2088)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import loop
import sweep_view
from loop_testlib import agent_stub, herdr_agent, live_clumps


def test_a_running_job_record_stands_in_only_when_the_probe_cannot_run():
    """#2088: a worker that launched its pre-PR run in a background shell and
    ended its turn to wait for the wake read `stalled` on every healthy slice.
    With no process probe the run file's `running` record names the job."""
    clumps = live_clumps()[:1]
    clumps[0]["job"] = {"state": "running", "cores": 4}
    state = sweep_view.sweep(clumps, agent_stub({"skills-1": herdr_agent("idle")}, []))
    worker = state["workers"][0]
    assert worker["verdict"] == "waiting on a job", worker
    assert "4 cores" in worker["detail"], worker


def test_a_running_record_the_probe_contradicts_is_stalled_and_says_why():
    clumps = live_clumps()[:1]
    clumps[0]["job"] = {"state": "running", "cores": 4}
    state = sweep_view.sweep(
        clumps,
        agent_stub({"skills-1": herdr_agent("idle")}, []),
        jobs=lambda answer, timeout: [],
    )
    worker = state["workers"][0]
    assert worker["verdict"] == "stalled", worker
    assert "job record says running but no live process" in worker["detail"], worker


@pytest.mark.parametrize(
    "record", [None, {"state": "none", "cores": 0}, {"state": "done", "cores": 0}]
)
def test_an_idle_pane_with_no_running_job_record_and_no_process_stays_stalled(record):
    clumps = live_clumps()[:1]
    clumps[0]["job"] = record
    state = sweep_view.sweep(
        clumps,
        agent_stub({"skills-1": herdr_agent("done")}, []),
        jobs=lambda answer, timeout: [],
    )
    assert state["workers"][0]["verdict"] == "stalled", state


def test_a_live_job_process_under_the_session_is_waiting_on_a_job_even_with_job_done():
    """The #1266 case: the job record already `done`, the worker waiting on
    `pr_settle`. Only the process check sees it, and it names the process."""
    clumps = live_clumps()[:1]
    clumps[0]["job"] = {"state": "done", "cores": 0}
    seen = []

    def jobs(answer, timeout):
        seen.append((answer, timeout))
        return ["pr_settle.py 1266"]

    answer = herdr_agent("idle")
    state = sweep_view.sweep(clumps, agent_stub({"skills-1": answer}, []), jobs=jobs)
    worker = state["workers"][0]
    assert [a for a, _ in seen] == [answer], seen
    assert 0 < seen[0][1] <= sweep_view.SWEEP_BUDGET, seen
    assert worker["verdict"] == "waiting on a job", worker
    assert "pr_settle.py 1266" in worker["detail"], worker


def test_a_working_pane_or_one_with_pr_up_never_reads_waiting_on_a_job():
    clumps = live_clumps()[:2]
    for clump in clumps:
        clump["job"] = {"state": "running", "cores": 2}
    state = sweep_view.sweep(
        clumps,
        agent_stub(
            {"skills-1": herdr_agent("working"), "skills-2": herdr_agent("idle")}, []
        ),
        jobs=lambda answer, timeout: ["x"],
    )
    assert [w["verdict"] for w in state["workers"]] == ["working", "idle"], state


def test_a_failing_process_probe_with_no_record_stays_stalled_and_says_it_failed():
    clumps = live_clumps()[:1]

    def jobs(answer, timeout):
        raise agents.AgentError("ps failed")

    state = sweep_view.sweep(
        clumps, agent_stub({"skills-1": herdr_agent("idle")}, []), jobs=jobs
    )
    worker = state["workers"][0]
    assert worker["verdict"] == "stalled", worker
    assert "process probe failed: ps failed" in worker["detail"], worker


def test_a_failing_process_probe_falls_back_to_a_running_record():
    clumps = live_clumps()[:1]
    clumps[0]["job"] = {"state": "running", "cores": 3}

    def jobs(answer, timeout):
        raise agents.AgentError("ps failed")

    state = sweep_view.sweep(
        clumps, agent_stub({"skills-1": herdr_agent("idle")}, []), jobs=jobs
    )
    assert state["workers"][0]["verdict"] == "waiting on a job", state


def test_the_sweep_command_wires_the_process_probe_in(monkeypatch, capsys):
    """The production `loop.py sweep` must hand `sweep` the real probe: lose
    the argument and every #1266-shaped wait reads `stalled` again."""
    seen = []
    monkeypatch.setattr(loop.shutil, "which", lambda name: "/bin/herdr")
    monkeypatch.setattr(agents, "herdr_get", lambda agent, timeout: herdr_agent("idle"))
    monkeypatch.setattr(
        agents,
        "live_jobs",
        lambda answer, timeout=10: seen.append(timeout) or ["pr_settle.py 1266"],
    )
    monkeypatch.setattr(
        loop, "read_clumps", lambda path, closure=True: live_clumps()[:1]
    )
    args = type("Args", (), {"run": None, "workers": "ignored"})()
    assert loop.cmd_sweep(args) == 0
    out = capsys.readouterr().out
    assert "waiting on a job" in out and "pr_settle.py 1266" in out, out
    assert seen, "the sweep never called the probe"


def ps_table(*rows):
    return (
        0,
        "".join(f"{pid} {ppid} {comm} {args}\n" for pid, ppid, comm, args in rows),
    )


def session_answer(sid):
    return {
        "result": {"agent": {"agent_status": "idle", "agent_session": {"value": sid}}}
    }


def test_live_jobs_reads_shell_children_of_the_session_and_ignores_mcp_servers():
    table = ps_table(
        (100, 1, "claude", "claude"),
        (101, 100, "uv", "uv tool uvx google-docs-mcp"),
        (102, 100, "bash", "/bin/bash -c source snap && node --test"),
        (103, 102, "node", "node --test suites"),
        (200, 1, "claude", "claude"),
        (201, 200, "uv", "uv tool uvx google-docs-mcp"),
    )
    sessions = lambda: {"sid-1": 100, "sid-2": 200}
    assert (
        agents.live_jobs(
            session_answer("sid-2"), sessions=sessions, ps=lambda cmd: table
        )
        == []
    )
    found = agents.live_jobs(
        session_answer("sid-1"), sessions=sessions, ps=lambda cmd: table
    )
    assert len(found) == 1 and "node --test suites" in found[0], found


def test_live_jobs_refuses_an_unresolvable_session_or_a_failed_ps():
    with pytest.raises(agents.AgentError):
        agents.live_jobs(
            session_answer("nope"), sessions=dict, ps=lambda cmd: (0, "1 0 a b\n")
        )
    with pytest.raises(agents.AgentError):
        agents.live_jobs(
            session_answer("s"), sessions=lambda: {"s": 5}, ps=lambda cmd: (1, "")
        )
