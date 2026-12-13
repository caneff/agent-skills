"""The fixtures the `drain` suites share."""

import drain_config
import pytest
from drain_sandbox import Sandbox
from drain_testlib import mem_issue

import drain


@pytest.fixture(autouse=True)
def no_spec_runs(tmp_path_factory, monkeypatch):
    """An empty spec-run cache for every test: `slices_working` reads the run files, and
    the real `~/.cache/spec-run` holds hundreds, one parse each per poll. A test that
    needs a run file sets its own."""
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path_factory.mktemp("spec-run")))


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


# `wait_for_worker`'s wall clock, in-process: a three-hour clock has no
# command-line witness.


@pytest.fixture
def d(monkeypatch, tmp_path):
    """The drain module with every wait knob shortened for one test; monkeypatch restores them.
    `JOBS_DIR` is an empty directory, so no test reads this machine's live `job-run` jobs."""

    monkeypatch.setattr(drain_config, "POLL_SECONDS", 0.05)
    empty = tmp_path / "no-jobs"
    empty.mkdir()
    monkeypatch.setattr(drain_config, "JOBS_DIR", str(empty))
    return drain


@pytest.fixture
def ctx():
    import tracker

    return type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "root": "/x/repo",
            "tracker": tracker.MemoryTracker([mem_issue(1, [])]),
        },
    )()
