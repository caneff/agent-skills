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


def main() -> int:
    _ = sys.stdin.read()
    run_housekeeping()
    sys.stdout.write(json.dumps({}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
