"""Tests for `drain`: a red seam run is compared with the same command on main (#2622). The seam
and the sandbox: `drain/drain_sandbox.py`.
"""

import subprocess
import sys
from pathlib import Path

from drain_sandbox import DRAIN, write

PR = "test -e work-1.txt"


def script(sb, body):
    """Commit `gate.sh` (`body`) to main and declare it as the seam."""
    write(Path(sb.repo, "gate.sh"), body)
    sb.set_seam("sh gate.sh")


def handed(sb, r, n=1):
    (comment,) = sb.handed_comment(n)
    return comment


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
    reason = handed(sb, r)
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
    r = sb.drain("--once", env={"PR_EDIT": "marker"})
    reason = handed(sb, r)
    assert "already red on main " in reason and "live scene" in reason, reason
    assert "red only on the PR" not in reason, reason


def test_an_executable_file_the_pr_changed_still_runs_on_main(sb):
    sb.write_state({1: {}})
    write(Path(sb.repo, "run.sh"), '#!/bin/sh\necho "FAIL live scene"\nexit 1\n', 0o755)
    sb.git(sb.repo, "add", "run.sh")
    sb.set_seam("git diff --name-only origin/main | grep -qx run.sh && ./run.sh")
    r = sb.drain("--once", env={"PR_EDIT": "run.sh"})
    reason = handed(sb, r)
    assert "already red on main " in reason and "live scene" in reason, reason


def test_a_command_that_passes_on_main_leaves_the_red_to_the_pr(sb):
    sb.write_state({1: {}})
    script(sb, f'if {PR}; then echo "FAIL new break"; exit 1; fi\n')
    r = sb.drain("--once")
    reason = handed(sb, r)
    assert "red only on the PR: new break" in reason, reason
    assert "already red" not in reason, reason


def test_a_name_mains_red_run_never_reported_is_not_blamed_on_either(sb):
    sb.write_state({1: {}})
    script(
        sb,
        f'if {PR}; then echo "FAIL new break"; else echo "FAIL lint"; fi\nexit 1\n',
    )
    r = sb.drain("--once")
    reason = handed(sb, r)
    assert "main's run did not report: new break" in reason, reason
    assert "red only on the PR" not in reason, reason


def test_a_red_run_that_names_nothing_says_main_fails_too(sb):
    sb.write_state({1: {}})
    script(sb, "exit 1\n")
    r = sb.drain("--once")
    reason = handed(sb, r)
    assert "also fails on main " in reason, reason
    assert "no `FAIL <name>` line" in reason, reason


def test_a_main_run_that_says_not_now_is_no_answer_about_main(sb):
    sb.write_state({1: {}})
    script(sb, f'if {PR}; then echo "FAIL x"; exit 1; fi\necho "obs live"\nexit 75\n')
    r = sb.drain("--once")
    reason = handed(sb, r)
    assert "main not checked: " in reason, reason
    assert "red only on the PR" not in reason, reason


def test_the_stop_line_names_what_is_red_on_main_instead_of_blaming_the_environment(sb):
    sb.write_state({1: {}, 2: {}})
    script(sb, 'echo "FAIL stale scene"\nexit 1\n')
    r = sb.drain("--bundle-max", "1")
    (stop,) = [x for x in r.stdout.splitlines() if x.startswith("stopped:")]
    assert "already red on main: stale scene" in stop, stop
    assert "environment" not in stop, stop


def test_the_command_line_prints_the_split_for_a_controllers_red_run(sb, tmp_path):
    sb.set_seam("true")
    script(sb, 'echo "FAIL stale scene"\nexit 1\n')
    main = sb.git(sb.repo, "rev-parse", "origin/main")
    red = tmp_path / "red.log"
    red.write_text("FAIL stale scene\n")
    r = subprocess.run(
        [sys.executable, str(Path(DRAIN).parent / "main_red.py"), "--root", sb.repo]
        + ["--main", "origin/main", "--head", main, "--command", "sh gate.sh"]
        + ["--log", str(red)],
        capture_output=True,
        text=True,
        env=sb.env,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == f"already red on main {main[:12]}: stale scene"
