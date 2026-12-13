"""Tests for `drain`: the skip of a run the worker already made. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import subprocess
import sys
from pathlib import Path

import drain_seam
import pytest
from drain_sandbox import DRAIN, HERE, write
from drain_testlib import (
    AT_HEAD,
    SKIPPED,
    defer_seam,
    deferred_notes,
    pr_comments,
)


def mover(sb):
    """A second clone of origin on main, the way another merge moves main
    without drain's own checkout seeing it before its fetch."""
    path = str(Path(sb.tmp, "mover"))
    sb.git(sb.tmp, "clone", "-q", "-b", "main", sb.origin, path)
    return path


def move_main(path):
    for args in (
        ["commit", "-q", "--allow-empty", "-m", "moved"],
        ["push", "-q", "origin", "HEAD:main"],
    ):
        subprocess.run(["git", "-C", path, *args], check=True, capture_output=True)


def test_a_head_the_worker_ran_on_with_main_in_it_skips_the_rerun_and_says_so_on_the_pr(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    st = sb.state()
    assert [m[0] for m in st["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []
    head, main = (
        st["prs"]["implement-1"]["head"],
        sb.git(sb.repo, "rev-parse", "origin/main"),
    )
    assert pr_comments(sb) == [
        f"{SKIPPED}: origin/main {main} is in the head {head}, worker's run at {head}"
    ]


@pytest.mark.parametrize(
    "env",
    [
        {"SEAM_AT": "Seam run at: " + "0" * 40},  # the worker's run was on another sha
        {"SEAM_AT": AT_HEAD + "\nSeam run at: " + "0" * 40},  # two lines that disagree
        {
            "SEAM_AT": AT_HEAD,
            "PR_AGENTS": '## End-to-end seam\n\n- **Seam**: `echo pr >> "$SEAM_LOG"`\n',
        },
        {},  # a body with no line
    ],
)
def test_anything_short_of_all_three_checks_reruns(sb, env):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env=env)
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_body_saying_the_seam_deferred_gets_no_skip_and_drains_own_run_defers_it(
    sb,
):
    # #2038: a worker whose run exited 75 writes this in place of `Seam run at:`
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"SEAM_AT": "Seam deferred at: {head} | obs: streaming"})
    assert "merged" not in sb.state(), r.stdout
    assert deferred_notes(sb) == ["deferred: obs: streaming"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_main_moved_since_drains_last_look_reruns_though_the_seam_section_is_the_same(
    sb,
):
    # Another clone moves main, touching no AGENTS.md: only the ancestor
    # check, read after drain's own fetch, sees it.
    other = mover(sb)
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.git(other, "pull", "-q", "origin", "main")
    move_main(other)
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]
    assert not [b for b in pr_comments(sb) if b.startswith(SKIPPED)]


def test_a_seam_section_that_declares_no_command_merges_nothing_even_with_the_line(sb):
    sb.write_state({1: {}})
    write(
        str(Path(sb.repo, "AGENTS.md")),
        "## End-to-end seam\n\n- **Blind to**: the live editor\n",
    )
    sb.git(sb.repo, "commit", "-qam", "no command")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert "merged" not in sb.state()
    assert "declares no per-change command" in sb.handed_comment(1)[0]


def test_main_moving_after_a_skip_is_checked_again_before_the_merge(sb):
    other = mover(sb)
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.git(other, "pull", "-q", "origin", "main")
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD, "MOVE_ON_COMMENT": other})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == [
        "run"
    ]  # main moved off the head: the second check runs it


def test_main_moving_during_a_rerun_is_checked_again_before_the_merge(sb):
    other = mover(sb)
    sb.write_state({1: {}})
    flag = str(Path(sb.tmp, "moved-once"))
    sb.set_seam(
        f'echo run >> "$SEAM_LOG"; test -e {flag} || {{ touch {flag}; '
        f"git -C {other} commit -q --allow-empty -m moved && git -C {other} push -q origin HEAD:main; }}"
    )
    sb.git(other, "pull", "-q", "origin", "main")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run", "run"]


def test_a_skip_comment_that_cannot_be_posted_reruns_rather_than_merge_unrecorded(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD, "PR_COMMENT_FAIL": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]


@pytest.mark.parametrize(
    "asked, runs", [(None, "4"), ("32", "4"), ("2", "2"), ("x", "4")]
)
def test_a_rerun_gets_tests_jobs_capped_and_never_raised(sb, asked, runs):
    sb.write_state({1: {}})
    sb.set_seam('echo "jobs=$TESTS_JOBS" >> "$SEAM_LOG"')
    env = {k: v for k, v in sb.drain_env().items() if k != "TESTS_JOBS"}
    if asked:
        env["TESTS_JOBS"] = asked
    subprocess.run(
        [sys.executable, DRAIN, "--repo", sb.repo, "--once"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert sb.seam_runs() == [f"jobs={runs}"]


def test_drains_cap_is_the_one_tests_all_sh_gives_a_linked_worktree():
    with Path(HERE, "..", "tests", "all.sh").open() as f:
        assert f"\nlinked_cap={drain_seam.SEAM_JOBS}\n" in f.read()


# --- #2303: smaller absent-answer and dead-promise fixes ---------------------------------------

SHA40 = "a" * 40


@pytest.mark.parametrize(
    "body, expected",
    [
        (f"Seam run at: {SHA40}", SHA40),
        (f"Seam run at: {SHA40}\nSeam run at: {SHA40}", SHA40),
        (f"Seam run at: {SHA40}\nSeam run at: abc1234", None),
        (f"Seam run at: abc1234\nSeam run at: {SHA40}", None),
        (f"Seam run at: {SHA40} (green)", None),
        (f"Seam run at: {SHA40}\nSeam run at: {'b' * 40}", None),
        ("no line", None),
    ],
)
def test_a_seam_run_line_that_is_not_a_bare_full_sha_keeps_the_rerun_2303(
    d, body, expected
):
    assert drain_seam.worker_ran_on(body) == expected
