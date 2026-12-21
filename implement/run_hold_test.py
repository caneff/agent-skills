"""`implement/run_hold.py`: a machinery merge waits while a drain is alive (#2426).

Seam: `reason` in-process over the in-memory tracker, an isolated HOME and real drain locks.
"""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))

import run_hold
import tracker_memory

REPO = "me/skills"


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    """An idle box: no drain."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("RUN_HOLD_REPO", REPO)
    monkeypatch.setattr(run_hold, "default_name", lambda: "main")


def reason(files=("drain/drain.py",), base="main", repo=REPO, broken=None):
    t = tracker_memory.MemoryTracker(
        repo=repo,
        pr_views={7: {"baseRefName": base}},
        pr_files={7: [f if isinstance(f, dict) else {"filename": f} for f in files]},
        broken=broken,
    )
    return run_hold.reason(7, repo, t)


def test_an_idle_box_holds_nothing():
    assert reason() is None


@pytest.mark.parametrize(
    "path",
    [
        "implement/SKILL.md",
        "implement-spec/runfile.py",
        "drain/drain.py",
        "flow/lane/src/lib.rs",
    ],
)
def test_a_live_drain_holds_each_machinery_path_and_a_released_one_does_not(path):
    with run_hold.drain_mark(pid=111):
        said = reason(files=("README.md", path))
        assert "drain (pid 111)" in said and path in said
    assert reason(files=("README.md", path)) is None


def test_a_rename_out_of_a_machinery_directory_is_held():
    with run_hold.drain_mark(pid=111):
        assert "drain/x.py" in reason(
            files=[{"filename": "common/x.py", "previous_filename": "drain/x.py"}]
        )


@pytest.mark.parametrize(
    "kw",
    [
        {"files": ("common/tracker.py", "flow/lane-install.sh", "docs/drain/x.md")},
        {"base": "spec-12"},
        {"repo": "me/other"},
    ],
)
def test_a_merge_that_changes_no_machinery_in_place_is_not_held(kw):
    with run_hold.drain_mark(pid=111):
        assert reason(**kw) is None


def test_a_drain_does_not_hold_its_own_merge():
    with run_hold.drain_mark():
        assert reason() is None


def test_an_unreadable_answer_holds_the_merge():
    assert "cannot tell" in reason(broken={"pr_files": "gh: rate limited"})
