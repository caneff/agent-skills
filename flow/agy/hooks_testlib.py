"""What the agy hook suites share: an isolated env and one wired guard's run."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

AGY_DIR = Path(__file__).resolve().parent
HOOKS_JSON = AGY_DIR / "hooks.json"

ENV_SCRUB = (
    "BASH_ENV",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def isolated_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ENV_SCRUB}
    env["HOME"] = str(home)
    env["XDG_CACHE_HOME"] = str(home / ".cache")
    return env


def guard_handler(name: str) -> dict:
    cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    return cfg[name]["PreToolUse"][0]["hooks"][0]


def run_handler(
    command: str, plugin: Path, home: Path, command_line: str = "git status --short"
) -> subprocess.CompletedProcess:
    payload = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": command_line}},
        "cwd": str(home),
    }
    return subprocess.run(
        ["sh", "-c", command],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=plugin,
        env=isolated_env(home),
        timeout=30,
        check=False,
    )
