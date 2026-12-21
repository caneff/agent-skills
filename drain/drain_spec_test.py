"""Tests for `drain` driving a spec: its slices one at a time into `spec-<n>`. The seam and
the sandbox: `drain/drain_sandbox.py`.
"""

from pathlib import Path

import pytest
from drain_sandbox import SPEC
from drain_seam_extra_test import extra_env, extra_judge_runs, set_extra
from drain_testlib import AT_HEAD, handed

READY_TO_FINISH = "spec: #1 every slice has landed: ready for its finish"


def order(result, *marks):
    """`marks` in the order their lines come out of drain, one per line that starts with one."""
    return [m for x in result.stdout.splitlines() for m in marks if x.startswith(m)]


def merged_into(sb):
    return sb.state().get("merged_into", [])


def on_origin(sb, ref):
    """The files of `ref` as origin has them."""
    sb.git(sb.repo, "fetch", "-q", "origin")
    return sb.git(sb.repo, "ls-tree", "--name-only", f"origin/{ref}").splitlines()


def spec_prompts(sb):
    return [c for c in sb.herdr_calls() if "/implement-spec " in " ".join(c)]


def test_a_two_slice_spec_is_built_and_merged_into_its_branch_one_slice_after_the_other(
    sb,
):
    sb.spec_state()
    r = sb.drain("--anchor", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]
    marks = (
        "bundle started: #2",
        "bundle ended: #2  merged",
        "bundle started: #3",
        "bundle ended: #3  merged",
        READY_TO_FINISH,
    )
    assert order(r, *marks) == list(marks), r.stdout
    assert "work-2.txt" in on_origin(sb, "implement-3"), "built on the first slice"
    assert "work-2.txt" not in on_origin(sb, "main")
    issues = sb.state()["issues"]
    assert [i["state"] for i in issues.values()] == ["open"] * 3
    assert "in-progress" in issues["1"]["labels"]
    assert f"specs:\n  #1  {READY_TO_FINISH.removeprefix('spec: #1 ')}" in r.stdout
    assert spec_prompts(sb) == []
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]


def test_a_slices_question_is_a_stuck_ticket_and_starts_no_later_slice(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"FAIL_TICKETS": "2"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "idle with no PR" in handed(sb, 2)
    assert "ready-for-human" in sb.labels(2)
    assert "in-progress" in sb.labels(1), "the spec stays drain's to resume"
    assert sb.handed_comment(1) == []
    assert "spec: #1 slice #2 is ready-for-human" in r.stdout


def test_a_slice_drain_handed_over_and_chris_landed_lets_the_next_one_start(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", env={"FAIL_TICKETS": "2"})
    st = sb.raw_state()
    st["merged_prs"] = {"spec-1": ["Closes #2"]}
    sb.save(st)
    sb.drain("--once")
    assert merged_into(sb) == [["103", "spec-1"]]


@pytest.mark.parametrize("label", ["needs-info", "needs-triage"])
def test_a_slice_that_is_not_ready_for_agent_starts_no_worker(sb, label):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = [label]
    sb.save(st)
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "ready for its finish" not in r.stdout
    assert any(
        x.startswith("spec: #1 ") and "#3 is" in x for x in r.stdout.splitlines()
    ), r.stdout


def test_a_needs_info_slice_holds_a_ready_one_behind_it(sb):
    sb.spec_state(slices=(2, 3, 4))
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = ["needs-info"]
    sb.save(st)
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert "spec: #1 slice #3 is needs-info" in r.stdout


@pytest.mark.parametrize("argv", [(), ("--anchor", "1")])
def test_a_drain_run_again_after_the_first_slice_merged_starts_the_second(sb, argv):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]]
    r = sb.drain(*argv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


@pytest.mark.parametrize("spec", [1, 9])  # 9: its slices are the older claims
def test_a_drain_that_stopped_with_a_slice_in_flight_resumes_that_slice(sb, spec):
    sb.write_state({spec: SPEC, 2: {"parent": spec}, 3: {"parent": spec}})
    # the look at the worker fails until the drain gives up: the slice's PR is left open
    r = sb.drain("--anchor", str(spec), env={"FAIL_PR_LIST": "1"})
    assert merged_into(sb) == [], r.stdout
    st = sb.raw_state()
    st["issues"]["2"]["labels"] = ["in-progress"]
    st["comments"] = [c for c in st["comments"] if "could not land" not in c[1]]
    sb.save(st)
    sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["3"]]
    assert merged_into(sb) == [["102", f"spec-{spec}"], ["103", f"spec-{spec}"]]


def test_a_slice_claimed_by_another_session_starts_none_past_it(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once")
    st = sb.raw_state()
    st["issues"]["3"]["labels"] = ["in-progress"]
    sb.save(st)
    r = sb.drain()
    assert len(sb.dispatch_runs()) == 1
    assert "spec: #1 slice #3 is claimed by another session" in r.stdout


def test_a_slice_pr_opened_against_the_default_branch_is_not_merged(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"PR_BASE": "main"})
    assert merged_into(sb) == [] and "merged" not in sb.state()
    assert "targets main, not spec-1" in handed(sb, 2)
    assert "work-2.txt" not in on_origin(sb, "spec-1"), r.stdout


@pytest.mark.parametrize(
    ("env", "why"),
    [
        ({"NO_ANCHOR": "1"}, "does not close the anchor #2"),
        ({"DOOR": ""}, "no bare `Door: two-way`"),
    ],
)
def test_a_slice_pr_body_missing_a_field_is_not_merged(sb, env, why):
    sb.spec_state()
    sb.drain("--anchor", "1", env=env)
    assert merged_into(sb) == []
    assert why in handed(sb, 2)


def test_a_one_way_slice_merges_into_the_spec_branch(sb):
    sb.spec_state()
    sb.drain("--anchor", "1", "--once", env={"DOOR": "Door: one-way: data deleted"})
    assert merged_into(sb) == [["102", "spec-1"]]


def test_a_slice_blocked_by_the_one_before_it_starts_once_that_has_landed(sb):
    sb.spec_state(
        slices=(),
        extra={2: {"parent": 1}, 3: {"parent": 1, "body": "## Blocked by\n\n- #2\n"}},
    )
    sb.drain("--anchor", "1")
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


def test_a_slice_is_its_own_bundle_whatever_else_is_ready(sb):
    sb.spec_state(extra={5: {}})
    sb.drain("--anchor", "1", "--once", env={"TAKE": "5"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert sb.chooser_runs() == []


def test_a_slice_a_plain_ticket_blocks_starts_after_that_ticket_lands(sb):
    sb.spec_state(
        slices=(),
        extra={
            2: {"parent": 1},
            3: {"parent": 1, "body": "## Blocked by\n\n- #5\n"},
            5: {},
        },
    )
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["5"], ["3"]], r.stdout
    assert "spec: #1 spec with no dispatchable slice: #3 blocked by #5" in r.stdout


@pytest.mark.parametrize("moved", [{}, {"RESET_TO_OLD": "1"}])
def test_a_slices_green_worker_run_at_its_head_is_the_merges_run(sb, moved):
    sb.set_seam('echo full >> "$SEAM_LOG"')
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "main's tip")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once", env={"SEAM_AT": AT_HEAD, **moved})
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == []


def test_a_slice_with_no_green_run_at_its_head_runs_once_on_the_spec_branch(sb):
    sb.set_seam('ls | grep work- | xargs echo >> "$SEAM_LOG"')
    sb.spec_state()
    # each slice is built one commit behind, so #3's head lacks #2's work
    sb.drain("--anchor", "1", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["work-2.txt", "work-2.txt work-3.txt"]


def declare(sb, line):
    """Add `line` to main's seam section."""
    with Path(sb.repo, "AGENTS.md").open("a") as f:
        f.write(line + "\n")
    sb.git(sb.repo, "commit", "-qam", "declare")
    sb.git(sb.repo, "push", "-q", "origin", "main")


def test_a_slice_under_a_declared_slice_scope_owes_no_extra_run(sb):
    set_extra(sb)
    declare(sb, "- **Slice**: `true`")
    sb.spec_state()
    env = extra_env(SEAM_AT=AT_HEAD)
    r = sb.drain("--anchor", "1", "--once", env=env)
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == [] and extra_judge_runs(sb) == []


def test_a_slice_in_a_repo_whose_ci_runs_the_seam_is_not_rerun(sb):
    sb.set_seam('echo full >> "$SEAM_LOG"')
    declare(sb, "- **CI**: runs the seam on PRs into spec-<p>")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == []


def test_a_slice_merge_deploys_nothing(sb):
    sb.set_seam("true")
    declare(sb, "- **Deploy**: `echo deployed`")
    sb.spec_state()
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]]
    assert "deploy" not in r.stdout


def test_a_one_slice_spec_lands_on_main_with_its_closing_check_and_closes(sb):
    sb.spec_state(slices=(2,))
    r = sb.drain("--anchor", "1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert merged_into(sb) == []
    assert [m[0] for m in sb.state()["merged"]] == [[2, 1]]
    (check,) = [
        b for n, b in sb.state()["comments"] if n == "2" and "## Closing check" in b
    ]
    assert "only slice of spec #1" in check and "agent-status" not in check
    assert [i["state"] for i in sb.state()["issues"].values()] == ["closed"] * 2
    assert "ready for its finish" not in r.stdout


def test_a_one_slice_pr_that_does_not_close_its_spec_is_not_merged(sb):
    sb.spec_state(slices=(2,))
    sb.drain("--anchor", "1", env={"NO_SPEC_CLOSE": "1"})
    assert "merged" not in sb.state()
    assert "does not close spec #1" in handed(sb, 2)


def test_a_deferred_slice_holds_the_next_until_it_lands(sb):
    left = sb.tmp / "defers"
    left.write_text("x\n")
    sb.set_seam(
        f"if test -e work-2.txt && test -s {left}; then echo later; : > {left}; exit 75; fi"
    )
    sb.spec_state(extra={5: {}})
    r = sb.drain()
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"], ["5"], ["3"]], r.stdout
    assert merged_into(sb) == [["102", "spec-1"], ["103", "spec-1"]]


def test_a_slice_whose_dispatch_could_not_read_github_does_not_loop_or_skip_ahead(sb):
    sb.spec_state()
    r = sb.drain(env={"READ_FAIL_TICKETS": "2"})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    assert r.returncode == 1
    assert "stopped: every ready ticket's dispatch could not read GitHub" in r.stdout
    assert "nothing to drain" not in r.stdout


def test_a_claimed_spec_branch_refusal_claims_nothing(sb):
    sb.spec_state()
    r = sb.drain("--anchor", "1", env={"BRANCH_REFUSE": "1"})
    assert r.returncode == 1
    assert "stopped: implement-dispatch --branch-only refused:" in r.stdout
    assert sb.labels(1) == ["ready-for-agent", "spec"]
    assert any(
        "drain anchor withdrawn" in b for n, b in sb.state()["comments"] if n == "1"
    )
