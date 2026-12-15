#!/usr/bin/env python3
"""SessionStart hook: run quiet skill-symlink and backup sync, matching Claude."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import context_queue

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


def shadow_problems(event: dict, repo_root: Path | None = None) -> list[str]:
    """One PROBLEM line per repo-local skill that shares a global skill's name,
    in the repo holding the session's cwd (#2558). A session whose payload names
    no cwd, or a check that fails, says so rather than reading as no shadow."""
    root = REPO_ROOT if repo_root is None else repo_root
    script = root / "skills-sync" / "skills-sync.sh"
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return ["PROBLEM: the session-start payload names no cwd, so repo-local skills that shadow a global one are unchecked"]
    try:
        res = subprocess.run(
            ["bash", str(script), "--shadows-for", cwd],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"PROBLEM: skills-sync.sh --shadows-for {cwd} failed ({exc}), so shadowing skills are unchecked"]
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
        return [f"PROBLEM: skills-sync.sh --shadows-for {cwd} exited {res.returncode}: {detail}"]
    problems = []
    for line in res.stdout.splitlines():
        if line.startswith("SHADOWS_GLOBAL "):
            name, _, where = line[len("SHADOWS_GLOBAL "):].partition(" ")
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
    for line in shadow_problems(event):
        context_queue.queue(event, line)
    sys.stdout.write(json.dumps({}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
