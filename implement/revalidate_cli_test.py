"""`revalidate.py`'s command line (#2866): fetch, merge, resolve and run, with
the verdict a "PR up" copies on the last line."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import json
import sys
from pathlib import Path

from one_call_testlib import sh, world  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
import runfile

SCRIPT = Path(__file__).resolve().parent / "revalidate.py"


def seam(world, command, narrowed=None):
    lines = ["## End-to-end seam", "", f"- **Seam**: `{command}`"]
    if narrowed:
        lines.append(f"- **Narrowed**: `{narrowed}`")
    world.commit("AGENTS.md", "\n".join(lines) + "\n")


def head(world):
    return sh(world.repo, "git", "rev-parse", "HEAD")


def test_it_merges_the_default_branch_and_runs_the_resolved_command(world):
    seam(world, "false", narrowed='echo "ran with $TESTS_JOBS" >ran.txt')
    landed = world.origin_commit("elsewhere.py", "z = 3\n")
    got = world.run(SCRIPT, "--cores", "3")
    assert got.returncode == 0, got.stdout + got.stderr
    assert (world.repo / "ran.txt").read_text() == "ran with 3\n"
    sh(world.repo, "git", "merge-base", "--is-ancestor", landed, "HEAD")
    assert got.stdout.splitlines()[-1] == f"Seam run at: {head(world)}"


def test_a_slice_merges_and_narrows_against_its_integration_branch(world):
    seam(world, "false", narrowed="echo --changed origin/main")
    world.push("HEAD:refs/heads/spec-1")
    sh(world.repo, "git", "config", "branch.work.base", "spec-1")
    got = world.run(SCRIPT)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "merged    origin/spec-1" in got.stdout
    assert "--changed origin/spec-1" in got.stdout
    # the backstop reads no slice PR, so its run lists nothing
    assert not list((world.repo / ".git").glob("selector-*"))


def test_a_red_is_told_apart_from_a_green(world):
    seam(world, "echo boom; exit 1")
    got = world.run(SCRIPT)
    assert got.returncode == 1, got.stdout + got.stderr
    assert got.stdout.splitlines()[-1] == f"seam red (exit 1) at {head(world)}"
    assert "boom" in got.stdout


def test_exit_75_is_a_deferral_carrying_the_runs_last_line(world):
    seam(world, "echo OBS is live; exit 75")
    got = world.run(SCRIPT)
    assert got.returncode == 75, got.stdout + got.stderr
    last = f"Seam deferred at: {head(world)} | OBS is live"
    assert got.stdout.splitlines()[-1] == last


def test_a_failed_pipe_stage_is_red(world):
    seam(world, "false | cat")
    got = world.run(SCRIPT)
    assert got.returncode == 1, got.stdout + got.stderr
    assert got.stdout.splitlines()[-1] == f"seam red (exit 1) at {head(world)}"


def test_a_merge_conflict_runs_nothing(world):
    seam(world, "touch ran.txt")
    world.origin_commit("shared.py", "x = 2\n")
    got = world.run(SCRIPT)
    assert got.returncode == 1 and "git merge origin/main failed" in got.stdout
    assert not (world.repo / "ran.txt").exists()


def test_uncommitted_edits_run_nothing(world):
    seam(world, "touch ran.txt")
    (world.repo / "shared.py").write_text("x = 9\n")
    got = world.run(SCRIPT)
    assert got.returncode == 1 and "commit first" in got.stdout
    assert not (world.repo / "ran.txt").exists()


def test_no_declared_command_runs_nothing(world):
    got = world.run(SCRIPT)
    assert got.returncode == 1 and "run nothing on a guess" in got.stdout


def test_command_replaces_the_resolved_one(world):
    got = world.run(SCRIPT, "--command", "touch extra.txt")
    assert got.returncode == 0, got.stdout + got.stderr
    assert (world.repo / "extra.txt").exists()


def test_an_extra_run_merges_nothing_and_says_it_was_an_extra_run(world):
    seam(world, "false")
    world.origin_commit("elsewhere.py", "z = 3\n")
    before = head(world)
    got = world.run(SCRIPT, "--extra", "touch extra.txt")
    assert got.returncode == 0, got.stdout + got.stderr
    assert head(world) == before
    assert got.stdout.splitlines()[-1] == f"Extra run green at: {before}"


def test_a_record_that_cannot_be_closed_does_not_replace_the_verdict(world):
    cache = world.tmp / "runs"
    runfile.start("run-t", 5, None, root=str(cache), repo=str(world.repo))
    runfile.clump("run-t", [7], str(world.repo), "abc", root=str(cache))
    got = world.run(
        SCRIPT,
        *["--run", "run-t", "--clump", "7", "--extra", f"rm {cache}/run-t.json"],
        SPEC_RUN_CACHE_DIR=str(cache),
    )
    assert got.returncode == 0, got.stdout + got.stderr
    assert "job record still open" in got.stdout
    assert got.stdout.splitlines()[-1] == f"Extra run green at: {head(world)}"


def test_the_job_is_declared_while_it_runs_and_closed_after(world):
    cache = world.tmp / "runs"
    runfile.start("run-t", 5, None, root=str(cache), repo=str(world.repo))
    runfile.clump("run-t", [7], str(world.repo), "abc", root=str(cache))
    during = world.tmp / "during.json"
    got = world.run(
        SCRIPT,
        *["--cores", "2", "--run", "run-t", "--clump", "7"],
        *["--command", f"cat {cache}/run-t.json >{during}"],
        SPEC_RUN_CACHE_DIR=str(cache),
    )
    assert got.returncode == 0, got.stdout + got.stderr
    running = {"cores": 2, "state": "running"}
    assert json.loads(during.read_text())["clumps"][0]["job"] == running
    assert runfile.load("run-t", str(cache))["clumps"][0]["job"]["state"] == "done"


def test_a_refused_declaration_starts_nothing(world):
    got = world.run(
        SCRIPT,
        *["--run", "no-such-run", "--clump", "7", "--command", "touch ran.txt"],
        SPEC_RUN_CACHE_DIR=str(world.tmp / "runs"),
    )
    assert got.returncode == 1 and "refused" in got.stdout
    assert not (world.repo / "ran.txt").exists()
