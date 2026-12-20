"""`common/job_runs.live_agy_shell`: the one scan behind `drain` and `implement/agy_wait.py`."""

import os
from pathlib import Path

import job_runs


def _proc(proc_dir, pid, ppid, sid, comm, cwd, start=1):
    d = proc_dir / str(pid)
    d.mkdir()
    (d / "comm").write_text(comm + "\n")
    (d / "cmdline").write_bytes(comm.encode() + b"\0")
    fields = ["S", str(ppid), str(pid), str(sid)] + ["0"] * 15 + [str(start)]
    (d / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
    (d / "cwd").symlink_to(cwd)


def test_an_age_limit_ignores_an_old_shell_and_no_limit_keeps_it(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    proc = tmp_path / "proc"
    proc.mkdir()
    _proc(proc, 100, 1, 1, "agy", ws)
    _proc(proc, 200, 100, 200, "cargo", ws)  # started at boot: as old as the machine
    assert job_runs.live_agy_shell(ws, proc) == 200
    assert job_runs.live_agy_shell(ws, proc, max_age_seconds=-1) is None
    assert job_runs.live_agy_shell(ws, proc, max_age_seconds=10**9) == 200
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    young = int(uptime * os.sysconf("SC_CLK_TCK"))
    (proc / "200" / "stat").write_text(
        "200 (cargo) S 100 200 200 " + " ".join(["0"] * 15) + f" {young}\n"
    )
    assert job_runs.live_agy_shell(ws, proc, max_age_seconds=600) == 200
    (proc / "200" / "stat").write_text(
        "200 (cargo) S 100 200 200 " + " ".join(["0"] * 15) + " 1\n"
    )
    assert job_runs.live_agy_shell(ws, proc, max_age_seconds=600) is None
    assert job_runs.live_agy_shell(ws, proc, exclude_pids=[200]) is None
    assert job_runs.live_agy_shell(tmp_path / "elsewhere", proc) is None
