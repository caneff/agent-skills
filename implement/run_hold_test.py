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


def reason(files=("drain/drain.py",), base="main", repo=REPO, prs=(), **kw):
    t = tracker_memory.MemoryTracker(
        repo=repo,
        prs=prs,
        pr_views={7: {"baseRefName": base}},
        pr_files={7: [{"filename": f} for f in files]},
    )
    return run_hold.reason(7, repo, t, **kw)


def run_file(box, controller, landed=None):
    box.runs.mkdir(exist_ok=True)
    (box.runs / "r1.json.lock").touch()
    (box.runs / "r1.json").write_text(
        json.dumps({"controller": controller, "clumps": [{"landed": landed}]})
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
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-me")
    box.agents = [agent("repo-spec-9", session="s-me")]
    with run_hold.drain_mark(pid=111):
        run_hold.own("repo-spec-9")
        assert reason() is None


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
