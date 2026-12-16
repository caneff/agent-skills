"""Tests for `drain`: the `step:` and `worker:` progress lines (`drain/CONTRACT.md` § Progress
lines). The seam and the sandbox: `drain/drain_sandbox.py`.
"""

import re

import drain_shell
from drain_finish_deploy_test import DEPLOY, merging_main, set_deploy

UNTIL = r"  until \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \([a-z ,]+\)"
LINE = re.compile(rf"^(step|worker): ([A-Za-z ]+?) (implement|spec)-\d+({UNTIL})?$")


def lines(out):
    return [x for x in out.splitlines() if x.startswith(("step: ", "worker: "))]


def names(out):
    return [x.split(" implement-")[0] for x in lines(out)]


def test_each_step_a_bundle_reaches_writes_one_line_in_order_with_its_deadline(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert names(r.stdout) == [
        "step: choose",
        "step: build",
        "worker: PR up",
        "step: PR checks",
        "step: seam",
        "step: merge",
        "step: cleanup",
    ], r.stdout
    assert all(LINE.match(x) for x in lines(r.stdout)), lines(r.stdout)
    by = {x.split(" implement-")[0]: x for x in lines(r.stdout)}
    assert "(chooser limit)" in by["step: choose"]
    assert "(wall clock)" in by["step: build"]
    assert "(checks limit)" in by["step: PR checks"]
    assert "(wall clock)" in by["step: seam"]
    for none in ("worker: PR up", "step: merge", "step: cleanup"):
        assert "until" not in by[none]


def test_a_worker_that_keeps_working_writes_one_line_not_one_per_look(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_WORKING_POLLS": "4"})
    assert names(r.stdout).count("worker: working") == 1, r.stdout
    assert names(r.stdout).index("worker: working") < names(r.stdout).index(
        "worker: PR up"
    )


def test_a_failed_build_writes_no_line_for_a_step_it_never_reached(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert "step: build" in names(r.stdout)
    for never in ("step: PR checks", "step: seam", "step: merge", "step: cleanup"):
        assert never not in names(r.stdout), r.stdout


def test_an_idle_worker_with_no_pr_is_written_with_its_grace_and_what_follows_it(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    idle = [x for x in lines(r.stdout) if x.startswith("worker: idle")]
    assert idle and "(idle grace, then nudge)" in idle[0], r.stdout


def test_an_idle_worker_still_idle_after_its_nudge_gets_its_new_deadline(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    idle = [x for x in lines(r.stdout) if x.startswith("worker: idle")]
    assert [x.rsplit("(", 1)[1] for x in idle] == [
        "idle grace, then nudge)",
        "idle grace, then hand over)",
    ], r.stdout


def test_a_blocked_worker_is_written_blocked_with_a_hand_over(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    blocked = [x for x in lines(r.stdout) if x.startswith("worker: blocked")]
    assert blocked and "(idle grace, then hand over)" in blocked[0], r.stdout


def test_a_declared_deploy_writes_its_step_between_the_merge_and_the_cleanup_end(sb):
    sb.write_state({1: {}})
    set_deploy(sb, DEPLOY)
    r = sb.drain(
        "--once", env={"DEPLOY_LOG": str(sb.tmp / "d.log"), **merging_main(sb)}
    )
    got = names(r.stdout)
    assert got.count("step: deploy") == 1, r.stdout
    assert got.index("step: merge") < got.index("step: deploy")
    deploy = next(x for x in lines(r.stdout) if x.startswith("step: deploy"))
    assert "(deploy limit)" in deploy


def test_a_repo_with_no_deploy_writes_no_deploy_line(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert "step: deploy" not in names(r.stdout)


def test_the_live_gate_is_named_only_when_the_commands_output_says_it_ran(sb):
    sb.write_state({1: {}, 2: {}})
    sb.set_seam('echo "live gate: scene switch"')
    r = sb.drain("--once")
    assert names(r.stdout).count("step: live gate") == 1, r.stdout
    assert names(r.stdout).index("step: seam") < names(r.stdout).index(
        "step: live gate"
    )


def test_the_live_gate_is_named_while_it_runs_not_after_it_fails(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo "live gate: scene switch"; sleep 3; exit 1')
    r = sb.drain("--once")
    out = r.stdout.splitlines()
    gate = out.index(next(x for x in out if x.startswith("step: live gate")))
    red = next(i for i, x in enumerate(out) if "seam" in x and "red" in x.lower())
    assert gate < red, r.stdout


def test_a_seam_whose_output_names_no_live_gate_is_only_the_seam(sb):
    sb.write_state({1: {}})
    sb.set_seam("echo a live-gate-free run")
    r = sb.drain("--once")
    assert "step: live gate" not in names(r.stdout), r.stdout


def test_a_deadline_is_an_absolute_utc_time(monkeypatch):
    monkeypatch.setattr(drain_shell.time, "time", lambda: 0)
    assert drain_shell.utc_in(90) == "1970-01-01T00:01:30Z"


def test_a_line_with_no_deadline_has_no_until(capsys):
    drain_shell.say_where("step", "merge", "implement-1")
    assert capsys.readouterr().out == "step: merge implement-1\n"
