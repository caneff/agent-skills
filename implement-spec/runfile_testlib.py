"""Setup the split run-file suites share; not a suite itself. Each suite
points `SPEC_RUN_CACHE_DIR` at a per-test directory through the `cache`
fixture, which keeps every case off the real `~/.cache/spec-run`."""
# test-only: the run-file suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from run_fixtures import SHA_A, make_pane, reopen_permissions

RUNFILE = str(Path(__file__).resolve().parent / "runfile.py")


# A real git checkout for every `start` that is not about the target repo: this
# repo's own primary checkout, which `runfile.start` resolves the same way
# (this suite may run from a linked worktree).
REPO = runfile.checkout_top(str(Path(__file__).resolve().parent / ".."))

AGENT_ID = "a503d30c019106b32"
AGENT_TREE = f"/w/.claude/worktrees/agent-{AGENT_ID}"


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """An empty cache dir standing in for `~/.cache/spec-run`, named by
    `SPEC_RUN_CACHE_DIR` for the test. Two tests take a directory's read or
    write permission away, so teardown opens the tree back up before pytest's
    own cleanup reaches it."""
    root = tmp_path / "cache"
    root.mkdir()
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(root))
    yield str(root)
    reopen_permissions(root)


@pytest.fixture
def cli(cache):
    def run(*args):
        return subprocess.run(
            [sys.executable, RUNFILE, *args],
            capture_output=True,
            text=True,
            env={**os.environ, "SPEC_RUN_CACHE_DIR": cache},
        )

    return run


@pytest.fixture
def git_checkout(tmp_path):
    """Factory: `git_checkout(name)` is a fresh `git init` directory."""

    def make(name):
        path = tmp_path / "checkouts" / name
        path.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        return os.path.realpath(path)

    return make


@pytest.fixture
def three_clumps(cache):
    runfile.start("run-1", controller="run-ctl-1a", root=cache, repo=REPO)
    runfile.clump("run-1", [901, 902], "/w/a", "agent-a", root=cache)
    runfile.clump("run-1", [903], "/w/b", "agent-b", root=cache)
    runfile.clump("run-1", [905], "/w/c", "agent-c", root=cache)
    runfile.land("run-1", 905, SHA_A, root=cache)
    make_pane("run-1", cache, 901, 903, 905)
    return cache


@pytest.fixture
def hand_edit_clump(cache):
    """Rewrite one clump of run `run-1` in place, as a controller's hand
    edit of the file would."""

    def edit(index, **fields):
        target = runfile.path("run-1", cache)
        with Path(target).open() as fh:
            run = json.load(fh)
        run["clumps"][index].update(fields)
        for key, value in fields.items():
            if value is ...:
                del run["clumps"][index][key]
        with Path(target).open("w") as fh:
            json.dump(run, fh)

    return edit


@pytest.fixture
def sidecar_file(tmp_path):
    def make(*lines):
        path_ = tmp_path / "dispositions-901.jsonl"
        path_.write_text("".join(line + "\n" for line in lines))
        return str(path_)

    return make


def names_in(directory):
    """The entry names in a directory, in no particular order."""
    return [p.name for p in Path(directory).iterdir()]


def runs_in(root):
    """The run files in a cache dir. A `<run-id>.json.lock` is the advisory
    lock, not a run."""
    return sorted(n for n in names_in(root) if n.endswith(".json"))


def write_run(root, run_id, run):
    with Path(root, f"{run_id}.json").open("w") as fh:
        json.dump(run, fh)
