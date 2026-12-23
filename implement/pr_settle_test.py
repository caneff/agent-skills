"""`implement/pr_settle.py`: wait for a PR to read CLEAN.

Seam: `settle` and `classify` in-process with a fake clock (no real-time witness
for the 60 s and 15 min limits). Most `merge` tests are in `pr_settle_merge_test.py`, the
command line in `pr_settle_cli_test.py`.

(Also: `pr_settle.py --merge` refusing on the gh login.)
"""

# ruff: noqa: F811 (a test takes the imported `cli` fixture by name)

import pr_checks
import pr_settle
import pytest
import tracker_memory
from pr_settle_testlib import (
    EARLY,
    LATE,
    SHA,
    WF_PR,
    WF_PUSH,
    Clock,
    cli,  # noqa: F401
    run_check,
    timed_run,
    view,
)


def settle_seq(views, poll=5, ci=lambda: False, **kw):
    """Settle against `views` in order, the last one repeating; `ci()` says whether the repo runs
    workflows on pull_request (none by default)."""
    kw.setdefault("advisory", lambda base: set())
    clock, reads = Clock(), []

    def read():
        reads.append(1)
        return views[min(len(reads), len(views)) - 1]

    try:
        out = pr_settle.settle(
            read, sleep=clock.sleep, now=clock.now, poll=poll, ci=ci, **kw
        )
    except pr_settle.SettleError as exc:
        return exc, clock, reads
    return out, clock, reads


def test_clean_with_no_check_yet_waits_in_a_repo_with_a_pull_request_workflow():
    out, clock, reads = settle_seq(
        [view("CLEAN"), view("CLEAN", checks=[run_check()])], ci=lambda: True
    )
    assert out["statusCheckRollup"] and len(reads) == 2 and clock.sleeps == 1


def test_clean_with_no_check_ever_registering_fails_naming_it():
    exc, clock, _ = settle_seq([view("CLEAN")], ci=lambda: True, checks_seconds=600)
    assert isinstance(exc, pr_settle.SettleError)
    assert not isinstance(exc, pr_settle.PendingError)  # no check to wait on again
    assert "no check registered" in str(exc) and SHA in str(exc)
    assert "after 600 s" in str(exc)
    assert 600 <= clock.t < 615


def test_a_check_that_registers_after_more_than_60_s_settles_3072():
    late = [view("CLEAN")] * 30 + [view("CLEAN", checks=[run_check()])]
    out, clock, _ = settle_seq(late, ci=lambda: True)
    assert not isinstance(out, pr_settle.SettleError), out
    assert out["statusCheckRollup"] and clock.t == 150


def test_the_wait_for_a_first_check_is_no_part_of_an_unknowns_60_s_3072():
    late = [view("CLEAN")] * 20 + [
        view("UNKNOWN"),
        view("CLEAN", checks=[run_check()]),
    ]
    out, _, _ = settle_seq(late, ci=lambda: True)
    assert not isinstance(out, pr_settle.SettleError), out


def test_a_failed_workflow_lookup_is_asked_again_while_no_check_registers_3072():
    # `runs_on_pull_request` answers True for a lookup that failed
    answers = iter([True, False])
    out, clock, _ = settle_seq([view("CLEAN")], ci=lambda: next(answers))
    assert not isinstance(out, pr_settle.SettleError), out
    assert clock.t == 60


def test_clean_with_no_check_is_accepted_at_once_when_no_workflow_runs_on_pull_request():
    out, clock, reads = settle_seq([view("CLEAN")], ci=lambda: False)
    assert out["mergeStateStatus"] == "CLEAN" and len(reads) == 1 and clock.sleeps == 0


def test_a_failed_workflow_lookup_waits_and_never_accepts():
    t = tracker_memory.MemoryTracker(broken={"workflow_texts": "gh: rate limited"})
    exc, _, reads = settle_seq(
        [view("CLEAN")], ci=lambda: pr_checks.runs_on_pull_request(t)
    )
    assert isinstance(exc, pr_settle.SettleError) and "no check registered" in str(exc)
    assert len(reads) > 1


def test_clean_with_every_check_passed_does_not_ask_about_workflows():
    asked = []
    out, _, _ = settle_seq(
        [view("CLEAN", checks=[run_check()])], ci=lambda: asked.append(1) or True
    )
    assert out["mergeStateStatus"] == "CLEAN" and not asked


def test_clean_with_a_running_check_waits_for_it_in_a_pull_request_repo():
    running = run_check(status="IN_PROGRESS", conclusion=None)
    out, clock, reads = settle_seq(
        [view("CLEAN", checks=[running]), view("CLEAN", checks=[run_check()])],
        ci=lambda: True,
    )
    assert (
        out["statusCheckRollup"][0]["status"] == "COMPLETED"
        and len(reads) == 2
        and clock.sleeps == 1
    )


def test_clean_with_a_running_check_is_accepted_when_no_workflow_runs_on_pull_request():
    running = run_check(status="IN_PROGRESS", conclusion=None)
    out, _, reads = settle_seq([view("CLEAN", checks=[running])], ci=lambda: False)
    assert out["mergeStateStatus"] == "CLEAN" and len(reads) == 1


def test_clean_with_a_check_running_past_the_limit_fails_naming_it():
    running = run_check(status="IN_PROGRESS", conclusion=None, name="gate")
    exc, clock, _ = settle_seq([view("CLEAN", checks=[running])], ci=lambda: True)
    assert (
        isinstance(exc, pr_settle.SettleError)
        and "gate" in str(exc)
        and "not CLEAN" not in str(exc)
    )
    assert clock.t >= pr_settle.CHECKS_SECONDS


def test_settle_and_merge_require_the_ci_answer():
    with pytest.raises(TypeError):
        pr_settle.settle(lambda: view())
    with pytest.raises(TypeError):
        pr_settle.merge(lambda: view(), lambda head: (0, ""), SHA)


@pytest.mark.parametrize(
    "texts,expected",
    [
        ([WF_PR], True),
        (["on: pull_request\n"], True),
        (["on: [push, pull_request]\n"], True),
        (["on:\n  pull_request_target:\n"], True),
        ([WF_PUSH], False),
        ([], False),
        (['"on":\n  pull_request:\n'], True),
        (
            [
                "on:\n  push:  # not pull_request\njobs:\n  a:\n    if: github.event_name == 'pull_request'\n"
            ],
            False,
        ),
        (
            ["on: push\njobs:\n  a:\n    if: github.event_name == 'pull_request'\n"],
            False,
        ),
        (["name: x\njobs: {}\n"], False),
        ([WF_PUSH, WF_PR], True),
    ],
)
def test_runs_on_pull_request_reads_the_workflow_triggers(texts, expected):
    t = tracker_memory.MemoryTracker(workflows=texts)
    assert pr_checks.runs_on_pull_request(t) is expected


def test_runs_on_pull_request_is_true_when_the_lookup_fails():
    t = tracker_memory.MemoryTracker(broken={"workflow_texts": "boom"})
    assert pr_checks.runs_on_pull_request(t) is True


def test_clean_returns_at_once():
    out, clock, reads = settle_seq([view("CLEAN")])
    assert out["headRefOid"] == SHA
    assert len(reads) == 1 and clock.sleeps == 0


def test_unknown_is_reread_until_clean():
    out, clock, _ = settle_seq([view("UNKNOWN"), view("UNKNOWN"), view("CLEAN")])
    assert out["mergeStateStatus"] == "CLEAN"
    assert clock.sleeps == 2


def test_unknown_gives_up_after_sixty_seconds_naming_the_state():
    exc, clock, _ = settle_seq([view("UNKNOWN")])
    assert isinstance(exc, pr_settle.SettleError)
    assert "UNKNOWN" in str(exc) and "60" in str(exc)
    assert 60 <= clock.t < 75


def test_unstable_waits_for_running_checks_then_clean():
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "")])
    out, clock, _ = settle_seq([running] * 40 + [view("CLEAN")])
    assert out["mergeStateStatus"] == "CLEAN"
    assert clock.t > 60  # past the unknown limit: the checks are what is awaited


def test_blocked_with_running_checks_gives_up_at_the_checks_limit():
    running = view("BLOCKED", checks=[run_check("QUEUED", "")])
    exc, clock, _ = settle_seq([running])
    limit = pr_settle.CHECKS_SECONDS
    assert isinstance(exc, pr_settle.SettleError)
    assert "BLOCKED" in str(exc) and str(limit) in str(exc)
    assert limit <= clock.t < limit + 15


def test_a_checks_limit_passed_in_replaces_the_default():
    running = view("BLOCKED", checks=[run_check("QUEUED", "")])
    exc, clock, _ = settle_seq([running], checks_seconds=120)
    assert isinstance(exc, pr_settle.PendingError) and "120" in str(exc)
    assert 120 <= clock.t < 135


def test_pending_checks_at_the_limit_raise_the_pending_error_a_subclass_of_settle_error():
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "")])
    exc, _, _ = settle_seq([running], checks_seconds=30)
    assert isinstance(exc, pr_settle.PendingError)
    assert isinstance(exc, pr_settle.SettleError)  # drain catches SettleError


def test_a_failed_check_and_a_draft_are_not_pending_errors():
    bad = view("UNSTABLE", checks=[run_check("COMPLETED", "FAILURE", "x")])
    exc, _, _ = settle_seq([bad])
    assert isinstance(exc, pr_settle.FailedCheckError)
    assert not isinstance(exc, pr_settle.PendingError)
    exc, _, _ = settle_seq([view("CLEAN", draft=True)])
    assert type(exc) is pr_settle.SettleError


def test_a_failed_check_names_the_runs_behind_it():
    url = "https://github.com/o/r/actions/runs/%d/job/5"
    checks = [
        dict(run_check("COMPLETED", "FAILURE", "a"), detailsUrl=url % 11),
        dict(run_check("COMPLETED", "FAILURE", "b"), detailsUrl=url % 11),
        dict(run_check("COMPLETED", "SUCCESS", "c"), detailsUrl=url % 12),
        dict(run_check("COMPLETED", "FAILURE", "d"), detailsUrl="https://x.test/ci"),
    ]
    assert pr_checks.failed_run_ids(checks[:3]) == [11]
    # one failed check with no run behind it: re-running the rest cannot help
    assert pr_checks.failed_run_ids(checks) == []
    exc, _, _ = settle_seq([view("UNSTABLE", checks=checks[:3])])
    assert exc.failed_runs == [11]
    status = {"__typename": "StatusContext", "context": "ext", "state": "FAILURE"}
    assert pr_checks.failed_run_ids([*checks[:1], status]) == []


def test_a_failed_check_fails_at_once_even_with_others_running():
    bad = view(
        "UNSTABLE",
        checks=[
            run_check("COMPLETED", "FAILURE", "check"),
            run_check("IN_PROGRESS", "", "slow"),
        ],
    )
    exc, clock, reads = settle_seq([bad])
    assert isinstance(exc, pr_settle.SettleError)
    assert "check" in str(exc) and "failed" in str(exc)
    assert len(reads) == 1 and clock.sleeps == 0


def test_a_failed_status_context_fails():
    bad = view(
        "UNSTABLE",
        checks=[{"__typename": "StatusContext", "context": "ci", "state": "FAILURE"}],
    )
    exc, _, _ = settle_seq([bad])
    assert isinstance(exc, pr_settle.SettleError) and "ci" in str(exc)


def test_a_completed_check_with_an_unrecognised_conclusion_is_not_a_pass():
    odd = view("UNSTABLE", checks=[run_check("COMPLETED", "MYSTERY", "odd")])
    exc, _, _ = settle_seq([odd])
    assert isinstance(exc, pr_settle.SettleError)
    assert "failed check: odd" in str(exc)  # not the generic "is UNSTABLE, not CLEAN"


def test_a_settled_non_clean_state_fails_at_once():
    for state in ("BEHIND", "DIRTY", "BLOCKED", "UNSTABLE"):
        exc, clock, _ = settle_seq([view(state, checks=[run_check()])])
        assert isinstance(exc, pr_settle.SettleError), state
        assert f"is {state}, not CLEAN" in str(exc)
        assert clock.sleeps == 0


def test_blocked_with_no_checks_yet_gets_the_unknown_window():
    # Just pushed: the rollup has no checks yet.
    out, clock, _ = settle_seq([view("BLOCKED"), view("BLOCKED"), view("CLEAN")])
    assert out["mergeStateStatus"] == "CLEAN"
    exc, clock, _ = settle_seq([view("BLOCKED")])
    assert isinstance(exc, pr_settle.SettleError) and 60 <= clock.t < 75


def test_a_running_check_does_not_extend_a_state_a_wait_cannot_change():
    running = [run_check("IN_PROGRESS", "")]
    for state in ("DIRTY", "BEHIND"):
        exc, clock, _ = settle_seq([view(state, checks=running)])
        assert isinstance(
            exc, pr_settle.SettleError
        ) and f"is {state}, not CLEAN" in str(exc)
        assert clock.sleeps == 0, state


def test_unknown_with_a_running_check_still_gets_only_the_unknown_window():
    exc, clock, _ = settle_seq([view("UNKNOWN", checks=[run_check("IN_PROGRESS", "")])])
    assert isinstance(exc, pr_settle.SettleError) and 60 <= clock.t < 75


def test_an_unrecognised_status_context_state_is_a_failure():
    odd = view(
        "UNSTABLE",
        checks=[{"__typename": "StatusContext", "context": "ci", "state": "MYSTERY"}],
    )
    exc, clock, _ = settle_seq([odd])
    assert isinstance(exc, pr_settle.SettleError) and "failed check: ci" in str(exc)
    assert clock.sleeps == 0


def test_settle_refuses_a_head_other_than_the_one_named():
    clock = Clock()
    with pytest.raises(pr_settle.SettleError, match="head moved"):
        pr_settle.settle(
            lambda: view("CLEAN", head="b" * 40),
            head=SHA,
            sleep=clock.sleep,
            now=clock.now,
            ci=lambda: False,
            advisory=lambda base: set(),
        )


def test_a_draft_fails_at_once():
    exc, clock, _ = settle_seq([view("CLEAN", draft=True)])
    assert isinstance(exc, pr_settle.SettleError) and "draft" in str(exc)
    assert clock.sleeps == 0


def test_a_merged_or_closed_pr_fails_at_once():
    exc, _, _ = settle_seq([view("UNKNOWN", pr_state="MERGED")])
    assert isinstance(exc, pr_settle.SettleError) and "MERGED" in str(exc)


def test_a_read_without_the_rollup_is_not_clean():
    incomplete = {
        "isDraft": False,
        "mergeStateStatus": "CLEAN",
        "headRefOid": SHA,
        "state": "OPEN",
    }
    exc, _, _ = settle_seq([incomplete])
    assert isinstance(exc, pr_settle.SettleError) and "statusCheckRollup" in str(exc)


def test_the_error_carries_the_last_view():
    exc, _, _ = settle_seq([view("UNKNOWN")])
    assert exc.view["mergeStateStatus"] == "UNKNOWN" and exc.view["headRefOid"] == SHA


# --- a cancelled run superseded by a later passing one (#2376)


@pytest.mark.parametrize("conclusion", sorted(pr_checks.PASSING))
def test_a_cancelled_run_with_a_later_passing_twin_is_not_failed(conclusion):
    rollup = [timed_run("CANCELLED", EARLY), timed_run(conclusion, LATE)]
    assert pr_checks.classify(rollup) == ([], [])
    assert pr_checks.classify(rollup[::-1]) == ([], [])


@pytest.mark.parametrize(
    "twins",
    [
        [],
        [timed_run("SUCCESS", EARLY)],
        [timed_run("SUCCESS", LATE, workflow="other")],
        [timed_run("SUCCESS", LATE, name="other")],
    ],
    ids=["alone", "earlier", "other-workflow", "other-name"],
)
def test_a_cancelled_run_without_a_later_passing_twin_is_failed(twins):
    cancelled = timed_run("CANCELLED", "2026-12-12T10:02:00Z")
    assert pr_checks.classify([cancelled, *twins]) == ([], ["gate"])


@pytest.mark.parametrize("conclusion", ["FAILURE", "CANCELLED"])
def test_a_cancelled_run_and_a_later_bad_one_are_both_failed(conclusion):
    rollup = [timed_run("CANCELLED", EARLY), timed_run(conclusion, LATE)]
    assert pr_checks.classify(rollup) == ([], ["gate", "gate"])


@pytest.mark.parametrize("conclusion", [None, "SUCCESS"], ids=["none", "stale"])
def test_a_cancelled_run_stays_failed_while_its_twin_runs(conclusion):
    running = timed_run(conclusion, LATE, status="IN_PROGRESS")
    rollup = [timed_run("CANCELLED", EARLY), running]
    assert pr_checks.classify(rollup) == (["gate"], ["gate"])


@pytest.mark.parametrize(
    "entries", [(0,), (1,), (0, 1)], ids=["cancelled", "twin", "both"]
)
@pytest.mark.parametrize(
    "field,value",
    [
        ("workflowName", None),
        ("workflowName", ""),
        ("completedAt", None),
        ("completedAt", ""),
        ("completedAt", "not a time"),
        # Each run's own time keeps the order; only the guard stops the twin.
        ("completedAt", lambda end: "0001-01-01" + end[10:]),
        ("completedAt", lambda end: end.removesuffix("Z")),
        ("name", None),
    ],
)
def test_a_missing_field_never_supersedes(entries, field, value):
    rollup = [timed_run("CANCELLED", EARLY), timed_run("SUCCESS", LATE)]
    for entry in entries:
        if value is None:
            del rollup[entry][field]
        else:
            rollup[entry][field] = (
                value(rollup[entry][field]) if callable(value) else value
            )
    assert pr_checks.classify(rollup)[1], rollup


def test_a_failure_with_a_later_passing_twin_is_still_failed():
    rollup = [timed_run("FAILURE", EARLY), timed_run("SUCCESS", LATE)]
    assert pr_checks.classify(rollup) == ([], ["gate"])


# --- one predicate for the names and the run ids (#3095)


def _with_run(check, run):
    return dict(check, detailsUrl=f"https://github.com/o/r/actions/runs/{run}/job/1")


def test_a_superseded_cancelled_check_does_not_hide_another_failed_runs_id():
    rollup = [
        _with_run(timed_run("CANCELLED", EARLY), 100),
        _with_run(timed_run("SUCCESS", LATE), 101),
        _with_run(timed_run("FAILURE", LATE, name="lint"), 102),
    ]
    assert pr_checks.classify(rollup) == ([], ["lint"])
    assert pr_checks.failed_run_ids(rollup) == [102]


def test_a_superseded_cancelled_check_is_not_rerun_beside_a_failed_status():
    status = {"__typename": "StatusContext", "context": "ext-ci", "state": "FAILURE"}
    rollup = [
        _with_run(timed_run("CANCELLED", EARLY), 100),
        _with_run(timed_run("SUCCESS", LATE), 101),
        status,
    ]
    assert pr_checks.classify(rollup) == ([], ["ext-ci"])
    assert pr_checks.failed_run_ids(rollup) == []


def test_classify_checks_returns_the_check_objects():
    failed = timed_run("FAILURE", LATE, name="lint")
    running = timed_run(None, LATE, status="IN_PROGRESS", name="slow")
    pending, bad = pr_checks.classify_checks(
        [timed_run("SUCCESS", LATE), failed, running]
    )
    assert (pending, bad) == ([running], [failed])


def test_cli_merge_refuses_a_repo_the_login_does_not_own(cli):
    r, st = cli(
        [view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", login="someone-else"
    )
    assert r.returncode == 1 and "merge_calls" not in st
    assert "Traceback" not in r.stderr, r.stderr
    assert "not the gh login" in r.stderr


def test_cli_merge_refuses_when_the_login_cannot_be_read(cli):
    r, st = cli([view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", login=None)
    assert r.returncode == 1 and "merge_calls" not in st
    assert "Traceback" not in r.stderr, r.stderr
    assert "could not read the gh login" in r.stderr
