"""The sweep over a stub agent list."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sweep_view
from loop_testlib import HERDR_GONE, agent_stub, herdr_agent, live_clumps


def test_the_sweep_tells_a_vanished_pane_from_a_working_and_an_idle_one():
    calls = []
    get = agent_stub(
        {
            "skills-1": herdr_agent("working"),
            "skills-2": herdr_agent("idle"),
            "skills-3": HERDR_GONE,
        },
        calls,
    )
    state = sweep_view.sweep(live_clumps(), get)
    verdicts = {w["agent"]: w["verdict"] for w in state["workers"]}
    assert verdicts == {
        "skills-1": "working",
        "skills-2": "idle",
        "skills-3": "vanished",
    }, verdicts
    assert [w["agent"] for w in state["vanished"]] == ["skills-3"], state


def test_the_sweep_is_bounded_at_one_probe_per_live_slot():
    calls = []
    get = agent_stub(
        {
            "skills-1": herdr_agent("working"),
            "skills-2": herdr_agent("idle"),
            "skills-3": HERDR_GONE,
        },
        calls,
    )
    state = sweep_view.sweep(live_clumps(), get)
    assert calls == ["skills-1", "skills-2", "skills-3"], calls
    assert state["calls"] == 3, state


def test_the_sweep_skips_a_landed_clump():
    calls = []
    clumps = live_clumps()
    clumps[1]["landed"] = "a1b2c3d"
    get = agent_stub(
        {"skills-1": herdr_agent("working"), "skills-3": HERDR_GONE}, calls
    )
    state = sweep_view.sweep(clumps, get)
    assert calls == ["skills-1", "skills-3"], calls
    assert [w["agent"] for w in state["workers"]] == ["skills-1", "skills-3"], state


def test_a_probe_that_fails_is_one_worker_unreachable_not_a_dead_sweep():
    calls = []
    get = agent_stub(
        {
            "skills-1": RuntimeError("herdr socket is gone"),
            "skills-2": herdr_agent("idle"),
            "skills-3": HERDR_GONE,
        },
        calls,
    )
    state = sweep_view.sweep(live_clumps(), get)
    verdicts = {w["agent"]: w["verdict"] for w in state["workers"]}
    assert verdicts["skills-1"] == "unreachable", verdicts
    assert verdicts["skills-2"] == "idle", verdicts
    assert calls == ["skills-1", "skills-2", "skills-3"], calls


def test_an_unrecognised_status_is_its_own_verdict():
    calls = []
    get = agent_stub({"skills-1": herdr_agent("wedged")}, calls)
    state = sweep_view.sweep(live_clumps()[:1], get)
    assert state["workers"][0]["verdict"] == "unknown", state
    assert "wedged" in state["workers"][0]["detail"], state


HERDR_NESTED_AGENT = {
    "id": "cli:agent:get",
    "result": {
        "agent": {"agent_status": "working", "name": "skills-1", "pane": "run-1"}
    },
}


def test_the_sweep_reads_agent_status_nested_under_result_agent():
    calls = []
    get = agent_stub({"skills-1": HERDR_NESTED_AGENT}, calls)
    state = sweep_view.sweep(live_clumps()[:1], get)
    assert state["workers"][0]["verdict"] == "working", state


def test_the_sweep_names_the_vanished_worker_distinctly_when_rendered():
    calls = []
    get = agent_stub(
        {
            "skills-1": herdr_agent("working"),
            "skills-2": herdr_agent("idle"),
            "skills-3": HERDR_GONE,
        },
        calls,
    )
    rendered = sweep_view.render_sweep(sweep_view.sweep(live_clumps(), get))
    assert "vanished         #3" in rendered, rendered
    assert "working          #1" in rendered, rendered
    assert "idle             #2" in rendered, rendered


def test_a_finished_pane_with_no_pr_up_is_stalled_and_says_read_the_pane():
    """The worker ended its turn mid-lane with a summary to no one, herdr
    showed `done`, and the sweep had no verdict for it. A finished pane
    (`done`, or `idle` once someone focused it) on an unsettled clump whose "PR
    up" is not on record is `stalled`, and its line says to read the pane,
    since a worker waiting on the controller's answer reads the same. With
    "PR up" on record the sweep prints herdr's own word."""
    calls = []
    clumps = [
        *live_clumps(),
        {"tickets": [4], "workspace": "/w/4", "agent": "skills-4", "pr_up": 1161},
    ]
    get = agent_stub(
        {
            "skills-1": herdr_agent("done"),
            "skills-2": herdr_agent("done"),
            "skills-3": herdr_agent("idle"),
            "skills-4": herdr_agent("idle"),
        },
        calls,
    )
    state = sweep_view.sweep(clumps, get)
    verdicts = {w["agent"]: w["verdict"] for w in state["workers"]}
    assert verdicts == {
        "skills-1": "stalled",
        "skills-2": "done",
        "skills-3": "stalled",
        "skills-4": "idle",
    }, verdicts
    rendered = sweep_view.render_sweep(state)
    assert (
        "stalled          #1  skills-1  /w/1  done with no PR up; read the pane "
        "(a worker waiting on your answer reads the same)"
    ) in rendered, rendered
    assert (
        "stalled          #3  skills-3  /w/3  idle with no PR up; read the pane "
        "(a worker waiting on your answer reads the same)"
    ) in rendered, rendered
    assert "done             #2" in rendered, rendered
    assert "idle             #4" in rendered, rendered


@pytest.mark.parametrize("bad", [0, "x", False, -3, True])
def test_a_pr_up_that_is_not_a_pr_number_does_not_quiet_a_done_pane(bad):
    """The sweep's `--workers` file is often hand-built, so a `pr_up` of 0,
    "x" or false reaches it unvalidated; only a real PR number is on record."""
    clumps = live_clumps()[:1]
    clumps[0]["pr_up"] = bad
    state = sweep_view.sweep(clumps, agent_stub({"skills-1": herdr_agent("done")}, []))
    assert state["workers"][0]["verdict"] == "stalled", state


def test_the_sweep_does_not_probe_a_subagent_and_never_calls_it_vanished():
    asked = []

    def get(agent, timeout):
        asked.append(agent)
        return {"error": {"code": "agent_not_found", "message": "no such agent"}}

    clumps = [
        {
            "tickets": [901],
            "agent": "a503d30c019106b32",
            "kind": "subagent",
            "workspace": "/w/.claude/worktrees/agent-a503d30c019106b32",
        },
        {"tickets": [902], "agent": "repo-902", "kind": "pane", "workspace": "/w/b"},
    ]
    state = sweep_view.sweep(clumps, get)
    assert asked == ["repo-902"], asked
    assert state["calls"] == 1, state
    assert [w["verdict"] for w in state["workers"]] == ["not probed", "vanished"]
    assert [w["tickets"] for w in state["vanished"]] == [[902]], state
    first = sweep_view.render_sweep(state).splitlines()[0]
    assert first.startswith("not probed") and "#901" in first, first
