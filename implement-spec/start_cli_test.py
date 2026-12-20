"""`loop.py dispatch --start` and `runfile.py clump` without `--workspace`:
prep and registration from one command line, against a fake
`implement-dispatch`."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import runfile
from loop_testlib import LOOP, REPO

RUNFILE = str(Path(__file__).resolve().parent / "runfile.py")

FAKE_DISPATCH = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
n = next(a for a in sys.argv[1:] if a.isdigit())
if n == os.environ.get("FAKE_REFUSES"):
    sys.stderr.write("implement-dispatch: at the cap\n"); sys.exit(69)
if "--subagent" in sys.argv:
    print(f"prepared #{n} (sonnet)\nslice prompt:\n/implement {n}")
"""


class Run:
    def __init__(self, tmp):
        self.tmp = tmp
        self.cache = str(tmp / "cache")
        runfile.start("run-t", 5, None, root=self.cache, repo=REPO)
        (tmp / "candidates.json").write_text(
            json.dumps(
                [
                    {"tickets": [20], "closure": ["a.py"]},
                    {"tickets": [21, 22], "closure": ["b.py"]},
                ]
            )
        )
        (tmp / "live.json").write_text("[]")
        bindir = tmp / "bin"
        bindir.mkdir()
        (bindir / "implement-dispatch").write_text(FAKE_DISPATCH)
        (bindir / "implement-dispatch").chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "FAKE_LOG": str(tmp / "dispatch.log"),
            "SPEC_RUN_CACHE_DIR": self.cache,
        }

    def cli(self, script, *args, **env):
        return subprocess.run(
            [sys.executable, script, *args],
            capture_output=True,
            text=True,
            timeout=60,
            env={**self.env, **env},
        )

    def start(self, mode, **env):
        return self.cli(
            LOOP,
            "dispatch",
            "--candidates",
            str(self.tmp / "candidates.json"),
            "--in-flight",
            str(self.tmp / "live.json"),
            "--run",
            "run-t",
            "--free",
            "2",
            "--processes",
            "4",
            "--committed-gb",
            "0",
            "--start",
            mode,
            **env,
        )

    def calls(self):
        log = self.tmp / "dispatch.log"
        if not log.exists():
            return []
        return [json.loads(ln) for ln in log.read_text().splitlines()]

    def clumps(self):
        return [
            (c["tickets"], c["agent"], c["workspace"])
            for c in runfile.load("run-t", self.cache)["clumps"]
        ]


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def test_start_subagent_prepares_and_leaves_registration_to_the_agent_id(run):
    got = run.start("subagent")
    assert got.returncode == 0, got.stdout + got.stderr
    assert all(call[0] == "--subagent" for call in run.calls())
    assert "slice prompt:\n/implement 20" in got.stdout
    assert "runfile.py clump run-t --tickets 21,22 --agent <agent id>" in got.stdout
    assert run.clumps() == []


def test_start_stops_at_the_first_refusal_and_keeps_its_status(run):
    first = run.start("subagent", FAKE_REFUSES="20")
    assert first.returncode == 69, first.stdout + first.stderr
    # whichever pick came first, nothing after the refused one was started
    started = [next(a for a in call if a.isdigit()) for call in run.calls()]
    assert started[-1] == "20"
    assert run.clumps() == []


def test_clump_without_a_workspace_takes_the_agents_worktree(run, tmp_path):
    repo = tmp_path / "target"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    runfile.start("run-s", 5, None, root=run.cache, repo=str(repo))
    args = ("clump", "run-s", "--tickets", "30", "--agent", "abc")
    refused = run.cli(RUNFILE, *args)
    assert refused.returncode == 1 and "no worktree at" in refused.stderr
    assert "Traceback" not in refused.stderr, refused.stderr
    tree = repo / ".claude" / "worktrees" / "agent-abc"
    tree.mkdir(parents=True)
    got = run.cli(RUNFILE, *args)
    assert got.returncode == 0, got.stderr
    entry = runfile.load("run-s", run.cache)["clumps"][0]
    assert entry["kind"] == runfile.SUBAGENT
    assert Path(entry["workspace"]).resolve() == tree.resolve()
