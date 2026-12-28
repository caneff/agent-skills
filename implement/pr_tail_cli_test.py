# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import json
import sys
from pathlib import Path

import pytest
from one_call_testlib import sh, world  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
import frontier_fetch
import runfile

SCRIPT = Path(__file__).resolve().parent / "pr_tail.py"
BODY = "Closes #7\n\nDoor: two-way: nothing\n"
MID_LINE = "Slice of #5. Closes #7\n\nDoor: two-way: nothing\n"


def tail(world, *extra, body=BODY):
    path = world.tmp / "body.md"
    if body is not None:
        path.write_text(body)
    args = ["--title", "t", "--ticket", "7", "--body-file", str(path)]
    return world.run(SCRIPT, *args, *extra)


def verdicts(got):
    return [ln.split()[0] for ln in got.stdout.splitlines() if ln[:1].isalpha()]


def test_every_step_prints_a_pass_and_the_pr_is_created_from_the_body(world):
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    steps = [
        "preflight",
        "stale",
        "gate",
        "push",
        "pr",
        "listing",
        "settle",
        "closes",
        "cleanup",
        "pr-up",
    ]
    assert verdicts(got) == steps
    assert "FAIL" not in got.stdout
    assert world.remote_has("work")
    create = world.gh_calls("pr", "create")[0]
    assert create[create.index("--body-file") + 1] == str(world.tmp / "body.md")
    assert "--base" not in create
    assert f"head={world.head}" in got.stdout
    assert "blocker: live-session mine" in got.stdout
    assert world.log.read_text().strip() == f"--repo {world.repo} work --dry-run"


def test_an_open_pr_is_reused_and_its_body_rewritten(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "create") == []
    assert world.gh_calls("pr", "edit")[0][2] == "9"


CI = "on:\n  pull_request:\n"


def test_a_draft_call_opens_a_draft_and_runs_nothing_after_the_push(world):
    world.gh["workflow"] = CI
    got = tail(world, "--draft")
    assert got.returncode == 0, got.stdout + got.stderr
    assert verdicts(got) == ["preflight", "ci", "stale", "gate", "push", "pr"]
    assert "--draft" in world.gh_calls("pr", "create")[0]
    assert world.remote_has("work")
    assert world.gh_calls("pr", "view") == [], "nothing settled"


def test_the_call_after_a_draft_reuses_the_pr_marks_it_ready_and_records_pr_up(world):
    world.gh["workflow"] = CI
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    world.gh["view"]["isDraft"] = True
    got = tail(world, body=BODY + f"Seam run at: {world.head}\n")
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "create") == []
    ready = world.gh_calls("pr", "ready")
    assert [c[2] for c in ready] == ["9"]
    assert "pr-up" in verdicts(got) and "FAIL" not in got.stdout
    calls = [c[:2] for c in json.loads(world.state.read_text())["calls"]]
    assert calls.index(["pr", "edit"]) < calls.index(["pr", "ready"])


def test_a_draft_is_not_marked_ready_on_a_body_without_the_seam_line(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    world.gh["view"]["isDraft"] = True
    got = tail(world, body=BODY + "Seam run at: " + "0" * 40 + "\n")
    assert got.returncode == 1 and "pr        FAIL:" in got.stdout, got.stdout
    assert world.gh_calls("pr", "ready") == []
    assert "pr-up" not in verdicts(got)


def test_a_view_that_does_not_say_isdraft_is_read_as_a_draft(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    del world.gh["view"]["isDraft"]
    got = tail(world)
    assert got.returncode == 1 and "pr        FAIL:" in got.stdout, got.stdout
    assert world.gh_calls("pr", "ready") == []


def test_a_draft_call_on_an_open_draft_keeps_it_a_draft(world):
    world.gh["workflow"] = CI
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    world.gh["view"]["isDraft"] = True
    got = tail(world, "--draft")
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "ready") == []
    assert world.gh_calls("pr", "edit")[0][2] == "9"


def test_a_draft_call_on_a_ready_pr_leaves_it_and_its_body_alone(world):
    world.gh["workflow"] = CI
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    got = tail(world, "--draft")
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "edit") == [] and world.gh_calls("pr", "ready") == []


def test_a_pr_already_ready_is_not_marked_ready_again(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "ready") == []


def test_a_draft_call_on_a_repo_with_no_pr_checks_pushes_and_opens_nothing(world):
    got = tail(world, "--draft")
    assert got.returncode == 4, got.stdout + got.stderr
    assert "ci        n/a" in got.stdout
    assert not world.remote_has("work")
    assert world.gh_calls("pr", "create") == []


def test_a_draft_call_with_a_dirty_tree_pushes_nothing(world):
    world.gh["workflow"] = CI
    (world.repo / "stray.txt").write_text("x")
    got = tail(world, "--draft")
    assert got.returncode == 1 and "gate      FAIL:" in got.stdout
    assert not world.remote_has("work")


def test_a_slice_opens_into_its_base_and_has_no_closing_check(world):
    world.push(f"{world.head}~1:refs/heads/spec-1")
    sh(world.repo, "git", "fetch", "-q", "origin", env=world.ssh)
    sh(world.repo, "git", "config", "branch.work.base", "spec-1")
    world.gh["view"]["baseRefName"] = "spec-1"
    world.gh["view"]["closingIssuesReferences"] = []
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    create = world.gh_calls("pr", "create")[0]
    assert create[create.index("--base") + 1] == "spec-1"
    assert "closes    n/a" in got.stdout
    assert "listing   n/a" in got.stdout


def test_a_failed_gate_pushes_nothing_and_names_the_steps_left(world):
    (world.repo / "stray.txt").write_text("x")
    got = tail(world)
    assert got.returncode == 1
    assert "gate      FAIL:" in got.stdout and "stray.txt" in got.stdout
    assert "not run: push, pr, listing, settle, closes, cleanup" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


def test_a_stale_reference_stops_unless_it_is_acknowledged(world):
    world.commit("old_tool.py", "y = 2\n")
    world.commit("notes.md", "run old_tool.py\n")
    world.push("HEAD:main")
    sh(world.repo, "git", "mv", "old_tool.py", "new_tool.py")
    sh(world.repo, "git", "commit", "-qm", "rename")
    world.gh["head"] = sh(world.repo, "git", "rev-parse", "HEAD")
    got = tail(world)
    assert got.returncode == 1 and "stale     FAIL:" in got.stdout, got.stdout
    assert "notes.md:1" in got.stdout
    assert not world.remote_has("work")
    got = tail(world, "--stale-ok")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "notes.md:1" in got.stdout


def test_a_slice_body_the_call_accepts_reads_back_as_landed_3210():
    assert frontier_fetch.closed_numbers(BODY) == {7}
    # what a drain read as no landing, and rebuilt: refused below
    assert frontier_fetch.closed_numbers(MID_LINE) == set()


@pytest.mark.parametrize("body", [None, "no closing line\n", "`Closes #7`\n", MID_LINE])
def test_a_body_that_closes_nothing_is_refused_before_the_push(world, body):
    got = tail(world, body=body)
    assert got.returncode == 1 and "preflight  FAIL:" in got.stdout, got.stdout
    assert "body" in got.stdout and "not run: stale, gate" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


def test_a_repo_that_is_not_the_users_is_not_pushed_to(world):
    world.gh["login"] = "someone-else"
    got = tail(world)
    assert got.returncode == 1 and "refusing to push" in got.stdout, got.stdout
    assert not world.remote_has("work")


def test_the_default_branch_is_not_pushed(world):
    sh(world.repo, "git", "checkout", "-q", "main")
    got = tail(world)
    assert got.returncode == 1 and "no work branch" in got.stdout, got.stdout


def test_a_failed_check_fails_settle_and_stops(world):
    world.gh["view"]["statusCheckRollup"][0]["conclusion"] = "FAILURE"
    world.gh["view"]["mergeStateStatus"] = "UNSTABLE"
    got = tail(world)
    assert got.returncode == 1 and "settle    FAIL:" in got.stdout, got.stdout
    assert "not run: closes, cleanup" in got.stdout


def test_checks_still_running_exit_3(world):
    world.gh["view"]["statusCheckRollup"][0]["status"] = "IN_PROGRESS"
    world.gh["view"]["mergeStateStatus"] = "UNSTABLE"
    got = tail(world, "--checks-seconds", "0.01")
    assert got.returncode == 3, got.stdout + got.stderr


def test_a_pr_that_closes_nothing_fails_the_closing_step(world):
    world.gh["view"]["closingIssuesReferences"] = []
    got = tail(world)
    assert got.returncode == 1 and "closes    FAIL:" in got.stdout, got.stdout
    assert "#7" in got.stdout and "not run: cleanup" in got.stdout


def test_a_dry_run_that_reached_no_blocker_line_is_not_none(world):
    (world.bindir / "merge-cleanup").write_text("#!/bin/sh\nexit 1\n")
    got = tail(world)
    assert got.returncode == 1 and "cleanup   FAIL:" in got.stdout, got.stdout
    assert "unknown" in got.stdout


def test_a_reference_to_another_repos_issue_does_not_close_ours(world):
    ref = {"number": 7, "repository": {"name": "other", "owner": {"login": "o"}}}
    world.gh["view"]["closingIssuesReferences"] = [ref]
    got = tail(world)
    assert got.returncode == 1 and "closes    FAIL:" in got.stdout, got.stdout


def test_a_push_url_naming_another_repo_is_refused(world):
    url = "ssh://git@github.com/someone/r.git"
    sh(world.repo, "git", "remote", "set-url", "--push", "origin", url)
    got = tail(world)
    assert got.returncode == 1 and "origin pushes to" in got.stdout, got.stdout
    assert not world.remote_has("work")


def test_an_open_pr_into_another_base_is_not_reused(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "spec-1"}]
    got = tail(world)
    assert got.returncode == 1 and "pr        FAIL:" in got.stdout, got.stdout
    assert world.gh_calls("pr", "edit") == []


@pytest.mark.parametrize(
    "body",
    [
        "Closes #7\n",
        "Closes #7\n\n```\nDoor: two-way: nothing\n```\n",
        "Closes #7\n\n> Door: two-way: nothing\n",
        "Closes #7\n\n- Door: two-way: nothing\n",
        "Closes #7\n\n<!--\nDoor: two-way: nothing\n-->\n",
        "Closes #7\n\nDoor: one-way\n",
        "Closes #7\n\nDoor: maybe\n",
        "Closes #7\n\nDoor: two-way: nothing\nDoor: one-way: published\n",
    ],
)
def test_a_body_lacking_a_bare_door_line_is_refused_before_the_push(world, body):
    got = tail(world, body=body)
    assert got.returncode == 1 and "preflight  FAIL:" in got.stdout, got.stdout
    assert "Door:" in got.stdout and "not run: stale, gate" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


@pytest.mark.parametrize("line", ["SEAMLINE", "  TESTRESULTS  ", "ABCDE"])
def test_a_body_with_a_leftover_placeholder_line_is_refused_naming_it(world, line):
    got = tail(world, body=BODY + f"\n{line}\n")
    assert got.returncode == 1 and "preflight  FAIL:" in got.stdout, got.stdout
    assert f"`{line.strip()}`" in got.stdout and "not run: stale, gate" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


@pytest.mark.parametrize(
    "extra",
    [
        "The SEAMLINE placeholder is gone.",
        "# README",
        "## SEAMLINE",
        "```\nSEAMLINE\n```",
        "ABCD",
        "Seamline",
    ],
)
def test_a_capital_word_in_a_sentence_heading_or_code_block_passes(world, extra):
    got = tail(world, body=BODY + f"\n{extra}\n")
    assert got.returncode == 0, got.stdout + got.stderr


def test_a_one_way_door_body_passes_preflight(world):
    got = tail(world, body="Closes #7\n\nDoor: one-way: a version published\n")
    assert got.returncode == 0, got.stdout + got.stderr
    assert len(world.gh_calls("pr", "create")) == 1


def test_exit_0_records_pr_up_on_the_active_unsettled_clump_and_not_on_failure(world):
    cache = str(world.tmp / ".cache" / "spec-run")
    runfile.start("plain-7", repo=str(world.repo), root=cache)
    runfile.clump(
        "plain-7",
        [7],
        str(world.repo),
        "conv-7",
        root=cache,
        backend="agy",
        subagent_branch="subagent-Worker-7-self-abcd",
    )
    # A settled clump matching the exact workspace is untouched.
    runfile.start("old-7", repo=str(world.repo), root=cache)
    runfile.clump("old-7", [7], str(world.repo), "old-agent", root=cache)
    runfile.land("old-7", 7, world.head, root=cache)

    (world.repo / "stray.txt").write_text("x")
    bad = tail(world)
    assert bad.returncode == 1 and "gate      FAIL:" in bad.stdout, bad.stdout
    assert runfile.load("plain-7", root=cache)["clumps"][0]["pr_up"] is None
    (world.repo / "stray.txt").unlink()

    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert runfile.load("plain-7", root=cache)["clumps"][0]["pr_up"] == 9
    assert runfile.load("old-7", root=cache)["clumps"][0]["pr_up"] is None


def test_corrupt_run_file_fails_under_pr_up_step(world):
    cache = Path(world.tmp / ".cache" / "spec-run")
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "broken.json").write_text("{not json")
    got = tail(world)
    assert got.returncode == 1
    assert "cleanup   pass:" in got.stdout
    assert "pr-up     FAIL:" in got.stdout
    assert "cleanup   FAIL:" not in got.stdout


def test_exit_0_records_pr_up_by_branch_when_worktree_matches_implement_branch(world):
    cache = str(world.tmp / ".cache" / "spec-run")
    world.push(f"{world.head}~1:refs/heads/spec-1")
    sh(world.repo, "git", "fetch", "-q", "origin", env=world.ssh)
    sh(world.repo, "git", "checkout", "-qb", "implement-7")
    sh(world.repo, "git", "config", "branch.implement-7.base", "spec-1")
    world.gh["view"]["baseRefName"] = "spec-1"
    world.gh["view"]["headRefName"] = "implement-7"
    world.gh["view"]["closingIssuesReferences"] = []
    runfile.start("plain-7", repo=str(world.repo), root=cache)
    runfile.clump("plain-7", [7], str(world.tmp / "other-ws"), "conv-7", root=cache)

    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert runfile.load("plain-7", root=cache)["clumps"][0]["pr_up"] == 9


REVALIDATE = SCRIPT.with_name("revalidate.py")
SELECTED = "selector: listed 1 suite from `echo a/a_test.py`\n\n```\na/a_test.py\n```"
REUSED = "\n\ncache: reused 1 suite\n\n```\nb:b_test.py\n```"


def seam_run(world, exit_code=0, narrowed=True, scope=()):
    """A `revalidate.py` run whose command logs one reused suite, as
    `tests/all.sh` does, and exits `exit_code`."""
    log = world.tmp / "seam-runs.jsonl"
    log.touch()
    world.commit(
        "gate.sh",
        'printf \'{"sha":"%s","reused":["b:b_test.py"]}\\n\' "$(git rev-parse HEAD)" '
        f">>{log}\nexit {exit_code}\n",
    )
    section = "## End-to-end seam\n\n- **Seam**: `sh gate.sh`\n"
    if narrowed:
        section += "- **Narrowed**: `sh gate.sh`\n- **Listing**: `echo a/a_test.py`\n"
    world.commit("AGENTS.md", section)
    got = world.run(REVALIDATE, *scope, SEAM_RUNS_LOG=str(log))
    assert got.returncode == exit_code, got.stdout + got.stderr
    world.gh["head"] = sh(world.repo, "git", "rev-parse", "HEAD")


def comments(world):
    return [c[c.index("--body") + 1] for c in world.gh_calls("issue", "comment")]


def test_the_green_runs_listing_and_reuse_go_on_the_pr_once(world):
    seam_run(world)
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert comments(world) == [SELECTED + REUSED]
    assert world.gh_calls("issue", "comment")[0][2] == "9"
    again = tail(world)
    assert again.returncode == 0
    assert comments(world) == []
    assert "listing   pass: already posted" in again.stdout


@pytest.mark.parametrize(
    "case", ["red", "committed since", "no narrowed line", "scoped"]
)
def test_a_run_that_is_not_the_heads_green_narrowed_one_leaves_no_listing(world, case):
    seam_run(
        world,
        int(case == "red"),
        narrowed=case != "no narrowed line",
        scope=["--command", "true"] if case == "scoped" else [],
    )
    if case == "committed since":
        world.gh["head"] = world.commit("shared.py", "x = 2\n")
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert comments(world) == []
    assert "listing   none at " in got.stdout


def test_a_listing_that_cannot_be_posted_is_said_and_posted_by_the_next_call(world):
    seam_run(world)
    world.gh["comment_fails"] = True
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert "listing   not posted, run this again: " in got.stdout
    world.gh["comment_fails"] = False
    assert tail(world).returncode == 0
    assert comments(world) == [SELECTED + REUSED]
