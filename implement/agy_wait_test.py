"""`implement/agy_wait.py`: exit states, done-file, PR detection and fail-closed
CLI tests."""
# ruff: noqa: F811  (`wait_env` is a fixture imported from agy_wait_testlib)

import os
import sys
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_wait
from agy_wait_testlib import add_job_run, add_stub_proc, iso_utc, wait_env  # noqa: F401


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


@pytest.mark.parametrize(
    ("clock", "cap", "raised"),
    [
        ((0, 5), 1, agy_wait.TimeoutWaitError),  # failed after its own limit ran out
        ((0, 0.1), 1, agy_wait.WaitError),  # failed early: herdr itself broke
        ((0, 999), None, agy_wait.WaitError),  # no limit was set, so none ran out
    ],
)
def test_a_failed_herdr_wait_is_a_timeout_only_when_its_own_limit_ran_out(
    monkeypatch, clock, cap, raised
):
    ticks = iter(clock)
    monkeypatch.setattr(
        agy_wait, "time", types.SimpleNamespace(monotonic=lambda: next(ticks))
    )

    def failing(cmd, ok=None, timeout=None):
        raise agy_wait.shellcmd.CmdError("herdr: it failed")

    monkeypatch.setattr(agy_wait.shellcmd, "herdr", failing)
    with pytest.raises(agy_wait.WaitError) as caught:
        agy_wait.herdr_wait("agy-pane", ("done",), timeout_cap=cap)
    assert type(caught.value) is raised
