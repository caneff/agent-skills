"""`pr_settle.py`'s command line against a fake `gh`: the exit status and printed
line are the contract both callers (`drain`, `implement/references/merge.md`)
read."""

# ruff: noqa: F811 (a test takes the imported `cli` fixture by name)

import pr_settle
import pytest
from pr_settle_testlib import (  # noqa: F401
    BASE,
    EARLY,
    LATE,
    SHA,
    WF_PR,
    WF_PUSH,
    cli,
    run_check,
    timed_run,
    view,
)


def test_cli_prints_draft_state_and_head_and_exits_zero_on_clean(cli):
    r, _ = cli([view("UNKNOWN"), view("CLEAN")])
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"draft=false state=CLEAN head={SHA}"


def test_cli_exits_non_zero_on_a_failed_check_and_still_prints_the_line(cli):
    r, _ = cli([view("UNSTABLE", checks=[run_check("COMPLETED", "FAILURE", "check")])])
    assert r.returncode == 1
    assert r.stdout.strip() == f"draft=false state=UNSTABLE head={SHA}"
    assert "check" in r.stderr


def test_cli_merge_squashes_at_the_head(cli):
    r, st = cli([view("CLEAN")], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    call = st["merge_calls"][0]
    assert call[:3] == ["pr", "merge", "7"] and "--squash" in call
    assert call[call.index("--match-head-commit") + 1] == SHA
    assert call[call.index("--repo") + 1] == "o/r"


def test_cli_merge_prints_the_merge_commit_sha(cli):
    merged = view("CLEAN") | {"mergeCommit": {"oid": "c" * 40}}
    r, _ = cli([view("CLEAN"), merged], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        f"draft=false state=CLEAN head={SHA}",
        f"merged={'c' * 40}",
    ]


@pytest.mark.parametrize("commit", [None, {}, {"oid": ""}])
def test_cli_merge_says_the_sha_is_unread_and_that_it_merged(cli, commit):
    answered = view("CLEAN") | {"mergeCommit": commit}
    r, st = cli([view("CLEAN"), answered], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[1] == "merged=unread"
    assert "merged" in r.stderr and "mergeCommit" in r.stderr
    assert len(st["merge_calls"]) == 1


def test_cli_merge_retries_base_modified(cli):
    r, st = cli([view("CLEAN")], (BASE, (0, "")), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    assert len(st["merge_calls"]) == 2


def test_cli_without_merge_still_refuses_a_moved_head(cli):
    r, _ = cli([view("CLEAN", head="b" * 40)], ((0, ""),), "--head", SHA)
    assert r.returncode == 1 and "head moved" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_cli_merge_takes_only_a_pr_number(cli):
    r, st = cli(
        [view("CLEAN")],
        ((0, ""),),
        "--head",
        SHA,
        "--merge",
        pr="https://github.com/other/x/pull/3",
    )
    assert r.returncode == 2 and "merge_calls" not in st


def test_cli_merge_takes_only_an_owner_slash_name_repo(cli):
    r, st = cli(
        [view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", repo="github.com/o/r"
    )
    assert (
        r.returncode == 1
        and "merge_calls" not in st
        and r.stderr.startswith("pr-settle: 7: refusing")
    )


def test_cli_merge_needs_head(cli):
    r, st = cli([view("CLEAN")], ((0, ""),), "--merge")
    assert r.returncode == 2 and "merge_calls" not in st


def test_cli_accepts_clean_with_no_check_when_the_repo_has_no_workflows(cli):
    r, _ = cli([view("CLEAN")])
    assert r.returncode == 0, r.stderr


def test_cli_accepts_clean_with_no_check_when_the_workflows_do_not_run_on_pull_request(
    cli,
):
    r, _ = cli([view("CLEAN")], workflows=WF_PUSH)
    assert r.returncode == 0, r.stderr


def test_cli_waits_for_a_check_to_register_in_a_pull_request_repo(cli):
    r, st = cli([view("CLEAN"), view("CLEAN", checks=[run_check()])], workflows=WF_PR)
    assert r.returncode == 0, r.stderr
    assert st["n"] == 2


def test_cli_merge_waits_for_a_check_to_register_in_a_pull_request_repo(cli):
    r, st = cli(
        [view("CLEAN"), view("CLEAN", checks=[run_check()])],
        ((0, ""),),
        "--merge",
        "--head",
        SHA,
        workflows=WF_PR,
    )
    assert r.returncode == 0, r.stderr
    assert st["n"] >= 2 and len(st["merge_calls"]) == 1


def test_cli_exits_with_the_pending_code_when_checks_outlast_the_limit(cli):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, _ = cli([running], ((0, ""),), "--checks-seconds", "0.001")
    assert r.returncode == pr_settle.PENDING_EXIT == 3, r.stderr
    assert r.stdout.strip() == f"draft=false state=UNSTABLE head={SHA}"
    assert "gate" in r.stderr and "pending" in r.stderr


def test_cli_merge_exits_with_the_pending_code_too(cli):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, st = cli(
        [running], ((0, ""),), "--merge", "--head", SHA, "--checks-seconds", "0.001"
    )
    assert r.returncode == pr_settle.PENDING_EXIT, r.stderr
    assert "merge_calls" not in st


def test_cli_a_failed_check_keeps_exit_one_beside_the_pending_code(cli):
    r, _ = cli(
        [view("UNSTABLE", checks=[run_check("COMPLETED", "FAILURE", "c")])],
        ((0, ""),),
        "--checks-seconds",
        "0.001",
    )
    assert r.returncode == 1 and r.stderr.startswith("pr-settle: 7: has a failed")


@pytest.mark.parametrize("bad", ["nan", "-5", "0", "inf", "soon"])
def test_cli_refuses_a_checks_limit_that_is_not_a_finite_positive_number(cli, bad):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, _ = cli([running], ((0, ""),), "--checks-seconds", bad)
    assert r.returncode == 2, r.stderr
    assert "--checks-seconds" in r.stderr


def test_cli_passes_a_cancelled_run_superseded_by_a_passing_one(cli):
    rollup = [timed_run("CANCELLED", EARLY), timed_run("SUCCESS", LATE)]
    r, _ = cli([view("CLEAN", checks=rollup)], ((0, ""),))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"draft=false state=CLEAN head={SHA}"


def test_cli_fails_on_a_cancelled_run_with_no_passing_twin(cli):
    r, _ = cli([view("UNSTABLE", checks=[timed_run("CANCELLED", EARLY)])], ((0, ""),))
    assert r.returncode == 1
    assert "Traceback" not in r.stderr, r.stderr
    assert "has a failed check: gate" in r.stderr


def test_cli_merge_of_a_one_way_pr_exits_four_and_merges_nothing(cli):
    r, st = cli([view(body="Closes #1")], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == pr_settle.ONE_WAY_EXIT == 4, r.stderr
    assert "one-way door" in r.stderr and not st.get("merge_calls")


def test_cli_without_merge_does_not_judge_the_door(cli):
    r, _ = cli([view(body="Closes #1")])
    assert r.returncode == 0, r.stderr


def test_cli_merges_a_one_way_slice_pr_into_a_spec_branch(cli):
    one_way = view(body="Door: one-way: a version", base="spec-7")
    r, st = cli([one_way], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    assert len(st["merge_calls"]) == 1


def test_cli_refuses_a_two_way_integration_pr_over_a_one_way_slice(cli):
    integration = view(body="Door: two-way: nothing", branch="spec-7")
    slices = {"spec-7": [{"number": 12, "body": "Door: one-way: a version"}]}
    r, st = cli([integration], ((0, ""),), "--head", SHA, "--merge", merged_prs=slices)
    assert r.returncode == pr_settle.ONE_WAY_EXIT, r.stderr
    assert "#12" in r.stderr and not st.get("merge_calls")


def test_cli_merges_a_two_way_integration_pr_over_two_way_slices(cli):
    integration = view(body="Door: two-way: nothing", branch="spec-7")
    slices = {"spec-7": [{"number": 12, "body": "Door: two-way: nothing"}]}
    r, st = cli([integration], ((0, ""),), "--head", SHA, "--merge", merged_prs=slices)
    assert r.returncode == 0, r.stderr
    assert len(st["merge_calls"]) == 1


def test_cli_asks_gh_for_the_branch_names_the_door_rule_reads(cli):
    integration = view(body="Door: two-way: nothing", branch="spec-7")
    slices = {"spec-7": [{"number": 12, "body": "Door: one-way: a version"}]}
    r, _ = cli([integration], ((0, ""),), "--head", SHA, "--merge", merged_prs=slices)
    assert r.returncode == pr_settle.ONE_WAY_EXIT, r.stderr


def test_the_command_line_exits_75_on_a_held_machinery_merge(monkeypatch, capsys):
    monkeypatch.setattr(pr_settle, "gh_reader", lambda *a, **k: lambda: view())
    monkeypatch.setattr(pr_settle, "require_own_repo", lambda repo: None)
    monkeypatch.setattr(pr_settle, "runs_on_pull_request", lambda gh: False)
    monkeypatch.setattr(pr_settle, "advisory_checks", lambda gh, base: set())
    merged = []
    monkeypatch.setattr(
        pr_settle,
        "gh_merger",
        lambda *a, **k: lambda head: (merged.append(head), (0, ""))[1],
    )
    monkeypatch.setattr(
        pr_settle.run_hold, "reason", lambda pr, repo: f"waits for {repo}#{pr}"
    )
    code = pr_settle.main(["7", "--repo", "o/r", "--head", SHA, "--merge"])
    out = capsys.readouterr()
    assert code == 75 and not merged
    assert "deferred: waits for o/r#7" in out.err
