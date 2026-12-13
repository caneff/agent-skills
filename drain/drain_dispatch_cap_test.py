"""Tests for `drain`: a dispatch refused at a cap. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import json
from pathlib import Path

from drain_sandbox import SPEC, read


def test_two_bundles_in_a_row_handed_over_stop_the_loop(sb):
    sb.write_state({1: {}, 2: {}, 3: {}, 4: {}})
    r = sb.drain(env={"FAIL_TICKETS": "1 2 3 4"})
    assert r.returncode == 1
    assert "stopped: 2 bundles in a row" in r.stdout
    assert sb.labels(3) == ["ready-for-agent"]
    assert sb.labels(4) == ["ready-for-agent"]


def test_a_dispatch_whose_github_read_failed_is_passed_over_then_tried_again_2133(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1", "READ_FAIL_TIMES": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "1"]
    assert "passed over: #1 implement-dispatch: could not read #1's body" in r.stdout
    assert "stopped:" not in r.stdout
    assert "handed to Chris" not in r.stdout


def test_a_ticket_whose_read_keeps_failing_is_tried_once_per_round_and_never_stops_the_drain_2133(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"READ_FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "1"]
    assert "stopped:" not in r.stdout
    assert sb.labels(1) == ["ready-for-agent"]
    assert "#1 dispatch could not read GitHub for it" in r.stdout


def test_a_dispatch_refusal_stops_the_drain_and_leaves_the_ticket_ready(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(env={"DISPATCH_REFUSE": "1"})
    assert r.returncode == 1
    assert (
        "stopped: implement-dispatch refused: implement-dispatch: no herdr server is running"
        in r.stdout
    )
    assert sb.labels(1) == ["ready-for-agent"]
    assert len(sb.dispatch_runs()) == 1, (
        "a refusal is the environment's: no second ticket is tried"
    )


def await_calls(sb):
    path = Path(sb.dispatch_log + ".await")
    return (
        [json.loads(line) for line in read(path).splitlines()] if path.exists() else []
    )


def test_drain_waits_for_a_slot_when_dispatch_refuses_at_a_cap_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "1", "1"]
    assert [a[2:] for a in await_calls(sb)] == [["--await-slot"], ["--await-slot"]]
    assert (
        r.stdout.count("waiting: #1 implement-dispatch: 28 implement sessions are live")
        == 2
    )
    assert "bundle ended: #1  merged" in r.stdout
    assert "stopped:" not in r.stdout


def test_a_spec_dispatch_at_a_cap_waits_for_a_spec_runs_slot_2152(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--once", env={"AT_CAP_TIMES": "1", "SPEC_SLICES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [a[2:] for a in await_calls(sb)] == [["--await-slot", "--spec", "1"]]


def test_a_wait_that_reaches_its_bound_dispatches_and_waits_again_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "2", "AWAIT_BOUND_TIMES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "1", "1"]
    assert r.stdout.count("waiting: #1 ") == 2
    assert "bundle ended: #1  merged" in r.stdout
    assert "stopped:" not in r.stdout


def test_a_wait_for_a_slot_that_fails_stops_the_drain_2152(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"AT_CAP_TIMES": "1", "AWAIT_FAIL": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "stopped: implement-dispatch --await-slot failed" in r.stdout
    assert "cannot be counted" in r.stdout
    assert len(sb.dispatch_runs()) == 1
    assert sb.labels(1) == ["ready-for-agent"]
