"""Stubbed `herdr`, `/proc`, `job-run`, `git` and `gh` the `agy_wait*_test.py` suites share."""
# test-only: the agy_wait suites'

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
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


def iso_utc(offset_seconds=0):
    return (datetime.now(UTC) + timedelta(seconds=offset_seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
