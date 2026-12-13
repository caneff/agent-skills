"""The controller's seat, and the core room declared jobs leave."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
import seat_box
from loop_testlib import NO_JOB, in_flight_clumps, make_workspace, run_in


def git_stub(
    branch="main", git_dir="/repo/.git", common_dir="/repo/.git", head="origin/main"
):
    """Stands in for `git` as the seat check calls it: one answer per
    question, so a test can move exactly one of them."""
    answers = {
        ("rev-parse", "--absolute-git-dir"): git_dir,
        ("rev-parse", "--git-common-dir"): common_dir,
        ("branch", "--show-current"): branch,
        ("symbolic-ref", "--short", "refs/remotes/origin/HEAD"): head,
    }

    def run(args):
        return answers[tuple(args)]

    run.default = lambda: head
    return run


def seat(run):
    """`seat_box.seat` with the default branch the stub answers
    (`git_stub`'s `head`)."""
    default = getattr(run, "default", None) or seat_box.origin_default
    return seat_box.seat(run, default=default)


def test_seat_accepts_a_primary_checkout_on_its_default_branch():
    assert seat(git_stub()) == "main"


def test_seat_accepts_a_default_branch_that_is_not_main():
    assert seat(git_stub(branch="trunk", head="origin/trunk")) == "trunk"


def test_seat_refuses_a_worktree_and_says_why():
    run = git_stub(git_dir="/repo/.git/worktrees/implement-893")
    with pytest.raises(holds_mod.LoopError) as exc:
        seat(run)
    assert "worktree" in str(exc.value)
    assert "worker" in str(exc.value)


def test_seat_accepts_a_spec_run_worktree_and_says_so():
    # `implement-dispatch --spec <n>` starts the spec run in
    # `.claude/worktrees/spec-<n>`, a linked worktree on branch `spec-<n>`.
    run = git_stub(branch="spec-1262", git_dir="/repo/.git/worktrees/spec-1262")
    got = seat(run)
    assert got.startswith("spec-1262"), got
    assert "spec" in got.split("spec-1262", 1)[1], got


@pytest.mark.parametrize(
    "branch", ["spec-", "spec-12x", "myspec-12", "implement-12", ""]
)
def test_seat_still_refuses_a_worktree_whose_branch_only_looks_like_a_spec(branch):
    run = git_stub(branch=branch, git_dir="/repo/.git/worktrees/implement-12")
    with pytest.raises(holds_mod.LoopError) as exc:
        seat(run)
    assert "worktree" in str(exc.value)


def test_seat_refuses_an_integration_branch_in_the_primary_checkout():
    # The exception is for the linked worktree `--spec` makes; an integration
    # branch on the primary checkout is still not the default branch.
    with pytest.raises(holds_mod.LoopError) as exc:
        seat(git_stub(branch="spec-1262"))
    assert "spec-1262" in str(exc.value) and "main" in str(exc.value)


def test_seat_refuses_a_branch_that_is_not_the_default():
    with pytest.raises(holds_mod.LoopError) as exc:
        seat(git_stub(branch="implement-893"))
    assert "implement-893" in str(exc.value) and "main" in str(exc.value)


def test_seat_refuses_a_detached_head():
    with pytest.raises(holds_mod.LoopError) as exc:
        seat(git_stub(branch=""))
    assert "detached" in str(exc.value)


def test_a_declared_heavy_job_holds_the_free_slots():
    state = seat_box.core_room(
        2, in_flight_clumps(job={"state": "running", "cores": 8}, other=NO_JOB)
    )
    assert state["room"] == 0, state
    line = seat_box.render_cores(state, 2)
    assert "#351" in line and "8" in line, line


def test_a_run_whose_workers_all_declared_none_has_every_free_slot():
    state = seat_box.core_room(2, in_flight_clumps(job=NO_JOB, other=NO_JOB))
    assert state["room"] == 2, state
    assert seat_box.render_cores(state, 2) == "", state


def test_a_finished_job_stops_holding_its_slots():
    state = seat_box.core_room(
        2, in_flight_clumps(job={"state": "done", "cores": 0}, other=NO_JOB)
    )
    assert state["room"] == 2, state


def test_a_declaration_charges_only_the_cores_past_its_own_slot():
    state = seat_box.core_room(
        3, in_flight_clumps(job={"state": "running", "cores": 2}, other=NO_JOB)
    )
    assert state["room"] == 2, state


def test_a_live_clump_with_no_job_on_record_is_refused_by_name():
    """Silence is not zero: the reader obeys the rule the skill states, so a
    worker nobody recorded cannot be charged as if it declared none."""
    with pytest.raises(holds_mod.LoopError) as exc:
        seat_box.core_room(2, in_flight_clumps(job=None, other=NO_JOB))
    assert "#351" in str(exc.value)
    assert "#412" not in str(exc.value)
    assert "runfile.py job" in str(exc.value)


@pytest.mark.parametrize(
    "record",
    [
        {"state": "running", "cores": 0},
        {"state": "running", "cores": "8"},
        {"state": "spinning", "cores": 1},
        {"state": "running", "cores": True},
        "8",
    ],
)
def test_a_job_record_that_is_not_one_is_refused(record):
    with pytest.raises(holds_mod.LoopError) as exc:
        seat_box.core_room(2, in_flight_clumps(job=record, other=NO_JOB))
    assert "#351" in str(exc.value)


def test_origin_default_reads_the_repo_it_is_given_and_never_assumes_main(tmp):
    work = make_workspace(tmp, [], default="trunk")
    assert seat_box.origin_default(work) == "origin/trunk"
    run_in(work, "git", "remote", "set-head", "origin", "-d")
    with pytest.raises(holds_mod.LoopError) as exc:
        seat_box.origin_default(work)
    assert "git remote set-head origin -a" in str(exc.value)


def test_a_leaked_git_dir_does_not_repoint_the_loops_git(tmp, monkeypatch):
    work = make_workspace(tmp, [], default="trunk")
    want = run_in(work, "git", "branch", "--show-current").strip()
    other = str(Path(tmp, "other"))
    run_in(tmp, "git", "init", "-q", "-b", "elsewhere", other)
    monkeypatch.setenv("GIT_DIR", str(Path(other, ".git")))
    assert want != "elsewhere"
    assert seat_box.git(["branch", "--show-current"], cwd=work).strip() == want
