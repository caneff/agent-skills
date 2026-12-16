"""Tests for the run file: resume, rendering and the command line."""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from run_fixtures import SHA_A, SHA_B, drop_repo_field
from runfile_testlib import (  # noqa: F401  (fixtures are requested by name)
    AGENT_ID,
    AGENT_TREE,
    REPO,
    RUNFILE,
    cache,
    cli,
    git_checkout,
    three_clumps,
)


def test_show_prints_the_recorded_target_repo_and_says_when_there_is_none(cache, cli):
    runfile.start("run-1", slots=1, root=cache, repo=REPO)
    assert f"repo {REPO}" in cli("show", "run-1").stdout
    drop_repo_field("run-1", cache)
    assert "repo none recorded" in cli("show", "run-1").stdout


def test_resume_splits_live_from_vanished_workers_and_from_landings(three_clumps):
    root = three_clumps
    got = runfile.resume("run-1", ["agent-a", "someone-elses-agent"], root=root)
    assert [c["agent"] for c in got["announce"]] == ["agent-a"], got
    assert [c["agent"] for c in got["vanished"]] == ["agent-b"], got
    assert [c["tickets"] for c in got["landed"]] == [[905]], got


def test_a_vanished_clumps_slot_is_not_free_until_it_is_reconciled(three_clumps):
    # Three slots: one live worker, one vanished and unlanded, one landed. The
    # vanished worker may still be holding its tickets, so refilling its slot
    # puts a second worker in the same files.
    root = three_clumps
    got = runfile.resume("run-1", ["agent-a"], root=root)
    assert got["slots"] == 3, got
    assert [c["agent"] for c in got["vanished"]] == ["agent-b"], got
    assert got["free"] == 1, got


def test_a_landed_clump_is_never_re_announced_even_if_its_agent_is_alive(three_clumps):
    root = three_clumps
    got = runfile.resume("run-1", ["agent-a", "agent-c"], root=root)
    assert [c["agent"] for c in got["announce"]] == ["agent-a"], got
    # agent-c landed, so its slot is genuinely free; agent-b's is not.
    assert got["free"] == 1, got


def test_a_landing_frees_the_slot_a_vanished_clump_was_holding(three_clumps):
    root = three_clumps
    before = runfile.resume("run-1", ["agent-a"], root=root)["free"]
    runfile.land("run-1", 903, SHA_B, root=root)
    after = runfile.resume("run-1", ["agent-a"], root=root)["free"]
    assert (before, after) == (1, 2), (before, after)


def test_a_closed_clump_is_reported_closed_and_frees_its_slot(three_clumps):
    # A closed clump (found already fixed on main, or a nested spec run)
    # landed no PR here and has no worker to re-announce to.
    root = three_clumps
    runfile.close("run-1", 903, "duplicate of #1202, already fixed on main", root=root)
    got = runfile.resume("run-1", ["agent-a", "agent-b"], root=root)
    assert [c["agent"] for c in got["announce"]] == ["agent-a"], got
    assert got["vanished"] == [], got
    assert [c["tickets"] for c in got["closed"]] == [[903]], got
    assert [c["tickets"] for c in got["landed"]] == [[905]], got
    assert got["free"] == 2, got
    shown = runfile.render_resume(got)
    assert "closed       #903  duplicate of #1202, already fixed on main" in shown, (
        shown
    )


def test_a_closed_clump_reads_closed_in_show_and_survives_a_reload(three_clumps):
    root = three_clumps
    runfile.close("run-1", 903, "nested spec run", root=root)
    run = runfile.load("run-1", root=root)
    assert run["clumps"][1]["closed"] == "nested spec run", run
    assert run["clumps"][1]["landed"] is None, run
    assert "closed: nested spec run" in runfile.render(run), runfile.render(run)


def test_close_from_the_cli_is_what_resume_reads_back(three_clumps, cli):
    got = cli("close", "run-1", "--clump", "903", "--reason", "nested spec run")
    assert got.returncode == 0, got.stderr
    back = cli("resume", "run-1", "--live", "agent-a,agent-b")
    assert back.returncode == 0, back.stderr
    assert "closed       #903  nested spec run" in back.stdout, back.stdout
    assert "agent-b" not in back.stdout, back.stdout


def test_resume_writes_the_controllers_current_agent_name_into_the_run_file(
    three_clumps,
):
    # The restart that renamed the controller is the whole reason this file
    # exists: every live worker's brief carries the dead name.
    root = three_clumps
    got = runfile.resume("run-1", ["agent-a"], controller="run-ctl-f3", root=root)
    assert got["controller"] == "run-ctl-f3", got
    assert runfile.load("run-1", root=root)["controller"] == "run-ctl-f3"


def test_resume_without_a_new_name_leaves_the_recorded_controller_alone(three_clumps):
    root = three_clumps
    got = runfile.resume("run-1", [], root=root)
    assert got["controller"] == "run-ctl-1a", got
    assert runfile.load("run-1", root=root)["controller"] == "run-ctl-1a"


def test_a_run_killed_mid_flight_is_recovered_by_a_second_process(cli):
    # The round trip across process boundaries: nothing of the run survives
    # in memory, only the file.
    assert (
        cli(
            "start",
            "--repo",
            REPO,
            "run-1",
            "--slots",
            "3",
            "--controller",
            "run-ctl-1a",
        ).returncode
        == 0
    )
    assert (
        cli(
            "clump",
            "run-1",
            "--tickets",
            "901,902",
            "--workspace",
            "/w/a",
            "--agent",
            "agent-a",
        ).returncode
        == 0
    )
    assert (
        cli(
            "clump",
            "run-1",
            "--tickets",
            "905",
            "--workspace",
            "/w/c",
            "--agent",
            "agent-c",
        ).returncode
        == 0
    )
    assert cli("land", "run-1", "--clump", "905", "--sha", SHA_A).returncode == 0

    got = cli("resume", "run-1", "--live", "agent-a", "--controller", "run-ctl-f3")
    assert got.returncode == 0, got.stderr
    out = got.stdout
    assert "slots 3" in out and "free 2" in out, out
    assert "run-ctl-f3" in out, out
    assert "re-announce  agent-a" in out, out
    assert "#901,#902" in out and "/w/a" in out, out
    assert "landed" in out and SHA_A in out, out


def test_the_cli_reports_a_vanished_worker_by_its_herdr_agent_name(cli):
    cli("start", "--repo", REPO, "run-1", "--slots", "2")
    cli(
        "clump",
        "run-1",
        "--tickets",
        "903",
        "--workspace",
        "/w/b",
        "--agent",
        "agent-b",
    )
    got = cli("resume", "run-1", "--live", "agent-a")
    assert "vanished" in got.stdout and "agent-b" in got.stdout, got.stdout
    assert "re-announce" not in got.stdout, got.stdout


def test_show_prints_the_run_without_touching_it(cache, cli):
    cli("start", "--repo", REPO, "run-1", "--slots", "2", "--controller", "ctl")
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
    before = Path(cache, "run-1.json").read_text()
    got = cli("show", "run-1")
    assert got.returncode == 0, got.stderr
    assert "run run-1" in got.stdout and "agent-a" in got.stdout, got.stdout
    assert Path(cache, "run-1.json").read_text() == before


def test_a_refusal_is_one_stderr_line_and_a_nonzero_exit(cli):
    got = cli("show", "run-nope")
    assert got.returncode == 1, got
    assert got.stdout == "", got.stdout
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr
    assert "Traceback" not in got.stderr, got.stderr


# A doubled separator is not in this list: `901,,902` names exactly two
# tickets and no other reading of it exists. `int()` accepts `9_01` and
# `+901`; `str.isdigit()` is true for `²` (which `int()` then rejects) and for
# `٩` (which `int()` accepts as 9) — one is a traceback, the other is a
# ticket the brief never named.
@pytest.mark.parametrize(
    "bad", ["9_01", "+901", "901.0", " ", "-901", "0x385", "²", "٩" + "01"]
)
def test_the_cli_refuses_a_ticket_list_python_would_read_creatively(cache, cli, bad):
    # A run file that says #901 when the brief said `9_01` is a wrong answer,
    # not a lenient one.
    cli("start", "--repo", REPO, "run-1", "--slots", "2")
    got = cli(
        "clump", "run-1", "--tickets", bad, "--workspace", "/w/a", "--agent", "agent-a"
    )
    assert got.returncode == 1, (bad, got.stdout, got.stderr)
    assert "Traceback" not in got.stderr, got.stderr
    assert runfile.load("run-1", root=cache)["clumps"] == []


def test_run_file_md_usage_block_mirrors_the_runfile_docstring():
    """run-file.md's usage block is runfile.py's docstring usage: a
    subcommand in one and not the other is drift. Both must also list every
    subcommand the parser defines."""

    def usage(text):
        return [
            " ".join(ln.split())
            for ln in text.splitlines()
            if ln.lstrip().startswith("python3 implement-spec/runfile.py ")
        ]

    doc = str(Path(RUNFILE).parent / "references" / "run-file.md")
    # The first fenced block only: later blocks are worked examples.
    block = Path(doc).read_text().split("```")[1]
    assert sorted(usage(block)) == sorted(usage(runfile.__doc__)), (
        usage(block),
        usage(runfile.__doc__),
    )
    listed = {ln.split()[2] for ln in usage(runfile.__doc__)}
    defined = set(
        re.findall(r'subs\.add_parser\(\s*"([a-z0-9-]+)"', Path(RUNFILE).read_text())
    )
    assert listed == defined, (listed, defined)


def test_resume_lists_subagents_apart_from_pane_workers(three_clumps, cli):
    runfile.clump("run-1", [907], AGENT_TREE, AGENT_ID, root=three_clumps)
    out = cli("resume", "run-1", "--live", "agent-a").stdout.splitlines()
    head = out.index("resume by `SendMessage` to the agent id:")
    assert out[head + 1] == f"  subagent   {AGENT_ID}  #907  {AGENT_TREE}", out
    others = [line for line in out if line.startswith(("re-announce", "vanished"))]
    assert not any(AGENT_ID in line for line in others), out
    # It still holds its slot until it lands or closes.
    assert "held 3  free 0" in out[0], out


def test_show_names_each_clumps_kind(cache, cli):
    runfile.start("run-1", slots=3, root=cache, repo=REPO)
    runfile.clump("run-1", [901], AGENT_TREE, AGENT_ID, root=cache)
    runfile.clump("run-1", [902], "/w/implement-902", "repo-902", root=cache)
    out = cli("show", "run-1").stdout
    assert f"subagent {AGENT_ID}  {AGENT_TREE}" in out, out
    assert "pane repo-902  /w/implement-902" in out, out


def test_resume_without_a_run_id_lists_every_unsettled_subagent_of_the_repo(
    cache, cli
):
    runfile.start("plain-1", repo=REPO, root=cache)
    runfile.clump("plain-1", [1], AGENT_TREE, AGENT_ID, root=cache)
    runfile.pr_up("plain-1", 1, 50, root=cache)
    runfile.start("spec-2", slots=3, repo=REPO, root=cache)
    runfile.clump("spec-2", [2], "/w/.claude/worktrees/agent-b2", "b2", root=cache)
    runfile.clump("spec-2", [3], "/w/.claude/worktrees/agent-c3", "c3", root=cache)
    runfile.land("spec-2", 3, SHA_A, root=cache)
    runfile.clump("spec-2", [4], "/w/implement-4", "pane-4", root=cache)
    out = cli("resume", "--repo", REPO).stdout.splitlines()
    assert out[0] == "resume by `SendMessage` to the agent id:", out
    rows = out[1:]
    assert len(rows) == 2, out
    assert f"{AGENT_ID}  #1  in flight" in rows[0] and "PR #50 up" in rows[0], rows
    assert "run plain-1" in rows[0], rows
    assert "b2  #2  in flight" in rows[1] and "run spec-2" in rows[1], rows
    # Settled and pane workers are not listed to resume.
    assert not any("c3" in r or "pane-4" in r for r in rows), rows


def test_resume_without_a_run_id_ignores_other_repos_and_says_when_empty(
    cache, cli, git_checkout
):
    other = git_checkout("other")
    runfile.start("other-run", repo=other, root=cache)
    runfile.clump("other-run", [9], AGENT_TREE, AGENT_ID, root=cache)
    got = cli("resume", "--repo", REPO)
    assert got.returncode == 0
    assert AGENT_ID not in got.stdout
    assert "no unsettled subagent workers" in got.stdout


def test_resume_without_a_run_id_reports_an_unreadable_run_file(cache, cli):
    Path(cache, "broken.json").write_text("{not json")
    out = cli("resume", "--repo", REPO).stdout
    assert "unreadable   broken.json" in out, out
