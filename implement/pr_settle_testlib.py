"""Fakes and builders the `pr_settle_*_test.py` suites share."""
# test-only: the pr_settle suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent

SHA = "a" * 40


TWO_WAY = "Closes #1\n\nDoor: two-way: nothing\n"


def view(
    state="CLEAN",
    draft=False,
    checks=(),
    pr_state="OPEN",
    head=SHA,
    body=TWO_WAY,
    base="main",
    branch="implement-1",
):
    return {
        "baseRefName": base,
        "headRefName": branch,
        "body": body,
        "isDraft": draft,
        "mergeStateStatus": state,
        "headRefOid": head,
        "state": pr_state,
        "statusCheckRollup": list(checks),
    }


def run_check(status="COMPLETED", conclusion="SUCCESS", name="gate"):
    return {
        "__typename": "CheckRun",
        "name": name,
        "status": status,
        "conclusion": conclusion,
    }


class Clock:
    """A fake clock only `sleep` moves."""

    def __init__(self):
        self.t = 0.0
        self.sleeps = 0

    def now(self):
        return self.t

    def sleep(self, seconds):
        # a zero poll must still advance, or a limit never fires
        self.t += max(seconds, 1)
        self.sleeps += 1


WF_PR = "name: ci\non:\n  pull_request:\n    branches: [main]\njobs: {}\n"


WF_PUSH = "name: ci\non:\n  push:\n    branches: [main]\n# pull_request is not a trigger here\njobs: {}\n"


BASE = (
    1,
    "GraphQL: Base branch was modified. Review and try the merge again. (mergePullRequest)",
)


FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
st_path = os.environ["FAKE_STATE"]
st = json.load(open(st_path))
a = sys.argv[1:]
if a[:2] == ["api", "user"]:
    if st.get("login") is None:
        sys.stderr.write("gh: not logged in\n"); sys.exit(1)
    print(st["login"])
elif a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows"):
    if st.get("workflows") is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    print(json.dumps([{"type": "file", "name": "ci.yml", "path": ".github/workflows/ci.yml"}]))
elif a[:1] == ["api"] and a[-1].startswith("repos/") and a[-1].count("/") == 2:
    print(json.dumps({"full_name": a[-1][6:]}))
elif a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows/ci.yml"):
    print(st["workflows"])
elif a[:1] == ["api"] and "/contents/AGENTS.md?ref=" in a[-1]:
    text = st.get("agents", {}).get(a[-1].rsplit("=", 1)[1])
    if text is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    print(text)
elif a[:2] == ["issue", "comment"]:
    st.setdefault("comments", []).append(a)
    json.dump(st, open(st_path, "w"))
elif a[:2] == ["pr", "view"]:
    reads = st["views"]
    v = reads[min(st["n"], len(reads) - 1)]
    st["n"] += 1
    json.dump(st, open(st_path, "w"))
    wanted = a[a.index("--json") + 1].split(",")
    print(json.dumps({k: v[k] for k in wanted if k in v}))
elif a[:2] == ["pr", "list"]:
    print(json.dumps(st.get("merged_prs", {}).get(a[a.index("--base") + 1], [])))
elif a[:2] == ["pr", "merge"]:
    st.setdefault("merge_calls", []).append(a)
    code, text = st["merge"][min(len(st["merge_calls"]), len(st["merge"])) - 1]
    json.dump(st, open(st_path, "w"))
    sys.stderr.write(text)
    sys.exit(code)
else:
    sys.exit(2)
"""


@pytest.fixture
def cli(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    state = tmp_path / "state.json"

    def call(
        views,
        merge=((0, ""),),
        *args,
        login="o",
        pr="7",
        repo="o/r",
        workflows=None,
        merged_prs=None,
        agents=None,
    ):
        state.write_text(
            json.dumps(
                {
                    "n": 0,
                    "views": views,
                    "merge": merge,
                    "login": login,
                    "workflows": workflows,
                    "merged_prs": merged_prs or {},
                    "agents": agents or {},
                }
            )
        )
        env = dict(
            os.environ,
            PATH=f"{bindir}:{os.environ['PATH']}",
            FAKE_STATE=str(state),
            PR_SETTLE_POLL="0",
            RUN_HOLD_REPO="no/machinery",
        )
        r = subprocess.run(
            [
                sys.executable,
                str(HERE / "pr_settle.py"),
                pr,
                "--repo",
                repo,
                *args,
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        return r, json.loads(state.read_text())

    return call


EARLY, LATE = "2026-12-12T10:00:00Z", "2026-12-12T10:05:00Z"


def timed_run(conclusion, completed, workflow="ci", status="COMPLETED", name="gate"):
    check = run_check(status=status, conclusion=conclusion, name=name)
    check.update(workflowName=workflow, completedAt=completed)
    return check
