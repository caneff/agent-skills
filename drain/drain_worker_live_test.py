"""Tests for `drain`: the live jobs and shells that keep an idle worker working. The seam
and the sandbox: `drain/drain_sandbox.py`.
"""

import contextlib
import os
import pathlib
import shutil
import signal
import subprocess
import time

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_proc
import drain_shell
import drain_worker
import pytest
from drain_testlib import SHELL, SNAPSHOT, ResumeRig, session, wait_outcome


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
        assert drain_proc.live_shell(str(ws)) is True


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
        assert drain_proc.live_shell(str(asked)) is False, case


def test_a_young_subshell_does_not_keep_a_hung_shell_alive_2350(
    d, tmp_path, monkeypatch
):
    monkeypatch.setattr(drain_config, "BACKGROUND_SHELL_SECONDS", 1)
    ws = tmp_path / "ws"
    body = f"bash -c 'sleep 1.5; (touch READY; sleep 30; :); :' {SNAPSHOT} &"
    with session(tmp_path, ws, body):
        assert drain_proc.live_shell(str(ws)) is False


def test_an_idle_worker_beside_a_background_shell_is_not_resumed_until_it_ends_2350(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        drain_proc,
        "live_shell",
        lambda ws, own_cwd=False: 4242 if rig.clock.tick < 6 else None,
    )
    assert wait_outcome(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


def test_a_slice_idle_beside_its_background_shell_counts_as_working_2350(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(
        drain_worker,
        "subagent_trees",
        lambda ctx: ({2: ["/w/a2"], 3: ["/w/a3"]}, set(), None),
    )
    live = {"/w/a3": 4242}
    monkeypatch.setattr(
        drain_proc, "live_shell", lambda ws, own_cwd=False: live.get(ws)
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
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        drain_worker, "live_job", lambda ws: "sweep-1" if rig.clock.tick < 6 else None
    )
    assert wait_outcome(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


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


@contextlib.contextmanager
def agy_session(
    tmp_path, host_cwd, shell_cwd, own_sid=True, exec_bin=False, exec_a=False
):
    """Stand-in `agy` process in `host_cwd` with a direct child in `shell_cwd`."""
    host_cwd.mkdir(parents=True, exist_ok=True)
    shell_cwd.mkdir(parents=True, exist_ok=True)
    agy_exe = tmp_path / "agy"
    if not agy_exe.exists():
        agy_exe.symlink_to("/bin/bash")
    ready = tmp_path / "agy-ready"
    if ready.exists():
        ready.unlink()
    mark = f"echo $$ > {ready}.tmp && mv {ready}.tmp {ready}"
    child_cmd = f"{mark} && exec sleep 30" if exec_bin else f"{mark}; sleep 30; :"
    if own_sid:
        spawn = f"(cd {shell_cwd} && exec setsid bash -c '{child_cmd}') &\nwait\n"
    else:
        spawn = f"(cd {shell_cwd} && bash -c '{child_cmd}') &\nwait\n"
    script = tmp_path / "agy-host.sh"
    script.write_text(spawn)
    cmd = (
        ["bash", "-c", f'exec -a agy /bin/bash "{script}"']
        if exec_a
        else [str(agy_exe), str(script)]
    )
    proc = subprocess.Popen(cmd, cwd=host_cwd, start_new_session=True)
    child_pid = None
    try:
        for _ in range(500):
            if ready.exists():
                child_pid = int(ready.read_text().strip())
                break
            time.sleep(0.01)
        assert ready.exists(), "stand-in agy child never started"
        yield proc.pid
    finally:
        if own_sid and child_pid is not None:
            with contextlib.suppress(OSError):
                os.killpg(child_pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


@pytest.mark.parametrize(
    ("exec_bin", "exec_a"),
    [(False, False), (True, False), (False, True)],
    ids=["bash", "exec-optimized", "exec-a-argv0"],
)
def test_agy_command_shell_in_workspace_is_found_3018(d, tmp_path, exec_bin, exec_a):
    host = tmp_path / "host-repo"
    ws = tmp_path / "subagent-ws"
    with agy_session(
        tmp_path, host, ws, own_sid=True, exec_bin=exec_bin, exec_a=exec_a
    ):
        assert drain_proc.live_shell(str(ws), own_cwd=True) is True
        assert drain_proc.live_shell(str(ws)) is True


@pytest.mark.parametrize("case", ["same-sid", "other-workspace", "too-old"])
def test_agy_non_command_or_stale_or_other_workspace_child_is_not_found_3018(
    d, tmp_path, monkeypatch, case
):
    host = tmp_path / "host-repo"
    ws = tmp_path / "subagent-ws"
    if case == "too-old":
        monkeypatch.setattr(drain_config, "BACKGROUND_SHELL_SECONDS", -1)
    with agy_session(tmp_path, host, ws, own_sid=(case != "same-sid")):
        asked = tmp_path / "subagent-ws0" if case == "other-workspace" else ws
        asked.mkdir(exist_ok=True)
        assert drain_proc.live_shell(str(asked), own_cwd=True) is False, case


def test_host_status_treats_agy_command_shell_in_subagent_worktree_as_working_3018(
    d, ctx, tmp_path, monkeypatch
):
    import runfile

    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    ctx.root = os.path.realpath(root)
    ctx.backend = drain_config.AGY
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    ws = tmp_path / "worktrees" / "host-conv" / "subagent-Worker-1-self-a1"
    runfile.start("drain-1", root=str(cache), repo=ctx.root)
    runfile.clump(
        "drain-1",
        [1],
        str(ws),
        "conv-1",
        backend="agy",
        subagent_branch="subagent-Worker-1-self-a1",
        root=str(cache),
    )
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    with agy_session(tmp_path, root, ws, own_sid=True):
        assert drain_worker.host_status(ctx, "repo-host-agy", [1]) == "working"
    assert drain_worker.host_status(ctx, "repo-host-agy", [1]) == "idle"
