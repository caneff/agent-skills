"""Tests for `drain`: the live jobs and shells that keep an idle worker working. The seam
and the sandbox: `drain/drain_sandbox.py`.
"""

import contextlib
import pathlib
import shutil
import subprocess

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import drain_worker
import pytest
from drain_testlib import SHELL, SNAPSHOT, ResumeRig, SteppedClock, session


def _job(jobs, name, pid, ended=False):
    """A `job-run` run directory: `pid`, and `exit` once it has ended. The wrapper's cwd is its
    process's, which is what `live_job` reads."""
    run = jobs / name
    run.mkdir(parents=True)
    (run / "pid").write_text(f"{pid}\n")
    if ended:
        (run / "exit").write_text("rc=1\ncause=exit\nended=x\n")


@pytest.fixture
def jobs(d):
    """The empty job-run cache `d` points `JOBS_DIR` at."""
    return pathlib.Path(drain_config.JOBS_DIR)


@contextlib.contextmanager
def wrapper(cwd, name="job-run"):
    """A live process standing in for a job's wrapper: `name` in its command line (a copy of
    `sleep` named so), running in `cwd`."""
    cwd.mkdir(exist_ok=True)
    exe = cwd.parent / name
    shutil.copy("/bin/sleep", exe)
    proc = subprocess.Popen([str(exe), "30"], cwd=cwd)
    try:
        yield proc.pid
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("sub", ["", "sub/deeper"])
def test_a_live_job_in_the_workspace_or_below_it_is_found(d, jobs, tmp_path, sub):
    ws = tmp_path / "ws"
    cwd = ws / sub if sub else ws
    cwd.mkdir(parents=True)
    with wrapper(cwd) as pid:
        _job(jobs, "sweep-725", pid)
        assert drain_worker.live_job(str(ws)) == "sweep-725"


@pytest.mark.parametrize(
    "case",
    ["ended", "other-dir", "sibling-prefix", "dead-pid", "no-pid", "not-a-wrapper"],
)
def test_a_job_that_is_not_live_in_the_workspace_is_not_found(d, jobs, tmp_path, case):
    ws = tmp_path / "ws"
    ws.mkdir()
    cwd = {"other-dir": tmp_path / "other", "sibling-prefix": tmp_path / "ws0"}.get(
        case, ws
    )
    with wrapper(cwd, name="sleep" if case == "not-a-wrapper" else "job-run") as pid:
        if case == "no-pid":
            (jobs / "j").mkdir()
        else:
            _job(
                jobs,
                "j",
                2**22 + 12345 if case == "dead-pid" else pid,
                ended=case == "ended",
            )
        assert drain_worker.live_job(str(ws)) is None, case


@pytest.mark.parametrize("move", ["", "cd / && "])
def test_a_workers_background_shell_is_found_wherever_it_has_cd_ed_2350(
    d, tmp_path, move
):
    ws = tmp_path / "ws"
    with session(tmp_path, ws, SHELL.replace("touch", move + "touch")):
        assert drain_worker.live_shell(str(ws)) is True


@pytest.mark.parametrize("case", ["other-workspace", "not-a-harness-shell", "too-old"])
def test_a_process_that_is_not_live_shell_work_is_not_found_2350(
    d, tmp_path, monkeypatch, case
):
    ws = tmp_path / "ws"
    body = SHELL
    if case == "not-a-harness-shell":
        body = "bash -c 'touch READY; sleep 30; :' &"
    if case == "too-old":
        monkeypatch.setattr(drain_config, "BACKGROUND_SHELL_SECONDS", -1)
    with session(tmp_path, ws, body):
        asked = tmp_path / "ws0" if case == "other-workspace" else ws
        asked.mkdir(exist_ok=True)
        assert drain_worker.live_shell(str(asked)) is False, case


def test_a_young_subshell_does_not_keep_a_hung_shell_alive_2350(
    d, tmp_path, monkeypatch
):
    monkeypatch.setattr(drain_config, "BACKGROUND_SHELL_SECONDS", 1)
    ws = tmp_path / "ws"
    body = f"bash -c 'sleep 1.5; (touch READY; sleep 30; :); :' {SNAPSHOT} &"
    with session(tmp_path, ws, body):
        assert drain_worker.live_shell(str(ws)) is False


def test_an_idle_worker_beside_a_background_shell_is_not_resumed_until_it_ends_2350(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        drain_worker,
        "live_shell",
        lambda ws, own_cwd=False: 4242 if rig.clock.tick < 6 else None,
    )
    assert drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


def test_a_slice_idle_beside_its_background_shell_counts_as_working_2350(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    live = {drain_claims.workspace_path(ctx, 3, drain_config.TICKET): 4242}
    monkeypatch.setattr(
        drain_worker, "live_shell", lambda ws, own_cwd=False: live.get(ws)
    )
    assert drain_worker.slices_working(ctx, 1) is True
    live.clear()
    assert drain_worker.slices_working(ctx, 1) is False


def test_the_wait_asks_for_the_jobs_of_the_workers_own_workspace(d, ctx, monkeypatch):
    asked = []
    monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 0.2)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: asked.append(ws) or "j")
    monkeypatch.setattr(drain_worker, "open_pr", lambda ctx, branch: None)
    with pytest.raises(drain_errors.DrainError):
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert set(asked) == {"/x/repo/.claude/worktrees/implement-1"}


def test_a_blocked_worker_is_not_held_by_a_live_job(d, ctx, monkeypatch):
    monkeypatch.setattr(drain_config, "IDLE_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "blocked")
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: "j")
    monkeypatch.setattr(drain_worker, "open_pr", lambda ctx, branch: None)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert "is blocked with no PR" in str(caught.value)


def test_an_idle_worker_with_a_live_job_is_not_done_until_the_job_ends(
    d, ctx, monkeypatch
):
    # Idle from tick 0, grace 3: with the job alive until tick 6 the grace starts at tick 6, and
    # the PR appears at tick 8. Without the job check the wait fails at tick 3.
    clock = SteppedClock()
    monkeypatch.setattr(drain_worker, "time", clock)
    monkeypatch.setattr(drain_config, "IDLE_GRACE_SECONDS", 3)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    monkeypatch.setattr(
        drain_worker, "live_job", lambda ws: "sweep-1" if clock.tick < 6 else None
    )
    monkeypatch.setattr(
        drain_worker,
        "open_pr",
        lambda ctx, branch: {"number": 1} if clock.tick >= 8 else None,
    )
    assert drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"


def test_a_live_job_does_not_outlast_the_wall_clock(d, ctx, monkeypatch):
    monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 0.3)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: "sweep-1")
    monkeypatch.setattr(drain_worker, "open_pr", lambda ctx, branch: None)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert "passed the 0.3s wall clock" in str(caught.value)


def test_the_same_idle_wait_with_no_slice_working_fails_at_the_grace(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(drain_config, "IDLE_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    monkeypatch.setattr(drain_worker, "slices_working", lambda ctx, spec: False)
    monkeypatch.setattr(drain_worker, "open_pr", lambda ctx, branch: None)
    monkeypatch.setattr(
        drain_shell, "run_group", lambda *a, **k: (0, "")
    )  # the one resume prompt
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert "is idle with no PR" in str(caught.value)
