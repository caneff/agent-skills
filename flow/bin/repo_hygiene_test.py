"""Contract tests for flow/bin/repo-hygiene (#2013).

Each test runs the command as Chris would, against a throwaway git repo with a
bare origin and a stub `gh` on PATH that answers from fixture files. Nothing
touches a real repo or the network.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "../../common"))
import fixture_identity

SCRIPT = Path(__file__).with_name("repo-hygiene")

STUB_GH = """#!PYTHON
# Answers `gh <noun> list` from $HYG_FIX/<noun>.json; $HYG_FIX/fail-<noun> makes it fail
# with a valid-looking empty list on stdout, so only its exit status says it failed.
# `workflow` is derived from run.json; `run --workflow W` is that workflow's runs, newest
# first, cut to --limit; `pr --state merged` reads prmerged.json. $HYG_FIX/pr-next.json
# replaces pr.json after the first `pr list` that asks for `mergeable`, as GitHub's answer
# changes once it has been asked to work mergeability out.
import json, os, sys
a = sys.argv[1:]
noun = a[0]
fix = os.environ["HYG_FIX"]
if os.path.exists(f"{fix}/fail-{noun}"):
    print("[]")
    sys.stderr.write("gh: HTTP 401\\n")
    sys.exit(1)
arg = lambda f: a[a.index(f) + 1] if f in a else None
if noun == "api":
    # `gh api --paginate --slurp users/<owner>/repos`: a list of pages, from repos.json
    if not a[-1].startswith("users/caneff/repos"):
        sys.exit(f"unexpected api path: {a[-1]}")
    # As gh does: one page without --paginate, concatenated arrays without --slurp.
    raw = open(f"{fix}/repos.json").read()
    if "--slurp" in a and "--paginate" not in a:
        sys.exit("--paginate required when passing --slurp")
    if "--slurp" in a:
        print(raw)
    elif "--paginate" in a:
        print("".join(json.dumps(p) for p in json.loads(raw)))
    else:
        print(json.dumps(json.loads(raw)[0]))
elif noun == "workflow":
    names = sorted({r["workflowName"] for r in json.load(open(f"{fix}/run.json"))})
    print(json.dumps([{"name": n, "state": "active"} for n in names]))
elif noun == "run":
    runs = [r for r in json.load(open(f"{fix}/run.json")) if r["workflowName"] == arg("--workflow")]
    runs.sort(key=lambda r: r["createdAt"], reverse=True)
    print(json.dumps(runs[: int(arg("--limit"))]))
elif noun == "pr" and arg("--state") == "merged":
    print(open(f"{fix}/prmerged.json").read())
else:
    print(open(f"{fix}/{noun}.json").read())
    if noun == "pr" and "mergeable" in arg("--json") and os.path.exists(f"{fix}/pr-next.json"):
        os.replace(f"{fix}/pr-next.json", f"{fix}/pr.json")
"""


def git(cwd, *args):
    env = {**os.environ, **fixture_identity.env()}
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout


class World:
    def __init__(self, tmp):
        self.tmp = tmp
        self.origin = tmp / "origin.git"
        self.repo = tmp / "repo"
        self.fix = tmp / "fix"
        self.bin = tmp / "bin"
        self.fix.mkdir()
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(STUB_GH.replace("PYTHON", sys.executable, 1))
        gh.chmod(0o755)
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True
        )
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        fixture_identity.configure(str(self.repo), str(tmp))
        git(self.repo, "remote", "add", "origin", "https://github.com/caneff/demo.git")
        git(
            self.repo,
            "config",
            "url." + str(self.origin) + ".insteadOf",
            "https://github.com/caneff/demo.git",
        )
        (self.repo / "a.txt").write_text("a\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")
        self.gh(pr=[], prmerged=[], issue=[], run=[], repos=[[]])

    def gh(self, **nouns):
        for noun, data in nouns.items():
            (self.fix / f"{noun}.json").write_text(json.dumps(data))

    def fail(self, noun):
        (self.fix / f"fail-{noun}").write_text("")

    def run(self, *args, gh=True):
        """Run with a built environment: no real HOME, GH_* or GIT_* leaks in, and `gh` is the
        stub or absent, whatever is installed on the host."""
        tools = self.tmp / "tools"
        tools.mkdir(exist_ok=True)
        for t in ("git", "du", "find"):
            link = tools / t
            if not link.exists():
                link.symlink_to(shutil.which(t))
        home = self.tmp / "home"
        home.mkdir(exist_ok=True)
        env = {
            "HYG_FIX": str(self.fix),
            "HOME": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PATH": f"{self.bin}:{tools}" if gh else str(tools),
        }
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), *args],
            capture_output=True,
            text=True,
            env=env,
        )


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def section(out, name):
    """The lines under `== name ==`, up to the next heading."""
    lines = out.splitlines()
    start = lines.index(f"== {name} ==") + 1
    body = []
    for line in lines[start:]:
        if line.startswith("== "):
            break
        body.append(line)
    return "\n".join(body)


def open_pr(number, head="x", days=0, mergeable="MERGEABLE"):
    """One `gh pr list` row, last updated `days` ago."""
    updated = datetime.now(UTC) - timedelta(days=days)
    return {
        "number": number,
        "title": f"title {number}",
        "url": f"https://x/pull/{number}",
        "headRefName": head,
        "updatedAt": updated.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mergeable": mergeable,
    }


def test_clean_repo_reports_every_check_as_ran_and_exits_zero(world):
    r = world.run()
    assert r.returncode == 0, r.stderr
    for name in (
        "worktrees",
        "branches",
        "open PRs",
        "scheduled runs",
        "unlabelled tickets",
        "bot tickets",
        "ignored folders",
        "PR creation policy",
    ):
        assert section(r.stdout, name).strip() == "none", name


def test_no_gh_on_path_says_the_gh_checks_did_not_run_never_none(world):
    r = world.run(gh=False)
    assert r.returncode == 3
    for name in (
        "worktrees",
        "branches",
        "open PRs",
        "scheduled runs",
        "unlabelled tickets",
        "bot tickets",
        "PR creation policy",
    ):
        body = section(r.stdout, name)
        assert body.startswith("did not run:"), (name, body)
        assert "none" not in body
    assert "gh" in section(r.stdout, "scheduled runs")


def test_one_failing_gh_call_fails_only_its_own_checks(world):
    world.gh(
        run=[
            {
                "workflowName": "nightly",
                "conclusion": "success",
                "url": "u",
                "createdAt": "2026-11-21T00:00:00Z",
            }
        ]
    )
    world.fail("run")
    r = world.run()
    assert r.returncode == 3
    assert section(r.stdout, "scheduled runs").startswith("did not run:")
    assert section(r.stdout, "unlabelled tickets").strip() == "none"


def test_failing_pr_list_fails_the_branches_check_not_an_empty_pr_list(world):
    git(world.repo, "branch", "old-merged")
    world.fail("pr")
    r = world.run()
    assert section(r.stdout, "branches").startswith("did not run:")
    assert "old-merged" not in section(r.stdout, "branches")


def test_a_list_as_long_as_the_fetch_limit_is_cut_off_not_complete(world):
    world.gh(
        issue=[
            {
                "number": n,
                "title": "t",
                "labels": [{"name": "x"}],
                "author": {"login": "c"},
                "comments": [],
                "assignees": [],
            }
            for n in range(1000)
        ]
    )
    body = section(world.run().stdout, "unlabelled tickets")
    assert body.startswith("did not run:") and "cut off" in body


def test_dirty_worktree_without_a_pr_is_listed_and_a_pr_clears_it(world, tmp_path):
    wt = tmp_path / "wt"
    git(world.repo, "worktree", "add", "-q", "-b", "implement-7", str(wt))
    (wt / "new.txt").write_text("wip\n")
    r = world.run()
    assert "implement-7" in section(r.stdout, "worktrees")
    assert "uncommitted" in section(r.stdout, "worktrees")
    world.gh(pr=[open_pr(9, "implement-7")])
    r = world.run()
    assert section(r.stdout, "worktrees").strip() == "none"


def test_dirty_primary_checkout_is_not_a_worktree_finding(world):
    (world.repo / "wip.txt").write_text("wip\n")
    assert section(world.run().stdout, "worktrees").strip() == "none"


def test_clean_worktree_without_a_pr_is_not_listed(world, tmp_path):
    git(world.repo, "worktree", "add", "-q", "-b", "implement-8", str(tmp_path / "wt"))
    assert section(world.run().stdout, "worktrees").strip() == "none"


def test_merged_branch_is_listed_with_the_delete_it_would_run(world):
    git(world.repo, "branch", "old-merged")
    r = world.run()
    body = section(r.stdout, "branches")
    assert "old-merged" in body
    assert "merged into origin/main" in body
    assert f"! git -C {world.repo} branch -d old-merged" in body
    assert (
        subprocess.run(
            ["git", "-C", str(world.repo), "rev-parse", "--verify", "old-merged"],
            capture_output=True,
        ).returncode
        == 0
    ), "the command must not delete"


def test_branch_whose_pr_merged_at_its_tip_is_listed_even_though_git_calls_it_unmerged(
    world,
):
    git(world.repo, "checkout", "-q", "-b", "squashed")
    (world.repo / "c.txt").write_text("c\n")
    git(world.repo, "add", "c.txt")
    git(world.repo, "commit", "-q", "-m", "work")
    tip = git(world.repo, "rev-parse", "HEAD").strip()
    git(world.repo, "checkout", "-q", "main")
    assert "squashed" not in section(world.run().stdout, "branches")
    world.gh(prmerged=[{"headRefOid": tip}])
    body = section(world.run().stdout, "branches")
    assert "squashed" in body and "squash" in body
    assert f"! git -C {world.repo} branch -D squashed" in body


def test_old_unmerged_branch_without_a_pr_is_listed_without_a_delete_line(world):
    git(world.repo, "checkout", "-q", "-b", "stale-work")
    (world.repo / "b.txt").write_text("b\n")
    git(world.repo, "add", "b.txt")
    old = "2020-01-01T00:00:00"
    env = {
        **os.environ,
        **fixture_identity.env(),
        "GIT_AUTHOR_DATE": old,
        "GIT_COMMITTER_DATE": old,
    }
    subprocess.run(
        ["git", "-C", str(world.repo), "commit", "-q", "-m", "old"], check=True, env=env
    )
    git(world.repo, "checkout", "-q", "main")
    body = section(world.run().stdout, "branches")
    assert "stale-work" in body and "unmerged" in body
    assert "branch -d stale-work" not in body
    assert (
        section(world.run("--stale-days", "36500").stdout, "branches").strip() == "none"
    )
    world.gh(pr=[open_pr(3, "stale-work")])
    assert section(world.run().stdout, "branches").strip() == "none"


def test_red_scheduled_run_is_listed_only_when_it_is_the_latest_of_its_workflow(world):
    world.gh(
        run=[
            {
                "workflowName": "nightly",
                "conclusion": "success",
                "url": "https://x/2",
                "createdAt": "2026-11-21T00:00:00Z",
            },
            {
                "workflowName": "nightly",
                "conclusion": "failure",
                "url": "https://x/1",
                "createdAt": "2026-11-20T00:00:00Z",
            },
            {
                "workflowName": "audit",
                "conclusion": "failure",
                "url": "https://x/3",
                "createdAt": "2026-11-22T00:00:00Z",
            },
        ]
    )
    body = section(world.run().stdout, "scheduled runs")
    assert "audit" in body and "https://x/3" in body
    assert "nightly" not in body


def test_unlabelled_ticket_is_listed(world):
    world.gh(
        issue=[
            {
                "number": 5,
                "title": "no label",
                "labels": [],
                "author": {"login": "caneff", "is_bot": False},
                "comments": [],
                "assignees": [],
            },
            {
                "number": 6,
                "title": "has label",
                "labels": [{"name": "backlog"}],
                "author": {"login": "caneff", "is_bot": False},
                "comments": [],
                "assignees": [],
            },
        ]
    )
    body = section(world.run().stdout, "unlabelled tickets")
    assert "#5" in body and "no label" in body
    assert "#6" not in body


def test_bot_ticket_with_no_comment_and_no_assignee_is_listed(world):
    bot = {"login": "app/sweeper", "is_bot": True}
    lab = [{"name": "needs-triage"}]
    world.gh(
        issue=[
            {
                "number": 11,
                "title": "unread",
                "labels": lab,
                "author": bot,
                "comments": [],
                "assignees": [],
            },
            {
                "number": 12,
                "title": "answered",
                "labels": lab,
                "author": bot,
                "comments": [{"body": "seen"}],
                "assignees": [],
            },
            {
                "number": 13,
                "title": "taken",
                "labels": lab,
                "author": bot,
                "comments": [],
                "assignees": [{"login": "caneff"}],
            },
        ]
    )
    body = section(world.run().stdout, "bot tickets")
    assert "#11" in body
    assert "#12" not in body and "#13" not in body


def test_login_ending_in_bot_suffix_counts_as_a_bot(world):
    world.gh(
        issue=[
            {
                "number": 21,
                "title": "dependabot one",
                "labels": [{"name": "x"}],
                "author": {"login": "dependabot[bot]", "is_bot": False},
                "comments": [],
                "assignees": [],
            }
        ]
    )
    assert "#21" in section(world.run().stdout, "bot tickets")


def test_big_ignored_folder_is_listed_with_size_and_the_rm_it_would_run(world):
    (world.repo / ".gitignore").write_text("cache/\n")
    git(world.repo, "add", ".gitignore")
    git(world.repo, "commit", "-q", "-m", "ignore")
    (world.repo / "cache").mkdir()
    (world.repo / "cache" / "blob").write_bytes(b"x" * 2_000_000)
    r = world.run("--min-ignored-mb", "1")
    body = section(r.stdout, "ignored folders")
    assert "cache" in body and "MB" in body
    assert f"! rm -r -- {world.repo}/cache" in body
    assert (world.repo / "cache" / "blob").exists(), "the command must not delete"
    assert section(world.run().stdout, "ignored folders").strip() == "none"


def test_ignored_folder_holding_a_worktree_is_listed_without_a_delete_line(
    world, tmp_path
):
    (world.repo / ".gitignore").write_text(".claude/\n")
    git(world.repo, "add", ".gitignore")
    git(world.repo, "commit", "-q", "-m", "ignore")
    git(
        world.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "w1",
        str(world.repo / ".claude" / "wt"),
    )
    (world.repo / ".claude" / "wt" / "blob").write_bytes(b"x" * 2_000_000)
    body = section(world.run("--min-ignored-mb", "1").stdout, "ignored folders")
    assert ".claude" in body and "no delete proposed" in body and "rm -r" not in body


def test_ignored_folder_holding_a_nested_git_checkout_gets_no_delete_line(world):
    (world.repo / ".gitignore").write_text("clones/\n")
    git(world.repo, "add", ".gitignore")
    git(world.repo, "commit", "-q", "-m", "ignore")
    inner = world.repo / "clones" / "other"
    inner.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(inner)], check=True)
    (inner / "blob").write_bytes(b"x" * 2_000_000)
    body = section(world.run("--min-ignored-mb", "1").stdout, "ignored folders")
    assert "clones" in body and "no delete proposed" in body and "rm -r" not in body


def test_ignored_folder_with_a_non_ascii_name_is_measured_not_a_failure(world):
    (world.repo / ".gitignore").write_text("caché/\n")
    git(world.repo, "add", ".gitignore")
    git(world.repo, "commit", "-q", "-m", "ignore")
    (world.repo / "caché").mkdir()
    (world.repo / "caché" / "blob").write_bytes(b"x" * 2_000_000)
    r = world.run("--min-ignored-mb", "1")
    assert "caché" in section(r.stdout, "ignored folders")
    assert r.returncode == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_unreadable_ignored_folder_fails_the_check_never_reads_as_empty(world):
    (world.repo / ".gitignore").write_text("cache/\n")
    git(world.repo, "add", ".gitignore")
    git(world.repo, "commit", "-q", "-m", "ignore")
    locked = world.repo / "cache" / "locked"
    locked.mkdir(parents=True)
    (locked / "x").write_text("x")
    locked.chmod(0)
    try:
        r = world.run()
    finally:
        locked.chmod(0o755)
    assert r.returncode == 3
    assert section(r.stdout, "ignored folders").startswith("did not run:")


def test_repo_without_a_github_remote_says_the_gh_checks_did_not_run(world):
    git(world.repo, "remote", "set-url", "origin", str(world.origin))
    r = world.run()
    assert r.returncode == 3
    assert "GitHub remote" in section(r.stdout, "unlabelled tickets")


def test_open_pr_untouched_for_stale_days_or_conflicting_is_listed(world):
    world.gh(
        pr=[
            open_pr(1, days=40),
            open_pr(2, mergeable="CONFLICTING"),
            open_pr(3, days=5),
        ]
    )
    r = world.run()
    assert r.returncode == 0, r.stderr
    body = section(r.stdout, "open PRs")
    assert "#1 title 1" in body and "untouched for 40 days" in body
    assert "#2 title 2" in body and "in conflict" in body
    assert "https://x/pull/2" in body
    assert "#3" not in body
    assert "!" not in body, "list only: no command is proposed"


def test_stale_days_sets_how_long_an_open_pr_may_sit(world):
    world.gh(pr=[open_pr(3, days=5)])
    assert "#3" in section(world.run("--stale-days", "4").stdout, "open PRs")
    assert section(world.run().stdout, "open PRs").strip() == "none"


def test_open_pr_exactly_stale_days_old_is_stale(world):
    world.gh(pr=[open_pr(3, days=5)])
    assert "#3" in section(world.run("--stale-days", "5").stdout, "open PRs")
    assert section(world.run("--stale-days", "6").stdout, "open PRs").strip() == "none"


def test_conflict_state_github_has_not_computed_yet_is_asked_again(world):
    world.gh(pr=[open_pr(4, mergeable="UNKNOWN")])
    (world.fix / "pr-next.json").write_text(
        json.dumps([open_pr(4, mergeable="CONFLICTING")])
    )
    body = section(world.run().stdout, "open PRs")
    assert "#4" in body and "in conflict" in body


def test_conflict_state_that_stays_unknown_is_listed_never_read_as_clean(world):
    world.gh(pr=[open_pr(4, mergeable="UNKNOWN")])
    body = section(world.run().stdout, "open PRs")
    assert "#4" in body and "conflict state unknown" in body


def public_repo(name, policy="collaborators_only", **over):
    """One row of `GET /users/{owner}/repos`, which lists public repos only."""
    row = {
        "full_name": f"caneff/{name}",
        "archived": False,
        "has_pull_requests": True,
        "pull_request_creation_policy": policy,
    }
    return {**row, **over}


def test_public_repo_open_to_stranger_prs_is_listed_with_the_command_that_closes_it(
    world,
):
    world.gh(
        repos=[
            [public_repo("closed"), public_repo("open-one", "all")],
            [public_repo("on-page-two", "all")],
        ]
    )
    r = world.run()
    assert r.returncode == 0, r.stderr
    body = section(r.stdout, "PR creation policy")
    assert "caneff/open-one" in body and "caneff/on-page-two" in body
    assert "caneff/closed" not in body
    assert (
        "! gh api -X PATCH repos/caneff/open-one"
        " -f pull_request_creation_policy=collaborators_only"
    ) in body


def test_repo_that_takes_no_prs_needs_no_policy(world):
    world.gh(
        repos=[
            [
                public_repo("old", "all", archived=True),
                public_repo("no-prs", "all", has_pull_requests=False),
            ]
        ]
    )
    assert section(world.run().stdout, "PR creation policy").strip() == "none"


def test_answer_without_the_policy_field_did_not_run_never_none(world):
    row = public_repo("demo")
    del row["pull_request_creation_policy"]
    world.gh(repos=[[row]])
    r = world.run()
    assert r.returncode == 3
    body = section(r.stdout, "PR creation policy")
    assert body.startswith("did not run:") and "caneff/demo" in body


@pytest.mark.parametrize("answer", ["", "{}", "[]", "[{}]", '[{"message": "Not Found"}]'])
def test_unreadable_repo_list_did_not_run_never_none(world, answer):
    (world.fix / "repos.json").write_text(answer)
    r = world.run()
    assert r.returncode == 3
    assert section(r.stdout, "PR creation policy").startswith("did not run:")


def test_repo_row_missing_a_field_names_the_field(world):
    row = public_repo("demo")
    del row["archived"]
    world.gh(repos=[[row]])
    r = world.run()
    assert r.returncode == 3
    body = section(r.stdout, "PR creation policy")
    assert body.startswith("did not run:") and "'archived'" in body
