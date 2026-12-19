"""The row builders and CLI runner both of polish-audit's suites use."""

# test-only: the polish-audit suites'

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def row(**over):
    built = {
        "bucket": "verified",
        "file": "a.user.js",
        "line": 3,
        "category": "text-vs-code",
        "summary": "tooltip says Ctrl+Z, code binds Alt+Z",
        "failure": "a user presses the documented key and nothing happens",
        "extra": {
            "lens": "users-read",
            "evidence": ["a.user.js:3", "README.md:12"],
            "change": "reword the tooltip",
            "size": "S",
            "adjacent_issue": None,
        },
    }
    extra = over.pop("extra", {})
    built.update(over)
    built["extra"] = {**built["extra"], **extra}
    return built


def write(tmp_path, rows):
    path = tmp_path / "findings.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def cli(*a):
    return subprocess.run(
        [sys.executable, str(HERE / "polish.py"), *a],
        capture_output=True,
        text=True,
    )


def designer(**extra):
    return row(
        bucket="opinion",
        category="first-open",
        line=1,
        extra={
            "lens": "designer",
            "evidence": "out/round-1/first-open.png",
            "trying": "start the tool after installing it",
            "saw": "the page looks the same as before the install",
            "change": "show the button from the start",
            "cost": "one more button in the bar for everyone",
            "size": None,
            "round": 1,
            "ruling": None,
            "earlier": None,
            "short_problem": "nothing visible after install",
            "short_fix": "show the button from the start",
            **extra,
        },
    )
