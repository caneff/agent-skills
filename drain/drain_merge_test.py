"""Tests for `drain`: the checks on a PR before it merges. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path

import drain_bundles
import drain_config
import drain_errors
import drain_merge
import drain_shell
import drain_work
import pr_settle
import pytest
import run_hold
import seam_declaration
from drain_testlib import mem_issue


def test_a_pr_that_does_not_close_the_anchor_is_a_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"TAKE": "2", "NO_ANCHOR": "1"})
    assert "merged" not in sb.state()
    assert "does not close the anchor #1" in sb.handed_comment(1)[0]


def test_a_pr_that_is_not_clean_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"STATUS": "BLOCKED"})
    assert "merged" not in sb.state()
    assert "BLOCKED, not CLEAN" in sb.handed_comment(1)[0]


def test_an_unknown_pr_is_waited_on_until_clean(sb):
    sb.write_state({1: {}})
    sb.drain(
        "--once", env={"STATUS_SEQ": "UNKNOWN UNKNOWN CLEAN", "PR_SETTLE_POLL": "0"}
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_failed_check_is_a_failed_build_without_a_wait(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_FAILS="1"))
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


# The host session reads idle while its subagent resolves the conflict, as in the drain of
# PR #3055, which was handed over before the worker's push.
CONFLICT = {
    "STATUS": "DIRTY",
    "FIX_AFTER_POLLS": "3",
    "DRAIN_IDLE_GRACE_SECONDS": "60",
}


def test_a_conflict_the_worker_resolves_merges_with_no_hand_off_3072(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=CONFLICT)
    assert "merged" in sb.state(), r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "ready-for-human" not in sb.labels(1) and sb.handed_comment(1) == []
    (prompt,) = sb.prompts()
    assert "is DIRTY, not CLEAN" in prompt[3]
    assert "Merge `origin/main` into the PR branch" in prompt[3]


def test_a_second_conflict_is_handed_over_after_one_fix_round_3072(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(CONFLICT, FIX_STATUS="DIRTY"))
    assert "merged" not in sb.state()
    assert "ready-for-human" in sb.labels(1)
    (comment,) = sb.handed_comment(1)
    assert "is DIRTY, not CLEAN" in comment
    assert "fix round`)" in comment, "the worker's push was not waited for"
    assert "its comment on the PR says which" in comment
    assert len(sb.prompts()) == 1


def test_a_failed_prompt_does_not_end_the_conflicts_fix_round_3072(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=dict(CONFLICT, FIX_PROMPT_FAILS="1"))
    assert "merged" in sb.state(), r.stdout
    prompts = sb.prompts()
    assert len(prompts) == 2
    assert all("Merge `origin/main` into the PR branch" in p[3] for p in prompts)


def test_a_worker_that_pushes_nothing_for_a_conflict_is_handed_over_past_the_grace_3072(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"STATUS": "DIRTY"})
    assert "(idle grace, then check again)" in r.stdout
    assert "is DIRTY, not CLEAN" in sb.handed_comment(1)[0]
    assert len(sb.prompts()) == 1


@pytest.mark.parametrize(("seam_exit", "prompts"), [(1, 2), (0, 1)])
def test_a_conflict_that_appears_during_the_seam_gets_its_fix_round_3072(
    sb, seam_exit, prompts
):
    # exit 1: try 1 is red on the seam, and try 2 then reads DIRTY; exit 0: the merge reads it
    sb.write_state({1: {}})
    first = str(Path(sb.tmp, "first-seam"))
    Path(first).write_text("x\n")
    dirty = r's/"status": "CLEAN"/"status": "DIRTY"/'
    sb.set_seam(
        f"if test -s {first}; then : > {first}; sed -i '{dirty}' {sb.state_path}; "
        f"exit {seam_exit}; fi"
    )
    r = sb.drain("--once", env=dict(CONFLICT, STATUS="CLEAN"))
    assert "merged" in sb.state(), r.stdout
    assert len(sb.prompts()) == prompts


def test_a_red_seam_waits_for_the_workers_push_before_the_recheck_3143(sb):
    sb.write_state({1: {}})
    sb.set_seam("git log --format=%s | grep -qx 'fix round'")
    r = sb.drain("--once", env=dict(CONFLICT, STATUS="CLEAN"))
    assert "merged" in sb.state(), r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.handed_comment(1) == []
    assert len(sb.prompts()) == 1


def test_a_worker_that_pushes_nothing_for_a_red_seam_is_handed_over_past_the_grace_3143(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam("false")
    r = sb.drain("--once")
    assert "(idle grace, then check again)" in r.stdout
    assert "seam `false` failed" in sb.handed_comment(1)[0]
    assert len(sb.prompts()) == 1


RED = {
    "STATUS": "UNSTABLE",
    "CHECK_CONCLUSION": "FAILURE",
    "DRAIN_RERUN_WAIT": "0.3",  # the wait for a replaced red run, short
    "PR_SETTLE_POLL": "0",
}


def test_a_failed_check_is_rerun_once_and_a_green_rerun_merges(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=RED)
    assert sb.state()["reruns"] == ["777"]
    assert "re-ran failed checks" in r.stdout and "run 777" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_rerun_waits_for_the_sibling_jobs_still_running(sb):
    # GitHub refuses `rerun --failed` on a run with a job going; `settle` fails on the first red
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, SIBLING_READS="3"))
    assert sb.state()["sib_at_rerun"] == 3
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_check_still_red_after_its_rerun_is_handed_over(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_FAILS="1"))
    assert sb.state()["reruns"] == ["777"]  # once, not once per try
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


def test_a_rerun_is_waited_on_while_github_still_shows_the_old_red(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, RERUN_LAG="2", PR_SETTLE_POLL="0"))
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.state()["reruns"] == ["777"]


@pytest.mark.parametrize(
    "env",
    [
        {"CHECK_URL": "https://example.com/ci/9"},
        {"RERUN_REFUSED": "1"},
        {"STATUS": "DIRTY"},  # a conflict is no runner fault
    ],
)
def test_a_failed_check_with_nothing_to_rerun_is_handed_over_as_before(sb, env):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=dict(RED, **env))
    assert "reruns" not in sb.state()
    assert "re-ran failed checks" not in r.stdout
    assert ("refused" in r.stdout) == ("RERUN_REFUSED" in env)
    assert "merged" not in sb.state()
    assert "has a failed check: gate" in sb.handed_comment(1)[0]


def test_a_red_advisory_check_is_merged_over_named_and_not_rerun(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FUZZ": "FAILURE", "STATUS": "UNSTABLE"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "reruns" not in sb.state()
    assert [
        b for _, b in sb.state()["pr_comments"] if "red advisory" in b and "`fuzz`" in b
    ]


def test_a_rerun_does_not_wait_for_a_running_advisory_check(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env=dict(RED, FUZZ="PENDING", PR_SETTLE_POLL="0"))
    assert sb.state()["fuzz_at_rerun"] < 30
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_rerun_waits_for_an_advisory_job_in_the_run_it_reruns(sb):
    sb.write_state({1: {}})
    url = "https://github.com/o/r/actions/runs/777/job/2"
    env = dict(RED, FUZZ="PENDING", FUZZ_URL=url, PR_SETTLE_POLL="0")
    sb.drain("--once", env=env)
    assert sb.state()["fuzz_at_rerun"] > 30
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_base_branch_modified_refusal_is_retried(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"BASE_MODIFIED": "2", "PR_SETTLE_POLL": "0"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


@pytest.mark.parametrize(
    "env",
    [
        {"STATUS": "DIRTY"},
        dict(RED, RERUN_FAILS="1"),
    ],
)
def test_a_pr_the_wait_refuses_never_reaches_the_seam(sb, env):
    # `verify_pr`'s own settle, not the merge's: the seam is a full test run,
    # so a conflict or a failed check is refused before it, not after.
    marker = str(Path(sb.tmp, "seam-ran"))
    sb.write_state({1: {}})
    sb.set_seam(f"touch {marker}")
    sb.drain(
        "--once", env=dict(env, RESET_TO_OLD="1")
    )  # main moved past the PR's base, so a seam would run
    assert not Path(marker).exists()
    assert "merged" not in sb.state()


@pytest.mark.parametrize(
    ("closes", "why"),
    [
        ([1, 2, 3, 4], None),
        ([1, 2, 3, 4, 9], "closes #9 which is not a slice of spec #1"),
        ([2, 3], "does not close the anchor #1"),
    ],
)
def test_an_integration_pr_closes_its_spec_and_only_its_slices_past_bundle_max(
    monkeypatch, closes, why
):
    import tracker_memory

    tracker = tracker_memory.MemoryTracker(
        [mem_issue(1, ["spec"]), mem_issue(9, [])]
        + [mem_issue(n, [], parent=1) for n in (2, 3, 4)]
    )
    ctx = drain_config.Ctx("/x", "o/r", "origin/main", "/logs", 2, None, tracker)
    view = {"url": "u", "number": 101, "baseRefName": "main", "body": ""}
    view["closingIssuesReferences"] = [{"number": n} for n in closes]
    monkeypatch.setattr(pr_settle, "settle", lambda *a, **k: view)
    monkeypatch.setattr(run_hold, "reason", lambda *a: None)
    seen = []
    monkeypatch.setattr(drain_merge, "check_merge", lambda *a: seen.append(a[3]))
    monkeypatch.setattr(drain_merge, "visual_check", lambda *a: None)
    try:
        got = drain_merge.verify_pr(ctx, "spec-1", 1, drain_config.SPEC, set())[
            "closes"
        ]
    except drain_errors.DrainError as exc:
        got = str(exc)
    assert got == closes if why is None else why in got
    if why is None:  # the kind reaches the check (#3282)
        assert seen == [drain_config.SPEC]


@pytest.mark.parametrize("door", ["", "Door: one-way: a version published"])
def test_a_pr_without_a_two_way_door_goes_to_chris_and_is_not_merged_2424(sb, door):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"DOOR": door})
    assert "handed to Chris: https://example.test/pull/101 one-way door:" in r.stdout
    assert "merged  " not in r.stdout
    assert "ready-for-human" in sb.labels(1)
    [comment] = sb.handed_comment(1)
    assert "! gh pr merge 101 --repo " in comment and "--match-head-commit " in comment
    assert "selector_check.py deploy --root . --before " in comment
    assert "merge-cleanup --repo " in comment and "implement-1`" in comment
    assert not sb.prompts()


def test_one_way_prs_in_a_row_do_not_stop_the_loop_2424(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain(env={"DOOR": ""})
    assert "bundles in a row" not in r.stdout
    assert r.stdout.count("handed to Chris: https://") == 3, r.stdout


def test_a_door_hold_ends_the_run_of_failures_and_its_words_alone_do_not_2424(
    monkeypatch,
):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain_work, "hand_to_chris", lambda ctx, anchor, *_: [anchor])
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    prog = drain_bundles.Progress(None)
    prog.failures = 1
    door = drain_errors.DoorReason("one-way door: money spent")
    assert (
        drain_bundles.record_bundle(ctx, prog, 1, drain_config.TICKET, None, door)
        is None
    )
    assert prog.failures == 0
    said = "visual check: the page reads one-way door:"
    assert (
        drain_bundles.record_bundle(ctx, prog, 2, drain_config.TICKET, None, said)
        is None
    )
    assert prog.failures == 1


@pytest.mark.parametrize(
    "rollup, kind, ran",
    [
        ([{"name": "ci"}], drain_config.SPEC, False),
        ([], drain_config.SPEC, True),  # no check on the head: not CI's word
        ([{"name": "ci"}], drain_config.TICKET, True),  # not a spec's PR
    ],
)
def test_a_spec_pr_merges_on_ci_only_when_its_head_has_a_check_3282(
    monkeypatch, rollup, kind, ran
):
    ctx = drain_config.Ctx("/x", "o/r", "origin/main", "/logs", 2, 1, None)
    calls = []
    monkeypatch.setattr(seam_declaration, "ci_of", lambda *a: (True, None))
    monkeypatch.setattr(drain_merge.drain_seam, "seam", lambda *a, **k: calls.append(a))
    drain_merge.check_merge(
        ctx,
        "spec-1",
        {"statusCheckRollup": rollup, "headRefOid": "h", "number": 5},
        kind,
    )
    assert bool(calls) is ran
