"""`implement/agy_wait.py`: CLI tests with stubbed `herdr`, `/proc`, `job-run`, `git`, and `gh`."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "agy_wait.py"


@pytest.fixture
def wait_env(tmp_path):
    """Isolated environment with stub `herdr`, `job-run`, `git`, `gh`, `/proc`, and jobs dir."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    proc_dir = tmp_path / "proc"
    proc_dir.mkdir()
    home = tmp_path / "home"
    jobs_dir = home / ".cache" / "agent-jobs"
    jobs_dir.mkdir(parents=True)
    ws = tmp_path / "worktree"
    ws.mkdir()
    state_file = tmp_path / "state.json"

    herdr = bindir / "herdr"
    herdr.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

state_path = Path(os.environ["FAKE_WAIT_STATE"])
st = json.loads(state_path.read_text())
args = sys.argv[1:]
st["herdr_calls"].append(args)

if args[:2] == ["agent", "wait"]:
    if "--until" in args and "working" in args:
        st["wait_working_calls"] += 1
        state_path.write_text(json.dumps(st))
        w = st.get("wait_working", {"rc": 1, "code": "timeout"})
        if w.get("sleep"):
            import time
            time.sleep(w["sleep"])
        if w.get("rc", 0) == 0:
            print(json.dumps({"id": "cli:agent:wait", "result": {"agent": {"agent_status": "working"}}}))
            sys.exit(0)
        print(json.dumps({"error": {"code": w.get("code", "timeout"), "message": "timed out"}, "id": "cli:agent:wait"}))
        sys.exit(w.get("rc", 1))
    idx = st["wait_idx"]
    st["wait_idx"] += 1
    statuses = st["wait_statuses"]
    entry = statuses[min(idx, len(statuses) - 1)]
    state_path.write_text(json.dumps(st))
    if isinstance(entry, dict) and "error" in entry:
        print(json.dumps({"error": entry["error"], "id": "cli:agent:wait"}))
        sys.exit(entry.get("rc", 1))
    status = entry["status"] if isinstance(entry, dict) else entry
    if isinstance(entry, dict) and entry.get("touch_file"):
        Path(entry["touch_file"]).write_text("done\\n")
    print(json.dumps({"id": "cli:agent:wait", "result": {"agent": {"agent_status": status}}}))
    sys.exit(0)

if args[:2] == ["agent", "read"]:
    state_path.write_text(json.dumps(st))
    if st.get("read_rc", 0) != 0:
        sys.stderr.write(st.get("read_err", "read failed\\n"))
        sys.exit(st["read_rc"])
    sys.stdout.write(st.get("pane_tail", ""))
    sys.exit(0)

sys.stderr.write(f"unexpected herdr args: {args}\\n")
sys.exit(2)
"""
    )
    herdr.chmod(0o755)

    job_run = bindir / "job-run"
    job_run.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

state_path = Path(os.environ["FAKE_WAIT_STATE"])
st = json.loads(state_path.read_text())
args = sys.argv[1:]
st["job_run_calls"].append(args)
state_path.write_text(json.dumps(st))

if len(args) == 2 and args[0] == "--wait":
    job = args[1]
    action = st.get("job_wait_actions", {}).get(job, {})
    if action.get("done_file"):
        Path(action["done_file"]).write_text("done\\n")
    if action.get("open_pr"):
        st["open_prs"] = action["open_pr"]
        state_path.write_text(json.dumps(st))
    jobs_dir = Path(os.environ["HOME"]) / ".cache" / "agent-jobs"
    run_dir = jobs_dir / job
    if action.get("mark_exit", True) and run_dir.is_dir():
        (run_dir / "exit").write_text(f"rc={action.get('rc', 0)}\\ncause=exit\\nended=2026-12-18T00:00:00Z\\n")
    print(f"finished {job} rc={action.get('rc', 0)} cause=exit")
    sys.exit(action.get("wait_rc", 0))

sys.stderr.write(f"unexpected job-run args: {args}\\n")
sys.exit(2)
"""
    )
    job_run.chmod(0o755)

    git = bindir / "git"
    git.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

st = json.loads(Path(os.environ["FAKE_WAIT_STATE"]).read_text())
args = sys.argv[1:]
if "get-url" in args and "origin" in args:
    print(st.get("origin_url", "https://github.com/caneff/agent-skills.git"))
    sys.exit(0)
sys.stderr.write(f"unexpected git args: {args}\\n")
sys.exit(1)
"""
    )
    git.chmod(0o755)

    gh = bindir / "gh"
    gh.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

state_path = Path(os.environ["FAKE_WAIT_STATE"])
st = json.loads(state_path.read_text())
args = sys.argv[1:]
st["gh_calls"].append(args)
state_path.write_text(json.dumps(st))

if args[:2] == ["pr", "list"]:
    if st.get("gh_rc", 0) != 0:
        sys.stderr.write(st.get("gh_err", "gh failed\\n"))
        sys.exit(st["gh_rc"])
    print(json.dumps(st.get("open_prs", [])))
    sys.exit(0)

sys.stderr.write(f"unexpected gh args: {args}\\n")
sys.exit(2)
"""
    )
    gh.chmod(0o755)

    def run(
        *cli_args,
        wait_statuses=("done",),
        pane_tail="last line 1\nlast line 2\n",
        open_prs=(),
        job_wait_actions=None,
        wait_working=None,
        gh_rc=0,
        origin_url="https://github.com/caneff/agent-skills.git",
        agent="agy-pane",
        worktree=ws,
    ):
        state_file.write_text(
            json.dumps(
                {
                    "wait_idx": 0,
                    "wait_statuses": list(wait_statuses),
                    "pane_tail": pane_tail,
                    "open_prs": list(open_prs),
                    "job_wait_actions": job_wait_actions or {},
                    "wait_working": wait_working or {"rc": 1, "code": "timeout"},
                    "gh_rc": gh_rc,
                    "origin_url": origin_url,
                    "herdr_calls": [],
                    "job_run_calls": [],
                    "gh_calls": [],
                    "wait_working_calls": 0,
                }
            )
        )
        env = dict(
            os.environ,
            HOME=str(home),
            PATH=f"{bindir}:{os.environ['PATH']}",
            FAKE_WAIT_STATE=str(state_file),
            AGY_WAIT_PROC_DIR=str(proc_dir),
        )
        r = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                agent,
                "--worktree",
                str(worktree),
                *cli_args,
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        return r, json.loads(state_file.read_text())

    return {
        "run": run,
        "proc_dir": proc_dir,
        "jobs_dir": jobs_dir,
        "ws": ws,
        "tmp_path": tmp_path,
    }


def add_stub_proc(
    proc_dir, pid, *, ppid=1, sid=None, comm="bash", cmdline=None, cwd="/"
):
    """Create a minimal `/proc/<pid>` entry in `proc_dir`."""
    if sid is None:
        sid = pid
    p = proc_dir / str(pid)
    p.mkdir(parents=True, exist_ok=True)
    # fields: pid (comm) state ppid pgrp sid ...
    (p / "stat").write_text(
        f"{pid} ({comm}) S {ppid} {sid} {sid} 0 -1 0 0 0 0 0 0 0 0 20 0 1 0 100 0 0 0\n"
    )
    (p / "comm").write_text(f"{comm}\n")
    args = cmdline if cmdline is not None else [comm]
    (p / "cmdline").write_bytes(b"\0".join(a.encode() for a in args) + b"\0")
    cwd_link = p / "cwd"
    if cwd_link.exists() or cwd_link.is_symlink():
        cwd_link.unlink()
    cwd_link.symlink_to(cwd)


def add_job_run(jobs_dir, name, pid, ended=False):
    run = jobs_dir / name
    run.mkdir(parents=True, exist_ok=True)
    (run / "pid").write_text(f"{pid}\n")
    if ended:
        (run / "exit").write_text("rc=0\ncause=exit\nended=2026-12-18T00:00:00Z\n")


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
        wait_statuses=["idle", "idle"],
        job_wait_actions={"all-sh": {"done_file": str(done_file)}},
    )
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["job_run_calls"] == [["--wait", "all-sh"]]
    wait_calls = [c for c in st["herdr_calls"] if c[:2] == ["agent", "wait"]]
    assert len(wait_calls) == 2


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
        wait_statuses=["idle", "idle"],
        open_prs=[
            {
                "number": 42,
                "url": "https://github.com/caneff/agent-skills/pull/42",
                "baseRefName": "main",
            }
        ],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_pr" in r.stdout
    assert st["job_run_calls"] == [["--wait", "fix-tests"]]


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
    r, st = wait_env["run"](wait_statuses=["idle"])
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout, case
    assert st["job_run_calls"] == [], case


def test_idle_waits_for_exec_optimized_agy_command_shell_exit(wait_env):
    """#3019 P2: direct child of agy with pid==sid and cwd in worktree (even comm=cargo) blocks early exit."""
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    done_file = wait_env["tmp_path"] / "done.marker"
    add_stub_proc(proc_dir, 5000, ppid=1, sid=1, comm="agy", cmdline=["agy"], cwd=ws)

    # Real short-lived child process that removes its stub /proc/<pid> and creates done_file on exit.
    child_code = (
        "import pathlib, shutil, time; "
        "time.sleep(0.2); "
        f"shutil.rmtree({str(proc_dir)!r} + '/' + str(__import__('os').getpid()), ignore_errors=True); "
        f"pathlib.Path({str(done_file)!r}).write_text('done\\n')"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code])
    try:
        add_stub_proc(
            proc_dir,
            child.pid,
            ppid=5000,
            sid=child.pid,
            comm="cargo",
            cmdline=["cargo", "test"],
            cwd=ws,
        )
        r, st = wait_env["run"](
            "--done-file",
            str(done_file),
            wait_statuses=["idle", "idle"],
            wait_working={"rc": 1, "code": "timeout", "sleep": 5},
        )
    finally:
        child.wait()
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["wait_working_calls"] == 1


def test_idle_waits_for_agy_shell_via_herdr_until_working(wait_env):
    """When herdr reports working while an unwrapped shell is present, loop back to herdr wait."""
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
        wait_statuses=["idle", "done"],
        wait_working={"rc": 0},
    )
    assert r.returncode == 0, r.stderr
    assert "state=done" in r.stdout
    assert st["wait_working_calls"] == 1
    wait_calls = [c for c in st["herdr_calls"] if c[:2] == ["agent", "wait"]]
    assert len(wait_calls) == 3  # idle, working, done


@pytest.mark.parametrize(
    "case",
    ["shared-sid-mcp", "non-agy-parent", "other-dir", "sibling-prefix", "zombie"],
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

    sid = 4999 if case == "shared-sid-mcp" else 5003
    cwd = {"other-dir": other, "sibling-prefix": sibling}.get(case, ws)
    add_stub_proc(
        proc_dir,
        5003,
        ppid=5002,
        sid=sid,
        comm="python3",
        cmdline=["python3", "mcp.py"],
        cwd=cwd,
    )
    if case == "zombie":
        (proc_dir / "5003" / "stat").write_text(
            "5003 (python3) Z 5002 5003 5003 0 -1\n"
        )

    r, st = wait_env["run"](wait_statuses=["idle"])
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout, case
    assert st["wait_working_calls"] == 0, case


def test_timeout_during_shell_wait_exits_nonzero_with_timeout(wait_env):
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    add_stub_proc(proc_dir, 5010, ppid=1, sid=1, comm="agy", cmdline=["agy"], cwd=ws)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        add_stub_proc(
            proc_dir,
            child.pid,
            ppid=5010,
            sid=child.pid,
            comm="bash",
            cmdline=["bash"],
            cwd=ws,
        )
        r, _ = wait_env["run"](
            "--timeout",
            "0.15",
            wait_statuses=["idle"],
            wait_working={"rc": 1, "code": "timeout", "sleep": 5},
        )
    finally:
        child.terminate()
        child.wait()
    assert r.returncode == 1
    assert "state=timeout" in r.stdout


def test_non_zero_herdr_until_working_does_not_spin_while_shell_alive(wait_env):
    ws = wait_env["ws"]
    proc_dir = wait_env["proc_dir"]
    done_file = wait_env["tmp_path"] / "done.marker"
    add_stub_proc(proc_dir, 5011, ppid=1, sid=1, comm="agy", cmdline=["agy"], cwd=ws)
    child_code = (
        "import pathlib, shutil, time; "
        "time.sleep(0.25); "
        f"shutil.rmtree({str(proc_dir)!r} + '/' + str(__import__('os').getpid()), ignore_errors=True); "
        f"pathlib.Path({str(done_file)!r}).write_text('done\\n')"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code])
    try:
        add_stub_proc(
            proc_dir,
            child.pid,
            ppid=5011,
            sid=child.pid,
            comm="bash",
            cmdline=["bash"],
            cwd=ws,
        )
        r, st = wait_env["run"](
            "--done-file",
            str(done_file),
            wait_statuses=["idle", "idle"],
            wait_working={"rc": 1, "code": "timeout", "sleep": 0},
        )
    finally:
        child.wait()
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert st["wait_working_calls"] == 1


def test_herdr_error_exits_nonzero(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=[
            {"error": {"code": "agent_not_found", "message": "no such agent"}, "rc": 1}
        ],
    )
    assert r.returncode == 1
    assert "no such agent" in r.stderr
    assert "idle_no_pr" not in r.stdout


def test_gh_error_exits_nonzero_instead_of_idle_no_pr(wait_env):
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        gh_rc=1,
    )
    assert r.returncode == 1
    assert "idle_no_pr" not in r.stdout


def test_unreadable_proc_dir_exits_nonzero(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=["idle"],
        agent="agy-pane",
    )
    assert r.returncode == 0  # baseline check
    missing_proc = wait_env["tmp_path"] / "no-such-proc"
    env_proc = str(missing_proc)
    state_path = wait_env["tmp_path"] / "state.json"
    st_data = json.loads(state_path.read_text())
    st_data["wait_idx"] = 0
    st_data["herdr_calls"] = []
    state_path.write_text(json.dumps(st_data))
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "agy-pane", "--worktree", str(wait_env["ws"])],
        capture_output=True,
        text=True,
        env=dict(
            os.environ,
            HOME=str(wait_env["tmp_path"] / "home"),
            PATH=f"{wait_env['tmp_path'] / 'bin'}:{os.environ['PATH']}",
            FAKE_WAIT_STATE=str(state_path),
            AGY_WAIT_PROC_DIR=env_proc,
        ),
    )
    assert res.returncode == 1
    assert "idle_no_pr" not in res.stdout


@pytest.mark.parametrize("status", ["done", "blocked"])
def test_exits_immediately_on_done_or_blocked_with_pane_tail(wait_env, status):
    r, st = wait_env["run"](
        wait_statuses=[status],
        pane_tail="line A\n\nline B\n",
    )
    assert r.returncode == 0, r.stderr
    assert status in r.stdout
    assert "line A" in r.stdout and "line B" in r.stdout
    wait_calls = [c for c in st["herdr_calls"] if c[:2] == ["agent", "wait"]]
    assert len(wait_calls) == 1
    assert wait_calls[0][:3] == ["agent", "wait", "agy-pane"]
    for wanted in ("idle", "done", "blocked"):
        assert wanted in wait_calls[0]


def test_exits_immediately_with_idle_no_pr_when_no_live_work(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=["idle"],
        pane_tail="Need a ruling on X?\n",
    )
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout
    assert "Need a ruling on X?" in r.stdout


def test_idle_exits_on_done_file_newer_than_launch(wait_env):
    done_file = wait_env["tmp_path"] / "done.marker"
    r, _ = wait_env["run"](
        "--done-file",
        str(done_file),
        wait_statuses=[{"status": "idle", "touch_file": str(done_file)}],
    )
    assert r.returncode == 0, r.stderr
    assert "done_file" in r.stdout
    assert "idle_no_pr" not in r.stdout


def test_idle_ignores_stale_done_file_older_than_launch(wait_env):
    done_file = wait_env["tmp_path"] / "done.marker"
    done_file.write_text("old\n")
    old = done_file.stat().st_mtime - 60
    os.utime(done_file, (old, old))
    r, _ = wait_env["run"](
        "--done-file",
        str(done_file),
        wait_statuses=["idle"],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout


def test_idle_exits_on_open_pr_for_branch(wait_env):
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[
            {
                "number": 99,
                "url": "https://github.com/caneff/agent-skills/pull/99",
                "baseRefName": "main",
            }
        ],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_pr" in r.stdout
    assert "99" in r.stdout
    assert "idle_no_pr" not in r.stdout
    assert any("--head" in c and "implement-42" in c for c in st["gh_calls"])


def test_idle_with_branch_and_no_open_pr_reports_idle_no_pr(wait_env):
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout
