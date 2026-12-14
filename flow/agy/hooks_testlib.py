"""What the agy hook suites share: an isolated env and one wired guard's run."""
# test-only: the agy hook suites'

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from shellcmd import scrubbed_env

AGY_DIR = Path(__file__).resolve().parent
HOOKS_JSON = AGY_DIR / "hooks.json"


def isolated_env(home: Path) -> dict[str, str]:
    """The git-redirecting variables and `BASH_ENV` gone, HOME under `home`."""
    env = scrubbed_env()
    env.pop("BASH_ENV", None)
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


def run_hook(
    script: Path,
    payload: dict | str,
    *args: str,
    home: Path,
) -> tuple[dict, str]:
    raw_in = payload if isinstance(payload, str) else json.dumps(payload)
    res = subprocess.run(
        [sys.executable, str(script), *args],
        input=raw_in,
        capture_output=True,
        text=True,
        cwd=str(AGY_DIR),
        env=isolated_env(home),
        timeout=15,
        check=False,
    )
    assert res.returncode == 0, f"{script.name} exited {res.returncode}: {res.stderr}"
    return json.loads(res.stdout), res.stderr


def argv(command: str) -> list[str]:
    """A hook command's words, less a guard's `|| printf` fallback."""
    return command.split(" || ")[0].split()
