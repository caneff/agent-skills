"""Tests for `drain --stop` / `--resume` and the hold they leave (#3246). The seam is the
command line, `drain.py`, in the sandbox of `drain/drain_sandbox.py`.
"""

import fcntl
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from drain_sandbox import DRAIN

WHY = "Chris: let the skills PRs merge"


def cli(sb, *argv):
    """`drain.py <argv>` with no `--repo` of the sandbox's own added."""
    return subprocess.run(
        [sys.executable, DRAIN, *argv],
        capture_output=True,
        text=True,
        cwd=sb.repo,
        env=sb.drain_env(),
    )


def stop(sb, *scope, reason=WHY):
    r = cli(sb, "--stop", *(scope or ("--repo", sb.repo)), "--reason", reason)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def holds(sb):
    return Path(sb.home, ".cache", "drain", "holds")


def assert_refused(sb, r, reason=WHY):
    """Drain refused before it claimed, moved or dispatched anything."""
    assert r.returncode != 0, r.stdout
    assert reason in r.stderr, r.stderr
    assert "--resume" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert sb.dispatch_runs() == []
    assert sb.herdr_calls() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.state()["comments"] == []


def test_a_held_repo_refuses_before_any_claim_or_dispatch(sb):
    sb.write_state({1: {}})
    stop(sb)
    r = sb.drain("--once")
    assert_refused(sb, r)
    assert re.search(r"held since \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r.stderr), r.stderr
    assert f"drain --resume --repo {sb.repo}" in r.stderr


def test_a_hold_on_another_repo_does_not_stop_this_one(sb):
    sb.write_state({1: {}})
    sb.set_origin("me/other")
    stop(sb)
    sb.set_origin("me/repo")
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(sb.dispatch_runs()) == 1


def test_an_all_hold_stops_every_repo(sb):
    sb.write_state({1: {}})
    stop(sb, "--all")
    for slug in ("me/repo", "me/other"):
        sb.set_origin(slug)
        r = sb.drain("--once")
        assert_refused(sb, r)
        assert "drain --resume --all" in r.stderr


@pytest.mark.parametrize("damage", ["not json", "[]", '{"at": "x"}', None])
def test_a_hold_that_cannot_be_read_refuses(sb, damage):
    sb.write_state({1: {}})
    stop(sb)
    (path,) = holds(sb).iterdir()
    if damage is None:  # a directory where the file was: the read itself fails
        path.unlink()
        path.mkdir()
    else:
        path.write_text(damage)
    r = sb.drain("--once")
    assert_refused(sb, r, reason="cannot be read")


@pytest.mark.parametrize("scope", ["--repo", "--all"])
def test_resume_lifts_the_hold_starts_nothing_and_the_next_start_runs(sb, scope):
    sb.write_state({1: {}})
    argv = (scope, sb.repo) if scope == "--repo" else (scope,)
    stop(sb, *argv)
    r = cli(sb, "--resume", *argv)
    assert r.returncode == 0, r.stderr
    assert sb.dispatch_runs() == [] and sb.herdr_calls() == []
    assert sb.drain("--once").returncode == 0
    assert len(sb.dispatch_runs()) == 1


def test_resume_of_one_repo_says_an_all_hold_still_stands(sb):
    sb.write_state({1: {}})
    stop(sb)
    stop(sb, "--all", reason="the whole box")
    r = cli(sb, "--resume", "--repo", sb.repo)
    assert "the whole box" in r.stdout, r.stdout
    assert_refused(sb, sb.drain("--once"), reason="the whole box")


@pytest.mark.parametrize(
    "argv",
    [
        ("--stop",),
        ("--stop", "--reason", "  "),
        ("--stop", "--resume", "--reason", "x"),
        ("--all",),
        ("--reason", "x"),
        ("--resume", "--reason", "x"),
        ("--stop", "--all", "--repo", ".", "--reason", "x"),
    ],
)
def test_a_malformed_stop_or_resume_is_refused_and_holds_nothing(sb, argv):
    r = cli(sb, *argv)
    assert r.returncode == 2, r.stdout + r.stderr
    assert not holds(sb).exists()


def start(sb):
    """A drain whose worker stays `working`, once its bundle has started: the process and the
    lines it printed so far."""
    proc = sb.drain_live("--once", env={"HERDR_WORKING_POLLS": "1000000"})
    seen = []
    for line in proc.stdout:
        seen.append(line)
        if line.startswith("worker: working"):
            return proc, seen
    raise AssertionError("drain ended early: " + "".join(seen) + proc.stderr.read())


def test_stop_ends_the_live_drain_and_its_last_line_carries_the_reason(sb):
    sb.write_state({1: {}})
    proc, _ = start(sb)
    try:
        r = stop(sb)
        out, err = proc.communicate(timeout=30)
    finally:
        proc.kill()
    assert f"pid {proc.pid}" in r.stdout, r.stdout
    assert proc.returncode == 143, out + err
    last = out.splitlines()[-1]
    assert last.startswith("stopped: held since ") and WHY in last, out


def test_a_kill_with_no_hold_adds_no_held_line(sb):
    sb.write_state({1: {}})
    proc, _ = start(sb)
    try:
        proc.terminate()
        out, _ = proc.communicate(timeout=30)
    finally:
        proc.kill()
    assert proc.returncode == 143
    assert "held since" not in out


def test_stop_leaves_another_repos_live_drain_alone(sb):
    sb.write_state({1: {}})
    proc, _ = start(sb)
    try:
        sb.set_origin("me/other")
        r = stop(sb)
        time.sleep(0.5)
        assert proc.poll() is None, r.stdout
        assert "no live drain" in r.stdout, r.stdout
    finally:
        proc.kill()
        proc.communicate()


def test_stop_with_no_live_drain_still_leaves_the_hold(sb):
    r = stop(sb)
    assert "no live drain" in r.stdout, r.stdout
    (path,) = holds(sb).iterdir()
    assert json.loads(path.read_text())["reason"] == WHY


def test_a_live_drain_that_records_no_repo_is_reported_not_signalled(sb):
    """A drain started before marks carried a repo: `--stop` cannot tell whose it is."""
    alive = Path(sb.home, ".cache", "drain", "alive")
    alive.mkdir(parents=True)
    holder = subprocess.Popen(["sleep", "30"])
    mark = alive / f"{holder.pid}.lock"
    try:
        with mark.open("w") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            r = cli(sb, "--stop", "--repo", sb.repo, "--reason", WHY)
            assert r.returncode == 1, r.stdout
            assert f"pid {holder.pid}" in r.stderr, r.stderr
            assert holder.poll() is None
            assert list(holds(sb).iterdir())
            # `--all` needs no repo to signal it
            assert stop(sb, "--all").returncode == 0
        assert holder.wait(timeout=10) == -15
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
