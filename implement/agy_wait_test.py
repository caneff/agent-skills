"""`implement/agy_wait.py`: CLI tests with stubbed `herdr`, `/proc`, `job-run`, `git`, and `gh`."""

import contextlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "agy_wait.py"
sys.path.insert(0, str(HERE))
import agy_wait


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
import json, os, sys, time
from datetime import UTC, datetime
from pathlib import Path

state_path = Path(os.environ["FAKE_WAIT_STATE"])
st = json.loads(state_path.read_text())
args = sys.argv[1:]
st["herdr_calls"].append(args)

if args[:2] == ["agent", "wait"]:
    if "--until" in args and "working" in args:
        idx = st["wait_working_calls"]
        st["wait_working_calls"] += 1
        seq = st.get("wait_working_seq")
        if seq:
            w = seq[min(idx, len(seq) - 1)]
        else:
            w = st.get("wait_working", {"rc": 1, "code": "timeout"})
        state_path.write_text(json.dumps(st))
        if w.get("ready_file"):
            Path(w["ready_file"]).write_text("ready\\n")
        if w.get("touch_file"):
            Path(w["touch_file"]).write_text("done\\n")
        if w.get("sleep"):
            time.sleep(w["sleep"])
        if w.get("rc", 0) == 0:
            status = w.get("status", "working")
            print(json.dumps({"id": "cli:agent:wait", "result": {"agent": {"agent_status": status}}}))
            sys.exit(0)
        print(json.dumps({
            "error": {"code": w.get("code", "timeout"), "message": w.get("message", "timed out")},
            "id": "cli:agent:wait",
        }))
        sys.exit(w.get("rc", 1))
    idx = st["wait_idx"]
    st["wait_idx"] += 1
    statuses = st["wait_statuses"]
    entry = statuses[min(idx, len(statuses) - 1)]
    state_path.write_text(json.dumps(st))
    if isinstance(entry, dict) and entry.get("sleep"):
        time.sleep(entry["sleep"])
    if isinstance(entry, dict) and "error" in entry:
        print(json.dumps({"error": entry["error"], "id": "cli:agent:wait"}))
        sys.exit(entry.get("rc", 1))
    status = entry["status"] if isinstance(entry, dict) else entry
    if isinstance(entry, dict) and entry.get("touch_file"):
        Path(entry["touch_file"]).write_text("done\\n")
    if isinstance(entry, dict) and entry.get("create_pr"):
        pr = dict(entry["create_pr"])
        pr.setdefault("createdAt", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        st["open_prs"].append(pr)
        state_path.write_text(json.dumps(st))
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
import json, os, sys, time
from pathlib import Path

state_path = Path(os.environ["FAKE_WAIT_STATE"])
st = json.loads(state_path.read_text())
args = sys.argv[1:]
st["job_run_calls"].append(args)
state_path.write_text(json.dumps(st))

if len(args) == 2 and args[0] == "--wait":
    job = args[1]
    action = st.get("job_wait_actions", {}).get(job, {})
    if action.get("sleep"):
        time.sleep(action["sleep"])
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
    if st.get("git_rc", 0) != 0:
        sys.stderr.write("git failed\\n")
        sys.exit(st["git_rc"])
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

def project(item):
    if "--json" not in args or not isinstance(item, dict):
        return item
    fields = args[args.index("--json") + 1].split(",")
    return {f: item[f] for f in fields if f in item}

if args[:2] == ["pr", "list"]:
    if st.get("gh_rc", 0) != 0:
        sys.stderr.write(st.get("gh_err", "gh failed\\n"))
        sys.exit(st["gh_rc"])
    print(json.dumps([project(pr) for pr in st.get("open_prs", [])]))
    sys.exit(0)

if args[:2] == ["pr", "view"]:
    if st.get("gh_rc", 0) != 0 or st.get("gh_view_rc", 0) != 0:
        sys.stderr.write(st.get("gh_err", "gh view failed\\n"))
        sys.exit(st.get("gh_view_rc") or st.get("gh_rc"))
    num = int(args[2])
    found = next(
        (pr for pr in st.get("open_prs", []) if isinstance(pr, dict) and pr.get("number") == num),
        None,
    )
    if found is None:
        sys.stderr.write(f"no pull requests found for #{num}\\n")
        sys.exit(1)
    print(json.dumps(project(found)))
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
        wait_working_seq=None,
        gh_rc=0,
        gh_view_rc=0,
        git_rc=0,
        origin_url="https://github.com/caneff/agent-skills.git",
        agent="agy-pane",
        worktree=ws,
        proc_root=proc_dir,
        call_timeout=None,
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
                    "wait_working_seq": wait_working_seq,
                    "gh_rc": gh_rc,
                    "gh_view_rc": gh_view_rc,
                    "git_rc": git_rc,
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
            AGY_WAIT_PROC_DIR=str(proc_root),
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
            timeout=call_timeout,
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


@pytest.mark.parametrize("status", ["done", "blocked"])
def test_exits_immediately_on_done_or_blocked_with_pane_tail(wait_env, status):
    r, st = wait_env["run"](
        wait_statuses=[status],
        pane_tail="line A\n\nline B\n",
    )
    assert r.returncode == 0, r.stderr
    assert f"state={status}" in r.stdout
    assert "line A" in r.stdout and "line B" in r.stdout
    wait_calls = [c for c in st["herdr_calls"] if c[:2] == ["agent", "wait"]]
    assert len(wait_calls) == 1
    assert wait_calls[0][:3] == ["agent", "wait", "agy-pane"]
    for wanted in ("idle", "done", "blocked"):
        assert wanted in wait_calls[0]


def test_exits_immediately_with_idle_when_no_branch_and_no_live_work(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=["idle"],
        pane_tail="Need a ruling on X?\n",
    )
    assert r.returncode == 0, r.stderr
    assert "state=idle " in r.stdout
    assert "idle_no_pr" not in r.stdout
    assert "Need a ruling on X?" in r.stdout


def test_idle_exits_on_done_file_newer_than_launch(wait_env):
    done_file = wait_env["tmp_path"] / "done.marker"
    r, _ = wait_env["run"](
        "--done-file",
        str(done_file),
        wait_statuses=[{"status": "idle", "touch_file": str(done_file)}],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_done_file" in r.stdout
    assert "idle_no_pr" not in r.stdout


def test_idle_ignores_stale_done_file_older_than_launch(wait_env):
    done_file = wait_env["tmp_path"] / "done.marker"
    done_file.write_text("old\n")
    old = done_file.stat().st_mtime - 60
    os.utime(done_file, (old, old))
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        "--done-file",
        str(done_file),
        wait_statuses=["idle"],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout


def iso_utc(offset_seconds=0):
    return (datetime.now(UTC) + timedelta(seconds=offset_seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def test_pr_is_fresh_launch_second_boundary():
    """P2/C1: 1s GitHub createdAt truncation accepts same-second PRs and rejects prior seconds."""
    # 2025-12-20T12:00:00.800Z -> launch second is 2025-12-20T12:00:00Z
    launch_sec = int(datetime(2025, 12, 20, 12, 0, 0, tzinfo=UTC).timestamp())
    launch_ns = launch_sec * 1_000_000_000 + 800_000_000
    assert agy_wait.pr_is_fresh("2025-12-20T12:00:00Z", launch_ns) is True
    assert agy_wait.pr_is_fresh("2025-12-20T12:00:01Z", launch_ns) is True
    assert agy_wait.pr_is_fresh("2025-12-20T11:59:59Z", launch_ns) is False


def test_idle_exits_on_open_pr_for_branch(wait_env):
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=[
            {
                "status": "idle",
                "create_pr": {
                    "number": 99,
                    "url": "https://github.com/caneff/agent-skills/pull/99",
                    "baseRefName": "main",
                },
            }
        ],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_pr" in r.stdout
    assert "99" in r.stdout
    assert "idle_no_pr" not in r.stdout
    assert any("--head" in c and "implement-42" in c for c in st["gh_calls"])
    assert any(c[:3] == ["pr", "view", "99"] for c in st["gh_calls"])


def test_idle_ignores_stale_pr_created_before_launch(wait_env):
    """#3141 D1: an open PR older than launch must not end the wait on idle or after a job."""
    stale_pr = {
        "number": 41,
        "url": "https://github.com/caneff/agent-skills/pull/41",
        "baseRefName": "main",
        "createdAt": iso_utc(-60),
    }
    r1, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[stale_pr],
    )
    assert r1.returncode == 0, r1.stderr
    assert "idle_no_pr" in r1.stdout
    assert "idle_pr" not in r1.stdout

    add_stub_proc(
        wait_env["proc_dir"],
        4005,
        comm="bash",
        cmdline=["bash", "/usr/local/bin/job-run", "--name", "fix-tests"],
        cwd=wait_env["ws"],
    )
    add_job_run(wait_env["jobs_dir"], "fix-tests", 4005)
    r2, st2 = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle", "done"],
        open_prs=[stale_pr],
        wait_working={"rc": 0, "status": "working"},
    )
    assert r2.returncode == 0, r2.stderr
    assert "state=done" in r2.stdout
    assert "idle_pr" not in r2.stdout
    assert st2["job_run_calls"] == [["--wait", "fix-tests"]]
    assert st2["wait_working_calls"] == 1


def test_idle_skips_stale_pr_and_returns_newer_pr(wait_env):
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[
            {
                "number": 41,
                "url": "https://github.com/caneff/agent-skills/pull/41",
                "baseRefName": "main",
                "createdAt": iso_utc(-60),
            },
            {
                "number": 43,
                "url": "https://github.com/caneff/agent-skills/pull/43",
                "baseRefName": "main",
                "createdAt": iso_utc(5),
            },
        ],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_pr" in r.stdout
    assert "pr=43" in r.stdout


@pytest.mark.parametrize(
    ("bad_created", "expected_msg"),
    [
        (None, "expected timestamp string, got NoneType"),
        (123, "expected timestamp string, got int: 123"),
        (True, "expected timestamp string, got bool: True"),
        ("", "empty timestamp"),
        ("not-a-date", "Invalid isoformat string"),
        ("2026-12-20T00:00:00", "timestamp missing timezone"),
    ],
)
def test_pr_missing_or_malformed_created_at_fails_closed(
    wait_env, bad_created, expected_msg
):
    pr = {
        "number": 99,
        "url": "https://github.com/caneff/agent-skills/pull/99",
        "baseRefName": "main",
    }
    if bad_created is not None:
        pr["createdAt"] = bad_created
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[pr],
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert expected_msg in r.stderr
    assert "idle_pr" not in r.stdout
    assert any(c[:3] == ["pr", "view", "99"] for c in st["gh_calls"])


@pytest.mark.parametrize(
    ("bad_pr", "expected_msg"),
    [
        ("not-an-object", "not an object"),
        ({"url": "u"}, "missing integer number"),
        ({"number": "99"}, "missing integer number"),
        ({"number": True}, "missing integer number"),
    ],
)
def test_malformed_open_pr_entry_fails_closed(wait_env, bad_pr, expected_msg):
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[bad_pr],
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert expected_msg in r.stderr
    assert "idle_pr" not in r.stdout
    assert not any(c[:2] == ["pr", "view"] for c in st["gh_calls"])


def test_pr_view_error_fails_closed(wait_env):
    r, st = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[
            {
                "number": 99,
                "url": "https://github.com/caneff/agent-skills/pull/99",
                "baseRefName": "main",
                "createdAt": iso_utc(5),
            }
        ],
        gh_view_rc=1,
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "gh view failed" in r.stderr
    assert "idle_pr" not in r.stdout
    assert any(c[:3] == ["pr", "view", "99"] for c in st["gh_calls"])


def test_idle_with_branch_and_no_open_pr_reports_idle_no_pr(wait_env):
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        open_prs=[],
    )
    assert r.returncode == 0, r.stderr
    assert "idle_no_pr" in r.stdout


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


@pytest.mark.parametrize("status", ["working", "done", "blocked"])
def test_idle_waits_for_agy_shell_via_herdr_status(wait_env, status):
    """C2: while shell is present, herdr wakes on working (loops), done, or blocked."""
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
        wait_working={"rc": 0, "status": status},
    )
    assert r.returncode == 0, r.stderr
    expected = "done" if status == "working" else status
    assert f"state={expected}" in r.stdout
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


@pytest.mark.parametrize("after_timeout", ["done", "blocked", "working"])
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
            wait_statuses=["idle", "done"],
            wait_working_seq=[
                {"rc": 1, "code": "timeout", "touch_file": str(done_file)},
                {"rc": 0, "status": after_timeout},
            ],
            call_timeout=3.0,
        )
    elapsed = time.monotonic() - t0
    assert r.returncode == 0, r.stderr
    expected = "done" if after_timeout == "working" else after_timeout
    assert f"state={expected}" in r.stdout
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
        [{"rc": 0, "status": "done"}],
        [{"rc": 1, "code": "timeout"}, {"rc": 0, "status": "done"}],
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
            == "done"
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


def test_herdr_error_exits_nonzero(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=[
            {"error": {"code": "agent_not_found", "message": "no such agent"}, "rc": 1}
        ],
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:") and "no such agent" in r.stderr
    assert "idle_no_pr" not in r.stdout


def test_missing_or_file_worktree_exits_nonzero(wait_env):
    """C3: nonexistent or non-directory --worktree fails closed even without --branch."""
    missing = wait_env["tmp_path"] / "does-not-exist"
    r1, _ = wait_env["run"](worktree=missing, wait_statuses=["idle"])
    assert r1.returncode == 1
    assert r1.stderr.startswith("agy-wait: error:")
    assert "idle" not in r1.stdout

    reg_file = wait_env["tmp_path"] / "not-a-dir"
    reg_file.write_text("x\n")
    r2, _ = wait_env["run"](worktree=reg_file, wait_statuses=["idle"])
    assert r2.returncode == 1
    assert r2.stderr.startswith("agy-wait: error:")
    assert "idle" not in r2.stdout


def test_unreadable_jobs_dir_exits_nonzero(wait_env):
    """C5: jobs_dir OSError (e.g. NotADirectoryError) must fail closed, not read as no job."""
    jobs_dir = wait_env["jobs_dir"]
    jobs_dir.rmdir()
    jobs_dir.write_text("not a dir\n")
    r, _ = wait_env["run"](wait_statuses=["idle"])
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "idle" not in r.stdout


@pytest.mark.parametrize(
    "kwargs",
    [
        {"git_rc": 1},
        {"origin_url": "https://example.com/o/r.git"},
    ],
)
def test_git_or_non_github_origin_fails_closed(wait_env, kwargs):
    """C5: git failure or non-GitHub origin with --branch must fail closed."""
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        **kwargs,
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "idle_no_pr" not in r.stdout


def test_gh_error_exits_nonzero_instead_of_idle_no_pr(wait_env):
    r, _ = wait_env["run"](
        "--branch",
        "implement-42",
        wait_statuses=["idle"],
        gh_rc=1,
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "idle_no_pr" not in r.stdout


def test_done_file_stat_oserror_fails_closed(wait_env):
    """C5: non-FileNotFoundError stat error (NotADirectoryError) must fail closed."""
    blocker = wait_env["tmp_path"] / "blocker"
    blocker.write_text("file\n")
    r, _ = wait_env["run"](
        "--done-file",
        str(blocker / "done"),
        wait_statuses=["idle"],
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "idle" not in r.stdout


def test_unreadable_proc_dir_exits_nonzero(wait_env):
    r, _ = wait_env["run"](
        wait_statuses=["idle"],
        proc_root=wait_env["tmp_path"] / "no-such-proc",
    )
    assert r.returncode == 1
    assert r.stderr.startswith("agy-wait: error:")
    assert "idle" not in r.stdout


@pytest.mark.parametrize("bad_timeout", ["-1", "nan", "inf", "-inf"])
def test_invalid_timeout_rejected_with_usage_error(wait_env, bad_timeout):
    r, _ = wait_env["run"]("--timeout", bad_timeout)
    assert r.returncode == 2


def test_empty_branch_rejected_with_usage_error(wait_env):
    r, _ = wait_env["run"]("--branch", "   ")
    assert r.returncode == 2
