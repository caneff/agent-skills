"""Tests for `drain`: the per-change run. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import drain_errors
import drain_seam
import drain_shell
import pytest
from drain_sandbox import DRAIN, read, write
from drain_testlib import handed, pr_comments


def test_each_merge_runs_the_per_change_command_and_no_run_follows_the_last_bundle(sb):
    sb.write_state({1: {}, 2: {}})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    r = sb.drain(
        "--max", "2"
    )  # main never moves past either PR: the merge still runs it
    assert [m[0] for m in sb.state()["merged"]] == [[1], [2]], r.stdout
    assert sb.seam_runs() == ["run", "run"], r.stdout
    logs = [p.name for p in Path(sb.tmp, "logs").iterdir()]
    assert not [x for x in logs if x.startswith(("last-green-", "full-suite-"))], logs


def test_a_declared_narrowed_command_is_listed_then_run_in_place_of_the_seam(sb):
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam('echo seam >> "$SEAM_LOG"', narrowed="sh note.sh narrowed")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["narrowed --list", "narrowed"]


# No redirection in the line itself: only `&&` makes it more than one command.
CHAINED = "sh note.sh first && sh note.sh second"


def noting(sb):
    """A `note.sh` on main that logs its arguments to `$SEAM_LOG`."""
    write(Path(sb.repo, "note.sh"), 'echo "$*" >> "$SEAM_LOG"\n')


def test_a_chained_narrowed_command_is_run_once_and_never_to_list(sb):
    # #2240: `--list` appended to a chain reaches its last command only.
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam("false", narrowed=CHAINED)
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["first", "second"]
    (comment,) = pr_comments(sb)
    assert comment.startswith("selector: not checked: "), comment
    assert "is not one plain command" in comment


def test_a_chained_narrowed_command_is_listed_by_its_listing_line(sb):
    sb.write_state({1: {}})
    noting(sb)
    sb.set_seam("false", narrowed=CHAINED, listing="echo alpha/a.test.sh")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["first", "second"]
    assert pr_comments(sb) == [
        "selector: listed 1 suite from `echo alpha/a.test.sh`\n\n```\nalpha/a.test.sh\n```"
    ]


def test_a_repo_that_declares_no_per_change_command_merges_nothing_and_says_why(sb):
    sb.write_state({1: {}})
    write(Path(sb.repo, "AGENTS.md"), "# Agents\n\nNo seam here.\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "no seam")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once")
    assert "merged" not in sb.state()
    assert "AGENTS.md has no `## End-to-end seam` section" in sb.handed_comment(1)[0]


def test_a_pr_that_edits_its_own_seam_section_is_gated_by_mains(sb):
    # C8: the command is read from the base, so a PR cannot choose its own gate.
    sb.write_state({1: {}})
    sb.set_seam('echo base >> "$SEAM_LOG"')
    pr_agents = '## End-to-end seam\n\n- **Seam**: `echo pr >> "$SEAM_LOG"`\n- **Blind to**: the live editor\n'
    r = sb.drain("--once", env={"PR_AGENTS": pr_agents})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert sb.seam_runs() == ["base"]


def test_land_testcmd_is_not_what_a_merge_runs(sb):
    sb.write_state({1: {}})
    sb.git(
        sb.repo, "config", "land.testcmd", "false"
    )  # the fixture's AGENTS.md declares `true`
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_lockfile_gets_its_dependencies_installed_before_the_seam_runs(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "seam"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_nested_lockfile_gets_its_dependencies_installed_in_its_own_directory(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(where="test-audit")
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "seam"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_every_tracked_lockfile_gets_its_own_install(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(where="test-audit")
    write(Path(sb.repo, "package-lock.json"), "{}\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "root lockfile")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.set_seam(
        'test -d node_modules && test -d test-audit/node_modules && echo seam >> "$SEAM_LOG"'
    )
    r = sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["npm ci", "npm ci", "seam"], r.stdout


def test_a_repo_without_a_lockfile_installs_nothing(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo(lock=False)
    sb.set_seam('echo seam >> "$SEAM_LOG"')
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert sb.seam_runs() == ["seam"]


def test_a_failed_install_is_a_failed_build_and_the_seam_never_runs(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    sb.set_seam('echo seam >> "$SEAM_LOG"')  # logs even without node_modules
    sb.drain("--once", env={"RESET_TO_OLD": "1", "NPM_RED": "1"})
    assert "merged" not in sb.state()
    assert "`npm ci` failed" in sb.handed_comment(1)[0]
    runs = sb.seam_runs()  # a ticket gets two tries
    assert runs and set(runs) == {"npm ci"}, runs


def test_an_npm_that_cannot_start_is_a_failed_build_not_a_crash(sb):
    sb.write_state({1: {}})
    sb.lockfile_repo()
    Path(sb.bin, "npm").unlink()
    sb.drain(
        "--once",
        env={
            "RESET_TO_OLD": "1",
            "PATH": sb.bin + os.pathsep + "/usr/bin" + os.pathsep + "/bin",
        },
    )
    assert "merged" not in sb.state()
    assert "`npm ci` could not start" in sb.handed_comment(1)[0]


def gate_repo(sb, listed, declared=True):
    """Commit to main a `tests/all.sh` stub and an `AGENTS.md` declaring it as
    the `Seam`, with the narrowed `--changed origin/main` form as `Narrowed`
    when `declared`. With `--list` the stub prints `listed` and logs its
    arguments to `$SEAM_LOG`; otherwise it fails the suite `SEAM_RED` names."""
    Path(sb.repo, "tests").mkdir(parents=True, exist_ok=True)
    write(
        str(Path(sb.repo, "tests", "all.sh")),
        '#!/bin/sh\ncase " $* " in *" --list "*) echo "$*" >> "$SEAM_LOG"; printf "%s\\n" '
        + " ".join(listed)
        + "; exit 0;; esac\n"
        'test -z "$SEAM_RED" && exit 0\necho "FAIL $SEAM_RED"; exit 1\n',
        0o755,
    )
    sb.set_seam(
        "bash tests/all.sh",
        narrowed="bash tests/all.sh --changed origin/main" if declared else None,
    )


def test_no_merge_means_no_run(sb):
    sb.write_state({})
    sb.set_seam('echo run >> "$SEAM_LOG"')
    sb.drain()
    assert sb.seam_runs() == []


def test_run_group_kills_what_a_command_started(d, tmp_path):
    pidfile = str(tmp_path / "pid")
    with pytest.raises(drain_errors.DrainError):
        drain_shell.run_group(
            ["sh", "-c", f"sleep 30 & echo $! > {pidfile}; sleep 30"], str(tmp_path), 1
        )
    pid = int(read(pidfile))
    for _ in range(30):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the command's grandchild survived the wall clock")


LISTED = "selector: listed 1 suite from `bash tests/all.sh --changed origin/main --list`\n\n```\nalpha/a.test.sh\n```"


def test_a_green_seam_leaves_its_listing_on_the_pr_and_the_merge_lands(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = sb.drain(
        "--once"
    )  # main has not moved past the PR: a repo that declares a narrowed line still gets its run
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == [LISTED]


def test_a_red_seam_leaves_its_listing_judging_nothing_and_still_blocks_the_merge(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    sb.drain("--once", env={"SEAM_RED": "zeta/z.test.sh"})
    assert "merged" not in sb.state()
    assert pr_comments(sb) and set(pr_comments(sb)) == {LISTED}
    assert "seam" in sb.handed_comment(1)[0]


def test_a_listing_that_prints_nothing_is_not_checked_and_a_green_seam_still_merges(sb):
    sb.write_state({1: {}})
    gate_repo(sb, [])
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert len(pr_comments(sb)) == 1
    assert pr_comments(sb)[0].startswith("selector: not checked: ")
    assert "printed nothing" in pr_comments(sb)[0]


def test_a_repo_with_no_narrowed_line_gets_no_selector_comment_green_or_red(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"], declared=False)
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    sb.write_state({1: {}})
    sb.drain("--once", env={"RESET_TO_OLD": "1", "SEAM_RED": "zeta/z.test.sh"})
    assert pr_comments(sb) == []


def test_a_comment_that_cannot_be_posted_does_not_stop_a_green_merge(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = sb.drain("--once", env={"PR_COMMENT_FAIL": "1"})
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == []


def test_a_seam_command_with_a_trailing_semicolon_and_a_comment_runs_as_declared(sb):
    sb.write_state({1: {}})
    sb.set_seam('echo ran >> "$SEAM_LOG"; # the repo\'s own seam')
    sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.seam_runs() == ["ran"]


def test_a_relative_log_dir_still_gives_the_seam_its_selector_listing(sb):
    # The seam runs in a scratch tree, so a selector path left relative to drain's cwd would miss.
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    r = subprocess.run(
        [sys.executable, DRAIN, "--repo", sb.repo, "--once"],
        capture_output=True,
        text=True,
        cwd=sb.tmp,
        env=sb.drain_env({"DRAIN_LOG_DIR": "rel-logs"}),
    )
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert pr_comments(sb) == [LISTED]


def test_a_red_runs_log_is_kept_beside_the_live_one_the_green_run_writes(sb):
    # #2803: run 1 is the PR's red, run 2 main's comparison, run 3 the retry's green.
    sb.write_state({1: {}})
    sb.set_seam(
        'echo run >> "$SEAM_LOG"; n=$(($(wc -l < "$SEAM_LOG"))); '
        'echo "output of run $n"; test "$n" -gt 1'
    )
    logs = Path(sb.tmp, "logs")
    logs.mkdir()
    write(logs / "implement-1-seam-red-1.log", "an earlier drain's red\n")
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    kept = logs / "implement-1-seam-red-2.log"
    assert read(logs / "implement-1-seam-red-1.log") == "an earlier drain's red\n"
    assert "output of run 1" in read(kept).splitlines(), r.stdout
    assert "output of run 3" in read(logs / "implement-1-seam.log").splitlines()
    assert f"seam failed: log kept at {kept}" in r.stdout.splitlines(), r.stdout


@pytest.mark.parametrize("failure", ["red", "install"])
def test_a_failed_runs_hand_off_reason_names_the_kept_log(sb, failure):
    # #2803: a red command, and an install that fails before any command runs.
    sb.write_state({1: {}})
    env = None
    if failure == "red":
        sb.set_seam("false")
    else:
        sb.lockfile_repo()
        env = {"RESET_TO_OLD": "1", "NPM_RED": "1"}
    r = sb.drain("--once", env=env)
    kept = Path(sb.tmp, "logs", "implement-1-seam-red-1.log")
    assert kept.exists(), r.stdout
    assert f"(output in {kept})" in handed(sb), handed(sb)


@pytest.mark.parametrize("red", [False, True])
def test_the_selector_comment_names_what_the_run_itself_reused(sb, red):
    # #3078: posted after the command, so the row the run wrote is there to read.
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    log = Path(sb.tmp, "seam-runs.jsonl")
    write(str(log), "")
    sb.set_seam(
        'printf \'{"sha":"%s","reused":["alpha:a.test.sh"]}\\n\' "$(git rev-parse HEAD)" '
        f">> {log}; test {int(red)} = 0",
        narrowed=f'printf \'{{"sha":"%s","reused":["alpha:a.test.sh"]}}\\n\' "$(git rev-parse HEAD)" >> {log}; test {int(red)} = 0',
        listing="bash tests/all.sh --changed origin/main --list",
    )
    sb.drain("--once", env={"SEAM_RUNS_LOG": str(log)})
    assert ("merged" in sb.state()) is not red
    assert set(pr_comments(sb)) == {
        LISTED + "\n\ncache: reused 1 suite\n\n```\nalpha:a.test.sh\n```"
    }


def test_a_deferred_run_posts_no_comment_so_its_last_line_stays_the_reason(sb):
    sb.write_state({1: {}})
    gate_repo(sb, ["alpha/a.test.sh"])
    sb.set_seam(
        "true",
        narrowed="echo OBS is streaming; exit 75",
        listing="bash tests/all.sh --changed origin/main --list",
    )
    r = sb.drain("--once")
    assert "merged" not in sb.state()
    assert pr_comments(sb) and not any(
        x.startswith("selector:") for x in pr_comments(sb)
    )
    assert any("OBS is streaming" in x for x in pr_comments(sb)), r.stdout


def _scratch_fails(monkeypatch, said, code=1):
    """`scratch_run.run_in_scratch_tree` writing `said` to the log, then failing with `code`."""

    def fake(root, main, cmd, log, wall, head=None):
        Path(log).write_text(said)
        raise drain_seam.scratch_run.ScratchError("failed", code=code)

    monkeypatch.setattr(drain_seam.scratch_run, "run_in_scratch_tree", fake)


def _run_scratch(tmp_path):
    ctx = type("Ctx", (), {"root": "."})()
    drain_seam.run_in_scratch_tree(ctx, "cmd", str(tmp_path / "l.log"), "h", "m")


def test_a_command_that_never_started_is_a_hold_not_a_red_that_awaits_a_push_3185(
    tmp_path, monkeypatch
):
    _scratch_fails(monkeypatch, f"{drain_seam.UNDECLARED}declares nothing\n")
    with pytest.raises(drain_errors.Hold):
        _run_scratch(tmp_path)


def test_a_command_that_ran_and_was_red_is_still_a_seam_red_3185(tmp_path, monkeypatch):
    _scratch_fails(monkeypatch, f"{drain_seam.RUNNING}make test\nboom\n")
    with pytest.raises(drain_errors.SeamRed):
        _run_scratch(tmp_path)


def test_a_hold_from_the_run_keeps_its_type_through_run_on_merged_3185(
    tmp_path, monkeypatch
):
    _scratch_fails(monkeypatch, f"{drain_seam.UNDECLARED}declares nothing\n")
    ctx = type("Ctx", (), {"root": "."})()
    with pytest.raises(drain_errors.Hold):
        drain_seam.run_on_merged(ctx, "seam", "cmd", str(tmp_path / "l.log"), "h", "m")
