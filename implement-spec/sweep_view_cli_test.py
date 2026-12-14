"""`loop.py sweep` through a stub herdr, and its one deadline."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import holds as holds_mod
import runfile
import sweep_view
from loop_testlib import (
    HERDR_GONE,
    LOOP,
    REPO,
    agent_stub,
    herdr_agent,
    live_clumps,
    loop_py,
)
from run_fixtures import SHA_A

HERDR_STUB = """#!/usr/bin/env bash
# Stands in for herdr: one canned answer per agent name, and a line per call
# appended to $CALLS so the test can count them.
echo "$3" >> "$CALLS"
case "$3" in
  skills-1) echo '{"result":{"agent":{"agent_status":"working"}}}' ;;
  skills-2) echo '{"result":{"agent":{"agent_status":"idle"}}}' ;;
  *) echo '{"error":{"code":"agent_not_found","message":"agent target '"$3"' not found"}}'
     exit 1 ;;
esac
"""


def test_the_cli_sweep_probes_each_live_slot_once_through_herdr(tmp):
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    stub = str(Path(bindir, "herdr"))
    with Path(stub).open("w") as fh:
        fh.write(HERDR_STUB)
    Path(stub).chmod(0o755)
    workers = str(Path(tmp, "workers.json"))
    calls = str(Path(tmp, "calls"))
    with Path(workers).open("w") as fh:
        json.dump(
            [
                {"tickets": [1], "workspace": "/w/1", "agent": "skills-1"},
                {
                    "tickets": [2],
                    "workspace": "/w/2",
                    "agent": "skills-2",
                    "pr_up": 1160,
                },
                {"tickets": [3], "workspace": "/w/3", "agent": "skills-3"},
                {
                    "tickets": [4],
                    "workspace": "/w/4",
                    "agent": "skills-4",
                    "landed": "a1b2c3d",
                },
            ],
            fh,
        )
    env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"], CALLS=calls)
    got = subprocess.run(
        [sys.executable, LOOP, "sweep", "--workers", workers],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 0, got
    assert "working          #1" in got.stdout, got.stdout
    assert "idle             #2" in got.stdout, got.stdout
    assert "vanished         #3" in got.stdout, got.stdout
    assert "#4" not in got.stdout, got.stdout
    with Path(calls).open() as fh:
        assert fh.read().split() == ["skills-1", "skills-2", "skills-3"], (
            "the sweep probes each live slot exactly once"
        )


def test_the_cli_sweep_reads_the_run_file_itself_given_a_run_id(tmp):
    # `--run` loads the run file through runfile.load(), so the controller
    # no longer extracts `.clumps` by hand.
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    stub = str(Path(bindir, "herdr"))
    with Path(stub).open("w") as fh:
        fh.write(HERDR_STUB)
    Path(stub).chmod(0o755)
    cache = str(Path(tmp, "cache"))
    runfile.start("run-sweep-run-fixture", slots=2, root=cache, repo=REPO)
    runfile.clump("run-sweep-run-fixture", [1], "/w/1", "skills-1", root=cache)
    runfile.clump("run-sweep-run-fixture", [3], "/w/3", "skills-3", root=cache)
    runfile.clump("run-sweep-run-fixture", [4], "/w/4", "skills-4", root=cache)
    runfile.land("run-sweep-run-fixture", 4, SHA_A, root=cache)
    calls = str(Path(tmp, "calls"))
    env = dict(
        os.environ,
        PATH=bindir + os.pathsep + os.environ["PATH"],
        CALLS=calls,
        SPEC_RUN_CACHE_DIR=cache,
    )
    got = subprocess.run(
        [sys.executable, LOOP, "sweep", "--run", "run-sweep-run-fixture"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 0, got
    assert "working          #1" in got.stdout, got.stdout
    assert "vanished         #3" in got.stdout, got.stdout
    with Path(calls).open() as fh:
        assert fh.read().split() == ["skills-1", "skills-3"], (
            "a landed clump is not probed"
        )
    missing = subprocess.run(
        [sys.executable, LOOP, "sweep", "--run", "run-none"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert missing.returncode == 1, missing
    assert "run-none" in missing.stderr, missing.stderr
    assert "Traceback" not in missing.stderr, missing.stderr


def test_a_clump_with_no_agent_name_is_one_verdict_not_a_dead_sweep():
    calls = []
    clumps = live_clumps()
    clumps[0]["agent"] = ""
    get = agent_stub({"skills-2": herdr_agent("idle"), "skills-3": HERDR_GONE}, calls)
    state = sweep_view.sweep(clumps, get)
    verdicts = [w["verdict"] for w in state["workers"]]
    assert verdicts == ["unnamed", "idle", "vanished"], verdicts
    assert calls == ["skills-2", "skills-3"], calls
    assert state["calls"] == 2, state


def test_the_cli_sweep_refuses_a_box_with_no_herdr_rather_than_reporting_death(tmp):
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    workers = str(Path(tmp, "workers.json"))
    with Path(workers).open("w") as fh:
        json.dump([{"tickets": [1], "workspace": "/w/1", "agent": "skills-1"}], fh)
    # PATH holds one empty directory: herdr cannot be found at all.
    env = dict(os.environ, PATH=bindir)
    got = subprocess.run(
        [sys.executable, LOOP, "sweep", "--workers", workers],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert "herdr is not on PATH" in got.stderr, got.stderr
    assert "unreachable" not in got.stdout, got.stdout


def test_the_cli_sweep_reads_a_subagent_in_a_workers_file_as_the_run_file_does(tmp):
    """A clump with no `kind` whose workspace is its own agent's isolation worktree
    is a subagent, so herdr is never asked and it is not read as vanished."""
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    stub = str(Path(bindir, "herdr"))
    with Path(stub).open("w") as fh:
        fh.write(HERDR_STUB)
    Path(stub).chmod(0o755)
    workers = str(Path(tmp, "workers.json"))
    calls = str(Path(tmp, "calls"))
    with Path(workers).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [5],
                    "workspace": "/r/.claude/worktrees/agent-ab12",
                    "agent": "ab12",
                }
            ],
            fh,
        )
    env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"], CALLS=calls)
    got = subprocess.run(
        [sys.executable, LOOP, "sweep", "--workers", workers],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert got.returncode == 0, got
    assert "not probed" in got.stdout, got.stdout
    assert "vanished" not in got.stdout, got.stdout


@pytest.mark.parametrize(
    "content",
    ['{"tickets": [1]}', '[{"tickets": []}]', '[{"tickets": ["1"]}]', "not json"],
)
def test_the_cli_sweep_refuses_a_workers_file_it_cannot_read(tmp, content):
    workers = str(Path(tmp, "workers.json"))
    with Path(workers).open("w") as fh:
        fh.write(content)
    got = loop_py("sweep", "--workers", workers)
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr


SLOW_HERDR = """#!/usr/bin/env bash
sleep 30
"""


def test_a_probe_that_never_answers_is_given_up_on(tmp, monkeypatch):
    """The sweep is bounded on the wall clock too, because a controller
    waiting on a hung herdr is inside a tool call, where no worker can
    reach it."""
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    stub = str(Path(bindir, "herdr"))
    with Path(stub).open("w") as fh:
        fh.write(SLOW_HERDR)
    Path(stub).chmod(0o755)
    monkeypatch.setenv("PATH", bindir, prepend=os.pathsep)
    started = time.monotonic()
    state = sweep_view.sweep(
        [{"tickets": [1], "workspace": "/w/1", "agent": "skills-1"}],
        agents.herdr_get,
        budget=0.3,
    )
    waited = time.monotonic() - started
    assert state["workers"][0]["verdict"] == "unreachable", state
    assert "timed out" in state["workers"][0]["detail"], state
    assert waited < 5, f"the sweep waited {waited:.1f}s on one hung probe"


def test_the_whole_sweep_is_bounded_by_one_deadline_not_one_per_probe():
    """N hung panes must not hold the controller for N timeouts: the worst
    case is a constant, because a controller inside a tool call hears no
    worker at all."""
    ticks = iter([0.0, 0.0, 10.0, 10.0, 10.0])
    calls = []

    def hung(agent, timeout):
        calls.append((agent, timeout))
        raise holds_mod.LoopError(
            f"herdr agent get {agent} did not answer in {timeout:g}s"
        )

    state = sweep_view.sweep(
        live_clumps(), hung, budget=10.0, clock=lambda: next(ticks)
    )
    verdicts = [w["verdict"] for w in state["workers"]]
    assert verdicts == ["unreachable", "unswept", "unswept"], verdicts
    assert [agent for agent, _ in calls] == ["skills-1"], calls
    assert state["calls"] == 1, state
    for worker in state["workers"][1:]:
        assert "next wake" in worker["detail"], worker


def test_a_probe_is_given_only_the_budget_that_is_left():
    ticks = iter([0.0, 0.0, 4.0, 4.0])
    seen = []

    def get(agent, timeout):
        seen.append((agent, timeout))
        return herdr_agent("idle")

    sweep_view.sweep(live_clumps()[:2], get, budget=10.0, clock=lambda: next(ticks))
    assert seen == [("skills-1", 10.0), ("skills-2", 6.0)], seen


def test_the_cli_sweep_of_several_hung_panes_returns_within_one_deadline(tmp):
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir()
    stub = str(Path(bindir, "herdr"))
    with Path(stub).open("w") as fh:
        fh.write(SLOW_HERDR)
    Path(stub).chmod(0o755)
    workers = str(Path(tmp, "workers.json"))
    with Path(workers).open("w") as fh:
        json.dump(
            [
                {"tickets": [n], "workspace": f"/w/{n}", "agent": f"skills-{n}"}
                for n in (1, 2, 3, 4)
            ],
            fh,
        )
    env = dict(
        os.environ,
        PATH=bindir + os.pathsep + os.environ["PATH"],
        SPEC_RUN_SWEEP_BUDGET="1",
    )
    started = time.monotonic()
    got = subprocess.run(
        [sys.executable, LOOP, "sweep", "--workers", workers],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    waited = time.monotonic() - started
    assert got.returncode == 0, got
    assert waited < 8, f"four hung panes held the sweep {waited:.1f}s"
    assert got.stdout.count("unswept") >= 2, got.stdout
