"""`implement/agy_wait.py`: waiting on live work (`job-run` jobs and `agy` command
shells) and `--timeout`."""
# ruff: noqa: F811  (`wait_env` is a fixture imported from agy_wait_testlib)

import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_wait
from agy_wait_testlib import add_job_run, add_stub_proc, iso_utc, wait_env  # noqa: F401


@contextlib.contextmanager
def stub_child_shell(
    proc_dir,
    ws,
    *,
    agy_pid=5000,
    comm="bash",
    cmdline=None,
    ready_file=None,
    done_file=None,
    sleep_seconds=60.0,
):
    """Spawn a real child OS process registered as an `agy` command shell in `proc_dir`.

    When `ready_file` is given, the child waits for `ready_file` to appear (instead of
    sleeping a fixed wall time), removes its stub `/proc/<pid>`, optionally creates
    `done_file`, and exits. Otherwise it sleeps `sleep_seconds` until terminated.
    """
    add_stub_proc(proc_dir, agy_pid, ppid=1, sid=1, comm="agy", cmdline=["agy"], cwd=ws)
    if ready_file is not None:
        lines = [
            "import os, pathlib, shutil, time",
            f"ready = pathlib.Path({str(ready_file)!r})",
            "deadline = time.monotonic() + 10",
            "while not ready.exists() and time.monotonic() < deadline:",
            "    time.sleep(0.01)",
            f"shutil.rmtree({str(proc_dir)!r} + '/' + str(os.getpid()), ignore_errors=True)",
        ]
        if done_file:
            lines.append(f"pathlib.Path({str(done_file)!r}).write_text('done\\n')")
        code = "\n".join(lines) + "\n"
    else:
        code = f"import time\ntime.sleep({sleep_seconds})\n"
    child = subprocess.Popen([sys.executable, "-c", code])
    add_stub_proc(
        proc_dir,
        child.pid,
        ppid=agy_pid,
        sid=child.pid,
        comm=comm,
        cmdline=cmdline or [comm],
        cwd=ws,
    )
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait()


@pytest.mark.parametrize("sub", ["", "nested/dir"])
def test_idle_waits_for_live_job_run_in_worktree_before_exiting(wait_env, sub):
    ws = wait_env["ws"]
    job_cwd = ws / sub if sub else ws
    job_cwd.mkdir(parents=True, exist_ok=True)
    add_stub_proc(
        wait_env["proc_dir"],
        4001,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "all-sh", "--", "bash"],
        cwd=job_cwd,
    )
    add_job_run(wait_env["jobs_dir"], "all-sh", 4001)
    done_file = wait_env["tmp_path"] / "done.marker"
    r, st = wait_env["run"](
        "--done-file",
        str(done_file),
        wait_statuses=["idle"],
        job_wait_actions={"all-sh": {"done_file": str(done_file)}},
    )
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["job_run_calls"] == [["--wait", "all-sh"]]


def test_idle_with_live_job_and_preexisting_pr_still_waits_for_job(wait_env):
    add_stub_proc(
        wait_env["proc_dir"],
        4002,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "fix-tests"],
        cwd=wait_env["ws"],
    )
    add_job_run(wait_env["jobs_dir"], "fix-tests", 4002)
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[
            {
                "number": 42,
                "url": "https://github.com/caneff/agent-skills/pull/42",
                "baseRefName": "main",
                "createdAt": iso_utc(5),
            }
        ],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_pr" in r.stdout
    assert st["job_run_calls"] == [["--wait", "fix-tests"]]


def test_job_exit_followed_by_agy_working_turn_does_not_wake_early(wait_env):
    """C1: after job-run exits, wait through the transition window for agy to enter working."""
    add_stub_proc(
        wait_env["proc_dir"],
        4004,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "tests"],
        cwd=wait_env["ws"],
    )
    add_job_run(wait_env["jobs_dir"], "tests", 4004)
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle", "done"],
        wait_working={"rc": 0, "status": "working"},
    )
    assert r.returncode == 0, r.stderr
    assert "state=done" in r.stdout
    assert "idle_no_pr" not in r.stdout
    assert st["wait_working_calls"] == 1


@pytest.mark.parametrize(
    "case",
    ["ended", "other-dir", "sibling-prefix", "not-job-run", "no-pid", "own-ancestor"],
)
def test_idle_ignores_non_live_or_unrelated_job_run(wait_env, case):
    ws = wait_env["ws"]
    other = wait_env["tmp_path"] / "other"
    sibling = wait_env["tmp_path"] / "worktree0"
    other.mkdir()
    sibling.mkdir()
    cwd = {"other-dir": other, "sibling-prefix": sibling}.get(case, ws)
    pid = os.getpid() if case == "own-ancestor" else 4003
    cmd = ["sleep", "30"] if case == "not-job-run" else ["bash", "/bin/job-run"]
    add_stub_proc(wait_env["proc_dir"], pid, comm="bash", cmdline=cmd, cwd=cwd)
    if case == "no-pid":
        (wait_env["jobs_dir"] / "j").mkdir()
    else:
        add_job_run(wait_env["jobs_dir"], "j", pid, ended=(case == "ended"))
    r, st = wait_env["run"]("--branch", "implement-42", wait_statuses=["idle"])
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout, case
    assert st["job_run_calls"] == [], case


def test_idle_waits_for_exec_optimized_agy_command_shell_exit(wait_env):
    """#3019 P2: direct child of agy with pid==sid and cwd in worktree (even comm=cargo) blocks early exit."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    done_file = wait_env["tmp_path"] / "done.marker"
    ready_file = wait_env["tmp_path"] / "herdr-started"
    with stub_child_shell(
        proc_dir,
        ws,
        comm="cargo",
        cmdline=["cargo", "test"],
        ready_file=ready_file,
        done_file=done_file,
    ):
        r, st = wait_env["run"](
            "--done-file",
            str(done_file),
            wait_statuses=["idle"],
            wait_working={
                "rc": 1,
                "code": "timeout",
                "ready_file": str(ready_file),
                "sleep": 5,
            },
        )
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["wait_working_calls"] == 1


@pytest.mark.parametrize("status", ["working", "blocked"])
def test_idle_waits_for_agy_shell_via_herdr_status(wait_env, status):
    """C2: while shell is present, herdr wakes on working (loops) or blocked."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    add_stub_proc(
        proc_dir, 5001, ppid=1, sid=1, comm="agy", cmdline=["/usr/bin/agy"], cwd=ws
    )
    add_stub_proc(
        proc_dir,
        999991,
        ppid=5001,
        sid=999991,
        comm="setsid",
        cmdline=["setsid", "-w", "bash"],
        cwd=ws,
    )
    r, st = wait_env["run"](
        wait_statuses=["idle", "blocked"],
        wait_working={"rc": 0, "status": status},
    )
    assert r.returncode == 0, r.stderr
    assert "state=blocked" in r.stdout
    assert st["wait_working_calls"] == 1


def test_wait_for_shell_fails_closed_on_non_timeout_herdr_error(wait_env):
    """C2: agent_not_found while shell_pid is alive must fail immediately, not wait for shell exit."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    t0 = time.monotonic()
    with stub_child_shell(proc_dir, ws, agy_pid=5012, sleep_seconds=60.0):
        r, _ = wait_env["run"](
            wait_statuses=["idle"],
            wait_working={
                "rc": 1,
                "code": "agent_not_found",
                "message": "pane closed",
            },
        )
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:") and "pane closed" in r.stderr
    assert elapsed < 2.0


def test_non_zero_timeout_herdr_until_working_does_not_spin_while_shell_alive(
    wait_env,
):
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    done_file = wait_env["tmp_path"] / "done.marker"
    ready_file = wait_env["tmp_path"] / "herdr-started"
    with stub_child_shell(
        proc_dir,
        ws,
        agy_pid=5011,
        ready_file=ready_file,
        done_file=done_file,
    ):
        r, st = wait_env["run"](
            "--done-file",
            str(done_file),
            wait_statuses=["idle"],
            wait_working={
                "rc": 1,
                "code": "timeout",
                "ready_file": str(ready_file),
            },
        )
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["wait_working_calls"] == 1


@pytest.mark.parametrize("after_timeout", ["blocked", "working"])
def test_unbounded_shell_wait_rearms_herdr_after_timeout(wait_env, after_timeout):
    """#3141 D2 / C2: with deadline=None, timeout backs off and re-arms inside wait_for_shell."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    done_file = wait_env["tmp_path"] / "done.marker"
    t0 = time.monotonic()
    with stub_child_shell(proc_dir, ws, agy_pid=5013, sleep_seconds=60.0):
        r, st = wait_env["run"](
            "--done-file",
            str(done_file),
            wait_statuses=["idle", "blocked"],
            wait_working_seq=[
                {"rc": 1, "code": "timeout", "touch_file": str(done_file)},
                {"rc": 0, "status": after_timeout},
            ],
            call_timeout=3.0,
        )
    elapsed = time.monotonic() - t0
    assert r.returncode == 0, r.stderr
    assert "state=blocked" in r.stdout
    assert "idle_done_file" not in r.stdout
    assert st["wait_working_calls"] == 2
    assert 0.4 <= elapsed < 2.5


def test_bounded_shell_wait_fails_on_early_herdr_timeout(wait_env):
    """C3: with deadline set, an early TimeoutWaitError from herdr must abort immediately."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    t0 = time.monotonic()
    with stub_child_shell(proc_dir, ws, agy_pid=5014, sleep_seconds=60.0):
        r, st = wait_env["run"](
            "--timeout",
            "5.0",
            wait_statuses=["idle"],
            wait_working={"rc": 1, "code": "timeout"},
            call_timeout=3.0,
        )
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert "state=timeout" in r.stdout
    assert st["wait_working_calls"] == 1
    assert elapsed < 2.0


@pytest.mark.parametrize(
    "seq",
    [
        [{"rc": 0, "status": "blocked"}],
        [{"rc": 1, "code": "timeout"}, {"rc": 0, "status": "blocked"}],
    ],
)
def test_wait_for_shell_pidfd_open_fallback_reaps_herdr(tmp_path, monkeypatch, seq):
    """C4: os.pidfd_open(proc.pid) OSError fallback still reaps herdr and re-arms on timeout."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls_file = tmp_path / "calls.txt"
    herdr = bindir / "herdr"
    herdr.write_text(
        f"""#!/usr/bin/env python3
import json, pathlib, sys
seq = {json.dumps(seq)}
p = pathlib.Path({str(calls_file)!r})
idx = len(p.read_text().splitlines()) if p.exists() else 0
p.write_text((p.read_text() if p.exists() else "") + "call\\n")
w = seq[min(idx, len(seq) - 1)]
if w["rc"] == 0:
    print(json.dumps({{"result": {{"agent": {{"agent_status": w["status"]}}}}}}))
    sys.exit(0)
print(json.dumps({{"error": {{"code": w["code"], "message": "timed out"}}}}))
sys.exit(w["rc"])
"""
    )
    herdr.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setattr(agy_wait, "REARM_BACKOFF_SECONDS", 0.05)

    real_pidfd_open = os.pidfd_open
    shell = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:

        def fake_pidfd_open(pid):
            if pid == shell.pid:
                return real_pidfd_open(pid)
            raise OSError("simulated pidfd_open failure")

        monkeypatch.setattr(agy_wait.os, "pidfd_open", fake_pidfd_open)
        assert (
            agy_wait.wait_for_shell(
                "agy-pane", shell.pid, tmp_path / "proc", deadline=None
            )
            == "blocked"
        )
        assert len(calls_file.read_text().splitlines()) == len(seq)
    finally:
        shell.terminate()
        shell.wait()


@pytest.mark.parametrize(
    "case",
    [
        "shared-sid-mcp",
        "non-agy-parent",
        "other-dir",
        "sibling-prefix",
        "zombie",
        "own-ancestor",
    ],
)
def test_idle_ignores_non_command_children_and_other_dirs(wait_env, case):
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    other = wait_env["tmp_path"] / "other"
    sibling = wait_env["tmp_path"] / "worktree0"
    other.mkdir()
    sibling.mkdir()

    parent_comm = "bash" if case == "non-agy-parent" else "agy"
    add_stub_proc(
        proc_dir,
        5002,
        ppid=4999,
        sid=4999,
        comm=parent_comm,
        cmdline=[parent_comm],
        cwd=ws,
    )

    pid = os.getpid() if case == "own-ancestor" else 5003
    sid = 4999 if case == "shared-sid-mcp" else pid
    cwd = {"other-dir": other, "sibling-prefix": sibling}.get(case, ws)
    add_stub_proc(
        proc_dir,
        pid,
        ppid=5002,
        sid=sid,
        comm="python3",
        cmdline=["python3", "mcp.py"],
        cwd=cwd,
    )
    if case == "zombie":
        (proc_dir / str(pid) / "stat").write_text(
            f"{pid} (python3) Z 5002 {sid} {sid} 0 -1\n"
        )

    r, st = wait_env["run"]("--branch", "implement-42", wait_statuses=["idle"])
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout, case
    assert st["wait_working_calls"] == 0, case


def test_timeout_during_shell_wait_aborts_promptly_and_forwards_timeout(wait_env):
    """C4: wait_for_shell enforces deadline directly even when shell sleeps 60s."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    t0 = time.monotonic()
    with stub_child_shell(proc_dir, ws, agy_pid=5010, sleep_seconds=60.0):
        r, st = wait_env["run"](
            "--timeout",
            "0.15",
            wait_statuses=["idle"],
            wait_working={"rc": 1, "code": "timeout", "sleep": 60},
        )
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert "state=timeout" in r.stdout
    assert elapsed < 2.0
    assert any(
        "--until" in c and "working" in c and "--timeout" in c
        for c in st["herdr_calls"]
    )


def test_timeout_during_job_wait_aborts_promptly(wait_env):
    """C4: wait_for_job enforces deadline when job-run --wait hangs."""
    add_stub_proc(
        wait_env["proc_dir"],
        4010,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "slow-job"],
        cwd=wait_env["ws"],
    )
    add_job_run(wait_env["jobs_dir"], "slow-job", 4010)
    t0 = time.monotonic()
    r, _ = wait_env["run"](
        "--timeout",
        "0.15",
        wait_statuses=["idle"],
        job_wait_actions={"slow-job": {"sleep": 60}},
    )
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert "state=timeout" in r.stdout
    assert elapsed < 2.0


def test_timeout_during_herdr_wait_forwards_timeout_and_aborts_promptly(wait_env):
    """C4: herdr_wait forwards --timeout and aborts promptly if herdr hangs."""
    t0 = time.monotonic()
    r, st = wait_env["run"](
        "--timeout",
        "0.1",
        wait_statuses=[{"status": "done", "sleep": 10}],
    )
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert "state=timeout" in r.stdout
    assert elapsed < 7.0
    wait_calls = [c for c in st["herdr_calls"] if c[:2] == ["agent", "wait"]]
    assert len(wait_calls) == 1
    assert "--timeout" in wait_calls[0]


def test_done_with_live_job_in_worktree_waits_for_the_job_before_exiting(wait_env):
    """#3184: herdr answers `done` for an unwatched pane whose background job still runs."""
    add_stub_proc(
        wait_env["proc_dir"],
        4010,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "all-sh"],
        cwd=wait_env["ws"],
    )
    add_job_run(wait_env["jobs_dir"], "all-sh", 4010)
    t0 = time.monotonic()
    r, st = wait_env["run"](
        wait_statuses=["done"],
        job_wait_actions={"all-sh": {"sleep": 0.5}},
    )
    assert r.returncode == 0, r.stderr
    assert time.monotonic() - t0 >= 0.5
    assert st["job_run_calls"] == [["--wait", "all-sh"]]
    assert "state=done" in r.stdout


def test_done_with_live_agy_shell_waits_for_shell_exit_without_spinning(wait_env):
    """#3184: a `done` pane with a live command shell waits for the shell, not for herdr."""
    ws = wait_env["ws"]
    ready_file = wait_env["tmp_path"] / "herdr-started"
    with stub_child_shell(
        wait_env["proc_dir"], ws, agy_pid=5020, ready_file=ready_file
    ):
        r, st = wait_env["run"](
            wait_statuses=["done"],
            wait_working={
                "rc": 1,
                "code": "timeout",
                "ready_file": str(ready_file),
                "sleep": 5,
            },
            call_timeout=10.0,
        )
    assert r.returncode == 0, r.stderr
    assert "state=done" in r.stdout
    shell_wait = next(c for c in st["herdr_calls"] if "working" in c)
    assert "done" not in shell_wait


def test_done_after_transition_wait_still_waits_for_live_job(
    tmp_path, monkeypatch, capsys
):
    """#3184: the transition wait's `done` is checked for live work like the first wait's."""
    jobs = iter(["first", None, "second", None])
    waited = []
    monkeypatch.setattr(agy_wait, "live_job", lambda *a, **k: next(jobs))
    monkeypatch.setattr(agy_wait, "live_agy_shell", lambda *a, **k: None)
    monkeypatch.setattr(
        agy_wait, "wait_for_job", lambda j, deadline=None: waited.append(j)
    )
    monkeypatch.setattr(agy_wait, "herdr_wait", lambda *a, **k: "idle")
    transitions = iter(["done", "idle"])
    monkeypatch.setattr(agy_wait, "await_transition", lambda *a, **k: next(transitions))
    monkeypatch.setattr(agy_wait, "read_pane_tail", lambda agent: ["tail"])
    args = agy_wait.parse_args(["agy-pane", "--worktree", str(tmp_path)])
    assert agy_wait.run_wait(args) == 0
    assert waited == ["first", "second"]
    assert "state=done" in capsys.readouterr().out


def test_wait_for_shell_without_pidfd_notices_shell_exit_when_pane_stays_done(
    tmp_path, monkeypatch
):
    """#3184 C1: no pidfd and a pane that never turns working must not hang."""
    proc_dir = tmp_path / "proc"
    (proc_dir / "777").mkdir(parents=True)
    calls = []

    def fake_herdr_wait(agent, until, deadline=None, timeout_cap=None):
        calls.append(timeout_cap)
        if len(calls) == 2:
            (proc_dir / "777").rmdir()
        raise agy_wait.TimeoutWaitError("timed out")

    monkeypatch.setattr(agy_wait, "herdr_wait", fake_herdr_wait)
    monkeypatch.setattr(
        agy_wait.os, "pidfd_open", lambda pid: (_ for _ in ()).throw(OSError("x"))
    )
    assert agy_wait.wait_for_shell("agy-pane", 777, proc_dir, deadline=None) is None
    assert calls == [agy_wait.TRANSITION_SECONDS] * 2
