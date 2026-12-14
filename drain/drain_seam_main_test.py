"""Tests for `drain`: a red seam run is compared with the same command on main (#2622). The seam
and the sandbox: `drain/drain_sandbox.py`.
"""

import subprocess
import sys
from pathlib import Path

from drain_sandbox import DRAIN, write
from drain_testlib import handed

PR = "test -e work-1.txt"


def script(sb, body):
    """Commit `gate.sh` (`body`) to main and declare it as the seam."""
    write(Path(sb.repo, "gate.sh"), body)
    sb.set_seam("sh gate.sh")


def test_a_scenario_red_on_main_is_told_apart_from_one_the_pr_broke(sb):
    sb.write_state({1: {}})
    script(
        sb,
        'echo "FAIL  stale scene — timed out (3000ms)"\n'
        f'if {PR}; then echo "FAIL  new break — wrong pixels (12ms)"; '
        'else echo "PASS  new break (11ms)"; fi\nexit 1\n',
    )
    r = sb.drain("--once")
    assert "merged" not in sb.state(), r.stdout
    reason = handed(sb)
    assert "already red on main " in reason and ": stale scene;" in reason, reason
    assert "red only on the PR: new break" in reason, reason


def test_a_scenario_the_diff_selects_is_selected_on_main_too(sb):
    # A narrowed command on plain main selects nothing and passes: that would call
    # every red "the PR's". main's run must see the PR's paths as changed.
    sb.write_state({1: {}})
    script(
        sb,
        "git diff --name-only origin/main | grep -qx marker || exit 0\n"
        'test "$(cat marker | head -n 1)" = m || echo "FAIL marker content"\n'
        'echo "FAIL live scene"\nexit 1\n',
    )
    sb.drain("--once", env={"PR_EDIT": "marker"})
    reason = handed(sb)
    assert "already red on main " in reason and "live scene" in reason, reason
    assert "red only on the PR" not in reason, reason


def test_an_executable_file_the_pr_changed_still_runs_on_main(sb):
    sb.write_state({1: {}})
    write(Path(sb.repo, "run.sh"), '#!/bin/sh\necho "FAIL live scene"\nexit 1\n', 0o755)
    sb.git(sb.repo, "add", "run.sh")
    sb.set_seam("git diff --name-only origin/main | grep -qx run.sh && ./run.sh")
    sb.drain("--once", env={"PR_EDIT": "run.sh"})
    reason = handed(sb)
    assert "already red on main " in reason and "live scene" in reason, reason


def test_a_command_that_passes_on_main_leaves_the_red_to_the_pr(sb):
    sb.write_state({1: {}})
    script(sb, f'if {PR}; then echo "FAIL new break"; exit 1; fi\n')
    sb.drain("--once")
    reason = handed(sb)
    assert "red only on the PR: new break" in reason, reason
    assert "already red" not in reason, reason


def test_a_name_mains_red_run_never_reported_is_not_blamed_on_either(sb):
    sb.write_state({1: {}})
    script(
        sb,
        f'if {PR}; then echo "FAIL new break"; else echo "FAIL lint"; fi\nexit 1\n',
    )
    sb.drain("--once")
    reason = handed(sb)
    assert "main's run did not report: new break" in reason, reason
    assert "red only on the PR" not in reason, reason


def test_a_red_run_that_names_nothing_says_main_fails_too(sb):
    sb.write_state({1: {}})
    script(sb, f'if {PR}; then exit 1; fi\necho "FAIL lint"\nexit 1\n')
    sb.drain("--once")
    reason = handed(sb)
    assert "also fails on main " in reason, reason
    assert "no `FAIL <name>` line" in reason, reason


def test_a_main_run_that_says_not_now_is_no_answer_about_main(sb):
    sb.write_state({1: {}})
    script(sb, f'if {PR}; then echo "FAIL x"; exit 1; fi\necho "obs live"\nexit 75\n')
    sb.drain("--once")
    reason = handed(sb)
    assert "main not checked: " in reason, reason
    assert "red only on the PR" not in reason, reason


def test_the_stop_line_names_what_is_red_on_main_instead_of_blaming_the_environment(sb):
    sb.write_state({1: {}, 2: {}})
    script(sb, 'echo "FAIL stale scene"\nexit 1\n')
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "already red on main: stale scene" in stop, stop
    assert "environment" not in stop, stop
    # each bundle's comment holds its own tries and no other bundle's
    assert handed(sb, 2).count("\n- try ") == 2, handed(sb, 2)


def test_the_stop_line_names_both_halves_of_the_split(sb):
    sb.write_state({1: {}, 2: {}})
    script(
        sb,
        'echo "FAIL stale scene"\n'
        'if test -e work-1.txt || test -e work-2.txt; then echo "FAIL new break"; '
        'else echo "PASS new break"; fi\nexit 1\n',
    )
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "already red on main: stale scene" in stop, stop
    assert "red only on the PRs: new break" in stop, stop


def test_a_main_that_passes_is_not_said_to_fail_on_the_stop_line(sb):
    sb.write_state({1: {}, 2: {}})
    script(sb, "if test -e work-1.txt || test -e work-2.txt; then exit 1; fi\n")
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "environment" in stop and "on main" not in stop, stop


def test_a_main_that_fails_with_no_names_keeps_the_environment_in_the_stop_line(sb):
    sb.write_state({1: {}, 2: {}})
    script(sb, 'echo "PASS lint"\nexit 1\n')
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "environment" in stop, stop
    assert "also exited non-zero on main" in stop, stop


def test_a_second_try_reuses_mains_run(sb, tmp_path):
    sb.write_state({1: {}})
    runs = tmp_path / "main-runs"
    script(sb, f"test -e work-1.txt || echo run >> {runs}\nexit 1\n")
    sb.drain("--once")
    assert runs.read_text().splitlines() == ["run"]


def test_a_long_split_reaches_the_comment_whole(sb):
    sb.write_state({1: {}})
    script(
        sb,
        'for i in 1 2 3 4 5 6 7 8; do echo "FAIL a rather long scenario name number $i"; '
        "done\nexit 1\n",
    )
    sb.drain("--once")
    reason = handed(sb).split("The worktree")[0]
    assert "scenario name number 8" in reason.split("already red on main")[1], reason


def test_the_command_line_prints_the_split_for_a_controllers_red_run(sb, tmp_path):
    sb.set_seam("true")
    script(sb, 'echo "FAIL stale scene"\nexit 1\n')
    main = sb.git(sb.repo, "rev-parse", "origin/main")
    red = tmp_path / "red.log"
    red.write_text("FAIL stale scene\n")
    r = subprocess.run(
        [
            sys.executable,
            str(Path(DRAIN).parent / "main_red.py"),
            *("--root", sb.repo, "--main", "origin/main", "--head", main),
            *("--command", "sh gate.sh", "--log", str(red)),
        ],
        capture_output=True,
        text=True,
        env=sb.env,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == f"already red on main {main[:12]}: stale scene"


def test_a_gate_the_pr_adds_is_not_a_main_failure(sb):
    sb.write_state({1: {}, 2: {}})
    # `new.sh` is on neither: the PR's tree has `work-N.txt` and runs red, main cannot run it
    script(
        sb, "if test -e work-1.txt || test -e work-2.txt; then exit 1; fi\n./new.sh\n"
    )
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "on main" not in stop, stop
    assert "main not checked: its command could not run" in handed(sb, 1)
