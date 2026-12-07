# all.sh: prose-check (runs the commands docs/agents/issue-tracker.md documents)
"""The Read and List commands of the tracker doc run, and return what /triage
reads: who wrote the issue and each comment, when, and whether a comment is
minimized (#2344).

The documented `--json` fields and `--jq` program are run with real `jq` over a
fixture issue. Blind to: whether `gh` itself still offers a field.
"""

import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parent.parent / "docs" / "agents" / "issue-tracker.md"

ISSUE = {
    "number": 7,
    "title": "t",
    "body": "b",
    "author": {"login": "reporter"},
    "createdAt": "2026-01-01T00:00:00Z",
    "labels": [{"name": "needs-info"}],
    "comments": [
        {
            "author": {"login": "someone"},
            "createdAt": "2026-01-02T00:00:00Z",
            "isMinimized": True,
            "body": "c",
        }
    ],
    "parent": None,
    "blockedBy": {"nodes": []},
    "issueType": None,
}

COMMENT = {
    "author": "someone",
    "createdAt": "2026-01-02T00:00:00Z",
    "isMinimized": True,
    "body": "c",
}


def run_documented(label, fixture):
    line = re.search(rf"^- \*\*{label}\*\*: `([^`]+)`", DOC.read_text(), re.M)
    assert line, f"no runnable command on the `{label}` line"
    argv = shlex.split(line.group(1))
    assert "--json" in argv and "--jq" in argv, argv
    fields = argv[argv.index("--json") + 1].split(",")
    # `gh --json` hands jq the named fields and no others.
    items = fixture if isinstance(fixture, list) else [fixture]
    picked = [{f: item[f] for f in fields} for item in items]
    done = subprocess.run(
        ["jq", argv[argv.index("--jq") + 1]],
        input=json.dumps(picked if isinstance(fixture, list) else picked[0]),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize(
    "label, fixture", [("Read an issue", ISSUE), ("List issues", [ISSUE])]
)
def test_documented_command_keeps_authors_and_dates(label, fixture):
    out = run_documented(label, fixture)
    issue = out[0] if isinstance(out, list) else out
    assert issue["author"] == "reporter"
    assert issue["createdAt"] == "2026-01-01T00:00:00Z"
    assert issue["labels"] == ["needs-info"]
    assert issue["comments"] == [COMMENT]
