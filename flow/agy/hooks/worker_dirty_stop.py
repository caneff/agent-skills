#!/usr/bin/env python3
"""Stop hook: prevent a worker checkout from stopping with uncommitted work.

Mirrors `flow/claude/hooks/worker-dirty-stop.sh` (#1907) for Antigravity CLI:
- Triggers only on normal turn completion (`terminationReason == "NO_TOOL_CALL"`).
- Triggers only in a linked git worktree (worker checkout) or when `lastUserInput`
  opens with `/implement` or `/implement-spec`.
- Respects `continuationActive` so a Stop hook never loops infinitely; logs
  second-pass dirty stops to `~/.gemini/worker-dirty-stop.log`.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

GATE = Path(__file__).resolve().parents[3] / "implement" / "pre-report-gate.sh"
LOG = Path.home() / ".gemini" / "worker-dirty-stop.log"


def _log(kind: str, detail: str) -> None:
    with contextlib.suppress(OSError):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp}\t{kind}\t{detail}\n")


def _is_linked_worktree(cwd: Path) -> bool:
    try:
        git_dir = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-dir"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        common_dir = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if git_dir.returncode != 0 or common_dir.returncode != 0:
        return False
    return git_dir.stdout.strip() != common_dir.stdout.strip()


def _is_worker_session(event: dict, cwd: Path) -> bool:
    if _is_linked_worktree(cwd):
        return True
    last_input = event.get("lastUserInput")
    if isinstance(last_input, str):
        stripped = last_input.lstrip()
        if stripped.startswith(("/implement ", "/implement-spec ")):
            return True
    return False


def evaluate(event: dict, *, gate: Path = GATE) -> dict:
    reason = event.get("terminationReason")
    if reason and reason != "NO_TOOL_CALL":
        return {}

    cwd_raw = event.get("cwd")
    if not isinstance(cwd_raw, str) or not cwd_raw:
        return {}
    cwd = Path(cwd_raw)
    if not cwd.is_dir():
        return {}

    if not _is_worker_session(event, cwd):
        return {}

    active = bool(event.get("continuationActive"))
    if not gate.is_file():
        if active:
            _log("gate-missing", str(gate))
            return {}
        return {
            "decision": "continue",
            "reason": f"worker-dirty-stop: cannot find {gate}, so the tree could not be checked; commit your work and report.",
        }

    try:
        res = subprocess.run(
            ["bash", str(gate), "HEAD"],
            cwd=str(cwd),
            env={**os.environ, "PRE_REPORT_TREE_ONLY": "1"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        if active:
            _log("gate-error", f"{cwd}: {exc}")
            return {}
        return {
            "decision": "continue",
            "reason": f"worker-dirty-stop: tree check failed to run ({exc}); verify git status before stopping.",
        }

    if res.returncode == 0:
        return {}

    out = (res.stdout + "\n" + res.stderr).strip()
    if active:
        first_line = out.splitlines()[0] if out else f"exit {res.returncode}"
        _log("passed-dirty", f"{cwd}: stop already continued once; {first_line}")
        return {}

    if res.returncode == 1:
        return {
            "decision": "continue",
            "reason": (
                "You are stopping with uncommitted work. Commit it (a WIP commit is fine); "
                "delete only what you created and no longer need, and ask before deleting anything else. "
                f"{out}"
            ).strip(),
        }
    return {
        "decision": "continue",
        "reason": f"worker-dirty-stop: the tree check could not run (exit {res.returncode}): {out}",
    }


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        sys.stdout.write("{}\n")
        return 0
    if not isinstance(event, dict):
        event = {}
    sys.stdout.write(json.dumps(evaluate(event)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
