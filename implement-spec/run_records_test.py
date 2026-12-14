"""Tests for the run file: the writes: start, clumps, landings and closes."""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from run_fixtures import SHA_A, SHA_B
from runfile_testlib import (  # noqa: F401  (fixtures are requested by name)
    AGENT_ID,
    AGENT_TREE,
    REPO,
    cache,
    cli,
    git_checkout,
    three_clumps,
)


def test_start_writes_the_run_id_and_slot_budget_and_load_reads_them_back(cache):
    runfile.start("run-2026-09-20-0905", slots=3, root=cache, repo=REPO)
    run = runfile.load("run-2026-09-20-0905", root=cache)
    assert run["run_id"] == "run-2026-09-20-0905", run
    assert run["slots"] == 3, run
    assert run["clumps"] == [], run


def test_start_without_slots_records_the_default_of_five(cache):
    runfile.start("run-1", root=cache, repo=REPO)
    assert runfile.load("run-1", root=cache)["slots"] == 5


def test_cli_start_without_slots_records_five_and_a_named_value_wins(cache, cli):
    assert cli("start", "--repo", REPO, "run-1").returncode == 0
    assert runfile.load("run-1", root=cache)["slots"] == 5
    assert cli("start", "--repo", REPO, "run-2", "--slots", "2").returncode == 0
    assert runfile.load("run-2", root=cache)["slots"] == 2
    refused = cli("start", "--repo", REPO, "run-3", "--slots", "0")
    assert refused.returncode != 0
    assert refused.stderr.startswith("runfile.py: not a slot budget"), refused.stderr


def test_start_records_the_absolute_top_level_of_the_target_checkout(
    cache, git_checkout
):
    target = git_checkout("target")
    sub = str(Path(target, "deep"))
    Path(sub).mkdir(parents=True)
    runfile.start("run-1", slots=1, root=cache, repo=sub + "/")
    assert runfile.load("run-1", root=cache)["repo"] == target


def test_start_without_a_repo_is_refused_naming_the_flag(cache, cli):
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.start("run-1", slots=1, root=cache)
    assert "--repo" in str(exc.value), exc.value
    assert not Path(runfile.path("run-1", cache)).exists()
    got = cli("start", "run-1")
    assert got.returncode == 2 and "--repo" in got.stderr, got
    assert not Path(runfile.path("run-1", cache)).exists()


def test_start_refuses_a_repo_that_is_not_a_git_checkout(cache, cli, tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.start("run-1", slots=1, root=cache, repo=str(plain))
    assert "not a git checkout" in str(exc.value), exc.value
    got = cli("start", "run-2", "--repo", str(plain / "nope"))
    assert got.returncode == 1 and "not a git checkout" in got.stderr, got
    assert "Traceback" not in got.stderr, got.stderr
    assert not Path(runfile.path("run-2", cache)).exists()


@pytest.mark.parametrize("blank", ["", "  "])
def test_start_refuses_a_blank_repo_instead_of_recording_the_cwds_repo(cache, blank):
    # `git -C ""` stays in the cwd: an unset `--repo "$TARGET"` would record
    # the controller's own checkout, the hazard this field closes.
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.start("run-1", slots=1, root=cache, repo=blank)
    assert "blank" in str(exc.value), exc.value


def test_cli_start_refuses_a_blank_repo(cache, cli):
    got = cli("start", "run-2", "--repo", "")
    assert got.returncode == 1 and "blank" in got.stderr, got
    assert "Traceback" not in got.stderr, got.stderr
    assert not Path(runfile.path("run-2", cache)).exists()


def test_start_refuses_a_run_id_that_already_has_a_file(cache):
    # A resumed controller that re-runs `start` would otherwise wipe the very
    # state it restarted to read.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.start("run-1", slots=9, root=cache, repo=REPO)
    assert "run-1" in str(exc.value), exc.value
    assert runfile.load("run-1", root=cache)["slots"] == 2


def test_a_clump_records_its_tickets_workspace_and_herdr_agent_name(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump(
        "run-1", [902, 901], "/w/implement-901", "implement-901-42", root=cache
    )
    got = runfile.load("run-1", root=cache)["clumps"]
    assert len(got) == 1, got
    assert got[0]["tickets"] == [901, 902], got
    assert got[0]["workspace"] == "/w/implement-901", got
    assert got[0]["agent"] == "implement-901-42", got
    assert got[0]["landed"] is None, got


def test_a_clump_is_keyed_by_its_lowest_ticket_and_re_registers_in_place(cache):
    # A clump redispatched after a park keeps its identity; the workspace and
    # the herdr agent name are the parts that move.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901, 902], "/w/a", "agent-a", root=cache)
    runfile.clump("run-1", [901, 902], "/w/b", "agent-b", root=cache)
    got = runfile.load("run-1", root=cache)["clumps"]
    assert len(got) == 1, got
    assert got[0]["workspace"] == "/w/b" and got[0]["agent"] == "agent-b", got


def test_a_ticket_already_in_another_clump_is_refused(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901, 902], "/w/a", "agent-a", root=cache)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.clump("run-1", [902, 903], "/w/b", "agent-b", root=cache)
    assert "902" in str(exc.value), exc.value
    assert len(runfile.load("run-1", root=cache)["clumps"]) == 1


@pytest.mark.parametrize("bad", [[], ["901"], [0], [-1]])
def test_a_clump_needs_at_least_one_ticket_number(cache, bad):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    with pytest.raises(runfile.RunFileError):
        runfile.clump("run-1", bad, "/w/a", "agent-a", root=cache)
    assert runfile.load("run-1", root=cache)["clumps"] == [], "a refusal wrote"


def test_a_landing_records_the_clumps_squash_sha(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901, 902], "/w/a", "agent-a", root=cache)
    runfile.land("run-1", 901, SHA_A, root=cache)
    got = runfile.load("run-1", root=cache)["clumps"][0]
    assert got["landed"] == SHA_A, got


def test_a_landing_on_a_clump_the_run_never_dispatched_is_refused(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.land("run-1", 901, SHA_A, root=cache)
    assert "901" in str(exc.value), exc.value


def test_a_second_different_sha_for_a_landed_clump_is_refused(cache):
    # The squash sha is final. A second, different one is a stale writer.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    runfile.land("run-1", 901, SHA_A, root=cache)
    runfile.land("run-1", 901, SHA_A, root=cache)  # idempotent
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.land("run-1", 901, SHA_B, root=cache)
    assert SHA_A in str(exc.value), exc.value
    assert runfile.load("run-1", root=cache)["clumps"][0]["landed"] == SHA_A


@pytest.mark.parametrize("bad", ["", "HEAD", "abc123", "zzzzzzz", "abc1234 "])
def test_a_landing_sha_is_hex(cache, bad):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    with pytest.raises(runfile.RunFileError):
        runfile.land("run-1", 901, bad, root=cache)
    got = runfile.load("run-1", root=cache)["clumps"][0]
    assert got["landed"] is None, got


def test_a_landing_sha_that_is_no_commit_in_the_target_repo_is_refused(cache):
    # #1979: a well-formed sha no object answers to was recorded, then
    # blocked its own correction.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    typo = "7c4a36c" + "0" * 33
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.land("run-1", 901, typo, root=cache)
    assert typo in str(exc.value), exc.value
    assert runfile.load("run-1", root=cache)["clumps"][0]["landed"] is None
    runfile.land("run-1", 901, SHA_A, root=cache)  # the correction is accepted
    assert runfile.load("run-1", root=cache)["clumps"][0]["landed"] == SHA_A


def test_a_target_repo_git_cannot_read_is_not_reported_as_a_bad_sha(
    cache, git_checkout
):
    # #1979 S1/C3: a moved or deleted checkout must not read as a typo'd sha.
    target = git_checkout("gone")
    runfile.start("run-1", slots=2, root=cache, repo=target)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    shutil.rmtree(target)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.land("run-1", 901, SHA_A, root=cache)
    assert "cannot check" in str(exc.value), exc.value
    assert "is not a commit" not in str(exc.value), exc.value


def test_a_landing_sha_that_names_a_tree_not_a_commit_is_refused(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    tree = subprocess.run(
        ["git", "-C", REPO, "rev-parse", f"{SHA_A}^{{tree}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    with pytest.raises(runfile.RunFileError):
        runfile.land("run-1", 901, tree, root=cache)


def test_the_cli_refuses_a_landing_sha_that_is_no_commit(cache, cli):
    cli("start", "--repo", REPO, "run-1")
    cli(
        "clump",
        "run-1",
        "--tickets",
        "901",
        "--workspace",
        "/w/a",
        "--agent",
        "agent-a",
    )
    got = cli("land", "run-1", "--clump", "901", "--sha", "7c4a36c" + "0" * 33)
    assert got.returncode != 0 and "7c4a36c" in got.stderr, got
    assert "Traceback" not in got.stderr, got.stderr
    assert runfile.load("run-1", root=cache)["clumps"][0]["landed"] is None


def test_re_registering_a_landed_clump_keeps_its_sha(cache):
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    runfile.land("run-1", 901, SHA_A, root=cache)
    runfile.clump("run-1", [901], "/w/a", "agent-a2", root=cache)
    assert runfile.load("run-1", root=cache)["clumps"][0]["landed"] == SHA_A


# Landed and closed are two different facts about one clump; recording
# both would make the sweep both count its sidecar and skip it.


def test_closing_a_landed_clump_is_refused(three_clumps):
    root = three_clumps
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.close("run-1", 905, "x", root=root)
    assert SHA_A in str(exc.value), exc.value
    assert runfile.load("run-1", root=root)["clumps"][2]["closed"] is None


def test_landing_a_closed_clump_is_refused(three_clumps):
    root = three_clumps
    runfile.close("run-1", 903, "dup", root=root)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.land("run-1", 903, SHA_B, root=root)
    assert "closed" in str(exc.value), exc.value
    assert runfile.load("run-1", root=root)["clumps"][1]["landed"] is None


@pytest.mark.parametrize("reason", ["", "   ", "two\nlines"])
def test_a_close_names_its_reason(three_clumps, reason):
    root = three_clumps
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.close("run-1", 903, reason, root=root)
    assert "close reason" in str(exc.value), exc.value
    assert runfile.load("run-1", root=root)["clumps"][1]["closed"] is None


def test_re_registering_a_closed_clump_reopens_it(three_clumps):
    # A clump closed by mistake and dispatched again has a worker in its
    # files: left closed, resume would never re-announce to that worker and
    # dispatch would hand its files to another.
    root = three_clumps
    runfile.close("run-1", 903, "dup", root=root)
    runfile.clump("run-1", [903], "/w/b2", "agent-b2", root=root)
    got = runfile.resume("run-1", ["agent-a", "agent-b2"], root=root)
    assert [c["agent"] for c in got["announce"]] == ["agent-a", "agent-b2"], got
    assert got["closed"] == [], got


def test_closing_again_with_the_same_reason_is_a_no_op_and_another_is_refused(
    three_clumps,
):
    root = three_clumps
    runfile.close("run-1", 903, "dup", root=root)
    runfile.close("run-1", 903, "dup", root=root)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.close("run-1", 903, "nested spec run", root=root)
    assert "already closed: dup" in str(exc.value), exc.value
    assert runfile.load("run-1", root=root)["clumps"][1]["closed"] == "dup"


@pytest.mark.parametrize(
    "workspace, agent",
    [("", "agent-a"), ("/w/a", ""), ("/w/a", None), (None, "agent-a"), ("/w/a", "  ")],
)
def test_a_clump_with_no_workspace_or_no_agent_name_is_refused(cache, workspace, agent):
    # An agent name is the only way to reach that worker after a restart, and
    # a workspace path is the only way to read what it did. Blank is not an
    # answer to either.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    with pytest.raises(runfile.RunFileError):
        runfile.clump("run-1", [901], workspace, agent, root=cache)
    assert runfile.load("run-1", root=cache)["clumps"] == []


def test_re_registering_a_clump_may_not_drop_a_ticket_from_it(cache):
    # The file answers "which tickets are out". A clump re-registered under
    # its lowest ticket alone would drop the rest silently.
    runfile.start("run-1", slots=2, root=cache, repo=REPO)
    runfile.clump("run-1", [901, 902], "/w/a", "agent-a", root=cache)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.clump("run-1", [901], "/w/b", "agent-b", root=cache)
    assert "902" in str(exc.value), exc.value
    assert runfile.load("run-1", root=cache)["clumps"][0]["tickets"] == [901, 902]
    # Growing the clump is the legitimate move: a closure re-resolve adds one.
    runfile.clump("run-1", [901, 902, 903], "/w/a", "agent-a", root=cache)
    assert runfile.load("run-1", root=cache)["clumps"][0]["tickets"] == [901, 902, 903]


def test_a_subagent_worktree_registers_its_clump_as_a_subagent(cache):
    runfile.start("run-1", slots=3, root=cache, repo=REPO)
    runfile.clump("run-1", [901], AGENT_TREE, AGENT_ID, root=cache)
    runfile.clump("run-1", [902], "/w/implement-902", "repo-902", root=cache)
    got = runfile.load("run-1", root=cache)["clumps"]
    assert [c["kind"] for c in got] == ["subagent", "pane"], got
    assert got[0]["agent"] == AGENT_ID and got[0]["workspace"] == AGENT_TREE, got


def test_a_subagent_worktree_of_another_agent_is_refused(cache):
    runfile.start("run-1", slots=3, root=cache, repo=REPO)
    with pytest.raises(runfile.RunFileError, match="agent-"):
        runfile.clump("run-1", [901], AGENT_TREE, "a8cbf76fd34332d0e", root=cache)
    assert runfile.load("run-1", root=cache)["clumps"] == []
