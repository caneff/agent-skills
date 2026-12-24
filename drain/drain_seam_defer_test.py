"""Tests for `drain`: a run that defers the PR. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import fcntl
import subprocess
import sys
from pathlib import Path

import drain_seam
import pytest
from drain_sandbox import DRAIN, HERE, read, write
from drain_testlib import (
    AT_HEAD,
    defer_seam,
    deferred_notes,
    pr_comments,
)


def test_a_red_seam_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.set_seam("false")
    sb.drain("--once")
    assert "merged" not in sb.state()
    assert "seam `false` failed" in sb.handed_comment(1)[0]


def test_a_deferred_seam_leaves_the_pr_open_and_the_drain_merges_it_once_the_queue_is_empty(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--max", "9")
    assert r.returncode == 0, r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3], [1]], r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "3"]
    assert sb.handed_comment(1) == [] and "ready-for-human" not in sb.labels(1)
    assert not sb.prompts()
    assert deferred_notes(sb) == ["deferred: obs: streaming"]
    assert (
        "\ndeferred:\n" not in r.stdout
    )  # merged since: the summary lists no deferred PR
    assert ended(sb, r) == ["#1  deferred:", "#2  merged", "#3  merged", "#1  merged"]


def ended(sb, r):
    """Each `bundle ended:` line cut to its tickets and its outcome."""
    return [
        " ".join(x.removeprefix("bundle ended: ").split(" ")[:3])
        for x in sb.ended_lines(r)
    ]


def defer_trees(sb, *tickets, cleared_by_3=None):
    """A seam that defers every PR whose tree holds a file `work-<n>.txt` of `tickets` for as
    long as `<tmp>/hold-<n>` exists; the run on #3's PR ends the hold on `cleared_by_3`."""
    holds = {n: Path(sb.tmp, f"hold-{n}") for n in tickets}
    for hold in holds.values():
        hold.touch()
    steps = [
        f"if test -e work-{n}.txt && test -e {hold}; then echo busy {n}; exit 75; fi"
        for n, hold in holds.items()
    ]
    if cleared_by_3:
        steps.append(f"if test -e work-3.txt; then rm {holds[cleared_by_3]}; fi")
    sb.set_seam("; ".join(steps))


def test_a_deferred_pr_is_rechecked_once_after_the_queue_and_not_per_bundle_3243(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "recording", "a third")
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert ended(sb, r) == [
        "#1  deferred:",
        "#2  merged",
        "#3  merged",
        "#1  deferred:",
    ]
    assert "deferred:\n  #1  https://example.test/pull/101  obs: recording" in r.stdout
    assert deferred_notes(sb) == ["deferred: obs: recording"], "one note, brought up"


def test_with_only_deferrals_no_pr_is_rechecked_3243(sb):
    sb.write_state({1: {}, 2: {}})
    defer_trees(sb, 1, 2)
    r = sb.drain()
    assert ended(sb, r) == ["#1  deferred:", "#2  deferred:"]
    assert "deferred:\n  #1 " in r.stdout and "\n  #2 " in r.stdout


def test_a_recheck_that_merges_owes_the_deferred_prs_left_one_more_3243(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_trees(sb, 1, 2, cleared_by_3=2)
    r = sb.drain()
    assert ended(sb, r) == [
        "#1  deferred:",
        "#2  deferred:",
        "#3  merged",
        "#1  deferred:",
        "#2  merged",
        "#1  deferred:",
    ], r.stdout


def test_a_ticket_a_recheck_unblocks_is_worked_before_the_next_recheck_3243(sb):
    # #4 waits on #1; #1 and #2 defer, and #3's merge clears #1's cause alone.
    sb.write_state(
        {1: {}, 2: {}, 3: {}, 4: {"body": "## Blocked by\n\n- #1\n"}},
    )
    defer_trees(sb, 1, 2, cleared_by_3=1)
    r = sb.drain()
    assert ended(sb, r) == [
        "#1  deferred:",
        "#2  deferred:",
        "#3  merged",
        "#1  merged",
        "#4  merged",
        "#2  deferred:",
    ], r.stdout


def test_a_drain_left_with_only_a_deferred_pr_ends_naming_it_and_the_next_drain_merges_it(
    sb,
):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "deferred:\n  #1  https://example.test/pull/101  obs: streaming" in r.stdout
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    r = sb.drain()
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert len(sb.dispatch_runs()) == 1
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


def test_a_deferral_counts_toward_no_limit_so_the_rest_of_the_queue_is_still_worked(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "streaming", "streaming")
    r = sb.drain("--max", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3]], r.stdout
    assert "ended: --max 2 reached" in r.stdout


def test_a_seam_that_defers_saying_nothing_is_noted_as_such_not_with_drains_own_lines(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam("test -e work-1.txt && exit 75; true")
    sb.drain("--once")
    assert deferred_notes(sb) == ["deferred: the seam exited 75 with no output"]


@pytest.mark.parametrize("code", [1, 74, 76])
def test_any_other_seam_exit_is_still_a_failed_build_with_no_deferred_note(sb, code):
    sb.write_state({1: {}})
    sb.set_seam(f"echo nope; exit {code}")
    r = sb.drain("--once")
    assert "merged" not in sb.state()
    assert sb.handed_comment(1) and deferred_notes(sb) == []
    assert "deferred" not in r.stdout


def test_a_deferred_note_that_cannot_be_posted_still_defers_and_says_so(sb):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"PR_COMMENT_FAIL": "1"})
    assert sb.handed_comment(1) == [] and "merged" not in sb.state()
    [line] = sb.ended_lines(r)
    assert line.startswith(
        "bundle ended: #1  deferred: obs: streaming (note not posted: "
    )
    assert line.endswith("fake gh: pr comment refused)")


def test_the_seam_runs_on_the_pr_merged_into_current_main(sb):
    # The PR is built on the commit before main's tip: `tip` comes from
    # main, `work-1.txt` from the PR, so only the merge holds both.
    sb.write_state({1: {}})
    sb.set_seam("test -e tip && test -e work-1.txt")
    write(Path(sb.repo, "tip"), "t\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "tip")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state().get("merged", [])] == [[1]]


# Makes the sandbox the machinery repo: every fake PR touches `drain/` (#2426).
MACHINERY = {"RUN_HOLD_REPO": "me/repo"}


def test_a_machinery_pr_is_deferred_while_another_drain_is_alive_and_merged_once_it_ends(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam(f"echo ran >> {sb.seam_log}")
    mark = Path(sb.home, ".cache", "drain", "alive", "111.lock")
    mark.parent.mkdir(parents=True, exist_ok=True)
    with mark.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = sb.drain(env=MACHINERY)
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    assert deferred_notes(sb) == [
        "deferred: machinery merge (drain/drain.py) waits on drain (pid 111)"
    ]
    assert not Path(sb.seam_log).exists(), "a held PR runs no seam"
    r = sb.drain(env=MACHINERY)
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_drain_alone_merges_its_own_machinery_pr(sb):
    sb.write_state({1: {}})
    r = sb.drain(env=MACHINERY)
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_running_drain_holds_its_mark_so_other_merges_wait_on_it(sb):
    sb.write_state({1: {}})
    seen = Path(sb.tmp, "held")
    sb.set_seam(
        'for f in "$HOME"/.cache/drain/alive/*.lock; do '
        f'test -e "$f" && ! flock -n "$f" true && echo held >> {seen}; done; true'
    )
    r = sb.drain()
    assert seen.exists(), r.stdout + r.stderr
    assert read(seen) == "held\n"


def mover(sb):
    """A second clone of origin on main, the way another merge moves main
    without drain's own checkout seeing it before its fetch."""
    path = str(Path(sb.tmp, "mover"))
    sb.git(sb.tmp, "clone", "-q", "-b", "main", sb.origin, path)
    return path


def test_a_head_the_worker_ran_on_merges_with_no_run_and_no_comment(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []
    assert pr_comments(sb) == []
    head = sb.state()["prs"]["implement-1"]["head"]
    assert f"seam: the worker's green run at {head} stands" in r.stdout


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
def test_no_green_run_at_the_head_or_an_edited_seam_section_gets_one_run(sb, env):
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain("--once", env=env)
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]


def test_a_body_saying_the_seam_deferred_is_run_by_drain_and_defers(sb):
    # #2038: a worker whose run exited 75 writes this in place of `Seam run at:`
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"SEAM_AT": "Seam deferred at: {head} | obs: streaming"})
    assert "merged" not in sb.state(), r.stdout
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


@pytest.mark.parametrize("gate", ['echo run >> "$SEAM_LOG"', "false"])
def test_a_main_moved_since_the_workers_run_merges_on_that_run(sb, gate):
    # "false": main's own new gate text is not the PR's edit, so it owes no run.
    # The PR is built on the commit before main's tip.
    sb.write_state({1: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "the PR's base")
    if gate == "false":
        sb.set_seam(gate)
    else:
        sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "moved")
        sb.git(sb.repo, "push", "-q", "origin", "main")
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD, "RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == []


def test_a_seam_section_that_declares_no_command_merges_nothing_even_with_the_line(sb):
    sb.write_state({1: {}})
    write(
        str(Path(sb.repo, "AGENTS.md")),
        "## End-to-end seam\n\n- **Blind to**: the live editor\n",
    )
    sb.git(sb.repo, "commit", "-qam", "no command")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    r = sb.drain("--once", env={"SEAM_AT": AT_HEAD})
    assert "merged" not in sb.state()
    assert "declares no per-change command" in sb.handed_comment(1)[0]
    # no command ran, so no push of the worker's can fix it: no wait (#3185)
    assert "(idle grace, then check again)" not in r.stdout


def test_main_moving_during_the_one_run_is_not_run_again(sb):
    other = mover(sb)
    sb.write_state({1: {}})
    sb.set_seam(
        'echo run >> "$SEAM_LOG"; '
        f"git -C {other} commit -q --allow-empty -m moved && git -C {other} push -q origin HEAD:main"
    )
    sb.git(other, "pull", "-q", "origin", "main")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["run"]


@pytest.mark.parametrize(
    "asked, runs", [(None, "4"), ("32", "4"), ("2", "2"), ("x", "4")]
)
def test_the_run_gets_tests_jobs_capped_and_never_raised(sb, asked, runs):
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
def test_a_seam_run_line_that_is_not_a_bare_full_sha_names_no_run_2303(
    d, body, expected
):
    assert drain_seam.worker_ran_on(body) == expected
