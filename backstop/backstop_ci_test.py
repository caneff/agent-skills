"""A repo with CI: the night reads the scheduled gate run and runs no seam.
Harness and seam: `backstop_sandbox`.
"""

import pytest
from backstop_sandbox import (
    failed_night,
    listed,
    read,
    verdict_lines,
    write,
)

# A repo with CI: the caller names its full-gate workflow with `--workflow`.
WORKFLOW = "on:\n  pull_request:\n  schedule:\n    - cron: '17 3 * * *'\njobs: {}\n"


GATE = ("--workflow", "ci.yml")


def gh_log(*lines):
    """`gh run view --log-failed` output: job, step and timestamp before each line."""
    return "\n".join(
        f"check\tGate (check)\t2026-10-16T03:20:0{i}.1234567Z {x}"
        for i, x in enumerate(lines)
    )


def ci_run(
    sb,
    sha,
    conclusion,
    run_id=None,
    age_hours=2,
    status="completed",
    branch="main",
    workflow="ci.yml",
):
    import datetime

    created = datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=age_hours)
    runs = sb.gh_state().get("runs", [])
    runs.append(
        {
            "databaseId": run_id or len(runs) + 100,
            "status": status,
            "conclusion": conclusion,
            "headSha": sha,
            "headBranch": branch,
            "workflow": workflow,
            "createdAt": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "url": f"https://github.com/me/repo/actions/runs/{run_id or len(runs) + 100}",
        }
    )
    sb.set(runs=runs)
    return runs[-1]["databaseId"]


@pytest.fixture
def ci(sb):
    """A sandbox whose repo has CI; the sha the workflow landed at."""
    sb.ci_sha = sb.commit("add CI (#5)", {".github/workflows/ci.yml": WORKFLOW})
    return sb


def test_ci_repo_green_comes_from_its_scheduled_run_and_no_seam_runs(ci):
    ci_run(ci, ci.ci_sha, "success")
    later = ci.commit("feature (#7)", {"f": "x\n"})
    out = ci.run("red", flags=GATE)  # the local seam would go red; it must not run
    assert out.returncode == 0, out.stderr
    assert ci.last_green() == ci.ci_sha, (
        "the record is the sha the scheduled run read, not the tip"
    )
    assert later != ci.ci_sha
    assert not ci.jobs_log.exists(), "no local seam runs for a CI repo"


def test_a_scheduled_workflow_without_the_flag_runs_the_seam_locally(ci):
    ci_run(ci, ci.ci_sha, "success")
    out = ci.run("green")
    assert out.returncode == 0, out.stderr
    assert read(ci.jobs_log).split() == ["jobs=3"], (
        "no named workflow: the seam runs here"
    )


def test_an_unrelated_scheduled_success_cannot_certify_the_gate(ci):
    run_id = ci_run(ci, ci.ci_sha, "failure")
    ci.set(logs={str(run_id): gh_log("FAIL b/b.test.sh")})
    ci_run(ci, ci.ci_sha, "success", workflow="stale.yml")
    failed_night(ci, "green", flags=GATE)
    assert ci.last_green() is None


def test_ci_repo_red_names_the_runs_failed_suites_with_verdicts(ci):
    ci_run(ci, ci.ci_sha, "success")
    assert ci.run("green", flags=GATE).returncode == 0
    m7 = ci.commit("feature (#7)", {"f": "x\n"})
    ci.commit("fix (#8)", {"g": "y\n"})
    run_id = ci_run(ci, m7, "failure")
    ci.set(
        logs={
            str(run_id): gh_log(
                "PASS a/a_test.py",
                "FAIL b/b.test.sh",
                "  FAIL nested/child",
                "FAIL c/c_test.py",
            )
        },
        prs={"7": [listed("c/c_test.py")]},
    )
    failed_night(ci, "green", "b/b.test.sh, c/c_test.py failing at", flags=GATE)
    assert ci.last_green() == ci.ci_sha
    (ticket,) = ci.tickets()
    assert verdict_lines(ticket["body"]) == [
        "- `b/b.test.sh`: miss, selected by none of #7",
        "- `c/c_test.py`: hit, selected by #7",
    ]
    assert "fix (#8)" not in ticket["body"], (
        "the merges are those up to the run's sha, not the tip"
    )
    assert f"actions/runs/{run_id}" in ticket["body"]
    assert not ci.jobs_log.exists()
    assert ci.misses() == ["b/b.test.sh"]


def test_a_red_run_already_reported_is_not_reported_again(ci):
    """The ticket is closed and no newer run exists: the same red run read on
    a later night files nothing and counts no second miss."""
    ci_run(ci, ci.ci_sha, "success")
    assert ci.run("green", flags=GATE).returncode == 0
    m7 = ci.commit("feature (#7)", {"f": "x\n"})
    run_id = ci_run(ci, m7, "failure")
    ci.set(
        logs={str(run_id): gh_log("FAIL b/b.test.sh")},
        prs={"7": [listed("a/a_test.py")]},
    )
    failed_night(ci, "green", flags=GATE)
    state = ci.gh_state()
    state["issues"][0]["state"] = "closed"
    ci.save(state)
    out = ci.run("green", flags=GATE)
    assert out.returncode == 2, out.stderr
    assert len(ci.tickets()) == 1 and ci.misses() == ["b/b.test.sh"]
    assert "already reported" in ci.notes()[-1], ci.notes()


@pytest.mark.parametrize(
    "setup, why",
    [
        (lambda sb: None, "no scheduled run"),
        (
            lambda sb: ci_run(sb, sb.ci_sha, "success", branch="other"),
            "no scheduled run",
        ),
        (
            lambda sb: ci_run(sb, sb.ci_sha, None, status="in_progress"),
            "is `in_progress`",
        ),
        (
            lambda sb: (
                ci_run(sb, sb.ci_sha, "success", age_hours=25),
                ci_run(sb, sb.ci_sha, None, status="queued"),
            ),
            "is `queued`",
        ),
        (lambda sb: ci_run(sb, sb.ci_sha, "success", age_hours=30), "is from"),
        (lambda sb: ci_run(sb, sb.ci_sha, "cancelled"), "concluded `cancelled`"),
        (
            lambda sb: ci_run(sb, sb.ci_sha, "failure"),
            "its failed log could not be read",
        ),
        (
            lambda sb: sb.set(
                logs={
                    str(ci_run(sb, sb.ci_sha, "failure")): gh_log("Segmentation fault")
                }
            ),
            "names no `FAIL <suite>` line",
        ),
        (lambda sb: ci_run(sb, "0" * 40, "success"), "is not on"),
    ],
)
def test_ci_repo_missing_or_unreadable_scheduled_run_is_inconclusive(ci, setup, why):
    setup(ci)
    out = ci.run("green", flags=GATE)
    assert out.returncode == 2, out.stderr
    assert ci.last_green() is None, "an inconclusive night is never recorded green"
    assert ci.tickets() == [] and not ci.jobs_log.exists()
    (note,) = ci.notes()
    assert "inconclusive" in note and why in note, note


def test_ci_run_list_that_fails_is_inconclusive(ci):
    ci_run(ci, ci.ci_sha, "success")
    out = ci.run("green", flags=GATE, extra={"FAIL_RUN_LIST": "1"})
    assert out.returncode == 2 and ci.last_green() is None
    (note,) = ci.notes()
    assert "inconclusive" in note and "run list" in note, note


def test_ci_green_night_does_not_report_an_old_local_seam_log(ci):
    """The local log a failed CI night left is not this night's."""
    ci.state_dir.mkdir(parents=True, exist_ok=True)
    write(
        ci.state_dir / "full-seam-me__repo.log",
        "PASS a/a_test.py (30.1s cpu, over its 25s budget)\n",
    )
    ci_run(ci, ci.ci_sha, "success")
    out = ci.run("green", flags=GATE)
    assert out.returncode == 0, out.stderr
    assert "over CPU budget" not in out.stdout and ci.notes() == []
