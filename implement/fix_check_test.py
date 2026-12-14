"""The merge check, `fix-check.sh <n>`: which branch it reads and which review
it asks for (a rebased branch, a slice, a spec's integration branch, the
primary checkout), and the GitHub reads under it.

Seam: the real script, run from a linked worktree of a throwaway repo whose
`origin` is a bare clone, with a fake `gh` on PATH and the review cache under
a fake HOME (`fix_check_testlib.py`). Every refusal case also asserts the
message names its cause, so a refusal for another reason (a missing file, a
failed setup) does not pass for the one under test (`AGENTS.md` § Recurring
defect classes, class 3).

Each case builds its own throwaway world under pytest's temp dir.
"""
# ruff: noqa: F811 (a test takes an imported fixture by name)

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fix_check
import tracker
from fix_check_testlib import (  # noqa: F401 (fixtures are taken by name)
    CHECK,
    age,
    assert_fix_check,
    disputed,
    fixed,
    make_world,
    world,
)


@pytest.fixture
def rebased(make_world):
    """A rebase after the review wave moves every committer date past the
    sidecars, and the sidecars must still read as this dispatch's: the branch
    is dated by author time."""
    w = make_world(author_date=time.time() - 3600)
    w.findings(standards=["S1"])
    written = time.time() - 1800  # after the commits were authored, before the rebase
    for sidecar in Path(w.reviews).iterdir():
        os.utime(sidecar, (written, written))
    w.commit(w.primary, "moved-on")
    w.git(w.primary, "push", "-q", "origin", "main")
    w.git(w.work, "fetch", "-q", "origin")
    w.git(w.work, "rebase", "-q", "origin/main")
    committed = int(w.git(w.work, "log", "origin/main..HEAD", "--format=%ct", "-1"))
    assert committed > written, (
        "setup: the rebase did not move the committer date past the sidecars"
    )
    new_fix = w.git(w.work, "log", "origin/main..HEAD", "--format=%H", "--grep=^fix$")
    w.dispositions(fixed("S1", new_fix))
    os.utime(Path(w.reviews) / "dispositions-5.jsonl", (written + 60, written + 60))
    return w


def test_a_rebase_after_the_review_wave_leaves_the_sidecars_fresh(rebased):
    assert_fix_check(rebased, 0, "1 findings")


def test_sidecars_older_than_the_branchs_authored_commits_are_still_an_earlier_dispatchs(
    rebased,
):
    age(
        rebased, ("findings-standards-5.jsonl", "findings-standards-5.done"), 10 * 86400
    )
    assert_fix_check(
        rebased, 1, "findings-standards-5.jsonl is older than the first commit"
    )


# A slice of a spec run is reviewed once on its integration branch, so its own
# branch runs no wave. The skip is read from the base dispatch recorded, never from the
# missing dispositions file (defect class 1).


def test_a_base_recorded_for_another_ticket_excuses_nothing(world):
    world.git(world.primary, "config", "branch.implement-6.base", "spec-3")
    assert_fix_check(world, 1, "dispositions-5.jsonl is missing")


def test_a_recorded_base_that_is_no_spec_p_keeps_the_review_check(world):
    world.git(world.primary, "config", "branch.implement-6.base", "spec-3")
    world.git(world.primary, "config", "branch.implement-5.base", "main")
    assert_fix_check(world, 1, "dispositions-5.jsonl is missing")


def test_a_recorded_spec_3_with_no_origin_spec_3_is_no_live_slice_a_stale_or_hand_set_key(
    world,
):
    world.git(world.primary, "config", "branch.implement-5.base", "spec-3")
    assert_fix_check(world, 1, "origin/spec-3 does not exist")


@pytest.fixture
def slice_world(world):
    world.git(world.primary, "config", "branch.implement-5.base", "spec-3")
    world.git(world.primary, "push", "-q", "origin", "main:spec-3")
    world.git(world.primary, "fetch", "-q", "origin")
    return world


def test_a_slice_of_spec_3_needs_no_review_sidecars_and_no_dispositions(slice_world):
    assert_fix_check(slice_world, 0, "slice of spec-3, no review wave")


def test_before_its_pr_exists_the_slice_says_its_base_is_checked_at_the_merge(
    slice_world,
):
    assert_fix_check(slice_world, 0, "no open PR from implement-5 yet")


# fix-check passes a slice with no review, so a slice PR opened against main
# would land there unreviewed; the base GitHub holds is read, not the one dispatch meant.
def test_a_slice_pr_into_its_spec_3_passes(slice_world):
    slice_world.prs = [(40, "spec-3")]
    slice_world.write_gh()
    assert_fix_check(slice_world, 0, "PR #40 into spec-3")


def test_a_slice_pr_opened_against_main_is_refused_before_the_merge(slice_world):
    slice_world.prs = [(40, "main")]
    slice_world.write_gh()
    assert_fix_check(slice_world, 1, "PR #40 from implement-5 targets main, not spec-3")


def test_a_gh_that_cannot_list_the_slices_pr_is_the_environments_exit_2(slice_world):
    slice_world.prs = None
    slice_world.write_gh()
    assert_fix_check(slice_world, 2, "gh: no network")


def test_a_recorded_base_git_cannot_read_is_the_environments_exit_2_never_an_ordinary_ticket(
    slice_world,
):
    real_git = shutil.which("git", path=os.environ["PATH"])
    with (Path(slice_world.bin) / "git").open("w") as fh:
        fh.write(
            "#!/usr/bin/env bash\n"
            'if [ "$1 $2" = "config --get" ]; then echo "bad config line 9" >&2; exit 3; fi\n'
            f'exec {real_git} "$@"\n'
        )
    (Path(slice_world.bin) / "git").chmod(0o755)
    assert_fix_check(slice_world, 2, "bad config line 9")


def test_a_slice_head_that_was_never_pushed_is_still_no_pr_head(slice_world):
    assert_fix_check(
        slice_world, 2, "origin/implement-5", slice_world.primary, "origin/implement-5"
    )


def test_the_controllers_origin_implement_5_reads_the_same_recorded_base(slice_world):
    slice_world.git(slice_world.work, "push", "-q", "origin", "implement-5")
    assert_fix_check(
        slice_world, 0, "slice of spec-3", slice_world.primary, "origin/implement-5"
    )


# The spec is reviewed once on its integration branch `spec-<p>`, and the
# merge check is keyed on the spec number: one disposition per finding of
# that review, every `fixed` sha on `spec-<p>` past main. The branch holds a
# landed slice that closes #4, as a slice's squash merge into `spec-3` does.
@pytest.fixture
def spec_world(make_world):
    w = make_world(ticket=3, branch="spec-3")
    w.commit(w.work, "slice-4", "slice 4 (#40)\n\nCloses #4")
    w.git(w.work, "push", "-q", "origin", "spec-3")
    w.git(w.primary, "fetch", "-q", "origin")
    w.findings(standards=["S1"], spec=["P1"])
    return w


def test_a_spec_review_with_an_undisposed_finding_is_refused_keyed_on_the_spec_number(
    spec_world,
):
    spec_world.dispositions(fixed("S1", spec_world.fix_sha))
    assert_fix_check(
        spec_world, 1, "no disposition for P1", spec_world.primary, "origin/spec-3"
    )


def test_a_fixed_sha_that_is_no_commit_on_spec_3_is_refused(spec_world):
    w = spec_world
    w.git(w.primary, "checkout", "-q", "-b", "elsewhere")
    stray = w.commit(w.primary, "stray")
    w.git(w.primary, "checkout", "-q", "main")
    w.dispositions(fixed("S1", stray), disputed("P1"))
    assert_fix_check(
        w,
        1,
        f"S1: fixed sha {stray} is not a hex commit on origin/spec-3",
        w.primary,
        "origin/spec-3",
    )


def test_a_finding_moved_onto_a_slice_the_integration_pr_closes_passes(spec_world):
    # #1700: a slice filed mid-run is the finding's home, and the integration PR closes it on merge.
    w = spec_world
    w.dispositions(
        fixed("S1", w.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 4}
    )
    w.tickets = {4: "OPEN"}
    w.write_gh()
    assert_fix_check(w, 0, "2 findings", w.primary, "origin/spec-3")


def test_a_finding_moved_onto_a_slice_the_pr_closes_that_is_already_closed_is_refused(
    spec_world,
):
    w = spec_world
    w.dispositions(
        fixed("S1", w.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 4}
    )
    w.tickets = {4: "CLOSED"}
    w.write_gh()
    assert_fix_check(w, 1, "P1: moved ticket #4 is CLOSED", w.primary, "origin/spec-3")


def test_a_finding_moved_onto_the_spec_itself_is_refused(spec_world):
    w = spec_world
    w.dispositions(
        fixed("S1", w.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 3}
    )
    assert_fix_check(
        w,
        1,
        "P1: moved ticket #3 is the ticket this review is of",
        w.primary,
        "origin/spec-3",
    )


def test_a_spec_review_with_every_finding_disposed_passes_on_origin_spec_3(spec_world):
    w = spec_world
    w.dispositions(fixed("S1", w.fix_sha), disputed("P1"))
    assert_fix_check(w, 0, "2 findings, each disposed once", w.primary, "origin/spec-3")


# From the primary checkout, as the controller runs it: the branch is named, never HEAD.
@pytest.fixture
def s1_world(world):
    world.findings(standards=["S1"])
    world.dispositions(fixed("S1", world.fix_sha))
    return world


def test_the_primary_checkout_resolves_the_branch_not_its_own_head(s1_world):
    code, out = s1_world.run(s1_world.primary)
    assert code == 0, f"got {code}: {out}"


def test_a_branch_that_was_never_pushed_is_no_pr_head_the_environment_cannot_answer(
    s1_world,
):
    assert_fix_check(
        s1_world, 2, "origin/implement-5", s1_world.primary, "origin/implement-5"
    )


def test_the_pushed_head_named_as_the_controller_names_it_passes(s1_world):
    s1_world.git(s1_world.work, "push", "-q", "origin", "implement-5")
    code, out = s1_world.run(s1_world.primary, "origin/implement-5")
    assert code == 0, f"got {code}: {out}"


def test_no_ticket_number_is_a_usage_error(world):
    done = subprocess.run(
        ["bash", CHECK], cwd=world.work, env=world.env, capture_output=True, text=True
    )
    assert done.returncode == 2 and "usage" in done.stderr, (
        f"got {done.returncode}: {done.stderr}"
    )


# -- the GitHub reads, over the issue module's in-memory adapter (#1786) -------


def test_the_slice_prs_and_moved_state_read_through_the_tracker(monkeypatch):
    t = tracker.MemoryTracker(
        [{"number": 77, "state": "closed", "labels": []}],
        prs=[{"number": 40, "url": "u", "head": "implement-5", "base": "spec-3"}],
    )
    monkeypatch.setattr(fix_check, "tracker", lambda: t)
    assert fix_check.slice_prs(5) == [("40", "spec-3")]
    assert fix_check.slice_prs(6) == []
    assert fix_check.moved_state(77) == "CLOSED"


def test_a_tracker_that_cannot_answer_is_unanswerable_never_an_empty_answer(
    monkeypatch,
):
    t = tracker.MemoryTracker(broken={"open_prs": "gh down", "issue": "gh down"})
    monkeypatch.setattr(fix_check, "tracker", lambda: t)
    with pytest.raises(fix_check.Unanswerable, match="gh down"):
        fix_check.slice_prs(5)
    with pytest.raises(fix_check.Unanswerable, match="`gh issue view 77` failed"):
        fix_check.moved_state(77)
