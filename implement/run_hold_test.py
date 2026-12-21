"""`implement/run_hold.py`: a machinery merge waits while a drain or spec run is alive (#2426).

Seam: `reason` in-process over the in-memory tracker, a stubbed `herdr agent list`, an isolated
HOME and run-file dir, and real drain locks.
"""

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

import run_hold
import shellcmd
import tracker_memory

REPO = "me/skills"


@pytest.fixture
def box(tmp_path, monkeypatch):
    """An idle box: no drain, no agent, no run file. `box.agents` is what herdr lists."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("RUN_HOLD_REPO", REPO)
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path / "runs"))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    box = SimpleNamespace(agents=[], runs=tmp_path / "runs", herdr_down=False)

    def herdr(args, **kw):
        if box.herdr_down:
            raise shellcmd.CmdError("herdr agent list: no server")
        return SimpleNamespace(stdout=json.dumps({"result": {"agents": box.agents}}))

    monkeypatch.setattr(shellcmd, "herdr", herdr)
    monkeypatch.setattr(run_hold, "default_name", lambda: "main")
    box.slugs = {}  # checkout path -> origin slug; any other is REPO
    box.others = {}  # slug -> the tracker `run_hold.Tracker(slug)` answers
    monkeypatch.setattr(shellcmd, "origin_slug", lambda path: box.slugs.get(path, REPO))
    monkeypatch.setattr(run_hold, "Tracker", lambda slug: box.others[slug])
    return box


def agent(name, status="working", session="s-other", cwd="/elsewhere"):
    return {
        "name": name,
        "agent_status": status,
        "agent_session": {"value": session},
        "cwd": cwd,
    }


def own_spec(n):
    """The workspace of spec #n's run in the machinery checkout."""
    return str(run_hold.ROOT / ".claude" / "worktrees" / f"spec-{n}")


def reason(
    files=("drain/drain.py",),
    base="main",
    repo=REPO,
    prs=(),
    issues=(),
    view=None,
    **kw,
):
    t = tracker_memory.MemoryTracker(
        repo=repo,
        prs=prs,
        issues=issues,
        pr_views={7: {"baseRefName": base, **(view or {})}},
        pr_files={7: [{"filename": f} for f in files]},
    )
    return run_hold.reason(7, repo, t, **kw)


def run_file(box, controller, landed=None, run="r1", repo="/src/skills", pr=None):
    box.runs.mkdir(exist_ok=True)
    (box.runs / f"{run}.json.lock").touch()
    (box.runs / f"{run}.json").write_text(
        json.dumps(
            {
                "controller": controller,
                "repo": repo,
                "clumps": [{"landed": landed, "pr_up": pr}],
            }
        )
    )


def test_an_idle_box_holds_nothing(box):
    assert reason() is None


@pytest.mark.parametrize(
    "path",
    [
        "implement/SKILL.md",
        "implement-spec/loop.py",
        "drain/drain.py",
        "flow/lane/src/lib.rs",
    ],
)
def test_a_live_spec_run_holds_each_machinery_path(box, path):
    box.agents = [agent("repo-spec-9", "idle")]
    said = reason(files=("README.md", path))
    assert "repo-spec-9" in said and path in said


def test_a_rename_out_of_a_machinery_directory_is_held(box):
    box.agents = [agent("repo-spec-9")]
    t = tracker_memory.MemoryTracker(
        repo=REPO,
        pr_views={7: {"baseRefName": "main"}},
        pr_files={7: [{"filename": "common/x.py", "previous_filename": "drain/x.py"}]},
    )
    assert "repo-spec-9" in run_hold.reason(7, REPO, t)


@pytest.mark.parametrize(
    "kw",
    [
        {"files": ("common/tracker.py", "flow/lane-install.sh", "docs/drain/x.md")},
        {"base": "spec-12"},
        {"repo": "me/other"},
    ],
)
def test_a_merge_that_changes_no_machinery_in_place_is_not_held(box, kw):
    box.agents = [agent("repo-spec-9")]
    assert reason(**kw) is None


@pytest.mark.parametrize("name", ["repo-12", "skills-spec-ctl", None])
def test_a_session_that_is_no_run_holds_nothing(box, name):
    box.agents = [agent(name)]
    assert reason() is None


def test_a_done_spec_pane_holds_nothing(box):
    box.agents = [agent("repo-spec-9", "done")]
    assert reason() is None


def test_the_merging_session_does_not_hold_its_own_run(box, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-me")
    box.agents = [agent("repo-spec-9", session="s-me")]
    assert reason() is None


def test_a_run_file_names_a_spec_run_whose_pane_has_another_name(box):
    box.agents = [agent("repo-ctl", "idle")]
    run_file(box, "repo-ctl")
    assert "repo-ctl" in reason()


def test_a_run_file_with_every_clump_settled_holds_nothing(box):
    box.agents = [agent("repo-ctl")]
    run_file(box, "repo-ctl", landed="a" * 40)
    assert reason() is None


def test_a_file_that_is_no_run_file_holds_nothing(box):
    box.runs.mkdir()
    (box.runs / "r1.inflight.json").write_text("[]")
    (box.runs / "ws-9.json").write_text("{}")
    assert reason() is None


def test_a_run_file_nobody_has_written_for_two_days_holds_nothing(box):
    box.agents = [agent("repo-ctl")]
    run_file(box, "repo-ctl")
    old = time.time() - 49 * 3600
    os.utime(box.runs / "r1.json", (old, old))
    assert reason() is None


@pytest.mark.parametrize("status", ["idle"])
def test_a_spec_run_waiting_only_on_its_integration_pr_holds_nothing(box, status):
    box.agents = [agent("repo-spec-9", status, cwd=own_spec(9))]
    assert reason(prs=[{"number": 7, "url": "u", "head": "spec-9"}]) is None


@pytest.mark.parametrize(
    "status,cwd,prs",
    [
        ("working", own_spec, [{"number": 7, "url": "u", "head": "spec-9"}]),
        ("idle", own_spec, []),
        ("idle", None, [{"number": 7, "url": "u", "head": "spec-9"}]),
    ],
)
def test_a_spec_run_not_finished_here_still_holds(box, status, cwd, prs):
    box.agents = [agent("repo-spec-9", status, cwd=cwd(9) if cwd else "/other/spec-9")]
    assert "repo-spec-9" in reason(prs=prs)


def test_a_live_drain_holds_and_a_released_one_does_not(box):
    with run_hold.drain_mark(pid=111):
        assert "drain (pid 111)" in reason()
    assert reason() is None


def test_a_drain_does_not_hold_its_own_merge(box):
    with run_hold.drain_mark():
        assert reason() is None


def test_a_spec_run_does_not_wait_on_the_drain_that_started_it(box, monkeypatch):
    """drain hands a spec run to its host session (`<repo>-host`), which may land a
    one-slice spec's slice itself while that drain is alive."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-me")
    box.agents = [agent("skills-host", "idle", session="s-me")]
    run_file(box, "drain", pr=7)
    with run_hold.drain_mark(pid=111):
        run_hold.own("skills-host")
        assert reason() is None


def test_a_drain_run_whose_host_outlives_the_drain_still_holds(box):
    """A spec run drain handed its host (run-file controller `drain`) is alive while that
    host is, whether or not a drain is (#2426 F1)."""
    box.agents = [agent("skills-host", "idle")]
    run_file(box, "drain")
    assert "spec run (run r1, host skills-host)" in (reason() or "")


@pytest.mark.parametrize("host", [None, "done", "other-host"])
def test_a_drain_run_with_no_live_host_holds_nothing(box, host):
    box.agents = (
        []
        if host is None
        else [
            agent(
                host if host != "done" else "skills-host",
                "done" if host == "done" else "idle",
            )
        ]
    )
    run_file(box, "drain")
    assert reason() is None


def test_a_drain_run_with_every_clump_settled_holds_nothing(box):
    box.agents = [agent("skills-host", "idle")]
    run_file(box, "drain", landed="a" * 40)
    assert reason() is None


def test_the_host_merging_its_own_runs_pr_still_waits_on_its_other_run(
    box, monkeypatch
):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-me")
    box.agents = [agent("skills-host", "idle", session="s-me")]
    run_file(box, "drain", pr=7)
    assert reason() is None
    run_file(box, "drain", run="r2", pr=8)
    said = reason() or ""
    assert "run r2" in said and "run r1" not in said


def test_another_session_merging_a_drain_runs_pr_waits_on_that_run(box):
    box.agents = [agent("skills-host", "idle")]
    run_file(box, "drain", pr=7)
    assert "run r1" in (reason() or "")


@pytest.mark.parametrize("backend", ["claude", "agy"])
def test_the_host_names_are_the_ones_drain_gives_its_host(backend):
    sys.path.insert(0, str(HERE.parent / "drain"))
    import drain_dispatch

    root = "/src/a-checkout-name-long-enough-to-be-cut"
    ctx = SimpleNamespace(root=root, backend=backend)
    assert drain_dispatch.host_name(ctx) in run_hold.hosts_of(root)


def test_a_drain_run_on_the_agy_host_holds(box):
    box.agents = [agent("skills-host-agy", "idle")]
    run_file(box, "drain")
    assert "host skills-host-agy" in (reason() or "")


@pytest.mark.parametrize("broken", ["herdr", "files", "run file"])
def test_an_unreadable_answer_holds_the_merge(box, broken):
    if broken == "herdr":
        box.herdr_down = True
    if broken == "run file":
        box.runs.mkdir()
        (box.runs / "r1.json.lock").touch()
        (box.runs / "r1.json").write_text("{")
    t = tracker_memory.MemoryTracker(
        repo=REPO,
        pr_views={7: {"baseRefName": "main"}},
        pr_files={7: [{"filename": "drain/x.py"}]},
        broken={"pr_files": "gh: rate limited"} if broken == "files" else None,
    )
    assert "cannot tell" in run_hold.reason(7, REPO, t)


def test_a_drain_does_not_wait_on_the_runs_of_the_host_it_handed_a_spec_run(box):
    box.agents = [agent("skills-host", "idle")]
    run_file(box, "drain")
    with run_hold.drain_mark():
        run_hold.own("skills-host")
        assert reason() is None


def slice_issue(n, blockers, state="open", parent=9):
    return {"number": n, "state": state, "parent": parent, "blockers": blockers}


CLOSING = {"closingIssuesReferences": [{"number": 3}, {"number": 4}]}


@pytest.mark.parametrize(
    "view",
    [CLOSING, {"body": "Closes #3\nCloses #4"}, {"body": "Fixes #3, #4"}],
)
def test_an_idle_spec_run_blocked_only_on_what_the_pr_closes_holds_nothing(box, view):
    box.agents = [agent("repo-spec-9", "idle", cwd=own_spec(9))]
    issues = [
        slice_issue(10, [3, 4]),
        slice_issue(11, [3]),
        slice_issue(12, [], "closed"),
    ]
    assert reason(issues=issues, view=view) is None


@pytest.mark.parametrize(
    "name,issues,status",
    [
        ("blocked on another open issue", [slice_issue(10, [3, 5])], "idle"),
        (
            "a slice with no blocker",
            [slice_issue(10, [3]), slice_issue(11, [])],
            "idle",
        ),
        ("a foreign blocker", [slice_issue(10, ["o/r#3"])], "idle"),
        ("no open slice", [slice_issue(10, [3], "closed")], "idle"),
        ("another spec's slice", [slice_issue(10, [3], parent=8)], "idle"),
        ("still working", [slice_issue(10, [3])], "working"),
    ],
)
def test_a_spec_run_not_waiting_only_on_this_merge_still_holds(
    box, name, issues, status
):
    box.agents = [agent("repo-spec-9", status, cwd=own_spec(9))]
    assert "repo-spec-9" in reason(issues=issues, view=CLOSING), name


def test_a_pr_that_closes_nothing_exempts_no_run(box):
    box.agents = [agent("repo-spec-9", "idle", cwd=own_spec(9))]
    assert "repo-spec-9" in reason(issues=[slice_issue(10, [3])])


def test_an_unreadable_slice_list_holds_the_merge(box):
    box.agents = [agent("repo-spec-9", "idle", cwd=own_spec(9))]
    t = tracker_memory.MemoryTracker(
        repo=REPO,
        pr_views={7: {"baseRefName": "main", **CLOSING}},
        pr_files={7: [{"filename": "drain/x.py"}]},
        broken={"sub_issues": "gh: rate limited"},
    )
    assert "cannot tell" in run_hold.reason(7, REPO, t)


SM_WORKTREE = "/src/sm/.claude/worktrees/spec-9"


def other_repo(box, blockers, state="open"):
    """A spec run in another repo (`me/sm`), whose slice #10 has `blockers`."""
    box.slugs["/src/sm"] = "me/sm"
    box.others["me/sm"] = tracker_memory.MemoryTracker(
        repo="me/sm",
        issues=[{"number": 10, "state": state, "parent": 9, "blockers": blockers}],
    )
    box.agents = [agent("sm-spec-9", "idle", cwd=SM_WORKTREE)]


def test_a_spec_run_in_another_repo_blocked_only_on_this_prs_issues_holds_nothing(box):
    other_repo(box, [f"{REPO}#3", f"{REPO.upper()}#4"])
    # a same-numbered spec in the merging repo has an unblocked slice: it must not be read
    assert reason(view=CLOSING, issues=[slice_issue(11, [])]) is None


@pytest.mark.parametrize(
    "blockers", [[3], ["me/else#3"], [f"{REPO}#3", f"{REPO}#5"]], ids=str
)
def test_a_spec_run_in_another_repo_blocked_on_anything_else_holds(box, blockers):
    other_repo(box, blockers)
    assert "sm-spec-9" in reason(view=CLOSING)


def test_a_spec_run_with_a_slice_of_unreadable_state_holds_the_merge(box):
    other_repo(box, [f"{REPO}#3"], state=None)
    assert "cannot tell" in reason(view=CLOSING)


def test_a_spec_run_whose_pane_is_no_worktree_holds(box):
    box.agents = [agent("repo-spec-9", "idle", cwd="/elsewhere")]
    assert "repo-spec-9" in reason(issues=[slice_issue(10, [3])], view=CLOSING)


def test_a_pr_view_nobody_needs_is_never_read(box):
    """With no idle spec run, the PR's closes are not fetched: a failing read cannot defer."""
    t = tracker_memory.MemoryTracker(
        repo=REPO,
        pr_views={7: {"baseRefName": "main"}},
        pr_files={7: [{"filename": "drain/x.py"}]},
    )
    reads = []
    real = t.pr_view
    t.pr_view = lambda pr, fields: (reads.append(fields), real(pr, fields))[1]
    assert run_hold.reason(7, REPO, t) is None
    assert reads == ["baseRefName"]


def test_a_closing_reference_in_another_repo_is_not_this_repos_issue(box):
    box.agents = [agent("repo-spec-9", "idle", cwd=own_spec(9))]
    other = {"number": 3, "repository": {"name": "x", "owner": {"login": "me"}}}
    assert "repo-spec-9" in reason(
        issues=[slice_issue(10, [3])], view={"closingIssuesReferences": [other]}
    )
