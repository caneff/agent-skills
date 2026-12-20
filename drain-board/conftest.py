"""Shares the fixture world with the other board suites."""

import json
import threading
import urllib.request
from pathlib import Path

import board_server
import pytest
from board_actions_test import herdr  # noqa: F401
from board_testlib import FAKE_GH, FAKE_JOB_RUN, counted_state


@pytest.fixture(autouse=True)
def own_dismissed_file(tmp_path, monkeypatch):
    """No test reads or writes the real dismissed-cards file."""
    monkeypatch.setenv("DRAIN_BOARD_DISMISSED_FILE", str(tmp_path / "dismissed.json"))


@pytest.fixture
def world(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("gh", FAKE_GH), ("job-run", FAKE_JOB_RUN)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    status = tmp_path / "status"
    status.mkdir()
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    repos = {n: tmp_path / "src" / n for n in ("alpha", "beta")}
    for path in repos.values():
        path.mkdir(parents=True)
    (tmp_path / "REPOS.md").write_text(
        "Active repos.\n\n"
        + "".join(f"- {n}: `{p}`. Desc.\n" for n, p in repos.items())
        + "\n## Archived repos\n\n- old: `/x/old`. Gone.\n"
    )
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_STATUS_DIR", str(status))
    monkeypatch.setenv("DRAIN_BOARD_JOBS_DIR", str(jobs))
    monkeypatch.setenv("DRAIN_BOARD_REPOS", str(tmp_path / "REPOS.md"))
    monkeypatch.setenv("DRAIN_BOARD_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("DRAIN_LOG_DIR", str(tmp_path / "drainlogs"))

    class World:
        pass

    w = World()
    w.repos, w.jobs = repos, jobs

    def issues(name, rows):
        path = repos.get(name, name)
        (Path(path) / "issues.json").write_text(json.dumps(rows))

    def drain(job, repo, lines, exit_info=None, alive=None):
        folder = jobs / job
        folder.mkdir()
        (folder / "cmd").write_text(f"drain --repo {repo}\n")
        (folder / "progress").write_text("".join(f"{t} {x}\n" for t, x in lines))
        if exit_info:
            (folder / "exit").write_text(
                "".join(f"{k}={v}\n" for k, v in exit_info.items())
            )
        if alive is not None:
            (status / job).write_text(alive)

    w.issues, w.drain = issues, drain
    issues("alpha", [])
    issues("beta", [])
    return w


@pytest.fixture
def get(world):
    server = board_server.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def fetch(path="/api/state"):
        if path.startswith("/api/state"):
            return counted_state(port, path)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
            return r.read()

    fetch.port = port
    yield fetch
    server.shutdown()
