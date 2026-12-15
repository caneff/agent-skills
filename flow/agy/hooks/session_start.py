#!/usr/bin/env python3
"""SessionStart hook: run quiet skill-symlink and backup sync, matching Claude."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def run_housekeeping(repo_root: Path | None = None) -> None:
    root = REPO_ROOT if repo_root is None else repo_root
    commands = (
        (["bash", str(root / "skills-sync" / "skills-sync.sh"), "--fix"], 10),
        (["bash", str(root / "flow" / "backup-sync.sh"), "--commit"], 25),
    )
    for cmd, timeout in commands:
        script = Path(cmd[1])
        if not script.is_file():
            sys.stderr.write(f"session_start: missing script {script}\n")
            continue
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
                sys.stderr.write(
                    f"session_start: {script.name} exited {res.returncode}: {detail}\n"
                )
        except (OSError, subprocess.SubprocessError) as exc:
            sys.stderr.write(f"session_start: {script.name} failed ({exc})\n")


def shadow_problems(event: dict) -> list[str]:
    """One PROBLEM line per repo-local skill that shares a global skill's name,
    in the repo holding the session's cwd (#2558). A payload with no cwd, a
    check that fails, and a scan that says it did not run are each a PROBLEM
    line, never an empty list."""
    script = REPO_ROOT / "skills-sync" / "skills-sync.sh"
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        spaces = event.get("workspacePaths")
        cwd = (
            spaces[0]
            if isinstance(spaces, list) and spaces and isinstance(spaces[0], str)
            else ""
        )
    if not cwd:
        return [
            "PROBLEM: the session-start payload names no cwd, so repo-local skills that shadow a global one are unchecked"
        ]
    try:
        res = subprocess.run(
            ["bash", str(script), "--shadows-for", cwd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [
            f"PROBLEM: skills-sync.sh --shadows-for {cwd} failed ({exc}), so shadowing skills are unchecked"
        ]
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
        return [
            f"PROBLEM: skills-sync.sh --shadows-for {cwd} exited {res.returncode}: {detail}"
        ]
    problems = [f"PROBLEM: {line}" for line in res.stderr.splitlines() if line.strip()]
    for line in res.stdout.splitlines():
        if line.startswith("SHADOWS_GLOBAL "):
            name, _, where = line[len("SHADOWS_GLOBAL ") :].partition(" ")
            problems.append(
                f"PROBLEM: repo-local skill {name} {where} has the name of a global skill; "
                "which copy agy loads is not documented, so check before relying on either"
            )
    return problems


def main() -> int:
    try:
        event = json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"session_start: unreadable hook stdin JSON ({exc})\n")
        event = {}
    if not isinstance(event, dict):
        event = {}
    run_housekeeping()
    # SessionStart's own stdout channel (docs/research/2026-12-09-migrating-claude-flow-to-agy.md)
    steps = [
        {"systemMessage": {"systemMessage": line}} for line in shadow_problems(event)
    ]
    sys.stdout.write(json.dumps({"injectSteps": steps} if steps else {}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
