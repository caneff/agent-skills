"""Tests for `drain --stop` / `--resume` and the hold they leave (#3246). The seam is the
command line, `drain.py`, in the sandbox of `drain/drain_sandbox.py`.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
import types
from pathlib import Path

import drain_hold
import pytest
import run_hold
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


def refs(sb):
    return sb.git(sb.repo, "for-each-ref")


def assert_refused(sb, r, reason=WHY):
    """Drain refused before it claimed, moved or dispatched anything."""
    assert r.returncode != 0, r.stdout
    assert r.stderr.startswith("drain.py: held"), r.stderr
    assert reason in r.stderr, r.stderr
    assert "--resume" in r.stderr, r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert sb.dispatch_runs() == []
    assert sb.herdr_calls() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.state()["comments"] == []


def test_a_held_repo_refuses_before_any_claim_or_dispatch(sb):
    # a handed-over ticket readied again, which an unheld drain moves aside and rebuilds
    sb.write_state({1: {}}, comments=[["1", "drain could not land this ticket (x)"]])
    sb.git(sb.repo, "branch", "implement-1", "origin/main")
    before = refs(sb)
    stop(sb)
    r = sb.drain("--once")
    assert r.returncode != 0, r.stdout
    assert WHY in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert sb.dispatch_runs() == [] and sb.herdr_calls() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert refs(sb) == before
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
        ("--stop", "--reason", "x", "--once"),
        ("--resume", "--max", "1"),
        ("--resume", "--anchor", "1"),
        ("--resume", "--bundle-max", "1"),
        ("--resume", "--backend", "agy"),
    ],
)
def test_a_malformed_stop_or_resume_is_refused_and_holds_nothing(sb, argv):
    r = cli(sb, *argv)
    assert r.returncode == 2, r.stdout + r.stderr
    assert not holds(sb).exists()


@pytest.fixture
def live(sb):
    """A drain whose worker stays `working`, its bundle started."""
    sb.write_state({1: {}})
    proc = sb.drain_live("--once", env={"HERDR_WORKING_POLLS": "1000000"})
    try:
        seen = []
        for line in proc.stdout:
            seen.append(line)
            if line.startswith("worker: working"):
                break
        else:
            raise AssertionError(
                "drain ended early: " + "".join(seen) + proc.stderr.read()
            )
        yield proc
    finally:
        proc.kill()
        proc.communicate()


def test_stop_ends_the_live_drain_and_its_last_line_carries_the_reason(sb, live):
    r = stop(sb)
    out, err = live.communicate(timeout=30)
    assert f"pid {live.pid}" in r.stdout, r.stdout
    assert live.returncode == 143, out + err
    last = out.splitlines()[-1]
    assert last.startswith("stopped: held since ") and last.endswith(WHY), out


def test_a_kill_with_no_hold_adds_no_held_line(live):
    live.terminate()
    out, _ = live.communicate(timeout=30)
    assert live.returncode == 143
    assert "held since" not in out


def test_stop_leaves_another_repos_live_drain_alone(sb, live):
    sb.set_origin("me/other")
    r = stop(sb)
    time.sleep(0.5)
    assert live.poll() is None, r.stdout
    assert "no live drain" in r.stdout, r.stdout


@pytest.fixture
def home(tmp_path, monkeypatch):
    """This process under an empty HOME, for the in-process tests."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def stop_args():
    return types.SimpleNamespace(stop=True, reason=WHY)


def test_the_hold_is_written_before_the_signal(home, monkeypatch):
    held_at_signal = []
    monkeypatch.setattr(run_hold, "live_drains", lambda: {"4242": "me/repo"})
    monkeypatch.setattr(
        os, "kill", lambda *_: held_at_signal.append(drain_hold.held("me/repo"))
    )
    assert drain_hold.command(stop_args(), "me/repo", "/x") == 0
    assert len(held_at_signal) == 1 and WHY in (held_at_signal[0] or "")


def test_a_stop_of_a_repo_signals_its_drain_of_each_backend_and_no_other_repos(
    home, monkeypatch
):
    signalled = []
    monkeypatch.setattr(
        run_hold,
        "live_drains",
        lambda: {"1": "me/repo", "2": "me/Repo", "3": "me/else"},
    )
    monkeypatch.setattr(os, "kill", lambda pid, _: signalled.append(pid))
    assert drain_hold.command(stop_args(), "me/repo", "/x") == 0
    assert signalled == [1, 2]


def test_a_print_that_fails_still_leaves_no_drain_running(home, monkeypatch):
    signalled = []
    monkeypatch.setattr(run_hold, "live_drains", lambda: {"4242": "me/repo"})
    monkeypatch.setattr(os, "kill", lambda pid, _: signalled.append(pid))

    def closed(_text):
        raise BrokenPipeError

    monkeypatch.setattr(drain_hold.drain_shell, "say", closed)
    drain_hold.command(stop_args(), "me/repo", "/x")
    assert signalled == [4242]


def test_a_stop_during_start_up_still_ends_on_the_held_line(home, monkeypatch, capsys):
    drain_hold.command(stop_args(), "me/repo", "/x")
    real, reads = drain_hold.held, []

    def signalled_on_first_read(repo, root=None):
        reads.append(repo)
        if len(reads) == 1:
            raise SystemExit(143)
        return real(repo, root)

    monkeypatch.setattr(drain_hold, "held", signalled_on_first_read)
    with pytest.raises(SystemExit):
        drain_hold.guarded("me/repo", "/x", lambda: 0, "claude")
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("stopped: held since ") and last.endswith(WHY)


def test_resume_all_names_each_repo_still_held(home, capsys):
    drain_hold.command(stop_args(), "me/a__b", "/x")
    args = types.SimpleNamespace(stop=False, reason=None)
    drain_hold.command(args, None, None)
    assert "still held: me/a__b " in capsys.readouterr().out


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
            assert r.stderr.startswith(
                f"drain.py: a live drain (pid {holder.pid}) records no repo"
            ), r.stderr
            assert holder.poll() is None
            assert list(holds(sb).iterdir())
            # `--all` needs no repo to signal it
            assert stop(sb, "--all").returncode == 0
        assert holder.wait(timeout=10) == -15
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
