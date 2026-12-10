#!/usr/bin/env python3
"""SessionStart hook: run quiet skill-symlink and backup sync, matching Claude."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def main() -> int:
    _ = sys.stdin.read()
    commands = (
        ["bash", str(REPO_ROOT / "skills-sync" / "skills-sync.sh"), "--fix"],
        ["bash", str(REPO_ROOT / "flow" / "backup-sync.sh"), "--commit"],
    )
    for cmd in commands:
        if not Path(cmd[1]).is_file():
            continue
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )

    sys.stdout.write(json.dumps({}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
