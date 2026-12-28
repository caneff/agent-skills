# ruff: noqa: F811  (a test parameter naming an imported fixture)

import json
import re
from pathlib import Path

import pytest
import runfile
from run_fixtures import SHA_A, drop_repo_field, make_pane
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
    runfile.start("run-1", root=cache, repo=REPO)
    assert f"repo {REPO}" in cli("show", "run-1").stdout
    drop_repo_field("run-1", cache)
    assert "repo none recorded" in cli("show", "run-1").stdout


def test_a_closed_clump_reads_closed_in_show_and_survives_a_reload(three_clumps):
    root = three_clumps
    runfile.close("run-1", 903, "nested spec run", root=root)
    run = runfile.load("run-1", root=root)
    assert run["clumps"][1]["closed"] == "nested spec run", run
    assert run["clumps"][1]["landed"] is None, run
    assert "closed: nested spec run" in runfile.render(run), runfile.render(run)


def test_close_from_the_cli_is_what_show_reads_back(three_clumps, cli):
    got = cli("close", "run-1", "--clump", "903", "--reason", "nested spec run")
    assert got.returncode == 0, got.stderr
    back = cli("show", "run-1")
    assert back.returncode == 0, back.stderr
    assert "closed: nested spec run" in back.stdout, back.stdout


def test_a_run_killed_mid_flight_is_recovered_by_a_second_process(cache, cli):
    assert (
        cli(
            "start",
            "--repo",
            REPO,
            "run-1",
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
    make_pane("run-1", cache, 901, 905)

    got = cli("show", "run-1")
    assert got.returncode == 0, got.stderr
    out = got.stdout
    assert "#901,#902" in out and "/w/a" in out, out
    assert "landed" in out and SHA_A in out, out


def test_show_prints_the_run_without_touching_it(cache, cli):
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


# A doubled separator is not in this list: `901,,902` names exactly two tickets.
@pytest.mark.parametrize(
    "bad", ["9_01", "+901", "901.0", " ", "-901", "0x385", "²", "٩" + "01"]
)
def test_the_cli_refuses_a_ticket_list_python_would_read_creatively(cache, cli, bad):
    cli("start", "--repo", REPO, "run-1")
    got = cli(
        "clump", "run-1", "--tickets", bad, "--workspace", "/w/a", "--agent", "agent-a"
    )
    assert got.returncode == 1, (bad, got.stdout, got.stderr)
    assert "Traceback" not in got.stderr, got.stderr
    assert runfile.load("run-1", root=cache)["clumps"] == []


def test_run_file_md_usage_block_mirrors_the_runfile_docstring():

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


def test_show_names_each_clumps_kind(cache, cli):
    runfile.start("run-1", root=cache, repo=REPO)
    runfile.clump("run-1", [901], AGENT_TREE, AGENT_ID, root=cache)
    runfile.clump("run-1", [902], "/w/implement-902", "repo-902", root=cache)
    make_pane("run-1", cache, 902)
    out = cli("show", "run-1").stdout
    assert f"subagent {AGENT_ID}  {AGENT_TREE}" in out, out
    assert "pane repo-902  /w/implement-902" in out, out


def test_resume_without_a_run_id_lists_every_unsettled_subagent_of_the_repo(cache, cli):
    runfile.start("plain-1", repo=REPO, root=cache)
    runfile.clump("plain-1", [1], AGENT_TREE, AGENT_ID, root=cache)
    runfile.pr_up("plain-1", 1, 50, root=cache)
    runfile.start("spec-2", repo=REPO, root=cache)
    runfile.clump("spec-2", [2], "/w/.claude/worktrees/agent-b2", "b2", root=cache)
    runfile.clump("spec-2", [3], "/w/.claude/worktrees/agent-c3", "c3", root=cache)
    runfile.land("spec-2", 3, SHA_A, root=cache)
    runfile.clump("spec-2", [4], "/w/implement-4", "pane-4", root=cache)
    make_pane("spec-2", cache, 4)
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
    assert "owner unknown   broken.json" in out, out


def test_session_workers_reports_this_repos_broken_run_file_and_not_anothers(cache):
    mine = json.dumps({"run_id": "mine", "repo": REPO})
    other = json.dumps({"run_id": "theirs", "repo": "/somewhere/else"})
    Path(cache, "mine.json").write_text(mine)
    Path(cache, "theirs.json").write_text(other)
    workers, unreadable, unowned = runfile.session_workers(REPO, cache)
    assert workers == [] and unowned == []
    assert [line.split(":")[0] for line in unreadable] == ["mine.json"], unreadable


def _torn(repo, cut):
    """A run file of `repo` as `save` writes it, cut off before the key `cut`."""
    entry = {"agent": "a1", "workspace": f"{repo}/.claude/worktrees/agent-a1"}
    run = {"clumps": [entry], "repo": repo, "run_id": "torn", "waivers": []}
    text = json.dumps(run, indent=2, sort_keys=True)
    return text[: text.index(f'"{cut}"')]


def _reported(cache, text, lock):
    Path(cache, "torn.json").write_text(text)
    if lock:
        Path(cache, "torn.json.lock").write_text("")
    _, unreadable, unowned = runfile.session_workers(REPO, cache)
    names = [[line.split(":")[0] for line in got] for got in (unreadable, unowned)]
    return tuple(names)


MINE, UNKNOWN, NEITHER = (["torn.json"], []), ([], ["torn.json"]), ([], [])


@pytest.mark.parametrize(
    ("text", "lock", "want"),
    [
        (_torn(REPO, "run_id"), False, MINE),  # names this repo
        (_torn(REPO, "repo"), False, MINE),  # names this repo's worktree
        (_torn("/somewhere/else", "run_id"), True, NEITHER),
        (_torn("/somewhere/else", "repo"), True, NEITHER),
        ("[", False, UNKNOWN),  # another tool's, torn
        (_torn(REPO, "clumps"), False, UNKNOWN),
        (_torn(REPO, "clumps"), True, MINE),  # a run file, maybe ours
        ('{"run_id": "torn"}', False, UNKNOWN),
    ],
    ids=[
        "torn-after-repo",
        "torn-before-repo",
        "anothers-torn-after-repo",
        "anothers-torn-before-repo",
        "another-tools",
        "nothing-to-tell-by",
        "nothing-to-tell-by-but-locked",
        "no-repo-recorded",
    ],
)
def test_a_broken_file_is_reported_by_whose_it_is(cache, text, lock, want):
    assert _reported(cache, text, lock) == want


@pytest.mark.parametrize(
    ("name", "want"),
    [("drain-o__r-4", MINE), ("drain-o__other-4", NEITHER)],
    ids=["this-repos-drain-run", "another-repos-drain-run"],
)
def test_a_broken_drain_run_file_is_owned_by_the_repo_its_name_holds(cache, name, want):
    Path(cache, f"{name}.json").write_text("[")
    Path(cache, f"{name}.json.lock").write_text("")
    _, unreadable, unowned = runfile.session_workers(REPO, cache, slug="o__r")
    got = tuple([line.split(":")[0] for line in g] for g in (unreadable, unowned))
    assert got == tuple([f"{name}.json" for _ in g] for g in want)
