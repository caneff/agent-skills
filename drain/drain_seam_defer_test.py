"""Tests for `drain`: a run that defers the PR. The seam and the sandbox:
`drain/drain_sandbox.py`.

(Also: Tests for `drain`: the skip of a run the worker already made. The seam and the sandbox:)
"""

import json
import subprocess
import sys
from pathlib import Path

import drain_seam
import pytest
from drain_sandbox import DRAIN, HERE, read, write
from drain_testlib import (
    AT_HEAD,
    SKIPPED,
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


def test_a_deferred_seam_leaves_the_pr_open_and_the_drain_merges_it_after_the_next_bundle(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "recording")
    r = sb.drain("--max", "9")
    assert r.returncode == 0, r.stderr
    # #1 is retried after each other bundle: it defers again after #2, and merges after #3.
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3], [1]], r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "3"]
    assert sb.handed_comment(1) == [] and "ready-for-human" not in sb.labels(1)
    assert not sb.prompts()
    assert deferred_notes(sb) == ["deferred: obs: recording"]
    assert (
        "\ndeferred:\n" not in r.stdout
    )  # merged since: the summary lists no deferred PR
    assert sb.ended_lines(r)[:3] == [
        "bundle ended: #1  deferred: obs: streaming",
        f"bundle ended: #2  merged  https://example.test/pull/102  m{sb.state()['merged'][0][1]}",
        "bundle ended: #1  deferred: obs: recording",
    ]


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


def machinery(sb, agent=None):
    """Env that makes the sandbox the machinery repo (every fake PR touches `drain/`), with
    herdr listing the idle agent `agent`, if any (#2426)."""
    env = {
        "RUN_HOLD_REPO": "me/repo",
        "SPEC_RUN_CACHE_DIR": str(Path(sb.tmp, "runs")),
    }
    if agent:
        cwd = Path(DRAIN).resolve().parent.parent / ".claude" / "worktrees" / "spec-1"
        env["HERDR_AGENTS"] = json.dumps(
            [{"name": agent, "agent_status": "idle", "cwd": str(cwd)}]
        )
    return env


def test_a_machinery_pr_is_deferred_while_a_spec_run_is_alive_and_merged_once_it_ends(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam(f"echo ran >> {sb.seam_log}")
    r = sb.drain(env=machinery(sb, "other-spec-9"))
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    assert deferred_notes(sb) == [
        "deferred: machinery merge (drain/drain.py) waits on spec run (agent other-spec-9)"
    ]
    assert not Path(sb.seam_log).exists(), "a held PR runs no seam"
    r = sb.drain(env=machinery(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_a_drain_alone_merges_its_own_machinery_pr(sb):
    sb.write_state({1: {}})
    r = sb.drain(env=machinery(sb))
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout + r.stderr


def test_an_unrelated_idle_spec_pane_with_an_open_integration_pr_does_not_block_drains_merge(
    sb,
):
    sb.spec_state()
    r = sb.drain("--once", env={"SPEC_SLICES": "2 3", **machinery(sb, "repo-spec-1")})
    assert r.returncode == 0, r.stderr
    assert "merged" in sb.state(), r.stdout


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


def test_a_merge_from_the_host_a_drain_handed_its_spec_run_does_not_wait_on_that_drain(
    sb,
):
    """The host session lands a one-slice spec's slice itself, while the drain that handed it
    the run is alive: that drain's mark names the host (`run_hold.own`), so the merge goes on."""
    sb.spec_state()
    seen, probe = Path(sb.tmp, "hold"), Path(sb.tmp, "probe.py")
    implement = Path(DRAIN).resolve().parent.parent / "implement"
    write(
        probe,
        f"import sys; sys.path.insert(0, {str(implement)!r}); import run_hold\n"
        "print(run_hold.reason(101, 'me/repo'))\n",
    )
    sb.set_seam(f"CLAUDE_CODE_SESSION_ID=sess-host {sys.executable} {probe} >> {seen}")
    host = {"name": "repo-host", "agent_status": "idle"}
    host["agent_session"] = {"value": "sess-host"}
    env = {**machinery(sb), "HERDR_AGENTS": json.dumps([host]), "SPEC_SLICES": "2 3"}
    r = sb.drain("--once", env=env)
    assert "merged" in sb.state(), r.stdout + r.stderr
    assert read(seen) == "None\n"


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
