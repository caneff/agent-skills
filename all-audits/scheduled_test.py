"""`scheduled.py` as a process: the fake `gh` and `claude` of
driver_testlib.py, a fixture `plan.ts` standing in for the research-queue
drainer's rule."""

import fcntl
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from driver_testlib import _multi_fixture

SCRIPT = str(Path(__file__).absolute().parent / "scheduled.py")

# Open while weeklyUsage is under the threshold, like the real rule's shape.
PLAN_TS = """
export const MAX_SNAPSHOT_AGE_HOURS: number = 48;
export const DEFAULT_THRESHOLDS = { weeklyTolerance: 95 };
export function plan(usage: any, queue: string, t: typeof DEFAULT_THRESHOLDS) {
  const over = usage.weeklyUsage >= t.weeklyTolerance;
  return { jobsToRun: over ? [] : ["job"], stopReason: over ? "over_weekly_tolerance" : "queue_drained" };
}
"""


def _snapshot(weekly=10, age_hours=0):
    now = datetime.now(UTC)
    return json.dumps(
        {
            "capturedAt": (now - timedelta(hours=age_hours)).isoformat(),
            "sessionUsage": 5,
            "weeklyUsage": weekly,
            "weeklyResetAt": (now + timedelta(hours=2)).isoformat(),
        }
    )


def _fixture(tmp_path, names=("alpha",), audits=("dead-code",)):
    tmp = str(tmp_path)
    repos, env = _multi_fixture(tmp, list(names))
    queue = tmp_path / "queue"
    queue.mkdir()
    (queue / "plan.ts").write_text(PLAN_TS)
    config = tmp_path / "scheduled.json"
    config.write_text(
        json.dumps({"repos": [{"path": r, "audits": list(audits)} for r in repos]})
    )
    findings = tmp_path / "findings.jsonl"
    findings.write_text(
        json.dumps({"file": "a.py", "line": 1, "summary": "unused helper"}) + "\n"
    )
    env.update(
        SCHEDULED_AUDIT_CONFIG=str(config),
        SCHEDULED_AUDIT_QUEUE=str(queue),
        FAKE_GH_USAGE=_snapshot(),
        FAKE_CLAUDE_FINDINGS_FILE=str(findings),
    )
    return env


def _run(env, **extra):
    return subprocess.run(
        [sys.executable, SCRIPT],
        capture_output=True,
        text=True,
        env={**env, **extra},
    )


def _calls(env, verb):
    log = Path(env["FAKE_GH_LOG"])
    lines = log.read_text().splitlines() if log.is_file() else []
    return [c for c in (l.split("\t", 1)[1] for l in lines) if c.startswith(verb)]


def _starts(env):
    log = Path(env["FAKE_CLAUDE_STARTS"])
    return [l.split()[0] for l in log.read_text().splitlines()] if log.is_file() else []


def test_open_gate_runs_one_audit_and_files_one_needs_triage_record(tmp_path):
    env = _fixture(tmp_path, names=("alpha", "beta"))
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _starts(env) == ["/dead-code"], r.stdout
    creates = _calls(env, "issue create")
    assert len(creates) == 1, creates
    assert "--repo caneff/alpha" in creates[0] and "--label needs-triage" in creates[0]


def test_the_timer_runs_claude_with_no_claude_code_marker_in_its_env(tmp_path):
    """#2932: a systemd run has no `CLAUDECODE`, so `scheduled.py` names its
    backend instead of taking the caller's default."""
    env = _fixture(tmp_path)
    r = _run(env, CLAUDECODE="")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _starts(env) == ["/dead-code"], r.stdout


@pytest.mark.parametrize(
    "usage, reason",
    [
        (_snapshot(weekly=99), "over_weekly_tolerance"),
    ],
)
def test_closed_gate_starts_no_audit(tmp_path, usage, reason):
    env = _fixture(tmp_path)
    r = _run(env, FAKE_GH_USAGE=usage)
    assert r.returncode == 0, r.stdout + r.stderr
    assert reason in r.stdout
    assert _starts(env) == [] and _calls(env, "issue create") == []


@pytest.mark.parametrize(
    "usage",
    ["", "{}", "not json", _snapshot(age_hours=72), _snapshot(weekly="10")],
    ids=["empty", "no-fields", "not-json", "stale", "malformed-field"],
)
def test_an_unreadable_snapshot_is_a_failure_and_starts_no_audit(tmp_path, usage):
    env = _fixture(tmp_path)
    r = _run(env, FAKE_GH_USAGE=usage)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert "quota gate unreadable" in r.stderr
    assert _starts(env) == []


def _open(n, title="Audit record: alpha 2026"):
    return json.dumps([{"number": i, "title": title, "body": ""} for i in range(n)])


def test_a_repo_with_three_open_records_is_skipped(tmp_path):
    env = _fixture(tmp_path)
    r = _run(env, FAKE_GH_OPEN_ISSUES=_open(3))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "3 open audit records" in r.stdout
    assert _starts(env) == [] and _calls(env, "issue create") == []


def test_two_open_records_and_other_open_issues_do_not_cap(tmp_path):
    env = _fixture(tmp_path)
    issues = json.loads(_open(2)) + json.loads(_open(5, "Some bug"))
    r = _run(env, FAKE_GH_OPEN_ISSUES=json.dumps(issues))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _starts(env) == ["/dead-code"], r.stdout


def test_a_failed_issue_listing_is_never_read_as_no_open_records(tmp_path):
    env = _fixture(tmp_path)
    r = _run(env, FAKE_GH_ISSUE_LIST_EXIT="1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stderr.startswith(
        "scheduled audit: caneff/alpha: open-record count failed"
    ), r.stderr
    assert _starts(env) == []


def test_runs_rotate_through_repos_and_each_repos_audits(tmp_path):
    env = _fixture(
        tmp_path, names=("alpha", "beta"), audits=("dead-code", "dependencies")
    )
    ran = []
    for _ in range(4):
        Path(env["FAKE_CLAUDE_STARTS"]).unlink(missing_ok=True)
        r = _run(env)
        assert r.returncode == 0, r.stdout + r.stderr
        ran.append(r.stdout.split("scheduled audit: ", 1)[1].split()[:2])
    assert ran == [
        ["dead-code", "on"],
        ["dead-code", "on"],
        ["dependencies", "on"],
        ["dependencies", "on"],
    ], ran
    repos = [c.split("--repo ", 1)[1].split()[0] for c in _calls(env, "issue create")]
    assert repos == ["caneff/alpha", "caneff/beta", "caneff/alpha", "caneff/beta"]


def test_a_capped_repo_gives_its_turn_to_the_next(tmp_path):
    env = _fixture(tmp_path, names=("alpha", "beta"))
    r = _run(env, FAKE_GH_OPEN_ISSUES_FOR="caneff/alpha", FAKE_GH_OPEN_ISSUES=_open(3))
    assert r.returncode == 0, r.stdout + r.stderr
    creates = _calls(env, "issue create")
    assert len(creates) == 1 and "--repo caneff/beta" in creates[0], creates


def test_an_unknown_audit_in_the_config_is_refused(tmp_path):
    env = _fixture(tmp_path, audits=("no-such-audit",))
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert "no-such-audit" in r.stderr
    assert _starts(env) == []


def test_a_stale_snapshot_says_it_is_stale(tmp_path):
    r = _run(_fixture(tmp_path), FAKE_GH_USAGE=_snapshot(age_hours=72))
    assert "stale_snapshot" in r.stderr, r.stderr


def test_a_listing_full_to_its_limit_is_not_read_as_under_the_cap(tmp_path):
    env = _fixture(tmp_path)
    r = _run(env, FAKE_GH_OPEN_ISSUES=_open(1000, "Some bug"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert "may be incomplete" in r.stderr
    assert _starts(env) == []


def test_a_second_run_does_nothing_while_one_holds_the_lock(tmp_path):
    env = _fixture(tmp_path)
    home = Path(env["XDG_DATA_HOME"], "all-audits", ".scheduled")
    home.mkdir(parents=True)
    with (home / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "already going" in r.stdout
    assert _starts(env) == []


def test_old_scheduled_run_folders_are_pruned(tmp_path):
    env = _fixture(tmp_path)
    old = Path(env["XDG_CACHE_HOME"], "all-audits", "scheduled-20200101-000000")
    old.mkdir(parents=True)
    os.utime(old, (0, 0))
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not old.exists()
